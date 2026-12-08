"""Focused tests for Stage 1 pre-expiry trial offer, telemetry, and 14-day metrics."""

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
    sys.modules["config"] = _cfg

import bot.services.scheduler as scheduler
import database.db_keys as db_keys
import database.db_payments as db_payments
import database.db_trial_pre_expiry as pre_expiry
from database.migrations import migration_78


def _make_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            telegram_id INTEGER UNIQUE,
            is_banned INTEGER DEFAULT 0,
            used_trial INTEGER DEFAULT 0,
            normal_used_bytes INTEGER DEFAULT 0,
            lte_used_bytes INTEGER DEFAULT 0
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
            panel_disabled_at DATETIME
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
            offer_code TEXT,
            addon_kind TEXT
        );
        INSERT INTO tariffs (id, name, duration_days, price_rub, display_order, is_active, product_code, period_months)
        VALUES
            (3, 'Пробный', 7, 0, 0, 0, NULL, NULL),
            (12, 'Стандарт · 1 мес.', 30, 145, 1, 1, 'standard', 1),
            (13, 'Стандарт · 3 мес.', 90, 399, 2, 1, 'standard', 3);
    """)
    # Insert a historical payment BEFORE migration_78 to verify created_at remains NULL.
    conn.execute("""
        INSERT INTO users (id, telegram_id, used_trial, normal_used_bytes) VALUES (99, 990001, 1, 1024);
    """)
    conn.execute("""
        INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type)
        VALUES (99, 12, 'hist1', 'yookassa_qr', 14500, 30, 'paid', '2026-10-01 10:00:00', 'renew');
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

    add_trial_user(1, 0)                  # exact 0s -> expired -> ineligible
    add_trial_user(2, 1)                  # 1s left -> eligible
    add_trial_user(3, 48 * 3600)          # exact 48h -> eligible
    add_trial_user(4, 48 * 3600 + 1)      # 48h + 1s -> ineligible
    add_trial_user(5, 24 * 3600, traffic=0)  # no traffic -> ineligible
    add_trial_user(6, 24 * 3600, paid=True)  # already paid -> ineligible
    add_trial_user(7, 24 * 3600, friend=True)  # friend sub -> ineligible

    assert pre_expiry.get_trial_pre_expiry_offer(1, now=now) is None
    offer_1s = pre_expiry.get_trial_pre_expiry_offer(2, now=now, record_eligible=True, surface="webapp")
    assert offer_1s is not None
    assert offer_1s["price_rub"] == 145
    assert offer_1s["button_text"] == "Продлить на месяц за 145 ₽"
    assert offer_1s["subtext"] == "Оставшиеся дни триала сохранятся. Подписка добавит 30 дней к текущему сроку"

    offer_48h = pre_expiry.get_trial_pre_expiry_offer(3, now=now)
    assert offer_48h is not None and offer_48h["remaining_seconds"] == 48 * 3600

    assert pre_expiry.get_trial_pre_expiry_offer(4, now=now) is None
    assert pre_expiry.get_trial_pre_expiry_offer(5, now=now) is None
    assert pre_expiry.get_trial_pre_expiry_offer(6, now=now) is None
    assert pre_expiry.get_trial_pre_expiry_offer(7, now=now) is None

    # Price comes dynamically from server catalog, not hardcoded.
    conn.execute("UPDATE tariffs SET price_rub = 179 WHERE id = 12")
    updated = pre_expiry.get_trial_pre_expiry_offer(2, now=now)
    assert updated["price_rub"] == 179
    assert updated["button_text"] == "Продлить на месяц за 179 ₽"

    # Historical payment created_at remains NULL (never fabricated).
    hist_created = conn.execute("SELECT created_at FROM payments WHERE order_id = 'hist1'").fetchone()[0]
    assert hist_created is None


