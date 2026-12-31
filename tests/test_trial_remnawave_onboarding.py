import sqlite3
import asyncio
from contextlib import contextmanager

from bot.handlers.user.start import create_onboarding_kb, trial_welcome_text
from bot.handlers.user.trial import provision_trial_for_user
from bot.utils.payment_flow_ui import tariff_comparison, tariff_product_keyboard


class FakeRemnawave:
    def __init__(self, existing=None):
        self.existing = existing
        self.add_calls = 0
        self.update_calls = 0
        self.closed = False

    async def get_user(self, username):
        return self.existing

    async def add_client(self, **kwargs):
        self.add_calls += 1
        return {"vlessUuid": "11111111-1111-1111-1111-111111111111"}

    async def update_client_full(self, **kwargs):
        self.update_calls += 1
        return True

    async def close(self):
        self.closed = True


def test_trial_provisions_exactly_one_native_remnawave_user(monkeypatch):
    import database.requests as requests
    import database.connection as connection
    import bot.services.vpn_api as vpn_api

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE vpn_keys (id INTEGER PRIMARY KEY, user_id INTEGER, panel_email TEXT)")

    @contextmanager
    def fake_db():
        yield conn

    client = FakeRemnawave()
    monkeypatch.setattr(connection, "get_db", fake_db)
    monkeypatch.setattr("database.db_trials.get_db", fake_db)
    monkeypatch.setattr(requests, "get_trial_days", lambda: 7)
    monkeypatch.setattr(requests, "get_standard_trial_tariff", lambda: {
        "id": 3, "device_limit": 3, "traffic_limit_gb": 1024,
    })
    monkeypatch.setattr(requests, "acquire_trial_entitlement", lambda *_: {"status": "provisioning", "acquired": True})
    monkeypatch.setattr(requests, "get_all_servers", lambda: [
        {"id": 1, "is_active": 1, "panel_type": "xui"},
        {"id": 9, "is_active": 1, "panel_type": "remnawave"},
    ])
    monkeypatch.setattr(requests, "fail_trial_entitlement", lambda *_: True)
    monkeypatch.setattr(requests, "activate_trial_entitlement", lambda *_: True)

    def create_key(**kwargs):
        conn.execute(
            "INSERT INTO vpn_keys(user_id, panel_email) VALUES (?, ?)",
            (kwargs["user_id"], kwargs["panel_email"]),
        )
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    monkeypatch.setattr(requests, "create_vpn_key_admin", create_key)
    monkeypatch.setattr(vpn_api, "get_client_from_server_data", lambda _: client)
    monkeypatch.setattr("bot.services.lte_identity.provision_lte_identity", lambda *_, **__: _noop())
    referral_rewards = []
    monkeypatch.setattr(
        "bot.services.billing.process_referral_trial_reward",
        lambda user_id: referral_rewards.append(user_id),
    )
    cycle_starts = []
    monkeypatch.setattr(
        "database.db_traffic_cycles.start_or_preserve_traffic_cycle",
        lambda user_id, **kwargs: cycle_starts.append((user_id, kwargs)),
    )

    result = asyncio.run(provision_trial_for_user({"id": 41, "telegram_id": 1001}))

    assert result["trial_days"] == 7
    assert result["trial_traffic_gb"] == 5
    assert result["created_keys"] == [{"key_id": 1, "server_name": "ArcVPN"}]
    assert client.add_calls == 1
    assert client.closed is True
    assert cycle_starts == [(41, {"preserve_existing": False})]
    assert referral_rewards == []
    assert conn.execute("SELECT panel_email FROM vpn_keys").fetchone()[0] == "arc_user_41"


def test_first_device_connection_grants_referral_reward_before_marking(monkeypatch):
    import bot.services.billing as billing
    import bot.services.scheduler as scheduler
    import database.requests as requests

    events = []

    async def reward(user_id):
        events.append(("reward", user_id))

    async def send(*_args, **_kwargs):
        events.append(("notify", None))

    monkeypatch.setattr(billing, "process_referral_trial_reward", reward)
    monkeypatch.setattr(requests, "mark_key_connect_notified", lambda key_id: events.append(("mark", key_id)))
    monkeypatch.setattr(scheduler, "notification_allowed", lambda *_: True)
    monkeypatch.setattr(scheduler, "send_to_user", send)

    key = {
        "id": 8,
        "user_id": 41,
        "telegram_id": 1001,
        "custom_name": "Телефон",
        "connect_notified": 0,
    }
    result = asyncio.run(scheduler._process_first_device_connection(object(), key, 1, 2))

    assert result is True
    assert events == [("reward", 41), ("notify", None), ("mark", 8)]
    assert key["connect_notified"] == 1


async def _noop():
    return None


