"""Focused unit and SQLite integration tests for the early 10/15/20 first-purchase sequence."""

from __future__ import annotations

import asyncio
import concurrent.futures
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
import bot.services.notifications as notifications
import bot.services.panels.remnawave as remnawave_panel
import bot.services.remnawave_stats as remnawave_stats
import bot.services.scheduler as scheduler
import bot.services.vpn_api as vpn_api
import database.connection as db_conn
import database.db_first_purchase_discount as discount_pilot
from database.migrations import LATEST_VERSION, get_current_version, run_migrations


class _SyncExec:
    def run(self, coro, timeout=45):
        return asyncio.run(coro)


class _DummyRemnaClient:
    def __init__(self, *args, **kwargs):
        pass

    async def close(self):
        return None


def _setup_db(monkeypatch, tmp_path, name: str = "early_seq.sqlite3"):
    db_file = tmp_path / name
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)
    run_migrations()
    assert get_current_version() == LATEST_VERSION
    with db_conn.get_db() as conn:
        tariffs = {}
        rows = conn.execute(
            "SELECT id, product_code, period_months, duration_days, price_rub "
            "FROM tariffs WHERE is_active = 1 AND COALESCE(price_rub, 0) > 0"
        ).fetchall()
        for r in rows:
            code = str(r["product_code"] or "").strip().lower()
            period = int(r["period_months"] or max(1, round(int(r["duration_days"] or 30) / 30)))
            if code in {"economy", "standard", "family"} and period in {1, 3, 6, 12}:
                tariffs[(code, period)] = dict(r)
        trial_tid_row = conn.execute("SELECT value FROM settings WHERE key = 'trial_tariff_id'").fetchone()
        trial_tid = int(trial_tid_row["value"]) if trial_tid_row and str(trial_tid_row["value"]).isdigit() else 3
        admin_row = conn.execute("SELECT id FROM tariffs WHERE is_active = 0 ORDER BY id ASC LIMIT 1").fetchone()
        admin_tid = int(admin_row["id"]) if admin_row else 1
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yookassa_sbp_recurring_enabled', '1')")
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yookassa_recurring_enabled', '1')")
    return db_file, tariffs, trial_tid, admin_tid


def _set_flags(
    *,
    early: str = "0",
    sequence: str = "0",
    pilot: str = "0",
    enroll_new: str = "0",
    reminder: str = "0",
) -> None:
    with db_conn.get_db() as conn:
        for key, val in (
            (discount_pilot.SETTING_EARLY_SEQUENCE_ENABLED, early),
            (discount_pilot.SETTING_SEQUENCE_ENABLED, sequence),
            (discount_pilot.SETTING_ENABLED, pilot),
            (discount_pilot.SETTING_ENROLL_NEW, enroll_new),
            (discount_pilot.SETTING_REMINDER_ENABLED, reminder),
        ):
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, val))


def _insert_25d_trial_user(
    uid: int,
    *,
    trial_tid: int,
    activated_at: datetime,
    trial_days: int = 25,
    extra_days: int = 0,
    identity_source: str = "telegram",
    telegram_id: int | None = None,
    key_id: int | None = None,
    traffic_used: int = 0,
    with_entitlement: bool = True,
    entitlement_activated: bool = True,
):
    tg_id = telegram_id if telegram_id is not None else (800000 + uid if identity_source == "telegram" else -(1000000 + uid))
    kid = key_id if key_id is not None else 6000 + uid
    act_str = activated_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    exp_str = (activated_at + timedelta(days=trial_days + extra_days)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO users (id, telegram_id, username, used_trial, identity_source, device_limit, lte_quota_gb) "
            "VALUES (?, ?, ?, 1, ?, 3, 5)",
            (uid, tg_id, f"u_{uid}", identity_source),
        )
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (kid, uid, trial_tid, exp_str, traffic_used, f"sub-early-{kid}", act_str),
        )
        if with_entitlement:
            conn.execute(
                "INSERT INTO trial_entitlements (user_id, tariff_id, status, vpn_key_id, activated_at) "
                "VALUES (?, ?, 'active', ?, ?)",
                (uid, trial_tid, kid, act_str if entitlement_activated else None),
            )
    return tg_id, kid


def _stub_external(monkeypatch, api, *, yk_create, yk_details):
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


