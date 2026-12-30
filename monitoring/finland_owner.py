"""Finland delivery for the pilot and panel-verified primary subscriptions."""
import copy
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit
from uuid import UUID

from monitoring.cdn_flush import NAME as STREAM_NAME
from monitoring.royale_owner import DOMAIN as NL, OWNER, PUBLIC_NAME

DOMAIN = "fi.arccnet.space"
NAME = "🇫🇮 Финляндия"
STATE = Path(__file__).resolve().parents[1] / ".secrets/fi-turtle-owner.json"
AUTO = "🇸🇴 Автовыбор | Самый быстрый"
NUMBERED = {f"🇪🇺 Обход глушилок #{n}" for n in (2, 5, 8)}
FI_TAG = "fi-primary"


def _read(name):
    try:
        value = json.loads(STATE.with_name(name).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def release():
    return _read("fi-turtle-release.json")


def publish_verified(squad, identities):
    """Only the sync worker writes this private snapshot, after panel readback."""
    path = STATE.with_name("fi-turtle-ready.json")
    data = {"squad": squad, "verified": identities}
    if _read(path.name) == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        try:
            json.dump(data, f)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def load(telegram_id, client_uuid, *, sync=False):
    if type(telegram_id) is not int or telegram_id <= 0 or not client_uuid:
        return None
    try:
        identity = str(client_uuid)
        state = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("authorized") is not True:
            return None
        if not UUID(identity).int or not UUID(str(state["squad_uuid"])).int:
            return None
        rollout = release()
        authorized = rollout.get("authorize_all") is True
        public = False
        if authorized and not sync and rollout.get("enabled") is True:
            snapshot = _read("fi-turtle-ready.json")
            verified = snapshot.get("verified")
            public = (snapshot.get("squad") == state["squad_uuid"]
                      and isinstance(verified, dict) and verified.get(identity) == telegram_id)
        if telegram_id == OWNER and state.get("client_uuid") == identity:
            if public:
                state.update(service_routes=True, balance_direct=True)
        else:
            if UUID(identity) == UUID(str(state["client_uuid"])):
                return None
            pilot = _read("fi-turtle-pilot.json")
            members = pilot.get("members")
            enrolled = isinstance(members, dict) and members.get(str(telegram_id)) == identity
            if not (public or (authorized and sync) or enrolled):
                return None
            # Never inherit the owner's hidden stream preference.
            state = dict(client_uuid=identity, squad_uuid=state["squad_uuid"],
                         public_key=state.get("public_key"), short_id=state.get("short_id"),
                         enabled=public or pilot.get("enabled") is True,
                         balance_direct=public or pilot.get("balance_direct") is True,
                         service_routes=public)
        if sync:
            return state
        if (state.get("enabled") is True
                and re.fullmatch(r"[a-zA-Z0-9_-]{43}", state["public_key"])
                and re.fullmatch(r"[0-9a-f]{16}", state["short_id"])):
            return state
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return None


def _balance(profile, fi_out):
    """Only expand the known NL group. Keep the existing fallback and probes."""
    name = profile.get("remarks")
    if name == AUTO:
        group, primary, fallback = "lt-first", "nl-primary", "auto-cdn-stage"
        observer, prefix = "observatory", "nl-primary"
    elif name in NUMBERED:
        group, primary, fallback = "weighted-preferred-0", "proxy-main-1", "cdn-stage"
        observer, prefix = "burstObservatory", "proxy-main"
    else:
        return profile

    outs = profile.get("outbounds", [])
    by_tag = {o.get("tag"): o for o in outs}
    groups = profile.get("routing", {}).get("balancers", [])
    targets = [i for i, g in enumerate(groups) if g.get("tag") == group]
    subjects = profile.get(observer, {}).get("subjectSelector", [])
    if (len(targets) != 1 or len(by_tag) != len(outs) or FI_TAG in by_tag
            or prefix not in subjects or FI_TAG in subjects
            or by_tag.get(fallback, {}).get("protocol") != "loopback"):
        return profile
    target = groups[targets[0]]
    if (target.get("selector") != [primary] or target.get("fallbackTag") != fallback
            or target.get("strategy", {}).get("type") != "leastPing"):
        return profile
    direct = by_tag.get(primary, {})
    peers = direct.get("settings", {}).get("vnext", [])
    if (direct.get("protocol") != "vless" or len(peers) != 1
            or peers[0].get("address") != NL or peers[0].get("port") != 443
            or peers[0].get("users") != fi_out["settings"]["vnext"][0]["users"]
            or direct.get("streamSettings", {}).get("security") != "reality"):
        return profile

    result = copy.deepcopy(profile)
    result["outbounds"].append(dict(copy.deepcopy(fi_out), tag=FI_TAG))
    result["routing"]["balancers"][targets[0]]["selector"].append(FI_TAG)
    result[observer]["subjectSelector"].append(FI_TAG)
    return result


def apply(profiles, state):
    if not state or any(p.get("remarks") == NAME for p in profiles):
        return profiles
    for i, p in enumerate(profiles):
        if p.get("remarks") != PUBLIC_NAME:
            continue
        trial = copy.deepcopy(p)
        proxy = next((o for o in trial.get("outbounds", [])
                      if o.get("tag") == "proxy" and o.get("protocol") == "vless"), {})
        stream = proxy.get("streamSettings", {})
        peers = proxy.get("settings", {}).get("vnext", [])
        if (len(peers) != 1 or peers[0].get("address") != NL or peers[0].get("port") != 443
                or stream.get("network") not in ("tcp", "raw") or stream.get("security") != "reality"):
            continue
        users = peers[0].get("users", [])
        if len(users) != 1 or users[0].get("id") != state["client_uuid"]:
            continue
        trial["remarks"] = NAME
        peers[0]["address"] = DOMAIN
        stream["realitySettings"] = dict(serverName=DOMAIN, fingerprint="firefox",
                                         publicKey=state["public_key"], shortId=state["short_id"])
        result = profiles[:i+1] + [trial] + profiles[i+1:]
        if state.get("balance_direct") is True:
            result = [_balance(p, proxy) for p in result]
        if state.get("service_routes") is True:
            from monitoring.service_routes import route_services
            nl = next(o for o in p["outbounds"] if o.get("tag") == "proxy")
            result = [route_services(item, nl, proxy) for item in result]
        if state.get("hide_manual_stream") is True:
            result = [p for p in result if p.get("remarks") != STREAM_NAME]
        return result
    return profiles


def apply_links(links, state):
    if not state or any(unquote(urlsplit(link).fragment) == NAME for link in links):
        return links
    for i, link in enumerate(links):
        u = urlsplit(link)
        if (u.scheme != "vless" or unquote(u.fragment) != PUBLIC_NAME
                or u.hostname != NL or u.username != state["client_uuid"] or u.port != 443):
            continue
        query = dict(parse_qsl(u.query, keep_blank_values=True))
        if query.get("security") != "reality" or query.get("type") not in ("tcp", "raw"):
            continue
        query.update(sni=DOMAIN, fp="firefox", pbk=state["public_key"], sid=state["short_id"])
        trial = u._replace(netloc=f"{u.username}@{DOMAIN}:443", query=urlencode(query),
                           fragment=quote(NAME)).geturl()
        return links[:i+1] + [trial] + links[i+1:]
    return links
