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


def _catalog(trial):
    peer = dict(address=fi.NL, port=443, users=[dict(id=trial["client_uuid"])])
    out = dict(tag="proxy", protocol="vless", settings=dict(vnext=[peer]),
               streamSettings=dict(network="tcp", security="reality", realitySettings={}))
    src = [dict(remarks=fi.PUBLIC_NAME, outbounds=[out])]
    for name in [fi.AUTO, *sorted(fi.NUMBERED), "🇪🇺 Обход глушилок #6",
                 "🇷🇺 Ютуб без рекламы", "🇪🇺 Лучший обход"]:
        auto = name == fi.AUTO or "Ютуб" in name
        tag = "nl-primary" if auto else "proxy-main-1"
        stage = "auto-cdn-stage" if auto else "cdn-stage"
        group = dict(tag="lt-first" if auto else "weighted-preferred-0",
                     selector=[tag], strategy={"type": "leastPing"}, fallbackTag=stage)
        p = dict(remarks=name, routing=dict(balancers=[group]),
                 outbounds=[dict(out, tag=tag), dict(tag=stage, protocol="loopback")])
        p["observatory" if auto else "burstObservatory"] = {
            "subjectSelector": [tag if auto else "proxy-main", "cdn-fast"]}
        src.append(p)
    return src + [dict(remarks=fi.STREAM_NAME)]


def test_direct_pool_rollback_and_visibility_are_independent(trial):
    src = _catalog(trial)
    original = copy.deepcopy(src)
    manual = fi.apply(src, trial)
    assert manual[-1]["remarks"] == fi.STREAM_NAME
    assert fi.apply(src, None) is src
    assert fi.apply(src, dict(trial, hide_manual_stream=True)) == manual[:-1]
    enabled = dict(trial, balance_direct=True, hide_manual_stream=True)
    after = fi.apply(src, enabled)
    assert len(after) == len(manual)-1
    assert fi.apply(after, enabled) == after
    assert fi.apply(src, dict(trial, balance_direct=True)) == after + [manual[-1]]
    for before, current in zip(manual, after):
        if before["remarks"] not in fi.NUMBERED | {fi.AUTO}:
            assert current == before
            continue
        restored = copy.deepcopy(current)
        candidate = restored["outbounds"].pop()
        assert candidate["settings"]["vnext"][0]["address"] == fi.DOMAIN
        assert candidate["tag"] == fi.FI_TAG
        assert restored["routing"]["balancers"][0]["selector"].pop() == fi.FI_TAG
        observer = restored.get("observatory") or restored["burstObservatory"]
        assert observer["subjectSelector"].pop() == fi.FI_TAG
        assert restored == before
    assert src == original


def test_unknown_topology_or_different_identity_stays_untouched(trial):
    src = _catalog(trial)
    src[1]["routing"]["balancers"][0]["fallbackTag"] = "other"
    src[2].pop("burstObservatory")
    src[3]["outbounds"].append({"tag": fi.FI_TAG})
    src[4] = copy.deepcopy(src[4])
    src[4]["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"] = str(uuid4())
    assert fi.apply(src, dict(trial, balance_direct=True)) == fi.apply(src, trial)


def test_pilot_membership_and_independent_rollback(trial):
    a, b = str(uuid4()), str(uuid4())
    owner = dict(trial, balance_direct=True, hide_manual_stream=True)
    fi.STATE.write_text(json.dumps(owner))
    path = fi.STATE.with_name("fi-turtle-pilot.json")
    pilot = dict(members={"101": a, "102": b}, enabled=False, balance_direct=False)
    path.write_text(json.dumps(pilot))
    assert fi.load(101, a) is None
    assert fi.load(101, a, sync=True)["squad_uuid"] == trial["squad_uuid"]
    for who, identity in [(101, b), (102, a), (103, a), (fi.OWNER, a), ("101", a)]:
        assert fi.load(who, identity) is fi.load(who, identity, sync=True) is None
    pilot["enabled"] = True
    path.write_text(json.dumps(pilot))
    src = _catalog(dict(trial, client_uuid=a))
    manual = fi.apply(src, fi.load(101, a))
    assert len(manual) == len(src) + 1 and manual[1]["remarks"] == fi.NAME
    assert manual[2:] == src[1:]
    link = f"vless://{a}@{fi.NL}:443?type=tcp&security=reality#{quote(fi.PUBLIC_NAME)}"
    assert len(fi.apply_links([link], fi.load(101, a))) == 2
    assert fi.apply_links([link], fi.load(102, b)) == [link]
    pilot["balance_direct"] = True
    path.write_text(json.dumps(pilot))
    balanced = fi.apply(src, fi.load(101, a))
    assert {p["remarks"] for p, q in zip(balanced, manual) if p != q} == fi.NUMBERED | {fi.AUTO}
    assert balanced[-1]["remarks"] == fi.STREAM_NAME
    del pilot["members"]["101"]
    path.write_text(json.dumps(pilot))
    assert fi.load(101, a) is fi.load(101, a, sync=True) is None
    assert fi.load(102, b)["client_uuid"] == b
    assert fi.load(fi.OWNER, trial["client_uuid"]) == owner