def test_onboarding_opens_device_selection_after_trial_is_ready(monkeypatch):
    monkeypatch.setenv("WEBAPP_URL", "https://example.test/")
    markup = create_onboarding_kb(trial_ready=True)
    buttons = [button for row in markup.inline_keyboard for button in row]
    assert [button.text for button in buttons] == ["📱 Настроить устройство", "❓ Помощь", "🏠 На главную"]
    assert buttons[0].web_app.url == "https://example.test/app/?screen=connect"
    assert buttons[1].callback_data == "bot_help"

    fallback = create_onboarding_kb(trial_ready=False).inline_keyboard[0][0]
    assert fallback.text == "🚀 Открыть кабинет"
    assert fallback.web_app.url == "https://example.test/app/"

    text = trial_welcome_text({"first_name": "Alex"}, {"trial_days": 25, "trial_traffic_gb": 5})
    assert "25 дней" in text
    assert "Для режима обхода · <b>5 ГБ LTE</b>" in text
    assert "Серверов:" not in text



def test_trial_discount_button_opens_unrestricted_catalog(monkeypatch):
    from bot.utils import payment_flow_ui
    from database import db_first_purchase_discount

    monkeypatch.setenv("WEBAPP_URL", "https://example.test")
    monkeypatch.setattr("database.requests.get_user_internal_id", lambda telegram_id: 7)
    offer = {
        "early_schedule": True,
        "vpn_key_id": 42,
        "discount_percent": 15,
        "expires_at_msk": "18.12.2026 в 21:00 МСК",
    }
    monkeypatch.setattr(db_first_purchase_discount, "get_first_purchase_discount_offer", lambda *args, **kwargs: offer)
    delivered = []

    async def send(message, text, markup, photo, inline_from):
        assert photo.path.name == "arc-payment-v5.png"
        assert inline_from == 1
        delivered.append((text, markup))

    monkeypatch.setattr(payment_flow_ui, "show_menu", send)
    assert asyncio.run(payment_flow_ui.show_trial_discount_catalog(object(), 1001, 41)) is False
    assert asyncio.run(payment_flow_ui.show_trial_discount_catalog(object(), 1001, 42)) is True
    assert len(delivered) == 1
    text, markup = delivered[0]
    assert "15%" in text and "21:00 МСК" in text
    assert markup.inline_keyboard[0][0].web_app.url == "https://example.test/app/?screen=tariffs&offer_entry=trial_first_purchase"


def test_tariff_catalog_always_contains_structured_products():
    tariffs = [
        {"product_code": "economy", "device_limit": 2, "lte_quota_gb": 0, "price_rub": 931, "period_months": 12},
        {"product_code": "standard", "device_limit": 3, "lte_quota_gb": 45, "price_rub": 1469, "period_months": 12},
        {"product_code": "family", "device_limit": 8, "lte_quota_gb": 115, "price_rub": 3389, "period_months": 12},
    ]
    assert tariff_comparison(tariffs) == [
        ("Тариф", "Устройств", "LTE"),
        ("Эконом", "2", "нет"), ("Стандарт", "3", "45 ГБ"), ("Семейный", "8", "115 ГБ"),
    ]
    assert [row[0].text for row in tariff_product_keyboard(tariffs).inline_keyboard[:3]] == [
        "🌱 Эконом · от 78 ₽/мес", "⭐ Стандарт · от 122 ₽/мес", "👪 Семейный · от 282 ₽/мес",
    ]

def test_start_devices_match_active_slots(monkeypatch):
    from database import db_webapp
    from bot.handlers.user.start import build_fallback_home_text

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE users (id INTEGER, telegram_id INTEGER, device_limit INTEGER);
        CREATE TABLE user_devices (id INTEGER, user_id INTEGER, is_active INTEGER);
        INSERT INTO users VALUES (1, 123, 8), (2, 234, NULL), (3, 345, 3);
        INSERT INTO user_devices VALUES (1,1,1),(2,1,NULL),(3,1,0),(4,2,1);
    """)

    @contextmanager
    def connection():
        yield con

    monkeypatch.setattr(db_webapp, "get_db", connection)
    assert db_webapp.get_device_usage(123) == (2, 8)
    assert db_webapp.get_device_usage(234) == (1, 2)
    assert db_webapp.get_device_usage(345) == (0, 3)
    assert db_webapp.get_device_usage(456) is None
    user = {"telegram_id": 123}
    text = build_fallback_home_text(user, {"is_active": True, "lte_quota_gb": 5, "lte_used_bytes": 0})
    trial = trial_welcome_text(user, {"trial_days": 7, "trial_traffic_gb": 5})
    for content in [text, trial]:
        assert "Устройства · <b>2 из 8</b>" in content
        assert "Основной трафик" not in content
    assert "5 из 5 ГБ" in text
    assert "5 ГБ" in trial
    assert "Устройства" not in build_fallback_home_text(user, None)
    con.close()
    assert "Устройства · <b>—</b>" in build_fallback_home_text(user, {"is_active": True})


def test_telegram_covers_keep_long_messages_readable():
    from bot.handlers.user.start import _cabinet_banner
    from bot.utils.payment_flow_ui import payment_cover

    assert _cabinet_banner().path.name == "arc-cabinet-v10.png"
    assert payment_cover("Оплата").path.name == "arc-payment-v5.png"
    assert payment_cover("а" * 1025) is None
