"""An opt-in copy of the owner's existing single-path LTE profile."""
import copy
import re
from pathlib import Path

from monitoring.royale_owner import OWNER

STATE = Path(__file__).resolve().parents[1] / ".secrets/owner-cdn-flush.path"
NAME = "🇪🇺 CDN · Тест 32768"


def apply(profiles, telegram_id, family):
    if telegram_id != OWNER or family != "incy":
        return profiles
    try:
        path = STATE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return profiles
    if not re.fullmatch(r"/__arcvpn-nl-origin-[a-f0-9]{28}medium/", path):
        return profiles
    if any(p.get("remarks") == NAME for p in profiles):
        return profiles
    for profile in profiles:
        outbounds = profile.get("outbounds", [])
        if not outbounds or profile.get("routing", {}).get("balancers"):
            continue
        direct = outbounds[0]
        stream = direct.get("streamSettings", {})
        settings = stream.get("xhttpSettings", {})
        if (direct.get("tag") != "cdn-direct" or direct.get("protocol") != "vless"
                or stream.get("network") != "xhttp" or stream.get("security") != "tls"
                or settings.get("host") != "cdn-de.arccnet.space"
                or settings.get("mode") != "packet-up" or settings.get("path") != "/api-lt-32768"
                or settings.get("extra", {}).get("scMaxEachPostBytes") != 32768):
            continue
        trial = copy.deepcopy(profile)
        trial["remarks"] = NAME
        trial["outbounds"][0]["streamSettings"]["xhttpSettings"]["path"] = path
        return [*profiles, trial]
    return profiles