def test_early_sequence_default_off_and_migration_82(monkeypatch, tmp_path):
    _, tariffs, trial_tid, _ = _setup_db(monkeypatch, tmp_path, "early_off.sqlite3")
    import subscription_api as api

    from database.migrations import MIGRATIONS, migration_82
    # The offer must still be installed at migration 82 on later schemas.
    assert MIGRATIONS[82] is migration_82
    assert get_current_version() == LATEST_VERSION >= 82
    assert discount_pilot.is_early_sequence_enabled() is False
    assert discount_pilot.is_discount_enabled() is False
    with db_conn.get_db() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?",
            (discount_pilot.SETTING_EARLY_SEQUENCE_ENABLED,),
        ).fetchone()
        assert row is not None and row["value"] == "0"
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'first_purchase_discount_notifications'"
        ).fetchone()
        assert tbl is not None

    t0 = datetime.now(timezone.utc) - timedelta(hours=80)
    tg_id, kid = _insert_25d_trial_user(10, trial_tid=trial_tid, activated_at=t0)
    assert discount_pilot.get_first_purchase_discount_offer(10, allow_assign=True) is None
    assert discount_pilot.scan_and_assign_discount_pilot_users() == 0
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock())) == 0
    assert discount_pilot.get_user_assignment(10) is None

    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)
    _stub_external(
        monkeypatch,
        api,
        yk_create=AsyncMock(return_value={"yookassa_payment_id": "yk-off-early", "qr_url": "https://yk.test/off", "status": "pending"}),
        yk_details=AsyncMock(return_value={"id": "yk-off-early", "status": "pending", "amount": {"value": "145.00", "currency": "RUB"}}),
    )
    client = api.app.test_client()
    assert client.get("/api/account").get_json()["first_purchase_discount_offer"] is None

    std_1m = tariffs[("standard", 1)]
    for code in ("first_purchase_discount_10", "first_purchase_discount_15", "first_purchase_discount_20"):
        rej = client.post("/api/payments/sbp", json={
            "tariff_id": std_1m["id"],
            "discount_offer_code": code,
            "discount_offer_vpn_key_id": kid,
        })
        assert rej.status_code == 409

    normal = client.post("/api/payments/sbp", json={"tariff_id": std_1m["id"]})
    assert normal.status_code == 200
    assert normal.get_json()["amount_cents"] == int(std_1m["price_rub"]) * 100
    assert normal.get_json()["discount_cents"] == 0


