"""Unit and integration tests for the disabled-by-default first-purchase 10% discount A/B pilot."""

from __future__ import annotations

import asyncio
import concurrent.futures
import sqlite3
import sys
import threading
import types
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

if "config" not in sys.modules:
    _cfg = types.ModuleType("config")
    _cfg.GITHUB_REPO_URL = "https://github.com/progress1ve/ArcVPN.git"
    _cfg.SUBSCRIPTION_URL = "https://sub.arccnet.space"
    _cfg.DATABASE_PATH = ":memory:"
    _cfg.RETRY_CONFIG = {"max_retries": 1, "base_delay": 0.01, "max_delay": 0.05}
    _cfg.ADMIN_IDS = []
    _cfg.DEFAULT_LIMIT_IP = 3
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
import database.db_first_purchase_discount as discount_pilot
import database.db_trial_pre_expiry as pre_expiry
from database.migrations import run_migrations


class _SyncExec:
    def run(self, coro, timeout=45):
        return asyncio.run(coro)


class _DummyRemnaClient:
    def __init__(self, *args, **kwargs):
        pass

    async def close(self):
        return None


def _pick_user_id(target_variant: str, *, start: int = 100) -> int:
    uid = start
    while discount_pilot.assign_variant_for_user(uid) != target_variant:
        uid += 1
    return uid


def _setup_migrated_db(monkeypatch, tmp_path, name: str = "pilot.sqlite3"):
    db_file = tmp_path / name
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)
    run_migrations()
    with db_conn.get_db() as conn:
        std_1m = conn.execute(
            "SELECT id FROM tariffs WHERE is_active = 1 AND product_code = 'standard' AND period_months = 1 LIMIT 1"
        ).fetchone()
        assert std_1m is not None
        std_1m_id = int(std_1m["id"])
        std_3m = conn.execute(
            "SELECT id FROM tariffs WHERE is_active = 1 AND product_code = 'standard' AND period_months = 3 LIMIT 1"
        ).fetchone()
        std_3m_id = int(std_3m["id"]) if std_3m else None
        conn.execute("UPDATE tariffs SET price_rub = 145 WHERE id = ?", (std_1m_id,))
        trial_tid_row = conn.execute("SELECT value FROM settings WHERE key = 'trial_tariff_id'").fetchone()
        trial_tid = int(trial_tid_row["value"]) if trial_tid_row and str(trial_tid_row["value"]).isdigit() else 3
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yookassa_sbp_recurring_enabled', '1')")
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yookassa_recurring_enabled', '1')")
    return db_file, std_1m_id, std_3m_id, trial_tid


def _insert_connected_trial_user(
    uid: int,
    *,
    trial_tid: int,
    expires_at: datetime,
    telegram_id: int | None = None,
    key_id: int | None = None,
    traffic_used: int = 4096,
):
    tg_id = telegram_id if telegram_id is not None else 700000 + uid
    kid = key_id if key_id is not None else 5000 + uid
    exp_str = expires_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO users (id, telegram_id, username, used_trial, device_limit, lte_quota_gb) "
            "VALUES (?, ?, ?, 1, 2, 10)",
            (uid, tg_id, f"u_{uid}"),
        )
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (kid, uid, trial_tid, exp_str, traffic_used, f"sub-trial-{kid}"),
        )
        conn.execute(
            "INSERT INTO trial_entitlements (user_id, tariff_id, status, vpn_key_id) "
            "VALUES (?, ?, 'active', ?)",
            (uid, trial_tid, kid),
        )
    return tg_id, kid


def _set_pilot_flags(
    *,
    enabled: str = "0",
    enroll_new: str = "0",
    reminder: str = "0",
    sequence: str = "0",
) -> None:
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (discount_pilot.SETTING_ENABLED, enabled),
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (discount_pilot.SETTING_ENROLL_NEW, enroll_new),
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (discount_pilot.SETTING_REMINDER_ENABLED, reminder),
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (discount_pilot.SETTING_SEQUENCE_ENABLED, sequence),
        )


def _stub_external_boundaries(monkeypatch, api, *, yk_create, yk_details):
    monkeypatch.setattr(api, "create_yookassa_qr_payment", yk_create)
    monkeypatch.setattr(api, "get_yookassa_payment_details", yk_details)
    monkeypatch.setattr(billing, "get_yookassa_payment_details", yk_details)
    monkeypatch.setattr(api, "_get_bot_username", lambda: "arcvpnnbot")
    monkeypatch.setattr(api, "ASYNC_EXECUTOR", _SyncExec())
    monkeypatch.setattr(vpn_api, "push_key_to_panel", AsyncMock(return_value=True))
    monkeypatch.setattr(
        remnawave_stats,
        "remnawave_authority_config",
        lambda: {"panel_api_url": "https://remna.test", "panel_api_token": "tok"},
    )
    monkeypatch.setattr(remnawave_panel, "RemnawaveClient", _DummyRemnaClient)
    monkeypatch.setattr(lte_identity, "provision_lte_identity", AsyncMock(return_value=None))
    monkeypatch.setattr(billing, "_notify_referral_bonus", AsyncMock(return_value=None))


def test_default_off_no_assignments_no_price_change_and_stage1_intact(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_off.sqlite3")
    import subscription_api as api

    # Defaults from migration_79 must all be OFF ('0')
    assert discount_pilot.is_pilot_enabled() is False
    assert discount_pilot.is_pilot_enrollment_enabled() is False
    assert discount_pilot.is_pilot_reminder_enabled() is False
    assert discount_pilot.is_sequence_enabled() is False
    assert discount_pilot.is_discount_enabled() is False

    now = datetime.now(timezone.utc)
    uid = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=10)
    tg_id, kid = _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))

    assert discount_pilot.get_first_purchase_discount_offer(uid, now=now, allow_assign=True) is None
    assert discount_pilot.scan_and_assign_discount_pilot_users(now=now) == 0
    assert discount_pilot.get_user_assignment(uid) is None

    # Existing Stage 1 pre-expiry offer stays intact at 145 RUB
    stage1 = pre_expiry.get_trial_pre_expiry_offer(uid, now=now)
    assert stage1 is not None and stage1["price_rub"] == 145

    captured_amounts = []

    async def fake_create_yk(**kw):
        captured_amounts.append(kw["amount_rub"])
        return {"yookassa_payment_id": "yk-off-1", "qr_url": "https://yk.test/off", "status": "pending"}

    async def fake_yk_details(payment_id):
        return {"id": payment_id, "status": "pending", "amount": {"value": "145.00", "currency": "RUB"}}

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)
    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)

    client = api.app.test_client()
    acc = client.get("/api/account").get_json()
    assert acc["trial_pre_expiry_offer"] is not None
    assert acc["first_purchase_discount_offer"] is None

    # Explicit discount request while disabled fails closed (409)
    rej = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert rej.status_code == 409
    assert rej.get_json()["error"] == "offer_not_available"

    # Normal checkout succeeds at ordinary 145 RUB without creating any assignment
    resp = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "offer_code": "trial_pre_expiry_std_1m",
        "offer_vpn_key_id": kid,
    })
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["amount_cents"] == 14500
    assert body["amount_rub"] == 145
    assert body["discount_cents"] == 0
    assert body["offer_code"] is None
    assert captured_amounts == [145]
    assert discount_pilot.get_user_assignment(uid) is None


