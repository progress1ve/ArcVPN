"""Route only the requested services, without re-entering direct paths from CDN."""
from copy import deepcopy

from monitoring.finland_owner import AUTO, NUMBERED, FI_TAG, NL, DOMAIN

# Service-specific hosts only. Shared Google auth, static and API domains stay put.
GEMINI = (
    "domain:gemini.google.com", "domain:gemini.google", "domain:gemini.gstatic.com",
    "domain:bard.google.com", "domain:aistudio.google.com", "domain:makersuite.google.com",
    "domain:generativelanguage.googleapis.com", "full:geminiweb-pa.clients.google.com",
    "full:geminiweb-pa.clients6.google.com", "full:robinfrontend-pa.googleapis.com",
    "full:geller-pa.googleapis.com", "full:proactivebackend-pa.googleapis.com",
    "full:appsgenaiserver-pa.googleapis.com", "full:appsgenaiserver-pa.clients.google.com",
    "full:appsgenaiserver-pa.clients6.google.com", "full:alkalimakersuite-pa.clients6.google.com",
    "full:alkalimakersuite-pa.clients.google.com", "full:cloudcode-pa.googleapis.com",
)
YOUTUBE = (
    "domain:youtube.com", "domain:youtube-nocookie.com", "domain:googlevideo.com",
    "domain:ytimg.com", "domain:youtu.be", "domain:yt.be", "domain:youtubekids.com",
    "domain:youtubemusic.com", "domain:youtubetv.com", "domain:youtubeeducation.com",
    "domain:youtube.googleapis.com", "domain:youtubei.googleapis.com",
    "full:youtubeembeddedplayer.googleapis.com", "full:youtube-ui.l.google.com",
    "full:wide-youtube.l.google.com", "full:yt3.googleusercontent.com",
    "full:yt3.ggpht.com", "full:yt4.ggpht.com", "full:jnn-pa.googleapis.com",
    r"regexp:(^|\.)youtube\.(co\.|com\.)?[a-z]{2}$",
)


def _matches(out, host, users):
    peers = out.get("settings", {}).get("vnext", [])
    stream = out.get("streamSettings", {})
    return (out.get("protocol") == "vless" and len(peers) == 1
            and peers[0].get("address") == host and peers[0].get("port") == 443
            and peers[0].get("users") == users and stream.get("security") == "reality"
            and stream.get("network") in ("tcp", "raw")
            and stream.get("realitySettings", {}).get("serverName") == host)


def route_services(profile, nl, fi):
    users = fi["settings"]["vnext"][0]["users"]
    routes = profile.get("routing", {})
    rules = routes.get("rules", [])
    outs = profile.get("outbounds", [])
    tags = {o.get("tag"): o for o in outs}
    if (len(tags) != len(outs) or not _matches(nl, NL, users)
            or not any("domain:youtube.com" in r.get("domain", []) for r in rules)
            or any("domain:gemini.google.com" in r.get("domain", []) for r in rules)):
        return profile
    name = profile.get("remarks")
    numbered = name in NUMBERED
    mixed = numbered or (name == AUTO and "auto-cdn-stage" in tags)
    result = deepcopy(profile)
    routing = result["routing"]
    insert = 0
    if mixed:
        # A weighted ticket must first select its direct branch. CDN re-entry
        # and all other tickets keep the original rules and weights.
        primary = "proxy-main-1" if numbered else "nl-primary"
        branch = "weighted-preferred-0" if numbered else "lt-first"
        fallback = "cdn-stage" if numbered else "auto-cdn-stage"
        groups = routing.get("balancers", [])
        if (not _matches(tags.get(primary, {}), NL, users)
                or not _matches(tags.get(FI_TAG, {}), DOMAIN, users)
                or tags.get(fallback, {}).get("protocol") != "loopback"
                or not any(g.get("tag") == branch and g.get("selector") == [primary, FI_TAG]
                           and g.get("fallbackTag") == fallback for g in groups)):
            return profile
        if numbered:
            positions = [i for i, r in enumerate(rules)
                         if r.get("inboundTag") == [branch] and r.get("balancerTag") == branch]
            if len(positions) != 1:
                return profile
            insert = positions[0]
        else:
            while insert < len(rules) and rules[insert].get("inboundTag"):
                insert += 1
        additions = []
        for label, tag, sites in (("gemini-fi", FI_TAG, GEMINI), ("youtube-nl", primary, YOUTUBE)):
            groups.append(dict(tag=label, selector=[tag], fallbackTag=fallback,
                               strategy={"type": "leastPing"}))
            rule = dict(type="field", domain=list(sites), balancerTag=label)
            if numbered:
                rule["inboundTag"] = [branch]
            additions.append(rule)
    else:
        proxies = [o for o in outs if o.get("protocol") == "vless"]
        if len(proxies) != 1:
            return profile
        proxy = proxies[0]
        if _matches(proxy, NL, users):
            fi_tag, nl_tag, extra = "service-fi", proxy["tag"], fi
        elif _matches(proxy, DOMAIN, users):
            fi_tag, nl_tag, extra = proxy["tag"], "service-nl", nl
        else:
            return profile
        extra_tag = fi_tag if extra is fi else nl_tag
        if extra_tag in tags:
            return profile
        result["outbounds"].append(dict(deepcopy(extra), tag=extra_tag))
        additions = [dict(type="field", domain=list(GEMINI), outboundTag=fi_tag),
                     dict(type="field", domain=list(YOUTUBE), outboundTag=nl_tag)]
    if numbered:
        # Send both services through the original ticket chooser before local IP exceptions.
        for r in routing["rules"]:
            if "domain:youtube.com" in r.get("domain", []) and not r.get("inboundTag"):
                r["domain"] = [*GEMINI, *YOUTUBE]
    else:
        routing["rules"] = [r for r in routing["rules"] if "domain:youtube.com" not in r.get("domain", [])]
    routing["rules"][insert:insert] = additions
    return result
