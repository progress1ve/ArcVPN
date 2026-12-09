from urllib.parse import quote, unquote, urlsplit

from monitoring import restored_peers as m
from monitoring.royale_owner import PUBLIC_NAME


def test_retirement_and_sweden_alias():
    nl = {'remarks': PUBLIC_NAME, 'outbounds': [{'tag': 'proxy'}]}
    auto = {'remarks': 'Автовыбор'}
    profiles = [nl, auto, {'remarks': 'Литва XHTTP'}, {'remarks': m.SWEDEN}]
    result = m.apply(profiles)
    assert result == [nl, {**nl, 'remarks': m.SWEDEN}, auto]
    assert result[1]['outbounds'] is not nl['outbounds']
    assert m.apply(result) == result

    link = 'vless://same@nl.example:443?security=reality#' + quote(PUBLIC_NAME)
    links = m.apply_links([link, 'vless://same@88.216.62.135:443#legacy'])
    assert len(links) == 2
    alias = urlsplit(links[1])
    assert alias.username == 'same' and alias.hostname == 'nl.example'
    assert unquote(alias.fragment) == m.SWEDEN


def test_turtle_stays_manual_only_and_excluded_from_autoselect(monkeypatch):
    monkeypatch.setattr(m, 'turtle_state', lambda: {'public_key': 'test-pk', 'short_id': 'abcd'})
    nl = {
        'remarks': PUBLIC_NAME,
        'outbounds': [{
            'tag': 'proxy',
            'settings': {'vnext': [{'address': 'nl.example', 'port': 443}]},
            'streamSettings': {
                'security': 'reality',
                'realitySettings': {'serverName': 'nl.example', 'publicKey': 'nl-pk', 'shortId': '1111'},
            },
        }],
    }
    auto = {
        'remarks': 'Автовыбор | Самый быстрый',
        'outbounds': [{'tag': 'nl-main'}],
        'routing': {'balancers': [{'selector': ['nl-main']}]},
        'burstObservatory': {'subjectSelector': ['nl-main']},
    }
    result = m.apply([nl, auto])

    germany = next((p for p in result if p.get('remarks') == m.GERMANY), None)
    assert germany is not None
    assert germany['outbounds'][0]['settings']['vnext'][0]['address'] == m.TURTLE_DOMAIN
    assert germany['outbounds'][0]['settings']['vnext'][0]['port'] == 443

    updated_auto = next(p for p in result if p.get('remarks') == 'Автовыбор | Самый быстрый')
    assert all(o.get('tag') != 'de-turtle' for o in updated_auto['outbounds'])
    assert all(
        v.get('address') != m.TURTLE_DOMAIN
        for o in updated_auto['outbounds']
        for v in o.get('settings', {}).get('vnext', [])
    )
    assert 'de-turtle' not in updated_auto['routing']['balancers'][0]['selector']
    assert 'de-turtle' not in updated_auto['burstObservatory']['subjectSelector']
