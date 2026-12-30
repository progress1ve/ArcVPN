from copy import deepcopy

from monitoring import cdn_flush as stream


def test_manual_and_balancer_access(tmp_path, monkeypatch):
    preferred = tmp_path / "prefer"
    monkeypatch.setattr(stream, "PREFERRED", preferred)
    state = tmp_path / "enable"
    monkeypatch.setattr(stream, "ENABLED", state)
    xhttp = dict(path="/api-lt-32768", host="cdn-de.arccnet.space", mode="packet-up",
                 extra=dict(scMaxEachPostBytes=32768))
    transport = dict(network="xhttp", security="tls", xhttpSettings=xhttp)
    out = dict(tag="cdn-direct", protocol="vless", streamSettings=transport)
    manual = dict(remarks="original", outbounds=[out])
    profiles = []
    for group, observer in [("auto-cdn-ping", "observatory"), ("balancer_cdn_only", "burstObservatory")]:
        strategy = "leastPing" if observer == "observatory" else "leastLoad"
        parent = dict(tag=group, strategy=dict(type=strategy), selector=["medium", "safe"],
                      fallbackTag="reserve-small-stage")
        profiles.append(dict(outbounds=[dict(out, tag="medium"), dict(tag="safe")],
                             routing=dict(balancers=[parent], rules=[]),
                             **{observer: dict(subjectSelector=["medium", "safe", "small"])}))
    profiles.append(manual)
    orig = deepcopy(profiles)
    assert stream.apply(profiles) is profiles
    state.touch()
    assert stream.apply(profiles[:-1]) == orig[:-1]
    result = stream.apply(profiles)
    assert len(result) == 4 and result[-1]["remarks"] == stream.NAME
    assert stream.apply(result) is result
    assert profiles == orig and result[2] == manual
    for p, observer in zip(result, ["observatory", "burstObservatory"]):
        assert p["routing"]["balancers"][0]["selector"] == ["medium", "safe", stream.TAG]
        assert p[observer]["subjectSelector"] == ["medium", "safe", "small", stream.TAG]
        assert p["outbounds"][-1] == dict(result[-1]["outbounds"][0], tag=stream.TAG)
    assert result[-1]["outbounds"][0]["streamSettings"]["xhttpSettings"]["path"] == stream.PATH
    preferred.touch()
    ordered = stream.apply(profiles)
    for now, old in zip(ordered[:2], orig):
        primary, pool = now["routing"]["balancers"]
        assert primary["selector"] == [stream.TAG]
        assert primary["fallbackTag"] == now["outbounds"][-1]["tag"]
        assert pool == dict(old["routing"]["balancers"][0], tag="original-cdn-pool")
        assert now["routing"]["rules"][0]["balancerTag"] == pool["tag"]
        assert now["routing"]["rules"][0]["inboundTag"] == [now["outbounds"][-1]["settings"]["inboundTag"]]
    assert profiles == orig
    profiles[0]["observatory"]["subjectSelector"] = []
    assert stream.apply(profiles)[0] == profiles[0]
    xhttp["extra"]["scMaxEachPostBytes"] = 24000
    assert stream.apply(profiles) is profiles


def test_stream_reserves_are_independent_and_preserve_catalog(tmp_path, monkeypatch):
    from monitoring.lte_operator_worker import monitored_target

    marker = tmp_path / "cdn-flush.enabled"
    monkeypatch.setattr(stream, "ENABLED", marker)
    marker.touch()

    def outbound(size, address):
        x = dict(path=f"/api-lt-test-{size}", host=stream.HOST, mode="packet-up",
                 extra=dict(scMaxEachPostBytes=size, uplinkHTTPMethod="GET"))
        return dict(tag="cdn-direct", protocol="vless",
                    settings=dict(vnext=[dict(address=address, port=443, users=[{"id": "test"}])]),
                    streamSettings=dict(network="xhttp", security="tls",
                                        tlsSettings=dict(serverName=stream.HOST), xhttpSettings=x))

    routes = list(stream.ROUTES)
    a, b, c = [outbound(*k) for k in routes]
    original = [dict(outbounds=[a, b], routing={"balancers": [{"tag": "unchanged"}]}),
                dict(outbounds=[b]), dict(outbounds=[c]), dict(outbounds=[{"protocol": "freedom"}])]
    before = deepcopy(original)
    assert stream.apply(original) is original
    for route, label in stream.ROUTES.items():
        switch = tmp_path / f"cdn-flush-{label}.enabled"
        switch.touch()
        result = stream.apply(original)
        expected = deepcopy(original)
        for profile in expected:
            for o in profile["outbounds"]:
                if o == outbound(*route):
                    o["streamSettings"]["xhttpSettings"]["path"] = f"/api-lt-flush-{route[0]}/"
        assert result == expected and original == before
        assert stream.apply(result) is result
        assert ("flush" in monitored_target()) == (label == "24000-edge1")
        switch.unlink()
        assert stream.apply(original) is original
    assert "flush" not in monitored_target()


def test_stream_declines_unrelated_or_incomplete_outbounds():
    a = dict(tag="cdn-fast", protocol="vless",
             settings=dict(vnext=[dict(address=stream.HOST, port=443)]),
             streamSettings=dict(network="xhttp", security="tls",
                                 tlsSettings=dict(serverName=stream.HOST),
                                 xhttpSettings=dict(host=stream.HOST, mode="packet-up",
                                                    path="/api-lt-test-4096",
                                                    extra={"scMaxEachPostBytes": 4096})))
    routes = set(stream.ROUTES)
    for change in ({"mode": "stream-up"}, {"host": "other.invalid"}, {"extra": {}},
                   {"path": "/api-lt-32768"}, {"extra": {"scMaxEachPostBytes": 24000}}):
        item = deepcopy(a)
        item["streamSettings"]["xhttpSettings"].update(change)
        profiles = [{"outbounds": [item]}]
        assert stream.upgrade_reserves(profiles, routes) is profiles
    a["streamSettings"]["tlsSettings"]["serverName"] = "other.invalid"
    profiles = [{"outbounds": [a]}]
    assert stream.upgrade_reserves(profiles, routes) is profiles
