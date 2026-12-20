import base64
import json
import urllib.parse
from unittest.mock import patch

import pytest

try:
    import subscription_api as api
except Exception as exc:  # pragma: no cover - local config may be intentionally absent
    api = None
    IMPORT_ERROR = exc
else:
    IMPORT_ERROR = None


pytestmark = pytest.mark.skipif(api is None, reason=f"subscription_api unavailable: {IMPORT_ERROR}")


def test_estonia_profiles_sort_before_germany_and_lte():
    estonia_tcp = api._subscription_inbound_order("🇪🇪 Эстония #1")
    estonia_hy2 = api._subscription_inbound_order("Эстония #2")
    germany = api._subscription_inbound_order("Германия #1")
    lte = api._subscription_inbound_order("Обход глушилок (LTE, трафик ×10) #1")

    assert estonia_tcp < estonia_hy2 < germany < lte
    assert api.NODE_INVENTORY["87.251.19.197"]["provider"] == "1chost"
    assert api.NODE_INVENTORY["87.121.47.203"]["provider"] == "1chost"
    assert api.NODE_INVENTORY["85.198.101.79"]["location"] == "Москва"
    assert "193.233.198.184" not in api.NODE_INVENTORY


def test_germany_reality_fallback_uses_public_domain():
    germany = next(
        node for node in api.REMNAWAVE_PUBLIC_NODES
        if node.get("country") == "DE" and node.get("tcp_port") == 443
    )

    assert germany["host"] == "de.arccnet.space"


def test_customer_catalog_removes_retired_albania_and_netherlands():
    links = [
        "vless://id@host#Обход%20глушилок%20(LTE)",
        "vless://id@host#Германия%20%231",
        "vless://id@host#Нидерланды%20%232",
        "vless://id@host#Нидерланды%20%231",
        "vless://id@host#Албания%20%231",
        "hysteria2://id@host#Албания%20%232",
        "vless://id@host#Эстония%20%232",
        "vless://id@host#Эстония%20%231",
        "vless://id@host#Германия%20%232",
    ]

    names = [urllib.parse.unquote(link.rsplit("#", 1)[-1]) for link in api._apply_subscription_catalog(links)]

    assert names == [
        "Эстония", "Эстония #2",
        "🇪🇺 Обход глушилок #1",
    ]


def test_customer_catalog_removes_all_hysteria_links():
    links = [
        "vless://id@host#Эстония%20%231",
        "hysteria2://id@host#Эстония%20%232",
        "hy2://id@host#Нидерланды%20%232",
    ]

    result = api._apply_subscription_catalog(links)
    assert len(result) == 1
    assert urllib.parse.unquote(result[0].rsplit("#", 1)[-1]) == "Эстония"


def test_country_labels_and_manual_youtube_alias_are_normalized():
    links = [
        "vless://id@ee.arccnet.space:443?security=reality#Эстония",
        "hysteria2://id@ee.arccnet.space:443#Эстония%20%232",
        "vless://id@de.arccnet.space:443?security=reality#Германия",
        "hysteria2://id@de.arccnet.space:443#Германия%20⚡",
    ]
    normalized = [api._normalize_customer_profile_label(link) for link in links]
    result = sorted(api._with_youtube_without_ads_alias(normalized), key=api._subscription_link_order)
    names = [urllib.parse.unquote(link.rsplit("#", 1)[-1]) for link in result]

    assert names == [
        "🇷🇺 Ютуб без рекламы",
        "🇪🇪 Эстония",
        "🇪🇪 Эстония #2",
        "🇩🇪 Германия",
        "🇩🇪 Германия #2",
    ]
    assert result[0].split("#", 1)[0] == result[3].split("#", 1)[0]


def test_catalog_never_publishes_retired_finland(monkeypatch):
    monkeypatch.setattr(api, "_catalog_overrides", lambda: {})
    links = [
        "vless://id@fin.arccnet.space:443#Финляндия%20%231",
        "vless://id@195.226.92.37:443#Legacy",
        "vless://id@cdn-fi.arccnet.space:443#LTE",
        "vless://id@ee.arccnet.space:443#Эстония%20%231",
    ]

    result = api._apply_subscription_catalog(links)

    assert len(result) == 1
    assert "ee.arccnet.space" in result[0]


