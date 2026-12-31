"""Local unit and SQLite integration tests for the disabled-by-default 7 vs 25 day trial pilot and referral UI."""

from __future__ import annotations

import asyncio
import sys
import types
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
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
    _cfg.DEFAULT_LIMIT_IP = 2
    sys.modules["config"] = _cfg
else:
    _cfg = sys.modules["config"]
    for _k, _v in (
        ("SUBSCRIPTION_URL", "https://sub.arccnet.space"),
        ("ADMIN_IDS", []),
        ("BOT_TOKEN", "0:test"),
        ("DEFAULT_LIMIT_IP", 2),
    ):
        if not hasattr(_cfg, _k):
            setattr(_cfg, _k, _v)

from aiogram.types import Chat, Message, User

import bot.handlers.user.referral as referral_handler
import bot.handlers.user.start as start_handler
import bot.handlers.user.trial as trial_handler
import bot.services.billing as billing
import bot.services.lte_identity as lte_identity
import bot.services.vpn_api as vpn_api
import database.connection as db_conn
import database.db_campaigns as db_campaigns
import database.db_first_purchase_discount as discount_pilot
import database.db_legal_consent as db_legal_consent
import database.db_trial_duration_pilot as duration_pilot
import database.db_trial_pre_expiry as pre_expiry
from bot.middlewares.subscription_check import SubscriptionCheckMiddleware
from database.migrations import LATEST_VERSION, get_current_version, run_migrations
from database.requests import get_setting, get_trial_days, get_user_by_telegram_id


class _FakeFSMState:
    def __init__(self, initial: dict | None = None):
        self._data = dict(initial or {})

    async def get_data(self) -> dict:
        return dict(self._data)

    async def update_data(self, **kwargs) -> None:
        self._data.update(kwargs)

    async def clear(self) -> None:
        self._data.clear()


class _SentMsg:
    def __init__(self, text: str = "", reply_markup=None):
        self.text = text
        self.reply_markup = reply_markup
        self.deleted = False

    async def delete(self):
        self.deleted = True


class _FakeMessage:
    def __init__(self, tg_id: int, username: str = "u", first_name: str = "User"):
        self.from_user = SimpleNamespace(id=tg_id, username=username, first_name=first_name)
        self.photo = None
        self.video = None
        self.document = None
        self.animation = None
        self.sent: list[_SentMsg] = []
        self.deleted = False

    async def answer(self, text: str = "", reply_markup=None, **kwargs):
        msg = _SentMsg(text=text, reply_markup=reply_markup)
        self.sent.append(msg)
        return msg

    async def edit_text(self, text: str, reply_markup=None, **kwargs):
        self.sent[:] = [_SentMsg(text=text, reply_markup=reply_markup)]
        return self.sent[0]

    async def edit_media(self, media, reply_markup=None, **kwargs):
        return await self.edit_text(media.caption, reply_markup)

    async def answer_photo(self, photo=None, caption: str = "", reply_markup=None, **kwargs):
        msg = _SentMsg(text=caption, reply_markup=reply_markup)
        self.sent.append(msg)
        return msg

    async def delete(self):
        self.deleted = True


class _FakeCallback:
    def __init__(self, tg_id: int, data: str = "accept_legal", username: str = "u", first_name: str = "User"):
        self.from_user = SimpleNamespace(id=tg_id, username=username, first_name=first_name)
        self.data = data
        self.message = _FakeMessage(tg_id, username=username, first_name=first_name)
        self.answers: list[tuple[str, bool]] = []

    async def answer(self, text: str = "", show_alert: bool = False):
        self.answers.append((text, show_alert))


class _RecordingRemnaClient:
    def __init__(self, *, calls: list[dict], fail_add: bool = False):
        self.calls = calls
        self.fail_add = fail_add

    async def get_user(self, panel_email: str):
        return None

    async def add_client(self, **kwargs):
        if self.fail_add:
            raise RuntimeError("remnawave temporary failure")
        self.calls.append(dict(kwargs))
        return {"vlessUuid": f"uuid-{kwargs['email']}"}

    async def update_client_full(self, **kwargs):
        self.calls.append(dict(kwargs))
        return {"vlessUuid": kwargs.get("client_uuid")}

    async def close(self):
        return None