def test_kopeck_math_yookassa_payload_dynamic_catalog_and_msk(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_kopecks.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")

    assert discount_pilot.compute_discounted_price_cents(14500, 10) == (13050, 1450)
    assert discount_pilot.format_rub_from_cents(13050) == "130,50 ₽"
    assert discount_pilot.format_rub_from_cents(14500) == "145 ₽"

    # Verify create_yookassa_qr_payment sends exact "130.50" in amount and receipt (never 131.00)
    sent_payloads = []

    async def fake_yk_post(url, payload, headers):
        sent_payloads.append(payload)
        return {
            "id": "yk-kopeck-1",
            "status": "pending",
            "confirmation": {"confirmation_url": "https://yk.test/13050"},
        }

    monkeypatch.setattr(billing, "get_yookassa_credentials", lambda: ("shop1", "secret1"))
    monkeypatch.setattr(billing, "_yookassa_post", fake_yk_post)
    asyncio.run(billing.create_yookassa_qr_payment(
        amount_rub=Decimal("130.50"),
        order_id="00KOP1",
        description="ArcVPN — Стандарт · 1 мес.",
        bot_name="arcvpnnbot",
    ))
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["amount"]["value"] == "130.50"
    assert sent_payloads[0]["receipt"]["items"][0]["amount"]["value"] == "130.50"

    t0 = datetime(2026, 12, 10, 9, 30, 0, tzinfo=timezone.utc)
    uid_disc = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=20)
    uid_ctrl = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=20)
    _insert_connected_trial_user(uid_disc, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))
    _insert_connected_trial_user(uid_ctrl, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))

    offer_disc = discount_pilot.get_first_purchase_discount_offer(uid_disc, now=t0, allow_assign=True)
    offer_ctrl = discount_pilot.get_first_purchase_discount_offer(uid_ctrl, now=t0, allow_assign=True)

    assert offer_disc is not None
    assert offer_disc["variant"] == discount_pilot.VARIANT_DISCOUNT_10
    assert offer_disc["has_discount"] is True
    assert offer_disc["base_amount_cents"] == 14500
    assert offer_disc["discount_cents"] == 1450
    assert offer_disc["final_amount_cents"] == 13050
    assert offer_disc["final_price_formatted"] == "130,50 ₽"
    assert offer_disc["button_text"] == "Продлить на месяц за 130,50 ₽"
    assert offer_disc["expires_at_utc"] == "2026-12-13 09:30:00"
    assert offer_disc["expires_at_msk"] == "13.12.2026 в 12:30 МСК"

    assert offer_ctrl is not None
    assert offer_ctrl["variant"] == discount_pilot.VARIANT_CONTROL
    assert offer_ctrl["has_discount"] is False
    assert offer_ctrl["final_amount_cents"] == 14500
    assert offer_ctrl["button_text"] == "Продлить на месяц за 145 ₽"

    # Catalog price change updates both base and discounted prices dynamically
    with db_conn.get_db() as conn:
        conn.execute("UPDATE tariffs SET price_rub = 179 WHERE id = ?", (std_1m_id,))
    updated_disc = discount_pilot.get_first_purchase_discount_offer(uid_disc, now=t0 + timedelta(hours=1))
    updated_ctrl = discount_pilot.get_first_purchase_discount_offer(uid_ctrl, now=t0 + timedelta(hours=1))
    assert updated_disc["base_amount_cents"] == 17900
    assert updated_disc["discount_cents"] == 1790
    assert updated_disc["final_amount_cents"] == 16110
    assert updated_disc["final_price_formatted"] == "161,10 ₽"
    assert updated_disc["expires_at_utc"] == "2026-12-13 09:30:00"  # timer never resets
    assert updated_ctrl["final_amount_cents"] == 17900


def test_stop_new_enrollments_preserves_existing_72h_offer(monkeypatch, tmp_path):
    _, _, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_drain.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")

    t0 = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)
    uid_existing = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=40)
    uid_new = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=uid_existing + 1)
    _insert_connected_trial_user(uid_existing, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))
    _insert_connected_trial_user(uid_new, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))

    # Enroll user A while enrollment is open
    offer_a = discount_pilot.get_first_purchase_discount_offer(uid_existing, now=t0, allow_assign=True)
    assert offer_a is not None and offer_a["has_discount"] is True

    # Stop new assignments while keeping pilot active for draining issued offers
    _set_pilot_flags(enabled="1", enroll_new="0", reminder="0")

    assert discount_pilot.get_first_purchase_discount_offer(uid_new, now=t0 + timedelta(hours=1), allow_assign=True) is None
    assert discount_pilot.scan_and_assign_discount_pilot_users(now=t0 + timedelta(hours=1)) == 0
    assert discount_pilot.get_user_assignment(uid_new) is None

    # User A keeps their full 72h offer even after their 30h trial has expired (at +60h)
    still_active = discount_pilot.get_first_purchase_discount_offer(uid_existing, now=t0 + timedelta(hours=60))
    assert still_active is not None
    assert still_active["final_amount_cents"] == 13050
    assert still_active["expires_at_utc"] == offer_a["expires_at_utc"]

    # Expired exactly at +72h
    assert discount_pilot.get_first_purchase_discount_offer(uid_existing, now=t0 + timedelta(hours=72)) is None


def test_concurrent_requests_canceled_retry_duplicate_confirm_and_next_purchase(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_integration.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    trial_exp = now + timedelta(hours=20)
    uid = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=60)
    tg_id, kid = _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=trial_exp)

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)

    yk_counter = {"n": 0}
    yk_state: dict[str, dict] = {}
    yk_created_amounts: dict[str, Decimal | int] = {}

    async def fake_create_yk(**kw):
        yk_counter["n"] += 1
        pid = f"yk-disc-{yk_counter['n']}"
        yk_created_amounts[pid] = kw["amount_rub"]
        yk_state[pid] = {
            "id": pid,
            "status": "pending",
            "amount": {"value": f"{Decimal(str(kw['amount_rub'])):.2f}", "currency": "RUB"},
        }
        return {"yookassa_payment_id": pid, "qr_url": f"https://yk.test/{pid}", "status": "pending"}

    async def fake_yk_details(payment_id):
        return yk_state[payment_id]

    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)

    # 1) Enroll via /api/account and confirm Stage 1 + Pilot 1 coexist cleanly
    client = api.app.test_client()
    acc = client.get("/api/account").get_json()
    assert acc["trial_pre_expiry_offer"]["price_rub"] == 145
    assert acc["first_purchase_discount_offer"]["variant"] == "discount_10"
    assert acc["first_purchase_discount_offer"]["final_amount_cents"] == 13050

    # 2) Two simultaneous checkout requests -> strictly ONE succeeds at 13050, other gets 409
    barrier = threading.Barrier(2)

    def fire_checkout():
        barrier.wait()
        with api.app.test_client() as thread_client:
            return thread_client.post("/api/payments/sbp", json={
                "tariff_id": std_1m_id,
                "devices": 3,
                "lte_gb": 45,
                "offer_code": "trial_pre_expiry_std_1m",
                "offer_vpn_key_id": kid,
                "discount_offer_code": discount_pilot.OFFER_CODE,
            })

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = list(pool.map(lambda _: fire_checkout(), range(2)))

    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409]
    winner = r1 if r1.status_code == 200 else r2
    loser = r2 if r1.status_code == 200 else r1
    assert loser.get_json()["error"] == "offer_not_available"

    order_1 = winner.get_json()["order_id"]
    assert winner.get_json()["amount_cents"] == 13050
    assert winner.get_json()["amount_rub"] == 130.5
    assert winner.get_json()["discount_cents"] == 1450
    assert winner.get_json()["offer_code"] == discount_pilot.OFFER_CODE

    with db_conn.get_db() as conn:
        p1 = dict(conn.execute("SELECT * FROM payments WHERE order_id = ?", (order_1,)).fetchone())
        assert p1["amount_cents"] == 13050
        assert p1["discount_cents"] == 1450
        assert p1["renewal_amount_cents"] == 14500
        assert p1["renewal_period_days"] == 30
        assert p1["offer_code"] == discount_pilot.OFFER_CODE
        pid_1 = p1["yookassa_payment_id"]
        assert yk_created_amounts[pid_1] == Decimal("130.50")

    # 3) Unverified canceled webhook (YooKassa still says pending) MUST NOT release claim
    wh_fake = client.post("/api/payments/yookassa/webhook", json={
        "event": "payment.canceled",
        "object": {"id": pid_1},
    })
    assert wh_fake.status_code == 200
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == order_1

    # 4) Provider-confirmed cancellation releases claim WITHOUT mutating general payments.status
    yk_state[pid_1]["status"] = "canceled"
    st_cancel = client.get(f"/api/payments/sbp/{order_1}")
    assert st_cancel.status_code == 200
    assert st_cancel.get_json()["status"] == "canceled"
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] is None
    with db_conn.get_db() as conn:
        assert conn.execute("SELECT status FROM payments WHERE order_id = ?", (order_1,)).fetchone()[0] == "canceled"

    # 5) Retry succeeds at 130,50 ₽ (with auto_renew=True on bank_card to test recurring regular price)
    retry = client.post("/api/payments/card", json={
        "tariff_id": std_1m_id,
        "devices": 3,
        "lte_gb": 45,
        "auto_renew": True,
        "offer_code": "trial_pre_expiry_std_1m",
        "offer_vpn_key_id": kid,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert retry.status_code == 200
    order_2 = retry.get_json()["order_id"]
    assert order_2 != order_1
    assert retry.get_json()["amount_cents"] == 13050

    with db_conn.get_db() as conn:
        pid_2 = conn.execute("SELECT yookassa_payment_id FROM payments WHERE order_id = ?", (order_2,)).fetchone()[0]

    # 6) Confirm payment via status endpoint + duplicate process_payment_order idempotency
    yk_state[pid_2] = {
        "id": pid_2,
        "status": "succeeded",
        "amount": {"value": "130.50", "currency": "RUB"},
        "payment_method": {"saved": True, "id": "pm-disc-1", "type": "bank_card", "card": {"last4": "4242"}},
    }
    st_ok = client.get(f"/api/payments/sbp/{order_2}")
    assert st_ok.status_code == 200
    assert st_ok.get_json()["applied"] is True

    # Repeat confirmation must be strictly idempotent (no double +30d)
    ok_dup, msg_dup, order_dup = asyncio.run(billing.process_payment_order(order_2))
    assert ok_dup is True
    assert order_dup["fulfillment_status"] == "applied"
    assert "уже был обработан" in msg_dup

    with db_conn.get_db() as conn:
        exp_str = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = ?", (kid,)).fetchone()[0]
        rec = dict(conn.execute("SELECT * FROM recurring_payment_methods WHERE user_id = ? AND active = 1", (uid,)).fetchone())
        te_status = conn.execute("SELECT status FROM trial_entitlements WHERE user_id = ?", (uid,)).fetchone()[0]
        evs = [r[0] for r in conn.execute("SELECT event_type FROM trial_pre_expiry_events WHERE user_id = ?", (uid,)).fetchall()]

    new_exp = datetime.strptime(exp_str[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    assert abs((new_exp - (trial_exp + timedelta(days=30))).total_seconds()) < 2
    assert rec["amount_cents"] == 14500  # recurring renews at ordinary 145 RUB, NOT 130.50!
    assert rec["period_days"] == 30
    assert te_status == "completed"
    assert discount_pilot.get_user_assignment(uid)["redeemed_order_id"] == order_2
    assert "order_created" in evs and "provider_payment_created" in evs

    # 7) Next purchase after first commercial payment is ordinary 145 RUB
    acc_after = client.get("/api/account").get_json()
    assert acc_after["first_purchase_discount_offer"] is None
    assert acc_after["trial_pre_expiry_offer"] is None

    next_normal = client.post("/api/payments/sbp", json={"tariff_id": std_1m_id})
    assert next_normal.status_code == 200
    assert next_normal.get_json()["amount_cents"] == 14500
    assert next_normal.get_json()["discount_cents"] == 0
    assert next_normal.get_json()["offer_code"] is None

    next_explicit_disc = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert next_explicit_disc.status_code == 409


def test_no_stacking_non_standard_tariffs_expiry_and_control_group(monkeypatch, tmp_path):
    _, std_1m_id, std_3m_id, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_guards.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    uid_disc = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=100)
    uid_ctrl = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=100)
    tg_disc, _ = _insert_connected_trial_user(uid_disc, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))
    tg_ctrl, _ = _insert_connected_trial_user(uid_ctrl, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))

    # Create a normal promocode (20 RUB fixed) to test non-stacking
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO promocodes (code, discount_rub, max_uses, expires_at, created_at, discount_type, discount_percent, is_active) "
            "VALUES ('EXTRA20', 20, 100, '2027-12-31T00:00:00', CURRENT_TIMESTAMP, 'fixed', 0, 1)"
        )

    async def fake_create_yk(**kw):
        return {"yookassa_payment_id": f"yk-g-{kw['order_id']}", "qr_url": "https://yk.test/g", "status": "pending"}

    async def fake_yk_details(payment_id):
        return {"id": payment_id, "status": "pending", "amount": {"value": "145.00", "currency": "RUB"}}

    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)

    # Enroll both users
    assert discount_pilot.get_first_purchase_discount_offer(uid_disc, now=now, allow_assign=True)["has_discount"] is True
    assert discount_pilot.get_first_purchase_discount_offer(uid_ctrl, now=now, allow_assign=True)["has_discount"] is False

    client = api.app.test_client()

    # Discount user: cannot stack promocode + 10% pilot discount
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_disc)
    stacked = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "promocode": "EXTRA20",
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert stacked.status_code == 409

    # Promocode alone applies ONLY promocode (145 - 20 = 125 RUB), never stacks 10%
    promo_only = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "promocode": "EXTRA20",
    })
    assert promo_only.status_code == 200
    assert promo_only.get_json()["amount_cents"] == 12500
    assert promo_only.get_json()["offer_code"] is None
    assert discount_pilot.get_user_assignment(uid_disc)["claimed_order_id"] is None

    # Non-monthly Standard (3 months) does NOT receive 10% discount
    if std_3m_id is not None:
        rej_3m = client.post("/api/payments/sbp", json={
            "tariff_id": std_3m_id,
            "discount_offer_code": discount_pilot.OFFER_CODE,
        })
        assert rej_3m.status_code == 409
        ok_3m = client.post("/api/payments/sbp", json={"tariff_id": std_3m_id})
        assert ok_3m.status_code == 200
        assert ok_3m.get_json()["offer_code"] is None

    # Custom tariff does NOT receive 10% discount
    rej_custom = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "custom": True,
        "devices": 4,
        "lte_gb": 45,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert rej_custom.status_code == 409

    # Expired 72h offer -> 409 on explicit discount, normal 14500 on regular checkout
    expired_str = (now - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_db() as conn:
        conn.execute(
            "UPDATE first_purchase_discount_assignments SET expires_at = ? WHERE user_id = ?",
            (expired_str, uid_disc),
        )
    rej_exp = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert rej_exp.status_code == 409
    ok_exp = client.post("/api/payments/sbp", json={"tariff_id": std_1m_id})
    assert ok_exp.status_code == 200
    assert ok_exp.get_json()["amount_cents"] == 14500
    assert ok_exp.get_json()["offer_code"] is None

    # Control user: always pays 14500 and cannot claim discount
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_ctrl)
    rej_ctrl = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert rej_ctrl.status_code == 409
    ok_ctrl = client.post("/api/payments/sbp", json={"tariff_id": std_1m_id})
    assert ok_ctrl.status_code == 200
    assert ok_ctrl.get_json()["amount_cents"] == 14500
    assert ok_ctrl.get_json()["offer_code"] is None


