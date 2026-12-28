from copy import deepcopy

from monitoring import owner_cdn_flush as trial


def test_private_copy(tmp_path, monkeypatch):
    state = tmp_path / "pilot"
    monkeypatch.setattr(trial, "STATE", state)
    xhttp = dict(path="/api-lt-32768", host="cdn-de.arccnet.space", mode="packet-up",
                 extra=dict(scMaxEachPostBytes=32768))
    stream = dict(network="xhttp", security="tls", xhttpSettings=xhttp)
    profiles = [dict(remarks="original", outbounds=[
        dict(tag="cdn-direct", protocol="vless", streamSettings=stream)
    ])]
    orig = deepcopy(profiles)
    owner = trial.OWNER
    assert trial.apply(profiles, owner, "incy") is profiles
    state.write_text("/invalid")
    assert trial.apply(profiles, owner, "incy") is profiles
    path = "/__arcvpn-nl-origin-" + "0" * 28 + "medium/"
    state.write_text(path)
    assert trial.apply(profiles, owner + 1, "incy") is profiles
    assert trial.apply(profiles, owner, "happ") is profiles
    assert trial.apply([], owner, "incy") == []
    result = trial.apply(profiles, owner, "incy")
    assert len(result) == 2 and result[-1]["remarks"] == trial.NAME
    assert trial.apply(result, owner, "incy") is result
    assert profiles == orig
    assert result[-1]["outbounds"][0]["streamSettings"]["xhttpSettings"]["path"] == path
    xhttp["extra"]["scMaxEachPostBytes"] = 24000
    assert trial.apply(profiles, owner, "incy") is profiles