def test_pilot_rejects_bad_state_and_owner_key(trial):
    path = fi.STATE.with_name("fi-turtle-pilot.json")
    identity = trial["client_uuid"]
    for raw in ["{", "null", "[]", '{"members":[]}', json.dumps(
            dict(enabled=True, members={"101": identity}))]:
        path.write_text(raw)
        assert fi.load(101, identity) is fi.load(101, identity, sync=True) is None
        assert fi.load(fi.OWNER, identity) == trial
    a = str(uuid4())
    path.write_text(json.dumps(dict(enabled=True, members={"101": a})))
    fi.STATE.write_text(json.dumps(dict(trial, authorized=False)))
    assert fi.load(101, a) is fi.load(101, a, sync=True) is None


def test_timer_keeps_only_authorized_pairs(monkeypatch, trial, tmp_path):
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
    key["client_uuid"] = str(uuid4())
    panel.get_user.return_value["vlessUuid"] = key["client_uuid"]
    path = fi.STATE.with_name("fi-turtle-pilot.json")
    for members, expected in [({"101": key["client_uuid"]}, ["fixture", trial["squad_uuid"]]),
                              ({}, ["fixture"])]:
        path.write_text(json.dumps(dict(members=members, enabled=False)))
        assert asyncio.run(sync.synchronize(True, tmp_path))["verified"] == 1
        assert panel._request.await_args.kwargs["json"]["activeInternalSquads"] == expected

    switch = fi.STATE.with_name("fi-turtle-release.json")
    switch.write_text(json.dumps(dict(authorize_all=True, enabled=False)))
    assert asyncio.run(sync.synchronize(True, tmp_path))["errors"]
    assert fi.load(101, key["client_uuid"]) is None
    panel.get_user.return_value.update(telegramId=101, activeInternalSquads=[
        {"uuid": "fixture"}, {"uuid": trial["squad_uuid"]}])
    assert not asyncio.run(sync.synchronize(True, tmp_path))["errors"]
    assert fi.load(101, key["client_uuid"]) is None
    switch.write_text(json.dumps(dict(authorize_all=True, enabled=True)))
    assert fi.load(101, key["client_uuid"])["service_routes"]
    assert fi.load(102, key["client_uuid"]) is None
    assert fi.load(101, str(uuid4())) is None
    assert fi.load(101, trial["client_uuid"]) is None
    assert fi.load(fi.OWNER, trial["client_uuid"]) is None
    switch.unlink()
    assert fi.load(101, key["client_uuid"]) is None


def test_split_routes_and_cdn_reentry(trial):
    from monitoring.service_routes import GEMINI, YOUTUBE
    src = _catalog(trial)
    youtube = dict(type="field", domain=["domain:youtube.com"], outboundTag="proxy")
    src[0]["routing"] = {"rules": [youtube]}
    for p in src[:5]:
        p["outbounds"][0]["streamSettings"]["realitySettings"]["serverName"] = fi.NL
    src[1]["routing"]["rules"] = [dict(inboundTag=["auto-cdn-reserve"], balancerTag="cdn"), youtube]
    for p in src[2:5]:
        p["routing"]["rules"] = [
            dict(inboundTag=["cdn-stage"], balancerTag="cdn"),
            dict(inboundTag=["weighted-preferred-0"], balancerTag="weighted-preferred-0"),
            dict(youtube, balancerTag="balancer_main")]
    for p in src[5:8]:
        p["outbounds"][0] = copy.deepcopy(p["outbounds"][0])
        p["outbounds"][0]["settings"]["vnext"][0]["address"] = "cdn.invalid"
        p["routing"]["rules"] = [youtube]
    before = copy.deepcopy(src)
    enabled = dict(trial, service_routes=True, balance_direct=True)
    result = fi.apply(src, enabled)
    assert src == before and fi.apply(result, enabled) == result
    assert result[6:] == before[5:]
    for profile in result[:2]:
        by_tag = {o["tag"]: o["settings"]["vnext"][0]["address"] for o in profile["outbounds"]}
        a, b = profile["routing"]["rules"]
        assert by_tag[a["outboundTag"]] == fi.DOMAIN and a["domain"] == list(GEMINI)
        assert by_tag[b["outboundTag"]] == fi.NL and b["domain"] == list(YOUTUBE)
    for i, p in enumerate(result[2:6]):
        rules = p["routing"]["rules"]
        assert rules[0] == before[i+1]["routing"]["rules"][0]
        assert [r["balancerTag"] for r in rules[1:3]] == ["gemini-fi", "youtube-nl"]
        groups = p["routing"]["balancers"]
        assert [g["selector"] for g in groups[-2:]] == [[fi.FI_TAG], [groups[0]["selector"][0]]]
        assert all(g["fallbackTag"] == groups[0]["fallbackTag"] for g in groups[-2:])
        if i:
            assert all(r["inboundTag"] == ["weighted-preferred-0"] for r in rules[1:3])
            assert rules[-1]["balancerTag"] == "balancer_main"
            assert rules[-1]["domain"] == [*GEMINI, *YOUTUBE]
    assert not set(GEMINI + YOUTUBE).intersection({"domain:google.com", "domain:googleapis.com"})
    assert "domain:youtubei.googleapis.com" in YOUTUBE
    assert "domain:generativelanguage.googleapis.com" in GEMINI
    no_lte = dict(src[0], remarks=fi.AUTO)
    auto = fi.apply([no_lte, src[0]], enabled)[0]
    assert auto["routing"]["rules"][0]["outboundTag"] == "service-fi"
    assert "balancers" not in auto["routing"]
    assert auto["outbounds"][0] == no_lte["outbounds"][0]
