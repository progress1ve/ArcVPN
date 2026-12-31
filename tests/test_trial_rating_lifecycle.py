import asyncio
import sqlite3
from contextlib import contextmanager

import database.connection
from bot.handlers.user import lifecycle
from bot.services.scheduler import _send_lifecycle_batch
from bot.utils.payment_flow_ui import tariff_product_keyboard


def _connection():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE vpn_keys (id INTEGER PRIMARY KEY, user_id INTEGER, expires_at TEXT, last_online_at TEXT);
        CREATE TABLE trial_entitlements (
            user_id INTEGER PRIMARY KEY, vpn_key_id INTEGER, status TEXT NOT NULL, activated_at TEXT
        );
        CREATE TABLE payments (user_id INTEGER, status TEXT, payment_type TEXT, operation_type TEXT, offer_code TEXT);
        CREATE TABLE trial_winback_offers (user_id INTEGER PRIMARY KEY, sent_at TEXT, reminder_sent_at TEXT, claimed_order_id TEXT);
        CREATE TABLE lifecycle_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, event_key TEXT NOT NULL,
            answer TEXT, sent_at TEXT DEFAULT CURRENT_TIMESTAMP, answered_at TEXT,
            UNIQUE(user_id, event_key)
        );
        INSERT INTO settings VALUES ('lifecycle_eligible_after', '2020-01-01 00:00:00');
        INSERT INTO users(id,telegram_id) VALUES (1,1001),(2,1002);
        INSERT INTO trial_entitlements(user_id,status,activated_at)
        VALUES (1,'active',datetime('now','-25 hours')),(2,'active',datetime('now','-23 hours'));
    """)
    return conn


class _Bot:
    def __init__(self):
        self.sent = []

    async def send_photo(self, telegram_id, photo, caption, reply_markup, parse_mode=None, caption_entities=None):
        self.sent.append((telegram_id, caption, reply_markup, parse_mode, photo.path))
        assert '<b>' not in caption and '</b>' not in caption
        assert caption_entities and any(entity.type == 'bold' for entity in caption_entities)

    async def send_message(self, telegram_id, text, reply_markup):
        self.sent.append((telegram_id, text, reply_markup))


def test_trial_rating_is_sent_once_after_24_hours(monkeypatch):
    conn = _connection()

    @contextmanager
    def fake_db():
        yield conn
        conn.commit()

    monkeypatch.setattr(database.connection, "get_db", fake_db)
    bot = _Bot()
    asyncio.run(_send_lifecycle_batch(bot))
    asyncio.run(_send_lifecycle_batch(bot))

    assert [item[0] for item in bot.sent] == [1001]
    assert "Как работает ArcVPN?" in bot.sent[0][1]
    assert bot.sent[0][3] is None
    assert bot.sent[0][4].endswith("arc-feedback-v5.png")
    buttons = [button.callback_data for row in bot.sent[0][2].inline_keyboard for button in row]
    assert "lifecycle_rating:service" in buttons
    assert not any(value.endswith((":1", ":3", ":5")) for value in buttons)
    event = conn.execute("SELECT event_key FROM lifecycle_events WHERE user_id=1").fetchone()
    assert event["event_key"] == "trial_day1_rating"
    assert conn.execute("SELECT COUNT(*) FROM lifecycle_events WHERE user_id=2").fetchone()[0] == 0


def test_connected_expired_trial_gets_one_offer_not_generic_winback(monkeypatch):
    conn = _connection()
    conn.executescript("""
        INSERT INTO users(id,telegram_id) VALUES (4,1004);
        INSERT INTO vpn_keys(id,user_id,expires_at,last_online_at)
        VALUES (44,4,datetime('now','-3 days'),datetime('now','-4 days'));
        INSERT INTO trial_entitlements(user_id,vpn_key_id,status,activated_at)
        VALUES (4,44,'active',datetime('now','-10 days'));
    """)

    @contextmanager
    def fake_db():
        yield conn
        conn.commit()

    monkeypatch.setattr(database.connection, "get_db", fake_db)
    bot = _Bot()
    asyncio.run(_send_lifecycle_batch(bot))
    asyncio.run(_send_lifecycle_batch(bot))
    offers = [item for item in bot.sent if item[0] == 1004 and "скидкой 20%" in item[1]]
    assert len(offers) == 1
    assert offers[0][4].endswith("arc-winback-v4.png")
    assert "скидкой 20%" in offers[0][1]
    button = offers[0][2].inline_keyboard[0][0]
    assert button.style == "primary"
    assert button.web_app and "offer=trial_winback" in button.web_app.url
    assert button.url is None
    assert conn.execute("SELECT sent_at FROM trial_winback_offers WHERE user_id=4").fetchone()[0]


def test_winback_caption_has_bold_entities_without_html_and_sends_once(monkeypatch):
    conn = _connection()
    conn.execute("INSERT INTO vpn_keys(id,user_id,expires_at) VALUES(11,1,datetime('now','-3 days'))")
    @contextmanager
    def fake_db():
        yield conn
        conn.commit()
    monkeypatch.setattr(database.connection, 'get_db', fake_db)
    bot = _Bot()
    asyncio.run(_send_lifecycle_batch(bot))
    asyncio.run(_send_lifecycle_batch(bot))
    sent = [item for item in bot.sent if 'За ответ добавим' in item[1]]
    assert len(sent) == 1 and sent[0][3] is None
    assert sent[0][4].endswith("arc-winback-v4.png")
    payload = lifecycle.WINBACK_MESSAGE.as_caption_kwargs()
    caption = payload['caption'].encode('utf-16-le')
    bold = [caption[2 * e.offset:2 * (e.offset + e.length)].decode('utf-16-le') for e in payload['caption_entities']]
    assert bold == ['Подписка закончилась', '3 дня ArcVPN']
    assert payload['parse_mode'] is None and '<b>' not in payload['caption']


def test_rating_detail_and_back_work_for_current_and_old_event_keys(monkeypatch):
    conn = _connection()
    conn.executescript("""
        INSERT INTO lifecycle_events(user_id,event_key) VALUES (1,'trial_day1_rating');
        INSERT INTO lifecycle_events(user_id,event_key) VALUES (2,'day5_rating');
    """)

    @contextmanager
    def fake_db():
        yield conn
        conn.commit()

    monkeypatch.setattr(lifecycle, "get_db", fake_db)
    assert lifecycle._record_rating_answer(1001, "other") == (True, 1)
    assert lifecycle._reset_rating_answer(1001)
    assert lifecycle._record_rating_answer(1001, "service") == (True, 1)
    assert lifecycle._record_rating_detail(1001, "Не открывался YouTube")
    assert conn.execute("SELECT answer FROM lifecycle_events WHERE user_id=1").fetchone()[0] == "service: Не открывался YouTube"
    assert lifecycle._record_rating_answer(1002, "other") == (True, 2)
    assert lifecycle._record_rating_detail(1002, "Больше серверов")
    assert conn.execute("SELECT answer FROM lifecycle_events WHERE user_id=2").fetchone()[0] == "other: Больше серверов"
    assert lifecycle._record_rating_answer(1002, "5") == (False, None)
    assert lifecycle._reset_rating_answer(1002)
    assert conn.execute("SELECT answer FROM lifecycle_events WHERE user_id=2").fetchone()[0] is None


def test_renew_tariff_back_button_returns_to_main_cabinet():
    markup = tariff_product_keyboard([{"product_code": "standard"}], key_id=42)
    assert markup.inline_keyboard[-1][0].callback_data == "start"


def test_tariff_keyboard_opens_custom_builder_before_back(monkeypatch):
    monkeypatch.setenv("WEBAPP_URL", "https://arccnet.space")
    markup = tariff_product_keyboard([
        {"product_code": "economy"},
        {"product_code": "standard"},
        {"product_code": "family"},
    ], key_id=42)
    custom = markup.inline_keyboard[-3][0]
    assert custom.text == "Собрать свой тариф"
    assert custom.web_app.url == "https://arccnet.space/app?screen=custom-tariff"
    addons = markup.inline_keyboard[-2]
    assert [button.text for button in addons] == ["Добавить места", "Пополнить LTE"]
    assert "addon=devices" in addons[0].web_app.url
    assert "addon=traffic" in addons[1].web_app.url
    assert markup.inline_keyboard[-1][0].callback_data == "start"


def test_subscription_screen_renders_after_renewal_back(monkeypatch):
    import database.requests as requests
    import bot.handlers.user.keys as keys_handler

    rendered = {}

    async def capture(message, text, **kwargs):
        rendered.update(text=text, markup=kwargs["reply_markup"])

    monkeypatch.setenv("WEBAPP_URL", "https://arccnet.space")
    monkeypatch.setattr(requests, "get_user_primary_key", lambda telegram_id: None)
    monkeypatch.setattr(keys_handler, "safe_edit_or_send", capture)
    asyncio.run(keys_handler.show_my_keys(123, object()))

    assert "Подписка ещё не оформлена" in rendered["text"]
    rows = rendered["markup"].inline_keyboard
    assert rows[0][0].callback_data == "buy_key" and rows[0][0].style == "primary"
    assert rows[1][0].web_app.url == "https://arccnet.space/app/"


def test_active_subscription_screen_after_renewal_hides_private_link(monkeypatch):
    import database.requests as requests
    import bot.handlers.user.keys as keys_handler

    rendered = {}

    async def capture(message, text, **kwargs):
        rendered.update(text=text, markup=kwargs["reply_markup"])

    monkeypatch.setenv("WEBAPP_URL", "https://arccnet.space")
    monkeypatch.setattr(requests, "get_user_primary_key", lambda telegram_id: {
        "id": 185,
        "is_active": 1,
        "expires_at": "2027-07-08T12:00:00+00:00",
        "traffic_used": 0,
        "traffic_limit": 0,
        "lte_used_bytes": 13 * 1024**3,
        "lte_quota_gb": 45,
        "sub_id": "stable-test-id",
    })
    monkeypatch.setattr("database.db_webapp.get_device_usage", lambda telegram_id: (1, 3))
    monkeypatch.setattr("database.db_webapp.refresh_lte_cycle", lambda _: {
        "lte_used_bytes": 13 * 1024**3, "lte_quota_gb": 45,
    })
    monkeypatch.setattr(requests, "is_traffic_exhausted", lambda primary: False)
    monkeypatch.setattr(keys_handler, "safe_edit_or_send", capture)
    asyncio.run(keys_handler.show_my_keys(123, object()))

    text = rendered["text"]
    assert "stable-test-id" not in text
    assert "8 июля" in text and "1 из 3" in text
    assert "32 из 45 ГБ" in text and "без ограничений" in text
    buttons = [button for row in rendered["markup"].inline_keyboard for button in row]
    assert [b.callback_data for b in buttons if b.style == "primary"] == ["key_renew:185"]
    assert {"bot_connect", "bot_settings", "start"} <= {b.callback_data for b in buttons}
    assert {b.web_app.url for b in buttons if b.web_app} == {
        "https://arccnet.space/app/?screen=devices", "https://arccnet.space/app/?screen=addons",
    }


def test_blocked_user_is_suppressed_across_batches_and_network_error_retried(monkeypatch):
    from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError
    from aiogram.methods import SendPhoto
    conn = _connection()
    @contextmanager
    def fake_db():
        yield conn
        conn.commit()
    monkeypatch.setattr(database.connection, 'get_db', fake_db)
    class FailingBot(_Bot):
        def __init__(self, error):
            super().__init__()
            self.attempts = 0
            self.error = error
        async def send_photo(self, *args, **kwargs):
            self.attempts += 1
            raise self.error(method=SendPhoto(chat_id=1001, photo='x'), message='failure')
    blocked = FailingBot(TelegramForbiddenError)
    asyncio.run(_send_lifecycle_batch(blocked))
    asyncio.run(_send_lifecycle_batch(blocked))
    assert blocked.attempts == 1
    assert conn.execute('SELECT count(*) FROM lifecycle_delivery_blocked').fetchone()[0] == 1
    conn.execute('DELETE FROM lifecycle_delivery_blocked')
    transient = FailingBot(TelegramNetworkError)
    asyncio.run(_send_lifecycle_batch(transient))
    asyncio.run(_send_lifecycle_batch(transient))
    assert transient.attempts == 2
