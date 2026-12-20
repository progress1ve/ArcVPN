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
