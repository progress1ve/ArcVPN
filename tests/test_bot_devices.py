"""Private Telegram controls, using only synthetic rows in temporary SQLite."""
import asyncio
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from bot.handlers.user import devices as ui
from database import connection, db_webapp as store
from database.migrations import run_migrations


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setattr(connection, "DB_PATH", tmp_path / "devices.db")
    run_migrations()
    with connection.get_db() as db:
        db.execute("INSERT INTO users(id,telegram_id,device_limit) VALUES(1,21,2),(2,22,2)")
        db.execute("""INSERT INTO vpn_keys(id,user_id,tariff_id,sub_id,client_uuid,expires_at)
                      VALUES(1,1,1,'fixture','test',datetime('now','+5 days'))""")
    store.register_import_device("fixture", "A", "ios", "Phone", "A & <B>")
    state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=21, user_id=21))
    msg = SimpleNamespace(
        chat=SimpleNamespace(type="private", id=21), from_user=SimpleNamespace(id=21), answer=AsyncMock(),
        photo=None, video=None, document=None, animation=None, edit_text=AsyncMock(), answer_rich=AsyncMock(),
    )
    callback = SimpleNamespace(message=msg, from_user=msg.from_user, answer=AsyncMock())
    return callback, state


def click(chat, data):
    callback, state = chat
    callback.data = data
    callback.answer.reset_mock()
    callback.message.edit_text.reset_mock()
    asyncio.run(ui.router.propagate_event("callback_query", callback, state=state))
    callback.answer.assert_awaited_once()
    if not callback.message.edit_text.await_count:
        return None
    sent = callback.message.edit_text.await_args.kwargs
    return SimpleNamespace(blocks=sent["rich_message"].blocks, inline=sent["reply_markup"].inline_keyboard)


def embedded(screen):
    return [b for block in screen.blocks if block.type == "buttons" for b in block.buttons]


def buttons(screen):
    return embedded(screen) + [b for row in screen.inline for b in row]


def confirm(chat, route):
    screen = click(chat, route)
    confirm_button, = embedded(screen)
    (cancel,), = screen.inline
    assert cancel.text == "Отмена"
    assert confirm_button.callback_data.startswith("dev:ok:")
    assert confirm_button.style == ("danger" if "release" in route else "primary")
    return confirm_button.callback_data


def send_name(chat, text):
    callback, state = chat
    callback.message.text = text
    return asyncio.run(ui.router.propagate_event("message", callback.message, state=state))


def test_device_list_rich_buttons_and_name_safety(chat):
    panel = click(chat, "bot_devices")
    assert panel.blocks[0].photo.media.path.name == "arc-subscription-v4.png"
    assert "1 из 2" in str(panel)
    controls = buttons(panel)
    assert [b.callback_data for b in embedded(panel)] == ["dev:view:1"]
    assert "A & <B>" in controls[0].text
    assert {b.callback_data for b in controls} == {"dev:view:1", "bot_connect", "my_keys", "start"}
    assert all(not b.web_app and not b.url for b in controls)
    selected = click(chat, controls[0].callback_data)
    assert selected.blocks[1].text == "A & <B>"
    assert {"dev:rename:1", "dev:release:1"} == {b.callback_data for b in embedded(selected)}


def test_rename_length_normalization_and_cancel(chat):
    callback, state = chat
    asyncio.run(state.set_state("checkout"))
    asyncio.run(state.update_data(order="placeholder"))
    click(chat, "dev:rename:1")
    send_name(chat, "a")
    send_name(chat, "a" * 61)
    assert callback.message.answer.await_count == 2
    assert store.get_user_devices(21)[0]["display_name"] == "A & <B>"
    send_name(chat, "   Планшет    2 ")
    assert store.get_user_devices(21)[0]["display_name"] == "Планшет 2"
    assert "Название изменено" in str(callback.message.answer_rich.await_args.kwargs["rich_message"])
    rename_panel = click(chat, "dev:rename:1")
    assert not embedded(rename_panel) and rename_panel.inline[0][0].text == "Отмена"
    click(chat, buttons(rename_panel)[0].callback_data)
    assert send_name(chat, "отменено") is UNHANDLED
    assert store.get_user_devices(21)[0]["display_name"] == "Планшет 2"
    assert asyncio.run(state.get_data()) == {"order": "placeholder"}
    assert asyncio.run(state.get_state()) == "checkout"


def test_external_navigation_abandons_rename_and_start_is_never_captured(chat):
    callback, state = chat
    click(chat, "dev:rename:1")
    assert send_name(chat, "/start") is UNHANDLED
    callback.data = "my_keys"
    assert asyncio.run(ui.router.propagate_event("callback_query", callback, state=state)) is UNHANDLED
    assert send_name(chat, "unrelated") is UNHANDLED
    assert store.get_user_devices(21)[0]["display_name"] == "A & <B>"


