"""Contract checks for the cabinet. No broker, provider or real user data."""

import asyncio
import sqlite3
from contextlib import closing, nullcontext
from unittest.mock import AsyncMock, Mock

import pytest

import subscription_api as api
from database import db_first_purchase_discount as discounts
from database import db_settings, db_trial_pre_expiry, db_webapp


CATALOG = [
    dict(id=4 * i + j + 1, product_code=code, period_months=months,
         duration_days=months * 30, price_rub=prices[j], device_limit=3, lte_quota_gb=45)
    for i, (code, prices) in enumerate((
        ("economy", (93, 259, 499, 931)),
        ("standard", (145, 399, 759, 1469)),
        ("family", (345, 939, 1789, 3389)),
    ))
    for j, months in enumerate((1, 3, 6, 12))
]
OFFER = dict(early_schedule=True, active=True, has_discount=True, discount_percent=15)
PRIVATE_QUOTE = "/api/tariffs/custom-quote"
PUBLIC_QUOTE = "/api/public/custom-tariff-quote"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: 101)
    monkeypatch.setattr(api, "get_user_internal_id", lambda _: 11)
    monkeypatch.setattr(api, "get_setting", lambda key, default="": default)
    monkeypatch.setattr(api, "get_all_tariffs", lambda: CATALOG)
    monkeypatch.setattr(api, "get_tariff_by_id", lambda i: CATALOG[i - 1])
    monkeypatch.setattr(api, "get_user_keys_for_display", lambda _: [{"id": 9, "is_active": True}])
    monkeypatch.setattr(api, "get_user_entitlements", lambda _: {"device_limit": 3})
    monkeypatch.setattr(discounts, "get_first_purchase_discount_offer", lambda *a, **k: None)
    monkeypatch.setattr(api, "prepare_payment_order", Mock(side_effect=AssertionError("unexpected order")))
    return api.app.test_client()


def test_catalog_display_rate_is_optional_and_fresh(client, monkeypatch):
    with closing(sqlite3.connect(":memory:")) as conn:
        monkeypatch.setattr(api, "get_db", lambda: nullcontext(conn))
        monkeypatch.setattr(db_settings, "get_yookassa_credentials", lambda: ("", ""))
        monkeypatch.setattr(db_settings, "is_heleket_configured", lambda: False)
        monkeypatch.setattr(db_settings, "is_cryptobot_configured", lambda: False)

        def hint():
            return client.get("/api/tariffs").get_json()["usd_rub_kopecks"]

        assert hint() is None
        conn.execute("CREATE TABLE exchange_rates(currency_pair TEXT, rate INTEGER, updated_at TEXT)")
        conn.execute("INSERT INTO exchange_rates VALUES('USD_RUB', 8400, datetime('now', '-49 hours'))")
        assert hint() is None
        conn.execute("UPDATE exchange_rates SET updated_at = datetime('now')")
        assert hint() == 8400
        conn.execute("UPDATE exchange_rates SET rate = 0")
        assert hint() is None


def test_personal_quote_requires_auth_and_public_quote_stays_cacheable(client, monkeypatch):
    monkeypatch.setattr(api, "_webapp_telegram_id", lambda: None)
    lookup = Mock(return_value=OFFER)
    monkeypatch.setattr(discounts, "get_first_purchase_discount_offer", lookup)
    assert client.get(PRIVATE_QUOTE).status_code == 401
    result = client.get(PUBLIC_QUOTE)
    assert result.status_code == 200 and result.json["price_rub"] == 399
    assert "discount_amount_cents" not in result.json
    assert "max-age=30" in result.headers["Cache-Control"]
    lookup.assert_not_called()


def test_personal_quote_is_authoritative_and_never_cached(client, monkeypatch):
    lookup = Mock(return_value=OFFER)
    monkeypatch.setattr(discounts, "get_first_purchase_discount_offer", lookup)
    result = client.get(PRIVATE_QUOTE)
    assert result.status_code == 200
    assert "no-store" in result.headers["Cache-Control"]
    assert result.json["discount_percent"] == 15
    assert result.json["discount_amount_cents"] == 33915
    lookup.assert_called_once_with(11, allow_assign=False, surface="webapp")


def test_locked_quote_is_only_valid_for_the_original_entitlements(client, monkeypatch):
    locked = dict(OFFER, claim_pending=True, claimed_tariff_id=6, claimed_is_custom=True,
                  claimed_devices=3, claimed_lte_gb=45, final_amount_cents=33800)
    monkeypatch.setattr(discounts, "get_first_purchase_discount_offer", Mock(return_value=locked))
    assert client.get(PRIVATE_QUOTE).json["discount_amount_cents"] == 33800
    for change in ("device_limit=4", "lte_quota_gb=30", "period_months=12"):
        result = client.get(f"{PRIVATE_QUOTE}?{change}")
        assert result.json["discount_amount_cents"] is None
        assert result.json["discount_percent"] == 0
    assert api._cabinet_discount_price(locked, CATALOG[5]) is None