def test_25d_telegram_identification_source_time_extended_expiry_and_exclusions(monkeypatch, tmp_path):
    _, tariffs, trial_tid, _ = _setup_db(monkeypatch, tmp_path, "early_ident.sqlite3")
    _set_flags(early="1")

    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    # 1) Unconnected 25d Telegram trialist with +15d extended expires_at -> eligible, anchored to activated_at (NOT expires_at)
    _, kid_ext = _insert_25d_trial_user(
        101, trial_tid=trial_tid, activated_at=t0, trial_days=25, extra_days=15, traffic_used=0
    )
    off_ext = discount_pilot.get_first_purchase_discount_offer(101, now=t0 + timedelta(hours=72), allow_assign=True)
    assert off_ext is not None
    assert off_ext["early_schedule"] is True
    assert off_ext["discount_percent"] == 10
    assert off_ext["offer_code"] == "first_purchase_discount_10"
    assert off_ext["vpn_key_id"] == kid_ext
    assert off_ext["assigned_at_utc"] == "2026-12-01 10:00:00"
    assert off_ext["expires_at_utc"] == "2026-12-06 10:00:00"  # t0 + 120h
    assert off_ext["expires_at_msk"] == "06.12.2026 в 13:00 МСК"

    # 2) Legacy confirmed 25d trial payment without trial_entitlements -> anchored to payment paid_at
    _, kid_leg_pay = _insert_25d_trial_user(
        102, trial_tid=trial_tid, activated_at=t0, trial_days=25, extra_days=10, with_entitlement=False
    )
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO payments (user_id, vpn_key_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (?, ?, ?, 'trial-25-leg', 'trial', 0, 25, 'paid', ?, 'trial_start')",
            (102, kid_leg_pay, trial_tid, t0.strftime("%Y-%m-%d %H:%M:%S")),
        )
    off_leg_pay = discount_pilot.get_first_purchase_discount_offer(102, now=t0 + timedelta(hours=168), allow_assign=True)
    assert off_leg_pay is not None
    assert off_leg_pay["discount_percent"] == 15
    assert off_leg_pay["offer_code"] == "first_purchase_discount_15"
    assert off_leg_pay["assigned_at_utc"] == "2026-12-01 10:00:00"
    assert off_leg_pay["expires_at_utc"] == "2026-12-10 10:00:00"  # t0 + 216h

    # 3) Missing activated_at and no trial payment -> fail closed (NEVER infer from expires_at!)
    _insert_25d_trial_user(103, trial_tid=trial_tid, activated_at=t0, trial_days=25, entitlement_activated=False)
    assert discount_pilot.get_first_purchase_discount_offer(103, now=t0 + timedelta(hours=80), allow_assign=True) is None

    # 4) Email user -> excluded
    _insert_25d_trial_user(104, trial_tid=trial_tid, activated_at=t0, trial_days=25, identity_source="email")
    assert discount_pilot.get_first_purchase_discount_offer(104, now=t0 + timedelta(hours=80), allow_assign=True) is None

    # 5) 7-day Telegram trial -> excluded
    _insert_25d_trial_user(105, trial_tid=trial_tid, activated_at=t0, trial_days=7)
    assert discount_pilot.get_first_purchase_discount_offer(105, now=t0 + timedelta(hours=80), allow_assign=True) is None

    # 6) 7-day trial + 20d referral bonuses (span 27d, base 7d) -> excluded
    _insert_25d_trial_user(106, trial_tid=trial_tid, activated_at=t0, trial_days=7, extra_days=20)
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO referral_stats (referrer_id, referral_id, level, total_payments_count, total_reward_cents, total_reward_days) "
            "VALUES (?, ?, 1, 1, 0, 20)",
            (106, 101),
        )
    assert discount_pilot.get_first_purchase_discount_offer(106, now=t0 + timedelta(hours=80), allow_assign=True) is None

    # 7) trial_duration_assignments 7d excluded, 25d included
    _insert_25d_trial_user(107, trial_tid=trial_tid, activated_at=t0, trial_days=7, extra_days=25)
    _insert_25d_trial_user(108, trial_tid=trial_tid, activated_at=t0, trial_days=25)
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO trial_duration_assignments (user_id, variant, assigned_days, requested_days, provisioned_at) "
            "VALUES (107, 'trial_7', 7, 7, ?), (108, 'trial_25', 25, 25, ?)",
            (t0.strftime("%Y-%m-%d %H:%M:%S"), t0.strftime("%Y-%m-%d %H:%M:%S")),
        )
    assert discount_pilot.get_first_purchase_discount_offer(107, now=t0 + timedelta(hours=80), allow_assign=True) is None
    assert discount_pilot.get_first_purchase_discount_offer(108, now=t0 + timedelta(hours=80), allow_assign=True)["discount_percent"] == 10

    # Recorded duration wins over a later manual adjustment of the key.
    _insert_25d_trial_user(110, trial_tid=trial_tid, activated_at=t0, trial_days=7, extra_days=35)
    with db_conn.get_db() as conn:
        conn.execute("UPDATE trial_entitlements SET duration_days=7 WHERE user_id=110")
    assert discount_pilot.get_first_purchase_discount_offer(110, now=t0 + timedelta(hours=80)) is None

    # 8) Already-paid commercial user -> excluded
    _insert_25d_trial_user(109, trial_tid=trial_tid, activated_at=t0, trial_days=25)
    std_1m = tariffs[("standard", 1)]
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (109, ?, 'comm-109', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (std_1m["id"], (t0 + timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")),
        )
    assert discount_pilot.get_first_purchase_discount_offer(109, now=t0 + timedelta(hours=80), allow_assign=True) is None


def test_three_windows_exact_boundaries_gaps_backfill_and_legacy_preservation(monkeypatch, tmp_path):
    _, _, trial_tid, _ = _setup_db(monkeypatch, tmp_path, "early_windows.sqlite3")
    t0 = datetime(2026, 12, 1, 9, 30, 0, tzinfo=timezone.utc)

    # Pre-enroll one legacy sequence (10->20) user BEFORE enabling early sequence.
    _set_flags(early="0", sequence="1", pilot="0", enroll_new="0")
    _insert_25d_trial_user(201, trial_tid=trial_tid, activated_at=t0, trial_days=7, traffic_used=4096)
    legacy_t = t0 + timedelta(days=6)  # last 24h of 7d trial
    leg_off1 = discount_pilot.get_first_purchase_discount_offer(201, now=legacy_t, allow_assign=True)
    assert leg_off1 is not None and leg_off1["sequence_mode"] is True and leg_off1["early_schedule"] is False
    assert leg_off1["discount_percent"] == 10

    # Now enable early sequence alongside sequence='1' to test cohort superseding + legacy preservation.
    _set_flags(early="1", sequence="1", pilot="0", enroll_new="0")
    _, kid_main = _insert_25d_trial_user(202, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=0)

    # Before +72h -> None
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=72) - timedelta(seconds=1), allow_assign=True) is None
    assert discount_pilot.get_user_assignment(202) is None

    # Window 1: [72h, 120h) -> 10%
    w1_start = discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=72), allow_assign=True)
    assert w1_start is not None
    assert w1_start["early_schedule"] is True
    assert w1_start["discount_stage"] == 1
    assert w1_start["discount_percent"] == 10
    assert w1_start["offer_code"] == "first_purchase_discount_10"
    assert w1_start["tariff_id"] is None
    assert w1_start["product_code"] is None
    assert w1_start["period_months"] is None
    assert w1_start["vpn_key_id"] == kid_main
    assert w1_start["expires_at_utc"] == "2026-12-06 09:30:00"
    assert w1_start["expires_at_msk"] == "06.12.2026 в 12:30 МСК"

    w1_end_minus_1s = discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=120) - timedelta(seconds=1))
    assert w1_end_minus_1s["discount_percent"] == 10

    # Gap 1: [120h, 168h) -> ordinary price (None)
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=120)) is None
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=168) - timedelta(seconds=1)) is None

    # Window 2: [168h, 216h) -> 15% (exact offer_code first_purchase_discount_15)
    w2_start = discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=168))
    assert w2_start is not None
    assert w2_start["discount_stage"] == 2
    assert w2_start["discount_percent"] == 15
    assert w2_start["offer_code"] == "first_purchase_discount_15"
    assert w2_start["expires_at_utc"] == "2026-12-10 09:30:00"
    assert w2_start["expires_at_msk"] == "10.12.2026 в 12:30 МСК"

    w2_end_minus_1s = discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=216) - timedelta(seconds=1))
    assert w2_end_minus_1s["discount_percent"] == 15

    # Gap 2: [216h, 312h) -> ordinary price (None)
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=216)) is None
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=312) - timedelta(seconds=1)) is None

    # Window 3: [312h, 360h) -> 20%
    w3_start = discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=312))
    assert w3_start is not None
    assert w3_start["discount_stage"] == 3
    assert w3_start["discount_percent"] == 20
    assert w3_start["offer_code"] == "first_purchase_discount_20"
    assert w3_start["expires_at_utc"] == "2026-12-16 09:30:00"
    assert w3_start["expires_at_msk"] == "16.12.2026 в 12:30 МСК"

    w3_end_minus_1s = discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=360) - timedelta(seconds=1))
    assert w3_end_minus_1s["discount_percent"] == 20

    # At +360h and later (including final 48h of 25d trial) -> None (ordinary price, NO legacy fallback!)
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(hours=360)) is None
    assert discount_pilot.get_first_purchase_discount_offer(202, now=t0 + timedelta(days=24)) is None

    # Backfill: user first evaluated at +180h enters Window 2 (15%) only; user at +560h (connected, last 40h of 25d trial)
    # is NOT enrolled into legacy sequence even though sequence='1'!
    _insert_25d_trial_user(203, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=0)
    bf_w2 = discount_pilot.get_first_purchase_discount_offer(203, now=t0 + timedelta(hours=180), allow_assign=True)
    assert bf_w2 is not None and bf_w2["discount_stage"] == 2 and bf_w2["discount_percent"] == 15

    _insert_25d_trial_user(204, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=8192)
    assert discount_pilot.get_first_purchase_discount_offer(204, now=t0 + timedelta(hours=560), allow_assign=True) is None
    assert discount_pilot.get_user_assignment(204) is None

    # Legacy user 201 keeps their old 10% -> 20% schedule intact!
    leg_s2 = discount_pilot.get_first_purchase_discount_offer(201, now=legacy_t + timedelta(hours=80))
    assert leg_s2 is not None and leg_s2["early_schedule"] is False and leg_s2["discount_percent"] == 20


