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
        chat=SimpleNamespace(type="private"), from_user=SimpleNamespace(id=21, is_bot=True),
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
    (active(lte_used_bytes=6 * 1024**3), False, "addons"),
    (None, False, "buy_key"),
])
def test_home_priorities(key, recurring, action):
    markup = start.create_main_menu_kb(key, recurring=recurring)
    assert [len(row) for row in markup.inline_keyboard] == [1, 2, 2]
    first, connect, other, invite, help_button = buttons(markup)
    assert [b.style for b in buttons(markup)] == ["primary", None, None, None, None]
    if action == "addons":
        assert first.web_app.url.endswith("/app/?screen=addons")
    elif action == "app":
        assert first.web_app.url.endswith("/app/") and connect.callback_data == "bot_connect"
    else:
        assert first.callback_data == action
    assert other.callback_data == ("my_keys" if key else "bot_settings")
    assert (invite.callback_data, help_button.callback_data) == ("referral_system", "bot_help")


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
    asyncio.run(show_menu(outgoing, text, markup, photo=start._cabinet_banner(), force_new=True))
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
        assert [b["type"] for b in blocks] == ["photo", "heading", "paragraph", "blockquote", "buttons"]
        attachment = blocks[0]["photo"]["media"]
        assert start._cabinet_banner().path.name == "arc-cabinet-v10.png"
        assert attachment.startswith("attach://") and attachment[9:] in fields
        assert "<b>" not in str(blocks)
        secondary = json.loads(fields["reply_markup"])["inline_keyboard"]
        assert len(secondary) == (1 if is_trial else 2) and len(secondary[0]) == 2
        assert blocks[-1]["buttons"][0]["style"] == "primary"
        assert len(blocks[-1]["buttons"]) == 1
        if is_trial:
            assert blocks[-1]["buttons"][0]["web_app"]["url"].endswith("/app/?screen=connect")
        else:
            assert blocks[-1]["buttons"][0]["web_app"]["url"].endswith("/app/")
        blocks[0]["photo"] = [{"file_id": "test", "file_unique_id": "test", "width": 1920, "height": 1080}]
        incoming = Update.model_validate({
            "update_id": 1,
            "callback_query": {
                "id": "test", "chat_instance": "test", "data": secondary[0][0]["callback_data"],
                "from": {"id": 21, "is_bot": False, "first_name": "Test"},
                "message": {"message_id": 42, "date": 1700000000, "rich_message": rich, "reply_markup": {"inline_keyboard": secondary},
                            "chat": {"id": 21, "type": "private"}},
            },
        })
        assert incoming.callback_query.message.rich_message.blocks[-1].buttons[0].style == "primary"
        assert incoming.callback_query.message.reply_markup.inline_keyboard[0][0].callback_data == incoming.callback_query.data


def test_rejected_rich_falls_back_to_same_actions_only_on_rejection():
    msg = message()
    markup = start.create_main_menu_kb(active())
    msg.answer_rich.side_effect = TelegramBadRequest(method=None, message="unsupported")
    asyncio.run(show_menu(msg, "ArcVPN", markup, force_new=True))
    assert msg.answer.await_args.kwargs["reply_markup"] == markup
    msg.answer_rich.side_effect = TelegramNetworkError(method=None, message="timeout")
    with pytest.raises(TelegramNetworkError):
        asyncio.run(show_menu(msg, "ArcVPN", markup, force_new=True))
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
    assert rich.blocks[-1].buttons[0].text == "Открыть ArcVPN"
    assert "42 из 50 ГБ" in str(rich.blocks)
    callback.answer.assert_awaited_once()
    asyncio.run(keys.show_my_keys(21, msg))
    assert "42 из 50 ГБ" in msg.edit_media.await_args.kwargs["media"].caption
    assert msg.edit_media.await_args.kwargs["media"].media.path.name == "arc-subscription-v4.png"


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
    assert ("admin_panel" in actions) == admin
    assert "bot_sections" not in actions
    assert {"referral_system", "my_keys", "bot_help", "bot_connect"} <= set(actions)
    if admin:
        assert [len(row) for row in markup.inline_keyboard[-2:]] == [1, 1]
        assert [row[0].text for row in markup.inline_keyboard[-2:]] == ["Business Console", "Состояние сервисов"]
    assert "referral_system" not in [b.callback_data for b in buttons(start.create_main_menu_kb(active(), show_referral=False))]


def test_rejected_rich_keeps_the_original_cabinet_cover_and_navigation():
    msg = message()
    markup = start.create_main_menu_kb(active())
    msg.answer_rich.side_effect = TelegramBadRequest(method=None, message="unsupported")
    asyncio.run(show_menu(msg, "ArcVPN", markup, force_new=True, photo=start._cabinet_banner()))
    args = msg.answer_photo.await_args.kwargs
    assert args["photo"].path.name == "arc-cabinet-v10.png"
    assert args["reply_markup"] == markup


def test_settings_and_help_have_their_original_banners(monkeypatch):
    msg = message()
    callback = SimpleNamespace(message=msg, answer=AsyncMock())
    asyncio.run(start.bot_settings_menu_handler(callback))
    assert msg.edit_media.await_args.kwargs["media"].media.path.name == "arc-settings-v4.png"
    monkeypatch.setattr(requests, "get_setting", lambda key, default: default)
    asyncio.run(start.show_fallback_help(msg))
    assert msg.edit_media.await_args.kwargs["media"].media.path.name == "arc-help-v3.png"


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
    asyncio.run(show_menu(msg, "ArcVPN", start.create_main_menu_kb(active())))
    msg.answer_rich.assert_awaited_once()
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
