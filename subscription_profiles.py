"""Content check shared by the client gateway and the external HTTP probe."""
import json


def classify(body):
    try:
        profiles = json.loads(body)
        if not isinstance(profiles, list) or not profiles:
            return "invalid"
        for profile in profiles:
            state = (profile.get("meta") or {}).get("arcvpnAccessState")
            if state in {"limit", "revoked", "legacy", "hwid"}:
                return "access_denied"
        local = {None, "", "127.0.0.1", "localhost", "::1", "0.0.0.0", "::"}
        for profile in profiles:
            for outbound in profile.get("outbounds", []):
                settings = outbound.get("settings") or {}
                for peer in settings.get("vnext", []):
                    if peer.get("address") not in local and peer.get("users"):
                        return "profile_ok"
                if outbound.get("protocol") == "hysteria" and settings.get("address") not in local:
                    return "profile_ok"
        return "no_peers"
    except (ValueError, TypeError, AttributeError):
        return "invalid"
