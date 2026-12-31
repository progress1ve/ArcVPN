"""Contract and security checks for Heleket and CryptoBot payments.

All provider HTTP calls are mocked; no live credentials or user data are used.
"""

import asyncio
import hashlib
import hmac
import json
import sqlite3
from contextlib import closing, nullcontext
from unittest.mock import AsyncMock, Mock

import pytest

import subscription_api as api
from bot.services import billing, crypto_payments
from database import db_first_purchase_discount as discounts
from database import db_payments, db_settings, migrations


CATALOG = [
    dict(
        id=4 * i + j + 1,
        product_code=code,
        period_months=months,
        duration_days=months * 30,
        price_rub=prices[j],
        device_limit=limit,
        lte_quota_gb=lte,
    )
    for i, (code, limit, lte, prices) in enumerate((
        ("economy", 2, 0, (93, 259, 499, 931)),
        ("standard", 3, 45, (145, 399, 759, 1469)),
        ("family", 8, 115, (345, 939, 1789, 3389)),
    ))
    for j, months in enumerate((1, 3, 6, 12))
]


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
    monkeypatch.setattr(api.ASYNC_EXECUTOR, "run", lambda coro, timeout=45: asyncio.run(coro))
    return api.app.test_client()


def test_heleket_signature_accepts_php_escaped_and_compact_json():
    secret = "test-heleket-key"
    body = {
        "uuid": "inv-1",
        "order_id": "001A",
        "status": "paid",
        "amount": "399.00",
        "currency": "RUB",
        "url": "https://pay.heleket.com/pay/inv-1",
    }
    compact = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    escaped = compact.replace("/", "\\/")
    sig_escaped = crypto_payments.heleket_signature(escaped, secret)
    sig_compact = crypto_payments.heleket_signature(compact, secret)

    assert crypto_payments.verify_heleket_webhook_signature({**body, "sign": sig_escaped}, secret)
    assert crypto_payments.verify_heleket_webhook_signature({**body, "sign": sig_compact}, secret)
    assert not crypto_payments.verify_heleket_webhook_signature({**body, "sign": "0" * 32}, secret)
    assert not crypto_payments.verify_heleket_webhook_signature({**body, "amount": "1.00", "sign": sig_escaped}, secret)
    assert not crypto_payments.verify_heleket_webhook_signature(body, secret)


def test_cryptobot_webhook_signature_validation():
    token = "12345:TEST_CRYPTOBOT_TOKEN"
    raw = json.dumps({"update_type": "invoice_paid", "payload": {"invoice_id": 42}}).encode("utf-8")
    secret = hashlib.sha256(token.encode("utf-8")).digest()
    valid_sig = hmac.new(secret, raw, hashlib.sha256).hexdigest()

    assert crypto_payments.verify_cryptobot_webhook_signature(raw, valid_sig, token)
    assert not crypto_payments.verify_cryptobot_webhook_signature(raw, "deadbeef", token)
    assert not crypto_payments.verify_cryptobot_webhook_signature(raw + b" ", valid_sig, token)
    assert not crypto_payments.verify_cryptobot_webhook_signature(raw, valid_sig, "")


def test_status_normalizers():
    assert crypto_payments.normalize_heleket_status("paid") == "succeeded"
    assert crypto_payments.normalize_heleket_status("paid_over") == "succeeded"
    assert crypto_payments.normalize_heleket_status("confirm_check") == "waiting_for_capture"
    assert crypto_payments.normalize_heleket_status("process") == "waiting_for_capture"
    assert crypto_payments.normalize_heleket_status("check") == "pending"
    assert crypto_payments.normalize_heleket_status("cancel") == "canceled"
    assert crypto_payments.normalize_heleket_status("fail") == "canceled"
    assert crypto_payments.normalize_heleket_status("expired") == "expired"

    assert crypto_payments.normalize_cryptobot_status("paid") == "succeeded"
    assert crypto_payments.normalize_cryptobot_status("active") == "pending"
    assert crypto_payments.normalize_cryptobot_status("expired") == "expired"


