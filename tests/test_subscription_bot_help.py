import asyncio
from unittest.mock import AsyncMock
import subscription_api as api
from bot.handlers.user import start

def test_support_deeplink_uses_configured_bot(monkeypatch):
    monkeypatch.setattr(api, '_get_bot_username', lambda: 'ArcVPN_test_bot')
    assert api._subscription_support_url() == 'https://t.me/ArcVPN_test_bot?start=help'

def test_help_callback_and_deeplink_share_same_menu(monkeypatch):
    from types import SimpleNamespace
    from database import requests

    editor = AsyncMock()
    monkeypatch.setattr(start, 'show_menu', editor)
    links = {"support_channel_link": "https://t.me/support_test", "news_channel_link": "https://t.me/news_test"}
    monkeypatch.setattr(requests, "get_setting", lambda key, default: links.get(key, default))
    asyncio.run(start.show_fallback_help(object()))
    assert 'Помощь ArcVPN' in editor.call_args.args[1]
    markup = editor.call_args.args[2]
    assert editor.call_args.kwargs["inline_from"] == 1
    (support,), (app, news), (home,) = markup.inline_keyboard
    assert home.text == "🏠 На главную" and home.callback_data == "start"
    assert app.web_app.url.endswith("/app/")
    assert support.url == links["support_channel_link"] and news.url == links["news_channel_link"]
    for name in ("help", "bot_help", "bot_faq:connect"):
        callback = SimpleNamespace(message=object(), data=name, answer=AsyncMock())
        asyncio.run(start.help_handler(callback))
        callback.answer.assert_awaited_once()
        assert editor.call_args.args[2] == markup