def test_reminder_24h_before_expiry_max_once_and_off_by_default(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_reminder.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")

    t0 = datetime(2026, 12, 10, 10, 0, 0, tzinfo=timezone.utc)
    uid_early = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=200)
    uid_due = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=uid_early + 1)
    uid_paid = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=uid_due + 1)
    uid_ctrl = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=200)

    _insert_connected_trial_user(uid_early, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))
    tg_due, _ = _insert_connected_trial_user(uid_due, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))
    _insert_connected_trial_user(uid_paid, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))
    _insert_connected_trial_user(uid_ctrl, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))

    # Enroll users at t0 (expires at t0 + 72h) and uid_early at t0 + 5h (expires at t0 + 77h)
    discount_pilot.get_first_purchase_discount_offer(uid_due, now=t0, allow_assign=True)
    discount_pilot.get_first_purchase_discount_offer(uid_paid, now=t0, allow_assign=True)
    discount_pilot.get_first_purchase_discount_offer(uid_ctrl, now=t0, allow_assign=True)
    discount_pilot.get_first_purchase_discount_offer(uid_early, now=t0 + timedelta(hours=5), allow_assign=True)

    # Mark uid_paid as already having a commercial payment
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, 'paid-rem-1', 'yookassa_qr', 13050, 30, 'paid', ?, 'renew')",
            (uid_paid, std_1m_id, (t0 + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    sent = []

    async def fake_send(bot, telegram_id, text, reply_markup=None, photo=None):
        sent.append((telegram_id, text, reply_markup))
        return True

    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg_id, kind: True)
    monkeypatch.setattr(scheduler, "send_to_user", fake_send)
    monkeypatch.setenv("WEBAPP_URL", "https://sub.arccnet.space")

    t_check = t0 + timedelta(hours=49)  # 23h left for uid_due/uid_paid/uid_ctrl; 28h left for uid_early

    # Reminder switch OFF by default -> sends 0
    assert asyncio.run(scheduler.send_first_purchase_discount_reminders(AsyncMock(), now=t_check)) == 0
    assert sent == []

    # Enable reminder -> sends strictly ONCE to uid_due only
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="1")
    count1 = asyncio.run(scheduler.send_first_purchase_discount_reminders(AsyncMock(), now=t_check))
    assert count1 == 1
    assert len(sent) == 1
    assert sent[0][0] == tg_due
    assert "130,50 ₽" in sent[0][1]
    assert "145 ₽" in sent[0][1]
    assert "13.12.2026 в 13:00 МСК" in sent[0][1]
    assert sent[0][2].inline_keyboard[0][0].text == "Продлить на месяц за 130,50 ₽"

    # Repeat call inside the same 24h window -> 0 duplicates (strictly max 1)
    count2 = asyncio.run(scheduler.send_first_purchase_discount_reminders(AsyncMock(), now=t_check + timedelta(hours=1)))
    assert count2 == 0
    assert len(sent) == 1


