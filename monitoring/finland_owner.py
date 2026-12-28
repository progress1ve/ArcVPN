"""A single direct Finland profile for the authorized owner identity."""
import copy
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit
from uuid import UUID

from monitoring.royale_owner import DOMAIN as NL, OWNER, PUBLIC_NAME

DOMAIN = "fi.arccnet.space"
NAME = "🇫🇮 Финляндия"
STATE = Path(__file__).resolve().parents[1] / ".secrets/fi-turtle-owner.json"


def load(telegram_id, client_uuid, *, sync=False):
    if telegram_id != OWNER or not client_uuid:
        return None
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("authorized") is not True:
            return None
        if state.get("client_uuid") != str(client_uuid) or not UUID(str(client_uuid)).int:
            return None
        if not UUID(str(state["squad_uuid"])).int:
            return None
        if sync:
            return state
        if (state.get("enabled") is True
                and re.fullmatch(r"[a-zA-Z0-9_-]{43}", state["public_key"])
                and re.fullmatch(r"[0-9a-f]{16}", state["short_id"])):
            return state
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return None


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
        return profiles[:i+1] + [trial] + profiles[i+1:]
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
