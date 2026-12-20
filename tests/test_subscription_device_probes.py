from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Response

import subscription_api as api


@pytest.mark.parametrize("agent", ["", "Mozilla/5.0", "curl/8.0", "TelegramBot (like TwitterBot)"])
@pytest.mark.parametrize("state", [None, "revoked", "allowed"])
def test_unbound_probe_never_creates_or_restores_slot(agent, state):
    with route_mocks(state=state) as mocks:
        response = api.app.test_client().get(
            "/sub/probe_subscription_123", headers={"User-Agent": agent}
        )
        assert response.status_code == 200
        assert response.data == b"legacy"
        mocks["register_import_device"].assert_not_called()
        mocks["get_import_device_access_state"].assert_not_called()


@pytest.mark.parametrize("agent", ["Happ/2.9", "INCY/1.0", "Hiddify/2.0"])
def test_recognized_client_still_registers_recovery_slot(agent):
    with route_mocks() as mocks:
        mocks["get_import_device_access_state"].side_effect = [None, "allowed"]
        response = api.app.test_client().get(
            "/sub/probe_subscription_123", headers={"User-Agent": agent}
        )
        assert response.data == b"live"
        mocks["register_import_device"].assert_called_once()


def test_generic_bound_alias_preserves_access():
    with route_mocks() as mocks:
        mocks["resolve_device_subscription"].return_value = {
            "sub_id": "probe_subscription_123", "state": "allowed",
            "platform": "ios", "display_name": "iPhone",
        }
        response = api.app.test_client().get("/sub/bound_subscription_123")
        assert response.data == b"live"
        mocks["register_import_device"].assert_not_called()


def test_generic_head_is_read_only():
    with route_mocks() as mocks:
        response = api.app.test_client().head("/sub/probe_subscription_123")
        assert response.status_code == 200
        mocks["_prepare_headers_only_subscription"].assert_called_once()
        mocks["register_import_device"].assert_not_called()


def test_generic_with_stable_hwid_preserves_client_recovery():
    with route_mocks() as mocks:
        mocks["get_import_device_access_state"].side_effect = [None, "allowed"]
        response = api.app.test_client().get(
            "/sub/probe_subscription_123", headers={"X-Hwid": "stable-client-123"}
        )
        assert response.data == b"live"
        mocks["register_import_device"].assert_called_once()


@pytest.mark.parametrize("agent", ["Happ/2.9", "INCY/1.0"])
@pytest.mark.parametrize("state", ["revoked", "limit", "allowed"])
def test_background_refresh_never_re_registers(agent, state):
    with route_mocks(state=state) as mocks:
        response = api.app.test_client().get(
            "/sub/probe_subscription_123", headers={"User-Agent":agent, "X-Hwid":"same-device"}
        )
        mocks["register_import_device"].assert_not_called()
        if state == "allowed":
            assert response.data == b"live"
        else:
            assert mocks["_prepare_device_limit_subscription"].call_args.args[-1] == state
            mocks["_resolve_subscription_source"].assert_not_called()


def test_no_free_slots_returns_notice_not_internal_error():
    with route_mocks() as mocks:
        mocks["register_import_device"].side_effect = api.DeviceLimitReached
        response = api.app.test_client().get(
            "/sub/probe_subscription_123", headers={"User-Agent":"INCY"}
        )
        assert response.status_code == 200
        assert mocks["register_import_device"].call_args.kwargs["explicit_import"] is False
        assert mocks["_prepare_device_limit_subscription"].call_args.args[-1] == "limit"


@pytest.mark.parametrize("encoding,compressed", [("", False), ("gzip", True),
                                               ("br, gzip;q=0", False), ("identity", False)])
def test_gzip_only_on_negotiated_complete_profile(encoding, compressed):
    import gzip
    content = b'["' + b'x' * 32768 + b'"]'
    with route_mocks(state="allowed") as mocks:
        mocks["_response_from_prepared"].side_effect = lambda *_: Response(content, mimetype="application/json")
        res = api.app.test_client().get("/sub/probe_subscription_123", headers={
            "User-Agent": "INCY", "Accept-Encoding": encoding,
        })
        assert ("gzip" == res.headers.get("Content-Encoding")) is compressed
        assert "Accept-Encoding" in res.vary
        assert res.content_length == len(res.data)
        assert (gzip.decompress(res.data) if compressed else res.data) == content


