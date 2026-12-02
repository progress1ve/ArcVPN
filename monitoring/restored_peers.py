"""Publish Sweden as a Royale alias and retire Lithuanian profiles."""
import copy
import json
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

from monitoring.lithuania_evacuation import HOSTS
from monitoring.royale_owner import PUBLIC_NAME

SWEDEN = '🇸🇪 Швеция'
GERMANY = '🇩🇪 Германия'
TURTLE_DOMAIN = 'arcfirede.arccnet.space'
TURTLE_STATE = Path(__file__).resolve().parents[1] / '.secrets/turtle-delivery.json'


def turtle_state():
    try:
        state = json.loads(TURTLE_STATE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if isinstance(state, dict) and all(
        isinstance(state.get(key), str) and state[key] for key in ('public_key', 'short_id')
    ):
        return state
    return None


def retired(name):
    return 'литва' in name.casefold()


def apply(profiles):
    result = [p for p in profiles if not retired(p.get('remarks', ''))
              and p.get('remarks') != SWEDEN]
    nl = next((p for p in result if p.get('remarks') == PUBLIC_NAME), None)
    if nl:
        alias = copy.deepcopy(nl)
        alias['remarks'] = SWEDEN
        result.insert(result.index(nl) + 1, alias)
        state = turtle_state()
        if state:
            germany = copy.deepcopy(nl)
            outbound = next((o for o in germany['outbounds'] if o.get('tag') == 'proxy'
                             and o.get('streamSettings', {}).get('security') == 'reality'), None)
            if outbound:
                outbound['settings']['vnext'][0].update(address=TURTLE_DOMAIN, port=443)
                outbound['streamSettings']['realitySettings'].update(
                    serverName=TURTLE_DOMAIN, publicKey=state['public_key'],
                    shortId=state['short_id'], fingerprint='firefox')
                germany['remarks'] = GERMANY
                result = [p for p in result if p.get('remarks') != GERMANY]
                result.insert(result.index(alias) + 1, germany)
                for index, profile in enumerate(result):
                    if 'Автовыбор | Самый быстрый' not in profile.get('remarks', ''):
                        continue
                    auto = copy.deepcopy(profile)
                    balancers = auto.get('routing', {}).get('balancers', [])
                    observer = auto.get('burstObservatory', {}).get('subjectSelector')
                    if not balancers or observer is None:
                        continue
                    selectors = balancers[0]['selector']
                    tag = 'de-turtle'
                    if tag not in selectors:
                        candidate = copy.deepcopy(outbound)
                        candidate['tag'] = tag
                        auto['outbounds'].append(candidate)
                        selectors.append(tag)
                        observer.append(tag)
                    result[index] = auto
    return result


def apply_links(links):
    result = []
    germany = None
    state = turtle_state()
    for link in links:
        parsed = urlsplit(link)
        name = unquote(parsed.fragment)
        if retired(name) or name == SWEDEN or parsed.hostname in HOSTS:
            continue
        result.append(link)
        if name == PUBLIC_NAME:
            result.append(parsed._replace(fragment=quote(SWEDEN)).geturl())
            query = dict(parse_qsl(parsed.query, keep_blank_values=True))
            if state and parsed.scheme == 'vless' and parsed.username and query.get('security') == 'reality':
                query.update(sni=TURTLE_DOMAIN, pbk=state['public_key'],
                             sid=state['short_id'], fp='firefox')
                germany = parsed._replace(
                    netloc=parsed.netloc.rsplit('@', 1)[0] + '@' + TURTLE_DOMAIN + ':443',
                    query=urlencode(query), fragment=quote(GERMANY)).geturl()
                result.append(germany)
    if germany:
        result = [link for link in result if link == germany or unquote(urlsplit(link).fragment) != GERMANY]
    return result
