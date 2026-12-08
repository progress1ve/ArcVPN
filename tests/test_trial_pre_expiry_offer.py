"""Comprehensive unit, regression, and integration tests for Stage 1 pre-expiry trial offer."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import types
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
import bot.services.lte_identity as lte_identity
import bot.services.panels.remnawave as remnawave_panel
import bot.services.remnawave_stats as remnawave_stats
import bot.services.scheduler as scheduler
import bot.services.vpn_api as vpn_api
import database.connection as db_conn
import database.db_keys as db_keys
import database.db_payments as db_payments
import database.db_settings as db_settings
import database.db_trial_pre_expiry as pre_expiry
from database.migrations import migration_78, run_migrations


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
    monkeypatch.setattr(db_settings, "get_db", fake_db)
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

    conn.execute("UPDATE tariffs SET price_rub = 179 WHERE id = 12")
    assert pre_expiry.get_trial_pre_expiry_offer(2, now=now)["button_text"] == "Продлить на месяц за 179 ₽"
    assert conn.execute("SELECT created_at FROM payments WHERE order_id = 'hist1'").fetchone()[0] is None


def test_trial_key_binding_and_legacy_confirmed_markers_only(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
    past = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    in_20h = (now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S")
    in_10d = (now + timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")

    # Case A: Trial key expired, another key active -> MUST hide offer.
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

    # Case C: Trial key active (20h) WITH traffic, other key active (10d) -> binds to trial key 421.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (42, 400042, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (42, 'active', 421)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (421, 42, 3, ?, 4096)", (in_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (422, 42, 12, ?, 1024)", (in_10d,))
    offer_42 = pre_expiry.get_trial_pre_expiry_offer(42, now=now)
    assert offer_42 is not None and offer_42["vpn_key_id"] == 421

    # Case D (explicit regression): legacy used_trial=1, NO trial_entitlements, NO trial payment,
    # single active key is regular Standard (tariff_id=12) with traffic -> MUST hide offer!
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (45, 400045, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (451, 45, 12, ?, 4096)", (in_20h,))
    assert pre_expiry.get_trial_pre_expiry_offer(45, now=now) is None

    # Case E: legacy used_trial=1, NO trial_entitlements, key has confirmed trial payment marker -> eligible.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (46, 400046, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (461, 46, 12, ?, 4096)", (in_20h,))
    conn.execute("""
        INSERT INTO payments (user_id, vpn_key_id, tariff_id, order_id, payment_type, operation_type, status)
        VALUES (46, 461, 3, 'tr461', 'trial', 'trial_start', 'paid')
    """)
    offer_46 = pre_expiry.get_trial_pre_expiry_offer(46, now=now)
    assert offer_46 is not None and offer_46["vpn_key_id"] == 461

    # Case F: legacy ambiguous 2 keys with trial_tariff_id -> MUST hide offer.
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (43, 400043, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (431, 43, 3, ?, 4096)", (in_20h,))
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (432, 43, 3, ?, 4096)", (in_20h,))
    assert pre_expiry.get_trial_pre_expiry_offer(43, now=now) is None

    # Case G: disabled monthly Standard tariff -> offer hidden.
    conn.execute("UPDATE tariffs SET is_active = 0 WHERE id = 12")
    assert pre_expiry.get_trial_pre_expiry_offer(42, now=now) is None


def test_telegram_expiring_1d_matches_exact_trial_key_only(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime.now(timezone.utc)
    exp_20h = (now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S")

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
    assert sent_calls[0][2].inline_keyboard[0][0].text == "Продлить на месяц за 145 ₽"
    assert sent_calls[0][2].inline_keyboard[0][0].web_app is not None
    assert sent_calls[1][2].inline_keyboard[0][0].callback_data == "key_renew:212"


def test_background_scan_iso_timezone_parity_and_14d_denominator(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    msk = timezone(timedelta(hours=3))

    # Different stored timestamp formats at exact window boundaries:
    # 50: SQLite UTC ("YYYY-MM-DD HH:MM:SS"), 30h left -> eligible
    # 51: ISO with Z ("YYYY-MM-DDTHH:MM:SSZ"), +48h exactly -> eligible
    # 52: ISO with +03:00 offset ("YYYY-MM-DDTHH:MM:SS+03:00"), +1s -> eligible
    # 53: ISO with +03:00 offset, 0s left -> ineligible
    # 54: ISO with +03:00 offset, 48h + 1s left -> ineligible
    formats = [
        (50, (t0 + timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S"), True),
        (51, (t0 + timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ"), True),
        (52, (t0 + timedelta(seconds=1)).astimezone(msk).isoformat(), True),
        (53, t0.astimezone(msk).isoformat(), False),
        (54, (t0 + timedelta(hours=48, seconds=1)).astimezone(msk).isoformat(), False),
    ]
    for uid, exp_str, _ in formats:
        conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (?, ?, 1)", (uid, 500000 + uid))
        conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (?, 'active', ?)", (uid, uid))
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (?, ?, 3, ?, 8192)",
            (uid, uid, exp_str),
        )

    # Scan must match cabinet evaluation for every format.
    scanned = pre_expiry.scan_and_record_eligible_users(now=t0)
    assert scanned == 3
    for uid, _, expected in formats:
        assert bool(pre_expiry.get_trial_pre_expiry_offer(uid, now=t0)) is expected
        assert pre_expiry.is_user_recorded_eligible(uid) is expected

    # User 54 was at 48h + 1s at t0, so repeating at t0 must record 0 new events (idempotent)
    assert pre_expiry.scan_and_record_eligible_users(now=t0) == 0

    # Before 14 days complete -> excluded from completed denominator
    m_early = pre_expiry.get_trial_pre_expiry_metrics(window_days=14, now=t0 + timedelta(days=10))
    assert m_early["eligible_users"] == 0
    assert m_early["immature_eligible_users"] == 3

    # After 14 days complete -> all 3 unshown/unsent users enter denominator
    m_done = pre_expiry.get_trial_pre_expiry_metrics(window_days=14, now=t0 + timedelta(days=15))
    assert m_done["eligible_users"] == 3
    assert m_done["first_paid_users"] == 0
    assert m_done["first_paid_rate"] == 0.0
    assert m_done["revenue_per_eligible_rub"] == 0.0
    assert m_done["diagnostics"]["offer_shown_webapp"] == 0
    assert m_done["diagnostics"]["offer_shown_telegram"] == 0


def test_api_rejects_malformed_offer_vpn_key_id_without_500(monkeypatch):
    conn = _make_db()
    fake_db = _patch_db(monkeypatch, conn)
    import subscription_api as api
    monkeypatch.setattr(api, "get_db", fake_db)

    now = datetime.now(timezone.utc)
    in_20h = (now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (70, 700070, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (70, 'active', 701)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (701, 70, 3, ?, 4096)", (in_20h,))

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 700070)
    monkeypatch.setattr(api, "get_user_internal_id", lambda tg_id: 70)
    monkeypatch.setattr(api, "get_tariff_by_id", lambda tid: dict(conn.execute("SELECT * FROM tariffs WHERE id = ?", (tid,)).fetchone()))

    client = api.app.test_client()
    for bad_val in ("abc", "", True, -5, 0, {"id": 1}, [1]):
        resp = client.post("/api/payments/sbp", json={
            "tariff_id": 12,
            "offer_code": "trial_pre_expiry_std_1m",
            "offer_vpn_key_id": bad_val,
        })
        assert resp.status_code == 400, f"expected 400 for {bad_val!r}, got {resp.status_code}"
        assert resp.get_json()["error"] == "invalid_payment_request"

    # Non-matching positive integer -> 409 offer_not_available
    mismatch = client.post("/api/payments/sbp", json={
        "tariff_id": 12,
        "offer_code": "trial_pre_expiry_std_1m",
        "offer_vpn_key_id": 999,
    })
    assert mismatch.status_code == 409
    assert mismatch.get_json()["error"] == "offer_not_available"


def test_real_process_payment_order_integration_multi_key_idempotent_and_telemetry_isolation(monkeypatch):
    """
    Real integration test against a migrated temporary SQLite database:
    - Uses real run_migrations() (v1..v78), subscription_api endpoints, and billing.process_payment_order.
    - Stubs ONLY external YooKassa, VPN panel/Remnawave, and Telegram notifications.
    - Verifies: telemetry failure does not break YooKassa checkout; order binds to trial key 601 (not 602);
      duplicate process_payment_order adds +30 days ONCE to key 601, leaves key 602 untouched, and hides offer.
    """
    scratch_tmp = Path(r"C:\Users\babay\.gemini\antigravity\brain\71ea4d5f-400c-4180-96e7-f922d7e0a241\scratch\test_db")
    scratch_tmp.mkdir(parents=True, exist_ok=True)
    db_file = scratch_tmp / f"integration_{uuid.uuid4().hex[:8]}.sqlite3"

    orig_db_path = db_conn.DB_PATH
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)

    try:
        run_migrations()

        now = datetime.now(timezone.utc)
        trial_exp = now + timedelta(hours=20)
        other_exp = now + timedelta(days=10)
        trial_exp_str = trial_exp.strftime("%Y-%m-%d %H:%M:%S")
        other_exp_str = other_exp.strftime("%Y-%m-%d %H:%M:%S")

        with db_conn.get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yookassa_sbp_recurring_enabled', '1')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yookassa_recurring_enabled', '1')")
            std_1m_row = conn.execute(
                "SELECT id, price_rub FROM tariffs WHERE is_active = 1 AND product_code = 'standard' AND period_months = 1 LIMIT 1"
            ).fetchone()
            assert std_1m_row is not None
            std_1m_id = int(std_1m_row["id"])
            conn.execute("UPDATE tariffs SET price_rub = 145 WHERE id = ?", (std_1m_id,))
            trial_tid_row = conn.execute("SELECT value FROM settings WHERE key = 'trial_tariff_id'").fetchone()
            trial_tid = int(trial_tid_row["value"]) if trial_tid_row and str(trial_tid_row["value"]).isdigit() else 3
            conn.execute("""
                INSERT INTO users (id, telegram_id, username, used_trial, device_limit, lte_quota_gb)
                VALUES (60, 600060, 'multi_real', 1, 2, 10)
            """)
            conn.execute("""
                INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id)
                VALUES
                    (601, 60, ?, ?, 4096, 'sub-trial-601'),
                    (602, 60, ?, ?, 4096, 'sub-other-602')
            """, (trial_tid, trial_exp_str, std_1m_id, other_exp_str))
            conn.execute("""
                INSERT INTO trial_entitlements (user_id, tariff_id, status, vpn_key_id)
                VALUES (60, ?, 'active', 601)
            """, (trial_tid,))

        import subscription_api as api

        # External boundary mocks ONLY:
        # 1) Auth context for Flask test client
        monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 600060)
        # 2) YooKassa API (checkout creation + status/amount verification)
        async def fake_create_yk(**kw):
            return {"yookassa_payment_id": "yk-real-601", "qr_url": "https://yookassa.test/pay/601", "status": "pending"}

        async def fake_yk_details(payment_id):
            return {"id": payment_id, "status": "succeeded", "amount": {"value": "145.00", "currency": "RUB"}}

        monkeypatch.setattr(api, "create_yookassa_qr_payment", fake_create_yk)
        monkeypatch.setattr(billing, "get_yookassa_payment_details", fake_yk_details)
        monkeypatch.setattr(api, "_get_bot_username", lambda: "arcvpnnbot")

        class _SyncExec:
            def run(self, coro, timeout=45):
                return asyncio.run(coro)

        monkeypatch.setattr(api, "ASYNC_EXECUTOR", _SyncExec())

        # 3) VPN panel / Remnawave external RPC
        monkeypatch.setattr(vpn_api, "push_key_to_panel", AsyncMock(return_value=True))
        monkeypatch.setattr(remnawave_stats, "remnawave_authority_config", lambda: {"panel_api_url": "https://remna.test", "panel_api_token": "tok"})

        class _DummyRemnaClient:
            def __init__(self, *args, **kwargs):
                pass
            async def close(self):
                return None

        monkeypatch.setattr(remnawave_panel, "RemnawaveClient", _DummyRemnaClient)
        monkeypatch.setattr(lte_identity, "provision_lte_identity", AsyncMock(return_value=None))

        # 4) Telegram bonus notification external send
        monkeypatch.setattr(billing, "_notify_referral_bonus", AsyncMock(return_value=None))

        # Telemetry failure regression: provider_payment_created fails after YooKassa returns link
        orig_record = pre_expiry.record_offer_event

        def flaky_record(uid, event_type, **kw):
            if event_type == "provider_payment_created":
                raise RuntimeError("simulated telemetry outage")
            return orig_record(uid, event_type, **kw)

        monkeypatch.setattr(pre_expiry, "record_offer_event", flaky_record)

        client = api.app.test_client()
        resp = client.post("/api/payments/sbp", json={
            "tariff_id": std_1m_id,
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

        with db_conn.get_db() as conn:
            p_row = dict(conn.execute(
                "SELECT vpn_key_id, tariff_id, amount_cents, created_at, status FROM payments WHERE order_id = ?",
                (order_id,),
            ).fetchone())
            assert p_row["vpn_key_id"] == 601
            assert p_row["tariff_id"] == std_1m_id
            assert p_row["amount_cents"] == 14500
            assert p_row["created_at"] is not None
            assert p_row["status"] == "pending"

            evs = [r[0] for r in conn.execute(
                "SELECT event_type FROM trial_pre_expiry_events WHERE user_id = 60 ORDER BY id"
            ).fetchall()]
            assert "order_created" in evs
            assert "provider_payment_created" not in evs

        # Call real billing.process_payment_order TWICE to verify idempotent +30d fulfillment
        ok1, _, order1 = asyncio.run(billing.process_payment_order(order_id))
        ok2, msg2, order2 = asyncio.run(billing.process_payment_order(order_id))
        assert ok1 is True and order1["fulfillment_status"] == "applied"
        assert ok2 is True and order2["fulfillment_status"] == "applied"
        assert "уже был обработан" in msg2

        with db_conn.get_db() as conn:
            exp_601_str = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = 601").fetchone()[0]
            exp_602_str = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = 602").fetchone()[0]
            te_status = conn.execute("SELECT status FROM trial_entitlements WHERE user_id = 60").fetchone()[0]

        new_601 = datetime.strptime(exp_601_str[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        assert abs((new_601 - (trial_exp + timedelta(days=30))).total_seconds()) < 2
        assert exp_602_str == other_exp_str
        assert te_status == "completed"

        # Offer disappears from /api/account after confirmed payment
        acc_resp = client.get("/api/account")
        assert acc_resp.status_code == 200
        assert acc_resp.get_json()["trial_pre_expiry_offer"] is None

        # Explicit offer_code checkout now returns 409
        rej = client.post("/api/payments/sbp", json={
            "tariff_id": std_1m_id,
            "offer_code": "trial_pre_expiry_std_1m",
            "offer_vpn_key_id": 601,
        })
        assert rej.status_code == 409
        assert rej.get_json()["error"] == "offer_not_available"
    finally:
        monkeypatch.setattr(db_conn, "DB_PATH", orig_db_path)
        for p in scratch_tmp.glob("integration_*.sqlite3*"):
            p.unlink(missing_ok=True)
