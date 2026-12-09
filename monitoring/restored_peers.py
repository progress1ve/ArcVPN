"""Publish Sweden and Germany as Royale aliases and retire Lithuanian profiles."""
import copy
from urllib.parse import quote, unquote, urlsplit

from monitoring.lithuania_evacuation import HOSTS
from monitoring.royale_owner import PUBLIC_NAME

SWEDEN = '🇸🇪 Швеция'
GERMANY = '🇩🇪 Германия'
TURTLE_DOMAIN = 'arcfirede.arccnet.space'


def retired(name):
    return 'литва' in name.casefold()


def apply(profiles):
    result = [p for p in profiles if not retired(p.get('remarks', ''))
              and p.get('remarks') not in {SWEDEN, GERMANY}]
    nl = next((p for p in result if p.get('remarks') == PUBLIC_NAME), None)
    if nl:
        base = result.index(nl)
        sweden = copy.deepcopy(nl)
        sweden['remarks'] = SWEDEN
        germany = copy.deepcopy(nl)
        germany['remarks'] = GERMANY
        result.insert(base + 1, sweden)
        result.insert(base + 2, germany)
    return result


def apply_links(links):
    result = []
    for link in links:
        parsed = urlsplit(link)
        name = unquote(parsed.fragment)
        if (retired(name) or name in {SWEDEN, GERMANY}
                or parsed.hostname in HOSTS or parsed.hostname == TURTLE_DOMAIN):
            continue
        result.append(link)
        if name == PUBLIC_NAME:
            result.append(parsed._replace(fragment=quote(SWEDEN)).geturl())
            result.append(parsed._replace(fragment=quote(GERMANY)).geturl())
    return result
