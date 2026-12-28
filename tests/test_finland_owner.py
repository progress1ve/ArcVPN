import asyncio
import copy
import json
from unittest.mock import AsyncMock, Mock
from urllib.parse import quote, urlsplit, parse_qs
from uuid import uuid4

import pytest

from monitoring import finland_owner as fi
from scripts import sync_remnawave_users as sync


@pytest.fixture
def trial(tmp_path, monkeypatch):
    state = dict(authorized=True, enabled=True, client_uuid=str(uuid4()),
                 squad_uuid=str(uuid4()), public_key="a"*43, short_id="bc"*8)
    monkeypatch.setattr(fi, "STATE", tmp_path / "trial.json")
    fi.STATE.write_text(json.dumps(state))
    return state


def test_fail_closed_and_separate_sync(trial):
    identity = trial["client_uuid"]
    assert fi.load(fi.OWNER, identity) == trial
    for who, key in [(0, identity), (fi.OWNER, str(uuid4())), (fi.OWNER, None)]:
        assert fi.load(who, key) is fi.load(who, key, sync=True) is None
    for bad in [{"authorized": False}, {"enabled": False}, {"short_id": ""}, {"public_key": None}]:
        fi.STATE.write_text(json.dumps({**trial, **bad}))
        assert fi.load(fi.OWNER, identity) is None
    fi.STATE.write_text("{")
    assert fi.load(fi.OWNER, identity) is None


def test_only_manual_and_no_side_effects(trial):
    peer = dict(address=fi.NL, port=443, users=[dict(id=trial["client_uuid"])])
    out = dict(tag="proxy", protocol="vless", settings=dict(vnext=[peer]),
               streamSettings=dict(network="tcp", security="reality", realitySettings={}))
    src = [dict(remarks="Auto", outbounds=[out]), dict(remarks=fi.PUBLIC_NAME, outbounds=[out])]
    before = copy.deepcopy(src)
    result = fi.apply(src, trial)
    assert result[:2] == before == src and len(result) == 3
    proxy = result[-1]["outbounds"][0]
    assert proxy["settings"]["vnext"][0]["address"] == fi.DOMAIN
    assert proxy["streamSettings"]["realitySettings"]["serverName"] == fi.DOMAIN
    assert fi.apply(result, trial) == result
    peer["users"][0]["id"] = str(uuid4())
    assert fi.apply(src, trial) is src


def test_plain_links_unique_and_identity_bound(trial):
    link = (f"vless://{trial['client_uuid']}@{fi.NL}:443?type=tcp&security=reality"
            f"&flow=xtls-rprx-vision#{quote(fi.PUBLIC_NAME)}")
    src = [link, link]
    result = fi.apply_links(src, trial)
    assert len(result) == 3 and result[::2] == src
    u = urlsplit(result[1])
    assert u.hostname == fi.DOMAIN and u.username == trial["client_uuid"]
    assert parse_qs(u.query)["sni"] == [fi.DOMAIN]
    assert fi.apply_links(result, trial) == result
    assert fi.apply_links(src, dict(trial, client_uuid=str(uuid4()))) is src


def test_timer_keeps_only_owner_authorized(monkeypatch, trial, tmp_path):
    for suffix in ("PANEL_URL", "API_TOKEN", "SQUAD_UUID"):
        monkeypatch.setenv("REMNAWAVE_" + suffix, "fixture")
    monkeypatch.delenv("REMNAWAVE_SQUAD_INBOUND_UUIDS", raising=False)
    fi.STATE.write_text(json.dumps(dict(trial, enabled=False)))
    key = dict(id=1, panel_email="fixture", expires_at="2030-01-01", device_limit=2,
               client_uuid=trial["client_uuid"], telegram_id=fi.OWNER)
    panel = Mock(close=AsyncMock(), _request=AsyncMock(), get_user=AsyncMock(return_value={
        "id": 5, "status": "ACTIVE", "vlessUuid": trial["client_uuid"], "expireAt": sync.iso_expiry(key["expires_at"])}))
    monkeypatch.setattr(sync, "RemnawaveClient", lambda _: panel)
    monkeypatch.setattr(sync, "active_keys", lambda _: [key])
    monkeypatch.setattr(sync, "load_lt_canary", lambda _: None)
    monkeypatch.setattr("monitoring.royale_owner.load", lambda _: None)
    for who, expected in [(fi.OWNER, ["fixture", trial["squad_uuid"]]), (101, ["fixture"])]:
        key["telegram_id"] = who
        assert asyncio.run(sync.synchronize(True, tmp_path))["verified"] == 1
        assert panel._request.await_args.kwargs["json"]["activeInternalSquads"] == expected
