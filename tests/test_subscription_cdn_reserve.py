from unittest.mock import patch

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
    import asyncio
    from unittest.mock import AsyncMock
    from bot.handlers.user import keys
    callback = object()
    with patch.object(keys, "show_subscription_handler", new_callable=AsyncMock) as show:
        asyncio.run(keys.show_cdn_subscription(callback))
    show.assert_awaited_once_with(callback)
