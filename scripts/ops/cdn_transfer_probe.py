"""Bounded A/B check of the rendered owner Auto profile. No subscription edits.

Read the rendered profile array over a private pipe, never a URL or a file.
Only existing primary and CDN outbounds are exercised, one at a time.
"""
import argparse
from contextlib import contextmanager
import json
import os
import socket
import subprocess
import sys
import time

DOWNLOAD = 524288
TAIL_SIZES = (29183, 65536)
UPLOAD = 131072
PROBE = "https://sub.arccnet.space:18443/generate_204"
SPEED = "https://speed.cloudflare.com"
TARGETS = {"control": (PROBE, 0), "small": (SPEED + "/__down?bytes=1000", 1000),
           "down": (SPEED + f"/__down?bytes={DOWNLOAD}", DOWNLOAD),
           "up": (SPEED + "/__up", UPLOAD)}
BULK_TARGETS = {**TARGETS, "down": (SPEED + "/__down?bytes=8388608", 8 * 1024**2),
                "up": (SPEED + "/__up", 4 * 1024**2)}


def select_routes(profiles, flat=False):
    """Match the actual selectors, never construct a new CDN identity."""
    auto, = [p for p in profiles if "Автовыбор" in p.get("remarks", "")]
    groups = {b["tag"]: b["selector"] for b in auto["routing"]["balancers"]}
    if groups["lt-first"] != ["nl-primary"]:
        raise ValueError("unexpected primary")
    by_tag = {o["tag"]: o for o in auto["outbounds"]}
    routes = {}
    tags = list(groups["auto-cdn-ping"])
    if "original-cdn-pool" in groups:
        tags.extend(groups["original-cdn-pool"])
    if "reserve-small-ping" in groups:
        # Also measure the emergency path independently of current observations.
        tags.extend(groups["reserve-small-ping"])
    if not 1 <= len(tags) <= 4 or len(set(tags)) != len(tags):
        raise ValueError("unexpected reserve")
    for tag in ["nl-primary", *tags]:
        item = by_tag[tag]
        target, = item["settings"]["vnext"]
        stream = item["streamSettings"]
        primary = tag == "nl-primary"
        allowed = {"nl.arccnet.space"} if primary else {"cdn-de.arccnet.space", "188.72.112.1"}
        expected = ("tcp", "reality") if primary else ("xhttp", "tls")
        if (item["protocol"] != "vless" or target["address"] not in allowed
                or target["port"] != 443 or (stream["network"], stream["security"]) != expected):
            raise ValueError("unexpected transport")
        label = "nl" if primary else "cdn-" + str(int(stream["xhttpSettings"]["extra"]["scMaxEachPostBytes"]))
        if label == "cdn-32768" and stream["xhttpSettings"].get("path") == "/api-lt-flush-32768/":
            label = "cdn-32768-stream"
        if label in routes:
            raise ValueError("ambiguous path")
        if flat:
            user, = target["users"]
            if user.keys() & {"address", "port", "vnext"}:
                raise ValueError("ambiguous VLESS settings")
            item = {**item, "settings": {**user, "address": target["address"], "port": 443}}
        routes[label] = item
    return routes


@contextmanager
def local_proxy(binary, outbound):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = {"log": {"loglevel": "none"}, "inbounds": [
        {"listen": "127.0.0.1", "port": port, "protocol": "socks",
         "settings": {"auth": "noauth", "udp": False}}], "outbounds": [outbound]}
    proc = subprocess.Popen([binary, "run", "-c", "stdin:"], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        with proc.stdin:
            proc.stdin.write(json.dumps(config).encode())
        end = time.monotonic() + 6
        while proc.poll() is None and time.monotonic() < end:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.2):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("proxy unavailable")
        yield port
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def parse_result(kind, rc, output, *, bulk=False, tail_size=None):
    fields = output.strip().split("|")
    if len(fields) != 5:
        return {"ok": False, "error": "metrics", "curl": rc}
    status, first, elapsed, received, confirmed = fields
    expected_status = "204" if kind == "control" else "200"
    size = (BULK_TARGETS if bulk else TARGETS)[kind][1] if tail_size is None else tail_size
    count = confirmed if kind == "up" else received
    ok = rc == 0 and status == expected_status and count == str(size)
    seconds = float(elapsed)
    return {"ok": ok, "http": int(status), "curl": rc, "bytes": int(count) if count.isdigit() else None,
            "first_ms": round(float(first)*1000), "total_ms": round(seconds*1000),
            "mbps": round(8*size/seconds/1e6, 2) if ok and seconds and size else None}