def test_metrics_14d_overall_and_by_group_exact_kopecks(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_metrics.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")

    t_old = datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc)
    t_recent = datetime(2026, 12, 5, 10, 0, 0, tzinfo=timezone.utc)
    t_eval = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)

    c1 = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=300)
    c2 = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=c1 + 1)
    c_imm = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=c2 + 1)

    d1 = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=300)
    d2 = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=d1 + 1)
    d_imm = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=d2 + 1)

    for uid in (c1, c2, d1, d2):
        _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=t_old + timedelta(hours=24))
        assert discount_pilot.get_first_purchase_discount_offer(uid, now=t_old, allow_assign=True) is not None

    for uid in (c_imm, d_imm):
        _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=t_recent + timedelta(hours=24))
        assert discount_pilot.get_first_purchase_discount_offer(uid, now=t_recent, allow_assign=True) is not None

    with db_conn.get_db() as conn:
        # c1 paid 145.00 within 14d
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, 'm-c1', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (c1, std_1m_id, (t_old + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        # c2 paid AFTER 14d window -> must NOT be counted in 14d metrics
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, 'm-c2-late', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (c2, std_1m_id, (t_old + timedelta(days=15)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        # d1 paid 130.50 with discount within 14d (plus a second renewal that must not inflate first-purchase sum)
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type, offer_code, discount_cents) "
            "VALUES (?, ?, 'm-d1-first', 'yookassa_qr', 13050, 30, 'paid', ?, 'renew', ?, 1450)",
            (d1, std_1m_id, (t_old + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"), discount_pilot.OFFER_CODE),
        )
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, 'm-d1-second', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (d1, std_1m_id, (t_old + timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        # d2 paid 145.00 normal within 14d (e.g. after 72h expiry)
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, 'm-d2', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (d2, std_1m_id, (t_old + timedelta(days=5)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    metrics = discount_pilot.get_first_purchase_discount_metrics(window_days=14, now=t_eval)
    assert metrics["window_days"] == 14
    assert metrics["evaluated_at_utc"] == "2026-12-09 12:00:00"
    assert metrics["evaluated_at_msk"] == "09.12.2026 в 15:00 МСК"

    overall = metrics["overall"]
    assert overall["assigned_users"] == 4
    assert overall["immature_assigned_users"] == 2
    assert overall["first_paid_users"] == 3
    assert overall["discounted_first_paid_users"] == 1
    assert overall["first_paid_revenue_cents"] == 42050
    assert overall["first_paid_revenue_rub"] == 420.5

    ctrl = metrics["groups"][discount_pilot.VARIANT_CONTROL]
    assert ctrl["assigned_users"] == 2
    assert ctrl["immature_assigned_users"] == 1
    assert ctrl["first_paid_users"] == 1
    assert ctrl["first_paid_rate"] == 0.5
    assert ctrl["first_paid_revenue_cents"] == 14500
    assert ctrl["first_paid_revenue_rub"] == 145.0
    assert ctrl["revenue_per_assigned_rub"] == 72.5

    disc = metrics["groups"][discount_pilot.VARIANT_DISCOUNT_10]
    assert disc["assigned_users"] == 2
    assert disc["immature_assigned_users"] == 1
    assert disc["first_paid_users"] == 2
    assert disc["discounted_first_paid_users"] == 1
    assert disc["first_paid_rate"] == 1.0
    assert disc["first_paid_revenue_cents"] == 27550
    assert disc["first_paid_revenue_rub"] == 275.5
    assert disc["revenue_per_assigned_rub"] == 137.75


def test_expired_trial_within_72h_discount_and_control_bind_tariff_and_key_without_stage1(monkeypatch, tmp_path):
    _, std_1m_id, std_3m_id, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_expired_trial.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    uid_disc = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=400)
    uid_ctrl = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=400)
    tg_disc, kid_disc = _insert_connected_trial_user(uid_disc, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))
    tg_ctrl, kid_ctrl = _insert_connected_trial_user(uid_ctrl, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))

    other_kid_disc = kid_disc + 1000
    other_kid_ctrl = kid_ctrl + 1000
    other_exp = (now + timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id) VALUES (?, ?, ?, ?, 1024, ?)",
            (other_kid_disc, uid_disc, std_1m_id, other_exp, f"sub-other-{other_kid_disc}"),
        )
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id) VALUES (?, ?, ?, ?, 1024, ?)",
            (other_kid_ctrl, uid_ctrl, std_1m_id, other_exp, f"sub-other-{other_kid_ctrl}"),
        )

    # Enroll both users while trial is still active
    assert discount_pilot.get_first_purchase_discount_offer(uid_disc, now=now, allow_assign=True)["has_discount"] is True
    assert discount_pilot.get_first_purchase_discount_offer(uid_ctrl, now=now, allow_assign=True)["has_discount"] is False

    # Expire both trial keys while keeping their 72h pilot window active
    past_exp = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_db() as conn:
        conn.execute("UPDATE vpn_keys SET expires_at = ? WHERE id IN (?, ?)", (past_exp, kid_disc, kid_ctrl))

    async def fake_create_yk(**kw):
        return {"yookassa_payment_id": f"yk-72h-{kw['order_id']}", "qr_url": "https://yk.test/72h", "status": "pending"}

    async def fake_yk_details(payment_id):
        return {"id": payment_id, "status": "pending", "amount": {"value": "145.00", "currency": "RUB"}}

    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)
    client = api.app.test_client()

    # 1) Discount group after trial expiry: Stage 1 is None, pilot offer is active
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_disc)
    acc_disc = client.get("/api/account").get_json()
    assert acc_disc["trial_pre_expiry_offer"] is None
    assert acc_disc["first_purchase_discount_offer"]["active"] is True
    assert acc_disc["first_purchase_discount_offer"]["has_discount"] is True
    assert acc_disc["first_purchase_discount_offer"]["vpn_key_id"] == kid_disc
    assert acc_disc["first_purchase_discount_offer"]["tariff_id"] == std_1m_id

    # Malformed pilot binding -> 400
    bad_key = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": "not-an-int",
    })
    assert bad_key.status_code == 400
    assert bad_key.get_json()["error"] == "invalid_payment_request"

    # Mismatched key or tariff -> 409 (no silent fallback)
    wrong_key = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": other_kid_disc,
    })
    assert wrong_key.status_code == 409
    assert wrong_key.get_json()["error"] == "offer_not_available"

    if std_3m_id is not None:
        wrong_tariff = client.post("/api/payments/sbp", json={
            "tariff_id": std_1m_id,
            "discount_offer_code": discount_pilot.OFFER_CODE,
            "discount_offer_tariff_id": std_3m_id,
            "discount_offer_vpn_key_id": kid_disc,
        })
        assert wrong_tariff.status_code == 409
        assert wrong_tariff.get_json()["error"] == "offer_not_available"

    # Valid checkout WITHOUT Stage 1 offer_code binds to kid_disc at 130,50 RUB
    ok_disc = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid_disc,
    })
    assert ok_disc.status_code == 200
    disc_body = ok_disc.get_json()
    assert disc_body["amount_cents"] == 13050
    assert disc_body["offer_code"] == discount_pilot.OFFER_CODE
    with db_conn.get_db() as conn:
        p_disc = conn.execute("SELECT vpn_key_id, tariff_id, amount_cents FROM payments WHERE order_id = ?", (disc_body["order_id"],)).fetchone()
        assert int(p_disc["vpn_key_id"]) == kid_disc
        assert int(p_disc["tariff_id"]) == std_1m_id
        assert int(p_disc["amount_cents"]) == 13050

    # 2) Control group after trial expiry: Stage 1 is None, pilot control offer is active
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_ctrl)
    acc_ctrl = client.get("/api/account").get_json()
    assert acc_ctrl["trial_pre_expiry_offer"] is None
    assert acc_ctrl["first_purchase_discount_offer"]["active"] is True
    assert acc_ctrl["first_purchase_discount_offer"]["variant"] == discount_pilot.VARIANT_CONTROL
    assert acc_ctrl["first_purchase_discount_offer"]["has_discount"] is False
    assert acc_ctrl["first_purchase_discount_offer"]["vpn_key_id"] == kid_ctrl

    wrong_ctrl_key = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": other_kid_ctrl,
    })
    assert wrong_ctrl_key.status_code == 409
    assert wrong_ctrl_key.get_json()["error"] == "offer_not_available"

    ok_ctrl = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid_ctrl,
    })
    assert ok_ctrl.status_code == 200
    ctrl_body = ok_ctrl.get_json()
    assert ctrl_body["amount_cents"] == 14500
    assert ctrl_body["discount_cents"] == 0
    assert ctrl_body["offer_code"] is None
    with db_conn.get_db() as conn:
        p_ctrl = conn.execute("SELECT vpn_key_id, tariff_id, amount_cents FROM payments WHERE order_id = ?", (ctrl_body["order_id"],)).fetchone()
        assert int(p_ctrl["vpn_key_id"]) == kid_ctrl
        assert int(p_ctrl["tariff_id"]) == std_1m_id
        assert int(p_ctrl["amount_cents"]) == 14500


