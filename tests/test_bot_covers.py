import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import database.requests
from bot.handlers.user import start
from bot.utils import message_editor as editor


def _message(photo=None):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=1), photo=photo, video=None, document=None,
        animation=None, delete=AsyncMock(), answer_photo=AsyncMock(),
        edit_media=AsyncMock(), edit_text=AsyncMock(),
    )


def test_help_callback_uses_latest_cover_and_keeps_buttons(monkeypatch):
    caption = "<b>Справка по сервису</b>"
    legacy = json.dumps({"text": caption, "photo_file_id": "old"})
    monkeypatch.setattr(editor, "get_setting", lambda key: legacy)
    monkeypatch.setattr(database.requests, "get_setting", lambda key, default: default)
    monkeypatch.setattr(start, "is_user_banned", lambda user_id: False)

    msg = _message()
    asyncio.run(start.show_help(msg))
    sent = msg.edit_media.await_args.kwargs
    assert sent["media"].media.path.name == "arc-help-v3.png"
    assert sent["media"].media.path.is_file()
    assert sent["media"].caption == caption
    buttons = sent["reply_markup"].inline_keyboard
    assert [b.text for b in buttons[0]] == ["Новости", "Поддержка"]
    assert buttons[-1][0].callback_data == "start"

    callback = SimpleNamespace(message=_message(photo=["old"]), answer=AsyncMock())
    asyncio.run(start.help_handler(callback))
    edited = callback.message.edit_media.await_args.kwargs
    assert edited["media"].media.path == sent["media"].media.path
    assert edited["media"].caption == caption
    assert edited["reply_markup"] == sent["reply_markup"]
    callback.answer.assert_awaited_once()


@pytest.mark.parametrize("key, filename", [
    ("main_page_text", "arc-cabinet-v10.png"),
    ("tariff_select_text", "arc-tariffs-v3.png"),
    ("payment_select_text", "arc-payment-v5.png"),
])
def test_legacy_template_previews(key, filename):
    msg = _message()
    data = {"text": "Test", "photo_file_id": "old"}
    asyncio.run(editor.send_editor_message(msg, key=key, data=data))
    photo = msg.edit_media.await_args.kwargs["media"].media
    assert photo.path.name == filename and photo.path.is_file()


def test_explicit_upload_and_unrelated_photos_still_work(monkeypatch):
    saved = {}
    monkeypatch.setattr(editor, "set_setting", saved.__setitem__)
    monkeypatch.setattr(editor, "get_setting", saved.get)
    upload = _message(photo=[SimpleNamespace(file_id="selected")])
    upload.caption = None
    editor.save_message_data("help_page_text", upload)
    msg = _message()
    asyncio.run(editor.send_editor_message(msg, key="help_page_text"))
    assert msg.edit_media.await_args.kwargs["media"].media == "selected"
    data = {"text": "Test", "photo_file_id": "original"}
    asyncio.run(editor.send_editor_message(msg, key="trial_page_text", data=data))
    assert msg.edit_media.await_args.kwargs["media"].media == "original"


def test_long_help_text_does_not_become_a_telegram_caption():
    msg = _message()
    data = {"text": "a" * 1025, "photo_file_id": "old"}
    asyncio.run(editor.send_editor_message(msg, key="help_page_text", data=data))
    msg.answer_photo.assert_not_awaited()
    assert msg.edit_text.await_args.kwargs["text"] == data["text"]
