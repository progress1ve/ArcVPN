from copy import deepcopy

from monitoring.auto_cdn_reserve import apply as add_auto
from monitoring.cdn_fallbacks import cdn_only, outbound
from monitoring.cdn_priority import apply
from scripts.ops.cdn_transfer_probe import select_routes


def profiles():
    source = {'protocol': 'vless', 'tag': 'lte',
              'settings': {'vnext': [{'users': [{'id': 'test'}]}]},
              'streamSettings': {'network': 'xhttp'}}
    best = cdn_only({'remarks': 'Лучший обход', 'outbounds': [source],
                     'routing': {'rules': []}}, source)
    primary = {'protocol': 'vless', 'tag': 'nl-primary',
               'settings': {'vnext': [{'address': 'nl.arccnet.space', 'port': 443}]},
               'streamSettings': {'network': 'tcp', 'security': 'reality'}}
    auto = {'remarks': 'Автовыбор', 'outbounds': [primary, outbound(source, 24000, 'cdn-safe')],
            'routing': {'balancers': [{'tag': 'lt-first', 'selector': ['nl-primary'],
                                       'strategy': {'type': 'leastPing'}, 'fallbackTag': 'cdn-safe'}],
                        'rules': [{'type': 'field', 'balancerTag': 'lt-first'}]},
            'burstObservatory': {'subjectSelector': ['nl-primary'], 'pingConfig': {}}}
    return add_auto([auto, best, {'remarks': 'Нидерланды', 'outbounds': [primary]}])


def test_pair_then_observed_4096_then_original_default():
    before = profiles()
    snapshot = deepcopy(before)
    after = apply(before)
    assert before == snapshot and apply(after) == after
    assert len(after) == len(before) and after[2] == before[2]
    assert after[0]['routing']['balancers'][0] == before[0]['routing']['balancers'][0]
    for old, new in zip(before[:2], after[:2]):
        assert old['outbounds'] == new['outbounds'][:-1]
        observer = new.get('observatory') or new['burstObservatory']
        assert old['burstObservatory']['subjectSelector'] == observer['subjectSelector']
        assert old['routing']['rules'] == new['routing']['rules'][1:]
        strategy, reserve = new['routing']['balancers'][-2:]
        assert strategy['strategy'] == old['routing']['balancers'][-1]['strategy']
        sizes = {o['tag']: o['streamSettings']['xhttpSettings']['extra']['scMaxEachPostBytes']
                 for o in new['outbounds'] if 'xhttpSettings' in o.get('streamSettings', {})}
        assert [sizes[t] for t in strategy['selector']] == [32768, 24000]
        loop = new['outbounds'][-1]
        first = new['routing']['rules'][0]
        assert loop['protocol'] == 'loopback' and loop['tag'] == strategy['fallbackTag']
        assert first['inboundTag'] == [loop['settings']['inboundTag']]
        assert first['balancerTag'] == reserve['tag']
        assert reserve['strategy'] == {'type': 'leastPing'}
        assert [sizes[t] for t in reserve['selector']] == [4096]
        assert reserve['fallbackTag'] == 'cdn-safe'
        assert sizes[reserve['fallbackTag']] == 24000
    assert set(select_routes(after)) == set(select_routes(before))


def test_no_cdn_no_authorization_and_other_balancers_unchanged():
    auto, best, manual = profiles()
    auto['outbounds'] = auto['outbounds'][:1]
    best['routing']['balancers'][0]['tag'] = 'another-balancer'
    original = [auto, best, manual]
    assert apply(deepcopy(original)) == original
    assert apply([]) == []


def test_unknown_or_unobserved_pool_and_tag_collisions_are_ignored():
    auto, best, _ = profiles()
    for changed in [deepcopy(auto), deepcopy(best)]:
        changed['burstObservatory']['subjectSelector'] = []
        assert apply([changed]) == [changed]
    best['outbounds'][1]['streamSettings']['xhttpSettings']['extra']['scMaxEachPostBytes'] = 65536
    auto['outbounds'].append({'tag': 'reserve-small-stage', 'protocol': 'block'})
    assert apply([auto, best]) == [auto, best]


def test_selects_by_size_even_if_tags_or_position_change():
    auto, best, _ = profiles()
    for profile in (auto, best):
        profile['routing']['balancers'][-1]['selector'].reverse()
    result = apply([auto, best])
    assert result[0]['routing']['balancers'][-1]['selector'] == ['auto-cdn-1']
    assert result[1]['routing']['balancers'][-1]['selector'] == ['cdn-fast']


def test_only_regular_nl_auto_uses_parallel_checks():
    original = profiles()
    snapshot = deepcopy(original)
    auto, best, manual = apply(original)
    assert original == snapshot
    assert apply([auto, best, manual]) == [auto, best, manual]
    assert auto['observatory'] == {
        'subjectSelector': original[0]['burstObservatory']['subjectSelector'],
        'probeURL': 'https://sub.arccnet.space:18443/generate_204',
        'probeInterval': '12s', 'enableConcurrency': True}
    assert 'burstObservatory' not in auto
    assert best['burstObservatory'] == original[1]['burstObservatory']
    assert manual == original[2]


def test_do_not_replace_custom_probes_or_strategies():
    for field, value in [('selector', ['another']), ('strategy', {'type': 'leastLoad'}),
                         ('fallbackTag', 'another')]:
        auto = profiles()[0]
        auto['routing']['balancers'][0][field] = value
        assert apply([auto])[0]['burstObservatory'] == auto['burstObservatory']
    for field, value in [('destination', 'https://other.invalid'), ('connectivity', 'nonempty'),
                         ('interval', '30s'), ('timeout', '7s'), ('sampling', 3), ('httpMethod', 'HEAD')]:
        auto = profiles()[0]
        auto['burstObservatory']['pingConfig'][field] = value
        assert apply([auto])[0]['burstObservatory'] == auto['burstObservatory']
    auto = profiles()[0]
    auto['observatory'] = {'subjectSelector': ['custom']}
    assert apply([auto])[0]['observatory'] == auto['observatory']