def test_provider_timeout_and_save_id_failure_keep_claim_and_retry_idempotently(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_retry.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    uid = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=500)
    tg_id, kid = _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))
    assert discount_pilot.get_first_purchase_discount_offer(uid, now=now, allow_assign=True)["has_discount"] is True

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)
    seen_order_ids: list[str] = []
    mode = {"step": "pre_call_error"}

    async def fake_create_yk(**kw):
        seen_order_ids.append(kw["order_id"])
        if mode["step"] == "pre_call_error":
            raise billing.PaymentPreCallError("missing credentials before HTTP call")
        if mode["step"] == "timeout":
            raise TimeoutError("simulated YooKassa read timeout")
        if mode["step"] == "replay_canceled":
            return {"yookassa_payment_id": f"yk-canceled-{kw['order_id']}", "qr_url": "", "status": "canceled"}
        return {"yookassa_payment_id": f"yk-ok-{kw['order_id']}", "qr_url": f"https://yk.test/{kw['order_id']}", "status": "pending"}

    async def fake_yk_details(payment_id):
        return {"id": payment_id, "status": "pending", "amount": {"value": "130.50", "currency": "RUB"}}

    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)
    client = api.app.test_client()
    req_payload = {
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid,
    }

    # A) Proven pre-call error releases claim cleanly
    r_pre = client.post("/api/payments/sbp", json=req_payload)
    assert r_pre.status_code == 503
    assert r_pre.get_json()["error"] == "payment_provider_unavailable"
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] is None

    # B) Timeout during provider call MUST NOT release claim and MUST NOT mutate payments.status
    seen_order_ids.clear()
    mode["step"] = "timeout"
    r_to = client.post("/api/payments/sbp", json=req_payload)
    assert r_to.status_code == 503
    to_body = r_to.get_json()
    assert to_body["error"] == "payment_reconciliation_pending"
    order_1 = to_body["order_id"]
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == order_1
    with db_conn.get_db() as conn:
        p1 = dict(conn.execute("SELECT status, yookassa_payment_id, fulfillment_error FROM payments WHERE order_id = ?", (order_1,)).fetchone())
        assert p1["status"] == "pending"
        assert p1["yookassa_payment_id"] is None
        assert p1["fulfillment_error"] == discount_pilot.PROVIDER_INIT_UNCONFIRMED

    # Different method while unconfirmed -> 409 payment_reconciliation_pending, claim stays held, no 2nd order
    r_switch = client.post("/api/payments/card", json=req_payload)
    assert r_switch.status_code == 409
    assert r_switch.get_json()["error"] == "payment_reconciliation_pending"
    assert r_switch.get_json()["order_id"] == order_1
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == order_1

    # C) Save provider ID exception and False return MUST NOT release claim; retry reuses SAME order_id
    mode["step"] = "ok"
    real_save = api.save_yookassa_payment_id

    def failing_save_exc(oid, pid):
        raise RuntimeError("sqlite busy while saving provider id")

    monkeypatch.setattr(api, "save_yookassa_payment_id", failing_save_exc)
    r_save_exc = client.post("/api/payments/sbp", json=req_payload)
    assert r_save_exc.status_code == 503
    assert r_save_exc.get_json()["error"] == "payment_reconciliation_pending"
    assert r_save_exc.get_json()["order_id"] == order_1
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == order_1

    monkeypatch.setattr(api, "save_yookassa_payment_id", lambda oid, pid: False)
    r_save_false = client.post("/api/payments/sbp", json=req_payload)
    assert r_save_false.status_code == 503
    assert r_save_false.get_json()["error"] == "payment_reconciliation_pending"
    assert r_save_false.get_json()["order_id"] == order_1
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == order_1

    # Restore save -> safe idempotent retry reuses order_1 (same Idempotence-Key) and succeeds
    monkeypatch.setattr(api, "save_yookassa_payment_id", real_save)
    r_ok = client.post("/api/payments/sbp", json=req_payload)
    assert r_ok.status_code == 200
    assert r_ok.get_json()["order_id"] == order_1
    assert r_ok.get_json()["amount_cents"] == 13050
    assert seen_order_ids == [order_1, order_1, order_1, order_1]
    with db_conn.get_db() as conn:
        p1_after = dict(conn.execute("SELECT status, yookassa_payment_id, fulfillment_error FROM payments WHERE order_id = ?", (order_1,)).fetchone())
        assert p1_after["status"] == "pending"
        assert p1_after["yookassa_payment_id"] == f"yk-ok-{order_1}"
        assert p1_after["fulfillment_error"] is None

    # D) Idempotent replay returning provider-verified canceled without confirmation_url releases claim safely
    async def fake_yk_post_canceled(url, payload, headers):
        return {"id": "yk-rep-cancel-1", "status": "canceled"}

    monkeypatch.setattr(billing, "get_yookassa_credentials", lambda: ("shop1", "secret1"))
    monkeypatch.setattr(billing, "_yookassa_post", fake_yk_post_canceled)
    rep_res = asyncio.run(billing.create_yookassa_qr_payment(
        amount_rub=Decimal("130.50"),
        order_id="00REPC",
        description="ArcVPN — Стандарт · 1 мес.",
        bot_name="arcvpnnbot",
    ))
    assert rep_res["status"] == "canceled"
    assert rep_res["yookassa_payment_id"] == "yk-rep-cancel-1"
    assert rep_res["qr_url"] == ""

    # Release order_1 via provider-confirmed cancel, then test unconfirmed -> replay_canceled -> fresh order
    discount_pilot.release_discount_claim(uid, order_1)
    mode["step"] = "timeout"
    r_to2 = client.post("/api/payments/sbp", json=req_payload)
    assert r_to2.status_code == 503
    order_2 = r_to2.get_json()["order_id"]
    assert order_2 != order_1

    mode["step"] = "replay_canceled"
    r_rep_cancel = client.post("/api/payments/sbp", json=req_payload)
    assert r_rep_cancel.status_code == 409
    assert r_rep_cancel.get_json()["error"] == "payment_canceled"
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] is None
    with db_conn.get_db() as conn:
        p2 = dict(conn.execute("SELECT status, yookassa_payment_id FROM payments WHERE order_id = ?", (order_2,)).fetchone())
        assert p2["status"] == "canceled"
        assert p2["yookassa_payment_id"] == f"yk-canceled-{order_2}"

    mode["step"] = "ok"
    r_fresh = client.post("/api/payments/sbp", json=req_payload)
    assert r_fresh.status_code == 200
    assert r_fresh.get_json()["amount_cents"] == 13050
    assert r_fresh.get_json()["order_id"] != order_2


def test_stage1_validation_before_pilot_db_and_pilot_db_error_isolation(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "pilot_isolation.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    uid = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=600)
    tg_id, kid = _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))

    async def fake_create_yk(**kw):
        return {"yookassa_payment_id": f"yk-iso-{kw['order_id']}", "qr_url": "https://yk.test/iso", "status": "pending"}

    async def fake_yk_details(payment_id):
        return {"id": payment_id, "status": "pending", "amount": {"value": "145.00", "currency": "RUB"}}

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)
    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)

    pilot_db_calls = {"n": 0}

    def broken_pilot_db():
        pilot_db_calls["n"] += 1
        raise sqlite3.OperationalError("simulated pilot db unavailable")

    monkeypatch.setattr(discount_pilot, "get_db", broken_pilot_db)
    client = api.app.test_client()

    # 1) Malformed Stage 1 offer_vpn_key_id fails 400 BEFORE touching pilot DB
    for bad_val in ("abc", "", True, -5, 0, 701.5):
        resp = client.post("/api/payments/sbp", json={
            "tariff_id": std_1m_id,
            "offer_code": "trial_pre_expiry_std_1m",
            "offer_vpn_key_id": bad_val,
        })
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "invalid_payment_request"
    assert pilot_db_calls["n"] == 0

    # 2) Stage 1 key mismatch fails 409 BEFORE touching pilot DB
    mismatch = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "offer_code": "trial_pre_expiry_std_1m",
        "offer_vpn_key_id": kid + 999,
    })
    assert mismatch.status_code == 409
    assert mismatch.get_json()["error"] == "offer_not_available"
    assert pilot_db_calls["n"] == 0

    # 3) Explicit discount checkout with pilot DB error returns safe 503 (never 500, never full-price fallback)
    explicit_err = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
    })
    assert explicit_err.status_code == 503
    assert explicit_err.get_json()["error"] == "offer_temporarily_unavailable"
    assert pilot_db_calls["n"] >= 1
    with db_conn.get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM payments WHERE user_id = ?", (uid,)).fetchone()[0] == 0

    # 4) Ordinary checkout MUST NOT 500 when optional pilot DB read fails
    ordinary = client.post("/api/payments/sbp", json={"tariff_id": std_1m_id})
    assert ordinary.status_code == 200
    ord_body = ordinary.get_json()
    assert ord_body["amount_cents"] == 14500
    assert ord_body["discount_cents"] == 0
    assert ord_body["offer_code"] is None

def test_scheduler_releases_confirmed_cancellation_without_webhook(monkeypatch, tmp_path):
    import subscription_api as api
    from bot.services import scheduler
    from database import requests as db_requests

    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "poll_discount.sqlite3")
    uid = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10)
    telegram_id, _ = _insert_connected_trial_user(
        uid, trial_tid=trial_tid, expires_at=datetime.now(timezone.utc) + timedelta(hours=12),
    )
    _set_pilot_flags(enabled="1", enroll_new="1")
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: telegram_id)
    create_payment = AsyncMock(return_value={
        "yookassa_payment_id": "pilot-poll-provider-sbp",
        "qr_url": "https://yookassa.test/discount",
        "status": "pending",
    })
    _stub_external_boundaries(monkeypatch, api, yk_create=create_payment, yk_details=AsyncMock())
    request_body = {"tariff_id": std_1m_id, "discount_offer_code": discount_pilot.OFFER_CODE}
    with api.app.test_client() as client:
        response = client.post("/api/payments/sbp", json=request_body)
        assert response.status_code == 200
        order_id = response.get_json()["order_id"]

        # Even when ordinary pending payments fill their poller batch, the claim is checked.
        monkeypatch.setattr(db_requests, "get_reconcilable_yookassa_orders", lambda **_: [])
        provider_status = AsyncMock(return_value="pending")
        monkeypatch.setattr(billing, "check_yookassa_payment_status", provider_status)
        fulfillment = AsyncMock()
        monkeypatch.setattr(billing, "process_payment_order", fulfillment)
        asyncio.run(scheduler.reconcile_yookassa_payments(None))
        assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == order_id
        assert not discount_pilot.reconcile_canceled_discount_order(uid, order_id, "different-provider")

        provider_status.return_value = "canceled"
        asyncio.run(scheduler.reconcile_yookassa_payments(None))
        assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] is None
        with db_conn.get_db() as conn:
            status = conn.execute("SELECT status FROM payments WHERE order_id = ?", (order_id,)).fetchone()
        assert status["status"] == "canceled"
        assert not discount_pilot.reconcile_canceled_discount_order(uid, order_id, "pilot-poll-provider-sbp")
        fulfillment.assert_not_awaited()

        create_payment.return_value["yookassa_payment_id"] = "pilot-poll-provider-card"
        retry = client.post("/api/payments/card", json=request_body)
        assert retry.status_code == 200
        assert retry.get_json()["order_id"] != order_id
        assert retry.get_json()["amount_cents"] == 13050
        new_order_id = retry.get_json()["order_id"]
        with db_conn.get_db() as conn:
            conn.execute("UPDATE payments SET status = 'paid', paid_at = CURRENT_TIMESTAMP WHERE order_id = ?",
                         (new_order_id,))
        assert not discount_pilot.reconcile_canceled_discount_order(uid, new_order_id, "pilot-poll-provider-card")
        assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] == new_order_id