def test_checkout_all_public_tariffs_custom_both_methods_and_renewal(monkeypatch, tmp_path):
    _, tariffs, trial_tid, _ = _setup_db(monkeypatch, tmp_path, "early_checkout.sqlite3")
    _set_flags(early="1")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    yk_state: dict[str, dict] = {}
    yk_amounts: list[Decimal | int] = []

    async def fake_create_yk(**kw):
        pid = f"yk-early-{kw['order_id']}"
        yk_amounts.append(kw["amount_rub"])
        yk_state[pid] = {
            "id": pid,
            "status": "pending",
            "amount": {"value": f"{Decimal(str(kw['amount_rub'])):.2f}", "currency": "RUB"},
        }
        return {"yookassa_payment_id": pid, "qr_url": f"https://yk.test/{pid}", "status": "pending"}

    async def fake_yk_details(payment_id):
        return yk_state[payment_id]

    _stub_external(monkeypatch, api, yk_create=fake_create_yk, yk_details=fake_yk_details)
    client = api.app.test_client()

    # Test representative public plans across all 3 windows (10%, 15%, 20%) + custom constructor + SBP & Card
    cases = [
        # (uid, hours_ago, expected_pct, expected_code, tariff_key, endpoint, is_custom, devices, lte_gb)
        (301, 80, 10, "first_purchase_discount_10", ("economy", 1), "/api/payments/sbp", False, 2, 0),
        (302, 180, 15, "first_purchase_discount_15", ("standard", 3), "/api/payments/card", False, 3, 45),
        (303, 320, 20, "first_purchase_discount_20", ("family", 12), "/api/payments/sbp", False, 8, 115),
        (304, 180, 15, "first_purchase_discount_15", ("standard", 6), "/api/payments/card", True, 5, 75),
    ]

    for uid, hours_ago, pct, code, tariff_key, endpoint, is_custom, devices, lte_gb in cases:
        t0 = now - timedelta(hours=hours_ago)
        tg_id, kid = _insert_25d_trial_user(uid, trial_tid=trial_tid, activated_at=t0, trial_days=25)
        monkeypatch.setattr(api, "_webapp_telegram_id", lambda tg=tg_id: tg)

        acc = client.get("/api/account").get_json()["first_purchase_discount_offer"]
        assert acc["early_schedule"] is True
        assert acc["discount_percent"] == pct
        assert acc["offer_code"] == code
        assert acc["vpn_key_id"] == kid

        tariff = tariffs[tariff_key]
        if is_custom:
            quote = api._custom_tariff_quote(tariff, devices, lte_gb)
            base_cents = int(quote["price_rub"]) * 100
        else:
            base_cents = int(tariff["price_rub"]) * 100
        exp_final, exp_disc = discount_pilot.compute_discounted_price_cents(base_cents, pct)

        resp = client.post(endpoint, json={
            "tariff_id": tariff["id"],
            "custom": is_custom,
            "devices": devices,
            "lte_gb": lte_gb,
            "auto_renew": True,
            "discount_offer_code": code,
            "discount_offer_percent": pct,
            "discount_offer_amount_cents": exp_final,
            "discount_offer_tariff_id": tariff["id"],
            "discount_offer_vpn_key_id": kid,
        })
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["amount_cents"] == exp_final
        assert body["discount_cents"] == exp_disc
        assert body["discount_percent"] == pct
        assert body["offer_code"] == code
        assert body["custom"] is is_custom

        order_id = body["order_id"]
        with db_conn.get_db() as conn:
            pay = dict(conn.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone())
            assert pay["amount_cents"] == exp_final
            assert pay["discount_cents"] == exp_disc
            assert pay["renewal_amount_cents"] == base_cents
            assert pay["renewal_period_days"] == int(tariff["duration_days"])
            assert pay["offer_code"] == discount_pilot.OFFER_CODE  # preserved internal billing marker
            assert pay["vpn_key_id"] == kid
            assert bool(pay["is_custom_tariff"]) is is_custom
            pid = pay["yookassa_payment_id"]
            before_exp = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = ?", (kid,)).fetchone()[0]

        # Confirm payment -> extends original trial key, saves regular undiscounted recurring price, seals redemption!
        yk_state[pid] = {
            "id": pid,
            "status": "succeeded",
            "amount": {"value": f"{Decimal(exp_final) / Decimal(100):.2f}", "currency": "RUB"},
            "payment_method": {
                "saved": True,
                "id": f"pm-{uid}",
                "type": "bank_card" if endpoint.endswith("/card") else "sbp",
                "card": {"last4": "4242"} if endpoint.endswith("/card") else {},
            },
        }
        st = client.get(f"/api/payments/sbp/{order_id}")
        assert st.status_code == 200 and st.get_json()["applied"] is True

        with db_conn.get_db() as conn:
            after_exp = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = ?", (kid,)).fetchone()[0]
            rec = dict(conn.execute("SELECT * FROM recurring_payment_methods WHERE user_id = ? AND active = 1", (uid,)).fetchone())
            te_status = conn.execute("SELECT status FROM trial_entitlements WHERE user_id = ?", (uid,)).fetchone()[0]
            u_ent = dict(conn.execute("SELECT device_limit, lte_quota_gb FROM users WHERE id = ?", (uid,)).fetchone())

        before_dt = datetime.strptime(before_exp[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        after_dt = datetime.strptime(after_exp[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        assert abs((after_dt - (before_dt + timedelta(days=int(tariff["duration_days"])))).total_seconds()) < 2
        assert rec["amount_cents"] == base_cents
        assert rec["period_days"] == int(tariff["duration_days"])
        assert te_status == "completed"
        assert discount_pilot.get_user_assignment(uid)["redeemed_order_id"] == order_id
        if is_custom:
            assert u_ent["device_limit"] == devices
            assert u_ent["lte_quota_gb"] == lte_gb

        # Subsequent purchase is ordinary price
        assert client.get("/api/account").get_json()["first_purchase_discount_offer"] is None
        next_ord = client.post("/api/payments/sbp", json={"tariff_id": tariff["id"]})
        assert next_ord.status_code == 200
        assert next_ord.get_json()["amount_cents"] == int(tariff["price_rub"]) * 100
        assert next_ord.get_json()["discount_cents"] == 0


def test_checkout_guards_mismatches_exclusions_and_concurrency(monkeypatch, tmp_path):
    _, tariffs, trial_tid, admin_tid = _setup_db(monkeypatch, tmp_path, "early_guards.sqlite3")
    _set_flags(early="1")
    import subscription_api as api

    now = datetime.now(timezone.utc)
    t0 = now - timedelta(hours=180)  # Window 2: 15% (first_purchase_discount_15)
    tg_id, kid = _insert_25d_trial_user(401, trial_tid=trial_tid, activated_at=t0, trial_days=25)
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)

    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO promocodes (code, discount_rub, max_uses, expires_at, created_at, discount_type, discount_percent, is_active) "
            "VALUES ('PROMO25', 25, 100, '2027-12-31T00:00:00', CURRENT_TIMESTAMP, 'fixed', 0, 1)"
        )
        cur_hidden = conn.execute(
            "INSERT INTO tariffs (name, duration_days, price_cents, price_stars, price_rub, display_order, is_active, product_code, period_months, device_limit, lte_quota_gb) "
            "VALUES ('Hidden Paid', 30, 150, 100, 145, 998, 0, 'standard', 24, 3, 45)"
        )
        hidden_paid_tid = int(cur_hidden.lastrowid)

    _stub_external(
        monkeypatch,
        api,
        yk_create=AsyncMock(side_effect=lambda **kw: {
            "yookassa_payment_id": f"yk-g-{kw['order_id']}", "qr_url": "https://yk.test/g", "status": "pending",
        }),
        yk_details=AsyncMock(return_value={"id": "yk-g", "status": "pending", "amount": {"value": "100.00", "currency": "RUB"}}),
    )

    client = api.app.test_client()
    std_1m = tariffs[("standard", 1)]
    std_3m = tariffs[("standard", 3)]
    final_3m_15, _ = discount_pilot.compute_discounted_price_cents(int(std_3m["price_rub"]) * 100, 15)

    # Wrong offer code / percent / amount / tariff / key -> 409
    bad_payloads = [
        {"tariff_id": std_3m["id"], "discount_offer_code": "first_purchase_discount_10", "discount_offer_percent": 15, "discount_offer_amount_cents": final_3m_15},
        {"tariff_id": std_3m["id"], "discount_offer_code": "first_purchase_discount_15", "discount_offer_percent": 10, "discount_offer_amount_cents": final_3m_15},
        {"tariff_id": std_3m["id"], "discount_offer_code": "first_purchase_discount_15", "discount_offer_percent": 15, "discount_offer_amount_cents": final_3m_15 - 1},
        {"tariff_id": std_3m["id"], "discount_offer_code": "first_purchase_discount_15", "discount_offer_tariff_id": std_1m["id"]},
        {"tariff_id": std_3m["id"], "discount_offer_code": "first_purchase_discount_15", "discount_offer_vpn_key_id": kid + 99},
        {"tariff_id": std_3m["id"], "discount_offer_code": "first_purchase_discount_15", "vpn_key_id": kid + 99},
        {"tariff_id": std_3m["id"], "promocode": "PROMO25", "discount_offer_code": "first_purchase_discount_15"},
        {"addon": {"lte_gb": 15, "devices": 0}, "discount_offer_code": "first_purchase_discount_15"},
        {"tariff_id": admin_tid, "discount_offer_code": "first_purchase_discount_15"},
        {"tariff_id": hidden_paid_tid, "discount_offer_code": "first_purchase_discount_15"},
    ]
    for payload in bad_payloads:
        resp = client.post("/api/payments/sbp", json=payload)
        assert resp.status_code in {400, 409}, f"Unexpected status {resp.status_code} for {payload}"
        if resp.status_code == 409:
            assert resp.get_json()["error"] == "offer_not_available"

    # Malformed fields -> 400
    assert client.post("/api/payments/sbp", json={
        "tariff_id": std_3m["id"],
        "discount_offer_code": "first_purchase_discount_15",
        "discount_offer_amount_cents": "bad",
    }).status_code == 400

    # Promocode alone applies ONLY promocode (no stacking with 15%)
    promo_resp = client.post("/api/payments/sbp", json={"tariff_id": std_1m["id"], "promocode": "PROMO25"})
    assert promo_resp.status_code == 200
    assert promo_resp.get_json()["amount_cents"] == (int(std_1m["price_rub"]) - 25) * 100
    assert promo_resp.get_json()["offer_code"] is None

    # Concurrent double-checkout -> strictly one 200 and one 409
    barrier = threading.Barrier(2)

    def fire():
        barrier.wait()
        with api.app.test_client() as tc:
            return tc.post("/api/payments/sbp", json={
                "tariff_id": std_3m["id"],
                "discount_offer_code": "first_purchase_discount_15",
                "discount_offer_percent": 15,
                "discount_offer_amount_cents": final_3m_15,
                "discount_offer_tariff_id": std_3m["id"],
                "discount_offer_vpn_key_id": kid,
            })

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = list(pool.map(lambda _: fire(), range(2)))
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]

    # Gap user: explicit discount -> 409, ordinary checkout -> 200 full price
    tg_gap, kid_gap = _insert_25d_trial_user(402, trial_tid=trial_tid, activated_at=now - timedelta(hours=140), trial_days=25)
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_gap)
    assert client.post("/api/payments/sbp", json={
        "tariff_id": std_1m["id"],
        "discount_offer_code": "first_purchase_discount_10",
        "discount_offer_vpn_key_id": kid_gap,
    }).status_code == 409
    ord_gap = client.post("/api/payments/sbp", json={"tariff_id": std_1m["id"]})
    assert ord_gap.status_code == 200
    assert ord_gap.get_json()["amount_cents"] == int(std_1m["price_rub"]) * 100
    assert ord_gap.get_json()["discount_cents"] == 0


