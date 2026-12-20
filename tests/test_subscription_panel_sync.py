import asyncio
from unittest.mock import AsyncMock, Mock

from scripts import sync_remnawave_users as sync


def test_timer_retries_current_expiry_after_outage_or_stale_readback(monkeypatch, tmp_path):
    for suffix in ("PANEL_URL", "API_TOKEN", "SQUAD_UUID"):
        monkeypatch.setenv("REMNAWAVE_" + suffix, "fixture")
    monkeypatch.delenv("REMNAWAVE_SQUAD_INBOUND_UUIDS", raising=False)
    key = dict(id=1, panel_email="fixture", client_uuid="same", expires_at="2030-01-01",
               device_limit=2, telegram_id=101)
    panel = Mock()
    panel.close = AsyncMock()
    panel._request = AsyncMock()
    current = dict(id=5, status="ACTIVE", vlessUuid="same", expireAt="2029-01-01")
    panel.get_user = AsyncMock(side_effect=[
        TimeoutError(), current, current, current, {**current, "expireAt":"2030-02-01T00:00:00Z"},
    ])
    monkeypatch.setattr(sync, "RemnawaveClient", lambda _: panel)
    monkeypatch.setattr(sync, "active_keys", lambda _: [key])
    monkeypatch.setattr(sync, "load_lt_canary", lambda _: None)
    monkeypatch.setattr("monitoring.royale_owner.load", lambda _: None)
    for _ in range(2):
        run = asyncio.run(sync.synchronize(True, tmp_path))
        assert run["errors"] and run["verified"] == 0
    key["expires_at"] = "2030-02-01"
    run = asyncio.run(sync.synchronize(True, tmp_path))
    assert not run["errors"] and run["verified"] == 1
    assert panel._request.await_count == 2
    for call in panel._request.await_args_list:
        assert call.args == ("PATCH", "/api/users")
        assert call.kwargs["json"]["vlessUuid"] == "same"
    assert panel._request.await_args.kwargs["json"]["expireAt"] == sync.iso_expiry(key["expires_at"])
