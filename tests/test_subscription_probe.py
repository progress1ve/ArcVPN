import json
import pytest
from monitoring import subscription_probe as probe


@pytest.mark.parametrize("reason", ["legacy", "revoked", "limit", "hwid"])
def test_200_notice_is_not_success(reason):
    assert probe.classify(json.dumps([{"meta":{"arcvpnAccessState":reason}}])) == "access_denied"


def test_only_routable_peers_count():
    peer = {"address": "127.0.0.1", "users": [{}]}
    profiles = [{"outbounds":[{"settings":{"vnext":[peer]}}]}]
    assert probe.classify(json.dumps(profiles)) == "no_peers"
    peer["address"] = "node.example"
    assert probe.classify(json.dumps(profiles)) == "profile_ok"


def test_no_alias_never_fetches_a_master_url(monkeypatch):
    monkeypatch.setattr(probe, "existing_alias", lambda: None)
    assert probe.check(True)["outcome"] == "no_active_probe_device"


@pytest.mark.parametrize("alternate", [True, False])
@pytest.mark.parametrize("strip_header", [True, False])
def test_synthetic_route_requires_query_and_header(monkeypatch, alternate, strip_header):
    import subscription_api as api
    from unittest.mock import Mock

    client = api.app.test_client()
    conn = Mock()
    def request(method, url, headers):
        assert method == "GET" and url == "/sub/invalid?hwid=1"
        assert headers["X-Hwid"] == "arcvpn-probe-v1"
        assert not client.get("/sub/invalid", headers=headers).headers.get("X-ArcVPN-Probe")
        if strip_header:
            del headers["X-Hwid"]
        response = client.get(url, headers=headers)
        assert response.status_code == 404
        conn.getresponse.return_value = Mock(status=404, getheader=response.headers.get,
                                             read=lambda _: response.data)
    conn.request.side_effect = request
    monkeypatch.setattr(probe.http.client, "HTTPSConnection", lambda *_a, **_kw: conn)
    monkeypatch.setattr(probe, "existing_alias", lambda: pytest.fail("unexpected alias access"))
    assert probe.check(False, alternate=alternate)["outcome"] == (
        "missing_probe_marker" if strip_header else "route_ok"
    )
