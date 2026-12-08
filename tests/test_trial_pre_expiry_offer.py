"""Comprehensive unit, regression, and integration tests for Stage 1 pre-expiry trial offer."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import types
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

if "config" not in sys.modules:
    _cfg = types.ModuleType("config")
    _cfg.GITHUB_REPO_URL = "https://github.com/progress1ve/ArcVPN.git"
    _cfg.SUBSCRIPTION_URL = "https://sub.arccnet.space"
    _cfg.DATABASE_PATH = ":memory:"
    _cfg.RETRY_CONFIG = {"max_retries": 1, "base_delay": 0.01, "max_delay": 0.05}
    _cfg.ADMIN_IDS = []
    _cfg.BOT_TOKEN = "0:test"
    _cfg.SMTP_HOST = ""
    _cfg.SMTP_FROM = ""
    sys.modules["config"] = _cfg

import bot.services.billing as billing
import bot.services.scheduler as scheduler
import database.db_keys as db_keys
import database.db_payments as db_payments
import database.db_trial_pre_expiry as pre_expiry
from database.migrations import migration_78


def _make_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO settings (key, value) VALUES ('trial_tariff_id', '3');
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            telegram_id INTEGER UNIQUE,
            username TEXT,
            is_banned INTEGER DEFAULT 0,
            used_trial INTEGER DEFAULT 0,
            normal_used_bytes INTEGER DEFAULT 0,
            lte_used_bytes INTEGER DEFAULT 0,
            email TEXT,
            email_verified_at DATETIME,
            identity_source TEXT DEFAULT 'telegram',
            device_limit INTEGER DEFAULT 3,
            lte_quota_gb INTEGER DEFAULT 45
        );
        CREATE TABLE trial_entitlements (
            user_id INTEGER PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'active',
            vpn_key_id INTEGER
        );
        CREATE TABLE friend_subscriptions (
            id INTEGER PRIMARY KEY,
            user_id INTEGER,
            state TEXT,
            deleted_at TEXT
        );
        CREATE TABLE tariffs (
            id INTEGER PRIMARY KEY,
            name TEXT,
            duration_days INTEGER,
            price_cents INTEGER DEFAULT 0,
            price_stars INTEGER DEFAULT 0,
            price_rub INTEGER DEFAULT 0,
            display_order INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            product_code TEXT,
            period_months INTEGER,
            device_limit INTEGER DEFAULT 3,
            lte_quota_gb INTEGER DEFAULT 45
        );
        CREATE TABLE vpn_keys (
            id INTEGER PRIMARY KEY,
            user_id INTEGER,
            tariff_id INTEGER,
            expires_at DATETIME,
            traffic_used INTEGER DEFAULT 0,
            connect_notified INTEGER DEFAULT 0,
            last_online_at DATETIME,
            panel_disabled_at DATETIME,
            traffic_limit INTEGER DEFAULT 0,
            custom_name TEXT
        );
        CREATE TABLE payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vpn_key_id INTEGER,
            user_id INTEGER,
            tariff_id INTEGER,
            order_id TEXT,
            payment_type TEXT,
            amount_cents INTEGER DEFAULT 0,
            amount_stars INTEGER DEFAULT 0,
            period_days INTEGER,
            status TEXT DEFAULT 'pending',
            paid_at DATETIME,
            yookassa_payment_id TEXT,
            promocode_id INTEGER,
            discount_rub INTEGER DEFAULT 0,
            operation_type TEXT,
            target_tariff_id INTEGER,
            fulfillment_status TEXT DEFAULT 'pending',
            fulfilled_at DATETIME,
            fulfillment_error TEXT,
            attempt_count INTEGER DEFAULT 0,
            requested_device_limit INTEGER,
            requested_lte_quota_gb INTEGER,
            addons_applied_at DATETIME,
            auto_renew_requested INTEGER DEFAULT 0,
            offer_code TEXT,
            addon_kind TEXT,
            is_custom_tariff INTEGER DEFAULT 0
        );
        INSERT INTO tariffs (id, name, duration_days, price_rub, display_order, is_active, product_code, period_months, device_limit, lte_quota_gb)
        VALUES
            (3, 'Пробный', 7, 0, 0, 0, NULL, NULL, 2, 10),
            (12, 'Стандарт · 1 мес.', 30, 145, 1, 1, 'standard', 1, 3, 45),
            (13, 'Стандарт · 3 мес.', 90, 399, 2, 1, 'standard', 3, 3, 45);
    """)
    # Historical payment before migration_78 must keep created_at = NULL.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial, normal_used_bytes) VALUES (99, 990001, 1, 1024)")
    conn.execute("""
        INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type)
        VALUES (99, 12, 'hist1', 'yookassa_qr', 14500, 30, 'paid', '2026-10-01 10:00:00', 'renew')
    """)
    migration_78(conn)
    return conn


