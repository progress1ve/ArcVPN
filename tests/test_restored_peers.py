from urllib.parse import quote, unquote, urlsplit

from monitoring import restored_peers as m
from monitoring.royale_owner import PUBLIC_NAME


def test_retirement_and_sweden_germany_aliases():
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
    legacy_de = {'remarks': m.GERMANY, 'outbounds': [{'tag': 'old'}]}
    profiles = [nl, auto, {'remarks': 'Литва XHTTP'}, {'remarks': m.SWEDEN}, legacy_de]
    result = m.apply(profiles)
    assert result == [nl, {**nl, 'remarks': m.SWEDEN}, {**nl, 'remarks': m.GERMANY}, auto]
    assert result[1]['outbounds'] is not nl['outbounds']
    assert result[2]['outbounds'] is not nl['outbounds']
    assert m.apply(result) == result

    updated_auto = next(p for p in result if p.get('remarks') == 'Автовыбор | Самый быстрый')
    assert all(o.get('tag') != 'de-turtle' for o in updated_auto['outbounds'])
    assert all(
        v.get('address') != m.TURTLE_DOMAIN
        for o in updated_auto['outbounds']
        for v in o.get('settings', {}).get('vnext', [])
    )
    assert 'de-turtle' not in updated_auto['routing']['balancers'][0]['selector']
    assert 'de-turtle' not in updated_auto['burstObservatory']['subjectSelector']

    link = 'vless://same@nl.example:443?security=reality#' + quote(PUBLIC_NAME)
    links = m.apply_links([
        link,
        'vless://same@88.216.62.135:443#legacy',
        f'vless://old@{m.TURTLE_DOMAIN}:443?security=reality#' + quote(m.GERMANY),
    ])
    assert len(links) == 3
    for idx, expected_name in ((1, m.SWEDEN), (2, m.GERMANY)):
        alias = urlsplit(links[idx])
        assert alias.username == 'same' and alias.hostname == 'nl.example'
        assert unquote(alias.fragment) == expected_name