def _setup_migrated_db(monkeypatch, tmp_path, name: str = "duration_pilot.sqlite3"):
    db_file = tmp_path / name
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)
    run_migrations()
    assert get_current_version() == LATEST_VERSION
    with db_conn.get_db() as conn:
        conn.execute(
            """
            INSERT INTO servers (name, host, port, web_base_path, login, password, is_active,
                                 panel_type, panel_api_url, panel_api_token)
            VALUES ('RemnaTest', '127.0.0.1', 443, '/', 'admin', 'pass', 1,
                    'remnawave', 'https://remna.test', 'tok-test')
            """
        )
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('trial_enabled', '1')")
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('trial_days', '7')")
        std_1m = conn.execute(
            "SELECT id FROM tariffs WHERE is_active = 1 AND product_code = 'standard' AND period_months = 1 LIMIT 1"
        ).fetchone()
        assert std_1m is not None
        std_1m_id = int(std_1m["id"])
        conn.execute("UPDATE tariffs SET price_rub = 145 WHERE id = ?", (std_1m_id,))
    return db_file, std_1m_id


def _set_duration_pilot_flags(
    *,
    enabled: str = "0",
    enroll_new: str = "0",
    daily_cap: str = "20",
    total_cap: str = "150",
) -> None:
    with db_conn.get_db() as conn:
        for key, value in (
            (duration_pilot.SETTING_ENABLED, enabled),
            (duration_pilot.SETTING_ENROLL_NEW, enroll_new),
            (duration_pilot.SETTING_DAILY_CAP_25D, daily_cap),
            (duration_pilot.SETTING_TOTAL_CAP_25D, total_cap),
        ):
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )


def _stub_panel(monkeypatch, *, fail_add: bool = False):
    panel_calls: list[dict] = []
    lte_calls: list[dict] = []

    def fake_get_client(_server):
        return _RecordingRemnaClient(calls=panel_calls, fail_add=fail_add)

    async def fake_provision_lte(client, *, user, expires_at, quota_gb, device_limit):
        lte_calls.append({
            "user_id": user["id"],
            "expires_at": expires_at,
            "quota_gb": quota_gb,
            "device_limit": device_limit,
        })
        return None

    monkeypatch.setattr(vpn_api, "get_client_from_server_data", fake_get_client)
    monkeypatch.setattr(lte_identity, "provision_lte_identity", fake_provision_lte)
    return panel_calls, lte_calls


async def _run_middleware_start(tg_id: int, start_arg: str, state: _FakeFSMState) -> None:
    mw = SubscriptionCheckMiddleware()
    mw.send_subscription_required = AsyncMock()
    msg = Message(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=Chat(id=tg_id, type="private"),
        from_user=User(id=tg_id, is_bot=False, first_name="Tester", username=f"tg_{tg_id}"),
        text=f"/start {start_arg}" if start_arg else "/start",
    )
    next_handler = AsyncMock()
    await mw(next_handler, msg, {"state": state})
    next_handler.assert_not_awaited()
    mw.send_subscription_required.assert_awaited_once()


