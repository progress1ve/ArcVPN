import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import subscription_api as api
from bot.handlers.user.keys import _subscription_urls


def test_bot_publishes_one_shared_link_and_keeps_primary_import_path():
    primary, import_url = _subscription_urls("example-device-alias")

    assert primary == "https://sub.arccnet.space/sub/example-device-alias?hwid=1"
    assert import_url == "https://sub.arccnet.space/import/example-device-alias"


def test_status_publishes_only_shared_address():
    keys = [
        {"id": 1, "sub_id": "existing-id", "is_active": True},
        {"id": 2, "sub_id": None, "is_active": False},
    ]
    with (
        api.app.test_request_context("/api/status"),
        patch.object(api, "_webapp_telegram_id", return_value=42),
        patch.object(api, "get_user_entitlements", return_value={}),
        patch.object(api, "get_user_keys_for_display", return_value=keys),
        patch.object(api, "_public_links", return_value={}),
    ):
        response = api.api_status()

    published = response.get_json()["keys"]
    assert published[0]["sub_url"] == "https://sub.arccnet.space/sub/existing-id?hwid=1"
    assert published[0]["import_url"] == "https://sub.arccnet.space/import/existing-id"
    assert "no-store" in response.headers["Cache-Control"]
    assert published[1]["sub_url"] is None
    assert all("reserve_sub_url" not in row and "alternate_sub_url" not in row for row in published)


def test_old_reserve_callback_opens_standard_subscription():
    from bot.handlers.user import keys
    callback = object()
    with patch.object(keys, "show_subscription_handler", new_callable=AsyncMock) as show:
        asyncio.run(keys.show_cdn_subscription(callback))
    show.assert_awaited_once_with(callback)


@pytest.fixture
def import_screen(monkeypatch):
    from bot.handlers.user import keys

    message = SimpleNamespace(chat=SimpleNamespace(type="private"))
    callback = SimpleNamespace(message=message, from_user=SimpleNamespace(id=42), answer=AsyncMock())
    primary = {"id": 41, "is_active": 1, "sub_id": "example-device-alias"}
    render = AsyncMock()
    monkeypatch.setattr("database.requests.get_user_primary_key", lambda user_id: primary)
    monkeypatch.setattr(keys, "is_user_banned", lambda _: False)
    monkeypatch.setattr(keys, "safe_edit_or_send", render)

    async def card(message, text, markup, **kwargs):
        await render(message, text, reply_markup=markup, **kwargs)

    monkeypatch.setattr(keys, "show_menu", card)
    return keys, callback, render, primary


@pytest.mark.parametrize("kind,banned", [("group", False), ("private", True)])
def test_import_link_stays_private_and_checks_access(import_screen, monkeypatch, kind, banned):
    keys, callback, render, _ = import_screen
    callback.message.chat.type = kind
    monkeypatch.setattr(keys, "is_user_banned", lambda _: banned)
    asyncio.run(keys.show_subscription_handler(callback))
    callback.answer.assert_awaited_once()
    render.assert_not_awaited()


def test_missing_link_does_not_render_a_broken_import(import_screen):
    keys, callback, render, primary = import_screen
    primary["sub_id"] = None
    asyncio.run(keys.show_subscription_handler(callback))
    callback.answer.assert_awaited_once()
    assert "Ссылка пока недоступна" in callback.answer.await_args.args[0]
    render.assert_not_awaited()


def test_subscription_answers_then_edits_for_navigation(import_screen, monkeypatch):
    keys, callback, render, primary = import_screen
    primary.update(traffic_limit=None, lte_quota_gb=None)
    monkeypatch.setattr("database.db_webapp.get_device_usage", lambda _: (0, 3))
    monkeypatch.setattr("database.db_webapp.refresh_lte_cycle", lambda _: {"lte_quota_gb": None, "lte_used_bytes": None})
    asyncio.run(keys.show_my_keys(callback.from_user.id, callback.message, is_callback=False))
    assert render.await_args.kwargs["force_new"]
    text = render.await_args.args[1]
    assert "0 из 3" in text and "без ограничений" not in text and "закончился" not in text
    assert "LTE · <b>—</b>" in text
    asyncio.run(keys.key_details_handler(callback))
    assert not render.await_args.kwargs["force_new"]
    assert render.await_args.args[1] == text