def test_sequence_no_ab_exact_72h_48h_windows_and_legacy_isolation(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "seq_windows.sqlite3")
    t0 = datetime(2026, 12, 10, 9, 30, 0, tzinfo=timezone.utc)

    # First enroll one legacy A/B discount_10 user and one legacy control user before enabling sequence.
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0", sequence="0")
    uid_leg_disc = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=700)
    uid_leg_ctrl = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=700)
    _insert_connected_trial_user(uid_leg_disc, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=24))
    _insert_connected_trial_user(uid_leg_ctrl, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=24))
    assert discount_pilot.get_first_purchase_discount_offer(uid_leg_disc, now=t0, allow_assign=True)["has_discount"] is True
    assert discount_pilot.get_first_purchase_discount_offer(uid_leg_ctrl, now=t0, allow_assign=True)["has_discount"] is False

    # Enable unified sequence mode (both users regardless of hash get identical 10% -> 20% sequence).
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0", sequence="1")
    uid_seq_a = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=750)
    uid_seq_b = _pick_user_id(discount_pilot.VARIANT_DISCOUNT_10, start=750)
    _insert_connected_trial_user(uid_seq_a, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))
    _insert_connected_trial_user(uid_seq_b, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=30))

    assert discount_pilot.compute_discounted_price_cents(14500, 10) == (13050, 1450)
    assert discount_pilot.compute_discounted_price_cents(14500, 20) == (11600, 2900)
    assert discount_pilot.format_rub_from_cents(13050) == "130,50 ₽"
    assert discount_pilot.format_rub_from_cents(11600) == "116 ₽"

    for uid in (uid_seq_a, uid_seq_b):
        stage1 = discount_pilot.get_first_purchase_discount_offer(uid, now=t0, allow_assign=True)
        assert stage1 is not None
        assert stage1["experiment_key"] == discount_pilot.SEQUENCE_EXPERIMENT_KEY
        assert stage1["sequence_mode"] is True
        assert stage1["discount_stage"] == 1
        assert stage1["discount_percent"] == 10
        assert stage1["final_amount_cents"] == 13050
        assert stage1["discount_cents"] == 1450
        assert stage1["final_price_formatted"] == "130,50 ₽"
        assert stage1["expires_at_utc"] == "2026-12-13 09:30:00"
        assert stage1["expires_at_msk"] == "13.12.2026 в 12:30 МСК"
        assert "130,50 ₽" in stage1["subtext"]
        assert "13.12.2026 в 12:30 МСК" in stage1["subtext"]

        # Exact boundary: 72h - 1s is still stage 1 (-10%, 13050).
        just_before_72h = discount_pilot.get_first_purchase_discount_offer(
            uid, now=t0 + timedelta(hours=72) - timedelta(seconds=1)
        )
        assert just_before_72h is not None
        assert just_before_72h["discount_stage"] == 1
        assert just_before_72h["discount_percent"] == 10
        assert just_before_72h["final_amount_cents"] == 13050

        # Exact boundary: at 72h transitions directly to stage 2 (-20%, 11600) for 48h (no 15% step).
        at_72h = discount_pilot.get_first_purchase_discount_offer(uid, now=t0 + timedelta(hours=72))
        assert at_72h is not None
        assert at_72h["discount_stage"] == 2
        assert at_72h["discount_percent"] == 20
        assert at_72h["final_amount_cents"] == 11600
        assert at_72h["discount_cents"] == 2900
        assert at_72h["final_price_formatted"] == "116 ₽"
        assert at_72h["button_text"] == "Продлить на месяц за 116 ₽"
        assert at_72h["expires_at_utc"] == "2026-12-15 09:30:00"
        assert at_72h["expires_at_msk"] == "15.12.2026 в 12:30 МСК"
        assert "116 ₽" in at_72h["subtext"]
        assert "15.12.2026 в 12:30 МСК" in at_72h["subtext"]

        # Exact boundary: 120h - 1s is still stage 2 (-20%, 11600).
        just_before_120h = discount_pilot.get_first_purchase_discount_offer(
            uid, now=t0 + timedelta(hours=120) - timedelta(seconds=1)
        )
        assert just_before_120h is not None
        assert just_before_120h["discount_stage"] == 2
        assert just_before_120h["final_amount_cents"] == 11600

        # Exact boundary: at 120h expired -> None.
        assert discount_pilot.get_first_purchase_discount_offer(uid, now=t0 + timedelta(hours=120)) is None

    # Legacy assignments stay on legacy 72h contract and NEVER escalate to 20%.
    assert discount_pilot.get_first_purchase_discount_offer(uid_leg_disc, now=t0 + timedelta(hours=71))["discount_percent"] == 10
    assert discount_pilot.get_first_purchase_discount_offer(uid_leg_disc, now=t0 + timedelta(hours=72)) is None
    assert discount_pilot.get_first_purchase_discount_offer(uid_leg_ctrl, now=t0 + timedelta(hours=71))["has_discount"] is False
    assert discount_pilot.get_first_purchase_discount_offer(uid_leg_ctrl, now=t0 + timedelta(hours=72)) is None

    # Drain mode (enroll_new='0' while pilot='1', sequence='1') blocks new users while keeping existing sequence active.
    _set_pilot_flags(enabled="1", enroll_new="0", reminder="0", sequence="1")
    uid_new = 799
    _insert_connected_trial_user(uid_new, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=20))
    assert discount_pilot.get_first_purchase_discount_offer(uid_new, now=t0 + timedelta(hours=1), allow_assign=True) is None
    assert discount_pilot.get_first_purchase_discount_offer(uid_seq_a, now=t0 + timedelta(hours=80))["final_amount_cents"] == 11600