def test_tariffs_exposes_crypto_and_cryptobot_flags_without_leaking_secrets(client, monkeypatch):
    monkeypatch.setattr(db_settings, "get_yookassa_credentials", lambda: ("", ""))
    monkeypatch.setattr(db_settings, "is_heleket_configured", lambda: True)
    monkeypatch.setattr(db_settings, "is_cryptobot_configured", lambda: True)
    res = client.get("/api/tariffs")
    assert res.status_code == 200
    assert res.json["payment_methods"] == {
        "sbp": False,
        "card": False,
        "crypto": True,
        "cryptobot": True,
    }


@pytest.mark.parametrize("endpoint", ["/api/payments/crypto", "/api/payments/cryptobot"])
def test_crypto_checkout_rejects_auto_renew(client, endpoint):
    res = client.post(endpoint, json={"tariff_id": 6, "auto_renew": True, "expected_amount_cents": 39900})
    assert res.status_code == 409
    assert res.json["error"] == "recurring_method_not_enabled"


@pytest.mark.parametrize(
    ("endpoint", "payment_type", "creator_attr", "provider_url"),
    [
        ("/api/payments/crypto", "heleket", "create_heleket_payment", "https://pay.heleket.com/pay/inv-1"),
        ("/api/payments/cryptobot", "cryptobot", "create_cryptobot_invoice", "https://app.send.tg/invoices/iv-1"),
    ],
)
def test_crypto_checkout_creates_order_and_persists_provider_id(
    client, monkeypatch, endpoint, payment_type, creator_attr, provider_url
):
    captured = {}

    def fake_prepare(**kwargs):
        captured["prepare"] = kwargs
        return {"order_id": "00TEST1", "payment_type": kwargs["payment_type"]}

    def fake_save_provider(order_id, provider_id, url=None):
        captured["saved"] = (order_id, provider_id, url)
        return True

    creator = AsyncMock(return_value={
        "provider_payment_id": "prov-123",
        "confirmation_url": provider_url,
        "status": "pending",
    })
    monkeypatch.setattr(api, "prepare_payment_order", fake_prepare)
    monkeypatch.setattr(api, "set_payment_requested_entitlements", lambda *a, **k: True)
    monkeypatch.setattr(api, creator_attr, creator)
    monkeypatch.setattr(api, "save_provider_payment_id", fake_save_provider)

    res = client.post(endpoint, json={"tariff_id": 6, "expected_amount_cents": 39900})
    assert res.status_code == 200
    assert res.json["order_id"] == "00TEST1"
    assert res.json["confirmation_url"] == provider_url
    assert res.json["status"] == "pending"
    assert res.json["amount_rub"] == 399
    assert captured["prepare"]["payment_type"] == payment_type
    assert captured["prepare"]["amount_cents"] == 39900
    assert captured["saved"] == ("00TEST1", "prov-123", provider_url)
    creator.assert_awaited_once()


def test_crypto_addon_checkout_creates_addon_order(client, monkeypatch):
    captured = {}
    monkeypatch.setattr(
        api,
        "prepare_payment_order",
        lambda **kwargs: (captured.setdefault("prepare", kwargs), {"order_id": "00ADD1"})[1],
    )
    monkeypatch.setattr(api, "set_payment_addon", lambda oid, lte, dev: True)
    monkeypatch.setattr(
        api,
        "create_cryptobot_invoice",
        AsyncMock(return_value={
            "provider_payment_id": "cb-77",
            "confirmation_url": "https://t.me/CryptoBot/app?startapp=iv77",
            "status": "pending",
        }),
    )
    monkeypatch.setattr(
        api,
        "save_provider_payment_id",
        lambda oid, pid, url=None: (captured.setdefault("saved", (oid, pid, url)), True)[1],
    )

    res = client.post(
        "/api/payments/cryptobot",
        json={"addon": {"lte_gb": 15, "devices": 1}, "expected_amount_cents": 6000},
        headers={"X-Telegram-Init-Data": "mock-init"},
    )
    assert res.status_code == 200
    assert res.json["order_id"] == "00ADD1"
    assert res.json["payment_method"] == "cryptobot"
    assert captured["prepare"]["payment_type"] == "cryptobot"
    assert captured["saved"] == ("00ADD1", "cb-77", "https://t.me/CryptoBot/app?startapp=iv77")