def transfer(port, kind, *, bulk=False, tail_size=None, close=False):
    url, size = (BULK_TARGETS if bulk else TARGETS)[kind]
    limit = 22 if bulk and kind in ("down", "up") else 10
    fmt = "%{http_code}|%{time_starttransfer}|%{time_total}|%{size_download}|%header{cf-meta-upload-bytes}"
    args = ["curl", "-q", "--silent", "--max-time", str(limit), "--output", os.devnull, "--write-out", fmt,
            "--noproxy", "localhost", "--socks5-hostname", f"127.0.0.1:{port}"]
    if tail_size is not None:
        if kind != "down" or tail_size not in TAIL_SIZES or bulk:
            raise ValueError("unexpected tail probe")
        url = SPEED + f"/__down?bytes={tail_size}"
        args.append("--http1.1")
        if close:
            args.extend(["-H", "Connection: close"])
    if kind == "up":
        args += ["-H", "Expect:", "--data-binary", "@-"]
    data = os.urandom(size) if kind == "up" else b""
    try:
        r = subprocess.run([*args, url], input=data, capture_output=True, timeout=limit + 3)
        return parse_result(kind, r.returncode, r.stdout.decode("ascii"), bulk=bulk, tail_size=tail_size)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}


def tail_series(port, rounds):
    """Alternate request order. Keep the same Xray process for every pair."""
    for i in range(rounds):
        for size in TAIL_SIZES:
            for close in ((False, True) if i % 2 == 0 else (True, False)):
                result = transfer(port, "down", tail_size=size, close=close)
                count = result.get("bytes")
                yield {**result, "round": i + 1, "expected": size, "close": close,
                       "missing": size - count if result.get("http") == 200 and count is not None else None}


def verdict(before, current, after):
    def passes(row):
        return (all(row.get(k, {}).get("ok") for k in TARGETS)
                and all(item["ok"] for item in row.get("tail", [])))
    if not passes(before) or not passes(after):
        return "inconclusive_control"
    if not all(k in current for k in TARGETS):
        return "inconclusive_client"
    measurements = [current[k] for k in TARGETS] + current.get("tail", [])
    if any(item.get("error") == "metrics" for item in measurements):
        return "inconclusive_client"
    if passes(current):
        return "complete"
    return "transfer_failed" if current["control"]["ok"] else "path_failed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xray", required=True, help="Local trusted Xray executable")
    parser.add_argument("--tail-rounds", type=int, choices=range(1, 4), default=0,
                        help="Add 1–3 paired rounds per path (four small HTTP/1.1 downloads per round)")
    parser.add_argument("--bulk", action="store_true",
                        help="Measure 8 MiB down and 4 MiB up per path, including both NL controls")
    parser.add_argument("--flat-vless", action="store_true",
                        help="Adapt VLESS for a probe client requiring flat settings (e.g. 26.12.22)")
    options = parser.parse_args()
    routes = select_routes(json.load(sys.stdin), options.flat_vless)
    rows = []
    for label in [*routes, "nl"]:
        try:
            with local_proxy(options.xray, routes[label]) as port:
                row = {kind: transfer(port, kind, bulk=options.bulk) for kind in TARGETS}
                if options.tail_rounds:
                    row["tail"] = list(tail_series(port, options.tail_rounds))
        except (OSError, RuntimeError):
            row = {}
        rows.append(row)
        print(json.dumps({"route": label, "results": row, "flat": options.flat_vless,
                          "bulk": options.bulk}), flush=True)
    results = {label: verdict(rows[0], row, rows[-1])
               for label, row in zip(list(routes)[1:], rows[1:-1])}
    print(json.dumps({"verdict": results}), flush=True)
    return 0 if all(value == "complete" for value in results.values()) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        sys.exit("Invalid or incompatible owner profile. No configuration logged.")