def _patch_db(monkeypatch, conn):
    @contextmanager
    def fake_db():
        yield conn
        conn.commit()

    monkeypatch.setattr(pre_expiry, "get_db", fake_db)
    monkeypatch.setattr(db_keys, "get_db", fake_db)
    monkeypatch.setattr(db_payments, "get_db", fake_db)
    return fake_db


def test_boundaries_0h_and_48h_and_exclusions(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)

    def add_trial_user(uid: int, delta_sec: int, *, traffic: int = 5000, paid: bool = False, friend: bool = False):
        exp = (now + timedelta(seconds=delta_sec)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (?, ?, 1)", (uid, 10000 + uid))
        conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (?, 'active', ?)", (uid, uid))
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (?, ?, 3, ?, ?)",
            (uid, uid, exp, traffic),
        )
        if paid:
            conn.execute("""
                INSERT INTO payments (user_id, vpn_key_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type)
                VALUES (?, ?, 12, ?, 'yookassa_qr', 14500, 30, 'paid', '2026-12-07 10:00:00', 'renew')
            """, (uid, uid, f"paid-{uid}"))
        if friend:
            conn.execute("INSERT INTO friend_subscriptions (user_id, state, deleted_at) VALUES (?, 'active', NULL)", (uid,))

    add_trial_user(1, 0)                      # exact 0s -> expired -> ineligible
    add_trial_user(2, 1)                      # 1s left -> eligible
    add_trial_user(3, 48 * 3600)              # exact 48h -> eligible
    add_trial_user(4, 48 * 3600 + 1)          # 48h + 1s -> ineligible
    add_trial_user(5, 24 * 3600, traffic=0)   # no traffic -> ineligible
    add_trial_user(6, 24 * 3600, paid=True)   # already paid -> ineligible
    add_trial_user(7, 24 * 3600, friend=True) # friend sub -> ineligible

    assert pre_expiry.get_trial_pre_expiry_offer(1, now=now) is None
    offer_1s = pre_expiry.get_trial_pre_expiry_offer(2, now=now, record_eligible=True, surface="webapp")
    assert offer_1s is not None
    assert offer_1s["price_rub"] == 145
    assert offer_1s["vpn_key_id"] == 2
    assert offer_1s["button_text"] == "Продлить на месяц за 145 ₽"
    assert pre_expiry.get_trial_pre_expiry_offer(3, now=now)["remaining_seconds"] == 48 * 3600
    assert pre_expiry.get_trial_pre_expiry_offer(4, now=now) is None
    assert pre_expiry.get_trial_pre_expiry_offer(5, now=now) is None
    assert pre_expiry.get_trial_pre_expiry_offer(6, now=now) is None
    assert pre_expiry.get_trial_pre_expiry_offer(7, now=now) is None

    # Dynamic server catalog price (not hardcoded)
    conn.execute("UPDATE tariffs SET price_rub = 179 WHERE id = 12")
    assert pre_expiry.get_trial_pre_expiry_offer(2, now=now)["button_text"] == "Продлить на месяц за 179 ₽"

    # Historical payment keeps created_at = NULL
    assert conn.execute("SELECT created_at FROM payments WHERE order_id = 'hist1'").fetchone()[0] is None