def test_early_renewal_preserves_trial_days_and_hides_offer(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime.now(timezone.utc)
    # 24 hours remaining on trial
    trial_expires = now + timedelta(hours=24)
    trial_exp_str = trial_expires.strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (10, 555010, 1)")
    conn.execute("INSERT INTO trial_entitlements (user_id, status, vpn_key_id) VALUES (10, 'active', 10)")
    conn.execute(
        "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (10, 10, 3, ?, 2048)",
        (trial_exp_str,),
    )

    assert pre_expiry.get_trial_pre_expiry_offer(10, now=now, record_eligible=True, surface="webapp") is not None

    # Create order -> payments.created_at is populated for new order
    monkeypatch.setattr(db_payments, "get_tariff_by_id", lambda tid: {"id": 12, "duration_days": 30, "price_rub": 145, "price_stars": 118, "price_cents": 0})
    _, order_id = db_payments.create_pending_order(10, 12, "yookassa_qr", vpn_key_id=10)
    created_at = conn.execute("SELECT created_at FROM payments WHERE order_id = ?", (order_id,)).fetchone()[0]
    assert created_at is not None

    # Confirmed early renewal extends from current trial expires_at (+30 days), preserving remaining 24h.
    assert db_keys.extend_vpn_key(10, 30)
    new_exp_str = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = 10").fetchone()[0]
    new_exp = datetime.strptime(new_exp_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    expected_exp = trial_expires + timedelta(days=30)
    assert abs((new_exp - expected_exp).total_seconds()) < 2

    # Mark order paid -> offer disappears immediately
    conn.execute("UPDATE payments SET status='paid', paid_at=CURRENT_TIMESTAMP WHERE order_id=?", (order_id,))
    assert pre_expiry.get_trial_pre_expiry_offer(10, now=now) is None


def test_telegram_expiring_1d_replaces_button_only_for_eligible_users(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime.now(timezone.utc)
    exp_20h = (now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S")
    exp_60h = (now + timedelta(hours=60)).strftime("%Y-%m-%d %H:%M:%S")

    # User 21: eligible trialist (20h left, traffic > 0)
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (21, 700021, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (21, 21, 3, ?, 4096)", (exp_20h,))
    # User 22: already paid user (20h left)
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (22, 700022, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (22, 22, 12, ?, 4096)", (exp_20h,))
    conn.execute("""
        INSERT INTO payments (user_id, vpn_key_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type)
        VALUES (22, 22, 12, 'paid-22', 'yookassa_qr', 14500, 30, 'paid', CURRENT_TIMESTAMP, 'renew')
    """)
    # User 23: trialist at expiring_3d (60h left)
    conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (23, 700023, 1)")
    conn.execute("INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used) VALUES (23, 23, 3, ?, 4096)", (exp_60h,))

    sent_calls = []

    async def fake_send(bot, tg_id, text, reply_markup=None, photo=None):
        sent_calls.append((tg_id, text, reply_markup))
        return True

    logged = []
    monkeypatch.setattr(scheduler, "get_setting", lambda k, d=None: "3" if k == "notification_days" else d)
    monkeypatch.setattr(scheduler, "get_expiring_keys", lambda days: [
        {"vpn_key_id": 21, "user_id": 21, "user_telegram_id": 700021, "days_left": 1, "custom_name": "K21"},
        {"vpn_key_id": 22, "user_id": 22, "user_telegram_id": 700022, "days_left": 1, "custom_name": "K22"},
        {"vpn_key_id": 23, "user_id": 23, "user_telegram_id": 700023, "days_left": 3, "custom_name": "K23"},
    ])
    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg_id, kind: True)
    monkeypatch.setattr(scheduler, "is_notification_sent_today", lambda key_id, stage, days: False)
    monkeypatch.setattr(scheduler, "log_notification_sent", lambda key_id, stage: logged.append((key_id, stage)))
    monkeypatch.setattr(scheduler, "send_to_user", fake_send)
    monkeypatch.setenv("WEBAPP_URL", "https://sub.arccnet.space")

    import bot.services.notifications as notifications
    monkeypatch.setattr(notifications, "render_template", lambda key, default, params: (default.replace("%дней%", params["%дней%"]), None))

    asyncio.run(scheduler.check_and_send_expiry_notifications(AsyncMock()))

    assert len(sent_calls) == 3
    by_tg = {tg_id: (text, kb) for tg_id, text, kb in sent_calls}

    # User 21 (eligible expiring_1d): replaced button with WebApp Standard 1m + preservation note + telemetry
    txt21, kb21 = by_tg[700021]
    btn21 = kb21.inline_keyboard[0][0]
    assert btn21.text == "Продлить на месяц за 145 ₽"
    assert btn21.web_app is not None
    assert "screen=tariffs&product=standard&months=1&offer_entry=trial_pre_expiry_tg" in btn21.web_app.url
    assert "Оставшиеся дни триала сохранятся. Подписка добавит 30 дней к текущему сроку" in txt21
    ev21 = [r[0] for r in conn.execute("SELECT event_type FROM trial_pre_expiry_events WHERE user_id = 21 ORDER BY id")]
    assert ev21 == ["eligible_first", "offer_shown_telegram"]

    # User 22 (already paid) & User 23 (expiring_3d): standard callback button preserved
    _, kb22 = by_tg[700022]
    assert kb22.inline_keyboard[0][0].callback_data == "key_renew:22"
    _, kb23 = by_tg[700023]
    assert kb23.inline_keyboard[0][0].callback_data == "key_renew:23"
    assert ("21", "expiring_1d") not in logged
    assert (21, "expiring_1d") in logged
    assert (23, "expiring_3d") in logged


def test_14_day_observational_metrics_completed_windows_only(monkeypatch):
    conn = _make_db()
    _patch_db(monkeypatch, conn)
    now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)

    # User 31: eligible 20 days ago, paid 145 RUB within 14 days (counted)
    # User 32: eligible 18 days ago, did not pay (counted in denominator)
    # User 33: eligible 5 days ago, paid 145 RUB (immature window -> excluded from completed cohort!)
    for uid in (31, 32, 33):
        conn.execute("INSERT INTO users (id, telegram_id, used_trial) VALUES (?, ?, 1)", (uid, 80000 + uid))

    pre_expiry.record_offer_event(31, "eligible_first", surface="webapp", occurred_at=now - timedelta(days=20))
    pre_expiry.record_offer_event(31, "offer_shown_webapp", surface="webapp", occurred_at=now - timedelta(days=20))
    pre_expiry.record_offer_event(31, "offer_clicked_webapp", surface="webapp", occurred_at=now - timedelta(days=19))
    pre_expiry.record_offer_event(31, "order_created", surface="webapp", order_id="o31", occurred_at=now - timedelta(days=19))
    conn.execute("""
        INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type)
        VALUES (31, 12, 'o31', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')
    """, ((now - timedelta(days=19)).strftime("%Y-%m-%d %H:%M:%S"),))

    pre_expiry.record_offer_event(32, "eligible_first", surface="telegram", occurred_at=now - timedelta(days=18))
    pre_expiry.record_offer_event(32, "offer_shown_telegram", surface="telegram", occurred_at=now - timedelta(days=18))

    pre_expiry.record_offer_event(33, "eligible_first", surface="webapp", occurred_at=now - timedelta(days=5))
    conn.execute("""
        INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type)
        VALUES (33, 12, 'o33', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')
    """, ((now - timedelta(days=4)).strftime("%Y-%m-%d %H:%M:%S"),))

    metrics = pre_expiry.get_trial_pre_expiry_metrics(window_days=14, now=now)
    assert metrics["method"] == "observational_no_control_group"
    assert metrics["eligible_users"] == 2
    assert metrics["immature_eligible_users"] == 1
    assert metrics["first_paid_users"] == 1
    assert metrics["first_paid_rate"] == 0.5
    assert metrics["first_paid_revenue_rub"] == 145.0
    assert metrics["revenue_per_eligible_rub"] == 72.5
    assert metrics["diagnostics"]["offer_shown_webapp"] == 1
    assert metrics["diagnostics"]["offer_shown_telegram"] == 1
    assert metrics["diagnostics"]["offer_clicked_webapp"] == 1
    assert metrics["diagnostics"]["order_created"] == 1
