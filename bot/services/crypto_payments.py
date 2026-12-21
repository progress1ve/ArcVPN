"""Heleket and CryptoBot (Crypto Pay API) payment gateway clients.

Both gateways accept RUB fiat amounts and convert them into supported crypto
assets on the provider side, keeping ArcVPN pricing, discounts, partner
accounting, and admin analytics strictly in RUB kopecks.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import urllib.parse
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, Optional

import aiohttp

from bot.services.billing import PaymentPreCallError
from database.db_settings import (
    get_cryptobot_api_url,
    get_cryptobot_token,
    get_heleket_api_url,
    get_heleket_credentials,
    is_cryptobot_configured,
    is_heleket_configured,
)

logger = logging.getLogger(__name__)

_HTTP_TIMEOUT = aiohttp.ClientTimeout(total=18, connect=5, sock_connect=5, sock_read=14)
_HTTP_MAX_ATTEMPTS = 3

HELEKET_SUCCESS_STATUSES = frozenset({"paid", "paid_over"})
HELEKET_PROCESSING_STATUSES = frozenset({"confirm_check", "process", "wrong_amount_waiting"})
HELEKET_CANCELED_STATUSES = frozenset({"cancel", "fail", "system_fail", "wrong_amount", "locked"})
HELEKET_EXPIRED_STATUSES = frozenset({"expired"})

CRYPTOBOT_SUCCESS_STATUSES = frozenset({"paid"})
CRYPTOBOT_EXPIRED_STATUSES = frozenset({"expired"})


def _parse_amount_cents(value: Any) -> Optional[int]:
    """Parse a positive decimal currency amount into exact integer kopecks."""
    if value is None or isinstance(value, bool):
        return None
    try:
        exact = (Decimal(str(value).strip()) * Decimal(100)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        if not exact.is_finite() or exact <= 0:
            return None
        return int(exact)
    except (InvalidOperation, ValueError, TypeError):
        return None


def _format_rub_amount(amount_cents: int) -> str:
    exact = (Decimal(int(amount_cents)) / Decimal(100)).quantize(Decimal("0.01"))
    if exact <= 0:
        raise PaymentPreCallError("Payment amount must be positive")
    return f"{exact:.2f}"


def _valid_https_url(value: Any) -> str:
    candidate = str(value or "").strip()
    if not candidate:
        return ""
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        return ""
    return candidate


async def _http_json(
    method: str,
    url: str,
    *,
    headers: Dict[str, str],
    body: Optional[bytes] = None,
    provider_label: str,
) -> Dict[str, Any]:
    """Send an HTTP JSON request with bounded retries on transient errors."""
    last_err: Optional[Exception] = None
    for attempt in range(1, _HTTP_MAX_ATTEMPTS + 1):
        try:
            async with aiohttp.ClientSession(timeout=_HTTP_TIMEOUT) as session:
                async with session.request(method, url, data=body, headers=headers) as response:
                    raw_text = await response.text()
                    try:
                        data = json.loads(raw_text) if raw_text else {}
                    except ValueError:
                        data = {}
                    if response.status == 429 or response.status >= 500:
                        last_err = RuntimeError(
                            f"{provider_label} temporarily unavailable ({response.status})"
                        )
                        if attempt < _HTTP_MAX_ATTEMPTS:
                            await asyncio.sleep(0.5 * attempt)
                            continue
                        raise last_err
                    if response.status not in (200, 201):
                        detail = (
                            data.get("message")
                            or (data.get("error") or {}).get("name")
                            if isinstance(data, dict)
                            else ""
                        )
                        raise RuntimeError(
                            f"{provider_label} API error {response.status}: {detail or 'request failed'}"
                        )
                    if not isinstance(data, dict):
                        raise RuntimeError(f"{provider_label} returned non-object JSON")
                    return data
        except (
            aiohttp.ClientConnectionError,
            aiohttp.ClientConnectorError,
            aiohttp.ServerTimeoutError,
            TimeoutError,
            asyncio.TimeoutError,
        ) as exc:
            last_err = exc
            logger.warning(
                "%s %s attempt %s/%s failed: %s",
                provider_label,
                method,
                attempt,
                _HTTP_MAX_ATTEMPTS,
                type(exc).__name__,
            )
            if attempt < _HTTP_MAX_ATTEMPTS:
                await asyncio.sleep(0.5 * attempt)
    raise RuntimeError(f"{provider_label} request timed out") from last_err


# ============================================================================
# Heleket (Crypto: USDT and other coins)
# ============================================================================

def heleket_signature(payload_json: str, api_key: str) -> str:
    """Compute Heleket MD5(base64(json) + api_key) hex signature."""
    encoded = base64.b64encode(payload_json.encode("utf-8"))
    return hashlib.md5(encoded + api_key.encode("utf-8")).hexdigest()


def verify_heleket_webhook_signature(payload: Any, api_key: str) -> bool:
    """Verify Heleket webhook body signature in constant time."""
    if not isinstance(payload, dict) or not api_key:
        return False
    received = str(payload.get("sign") or "").strip().lower()
    if len(received) != 32:
        return False
    unsigned = {key: value for key, value in payload.items() if key != "sign"}
    compact = json.dumps(unsigned, ensure_ascii=False, separators=(",", ":"))
    escaped = compact.replace("/", "\\/")
    return (
        hmac.compare_digest(heleket_signature(escaped, api_key), received)
        or hmac.compare_digest(heleket_signature(compact, api_key), received)
    )


def normalize_heleket_status(raw_status: Any) -> str:
    status = str(raw_status or "").strip().lower()
    if status in HELEKET_SUCCESS_STATUSES:
        return "succeeded"
    if status in HELEKET_PROCESSING_STATUSES:
        return "waiting_for_capture"
    if status in HELEKET_EXPIRED_STATUSES:
        return "expired"
    if status in HELEKET_CANCELED_STATUSES:
        return "canceled"
    return "pending"


async def create_heleket_payment(
    amount_cents: int,
    order_id: str,
    *,
    return_url: str,
    callback_url: str,
    lifetime: int = 3600,
) -> Dict[str, Any]:
    """Create a RUB-priced Heleket invoice for multi-coin crypto checkout."""
    if not is_heleket_configured():
        raise PaymentPreCallError("Heleket is not configured")
    merchant_id, api_key = get_heleket_credentials()
    if not merchant_id or not api_key:
        raise PaymentPreCallError("Heleket credentials are missing")

    payload = {
        "amount": _format_rub_amount(amount_cents),
        "currency": "RUB",
        "order_id": str(order_id),
        "url_return": return_url,
        "url_success": return_url,
        "url_callback": callback_url,
        "is_payment_multiple": False,
        "lifetime": max(300, min(int(lifetime), 43200)),
    }
    body_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    headers = {
        "merchant": merchant_id,
        "sign": heleket_signature(body_json, api_key),
        "Content-Type": "application/json",
    }
    api_url = get_heleket_api_url().rstrip("/")
    data = await _http_json(
        "POST",
        f"{api_url}/payment",
        headers=headers,
        body=body_json.encode("utf-8"),
        provider_label="Heleket",
    )
    if data.get("state") not in (0, "0", None) and not data.get("result"):
        raise RuntimeError(f"Heleket rejected invoice: {data.get('message') or 'unknown error'}")
    result = data.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Heleket returned invalid payment payload")

    provider_id = str(result.get("uuid") or "").strip()
    raw_status = str(result.get("payment_status") or result.get("status") or "check").strip()
    status = normalize_heleket_status(raw_status)
    confirmation_url = _valid_https_url(result.get("url"))
    if not provider_id or (not confirmation_url and status not in {"succeeded", "canceled", "expired"}):
        raise RuntimeError("Heleket response missing invoice uuid or checkout URL")

    logger.info("Heleket invoice created: order_id=%s status=%s", order_id, status)
    return {
        "provider_payment_id": provider_id,
        "confirmation_url": confirmation_url,
        "status": status,
        "raw_status": raw_status,
    }


async def get_heleket_payment_details(
    provider_payment_id: str = "",
    *,
    order_id: str = "",
) -> Dict[str, Any]:
    """Fetch authoritative Heleket invoice state via POST /v1/payment/info."""
    merchant_id, api_key = get_heleket_credentials()
    if not merchant_id or not api_key:
        raise ValueError("Heleket credentials are not configured")
    payload: Dict[str, str] = {}
    if str(provider_payment_id or "").strip():
        payload["uuid"] = str(provider_payment_id).strip()
    elif str(order_id or "").strip():
        payload["order_id"] = str(order_id).strip()
    else:
        raise ValueError("Heleket uuid or order_id is required")

    body_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    headers = {
        "merchant": merchant_id,
        "sign": heleket_signature(body_json, api_key),
        "Content-Type": "application/json",
    }
    api_url = get_heleket_api_url().rstrip("/")
    data = await _http_json(
        "POST",
        f"{api_url}/payment/info",
        headers=headers,
        body=body_json.encode("utf-8"),
        provider_label="Heleket",
    )
    result = data.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Heleket info returned invalid payload")

    raw_status = str(result.get("payment_status") or result.get("status") or "check").strip()
    status = normalize_heleket_status(raw_status)
    currency = str(result.get("currency") or "").strip().upper()
    amount_cents = _parse_amount_cents(result.get("amount")) if currency == "RUB" else None
    return {
        "provider_payment_id": str(result.get("uuid") or provider_payment_id or "").strip(),
        "order_id": str(result.get("order_id") or order_id or "").strip(),
        "status": status,
        "raw_status": raw_status,
        "confirmation_url": _valid_https_url(result.get("url")) or None,
        "amount_cents": amount_cents,
        "currency": currency,
    }


# ============================================================================
# CryptoBot (Crypto Pay API: @CryptoBot)
# ============================================================================

def verify_cryptobot_webhook_signature(raw_body: bytes, signature: str, api_token: str) -> bool:
    """Verify Crypto-Pay-API-Signature HMAC-SHA256(SHA256(token), raw_body)."""
    if raw_body is None or not signature or not api_token:
        return False
    secret = hashlib.sha256(api_token.encode("utf-8")).digest()
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature).strip().lower())


def normalize_cryptobot_status(raw_status: Any) -> str:
    status = str(raw_status or "").strip().lower()
    if status in CRYPTOBOT_SUCCESS_STATUSES:
        return "succeeded"
    if status in CRYPTOBOT_EXPIRED_STATUSES:
        return "expired"
    return "pending"


def _select_cryptobot_url(invoice: Dict[str, Any], *, prefer_mini_app: bool = False) -> str:
    keys = (
        ("mini_app_invoice_url", "bot_invoice_url", "web_app_invoice_url", "pay_url")
        if prefer_mini_app
        else ("web_app_invoice_url", "bot_invoice_url", "pay_url", "mini_app_invoice_url")
    )
    for key in keys:
        url = _valid_https_url(invoice.get(key))
        if url:
            return url
    return ""


async def create_cryptobot_invoice(
    amount_cents: int,
    order_id: str,
    *,
    description: str,
    return_url: str,
    expires_in: int = 3600,
    prefer_mini_app: bool = False,
) -> Dict[str, Any]:
    """Create a RUB-priced Crypto Pay API invoice in @CryptoBot."""
    if not is_cryptobot_configured():
        raise PaymentPreCallError("CryptoBot is not configured")
    token = get_cryptobot_token()
    if not token:
        raise PaymentPreCallError("CryptoBot API token is missing")

    payload = {
        "currency_type": "fiat",
        "fiat": "RUB",
        "amount": _format_rub_amount(amount_cents),
        "description": str(description or "ArcVPN")[:1024],
        "payload": str(order_id),
        "paid_btn_name": "callback",
        "paid_btn_url": return_url,
        "allow_comments": False,
        "allow_anonymous": True,
        "expires_in": max(60, min(int(expires_in), 2678400)),
    }
    body_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    headers = {
        "Crypto-Pay-API-Token": token,
        "Content-Type": "application/json",
    }
    api_url = get_cryptobot_api_url().rstrip("/")
    data = await _http_json(
        "POST",
        f"{api_url}/createInvoice",
        headers=headers,
        body=body_json.encode("utf-8"),
        provider_label="CryptoBot",
    )
    if not data.get("ok") or not isinstance(data.get("result"), dict):
        err = data.get("error") if isinstance(data, dict) else None
        raise RuntimeError(f"CryptoBot createInvoice failed: {err or 'invalid response'}")

    result = data["result"]
    provider_id = str(result.get("invoice_id") or "").strip()
    raw_status = str(result.get("status") or "active").strip()
    status = normalize_cryptobot_status(raw_status)
    confirmation_url = _select_cryptobot_url(result, prefer_mini_app=prefer_mini_app)
    if not provider_id or (not confirmation_url and status not in {"succeeded", "expired"}):
        raise RuntimeError("CryptoBot response missing invoice_id or payment URL")

    logger.info("CryptoBot invoice created: order_id=%s status=%s", order_id, status)
    return {
        "provider_payment_id": provider_id,
        "confirmation_url": confirmation_url,
        "status": status,
        "raw_status": raw_status,
        "bot_invoice_url": _valid_https_url(result.get("bot_invoice_url")),
        "mini_app_invoice_url": _valid_https_url(result.get("mini_app_invoice_url")),
        "web_app_invoice_url": _valid_https_url(result.get("web_app_invoice_url")),
    }


async def get_cryptobot_invoice_details(
    invoice_id: str,
    *,
    prefer_mini_app: bool = False,
) -> Dict[str, Any]:
    """Fetch authoritative CryptoBot invoice state via GET /getInvoices."""
    token = get_cryptobot_token()
    if not token:
        raise ValueError("CryptoBot API token is not configured")
    clean_id = str(invoice_id or "").strip()
    if not clean_id:
        raise ValueError("CryptoBot invoice_id is required")

    api_url = get_cryptobot_api_url().rstrip("/")
    query = urllib.parse.urlencode({"invoice_ids": clean_id})
    headers = {"Crypto-Pay-API-Token": token}
    data = await _http_json(
        "GET",
        f"{api_url}/getInvoices?{query}",
        headers=headers,
        provider_label="CryptoBot",
    )
    if not data.get("ok") or not isinstance(data.get("result"), dict):
        raise RuntimeError("CryptoBot getInvoices returned invalid payload")
    items = data["result"].get("items") or []
    item = next((entry for entry in items if str(entry.get("invoice_id") or "") == clean_id), None)
    if not isinstance(item, dict):
        raise LookupError("cryptobot_invoice_not_found")

    raw_status = str(item.get("status") or "active").strip()
    status = normalize_cryptobot_status(raw_status)
    currency_type = str(item.get("currency_type") or "").strip().lower()
    currency = str(item.get("fiat") if currency_type == "fiat" else item.get("asset") or "").strip().upper()
    amount_cents = _parse_amount_cents(item.get("amount")) if currency_type == "fiat" and currency == "RUB" else None
    return {
        "provider_payment_id": str(item.get("invoice_id") or clean_id).strip(),
        "order_id": str(item.get("payload") or "").strip(),
        "status": status,
        "raw_status": raw_status,
        "confirmation_url": _select_cryptobot_url(item, prefer_mini_app=prefer_mini_app) or None,
        "amount_cents": amount_cents,
        "currency": currency,
    }


async def get_crypto_payment_details(
    payment_type: str,
    provider_payment_id: str,
    *,
    order_id: str = "",
    prefer_mini_app: bool = False,
) -> Dict[str, Any]:
    """Dispatch authoritative status lookup for Heleket or CryptoBot orders."""
    kind = str(payment_type or "").strip().lower()
    if kind == "heleket":
        return await get_heleket_payment_details(provider_payment_id, order_id=order_id)
    if kind == "cryptobot":
        return await get_cryptobot_invoice_details(provider_payment_id, prefer_mini_app=prefer_mini_app)
    raise ValueError(f"Unsupported crypto payment type: {payment_type}")
