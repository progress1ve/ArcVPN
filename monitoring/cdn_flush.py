"""Offer the new stream only where the matching LTE route already exists."""
from copy import deepcopy
from pathlib import Path

ENABLED = Path(__file__).resolve().parents[1] / ".secrets/cdn-flush.enabled"
PREFERRED = ENABLED.with_name("cdn-flush.preferred")
NAME = "🇪🇺 CDN · Поток 32768"
PATH = "/api-lt-flush-32768/"
TAG = "stream-cdn-32768"


def _matches(out):
    stream = out.get("streamSettings", {})
    settings = stream.get("xhttpSettings", {})
    return (out.get("protocol") == "vless" and stream.get("network") == "xhttp"
            and stream.get("security") == "tls" and settings.get("host") == "cdn-de.arccnet.space"
            and settings.get("mode") == "packet-up" and settings.get("path") == "/api-lt-32768"
            and settings.get("extra", {}).get("scMaxEachPostBytes") == 32768)


def _with_stream(profile, ordered):
    groups = profile.get("routing", {}).get("balancers", [])
    parents = [b for b in groups if b.get("tag") in {"auto-cdn-ping", "balancer_cdn_only"}
               and b.get("fallbackTag") == "reserve-small-stage"
               and b.get("strategy", {}).get("type") in {"leastPing", "leastLoad"}]
    if len(parents) != 1:
        return profile
    selectors = parents[0]["selector"]
    observer = "observatory" if "observatory" in profile else "burstObservatory"
    subjects = profile.get(observer, {}).get("subjectSelector", [])
    outs = profile.get("outbounds", [])
    candidates = [o for o in outs if o.get("tag") in selectors and _matches(o)]
    if (len(candidates) != 1 or len(selectors) != 2 or not set(selectors).issubset(subjects)
            or TAG in subjects or any(o.get("tag") == TAG for o in outs)):
        return profile
    result = deepcopy(profile)
    new = deepcopy(candidates[0])
    new["tag"] = TAG
    new["streamSettings"]["xhttpSettings"]["path"] = PATH
    result["outbounds"].append(new)
    parent = next(b for b in result["routing"]["balancers"] if b["tag"] == parents[0]["tag"])
    if ordered:
        if (any(o.get("tag") == "original-cdn-stage" for o in outs)
                or any(b.get("tag") == "original-cdn-pool" for b in groups)
                or any("original-cdn-in" in rule.get("inboundTag", [])
                       for rule in profile["routing"].get("rules", []))):
            return profile
        # The old group retains its exact strategy, selectors and emergency fallback.
        result["routing"]["balancers"].append(dict(parent, tag="original-cdn-pool"))
        parent.update(selector=[TAG], strategy={"type": "leastPing"}, fallbackTag="original-cdn-stage")
        result["outbounds"].append({"tag": "original-cdn-stage", "protocol": "loopback",
                                    "settings": {"inboundTag": "original-cdn-in"}})
        result["routing"]["rules"].insert(0, {"type": "field", "inboundTag": ["original-cdn-in"],
                                              "balancerTag": "original-cdn-pool"})
    else:
        parent["selector"].append(TAG)
    result[observer]["subjectSelector"].append(TAG)
    return result


def apply(profiles):
    if not ENABLED.is_file() or any(p.get("remarks") == NAME for p in profiles):
        return profiles
    ordered = PREFERRED.is_file()
    for p in profiles:
        outs = p.get("outbounds", [])
        if (outs and outs[0].get("tag") == "cdn-direct" and _matches(outs[0])
                and not p.get("routing", {}).get("balancers")):
            manual = deepcopy(p)
            manual["remarks"] = NAME
            manual["outbounds"][0]["streamSettings"]["xhttpSettings"]["path"] = PATH
            return [_with_stream(profile, ordered) for profile in profiles] + [manual]
    return profiles
