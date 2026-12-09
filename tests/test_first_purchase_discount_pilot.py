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


def _set_pilot_flags(*, enabled: str = "0", enroll_new: str = "0", reminder: str = "0") -> None:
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