@pytest.mark.parametrize("status_path", [
    "/api/payments/00CRY1",
    "/api/payments/crypto/00CRY1",
    "/api/payments/cryptobot/00CRY1",
])
def test_crypto_status_verifies_ownership_amount_and_applies_order(client, monkeypatch, status_path):
    order = {
        "order_id": "00CRY1",
        "user_id": 11,
        "payment_type": "heleket",
        "provider_payment_id": "hlk-99",
        "provider_payment_url": "https://pay.heleket.com/pay/hlk-99",
        "status": "pending",
        "fulfillment_status": "pending",
        "amount_cents": 39900,
        "offer_code": None,
    }
    monkeypatch.setattr(api, "find_order_by_order_id", lambda _: order)
    monkeypatch.setattr(api, "record_provider_rub_amount", Mock(return_value=True))
    monkeypatch.setattr(
        api,
        "get_crypto_payment_details",
        AsyncMock(return_value={
            "provider_payment_id": "hlk-99",
            "order_id": "00CRY1",
            "status": "succeeded",
            "amount_cents": 39900,
            "currency": "RUB",
            "confirmation_url": None,
        }),
    )
    monkeypatch.setattr(
        api,
        "process_payment_order",
        AsyncMock(return_value=(True, "ok", {**order, "status": "paid", "fulfillment_status": "applied"})),
    )
    monkeypatch.setattr(api, "_notify_payment_applied", lambda *a, **k: None)

    res = client.get(status_path)
    assert res.status_code == 200
    assert res.json["status"] == "succeeded"
    assert res.json["applied"] is True
    assert res.json["confirmation_url"] is None


def test_crypto_status_rejects_underpaid_provider_amount(client, monkeypatch):
    order = {
        "order_id": "00CRY2",
        "user_id": 11,
        "payment_type": "cryptobot",
        "provider_payment_id": "cb-99",
        "status": "pending",
        "fulfillment_status": "pending",
        "amount_cents": 39900,
    }
    monkeypatch.setattr(api, "find_order_by_order_id", lambda _: order)
    monkeypatch.setattr(
        api,
        "get_crypto_payment_details",
        AsyncMock(return_value={
            "provider_payment_id": "cb-99",
            "order_id": "00CRY2",
            "status": "succeeded",
            "amount_cents": 10000,
            "currency": "RUB",
        }),
    )
    apply_mock = AsyncMock()
    monkeypatch.setattr(api, "process_payment_order", apply_mock)

    res = client.get("/api/payments/cryptobot/00CRY2")
    assert res.status_code == 409
    assert res.json["error"] == "invalid_provider_amount"
    apply_mock.assert_not_awaited()


def test_heleket_webhook_verifies_signature_and_live_status(client, monkeypatch):
    secret = "heleket-webhook-secret"
    monkeypatch.setattr(db_settings, "get_heleket_credentials", lambda: ("merchant-1", secret))
    order = {
        "order_id": "00HLK1",
        "user_id": 11,
        "payment_type": "heleket",
        "provider_payment_id": "hlk-uuid-1",
        "status": "pending",
        "fulfillment_status": "pending",
        "amount_cents": 39900,
    }
    monkeypatch.setattr(api, "find_order_by_provider_id", lambda ptype, pid: order if ptype == "heleket" and pid == "hlk-uuid-1" else None)
    monkeypatch.setattr(api, "record_provider_rub_amount", Mock(return_value=True))
    monkeypatch.setattr(api, "_notify_payment_applied", lambda *a, **k: None)
    live_check = AsyncMock(return_value={
        "provider_payment_id": "hlk-uuid-1",
        "order_id": "00HLK1",
        "status": "succeeded",
        "amount_cents": 39900,
        "currency": "RUB",
    })
    monkeypatch.setattr(api, "get_heleket_payment_details", live_check)
    monkeypatch.setattr(
        api,
        "process_payment_order",
        AsyncMock(return_value=(True, "ok", {**order, "status": "paid", "fulfillment_status": "applied"})),
    )

    body = {"uuid": "hlk-uuid-1", "order_id": "00HLK1", "status": "paid", "amount": "399.00", "currency": "RUB"}
    assert client.post("/api/payments/heleket/webhook", json={**body, "sign": "bad"}).status_code == 401

    compact = json.dumps(body, ensure_ascii=False, separators=(",", ":")).replace("/", "\\/")
    good_sign = crypto_payments.heleket_signature(compact, secret)
    signed_body = json.dumps({**body, "sign": good_sign}, ensure_ascii=False, separators=(",", ":"))
    res = client.post("/api/payments/heleket/webhook", data=signed_body, content_type="application/json")
    assert res.status_code == 200
    assert res.json == {"ok": True, "status": "succeeded", "applied": True}
    live_check.assert_awaited_once()