def test_pilot_default_off_no_override_and_existing_pilots_intact(monkeypatch, tmp_path):
    _, _ = _setup_migrated_db(monkeypatch, tmp_path, "pilot_off.sqlite3")
    panel_calls, lte_calls = _stub_panel(monkeypatch)

    # New pilot defaults are strictly OFF; general trial_days and Pilot 1 defaults remain unchanged.
    assert duration_pilot.is_pilot_enabled() is False
    assert duration_pilot.is_pilot_enrollment_enabled() is False
    assert duration_pilot.get_25d_caps() == (20, 150)
    assert get_trial_days() == 7
    assert discount_pilot.is_pilot_enabled() is False
    assert discount_pilot.is_pilot_enrollment_enabled() is False

    c25 = db_campaigns.create_campaign("Pilot 25d", code="pilot25_off", trial_duration_days=25)
    assert c25["trial_duration_days"] == 25

    state = _FakeFSMState()
    asyncio.run(_run_middleware_start(100001, "ad_pilot25_off", state))
    assert (asyncio.run(state.get_data())).get("pending_start_args") == "ad_pilot25_off"

    cb = _FakeCallback(100001, data="accept_legal", username="tg_100001", first_name="Alex")
    asyncio.run(start_handler.check_subscribe_handler(cb, state))

    user = get_user_by_telegram_id(100001)
    assert user is not None
    assert duration_pilot.get_user_trial_duration_assignment(user["id"]) is None
    assert len(panel_calls) == 1
    assert panel_calls[0]["expire_days"] == 7
    assert len(lte_calls) == 1
    assert lte_calls[0]["quota_gb"] == 5
    assert any("7 дней бесплатно" in m.text for m in cb.message.sent)

    # Stage 1 live pre-expiry offer remains untouched and operational on a connected trial key.
    now = datetime.now(timezone.utc)
    with db_conn.get_db() as conn:
        conn.execute(
            "UPDATE vpn_keys SET expires_at = ?, traffic_used = 4096 WHERE user_id = ?",
            ((now + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S"), user["id"]),
        )
    stage1 = pre_expiry.get_trial_pre_expiry_offer(user["id"], now=now)
    assert stage1 is not None and stage1["price_rub"] == 145


def test_pilot_7_vs_25_through_consent_equal_quota_retry_and_no_bonus_stacking(monkeypatch, tmp_path):
    _, _ = _setup_migrated_db(monkeypatch, tmp_path, "pilot_7_25.sqlite3")
    _set_duration_pilot_flags(enabled="1", enroll_new="1", daily_cap="20", total_cap="150")
    panel_calls, lte_calls = _stub_panel(monkeypatch)
    bonus_spy = AsyncMock(return_value=True)
    monkeypatch.setattr(billing, "grant_bonus_days", bonus_spy)

    # Deliberately configure non-zero entry_bonus_days to verify pilot blocks bonus stacking.
    c7 = db_campaigns.create_campaign("Pilot 7d", code="pilot7_arm", entry_bonus_days=3, trial_duration_days=7)
    c25 = db_campaigns.create_campaign("Pilot 25d", code="pilot25_arm", entry_bonus_days=5, trial_duration_days=25)
    assert c7["trial_duration_days"] == 7
    assert c25["trial_duration_days"] == 25

    with pytest.raises(ValueError, match="invalid_trial_duration_days"):
        db_campaigns.create_campaign("Bad arm", code="bad_arm_14", trial_duration_days=14)

    # 1) User in 7-day arm through agreement gate
    st7 = _FakeFSMState()
    asyncio.run(_run_middleware_start(200001, "ad_pilot7_arm", st7))
    cb7 = _FakeCallback(200001, username="u7", first_name="Seven")
    asyncio.run(start_handler.check_subscribe_handler(cb7, st7))

    # 2) User in 25-day arm with a transient record_legal_consent failure on first click:
    #    attribution must survive across the failed consent click and succeed on retry.
    st25 = _FakeFSMState()
    asyncio.run(_run_middleware_start(200002, "ad_pilot25_arm", st25))

    real_record = db_legal_consent.record_legal_consent
    consent_attempts = {"n": 0}

    def flaky_record(telegram_id: int, version: str, source: str) -> bool:
        consent_attempts["n"] += 1
        if consent_attempts["n"] == 1:
            return False
        return real_record(telegram_id, version, source)

    monkeypatch.setattr(db_legal_consent, "record_legal_consent", flaky_record)
    cb25_fail = _FakeCallback(200002, username="u25", first_name="TwentyFive")
    asyncio.run(start_handler.check_subscribe_handler(cb25_fail, st25))
    assert (asyncio.run(st25.get_data())).get("pending_start_args") == "ad_pilot25_arm"

    # The agreement keyboard survives a bot restart, while MemoryStorage does not.
    cb25_ok = _FakeCallback(200002, data="accept_legal:ad_pilot25_arm", username="u25", first_name="TwentyFive")
    asyncio.run(start_handler.check_subscribe_handler(cb25_ok, _FakeFSMState()))

    # 3) Brand-new user entering directly via cmd_start (path 2) with ad_pilot25_arm
    direct_25_msg = _FakeMessage(200004, username="u25_direct", first_name="Direct25")
    asyncio.run(start_handler.cmd_start(direct_25_msg, _FakeFSMState(), SimpleNamespace(args="ad_pilot25_arm")))

    # 4) Direct organic user (no pilot campaign) still gets normal 7d without pilot assignment
    st_direct = _FakeFSMState()
    asyncio.run(_run_middleware_start(200003, "", st_direct))
    cb_direct = _FakeCallback(200003, username="udir", first_name="Direct")
    asyncio.run(start_handler.check_subscribe_handler(cb_direct, st_direct))

    u7 = get_user_by_telegram_id(200001)
    u25 = get_user_by_telegram_id(200002)
    u25_direct = get_user_by_telegram_id(200004)
    u_dir = get_user_by_telegram_id(200003)

    a7 = duration_pilot.get_user_trial_duration_assignment(u7["id"])
    a25 = duration_pilot.get_user_trial_duration_assignment(u25["id"])
    a25_direct = duration_pilot.get_user_trial_duration_assignment(u25_direct["id"])
    assert a7 is not None and a7["variant"] == "trial_7" and a7["assigned_days"] == 7 and a7["provisioned_at"]
    assert a25 is not None and a25["variant"] == "trial_25" and a25["assigned_days"] == 25 and a25["provisioned_at"]
    assert a25_direct is not None and a25_direct["variant"] == "trial_25" and a25_direct["assigned_days"] == 25 and a25_direct["provisioned_at"]
    assert duration_pilot.get_user_trial_duration_assignment(u_dir["id"]) is None

    # Verify Remnawave calls: 7d vs 25d (consent + direct) vs 7d organic with IDENTICAL quotas
    assert [c["expire_days"] for c in panel_calls] == [7, 25, 25, 7]
    assert panel_calls[0]["total_gb"] == panel_calls[1]["total_gb"] == panel_calls[2]["total_gb"] == 0
    assert panel_calls[0]["limit_ip"] == panel_calls[1]["limit_ip"] == panel_calls[2]["limit_ip"]
    assert lte_calls[0]["quota_gb"] == lte_calls[1]["quota_gb"] == lte_calls[2]["quota_gb"] == 5
    assert lte_calls[0]["device_limit"] == lte_calls[1]["device_limit"] == lte_calls[2]["device_limit"]

    # Verify onboarding messages reflect exact days
    assert any("7 дней бесплатно" in m.text for m in cb7.message.sent)
    assert any("25 дней бесплатно" in m.text for m in cb25_ok.message.sent)
    assert any("25 дней бесплатно" in m.text for m in direct_25_msg.sent)

    # Verify zero campaign entry bonus stacking (even if billing.process_campaign_bonus is invoked directly)
    assert db_campaigns.reserve_campaign_bonus(u7["id"], "entry") is None
    assert db_campaigns.reserve_campaign_bonus(u25["id"], "entry") is None
    assert asyncio.run(billing.process_campaign_bonus(u25["id"], "entry")) is False
    bonus_spy.assert_not_awaited()
    assert get_trial_days() == 7


def test_durable_assignment_survives_provisioning_failure_repeat_and_enrollment_stop(monkeypatch, tmp_path):
    _, _ = _setup_migrated_db(monkeypatch, tmp_path, "pilot_retry.sqlite3")
    _set_duration_pilot_flags(enabled="1", enroll_new="1", daily_cap="20", total_cap="150")
    db_campaigns.create_campaign("Pilot 25d", code="pilot25_retry", trial_duration_days=25)
    db_campaigns.create_campaign("Pilot 7d", code="pilot7_other", trial_duration_days=7)

    # First attempt: Remnawave is down -> assignment must already be durably locked at 25d
    _stub_panel(monkeypatch, fail_add=True)
    st = _FakeFSMState()
    asyncio.run(_run_middleware_start(300001, "ad_pilot25_retry", st))
    cb = _FakeCallback(300001, username="retry_u", first_name="Retry")
    asyncio.run(start_handler.check_subscribe_handler(cb, st))

    user = get_user_by_telegram_id(300001)
    assert user is not None and int(user["used_trial"]) == 0
    locked = duration_pilot.get_user_trial_duration_assignment(user["id"])
    assert locked is not None
    assert locked["variant"] == "trial_25"
    assert locked["assigned_days"] == 25
    assert locked["provisioned_at"] is None

    # Stop new enrollments while pilot stays enabled (drain mode), then retry plain /start (no args)
    _set_duration_pilot_flags(enabled="1", enroll_new="0", daily_cap="20", total_cap="150")
    panel_calls, lte_calls = _stub_panel(monkeypatch, fail_add=False)

    retry_msg = _FakeMessage(300001, username="retry_u", first_name="Retry")
    asyncio.run(start_handler.cmd_start(retry_msg, _FakeFSMState(), SimpleNamespace(args=None)))

    assert len(panel_calls) == 1
    assert panel_calls[0]["expire_days"] == 25
    assert lte_calls[0]["quota_gb"] == 5

    after_retry = duration_pilot.get_user_trial_duration_assignment(user["id"])
    assert after_retry["provisioned_at"] is not None
    assert after_retry["vpn_key_id"] is not None

    with db_conn.get_db() as conn:
        first_exp = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = ?", (after_retry["vpn_key_id"],)).fetchone()[0]

    # Repeat /start with opposite 7d campaign must NOT mutate assignment or re-issue key
    repeat_msg = _FakeMessage(300001, username="retry_u", first_name="Retry")
    asyncio.run(start_handler.cmd_start(repeat_msg, _FakeFSMState(), SimpleNamespace(args="ad_pilot7_other")))
    assert len(panel_calls) == 1

    with db_conn.get_db() as conn:
        second_exp = conn.execute("SELECT expires_at FROM vpn_keys WHERE id = ?", (after_retry["vpn_key_id"],)).fetchone()[0]
    assert second_exp == first_exp
    assert duration_pilot.get_user_trial_duration_assignment(user["id"])["variant"] == "trial_25"


def test_existing_telegram_user_and_email_trial_unaffected(monkeypatch, tmp_path):
    _, std_1m_id = _setup_migrated_db(monkeypatch, tmp_path, "pilot_existing.sqlite3")
    _set_duration_pilot_flags(enabled="1", enroll_new="1", daily_cap="20", total_cap="150")
    panel_calls, _ = _stub_panel(monkeypatch)
    db_campaigns.create_campaign("Pilot 25d", code="pilot25_exist", trial_duration_days=25)

    # Pre-existing Telegram user with an existing trial key (historical cohort)
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO users (id, telegram_id, username, used_trial, legal_consent_version, legal_consent_at) "
            "VALUES (501, 400001, 'old_user', 1, '2026-09-10', CURRENT_TIMESTAMP)"
        )
        conn.execute(
            "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, sub_id) "
            "VALUES (901, 501, ?, datetime('now', '+4 days'), 'sub-old-901')",
            (std_1m_id,),
        )

    old_msg = _FakeMessage(400001, username="old_user", first_name="Old")
    asyncio.run(start_handler.cmd_start(old_msg, _FakeFSMState(), SimpleNamespace(args="ad_pilot25_exist")))

    assert duration_pilot.get_user_trial_duration_assignment(501) is None
    assert db_campaigns.get_user_attributed_campaign(501) is None
    assert panel_calls == []

    # Standalone email users: never enrolled in Telegram pilot; 7d paid & 1d free overrides preserved
    with db_conn.get_db() as conn:
        conn.execute(
            "INSERT INTO users (id, telegram_id, email, email_verified_at, identity_source, used_trial) "
            "VALUES (502, -1000000000502, 'user@example.com', CURRENT_TIMESTAMP, 'email', 0)"
        )
        conn.execute(
            "INSERT INTO users (id, telegram_id, email, email_verified_at, identity_source, used_trial) "
            "VALUES (503, -1000000000503, 'free@example.com', CURRENT_TIMESTAMP, 'email', 0)"
        )
    assert duration_pilot.resolve_or_assign_trial_duration(502) is None
    assert duration_pilot.resolve_or_assign_trial_duration(503) is None
    email_user = get_user_by_telegram_id(-1000000000502)
    res_email = asyncio.run(
        trial_handler.provision_trial_for_user(email_user, trial_days_override=7, grant_referral_reward=False)
    )
    assert res_email is not None and res_email["trial_days"] == 7
    assert panel_calls[-1]["expire_days"] == 7
    assert duration_pilot.get_user_trial_duration_assignment(502) is None

    email_free_user = get_user_by_telegram_id(-1000000000503)
    res_email_free = asyncio.run(
        trial_handler.provision_trial_for_user(email_free_user, trial_days_override=1, grant_referral_reward=False)
    )
    assert res_email_free is not None and res_email_free["trial_days"] == 1
    assert panel_calls[-1]["expire_days"] == 1
    assert duration_pilot.get_user_trial_duration_assignment(503) is None


def test_configurable_25d_caps_stop_enrollment_and_hard_off(monkeypatch, tmp_path):
    _, _ = _setup_migrated_db(monkeypatch, tmp_path, "pilot_caps.sqlite3")
    _set_duration_pilot_flags(enabled="1", enroll_new="1", daily_cap="1", total_cap="2")
    c25 = db_campaigns.create_campaign("Pilot 25d", code="pilot25_cap", trial_duration_days=25)

    def _new_attributed_user(uid: int, tg_id: int) -> int:
        with db_conn.get_db() as conn:
            conn.execute(
                "INSERT INTO users (id, telegram_id, username, used_trial, legal_consent_version, legal_consent_at) "
                "VALUES (?, ?, ?, 0, '2026-09-10', CURRENT_TIMESTAMP)",
                (uid, tg_id, f"cap_{uid}"),
            )
        attributed, _ = db_campaigns.attribute_user_to_campaign(uid, c25["code"], is_new_user=True)
        assert attributed is True
        return uid

    day1 = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)
    day2 = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
    day3 = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)

    u1 = _new_attributed_user(601, 500601)
    u2 = _new_attributed_user(602, 500602)
    u3 = _new_attributed_user(603, 500603)
    u4 = _new_attributed_user(604, 500604)
    u5 = _new_attributed_user(605, 500605)
    u6 = _new_attributed_user(606, 500606)

    # Day 1: 1st user gets 25d; 2nd hits daily cap=1 -> cap_fallback 7d (stays 7d even on Day 2)
    assert duration_pilot.resolve_or_assign_trial_duration(u1, now=day1) == 25
    assert duration_pilot.resolve_or_assign_trial_duration(u2, now=day1) == 7
    assert duration_pilot.get_user_trial_duration_assignment(u2)["variant"] == "cap_fallback"
    assert duration_pilot.resolve_or_assign_trial_duration(u2, now=day2) == 7

    # Day 2: new MSK day -> 3rd user gets 25d (total now 2/2)
    assert duration_pilot.resolve_or_assign_trial_duration(u3, now=day2) == 25

    # Day 3: total cap=2 reached -> 4th user falls back to 7d
    assert duration_pilot.resolve_or_assign_trial_duration(u4, now=day3) == 7
    assert duration_pilot.get_user_trial_duration_assignment(u4)["variant"] == "cap_fallback"

    # Raise caps, then STOP new enrollments (enroll_new='0'): new u5 is NOT enrolled, existing u3 stays 25d
    _set_duration_pilot_flags(enabled="1", enroll_new="0", daily_cap="20", total_cap="150")
    assert duration_pilot.resolve_or_assign_trial_duration(u5, now=day3) is None
    assert duration_pilot.get_user_trial_duration_assignment(u5) is None
    assert duration_pilot.resolve_or_assign_trial_duration(u3, now=day3) == 25

    # Hard off (enabled='0'): new u6 gets None and unprovisioned u3 no longer returns 25d override
    _set_duration_pilot_flags(enabled="0", enroll_new="0", daily_cap="20", total_cap="150")
    assert duration_pilot.resolve_or_assign_trial_duration(u6, now=day3) is None
    assert duration_pilot.get_locked_trial_days_for_user(u3) is None
    # Once a key was already provisioned before hard-off, reporting its locked length stays truthful
    duration_pilot.mark_trial_duration_provisioned(u1, now=day1)
    assert duration_pilot.get_locked_trial_days_for_user(u1) == 25