def test_happ_json_never_keeps_retired_finland_as_hidden_outbound(monkeypatch):
    monkeypatch.setattr(api, "_catalog_overrides", lambda: {})
    links = "\n".join([
        "vless://00000000-0000-4000-8000-000000000001@fin.arccnet.space:443?security=reality#Финляндия%20%231",
        "vless://00000000-0000-4000-8000-000000000002@ee.arccnet.space:443?security=reality#Эстония%20%231",
    ])

    prepared = api._prepare_subscription(_key(), links, "json")

    assert "fin.arccnet.space" not in prepared.body.lower()
    assert "ee.arccnet.space" in prepared.body.lower()


def test_temporary_location_aliases_reuse_physical_endpoints_in_exact_order():
    links = [
        "vless://id@ee.arccnet.space:443?security=reality#%F0%9F%87%AA%F0%9F%87%AA%20%D0%AD%D1%81%D1%82%D0%BE%D0%BD%D0%B8%D1%8F",
        "vless://id@se.arccnet.space:443?security=reality#" + urllib.parse.quote("🇸🇪 Швеция"),
    ]

    result = sorted(api._with_temporary_location_aliases(links), key=api._subscription_link_order)
    names = [urllib.parse.unquote(link.rsplit("#", 1)[-1]) for link in result]
    hosts = [urllib.parse.urlsplit(link).hostname for link in result]

    assert names == [
        "🇸🇪 Швеция", "🇪🇪 Эстония", "🇩🇪 Германия", "🇵🇱 Польша", "🇳🇱 Нидерланды",
    ]
    assert hosts == [
        "se.arccnet.space", "ee.arccnet.space", "se.arccnet.space", "se.arccnet.space", "se.arccnet.space",
    ]


def test_physical_peers_before_production_alias_mapping(monkeypatch):
    # Test the input balancer separately from the published NL alias policy.
    monkeypatch.setattr("monitoring.restored_peers.apply", lambda profiles: profiles)
    monkeypatch.setattr(api, "_catalog_overrides", lambda: {})
    monkeypatch.setattr(api, "FINLAND_BRIDGE_READY", True)
    links = "\n".join([
        f"vless://test@se.arccnet.space:443?security=reality&pbk={api.FINLAND_REALITY_PUBLIC_KEY}#Швеция%20%231",
        "vless://test@ee.arccnet.space:443?security=reality#Эстония%20%231",
        "vless://test@de.arccnet.space:443?security=reality#Германия%20%231",
    ])
    profiles = json.loads(api._build_happ_json_subscription(_key(), links))
    names = [p['remarks'] for p in profiles]
    assert names[2] == '🇸🇪 Швеция'
    auto = profiles[0]
    mains = [o for o in auto['outbounds'] if o['tag'].startswith('proxy-main-')]
    assert {o['settings']['vnext'][0]['address'] for o in mains} == {'se.arccnet.space', 'ee.arccnet.space'}
    assert auto['routing']['balancers'][0]['strategy']['settings']['expected'] == 2


def test_published_aliases_match_actual_royale_endpoint(monkeypatch):
    monkeypatch.setattr(api, "_catalog_overrides", lambda: {})
    monkeypatch.setattr("monitoring.royale_owner.delivery_state", lambda uid: {
        "enabled": True, "global_enabled": True, "public_key":"fixture", "short_id":"fixture"
    })
    links = "\n".join([
        "vless://test@se.arccnet.space:443?security=reality#Швеция%20%231",
        "vless://test@ee.arccnet.space:443?security=reality#Эстония%20%231",
    ])
    profiles = json.loads(api._build_happ_json_subscription(_key(), links))
    for country in ("🇳🇱 Нидерланды", "🇸🇪 Швеция", "🇩🇪 Германия"):
        profile = next(p for p in profiles if p['remarks'] == country)
        assert profile['outbounds'][0]['settings']['vnext'][0]['address'] == "nl.arccnet.space"