def test_cryptobot_webhook_verifies_hmac_and_live_invoice(client, monkeypatch):
    token = "99999:TEST_TOKEN"
    monkeypatch.setattr(db_settings, "get_cryptobot_token", lambda: token)
    order = {
        "order_id": "00CB1",
        "user_id": 11,
        "payment_type": "cryptobot",
        "provider_payment_id": "555",
        "status": "pending",
        "fulfillment_status": "pending",
        "amount_cents": 14500,
    }
    monkeypatch.setattr(api, "find_order_by_provider_id", lambda ptype, pid: order if ptype == "cryptobot" and pid == "555" else None)
    monkeypatch.setattr(api, "record_provider_rub_amount", Mock(return_value=True))
    monkeypatch.setattr(api, "_notify_payment_applied", lambda *a, **k: None)
    live_check = AsyncMock(return_value={
        "provider_payment_id": "555",
        "order_id": "00CB1",
        "status": "succeeded",
        "amount_cents": 14500,
        "currency": "RUB",
    })
    monkeypatch.setattr(api, "get_cryptobot_invoice_details", live_check)
    monkeypatch.setattr(
        api,
        "process_payment_order",
        AsyncMock(return_value=(True, "ok", {**order, "status": "paid", "fulfillment_status": "applied"})),
    )

    raw = json.dumps({
        "update_type": "invoice_paid",
        "payload": {"invoice_id": 555, "status": "paid", "payload": "00CB1"},
    }).encode("utf-8")
    assert client.post(
        "/api/payments/cryptobot/webhook",
        data=raw,
        content_type="application/json",
        headers={"Crypto-Pay-API-Signature": "wrong"},
    ).status_code == 401

    secret = hashlib.sha256(token.encode("utf-8")).digest()
    sig = hmac.new(secret, raw, hashlib.sha256).hexdigest()
    res = client.post(
        "/api/payments/cryptobot/webhook",
        data=raw,
        content_type="application/json",
        headers={"Crypto-Pay-API-Signature": sig},
    )
    assert res.status_code == 200
    assert res.json == {"ok": True, "status": "succeeded", "applied": True}
    live_check.assert_awaited_once()