def test_release_restore_and_replay(chat):
    release = confirm(chat, "dev:release:1")
    assert store.get_device_usage(21) == (1, 2)
    result = click(chat, release)
    assert "Место освобождено" in str(result)
    assert [b.callback_data for b in embedded(result)] == ["bot_connect"]
    assert store.get_device_usage(21) == (0, 2)
    assert "устарела" in str(click(chat, release))
    removed = click(chat, "dev:off:0")
    assert buttons(removed)[0].callback_data == "dev:restore:1"
    restore = confirm(chat, "dev:restore:1")
    assert store.get_device_usage(21) == (0, 2)
    assert "Доступ восстановлен" in str(click(chat, restore))
    assert store.get_device_usage(21) == (1, 2)
    assert "устарела" in str(click(chat, restore))
    assert "устарела" in str(click(chat, release))
    assert store.get_device_usage(21) == (1, 2)


def test_confirmations_expire_and_recheck_device(chat, monkeypatch):
    release = confirm(chat, "dev:release:1")
    assert store.rename_user_device(21, 1, "Changed elsewhere")
    assert "устарела" in str(click(chat, release))
    assert store.get_device_usage(21) == (1, 2)
    now = [0]
    monkeypatch.setattr(ui, "time", SimpleNamespace(monotonic=lambda: now[0]))
    release = confirm(chat, "dev:release:1")
    now[0] = 301
    assert "устарела" in str(click(chat, release))
    assert store.get_device_usage(21) == (1, 2)


def test_cancel_invalidates_release(chat):
    release = confirm(chat, "dev:release:1")
    click(chat, "dev:view:1")
    assert "устарела" in str(click(chat, release))
    assert store.get_device_usage(21) == (1, 2)


def test_restore_needs_the_same_revocation_and_an_available_slot(chat):
    assert store.revoke_user_device(21, 1)
    restore = confirm(chat, "dev:restore:1")
    with connection.get_db() as db:
        db.execute("UPDATE user_devices SET revoked_at='2026-01-02 00:00:00'")
    assert "устарела" in str(click(chat, restore))
    restore = confirm(chat, "dev:restore:1")
    with connection.get_db() as db:
        db.execute("UPDATE users SET device_limit=1 WHERE telegram_id=21")
    store.register_import_device("fixture", "B", "ios", "Tablet", "Tablet")
    assert "Все места заняты" in str(click(chat, restore))
    assert "Все места заняты" in str(click(chat, "dev:restore:1"))
    assert [d["id"] for d in store.get_restorable_devices(21)] == [1]


@pytest.mark.parametrize("kind", ["mismatch", "group", "banned", "foreign"])
def test_account_boundaries(chat, kind):
    callback, _ = chat
    release = confirm(chat, "dev:release:1")
    callback.message.chat.type = "group" if kind == "group" else "private"
    if kind == "mismatch":
        callback.message.chat.id = 22
    if kind == "banned":
        with connection.get_db() as db:
            db.execute("UPDATE users SET is_banned=1 WHERE telegram_id=21")
    if kind == "foreign":
        callback.from_user.id = callback.message.chat.id = 22
    for data in [release, "dev:view:1", "dev:release:1", "dev:rename:1"]:
        screen = click(chat, data)
        if kind == "foreign":
            assert "устарела" in str(screen) and "A & <B>" not in str(screen)
        else:
            assert screen is None and callback.answer.await_args.kwargs["show_alert"]
    assert store.get_device_usage(21) == (1, 2)


def test_pagination_malformed_callbacks_and_db_error(chat, monkeypatch):
    with connection.get_db() as db:
        db.execute("UPDATE users SET device_limit=7 WHERE telegram_id=21")
    for n in range(6):
        store.register_import_device("fixture", str(n), "linux", "", f"Desktop {n}")
    page = click(chat, "bot_devices")
    assert len(embedded(page)) == 5 and all(b.callback_data.startswith("dev:view:") for b in embedded(page))
    first = buttons(page)
    assert all(len(b.callback_data.encode()) <= 64 for b in first)
    assert "dev:list:1" in {b.callback_data for b in first}
    second = buttons(click(chat, "dev:list:1"))
    current = [b.callback_data for b in first + second if b.callback_data.startswith("dev:view:")]
    assert len(current) == len(set(current)) == 7
    selected = click(chat, current[-1])
    assert "dev:list:1" in {b.callback_data for b in buttons(selected)}
    assert "dev:list:0" in {b.callback_data for b in second}
    assert "устарела" in str(click(chat, "dev:release:garbage"))
    assert "устарела" in str(click(chat, "dev:ok:bogus"))

    def fail(_):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(store, "get_user_devices", fail)
    assert click(chat, "bot_devices") is None
    assert chat[0].answer.await_args.kwargs["show_alert"]
