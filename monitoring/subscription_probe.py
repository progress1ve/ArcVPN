"""Verify the deployed JSON response without creating a device or logging URLs."""
import gzip
import http.client
import json
import sqlite3
import sys
import time
from pathlib import Path

from monitoring.royale_owner import OWNER

DB = Path(__file__).resolve().parents[1] / "database" / "vpn_bot.db"
PRIMARY = "sub.arccnet.space"
RESERVE = "cdn-de.arccnet.space"
ALTERNATE = "arccnet.space"
MAX_BYTES = 2 * 1024 * 1024


def existing_alias():
    # Never use the master link. An active alias follows the read-only device branch.
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("""
            SELECT d.device_sub_id FROM user_devices d
            JOIN users u ON d.user_id=u.id
            JOIN vpn_keys k ON k.id=d.vpn_key_id AND k.user_id=u.id
            WHERE u.telegram_id=? AND COALESCE(d.is_active,1)=1
              AND length(d.device_sub_id)>=20 AND datetime(k.expires_at)>datetime('now')
            ORDER BY COALESCE(d.first_seen_at,d.imported_at), d.id LIMIT 1
        """, (OWNER,)).fetchone()
        return row[0] if row else None


def classify(body):
    profiles = json.loads(body)
    if not isinstance(profiles, list) or not profiles:
        return "invalid"
    for profile in profiles:
        state = (profile.get("meta") or {}).get("arcvpnAccessState")
        if state in {"limit", "revoked", "legacy", "hwid"}:
            return "access_denied"
    for profile in profiles:
        for outbound in profile.get("outbounds", []):
            for peer in outbound.get("settings", {}).get("vnext", []):
                if peer.get("address") not in {None, "", "127.0.0.1", "localhost", "::1"} and peer.get("users"):
                    return "profile_ok"
    return "no_peers"


def check(primary, *, alternate=False):
    host = PRIMARY if primary else (ALTERNATE if alternate else RESERVE)
    result = {"probe": "primary_profile" if primary else ("alternate_route" if alternate else "reserve_route")}
    started = time.monotonic()
    connection = http.client.HTTPSConnection(host, timeout=14 if primary else 6)
    try:
        alias = existing_alias() if primary else "invalid"
        if not alias:
            result["outcome"] = "no_active_probe_device"
            return result
        connection.connect()
        result["tls_ms"] = round((time.monotonic() - started) * 1000)
        # Never forward an owner's access link to the CDN or follow redirects.
        query = "?format=json" if primary else "?hwid=1"
        connection.request("GET", "/sub/" + alias + query, headers={
            "User-Agent": "ArcVPN-Subscription-Probe/1", "Accept-Encoding": "gzip"
        })
        response = connection.getresponse()
        result["http"] = response.status
        result["ttfb_ms"] = round((time.monotonic() - started) * 1000)
        body = response.read(MAX_BYTES + 1)
        result["bytes"] = len(body)
        if len(body) > MAX_BYTES or int(response.getheader("Content-Length", len(body))) != len(body):
            result["outcome"] = "bad_length"
        elif not primary:
            ok = response.status == 404 and body == b"Subscription not available"
            result["outcome"] = "route_ok" if ok else "bad_route"
        elif response.status != 200:
            result["outcome"] = "http_error"
        else:
            if response.getheader("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            result["decoded_bytes"] = len(body)
            result["outcome"] = classify(body)
    except Exception as exc:
        result["outcome"] = type(exc).__name__
    finally:
        connection.close()
        result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return result


if __name__ == "__main__":
    results = [check(True), check(False), check(False, alternate=True)]
    print(json.dumps(results))
    sys.exit(2 if results[0]["outcome"] != "profile_ok" else
             1 if any(r["outcome"] != "route_ok" for r in results[1:]) else 0)