def test_standard_only_discount_does_not_apply_to_a_custom_plan(client, monkeypatch):
    offer = dict(OFFER, early_schedule=False, tariff_id=5, final_amount_cents=12325)
    monkeypatch.setattr(discounts, "get_first_purchase_discount_offer", Mock(return_value=offer))
    assert api._cabinet_discount_price(offer, CATALOG[4]) == 12325
    assert api._cabinet_discount_price(offer, CATALOG[5]) is None
    assert client.get(PRIVATE_QUOTE + "?period_months=1").json["discount_amount_cents"] is None


@pytest.mark.parametrize("configured", [True, False])
def test_methods_and_addon_prices_come_from_backend(client, monkeypatch, configured):
    monkeypatch.setattr(api, "_display_usd_rub_kopecks", lambda: None)
    monkeypatch.setattr(db_settings, "get_yookassa_credentials", lambda: ("fixture", "configured" if configured else " "))
    monkeypatch.setattr(db_settings, "is_heleket_configured", lambda: False)
    monkeypatch.setattr(db_settings, "is_cryptobot_configured", lambda: False)
    result = client.get("/api/tariffs")
    assert result.status_code == 200
    assert "no-store" in result.headers["Cache-Control"]
    assert result.json["payment_methods"] == {
        "sbp": configured,
        "card": configured,
        "crypto": False,
        "cryptobot": False,
    }
    assert "fixture" not in result.get_data(as_text=True)
    data = result.json["addons"]
    assert data["device_price_rub"] == api.DEVICE_ADDON_PRICE_RUB
    assert data["max_devices"] == max(api.CUSTOM_DEVICE_CHOICES)
    assert data["lte_prices_rub"] == {str(k): v for k, v in api.BYPASS_ADDON_PRICES_RUB.items()}


@pytest.mark.parametrize("method", ["sbp", "card", "crypto", "cryptobot"])
@pytest.mark.parametrize("order", [
    {"tariff_id": 6},
    {"tariff_id": 6, "custom": True, "devices": 3, "lte_gb": 45},
    {"addon": {"devices": 1, "lte_gb": 15}},
])
def test_stale_price_is_rejected_before_order_creation(client, method, order):
    result = client.post(f"/api/payments/{method}", json={**order, "expected_amount_cents": 1})
    assert result.status_code == 409
    assert result.json["error"] == "price_changed"
    api.prepare_payment_order.assert_not_called()


@pytest.mark.parametrize("invalid", [False, 0, -1, 1.5, "invalid", pytest.param("9" * 5000, id="oversized")])
def test_invalid_amount_cannot_start_checkout(client, invalid):
    result = client.post("/api/payments/sbp", json={"tariff_id": 6, "expected_amount_cents": invalid})
    assert result.status_code == 400
    api.prepare_payment_order.assert_not_called()


def test_account_contains_profile_name_and_server_computed_discounts(client, monkeypatch):
    monkeypatch.setattr(api, "get_webapp_account", lambda _: dict(id=11, first_name="Алексей", registered_on="2025-11-08"))
    monkeypatch.setattr(db_trial_pre_expiry, "get_trial_pre_expiry_offer", Mock(return_value=None))
    monkeypatch.setattr(discounts, "get_first_purchase_discount_offer", Mock(return_value=OFFER))
    result = client.get("/api/account")
    assert result.status_code == 200
    assert result.json["first_name"] == "Алексей"
    assert result.json["registered_on"] == "2025-11-08"
    prices = result.json["first_purchase_discount_offer"]["prices_cents"]
    assert prices["6"] == 33915 and len(prices) == len(CATALOG)


def test_registration_date_uses_original_account_instead_of_linked_email(monkeypatch):
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE users (
            id, telegram_id, username, first_name, email, email_verified_at,
            identity_source, email_registered_at, created_at, used_trial,
            notify_expiry, notify_traffic, notify_connection)""")
        conn.execute("""INSERT INTO users (id,telegram_id,first_name,created_at,email_registered_at)
            VALUES (1,101,'Мария','2025-01-30 23:59:58','2026-03-01 01:00:00')""")
        monkeypatch.setattr(db_webapp, "get_db", lambda: nullcontext(conn))
        account = db_webapp.get_webapp_account(101)
        assert account["registered_on"] == "2025-01-30"
        assert account["first_name"] == "Мария"
        conn.execute("UPDATE users SET created_at = NULL")
        assert db_webapp.get_webapp_account(101)["registered_on"] is None


def test_resume_link_requires_order_ownership_and_pending_status(client, monkeypatch):
    order = {"user_id": 12, "status": "pending", "yookassa_payment_id": "test"}
    details = {"status": "pending", "confirmation": {"confirmation_url": "https://example.test/verified"}}
    provider = AsyncMock(return_value=details)
    monkeypatch.setattr(api, "find_order_by_order_id", lambda _: order)
    monkeypatch.setattr(api, "get_yookassa_payment_details", provider)
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", lambda coro, timeout: asyncio.run(coro))
    path = "/api/payments/sbp/sample"
    assert client.get(path).status_code == 404
    provider.assert_not_awaited()
    order["user_id"] = 11
    assert client.get(path).json["confirmation_url"] == "https://example.test/verified"
    details["status"] = "canceled"
    assert client.get(path).json["confirmation_url"] is None