def test_bot_manual_import_keeps_address_out_of_chat(import_screen):
    keys, callback, render, primary = import_screen
    asyncio.run(keys.show_subscription_handler(callback))
    text = render.await_args.args[1]
    rows = render.await_args.kwargs["reply_markup"].inline_keyboard
    shared, bridge = _subscription_urls(primary["sub_id"])
    assert primary["sub_id"] not in text and "буфера обмена" in text
    assert rows[0][0].copy_text.text == shared and rows[0][0].style == "primary"
    assert [button.url for button in rows[1]] == [bridge, bridge + "?client=incy"]
    assert [[button.callback_data for button in row] for row in rows[-2:]] == [["bot_connect"], ["start"]]
    callback.answer.assert_awaited_once()


def test_long_import_link_needs_explicit_reveal(import_screen, monkeypatch):
    keys, callback, render, _ = import_screen
    long_url = "https://example.test/?" + "a" * 250 + "&option=1"
    monkeypatch.setattr(keys, "_subscription_urls", lambda _: (long_url, "https://example.test/import"))
    asyncio.run(keys.show_subscription_handler(callback))
    action = render.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
    assert not action.copy_text and action.callback_data == "subscription_reveal"
    assert long_url[:100] not in render.await_args.args[1]
    asyncio.run(keys.reveal_subscription_handler(callback))
    assert "&amp;option=1</code>" in render.await_args.args[1]
    assert render.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "show_subscription"


@pytest.mark.parametrize("platform", ["apple", "android", "windows", "linux"])
def test_device_instructions_keep_both_clients(import_screen, platform):
    keys, callback, render, primary = import_screen
    asyncio.run(keys.device_instructions_handler(callback))
    rows = render.await_args.kwargs["reply_markup"].inline_keyboard
    callback.data = "instruction_" + platform
    assert any(b.callback_data == callback.data for row in rows for b in row)
    asyncio.run(keys.instruction_device_handler(callback))
    rows = render.await_args.kwargs["reply_markup"].inline_keyboard
    _, bridge = _subscription_urls(primary["sub_id"])
    assert primary["sub_id"] not in render.await_args.args[1]
    assert all(button.url.startswith("https://") for button in rows[0])
    assert [button.url for button in rows[1]] == [bridge, bridge + "?client=incy"]
    assert rows[2][0].callback_data == "show_subscription"
    assert [[button.callback_data for button in row] for row in rows[-2:]] == [["device_instructions"], ["start"]]


def test_stale_button_on_expired_subscription_offers_renewal(import_screen):
    keys, callback, render, primary = import_screen
    primary.update(is_active=False, expires_at="2025-11-18 07:30:00")
    asyncio.run(keys.show_subscription_handler(callback))
    assert "истёк" in render.await_args.args[1]
    rows = render.await_args.kwargs["reply_markup"].inline_keyboard
    assert rows[0][0].callback_data == "key_renew:41"
    assert not any(b.copy_text or b.url or b.callback_data == "bot_connect" for row in rows for b in row)


def test_exhausted_lte_does_not_disable_main_subscription(import_screen, monkeypatch):
    keys, callback, render, primary = import_screen
    primary.update(lte_quota_gb=5, lte_used_bytes=5 * 1024**3, traffic_limit=8 * 1024**3, traffic_used=3 * 1024**3)
    monkeypatch.setattr("database.db_webapp.get_device_usage", lambda _: None)
    monkeypatch.setattr("database.db_webapp.refresh_lte_cycle", lambda _: primary)
    asyncio.run(keys.show_my_keys(42, callback.message, prepend_text="Оплата прошла."))
    text = render.await_args.args[1]
    assert text.startswith("Оплата прошла.") and "Трафик LTE закончился" in text
    assert "5 ГБ из 8 ГБ" not in text and "Остаток трафика" not in text
    assert "Устройства · <b>—</b>" in text
    rows = render.await_args.kwargs["reply_markup"].inline_keyboard
    assert any(b.callback_data == "bot_connect" for row in rows for b in row)
    primary.update(traffic_used=primary["traffic_limit"])
    asyncio.run(keys.show_my_keys(42, callback.message))
    rows = render.await_args.kwargs["reply_markup"].inline_keyboard
    assert not any(b.callback_data == "bot_connect" for row in rows for b in row)
    assert rows[0][0].callback_data == "key_renew:41"