def test_weighted_flags_and_last_finland_alias_preserve_physical_peers(monkeypatch):
    from monitoring.subscription_balancers import defaults
    monkeypatch.setattr(api, '_catalog_overrides', lambda: {})
    policy = json.dumps(defaults())
    monkeypatch.setattr(api, 'get_setting', lambda key, default=None: policy if key == 'subscription_balancers_live' else default)
    links = '\n'.join([
        'vless://test@se.arccnet.space:443?security=reality#Швеция%20%231',
        'vless://test@87.251.19.197:443?security=reality#Эстония%20%231',
        'vless://test@cdn-de.arccnet.space:443?security=tls&type=xhttp&path=%2Fapi-test#Лучший%20обход',
    ])
    profiles = json.loads(api._build_happ_json_subscription(_key(), links))
    assert profiles[0]['remarks'] == '🇸🇴 Автовыбор | Самый быстрый'
    assert profiles[1]['remarks'] == '🇷🇺 Ютуб без рекламы'
    names = [profile['remarks'] for profile in profiles]
    assert '🇫🇮 Финляндия' not in names
    assert names[-3:] == ['🇪🇺 Обход глушилок #6', '🇪🇺 Обход глушилок #7', '🇪🇺 Обход глушилок #8']
    assert all(p['remarks'].startswith('🇪🇺') for p in profiles if 'обход' in p['remarks'].lower())
    for profile in profiles:
        if profile['routing'].get('balancers'):
            real = [o for o in profile['outbounds'] if o.get('tag','').startswith(('proxy-main-', 'proxy-youtube-'))]
            assert len(real) == 2


def test_retired_canada_france_and_netherlands_are_not_in_published_catalog():
    links = [
        "vless://id@example.com:443?security=reality#%F0%9F%87%A8%F0%9F%87%A6%20%D0%9A%D0%B0%D0%BD%D0%B0%D0%B4%D0%B0%20%231",
        "vless://id@example.com:443?security=reality#%F0%9F%87%B3%F0%9F%87%B1%20%D0%9D%D0%B8%D0%B4%D0%B5%D1%80%D0%BB%D0%B0%D0%BD%D0%B4%D1%8B%20%231",
    ]
    with patch("subscription_api._catalog_overrides", return_value={}):
        published = api._apply_subscription_catalog(links)
    assert published == []


def test_all_lte_catalog_rows_use_the_eu_flag():
    assert api._profile_country_flag("Обход глушилок (LTE) #1") == "🇪🇺"
    assert api._profile_country_flag("Обход глушилок #4") == "🇪🇺"
    assert api._profile_country_flag("Обход глушилок #5") == "🇪🇺"


def _key():
    return api.ActiveKeyRecord(
        id=1,
        server_id=1,
        panel_email="arc_user",
        expires_at="2099-01-01 00:00:00",
        traffic_limit=0,
        traffic_used=0,
        tariff_name="Test",
        telegram_id=1,
        sub_id="stable-public-id",
        client_uuid="11111111-1111-4111-8111-111111111111",
    )


def test_decode_native_plain_and_base64():
    links = [
        "vless://uuid@example.com:443?security=reality#Germany",
        "hysteria2://uuid@example.com:8443?sni=example.com#Germany-HY2",
    ]
    plain = "\n".join(links)
    encoded = base64.b64encode(plain.encode()).decode()

    assert api._decode_native_subscription_links(plain) == links
    assert api._decode_native_subscription_links(encoded) == links


def test_native_credentials_must_match_active_user():
    expected = "11111111-1111-4111-8111-111111111111"
    matching = [
        f"vless://{expected}@example.com:443#DE",
        f"hysteria2://{expected}@example.com:8443#HY2",
    ]
    foreign = ["vless://22222222-2222-4222-8222-222222222222@example.com:443#DE"]
    notice = [f"vless://{expected}@0.0.0.0:1#No-hosts-found"]

    assert api._native_links_match_key(matching, expected)
    assert not api._native_links_match_key(foreign, expected)
    assert not api._native_links_match_key(["hysteria2://password@example.com:443#HY2"], expected)
    assert not api._native_links_match_key(notice, expected)


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://sub.example.com/opaque", True),
        ("http://sub.example.com/opaque", False),
        ("https://127.0.0.1/opaque", False),
        ("https://localhost/opaque", False),
        ("https://user:pass@sub.example.com/opaque", False),
    ],
)
def test_native_subscription_url_validation(url, expected):
    assert api._public_https_subscription_url(url) is expected


def test_native_failure_keeps_legacy_fallback_available(monkeypatch):
    def fake_run(coroutine, timeout=None):
        coroutine.close()
        return []

    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", fake_run)
    assert api._prepare_native_remnawave_subscription(_key(), "plain") is None


