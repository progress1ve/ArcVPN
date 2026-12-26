import asyncio
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

import subscription_api as api
from bot.services import vpn_api
import database.requests as database_requests


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(api.app.config, "TESTING", True)
    return api.app.test_client()


@pytest.fixture
def subscription_db(monkeypatch):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, is_banned INTEGER DEFAULT 0);
        CREATE TABLE vpn_keys (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at TEXT NOT NULL,
            panel_disabled_at TEXT,
            sub_id TEXT
        );
        CREATE TABLE user_devices (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            is_active INTEGER,
            revoked_at TEXT,
            device_sub_id TEXT
        );
        INSERT INTO users (id,telegram_id) VALUES (1, 700001);
        INSERT INTO vpn_keys VALUES (10, 1, datetime('now', '+30 days'), NULL, 'stable');
        """
    )

    @contextmanager
    def fake_get_db():
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    monkeypatch.setattr(api, "get_db", fake_get_db)
    monkeypatch.setattr("database.db_webapp.get_lte_identity_by_id", lambda _: {})
    yield connection
    connection.close()


def authorize(monkeypatch, role="operator"):
    monkeypatch.setattr(api, "_admin_access_context", lambda: {"actor_id": "qa", "role": role})
    monkeypatch.setattr(api, "append_admin_audit", Mock())


def run_coro(coro, timeout=None):
    return asyncio.run(coro)


def test_disable_persists_and_requires_verified_panel_revoke(
    client, subscription_db, monkeypatch
):
    authorize(monkeypatch)
    audit = Mock()
    calls = []

    async def disable(key_id):
        calls.append(key_id)
        return True

    monkeypatch.setattr(api, "append_admin_audit", audit)
    monkeypatch.setattr(api, "disable_key_on_panel", disable)
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", run_coro)

    response = client.patch(
        "/api/admin/users/700001/subscription", json={"action": "disable"}
    )

    assert response.status_code == 200
    assert calls == [10]
    row = subscription_db.execute(
        "SELECT expires_at,panel_disabled_at,sub_id FROM vpn_keys WHERE id=10"
    ).fetchone()
    assert row["panel_disabled_at"] is not None
    assert row["sub_id"] == "stable"
    assert audit.call_args.args[:2] == ("subscription.manage", "success")


def test_panel_revoke_failure_is_visible_and_retryable(
    client, subscription_db, monkeypatch
):
    authorize(monkeypatch)
    audit = Mock()

    async def disable(_key_id):
        return False

    monkeypatch.setattr(api, "append_admin_audit", audit)
    monkeypatch.setattr(api, "disable_key_on_panel", disable)
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", run_coro)

    response = client.patch(
        "/api/admin/users/700001/subscription", json={"action": "disable"}
    )

    assert response.status_code == 502
    assert response.get_json()["error"] == "panel_sync_failed"
    assert subscription_db.execute(
        "SELECT panel_disabled_at FROM vpn_keys WHERE id=10"
    ).fetchone()[0] is not None
    assert audit.call_args.args[:2] == ("subscription.manage", "panel_sync_failed")


def test_activation_is_pushed_to_panel(client, subscription_db, monkeypatch):
    authorize(monkeypatch)
    pushed = []

    async def push(key_id):
        pushed.append(key_id)
        return True

    monkeypatch.setattr(api, "append_admin_audit", Mock())
    monkeypatch.setattr(api, "push_key_to_panel", push)
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", run_coro)

    response = client.patch(
        "/api/admin/users/700001/subscription",
        json={"action": "activate_days", "days": 14},
    )

    assert response.status_code == 200
    assert pushed == [10]


TERM_URL = "/api/admin/users/700001/subscription"


@pytest.fixture
def pushes(subscription_db, monkeypatch):
    authorize(monkeypatch)
    sent = []

    async def push(key_id):
        row = subscription_db.execute("SELECT expires_at FROM vpn_keys WHERE id=?", (key_id,)).fetchone()
        sent.append(row[0])
        return True

    monkeypatch.setattr(api, "push_key_to_panel", push)
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", run_coro)
    return sent


def term_payload(db, days):
    expiry = db.execute("SELECT expires_at FROM vpn_keys").fetchone()[0]
    return dict(action="adjust_days", days=days, expected_key_id=10, expected_expires_at=expiry)


def test_lapsed_subscription_credits_full_period_from_now(client, subscription_db, pushes):
    subscription_db.execute("UPDATE vpn_keys SET expires_at=datetime('now','-110 days')")
    payload = term_payload(subscription_db, 30)
    before = datetime.now(timezone.utc).replace(microsecond=0)
    response = client.patch(TERM_URL, json=payload)
    assert response.status_code == 200 and response.json["active"]
    target = datetime.fromisoformat(response.json["expires_at"]).replace(tzinfo=timezone.utc)
    assert before <= target - timedelta(days=30) <= datetime.now(timezone.utc)
    assert pushes == [response.json["expires_at"]]
    assert client.patch(TERM_URL, json=payload).status_code == 409
    assert len(pushes) == 1


@pytest.mark.parametrize("days", [30, -7, 1, 1095])
def test_adjust_relative_to_existing_expiry(client, subscription_db, pushes, days):
    payload = term_payload(subscription_db, days)
    expected = datetime.fromisoformat(payload["expected_expires_at"]) + timedelta(days=days)
    response = client.patch(TERM_URL, json=payload)
    assert response.status_code == 200
    assert pushes == [str(expected)]
    assert subscription_db.execute("SELECT sub_id FROM vpn_keys").fetchone()[0] == "stable"


@pytest.mark.parametrize("days", [-30, -1095, -1096, 1096, 0, 1.5, True, None])
def test_no_invalid_or_past_expiration(client, subscription_db, pushes, days):
    payload = term_payload(subscription_db, days)
    response = client.patch(TERM_URL, json=payload)
    assert response.status_code in {400, 409}
    assert term_payload(subscription_db, days) == payload
    assert not pushes


def test_partial_sync_retries_the_saved_expiry_only(client, subscription_db, pushes, monkeypatch):
    payload = term_payload(subscription_db, 30)
    original = api.push_key_to_panel

    async def unavailable(key_id):
        return False

    monkeypatch.setattr(api, "push_key_to_panel", unavailable)
    response = client.patch(TERM_URL, json=payload)
    assert response.status_code == 502 and response.json["term_saved"] is True
    saved = response.json["expires_at"]
    assert saved == term_payload(subscription_db, 30)["expected_expires_at"]
    monkeypatch.setattr(api, "push_key_to_panel", original)
    assert client.patch(TERM_URL, json=payload).status_code == 409
    assert client.patch(TERM_URL, json={"action": "sync_term"}).status_code == 409
    sync = dict(action="sync_term", expected_key_id=10, expected_expires_at=saved)
    assert client.patch(TERM_URL, json=sync).status_code == 200
    assert pushes == [saved]


def test_admin_term_respects_disabled_banned_and_stale(client, subscription_db, pushes):
    payload = term_payload(subscription_db, 5)
    assert client.patch(TERM_URL, json={**payload, "expected_key_id": 11}).status_code == 409
    subscription_db.execute("UPDATE users SET is_banned=1")
    assert client.patch(TERM_URL, json=payload).json["error"] == "user_banned"
    subscription_db.execute("UPDATE users SET is_banned=0")
    subscription_db.execute("UPDATE vpn_keys SET panel_disabled_at=datetime('now')")
    assert client.patch(TERM_URL, json=payload).json["error"] == "subscription_disabled"
    assert not pushes
    response = client.patch(TERM_URL, json={**payload, "action": "activate_days"})
    assert response.status_code == 200 and response.json["active"]
    assert subscription_db.execute("SELECT panel_disabled_at FROM vpn_keys").fetchone()[0] is None


def test_viewer_cannot_mutate_subscription(client, monkeypatch):
    authorize(monkeypatch, "viewer")
    response = client.patch(
        "/api/admin/users/700001/subscription", json={"action": "disable"}
    )
    assert response.status_code == 403


class FakeRemnawaveClient:
    def __init__(self):
        self.updated = None
        self.reads = 0

    async def get_user(self, _email):
        self.reads += 1
        return {"id": "remote", "status": "ACTIVE" if self.reads == 1 else "DISABLED"}

    async def update_client_full(self, **payload):
        self.updated = payload
        return True


def remnawave_key(expires_at):
    return {
        "id": 10,
        "server_id": 3,
        "server_active": 1,
        "server_name": "Remnawave",
        "panel_type": "remnawave",
        "panel_write_mode": "production",
        "panel_email": "user@example.com",
        "panel_inbound_id": 42,
        "client_uuid": "fixed-user-uuid",
        "expires_at": expires_at,
        "traffic_limit": 1024,
        "device_limit": 4,
    }


def test_remnawave_disable_updates_and_verifies_authoritative_status(monkeypatch):
    client = FakeRemnawaveClient()
    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(database_requests, "get_vpn_key_by_id", lambda _key_id: remnawave_key(expired))
    monkeypatch.setattr(vpn_api, "get_client_from_server_data", lambda _server: client)

    assert asyncio.run(vpn_api.disable_key_on_panel(10)) is True
    assert client.updated["enable"] is False
    assert client.updated["client_uuid"] == "fixed-user-uuid"
    assert client.updated["limit_ip"] == 4


def test_push_key_derives_active_state_and_device_limit(monkeypatch):
    class PushClient:
        updated = None

        async def update_client_full(self, **payload):
            self.updated = payload
            return True

    client = PushClient()
    future = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    monkeypatch.setattr("bot.services.remnawave_stats.remnawave_authority_config", lambda: {})
    monkeypatch.setattr(database_requests, "get_vpn_key_by_id", lambda _key_id: remnawave_key(future))
    monkeypatch.setattr(vpn_api, "get_client_from_server_data", lambda _server: client)

    assert asyncio.run(vpn_api.push_key_to_panel(10)) is True
    assert client.updated["enable"] is True
    assert client.updated["limit_ip"] == 4
    assert client.updated["client_uuid"] == "fixed-user-uuid"

def test_editor_plan_limits_preserve_subscription_link_and_expiry(client, subscription_db, monkeypatch):
    authorize(monkeypatch)
    subscription_db.executescript("""
        ALTER TABLE users ADD COLUMN device_limit INTEGER;
        ALTER TABLE users ADD COLUMN lte_quota_gb INTEGER;
        ALTER TABLE users ADD COLUMN traffic_monthly_limit_gb INTEGER;
        ALTER TABLE vpn_keys ADD COLUMN tariff_id INTEGER;
        ALTER TABLE vpn_keys ADD COLUMN traffic_limit INTEGER;
        CREATE TABLE tariffs(id INTEGER, is_active INTEGER, traffic_limit_gb INTEGER);
        INSERT INTO tariffs VALUES(2,1,200);
    """)
    from database import db_webapp
    monkeypatch.setattr(db_webapp, "get_lte_identity_by_id", lambda _: {})
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", run_coro)

    async def push(key_id):
        assert key_id == 10
        return True

    monkeypatch.setattr(api, "push_key_to_panel", push)
    before = subscription_db.execute("SELECT expires_at,sub_id FROM vpn_keys").fetchone()
    stale = client.patch("/api/admin/users/700001/subscription", json={
        "action": "set_plan_limits", "device_limit": 5, "lte_quota_gb": 0,
        "expected_limits": {"key_id": 10, "device_limit": 7, "lte_quota_gb": 0, "tariff_id": None},
    })
    assert stale.status_code == 409
    assert subscription_db.execute("SELECT device_limit FROM users").fetchone()[0] is None
    response = client.patch("/api/admin/users/700001/subscription", json={
        "action": "set_plan_limits", "tariff_id": 2, "device_limit": 5, "lte_quota_gb": 0,
    })
    assert response.status_code == 200
    assert tuple(subscription_db.execute("SELECT expires_at,sub_id,tariff_id FROM vpn_keys").fetchone()) == (*before,2)
    assert tuple(subscription_db.execute("SELECT device_limit,lte_quota_gb FROM users").fetchone()) == (5,0)


@pytest.fixture
def gift_db(subscription_db, monkeypatch):
    from database.migrations import migration_84
    from database import db_statistics
    authorize(monkeypatch)
    conn = subscription_db
    conn.executescript("""
        ALTER TABLE users ADD COLUMN device_limit INTEGER DEFAULT 2;
        ALTER TABLE users ADD COLUMN identity_source TEXT DEFAULT 'telegram';
        ALTER TABLE users ADD COLUMN lte_quota_gb INTEGER DEFAULT 5;
        ALTER TABLE vpn_keys ADD COLUMN created_at TEXT;
        ALTER TABLE vpn_keys ADD COLUMN panel_email TEXT;
        ALTER TABLE vpn_keys ADD COLUMN panel_inbound_id INTEGER;
        ALTER TABLE vpn_keys ADD COLUMN client_uuid TEXT;
        ALTER TABLE vpn_keys ADD COLUMN server_id INTEGER;
        ALTER TABLE vpn_keys ADD COLUMN tariff_id INTEGER;
        ALTER TABLE vpn_keys ADD COLUMN traffic_limit INTEGER;
        CREATE TABLE trial_entitlements(user_id INTEGER,vpn_key_id INTEGER,status TEXT,updated_at TEXT);
        CREATE TABLE payments(id INTEGER PRIMARY KEY,user_id INTEGER,status TEXT,operation_type TEXT,
            payment_type TEXT,offer_code TEXT,amount_cents INTEGER,amount_stars INTEGER,paid_at TEXT,period_days INTEGER);
        INSERT INTO payments VALUES(1,1,'paid','renew','yookassa_qr',NULL,39900,0,datetime('now','-90 days'),30);
        UPDATE vpn_keys SET expires_at=datetime('now','-15 days');
    """)
    migration_84(conn)
    migration_84(conn)
    monkeypatch.setattr(db_statistics, 'get_db', api.get_db)
    monkeypatch.setattr(api.ASYNC_EXECUTOR, 'run', run_coro)

    async def sync(key_id):
        return True

    monkeypatch.setattr(api, 'push_key_to_panel', sync)
    return conn


def gift_request(conn):
    row = conn.execute('SELECT id,expires_at FROM vpn_keys').fetchone()
    return dict(action='grant_friend', expected_key_id=row[0] if row else 0,
                expected_expires_at=row[1] if row else '', days=30, device_limit=5)


GIFT_TARGET = '/api/admin/users/700001/subscription'


def test_friend_quota_and_eligibility(client, gift_db, monkeypatch):
    monkeypatch.setattr(api, 'get_all_tariffs', lambda: [])
    assert client.get(GIFT_TARGET).get_json()['gift_blocked'] is None
    payload = dict(gift_request(gift_db), device_limit=2, lte_quota_gb=15)
    for invalid in [True, -1, 1001, '15']:
        assert client.patch(GIFT_TARGET, json=dict(payload, lte_quota_gb=invalid)).status_code == 400
    assert gift_db.execute("SELECT lte_quota_gb FROM users").fetchone()[0] == 5
    assert client.patch(GIFT_TARGET, json=payload).status_code == 200
    assert tuple(gift_db.execute("SELECT device_limit,lte_quota_gb FROM users").fetchone()) == (2, 15)
    gift_db.execute("INSERT INTO payments(id,user_id,status,operation_type,payment_type,amount_cents) VALUES(20,1,'paid','renew','yookassa_qr',39900)")
    assert client.get(GIFT_TARGET).get_json()['gift_blocked'] == 'paid_access_active'


def test_account_gift_and_purchase_are_mutually_exclusive(client, gift_db):
    from database.db_statistics import get_subscriptions_stats
    payload = gift_request(gift_db)
    response = client.patch(GIFT_TARGET, json=payload)
    assert response.status_code == 200
    assert client.patch(GIFT_TARGET, json=payload).status_code == 409
    assert gift_db.execute('SELECT device_limit FROM users').fetchone()[0] == 5
    assert gift_db.execute('SELECT sub_id FROM vpn_keys').fetchone()[0] == 'stable'
    assert gift_db.execute('SELECT sum(amount_cents) FROM payments').fetchone()[0] == 39900
    stats = get_subscriptions_stats()
    assert (stats['friends'], stats['paid'], stats['trial']) == (1, 0, 0)
    gift_db.execute("""INSERT INTO payments VALUES
        (2,1,'succeeded','renew','yookassa_qr',NULL,14500,0,datetime('now'),30)""")
    stats = get_subscriptions_stats()
    assert (stats['friends'], stats['paid'], stats['trial']) == (0, 1, 0)
    assert client.patch(GIFT_TARGET, json=gift_request(gift_db)).get_json()['error'] == 'paid_access_active'


def test_account_gift_keeps_free_days_and_expires(client, gift_db):
    from database.db_statistics import get_subscriptions_stats
    gift_db.execute("UPDATE vpn_keys SET expires_at=datetime('now','+3 days')")
    gift_db.execute("INSERT INTO trial_entitlements VALUES(1,10,'active',NULL)")
    assert get_subscriptions_stats()['trial'] == 1
    assert client.patch(GIFT_TARGET, json=gift_request(gift_db)).status_code == 200
    assert gift_db.execute("SELECT expires_at>datetime('now','+32 days') FROM vpn_keys").fetchone()[0]
    stats = get_subscriptions_stats()
    assert (stats['friends'], stats['paid'], stats['trial']) == (1, 0, 0)
    gift_db.execute("UPDATE vpn_keys SET expires_at=datetime('now','-1 day')")
    assert get_subscriptions_stats()['friends'] == 0


@pytest.mark.parametrize('bad', [{'days': -1}, {'days': True}, {'device_limit': 0}, {'device_limit': 101}])
def test_gift_validation(client, gift_db, bad):
    assert client.patch(GIFT_TARGET, json={**gift_request(gift_db), **bad}).status_code == 400
    assert not gift_db.execute('SELECT * FROM account_friend_access').fetchone()


def test_gift_guard_and_partial_retry(client, gift_db, monkeypatch):
    payload = gift_request(gift_db)
    gift_db.execute("UPDATE users SET is_banned=1")
    assert client.patch(GIFT_TARGET, json=payload).status_code == 409
    gift_db.execute("UPDATE users SET is_banned=0")
    gift_db.execute("UPDATE vpn_keys SET panel_disabled_at=CURRENT_TIMESTAMP")
    assert client.patch(GIFT_TARGET, json=payload).status_code == 409
    gift_db.execute("UPDATE vpn_keys SET panel_disabled_at=NULL")
    original = api.push_key_to_panel

    async def failed(key_id):
        return False

    monkeypatch.setattr(api, 'push_key_to_panel', failed)
    result = client.patch(GIFT_TARGET, json=payload)
    assert result.status_code == 502 and result.get_json()['term_saved']
    monkeypatch.setattr(api, 'push_key_to_panel', original)
    after = gift_request(gift_db)
    assert client.patch(GIFT_TARGET, json={**after, 'action': 'sync_term'}).status_code == 200
    assert after == gift_request(gift_db)


def test_gift_can_start_without_previous_subscription(client, gift_db, monkeypatch):
    from bot.services import account_gift

    async def prepare(uid, devices):
        return dict(uid=uid, name='fixture', uuid='fixture', server=1, tariff=1)

    monkeypatch.setattr(account_gift, 'prepare_identity', prepare)
    gift_db.execute("DELETE FROM vpn_keys")
    payload = gift_request(gift_db)
    assert client.patch(GIFT_TARGET, json=payload).status_code == 200
    assert client.patch(GIFT_TARGET, json=payload).status_code == 409
    assert gift_db.execute("SELECT COUNT(*) FROM vpn_keys").fetchone()[0] == 1