def test_pending_order_preservation_unconfirmed_retry_cancel_and_reconciliation(monkeypatch, tmp_path):
    _, tariffs, trial_tid, _ = _setup_db(monkeypatch, tmp_path, "early_pending.sqlite3")
    _set_flags(early="1")
    import subscription_api as api
    from database import requests as db_requests

    now = datetime.now(timezone.utc)
    t0 = now - timedelta(hours=119)  # Window 1 (10%), 1h left
    tg_id, kid = _insert_25d_trial_user(501, trial_tid=trial_tid, activated_at=t0, trial_days=25)
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: tg_id)

    mode = {"step": "timeout"}
    seen_orders: list[str] = []

    async def fake_create_yk(**kw):
        seen_orders.append(kw["order_id"])
        if mode["step"] == "timeout":
            raise TimeoutError("simulated timeout")
        return {"yookassa_payment_id": f"yk-p-{kw['order_id']}", "qr_url": f"https://yk.test/{kw['order_id']}", "status": "pending"}

    _stub_external(monkeypatch, api, yk_create=fake_create_yk, yk_details=AsyncMock())
    client = api.app.test_client()

    std_3m = tariffs[("standard", 3)]
    std_1m = tariffs[("standard", 1)]
    quote_custom = api._custom_tariff_quote(std_3m, 4, 45)
    base_custom = int(quote_custom["price_rub"]) * 100
    final_10, _ = discount_pilot.compute_discounted_price_cents(base_custom, 10)

    # 1) Unconfirmed timeout on custom plan retains claim and exposes claimed_* in /api/account
    req_custom = {
        "tariff_id": std_3m["id"],
        "custom": True,
        "devices": 4,
        "lte_gb": 45,
        "discount_offer_code": "first_purchase_discount_10",
        "discount_offer_percent": 10,
        "discount_offer_amount_cents": final_10,
        "discount_offer_tariff_id": std_3m["id"],
        "discount_offer_vpn_key_id": kid,
    }
    r_to = client.post("/api/payments/sbp", json=req_custom)
    assert r_to.status_code == 503
    assert r_to.get_json()["error"] == "payment_reconciliation_pending"
    order_1 = r_to.get_json()["order_id"]

    acc_pend = client.get("/api/account").get_json()["first_purchase_discount_offer"]
    assert acc_pend["claim_pending"] is True
    assert acc_pend["claimed_order_id"] == order_1
    assert acc_pend["claimed_tariff_id"] == std_3m["id"]
    assert acc_pend["final_amount_cents"] == final_10
    assert acc_pend["discount_percent"] == 10

    # Changing custom devices while unconfirmed -> 409 payment_reconciliation_pending
    r_diff = client.post("/api/payments/sbp", json={**req_custom, "devices": 5, "discount_offer_amount_cents": discount_pilot.compute_discounted_price_cents(int(api._custom_tariff_quote(std_3m, 5, 45)["price_rub"]) * 100, 10)[0]})
    assert r_diff.status_code == 409
    assert r_diff.get_json()["error"] == "payment_reconciliation_pending"

    # Exact retry reuses SAME order_id and completes provider init
    mode["step"] = "ok"
    r_retry = client.post("/api/payments/sbp", json=req_custom)
    assert r_retry.status_code == 200
    assert r_retry.get_json()["order_id"] == order_1
    assert seen_orders == [order_1, order_1]

    # 2) Shift assigned_at back so clock is now in Window 2 (+180h) while order_1 (10%) is STILL pending
    t0_w2 = now - timedelta(hours=180)
    with db_conn.get_db() as conn:
        conn.execute(
            "UPDATE first_purchase_discount_assignments SET assigned_at = ?, expires_at = ? WHERE user_id = 501",
            (t0_w2.strftime("%Y-%m-%d %H:%M:%S"), (t0_w2 + timedelta(hours=360)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    # Locked pending order price/tariff preserved across boundary; Window 2 promo is BLOCKED; 2nd checkout is 409!
    acc_cross = client.get("/api/account").get_json()["first_purchase_discount_offer"]
    assert acc_cross["claim_pending"] is True
    assert acc_cross["claimed_order_id"] == order_1
    assert acc_cross["claimed_tariff_id"] == std_3m["id"]
    assert acc_cross["final_amount_cents"] == final_10
    assert acc_cross["discount_percent"] == 10
    assert client.post("/api/payments/sbp", json={"tariff_id": std_1m["id"]}).status_code == 409

    sent_tg = []
    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg, kind: True)
    monkeypatch.setattr(scheduler, "send_to_user", AsyncMock(side_effect=lambda *a, **kw: sent_tg.append(a) or True))
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=now)) == 0
    assert sent_tg == []

    # 3) Scheduled reconciliation cancels order_1 -> claim released -> user cleanly enters Window 2 (15%)!
    monkeypatch.setattr(db_requests, "get_reconcilable_yookassa_orders", lambda **_: [])
    monkeypatch.setattr(billing, "check_yookassa_payment_status", AsyncMock(return_value="canceled"))
    asyncio.run(scheduler.reconcile_yookassa_payments(None))
    assert discount_pilot.get_user_assignment(501)["claimed_order_id"] is None

    acc_w2 = client.get("/api/account").get_json()["first_purchase_discount_offer"]
    assert acc_w2["claim_pending"] is False
    assert acc_w2["claimed_order_id"] is None
    assert acc_w2["claimed_tariff_id"] is None
    assert acc_w2["discount_stage"] == 2
    assert acc_w2["discount_percent"] == 15
    assert acc_w2["offer_code"] == "first_purchase_discount_15"


