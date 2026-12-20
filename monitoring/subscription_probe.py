"""Verify the deployed JSON response without creating a device or logging URLs."""
import gzip
import http.client
import json
import sqlite3
import sys
import time
from pathlib import Path

from monitoring.royale_owner import OWNER
from subscription_profiles import classify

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
        result["phase"] = "connect"
        connection.connect()
        result["tls_ms"] = round((time.monotonic() - started) * 1000)
        result["phase"] = "http"
        # Never forward an owner's access link to the CDN or follow redirects.
        query = "?format=json" if primary else "?hwid=1"
        headers = {"User-Agent": "ArcVPN-Subscription-Probe/1", "Accept-Encoding": "gzip"}
        if not primary:
            headers["X-Hwid"] = "arcvpn-probe-v1"
        connection.request("GET", "/sub/" + alias + query, headers=headers)
        response = connection.getresponse()
        result["http"] = response.status
        result["ttfb_ms"] = round((time.monotonic() - started) * 1000)
        body = response.read(MAX_BYTES + 1)
        result["bytes"] = len(body)
        if len(body) > MAX_BYTES or int(response.getheader("Content-Length", len(body))) != len(body):
            result["outcome"] = "bad_length"
        elif not primary:
            ok = response.status == 404 and body == b"Subscription not available"
            if not ok:
                result["outcome"] = "bad_route"
            elif response.getheader("X-ArcVPN-Probe") != "hwid-v1":
                result["outcome"] = "missing_probe_marker"
            else:
                result["outcome"] = "route_ok"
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