def test_35_day_consented_report_and_pre_registration_data_boundary(monkeypatch, tmp_path):
    _, std_1m_id = _setup_migrated_db(monkeypatch, tmp_path, "pilot_report_35d.sqlite3")
    _set_duration_pilot_flags(enabled="1", enroll_new="1", daily_cap="20", total_cap="150")
    c7 = db_campaigns.create_campaign("Pilot 7d", code="rep_7d", trial_duration_days=7)
    c25 = db_campaigns.create_campaign("Pilot 25d", code="rep_25d", trial_duration_days=25)

    t_mature = datetime(2026, 10, 15, 10, 0, 0, tzinfo=timezone.utc)
    t_immature = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)
    t_eval = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)

    def _seed_user(uid: int, tg_id: int, camp_code: str, assigned_at: datetime, *, consented: bool = True, connected: bool = True):
        with db_conn.get_db() as conn:
            conn.execute(
                "INSERT INTO users (id, telegram_id, username, used_trial, legal_consent_version, legal_consent_at) "
                "VALUES (?, ?, ?, 0, ?, ?)",
                (
                    uid,
                    tg_id,
                    f"rep_{uid}",
                    "2026-09-10" if consented else None,
                    assigned_at.strftime("%Y-%m-%d %H:%M:%S") if consented else None,
                ),
            )
            if consented:
                conn.execute(
                    "INSERT INTO legal_consents (user_id, version, source, accepted_at) VALUES (?, '2026-09-10', 'telegram_agreement_gate', ?)",
                    (uid, assigned_at.strftime("%Y-%m-%d %H:%M:%S")),
                )
        assert db_campaigns.attribute_user_to_campaign(uid, camp_code, is_new_user=True)[0] is True
        days = duration_pilot.resolve_or_assign_trial_duration(uid, now=assigned_at)
        assert days is not None
        with db_conn.get_db() as conn:
            conn.execute(
                "INSERT INTO vpn_keys (id, user_id, tariff_id, expires_at, traffic_used, sub_id) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    8000 + uid,
                    uid,
                    std_1m_id,
                    (assigned_at + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"),
                    2048 if connected else 0,
                    f"sub-rep-{uid}",
                ),
            )
        duration_pilot.mark_trial_duration_provisioned(uid, vpn_key_id=8000 + uid, now=assigned_at)

    # Mature 7d arm: 2 consented (u701 paid 145.00 on day 6; u702 paid late on day 36 -> excluded)
    _seed_user(701, 600701, c7["code"], t_mature, consented=True, connected=True)
    _seed_user(702, 600702, c7["code"], t_mature, consented=True, connected=False)
    # Immature 7d arm
    _seed_user(703, 600703, c7["code"], t_immature, consented=True, connected=True)
    # Unconsented 7d user -> excluded from consented denominator
    _seed_user(704, 600704, c7["code"], t_mature, consented=False, connected=True)

    # Mature 25d arm: 2 consented (u705 paid 130.50 on day 27 + renewal on day 33; u706 paid 145.00 on day 30)
    _seed_user(705, 600705, c25["code"], t_mature, consented=True, connected=True)
    _seed_user(706, 600706, c25["code"], t_mature, consented=True, connected=True)
    # Cap-fallback user -> excluded from trial_7 / trial_25 and overall arms
    _set_duration_pilot_flags(enabled="1", enroll_new="1", daily_cap="0", total_cap="150")
    _seed_user(707, 600707, c25["code"], t_mature, consented=True, connected=True)

    with db_conn.get_db() as conn:
        # u701 first commercial payment inside 35d
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (701, ?, 'r-701', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (std_1m_id, (t_mature + timedelta(days=6)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        # u702 paid on day 36 -> outside 35-day window
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (702, ?, 'r-702-late', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (std_1m_id, (t_mature + timedelta(days=36)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        # u705 first payment at 130.50 on day 27 + second renewal at 145.00 on day 33 (only first counts!)
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (705, ?, 'r-705-1', 'yookassa_qr', 13050, 30, 'paid', ?, 'renew')",
            (std_1m_id, (t_mature + timedelta(days=27)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (705, ?, 'r-705-2', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (std_1m_id, (t_mature + timedelta(days=33)).strftime("%Y-%m-%d %H:%M:%S")),
        )
        # u706 first payment at 145.00 on day 30
        conn.execute(
            "INSERT INTO payments (user_id, tariff_id, order_id, payment_type, amount_cents, period_days, status, paid_at, operation_type) "
            "VALUES (706, ?, 'r-706', 'yookassa_qr', 14500, 30, 'paid', ?, 'renew')",
            (std_1m_id, (t_mature + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")),
        )

    report = duration_pilot.get_trial_duration_pilot_report(window_days=35, now=t_eval)
    assert report["window_days"] == 35
    assert report["cohort_scope"] == "consented_new_telegram_users_only"
    assert report["historical_backfill"] is False
    assert report["unconsented_assigned_users"] == 1

    # Explicit pre-registration data boundary (never fabricated visits)
    boundary = report["pre_registration_data_boundary"]
    assert boundary["pre_registration_visits_available"] is False
    assert boundary["pre_consent_starts_available"] is False
    assert boundary["external_click_sources_required"] is True

    g7 = report["groups"]["trial_7"]
    assert g7["consented_assigned_users"] == 2
    assert g7["immature_consented_users"] == 1
    assert g7["connected_users"] == 1
    assert g7["first_paid_users"] == 1
    assert g7["first_paid_rate"] == 0.5
    assert g7["first_paid_revenue_cents"] == 14500
    assert g7["revenue_per_consented_user_rub"] == 72.5

    g25 = report["groups"]["trial_25"]
    assert g25["consented_assigned_users"] == 2
    assert g25["connected_users"] == 2
    assert g25["first_paid_users"] == 2
    assert g25["first_paid_rate"] == 1.0
    assert g25["first_paid_revenue_cents"] == 27550
    assert g25["first_paid_revenue_rub"] == 275.5
    assert g25["revenue_per_consented_user_rub"] == 137.75

    overall = report["overall"]
    assert overall["consented_assigned_users"] == 4
    assert overall["first_paid_users"] == 3
    assert overall["first_paid_revenue_cents"] == 42050

    assert report["excluded_cap_fallback"]["consented_assigned_users"] == 1


def test_referral_dynamic_copy_pluralization_and_primary_cta():
    text_def, kb_def = referral_handler.build_referral_screen(
        "https://t.me/arcvpnnbot?start=ref_ABC12345",
        trial_bonus=5,
        purchase_bonus=20,
        total_invited=4,
        earned_days=21,
    )
    assert "За первое подключение друга вы получите <b>5 дней</b>" in text_def
    assert "За его первую оплату вы оба получите <b>по 20 дней</b>" in text_def
    assert "21 день" in text_def
    assert "Приглашено · <b>4</b>" in text_def

    share_btn = kb_def.inline_keyboard[0][0]
    assert share_btn.text == "✉️ Поделиться в Telegram"
    assert getattr(share_btn, "style", None) == "primary"
    assert share_btn.url.startswith("https://t.me/share/url?url=https%3A%2F%2Ft.me%2Farcvpnnbot%3Fstart%3Dref_ABC12345&text=")
    assert kb_def.inline_keyboard[1][0].copy_text.text == "https://t.me/arcvpnnbot?start=ref_ABC12345"
    assert [btn.callback_data for btn in kb_def.inline_keyboard[-1]] == ["start"]

    # Dynamic bonus updates reflect immediately with proper Russian pluralization
    text_dyn, kb_dyn = referral_handler.build_referral_screen(
        "https://t.me/arcvpnnbot?start=ref_XYZ98765",
        trial_bonus=3,
        purchase_bonus=21,
        total_invited=1,
        earned_days=2,
    )
    assert "<b>3 дня</b>" in text_dyn
    assert "<b>по 21 день</b>" in text_dyn
    assert "2 дня" in text_dyn
    from urllib.parse import parse_qs, urlparse
    share = parse_qs(urlparse(kb_dyn.inline_keyboard[0][0].url).query)
    assert share["url"] == [kb_dyn.inline_keyboard[1][0].copy_text.text]
    assert "После твоей первой оплаты подписки мы оба получим по 21 день" in share["text"][0]


@pytest.mark.parametrize("trial, purchase", [(0, 0), (1, 0), (0, 2)])
def test_referral_omits_zero_bonuses_and_preserves_history(trial, purchase):
    from urllib.parse import parse_qs, urlparse

    text, markup = referral_handler.build_referral_screen(
        "https://example.test/invite", trial_bonus=trial, purchase_bonus=purchase,
        total_invited=3, earned_days=14,
    )
    assert "14 дней" in text and "0 дней" not in text
    assert ("первое подключение" in text) == bool(trial)
    assert ("первую оплату друга" in text) == bool(purchase)
    share = parse_qs(urlparse(markup.inline_keyboard[0][0].url).query)
    assert ("оплаты подписки" in share["text"][0]) == bool(purchase)
    assert sum(b.style == "primary" for row in markup.inline_keyboard for b in row) == 1


def test_referral_disabled_does_not_create_invitation(monkeypatch):
    callback = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock())
    monkeypatch.setattr(referral_handler, "is_referral_enabled", lambda: False)
    asyncio.run(referral_handler.show_referral_system(callback))
    callback.answer.assert_awaited_once_with("Приглашения сейчас недоступны.", show_alert=True)


def test_25_day_default_issues_only_new_telegram_trials(monkeypatch, tmp_path):
    from database.migrations import migration_81

    _setup_migrated_db(monkeypatch, tmp_path, "telegram_trial_25.sqlite3")
    import subscription_api as api

    panel_calls, lte_calls = _stub_panel(monkeypatch)
    first_id, next_id = 940001, 940002
    asyncio.run(start_handler.cmd_start(
        _FakeMessage(first_id, first_name="Old"), _FakeFSMState(), SimpleNamespace(args=""),
    ))
    with db_conn.get_db() as conn:
        old_user_id = get_user_by_telegram_id(first_id)["id"]
        expires_before = conn.execute(
            "SELECT expires_at FROM vpn_keys WHERE user_id = ?", (old_user_id,),
        ).fetchone()["expires_at"]
        migration_81(conn)
    assert get_trial_days() == 25
    assert api.app.test_client().get("/api/public/config").get_json()["telegram_trial_days"] == 25
    asyncio.run(start_handler.cmd_start(
        _FakeMessage(next_id, first_name="New"), _FakeFSMState(), SimpleNamespace(args=""),
    ))
    assert [entry["expire_days"] for entry in panel_calls] == [7, 25]
    assert [requested["quota_gb"] for requested in lte_calls] == [5, 5]
    with db_conn.get_db() as conn:
        assert conn.execute(
            "SELECT expires_at FROM vpn_keys WHERE user_id = ?", (old_user_id,),
        ).fetchone()["expires_at"] == expires_before
