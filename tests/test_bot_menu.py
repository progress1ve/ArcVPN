"""Telegram transport and navigation, using only synthetic users and no network."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import Message, Update

from bot.handlers.user import start
from bot.middlewares.parse_mode_fallback import SafeParseSession
from bot.utils.text import safe_edit_or_send
from bot.utils.user_ui import show_menu
from database import db_webapp, requests


def active(days=10, **changes):
    return {
        "id": 31, "expires_at": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(),
        "is_active": days > 0, "lte_quota_gb": 5, "lte_used_bytes": 2 * 1024**3,
        **changes,
    }


def buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


def message():
    return SimpleNamespace(
        chat=SimpleNamespace(type="private", id=21), from_user=SimpleNamespace(id=21, is_bot=True),
        photo=None, video=None, document=None, animation=None,
        answer_rich=AsyncMock(), edit_text=AsyncMock(), answer=AsyncMock(), delete=AsyncMock(),
        edit_media=AsyncMock(), answer_photo=AsyncMock(),
    )


@pytest.mark.parametrize("key,recurring,action", [
    (active(), False, "app"),
    (active(2), False, "key_renew:31"),
    (active(2), True, "app"),
    (active(-2), False, "key_renew:31"),
    (active(traffic_limit=100, traffic_used=100), False, "key_renew:31"),
    (active(lte_used_bytes=None), False, "app"),
    (active(lte_quota_gb=0), False, "app"),
    (active(lte_used_bytes=6 * 1024**3), False, "app"),
    (None, False, "buy_key"),
])
def test_home_priorities(key, recurring, action):
    markup = start.create_main_menu_kb(key, recurring=recurring)
    all_actions = buttons(markup)
    assert len(markup.inline_keyboard) <= 4
    first = all_actions[0]
    assert first.style == "primary"
    if action == "app":
        assert first.web_app.url.endswith("/app/")
    else:
        assert first.callback_data == action
    callbacks = {b.callback_data for b in all_actions}
    assert {"referral_system", "bot_help", "bot_settings"} <= callbacks
    if key:
        assert "my_keys" in callbacks
        renew, = [b for b in all_actions if b.callback_data == "key_renew:31"]
        assert "Продлить подписку" in renew.text and renew.style in ("primary", "success")
    else:
        assert not any(c and c.startswith("key_renew") for c in callbacks)


@pytest.mark.parametrize("is_trial", [True, False])
def test_actual_aiogram_multipart_and_incoming_callback(monkeypatch, is_trial):
    monkeypatch.setattr(db_webapp, "get_device_usage", lambda uid: (1, 3))
    user = {"telegram_id": 21}
    if is_trial:
        text = start.trial_welcome_text(user, {"trial_days": 7, "trial_traffic_gb": 5})
        markup = start.create_onboarding_kb(trial_ready=True)
        assert "7 дней" in text
    else:
        text = start.build_fallback_home_text(user, active())
        markup = start.create_main_menu_kb(active())
        assert "1 из 3" in text and "3 из 5 ГБ" in text
    outgoing = message()
    asyncio.run(show_menu(outgoing, text, markup, photo=start._cabinet_banner(), force_new=True, inline_from=1 if is_trial else -1))
    args = outgoing.answer_rich.await_args.kwargs
    msg = Message.model_validate({
        "message_id": 42, "date": 1700000000, "chat": {"id": 21, "type": "private"},
    })
    bot = SimpleNamespace(default=DefaultBotProperties())
    session = SafeParseSession()
    for method in (msg.answer_rich(**args), msg.edit_text(**args, parse_mode=None)):
        form = session.build_form_data(bot, method)
        fields = {attrs["name"]: data for attrs, _, data in form._fields}
        rich = json.loads(fields["rich_message"])
        blocks = rich["blocks"]
        prefix = ["photo", "heading", "paragraph", "table"] if is_trial else ["photo", "paragraph", "table"]
        assert [b["type"] for b in blocks[:len(prefix)]] == prefix
        summary = blocks[len(prefix) - 1]
        assert summary["is_compact"] and len(summary["cells"]) == 2
        assert all(len(row) == 2 for row in summary["cells"])
        assert "🟢" not in str(blocks) and "Подписка активна" not in str(blocks)
        attachment = blocks[0]["photo"]["media"]
        assert start._cabinet_banner().path.name == "arc-cabinet-v10.png"
        assert attachment.startswith("attach://") and attachment[9:] in fields
        assert "<b>" not in str(blocks)
        inline = json.loads(fields["reply_markup"])["inline_keyboard"]
        controls = [block["buttons"] for block in blocks if block["type"] == "buttons"]
        assert [len(row) for row in controls] == ([1] if is_trial else [1, 2, 1])
        assert not any(b["type"] == "divider" for b in blocks)
        assert [len(row) for row in inline] == ([1, 1] if is_trial else [3])
        assert controls + inline == markup.model_dump(exclude_none=True)["inline_keyboard"]
        assert controls[0][0]["style"] == "primary"
        assert controls[0][0]["web_app"]["url"].endswith("/app/?screen=connect" if is_trial else "/app/")
        assert all(len(b["callback_data"].encode()) <= 64 for row in controls + inline for b in row if "callback_data" in b)
        blocks[0]["photo"] = [{"file_id": "test", "file_unique_id": "test", "width": 1920, "height": 1080}]
        incoming = Update.model_validate({
            "update_id": 1,
            "callback_query": {
                "id": "test", "chat_instance": "test", "data": inline[0][-1]["callback_data"],
                "from": {"id": 21, "is_bot": False, "first_name": "Test"},
                "message": {"message_id": 42, "date": 1700000000, "rich_message": rich,
                            "reply_markup": {"inline_keyboard": inline}, "chat": {"id": 21, "type": "private"}},
            },
        })
        received = incoming.callback_query.message.rich_message.blocks
        assert received[len(prefix)].buttons[0].style == "primary"
        assert incoming.callback_query.message.reply_markup.inline_keyboard[0][-1].callback_data == "bot_help"
        if not is_trial:
            assert received[len(prefix) + 1].buttons[0].callback_data == "bot_connect"


def test_rejected_rich_falls_back_to_same_actions_only_on_rejection():
    msg = message()
    markup = start.create_main_menu_kb(active())
    msg.answer_rich.side_effect = TelegramBadRequest(method=None, message="unsupported")
    asyncio.run(show_menu(msg, "ArcVPN", markup, force_new=True, inline_from=-1))
    assert msg.answer.await_args.kwargs["reply_markup"] == markup
    msg.answer_rich.side_effect = TelegramNetworkError(method=None, message="timeout")
    with pytest.raises(TelegramNetworkError):
        asyncio.run(show_menu(msg, "ArcVPN", markup, force_new=True, inline_from=-1))
    msg.answer.assert_awaited_once()


def test_return_edits_rich_and_tolerates_unchanged_message():
    msg = message()
    msg.edit_text.side_effect = TelegramBadRequest(method=None, message="Message is not modified")
    assert asyncio.run(show_menu(msg, "ArcVPN", start.create_main_menu_kb(active()))) is msg
    msg.edit_text.assert_awaited_once()
    assert msg.edit_text.await_args.kwargs["rich_message"].blocks[-1].type == "buttons"
    msg.answer.assert_not_awaited()


def test_paid_extra_lte_is_included_in_both_screens(monkeypatch):
    from bot.handlers.user import keys

    msg = message()
    callback = SimpleNamespace(from_user=msg.from_user, message=msg, answer=AsyncMock())
    state = SimpleNamespace(clear=AsyncMock())
    monkeypatch.setattr(start, "is_user_banned", lambda uid: False)
    monkeypatch.setattr(requests, "get_user", lambda uid: {"telegram_id": uid})
    monkeypatch.setattr(requests, "get_user_primary_key", lambda uid: active(lte_used_bytes=8 * 1024**3))
    monkeypatch.setattr(db_webapp, "get_device_usage", lambda uid: (1, 2))
    monkeypatch.setattr(db_webapp, "refresh_lte_cycle", lambda uid: {
        "lte_quota_gb": 5 + 45, "lte_used_bytes": 8 * 1024**3,
    })
    asyncio.run(start.callback_start(callback, state))
    rich = msg.edit_text.await_args.kwargs["rich_message"]
    assert any(block.type == "buttons" and block.buttons[0].text == "🚀 Открыть ArcVPN" for block in rich.blocks)
    assert "42 из 50 ГБ" in str(rich.blocks)
    callback.answer.assert_awaited_once()
    asyncio.run(keys.show_my_keys(21, msg))
    card = msg.edit_text.await_args.kwargs["rich_message"]
    assert "42 из 50 ГБ" in str(card.blocks)
    assert card.blocks[0].photo.media.path.name == "arc-subscription-v4.png"
    actions = [b for block in card.blocks if block.type == "buttons" for b in block.buttons]
    assert any(b.callback_data == "bot_devices" and not b.web_app for b in actions)
    assert not any(b.callback_data == "bot_settings" for b in actions)
    assert not any(b.web_app for b in actions)
    (devices, traffic), (home,) = msg.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert "addon=traffic" in traffic.web_app.url and "addon=devices" in devices.web_app.url
    assert home.callback_data == "start"


def test_only_public_command_is_start():
    from aiogram.filters import Command
    from bot.handlers.user import router

    commands = [
        command for child in router.chain_tail for handler in child.message.handlers
        for item in handler.filters or [] if isinstance(item.callback, Command)
        for command in item.callback.commands
    ]
    assert commands == ["start"]


@pytest.mark.parametrize("admin", [False, True])
def test_home_has_direct_access_and_full_width_admin_rows(admin):
    markup = start.create_main_menu_kb(active(), is_admin=admin)
    actions = [b.callback_data for b in buttons(markup)]
    assert "admin_panel" not in actions and "bot_sections" not in actions
    assert {"referral_system", "my_keys", "bot_help", "bot_connect", "bot_settings"} <= set(actions)
    assert all(b.text not in ("Business Console", "Состояние сервисов") for b in buttons(markup))
    assert any(b.text == "🛠 Админ-панель" for b in buttons(markup)) == admin
    assert [b.text for b in buttons(markup) if b.callback_data == "referral_system"] == ["👥 Рефералы"]
    if admin:
        admin_button, = markup.inline_keyboard[-1]
        assert admin_button.web_app.url == "https://panel.arccnet.space/"
    assert "referral_system" not in [b.callback_data for b in buttons(start.create_main_menu_kb(active(), show_referral=False))]


def test_rejected_rich_keeps_the_original_cabinet_cover_and_navigation():
    msg = message()
    markup = start.create_main_menu_kb(active())
    msg.answer_rich.side_effect = TelegramBadRequest(method=None, message="unsupported")
    asyncio.run(show_menu(msg, "ArcVPN", markup, force_new=True, photo=start._cabinet_banner(), inline_from=-1))
    args = msg.answer_photo.await_args.kwargs
    assert args["photo"].path.name == "arc-cabinet-v10.png"
    assert args["reply_markup"] == markup


def test_settings_help_and_unbind_confirmation(monkeypatch):
    from database import db_recurring
    msg = message()
    callback = SimpleNamespace(message=msg, from_user=msg.from_user, answer=AsyncMock())
    monkeypatch.setattr(start, "is_user_banned", lambda uid: False)
    monkeypatch.setattr(requests, "get_user_internal_id", lambda uid: 11)
    monkeypatch.setattr(db_recurring, "get_active_recurring_method", lambda uid: {"id": 3})
    monkeypatch.setattr(db_recurring, "disable_recurring_methods", lambda uid: pytest.fail("unconfirmed action"))
    asyncio.run(start.bot_settings_menu_handler(callback))
    blocks = msg.edit_text.await_args.kwargs["rich_message"].blocks
    assert blocks[0].photo.media.path.name == "arc-settings-v4.png"
    assert blocks[2].buttons[0].callback_data == "bot_recurring_confirm"
    asyncio.run(start.confirm_disable(callback))
    choices = [b for block in msg.edit_text.await_args.kwargs["rich_message"].blocks if block.type == "buttons" for b in block.buttons]
    assert choices[0].callback_data == "bot_recurring_disable" and choices[0].style == "danger"
    assert len(choices) == 1
    cancel, = buttons(msg.edit_text.await_args.kwargs["reply_markup"])
    assert cancel.text == "Отмена" and cancel.callback_data == "bot_recurring_settings"
    monkeypatch.setattr(requests, "get_setting", lambda key, default: default)
    asyncio.run(start.show_fallback_help(msg))
    blocks = msg.edit_text.await_args.kwargs["rich_message"].blocks
    assert blocks[0].photo.media.path.name == "arc-help-v3.png"
    support, = [b for block in blocks if block.type == "buttons" for b in block.buttons]
    assert support.style == "primary" and "поддержку" in support.text
    (app, news), (home,) = msg.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert home.callback_data == "start" and home.text == "🏠 На главную"
    assert app.web_app and news.url


@pytest.mark.parametrize("length", [23, 270])
def test_connect_always_shows_private_link_and_copies_when_supported(monkeypatch, length):
    from bot.handlers.user import keys
    msg = message()
    callback = SimpleNamespace(message=msg, from_user=msg.from_user, answer=AsyncMock())
    sample_url = "https://example.test/" + "a" * length + "?x=42&y=123"
    monkeypatch.setattr(keys, "_subscription_urls", lambda _: (sample_url, "https://example.test/import"))
    monkeypatch.setattr(start, "is_user_banned", lambda uid: False)
    monkeypatch.setattr(requests, "get_user_primary_key", lambda uid: active(sub_id="fixture"))
    asyncio.run(start.fallback_connect_handler(callback))
    blocks = msg.edit_text.await_args.kwargs["rich_message"].blocks
    assert blocks[2].text[0].type == "code" and blocks[2].text[0].text == sample_url
    controls = [b for block in blocks if block.type == "buttons" for b in block.buttons]
    copies = [b.copy_text.text for b in controls if b.copy_text]
    assert copies == ([sample_url] if len(sample_url) <= 256 else [])
    if copies:
        assert blocks[3].buttons[0].copy_text.text == sample_url
    assert [b.url for b in controls if b.url] == ["https://example.test/import", "https://example.test/import?client=incy"]
    (guide, app), (home,) = msg.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert guide.callback_data == "device_instructions" and app.web_app.url.endswith("screen=connect")
    assert home.callback_data == "start" and all(not b.copy_text for b in (guide, app, home))


def test_photo_edit_does_not_remove_working_screen_on_failure():
    msg = message()
    msg.edit_media.side_effect = TelegramBadRequest(method=None, message="Message can't be edited")
    msg.answer_photo.side_effect = TelegramNetworkError(method=None, message="timeout")
    with pytest.raises(TelegramNetworkError):
        asyncio.run(safe_edit_or_send(msg, "ArcVPN", photo="test"))
    msg.delete.assert_not_awaited()


def test_callback_in_group_does_not_load_import_urls(monkeypatch):
    msg = message()
    msg.chat.type = "supergroup"
    callback = SimpleNamespace(from_user=msg.from_user, message=msg, answer=AsyncMock())
    monkeypatch.setattr(requests, "get_user_primary_key", lambda uid: pytest.fail("unexpected account lookup"))
    asyncio.run(start.fallback_connect_handler(callback))
    callback.answer.assert_awaited_once()
    msg.edit_text.assert_not_awaited()


def test_return_from_media_keeps_the_rich_home():
    msg = message()
    msg.photo = [object()]
    asyncio.run(show_menu(msg, "ArcVPN", start.create_main_menu_kb(active()), inline_from=-1))
    msg.answer_rich.assert_awaited_once()
    assert msg.answer_rich.await_args.kwargs["reply_markup"].inline_keyboard[0][-1].callback_data == "bot_help"
    msg.delete.assert_awaited_once()
    msg.edit_text.assert_not_awaited()


def test_start_and_old_callback_do_not_show_account_data_in_group():
    msg = message()
    msg.chat.type = "group"
    state = SimpleNamespace(clear=AsyncMock())
    asyncio.run(start.cmd_start(msg, state, SimpleNamespace(args=None)))
    msg.answer.assert_awaited_once()
    callback = SimpleNamespace(from_user=msg.from_user, message=msg, answer=AsyncMock())
    asyncio.run(start.callback_start(callback, state))
    callback.answer.assert_awaited_once()
    state.clear.assert_not_awaited()
    msg.answer_rich.assert_not_awaited()
    msg.edit_text.assert_not_awaited()


@pytest.mark.parametrize("event,deliveries", [("trial", 1), ("purchase", 2)])
def test_bonus_notice_matches_event_without_extra_deliveries(monkeypatch, event, deliveries):
    import aiogram
    from bot.services import billing

    bot = SimpleNamespace(send_message=AsyncMock(), session=SimpleNamespace(close=AsyncMock()))
    monkeypatch.setattr(aiogram, "Bot", lambda **kwargs: bot)
    monkeypatch.setattr(billing, "get_user_by_id", lambda uid: {"telegram_id": uid, "username": "A&B"})
    asyncio.run(billing._notify_referral_bonus(21, 22, 2, kind=event))
    calls = bot.send_message.await_args_list
    assert len(calls) == deliveries
    assert [call.kwargs["chat_id"] for call in calls] == [21, 22][:deliveries]
    assert all("+2 дня" in call.kwargs["text"] for call in calls)
    assert "@A&amp;B" in calls[0].kwargs["text"]
    assert ("подключил" if event == "trial" else "оплатил") in calls[0].kwargs["text"]

@pytest.mark.parametrize("target", [None, 31])
def test_tariff_actions_follow_the_matching_product(target):
    from bot.utils.payment_flow_ui import show_catalog, tariff_product_keyboard
    plans = [{"product_code": code, "price_rub": 150, "period_months": 1, "device_limit": 3}
             for code in ("standard", "family")]
    msg = message()
    asyncio.run(show_catalog(msg, plans, key_id=target, active=target is not None))
    args = msg.edit_text.await_args.kwargs
    blocks = args["rich_message"].blocks
    assert [b.type for b in blocks] == ["photo", "heading"] + (["paragraph"] if target else []) + [
        "table", "buttons", "buttons",
    ]
    assert blocks[0].photo.media.path.name == "arc-tariffs-v3.png"
    if target:
        assert "Оставшиеся дни сохранятся" in str(blocks[2].text)
    table = blocks[-3]
    assert table.is_compact and len(table.cells) == 3
    for pos, code in [(1, "standard"), (2, "family")]:
        action = blocks[-3 + pos].buttons[0]
        icon = "⭐" if code == "standard" else "👪"
        assert action.text == f"{icon} {table.cells[pos][0].text} · от 150 ₽/мес"
        assert action.callback_data == f"select_product:{code}:{target or 'new'}"
    assert args["reply_markup"].inline_keyboard == tariff_product_keyboard(plans, key_id=target).inline_keyboard[2:]
    assert [len(row) for row in args["reply_markup"].inline_keyboard] == ([2, 1, 1] if target else [1, 1])
    home, = args["reply_markup"].inline_keyboard[-1]
    assert home.text == "🏠 На главную" and home.callback_data == "start"
    assert all(not b.style for b in buttons(args["reply_markup"]))


def test_another_private_chat_cannot_receive_a_personal_link(monkeypatch):
    msg = message()
    msg.chat.id = 22
    callback = SimpleNamespace(message=msg, from_user=msg.from_user, answer=AsyncMock())
    monkeypatch.setattr(requests, "get_user_primary_key", lambda uid: pytest.fail("unexpected account lookup"))
    asyncio.run(start.fallback_connect_handler(callback))
    callback.answer.assert_awaited_once()
    msg.edit_text.assert_not_awaited()


@pytest.mark.parametrize("admin,referrals", [(False, False), (True, True)])
@pytest.mark.parametrize("key", [None, active(2), active(15), active(-1)])
def test_home_screen_separates_account_actions_from_shortcuts(monkeypatch, key, admin, referrals):
    msg = message()
    monkeypatch.setattr(start, "ADMIN_IDS", [21] if admin else [])
    monkeypatch.setattr(start, "is_referral_enabled", lambda: referrals)
    monkeypatch.setattr(db_webapp, "get_device_usage", lambda uid: (1, 3))
    monkeypatch.setattr(start, "with_lte_balance", lambda data, _: data)
    asyncio.run(start._show_home(msg, {"telegram_id": 21}, key))
    args = msg.edit_text.await_args.kwargs
    rich = [b for block in args["rich_message"].blocks if block.type == "buttons" for b in block.buttons]
    inline = args["reply_markup"].inline_keyboard
    assert [b.callback_data for b in inline[0]] == (["referral_system"] if referrals else []) + [
        "bot_settings", "bot_help",
    ]
    assert len(inline) == 1 + int(admin)
    if admin:
        assert inline[-1][0].text == "🛠 Админ-панель"
    assert all(not b.style for row in inline for b in row)
    assert sum(b.callback_data == ("key_renew:31" if key else "buy_key") for b in rich) == 1
    original = start.create_main_menu_kb(key, is_admin=admin, show_referral=referrals)
    assert [b.text for b in rich + buttons(args["reply_markup"])] == [b.text for b in buttons(original)]


def test_renew_catalog_fallback_includes_prices_limits_and_all_routes():
    from bot.utils.payment_flow_ui import show_catalog, tariff_product_keyboard
    msg = message()
    msg.edit_text.side_effect = TelegramBadRequest(method=None, message="unsupported")
    plans = [{"product_code": "family", "price_rub": 3389, "period_months": 12,
              "device_limit": 8, "lte_quota_gb": 115}]
    asyncio.run(show_catalog(msg, plans, key_id=31, active=True))
    args = msg.edit_media.await_args.kwargs
    assert "Семейный · 8 · 115 ГБ" in args["media"].caption
    assert args["media"].caption.index("дни сохранятся") < args["media"].caption.index("Семейный")
    assert args["reply_markup"] == tariff_product_keyboard(plans, key_id=31)
    assert buttons(args["reply_markup"])[0].text == "👪 Семейный · от 282 ₽/мес"
    msg.answer_rich.assert_not_awaited()


@pytest.mark.parametrize("renew", [False, True])
@pytest.mark.parametrize("promo", [False, True])
def test_methods_keep_payment_in_message_and_coupon_and_back_below(monkeypatch, renew, promo):
    from bot.utils.payment_flow_ui import show_payment_method_selection_screen
    msg = message()
    msg.from_user.is_bot = not promo
    monkeypatch.setattr(requests, "get_tariff_by_id", lambda _: {"id": 13, "name": "План", "price_rub": 300})
    monkeypatch.setattr(requests, "get_key_details_for_user", lambda *_: {"id": 31})
    monkeypatch.setattr(requests, "get_user_internal_id", lambda _: 11)
    monkeypatch.setattr(requests, "get_setting", lambda *_: "1")
    monkeypatch.setattr(requests, "prepare_payment_order", lambda **_: {"order_id": "TEST", "discount_rub": 10 if promo else 0})
    for fn in ("is_cards_enabled", "is_yookassa_qr_configured"):
        monkeypatch.setattr(requests, fn, lambda: True)
    for fn in ("is_demo_payment_enabled", "is_heleket_configured", "is_cryptobot_configured"):
        monkeypatch.setattr(requests, fn, lambda: False)
    asyncio.run(show_payment_method_selection_screen(msg, 21, 13, key_id=31 if renew else None, has_promocode=promo))
    args = (msg.answer_rich if promo else msg.edit_text).await_args.kwargs
    actions = [b for block in args["rich_message"].blocks if block.type == "buttons" for b in block.buttons]
    assert [b.text for b in actions] == ["🏦 СБП", "💳 Банковская карта"]
    assert actions[0].callback_data == ("sc:31:13:TEST" if renew else "sc:0:13:TEST")
    rows = args["reply_markup"].inline_keyboard
    (back,), (home,) = rows[-2:]
    assert back.callback_data == ("key_renew:31" if renew else "buy_key")
    assert home.callback_data == "start" and home.text == "🏠 На главную"
    assert len(rows) == (2 if promo else 3)
    if not promo:
        assert rows[0][0].callback_data == ("use_promocode_renew:31:13:TEST" if renew else "use_promocode:13:TEST")


def test_no_external_rows_does_not_send_an_empty_keyboard():
    msg = message()
    markup = start.create_onboarding_kb(trial_ready=True)
    asyncio.run(show_menu(msg, "ArcVPN", markup, inline_from=3))
    args = msg.edit_text.await_args.kwargs
    assert args["reply_markup"] is None
    assert [len(block.buttons) for block in args["rich_message"].blocks if block.type == "buttons"] == [1, 1, 1]


@pytest.mark.parametrize("days,recurring", [(1, False), (35, True), (225, False)])
def test_home_starts_with_expiry_without_repeating_active_status(monkeypatch, days, recurring):
    monkeypatch.setattr(db_webapp, "get_device_usage", lambda uid: (2, 8))
    key = active(days)
    text = start.build_fallback_home_text({"telegram_id": 21}, key, recurring=recurring)
    assert start._expiry_label(key["expires_at"]) in text.splitlines()[0]
    assert ("Автопродление включено" in text) == recurring
    assert "Подписка активна" not in text and "🟢" not in text
    assert "2 из 8" in text and "Остаток LTE" in text
    assert "Подписка закончилась" in start.build_fallback_home_text({}, active(-1))
    assert "нет подписки" in start.build_fallback_home_text({}, None)


@pytest.mark.parametrize("limit,used", [(500, 260), (1024, 33), (0, 9), (500, 500)])
def test_subscription_retains_lte_and_exhaustion_without_general_counter(monkeypatch, limit, used):
    from bot.handlers.user import keys
    msg = message()
    key = active(traffic_limit=limit * 1024**3, traffic_used=used * 1024**3)
    monkeypatch.setattr(requests, "get_user_primary_key", lambda _: key)
    monkeypatch.setattr(db_webapp, "get_device_usage", lambda _: (2, 8))
    monkeypatch.setattr(keys, "with_lte_balance", lambda data, _: data)
    asyncio.run(keys.show_my_keys(21, msg))
    args = msg.edit_text.await_args.kwargs
    body = args["rich_message"].blocks
    table, = [b for b in body if b.type == "table"]
    assert [row[0].text for row in table.cells] == ["Устройства", "Остаток LTE"]
    assert "Остаток трафика" not in str(body) and "без ограничений" not in str(body)
    exhausted = limit > 0 and used >= limit
    assert ("Обычный трафик закончился" in str(body)) == exhausted
    assert ("bot_connect" in str(body)) == (not exhausted)
    assert args["reply_markup"].inline_keyboard[-1][0].callback_data == "start"


def test_home_always_occupies_its_own_final_row(monkeypatch):
    from bot.keyboards import user
    from bot.services.scheduler import _expired_keyboard
    from bot.utils.payment_flow_ui import tariff_product_keyboard
    monkeypatch.setattr(start, "get_setting", lambda *_: "0")
    for markup in (
        start.create_onboarding_kb(trial_ready=True), start._bot_settings_keyboard(0),
        user.device_instructions_kb(), user.back_and_home_kb("my_keys"),
        user.payment_method_kb(tariff_id=21, cards_enabled=True),
        user.renew_payment_method_kb(key_id=2, tariff_id=21, cards_enabled=True),
        user.tariff_select_kb([{"id": 8, "duration_days": 30, "price_rub": 90}], is_select_only=True),
        tariff_product_keyboard([{"product_code": "family"}], key_id=2), _expired_keyboard(2),
    ):
        home, = markup.inline_keyboard[-1]
        assert home.text == "🏠 На главную" and home.callback_data == "start"
        assert sum(b.callback_data == "start" for b in buttons(markup)) == 1