def test_bound_slots_have_separate_refresh_limits_but_share_ip_limit():
    with route_mocks() as mocks, \
            patch.object(api, "TOKEN_RATE_LIMITER", api.SlidingWindowRateLimiter(2, 60)), \
            patch.object(api, "IP_RATE_LIMITER", api.SlidingWindowRateLimiter(3, 60)):
        mocks["resolve_device_subscription"].return_value = {
            "sub_id": "same-master", "state": "allowed", "platform": "ios",
        }
        client = api.app.test_client()
        first = "/sub/" + "a" * 32
        second = "/sub/" + "b" * 32
        assert client.get(first).status_code == 200
        assert client.get(first + "?format=json").status_code == 200
        blocked = client.get(first, headers={"X-Hwid":"another-device"})
        assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
        assert client.get(second).status_code == 200
        assert client.get(second).status_code == 429


@pytest.mark.parametrize("agent", ["INCY/1", "Happ/2.9"])
def test_shared_hwid_enforced_even_for_old_accounts(agent):
    with route_mocks() as mocks:
        mocks["subscription_requires_device_token"].return_value = False
        client = api.app.test_client()
        path = "/sub/probe_subscription_123"
        headers = {"User-Agent":agent}
        assert client.get(path, headers=headers).data == b"live"
        assert client.head(path + "?hwid=1", headers=headers).status_code == 200
        for invalid in ("", "a", "1234 !invalid", "x"*129):
            client.get(path + "?hwid=1", headers={**headers, "X-Hwid":invalid})
            assert mocks["_prepare_device_limit_subscription"].call_args.args[-1] == "hwid"
        mocks["register_import_device"].assert_not_called()
        mocks["get_import_device_access_state"].side_effect = [None, "allowed"]
        response = client.get(path + "?hwid=1", headers={**headers, "X-Hwid":"client-123=="})
        assert response.data == b"live"
        assert mocks["register_import_device"].call_args.args[1] == "happ-hwid-v1:client-123=="


@pytest.mark.parametrize("state", ["allowed", "revoked"])
def test_previously_unparsed_hwid_keeps_old_anonymous_slot(state):
    with route_mocks() as mocks:
        mocks["get_import_device_access_state"].side_effect = [None, state]
        result = api.app.test_client().get("/sub/probe_subscription_123",
                                          headers={"User-Agent":"Happ", "X-Hwid":"client-123=="})
        assert (result.data == b"live") == (state == "allowed")
        mocks["register_import_device"].assert_not_called()


@pytest.mark.parametrize("suffix", ["/device_token_12345678", "?device=device_token_12345678"])
@pytest.mark.parametrize("state", ["allowed", "revoked", "limit", None])
def test_explicit_legacy_tokens_win_over_hwid(suffix, state):
    with route_mocks(state) as mocks:
        res = api.app.test_client().get("/sub/probe_subscription_123" + suffix,
                                       headers={"User-Agent":"INCY", "X-Hwid":"different-device"})
        assert (res.data == b"live") == (state == "allowed")
        mocks["register_import_device"].assert_not_called()
        assert mocks["get_import_device_access_state"].call_args.args[1] == "device_token_12345678"


def test_refresh_rate_only_separates_authorized_hwids():
    with route_mocks() as mocks, patch.object(api, "TOKEN_RATE_LIMITER", api.SlidingWindowRateLimiter(1, 60)):
        mocks["get_import_device_access_state"].side_effect = ["allowed","allowed","allowed","revoked",None]
        client = api.app.test_client()
        def get(name):
            return client.get("/sub/probe_subscription_123?hwid=1", headers={"X-Hwid": name}).status_code
        assert [get(name) for name in ("phone-one", "phone-two", "phone-one", "unknown1", "unknown2")] == [
            200, 200, 429, 200, 429
        ]


@contextmanager
def route_mocks(state=None):
    stack = ExitStack()
    values = {
        "resolve_device_subscription": None,
        "get_active_key_by_subscription_id": SimpleNamespace(has_available_traffic=True),
        "subscription_requires_device_token": True,
        "get_subscription_device_limit": 3,
        "get_import_device_access_state": state,
        "register_import_device": "test-device-alias",
        "_prepare_device_limit_subscription": "legacy",
        "_prepare_headers_only_subscription": "headers",
        "_resolve_subscription_source": SimpleNamespace(
            prepared="live", source="remnawave", fallback_reason=None
        ),
    }
    mocks = {name: stack.enter_context(patch.object(api, name, return_value=value))
             for name, value in values.items()}
    stack.enter_context(patch.object(api.TOKEN_RATE_LIMITER, "allow", return_value=(True, 0)))
    stack.enter_context(patch.object(api.IP_RATE_LIMITER, "allow", return_value=(True, 0)))
    mocks["_response_from_prepared"] = stack.enter_context(patch.object(
        api, "_response_from_prepared", side_effect=lambda prepared, *args: Response(prepared)
    ))
    stack.enter_context(patch("bot.services.friend_subscriptions.guest_access_allowed", return_value=True))
    with stack:
        yield mocks
