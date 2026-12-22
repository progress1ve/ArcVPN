from unittest.mock import patch

import subscription_api as api
from subscription_api import _happ_add_url, _happ_subscription_target, _normalize_output_format
from subscription_pages import render_silent_incy_import_page


def test_happ_import_url_has_no_external_provider_binding():
    source = "https://sub.arccnet.space/sub/stable?format=json&device=browser"
    target = _happ_subscription_target(source)
    deeplink = _happ_add_url(source)

    assert target == source + "&arc-order=manual-v2"
    assert deeplink == f"happ://add/{target}"
    assert "providerid" not in target.lower()


def test_happ_import_order_revision_is_idempotent():
    source = "https://sub.arccnet.space/sub/stable?format=json&arc-order=old"

    target = _happ_subscription_target(source)

    assert target.count("arc-order=") == 1
    assert target.endswith("arc-order=manual-v2")


def test_browser_import_bridge_has_no_provider_id():
    sub_id = "master_subscription_123"
    response = api.app.test_client().get(f"/import/{sub_id}")

    assert response.status_code == 200
    assert b"providerid" not in response.data.lower()


def test_happ_import_redirect_keeps_composite_autoselect_format():
    sub_id = "master_subscription_123"
    client = api.app.test_client()

    happ = client.get(f"/import/{sub_id}", headers={"User-Agent": "Happ/2.9"})
    hiddify = client.get(f"/import/{sub_id}", headers={"User-Agent": "Hiddify/2.0"})

    assert happ.status_code == 302
    assert happ.headers["Location"].endswith(f"/sub/{sub_id}?format=json")
    assert hiddify.status_code == 302
    assert hiddify.headers["Location"].endswith(f"/sub/{sub_id}?format=plain")


def test_existing_happ_plain_subscription_refreshes_as_json():
    assert _normalize_output_format("plain", "happ") == "json"
    assert _normalize_output_format("plain", "hiddify") == "plain"
    assert _normalize_output_format("plain", "generic") == "plain"


def test_incy_default_subscription_includes_full_autoselect_profile():
    assert _normalize_output_format("", "incy") == "json"
    assert _normalize_output_format("", "hiddify") == "plain"


def test_cached_import_page_gets_one_url_without_registration():
    from types import SimpleNamespace
    client = api.app.test_client()
    key = SimpleNamespace(has_available_traffic=True)
    with patch.object(api, "register_import_device") as register, \
            patch.object(api, "get_active_key_by_subscription_id", return_value=key), \
            patch("bot.services.friend_subscriptions.guest_access_allowed", return_value=True):
        for token in ("device_one", "device_two"):
            result = client.post("/api/device/import/master_subscription_123", json={"device_token":token})
            assert result.status_code == 200 and "no-store" in result.headers["Cache-Control"]
            url = "https://sub.arccnet.space/sub/master_subscription_123?hwid=1"
            assert result.json == {"ok":True, "subscription_url":url, "import_url":"happ://add/" + url}
        register.assert_not_called()


def test_same_shared_address_without_browser_registration():
    client = api.app.test_client()
    path = "/import/master_subscription_123"
    with patch.object(api, "register_import_device") as register:
        for name in ("INCY", "Happ"):
            page = client.get(path + "?client=" + name.lower()).get_data(as_text=True)
            assert f'const client = "{name}"' in page
            assert 'import-clock-v1.webp' in page and 'import-clock-still-v1.webp' in page
            assert 'name="referrer" content="no-referrer"' in page
            assert 'action.onclick = callback' in page
            assert 'const subscriptionUrl = "https://sub.arccnet.space/sub/master_subscription_123?hwid=1";' in page
            assert 'encoder.encryptLink(subscriptionUrl' in page
            assert "'happ://add/' + subscriptionUrl" in page
            assert 'localStorage' not in page and '/api/device/import' not in page
        register.assert_not_called()
    response = client.get(path, headers={"User-Agent":"INCY/1"})
    assert response.headers["Location"].endswith("?format=json")


def test_cached_import_page_does_not_issue_unknown_subscription():
    with patch.object(api, "get_active_key_by_subscription_id", return_value=None):
        response = api.app.test_client().post("/api/device/import/master_subscription_123", json={})
    assert response.status_code == 404 and "subscription_url" not in response.json


def test_incy_import_bridge_is_black_and_opens_fragment_payload():
    page = render_silent_incy_import_page()

    assert "background:#06070a" in page
    assert "action.onclick = openIncy" in page
    assert "import-clock-v1.webp" in page
    assert "import-clock-still-v1.webp" in page
    assert "prefers-reduced-motion: reduce" in page
    assert "location.hash.slice(1)" in page
    assert "incy://crypt1/${payload}" in page
    assert "setTimeout(openIncy, 40)" in page

    response = api.app.test_client().get("/import/incy")
    assert response.status_code == 200
    assert response.headers["Cache-Control"].startswith("private, no-store")