def test_sequence_checkout_exact_prices_stale_cta_guard_and_active_13050_order_boundary(monkeypatch, tmp_path):
    _, std_1m_id, _, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "seq_checkout.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="0", sequence="1")
    import subscription_api as api
    from database import requests as db_requests

    now = datetime.now(timezone.utc)
    uid = _pick_user_id(discount_pilot.VARIANT_CONTROL, start=800)  # control hash still gets sequence!
    tg_id, kid = _insert_connected_trial_user(uid, trial_tid=trial_tid, expires_at=now + timedelta(hours=20))
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)

    yk_counter = {"n": 0}
    yk_state: dict[str, dict] = {}
    yk_amounts: list[Decimal | int] = []

    async def fake_create_yk(**kw):
        yk_counter["n"] += 1
        pid = f"yk-seq-{yk_counter['n']}"
        yk_amounts.append(kw["amount_rub"])
        yk_state[pid] = {
            "id": pid,
            "status": "pending",
            "amount": {"value": f"{Decimal(str(kw['amount_rub'])):.2f}", "currency": "RUB"},
        }
        return {"yookassa_payment_id": pid, "qr_url": f"https://yk.test/{pid}", "status": "pending"}

    async def fake_yk_details(payment_id):
        return yk_state[payment_id]

    _stub_external_boundaries(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)
    client = api.app.test_client()

    # 1) Enroll via /api/account -> stage 1 (-10%, 13050).
    acc1 = client.get("/api/account").get_json()
    off1 = acc1["first_purchase_discount_offer"]
    assert off1["discount_stage"] == 1
    assert off1["discount_percent"] == 10
    assert off1["final_amount_cents"] == 13050

    # Malformed explicit percent/amount -> 400
    for bad_field in ({"discount_offer_percent": "ten"}, {"discount_offer_amount_cents": -100}):
        bad_resp = client.post("/api/payments/sbp", json={
            "tariff_id": std_1m_id,
            "discount_offer_code": discount_pilot.OFFER_CODE,
            **bad_field,
        })
        assert bad_resp.status_code == 400
        assert bad_resp.get_json()["error"] == "invalid_payment_request"

    # Mismatched explicit stage-2 CTA while in stage 1 -> 409 (no silent 13050 order)
    wrong_stage1 = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_percent": 20,
        "discount_offer_amount_cents": 11600,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid,
    })
    assert wrong_stage1.status_code == 409
    assert wrong_stage1.get_json()["error"] == "offer_not_available"

    # 2) Create active stage-1 order at exact 13050 kop (130,50 RUB).
    r1 = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_percent": 10,
        "discount_offer_amount_cents": 13050,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid,
    })
    assert r1.status_code == 200
    order_1 = r1.get_json()["order_id"]
    assert r1.get_json()["amount_cents"] == 13050
    assert yk_amounts[-1] == Decimal("130.50")

    # 3) Move expires_at 10 minutes into the past -> clock crossed 72h boundary while order_1 (13050) is STILL active!
    past_stage1_end = (now - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_db() as conn:
        conn.execute(
            "UPDATE first_purchase_discount_assignments SET expires_at = ? WHERE user_id = ?",
            (past_stage1_end, uid),
        )
        pid_1 = conn.execute("SELECT yookassa_payment_id FROM payments WHERE order_id = ?", (order_1,)).fetchone()[0]
    assert pid_1 in yk_state

    # Active 130,50 order across 72h boundary: /api/account preserves claimed 13050 terms.
    acc_crossing = client.get("/api/account").get_json()["first_purchase_discount_offer"]
    assert acc_crossing["claim_pending"] is True
    assert acc_crossing["claimed_order_id"] == order_1
    assert acc_crossing["final_amount_cents"] == 13050
    assert acc_crossing["discount_percent"] == 10

    # Must NOT create a new order or mutate order_1's amount when trying stage-2 CTA OR ordinary checkout.
    r_try_20 = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_percent": 20,
        "discount_offer_amount_cents": 11600,
    })
    assert r_try_20.status_code == 409

    r_try_ord = client.post("/api/payments/sbp", json={"tariff_id": std_1m_id})
    assert r_try_ord.status_code == 409

    # Telegram stage 2 MUST NOT be sent while order_1 is reserved!
    sent_tg = []
    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg, kind: True)
    monkeypatch.setattr(scheduler, "send_to_user", AsyncMock(side_effect=lambda *a, **kw: sent_tg.append(a) or True))
    assert asyncio.run(scheduler.send_first_purchase_discount_stage2_offers(AsyncMock(), now=now)) == 0
    assert sent_tg == []

    with db_conn.get_db() as conn:
        rows_after = conn.execute("SELECT order_id, amount_cents, status FROM payments WHERE user_id = ?", (uid,)).fetchall()
        assert len(rows_after) == 1
        assert rows_after[0]["order_id"] == order_1
        assert rows_after[0]["amount_cents"] == 13050
        assert rows_after[0]["status"] == "pending"

    # 4) Scheduled reconciliation still picks up order_1 AFTER stage-1 expires_at (within stage-2 48h window) and frees it on cancel.
    monkeypatch.setattr(db_requests, "get_reconcilable_yookassa_orders", lambda **_: [])
    monkeypatch.setattr(billing, "check_yookassa_payment_status", AsyncMock(return_value="canceled"))
    asyncio.run(scheduler.reconcile_yookassa_payments(None))
    assert discount_pilot.get_user_assignment(uid)["claimed_order_id"] is None

    # 5) Now cleanly in stage 2 (-20%, 11600).
    acc2 = client.get("/api/account").get_json()["first_purchase_discount_offer"]
    assert acc2["discount_stage"] == 2
    assert acc2["discount_percent"] == 20
    assert acc2["final_amount_cents"] == 11600
    assert acc2["final_price_formatted"] == "116 ₽"

    # Stale stage-1 CTA (10% / 13050) MUST be rejected with 409 (never silently create a 11600 order!).
    stale_10 = client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_percent": 10,
        "discount_offer_amount_cents": 13050,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid,
    })
    assert stale_10.status_code == 409
    assert stale_10.get_json()["error"] == "offer_not_available"

    # Valid stage-2 CTA succeeds at exact 11600 kop (116 RUB) with regular 14500 renewal.
    r2 = client.post("/api/payments/card", json={
        "tariff_id": std_1m_id,
        "auto_renew": True,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_percent": 20,
        "discount_offer_amount_cents": 11600,
        "discount_offer_tariff_id": std_1m_id,
        "discount_offer_vpn_key_id": kid,
    })
    assert r2.status_code == 200
    b2 = r2.get_json()
    order_2 = b2["order_id"]
    assert b2["amount_cents"] == 11600
    assert b2["amount_rub"] == 116
    assert b2["discount_cents"] == 2900
    assert b2["discount_percent"] == 20
    assert yk_amounts[-1] == 116

    with db_conn.get_db() as conn:
        p2 = dict(conn.execute("SELECT * FROM payments WHERE order_id = ?", (order_2,)).fetchone())
        assert p2["amount_cents"] == 11600
        assert p2["discount_cents"] == 2900
        assert p2["renewal_amount_cents"] == 14500
        assert p2["vpn_key_id"] == kid
        pid_2 = p2["yookassa_payment_id"]

    # Confirm stage-2 payment -> billing seals redeemed_order_id, saves 14500 recurring, stops all further offers!
    yk_state[pid_2] = {
        "id": pid_2,
        "status": "succeeded",
        "amount": {"value": "116.00", "currency": "RUB"},
        "payment_method": {"saved": True, "id": "pm-seq-20", "type": "bank_card", "card": {"last4": "9999"}},
    }
    st_ok = client.get(f"/api/payments/sbp/{order_2}")
    assert st_ok.status_code == 200
    assert st_ok.get_json()["applied"] is True

    assert discount_pilot.get_user_assignment(uid)["redeemed_order_id"] == order_2
    assert client.get("/api/account").get_json()["first_purchase_discount_offer"] is None
    with db_conn.get_db() as conn:
        rec = dict(conn.execute("SELECT * FROM recurring_payment_methods WHERE user_id = ? AND active = 1", (uid,)).fetchone())
        assert rec["amount_cents"] == 14500

    # Next purchase after redemption is regular 14500; stale stage-2 CTA gets 409.
    assert client.post("/api/payments/sbp", json={
        "tariff_id": std_1m_id,
        "discount_offer_code": discount_pilot.OFFER_CODE,
        "discount_offer_percent": 20,
        "discount_offer_amount_cents": 11600,
    }).status_code == 409
    next_ord = client.post("/api/payments/sbp", json={"tariff_id": std_1m_id})
    assert next_ord.status_code == 200
    assert next_ord.get_json()["amount_cents"] == 14500
    assert next_ord.get_json()["discount_cents"] == 0