def test_migration_83_and_db_payment_helpers(monkeypatch):
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE payments (
                id INTEGER PRIMARY KEY,
                user_id INTEGER,
                tariff_id INTEGER,
                order_id TEXT UNIQUE,
                payment_type TEXT,
                amount_cents INTEGER,
                status TEXT,
                paid_at TEXT,
                fulfillment_status TEXT,
                attempt_count INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                yookassa_payment_id TEXT,
                partner_verified_cents INTEGER
            )
        """)
        migrations.migration_83(conn)
        conn.execute("""
            INSERT INTO payments (id, user_id, order_id, payment_type, amount_cents, status, fulfillment_status)
            VALUES (1, 11, '00M83', 'heleket', 39900, 'pending', 'pending')
        """)
        monkeypatch.setattr(db_payments, "get_db", lambda: nullcontext(conn))

        assert db_payments.save_provider_payment_id("00M83", "uuid-83", "https://pay.heleket.com/pay/uuid-83")
        found = db_payments.find_order_by_provider_id("heleket", "uuid-83")
        assert found is not None and found["order_id"] == "00M83"
        assert found["provider_payment_url"] == "https://pay.heleket.com/pay/uuid-83"
        assert len(db_payments.get_reconcilable_crypto_orders()) == 1
        assert db_payments.record_provider_rub_amount("00M83", 39900, currency="RUB")
        row = conn.execute("SELECT amount_cents FROM payments WHERE order_id='00M83'").fetchone()
        assert row["amount_cents"] == 39900
        rub_sql = api._admin_payment_rub_sql()
        val = conn.execute(f"SELECT {rub_sql} FROM payments p WHERE order_id='00M83'").fetchone()[0]
        assert val == 399.0


def test_unconfigured_crypto_provider_raises_precall_error(monkeypatch):
    monkeypatch.setattr(crypto_payments, "is_heleket_configured", lambda: False)
    monkeypatch.setattr(crypto_payments, "is_cryptobot_configured", lambda: False)
    with pytest.raises(billing.PaymentPreCallError):
        asyncio.run(
            crypto_payments.create_heleket_payment(
                39900, "00X", return_url="https://arccnet.space/app", callback_url="https://arccnet.space/api/payments/heleket/webhook"
            )
        )
    with pytest.raises(billing.PaymentPreCallError):
        asyncio.run(
            crypto_payments.create_cryptobot_invoice(
                39900, "00Y", description="ArcVPN", return_url="https://arccnet.space/app"
            )
        )


def test_bot_payment_keyboards_include_heleket_and_cryptobot():
    from bot.keyboards.user import crypto_payment_kb, payment_method_kb, renew_payment_method_kb

    buy_kb = payment_method_kb(
        tariff_id=6,
        yookassa_qr_enabled=True,
        heleket_enabled=True,
        cryptobot_enabled=True,
        order_id="00B1",
    )
    buy_cbs = [btn.callback_data for row in buy_kb.inline_keyboard for btn in row]
    assert "sc:0:6:00B1" in buy_cbs
    assert "pay_heleket:6:00B1" in buy_cbs
    assert "pay_cbot:6:00B1" in buy_cbs

    renew_kb = renew_payment_method_kb(
        key_id=12,
        tariff_id=6,
        yookassa_qr_enabled=True,
        heleket_enabled=True,
        cryptobot_enabled=True,
        order_id="00R1",
    )
    renew_cbs = [btn.callback_data for row in renew_kb.inline_keyboard for btn in row]
    assert "renew_heleket:12:6:00R1" in renew_cbs
    assert "renew_cbot:12:6:00R1" in renew_cbs

    inv_kb = crypto_payment_kb(
        order_id="00C1",
        payment_url="https://t.me/CryptoBot?start=IV123",
        gateway="cryptobot",
        back_callback="payment_return:12:6:00C1",
        amount_rub=399,
    )
    flat = [btn for row in inv_kb.inline_keyboard for btn in row]
    assert flat[0].url == "https://t.me/CryptoBot?start=IV123"
    assert flat[1].callback_data == "check_crypto:00C1"
    assert flat[2].callback_data == "payment_return:12:6:00C1"


def test_bot_crypto_create_and_check_handlers(monkeypatch):
    from types import SimpleNamespace
    import database.requests as db_req
    from bot.handlers.user.payments import crypto as bot_crypto

    saved_provider = {}
    auto_renew_calls = []

    monkeypatch.setattr(db_req, "is_cryptobot_configured", lambda: True)
    monkeypatch.setattr(db_req, "get_tariff_by_id", lambda tid: {
        "id": tid, "name": "Стандарт · 3 мес.", "price_rub": 399, "duration_days": 90,
    })
    monkeypatch.setattr(db_req, "get_user_internal_id", lambda tg_id: 77)
    monkeypatch.setattr(db_req, "find_order_by_order_id", lambda oid: {
        "order_id": oid,
        "user_id": 77,
        "status": "pending",
        "yookassa_payment_id": "yk-old",
        "promocode_id": 5,
        "discount_rub": 50,
    } if oid == "00OLD" else None)

    prepared_args = {}

    def fake_prepare(**kwargs):
        prepared_args.update(kwargs)
        return {
            "order_id": "00NEWCB",
            "user_id": 77,
            "tariff_id": kwargs["tariff_id"],
            "discount_rub": kwargs.get("discount_rub", 0),
            "amount_cents": 34900,
        }

    monkeypatch.setattr(db_req, "prepare_payment_order", fake_prepare)
    monkeypatch.setattr(db_req, "set_order_auto_renew", lambda oid, flag: auto_renew_calls.append((oid, flag)))
    monkeypatch.setattr(
        db_req,
        "save_provider_payment_id",
        lambda oid, pid, url=None: saved_provider.update({"order_id": oid, "pid": pid, "url": url}) or True,
    )
    monkeypatch.setattr(
        bot_crypto,
        "create_cryptobot_invoice",
        AsyncMock(return_value={
            "provider_payment_id": "cb-777",
            "confirmation_url": "https://t.me/CryptoBot?start=IV777",
            "status": "pending",
        }),
    )
    edit_mock = AsyncMock()
    monkeypatch.setattr(bot_crypto, "safe_edit_or_send", edit_mock)

    callback = SimpleNamespace(
        data="pay_cbot:6:00OLD",
        from_user=SimpleNamespace(id=999001),
        message=SimpleNamespace(
            chat=SimpleNamespace(type="private"), edit_text=AsyncMock(),
            photo=None, video=None, document=None, animation=None,
        ),
        bot=SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(username="ArcVPNbot"))),
        answer=AsyncMock(),
    )
    asyncio.run(bot_crypto.pay_cryptobot_handler(callback))

    # Previous order already had a YooKassa payment -> fresh order created, promocode preserved.
    assert prepared_args["order_id"] is None
    assert prepared_args["payment_type"] == "cryptobot"
    assert prepared_args["promocode_id"] == 5
    assert prepared_args["discount_rub"] == 50
    assert auto_renew_calls == [("00NEWCB", False)]
    assert saved_provider == {
        "order_id": "00NEWCB",
        "pid": "cb-777",
        "url": "https://t.me/CryptoBot?start=IV777",
    }
    edit_mock.assert_awaited_once()
    card = callback.message.edit_text.await_args.kwargs
    blocks = card["rich_message"].blocks
    assert "349 ₽" in str(blocks[1].text)
    assert blocks[-2].buttons[0].url == saved_provider["url"]
    assert blocks[-1].buttons[0].callback_data == "check_crypto:00NEWCB"
    (back,), = card["reply_markup"].inline_keyboard
    assert back.callback_data == "payment_return:0:6:00NEWCB"

    # Check handler: underpayment must be rejected; exact paid amount triggers fulfillment.
    order_row = {
        "order_id": "00NEWCB",
        "user_id": 77,
        "tariff_id": 6,
        "vpn_key_id": None,
        "payment_type": "cryptobot",
        "provider_payment_id": "cb-777",
        "amount_cents": 34900,
        "status": "pending",
        "fulfillment_status": "pending",
    }
    monkeypatch.setattr(db_req, "find_order_by_order_id", lambda oid: order_row if oid == "00NEWCB" else None)
    monkeypatch.setattr(db_req, "is_order_already_paid", lambda oid: False)
    recorded = {}
    monkeypatch.setattr(
        db_req,
        "record_provider_rub_amount",
        lambda oid, cents, currency=None: recorded.update({"oid": oid, "cents": cents, "currency": currency}) or True,
    )
    complete_mock = AsyncMock()
    monkeypatch.setattr(bot_crypto, "complete_payment_flow", complete_mock)
    monkeypatch.setattr(
        bot_crypto,
        "get_crypto_payment_details",
        AsyncMock(return_value={
            "provider_payment_id": "cb-777",
            "order_id": "00NEWCB",
            "status": "succeeded",
            "amount_cents": 10000,
            "currency": "RUB",
        }),
    )
    check_cb = SimpleNamespace(
        data="check_crypto:00NEWCB",
        from_user=SimpleNamespace(id=999001),
        message=SimpleNamespace(),
        answer=AsyncMock(),
    )
    asyncio.run(bot_crypto.check_crypto_payment(check_cb, state=SimpleNamespace()))
    complete_mock.assert_not_awaited()

    monkeypatch.setattr(
        bot_crypto,
        "get_crypto_payment_details",
        AsyncMock(return_value={
            "provider_payment_id": "cb-777",
            "order_id": "00NEWCB",
            "status": "succeeded",
            "amount_cents": 34900,
            "currency": "RUB",
        }),
    )
    asyncio.run(bot_crypto.check_crypto_payment(check_cb, state=SimpleNamespace()))
    assert recorded == {"oid": "00NEWCB", "cents": 34900, "currency": "RUB"}
    complete_mock.assert_awaited_once()