def test_early_promos_dedup_button_prefs_blocked_winback_suppression_and_service_notices(monkeypatch, tmp_path):
    _, tariffs, trial_tid, _ = _setup_db(monkeypatch, tmp_path, "early_promos.sqlite3")
    _set_flags(early="1", sequence="1", pilot="0", enroll_new="0", reminder="1")

    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    tg_ok, kid_ok = _insert_25d_trial_user(602, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=0)
    tg_muted, _ = _insert_25d_trial_user(604, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=0)
    tg_blocked, _ = _insert_25d_trial_user(606, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=0)
    tg_buyer, _ = _insert_25d_trial_user(608, trial_tid=trial_tid, activated_at=t0, trial_days=25, traffic_used=0)
    tg_backfill, _ = _insert_25d_trial_user(610, trial_tid=trial_tid, activated_at=t0 - timedelta(hours=100), trial_days=25, traffic_used=0)

    with db_conn.get_db() as conn:
        conn.execute("UPDATE users SET notify_expiry = 0 WHERE id = 604")
        conn.execute("CREATE TABLE IF NOT EXISTS lifecycle_delivery_blocked (user_id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, blocked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO lifecycle_delivery_blocked (user_id, telegram_id) VALUES (606, ?)", (tg_blocked,))

    sent_log: list[tuple[int, str, object]] = []

    async def fake_send(bot, telegram_id, text, reply_markup=None, photo=None):
        sent_log.append((int(telegram_id), text, reply_markup))
        return True

    monkeypatch.setattr(scheduler, "notification_allowed", lambda tg, kind: int(tg) != tg_muted)
    monkeypatch.setattr(scheduler, "send_to_user", fake_send)
    monkeypatch.setenv("WEBAPP_URL", "https://sub.arccnet.space")

    # Before +72h for 602..608, while 610 is already at +170h (Window 2 backfill only!)
    count_bf = asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=70)))
    assert count_bf == 1
    assert sent_log[0][0] == tg_backfill
    assert "15%" in sent_log[0][1]
    assert "МСК" in sent_log[0][1]

    # Window 1 (+73h): sends ONCE to 602 and 608 (not muted 604, not blocked 606, not 610 again)
    count_w1 = asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=73)))
    assert count_w1 == 2
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=75))) == 0

    w1_msg = [m for m in sent_log if m[0] == tg_ok][0]
    assert "10%" in w1_msg[1]
    assert "06.12.2026 в 13:00 МСК" in w1_msg[1]
    assert len(w1_msg[2].inline_keyboard) == 1 and len(w1_msg[2].inline_keyboard[0]) == 1
    btn_url = w1_msg[2].inline_keyboard[0][0].web_app.url
    assert btn_url == "https://sub.arccnet.space/app/?screen=tariffs&offer_entry=trial_first_purchase"
    assert "product=" not in btn_url and "months=" not in btn_url

    # Gap (+130h) -> 0 sent
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=130))) == 0

    # Mark 608 as paid before Window 2 -> stops further promos
    std_1m = tariffs[("standard", 1)]
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (608, ?, 'paid-608', 'yookassa_qr', 13050, 30, 'paid', ?, 'renew')",
            (std_1m["id"], (t0 + timedelta(hours=80)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    # Window 2 (+170h): sends ONCE to 602 only (608 paid, 604 muted, 606 blocked, 610 in gap)
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=170))) == 1
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=175))) == 0

    # Window 3 (+315h): sends ONCE to 602 only (610 already past +360h)
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=315))) == 1
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=320))) == 0

    # After +360h -> 0 sent
    assert asyncio.run(scheduler.send_first_purchase_early_discount_offers(AsyncMock(), now=t0 + timedelta(hours=361))) == 0

    ok_msgs = [m for m in sent_log if m[0] == tg_ok]
    assert len(ok_msgs) == 3  # exactly 1 per stage (10%, 15%, 20%)
    assert "10%" in ok_msgs[0][1]
    assert "15%" in ok_msgs[1][1]
    assert "20%" in ok_msgs[2][1]
    assert all(m[2].inline_keyboard[0][0].web_app.url == "https://sub.arccnet.space/app/?screen=tariffs&offer_entry=trial_first_purchase" for m in ok_msgs)
    assert [m for m in sent_log if m[0] in {tg_muted, tg_blocked}] == []
    assert len([m for m in sent_log if m[0] == tg_buyer]) == 1

    # Ordinary service notifications (expiring_3d, expiring_1d, expired) are PRESERVED for early-sequence cohort!
    assert discount_pilot.should_suppress_service_expiry_notification(602, kid_ok, "expiring_3d", now=t0 + timedelta(days=22)) is False
    assert discount_pilot.should_suppress_expired_notification_for_key(kid_ok) is False
    notified: set[tuple[int, str]] = set()
    svc_sent: list[int] = []

    async def fake_svc_send(bot, telegram_id, text, reply_markup=None, photo=None):
        svc_sent.append(int(telegram_id))
        return True

    monkeypatch.setattr(scheduler, "get_setting", lambda k, d=None: "3" if k == "notification_days" else d)
    monkeypatch.setattr(scheduler, "is_notification_sent_today", lambda kid, st, d: (int(kid), st) in notified)
    monkeypatch.setattr(scheduler, "log_notification_sent", lambda kid, st: notified.add((int(kid), st)))
    monkeypatch.setattr(scheduler, "send_to_user", fake_svc_send)
    monkeypatch.setattr(notifications, "render_template", lambda key, default, params: (default, None))
    monkeypatch.setattr(scheduler, "get_expiring_keys", lambda days: [
        {"vpn_key_id": kid_ok, "user_id": 602, "user_telegram_id": tg_ok, "days_left": 3, "custom_name": "Trial"},
    ])
    asyncio.run(scheduler.check_and_send_expiry_notifications(AsyncMock()))
    assert svc_sent == [tg_ok]
    assert asyncio.run(scheduler.notify_expired_subscription(AsyncMock(), kid_ok, tg_ok, "Trial")) is True

    # Old marketing winback/expired survey suppressed when early='1' (even if sequence='0'), while day-1 rating works!
    # Include an unassigned expired 25d Telegram trialist (612) to verify cohort-level suppression too.
    _set_flags(early="1", sequence="0", pilot="0", enroll_new="0", reminder="0")
    now_real = datetime.now(timezone.utc)
    tg_unassigned, kid_unassigned = _insert_25d_trial_user(
        612, trial_tid=trial_tid, activated_at=now_real - timedelta(days=28), trial_days=25, traffic_used=4096
    )
    with db_conn.get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('lifecycle_eligible_after', '2020-01-01 00:00:00')")
        for u_id, k_id in ((602, kid_ok), (612, kid_unassigned)):
            conn.execute(
                "UPDATE users SET created_at = ? WHERE id = ?",
                ((now_real - timedelta(days=28)).strftime("%Y-%m-%d %H:%M:%S"), u_id),
            )
            conn.execute(
                "UPDATE trial_entitlements SET activated_at = ? WHERE user_id = ?",
                ((now_real - timedelta(days=28)).strftime("%Y-%m-%d %H:%M:%S"), u_id),
            )
            conn.execute(
                "UPDATE vpn_keys SET expires_at = ?, last_online_at = ? WHERE id = ?",
                (
                    (now_real - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"),
                    (now_real - timedelta(days=5)).strftime("%Y-%m-%d %H:%M:%S"),
                    k_id,
                ),
            )
        conn.execute(
            "INSERT OR REPLACE INTO trial_winback_offers (user_id, sent_at) VALUES (602, ?)",
            ((now_real - timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S"),),
        )
    fake_bot = AsyncMock()
    asyncio.run(scheduler._send_lifecycle_batch(fake_bot))
    # Only trial_day1_rating photo is sent; old winback survey, 3m offer, and winback reminder are suppressed!
    photo_targets = [call.args[0] for call in fake_bot.send_photo.call_args_list]
    assert photo_targets.count(tg_ok) == 1
    assert photo_targets.count(tg_unassigned) == 1
    assert all(call.args[0] not in {tg_ok, tg_unassigned} for call in fake_bot.send_message.call_args_list)