def test_sequence_delivery_max_two_messages_suppression_paid_preserved_and_stop_after_purchase(monkeypatch, tmp_path):
    _, std_1m_id, std_3m_id, trial_tid = _setup_migrated_db(monkeypatch, tmp_path, "seq_delivery.sqlite3")
    _set_pilot_flags(enabled="1", enroll_new="1", reminder="1", sequence="1")
    import bot.services.notifications as notifications
    import database.db_trial_winback as winback

    t0 = datetime.now(timezone.utc)
    # 1) Connected sequence trialist (even ID so legacy winback would have targeted them too!)
    uid_seq = 902
    tg_seq, kid_seq = _insert_connected_trial_user(uid_seq, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=65))
    # 2) Connected sequence trialist who pays after stage 1 -> must NOT receive stage 2
    uid_buyer = 904
    tg_buyer, kid_buyer = _insert_connected_trial_user(uid_buyer, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=20))
    # 3) Connected sequence trialist with notifications OFF / bot blocked
    uid_muted = 906
    tg_muted, kid_muted = _insert_connected_trial_user(uid_muted, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=20))
    uid_blocked = 908
    tg_blocked, kid_blocked = _insert_connected_trial_user(uid_blocked, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=20))
    # 4) Ordinary paid subscriber -> MUST keep service expiring_3d and expired notifications
    uid_paid = 910
    tg_paid = 700910
    kid_paid = 5910
    # 5) Legacy user who ALREADY received a 3-month ARCTRIAL20 voucher -> voucher must NOT be revoked!
    uid_old_voucher = 912
    tg_old_voucher, kid_old_voucher = _insert_connected_trial_user(
        uid_old_voucher, trial_tid=trial_tid, expires_at=t0 - timedelta(days=3)
    )

    with db_conn.get_db() as conn:
        conn.execute("UPDATE users SET notify_expiry = 0 WHERE id = ?", (uid_muted,))
        conn.execute("CREATE TABLE IF NOT EXISTS lifecycle_delivery_blocked (user_id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, blocked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO lifecycle_delivery_blocked (user_id, telegram_id) VALUES (?, ?)", (uid_blocked, tg_blocked))
        conn.execute(
            "INSERT INTO users (id, telegram_id, username, used_trial) VALUES (?, ?, 'paid_u', 1)",
            (uid_paid, tg_paid),
        )
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id) VALUES (?, ?, ?, ?, 9999, 'sub-paid-910')",
            (kid_paid, uid_paid, std_1m_id, (t0 + timedelta(hours=65)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.execute(
            "INSERT INTO payments (user_id, vpn_key_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, ?, 'paid-svc-1', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (uid_paid, kid_paid, std_1m_id, (t0 - timedelta(days=27)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.execute(
            "INSERT INTO trial_winback_offers (user_id, sent_at) VALUES (?, ?)",
            (uid_old_voucher, (t0 - timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    sent_log: list[tuple[int, str, object]] = []
    notified_keys: set[tuple[int, str]] = set()

    async def fake_send(bot, telegram_id, text, reply_markup=None, photo=None):
        sent_log.append((int(telegram_id), text, reply_markup))
        return True

    monkeypatch.setattr(scheduler, "get_setting", lambda k, d=None: "3" if k == "notification_days" else d)
    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg, kind: int(tg) != tg_muted)
    monkeypatch.setattr(scheduler, "is_notification_sent_today", lambda kid, stage, days: (int(kid), stage) in notified_keys)
    monkeypatch.setattr(scheduler, "log_notification_sent", lambda kid, stage: notified_keys.add((int(kid), stage)))
    monkeypatch.setattr(scheduler, "send_to_user", fake_send)
    monkeypatch.setattr(notifications, "render_template", lambda key, default, params: (default.replace("%дней%", params.get("%дней%", "")), None))
    monkeypatch.setenv("WEBAPP_URL", "https://sub.arccnet.space")

    # Step A: At 65h left (expiring_3d): sequence trialist is SUPPRESSED; ordinary paid user RECEIVES expiring_3d!
    monkeypatch.setattr(scheduler, "get_expiring_keys", lambda days: [
        {"vpn_key_id": kid_seq, "user_id": uid_seq, "user_telegram_id": tg_seq, "days_left": 3, "custom_name": "Trial"},
        {"vpn_key_id": kid_paid, "user_id": uid_paid, "user_telegram_id": tg_paid, "days_left": 3, "custom_name": "Paid"},
    ])
    asyncio.run(scheduler.check_and_send_expiry_notifications(AsyncMock()))
    assert [tg for tg, _, _ in sent_log] == [tg_paid]

    # Step B: Move uid_seq into final 20h -> enrolls and receives Promo #1 inside expiring_1d (-10%, 130,50 RUB, MSK).
    with db_conn.get_db() as conn:
        conn.execute(
            "UPDATE vpn_keys SET expires_at = ? WHERE id = ?",
            ((t0 + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S"), kid_seq),
        )
    monkeypatch.setattr(scheduler, "get_expiring_keys", lambda days: [
        {"vpn_key_id": kid_seq, "user_id": uid_seq, "user_telegram_id": tg_seq, "days_left": 1, "custom_name": "Trial"},
    ])
    asyncio.run(scheduler.check_and_send_expiry_notifications(AsyncMock()))
    seq_msgs = [(text, kb) for tg, text, kb in sent_log if tg == tg_seq]
    assert len(seq_msgs) == 1
    assert "130,50 ₽" in seq_msgs[0][0]
    assert "145 ₽" in seq_msgs[0][0]
    assert "МСК" in seq_msgs[0][0]
    assert ".." not in seq_msgs[0][0]
    btn1 = seq_msgs[0][1].inline_keyboard[0][0]
    assert btn1.text == "Продлить на месяц за 130,50 ₽"
    assert "offer_entry=first_purchase_discount_10" in btn1.web_app.url

    # Also enroll buyer, muted, blocked at t0.
    for uid in (uid_buyer, uid_muted, uid_blocked):
        assert discount_pilot.get_first_purchase_discount_offer(uid, now=t0, allow_assign=True) is not None

    # Legacy 24h reminder MUST NOT send a second reminder for stage 1 even when trial_price_pilot_reminder_enabled='1'!
    assert asyncio.run(scheduler.send_first_purchase_discount_reminders(AsyncMock(), now=t0 + timedelta(hours=50))) == 0

    # Step C: Trial expires -> service 'expired' notification is SUPPRESSED for sequence trialist, SENT for paid user!
    assert asyncio.run(scheduler.notify_expired_subscription(AsyncMock(), kid_seq, tg_seq, "Trial")) is False
    assert asyncio.run(scheduler.notify_expired_subscription(AsyncMock(), kid_paid, tg_paid, "Paid")) is True

    # Mark uid_buyer as purchased before stage 2 starts.
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO payments (user_id, vpn_key_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, ?, 'buyer-paid-1', 'yookassa_qr', 13050, 30, 'paid', ?, 'renew')",
            (uid_buyer, kid_buyer, std_1m_id, (t0 + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    # Step D: Stage 2 before 72h -> 0 sent; inside [72h, 120h) -> sent ONCE to uid_seq only (not buyer, muted, blocked).
    assert asyncio.run(scheduler.send_first_purchase_discount_stage2_offers(AsyncMock(), now=t0 + timedelta(hours=71))) == 0
    sent_s2_first = asyncio.run(scheduler.send_first_purchase_discount_stage2_offers(AsyncMock(), now=t0 + timedelta(hours=73)))
    assert sent_s2_first == 1

    # Repeat call inside 48h window -> 0 duplicates; after 120h -> 0.
    assert asyncio.run(scheduler.send_first_purchase_discount_stage2_offers(AsyncMock(), now=t0 + timedelta(hours=75))) == 0
    assert asyncio.run(scheduler.send_first_purchase_discount_stage2_offers(AsyncMock(), now=t0 + timedelta(hours=121))) == 0

    seq_msgs_total = [(text, kb) for tg, text, kb in sent_log if tg == tg_seq]
    assert len(seq_msgs_total) == 2  # strictly at most 2 promo/expiry messages!
    assert "116 ₽" in seq_msgs_total[1][0]
    assert "145 ₽" in seq_msgs_total[1][0]
    assert "МСК" in seq_msgs_total[1][0]
    btn2 = seq_msgs_total[1][1].inline_keyboard[0][0]
    assert btn2.text == "Продлить на месяц за 116 ₽"
    assert "offer_entry=first_purchase_discount_20" in btn2.web_app.url

    # Buyer, muted, blocked received 0 stage-2 messages.
    assert [tg for tg, _, _ in sent_log if tg in {tg_buyer, tg_muted, tg_blocked}] == []

    # Step E: Legacy 3-month winback, expired survey, and reminder are suppressed for sequence users,
    # while day-1 survey remains allowed and old delivered ARCTRIAL20 voucher is NOT revoked.
    uid_seq_odd = 913
    tg_seq_odd, kid_seq_odd = _insert_connected_trial_user(uid_seq_odd, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=20))
    uid_seq_even_offer = 914
    tg_seq_even_offer, kid_seq_even_offer = _insert_connected_trial_user(
        uid_seq_even_offer, trial_tid=trial_tid, expires_at=t0 + timedelta(hours=20)
    )
    assert discount_pilot.get_first_purchase_discount_offer(uid_seq_odd, now=t0, allow_assign=True) is not None
    assert discount_pilot.get_first_purchase_discount_offer(uid_seq_even_offer, now=t0, allow_assign=True) is not None

    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('lifecycle_eligible_after', '2020-01-01 00:00:00')"
        )
        for u_id, k_id in ((uid_seq, kid_seq), (uid_seq_odd, kid_seq_odd), (uid_seq_even_offer, kid_seq_even_offer)):
            conn.execute(
                "UPDATE users SET created_at = ? WHERE id = ?",
                ((t0 - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"), u_id),
            )
            conn.execute(
                "UPDATE vpn_keys SET expires_at = ?, last_online_at = ? WHERE id = ?",
                (
                    (t0 - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"),
                    (t0 - timedelta(days=4)).strftime("%Y-%m-%d %H:%M:%S"),
                    k_id,
                ),
            )
        conn.execute(
            "UPDATE trial_entitlements SET activated_at = ? WHERE user_id = ?",
            ((t0 - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"), uid_seq),
        )
        # Simulate a pre-existing winback row for uid_seq to verify reminder is suppressed too.
        conn.execute(
            "INSERT OR REPLACE INTO trial_winback_offers (user_id, sent_at) VALUES (?, ?)",
            (uid_seq, (t0 - timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    fake_bot = AsyncMock()
    asyncio.run(scheduler._send_lifecycle_batch(fake_bot))
    # Only the day-1 rating photo was sent to tg_seq; odd survey, even 3m offer, and winback reminder are all suppressed.
    photo_targets = [call.args[0] for call in fake_bot.send_photo.call_args_list]
    assert photo_targets.count(tg_seq) == 1
    assert tg_seq_odd not in photo_targets
    assert tg_seq_even_offer not in photo_targets
    assert all(call.args[0] not in {tg_seq, tg_seq_odd, tg_seq_even_offer} for call in fake_bot.send_message.call_args_list)

    # Pre-existing delivered ARCTRIAL20 voucher for non-sequence user stays valid!
    if std_3m_id is not None:
        with db_conn.get_db() as conn:
            t3 = dict(conn.execute("SELECT * FROM tariffs WHERE id = ?", (std_3m_id,)).fetchone())
        assert winback.offer_discount(uid_old_voucher, t3, custom=False) is True
