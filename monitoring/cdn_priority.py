"""Keep the small-upload CDN path available after the preferred pair fails."""
from copy import deepcopy

from monitoring.cdn_connections import HTTPS_PROBE_URL


_STAGE = 'reserve-small-stage'
_INBOUND = 'reserve-small-in'
_RESERVE = 'reserve-small-ping'
_GROUPS = {'auto-cdn-ping', 'balancer_cdn_only'}


def _size(outbound):
    stream = outbound.get('streamSettings', {})
    if outbound.get('protocol') == 'vless' and stream.get('network') == 'xhttp':
        return stream.get('xhttpSettings', {}).get('extra', {}).get('scMaxEachPostBytes')


def _refresh_auto_health(profile):
    """Use the last completed probe on each path for the all-leastPing NL Auto."""
    groups = profile['routing']['balancers']
    primary = next((b for b in groups if b.get('tag') == 'lt-first'), {})
    if ('Автовыбор' not in profile.get('remarks', '') or 'observatory' in profile
            or primary.get('selector') != ['nl-primary']
            or primary.get('fallbackTag') != 'auto-cdn-stage'
            or len(groups) != 3
            or any(b.get('strategy', {}).get('type') != 'leastPing' for b in groups)):
        return

    burst = profile['burstObservatory']
    ping = burst.get('pingConfig', {})
    subjects = burst['subjectSelector']
    if (len(subjects) != 4 or 'nl-primary' not in subjects
            or ping.get('destination') != HTTPS_PROBE_URL or ping.get('httpMethod') != 'GET'
            or ping.get('timeout') != '5s' or ping.get('interval') != '20s'
            or ping.get('sampling') != 2 or ping.get('connectivity')):
        return

    # Concurrent probes avoid waiting for all other paths between checks of NL.
    del profile['burstObservatory']
    profile['observatory'] = {'subjectSelector': subjects, 'probeURL': HTTPS_PROBE_URL,
                              'probeInterval': '12s', 'enableConcurrency': True}


def _prioritize(profile):
    routing = profile.get('routing', {})
    balancers = routing.get('balancers', [])
    groups = [b for b in balancers if b.get('tag') in _GROUPS]
    if len(groups) != 1 or groups[0].get('fallbackTag') != 'cdn-safe':
        return profile
    tags = groups[0].get('selector', [])
    observed = profile.get('burstObservatory', {}).get('subjectSelector', [])
    if len(tags) != 3 or len(set(tags)) != 3 or not set(tags).issubset(observed):
        return profile

    outbounds = profile.get('outbounds', [])
    by_tag = {o.get('tag'): o for o in outbounds}
    if (len(by_tag) != len(outbounds) or _STAGE in by_tag
            or any(b.get('tag') == _RESERVE for b in balancers)
            or not routing.get('rules')
            or any(_INBOUND in r.get('inboundTag', []) for r in routing.get('rules', []))
            or _size(by_tag.get('cdn-safe', {})) != 24000):
        return profile
    by_size = {_size(by_tag.get(tag, {})): tag for tag in tags}
    if set(by_size) != {32768, 24000, 4096}:
        return profile  # Unknown pool or no entitlement. Never synthesize a route.

    result = deepcopy(profile)
    routing = result['routing']
    parent = next(b for b in routing['balancers'] if b.get('tag') == groups[0]['tag'])
    parent['selector'] = [tag for tag in tags if tag != by_size[4096]]
    parent['fallbackTag'] = _STAGE
    result['outbounds'].append({'tag': _STAGE, 'protocol': 'loopback',
                                'settings': {'inboundTag': _INBOUND}})
    routing['rules'].insert(0, {'type': 'field', 'inboundTag': [_INBOUND],
                                'balancerTag': _RESERVE})
    # Keep observing 4096. Without measurements retain the existing pinned edge.
    routing['balancers'].append({'tag': _RESERVE, 'selector': [by_size[4096]],
                                 'strategy': {'type': 'leastPing'}, 'fallbackTag': 'cdn-safe'})
    if parent['tag'] == 'auto-cdn-ping':
        _refresh_auto_health(result)
    return result


def apply(profiles):
    return [_prioritize(p) for p in profiles]
