"""Paired CDN trials. Caller supplies a temporary local SOCKS client and real profiles."""
import copy
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor

from scripts.ops.remote_node_ab import DC, mtproto

# Reproduce the 27 December byte-count test, including sizes around prior stalls.
SIZES = (14300, 16384, 28000, 28500, 29000, 29183, 29500, 29700, 30000,
         30500, 31000, 32000, 64512, 65535, 65536, 524288, 2097152, 8388608,
         28500, 29183, 65536, -131072, -1048576)


def measure(port, size):
    cmd = ["curl", "-sS", "--noproxy", "", "--max-time", "14", "--http1.1",
           "--proxy", f"socks5h://127.0.0.1:{port}", "-o", "/dev/null",
           "-w", "%{http_code} %{size_download} %{size_upload} %{time_total}"]
    data = None
    if size > 0:
        cmd.append(f"https://speed.cloudflare.com/__down?bytes={size}")
    else:
        data = bytes(-size)
        cmd.extend(["-H", "Expect:", "--data-binary", "@-", "https://speed.cloudflare.com/__up"])
    result = subprocess.run(cmd, input=data, capture_output=True, timeout=20)
    code, down, up, seconds = result.stdout.decode().split()
    count = int(down if size > 0 else up)
    return (result.returncode, int(code), count, round(float(seconds), 3),
            result.returncode == 0 and code in ("200", "204") and count == abs(size))


def compare(profiles, client, label, suffix, sizes=SIZES):
    source = next(p for p in profiles if p["remarks"].endswith(suffix))
    tag = "cdn-fast" if label == "A" else "cdn-direct"
    raw = next(o for o in source["outbounds"] if o.get("tag") == tag)
    size = 4096 if label == "A" else 24000
    route = raw["streamSettings"]["xhttpSettings"]["path"]
    assert route == f"/api-lt-test-{size}"

    def trial(modified):
        out = copy.deepcopy(raw)
        if modified:
            out["streamSettings"]["xhttpSettings"]["path"] = f"/api-lt-flush-{size}/"
        profile = {"outbounds": [out], "inbounds": source["inbounds"]}
        results = []
        handshakes = []
        with client(profile) as port:
            for ip in DC.values():
                try:
                    handshakes.append(mtproto(port, ip))
                except (OSError, EOFError, ValueError):
                    handshakes.append(None)
            for length in sizes:
                results.append((length, *measure(port, length)))
        gets = [r for r in results if r[0] > 0 and r[-1]]
        posts = [r for r in results if r[0] < 0 and r[-1]]
        return dict(route=label, stream=modified, gets=len(gets), posts=len(posts),
                    handshake_ms=handshakes, failed=[r[:-1] for r in results if not r[-1]],
                    median_get_s=statistics.median(r[4] for r in gets) if gets else None,
                    samples=results)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(trial, (False, True)))
