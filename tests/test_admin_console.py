import pytest

import subscription_api as api
from database import connection
from database.db_admin_audit import append_admin_audit
from database.db_admin_roles import set_admin_role, get_assigned_admin_role
from database.migrations import migration_49, migration_50, migration_52, migration_53


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(connection, "DB_PATH", tmp_path / "admin.sqlite")
    with connection.get_db() as db:
        migration_49(db)
        migration_50(db)
        migration_52(db)
        migration_53(db)
        db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 101)
    monkeypatch.setattr(api, "_admin_cookie_valid", lambda: False)
    monkeypatch.setattr(api.config, "ADMIN_IDS", [101, 202])
    monkeypatch.setattr(api, "_public_tariff_payload", lambda: [{"price_rub": 150}])
    return api.app.test_client()


def test_conditional_roles_and_revocation(client, monkeypatch):
    data = {"telegram_id": 303, "role": "support", "expected_role": None}
    url = "/api/admin/roles"
    assert client.post(url, json=data).status_code == 200
    assert client.post(url, json={**data, "role": "owner"}).status_code == 409
    assert get_assigned_admin_role(303) == "support"
    assert client.post(url, json={**data, "telegram_id": 101}).status_code == 403
    assert client.post(url, json={**data, "telegram_id": 202}).status_code == 403
    assert client.post(url, json={"telegram_id": 202, "role": "viewer"}).status_code == 403
    for target in [True, -3, 10**30, 2.5, None]:
        assert client.post(url, json={**data, "telegram_id": target}).status_code == 400
    assert client.post(url, json={"telegram_id": 303, "revoke": True}).status_code == 400
    assert client.post(url, json={"telegram_id": 303, "revoke": True, "expected_role": "support"}).status_code == 200
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 303)
    assert client.get("/api/admin/access").status_code == 403


def test_audit_window_filters_and_privacy(client):
    for status in ("denied", "success", "failed", "started"):
        append_admin_audit("test.event", status, actor_id="101", target_id="private", metadata={"private": True})
    prefix = "/api/admin/audit?view=page&limit=2"
    page = client.get(prefix).get_json()
    assert page["counts"] == {"denied": 1, "success": 2, "issue": 1}
    second = client.get(prefix + "&before=" + str(page["next"])).get_json()
    assert second["next"] is None and len(second["events"]) == 2
    assert len({r["id"] for r in page["events"] + second["events"]}) == 4
    assert "private" not in repr(page)
    filtered = client.get(prefix + "&status=issue&q=TEST").get_json()
    assert [r["outcome"] for r in filtered["events"]] == ["failed"]
    for params in ("days=0", "before=-1", "status=any", "before=bad"):
        assert client.get(prefix + "&" + params).status_code == 400


@pytest.mark.parametrize("role", ["viewer", "operator", "support", "finance"])
def test_scopes_and_server_checks(client, role):
    set_admin_role(101, role, None)
    assert client.get("/api/admin/settings").status_code == (403 if role == "support" else 200)
    assert client.patch("/api/admin/settings", json={"trial_enabled": False, "expected": True}).status_code == 403
    assert client.post("/api/admin/roles", json={"telegram_id": 303, "role": "owner"}).status_code == 403
    assert client.get("/api/admin/audit?view=page").status_code == (200 if role == "operator" else 403)


def test_settings_are_explicit_and_reversible(client):
    url = "/api/admin/settings"
    assert client.get(url).get_json()["trial_enabled"] is True
    payload = {"trial_enabled": False, "expected": True}
    assert client.patch(url, json={**payload, "unknown": 2}).status_code == 400
    assert client.patch(url, json={**payload, "expected": 1}).status_code == 400
    assert client.patch(url, json=payload).get_json()["trial_enabled"] is False
    assert client.patch(url, json=payload).status_code == 409
    assert client.patch(url, json={"trial_enabled": True, "expected": False}).get_json()["trial_enabled"]
    events = client.get("/api/admin/audit?view=page").get_json()["events"]
    assert [r["action"] for r in events] == ["trial.enable", "trial.disable"]


def test_catalog_panel_origin_and_concurrent_edit(client, monkeypatch):
    monkeypatch.setattr(api, "_CATALOG_CACHE", (0.0, {}))
    headers = {"Origin": "https://panel.arccnet.space"}
    foreign = {"Origin": "https://example.test"}
    path = "/api/admin/subscription-catalog"
    with connection.get_db() as db:
        db.execute("""INSERT INTO subscription_profile_overrides(source_name,display_name,sort_order,enabled,include_in_auto)
            VALUES('archived','Historical',50,0,0)""")
    current = client.get(path).get_json()
    assert current["profiles"]
    data = {"profiles": current["profiles"][:1], "partial": True, "revision": current["revision"]}
    assert client.patch(path, json=data, headers=foreign).status_code == 403
    assert client.patch(path, json=data, headers=headers).status_code == 200
    assert client.patch(path, json=data, headers=headers).status_code == 409
    with connection.get_db() as db:
        assert db.execute("SELECT display_name FROM subscription_profile_overrides WHERE source_name='archived'").fetchone()[0] == 'Historical'
    url = "/api/admin/subscription-balancers"
    assert client.post(url, json={}, headers=foreign).status_code == 403
    assert client.post(url, json={}, headers=headers).status_code == 400