def test_source_resolver_does_not_call_legacy_when_native_succeeds(monkeypatch):
    prepared = api.PreparedSubscription("native", "text/plain", "upload=0; download=0")
    metrics = api.SubscriptionSourceMetrics()
    monkeypatch.setattr(api, "SUBSCRIPTION_SOURCE_METRICS", metrics)
    monkeypatch.setattr(api, "_prepare_native_remnawave_subscription", lambda *_args: prepared)
    monkeypatch.setattr(
        api,
        "_prepare_legacy_subscription_fallback",
        lambda *_args: pytest.fail("legacy generator must not run after native success"),
    )

    resolution = api._resolve_subscription_source(_key(), "plain")

    assert resolution is not None
    assert resolution.prepared is prepared
    assert resolution.source == "remnawave"
    assert resolution.fallback_reason is None
    assert metrics.snapshot()["native_success"] == 1
    assert metrics.snapshot()["legacy_fallback"] == 0


def test_source_resolver_isolates_and_counts_legacy_fallback(monkeypatch):
    prepared = api.PreparedSubscription("legacy", "text/plain", "upload=0; download=0")
    metrics = api.SubscriptionSourceMetrics()
    monkeypatch.setattr(api, "SUBSCRIPTION_SOURCE_METRICS", metrics)
    monkeypatch.setattr(api, "_native_subscription_enabled", lambda: True)
    monkeypatch.setattr(api, "_prepare_native_remnawave_subscription", lambda *_args: None)
    monkeypatch.setattr(api, "_prepare_legacy_subscription_fallback", lambda *_args: prepared)

    resolution = api._resolve_subscription_source(_key(), "plain")

    assert resolution is not None
    assert resolution.prepared is prepared
    assert resolution.source == "legacy"
    assert resolution.fallback_reason == "native_unavailable"
    assert metrics.snapshot()["fallback_reasons"] == {"native_unavailable": 1}


@pytest.mark.parametrize("body", ["[]", "not-json", "[{}]", '[{"meta":{"arcvpnAccessState":"lte_exhausted"}}]'])
def test_empty_json_never_overwrites_a_working_profile(monkeypatch, body):
    bad = api.PreparedSubscription(body, "application/json", "")
    good = api.PreparedSubscription(
        '[{"outbounds":[{"protocol":"hysteria","settings":{"address":"node.example"}}]}]',
        "application/json", "",
    )
    monkeypatch.setattr(api, "_prepare_native_remnawave_subscription", lambda *_: bad)
    monkeypatch.setattr(api, "_prepare_legacy_subscription_fallback", lambda *_: good)
    result = api._resolve_subscription_source(_key(), "json")
    assert result.prepared is good and result.fallback_reason == "native_no_profiles"
    monkeypatch.setattr(api, "_prepare_legacy_subscription_fallback", lambda *_: bad)
    assert api._resolve_subscription_source(_key(), "json") is None


def test_sources_share_one_wait_budget(monkeypatch):
    clock = iter([100.0, 108.0])
    monkeypatch.setattr(api.time, 'monotonic', lambda: next(clock))
    with patch.object(api, '_prepare_native_remnawave_subscription', return_value=None) as native, \
            patch.object(api, '_prepare_legacy_subscription_fallback', return_value=None) as legacy:
        assert api._resolve_subscription_source(_key(), 'json') is None
    assert native.call_args.args[-1] == 8
    assert legacy.call_args.args[-1] == 4


def test_subscription_source_health_contains_only_aggregate_state(monkeypatch):
    metrics = api.SubscriptionSourceMetrics()
    metrics.record("remnawave")
    metrics.record("legacy", "native_unavailable")
    monkeypatch.setattr(api, "SUBSCRIPTION_SOURCE_METRICS", metrics)
    monkeypatch.setattr(api, "_native_subscription_enabled", lambda: True)
    monkeypatch.setattr(api, "_admin_authorized", lambda _permission: True)

    response = api.app.test_client().get("/api/admin/subscription-sources")
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["authority"] == "remnawave"
    assert payload["gateway"] == "arcvpn"
    assert payload["native_success"] == 1
    assert payload["legacy_fallback"] == 1
    assert "url" not in response.get_data(as_text=True).lower()
    assert "uuid" not in response.get_data(as_text=True).lower()


