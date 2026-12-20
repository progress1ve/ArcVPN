import asyncio
from unittest.mock import AsyncMock
import pytest
from database import connection
from database.migrations import run_migrations
from database.db_webapp import register_import_device
from bot.services import device_notifications as notices

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(connection, 'DB_PATH', tmp_path / 'db.sqlite')
    run_migrations()
    with connection.get_db() as c:
        c.execute("INSERT INTO users(id,telegram_id,first_name) VALUES(1,123,'Owner')")
        c.execute("INSERT INTO vpn_keys(id,user_id,tariff_id,sub_id,client_uuid,expires_at) VALUES(1,1,1,'test-sub','test-uuid',datetime('now','+5 days'))")
    return connection

def test_new_device_once_and_reactivation_queues_next_notice(db):
    assert register_import_device('test-sub', 'stable-token', 'android', '', 'Phone')
    register_import_device('test-sub', 'stable-token', 'android', '', 'Phone')
    with db.get_db() as c:
        assert c.execute('SELECT COUNT(*) FROM device_connection_notifications').fetchone()[0] == 1
        c.execute('UPDATE device_connection_notifications SET sent_at=CURRENT_TIMESTAMP')
        c.execute('UPDATE user_devices SET is_active=0')
    register_import_device('test-sub', 'stable-token', 'android', '', 'Phone')
    with db.get_db() as c:
        assert c.execute('SELECT COUNT(*) FROM device_connection_notifications').fetchone()[0] == 2

def test_migration_does_not_backfill_old_devices(db):
    with db.get_db() as c:
        c.execute("INSERT INTO user_devices(user_id,vpn_key_id,device_token_hash,display_name) VALUES(1,1,'old','Old')")
        assert c.execute('SELECT COUNT(*) FROM device_connection_notifications').fetchone()[0] == 0


def test_background_cannot_reactivate_and_explicit_reimport_keeps_alias(db):
    from database.db_webapp import revoke_user_device, resolve_device_subscription
    args = ('test-sub', 'same', 'android', 'Phone', 'Phone')
    alias = register_import_device(*args)
    with db.get_db() as c:
        device_id = c.execute("SELECT id FROM user_devices").fetchone()[0]
    assert revoke_user_device(123, device_id)
    assert register_import_device(*args, explicit_import=False) is None
    assert resolve_device_subscription(alias, 2)["state"] == "revoked"
    assert register_import_device(*args, explicit_import=True) == alias
    assert resolve_device_subscription(alias, 2)["state"] == "allowed"


def test_recovery_links_require_active_owned_slot_and_do_not_register(db, monkeypatch):
    import subscription_api as api
    from types import SimpleNamespace
    from database.db_webapp import revoke_user_device

    client = api.app.test_client()
    alias = register_import_device('test-sub', 'same', 'android', '', 'Phone')
    with db.get_db() as c:
        device_id = c.execute("SELECT id FROM user_devices").fetchone()[0]
    path = f"/api/devices/{device_id}/links"
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: None)
    assert client.get(path).status_code == 401
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 124)
    assert client.get(path).status_code == 404
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 123)
    monkeypatch.setattr(api, "get_active_key_by_subscription_id", lambda _: None)
    assert client.get(path).status_code == 404
    monkeypatch.setattr(api, "get_active_key_by_subscription_id",
                        lambda _: SimpleNamespace(has_available_traffic=True))
    with db.get_db() as c:
        c.execute('UPDATE users SET device_limit=1')
    response = client.get(path)
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
    assert response.json['primary'].endswith('/sub/' + alias + '?format=json')
    assert response.json['reserve'].endswith('/sub/' + alias + '?format=json')
    assert b'test-sub' not in response.data
    with db.get_db() as c:
        assert c.execute("SELECT COUNT(*) FROM user_devices").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM device_connection_notifications").fetchone()[0] == 1
    with monkeypatch.context() as limited:
        limited.setattr(api, "resolve_device_subscription",
                        lambda *_: {"state":"limit", "sub_id":"test-sub"})
        assert client.get(path).status_code == 404
    assert revoke_user_device(123, device_id)
    assert client.get(path).status_code == 404


def test_concurrent_last_slot_and_idempotent_reimport(db):
    from concurrent.futures import ThreadPoolExecutor
    from database.db_webapp import DeviceLimitReached
    args = ('test-sub', 'same', 'android', '', 'Phone')
    alias = register_import_device(*args)

    def attempt(n):
        try:
            return bool(register_import_device('test-sub', str(n), 'android', '', 'Phone',
                                               explicit_import=bool(n % 2)))
        except DeviceLimitReached:
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(attempt, range(10))) == 1
    assert register_import_device(*args) == alias
    with db.get_db() as c:
        assert c.execute('SELECT COUNT(*) FROM user_devices').fetchone()[0] == 2
        assert c.execute('SELECT COUNT(*) FROM device_connection_notifications').fetchone()[0] == 2

@pytest.mark.parametrize('allowed,delivered,expected', [(True,True,'sent'), (False,True,'skipped'), (True,False,'failed')])
def test_delivery_preferences_dedup_and_retry(db, monkeypatch, allowed, delivered, expected):
    register_import_device('test-sub', 'new-token', 'android', '', 'Phone <test>')
    sender = AsyncMock(return_value=delivered)
    monkeypatch.setattr(notices, 'send_to_user', sender)
    monkeypatch.setattr(notices, 'notification_allowed', lambda *_: allowed)
    result = asyncio.run(notices.deliver_device_notifications(object()))
    assert result[expected] == 1
    assert (sender.call_count == 1) == allowed
    if allowed:
        assert 'Phone &lt;test&gt;' in sender.call_args.args[2]
    again = asyncio.run(notices.deliver_device_notifications(object()))
    assert again == {'sent':0, 'skipped':0, 'failed':0}
