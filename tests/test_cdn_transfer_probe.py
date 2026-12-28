import unittest
from unittest.mock import patch

from scripts.ops.cdn_transfer_probe import parse_result, verdict, select_routes, tail_series, transfer, TARGETS


def ok():
    return {test: {"ok": True} for test in TARGETS}


def sample():
    def outbound(tag, primary):
        return {"tag": tag, "protocol": "vless",
                "settings": {"vnext": [{"port": 443, "address":
                    "nl.arccnet.space" if primary else "cdn-de.arccnet.space"}]},
                "streamSettings": {"network": "tcp" if primary else "xhttp",
                                   "security": "reality" if primary else "tls",
                                   "xhttpSettings": {"extra": {"scMaxEachPostBytes": 4096}}}}
    return [{"remarks": "Автовыбор", "routing": {"balancers": [
        {"tag": "lt-first", "selector": ["nl-primary"]},
        {"tag": "auto-cdn-ping", "selector": ["auto-cdn-1"]}]},
        "outbounds": [outbound("nl-primary", True), outbound("auto-cdn-1", False)]}]


class TestTransfer(unittest.TestCase):
    @patch("scripts.ops.cdn_transfer_probe.subprocess.run")
    def test_tail_pairs_alternate_and_report_incomplete_body(self, run):
        run.return_value.returncode = 28
        run.return_value.stdout = b"200|.2|10|27936|"
        rows = list(tail_series(10808, 2))
        self.assertEqual([r["close"] for r in rows], [False, True] * 2 + [True, False] * 2)
        self.assertEqual([r["expected"] for r in rows], [29183, 29183, 65536, 65536] * 2)
        self.assertEqual(rows[0]["missing"], 1247)
        for call, row in zip(run.call_args_list, rows):
            args = call.args[0]
            self.assertIn("--http1.1", args)
            self.assertEqual("Connection: close" in args, row["close"])
            self.assertTrue(args[-1].endswith("bytes=" + str(row["expected"])))
        failed = dict(ok(), tail=rows)
        self.assertEqual(verdict(ok(), failed, ok()), "transfer_failed")
        self.assertEqual(verdict(failed, ok(), ok()), "inconclusive_control")
        self.assertEqual(verdict(ok(), ok(), failed), "inconclusive_control")

    @patch("scripts.ops.cdn_transfer_probe.subprocess.run")
    def test_tail_metrics_and_complete_pair(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = b""
        row = dict(ok(), tail=list(tail_series(10808, 1)))
        self.assertEqual(verdict(ok(), row, ok()), "inconclusive_client")
        self.assertIsNone(row["tail"][0]["missing"])
        run.return_value.stdout = b"200|.2|.3|29183|"
        first = next(tail_series(10808, 1))
        self.assertTrue(first["ok"])
        self.assertEqual(first["missing"], 0)
        self.assertEqual(verdict(ok(), dict(ok(), tail=[first]), ok()), "complete")
        with self.assertRaises(ValueError):
            transfer(10808, "down", tail_size=1)

    def test_bulk_requires_full_size_in_both_directions(self):
        for kind, body in (("down", "8388608|"), ("up", "0|4194304")):
            metrics = "200|.2|2|" + body
            self.assertTrue(parse_result(kind, 0, metrics, bulk=True)["ok"])
            self.assertFalse(parse_result(kind, 0, metrics)["ok"])
            self.assertFalse(parse_result(kind, 28, metrics, bulk=True)["ok"])
        self.assertFalse(parse_result("down", 0, "200|.2|2|8388607|", bulk=True)["ok"])
        self.assertFalse(parse_result("up", 0, "200|.2|2|0|131072", bulk=True)["ok"])

    @patch("scripts.ops.cdn_transfer_probe.subprocess.run")
    def test_bulk_curl_uses_extended_timeout_and_preserves_default(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = b"200|.2|2|0|4194304"
        self.assertTrue(transfer(1234, "up", bulk=True)["ok"])
        self.assertEqual(len(run.call_args.kwargs["input"]), 4194304)
        self.assertEqual(run.call_args.kwargs["timeout"], 25)
        run.return_value.stdout = b"200|.2|2|8388608|"
        self.assertTrue(transfer(1234, "down", bulk=True)["ok"])
        self.assertTrue(run.call_args.args[0][-1].endswith("bytes=8388608"))
        run.return_value.stdout = b"200|.2|2|524288|"
        self.assertTrue(transfer(1234, "down")["ok"])
        self.assertEqual(run.call_args.kwargs["timeout"], 13)

    def test_flat_conversion_does_not_change_source_or_transport(self):
        source = sample()
        for item in source[0]["outbounds"]:
            item["settings"]["vnext"][0]["users"] = [{"id": "test", "encryption": "none"}]
        result = select_routes(source, flat=True)
        self.assertIn("vnext", source[0]["outbounds"][0]["settings"])
        self.assertEqual(result["cdn-4096"]["settings"], {
            "id": "test", "encryption": "none", "port": 443, "address": "cdn-de.arccnet.space"})
        self.assertEqual(result["nl"]["streamSettings"], source[0]["outbounds"][0]["streamSettings"])

    def test_select_only_authorized(self):
        profiles = sample()
        self.assertEqual(list(select_routes(profiles)), ["nl", "cdn-4096"])
        profiles[0]["routing"]["balancers"].pop()
        with self.assertRaises(KeyError):
            select_routes(profiles)

    def test_reject_other_endpoint(self):
        profiles = sample()
        profiles[0]["outbounds"][1]["settings"]["vnext"][0]["address"] = "invalid.example"
        with self.assertRaises(ValueError):
            select_routes(profiles)

    def test_small_response_not_enough(self):
        partial = ok()
        partial["down"] = parse_result("down", 28, "200|.2|10|50000|")
        self.assertIsNone(partial["down"]["mbps"])
        self.assertEqual(verdict(ok(), partial, ok()), "transfer_failed")
        self.assertFalse(parse_result("down", 0, "200|.2|1|50000|")["ok"])
        self.assertTrue(parse_result("down", 0, "200|.2|1|524288|")["ok"])

    def test_must_confirm_upload(self):
        for v in ("200|.1|.2|0|", "200|.1|.2|0|10", "503|.1|.2|0|131072", ""):
            self.assertFalse(parse_result("up", 0, v)["ok"])
        self.assertTrue(parse_result("up", 0, "200|.1|.2|0|131072")["ok"])

    def test_failed_controls_are_inconclusive(self):
        self.assertEqual(verdict({}, ok(), ok()), "inconclusive_control")
        self.assertEqual(verdict(ok(), ok(), {}), "inconclusive_control")
        self.assertEqual(verdict(ok(), {}, ok()), "inconclusive_client")
        self.assertEqual(verdict(ok(), ok(), ok()), "complete")
        self.assertFalse(parse_result("control", 0, "200|.1|.2|0|")["ok"])


def test_distinguish_stream_and_legacy_32768():
    from copy import deepcopy
    p = sample()[0]
    p["routing"]["balancers"][1]["selector"] = ["stream"]
    p["routing"]["balancers"].append({"tag": "original-cdn-pool", "selector": ["auto-cdn-1"]})
    old = p["outbounds"][1]
    old["streamSettings"]["xhttpSettings"]["extra"]["scMaxEachPostBytes"] = 32768
    new = deepcopy(old)
    new["tag"] = "stream"
    new["streamSettings"]["xhttpSettings"]["path"] = "/api-lt-flush-32768/"
    p["outbounds"].append(new)
    assert set(select_routes([p])) == {"nl", "cdn-32768", "cdn-32768-stream"}