def test_native_links_keep_arcvpn_happ_wrapper(monkeypatch):
    native_link = "vless://11111111-1111-4111-8111-111111111111@example.com:443?security=reality#DE"
    def fake_run(coroutine, timeout=None):
        coroutine.close()
        return [native_link]

    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", fake_run)

    prepared = api._prepare_native_remnawave_subscription(_key(), "json")

    assert prepared is not None
    assert prepared.content_type.startswith("application/json")
    assert "burstObservatory" in prepared.body
    assert "example.com" in prepared.body


def test_native_dhost_lte_link_gets_happ_fingerprint_and_padding():
    link = (
        "vless://11111111-1111-4111-8111-111111111111@cdn-de.arccnet.space:443"
        "?encryption=none&type=xhttp&path=%2Fapi-test&host=cdn-de.arccnet.space"
        "&mode=packet-up&security=tls&sni=cdn-de.arccnet.space&fp=chrome#LTE"
    )

    normalized = api._normalize_native_share_link(link)
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(normalized).query)
    extra = json.loads(params["extra"][0])

    assert params["fp"] == ["firefox"]
    assert params["alpn"] == ["h2,http/1.1"]
    assert params["x_padding_bytes"] == ["100-1000"]
    assert extra["uplinkHTTPMethod"] == "GET"
    assert extra["xPaddingObfsMode"] is True


def test_single_dhost_lte_link_uses_get_header_transport():
    host = "cdn-de.arccnet.space"
    link = (
        f"vless://11111111-1111-4111-8111-111111111111@{host}:443"
        f"?encryption=none&type=xhttp&path=%2Fapi-test&host={host}"
        f"&mode=packet-up&security=tls&sni={host}&fp=chrome#LTE"
    )

    normalized = api._normalize_native_share_link(link)
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(normalized).query)
    extra = json.loads(params["extra"][0])

    assert params["fp"] == ["firefox"]
    assert params["mode"] == ["packet-up"]
    assert params["path"] == ["/api-test"]
    assert extra["uplinkHTTPMethod"] == "GET"
    assert extra["xPaddingKey"] == "dc"
    assert extra["uplinkDataPlacement"] == "header"
    assert extra["uplinkDataKey"] == "X-Session-Token"
    assert extra["scMaxEachPostBytes"] == 2048
    assert extra["scMaxBufferedPosts"] == 30
    assert urllib.parse.urlsplit(normalized).username == urllib.parse.urlsplit(link).username


@pytest.mark.parametrize("path", ["/api-test", "/api-fin"])
def test_cdn_normalization_preserves_country_path(path):
    link = ("vless://11111111-1111-4111-8111-111111111111@cdn-de.arccnet.space:443"
            "?type=xhttp&security=tls&path=" + urllib.parse.quote(path, safe=""))
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(api._normalize_native_share_link(link)).query)
    assert params["path"] == [path]
    extra = json.loads(params["extra"][0])
    assert extra["uplinkHTTPMethod"] == "GET"
    assert extra["uplinkDataKey"] == "X-Session-Token"


def test_native_reality_link_replaces_chrome_fingerprint():
    link = (
        "vless://11111111-1111-4111-8111-111111111111@node.example.com:443"
        "?type=tcp&security=reality&fp=chrome&pbk=public&sid=0123456789abcdef#DE"
    )

    normalized = api._normalize_native_share_link(link)
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(normalized).query)

    assert params["fp"] == ["firefox"]


def test_exhausted_bypass_keeps_two_visible_placeholders(monkeypatch):
    links = "vless://00000000-0000-4000-8000-000000000002@example.com:443?security=reality#Estonia"
    monkeypatch.setattr(api, "get_user_entitlements", lambda _telegram_id: {
        "lte_base_quota_gb": 45, "lte_quota_gb": 45, "lte_remaining_bytes": 0,
    })
    prepared = api._prepare_subscription(_key(), links, "json")
    profiles = json.loads(prepared.body)
    notices = [profile["remarks"] for profile in profiles if (profile.get("meta") or {}).get("arcvpnAccessState") == "lte_exhausted"]
    assert notices == [
        "у вас закончился трафик на обход глушилок",
        "докупите трафик в боте или на сайте",
    ]