def test_trial_key_binding_expired_trial_with_other_active_key_and_ambiguity(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
    past = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    in_20h = (now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S")
    in_10d = (now + timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")

    # Case A: Trial key expired, another key is active -> MUST hide offer.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (40, 400040, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (40, 'active', 401)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (401, 40, 3, ?, 5000)", (past,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (402, 40, 12, ?, 5000)", (in_20h,))
    assert pre_expiry.get_trial_pre_expiry_offer(40, now=now) is None

    # Case B: Trial key active (20h), another key active (10d), traffic ONLY on other key -> MUST hide offer.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial, normal_used_bytes) VALUES (41, 400041, 1, 99999)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (41, 'active', 411)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (411, 41, 3, ?, 0)", (in_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (412, 41, 12, ?, 99999)", (in_10d,))
    assert pre_expiry.get_trial_pre_expiry_offer(41, now=now) is None

    # Case C: Trial key active (20h) WITH traffic, other key active (10d) -> MUST bind specifically to trial key 421.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (42, 400042, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (42, 'active', 421)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (421, 42, 3, ?, 4096)", (in_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (422, 42, 12, ?, 1024)", (in_10d,))
    offer_42 = pre_expiry.get_trial_pre_expiry_offer(42, now=now)
    assert offer_42 is not None and offer_42["vpn_key_id"] == 421

    # Case D: Legacy user without trial_entitlements and 2 ambiguous keys -> MUST hide offer.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (43, 400043, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (431, 43, 3, ?, 4096)", (in_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (432, 43, 3, ?, 4096)", (in_20h,))
    assert pre_expiry.get_trial_pre_expiry_offer(43, now=now) is None

    # Case E: Legacy user without trial_entitlements, single unambiguous trial_tariff_id key -> eligible.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (44, 400044, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (441, 44, 3, ?, 4096)", (in_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (442, 44, 12, ?, 4096)", (in_10d,))
    offer_44 = pre_expiry.get_trial_pre_expiry_offer(44, now=now)
    assert offer_44 is not None and offer_44["vpn_key_id"] == 441

    # Case F: Monthly Standard tariff disabled -> offer hidden (never falls back to 3 months).
    conn.execute("UPDATE tariffs SET is_active = 0 WHERE id = 12")
    assert pre_expiry.get_trial_pre_expiry_offer(42, now=now) is None


def test_telegram_expiring_1d_matches_exact_trial_key_only(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime.now(timezone.utc)
    exp_20h = (now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S")

    # User 21 has two keys expiring in 20h: 211 (bound trial key) and 212 (non-trial key).
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (21, 700021, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (21, 'active', 211)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (211, 21, 3, ?, 4096)", (exp_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (212, 21, 12, ?, 4096)", (exp_20h,))

    sent_calls = []

    async def fake_send(bot, tg_id, text, reply_markup=None, photo=None):
        sent_calls.append((tg_id, text, reply_markup))
        return True

    monkeypatch.setattr(scheduler, "get_setting", lambda k, d=None: "3" if k == "notification_days" else d)
    monkeypatch.setattr(scheduler, "get_expiring_keys", lambda days: [
        {"vpn_key_id": 211, "user_id": 21, "user_telegram_id": 700021, "days_left": 1, "custom_name": "Trial"},
        {"vpn_key_id": 212, "user_id": 21, "user_telegram_id": 700021, "days_left": 1, "custom_name": "Other"},
    ])
    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg_id, kind: True)
    monkeypatch.setattr(scheduler, "is_notification_sent_today", lambda key_id, stage, days: False)
    monkeypatch.setattr(scheduler, "log_notification_sent", lambda key_id, stage: None)
    monkeypatch.setattr(scheduler, "send_to_user", fake_send)
    monkeypatch.setenv("WEBAPP_URL", "https://sub.arccnet.space")

    import bot.services.notifications as notifications
    monkeypatch.setattr(notifications, "render_template", lambda key, default, params: (default.replace("%дней%", params["%дней%"]), None))

    asyncio.run(scheduler.check_and_send_expiry_notifications(AsyncMock()))

    assert len(sent_calls) == 2
    # Key 211 (trial key) -> WebApp offer button
    assert sent_calls[0][2].inline_keyboard[0][0].text == "Продлить на месяц за 145 ₽"
    assert sent_calls[0][2].inline_keyboard[0][0].web_app is not None
    # Key 212 (non-trial key) -> standard callback button preserved!
    assert sent_calls[1][2].inline_keyboard[0][0].callback_data == "key_renew:212"


def test_background_scan_includes_unshown_user_in_14d_denominator(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    exp = (t0 + timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S")

    # User 50 qualifies at t0, never opens cabinet, never receives Telegram message.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (50, 500050, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (50, 'active', 501)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (501, 50, 3, ?, 8192)", (exp,))

    assert pre_expiry.scan_and_record_eligible_users(now=t0) == 1
    # Idempotent second scan
    assert pre_expiry.scan_and_record_eligible_users(now=t0 + timedelta(hours=1)) == 0

    # Before 14 days complete -> excluded from completed denominator
    m_early = pre_expiry.get_trial_pre_expiry_metrics(window_days=14, now=t0 + timedelta(days=10))
    assert m_early["eligible_users"] == 0
    assert m_early["immature_eligible_users"] == 1

    # After 14 days complete -> included in denominator even with 0 shows & 0 sends!
    m_done = pre_expiry.get_trial_pre_expiry_metrics(window_days=14, now=t0 + timedelta(days=15))
    assert m_done["eligible_users"] == 1
    assert m_done["first_paid_users"] == 0
    assert m_done["first_paid_rate"] == 0.0
    assert m_done["revenue_per_eligible_rub"] == 0.0
    assert m_done["diagnostics"]["offer_shown_webapp"] == 0
    assert m_done["diagnostics"]["offer_shown_telegram"] == 0


def test_integration_checkout_telemetry_isolation_multi_key_and_idempotent_confirm(monkeypatch):
    """
    End-to-end server test:
    1. Multi-key user (trial key 601 expiring in 20h + other key 602 expiring in 10d).
    2. Regression: YooKassa returns confirmation_url, telemetry write throws -> HTTP 200 still returns same order & URL!
    3. Order binds strictly to trial key 601 (not primary keys[0]=602).
    4. Confirmed payment adds exactly +30 days to trial key 601 (key 602 unchanged); repeat confirmation is idempotent.
    5. Offer disappears after payment.
    """
    import database.db_settings as db_settings

    conn = _make_db()
    fake_db = _patch_db(monkeypatch, conn)
    monkeypatch.setattr(db_settings, "get_db", fake_db)
    import subscription_api as api
    monkeypatch.setattr(api, "get_db", fake_db)

    now = datetime.now(timezone.utc)
    trial_exp = now + timedelta(hours=20)
    other_exp = now + timedelta(days=10)
    trial_exp_str = trial_exp.strftime("%Y-%m-%d %H:%M:%S")
    other_exp_str = other_exp.strftime("%Y-%m-%d %H:%M:%S")

    conn.execute("INSERT INTO users (id, telegram_id, username, used_trial) VALUES (60, 600060, 'multi', 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (60, 'active', 601)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (601, 60, 3, ?, 4096)", (trial_exp_str,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (602, 60, 12, ?, 4096)", (other_exp_str,))

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 600060)
    monkeypatch.setattr(api, "get_user_internal_id", lambda tg_id: 60)
    monkeypatch.setattr(api, "get_tariff_by_id", lambda tid: dict(conn.execute("SELECT * FROM tariffs WHERE id = ?", (tid,)).fetchone()))
    # Display keys sorted by expires_at DESC -> keys[0] is 602 (NOT the trial key!)
    monkeypatch.setattr(api, "get_user_keys_for_display", lambda tg_id: [{"id": 602}, {"id": 601}])
    monkeypatch.setattr(api, "prepare_payment_order", lambda **kw: {
        "order_id": db_payments.create_pending_order(
            kw["user_id"], kw["tariff_id"], kw["payment_type"],
            vpn_key_id=kw["vpn_key_id"], amount_cents=kw["amount_cents"],
            operation_type=kw["operation_type"],
        )[1]
    })
    monkeypatch.setattr(db_payments, "get_tariff_by_id", lambda tid: dict(conn.execute("SELECT * FROM tariffs WHERE id = ?", (tid,)).fetchone()))
    monkeypatch.setattr(api, "set_payment_requested_entitlements", lambda oid, d, l: True)
    monkeypatch.setattr(api, "save_yookassa_payment_id", db_payments.save_yookassa_payment_id)
    monkeypatch.setattr(api, "_get_bot_username", lambda: "arcvpnnbot")
    monkeypatch.setattr(api, "get_setting", lambda k, d=None: "1" if "yookassa" in k else d)
    monkeypatch.setattr(api, "get_webapp_account", lambda tg_id: dict(conn.execute("SELECT * FROM users WHERE telegram_id = ?", (tg_id,)).fetchone()))
    monkeypatch.setattr(api, "paid_trial_eligible", lambda acc: False)
    monkeypatch.setattr(api, "free_trial_available", lambda acc: False)

    class _FakeExec:
        def run(self, coro, timeout=45):
            return asyncio.run(coro)

    monkeypatch.setattr(api, "ASYNC_EXECUTOR", _FakeExec())

    async def fake_yookassa(**kw):
        return {"yookassa_payment_id": "yk-test-601", "qr_url": "https://yookassa.test/pay/601", "status": "pending"}

    monkeypatch.setattr(api, "create_yookassa_qr_payment", fake_yookassa)

    # Regression: telemetry write fails after YooKassa returns URL -> HTTP 200 still returns URL & order_id!
    orig_record = pre_expiry.record_offer_event

    def flaky_record(uid, event_type, **kw):
        if event_type == "provider_payment_created":
            raise RuntimeError("telemetry storage failure")
        return orig_record(uid, event_type, **kw)

    monkeypatch.setattr(pre_expiry, "record_offer_event", flaky_record)

    client = api.app.test_client()
    resp = client.post("/api/payments/sbp", json={
        "tariff_id": 12,
        "devices": 3,
        "lte_gb": 45,
        "offer_code": "trial_pre_expiry_std_1m",
        "offer_vpn_key_id": 601,
    })
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["confirmation_url"] == "https://yookassa.test/pay/601"
    order_id = body["order_id"]

    # Local order bound specifically to trial key 601 (NOT 602!), with created_at set
    p_row = dict(conn.execute("SELECT vpn_key_id, amount_cents, created_at, status FROM payments WHERE order_id = ?", (order_id,)).fetchone())
    assert p_row["vpn_key_id"] == 601
    assert p_row["amount_cents"] == 14500
    assert p_row["created_at"] is not None

    # Local order_created event was recorded separately even though provider_payment_created failed
    evs = [r[0] for r in conn.execute("SELECT event_type FROM trial_pre_expiry_events WHERE user_id = 60 ORDER BY id")]
    assert "order_created" in evs
    assert "provider_payment_created" not in evs

    # Confirm payment -> exactly +30 days added to trial key 601, key 602 unchanged
    # Simulate idempotent confirmation guard (only apply once while status != 'paid')
    def confirm_once(oid: str) -> bool:
        row = conn.execute("SELECT status, vpn_key_id, period_days FROM payments WHERE order_id = ?", (oid,)).fetchone()
        if not row or row["status"] == "paid":
            return False
        assert db_keys.extend_vpn_key(int(row["vpn_key_id"]), int(row["period_days"]))
        conn.execute("UPDATE payments SET status='paid', paid_at=CURRENT_TIMESTAMP, fulfillment_status='applied' WHERE order_id = ?", (oid,))
        return True

    assert confirm_once(order_id) is True
    assert confirm_once(order_id) is False  # Repeat confirmation is idempotent!

    new_601 = datetime.strptime(
        conn.execute("SELECT expires_at FROM vpn_keys WHERE id = 601").fetchone()[0],
        "%Y-%m-%d %H:%M:%S",
    ).replace(tzinfo=timezone.utc)
    new_602 = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = 602").fetchone()[0]
    assert abs((new_601 - (trial_exp + timedelta(days=30))).total_seconds()) < 2
    assert new_602 == other_exp_str

    # After confirmed payment, /api/account hides the offer
    acc_resp = client.get("/api/account")
    assert acc_resp.status_code == 200
    assert acc_resp.get_json()["trial_pre_expiry_offer"] is None

    # If offer is no longer available, explicit offer_code checkout returns 409 (never silently falls back)
    rej = client.post("/api/payments/sbp", json={
        "tariff_id": 12,
        "offer_code": "trial_pre_expiry_std_1m",
        "offer_vpn_key_id": 601,
    })
    assert rej.status_code == 409
    assert rej.get_json()["error"] == "offer_not_available"
