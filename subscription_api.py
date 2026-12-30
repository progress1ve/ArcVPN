#!/usr/bin/env python3
"""
Subscription API для VPN бота.

Возвращает base64-encoded список VPN ключей пользователя.
Клиенты VPN подключаются по ссылке и автоматически получают обновления.
"""

import asyncio
import base64
import copy
import concurrent.futures
import gzip
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import socket
import smtplib
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.message import EmailMessage
from fractions import Fraction
from typing import Any, Coroutine, Deque, Dict, Iterable, Optional

import aiohttp
from werkzeug.serving import WSGIRequestHandler
from flask import Flask, Response, g, has_request_context, jsonify, redirect, request, send_from_directory

from bot.services.panels.base import VPNAPIError
from bot.services.panels.xui import XUIClient
from bot.services.panels.remnawave import RemnawaveClient
from bot.utils.key_generator import generate_link
from bot.utils.referral_text import referral_days
from bot.utils.telegram_webapp import get_telegram_id
import config
from database.connection import DB_PATH, get_db
from database import account_friend_access as friend_access
from database.db_autoselect import choose_autoselect_country
from database.db_webapp import DeviceLimitReached, get_lte_identity, get_user_entitlements
from database.db_servers import get_server_by_id
from database.db_admin_audit import append_admin_audit, list_admin_audit
from database.db_admin_console import audit_page, change_role, change_trial_enabled
from database.db_admin_roles import (
    ROLE_PERMISSIONS, get_assigned_admin_role, list_admin_roles,
    role_allows, role_permissions, set_admin_role,
)
from database.db_statistics import (
    get_new_users_stats,
    get_subscriptions_stats,
    get_revenue_stats,
    get_servers_stats,
    get_conversion_stats,
    get_usage_activity_stats,
)
from database.requests import (
    get_user_keys_for_display,
    get_user_internal_id,
    ensure_user_referral_code,
    get_user_balance,
    get_referral_stats,
    get_referral_friends,
    get_referral_earned_days,
    get_referral_bonus_days,
    is_referral_enabled,
    get_referral_reward_type,
    get_all_tariffs,
    get_setting,
    get_webapp_account,
    get_notification_preferences,
    update_notification_preferences,
    get_user_devices,
    anonymous_import_token,
    get_restorable_devices,
    restore_user_device,
    rename_user_device,
    revoke_user_device,
    register_import_device,
    import_device_is_allowed,
    get_import_device_access_state,
    resolve_device_subscription,
    subscription_requires_device_token,
    get_user_entitlements,
    get_subscription_device_limit,
    set_payment_requested_entitlements,
    set_payment_addon,
    save_email_code,
    get_email_code,
    increment_email_attempts,
    save_email_registration_code,
    get_email_registration_code,
    increment_email_registration_attempts,
    create_email_user,
    email_paid_trial_state,
    acquire_email_paid_trial_claim,
    update_email_paid_trial_claim,
    link_verified_email,
    unlink_email,
    get_user_by_verified_email,
    create_web_session,
    telegram_id_from_session,
    revoke_web_session,
    get_support_messages,
    add_user_support_message,
    get_tariff_by_id,
    get_standard_trial_tariff,
    prepare_payment_order,
    find_order_by_order_id,
    find_order_by_yookassa_id,
    save_yookassa_payment_id,
    record_yookassa_amount,
    save_provider_payment_id,
    record_provider_rub_amount,
    find_order_by_provider_id,
)
from database.db_support import get_support_thread, add_admin_support_message
from database.db_recurring import disable_recurring_methods, get_active_recurring_method, get_recurring_summary, save_recurring_method
from bot.services.email_trials import free_trial_available, paid_trial_eligible, offer_details, recurring_terms
from database.db_trials import get_standard_monthly_tariff, get_trial_entitlement
from bot.services.billing import PaymentPreCallError, create_yookassa_qr_payment, check_yookassa_payment_status, get_yookassa_payment_details, process_payment_order
from bot.services.crypto_payments import (
    create_cryptobot_invoice,
    create_heleket_payment,
    get_crypto_payment_details,
    get_cryptobot_invoice_details,
    get_heleket_payment_details,
    verify_cryptobot_webhook_signature,
    verify_heleket_webhook_signature,
)
from bot.services.vpn_api import disable_key_on_panel, get_client_from_server_data, push_key_to_panel
from bot.services.reserve import get_reserve_client_info
from bot.services import support_ai
from monitoring.m3t_routing import load_rules as load_m3t_rules
from subscription_urls import shared_subscription_url
from subscription_profiles import classify as classify_subscription_profiles
from subscription_pages import render_import_page, render_silent_import_page, render_silent_incy_import_page, render_user_agreement

# Конфиг читаем через getattr с дефолтами: устаревший config.py (а он не
# версионируется — лежит в .gitignore) НЕ должен ронять сервис из-за отсутствия
# какой-либо новой опции. Обязательным остаётся только SUBSCRIPTION_URL.
SUBSCRIPTION_URL = config.SUBSCRIPTION_URL
WEBAPP_URL = os.getenv("WEBAPP_URL", SUBSCRIPTION_URL).rstrip("/")
ENABLE_SPLIT_TUNNELING = getattr(config, "ENABLE_SPLIT_TUNNELING", True)
SPLIT_TUNNELING_DIRECT_IP = getattr(config, "SPLIT_TUNNELING_DIRECT_IP", ["geoip:ru", "geoip:private"])
SPLIT_TUNNELING_DIRECT_SITES = list(dict.fromkeys([
    *getattr(config, "SPLIT_TUNNELING_DIRECT_SITES", ["geosite:category-ru"]),
    "domain:kari.com", "domain:megastroy.com",
]))
SPLIT_TUNNELING_MODE = getattr(config, "SPLIT_TUNNELING_MODE", "speed")
SPLIT_TUNNELING_REMOTE_DNS_DOMAIN = getattr(config, "SPLIT_TUNNELING_REMOTE_DNS_DOMAIN", "https://cloudflare-dns.com/dns-query")
SPLIT_TUNNELING_REMOTE_DNS_IP = getattr(config, "SPLIT_TUNNELING_REMOTE_DNS_IP", "1.1.1.1")
TIKTOK_PROXY_SITES = [
    "domain:tiktok.com",
    "domain:tiktokv.com",
    "domain:tiktokcdn.com",
    "domain:tiktokcdn-eu.com",
    "domain:tiktokcdn-us.com",
    "domain:byteoversea.com",
    "domain:byteintl.com",
    "domain:ibytedtos.com",
    "domain:ibyteimg.com",
    "domain:musical.ly",
    "domain:muscdn.com",
    "domain:pstatp.com",
]
ARCVPN_DNS_PROFILE = os.getenv("ARCVPN_DNS_PROFILE", "legacy").strip().lower()
ARCVPN_DNS_CANARY_TELEGRAM_IDS = {
    int(value) for value in os.getenv("ARCVPN_DNS_CANARY_TELEGRAM_IDS", "").split(",")
    if value.strip().isdigit()
}
RESERVE_ACCESS_ENABLED = getattr(config, "RESERVE_ACCESS_ENABLED", False)
RESERVE_CLIENT_EMAIL = getattr(config, "RESERVE_CLIENT_EMAIL", "reserve_shared_fallback")
RESERVE_PROXY_SITES = getattr(config, "RESERVE_PROXY_SITES", ["geosite:telegram"])
RESERVE_PROXY_IP = getattr(config, "RESERVE_PROXY_IP", ["geoip:telegram"])
TELEGRAM_PROXY_SITES = ["geosite:telegram", "domain:telegram.org", "domain:telegram.me", "domain:t.me", "domain:telegram.dog"]
# Имя, которое видит пользователь в VPN-клиенте, когда подписка истекла
# (вместо обычного "ArcVPN - <тариф>"). Призыв к действию — продлить.
RESERVE_DISPLAY_NAME = getattr(config, "RESERVE_DISPLAY_NAME", "⚠️ Оплатите VPN — подписка истекла")
# Домены платёжных систем, которые тоже пускаем через резерв — чтобы при истёкшей
# подписке можно было не только открыть Telegram, но и оплатить (страница ЮKassa
# и т.п.). Всегда добавляются к резервному роутингу, можно расширить в config.py.
RESERVE_PAYMENT_SITES = getattr(config, "RESERVE_PAYMENT_SITES", [
    "yoomoney.ru",
    "yookassa.ru",
    "qr.nspk.ru",          # СБП QR (НСПК)
    "heleket.com",
    "pay.heleket.com",
    "send.tg",
    "app.send.tg",
    "crypt.bot",
    "pay.crypt.bot",
])

# CDN-обход белых списков: inbound на порту CDN_PORT отдаётся через CDN_DOMAIN
# (Yandex Cloud CDN, IP в белом списке). Клиент коннектится к домену:443+TLS,
# CDN форвардит на origin (наш сервер). В link подменяем host/port/security.
CDN_DOMAIN = getattr(config, "CDN_DOMAIN", "")
CDN_PORTS = set(getattr(config, "CDN_PORTS", []))
# Лимит трафика на CDN-инкапсуляцию (ГБ, 0 = безлимит). 
# Если превышен — CDN-ссылка пропадает из подписки.
# Берётся из settings БД, с fallback на config.py.
CDN_TRAFFIC_LIMIT_GB = int(get_setting("cdn_traffic_limit_gb", "0") or "0")

# Публичный порт, который клиенты видят в VLESS-ссылке, может отличаться от
# реального порта xray на сервере (например, nginx stream проксирует 443→xray).
PORT_OVERRIDES = getattr(config, "PORT_OVERRIDES", {})

# Переопределение имён inbound для серверов, где remark нельзя менять
# через панель мастера (ноды 3x-ui синхронизируют remark обратно).
# Ключ: "host" или "host:port" → display_name.
# Пустой = всегда берём remark из панели (рекомендуется).
INBOUND_DISPLAY_OVERRIDES = getattr(config, "INBOUND_DISPLAY_OVERRIDES", {})

# Zero-downtime Remnawave migration: the public ArcVPN subscription URL remains
# stable while profiles managed by Remnawave are appended to the legacy XUI
# profiles.  All values are public connection parameters; user credentials are
# always taken from the existing ArcVPN VLESS UUID.
REMNAWAVE_FRANCE_ENABLED = bool(getattr(config, "REMNAWAVE_FRANCE_ENABLED", False))
REMNAWAVE_FRANCE_HOST = str(getattr(config, "REMNAWAVE_FRANCE_HOST", "")).strip()
REMNAWAVE_FRANCE_TCP_PORT = int(getattr(config, "REMNAWAVE_FRANCE_TCP_PORT", 20140))
REMNAWAVE_FRANCE_HY2_PORT = int(getattr(config, "REMNAWAVE_FRANCE_HY2_PORT", 20141))
REMNAWAVE_FRANCE_PUBLIC_KEY = str(getattr(config, "REMNAWAVE_FRANCE_PUBLIC_KEY", "")).strip()
REMNAWAVE_FRANCE_SHORT_ID = str(getattr(config, "REMNAWAVE_FRANCE_SHORT_ID", "")).strip()

# Public RemnaNode transport metadata. Private Reality keys stay only inside
# Remnawave profiles; subscription clients require the derived public keys.
REMNAWAVE_PUBLIC_NODES = (
    {
        "enabled": bool(getattr(config, "REMNAWAVE_FRANCE2_ENABLED", False)),
        "country": "FR",
        "flag": "🇫🇷",
        "label": "Франция",
        "host": "vpbggjof6.vpvr4ib84nuv6hdkt.ru",
        "tcp_port": 20086,
        "hy2_port": 20087,
        "public_key": "gYSkDlmcENk8hJcn5YlDpTC70WnxsMGDXjEt-6pZE04",
        "short_id": "847f26fc96f70fdd",
        "tcp_number": 1,
        "hy2_number": 2,
    },
    {
        "enabled": bool(
            getattr(config, "REMNAWAVE_GERMANY_ENABLED", False)
            and str(getattr(config, "REMNAWAVE_GERMANY_PUBLIC_KEY", "")).strip()
            and str(getattr(config, "REMNAWAVE_GERMANY_SHORT_ID", "")).strip()
        ),
        "country": "DE",
        "flag": "🇩🇪",
        "label": "Германия",
        "host": "de.arccnet.space",
        "reality_sni": "de.arccnet.space",
        "tcp_port": 443,
        "public_key": str(getattr(config, "REMNAWAVE_GERMANY_PUBLIC_KEY", "")).strip(),
        "short_id": str(getattr(config, "REMNAWAVE_GERMANY_SHORT_ID", "")).strip(),
        "tcp_number": 1,
    },
    {
        "enabled": bool(getattr(config, "REMNAWAVE_GERMANY_RESERVE_ENABLED", False)),
        "country": "DE",
        "flag": "🇩🇪",
        "label": "Германия (Резерв)",
        "auto_select": False,
        "host": "de.arccnet.space",
        "reality_sni": "sub.arccnet.space",
        "tcp_port": 22101,
        "hy2_port": 22102,
        "public_key": "n9XYMi3bet3VPNYabKCFB_qgTb2DDB9vPaRGnLmwM3E",
        "short_id": "9c77d8e5531124d3",
        "tcp_number": 1,
        "hy2_number": 2,
    },
)
REMNAWAVE_LTE_ENABLED = bool(getattr(config, "REMNAWAVE_LTE_ENABLED", False))
REMNAWAVE_LTE_GERMANY_HOST = "cdn.arccnet.space"
REMNAWAVE_LTE_DHOST_HOSTS = {"cdn-de.arccnet.space"}
LTE_NAME_MARKER = "\u041e\u0431\u0445\u043e\u0434 \u0433\u043b\u0443\u0448\u0438\u043b\u043e\u043a"
BEST_BYPASS_NAME = "Лучший обход"
BEST_BYPASS_DISPLAY_NAME = f"🇪🇺 {BEST_BYPASS_NAME}"
BYPASS_CDN_HOST_PRIORITY = ("cdn-de.arccnet.space",)
FINLAND_REALITY_PUBLIC_KEY = "PAG_2hc5of2fpL4HJmsIRRdAHhLrn1rIchUfW-t00zs"
# Replacement FI passed Reality, CDN and both reciprocal Moscow tunnel gates.
FINLAND_BRIDGE_READY = True
TEMPORARY_LOCATION_ALIASES = (
    ("🇵🇱 Польша", "Швеция"),
    ("🇳🇱 Нидерланды", "Швеция"),
    ("🇩🇪 Германия", "Швеция"),
)
TEMPORARY_LOCATION_ALIAS_NAMES = frozenset(name for name, _ in TEMPORARY_LOCATION_ALIASES)
SWEDEN_AI_NAME = "Нейросети 🤖"
SWEDEN_GAMES_NAME = "Игровой сервер 🎮"
SWEDEN_SPECIAL_NAMES = (SWEDEN_AI_NAME, SWEDEN_GAMES_NAME)


def _allowed_customer_transport(link: str) -> bool:
    parsed = urllib.parse.urlsplit(link)
    if parsed.scheme.lower() not in {"hysteria", "hysteria2", "hy2"}:
        return True
    name = _subscription_source_name(urllib.parse.unquote(parsed.fragment))
    return name == SWEDEN_GAMES_NAME and parsed.hostname in {"se.arccnet.space", "136.148.220.228", "ee.arccnet.space", "87.251.19.197"} and (parsed.port or 443) == 443

# 3x-ui API обычно отдаёт inbound по ID, а не в пользовательском порядке.
# Имена остаются редактируемыми в панели; этот список задаёт только порядок
# известных конфигураций в подписке. Неизвестные конфиги идут после них.
SUBSCRIPTION_INBOUND_ORDER = getattr(config, "SUBSCRIPTION_INBOUND_ORDER", [
    "Эстония #1",
    "Эстония #2",
    "Албания #1",
    "Албания #2",
    "Германия #1",
    "Германия #2",
    "Ютуб без рекламы",
    "Обход глушилок (LTE) #1",
    "Обход глушилок (LTE) #2",
    "Обход глушилок (LTE) #3",
    "Обход глушилок #4",
    "Обход глушилок #5",
])
_CATALOG_CACHE: tuple[float, dict[str, dict[str, Any]]] = (0.0, {})
RETIRED_NETHERLANDS_ENDPOINTS = frozenset({"193.233.82.42", "nd.arccnet.space"})
RETIRED_GERMANY_ENDPOINTS = frozenset({"87.121.47.203", "de.arccnet.space", "95.85.249.187"})


def _subscription_source_name(name: str) -> str:
    normalized = str(name or "").strip()
    normalized = re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}\s*", "", normalized)
    for prefix in ("🇫🇮 ", "🇩🇪 ", "🇳🇱 ", "🇪🇪 ", "🇦🇱 ", "🇷🇺 ", "🇫🇷 ", "🇨🇦 "):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
            break
    if BEST_BYPASS_NAME in normalized:
        return BEST_BYPASS_NAME
    if "Обход глушилок" in normalized or "LTE" in normalized:
        number_match = re.search(r"#\s*([1-9][0-9]*)", normalized)
        number = number_match.group(1) if number_match else "1"
        if number in {"4", "5", "6", "7", "8"}:
            return f"Обход глушилок #{number}"
        return f"Обход глушилок (LTE) #{number}"
    # The former wCloud France pair was physically replaced by Canada. Keep
    # accepting the old Host remarks during the Remnawave cutover, but never
    # expose the retired country to customers or create a second catalog row.
    normalized = normalized.replace("Франция", "Канада")
    normalized = normalized.replace("(LTE, трафик ×10)", "(LTE)")
    normalized = re.sub(r"\s*⚡\s*", " ", normalized)
    if any(country in normalized for country in ("Финляндия", "Эстония", "Швеция")):
        normalized = re.sub(r"\s*#\s*1\s*$", "", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


# Store the same canonical form used at lookup time. In particular the source
# normalizer strips optional lightning suffixes from Hysteria names.
_SUBSCRIPTION_INBOUND_ORDER_INDEX = {
    _subscription_source_name(name): index
    for index, name in enumerate(SUBSCRIPTION_INBOUND_ORDER)
}


def _profile_country_flag(name: str) -> str:
    value = str(name or "")
    if _subscription_source_name(value) in SWEDEN_SPECIAL_NAMES:
        return "🇸🇪"
    if BEST_BYPASS_NAME in value:
        return ""
    if "Обход глушилок" in value or "LTE" in value:
        return "🇪🇺"
    for marker, flag in (
        ("Швеция", "🇸🇪"), ("Финляндия", "🇫🇮"), ("Нидерланды", "🇳🇱"), ("Эстония", "🇪🇪"), ("Албания", "🇦🇱"), ("Германия", "🇩🇪"),
        ("Франция", "🇫🇷"), ("Канада", "🇨🇦"), ("Польша", "🇵🇱"),
        ("Швеция", "🇸🇪"), ("Ютуб без рекламы", "🇷🇺"),
        ("Обход глушилок", "🇷🇺"),
    ):
        if marker in value:
            return flag
    return ""


def _safe_profile_display_name(custom_name: str, source_name: str) -> str:
    value = str(custom_name or source_name or "").strip()
    value = re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}\s*", "", value).strip()
    flag = _profile_country_flag(source_name) or _profile_country_flag(value)
    return f"{flag} {value}".strip()


def _subscription_protocol_label(source_name: str) -> str:
    """Human-readable transport, kept separate from the editable remark."""
    value = _subscription_source_name(source_name)
    if value == SWEDEN_GAMES_NAME:
        return "Hysteria2 · QUIC · TLS"
    if value == SWEDEN_AI_NAME:
        return "VLESS · TCP · Reality · WARP"
    if BEST_BYPASS_NAME in value or "Обход глушилок" in value or "LTE" in value:
        return "VLESS · XHTTP · TLS · CDN"
    if re.search(r"#\s*(?:2|4)$", value):
        return "Hysteria2 · QUIC · TLS"
    return "VLESS · TCP · Reality"


def _catalog_overrides() -> dict[str, dict[str, Any]]:
    global _CATALOG_CACHE
    now = time.monotonic()
    if now - _CATALOG_CACHE[0] < 5:
        return _CATALOG_CACHE[1]
    values: dict[str, dict[str, Any]] = {}
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT source_name,display_name,sort_order,enabled,include_in_auto "
                "FROM subscription_profile_overrides"
            ).fetchall()
        values = {_subscription_source_name(str(row["source_name"])): dict(row) for row in rows}
    except sqlite3.OperationalError:
        values = {}
    _CATALOG_CACHE = (now, values)
    return values


def _subscription_inbound_order(name: str) -> int:
    """Возвращает порядок подписки, игнорируя флаг страны в remark панели."""
    normalized = _subscription_source_name(name)
    override = _catalog_overrides().get(normalized)
    if override:
        return int(override["sort_order"])
    return _SUBSCRIPTION_INBOUND_ORDER_INDEX.get(
        normalized, len(_SUBSCRIPTION_INBOUND_ORDER_INDEX)
    )


def _catalog_source_name(name: str) -> str:
    normalized = _subscription_source_name(re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}\s*", "", name))
    for source, override in _catalog_overrides().items():
        if normalized == _subscription_source_name(str(override.get("display_name") or "")):
            return source
    return normalized


def _map_catalog_display(links: list[str]) -> list[str]:
    result = []
    for link in links:
        name = urllib.parse.unquote(link.rsplit("#", 1)[-1])
        source = _catalog_source_name(name)
        override = _catalog_overrides().get(source)
        if override and not bool(override["enabled"]):
            continue
        if override:
            link = link.rsplit("#",1)[0] + "#" + urllib.parse.quote(_safe_profile_display_name(str(override["display_name"]),source),safe="")
        result.append(link)
    return result


def _subscription_display_name(name: str) -> str:
    """Keep the expensive LTE route explicit in every client UI."""
    value = str(name or "")
    if BEST_BYPASS_NAME in value:
        return BEST_BYPASS_NAME
    if "Обход глушилок" in value:
        number_match = re.search(r"#\s*([1-9][0-9]*)", value)
        number = number_match.group(1) if number_match else "1"
        return f"\U0001f1ea\U0001f1fa Обход глушилок #{number}"
    value = re.sub(r"\s*⚡\s*", " ", value).strip()
    if any(country in value for country in ("Финляндия", "Швеция", "Эстония", "Нидерланды", "Албания", "Германия")):
        value = re.sub(r"\s*#\s*1\s*$", "", value).strip()
    if "Финляндия" in value:
        return _safe_profile_display_name(value, value)
    return value


def _apply_subscription_catalog(links: Iterable[str]) -> list[str]:
    overrides = _catalog_overrides()
    result: list[tuple[tuple[int, int, str], str]] = []
    for link in links:
        endpoint = (urllib.parse.urlsplit(link).hostname or "").lower()
        if endpoint in RETIRED_GERMANY_ENDPOINTS or endpoint in {"fin.arccnet.space", "151.241.137.174"}:
            continue
        if urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("path") == ["/api-fin"]:
            continue
        if not _allowed_customer_transport(link):
            continue
        if "#" not in link:
            result.append((_subscription_link_order(link), link))
            continue
        raw_name = urllib.parse.unquote(link.rsplit("#", 1)[-1])
        source_name = _catalog_source_name(raw_name)
        if "Финляндия" in raw_name or "Finland" in raw_name:
            continue
        normalized_link = urllib.parse.unquote(link).lower()
        endpoint = (urllib.parse.urlsplit(link).hostname or "").lower()
        if endpoint == "fin.arccnet.space" and urllib.parse.parse_qs(
            urllib.parse.urlsplit(link).query
        ).get("pbk", [""])[0] != FINLAND_REALITY_PUBLIC_KEY:
            continue
        if (
            "cdn-fi.arccnet.space" in normalized_link
            or "195.226.92.37" in normalized_link
        ):
            continue
        # Explicitly retired regions must not leak back from stale Remnawave
        # Hosts. Unknown hosts remain deliverable for forward-compatible node
        # additions and appear after the managed product-policy rows.
        manual_alias = source_name in {_subscription_source_name(label) for label in TEMPORARY_LOCATION_ALIAS_NAMES}
        if (not manual_alias and any(marker in raw_name for marker in (
            "Германия", "Germany",
            "Канада", "Canada", "Франция", "France", "Албания", "Albania",
            "Нидерланды", "Netherlands",
        ))) or endpoint in RETIRED_NETHERLANDS_ENDPOINTS:
            continue
        override = overrides.get(source_name)
        if override and not bool(override["enabled"]):
            continue
        display_name = _safe_profile_display_name(str(override["display_name"]), source_name) if override else _subscription_display_name(raw_name)
        order = _subscription_link_order(link)
        if override:
            order = (int(override["sort_order"]), order[1], display_name)
        mapped = link.rsplit("#", 1)[0] + "#" + urllib.parse.quote(display_name, safe="")
        result.append((order, mapped))
    return [link for _, link in sorted(result, key=lambda item: item[0])]


def _expand_lte_profile_links(links: list[str]) -> list[str]:
    """Expose five stable bypass choices over the reviewed x1 CDN routes."""
    main = [link for link in links if not _is_lte_subscription_link(link)]
    lte = [link for link in links if _is_lte_subscription_link(link)]
    by_host: Dict[str, str] = {}
    for link in lte:
        host = (urllib.parse.urlsplit(link).hostname or "").lower()
        path = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("path", [""])[0]
        if host in BYPASS_CDN_HOST_PRIORITY and (host not in by_host or path == "/api-fin"):
            by_host[host] = link
    sources = [by_host[host] for host in BYPASS_CDN_HOST_PRIORITY if host in by_host]
    if not sources:
        return main
    expanded = []
    for index in range(8):
        source = sources[index % len(sources)].rsplit("#", 1)[0]
        label = BEST_BYPASS_DISPLAY_NAME if index == 0 else f"🇪🇺 Обход глушилок #{index + 1}"
        expanded.append(source + "#" + urllib.parse.quote(label, safe=""))
    return _map_catalog_display([*main, *expanded])


def _with_temporary_location_aliases(links: list[str]) -> list[str]:
    """Add manual display aliases without changing credentials or endpoints."""
    base = [
        link for link in links
        if _catalog_source_name(urllib.parse.unquote(link.rsplit("#", 1)[-1])) not in
        {_subscription_source_name(label) for label in TEMPORARY_LOCATION_ALIAS_NAMES}
    ]
    sources: dict[str, str] = {}
    for link in base:
        if urllib.parse.urlsplit(link).scheme.lower() != "vless":
            continue
        name = urllib.parse.unquote(link.rsplit("#", 1)[-1]) if "#" in link else ""
        name = _catalog_source_name(name)
        if _is_lte_subscription_link(link) or "Ютуб без рекламы" in name or name in SWEDEN_SPECIAL_NAMES:
            continue
        for country in ("Швеция", "Эстония"):
            if country in name and country not in sources:
                sources[country] = link.rsplit("#", 1)[0]
    aliases = [
        sources[source] + "#" + urllib.parse.quote(label, safe="")
        for label, source in TEMPORARY_LOCATION_ALIASES
        if source in sources
    ]
    return _map_catalog_display([*base, *aliases])


def _subscription_link_order(link: str) -> tuple[int, int, str]:
    """Stable customer-facing order shared by native and fallback catalogs."""
    name = urllib.parse.unquote(link.rsplit("#", 1)[-1]) if "#" in link else link
    override = _catalog_overrides().get(_catalog_source_name(name))
    if override:
        return (int(override["sort_order"]), 1, name)
    number_match = re.search(r"#\s*([1-9][0-9]*)", name)
    protocol_order = int(number_match.group(1)) if number_match else (
        1 if urllib.parse.urlsplit(link).scheme.lower() == "vless" else 99
    )
    if _catalog_source_name(name) == SWEDEN_AI_NAME:
        country_order = 24
    elif _catalog_source_name(name) == SWEDEN_GAMES_NAME:
        country_order = 25
    elif "Ютуб без рекламы" in name:
        country_order = 5
    elif "Швеция" in name and not _is_lte_subscription_link(link):
        country_order = 6
    elif "Эстония" in name:
        country_order = 10
    elif "Албания" in name:
        country_order = 17
    elif "Германия" in name:
        country_order = 20
    elif name == "🇵🇱 Польша":
        country_order = 21
    elif name == "🇳🇱 Нидерланды":
        country_order = 22
    elif name == "🇫🇮 Финляндия":
        country_order = 23
    elif name == "🇸🇪 Швеция":
        country_order = 24
    elif "Нидерланды" in name:
        country_order = 15
    elif "Канада" in name or "Франция" in name:
        country_order = 40
    elif "Польша" in name:
        country_order = 50
    elif BEST_BYPASS_NAME in name or "Обход глушилок" in name or "LTE" in name:
        country_order = 90
    else:
        country_order = 60
    return country_order, protocol_order, name


def _normalize_customer_profile_label(link: str) -> str:
    """Apply a consistent flag and protocol number without changing transport data."""
    if "#" not in link:
        return link
    payload, encoded_name = link.rsplit("#", 1)
    name = urllib.parse.unquote(encoded_name)
    if _subscription_source_name(name) in SWEDEN_SPECIAL_NAMES:
        return payload + "#" + urllib.parse.quote(_safe_profile_display_name(name, name), safe="")
    if "Ютуб без рекламы" in name or BEST_BYPASS_NAME in name or "Обход глушилок" in name:
        return link
    name = name.replace("Франция", "Канада")
    countries = (
        ("Швеция", "🇸🇪"),
        ("Финляндия", "🇫🇮"),
        ("Нидерланды", "🇳🇱"),
        ("Эстония", "🇪🇪"),
        ("Албания", "🇦🇱"),
        ("Германия", "🇩🇪"),
        ("Канада", "🇨🇦"),
    )
    for country, flag in countries:
        if country not in name:
            continue
        if "(Резерв)" in name:
            label = f"{flag} {country} (Резерв)"
        else:
            scheme = urllib.parse.urlsplit(link).scheme.lower()
            is_hysteria = scheme in {"hysteria", "hysteria2", "hy2"}
            label = f"{flag} {country} #2" if is_hysteria else f"{flag} {country}"
        return payload + "#" + urllib.parse.quote(label, safe="")
    return link


def _with_youtube_without_ads_alias(links: list[str]) -> list[str]:
    """Expose the Germany-to-Moscow YouTube route without weighting it twice."""
    if any("Ютуб без рекламы" in urllib.parse.unquote(item.rsplit("#", 1)[-1]) for item in links):
        return links
    source = next((
        item for item in sorted(links, key=lambda link: next((index for index, country in
            enumerate(("Швеция", "Германия", "Эстония")) if country in urllib.parse.unquote(link.rsplit("#", 1)[-1])), 99))
        if urllib.parse.urlsplit(item).scheme.lower() == "vless"
        and _catalog_source_name(urllib.parse.unquote(item.rsplit("#",1)[-1])) not in SWEDEN_SPECIAL_NAMES
        and any(country in urllib.parse.unquote(item.rsplit("#", 1)[-1]) for country in ("Швеция", "Германия", "Эстония"))
    ), None)
    if not source:
        return links
    payload = source.rsplit("#", 1)[0]
    alias = payload + "#" + urllib.parse.quote("🇷🇺 Ютуб без рекламы", safe="")
    return [*links, alias]


# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)


class PrivateRequestHandler(WSGIRequestHandler):
    """Keep bearer URLs, query strings and device identifiers out of access logs."""

    def log_request(self, code="-", size="-"):
        # nginx records response timings and byte counts. Never log the raw URL.
        self.log("info", "%s status=%s", self.command, code)


@app.before_request
def _time_subscription():
    if request.endpoint in {"subscription", "subscription_clean"}:
        g.subscription_started = time.monotonic()


@app.after_request
def _record_subscription(response):
    start = getattr(g, "subscription_started", None)
    if start is not None:
        outcome = getattr(g, "subscription_outcome", None)
        if not outcome:
            outcome = "headers" if request.method == "HEAD" else "unavailable"
        if (request.method == "GET" and response.status_code == 200
                and outcome in {"remnawave", "legacy"} and response.is_json
                and (response.content_length or 0) >= 8192
                and "Content-Encoding" not in response.headers):
            response.vary.add("Accept-Encoding")
            accepted = request.accept_encodings
            if accepted["gzip"] > 0 and accepted["gzip"] >= accepted["identity"]:
                response.set_data(gzip.compress(response.get_data(), compresslevel=4, mtime=0))
                response.headers["Content-Encoding"] = "gzip"
        logger.info(
            "subscription_result client=%s outcome=%s status=%d bytes=%d elapsed_ms=%d",
            _detect_client_family(request.user_agent.string), outcome,
            response.status_code, response.content_length or 0,
            round((time.monotonic() - start) * 1000),
        )
    return response

SERVER_CACHE_TTL_SECONDS = 300
CLIENT_CONFIG_CACHE_TTL_SECONDS = 180
REMNAWAVE_NATIVE_URL_CACHE_TTL_SECONDS = 300
REMNAWAVE_NATIVE_BODY_CACHE_TTL_SECONDS = 45
MAX_CACHE_ITEMS = 2048
SUBSCRIPTION_RATE_LIMIT_WINDOW_SECONDS = 60
SUBSCRIPTION_RATE_LIMIT_PER_TOKEN = 12
SUBSCRIPTION_RATE_LIMIT_PER_IP = 120
# VPN-клиенты обновляют подписку раз в час; на сервере можно переопределить
# PROFILE_UPDATE_INTERVAL_HOURS через config.py без изменения кода.
PROFILE_UPDATE_INTERVAL_HOURS = int(getattr(config, "PROFILE_UPDATE_INTERVAL_HOURS", 1))
# Happ only accepts subscription-wide automatic server selection for registered
# providers.  The public eight-character provider id is configured separately
# from the code, while the behaviour itself stays enabled by default.
NODE_METRICS_TOKEN = str(getattr(config, "NODE_METRICS_TOKEN", ""))
NODE_INVENTORY = {
    "45.141.202.248": {"provider": "RoyaleHosting", "location": "Нидерланды"},
    "89.248.65.203": {"provider": "RoyaleHosting", "location": "Нидерланды"},
    "89.248.65.242": {"provider": "RoyaleHosting", "location": "Нидерланды"},
    "217.60.190.2": {"provider": "Turtle Ground", "location": "Германия"},
    "88.216.62.135": {"provider": "Cherry Servers", "location": "Литва"},
    "136.148.220.228": {"provider": "HostUp", "location": "Швеция"},
    "87.121.47.203": {"provider": "1chost", "location": "Германия"},
    "193.233.82.42": {"provider": "dhost", "location": "Нидерланды", "monthly_cost_rub": 300, "capacity_mbps": 1000},
    "87.251.19.197": {"provider": "1chost", "location": "Эстония"},
    "85.198.101.79": {"provider": "Beget", "location": "Москва"},  # Historical metrics only.
    "95.182.120.237": {"provider": "Highserver", "location": "Москва", "monthly_cost_rub": 250},
}
XUI_CONFIG_FETCH_TIMEOUT_SECONDS = 7
ASYNC_EXECUTOR_RESULT_TIMEOUT_SECONDS = 12
RATE_LIMITER_MAX_KEYS = 10000
VALID_SUBSCRIPTION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
# Брендинг можно переопределить в config.py; по умолчанию — текущие значения ArcVPN.
PROFILE_TITLE = "ArcVPN"
PROFILE_TITLE_BASE64 = base64.b64encode(PROFILE_TITLE.encode("utf-8")).decode("ascii")
SUBSCRIPTION_TIPS = (
    "Лимит ГБ расходуется только в режиме обхода.\n"
    "Если VPN не работает, нажмите «Обновить подписку»."
)
SUPPORT_URL = getattr(config, "SUPPORT_URL", "https://t.me/Turan11627")
PROFILE_WEB_PAGE_URL = getattr(config, "PROFILE_WEB_PAGE_URL", "https://t.me/arcvpn1")

# --- Telegram Mini App ---------------------------------------------------------
# Собранный Svelte+Vite фронтенд лежит в webapp_dist/ (коммитится в репо, чтобы
# деплой на сервер был обычным git pull — Node на сервере не нужен).
WEBAPP_DIST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp_dist")
ADMIN_WEBAPP_DIST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "admin_webapp_dist")
PARTNER_WEBAPP_DIST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "partner_webapp_dist")
BOT_TOKEN = getattr(config, "BOT_TOKEN", "")
ADMIN_CONSOLE_PASSWORD = os.getenv("ADMIN_CONSOLE_PASSWORD", "")
ADMIN_CONSOLE_COOKIE = "arcvpn_admin"
ADMIN_CONSOLE_SESSION_SECONDS = 30 * 24 * 60 * 60
# Возраст initData, после которого считаем её протухшей (сек). Mini App
# переоткрывают часто, сутки — безопасный дефолт.
WEBAPP_INITDATA_MAX_AGE = getattr(config, "WEBAPP_INITDATA_MAX_AGE", 24 * 60 * 60)
SMTP_HOST = os.getenv("SMTP_HOST", getattr(config, "SMTP_HOST", ""))
SMTP_PORT = int(os.getenv("SMTP_PORT", getattr(config, "SMTP_PORT", 587)) or 587)
SMTP_USERNAME = os.getenv("SMTP_USERNAME", getattr(config, "SMTP_USERNAME", ""))
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", getattr(config, "SMTP_PASSWORD", ""))
SMTP_FROM = os.getenv("SMTP_FROM", getattr(config, "SMTP_FROM", SMTP_USERNAME or ""))
SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", str(getattr(config, "SMTP_USE_TLS", True))).lower() not in {"0", "false", "no"}
WEB_SESSION_COOKIE = "arcvpn_session"
LEGAL_LAST_UPDATED = "10 сентября 2026"
LEGAL_OPERATOR_NAME = os.getenv("LEGAL_OPERATOR_NAME", getattr(config, "LEGAL_OPERATOR_NAME", "[УКАЖИТЕ ФИО ИЛИ НАЗВАНИЕ]"))
LEGAL_OPERATOR_INN = os.getenv("LEGAL_OPERATOR_INN", getattr(config, "LEGAL_OPERATOR_INN", "[УКАЖИТЕ ИНН]"))
LEGAL_OPERATOR_REGISTRATION = os.getenv("LEGAL_OPERATOR_REGISTRATION", getattr(config, "LEGAL_OPERATOR_REGISTRATION", "[УКАЖИТЕ ОГРНИП/ОГРН]"))
LEGAL_OPERATOR_ADDRESS = os.getenv("LEGAL_OPERATOR_ADDRESS", getattr(config, "LEGAL_OPERATOR_ADDRESS", "[УКАЖИТЕ АДРЕС]"))
LEGAL_CONTACT_EMAIL = os.getenv("LEGAL_CONTACT_EMAIL", getattr(config, "LEGAL_CONTACT_EMAIL", "[УКАЖИТЕ EMAIL]"))

LOCAL_AND_RESERVED_CIDRS = [
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "224.0.0.0/4",
    "255.255.255.255/32",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
]

M3T_DIRECT_RULES = load_m3t_rules()


def _build_happ_routing_profile() -> Dict[str, Any]:
    mode = (SPLIT_TUNNELING_MODE or "speed").strip().lower()
    use_remote_doh = mode == "compatibility"
    direct_ip_rules = list(dict.fromkeys([*SPLIT_TUNNELING_DIRECT_IP, *LOCAL_AND_RESERVED_CIDRS]))

    profile: Dict[str, Any] = {
        "Name": "ArcVPN - Smart Route",
        "GlobalProxy": True,
        "RemoteDNSType": "DoH" if use_remote_doh else "System",
        "DomesticDNSType": "System",
        "DirectSites": list(SPLIT_TUNNELING_DIRECT_SITES),
        "DirectIp": direct_ip_rules,
        "ProxySites": list(dict.fromkeys([*TIKTOK_PROXY_SITES, *TELEGRAM_PROXY_SITES])),
        "ProxyIp": [],
        "BlockSites": [],
        "BlockIp": [],
        "DomainStrategy": "IPIfNonMatch" if mode == "speed" else "AsIs",
        "FakeDNS": False,
    }

    if use_remote_doh:
        profile["RemoteDNSDomain"] = SPLIT_TUNNELING_REMOTE_DNS_DOMAIN
        profile["RemoteDNSIP"] = SPLIT_TUNNELING_REMOTE_DNS_IP

    return profile


HAPP_ROUTING_PROFILE = _build_happ_routing_profile()


@dataclass(frozen=True)
class ActiveKeyRecord:
    id: int
    server_id: int
    panel_email: str
    expires_at: str
    traffic_limit: int
    traffic_used: int
    tariff_name: str
    telegram_id: int
    sub_id: Optional[str] = None
    client_uuid: Optional[str] = None

    @property
    def traffic_exhausted(self) -> bool:
        return self.traffic_limit > 0 and self.traffic_used >= self.traffic_limit

    @property
    def has_available_traffic(self) -> bool:
        return not self.traffic_exhausted

    @property
    def expires_at_unix(self) -> int:
        parsed = _parse_db_datetime(self.expires_at)
        return int(parsed.timestamp()) if parsed else 0


@dataclass(frozen=True)
class ServerRecord:
    id: int
    name: str
    host: str
    port: int
    protocol: str
    web_base_path: str
    login: str
    password: str

    def to_panel_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "host": self.host,
            "port": self.port,
            "protocol": self.protocol,
            "web_base_path": self.web_base_path,
            "login": self.login,
            "password": self.password,
        }


def _subscription_announce_base64(key: Optional[ActiveKeyRecord] = None) -> str:
    """The announcement and the purchase flow use the same live reward settings."""
    try:
        trial, purchase = get_referral_bonus_days()
    except sqlite3.Error:
        # Keep the subscription usable if the optional reward lookup fails.
        trial, purchase = 0, 0
    offers = []
    if trial:
        offers.append(f"За первое подключение друга вы получите +{referral_days(trial)}.")
    if purchase:
        subject = "его первую оплату" if trial else "первую оплату друга"
        offers.append(f"За {subject} — по {referral_days(purchase)} каждому.")
    text = SUBSCRIPTION_TIPS
    if offers:
        text += "\n\n🎁 " + "\n".join(offers)
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


@dataclass(frozen=True)
class PreparedSubscription:
    body: str
    content_type: str
    userinfo_header: str
    routing_link: Optional[str] = None
    announce_base64: str = field(default_factory=_subscription_announce_base64)


@dataclass(frozen=True)
class SubscriptionSourceResolution:
    """Final ArcVPN response plus the authority used to obtain share links."""

    prepared: PreparedSubscription
    source: str
    fallback_reason: Optional[str] = None


class SubscriptionSourceMetrics:
    """Process-local aggregate telemetry; never stores user identifiers or URLs."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._native_success = 0
        self._legacy_fallback = 0
        self._fallback_reasons: Dict[str, int] = defaultdict(int)
        self._last_native_success_at: Optional[str] = None
        self._last_fallback_at: Optional[str] = None

    def record(self, source: str, fallback_reason: Optional[str] = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if source == "remnawave":
                self._native_success += 1
                self._last_native_success_at = now
                return
            self._legacy_fallback += 1
            reason = fallback_reason or "unknown"
            self._fallback_reasons[reason] += 1
            self._last_fallback_at = now

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "native_success": self._native_success,
                "legacy_fallback": self._legacy_fallback,
                "fallback_reasons": dict(sorted(self._fallback_reasons.items())),
                "last_native_success_at": self._last_native_success_at,
                "last_fallback_at": self._last_fallback_at,
            }


SUBSCRIPTION_SOURCE_METRICS = SubscriptionSourceMetrics()


class TTLCache:
    """Простой потокобезопасный TTL-кэш для данных подписок."""

    def __init__(self, ttl_seconds: int, max_items: int):
        self._ttl_seconds = ttl_seconds
        self._max_items = max_items
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.RLock()

    def _purge_expired_locked(self, now: float) -> None:
        expired_keys = [
            key for key, (expires_at, _) in self._store.items()
            if expires_at <= now
        ]
        for key in expired_keys:
            self._store.pop(key, None)

    def get(self, key: str) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            expires_at, value = item
            if expires_at <= now:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return value

    def set(self, key: str, value: Any) -> None:
        now = time.monotonic()
        with self._lock:
            self._purge_expired_locked(now)
            if key in self._store:
                self._store.pop(key, None)
            elif len(self._store) >= self._max_items:
                self._store.popitem(last=False)
            self._store[key] = (now + self._ttl_seconds, value)


class SlidingWindowRateLimiter:
    """Ограничивает частоту обновления подписки по токену и IP."""

    def __init__(self, limit: int, window_seconds: int, max_keys: int = RATE_LIMITER_MAX_KEYS):
        self._limit = limit
        self._window_seconds = window_seconds
        self._max_keys = max_keys
        self._events: OrderedDict[str, Deque[float]] = OrderedDict()
        self._lock = threading.RLock()

    def _cleanup_locked(self, now: float) -> None:
        cutoff = now - self._window_seconds
        while self._events:
            oldest_key, bucket = next(iter(self._events.items()))
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if bucket:
                break
            self._events.pop(oldest_key, None)

        # При аномально большом количестве уникальных ключей удерживаем память bounded.
        while len(self._events) > self._max_keys:
            self._events.popitem(last=False)

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            self._cleanup_locked(now)
            bucket = self._events.get(key)
            if bucket is None:
                bucket = deque()
                self._events[key] = bucket
            else:
                self._events.move_to_end(key)
            while bucket and bucket[0] <= now - self._window_seconds:
                bucket.popleft()
            if len(bucket) >= self._limit:
                retry_after = max(1, int(self._window_seconds - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
            if len(self._events) > self._max_keys:
                self._events.popitem(last=False)
            return True, 0


class AsyncExecutor:
    """Один общий asyncio loop в фоне вместо создания loop на каждый запрос."""

    def __init__(self):
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        loop.run_forever()

    def _ensure_started(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._ready.clear()
                self._thread = threading.Thread(
                    target=self._run_loop,
                    name="subscription-api-loop",
                    daemon=True,
                )
                self._thread.start()
        self._ready.wait()
        if self._loop is None:
            raise RuntimeError("Async loop was not initialized")
        return self._loop

    def run(self, coro: Coroutine[Any, Any, Any], timeout: Optional[float] = None) -> Any:
        loop = self._ensure_started()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout or ASYNC_EXECUTOR_RESULT_TIMEOUT_SECONDS)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise TimeoutError("Subscription generation timed out")


SERVER_CACHE = TTLCache(SERVER_CACHE_TTL_SECONDS, 256)
CLIENT_CONFIG_CACHE = TTLCache(CLIENT_CONFIG_CACHE_TTL_SECONDS, MAX_CACHE_ITEMS)
REMNAWAVE_NATIVE_URL_CACHE = TTLCache(REMNAWAVE_NATIVE_URL_CACHE_TTL_SECONDS, MAX_CACHE_ITEMS)
REMNAWAVE_NATIVE_BODY_CACHE = TTLCache(REMNAWAVE_NATIVE_BODY_CACHE_TTL_SECONDS, MAX_CACHE_ITEMS)
TOKEN_RATE_LIMITER = SlidingWindowRateLimiter(
    SUBSCRIPTION_RATE_LIMIT_PER_TOKEN,
    SUBSCRIPTION_RATE_LIMIT_WINDOW_SECONDS,
)
IP_RATE_LIMITER = SlidingWindowRateLimiter(
    SUBSCRIPTION_RATE_LIMIT_PER_IP,
    SUBSCRIPTION_RATE_LIMIT_WINDOW_SECONDS,
)
ASYNC_EXECUTOR = AsyncExecutor()
SERVER_FETCH_LOCKS: Dict[int, asyncio.Lock] = {}
SERVER_FETCH_LOCKS_GUARD = threading.Lock()


def _parse_db_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    normalized = str(value).strip().replace("Z", "+00:00").replace(" ", "T")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _mask_token(token: str) -> str:
    if len(token) <= 8:
        return "***"
    return f"{token[:4]}...{token[-4:]}"


def _mask_email(email: str) -> str:
    if "@" not in email:
        return _mask_token(email)
    local_part, _, domain = email.partition("@")
    if len(local_part) <= 2:
        return f"***@{domain}"
    return f"{local_part[:2]}***@{domain}"


def _detect_client_family(user_agent: str) -> str:
    agent = user_agent.lower()
    if "incy" in agent:
        return "incy"
    if "happ" in agent:
        return "happ"
    if "hiddify" in agent:
        return "hiddify"
    if "clash" in agent or "meta" in agent:
        return "clash"
    if "sing-box" in agent or "singbox" in agent:
        return "sing-box"
    if "v2ray" in agent or "nekobox" in agent:
        return "v2ray"
    return "generic"


def _extract_client_ip() -> str:
    # ВНИМАНИЕ: доверяем X-Forwarded-For только потому, что сервис всегда стоит
    # за доверенным обратным прокси (nginx: 2053 -> 127.0.0.1:8080). Если фронт
    # изменится и сервис станет доступен напрямую — заголовок можно подделать,
    # обойдя IP-rate-limit; тогда эту логику нужно пересмотреть.
    forwarded_for = request.headers.get("X-Forwarded-For", "")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _is_valid_subscription_id(sub_id: str) -> bool:
    return bool(VALID_SUBSCRIPTION_ID_PATTERN.fullmatch(sub_id))


def _happ_subscription_target(url: str) -> str:
    """Give Happ a fresh local subscription identity without changing access."""
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query = [(key, value) for key, value in query if key != "arc-order"]
    query.append(("arc-order", "manual-v2"))
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query)))


def _happ_add_url(url: str) -> str:
    return f"happ://add/{_happ_subscription_target(url)}"


def _row_to_active_key(row: Any) -> ActiveKeyRecord:
    return ActiveKeyRecord(
        id=int(row["id"]),
        server_id=int(row["server_id"]),
        panel_email=str(row["panel_email"]),
        expires_at=str(row["expires_at"]),
        traffic_limit=int(row["traffic_limit"] or 0),
        traffic_used=int(row["traffic_used"] or 0),
        tariff_name=str(row["tariff_name"] or "Subscription"),
        telegram_id=int(row["telegram_id"]),
        sub_id=row["sub_id"],
        client_uuid=row["client_uuid"] if "client_uuid" in row.keys() else None,
    )


def _build_subscription_userinfo(key: ActiveKeyRecord) -> str:
    try:
        entitlement = get_user_entitlements(int(key.telegram_id))
    except sqlite3.OperationalError:
        # Narrow compatibility for old unit-test/pre-migration schemas.
        entitlement = {"lte_used_bytes": 0, "lte_quota_gb": 0}
    used = max(0, int(entitlement.get("lte_used_bytes") or 0))
    quota = max(0, int(entitlement.get("lte_quota_gb") or 0)) * 1024**3
    parts = [
        "upload=0",
        f"download={used}",
    ]
    parts.append(f"total={quota}")
    if key.expires_at_unix > 0:
        parts.append(f"expire={key.expires_at_unix}")
    return "; ".join(parts)


def _build_routing_link() -> Optional[str]:
    if not ENABLE_SPLIT_TUNNELING:
        return None
    routing_profile_json = json.dumps(
        HAPP_ROUTING_PROFILE,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    encoded_profile = base64.b64encode(routing_profile_json.encode("utf-8")).decode("ascii")
    return f"happ://routing/onadd/{encoded_profile}"


ROUTING_LINK = _build_routing_link()


def _build_reserve_routing_profile() -> Dict[str, Any]:
    """
    Happ routing-профиль для резервного доступа: через VPN идут только Telegram
    и платёжные домены (чтобы можно было открыть бота и оплатить продление).
    Всё остальное — напрямую.
    """
    proxy_sites = list(dict.fromkeys([*RESERVE_PROXY_SITES, *RESERVE_PAYMENT_SITES]))
    return {
        "Name": "ArcVPN - Reserve (Telegram + Pay)",
        "GlobalProxy": False,
        "RemoteDNSType": "System",
        "DomesticDNSType": "System",
        "DirectSites": [],
        "DirectIp": [],
        "ProxySites": proxy_sites,
        "ProxyIp": list(RESERVE_PROXY_IP),
        "BlockSites": [],
        "BlockIp": [],
        "DomainStrategy": "AsIs",
        "FakeDNS": False,
    }


def _build_reserve_routing_link() -> str:
    """
    Резервный routing-профиль отдаётся всегда (независимо от ENABLE_SPLIT_TUNNELING),
    т.к. Telegram-only маршрутизация — суть резервного доступа.
    """
    profile_json = json.dumps(
        _build_reserve_routing_profile(),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    encoded_profile = base64.b64encode(profile_json.encode("utf-8")).decode("ascii")
    return f"happ://routing/onadd/{encoded_profile}"


RESERVE_ROUTING_LINK = _build_reserve_routing_link()
# Срок «годности» для резервного конфига в userinfo (далеко в будущем — клиент
# не считает подписку истёкшей и продолжает опрашивать тот же /sub/<sub_id>).
RESERVE_EXPIRES_AT = "2999-01-01T00:00:00+00:00"


def _content_type_for_format(output_format: str) -> str:
    if output_format == "json":
        return "application/json; charset=utf-8"
    if output_format == "base64":
        return "application/octet-stream"
    return "text/plain; charset=utf-8"


def _prepare_headers_only_subscription(
    key: ActiveKeyRecord,
    output_format: str,
    routing_link_override: Optional[str] = None,
) -> PreparedSubscription:
    routing_link = routing_link_override if routing_link_override is not None else ROUTING_LINK
    return PreparedSubscription(
        body="",
        content_type=_content_type_for_format(output_format),
        userinfo_header=_build_subscription_userinfo(key),
        routing_link=routing_link if output_format != "json" else None,
        announce_base64=_subscription_announce_base64(key),
    )


def _normalize_output_format(raw_format: str, client_family: str) -> str:
    output_format = raw_format.strip().lower()
    if not output_format:
        # Happ and INCY understand our JSON array of full Xray profiles. The first
        # profile in that array is the real least-load auto selector; a plain
        # subscription can only contain independent share links and therefore
        # cannot expose a separate "Автовыбор" row.  Keep Hiddify on plain,
        # because it expects URI rows rather than Happ profile JSON.
        if client_family in {"happ", "incy", "generic"}:
            return "json"
        if client_family == "hiddify":
            return "plain"
        return "base64"
    output_format = output_format.partition("?")[0].partition("&")[0].strip()
    # Older Happ imports used /import's explicit format=plain redirect. A
    # plain share-link list cannot carry the composite AutoSelect profile, so
    # upgrade only Happ requests in place when that old URL refreshes.
    if client_family == "happ" and output_format == "plain":
        return "json"
    return output_format


def _build_plain_text_subscription(
    link: str,
    routing_link: Optional[str],
    userinfo_header: str,
    announce_base64: Optional[str] = None,
) -> str:
    if announce_base64 is None:
        announce_base64 = _subscription_announce_base64()
    lines = [
        f"#profile-title: base64:{PROFILE_TITLE_BASE64}",
        f"#announce: base64:{announce_base64}",
        f"#profile-update-interval: {PROFILE_UPDATE_INTERVAL_HOURS}",
        "#hide-settings: 1",
        f"#subscription-userinfo: {userinfo_header}",
        f"#support-url: {_subscription_support_url()}",
        f"#profile-web-page-url: {PROFILE_WEB_PAGE_URL}",
    ]
    # Reuse the exact header snapshot for clients that only show plain comments.
    lines.append("#")
    lines.extend(("# " + line).rstrip() for line in base64.b64decode(announce_base64).decode("utf-8").splitlines())
    lines.append("#")
    if routing_link:
        lines.append(routing_link)
    lines.append(link)
    return "\n".join(lines) + "\n"


def _uses_dns_v2(key: ActiveKeyRecord) -> bool:
    """Keep the reviewed DNS profile behind an explicit production canary gate."""
    return ARCVPN_DNS_PROFILE == "v2" or int(key.telegram_id) in ARCVPN_DNS_CANARY_TELEGRAM_IDS


def _client_dns_config(key: ActiveKeyRecord) -> Dict[str, Any]:
    if not _uses_dns_v2(key):
        return {"queryStrategy": "UseIP", "servers": ["1.1.1.1", "1.0.0.1"]}
    return {
        "queryStrategy": "UseIPv4",
        "servers": [
            {"address": "77.88.8.8", "port": 53,
             "domains": ["geosite:category-ru", "geosite:private"], "skipFallback": True},
            {"address": "https://dns.quad9.net/dns-query", "skipFallback": False},
        ],
    }


def _build_json_subscription(key: ActiveKeyRecord, link: str) -> str:
    parsed = urllib.parse.urlparse(link)
    params = urllib.parse.parse_qs(parsed.query)
    subscription_host = urllib.parse.urlparse(SUBSCRIPTION_URL).hostname or ""

    flow = params.get("flow", [""])[0] or ""
    sni = (params.get("sni", [""])[0] or parsed.hostname or "")
    pbk = (params.get("pbk", [""])[0] or "")
    sid = (params.get("sid", [""])[0] or "")
    fp = params.get("fp", ["firefox"])[0]
    spx = params.get("spx", ["/"])[0]
    network = params.get("type", ["tcp"])[0]
    http_user = "happ-http"
    http_pass = hashlib.sha256(f"happ-http-{key.id}".encode()).hexdigest()[:16]

    direct_domains = list(dict.fromkeys([
        "geosite:category-ru",
        *SPLIT_TUNNELING_DIRECT_SITES,
    ]))

    stream_settings: Dict[str, Any] = {
        "network": network,
        "security": "reality",
        "realitySettings": {
            "fingerprint": fp,
            "publicKey": pbk,
            "serverName": sni,
            "shortId": sid,
            "spiderX": spx,
        },
    }
    if network == "tcp":
        stream_settings["tcpSettings"] = {}
    elif network == "xhttp":
        stream_settings["xhttpSettings"] = {
            "host": "",
            "mode": params.get("mode", ["auto"])[0],
            "path": params.get("path", ["/"])[0],
            "scMaxConcurrentPosts": 10,
            "scMaxEachPostBytes": 1000000,
            "scMinPostsIntervalMs": 30,
        }

    payload = {
        "dns": ({**_client_dns_config(key), "tag": "dns_out"} if _uses_dns_v2(key) else {
            "hosts": {"dns.google": "8.8.8.8"},
            "queryStrategy": "IPIfNonMatch",
            "servers": [
                {
                    "address": "https://dns.google/dns-query",
                    "skipFallback": False,
                },
                {
                    "address": "77.88.8.8",
                    "domains": [
                        "geosite:category-ru",
                        "regexp:\\.ru$",
                        "regexp:\\.su$",
                        "regexp:xn--p1ai$",
                    ],
                    "port": 53,
                    "skipFallback": True,
                },
            ],
            "tag": "dns_out",
        }),
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": 10808,
                "protocol": "socks",
                "settings": {
                    "auth": "noauth",
                    "udp": True,
                    "userLevel": 8,
                },
                "sniffing": {
                    "destOverride": ["http", "tls", "quic"],
                    "enabled": True,
                },
                "tag": "socks",
            },
            {
                "listen": "127.0.0.1",
                "port": 10809,
                "protocol": "http",
                "settings": {
                    "accounts": [{"user": http_user, "pass": http_pass}],
                    "userLevel": 8,
                },
                "sniffing": {
                    "destOverride": ["http", "tls", "quic"],
                    "enabled": True,
                },
                "tag": "http",
            },
        ],
        "log": {
            "loglevel": "warning",
        },
        "meta": None,
        "outbounds": [
            {
                "protocol": "vless",
                "settings": {
                    "vnext": [
                        {
                            "address": parsed.hostname,
                            "port": parsed.port or 443,
                            "users": [
                                {
                                    "encryption": "none",
                                    "flow": flow,
                                    "id": parsed.username,
                                }
                            ],
                        }
                    ]
                },
                "streamSettings": stream_settings,
                "tag": "proxy",
            },
            {
                "protocol": "freedom",
                "settings": {
                    "domainStrategy": "UseIP",
                },
                "tag": "direct",
            },
            {
                "protocol": "blackhole",
                "tag": "block",
            },
        ],
        "policy": {
            "levels": {
                "0": {
                    "statsUserDownlink": True,
                    "statsUserUplink": True,
                },
                "8": {
                    "connIdle": 300,
                    "downlinkOnly": 1,
                    "handshake": 4,
                    "uplinkOnly": 1,
                },
            },
            "system": {
                "statsInboundDownlink": True,
                "statsInboundUplink": True,
                "statsOutboundDownlink": True,
                "statsOutboundUplink": True,
            },
        },
        "remarks": key.tariff_name,
        "routing": {
            "domainMatcher": "hybrid",
            "domainStrategy": "IPOnDemand",
            "rules": [
                _happ_tiktok_proxy_rule(),
                _happ_youtube_proxy_rule(),
                _happ_telegram_proxy_rule(),
                {
                    "ip": ["geoip:private"],
                    "outboundTag": "direct",
                    "type": "field",
                },
                {
                    "domain": ["geosite:private"],
                    "outboundTag": "direct",
                    "type": "field",
                },
                {
                    "ip": ["77.88.8.8"],
                    "outboundTag": "direct",
                    "port": 53,
                    "type": "field",
                },
                {
                    "domain": direct_domains,
                    "outboundTag": "direct",
                    "type": "field",
                },
                {"ip": list(SPLIT_TUNNELING_DIRECT_IP), "outboundTag": "direct", "type": "field"},
                {
                    "network": "tcp,udp",
                    "outboundTag": "proxy",
                    "type": "field",
                },
            ],
        },
        "stats": {},
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _json_outbound_from_share_link(link: str, tag: str) -> Optional[Dict[str, Any]]:
    """Convert an ArcVPN share link into an Xray outbound for Happ JSON arrays."""
    parsed = urllib.parse.urlparse(link)
    params = urllib.parse.parse_qs(parsed.query)
    host = parsed.hostname or ""
    port = parsed.port or 443
    credential = urllib.parse.unquote(parsed.username or "")

    if parsed.scheme == "vless":
        flow = params.get("flow", [""])[0]
        network = params.get("type", ["tcp"])[0]
        security = params.get("security", ["none"])[0]
        stream: Dict[str, Any] = {"network": network, "security": security}
        if security == "reality":
            stream["realitySettings"] = {
                "fingerprint": params.get("fp", ["firefox"])[0],
                "publicKey": params.get("pbk", [""])[0],
                "serverName": params.get("sni", [host])[0],
                "shortId": params.get("sid", [""])[0],
            }
        elif security == "tls":
            stream["tlsSettings"] = {
                "alpn": [item for item in params.get("alpn", ["h2,http/1.1"])[0].split(",") if item],
                "fingerprint": params.get("fp", ["firefox"])[0],
                "serverName": params.get("sni", [host])[0],
            }
        if network == "tcp":
            stream["tcpSettings"] = {}
        elif network == "xhttp":
            xhttp: Dict[str, Any] = {
                "host": params.get("host", [""])[0],
                "mode": params.get("mode", ["auto"])[0],
                "path": params.get("path", ["/"])[0],
            }
            extra_raw = params.get("extra", [""])[0]
            if extra_raw:
                try:
                    xhttp["extra"] = json.loads(extra_raw)
                except (TypeError, ValueError):
                    pass
            stream["xhttpSettings"] = xhttp
        return {
            "protocol": "vless",
            "settings": {"vnext": [{
                "address": host,
                "port": port,
                "users": [{"encryption": "none", "flow": flow, "id": credential}],
            }]},
            "streamSettings": stream,
            "tag": tag,
        }

    if parsed.scheme in {"hysteria2", "hy2"}:
        return {
            "protocol": "hysteria",
            "settings": {"address": host, "port": port, "version": 2},
            "streamSettings": {
                "hysteriaSettings": {"auth": credential, "version": 2},
                "network": "hysteria",
                "security": "tls",
                "tlsSettings": {
                    "alpn": ["h3"],
                    "fingerprint": "firefox",
                    "serverName": params.get("sni", [host])[0],
                },
            },
            "tag": tag,
        }
    return None


def _json_local_inbounds(key: ActiveKeyRecord) -> list[Dict[str, Any]]:
    password = hashlib.sha256(f"happ-http-{key.id}".encode()).hexdigest()[:16]
    sniffing = {"destOverride": ["http", "tls", "quic"], "enabled": True, "routeOnly": False}
    return [
        {
            # Happ/Xray JSON subscriptions use a mixed inbound first.  This is
            # also the layout generated by current 3x-ui versions and avoids
            # Happ treating a refreshed profile as a legacy link bundle.
            "listen": "127.0.0.1", "port": 10808, "protocol": "mixed",
            "settings": {"auth": "noauth", "udp": True, "userLevel": 8},
            "sniffing": sniffing, "tag": "mixed",
        },
        {
            "listen": "127.0.0.1", "port": 10809, "protocol": "http",
            "settings": {"accounts": [{"pass": password, "user": "happ-http"}], "allowTransparent": False, "userLevel": 8},
            "sniffing": sniffing, "tag": "http",
        },
    ]


def _happ_direct_rules() -> list[Dict[str, Any]]:
    """Rules that keep Russian and private services outside the VPN tunnel.

    Happ imports JSON profiles as standalone Xray configurations, therefore
    the legacy ``happ://routing`` header is not sufficient for these profiles.
    Keep explicit domain fallbacks alongside geo-assets: the fallbacks cover
    the most common Russian apps even while Happ is refreshing geo files.
    """
    if M3T_DIRECT_RULES:
        return [
            {"ip": ["geoip:private", *LOCAL_AND_RESERVED_CIDRS], "outboundTag": "direct", "type": "field"},
            *M3T_DIRECT_RULES,
        ]
    domains = list(dict.fromkeys([
        *SPLIT_TUNNELING_DIRECT_SITES,
        "regexp:\\.(ru|su)$",
        "regexp:\\.xn--p1ai$",
        "domain:yandex.net",
        "domain:yastatic.net",
        "domain:vk.com",
        "domain:vk.ru",
        "domain:ok.ru",
        "domain:mail.ru",
        "domain:mycdn.me",
        "domain:avito.ru",
        "domain:ozon.ru",
        "domain:ozone.ru",
        "domain:ozonusercontent.com",
        "domain:wildberries.ru",
        "domain:wildberries.net",
        "domain:wb.ru",
        "domain:2gis.ru",
        "domain:2gis.com",
        "domain:gosuslugi.ru",
        "domain:sberbank.ru",
        "domain:sber.ru",
        "domain:tbank.ru",
        "domain:tinkoff.ru",
        "domain:alfabank.ru",
        "domain:vtb.ru",
        "domain:mts.ru",
        "domain:megafon.ru",
        "domain:beeline.ru",
        "domain:tele2.ru",
        "domain:rutube.ru",
        "domain:kinopoisk.ru",
    ]))
    ips = list(dict.fromkeys([*SPLIT_TUNNELING_DIRECT_IP, *LOCAL_AND_RESERVED_CIDRS]))
    return [
        {"outboundTag": "direct", "protocol": ["bittorrent"], "type": "field"},
        {"domain": domains, "outboundTag": "direct", "type": "field"},
        {"ip": ips, "outboundTag": "direct", "type": "field"},
    ]


def _happ_tiktok_proxy_rule(*, outbound_tag: str | None = None, balancer_tag: str | None = None) -> Dict[str, Any]:
    """Force TikTok through VPN before geoip:ru can classify a CDN address as direct."""
    rule: Dict[str, Any] = {"domain": list(TIKTOK_PROXY_SITES), "type": "field"}
    if balancer_tag:
        rule["balancerTag"] = balancer_tag
    else:
        rule["outboundTag"] = outbound_tag or "proxy"
    return rule


YOUTUBE_PROXY_SITES = [
    "domain:youtube.com",
    "domain:youtube-nocookie.com",
    "domain:googlevideo.com",
    "domain:ytimg.com",
]


def _happ_youtube_proxy_rule(*, outbound_tag: str | None = None, balancer_tag: str | None = None) -> Dict[str, Any]:
    """Keep YouTube video CDN in the tunnel even when its IP is Russian."""
    rule: Dict[str, Any] = {"domain": list(YOUTUBE_PROXY_SITES), "type": "field"}
    if balancer_tag:
        rule["balancerTag"] = balancer_tag
    else:
        rule["outboundTag"] = outbound_tag or "proxy"
    return rule


def _happ_telegram_proxy_rule(*, outbound_tag: str | None = None, balancer_tag: str | None = None) -> Dict[str, Any]:
    """Keep Telegram on the tunnel before Russian IP-based direct rules."""
    rule: Dict[str, Any] = {"domain": list(TELEGRAM_PROXY_SITES), "type": "field"}
    if balancer_tag:
        rule["balancerTag"] = balancer_tag
    else:
        rule["outboundTag"] = outbound_tag or "proxy"
    return rule


async def _remnawave_auto_snapshot(key: ActiveKeyRecord) -> tuple[dict[str, int], Optional[str], Optional[str]]:
    """Read only the connected main-node populations and this user's activity."""
    runtime = _load_remnawave_runtime_config()
    client = RemnawaveClient({
        "panel_api_url": runtime["REMNAWAVE_PANEL_URL"],
        "panel_api_token": runtime["REMNAWAVE_API_TOKEN"],
    })
    try:
        nodes = await client.get_inbounds()
        counts = {}
        node_countries = {}
        for node in nodes:
            country = {
                "ArcVPN Germany 1chost": "de",
                "ArcVPN Estonia 1chost": "ee",
            }.get(str(node.get("name") or ""))
            if country and node.get("isConnected") and not node.get("isDisabled"):
                counts[country] = max(0, int(node.get("usersOnline") or 0))
                node_countries[str(node.get("uuid") or "")] = country
        user = await client.get_user(key.panel_email)
        traffic = (
            user.get("userTraffic") or {}
            if user and str(user.get("vlessUuid") or "") == str(key.client_uuid or "")
            else {}
        )
        return (
            counts, traffic.get("onlineAt"),
            node_countries.get(str(traffic.get("lastConnectedNodeUuid") or "")),
        )
    finally:
        await client.close()


def _select_autoselect_country(key: ActiveKeyRecord, countries: set[str]) -> str:
    """Keep a viewer on one main node until an offline refresh can rebalance."""
    counts: Optional[dict[str, int]] = None
    online_at: Optional[str] = None
    current_country: Optional[str] = None
    try:
        counts, online_at, current_country = ASYNC_EXECUTOR.run(_remnawave_auto_snapshot(key), timeout=8)
    except Exception as exc:
        logger.warning("AutoSelect telemetry unavailable: %s", type(exc).__name__)
    try:
        return choose_autoselect_country(
            key.id, countries, counts, online_at, current_country=current_country,
        )
    except Exception as exc:
        logger.warning("AutoSelect assignment unavailable: %s", type(exc).__name__)
        ordered = sorted(countries)
        return ordered[key.id % len(ordered)]


def _build_happ_json_subscription(key: ActiveKeyRecord, links_text: str) -> str:
    """Return Happ JSON with Sweden/Estonia peers and observed backups."""
    links = sorted(
        _with_temporary_location_aliases(_expand_lte_profile_links(_apply_subscription_catalog([
            item.strip() for item in links_text.splitlines()
            if item.strip()
            and _allowed_customer_transport(item.strip())
        ]))),
        key=_subscription_link_order,
    )
    regular: list[Dict[str, Any]] = []
    auto_outbounds: list[Dict[str, Any]] = []
    auto_country_outbounds: dict[str, Dict[str, Any]] = {}
    youtube_outbounds: list[Dict[str, Any]] = []
    lte_outbounds: list[Dict[str, Any]] = []
    for index, link in enumerate(links, start=1):
        name = urllib.parse.unquote(link.rsplit("#", 1)[-1]) if "#" in link else f"ArcVPN #{index}"
        canonical_name = _catalog_source_name(name)
        if canonical_name in _catalog_overrides():
            name = canonical_name
        outbound = _json_outbound_from_share_link(link, "proxy")
        if outbound is None:
            continue
        source_name = _subscription_source_name(name)
        override = _catalog_overrides().get(source_name)
        visible_individually = not override or bool(override["enabled"])
        temporary_alias = _catalog_source_name(name) in {_subscription_source_name(label) for label in TEMPORARY_LOCATION_ALIAS_NAMES}
        include_in_auto = (not override or bool(override.get("include_in_auto", 1))) and not temporary_alias and source_name not in SWEDEN_SPECIAL_NAMES
        if "Финляндия" in name and not FINLAND_BRIDGE_READY:
            include_in_auto = False
        display_name = (
            _safe_profile_display_name(str(override["display_name"]), source_name)
            if override else _subscription_display_name(name)
        )
        regular_profile = {
            "dns": _client_dns_config(key),
            "inbounds": _json_local_inbounds(key),
            "log": {"loglevel": "none"},
            "meta": None,
            "outbounds": [outbound, {"protocol": "freedom", "tag": "direct"}, {"protocol": "blackhole", "tag": "block"}],
            "remarks": display_name,
            "routing": {
                "domainMatcher": "hybrid", "domainStrategy": "IPOnDemand",
                "rules": [
                    _happ_tiktok_proxy_rule(outbound_tag="proxy"),
                    _happ_youtube_proxy_rule(outbound_tag="proxy"),
                    _happ_telegram_proxy_rule(outbound_tag="proxy"),
                    *_happ_direct_rules(),
                    {"network": "tcp,udp", "outboundTag": "proxy", "type": "field"},
                ],
            },
        }
        if _is_lte_subscription_link(link):
            # Keep explicit emergency profiles at the owner's request. They
            # consume CDN traffic whenever selected manually; AutoSelect does
            # not use them while main candidates are healthy.
            if visible_individually:
                regular.append(regular_profile)
            if include_in_auto:
                candidate = _json_outbound_from_share_link(link, f"proxy-back-{len(lte_outbounds) + 1}")
                candidate_host = ""
                if candidate is not None:
                    vnext = (candidate.get("settings") or {}).get("vnext") or []
                    candidate_host = str((vnext[0] if vnext else {}).get("address") or "").lower()
                existing_hosts = {
                    str((((item.get("settings") or {}).get("vnext") or [{}])[0]).get("address") or "").lower()
                    for item in lte_outbounds
                }
                if candidate is not None and candidate_host not in existing_hosts:
                    lte_outbounds.append(candidate)
        else:
            if visible_individually:
                regular.append(regular_profile)
            # Reserve profiles remain manually selectable but must not receive
            # routine AutoSelect traffic while primary nodes are healthy.
            if include_in_auto and "(Резерв)" not in name and "Ютуб без рекламы" not in name:
                candidate = _json_outbound_from_share_link(link, f"proxy-main-{len(auto_outbounds) + 1}")
                if candidate is not None:
                    auto_outbounds.append(candidate)
                    country = (
                        "de" if any(part in name for part in ("Германия", "Germany"))
                        else "ee" if any(part in name for part in ("Эстония", "Estonia"))
                        else "se" if "Швеция" in name
                        else None
                    )
                    if country and country not in auto_country_outbounds:
                        auto_country_outbounds[country] = candidate
    # The YouTube profile has the same ordinary main candidates as AutoSelect.
    # Unlike AutoSelect, it intentionally has no CDN fallback: selecting it must
    # never spend bypass/CDN traffic or silently move to a different path.
    youtube_outbounds = [copy.deepcopy(item) for item in auto_outbounds]
    for index, item in enumerate(youtube_outbounds, start=1):
        item["tag"] = f"proxy-youtube-{index}"

    # Sweden and Estonia are routine peers. Germany is an observed reserve;
    # the existing CDN remains the final emergency path.
    auto_failover = "ee" in auto_country_outbounds and "de" in auto_country_outbounds
    if auto_country_outbounds:
        primary_nodes = [auto_country_outbounds[country] for country in ("se", "ee")
                         if country in auto_country_outbounds]
        if not primary_nodes:
            primary_nodes = [auto_country_outbounds["de"]]
        auto_outbounds = [copy.deepcopy(item) for item in primary_nodes]
        for index, item in enumerate(auto_outbounds, 1):
            item["tag"] = f"proxy-main-{index}"
        if auto_failover:
            reserve = copy.deepcopy(auto_country_outbounds["de"])
            reserve["tag"] = "proxy-reserve-de"
            auto_outbounds.append(reserve)

    host_priority = {host: index for index, host in enumerate(BYPASS_CDN_HOST_PRIORITY)}
    lte_outbounds.sort(key=lambda item: host_priority.get(
        str(((((item.get("settings") or {}).get("vnext") or [{}])[0]).get("address")) or "").lower(),
        len(host_priority),
    ))
    for index, item in enumerate(lte_outbounds, start=1):
        item["tag"] = f"proxy-back-{index}"

    if auto_failover:
        auto_outbounds.append({
            "protocol": "loopback", "tag": "proxy-stage-2",
            "settings": {"inboundTag": "auto-reserve"},
        })

    if not auto_outbounds:
        return json.dumps(regular, ensure_ascii=False, separators=(",", ":"))
    auto_profile = {
        "burstObservatory": {
            "pingConfig": {
                "connectivity": "", "destination": ("http://sub.arccnet.space:18080/generate_204" if get_setting("cdn_connection_probe_live", "0") == "1" else "http://www.gstatic.com/generate_204"),
                "httpMethod": "GET", "interval": "10s", "sampling": 6, "timeout": "5s",
            },
            # Observe only normal nodes. CDN is an emergency fallback, not a
            # low-latency competitor in routine AutoSelect decisions.
            "subjectSelector": ["proxy-main" if "se" in auto_country_outbounds else "proxy-main-1", "proxy-reserve-de"] if auto_failover else ["proxy-main"],
        },
        "dns": _client_dns_config(key),
        "inbounds": _json_local_inbounds(key),
        "log": {"loglevel": "none"},
        "meta": None,
        "outbounds": [
            *auto_outbounds,
            *lte_outbounds,
            {"protocol": "freedom", "tag": "direct"},
            {"protocol": "blackhole", "tag": "block"},
        ],
        "remarks": "Автовыбор | Самый быстрый",
        "routing": {
            "balancers": [{
                "fallbackTag": "proxy-stage-2" if auto_failover else "proxy-back-1" if lte_outbounds else "direct",
                "selector": ["proxy-main"] if "se" in auto_country_outbounds or not auto_failover else ["proxy-main-1"],
                "strategy": {
                    # The loopback fallback re-enters routing for Germany
                    # and then CDN after all routine peers fail.
                    "settings": {
                        "baselines": ["1s"],
                        "expected": len(primary_nodes) if auto_country_outbounds else 1,
                        "maxRTT": "3s",
                        "tolerance": 0.2,
                    },
                    "type": "leastLoad",
                },
                "tag": "balancer_main",
            }] + ([{
                "fallbackTag": "proxy-back-1" if lte_outbounds else "direct",
                "selector": ["proxy-reserve-de"],
                "strategy": {
                    "settings": {"baselines": ["1s"], "expected": 1,
                                 "maxRTT": "3s", "tolerance": 0.2},
                    "type": "leastLoad",
                },
                "tag": "balancer_reserve",
            }] if auto_failover else []),
            "domainMatcher": "hybrid", "domainStrategy": "IPOnDemand",
            "rules": ([{
                "inboundTag": ["auto-reserve"], "network": "tcp,udp",
                "balancerTag": "balancer_reserve", "type": "field",
            }] if auto_failover else []) + [
                _happ_tiktok_proxy_rule(balancer_tag="balancer_main"),
                _happ_youtube_proxy_rule(balancer_tag="balancer_main"),
                _happ_telegram_proxy_rule(balancer_tag="balancer_main"),
                *_happ_direct_rules(),
                {"balancerTag": "balancer_main", "network": "tcp,udp", "type": "field"},
            ],
        },
    }
    lte_profiles = [
        profile for profile in regular
        if BEST_BYPASS_NAME in str(profile.get("remarks") or "")
        or "Обход глушилок" in str(profile.get("remarks") or "")
    ]
    normal_profiles = [profile for profile in regular if profile not in lte_profiles]

    def visible_country(country: str) -> list[Dict[str, Any]]:
        aliases = {
            "Польша": ("Польша", "Poland"),
            "Нидерланды": ("Нидерланды", "Netherlands"),
            "Финляндия": ("Финляндия", "Finland"),
            "Швеция": ("Швеция", "Sweden"),
            "Эстония": ("Эстония", "Estonia"),
            "Германия": ("Германия", "Germany"),
        }[country]
        candidates = [
            profile for profile in normal_profiles
            if any(alias in _catalog_source_name(str(profile.get("remarks") or "")) for alias in aliases)
            and "Ютуб без рекламы" not in str(profile.get("remarks") or "")
            and _catalog_source_name(str(profile.get("remarks") or "")) not in SWEDEN_SPECIAL_NAMES
        ]
        protocol_rank = {"vless": 0, "hysteria": 1}
        return sorted(
            candidates,
            key=lambda profile: protocol_rank.get(
                str((profile.get("outbounds") or [{}])[0].get("protocol") or ""), 9
            ),
        )

    youtube_profiles = []
    if youtube_outbounds:
        youtube_profile = {
            "burstObservatory": {
                "pingConfig": {
                    "connectivity": "", "destination": ("http://sub.arccnet.space:18080/generate_204" if get_setting("cdn_connection_probe_live", "0") == "1" else "http://www.gstatic.com/generate_204"),
                    "httpMethod": "GET", "interval": "10s", "sampling": 6, "timeout": "5s",
                },
                "subjectSelector": ["proxy-youtube"],
            },
            "dns": _client_dns_config(key),
            "inbounds": _json_local_inbounds(key),
            "log": {"loglevel": "none"},
            "meta": None,
            "outbounds": [
                *youtube_outbounds,
                {"protocol": "freedom", "tag": "direct"},
                {"protocol": "blackhole", "tag": "block"},
            ],
            "remarks": "\U0001f1f7\U0001f1fa Ютуб без рекламы",
            "routing": {
                "balancers": [{
                    "selector": ["proxy-youtube"],
                    "strategy": {
                        "settings": {"baselines": ["1s"], "expected": 1, "maxRTT": "3s"},
                        "type": "leastLoad",
                    },
                    "tag": "balancer_youtube",
                }],
                "domainMatcher": "hybrid", "domainStrategy": "IPOnDemand",
                "rules": [
                    _happ_tiktok_proxy_rule(balancer_tag="balancer_youtube"),
                    _happ_youtube_proxy_rule(balancer_tag="balancer_youtube"),
                    _happ_telegram_proxy_rule(balancer_tag="balancer_youtube"),
                    *_happ_direct_rules(),
                    {"balancerTag": "balancer_youtube", "network": "tcp,udp", "type": "field"},
                ],
            },
        }
        youtube_profiles.append(youtube_profile)
    visible_main = [
        *youtube_profiles,
        *visible_country("Швеция"),
        *visible_country("Эстония"),
        *visible_country("Германия"),
        *visible_country("Польша"),
        *visible_country("Нидерланды"),
        *[p for special in SWEDEN_SPECIAL_NAMES for p in normal_profiles
          if _catalog_source_name(str(p.get("remarks") or "")) == special],
    ]
    if _catalog_overrides():
        visible_main.sort(key=lambda profile: _subscription_inbound_order(_catalog_source_name(str(profile.get("remarks") or ""))))
    fallback_lte_profiles = []
    if lte_outbounds:
        for index in range(8):
            profile = copy.deepcopy(auto_profile)
            profile["remarks"] = (
                BEST_BYPASS_DISPLAY_NAME if index == 0 else f"🇪🇺 Обход глушилок #{index + 1}"
            )
            fallback_lte_profiles.append(profile)
    from monitoring.subscription_balancers import apply as apply_balancers
    try:
        balancer_policy = json.loads(get_setting("subscription_balancers_live", "[]") or "[]")
    except (ValueError, sqlite3.Error):
        balancer_policy = []
    member_addresses = {}
    for country, outbound in auto_country_outbounds.items():
        peers = (outbound.get("settings") or {}).get("vnext") or []
        if country in {"se", "ee"} and peers:
            member_addresses[country] = {str(peers[0].get("address") or "").lower()}
    rendered_profiles = apply_balancers([auto_profile, *visible_main, *fallback_lte_profiles], balancer_policy, member_addresses, key.telegram_id)
    # Owner's client order: Auto, YouTube, then manual locations and bypasses.
    for profile in rendered_profiles:
        if _subscription_source_name(profile.get("remarks", "")) == "Швеция":
            profile["remarks"] = "🇸🇪 Швеция"
        if _subscription_source_name(profile.get("remarks", "")) == "Эстония":
            profile["remarks"] = "🇪🇪 Эстония"
    youtube_profiles = [profile for profile in rendered_profiles
                        if _subscription_source_name(profile.get("remarks", "")) == "Ютуб без рекламы"]
    if youtube_profiles:
        rendered_profiles = [profile for profile in rendered_profiles if profile not in youtube_profiles]
        rendered_profiles[1:1] = youtube_profiles
    if get_setting("cdn_ordered_fallbacks_live", "0") == "1":
        from monitoring.cdn_fallbacks import apply as apply_cdn_fallbacks
        reserve_names = [item['name'] for item in balancer_policy
                         if item.get('id') in {'bypass-4', 'bypass-5', 'bypass-6', 'bypass-7', 'bypass-8'}]
        rendered_profiles = apply_cdn_fallbacks(rendered_profiles, reserve_names)
    from monitoring.lithuania_canary import load as load_lt_canary, apply as apply_lt_canary
    lt_canary = load_lt_canary(key.telegram_id)
    if lt_canary:
        rendered_profiles = apply_lt_canary(rendered_profiles, lt_canary)
    from monitoring.auto_cdn_reserve import apply as apply_auto_cdn_reserve
    rendered_profiles = apply_auto_cdn_reserve(rendered_profiles)
    from monitoring.royale_owner import apply as apply_royale, delivery_state as load_royale
    rendered_profiles = apply_royale(rendered_profiles, load_royale(key.telegram_id), YOUTUBE_PROXY_SITES)
    from monitoring.owner_shorts_canary import apply as apply_shorts_canary
    rendered_profiles = apply_shorts_canary(rendered_profiles, key.telegram_id)
    from monitoring.owner_reality_ab import apply as apply_reality_ab
    rendered_profiles = apply_reality_ab(rendered_profiles, key.telegram_id)
    from monitoring.owner_xhttp_trial import apply as apply_xhttp_trial
    rendered_profiles = apply_xhttp_trial(rendered_profiles, key.telegram_id, _json_outbound_from_share_link)
    from monitoring.lithuania_evacuation import apply as evacuate_lithuania
    rendered_profiles = evacuate_lithuania(rendered_profiles, load_royale(key.telegram_id))
    from monitoring.restored_peers import apply as apply_restored_peers
    rendered_profiles = apply_restored_peers(rendered_profiles)
    if not M3T_DIRECT_RULES:
        from monitoring.owner_m3t_routing import apply as apply_m3t_routing
        rendered_profiles = apply_m3t_routing(rendered_profiles, key.telegram_id)
    from monitoring.owner_reality_fingerprints import apply as apply_fingerprint_trial
    rendered_profiles = apply_fingerprint_trial(rendered_profiles, key.telegram_id)
    from monitoring.cdn_priority import apply as prioritize_cdn
    rendered_profiles = prioritize_cdn(rendered_profiles)
    from monitoring.cdn_flush import apply as apply_cdn_flush
    rendered_profiles = apply_cdn_flush(rendered_profiles)
    from monitoring import finland_owner
    rendered_profiles = finland_owner.apply(
        rendered_profiles, finland_owner.load(key.telegram_id, getattr(key, "client_uuid", None)))
    return json.dumps(
        rendered_profiles,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _prepare_subscription(
    key: ActiveKeyRecord,
    link: str,
    output_format: str,
    routing_link_override: Optional[str] = None,
) -> PreparedSubscription:
    routing_link = routing_link_override if routing_link_override is not None else ROUTING_LINK
    userinfo_header = _build_subscription_userinfo(key)
    announce_base64 = _subscription_announce_base64(key)
    visible_links = sorted(
        _with_temporary_location_aliases(_expand_lte_profile_links(_apply_subscription_catalog(
            item for item in link.splitlines() if item.strip()
        ))),
        key=_subscription_link_order,
    )
    try:
        entitlements = get_user_entitlements(key.telegram_id)
    except sqlite3.OperationalError:
        # Minimal legacy/test schemas do not carry commercial LTE counters.
        entitlements = {"lte_quota_gb": 0, "lte_remaining_bytes": 0}
    bypass_exhausted = (
        int(entitlements.get("lte_base_quota_gb") or entitlements.get("lte_quota_gb") or 0) > 0
        and int(entitlements.get("lte_remaining_bytes") or 0) <= 0
    )
    exhausted_notices = (
        "у вас закончился трафик на обход глушилок",
        "докупите трафик в боте или на сайте",
    )
    exhausted_links = [
        "vless://00000000-0000-4000-8000-0000000000%02d@127.0.0.1:1?encryption=none&security=none&type=tcp#%s"
        % (index, urllib.parse.quote(notice))
        for index, notice in enumerate(exhausted_notices, 1)
    ] if bypass_exhausted else []

    if output_format == "json":
        body = _build_happ_json_subscription(key, "\n".join(visible_links))
        if bypass_exhausted:
            profiles = json.loads(body)
            for index, (notice, notice_link) in enumerate(zip(exhausted_notices, exhausted_links), 1):
                profiles.append({
                    "dns": {"queryStrategy": "UseIP", "servers": ["1.1.1.1"]},
                    "inbounds": _json_local_inbounds(key), "log": {"loglevel": "none"},
                    "meta": {"arcvpnAccessState": "lte_exhausted", "noticeIndex": index},
                    "outbounds": [_json_outbound_from_share_link(notice_link, "proxy"),
                        {"protocol": "freedom", "tag": "direct"}, {"protocol": "blackhole", "tag": "block"}],
                    "remarks": notice,
                    "routing": {"domainMatcher": "hybrid", "domainStrategy": "IPIfNonMatch",
                        "rules": [{"network": "tcp,udp", "outboundTag": "proxy", "type": "field"}]},
                })
            body = json.dumps(profiles, ensure_ascii=False, separators=(",", ":"))
        return PreparedSubscription(
            body=body,
            content_type="application/json; charset=utf-8",
            userinfo_header=userinfo_header,
            announce_base64=announce_base64,
        )

    from monitoring.lithuania_canary import load as load_lt_canary, apply_links as apply_lt_links
    lt_canary = load_lt_canary(key.telegram_id)
    if lt_canary:
        visible_links = apply_lt_links(visible_links, lt_canary)
    from monitoring.royale_owner import apply_links as apply_royale_links, delivery_state as load_royale
    visible_links = apply_royale_links(visible_links, load_royale(key.telegram_id))
    from monitoring.owner_reality_ab import apply_links as apply_reality_ab_links
    visible_links = apply_reality_ab_links(visible_links, key.telegram_id)
    from monitoring.owner_xhttp_trial import apply_links as apply_xhttp_trial_links
    visible_links = apply_xhttp_trial_links(visible_links, key.telegram_id)
    from monitoring.lithuania_evacuation import apply_links as evacuate_lithuania_links
    visible_links = evacuate_lithuania_links(visible_links, load_royale(key.telegram_id))
    from monitoring.restored_peers import apply_links as apply_restored_links
    visible_links = apply_restored_links(visible_links)
    from monitoring import finland_owner
    visible_links = finland_owner.apply_links(
        visible_links, finland_owner.load(key.telegram_id, getattr(key, "client_uuid", None)))
    plain_text_subscription = _build_plain_text_subscription(
        "\n".join([*visible_links, *exhausted_links]), routing_link, userinfo_header, announce_base64
    )
    if output_format == "base64":
        body = base64.b64encode(plain_text_subscription.encode("utf-8")).decode("ascii")
        content_type = "application/octet-stream"
    else:
        body = plain_text_subscription
        content_type = "text/plain; charset=utf-8"

    return PreparedSubscription(
        body=body,
        content_type=content_type,
        userinfo_header=userinfo_header,
        routing_link=routing_link,
        announce_base64=announce_base64,
    )


def _prepare_device_limit_subscription(
    key: ActiveKeyRecord,
    output_format: str,
    reason: str = "limit",
) -> PreparedSubscription:
    """A visible three-row profile explaining why this device is blocked."""
    if has_request_context():
        g.subscription_outcome = "device_" + reason
    variants = {
        "revoked": (
            "⛔ Подписка удалена на этом устройстве",
            "📱 Проверьте раздел «Устройства» в ArcVPN",
            "💬 Если это ошибка — напишите в поддержку",
        ),
        "hwid": (
            "📱 Приложение не передало ID устройства",
            "⚙️ Включите передачу HWID в Happ или INCY",
            "🔄 Обновите подписку",
        ),
        "legacy": (
            "🔄 Требуется обновить подключение",
            "📱 Импортируйте подписку заново",
            "⚙️ ArcVPN → Настройки → Устройства",
        ),
        "limit": (
            "⛔ Превышен лимит устройств",
            "📱 Проверьте список подключённых устройств",
            "⚙️ ArcVPN → Настройки → Устройства",
        ),
    }
    notices = variants.get(reason, variants["limit"])
    links = [
        (
            "vless://00000000-0000-4000-8000-00000000000"
            f"{index}@127.0.0.1:1?encryption=none&security=none&type=tcp"
            f"#{urllib.parse.quote(text)}"
        )
        for index, text in enumerate(notices, start=1)
    ]
    userinfo_header = _build_subscription_userinfo(key)

    if output_format == "json":
        profiles = []
        for index, (notice, link) in enumerate(zip(notices, links), start=1):
            outbound = _json_outbound_from_share_link(link, "proxy")
            profiles.append({
                "dns": {"queryStrategy": "UseIP", "servers": ["1.1.1.1", "1.0.0.1"]},
                "inbounds": _json_local_inbounds(key),
                "log": {"loglevel": "none"},
                "meta": {"arcvpnAccessState": reason, "noticeIndex": index},
                "outbounds": [
                    outbound,
                    {"protocol": "freedom", "tag": "direct"},
                    {"protocol": "blackhole", "tag": "block"},
                ],
                "remarks": notice,
                "routing": {
                    "domainMatcher": "hybrid", "domainStrategy": "IPIfNonMatch",
                    "rules": [{"network": "tcp,udp", "outboundTag": "proxy", "type": "field"}],
                },
            })
        body = json.dumps(profiles, ensure_ascii=False, separators=(",", ":"))
        return PreparedSubscription(body, "application/json; charset=utf-8", userinfo_header)

    plain = "\n".join(links)
    if output_format == "base64":
        return PreparedSubscription(
            base64.b64encode(plain.encode("utf-8")).decode("ascii"),
            "application/octet-stream",
            userinfo_header,
        )
    return PreparedSubscription(plain, "text/plain; charset=utf-8", userinfo_header)


def _subscription_not_available() -> Response:
    return Response("Subscription not available", status=404, mimetype="text/plain")


def _subscription_temporarily_unavailable() -> Response:
    return Response("Subscription temporarily unavailable", status=503, mimetype="text/plain")


def _client_device_identity() -> Optional[Dict[str, str]]:
    """Use one namespace for both clients, preserving existing stored hashes."""
    hwid = (request.headers.get("X-Hwid") or "").strip()
    if not hwid or len(hwid) > 128 or not re.fullmatch(r"[A-Za-z0-9._:-][A-Za-z0-9._:=-]{5,127}", hwid):
        return None
    platform = _clean_text(request.headers.get("X-Device-Os"), 32).lower() or "unknown"
    model = _clean_text(request.headers.get("X-Device-Model"), 96)
    return {
        "token": "happ-hwid-v1:" + hwid,
        "platform": platform,
        "model": model,
    }


def _response_from_prepared(
    prepared: PreparedSubscription,
    profile_title: str = PROFILE_TITLE,
) -> Response:
    # One stable product name in every client. Access state is expressed by the
    # generated inbound remarks, not by renaming the whole subscription.
    profile_title = PROFILE_TITLE
    encoded_profile_title = base64.b64encode(profile_title.encode("utf-8")).decode("ascii")
    response = Response(prepared.body)
    is_json = prepared.content_type.startswith("application/json")
    filename = "subscription.json" if is_json else f"{profile_title}.txt"
    response.headers["Content-Type"] = prepared.content_type
    response.headers["Content-Disposition"] = (
        f"inline; filename={json.dumps(filename)}; "
        f"filename*=UTF-8''{urllib.parse.quote(filename)}"
    )
    response.headers["Cache-Control"] = "private, no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["profile-update-interval"] = str(PROFILE_UPDATE_INTERVAL_HOURS)
    response.headers["subscription-auto-update-enable"] = "1"
    response.headers["hide-settings"] = "1"
    response.headers["profile-title"] = f"base64:{encoded_profile_title}"
    response.headers["announce"] = f"base64:{prepared.announce_base64}"
    response.headers["support-url"] = _subscription_support_url()
    response.headers["profile-web-page-url"] = PROFILE_WEB_PAGE_URL
    response.headers["Subscription-Userinfo"] = prepared.userinfo_header
    response.headers["subscription-always-hwid-enable"] = "1"
    if prepared.routing_link:
        response.headers["routing"] = prepared.routing_link
    return response


def _client_config_cache_key(server_id: int, panel_email: str) -> str:
    return f"{server_id}:{panel_email.lower()}"


def _get_server_fetch_lock(server_id: int) -> asyncio.Lock:
    with SERVER_FETCH_LOCKS_GUARD:
        lock = SERVER_FETCH_LOCKS.get(server_id)
        if lock is None:
            lock = asyncio.Lock()
            SERVER_FETCH_LOCKS[server_id] = lock
        return lock


def _get_cached_server(server_id: int) -> Optional[ServerRecord]:
    cache_key = str(server_id)
    cached = SERVER_CACHE.get(cache_key)
    if cached is not None:
        return cached

    server = get_server_by_id(server_id)
    if not server or not server.get("is_active"):
        return None

    result = ServerRecord(
        id=int(server["id"]),
        name=str(server["name"]),
        host=str(server["host"]),
        port=int(server["port"]),
        protocol=str(server.get("protocol", "https")),
        web_base_path=str(server.get("web_base_path", "")),
        login=str(server["login"]),
        password=str(server["password"]),
    )
    SERVER_CACHE.set(cache_key, result)
    return result


async def _fetch_missing_configs_for_server(server_id: int, emails: set[str]) -> None:
    server = _get_cached_server(server_id)
    if not server:
        logger.warning("Активный сервер %s не найден при генерации подписки", server_id)
        return

    client = XUIClient(server.to_panel_dict())
    try:
        async with _get_server_fetch_lock(server_id):
            unresolved_emails = {
                email for email in emails
                if CLIENT_CONFIG_CACHE.get(_client_config_cache_key(server_id, email)) is None
            }
            if not unresolved_emails:
                return

            if hasattr(client, "get_all_client_configs"):
                # {email: [config, ...]} — по конфигу на каждый inbound сервера
                configs = await asyncio.wait_for(
                    client.get_all_client_configs(sorted(unresolved_emails)),
                    timeout=XUI_CONFIG_FETCH_TIMEOUT_SECONDS,
                )
            else:
                logger.warning(
                    "XUIClient на сервере %s без get_all_client_configs(); используем совместимый fallback",
                    server.name,
                )

                async def _load_single(email: str) -> tuple[str, Optional[Dict[str, Any]]]:
                    config = await client.get_client_config(email)
                    return email, config

                results = await asyncio.wait_for(
                    asyncio.gather(*(_load_single(email) for email in sorted(unresolved_emails))),
                    timeout=XUI_CONFIG_FETCH_TIMEOUT_SECONDS,
                )
                configs = {
                    email: [config]
                    for email, config in results
                    if config is not None
                }

            # В кэше — список конфигов на (server_id, email).
            for email, cfg_list in configs.items():
                if cfg_list:
                    CLIENT_CONFIG_CACHE.set(_client_config_cache_key(server_id, email), cfg_list)
    except asyncio.TimeoutError:
        logger.warning(
            "XUI сервер %s не ответил за %s сек, продолжаем с остальными",
            server.name,
            XUI_CONFIG_FETCH_TIMEOUT_SECONDS,
        )
    except VPNAPIError as exc:
        logger.warning("XUI недоступен для сервера %s: %s", server.name, exc)
    except Exception as exc:
        logger.error("Ошибка загрузки конфигов с сервера %s: %s", server.name, exc)
    finally:
        await client.close()


async def _generate_links_for_keys(keys: Iterable[ActiveKeyRecord]) -> list[str]:
    ordered_keys = [key for key in keys if key.has_available_traffic]
    if not ordered_keys:
        return []

    servers_by_id = {
        server_id: _get_cached_server(server_id)
        for server_id in {key.server_id for key in ordered_keys}
    }
    missing_by_server: Dict[int, set[str]] = defaultdict(set)
    for key in ordered_keys:
        if REMNAWAVE_LTE_ENABLED and key.id != -1 and key.client_uuid:
            continue
        if not servers_by_id.get(key.server_id):
            continue
        cache_key = _client_config_cache_key(key.server_id, key.panel_email)
        if CLIENT_CONFIG_CACHE.get(cache_key) is None:
            missing_by_server[key.server_id].add(key.panel_email)

    if missing_by_server:
        await asyncio.gather(
            *(
                _fetch_missing_configs_for_server(server_id, emails)
                for server_id, emails in missing_by_server.items()
            )
        )

    links: list[str] = []
    migrated_countries = {
        str(node.get("country") or "").upper()
        for node in REMNAWAVE_PUBLIC_NODES
        if node.get("enabled", True)
    }
    for key in ordered_keys:
        cache_key = _client_config_cache_key(key.server_id, key.panel_email)
        configs = CLIENT_CONFIG_CACHE.get(cache_key)
        server = servers_by_id.get(key.server_id)
        remnawave_only = bool(
            REMNAWAVE_LTE_ENABLED and key.id != -1 and key.client_uuid
        )
        if (not configs or not server) and not remnawave_only:
            logger.warning(
                "Пропущен ключ %s: не удалось получить конфиг для %s",
                key.id,
                _mask_email(key.panel_email),
            )
            continue
        configs = configs or []

        # В кэше — список конфигов (по одному на inbound сервера). Генерируем
        # отдельную ссылку на каждый inbound; имя берём из remark inbound.
        remnawave_uuid = str(key.client_uuid or "").strip()
        for config in sorted(
            configs,
            key=lambda item: (
                _subscription_inbound_order(item.get("inbound_name", "")),
                item.get("id", 0),
            ),
        ):
            if not remnawave_uuid:
                remnawave_uuid = str(config.get("uuid") or "").strip()
            link_payload = dict(config)
            if key.id == -1:
                # Резервный (аварийный) ключ — призыв к действию вместо имени inbound.
                display_name = key.tariff_name
            else:
                # Имя конфига = remark из панели 3x-ui. Для нод, чьи remark
                # синхронизируются с мастера, можно задать override в config.py
                # через INBOUND_DISPLAY_OVERRIDES = {"host": "имя"} или {"host:port": "имя"}.
                host = config.get("host", "")
                port = config.get("port", "")
                override = (
                    INBOUND_DISPLAY_OVERRIDES.get(f"{host}:{port}")
                    or INBOUND_DISPLAY_OVERRIDES.get(host)
                )
                if override:
                    display_name = override
                else:
                    display_name = config.get("inbound_name") or f"ArcVPN - {key.tariff_name} ({server.name})"

                stream = config.get("stream_settings") or {}
                network = str(stream.get("network") or "").lower()
                protocol = str(config.get("protocol") or "").lower()

                # Stop publishing retired Finland and legacy 3x-ui rows after
                # the corresponding country has passed its Remnawave canary.
                is_lte = "Обход глушилок" in display_name
                if "Финляндия" in display_name:
                    continue
                if is_lte and REMNAWAVE_LTE_ENABLED:
                    continue
                if not is_lte and (
                    "Германия" in display_name and "DE" in migrated_countries
                ):
                    continue

                # The legacy German host is now only a disaster-recovery TCP
                # Reality route.  Do not expose its XHTTP/Hysteria duplicates.
                if "Германия" in display_name:
                    if not (
                        protocol == "vless"
                        and network in {"tcp", "raw"}
                        and str(stream.get("security") or "").lower() == "reality"
                    ):
                        continue
                    display_name = "🇩🇪 Германия"

                display_name = _subscription_display_name(display_name)
            link_payload["server_name"] = display_name
            link_payload["remark"] = display_name

            # CDN-обход: подменяем адрес/порт/TLS чтобы клиент шёл через CDN-домен,
            # а не напрямую на сервер. Origin (наш сервер) видит только CDN.
            # Yandex CDN режет POST, но пропускает OPTIONS: клиент шлёт XHTTP-аплинк
            # методом OPTIONS (uplinkHTTPMethod), nginx на origin переписывает
            # OPTIONS->POST. alpn=h2 обязателен — CDN отвечает по HTTP/2.
            inbound_stream_settings = dict(config.get("stream_settings") or {})
            inbound_xhttp_settings = dict(
                inbound_stream_settings.get("xhttpSettings") or {}
            )
            # У каждого CDN-inbound домен хранится в панели. Это позволяет
            # направлять финский LTE через отдельный cdn-fi ресурс, а немецкий
            # продолжать через основной CDN. Старые inbound без host используют
            # прежний глобальный домен как fallback.
            inbound_cdn_domain = inbound_xhttp_settings.get("host") or CDN_DOMAIN
            if inbound_cdn_domain and config.get("port") in CDN_PORTS:
                # The German CDN path is retired from the public catalogue.
                # Keep only the Finnish LTE origin; it remains the tested
                # fallback while the Remnawave LTE topology is prepared.
                if inbound_cdn_domain != "cdn-fi.arccnet.space":
                    continue
                # Проверка лимита CDN-трафика
                if _cdn_traffic_exceeded(key.panel_email):
                    logger.info("CDN-трафик превышен для %s — исключаем CDN-ссылку", _mask_email(key.panel_email))
                    continue
                link_payload["host"] = inbound_cdn_domain
                link_payload["port"] = 443
                ss = inbound_stream_settings
                ss["security"] = "tls"
                ss["tlsSettings"] = {
                    "serverName": inbound_cdn_domain,
                    "alpn": ["h2", "http/1.1"],
                }
                # Гарантируем host/mode в xhttpSettings (клиент шлёт Host=CDN,
                # packet-up — единственный режим, совместимый с OPTIONS-трюком).
                xs = inbound_xhttp_settings
                xs["host"] = inbound_cdn_domain
                xs["mode"] = "packet-up"
                ss["xhttpSettings"] = xs
                link_payload["stream_settings"] = ss

                # extra-поля XHTTP (uplinkHTTPMethod + padding-обфускация).
                # padding-поля берём из inbound (панель), чтобы клиент и сервер
                # совпадали; загрузка идёт GET с данными в X-Session-Token.
                extra: Dict[str, Any] = {
                    "uplinkHTTPMethod": "GET",
                    "uplinkDataPlacement": "header",
                    "uplinkDataKey": "X-Session-Token",
                    "scMaxEachPostBytes": 2048,
                    "scMinPostsIntervalMs": 10,
                    "scMaxBufferedPosts": 30,
                }
                for pad_key in (
                    "xPaddingObfsMode", "xPaddingKey", "xPaddingHeader",
                    "xPaddingMethod", "xPaddingPlacement",
                ):
                    if pad_key in xs:
                        extra[pad_key] = xs[pad_key]
                link_payload["xhttp_extra"] = extra

            # XHTTP (не CDN): тоже добавляем extra с padding из inbound,
            # чтобы клиент и сервер совпадали.
            elif config.get("stream_settings", {}).get("network") == "xhttp":
                xs = config.get("stream_settings", {}).get("xhttpSettings") or {}
                extra: Dict[str, Any] = {
                    "scMaxEachPostBytes": 5000000,
                    "scMinPostsIntervalMs": 10,
                    "scMaxBufferedPosts": 50,
                }
                for pad_key in (
                    "xPaddingObfsMode", "xPaddingKey", "xPaddingHeader",
                    "xPaddingMethod", "xPaddingPlacement",
                ):
                    if pad_key in xs:
                        extra[pad_key] = xs[pad_key]
                if any(k in extra for k in (
                    "xPaddingObfsMode", "xPaddingKey", "xPaddingHeader",
                    "xPaddingMethod", "xPaddingPlacement",
                )):
                    link_payload["xhttp_extra"] = extra

            _orig_port = link_payload.get("port")
            if _orig_port in PORT_OVERRIDES:
                link_payload["port"] = PORT_OVERRIDES[_orig_port]

            links.append(generate_link(link_payload))

        # Production RemnaNodes share the migrated VLESS UUID, so existing
        # ArcVPN customers receive new countries on the same subscription URL.
        if key.id != -1 and remnawave_uuid:
            credential = urllib.parse.quote(remnawave_uuid, safe="")
            for node in REMNAWAVE_PUBLIC_NODES:
                if not node.get("enabled", True):
                    continue
                tcp_query = urllib.parse.urlencode({
                    "encryption": "none",
                    "flow": "xtls-rprx-vision",
                    "type": "tcp",
                    "security": "reality",
                    "sni": node.get("reality_sni") or node["host"],
                    "fp": "firefox",
                    "pbk": node["public_key"],
                    "sid": node["short_id"],
                })
                tcp_name = urllib.parse.quote(
                    f"{node['flag']} {node['label']} #{node['tcp_number']}", safe=""
                )
                links.append(
                    f"vless://{credential}@{node['host']}:{node['tcp_port']}?"
                    f"{tcp_query}#{tcp_name}"
                )

                if node.get("xhttp_port"):
                    xhttp_query = urllib.parse.urlencode({
                        "encryption": "none",
                        "type": "xhttp",
                        "path": node.get("xhttp_path") or "/arc",
                        "mode": "auto",
                        "security": "reality",
                        "sni": node.get("reality_sni") or node["host"],
                        "fp": "firefox",
                        "pbk": node["public_key"],
                        "sid": node["short_id"],
                    })
                    xhttp_name = urllib.parse.quote(
                        f"{node['flag']} {node['label']} #{node['xhttp_number']}",
                        safe="",
                    )
                    links.append(
                        f"vless://{credential}@{node['host']}:{node['xhttp_port']}?"
                        f"{xhttp_query}#{xhttp_name}"
                    )

                if node.get("hy2_port"):
                    hy2_query = urllib.parse.urlencode({
                        "sni": node["host"],
                    })
                    hy2_name = urllib.parse.quote(
                        f"{node['flag']} {node['label']} #{node['hy2_number']}", safe=""
                    )
                    links.append(
                        f"hysteria2://{credential}@{node['host']}:{node['hy2_port']}?"
                        f"{hy2_query}#{hy2_name}"
                    )

        # Compatibility block for the first France canary. It stays disabled
        # after the production France profile has moved into
        # REMNAWAVE_PUBLIC_NODES, so the old node cannot reappear in catalogs.
        if (
            key.id != -1
            and REMNAWAVE_FRANCE_ENABLED
            and REMNAWAVE_FRANCE_HOST
            and REMNAWAVE_FRANCE_PUBLIC_KEY
            and REMNAWAVE_FRANCE_SHORT_ID
            and remnawave_uuid
        ):
            credential = urllib.parse.quote(remnawave_uuid, safe="")
            tcp_query = urllib.parse.urlencode({
                "encryption": "none",
                "flow": "xtls-rprx-vision",
                "type": "tcp",
                "security": "reality",
                "sni": REMNAWAVE_FRANCE_HOST,
                "fp": "firefox",
                "pbk": REMNAWAVE_FRANCE_PUBLIC_KEY,
                "sid": REMNAWAVE_FRANCE_SHORT_ID,
            })
            france2_enabled = any(
                node.get("enabled", True) and node.get("country") == "FR"
                for node in REMNAWAVE_PUBLIC_NODES
            )
            tcp_name = urllib.parse.quote(
                f"🇫🇷 Франция #{3 if france2_enabled else 1}", safe=""
            )
            links.append(
                f"vless://{credential}@{REMNAWAVE_FRANCE_HOST}:"
                f"{REMNAWAVE_FRANCE_TCP_PORT}?{tcp_query}#{tcp_name}"
            )

            hy2_query = urllib.parse.urlencode({
                "sni": REMNAWAVE_FRANCE_HOST,
            })
            hy2_name = urllib.parse.quote(
                f"🇫🇷 Франция #{4 if france2_enabled else 2}", safe=""
            )
            links.append(
                f"hysteria2://{credential}@{REMNAWAVE_FRANCE_HOST}:"
                f"{REMNAWAVE_FRANCE_HY2_PORT}?{hy2_query}#{hy2_name}"
            )

    links = [_normalize_customer_profile_label(link) for link in links]
    return _with_youtube_without_ads_alias(links)


def _cdn_traffic_exceeded(email: str) -> bool:
    """Проверяет не превышен ли лимит CDN-трафика для клиента."""
    if CDN_TRAFFIC_LIMIT_GB <= 0 or not CDN_DOMAIN:
        return False
    limit_bytes = CDN_TRAFFIC_LIMIT_GB * 1024 ** 3
    try:
        conn = sqlite3.connect("/etc/x-ui/x-ui.db", timeout=5)
        row = conn.execute(
            "SELECT COALESCE(SUM(up + down), 0) FROM client_traffics "
            "WHERE email = ? AND inbound_id = (SELECT id FROM inbounds WHERE port IN ({}))"
            .format(",".join(str(p) for p in CDN_PORTS)),
            (email,)
        ).fetchone()
        conn.close()
        total = row[0] if row else 0
        return total > limit_bytes
    except Exception:
        return False


def _select_links(links: list[str], output_format: str) -> str:
    """
    Склеивает ссылки для тела подписки.

    plain/base64 (Happ/Hiddify) — все inbound одной подписки (VLESS, …),
    каждая ссылка отдельной строкой. json — берём первую (TCP Reality).
    """
    if not links:
        return ""
    return "\n".join(links)


def _load_remnawave_runtime_config() -> Dict[str, str]:
    """Load the panel endpoint without leaking its token into process logs."""
    values = {
        "REMNAWAVE_PANEL_URL": str(os.getenv("REMNAWAVE_PANEL_URL") or "").strip(),
        "REMNAWAVE_API_TOKEN": str(os.getenv("REMNAWAVE_API_TOKEN") or "").strip(),
    }
    env_path = os.path.join(os.path.dirname(__file__), ".env.remnawave-staging")
    try:
        with open(env_path, "r", encoding="utf-8") as stream:
            for raw_line in stream:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                name = name.strip()
                if name in values and not values[name]:
                    values[name] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return values


def _native_subscription_enabled() -> bool:
    value = str(
        os.getenv("REMNAWAVE_NATIVE_SUBSCRIPTION_ENABLED")
        or getattr(config, "REMNAWAVE_NATIVE_SUBSCRIPTION_ENABLED", "1")
    ).strip().lower()
    return value not in {"0", "false", "no", "off"}


def _public_https_subscription_url(value: str) -> bool:
    """Reject malformed/private URLs even though the URL originates from the panel."""
    try:
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return False
        try:
            return ipaddress.ip_address(parsed.hostname).is_global
        except ValueError:
            return parsed.hostname not in {"localhost"} and "." in parsed.hostname
    except ValueError:
        return False


def _decode_native_subscription_links(body: str) -> list[str]:
    """Normalize Remnawave's plain or base64 subscription into share links."""
    candidate = body.strip().lstrip("\ufeff")
    if not candidate:
        return []
    if "://" not in candidate:
        try:
            padding = "=" * (-len(candidate) % 4)
            candidate = base64.urlsafe_b64decode(candidate + padding).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return []
    supported = ("vless://", "hysteria2://", "hy2://", "trojan://", "ss://")
    return [line.strip() for line in candidate.splitlines() if line.strip().startswith(supported)]


def _normalize_native_share_link(link: str) -> str:
    """Apply ArcVPN client-compatibility fields missing from Remnawave Hosts."""
    try:
        parsed = urllib.parse.urlsplit(link)
    except ValueError:
        return link
    if parsed.scheme != "vless":
        return link

    params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    security = params.get("security", [""])[0]
    if security in {"reality", "tls"}:
        # Happ builds in current use accept Firefox/Edge uTLS fingerprints, while
        # Chrome intermittently fails on the affected Russian mobile routes.
        params["fp"] = ["firefox"]

    host = (parsed.hostname or "").lower()
    if params.get("type", [""])[0] == "xhttp" and host in {
        REMNAWAVE_LTE_GERMANY_HOST.lower(),
        *(value.lower() for value in REMNAWAVE_LTE_DHOST_HOSTS),
    }:
        params.update({
            "mode": ["packet-up"],
            "path": [params.get("path", ["/api-test"])[0] or "/api-test"],
            "host": [host],
            "alpn": ["h2,http/1.1"],
            "x_padding_bytes": ["100-1000"],
            "extra": [json.dumps({
                "uplinkHTTPMethod": "GET",
                "uplinkDataPlacement": "header",
                "uplinkDataKey": "X-Session-Token",
                "scMaxEachPostBytes": 2048,
                "scMinPostsIntervalMs": 10,
                "scMaxBufferedPosts": 30,
                "xPaddingObfsMode": True,
                "xPaddingKey": "dc",
                "xPaddingBytes": "100-1000",
                "xPaddingHeader": "X-Cache",
                "xPaddingMethod": "tokenish",
                "xPaddingPlacement": "queryInHeader",
            }, separators=(",", ":"))],
        })

    query = urllib.parse.urlencode(params, doseq=True)
    return urllib.parse.urlunsplit((
        parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment,
    ))


def _native_links_match_key(links: Iterable[str], client_uuid: str) -> bool:
    """Never replace a working subscription with credentials for another user."""
    parsed_links = [urllib.parse.urlsplit(link) for link in links]
    credentials = [
        parsed.username or ""
        for parsed in parsed_links
        if parsed.scheme in {"vless", "hysteria2", "hy2"}
    ]
    has_real_endpoint = any(
        parsed.hostname not in {None, "0.0.0.0", "127.0.0.1", "localhost"}
        for parsed in parsed_links
    )
    return has_real_endpoint and bool(credentials) and all(
        hmac.compare_digest(value.lower(), str(client_uuid).lower())
        for value in credentials
    )


async def _fetch_native_identity_links(subscription_url: str, client_uuid: str) -> list[str]:
    if not _public_https_subscription_url(subscription_url):
        return []
    body_cache_key = hashlib.sha256(subscription_url.encode("utf-8")).hexdigest()
    cached_body = REMNAWAVE_NATIVE_BODY_CACHE.get(body_cache_key)
    if cached_body is None:
        timeout = aiohttp.ClientTimeout(total=8, connect=3, sock_read=6)
        headers = {"Accept": "text/plain", "User-Agent": "v2rayN/7.0 ArcVPN"}
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(subscription_url, headers=headers, allow_redirects=False) as response:
                if response.status != 200:
                    raise VPNAPIError(f"native subscription HTTP {response.status}")
                if int(response.headers.get("Content-Length") or 0) > 1024 * 1024:
                    raise VPNAPIError("native subscription is too large")
                cached_body = await response.text()
                if len(cached_body) > 1024 * 1024:
                    raise VPNAPIError("native subscription is too large")
        fresh = True
    else:
        fresh = False
    links = [_normalize_native_share_link(link) for link in _decode_native_subscription_links(cached_body)]
    if not _native_links_match_key(links, client_uuid):
        logger.warning("Native Remnawave credentials mismatch; using the stable ArcVPN fallback")
        return []
    if fresh:
        REMNAWAVE_NATIVE_BODY_CACHE.set(body_cache_key, cached_body)
    links = [_normalize_customer_profile_label(link) for link in links]
    return links


async def _native_remnawave_links(key: ActiveKeyRecord) -> list[str]:
    """Merge unlimited main and independently metered LTE identities."""
    if not _native_subscription_enabled() or not key.client_uuid:
        return []
    runtime = _load_remnawave_runtime_config()
    if not runtime["REMNAWAVE_PANEL_URL"] or not runtime["REMNAWAVE_API_TOKEN"]:
        return []
    client = RemnawaveClient({
        "panel_api_url": runtime["REMNAWAVE_PANEL_URL"],
        "panel_api_token": runtime["REMNAWAVE_API_TOKEN"],
    })
    try:
        main_user = await client.get_user(key.panel_email)
        if not main_user or str(main_user.get("vlessUuid") or "") != str(key.client_uuid):
            return []
        main_links = await _fetch_native_identity_links(
            str(main_user.get("subscriptionUrl") or "").strip(), str(key.client_uuid)
        )
        main_links = [link for link in main_links if not _is_lte_subscription_link(link)]
        identity = get_lte_identity(int(key.telegram_id)) or {}
        lte_links: list[str] = []
        if int(identity.get("lte_quota_gb") or 0) > 0 and identity.get("lte_panel_username"):
            lte_user = await client.get_user(str(identity["lte_panel_username"]))
            expected_uuid = str(identity.get("lte_client_uuid") or "")
            if lte_user and expected_uuid and str(lte_user.get("vlessUuid") or "") == expected_uuid:
                lte_links = await _fetch_native_identity_links(
                    str(lte_user.get("subscriptionUrl") or "").strip(), expected_uuid
                )
                lte_links = [link for link in lte_links if _is_lte_subscription_link(link)]
        return _with_youtube_without_ads_alias([*main_links, *lte_links])
    finally:
        await client.close()


def _is_lte_subscription_link(link: str) -> bool:
    label = urllib.parse.unquote(link.rsplit("#", 1)[-1]) if "#" in link else ""
    return BEST_BYPASS_NAME in label or "Обход глушилок" in label or "LTE" in label


def _prepare_native_remnawave_subscription(
    key: ActiveKeyRecord,
    output_format: str,
    timeout: float = 8.0,
) -> Optional[PreparedSubscription]:
    """Use Remnawave as authority, while failing open to the legacy generator."""
    try:
        links = ASYNC_EXECUTOR.run(_native_remnawave_links(key), timeout=timeout)
    except Exception as exc:
        logger.warning("Native Remnawave subscription unavailable; using fallback: %s", type(exc).__name__)
        return None
    if not links:
        return None
    return _prepare_subscription(key, "\n".join(links), output_format)


def _prepare_legacy_subscription_fallback(
    key: ActiveKeyRecord,
    output_format: str,
    timeout: float = ASYNC_EXECUTOR_RESULT_TIMEOUT_SECONDS,
) -> Optional[PreparedSubscription]:
    """Compatibility adapter kept separate from the Remnawave-authoritative path."""
    links = ASYNC_EXECUTOR.run(_generate_links_for_keys([key]), timeout=timeout)
    selected = _select_links(links, output_format)
    if not selected:
        return None
    return _prepare_subscription(key, selected, output_format)


def _resolve_subscription_source(
    key: ActiveKeyRecord,
    output_format: str,
) -> Optional[SubscriptionSourceResolution]:
    """Prefer Remnawave share links and fail open through one explicit adapter."""
    fallback_reason: Optional[str] = None
    deadline = time.monotonic() + ASYNC_EXECUTOR_RESULT_TIMEOUT_SECONDS
    try:
        prepared = _prepare_native_remnawave_subscription(key, output_format, 8.0)
    except Exception as exc:
        fallback_reason = f"native_{type(exc).__name__.lower()}"
        logger.warning("Native subscription adapter failed: %s", type(exc).__name__)
        prepared = None

    if prepared is not None and output_format == "json" and classify_subscription_profiles(prepared.body) != "profile_ok":
        fallback_reason = "native_no_profiles"
        prepared = None

    if prepared is not None:
        SUBSCRIPTION_SOURCE_METRICS.record("remnawave")
        return SubscriptionSourceResolution(prepared=prepared, source="remnawave")

    if fallback_reason is None:
        fallback_reason = (
            "native_disabled" if not _native_subscription_enabled()
            else "native_unavailable"
        )
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    prepared = _prepare_legacy_subscription_fallback(key, output_format, remaining)
    if prepared is None or (
        output_format == "json" and classify_subscription_profiles(prepared.body) != "profile_ok"
    ):
        return None
    SUBSCRIPTION_SOURCE_METRICS.record("legacy", fallback_reason)
    return SubscriptionSourceResolution(
        prepared=prepared,
        source="legacy",
        fallback_reason=fallback_reason,
    )


def get_active_key_by_subscription_id(sub_id: str) -> Optional[ActiveKeyRecord]:
    """Находит активный ключ по subscription id."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT 
                vk.id, vk.panel_email, vk.client_uuid, vk.server_id, vk.expires_at,
                vk.traffic_limit, vk.traffic_used, vk.sub_id,
                u.telegram_id,
                COALESCE(vk.custom_name, t.name, 'Subscription') as tariff_name
            FROM vpn_keys vk
            JOIN servers s ON vk.server_id = s.id
            JOIN users u ON vk.user_id = u.id
            LEFT JOIN tariffs t ON vk.tariff_id = t.id
            WHERE vk.sub_id = ?
            AND vk.expires_at > datetime('now')
            AND vk.panel_email IS NOT NULL
            AND s.is_active = 1
            LIMIT 1
        """, (sub_id,))
        row = cursor.fetchone()
        return _row_to_active_key(row) if row else None


def subscription_id_is_known(sub_id: str) -> bool:
    """
    Проверяет, что sub_id принадлежит реальному (пусть и истёкшему) ключу.

    Резервный доступ выдаётся только тем, кто когда-то был платным клиентом,
    а не любому корректному по формату идентификатору.
    """
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT 1 FROM vpn_keys WHERE sub_id = ? LIMIT 1",
            (sub_id,),
        )
        return cursor.fetchone() is not None


def _build_reserve_active_key(reserve_info: Dict[str, Any]) -> ActiveKeyRecord:
    """Синтезирует виртуальную запись ключа для общего резервного клиента."""
    return ActiveKeyRecord(
        id=-1,
        server_id=int(reserve_info["server_id"]),
        panel_email=str(reserve_info.get("panel_email") or RESERVE_CLIENT_EMAIL),
        expires_at=RESERVE_EXPIRES_AT,
        traffic_limit=0,
        traffic_used=0,
        tariff_name=RESERVE_DISPLAY_NAME,
        telegram_id=0,
        sub_id=None,
        client_uuid=None,
    )


def _build_reserve_response(sub_id: str, output_format: str, is_head: bool) -> Optional[Response]:
    """
    Пытается отдать резервный (Telegram-only) конфиг для истёкшей/исчерпанной подписки.

    Возвращает Response при успехе либо None — тогда вызывающий код отдаёт 404.
    """
    if not RESERVE_ACCESS_ENABLED:
        return None
    # Telegram-only маршрутизация задаётся Happ routing-профилем, который есть
    # только в plain/base64 (Happ/Hiddify). Для json (clash/sing-box/v2ray)
    # ограничить трафик роутингом нельзя — резерв там не выдаём.
    if output_format == "json":
        return None
    if not subscription_id_is_known(sub_id):
        return None
    reserve_info = get_reserve_client_info()
    if not reserve_info:
        return None

    reserve_key = _build_reserve_active_key(reserve_info)

    if is_head:
        prepared = _prepare_headers_only_subscription(
            reserve_key, output_format, routing_link_override=RESERVE_ROUTING_LINK
        )
        return _response_from_prepared(prepared)

    links = ASYNC_EXECUTOR.run(_generate_links_for_keys([reserve_key]))
    link = _select_links(links, output_format)
    if not link:
        logger.warning("Резервный конфиг недоступен (нет ссылки)")
        return None

    prepared = _prepare_subscription(
        reserve_key, link, output_format, routing_link_override=RESERVE_ROUTING_LINK
    )
    logger.info("Выдан резервный доступ, format=%s", output_format)
    return _response_from_prepared(prepared)


@app.route('/sub/<sub_id>', defaults={'path_device_token': ''}, methods=['GET', 'HEAD'])
@app.route('/sub/<sub_id>/<path_device_token>', methods=['GET', 'HEAD'])
def subscription(sub_id: str, path_device_token: str = ''):
    """
    Endpoint для получения subscription по уникальному sub_id ключа.
    
    Args:
        sub_id: Уникальный идентификатор подписки (sub_id из vpn_keys)
        
    Query параметры:
        format: 'base64' (по умолчанию) или 'plain' (без кодирования)
        
    Returns:
        VPN ключ в формате vless:// (plain text или base64)
    """
    masked_sub_id = "[private]"
    try:
        if not _is_valid_subscription_id(sub_id):
            # Synthetic mirror probes must reach Flask with both query and header.
            # Never reflect a real client identifier or look up a subscription.
            if sub_id == "invalid" and request.args.get("hwid") == "1" and (
                request.headers.get("X-Hwid") == "arcvpn-probe-v1"
            ):
                response = _subscription_not_available()
                response.headers["X-ArcVPN-Probe"] = "hwid-v1"
                return _api_no_store(response)
            logger.warning("Отклонен subscription-запрос с некорректным ID: %s", masked_sub_id)
            return _subscription_not_available()

        default_limit = int(getattr(config, "DEFAULT_LIMIT_IP", 2) or 2)
        # Alias URLs keep their existing independent budgets.
        refresh_key = hashlib.sha256(sub_id.encode("utf-8")).hexdigest()
        device_alias = resolve_device_subscription(sub_id, default_limit)
        profile_title = PROFILE_TITLE
        if device_alias:
            sub_id = device_alias["sub_id"]
            platform_names = {
                "iphone": "iPhone / iPad",
                "ios": "iPhone / iPad",
                "android": "Android",
                "windows": "Windows",
                "macos": "Mac",
                "linux": "Linux",
            }
            device_name = (
                device_alias.get("display_name")
                or platform_names.get(str(device_alias.get("platform", "")).lower())
                or "Устройство"
            )
            profile_title = f"{PROFILE_TITLE} • {device_name}"

        client_family = _detect_client_family(request.headers.get("User-Agent", ""))
        client_ip = _extract_client_ip()

        device_token = (path_device_token or request.args.get("device") or "").strip()
        shared = request.args.get("hwid") == "1"
        direct = not device_alias and not device_token and (
            shared or subscription_requires_device_token(sub_id)
        )
        identity = _client_device_identity() if direct else None
        access_token = identity["token"] if identity else device_token
        access_state = None
        if not device_alias and (identity or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", device_token)):
            access_state = get_import_device_access_state(
                sub_id, access_token, get_subscription_device_limit(sub_id, default_limit)
            )
            # Never grant a new rate budget for an arbitrary header or query.
            if access_state == "allowed":
                refresh_key = hashlib.sha256(f"{sub_id}:{access_token}".encode()).hexdigest()

        token_allowed, token_retry_after = TOKEN_RATE_LIMITER.allow(refresh_key)
        if not token_allowed:
            logger.warning("Превышен rate limit обновления подписки: %s", masked_sub_id)
            response = Response("Too many refresh requests", status=429, mimetype="text/plain")
            response.headers["Retry-After"] = str(token_retry_after)
            return response

        ip_allowed, ip_retry_after = IP_RATE_LIMITER.allow(client_ip)
        if not ip_allowed:
            logger.warning("Превышен rate limit по IP для подписки %s", masked_sub_id)
            response = Response("Too many refresh requests", status=429, mimetype="text/plain")
            response.headers["Retry-After"] = str(ip_retry_after)
            return response

        output_format = _normalize_output_format(request.args.get("format", ""), client_family)
        if output_format not in {"base64", "plain", "json"}:
            return Response("Unsupported format", status=400, mimetype="text/plain")

        from bot.services.friend_subscriptions import guest_access_allowed
        if not guest_access_allowed(sub_id):
            return _subscription_not_available()
        key = get_active_key_by_subscription_id(sub_id)
        if not key or not key.has_available_traffic:
            # Подписка истекла или исчерпан трафик — пробуем выдать резервный
            # (Telegram-only) доступ, чтобы пользователь смог продлить через бота.
            reserve_response = _build_reserve_response(
                sub_id, output_format, request.method == "HEAD"
            )
            if reserve_response is not None:
                g.subscription_outcome = "reserve"
                return reserve_response
            logger.info("Подписка недоступна: %s", masked_sub_id)
            return _subscription_not_available()

        if device_alias and device_alias["state"] in {"revoked", "limit"}:
            blocked_title = (
                f"{PROFILE_TITLE} • УСТРОЙСТВО УДАЛЕНО"
                if device_alias["state"] == "revoked"
                else f"{PROFILE_TITLE} • ЛИМИТ УСТРОЙСТВ"
            )
            return _response_from_prepared(
                _prepare_device_limit_subscription(key, output_format, device_alias["state"]),
                blocked_title,
            )
        if device_alias:
            pass
        elif device_token:
            if access_state in {"revoked", "limit"}:
                logger.info("Device access %s for %s", access_state, masked_sub_id)
                return _response_from_prepared(
                    _prepare_device_limit_subscription(key, output_format, access_state),
                    f"{PROFILE_TITLE} • " + (
                        "УСТРОЙСТВО УДАЛЕНО" if access_state == "revoked" else "ЛИМИТ УСТРОЙСТВ"
                    ),
                )
            if access_state is None:
                logger.warning("Unknown device token rejected for %s", masked_sub_id)
                return _response_from_prepared(
                    _prepare_device_limit_subscription(key, output_format, "legacy"),
                    f"{PROFILE_TITLE} • СТАРАЯ ПОДПИСКА",
                )
        elif direct:
            if request.method == "HEAD":
                return _response_from_prepared(
                    _prepare_headers_only_subscription(key, output_format), profile_title
                )
            # The shared URL never allocates a browser or anonymous slot.
            # Older bare links keep their original fallback identity.
            if not identity and (shared or client_family == "generic"):
                return _response_from_prepared(
                    _prepare_device_limit_subscription(key, output_format, "hwid" if shared else "legacy"),
                    profile_title,
                )
            recovery_token = access_token
            recovery_state = access_state
            if not identity or (not shared and "=" in access_token and access_state is None):
                legacy_token = anonymous_import_token(sub_id)
                legacy_state = get_import_device_access_state(
                    sub_id, legacy_token, get_subscription_device_limit(sub_id, default_limit)
                )
                if not identity or legacy_state is not None:
                    recovery_token, recovery_state = legacy_token, legacy_state
            # Only first-time direct imports may take a slot. Existing revoked
            # clients stay blocked even after a slot opens.
            if recovery_state is None:
                try:
                    register_import_device(
                        sub_id,
                        recovery_token,
                        identity["platform"] if identity else "unknown",
                        identity["model"] if identity else "",
                        (identity and identity["model"]) or {
                            "incy": "Устройство INCY", "happ": "Устройство Happ",
                        }.get(client_family, "Устройство VPN"),
                        client_family,
                        explicit_import=False,
                    )
                except DeviceLimitReached:
                    recovery_state = "limit"
                else:
                    recovery_state = get_import_device_access_state(
                        sub_id, recovery_token, get_subscription_device_limit(sub_id, default_limit),
                    )

            if recovery_state != "allowed":
                reason = "revoked" if recovery_state == "revoked" else "limit"
                logger.info("Direct subscription access %s for %s", reason, masked_sub_id)
                return _response_from_prepared(
                    _prepare_device_limit_subscription(key, output_format, reason),
                    f"{PROFILE_TITLE} • " + (
                        "УСТРОЙСТВО УДАЛЕНО" if reason == "revoked" else "ЛИМИТ УСТРОЙСТВ"
                    ),
                )

            profile_title = PROFILE_TITLE
            logger.info("Direct recovery subscription issued for %s", masked_sub_id)

        if request.method == "HEAD":
            prepared = _prepare_headers_only_subscription(key, output_format)
            logger.info(
                "HEAD подписка выдана без генерации ссылок: %s, client=%s, format=%s",
                masked_sub_id,
                client_family,
                output_format,
            )
            return _response_from_prepared(prepared, profile_title)

        resolution = _resolve_subscription_source(key, output_format)
        if resolution is None:
            logger.warning("Не удалось сгенерировать ссылку для %s", masked_sub_id)
            return _subscription_temporarily_unavailable()
        g.subscription_outcome = resolution.source
        prepared = resolution.prepared
        logger.info(
            "Подписка выдана: %s, client=%s, format=%s, source=%s, fallback_reason=%s",
            masked_sub_id,
            client_family,
            output_format,
            resolution.source,
            resolution.fallback_reason or "none",
        )
        return _response_from_prepared(prepared, profile_title)

    except Exception:
        logger.exception("Ошибка генерации подписки для %s", masked_sub_id)
        return _subscription_temporarily_unavailable()


@app.route('/<sub_id>', methods=['GET', 'HEAD'])
def subscription_clean(sub_id: str):
    """Clean subscription route — без /sub/ префикса (как у конкурентов)."""
    return subscription(sub_id)


@app.route('/health')
def health():
    """Health check endpoint."""
    return Response("OK", mimetype='text/plain')


@app.route('/api/admin/subscription-sources', methods=['GET'])
def subscription_source_health():
    """Safe aggregate visibility into native adoption and legacy fallback use."""
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    snapshot = SUBSCRIPTION_SOURCE_METRICS.snapshot()
    snapshot.update({
        "native_enabled": _native_subscription_enabled(),
        "authority": "remnawave",
        "gateway": "arcvpn",
    })
    return jsonify(snapshot)


def _load_logo_svg() -> Optional[str]:
    """Читает SVG-логотип с диска один раз при старте (кэшируется в памяти)."""
    import os
    logo_path = os.path.join(os.path.dirname(__file__), 'arcLOGOsvg.svg')
    try:
        with open(logo_path, 'r', encoding='utf-8') as f:
            return f.read()
    except OSError as exc:
        logger.warning("Не удалось прочитать логотип %s: %s", logo_path, exc)
        return None


LOGO_SVG = _load_logo_svg()


@app.route('/logo.svg')
def logo():
    """Отдаёт SVG-логотип из памяти."""
    if LOGO_SVG is None:
        return Response("", status=404)
    return Response(LOGO_SVG, mimetype='image/svg+xml')


@app.route('/import/incy')
def import_to_incy():
    response = Response(render_silent_incy_import_page(), mimetype='text/html')
    response.headers["Cache-Control"] = "private, no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


@app.route('/import/<sub_id>')
def import_to_happ(sub_id: str):
    """
    Страница для импорта подписки в Happ.
    Определяет User-Agent и отдаёт разный контент:
    - Браузер → HTML страница с кнопкой импорта
    - Happ/VPN клиент → subscription данные
    """
    if not _is_valid_subscription_id(sub_id):
        return _subscription_not_available()

    client_family = _detect_client_family(request.headers.get("User-Agent", ""))

    if client_family != "generic":
        output_format = _normalize_output_format("", client_family)
        subscription_url = f"{SUBSCRIPTION_URL}/sub/{sub_id}?format={output_format}"
        return redirect(subscription_url)

    html_page = render_silent_import_page(
        js_subscription_url=json.dumps(shared_subscription_url(SUBSCRIPTION_URL, sub_id)),
        client="incy" if request.args.get("client") == "incy" else "happ",
    )
    response = Response(html_page, mimetype='text/html')
    response.headers["Cache-Control"] = "private, no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


# --- Telegram Mini App: API + раздача SPA --------------------------------------

# Username бота нужен для реферальной ссылки (t.me/<bot>?start=ref_...). В initData
# его нет, поэтому резолвим один раз через getMe и кэшируем. config.BOT_USERNAME
# (если задан) имеет приоритет — на случай оффлайна/проблем с сетью при старте.
_BOT_USERNAME_CACHE: Optional[str] = None
_BOT_USERNAME_LOCK = threading.Lock()


def _subscription_support_url() -> str:
    username = _get_bot_username()
    return f"https://t.me/{username}?start=help" if username else SUPPORT_URL


def _get_bot_username() -> str:
    global _BOT_USERNAME_CACHE
    configured = getattr(config, "BOT_USERNAME", "") or ""
    if configured:
        return configured.lstrip("@")
    if _BOT_USERNAME_CACHE is not None:
        return _BOT_USERNAME_CACHE
    with _BOT_USERNAME_LOCK:
        if _BOT_USERNAME_CACHE is not None:
            return _BOT_USERNAME_CACHE
        username = ""
        if BOT_TOKEN:
            try:
                url = f"https://api.telegram.org/bot{BOT_TOKEN}/getMe"
                with urllib.request.urlopen(url, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                username = (data.get("result") or {}).get("username", "") or ""
            except Exception as exc:
                logger.warning("Не удалось получить username бота через getMe: %s", exc)
        # A transient Telegram/network failure must not poison the process for
        # its whole lifetime. Cache only a real username.
        if username:
            _BOT_USERNAME_CACHE = username
        return username


def _verify_telegram_login(payload: Dict[str, Any], max_age: int = 600) -> Optional[int]:
    """Validate Telegram Login Widget data without trusting client fields."""
    if not BOT_TOKEN or not isinstance(payload, dict):
        return None
    supplied_hash = str(payload.get("hash") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", supplied_hash):
        return None
    signed = {
        str(key): str(value)
        for key, value in payload.items()
        if key != "hash" and value is not None
    }
    try:
        telegram_id = int(signed.get("id", "0"))
        auth_date = int(signed.get("auth_date", "0"))
    except (TypeError, ValueError):
        return None
    age = int(time.time()) - auth_date
    if telegram_id <= 0 or age < -30 or age > max(60, int(max_age)):
        return None
    data_check = "\n".join(f"{key}={signed[key]}" for key in sorted(signed))
    secret_key = hashlib.sha256(BOT_TOKEN.encode("utf-8")).digest()
    expected_hash = hmac.new(
        secret_key, data_check.encode("utf-8"), hashlib.sha256,
    ).hexdigest()
    return telegram_id if secrets.compare_digest(expected_hash, supplied_hash) else None


def _webapp_telegram_id() -> Optional[int]:
    """
    Достаёт и валидирует telegram_id из initData запроса Mini App.

    initData ждём в заголовке X-Telegram-Init-Data (фронт ставит его на каждый
    запрос). Подпись проверяется HMAC по токену бота — клиенту доверять нельзя.
    """
    init_data = request.headers.get("X-Telegram-Init-Data", "")
    if init_data and BOT_TOKEN:
        telegram_id = get_telegram_id(init_data, BOT_TOKEN, WEBAPP_INITDATA_MAX_AGE)
        if telegram_id is not None:
            return telegram_id

    # Вход по подтверждённому email создаёт HttpOnly-сессию. Сырой токен в БД
    # не хранится: при утечке базы его нельзя использовать как cookie.
    session_token = request.cookies.get(WEB_SESSION_COOKIE, "")
    if session_token and 32 <= len(session_token) <= 128:
        return telegram_id_from_session(hashlib.sha256(session_token.encode("utf-8")).hexdigest())
    return None


def _admin_telegram_id() -> Optional[int]:
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return None
    if telegram_id in set(getattr(config, "ADMIN_IDS", [])):
        return telegram_id
    return telegram_id if get_assigned_admin_role(telegram_id) else None


def _admin_cookie_signature(issued_at: str, nonce: str) -> str:
    secret = f"{BOT_TOKEN}:{ADMIN_CONSOLE_PASSWORD}:admin-console".encode("utf-8")
    return hmac.new(secret, f"{issued_at}.{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()


def _admin_cookie_valid() -> bool:
    if not ADMIN_CONSOLE_PASSWORD:
        return False
    try:
        issued_at, nonce, signature = request.cookies.get(ADMIN_CONSOLE_COOKIE, "").split(".", 2)
        age = int(time.time()) - int(issued_at)
        return (
            0 <= age <= ADMIN_CONSOLE_SESSION_SECONDS
            and 16 <= len(nonce) <= 64
            and secrets.compare_digest(signature, _admin_cookie_signature(issued_at, nonce))
        )
    except (TypeError, ValueError):
        return False


def _admin_access_context() -> Optional[Dict[str, Any]]:
    telegram_id = _webapp_telegram_id()
    if telegram_id is not None:
        # A concurrent revocation must never turn a missing assignment into owner access.
        role = get_assigned_admin_role(telegram_id)
        if role or telegram_id in set(getattr(config, "ADMIN_IDS", [])):
            return {"actor_id": str(telegram_id), "role": role or "owner"}
    if _admin_cookie_valid():
        return {"actor_id": "password-session", "role": "owner"}
    return None


def _cache_public_json(payload: Dict[str, Any], max_age: int = 60) -> Response:
    """Return a short-lived public response with a stable content ETag."""
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    etag = hashlib.sha256(body.encode("utf-8")).hexdigest()
    response = Response(body, mimetype="application/json")
    response.set_etag(etag)
    response.headers["Cache-Control"] = f"public, max-age={max_age}, stale-while-revalidate=300"
    response.make_conditional(request)
    return response


def _public_https_url(value: Any) -> str:
    """Keep optional landing links empty unless they are absolute HTTPS URLs."""
    candidate = str(value or "").strip()
    try:
        parsed = urllib.parse.urlparse(candidate)
    except ValueError:
        return ""
    return candidate if parsed.scheme == "https" and bool(parsed.netloc) else ""


@app.route('/api/public/config')
def api_public_config():
    """Expose safe public destinations and Telegram trial terms."""
    from database.db_settings import get_trial_days, is_trial_enabled

    username = _get_bot_username()
    links = _public_links()
    return _cache_public_json({
        "ok": True,
        "telegram_trial_days": get_trial_days() if is_trial_enabled() else 0,
        "bot_url": f"https://t.me/{username}?start=site_login" if username else "",
        "cabinet_url": _public_https_url(f"{WEBAPP_URL}/app"),
        "support_url": _public_https_url(links.get("support_url", "")),
        "channel_url": _public_https_url(links.get("channel_url", "")),
        "legal_url": _public_https_url(links.get("legal_url", "")),
        "instagram_url": _public_https_url(get_setting("instagram_url", "")),
        "tiktok_url": _public_https_url(get_setting("tiktok_url", "")),
        "status_url": _public_https_url(get_setting("status_page_url", "")),
    })


def _public_tariff_payload() -> list[Dict[str, Any]]:
    """Project the commercial catalog without payment or admin-only fields."""
    result = []
    for tariff in get_all_tariffs():
        code = str(tariff.get("product_code") or "")
        if code not in {"economy", "standard", "family"}:
            continue
        period = int(tariff.get("period_months") or max(
            1, round(int(tariff.get("duration_days") or 30) / 30),
        ))
        if period not in {1, 3, 6, 12}:
            continue
        price = int(tariff.get("price_rub") or 0)
        if price <= 0:
            continue
        result.append({
            "product_code": code,
            "name": str(tariff.get("name") or ""),
            "period_months": period,
            "duration_days": int(tariff.get("duration_days") or 0),
            "price_rub": price,
            "monthly_rub": max(1, round(price / period)),
            "device_limit": int(tariff.get("device_limit") or 2),
            "traffic_limit_gb": int(tariff.get("traffic_limit_gb") or 0),
            "lte_quota_gb": int(tariff.get("lte_quota_gb") or 0),
            "lte_cycle_days": int(tariff.get("lte_cycle_days") or 30),
        })
    return result


@app.route('/api/public/tariffs')
def api_public_tariffs():
    return _cache_public_json({"ok": True, "tariffs": _public_tariff_payload()})


def _public_profile_kind(name: str) -> str:
    value = str(name or "").lower()
    if "автовыбор" in value:
        return "auto"
    if "ютуб" in value or "youtube" in value:
        return "service"
    if "обход" in value or "lte" in value:
        return "bypass"
    return "location"


@app.route('/api/public/subscription-catalog')
def api_public_subscription_catalog():
    """Return names and ordering only; never expose connection parameters."""
    overrides = _catalog_overrides()
    profiles = [{
        "display_name": "Автовыбор | Самый быстрый",
        "kind": "auto",
        "sort_order": -2,
    }]
    for fallback_order, raw_name in enumerate(SUBSCRIPTION_INBOUND_ORDER):
        source = _subscription_source_name(raw_name)
        override = overrides.get(source) or {}
        if not bool(override.get("enabled", True)):
            continue
        # Hysteria rows are intentionally absent from current customer delivery.
        if _subscription_protocol_label(source).startswith("Hysteria"):
            continue
        display_name = _safe_profile_display_name(
            str(override.get("display_name") or _subscription_display_name(source)), source,
        )
        profiles.append({
            "display_name": display_name,
            "kind": _public_profile_kind(display_name),
            "sort_order": int(override.get("sort_order", fallback_order)),
        })
    profiles.sort(key=lambda item: (item["sort_order"], item["display_name"]))
    return _cache_public_json({"ok": True, "profiles": profiles})


@app.route('/api/public/custom-tariff-quote')
@app.route('/api/tariffs/custom-quote')
def api_public_custom_tariff_quote():
    private = request.path == "/api/tariffs/custom-quote"
    if private:
        telegram_id = _webapp_telegram_id()
        if telegram_id is None:
            return _api_error("unauthorized", 401)
    try:
        period = int(request.args.get("period_months", "3"))
        devices = int(request.args.get("device_limit", "3"))
        lte_gb = int(request.args.get("lte_quota_gb", "45"))
    except (TypeError, ValueError):
        return _api_error("invalid_custom_entitlements", 400)
    catalog = get_all_tariffs()
    selected = next((item for item in catalog
        if str(item.get("product_code") or "") == "standard"
        and int(item.get("period_months") or 0) == period), None)
    if selected is None:
        return _api_error("custom_catalog_incomplete", 503)
    try:
        quote = _custom_tariff_quote(selected, devices, lte_gb, catalog)
    except ValueError as exc:
        return _api_error(str(exc), 400)
    if private:
        from database.db_first_purchase_discount import get_first_purchase_discount_offer
        user_id = get_user_internal_id(telegram_id)
        if not user_id:
            return _api_error("user_not_found", 404)
        offer = get_first_purchase_discount_offer(user_id, allow_assign=False, surface="webapp")
        discount = _cabinet_discount_price(offer, selected, quote)
        return _api_no_store(jsonify({
            "ok": True, **quote, "discount_amount_cents": discount,
            "discount_percent": offer["discount_percent"] if discount is not None else 0,
        }))
    return _cache_public_json({"ok": True, **quote}, max_age=30)


def _append_admin_audit_best_effort(action: str, outcome: str, **kwargs: Any) -> None:
    """Never turn an already-decided admin action into a misleading retry."""
    try:
        if 'actor_id' not in kwargs and has_request_context():
            kwargs['actor_id'] = (_admin_access_context() or {}).get('actor_id')
        append_admin_audit(action, outcome, **kwargs)
    except Exception:
        logger.exception("Admin audit append failed action=%s outcome=%s", action, outcome)


def _admin_authorized(permission: Optional[str] = None) -> bool:
    context = _admin_access_context()
    if context is None:
        return False
    if not permission or role_allows(context["role"], permission):
        return True
    _append_admin_audit_best_effort(
        "rbac.denied", "denied", actor_id=context["actor_id"],
        target_type="permission", target_id=permission, metadata={"role": context["role"]},
    )
    return False


_ADMIN_LOGIN_LOCK = threading.Lock()
_ADMIN_LOGIN_ATTEMPTS: Dict[str, Deque[float]] = defaultdict(deque)


def _admin_login_allowed() -> bool:
    now = time.monotonic()
    key = request.remote_addr or "unknown"
    with _ADMIN_LOGIN_LOCK:
        attempts = _ADMIN_LOGIN_ATTEMPTS[key]
        while attempts and now - attempts[0] > 15 * 60:
            attempts.popleft()
        if len(attempts) >= 8:
            return False
        attempts.append(now)
        return True


_EMAIL_RATE_LOCK = threading.Lock()
_EMAIL_RATE: Dict[str, float] = {}


def _clean_text(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _email_code_hash(code: str, purpose: str) -> str:
    secret = BOT_TOKEN or SMTP_PASSWORD or "arcvpn-local"
    return hashlib.sha256(f"{secret}:{purpose}:{code}".encode("utf-8")).hexdigest()


def _valid_email(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}", value))


def _email_rate_allowed(email: str) -> bool:
    key = hashlib.sha256(f"{request.remote_addr}:{email.lower()}".encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _EMAIL_RATE_LOCK:
        previous = _EMAIL_RATE.get(key, 0.0)
        if now - previous < 60:
            return False
        _EMAIL_RATE[key] = now
        if len(_EMAIL_RATE) > 4096:
            cutoff = now - 900
            for old_key, stamp in list(_EMAIL_RATE.items()):
                if stamp < cutoff:
                    _EMAIL_RATE.pop(old_key, None)
    return True


def _send_email_code(email: str, code: str, purpose: str) -> bool:
    if not SMTP_HOST or not SMTP_FROM:
        return False

    subject = "Код входа в ArcVPN" if purpose == "login" else "Подтверждение email в ArcVPN"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = SMTP_FROM
    message["To"] = email
    message.set_content(
        f"Код подтверждения ArcVPN: {code}\n\n"
        "Он действует 10 минут. Если вы не запрашивали код, ничего не делайте."
    )
    title = "Вход в ArcVPN" if purpose == "login" else "Подтверждение email"
    message.add_alternative(f"""<!doctype html>
<html lang="ru"><body style="margin:0;background:#050b12;color:#f6f9fc;font-family:Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#050b12;padding:32px 12px"><tr><td align="center">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:linear-gradient(145deg,#111d2a,#08111b);border:1px solid #1e3447;border-radius:28px;overflow:hidden">
<tr><td style="padding:34px 38px 16px;font-size:23px;font-weight:800;letter-spacing:-.02em">ArcVPN</td></tr>
<tr><td style="padding:12px 38px 38px"><div style="color:#86cffa;font-size:11px;font-weight:800;letter-spacing:.13em;text-transform:uppercase">Безопасный код</div><h1 style="margin:12px 0 8px;font-size:30px;line-height:1.15">{title}</h1><p style="margin:0 0 24px;color:#aab8c6;font-size:15px;line-height:1.55">Введите этот шестизначный код в кабинете ArcVPN:</p>
<div style="padding:20px;border:1px solid #31526b;border-radius:18px;background:#091722;color:#a9e2ff;text-align:center;font-size:36px;font-weight:900;letter-spacing:.22em">{code}</div>
<p style="margin:24px 0 0;color:#8295a7;font-size:13px;line-height:1.55">Код действует 10 минут. Если вы не запрашивали его, просто проигнорируйте это письмо.</p></td></tr>
</table><p style="margin:16px 0 0;color:#536677;font-size:11px">ArcVPN · arccnet.space</p></td></tr></table>
</body></html>""", subtype="html")
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=8) as smtp:
            if SMTP_USE_TLS:
                smtp.starttls()
            if SMTP_USERNAME:
                smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
            smtp.send_message(message)
        return True
    except Exception:
        logger.exception("Не удалось отправить email-код на %s", _mask_email(email))
        return False


def _notify_support_admins(thread_id: int, telegram_id: int, body: str) -> None:
    """Передаёт новое WebApp-сообщение админам с кнопкой быстрого ответа."""
    if not BOT_TOKEN:
        return
    username = get_webapp_account(telegram_id) or {}
    user_label = username.get("username") or str(telegram_id)
    payload = {
        "text": (
            f"💬 <b>Новое сообщение ArcVPN</b>\n"
            f"Пользователь: <code>{html.escape(str(user_label))}</code>\n\n"
            f"{html.escape(body)}"
        ),
        "parse_mode": "HTML",
        "reply_markup": {
            "inline_keyboard": [[{
                "text": "Ответить",
                "callback_data": f"support_reply:{thread_id}",
            }]],
        },
    }
    endpoint = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    from bot.services.admin_recipients import admin_notification_ids
    for admin_id in admin_notification_ids():
        try:
            data = json.dumps({**payload, "chat_id": admin_id}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            logger.exception("Не удалось передать support thread %s админу %s", thread_id, admin_id)


def _notify_payment_applied(user_id: int, message: str) -> None:
    if not BOT_TOKEN:
        return
    user = get_user_by_id(user_id)
    if not user or int(user.get("telegram_id") or 0) <= 0:
        return
    payload = {
        "chat_id": int(user["telegram_id"]),
        "text": (
            "✅ <b>Оплата получена</b>\n\n"
            f"{html.escape(message or 'Подписка и выбранные лимиты обновлены.')}\n\n"
            "Обновите подписку в VPN-приложении."
        ),
        "parse_mode": "HTML",
        "reply_markup": {
            "inline_keyboard": [[{
                "text": "Открыть ArcVPN",
                "web_app": {"url": f"{WEBAPP_URL}/app/"},
            }]],
        },
    }
    try:
        endpoint = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(endpoint, data=data, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=6).read()
    except Exception:
        logger.exception("Не удалось отправить уведомление об оплате user=%s", user_id)


def _api_no_store(response: Response) -> Response:
    response.headers["Cache-Control"] = "private, no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _api_error(message: str, status: int, **extra: Any) -> Response:
    response = jsonify({"ok": False, "error": message, **extra})
    response.status_code = status
    return _api_no_store(response)


def _parse_optional_positive_int(raw: Any) -> tuple[bool, Optional[int]]:
    if raw is None:
        return True, None
    if isinstance(raw, int) and not isinstance(raw, bool):
        return (raw > 0), (raw if raw > 0 else None)
    if isinstance(raw, str) and re.fullmatch(r"\d{1,20}", raw.strip()):
        parsed = int(raw.strip())
        return (parsed > 0), (parsed if parsed > 0 else None)
    return False, None


def _import_url_for(sub_id: Optional[str]) -> Optional[str]:
    if not sub_id:
        return None
    # Pure URL construction only. Registering here used to create a new ghost
    # device on every /api/status refresh, before the user clicked Import.
    # Telegram WebView does not reliably allow custom happ:// navigation from
    # an async handler. The HTTPS bridge opens the shared link in the client.
    return f"{SUBSCRIPTION_URL.rstrip('/')}/import/{sub_id}"


def _public_links() -> Dict[str, str]:
    """Ссылки сервиса для Mini App (канал, поддержка, бот)."""
    support = get_setting("support_channel_link", "") or SUPPORT_URL
    channel = get_setting("news_channel_link", "") or ""
    username = _get_bot_username()
    return {
        "support_url": support,
        "legal_url": f"{WEBAPP_URL}/legal/user-agreement",
        "channel_url": channel,
        "bot_url": f"https://t.me/{username}" if username else "",
        "bot_username": username,
    }


@app.route('/api/status')
def api_status():
    """Статус подписок пользователя для Mini App."""
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)

    entitlements = get_user_entitlements(telegram_id)
    keys = []
    for key in get_user_keys_for_display(telegram_id):
        sub_id = key.get("sub_id")
        expires_dt = _parse_db_datetime(key.get("expires_at"))
        keys.append({
            "id": key.get("id"),
            "display_name": key.get("display_name"),
            "server_name": key.get("server_name"),
            "is_active": bool(key.get("is_active")),
            "is_trial": key.get("tariff_id") is None,
            "expires_at": key.get("expires_at"),
            "expires_at_unix": int(expires_dt.timestamp()) if expires_dt else 0,
            "traffic_used": int(key.get("traffic_used") or 0),
            "traffic_limit": int(key.get("traffic_limit") or 0),
            "online_devices": int(key.get("online_devices") or 0),
            "lte_quota_gb": int(entitlements.get("lte_quota_gb") or 0),
            "lte_used_bytes": int(entitlements.get("lte_used_bytes") or 0),
            "lte_remaining_bytes": int(entitlements.get("lte_remaining_bytes") or 0),
            "lte_cycle_reset_at": entitlements.get("lte_cycle_reset_at"),
            "has_sub": bool(sub_id),
            "import_url": _import_url_for(sub_id),
            "sub_url": shared_subscription_url(SUBSCRIPTION_URL, sub_id) if sub_id else None,
        })

    response = jsonify({
        "ok": True,
        "telegram_id": telegram_id,
        "keys": keys,
        "links": _public_links(),
    })
    return _api_no_store(response)


CUSTOM_DEVICE_CHOICES = frozenset(range(1, 16))
CUSTOM_LTE_CHOICES_GB = frozenset({0, 15, 30, 45, 75, 115, 175, 225, 500})
CUSTOM_PERIOD_CHOICES = frozenset({1, 3, 6, 12})
CUSTOM_TARIFF_PREMIUM_PERCENT = 8
CUSTOM_BYPASS_MIN_MONTHLY_RUB = 100
CUSTOM_TARIFF_ANCHORS = {
    (2, 0): "economy",
    (3, 45): "standard",
    (8, 115): "family",
}

BYPASS_ADDON_PRICES_RUB = {5: 20, 15: 35, 30: 60, 45: 90, 75: 175, 115: 290}
DEVICE_ADDON_PRICE_RUB = 25


def _custom_tariff_quote(
    selected_tariff: Dict[str, Any],
    device_limit: int,
    lte_quota_gb: int,
    catalog: Optional[Iterable[Dict[str, Any]]] = None,
) -> Dict[str, int]:
    """Price a custom plan from Economy, Standard and Family anchors."""
    devices = int(device_limit)
    lte_gb = int(lte_quota_gb)
    period = int(selected_tariff.get("period_months") or max(
        1, round(int(selected_tariff.get("duration_days") or 30) / 30),
    ))
    if devices not in CUSTOM_DEVICE_CHOICES or lte_gb not in CUSTOM_LTE_CHOICES_GB:
        raise ValueError("invalid_custom_entitlements")
    if period not in CUSTOM_PERIOD_CHOICES:
        raise ValueError("invalid_custom_period")

    anchors: Dict[str, int] = {}
    for item in catalog if catalog is not None else get_all_tariffs():
        item_period = int(item.get("period_months") or max(
            1, round(int(item.get("duration_days") or 30) / 30),
        ))
        code = str(item.get("product_code") or "standard")
        if item_period != period or code not in {"economy", "standard", "family"}:
            continue
        price = int(item.get("price_rub") or round(int(item.get("price_cents") or 0) / 100))
        if price > 0:
            anchors[code] = price
    if set(anchors) != {"economy", "standard", "family"}:
        raise ValueError("custom_catalog_incomplete")

    economy = Fraction(anchors["economy"])
    standard_delta = Fraction(anchors["standard"] - anchors["economy"])
    family_delta = Fraction(anchors["family"] - anchors["economy"])
    device_rate = standard_delta / 5
    first_bypass_rate = (standard_delta - device_rate) / 45
    upper_bypass_rate = (family_delta - 6 * device_rate - 45 * first_bypass_rate) / 70
    if first_bypass_rate < 0 or upper_bypass_rate < device_rate / 40:
        raise ValueError("custom_catalog_invalid")
    bypass_component = min(lte_gb, 45) * first_bypass_rate + max(0, lte_gb - 45) * upper_bypass_rate
    exact = economy + (devices - 2) * device_rate + bypass_component
    base_price = max(1, (exact.numerator * 2 + exact.denominator) // (2 * exact.denominator))
    anchor_code = CUSTOM_TARIFF_ANCHORS.get((devices, lte_gb))
    if anchor_code:
        price = anchors[anchor_code]
    else:
        price = (base_price * (100 + CUSTOM_TARIFF_PREMIUM_PERCENT) + 99) // 100
        if lte_gb > 0:
            price = max(price, CUSTOM_BYPASS_MIN_MONTHLY_RUB * period)
        if devices <= 3 and lte_gb <= 45:
            price = min(price, anchors["standard"] - 1)
        if devices <= 8 and lte_gb <= 115:
            price = min(price, anchors["family"] - 1)
    return {
        "period_months": period,
        "device_limit": devices,
        "lte_quota_gb": lte_gb,
        "base_price_rub": base_price,
        "price_rub": price,
        "monthly_rub": max(1, round(price / period)),
    }


def _cabinet_discount_price(offer, tariff, custom_quote=None):
    """Return the final price in kopecks, including any locked first order."""
    from database.db_first_purchase_discount import (
        compute_discounted_price_cents, is_public_commercial_tariff,
    )
    if not offer or not offer.get("has_discount") or not is_public_commercial_tariff(tariff):
        return None
    if not offer.get("early_schedule"):
        if custom_quote is None and offer.get("tariff_id") == tariff["id"]:
            return offer.get("final_amount_cents")
        return None
    if offer.get("claim_pending") or offer.get("claimed_order_id"):
        if (offer.get("claimed_tariff_id") != tariff["id"]
                or bool(offer.get("claimed_is_custom")) != (custom_quote is not None)):
            return None
        if custom_quote and (offer.get("claimed_devices") != custom_quote["device_limit"]
                             or offer.get("claimed_lte_gb") != custom_quote["lte_quota_gb"]):
            return None
        return offer.get("final_amount_cents")
    base = int((custom_quote or tariff)["price_rub"]) * 100
    return compute_discounted_price_cents(base, offer["discount_percent"])[0]


def _display_usd_rub_kopecks() -> Optional[int]:
    """Optional catalog hint only. Never fetch a rate on the checkout path."""
    try:
        with get_db() as conn:
            row = conn.execute(
                """SELECT rate FROM exchange_rates
                   WHERE currency_pair = 'USD_RUB' AND typeof(rate) = 'integer' AND rate > 0
                   AND datetime(updated_at) BETWEEN datetime('now', '-48 hours') AND datetime('now')"""
            ).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


@app.route('/api/tariffs')
def api_tariffs():
    """Каталог, цены докупки и доступность способов оплаты в кабинете."""
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)

    tariffs = []
    for t in get_all_tariffs():
        price_rub = t.get("price_rub")
        if price_rub in (None, 0):
            price_rub = round(int(t.get("price_cents") or 0) / 100)
        tariffs.append({
            "id": t.get("id"),
            "name": t.get("name"),
            "duration_days": int(t.get("duration_days") or 0),
            "price_rub": int(price_rub or 0),
            "price_stars": int(t.get("price_stars") or 0),
            "traffic_limit_gb": int(t.get("traffic_limit_gb") or 0),
            "product_code": t.get("product_code") or "standard",
            "period_months": int(t.get("period_months") or max(1, round(int(t.get("duration_days") or 30) / 30))),
            "device_limit": int(t.get("device_limit") or 2),
            "lte_quota_gb": int(t.get("lte_quota_gb") or 0),
            "lte_cycle_days": int(t.get("lte_cycle_days") or 30),
        })

    from database.db_settings import (
        get_yookassa_credentials,
        is_cryptobot_configured,
        is_heleket_configured,
    )
    ready = all(str(value or "").strip() for value in get_yookassa_credentials())
    response = jsonify({
        "ok": True, "tariffs": tariffs,
        "usd_rub_kopecks": _display_usd_rub_kopecks(),
        "addons": {
            "lte_prices_rub": BYPASS_ADDON_PRICES_RUB,
            "device_price_rub": DEVICE_ADDON_PRICE_RUB,
            "max_devices": max(CUSTOM_DEVICE_CHOICES),
        },
        "payment_methods": {
            "sbp": ready,
            "card": ready,
            "crypto": is_heleket_configured(),
            "cryptobot": is_cryptobot_configured(),
        },
    })
    return _api_no_store(response)


def _recurring_terms_for_order(order: Dict[str, Any]) -> Optional[Dict[str, int]]:
    """Preserve regular catalog renewal price for one-time discounted first purchases."""
    if order.get("offer_code") == "first_purchase_discount_10":
        amount, days = order.get("renewal_amount_cents"), order.get("renewal_period_days")
        if not amount or not days:
            return None
        return {"amount_cents": int(amount), "period_days": int(days)}
    return recurring_terms(order)


def _rub_json_from_cents(amount_cents: int) -> int | float:
    cents = int(amount_cents)
    if cents % 100 == 0:
        return cents // 100
    return float(Decimal(cents) / Decimal(100))


def _create_provider_checkout(
    method_type: str,
    *,
    amount_cents: int,
    order_id: str,
    description: str,
    telegram_id: int,
    return_url: str,
    save_payment_method: bool,
    source: str,
    prefer_mini_app: bool,
) -> Dict[str, Any]:
    if method_type == "heleket":
        payment = ASYNC_EXECUTOR.run(
            create_heleket_payment(
                amount_cents=amount_cents,
                order_id=order_id,
                return_url=return_url,
                callback_url=f"{WEBAPP_URL}/api/payments/heleket/webhook",
            ),
            timeout=45,
        )
        return {
            "provider_payment_id": str((payment or {}).get("provider_payment_id") or "").strip(),
            "confirmation_url": str((payment or {}).get("confirmation_url") or ""),
            "status": str((payment or {}).get("status") or "pending").strip(),
        }
    if method_type == "cryptobot":
        payment = ASYNC_EXECUTOR.run(
            create_cryptobot_invoice(
                amount_cents=amount_cents,
                order_id=order_id,
                description=description,
                return_url=return_url,
                prefer_mini_app=prefer_mini_app,
            ),
            timeout=45,
        )
        return {
            "provider_payment_id": str((payment or {}).get("provider_payment_id") or "").strip(),
            "confirmation_url": str((payment or {}).get("confirmation_url") or ""),
            "status": str((payment or {}).get("status") or "pending").strip(),
        }
    yookassa_amount_rub = (
        amount_cents // 100
        if amount_cents % 100 == 0
        else Decimal(amount_cents) / Decimal(100)
    )
    payment = ASYNC_EXECUTOR.run(
        create_yookassa_qr_payment(
            amount_rub=yookassa_amount_rub,
            order_id=order_id,
            description=description,
            bot_name=_get_bot_username(),
            metadata={"telegram_id": str(telegram_id), "source": source},
            return_url=return_url,
            save_payment_method=save_payment_method,
            payment_method_type=method_type,
        ),
        timeout=45,
    )
    return {
        "provider_payment_id": str((payment or {}).get("yookassa_payment_id") or "").strip(),
        "confirmation_url": str((payment or {}).get("qr_url") or ""),
        "status": str((payment or {}).get("status") or "pending").strip(),
    }


def _apply_verified_crypto_order(
    order: Dict[str, Any],
    details: Dict[str, Any],
    *,
    send_notification: bool = False,
) -> tuple[Optional[Response], Dict[str, Any]]:
    order_id = str(order["order_id"])
    provider_id = str(details.get("provider_payment_id") or order.get("provider_payment_id") or "").strip()
    verified_status = str(details.get("status") or "pending")
    fulfillment_status = order.get("fulfillment_status") or "pending"

    if verified_status in {"canceled", "expired"}:
        if order.get("offer_code") == "trial_winback_20":
            from database.db_trial_winback import release_offer
            release_offer(int(order["user_id"]), order_id)
        if order.get("offer_code") == "first_purchase_discount_10" and provider_id:
            from database.db_first_purchase_discount import reconcile_canceled_discount_order
            reconcile_canceled_discount_order(int(order["user_id"]), order_id, provider_id)
        with get_db() as conn:
            conn.execute(
                "UPDATE payments SET status = ? WHERE order_id = ? AND status = 'pending'",
                (verified_status, order_id),
            )
        return None, {
            "status": verified_status,
            "applied": False,
            "fulfillment_status": fulfillment_status,
            "review_required": False,
            "confirmation_url": None,
        }

    if verified_status != "succeeded":
        return None, {
            "status": verified_status,
            "applied": False,
            "fulfillment_status": fulfillment_status,
            "review_required": False,
            "confirmation_url": (
                details.get("confirmation_url") or order.get("provider_payment_url")
                if verified_status == "pending"
                else None
            ),
        }

    provider_order_id = str(details.get("order_id") or "").strip()
    if provider_order_id and provider_order_id != order_id:
        return _api_error("payment_order_mismatch", 409), {}
    provider_amount_cents = details.get("amount_cents")
    currency = str(details.get("currency") or "").upper()
    if currency != "RUB" or not isinstance(provider_amount_cents, int) or provider_amount_cents <= 0:
        return _api_error("invalid_provider_amount", 409), {}
    expected_order_cents = int(order.get("amount_cents") or 0)
    if expected_order_cents > 0 and provider_amount_cents < expected_order_cents:
        return _api_error("invalid_provider_amount", 409), {}
    if not record_provider_rub_amount(order_id, provider_amount_cents, currency="RUB"):
        return _api_error("payment_amount_not_recorded", 409), {}

    was_applied = (
        order.get("status") == "paid"
        and order.get("fulfillment_status") == "applied"
    )
    success, message, updated = ASYNC_EXECUTOR.run(
        process_payment_order(order_id),
        timeout=60,
    )
    if not success:
        return _api_error("payment_fulfillment_failed", 503), {}
    applied = bool(updated and updated.get("fulfillment_status") == "applied")
    fulfillment_status = (updated or {}).get("fulfillment_status") or fulfillment_status
    if send_notification and not was_applied and applied:
        threading.Thread(
            target=_notify_payment_applied,
            args=(int(order["user_id"]), message),
            daemon=True,
        ).start()
    return None, {
        "status": "succeeded",
        "applied": applied,
        "fulfillment_status": fulfillment_status,
        "review_required": fulfillment_status == "manual_review",
        "confirmation_url": None,
    }


@app.route('/api/payments/sbp', methods=['POST'])
@app.route('/api/payments/card', methods=['POST'])
@app.route('/api/payments/crypto', methods=['POST'])
@app.route('/api/payments/cryptobot', methods=['POST'])
def api_create_sbp_payment():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _api_error("invalid_payment_request", 400)
    valid_amount, expected_cents = _parse_optional_positive_int(payload.get("expected_amount_cents"))
    if not valid_amount:
        return _api_error("invalid_payment_request", 400)
    if request.path.endswith("/card"):
        method_type = "bank_card"
        expected_payment_type = "yookassa_card"
        public_method = "card"
    elif request.path.endswith("/crypto"):
        method_type = "heleket"
        expected_payment_type = "heleket"
        public_method = "crypto"
    elif request.path.endswith("/cryptobot"):
        method_type = "cryptobot"
        expected_payment_type = "cryptobot"
        public_method = "cryptobot"
    else:
        method_type = "sbp"
        expected_payment_type = "yookassa_qr"
        public_method = "sbp"
    is_crypto_gateway = method_type in {"heleket", "cryptobot"}
    prefer_mini_app = bool(request.headers.get("X-Telegram-Init-Data"))
    recurring_requested = bool(payload.get("auto_renew", False))
    if is_crypto_gateway:
        if recurring_requested:
            return _api_error("recurring_method_not_enabled", 409)
        wants_recurring = False
    else:
        recurring_setting = "yookassa_recurring_enabled" if method_type == "bank_card" else "yookassa_sbp_recurring_enabled"
        recurring_ready = get_setting(recurring_setting, "0") == "1"
        if recurring_requested and not recurring_ready:
            return _api_error("recurring_method_not_enabled", 409)
        wants_recurring = recurring_requested and recurring_ready
    addon = payload.get("addon") if isinstance(payload.get("addon"), dict) else None
    if addon:
        if any(
            payload.get(field) is not None and str(payload.get(field)).strip() != ""
            for field in (
                "discount_offer_code",
                "discount_offer_percent",
                "discount_offer_amount_cents",
                "discount_offer_tariff_id",
                "discount_offer_vpn_key_id",
            )
        ) or str(payload.get("offer_code") or "").strip() in {
            "first_purchase_discount_10",
            "first_purchase_discount_15",
            "first_purchase_discount_20",
        }:
            return _api_error("offer_not_available", 409)
        try:
            lte_gb = int(addon.get("lte_gb") or 0)
            device_units = int(addon.get("devices") or 0)
        except (TypeError, ValueError):
            return _api_error("invalid_addon", 400)
        user_id = get_user_internal_id(telegram_id)
        keys = get_user_keys_for_display(telegram_id)
        active_key = next((key for key in keys if key.get("is_active")), None)
        key_id = active_key.get("id") if active_key else None
        current = get_user_entitlements(telegram_id)
        lte_price = BYPASS_ADDON_PRICES_RUB.get(lte_gb, 0) if lte_gb else 0
        devices_valid = 0 <= device_units <= 15 - int(current.get("device_limit") or 0)
        price_rub = lte_price + device_units * DEVICE_ADDON_PRICE_RUB
        if (not user_id or not key_id or lte_gb < 0 or device_units < 0
                or (lte_gb and not lte_price) or not devices_valid or price_rub <= 0):
            return _api_error("invalid_addon", 400)
        if expected_cents is not None and expected_cents != price_rub * 100:
            return _api_error("price_changed", 409)
        order = prepare_payment_order(
            user_id=user_id, tariff_id=None,
            payment_type=expected_payment_type,
            vpn_key_id=key_id, amount_cents=int(price_rub) * 100,
            operation_type="addon_combined",
        )
        if not set_payment_addon(order["order_id"], lte_gb, device_units):
            return _api_error("payment_initialization_failed", 500)
        parts = []
        if lte_gb:
            parts.append(f"{lte_gb} ГБ обхода")
        if device_units:
            parts.append(f"{device_units} устр.")
        try:
            payment = _create_provider_checkout(
                method_type,
                amount_cents=int(price_rub) * 100,
                order_id=order["order_id"],
                description=f"ArcVPN — докупка: {' + '.join(parts)}",
                telegram_id=telegram_id,
                return_url=f"{WEBAPP_URL}/app/?payment={order['order_id']}&screen=addons",
                save_payment_method=False,
                source="webapp-addon",
                prefer_mini_app=prefer_mini_app,
            )
            if is_crypto_gateway:
                if not save_provider_payment_id(
                    order["order_id"],
                    payment["provider_payment_id"],
                    payment["confirmation_url"],
                ):
                    raise RuntimeError("Could not persist crypto provider payment id")
            else:
                save_yookassa_payment_id(order["order_id"], payment["provider_payment_id"])
        except Exception:
            logger.exception("Не удалось создать платёж докупки (%s) для user=%s", public_method, telegram_id)
            return _api_error("payment_provider_unavailable", 503)
        return _api_no_store(jsonify({"ok": True, "order_id": order["order_id"],
            "confirmation_url": payment["confirmation_url"], "status": payment["status"],
            "amount_rub": int(price_rub), "payment_method": public_method,
            "addon": {"lte_gb": lte_gb, "devices": device_units}}))
    try:
        tariff_id = int(payload.get("tariff_id"))
        devices = int(payload.get("devices") or 0)
        lte_gb = int(payload.get("lte_gb") or 0)
    except (TypeError, ValueError):
        return _api_error("invalid_payment_request", 400)
    tariff = get_tariff_by_id(tariff_id)
    user_id = get_user_internal_id(telegram_id)
    if not tariff or not user_id:
        return _api_error("tariff_or_user_not_found", 404)
    is_custom = payload.get("custom") is True
    if is_custom:
        try:
            quote = _custom_tariff_quote(tariff, devices, lte_gb)
        except ValueError as exc:
            return _api_error(str(exc), 400)
        devices = quote["device_limit"]
        lte_gb = quote["lte_quota_gb"]
        price_rub = quote["price_rub"]
    else:
        devices = int(tariff.get("device_limit") or 2)
        lte_gb = int(tariff.get("lte_quota_gb") or 0)
        price_rub = int(tariff.get("price_rub") or 0)
        if price_rub <= 0:
            price_rub = round(int(tariff.get("price_cents") or 0) / 100)
    if price_rub <= 0:
        return _api_error("invalid_amount", 400)
    base_cents = int(price_rub) * 100
    total_cents = base_cents
    discount_rub = 0
    discount_cents = 0
    promocode = None
    promo_code = str(payload.get("promocode") or "").strip().upper()
    offer_code = str(payload.get("offer_code") or "").strip()
    discount_offer_code = str(payload.get("discount_offer_code") or "").strip()
    _discount_offer_codes = {
        "first_purchase_discount_10",
        "first_purchase_discount_15",
        "first_purchase_discount_20",
    }
    if offer_code in _discount_offer_codes and not discount_offer_code:
        discount_offer_code = offer_code

    parsed_offer_key_id = None
    if offer_code == "trial_pre_expiry_std_1m":
        ok_offer_key, parsed_offer_key_id = _parse_optional_positive_int(payload.get("offer_vpn_key_id"))
        if not ok_offer_key:
            return _api_error("invalid_payment_request", 400)

    ok_discount_key, parsed_discount_key_id = _parse_optional_positive_int(payload.get("discount_offer_vpn_key_id"))
    if not ok_discount_key:
        return _api_error("invalid_payment_request", 400)
    ok_direct_key, parsed_direct_key_id = _parse_optional_positive_int(payload.get("vpn_key_id"))
    if not ok_direct_key:
        return _api_error("invalid_payment_request", 400)
    if parsed_discount_key_id is not None and parsed_direct_key_id is not None and parsed_discount_key_id != parsed_direct_key_id:
        return _api_error("offer_not_available", 409)
    if parsed_discount_key_id is None and parsed_direct_key_id is not None:
        parsed_discount_key_id = parsed_direct_key_id
    ok_discount_tariff, parsed_discount_tariff_id = _parse_optional_positive_int(payload.get("discount_offer_tariff_id"))
    if not ok_discount_tariff:
        return _api_error("invalid_payment_request", 400)
    ok_discount_percent, parsed_discount_percent = _parse_optional_positive_int(payload.get("discount_offer_percent"))
    if not ok_discount_percent:
        return _api_error("invalid_payment_request", 400)
    ok_discount_amount, parsed_discount_amount_cents = _parse_optional_positive_int(payload.get("discount_offer_amount_cents"))
    if not ok_discount_amount:
        return _api_error("invalid_payment_request", 400)
    if (
        offer_code in _discount_offer_codes
        and parsed_discount_key_id is None
        and payload.get("offer_vpn_key_id") is not None
    ):
        ok_alt_key, parsed_discount_key_id = _parse_optional_positive_int(payload.get("offer_vpn_key_id"))
        if not ok_alt_key:
            return _api_error("invalid_payment_request", 400)

    if discount_offer_code and discount_offer_code not in _discount_offer_codes:
        return _api_error("offer_not_available", 409)
    if discount_offer_code == "first_purchase_discount_15":
        if parsed_discount_percent is not None and parsed_discount_percent != 15:
            return _api_error("offer_not_available", 409)
        parsed_discount_percent = 15
    elif discount_offer_code == "first_purchase_discount_20":
        if parsed_discount_percent is not None and parsed_discount_percent != 20:
            return _api_error("offer_not_available", 409)
        parsed_discount_percent = 20

    explicit_discount = (
        discount_offer_code in _discount_offer_codes
        or parsed_discount_percent is not None
        or parsed_discount_amount_cents is not None
    )
    explicit_pilot_context = (
        explicit_discount
        or parsed_discount_key_id is not None
        or parsed_discount_tariff_id is not None
    )

    if promo_code and explicit_discount:
        return _api_error("offer_not_available", 409)
    if parsed_discount_tariff_id is not None and parsed_discount_tariff_id != tariff_id:
        return _api_error("offer_not_available", 409)

    pre_expiry_offer = None
    if offer_code == "trial_pre_expiry_std_1m":
        from database.db_trial_pre_expiry import get_trial_pre_expiry_offer
        pre_expiry_offer = get_trial_pre_expiry_offer(user_id, record_eligible=True, surface="webapp")
        if (
            not pre_expiry_offer
            or is_custom
            or int(tariff_id) != int(pre_expiry_offer["tariff_id"])
            or (
                parsed_offer_key_id is not None
                and parsed_offer_key_id != int(pre_expiry_offer["vpn_key_id"])
            )
        ):
            return _api_error("offer_not_available", 409)

    if promo_code:
        from database.db_trial_winback import OFFER_CODE, offer_discount
        if promo_code == OFFER_CODE:
            if not offer_discount(user_id, tariff, custom=is_custom):
                return _api_error("offer_not_available", 409)
            discount_rub = min(price_rub - 1, price_rub * 20 // 100)
            wants_recurring = False
        else:
            from database.db_promocodes import is_promocode_valid, compute_discount_rub
            valid, promo_error, promocode = is_promocode_valid(promo_code, user_id)
            if not valid:
                return _api_error(promo_error or "invalid_promocode", 400)
            discount_rub = min(price_rub - 1, int(compute_discount_rub(promocode, price_rub) or 0))
        discount_cents = int(discount_rub) * 100
        total_cents = max(100, base_cents - discount_cents)

    discount_pilot_offer = None
    apply_first_purchase_discount = False
    if not promo_code:
        from database.db_first_purchase_discount import (
            compute_discounted_price_cents,
            get_first_purchase_discount_offer,
            is_public_commercial_tariff,
            is_standard_monthly_tariff,
        )

        def _early_discount_amounts(offer_obj: Dict[str, Any]) -> tuple[int, int]:
            if (
                offer_obj.get("claim_pending")
                and offer_obj.get("claimed_tariff_id") == tariff_id
                and bool(offer_obj.get("claimed_is_custom")) == is_custom
                and (
                    not is_custom
                    or (
                        offer_obj.get("claimed_devices") == devices
                        and offer_obj.get("claimed_lte_gb") == lte_gb
                    )
                )
                and offer_obj.get("final_amount_cents") is not None
                and offer_obj.get("discount_cents") is not None
            ):
                return int(offer_obj["final_amount_cents"]), int(offer_obj["discount_cents"])
            return compute_discounted_price_cents(base_cents, int(offer_obj.get("discount_percent") or 0))

        if explicit_discount:
            if not is_public_commercial_tariff(tariff):
                return _api_error("offer_not_available", 409)
            try:
                discount_pilot_offer = get_first_purchase_discount_offer(
                    user_id, allow_assign=True, surface="webapp"
                )
            except Exception:
                logger.exception(
                    "First-purchase discount lookup failed during explicit discount checkout for user=%s",
                    user_id,
                )
                return _api_error("offer_temporarily_unavailable", 503)
            if not discount_pilot_offer or not discount_pilot_offer.get("has_discount"):
                return _api_error("offer_not_available", 409)
            if discount_pilot_offer.get("early_schedule"):
                active_percent = int(discount_pilot_offer.get("discount_percent") or 0)
                active_offer_code = str(discount_pilot_offer.get("offer_code") or "")
                if (
                    (discount_offer_code and discount_offer_code != active_offer_code)
                    or (parsed_discount_percent is not None and parsed_discount_percent != active_percent)
                    or (
                        parsed_discount_key_id is not None
                        and (
                            discount_pilot_offer.get("vpn_key_id") is None
                            or parsed_discount_key_id != int(discount_pilot_offer["vpn_key_id"])
                        )
                    )
                ):
                    return _api_error("offer_not_available", 409)
                calc_final_cents, calc_discount_cents = _early_discount_amounts(discount_pilot_offer)
                if calc_discount_cents <= 0:
                    return _api_error("offer_not_available", 409)
                if (
                    parsed_discount_amount_cents is not None
                    and parsed_discount_amount_cents != calc_final_cents
                ):
                    return _api_error("offer_not_available", 409)
                apply_first_purchase_discount = True
                discount_cents = calc_discount_cents
                total_cents = calc_final_cents
            else:
                if is_custom or not is_standard_monthly_tariff(tariff):
                    return _api_error("offer_not_available", 409)
                if (
                    (
                        discount_pilot_offer.get("sequence_mode")
                        and discount_offer_code
                        and discount_offer_code != discount_pilot_offer.get("offer_code")
                        and parsed_discount_percent is None
                    )
                    or int(tariff_id) != int(discount_pilot_offer["tariff_id"])
                    or (
                        parsed_discount_percent is not None
                        and parsed_discount_percent != int(discount_pilot_offer.get("discount_percent") or 0)
                    )
                    or (
                        parsed_discount_amount_cents is not None
                        and parsed_discount_amount_cents != int(discount_pilot_offer.get("final_amount_cents") or 0)
                    )
                    or (
                        parsed_discount_key_id is not None
                        and (
                            discount_pilot_offer.get("vpn_key_id") is None
                            or parsed_discount_key_id != int(discount_pilot_offer["vpn_key_id"])
                        )
                    )
                ):
                    return _api_error("offer_not_available", 409)
                apply_first_purchase_discount = True
                discount_cents = int(discount_pilot_offer["discount_cents"])
                total_cents = int(discount_pilot_offer["final_amount_cents"])
        elif explicit_pilot_context:
            if not is_public_commercial_tariff(tariff):
                return _api_error("offer_not_available", 409)
            try:
                discount_pilot_offer = get_first_purchase_discount_offer(
                    user_id, allow_assign=False, surface="webapp"
                )
            except Exception:
                logger.exception(
                    "First-purchase pilot lookup failed during explicit pilot checkout for user=%s",
                    user_id,
                )
                return _api_error("offer_temporarily_unavailable", 503)
            if not discount_pilot_offer:
                return _api_error("offer_not_available", 409)
            if discount_pilot_offer.get("early_schedule"):
                if (
                    parsed_discount_key_id is not None
                    and (
                        discount_pilot_offer.get("vpn_key_id") is None
                        or parsed_discount_key_id != int(discount_pilot_offer["vpn_key_id"])
                    )
                ):
                    return _api_error("offer_not_available", 409)
                if discount_pilot_offer.get("has_discount"):
                    calc_final_cents, calc_discount_cents = _early_discount_amounts(discount_pilot_offer)
                    if calc_discount_cents > 0:
                        apply_first_purchase_discount = True
                        discount_cents = calc_discount_cents
                        total_cents = calc_final_cents
            else:
                if is_custom or not is_standard_monthly_tariff(tariff):
                    return _api_error("offer_not_available", 409)
                if (
                    int(tariff_id) != int(discount_pilot_offer["tariff_id"])
                    or (
                        parsed_discount_key_id is not None
                        and (
                            discount_pilot_offer.get("vpn_key_id") is None
                            or parsed_discount_key_id != int(discount_pilot_offer["vpn_key_id"])
                        )
                    )
                ):
                    return _api_error("offer_not_available", 409)
                if discount_pilot_offer.get("has_discount"):
                    apply_first_purchase_discount = True
                    discount_cents = int(discount_pilot_offer["discount_cents"])
                    total_cents = int(discount_pilot_offer["final_amount_cents"])
        elif is_public_commercial_tariff(tariff):
            try:
                candidate_discount = get_first_purchase_discount_offer(
                    user_id, allow_assign=False, surface="webapp"
                )
            except Exception:
                logger.warning(
                    "Optional first-purchase discount lookup failed during ordinary checkout for user=%s",
                    user_id,
                    exc_info=True,
                )
                candidate_discount = None
            if candidate_discount and candidate_discount.get("has_discount"):
                if candidate_discount.get("early_schedule"):
                    calc_final_cents, calc_discount_cents = _early_discount_amounts(candidate_discount)
                    if calc_discount_cents > 0:
                        discount_pilot_offer = candidate_discount
                        apply_first_purchase_discount = True
                        discount_cents = calc_discount_cents
                        total_cents = calc_final_cents
                elif (
                    not is_custom
                    and is_standard_monthly_tariff(tariff)
                    and int(tariff_id) == int(candidate_discount["tariff_id"])
                ):
                    discount_pilot_offer = candidate_discount
                    apply_first_purchase_discount = True
                    discount_cents = int(candidate_discount["discount_cents"])
                    total_cents = int(candidate_discount["final_amount_cents"])

    if expected_cents is not None and expected_cents != total_cents:
        return _api_error("price_changed", 409)

    if pre_expiry_offer:
        key_id = int(pre_expiry_offer["vpn_key_id"])
    elif discount_pilot_offer and discount_pilot_offer.get("vpn_key_id"):
        key_id = int(discount_pilot_offer["vpn_key_id"])
    else:
        keys = get_user_keys_for_display(telegram_id)
        key_id = keys[0].get("id") if keys else None

    reusing_discount_order = False
    order = None
    if apply_first_purchase_discount and discount_pilot_offer and discount_pilot_offer.get("claimed_order_id") is not None:
        from database.db_first_purchase_discount import acquire_unconfirmed_discount_order_for_retry
        claimed_oid = str(discount_pilot_offer["claimed_order_id"])
        try:
            retry_state, existing_order = acquire_unconfirmed_discount_order_for_retry(
                user_id,
                claimed_oid,
                tariff_id=tariff_id,
                payment_type=expected_payment_type,
                amount_cents=total_cents,
                vpn_key_id=key_id,
                auto_renew_requested=wants_recurring,
                is_custom_tariff=is_custom,
                devices=devices,
                lte_gb=lte_gb,
            )
        except Exception:
            logger.exception("Failed to inspect claimed discount order for user=%s", user_id)
            return _api_error("offer_temporarily_unavailable", 503)
        if retry_state == "retry" and existing_order is not None:
            order = existing_order
            reusing_discount_order = True
        elif retry_state == "pending_reconciliation":
            return _api_error("payment_reconciliation_pending", 409, order_id=claimed_oid)
        else:
            return _api_error("offer_not_available", 409)

    if not reusing_discount_order:
        order = prepare_payment_order(
            user_id=user_id, tariff_id=tariff_id, payment_type=expected_payment_type,
            vpn_key_id=key_id, amount_cents=total_cents,
            operation_type="renew" if key_id else "new", promocode_id=promocode.get("id") if promocode else None,
        )
    _track_pre_expiry_order = False
    try:
        from database.db_trial_pre_expiry import (
            get_trial_pre_expiry_offer,
            is_user_recorded_eligible,
            safe_record_offer_event,
        )
        _track_pre_expiry_order = bool(
            pre_expiry_offer
            or is_user_recorded_eligible(user_id)
            or get_trial_pre_expiry_offer(user_id, record_eligible=True, surface="webapp")
        )
        if _track_pre_expiry_order and not reusing_discount_order:
            safe_record_offer_event(user_id, "order_created", surface="webapp", order_id=order["order_id"])
    except Exception:
        logger.warning("Pre-expiry order_created telemetry failed for order=%s", order["order_id"], exc_info=True)
    if not reusing_discount_order:
        if promo_code == "ARCTRIAL20":
            from database.db_trial_winback import claim_offer
            if not claim_offer(user_id, order["order_id"], discount_rub):
                with get_db() as conn:
                    conn.execute("UPDATE payments SET status='canceled' WHERE order_id=? AND status='pending'",
                                 (order["order_id"],))
                return _api_error("offer_not_available", 409)
        if apply_first_purchase_discount:
            from database.db_first_purchase_discount import claim_discount_offer
            try:
                claimed = claim_discount_offer(
                    user_id,
                    order["order_id"],
                    discount_cents=discount_cents,
                    renewal_amount_cents=base_cents,
                    renewal_period_days=int(tariff.get("duration_days") or 30),
                    expected_discount_percent=int(discount_pilot_offer["discount_percent"]) if discount_pilot_offer else None,
                )
            except Exception:
                logger.exception("Failed to claim first-purchase discount for user=%s order=%s", user_id, order["order_id"])
                return _api_error("offer_temporarily_unavailable", 503)
            if not claimed:
                with get_db() as conn:
                    conn.execute("UPDATE payments SET status='canceled' WHERE order_id=? AND status='pending'",
                                 (order["order_id"],))
                return _api_error("offer_not_available", 409)
        if is_custom:
            with get_db() as conn:
                conn.execute("UPDATE payments SET is_custom_tariff=1 WHERE order_id=? AND status='pending'", (order["order_id"],))
        if wants_recurring:
            with get_db() as conn:
                conn.execute("UPDATE payments SET auto_renew_requested=1 WHERE order_id=?", (order["order_id"],))
        if not set_payment_requested_entitlements(order["order_id"], devices, lte_gb):
            logger.error("Не удалось сохранить add-ons заказа %s", order["order_id"])
            if promo_code == "ARCTRIAL20":
                from database.db_trial_winback import release_offer
                release_offer(user_id, order["order_id"])
            if apply_first_purchase_discount:
                from database.db_first_purchase_discount import release_discount_claim
                release_discount_claim(user_id, order["order_id"])
            return _api_error("payment_initialization_failed", 500)
    try:
        payment = _create_provider_checkout(
            method_type,
            amount_cents=total_cents,
            order_id=order["order_id"],
            description="ArcVPN — свой тариф" if is_custom else f"ArcVPN — {tariff.get('name') or 'подписка'}",
            telegram_id=telegram_id,
            return_url=f"{WEBAPP_URL}/app/?payment={order['order_id']}",
            save_payment_method=wants_recurring,
            source="webapp",
            prefer_mini_app=prefer_mini_app,
        )
    except Exception as exc:
        logger.exception("Не удалось создать платёж (%s) для user=%s", public_method, telegram_id)
        if promo_code == "ARCTRIAL20":
            from database.db_trial_winback import release_offer
            release_offer(user_id, order["order_id"])
        if apply_first_purchase_discount:
            if isinstance(exc, PaymentPreCallError) and not reusing_discount_order:
                from database.db_first_purchase_discount import release_discount_claim
                release_discount_claim(user_id, order["order_id"])
                return _api_error("payment_provider_unavailable", 503)
            from database.db_first_purchase_discount import mark_discount_order_unconfirmed
            mark_discount_order_unconfirmed(user_id, order["order_id"])
            return _api_error("payment_reconciliation_pending", 503, order_id=order["order_id"])
        return _api_error("payment_provider_unavailable", 503)

    provider_payment_id = str((payment or {}).get("provider_payment_id") or "").strip()
    provider_status = str((payment or {}).get("status") or "pending").strip()
    confirmation_url = str((payment or {}).get("confirmation_url") or "")
    saved_provider_id = False
    if provider_payment_id:
        try:
            save_result = (
                save_provider_payment_id(order["order_id"], provider_payment_id, confirmation_url)
                if is_crypto_gateway
                else save_yookassa_payment_id(order["order_id"], provider_payment_id)
            )
            saved_provider_id = save_result is not False
        except Exception:
            logger.exception(
                "Не удалось сохранить provider_payment_id (%s) для order=%s user=%s",
                public_method,
                order["order_id"],
                telegram_id,
            )
            saved_provider_id = False
    if not saved_provider_id:
        if apply_first_purchase_discount:
            from database.db_first_purchase_discount import mark_discount_order_unconfirmed
            mark_discount_order_unconfirmed(user_id, order["order_id"])
            return _api_error("payment_reconciliation_pending", 503, order_id=order["order_id"])
        return _api_error("payment_provider_unavailable", 503)

    if apply_first_purchase_discount:
        from database.db_first_purchase_discount import clear_discount_order_unconfirmed
        clear_discount_order_unconfirmed(user_id, order["order_id"])
        if provider_status in {"canceled", "expired"}:
            from database.db_first_purchase_discount import reconcile_canceled_discount_order
            reconcile_canceled_discount_order(user_id, order["order_id"], provider_payment_id)
            return _api_error("payment_canceled", 409, order_id=order["order_id"])
        if provider_status == "succeeded":
            return _api_error("payment_reconciliation_pending", 409, order_id=order["order_id"])
    # Isolated from provider checkout: telemetry failure must never fail a created provider payment.
    if _track_pre_expiry_order:
        try:
            from database.db_trial_pre_expiry import safe_record_offer_event
            safe_record_offer_event(
                user_id,
                "provider_payment_created",
                surface="webapp",
                order_id=order["order_id"],
            )
        except Exception:
            logger.warning("Pre-expiry provider_payment_created telemetry failed for order=%s", order["order_id"], exc_info=True)
    return _api_no_store(jsonify({
        "ok": True, "order_id": order["order_id"],
        "confirmation_url": confirmation_url, "status": provider_status,
        "payment_method": public_method,
        "amount_rub": _rub_json_from_cents(total_cents),
        "base_amount_rub": _rub_json_from_cents(base_cents),
        "discount_rub": _rub_json_from_cents(discount_cents),
        "final_amount_rub": _rub_json_from_cents(total_cents),
        "amount_cents": total_cents,
        "base_amount_cents": base_cents,
        "discount_cents": discount_cents,
        "discount_percent": int(discount_pilot_offer["discount_percent"]) if (apply_first_purchase_discount and discount_pilot_offer) else 0,
        "final_amount_cents": total_cents,
        "offer_code": (
            discount_pilot_offer.get("offer_code")
            if (apply_first_purchase_discount and discount_pilot_offer and discount_pilot_offer.get("early_schedule"))
            else ("first_purchase_discount_10" if apply_first_purchase_discount else None)
        ),
        "custom": is_custom, "devices": devices, "lte_gb": lte_gb,
    }))


@app.route('/api/payments/yookassa/webhook', methods=['POST'])
def api_yookassa_webhook():
    """Verify YooKassa events with the provider before applying an order."""
    payload = request.get_json(silent=True) or {}
    event = str(payload.get("event") or "")
    payment = payload.get("object") if isinstance(payload.get("object"), dict) else {}
    provider_id = str(payment.get("id") or "")
    if event not in {"payment.succeeded", "payment.canceled", "payment.waiting_for_capture"}:
        return jsonify({"ok": True, "ignored": True})
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", provider_id):
        return _api_error("invalid_webhook", 400)

    order = find_order_by_yookassa_id(provider_id)
    if not order:
        logger.warning("YooKassa webhook для неизвестного payment %s", _mask_token(provider_id))
        return _api_error("payment_not_found", 404)
    if event == "payment.canceled":
        if order.get("offer_code") == "email_paid_trial":
            update_email_paid_trial_claim(order["order_id"], "canceled")
        if order.get("offer_code") == "trial_winback_20":
            from database.db_trial_winback import release_offer
            release_offer(int(order["user_id"]), order["order_id"])
        if order.get("offer_code") == "first_purchase_discount_10":
            try:
                details = ASYNC_EXECUTOR.run(get_yookassa_payment_details(provider_id), timeout=15)
                if str(details.get("status") or "") == "canceled":
                    from database.db_first_purchase_discount import reconcile_canceled_discount_order
                    reconcile_canceled_discount_order(int(order["user_id"]), order["order_id"], provider_id)
            except Exception:
                logger.warning("Discount cancel verification failed for order=%s", order["order_id"], exc_info=True)
        return jsonify({"ok": True, "status": "canceled"})
    if event != "payment.succeeded":
        return jsonify({"ok": True, "status": event.removeprefix("payment.")})

    was_applied = (
        order.get("status") == "paid"
        and order.get("fulfillment_status") == "applied"
    )
    try:
        payment_details = ASYNC_EXECUTOR.run(get_yookassa_payment_details(provider_id), timeout=45)
        verified_status = str(payment_details.get("status") or "pending")
        if verified_status != "succeeded":
            logger.warning(
                "YooKassa webhook status mismatch: payment=%s api=%s",
                _mask_token(provider_id),
                verified_status,
            )
            return _api_error("payment_not_confirmed", 409)
        try:
            provider_amount_cents = int(
                (Decimal(str((payment_details.get("amount") or {}).get("value"))) * 100)
                .quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
        except (InvalidOperation, TypeError, ValueError):
            return _api_error("invalid_provider_amount", 409)
        if not record_yookassa_amount(order["order_id"], provider_amount_cents,
                                      currency=(payment_details.get("amount") or {}).get("currency")):
            return _api_error("payment_amount_not_recorded", 409)
        order = find_order_by_order_id(order["order_id"]) or order
        if order.get("offer_code") == "email_paid_trial":
            update_email_paid_trial_claim(order["order_id"], "paid")
        payment_method = payment_details.get("payment_method") or {}
        if bool(payment_method.get("saved")) and int(order.get("auto_renew_requested") or 0) and (terms := _recurring_terms_for_order(order)):
            method_type = str(payment_method.get("type") or "bank_card")
            card = payment_method.get("card") or {}
            title = (
                f"Карта •••• {card.get('last4')}" if card.get("last4")
                else "СБП" if method_type == "sbp"
                else "Сохранённый способ оплаты"
            )
            save_recurring_method(
                int(order["user_id"]), str(payment_method.get("id") or ""), method_type, title,
                vpn_key_id=order.get("vpn_key_id"), tariff_id=order.get("tariff_id"),
                amount_cents=terms["amount_cents"], period_days=terms["period_days"],
            )
        success, message, updated = ASYNC_EXECUTOR.run(
            process_payment_order(order["order_id"]),
            timeout=60,
        )
        if not success:
            return _api_error("payment_fulfillment_failed", 503)
        if not was_applied and updated and updated.get("fulfillment_status") == "applied":
            threading.Thread(
                target=_notify_payment_applied,
                args=(int(order["user_id"]), message),
                daemon=True,
            ).start()
        return jsonify({
            "ok": True,
            "status": "succeeded",
            "applied": bool(updated and updated.get("fulfillment_status") == "applied"),
        })
    except Exception:
        logger.exception("Ошибка YooKassa webhook payment=%s", _mask_token(provider_id))
        return _api_error("payment_webhook_retry", 503)


@app.route('/api/payments/heleket/webhook', methods=['POST'])
def api_heleket_webhook():
    """Verify Heleket signature and live invoice status before fulfilling an order."""
    from database.db_settings import get_heleket_credentials

    _, api_key = get_heleket_credentials()
    if not api_key:
        return _api_error("payment_provider_unavailable", 503)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not verify_heleket_webhook_signature(payload, api_key):
        return _api_error("invalid_webhook_signature", 401)
    provider_id = str(payload.get("uuid") or "").strip()
    order_id_hint = str(payload.get("order_id") or "").strip()
    order = find_order_by_provider_id("heleket", provider_id) if provider_id else None
    if not order and order_id_hint:
        candidate = find_order_by_order_id(order_id_hint)
        if candidate and candidate.get("payment_type") == "heleket":
            order = candidate
    if not order:
        logger.warning("Heleket webhook для неизвестного платежа %s", _mask_token(provider_id or order_id_hint))
        return _api_error("payment_not_found", 404)
    try:
        details = ASYNC_EXECUTOR.run(
            get_heleket_payment_details(
                provider_id or str(order.get("provider_payment_id") or ""),
                order_id=order["order_id"],
            ),
            timeout=45,
        )
        err, state = _apply_verified_crypto_order(order, details, send_notification=True)
        if err is not None:
            return err
        return jsonify({"ok": True, "status": state["status"], "applied": state["applied"]})
    except Exception:
        logger.exception("Ошибка Heleket webhook order=%s", order.get("order_id"))
        return _api_error("payment_webhook_retry", 503)


@app.route('/api/payments/cryptobot/webhook', methods=['POST'])
def api_cryptobot_webhook():
    """Verify CryptoBot HMAC signature and live invoice state before fulfillment."""
    from database.db_settings import get_cryptobot_token

    token = get_cryptobot_token()
    if not token:
        return _api_error("payment_provider_unavailable", 503)
    raw_body = request.get_data(cache=True)
    signature = request.headers.get("Crypto-Pay-API-Signature", "")
    if not verify_cryptobot_webhook_signature(raw_body, signature, token):
        return _api_error("invalid_webhook_signature", 401)
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return _api_error("invalid_webhook", 400)
    if str(body.get("update_type") or "") != "invoice_paid":
        return jsonify({"ok": True, "ignored": True})
    invoice = body.get("payload") if isinstance(body.get("payload"), dict) else {}
    invoice_id = str(invoice.get("invoice_id") or "").strip()
    order_id_hint = str(invoice.get("payload") or "").strip()
    order = find_order_by_provider_id("cryptobot", invoice_id) if invoice_id else None
    if not order and order_id_hint:
        candidate = find_order_by_order_id(order_id_hint)
        if candidate and candidate.get("payment_type") == "cryptobot":
            order = candidate
    if not order:
        logger.warning("CryptoBot webhook для неизвестного инвойса %s", _mask_token(invoice_id or order_id_hint))
        return _api_error("payment_not_found", 404)
    try:
        details = ASYNC_EXECUTOR.run(
            get_cryptobot_invoice_details(invoice_id or str(order.get("provider_payment_id") or "")),
            timeout=45,
        )
        err, state = _apply_verified_crypto_order(order, details, send_notification=True)
        if err is not None:
            return err
        return jsonify({"ok": True, "status": state["status"], "applied": state["applied"]})
    except Exception:
        logger.exception("Ошибка CryptoBot webhook order=%s", order.get("order_id"))
        return _api_error("payment_webhook_retry", 503)


@app.route('/api/payments/<order_id>', methods=['GET'])
@app.route('/api/payments/sbp/<order_id>', methods=['GET'])
@app.route('/api/payments/crypto/<order_id>', methods=['GET'])
@app.route('/api/payments/cryptobot/<order_id>', methods=['GET'])
def api_sbp_payment_status(order_id: str):
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    order = find_order_by_order_id(order_id)
    user_id = get_user_internal_id(telegram_id)
    if not order or not user_id or int(order.get("user_id") or 0) != int(user_id):
        return _api_error("payment_not_found", 404)
    if order.get("status") == "paid" and order.get("fulfillment_status") == "applied":
        return _api_no_store(jsonify({
            "ok": True,
            "status": "succeeded",
            "applied": True,
            "fulfillment_status": "applied",
            "offer_code": order.get("offer_code"),
        }))
    payment_type = str(order.get("payment_type") or "")
    if payment_type in {"heleket", "cryptobot"}:
        if order.get("status") in {"canceled", "expired"}:
            return _api_no_store(jsonify({
                "ok": True,
                "status": str(order["status"]),
                "applied": False,
                "fulfillment_status": order.get("fulfillment_status") or "pending",
                "review_required": False,
                "offer_code": order.get("offer_code"),
                "confirmation_url": None,
            }))
        provider_id = str(order.get("provider_payment_id") or "").strip()
        if not provider_id:
            return _api_error("payment_not_initialized", 409)
        try:
            details = ASYNC_EXECUTOR.run(
                get_crypto_payment_details(
                    payment_type,
                    provider_id,
                    order_id=order_id,
                    prefer_mini_app=bool(request.headers.get("X-Telegram-Init-Data")),
                ),
                timeout=45,
            )
            err, state = _apply_verified_crypto_order(order, details, send_notification=True)
            if err is not None:
                return err
            return _api_no_store(jsonify({
                "ok": True,
                "status": state["status"],
                "applied": state["applied"],
                "fulfillment_status": state["fulfillment_status"],
                "review_required": state["review_required"],
                "offer_code": order.get("offer_code"),
                "confirmation_url": state["confirmation_url"],
            }))
        except Exception:
            logger.exception("Не удалось проверить криптоплатёж %s (%s)", order_id, payment_type)
            return _api_error("payment_status_unavailable", 503)
    provider_id = order.get("yookassa_payment_id")
    if not provider_id:
        return _api_error("payment_not_initialized", 409)
    try:
        payment_details = ASYNC_EXECUTOR.run(get_yookassa_payment_details(provider_id), timeout=45)
        status = str(payment_details.get("status") or "pending")
        applied = False
        fulfillment_status = order.get("fulfillment_status") or "pending"
        if status == "canceled" and order.get("offer_code") == "email_paid_trial":
            update_email_paid_trial_claim(order_id, "canceled")
        if status == "canceled" and order.get("offer_code") == "trial_winback_20":
            from database.db_trial_winback import release_offer
            release_offer(int(order["user_id"]), order_id)
        if status == "canceled" and order.get("offer_code") == "first_purchase_discount_10":
            from database.db_first_purchase_discount import reconcile_canceled_discount_order
            reconcile_canceled_discount_order(int(order["user_id"]), order_id, provider_id)
        if status == "succeeded":
            try:
                provider_amount_cents = int(
                    (Decimal(str((payment_details.get("amount") or {}).get("value"))) * 100)
                    .quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                )
            except (InvalidOperation, TypeError, ValueError):
                return _api_error("invalid_provider_amount", 409)
            if not record_yookassa_amount(order_id, provider_amount_cents,
                                          currency=(payment_details.get("amount") or {}).get("currency")):
                return _api_error("payment_amount_not_recorded", 409)
            order = find_order_by_order_id(order_id) or order
            if order.get("offer_code") == "email_paid_trial":
                update_email_paid_trial_claim(order_id, "paid")
            payment_method = payment_details.get("payment_method") or {}
            if bool(payment_method.get("saved")) and int(order.get("auto_renew_requested") or 0) and (terms := _recurring_terms_for_order(order)):
                method_type = str(payment_method.get("type") or "bank_card")
                card = payment_method.get("card") or {}
                title = f"Карта •••• {card.get('last4')}" if card.get("last4") else "СБП" if method_type == "sbp" else "Сохранённый способ оплаты"
                save_recurring_method(
                    int(order["user_id"]), str(payment_method.get("id") or ""), method_type, title,
                    vpn_key_id=order.get("vpn_key_id"), tariff_id=order.get("tariff_id"),
                    amount_cents=terms["amount_cents"], period_days=terms["period_days"],
                )
            success, _, updated = ASYNC_EXECUTOR.run(process_payment_order(order_id), timeout=45)
            applied = bool(success and updated and updated.get("fulfillment_status") == "applied")
            fulfillment_status = (updated or {}).get("fulfillment_status") or fulfillment_status
        return _api_no_store(jsonify({
            "ok": True,
            "status": status,
            "applied": applied,
            "fulfillment_status": fulfillment_status,
            "review_required": status == "succeeded" and fulfillment_status == "manual_review",
            "offer_code": order.get("offer_code"),
            # Only the verified owner can resume the provider's current checkout.
            "confirmation_url": ((payment_details.get("confirmation") or {}).get("confirmation_url")
                                 if status == "pending" else None),
        }))
    except Exception:
        logger.exception("Не удалось проверить СБП-платёж %s", order_id)
        return _api_error("payment_status_unavailable", 503)


@app.route('/api/billing/recurring', methods=['GET', 'DELETE'])
def api_recurring_payment_method():
    """Show or revoke a saved method without a support request."""
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    account = get_webapp_account(telegram_id)
    if not account:
        return _api_error("account_not_found", 404)
    user_id = int(account["id"])
    if request.method == 'DELETE':
        disabled = disable_recurring_methods(user_id)
        return _api_no_store(jsonify({"ok": True, "disabled": bool(disabled)}))
    method = get_active_recurring_method(user_id)
    return _api_no_store(jsonify({
        "ok": True,
        "enabled": bool(method),
        "method": method,
        "provider_ready": bool(get_setting("yookassa_recurring_enabled", "0") == "1"),
    }))


@app.route('/api/referral')
def api_referral():
    """Данные реферальной программы для Mini App."""
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)

    if not is_referral_enabled():
        return _api_no_store(jsonify({"ok": True, "enabled": False}))

    user_id = get_user_internal_id(telegram_id)
    if not user_id:
        return _api_error("user_not_found", 404)

    code = ensure_user_referral_code(user_id)
    username = _get_bot_username()
    link = f"https://t.me/{username}?start=ref_{code}" if username else ""

    stats = get_referral_stats(user_id) or []
    total_invited = sum(int(s.get("count") or 0) for s in stats)

    friends_raw = get_referral_friends(user_id)
    # telegram_id друзей наружу не отдаём — только отображаемые поля.
    friends = [
        {
            "name": (f.get("first_name") or f.get("username") or "Без имени"),
            "username": f.get("username"),
            "created_at": f.get("created_at"),
            "has_paid": bool(f.get("has_paid")),
        }
        for f in friends_raw
    ]
    paid_invited = sum(1 for f in friends if f["has_paid"])
    trial_bonus, purchase_bonus = get_referral_bonus_days()

    response = jsonify({
        "ok": True,
        "enabled": True,
        "code": code,
        "link": link,
        "site_link": f"{WEBAPP_URL}/invite/{urllib.parse.quote(code, safe='')}",
        "balance_cents": int(get_user_balance(user_id) or 0),
        "reward_type": get_referral_reward_type(),
        "earned_days": int(get_referral_earned_days(user_id) or 0),
        "trial_bonus_days": trial_bonus,
        "purchase_bonus_days": purchase_bonus,
        "total_invited": total_invited,
        "paid_invited": paid_invited,
        "friends": friends,
    })
    return _api_no_store(response)


@app.route('/api/account')
def api_account():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    account = get_webapp_account(telegram_id)
    if not account:
        return _api_error("user_not_found", 404)
    pre_expiry_offer = None
    try:
        from database.db_trial_pre_expiry import get_trial_pre_expiry_offer
        pre_expiry_offer = get_trial_pre_expiry_offer(
            int(account["id"]),
            record_eligible=True,
            surface="webapp",
        )
    except Exception:
        logger.warning("Pre-expiry offer evaluation failed for account=%s", account.get("id"), exc_info=True)
    discount_pilot_offer = None
    try:
        from database.db_first_purchase_discount import get_first_purchase_discount_offer
        discount_pilot_offer = get_first_purchase_discount_offer(
            int(account["id"]),
            allow_assign=True,
            surface="webapp",
        )
    except Exception:
        logger.warning("First-purchase discount evaluation failed for account=%s", account.get("id"), exc_info=True)
    if discount_pilot_offer and discount_pilot_offer.get("has_discount"):
        discount_pilot_offer = {
            **discount_pilot_offer,
            "prices_cents": {
                str(plan["id"]): price for plan in get_all_tariffs()
                if (price := _cabinet_discount_price(discount_pilot_offer, plan)) is not None
            },
        }
    response = jsonify({
        "ok": True,
        "telegram_id": telegram_id,
        "username": account.get("username"),
        "first_name": account.get("first_name"),
        "registered_on": account.get("registered_on"),
        "email": account.get("email"),
        "email_verified": bool(account.get("email_verified_at")),
        "email_available": bool(SMTP_HOST and SMTP_FROM),
        "identity_source": account.get("identity_source") or "telegram",
        "paid_trial_offer": email_paid_trial_state(int(account["id"])) if paid_trial_eligible(account) else "not_eligible",
        "free_trial_available": free_trial_available(account),
        "trial_offer": offer_details() if account.get("identity_source") == "email" else None,
        "trial_pre_expiry_offer": pre_expiry_offer,
        "first_purchase_discount_offer": discount_pilot_offer,
        "trial_methods": {"sbp": get_setting("yookassa_sbp_recurring_enabled", "0") == "1", "bank_card": get_setting("yookassa_recurring_enabled", "0") == "1"},
    })
    return _api_no_store(response)


@app.route('/api/offers/trial-pre-expiry/event', methods=['POST'])
def api_trial_pre_expiry_event():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    account = get_webapp_account(telegram_id)
    if not account:
        return _api_error("user_not_found", 404)
    payload = request.get_json(silent=True) or {}
    event = str(payload.get("event") or "").strip().lower()
    surface = str(payload.get("surface") or "").strip().lower()
    if event not in {"shown", "clicked"} or surface not in {"webapp", "telegram"}:
        return _api_error("invalid_event", 400)
    if event == "shown" and surface != "webapp":
        return _api_error("invalid_event", 400)

    from database.db_trial_pre_expiry import (
        get_trial_pre_expiry_offer,
        is_user_recorded_eligible,
        safe_record_offer_event,
    )
    user_id = int(account["id"])
    recorded = False
    try:
        if event == "shown":
            if get_trial_pre_expiry_offer(user_id, record_eligible=True, surface="webapp"):
                recorded = safe_record_offer_event(user_id, "offer_shown_webapp", surface="webapp")
        else:
            eligible = bool(get_trial_pre_expiry_offer(user_id, record_eligible=True, surface=surface))
            if eligible or is_user_recorded_eligible(user_id):
                event_type = "offer_clicked_telegram" if surface == "telegram" else "offer_clicked_webapp"
                recorded = safe_record_offer_event(user_id, event_type, surface=surface)
    except Exception:
        logger.warning("Pre-expiry event endpoint failed for user=%s event=%s", user_id, event, exc_info=True)
    return _api_no_store(jsonify({"ok": True, "recorded": recorded}))


@app.route('/api/preferences', methods=['GET', 'POST'])
def api_preferences():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    if request.method == 'POST':
        payload = request.get_json(silent=True) or {}
        values = {key: payload[key] for key in ("expiry", "traffic", "connection") if isinstance(payload.get(key), bool)}
        if not values or not update_notification_preferences(telegram_id, values):
            return _api_error("invalid_preferences", 400)
    response = jsonify({"ok": True, "notifications": get_notification_preferences(telegram_id)})
    return _api_no_store(response)


@app.route('/api/devices')
def api_devices():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    devices = get_user_devices(telegram_id)
    online_total = sum(int(key.get("online_devices") or 0) for key in get_user_keys_for_display(telegram_id))
    entitlements = get_user_entitlements(telegram_id)
    response = jsonify({
        "ok": True,
        "online_total": online_total,
        "devices": devices,
        "restorable": get_restorable_devices(telegram_id),
        **entitlements,
    })
    return _api_no_store(response)


@app.post('/api/devices/<int:device_id>/restore')
def api_restore_device(device_id: int):
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("confirm") is not True:
        return _api_error("confirmation_required", 409)
    try:
        if not restore_user_device(telegram_id, device_id, payload.get("revoked_at")):
            return _api_error("device_not_found", 404)
    except DeviceLimitReached:
        return _api_error("device_limit", 409)
    return _api_no_store(jsonify(ok=True, restored=True))


@app.get('/api/devices/<int:device_id>/links')
def api_device_links(device_id: int):
    """Old cabinet builds must not issue different addresses for each device."""
    if _webapp_telegram_id() is None:
        return _api_error("unauthorized", 401)
    return _api_error("use_shared_subscription", 410)


@app.route('/api/devices/<int:device_id>', methods=['PATCH', 'DELETE'])
def api_manage_device(device_id: int):
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    if request.method == 'DELETE':
        if not revoke_user_device(telegram_id, device_id):
            return _api_error("device_not_found", 404)
        return _api_no_store(jsonify({"ok": True, "released": True}))

    payload = request.get_json(silent=True) or {}
    display_name = _clean_text(payload.get("display_name"), 60)
    if len(display_name) < 2:
        return _api_error("invalid_device_name", 400)
    if not rename_user_device(telegram_id, device_id, display_name):
        return _api_error("device_not_found", 404)
    return _api_no_store(jsonify({
        "ok": True,
        "device_id": device_id,
        "display_name": display_name,
    }))


@app.route('/api/support/messages', methods=['GET', 'POST'])
def api_support_messages():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    if request.method == 'GET':
        try:
            after_id = max(0, int(request.args.get("after", "0")))
        except ValueError:
            after_id = 0
        result = get_support_messages(telegram_id, after_id=after_id)
        for message in result['messages']:
            if message.get('is_ai'):
                message['body'] = support_ai.plain_reply(message['body'])
        return _api_no_store(jsonify({"ok": True, **result, "ai": support_ai.status(result.get("thread_id"))}))

    if (request.content_length or 0) > 8192:
        return _api_error("message_too_large", 413)
    payload = request.get_json(silent=True) or {}
    body = str(payload.get("body") or "").replace("\x00", "").strip()
    body = re.sub(r"[ \t]+", " ", body)[:2000]
    if not body:
        return _api_error("empty_message", 400)
    result = add_user_support_message(telegram_id, body)
    if not result:
        return _api_error("user_not_found", 404)
    if result.get("rate_limited"):
        return _api_error("try_later", 429)
    if not result.get('ai_handoff') or result.get('handoff_started') or result.get('handoff_reason') in {'human', 'manual'}:
        notification = f"ИИ приостановлен: 10 отправок за 5 минут. Требуется менеджер.\n\n{body}" if result.get('handoff_started') else body
        threading.Thread(target=_notify_support_admins, args=(int(result['thread_id']),telegram_id,notification),
                         daemon=True,name=f"support-notify-{result['thread_id']}").start()
    if not result.get('ai_handoff') and not support_ai.queue_reply(int(result["thread_id"]), int(result["message"]["id"])) and support_ai.enabled():
        from database.db_support import handoff_to_manager
        handoff_to_manager(int(result["thread_id"]), int(result["message"]["id"]), support_ai.FALLBACK, 'capacity')
    return _api_no_store(jsonify({"ok": True, **result, "ai": support_ai.status(result["thread_id"])}))


@app.post('/api/support/manager')
def api_support_manager():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    if (request.content_length or 0) > 256:
        return _api_error("invalid_support_message", 400)
    payload = request.get_json(silent=True)
    message_id = payload.get("message_id") if isinstance(payload, dict) else None
    if type(message_id) is not int or not 0 < message_id < 2**63:
        return _api_error("invalid_support_message", 400)
    result = support_ai.db_support.request_support_manager(telegram_id, message_id)
    if not result:
        return _api_error("support_reply_changed", 409)
    thread_id, notify = result
    if notify:
        threading.Thread(
            target=_notify_support_admins,
            args=(thread_id, telegram_id, "Пользователь позвал менеджера из чата поддержки."),
            daemon=True,
            name=f"support-manager-{thread_id}",
        ).start()
    return _api_no_store(jsonify({"ok": True, "manager_requested": True, "ai": support_ai.status(thread_id)}))


@app.route('/api/device/import/<sub_id>', methods=['POST'])
def api_register_import_device(sub_id: str):
    """Compatibility for old import pages. Registration belongs to the client GET."""
    if not _is_valid_subscription_id(sub_id) or (request.content_length or 0) > 8192:
        return _api_error("invalid_device_request", 400)
    from bot.services.friend_subscriptions import guest_access_allowed
    key = get_active_key_by_subscription_id(sub_id)
    if not key or not key.has_available_traffic or not guest_access_allowed(sub_id):
        return _api_error("subscription_not_found", 404)
    url = shared_subscription_url(SUBSCRIPTION_URL, sub_id)
    return _api_no_store(jsonify(ok=True, subscription_url=url, import_url=f"happ://add/{url}"))


@app.route('/api/auth/telegram', methods=['POST'])
def api_telegram_login():
    if (request.content_length or 0) > 8192:
        return _api_error("invalid_telegram_auth", 400)
    payload = request.get_json(silent=True) or {}
    telegram_id = _verify_telegram_login(payload)
    if telegram_id is None:
        return _api_error("invalid_telegram_auth", 401)
    account = get_webapp_account(telegram_id)
    if not account:
        return _api_error("telegram_account_not_found", 404)
    raw_token = secrets.token_urlsafe(48)
    create_web_session(
        int(account["id"]), hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
    )
    response = jsonify({"ok": True})
    response.set_cookie(
        WEB_SESSION_COOKIE, raw_token, max_age=30 * 86400,
        secure=True, httponly=True, samesite="Lax", path="/",
    )
    return _api_no_store(response)


@app.route('/api/auth/email/request', methods=['POST'])
def api_email_request():
    payload = request.get_json(silent=True) or {}
    email = _clean_text(payload.get("email"), 254).lower()
    purpose = _clean_text(payload.get("purpose"), 12)
    if purpose not in {"link", "login", "register", "auto"} or not _valid_email(email):
        return _api_error("invalid_email", 400)
    if not SMTP_HOST or not SMTP_FROM:
        return _api_error("email_unavailable", 503)
    if not _email_rate_allowed(email):
        return _api_error("try_later", 429)

    if purpose == "auto":
        purpose = "login" if get_user_by_verified_email(email) else "register"
    if purpose == "register":
        if get_user_by_verified_email(email):
            return _api_no_store(jsonify({"ok": True, "sent": True}))
        code = f"{secrets.randbelow(1_000_000):06d}"
        save_email_registration_code(email, _email_code_hash(code, purpose))
        if not _send_email_code(email, code, purpose):
            return _api_error("email_delivery_failed", 502)
        return _api_no_store(jsonify({"ok": True, "sent": True}))
    if purpose == "link":
        telegram_id = _webapp_telegram_id()
        account = get_webapp_account(telegram_id) if telegram_id is not None else None
        if not account:
            return _api_error("unauthorized", 401)
        user = {"id": account["id"]}
    else:
        user = get_user_by_verified_email(email)
        # Не раскрываем, привязан ли email. Для неизвестного адреса ответ такой же.
        if not user:
            return _api_no_store(jsonify({"ok": True, "sent": True}))

    code = f"{secrets.randbelow(1_000_000):06d}"
    save_email_code(int(user["id"]), email, purpose, _email_code_hash(code, purpose))
    if not _send_email_code(email, code, purpose):
        return _api_error("email_delivery_failed", 502)
    return _api_no_store(jsonify({"ok": True, "sent": True}))


@app.route('/api/auth/email/verify', methods=['POST'])
def api_email_verify():
    payload = request.get_json(silent=True) or {}
    email = _clean_text(payload.get("email"), 254).lower()
    purpose = _clean_text(payload.get("purpose"), 12)
    code = _clean_text(payload.get("code"), 6)
    if purpose not in {"link", "login", "register", "auto"} or not _valid_email(email) or not re.fullmatch(r"\d{6}", code):
        return _api_error("invalid_code", 400)

    if purpose == "auto":
        purpose = "login" if get_user_by_verified_email(email) else "register"

    if purpose == "register":
        record = get_email_registration_code(email)
        if not record or int(record.get("attempts") or 0) >= 5:
            return _api_error("invalid_code", 400)
        if not secrets.compare_digest(record["code_hash"], _email_code_hash(code, purpose)):
            increment_email_registration_attempts(int(record["id"]))
            return _api_error("invalid_code", 400)
        user = create_email_user(email)
        raw_token = secrets.token_urlsafe(48)
        create_web_session(int(user["id"]), hashlib.sha256(raw_token.encode("utf-8")).hexdigest())
        response = jsonify({"ok": True, "email": email, "registered": True})
        response.set_cookie(WEB_SESSION_COOKIE, raw_token, max_age=30 * 86400,
                            secure=True, httponly=True, samesite="Lax", path="/")
        return _api_no_store(response)

    if purpose == "link":
        telegram_id = _webapp_telegram_id()
        account = get_webapp_account(telegram_id) if telegram_id is not None else None
        user = {"id": account["id"]} if account else None
    else:
        user = get_user_by_verified_email(email)
    if not user:
        return _api_error("invalid_code", 400)

    record = get_email_code(int(user["id"]), purpose)
    if not record or int(record.get("attempts") or 0) >= 5:
        return _api_error("invalid_code", 400)
    if str(record.get("email") or "").strip().lower() != email:
        return _api_error("invalid_code", 400)
    if not secrets.compare_digest(record["code_hash"], _email_code_hash(code, purpose)):
        increment_email_attempts(int(record["id"]))
        return _api_error("invalid_code", 400)

    response = jsonify({"ok": True, "email": email})
    if purpose == "link":
        try:
            link_verified_email(int(user["id"]), email)
        except sqlite3.IntegrityError:
            return _api_error("email_in_use", 409)
    else:
        # Consume the one-time code before issuing a session. This reuses the
        # same transactional deletion as email linking and makes replay fail.
        link_verified_email(int(user["id"]), email)
        raw_token = secrets.token_urlsafe(48)
        create_web_session(int(user["id"]), hashlib.sha256(raw_token.encode("utf-8")).hexdigest())
        response.set_cookie(
            WEB_SESSION_COOKIE, raw_token, max_age=30 * 86400,
            secure=True, httponly=True, samesite="Lax", path="/",
        )
    return _api_no_store(response)


@app.route('/api/auth/email/unlink', methods=['POST'])
def api_email_unlink():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None or not unlink_email(telegram_id):
        return _api_error("unauthorized", 401)
    response = jsonify({"ok": True})
    response.delete_cookie(WEB_SESSION_COOKIE, path="/")
    return _api_no_store(response)


@app.route('/api/auth/logout', methods=['POST'])
def api_logout():
    raw_token = request.cookies.get(WEB_SESSION_COOKIE, "")
    if raw_token:
        revoke_web_session(hashlib.sha256(raw_token.encode("utf-8")).hexdigest())
    response = jsonify({"ok": True})
    response.delete_cookie(WEB_SESSION_COOKIE, path="/")
    return _api_no_store(response)


@app.route('/api/admin/login', methods=['POST'])
def api_admin_login():
    if not ADMIN_CONSOLE_PASSWORD:
        return _api_error("admin_password_unavailable", 503)
    if not _admin_login_allowed():
        return _api_error("try_later", 429)
    payload = request.get_json(silent=True) or {}
    supplied = str(payload.get("password") or "")[:256]
    if not secrets.compare_digest(supplied, ADMIN_CONSOLE_PASSWORD):
        append_admin_audit("admin.login", "denied", actor_type="anonymous")
        time.sleep(0.35)
        return _api_error("invalid_password", 403)
    issued_at = str(int(time.time()))
    nonce = secrets.token_urlsafe(18)
    response = jsonify({"ok": True, "role": "owner", "permissions": sorted(role_permissions("owner"))})
    response.set_cookie(
        ADMIN_CONSOLE_COOKIE,
        f"{issued_at}.{nonce}.{_admin_cookie_signature(issued_at, nonce)}",
        max_age=ADMIN_CONSOLE_SESSION_SECONDS,
        expires=datetime.now(timezone.utc) + timedelta(seconds=ADMIN_CONSOLE_SESSION_SECONDS),
        secure=True,
        httponly=True,
        samesite="Lax",
        path="/",
    )
    append_admin_audit("admin.login", "success", actor_id=str(_admin_telegram_id() or "password-session"))
    return _api_no_store(response)


@app.route('/api/promocodes/validate', methods=['POST'])
def api_validate_promocode():
    """Return a price quote without reserving or consuming the promocode."""
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    payload = request.get_json(silent=True) or {}
    try:
        tariff_id = int(payload.get("tariff_id"))
    except (TypeError, ValueError):
        return _api_error("invalid_tariff", 400)
    code = str(payload.get("code") or "").strip().upper()
    tariff = get_tariff_by_id(tariff_id)
    user_id = get_user_internal_id(telegram_id)
    if not tariff or not user_id:
        return _api_error("tariff_or_user_not_found", 404)
    if not code:
        return _api_error("promocode_required", 400)
    from database.db_trial_winback import OFFER_CODE, offer_discount
    if code == OFFER_CODE:
        if not offer_discount(user_id, tariff, custom=payload.get("custom") is True):
            return _api_error("offer_not_available", 409)
        base_rub = int(tariff.get("price_rub") or round(int(tariff.get("price_cents") or 0) / 100))
        discount_rub = min(max(0, base_rub - 1), base_rub * 20 // 100)
        return _api_no_store(jsonify({
            "ok": True, "code": code, "base_amount_rub": base_rub,
            "discount_type": "percent", "discount_value": 20,
            "discount_label": "20%", "discount_rub": discount_rub,
            "final_amount_rub": max(1, base_rub - discount_rub),
        }))
    from database.db_promocodes import (
        compute_discount_rub, format_promocode_discount, is_promocode_valid,
    )
    valid, promo_error, promocode = is_promocode_valid(code, user_id)
    if not valid or not promocode:
        reasons = {
            "❌ Промокод не найден": "promocode_not_found",
            "❌ Промокод отключен": "promocode_disabled",
            "❌ Срок действия промокода истек": "promocode_expired",
            "❌ Промокод исчерпан": "promocode_exhausted",
            "❌ Вы уже использовали этот промокод": "promocode_already_used",
        }
        return _api_error(reasons.get(str(promo_error), "invalid_promocode"), 400)
    if payload.get("custom") is True:
        try:
            base_rub = _custom_tariff_quote(
                tariff, int(payload.get("devices")), int(payload.get("lte_gb")),
            )["price_rub"]
        except (TypeError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "invalid_custom_entitlements"
            return _api_error(reason, 400)
    else:
        base_rub = int(tariff.get("price_rub") or round(int(tariff.get("price_cents") or 0) / 100))
    discount_rub = min(max(0, base_rub - 1), compute_discount_rub(promocode, base_rub))
    return _api_no_store(jsonify({
        "ok": True, "code": code, "base_amount_rub": base_rub,
        "discount_type": promocode.get("discount_type") or "fixed",
        "discount_value": int(promocode.get("discount_percent") or 0)
        if promocode.get("discount_type") == "percent" else int(promocode.get("discount_rub") or 0),
        "discount_label": format_promocode_discount(promocode),
        "discount_rub": discount_rub, "final_amount_rub": max(1, base_rub - discount_rub),
    }))


@app.route('/api/payments/email-trial', methods=['POST'])
def api_create_email_trial_payment():
    """Create the server-priced one-time paid trial for standalone email users."""
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error("unauthorized", 401)
    account = get_webapp_account(telegram_id)
    if not account or account.get("identity_source") != "email":
        return _api_error("paid_trial_not_eligible", 403)
    trial_state = email_paid_trial_state(int(account["id"]))
    if trial_state in {"paid", "succeeded", "applied"}:
        return _api_error("paid_trial_already_used", 409)
    if not paid_trial_eligible(account):
        return _api_error('paid_trial_not_eligible', 403)
    if trial_state in {"pending", "created"}:
        with get_db() as conn:
            pending = conn.execute("""SELECT p.* FROM payments p JOIN email_paid_trial_claims c
                ON c.order_id=p.order_id WHERE c.user_id=? AND c.status='pending'""", (account['id'],)).fetchone()
        if pending and pending['yookassa_payment_id']:
            try:
                details = ASYNC_EXECUTOR.run(get_yookassa_payment_details(pending['yookassa_payment_id']), timeout=12)
                return _api_no_store(jsonify({'ok': True, 'order_id': pending['order_id'],
                    'confirmation_url': (details.get('confirmation') or {}).get('confirmation_url', ''),
                    'status': details.get('status'), 'amount_rub': 10, 'resumed': True}))
            except Exception:
                return _api_error('payment_provider_unavailable', 503)
        return _api_error('paid_trial_payment_pending', 409)
    payload = request.get_json(silent=True) or {}
    method_type = str(payload.get("method") or "sbp")
    if method_type not in {"sbp", "bank_card"}:
        return _api_error("invalid_payment_method", 400)
    recurring_setting = "yookassa_recurring_enabled" if method_type == "bank_card" else "yookassa_sbp_recurring_enabled"
    if get_setting(recurring_setting, "0") != "1":
        return _api_error("recurring_method_not_enabled", 409)
    tariff = get_standard_monthly_tariff()
    if not tariff:
        return _api_error("trial_tariff_unavailable", 503)
    payload_renewal = payload.get('renewal_amount_rub')
    if payload_renewal != int(tariff['price_rub']):
        return _api_error('trial_terms_changed', 409)
    existing_trial = get_trial_entitlement(int(account['id']))
    order = prepare_payment_order(
        user_id=int(account["id"]), tariff_id=int(tariff["id"]),
        payment_type="yookassa_card" if method_type == "bank_card" else "yookassa_qr",
        amount_cents=1000, operation_type="trial_start",
        vpn_key_id=(existing_trial or {}).get('vpn_key_id'),
    )
    if not acquire_email_paid_trial_claim(int(account["id"]), order["order_id"]):
        with get_db() as conn:
            conn.execute("UPDATE payments SET status='canceled' WHERE order_id=?", (order["order_id"],))
        return _api_error("paid_trial_payment_pending", 409)
    with get_db() as conn:
        conn.execute("""UPDATE payments SET period_days=7,offer_code='email_paid_trial',
                        auto_renew_requested=1,renewal_amount_cents=?,renewal_period_days=30
                        WHERE order_id=? AND status='pending'""",
                     (int(tariff['price_rub'])*100, order["order_id"]))
    if not set_payment_requested_entitlements(order["order_id"], 3, 5):
        update_email_paid_trial_claim(order["order_id"], "failed")
        with get_db() as conn:
            conn.execute("UPDATE payments SET status='failed' WHERE order_id=?", (order["order_id"],))
        return _api_error("payment_initialization_failed", 500)
    try:
        payment = ASYNC_EXECUTOR.run(create_yookassa_qr_payment(
            amount_rub=10, order_id=order["order_id"],
            description="ArcVPN — пробный Standard на 7 дней",
            bot_name=_get_bot_username(),
            metadata={"account": "email", "source": "email_paid_trial"},
            return_url=f"{WEBAPP_URL}/app/?payment={order['order_id']}",
            save_payment_method=True, payment_method_type=method_type,
        ), timeout=45)
        save_yookassa_payment_id(order["order_id"], payment["yookassa_payment_id"])
    except Exception:
        update_email_paid_trial_claim(order["order_id"], "failed")
        with get_db() as conn:
            conn.execute("UPDATE payments SET status='failed' WHERE order_id=?", (order["order_id"],))
        logger.exception("Не удалось создать платный trial для email user=%s", account["id"])
        return _api_error("payment_provider_unavailable", 503)
    return _api_no_store(jsonify({"ok": True, "order_id": order["order_id"],
        "confirmation_url": payment["qr_url"], "status": payment["status"], "amount_rub": 10}))


@app.route('/api/trials/email-free', methods=['POST'])
def api_start_email_free_trial():
    telegram_id = _webapp_telegram_id()
    if telegram_id is None:
        return _api_error('unauthorized', 401)
    account = get_webapp_account(telegram_id)
    if not account or account.get('identity_source') != 'email' or not account.get('email_verified_at'):
        return _api_error('free_trial_not_eligible', 403)
    entitlement = get_trial_entitlement(int(account['id']))
    if entitlement and entitlement.get('status') == 'active':
        return _api_no_store(jsonify({'ok': True, 'already_active': True}))
    if not free_trial_available(account):
        return _api_error('free_trial_not_eligible', 409)
    from bot.handlers.user.trial import provision_trial_for_user
    try:
        result = ASYNC_EXECUTOR.run(provision_trial_for_user(account, trial_days_override=1, grant_referral_reward=False), timeout=60)
    except Exception:
        return _api_error('trial_activation_pending', 503)
    if not result:
        return _api_error('trial_activation_pending', 503)
    return _api_no_store(jsonify({'ok': True, 'trial_days': 1}))


@app.route('/api/internal/cdn-connections', methods=['POST'])
def api_internal_cdn_connections():
    expected = f"Bearer {NODE_METRICS_TOKEN}" if NODE_METRICS_TOKEN else ""
    if not expected or not secrets.compare_digest(request.headers.get('Authorization', ''), expected):
        return _api_error('unauthorized', 401)
    if (request.content_length or 0) > 256000:
        return _api_error('report_too_large', 413)
    from monitoring.cdn_origin import active_origin
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get('host') != active_origin():
        return _api_error('unknown_node', 400)
    from monitoring.cdn_connections import ingest
    try:
        with get_db() as conn:
            ingest(conn, payload['host'], payload)
    except (ValueError, TypeError):
        return _api_error('invalid_report', 400)
    return _api_no_store(jsonify({'ok': True}))


@app.route('/api/internal/node-metrics', methods=['POST'])
def api_internal_node_metrics():
    """Receive authenticated host telemetry without depending on x-ui."""
    supplied = request.headers.get("Authorization", "")
    expected = f"Bearer {NODE_METRICS_TOKEN}" if NODE_METRICS_TOKEN else ""
    if not expected or not secrets.compare_digest(supplied, expected):
        return _api_error("unauthorized", 401)
    payload = request.get_json(silent=True) or {}
    host = _clean_text(payload.get("host"), 255)
    if host not in NODE_INVENTORY:
        return _api_error("unknown_node", 400)

    def number(name, low=0.0, high=1_000_000_000_000.0):
        value = payload.get(name)
        if value is None:
            return None
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return round(min(high, max(low, value)), 3)

    xui_active = bool(payload.get("xui_active"))
    xray_state = _clean_text(payload.get("xray_state"), 32) or ("running" if xui_active else "unknown")
    state = "healthy" if xui_active or xray_state == "running" else "degraded"
    with get_db() as conn:
        server = conn.execute("SELECT id FROM servers WHERE host=?", (host,)).fetchone()
        server_id = int(server["id"]) if server else None
        conn.execute("""
            INSERT INTO server_health_samples(
              server_id,host,state,cpu_pct,mem_pct,xray_state,telemetry_available,latency_ms,
              source,load_1m,disk_used_pct,net_rx_bps,net_tx_bps,tcp_established,
              uptime_seconds,xui_active,hysteria_active,boot_id,cpu_steal_pct,
              packet_loss_pct,jitter_ms,dns_ms,https_ms,download_mbps,probed_at
            ) VALUES (?,?,?,?,?,?,1,?,'agent',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            server_id, host, state, number("cpu_pct", 0, 100), number("mem_pct", 0, 100), xray_state,
            number("latency_ms", 0, 60_000),
            number("load_1m"), number("disk_used_pct", 0, 100), number("net_rx_bps"), number("net_tx_bps"),
            int(number("tcp_established", 0, 10_000_000) or 0),
            int(number("uptime_seconds", 0) or 0), int(xui_active), int(bool(payload.get("hysteria_active"))),
            _clean_text(payload.get("boot_id"), 64), number("cpu_steal_pct", 0, 100),
            number("packet_loss_pct", 0, 100), number("jitter_ms", 0, 60_000),
            number("dns_ms", 0, 60_000), number("https_ms", 0, 60_000),
            number("download_mbps", 0, 100_000), int(number("probed_at", 0) or 0),
        ))
        if server_id is not None:
            conn.execute("UPDATE servers SET lifecycle_state=? WHERE id=?", (state, server_id))
    return _api_no_store(jsonify({"ok": True}))


@app.route('/api/admin/logout', methods=['POST'])
def api_admin_logout():
    append_admin_audit("admin.logout", "success", actor_id=str(_admin_telegram_id() or "password-session"))
    response = jsonify({"ok": True})
    response.delete_cookie(ADMIN_CONSOLE_COOKIE, path="/")
    return _api_no_store(response)


@app.route('/api/admin/access', methods=['GET'])
def api_admin_access():
    """Expose effective permissions so the UI can hide unavailable controls."""
    context = _admin_access_context()
    if context is None:
        return _api_error("admin_unauthorized", 403)
    return _api_no_store(jsonify({
        "ok": True, "role": context["role"],
        "permissions": sorted(role_permissions(context["role"])),
    }))


@app.route('/api/admin/roles', methods=['GET', 'POST'])
def api_admin_roles():
    """Owner-only role assignments for Telegram-authenticated administrators."""
    if not _admin_authorized("roles.manage"):
        return _api_error("admin_forbidden", 403)
    context = _admin_access_context()
    if not context or not role_allows(context["role"], "roles.manage"):
        return _api_error("admin_forbidden", 403)
    actor = context["actor_id"]
    protected = set(getattr(config, "ADMIN_IDS", []) or [])
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not re.fullmatch(r"[1-9][0-9]{0,15}", str(payload.get("telegram_id"))):
            return _api_error("invalid_telegram_id", 400)
        telegram_id = int(payload["telegram_id"])
        if telegram_id > 2**52 - 1:
            return _api_error("invalid_telegram_id", 400)
        role = str(payload.get("role") or "").strip().lower()
        revoke = payload.get("revoke") is True
        if telegram_id in protected or telegram_id == (int(actor) if actor.isdecimal() else None):
            return _api_error("protected_assignment", 403)
        if revoke:
            if role or not payload.get("expected_role"):
                return _api_error("invalid_role_assignment", 400)
        elif role not in ROLE_PERMISSIONS:
            return _api_error("invalid_role_assignment", 400)
        if "expected_role" in payload:
            if not change_role(telegram_id, None if revoke else role, payload["expected_role"], actor):
                return _api_error("assignment_changed", 409)
        else:
            # Backward compatibility with existing assignment clients.
            set_admin_role(telegram_id, role, int(actor) if actor.isdecimal() else None)
            _append_admin_audit_best_effort(
                "rbac.assign", "success", actor_id=actor,
                target_type="telegram_admin", target_id=str(telegram_id), metadata={"role": role},
            )
    return _api_no_store(jsonify({
        "ok": True, "assignments": list_admin_roles(), "protected_ids": sorted(protected),
        "current": int(actor) if actor.isdecimal() else None,
        "roles": {key: sorted(value) for key, value in ROLE_PERMISSIONS.items()},
    }))


@app.route('/api/admin/settings', methods=['GET', 'PATCH'])
def api_admin_settings():
    from database.db_settings import get_trial_days, is_trial_enabled

    permission = "settings.manage" if request.method == "PATCH" else "overview.read"
    if not _admin_authorized(permission):
        return _api_error("admin_forbidden", 403)
    if request.method == "PATCH":
        payload = request.get_json(silent=True)
        if (not isinstance(payload, dict) or set(payload) != {"trial_enabled", "expected"}
                or not all(isinstance(v, bool) for v in payload.values())):
            return _api_error("invalid_trial_setting", 400)
        context = _admin_access_context()
        if not context or not role_allows(context["role"], permission):
            return _api_error("admin_forbidden", 403)
        if not change_trial_enabled(payload["trial_enabled"], payload["expected"], context["actor_id"]):
            return _api_error("settings_changed", 409)
    return _api_no_store(jsonify({"ok": True, "trial_enabled": is_trial_enabled(),
                                  "trial_days": get_trial_days(), "tariffs": _public_tariff_payload()}))


@app.route('/api/admin/audit', methods=['GET'])
def api_admin_audit():
    if not _admin_authorized("audit.read"):
        return _api_error("admin_forbidden", 403)
    try:
        limit = int(request.args.get("limit", "100"))
    except ValueError:
        return _api_error("invalid_limit", 400)
    if request.args.get("view") == "page":
        try:
            days = int(request.args.get("days", "7"))
            before = int(request.args.get("before", "0"))
        except ValueError:
            return _api_error("invalid_filters", 400)
        status = request.args.get("status", "")
        if (days not in (1, 7, 30, 90) or not 0 <= before < 2**63 or
                status not in ("", "denied", "success", "issue") or not 1 <= limit <= 100):
            return _api_error("invalid_filters", 400)
        page = audit_page(days=days, status=status, phrase=request.args.get("q", "").strip()[:80],
                          before=before, limit=limit)
        return _api_no_store(jsonify({"ok": True, **page}))
    return _api_no_store(jsonify({"ok": True, "events": list_admin_audit(limit)}))


@app.route('/api/admin/diagnostics/run', methods=['POST'])
def api_admin_diagnostics_run():
    """Run a bounded reachability test for one registered RemnaNode."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_unauthorized", 403)
    payload = request.get_json(silent=True) or {}
    requested_uuid = _clean_text(payload.get("node_uuid"), 64)
    remna_env: Dict[str, str] = {}
    try:
        with open(os.path.join(os.path.dirname(__file__), ".env.remnawave-staging"), "r", encoding="utf-8") as stream:
            for raw_line in stream:
                line = raw_line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    remna_env[key.strip()] = value.strip()

        async def get_nodes():
            client = RemnawaveClient({
                "panel_api_url": remna_env.get("REMNAWAVE_PANEL_URL", ""),
                "panel_api_token": remna_env.get("REMNAWAVE_API_TOKEN", ""),
            })
            try:
                return await client._request("GET", "/api/nodes")
            finally:
                await client.close()

        nodes = ASYNC_EXECUTOR.run(get_nodes(), timeout=12) or []
        node = next((item for item in nodes if str(item.get("uuid")) == requested_uuid), None)
        if not node:
            return _api_error("unknown_node", 404)
        host = _clean_text(node.get("address"), 255)
        from monitoring.remnawave_fleet_monitor import tcp_ports
        ports = tcp_ports(node)
        completed = subprocess.run(
            [os.sys.executable, os.path.join(os.path.dirname(__file__), "monitoring", "deep_node_diagnostics.py"),
             "--host", host, "--ports", ",".join(map(str, ports))],
            capture_output=True, text=True, timeout=45, check=False,
        )
        result = json.loads(completed.stdout or "{}")
        result.update({"node_uuid": requested_uuid, "node_name": node.get("name") or host})
        with get_db() as conn:
            conn.execute(
                "INSERT INTO node_diagnostic_runs(host,result_json,ok) VALUES(?,?,?)",
                (host, json.dumps(result, ensure_ascii=False), int(bool(result.get("ok")))),
            )
        append_admin_audit(
            "node.diagnostic", "success" if result.get("ok") else "failed",
            actor_id=str(_admin_telegram_id() or "password-session"),
            target_type="remnanode", target_id=requested_uuid,
            metadata={"host": host, "ports_tested": len(ports)},
        )
        return _api_no_store(jsonify({"ok": True, "diagnostic": result}))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.exception("Manual node diagnostic failed")
        return _api_error(type(exc).__name__, 503)


@app.route('/api/admin/nodes/metrics', methods=['GET'])
def api_admin_node_metrics():
    """Return bounded real agent telemetry for the node detail charts."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    host = _clean_text(request.args.get("host"), 255).strip().lower()
    period = str(request.args.get("range") or "1h")
    windows = {"15m": "-15 minutes", "1h": "-1 hour", "6h": "-6 hours", "24h": "-24 hours", "7d": "-7 days"}
    if not host or period not in windows:
        return _api_error("invalid_metrics_query", 400)
    try:
        with get_db() as conn:
            rows = conn.execute("""
                SELECT sampled_at,state,latency_ms,cpu_pct,cpu_steal_pct,mem_pct,
                       load_1m,disk_used_pct,net_rx_bps,net_tx_bps,tcp_established,
                       uptime_seconds,packet_loss_pct,jitter_ms,dns_ms,https_ms
                FROM server_health_samples
                WHERE host=? AND source='agent' AND sampled_at >= datetime('now', ?)
                ORDER BY sampled_at ASC LIMIT 1200
            """, (host, windows[period])).fetchall()
        return _api_no_store(jsonify({
            "ok": True, "host": host, "range": period,
            "samples": [dict(row) for row in rows],
        }))
    except sqlite3.Error:
        logger.exception("Admin node metrics query failed")
        return _api_error("metrics_unavailable", 503)


@app.route('/api/admin/nodes/lte-availability', methods=['GET'])
@app.route('/api/admin/nodes/operator-probes', methods=['GET'])
def api_admin_lte_availability():
    """Read operator-specific evidence; absence of a probe is not availability."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    from monitoring.cdn_origin import LITHUANIA, ROYALE, active_origin, origin_host
    from monitoring.lte_operator_worker import monitored_target
    host = _clean_text(request.args.get("host", active_origin()), 255).strip().lower()
    if not host or not re.fullmatch(r"[a-z0-9.:-]+", host):
        return _api_error("invalid_lte_host", 400)
    host = origin_host(host)
    if host not in {LITHUANIA, ROYALE}:
        return _api_no_store(jsonify({"ok": True, "host": host, "operators": [], "results": []}))
    try:
        with get_db() as conn:
            rows = conn.execute("""
                SELECT batch_id,operator,target_path,test_kind,restriction_state,
                       allowed_control_ok,blocked_control_ok,region,
                       outcome,rtt_ms,reason,provider,checked_at
                FROM lte_operator_probe_results
                WHERE node_host=? AND target_path=? AND provider='latencylab' AND test_kind='client_tunnel'
                      AND checked_at >= datetime('now','-30 days')
                ORDER BY batch_id DESC, checked_at DESC, operator, target_path LIMIT 1000
            """, (host, monitored_target())).fetchall()
        return _api_no_store(jsonify({"ok": True, "host": host,
            "operators": ["t2", "t_mobile", "megafon", "beeline", "mts"],
            "results": [dict(row) for row in rows]}))
    except sqlite3.Error:
        logger.exception("Admin LTE availability query failed")
        return _api_error("lte_availability_unavailable", 503)


@app.route('/api/admin/nodes/operator-probes/run', methods=['POST'])
def api_admin_lte_probe_run():
    """Start one all-operator check with a bounded manual cooldown."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    if request.headers.get("Origin", "") not in {
        "https://arccnet.space", "https://panel.arccnet.space",
        "http://127.0.0.1:5173", "http://localhost:5173",
    }:
        return _api_error("admin_origin_forbidden", 403)
    try:
        lock_age = time.time() - os.stat("/run/lock/arcvpn-lte-monitor.lock").st_mtime
        if lock_age < 900:
            return _api_error("lte_probe_cooldown", 429)
    except FileNotFoundError:
        pass
    try:
        active = subprocess.run(
            ["/usr/bin/systemctl", "is-active", "--quiet", "arcvpn-lte-operator.service"],
            check=False, timeout=4,
        )
        if active.returncode == 0:
            return _api_error("lte_probe_running", 409)
        started = subprocess.run(
            ["/usr/bin/systemctl", "start", "--no-block", "arcvpn-lte-operator.service"],
            capture_output=True, check=False, timeout=8,
        )
        if started.returncode:
            return _api_error("lte_probe_start_failed", 503)
        _append_admin_audit_best_effort(
            "node.lte_probe", "started", actor_id=str(_admin_telegram_id() or "password-session"),
            target_type="monitor", target_id="all-operators",
        )
        return _api_no_store(jsonify({"ok": True, "status": "started"})), 202
    except (OSError, subprocess.SubprocessError):
        logger.exception("Manual LTE probe launch failed")
        return _api_error("lte_probe_start_failed", 503)


_OPERATOR_NETWORK_CACHE: Dict[str, Any] = {}


@app.route('/api/admin/nodes/operator-network-status', methods=['GET'])
def api_admin_operator_network_status():
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    cached = _OPERATOR_NETWORK_CACHE
    if cached and time.monotonic() - cached.get("cached_at", 0) < 60:
        return _api_no_store(jsonify(cached["payload"]))
    try:
        from pathlib import Path
        from monitoring.latencylab_client import Client, OPERATORS
        client = Client(Path("/etc/arcvpn/latencylab.key").read_text().strip())
        online = client.operators()
        health = client.request("GET", "/api/lab/health")
        regions = health.get("agents_online") or []
        payload = {"ok": True, "provider": "latencylab",
            "operators": [{"id": "t_mobile" if code == "tmobile" else code,
                           "online": code in online} for code in OPERATORS],
            "regions": [{"id": region, "name": "Орёл" if region == "orel" else region}
                        for region in regions if isinstance(region, str)],
            "checked_at": datetime.now(timezone.utc).isoformat()}
        _OPERATOR_NETWORK_CACHE.update({"cached_at": time.monotonic(), "payload": payload})
        return _api_no_store(jsonify(payload))
    except Exception:
        logger.warning("Operator provider metadata unavailable")
        return _api_error("operator_provider_unavailable", 503)


@app.route('/api/admin/nodes/availability', methods=['GET'])
@app.route('/api/admin/nodes/uptime-history', methods=['GET'])
def api_admin_node_availability():
    """Fleet observations for the 24-hour bar; unknown/gaps stay unknown."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    host = _clean_text(request.args.get("host"), 255).strip().lower()
    if not host or not re.fullmatch(r"[a-z0-9.:-]+", host):
        return _api_error("invalid_node_host", 400)
    try:
        with get_db() as conn:
            rows = conn.execute("""SELECT status,checked_at FROM node_availability_samples
                WHERE node_host=? AND checked_at>=datetime('now','-24 hours')
                ORDER BY checked_at ASC,id ASC LIMIT 500""", (host,)).fetchall()
        return _api_no_store(jsonify({"ok": True, "host": host,
            "source": "fleet_monitor", "samples": [dict(row) for row in rows]}))
    except sqlite3.Error:
        logger.exception("Admin node availability query failed")
        return _api_error("node_availability_unavailable", 503)


@app.route('/api/admin/nodes/events', methods=['GET'])
def api_admin_node_events():
    """Return bounded diagnostics and audited node actions without raw log secrets."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    host = _clean_text(request.args.get("host"), 255).strip().lower()
    if not host or not re.fullmatch(r"[a-z0-9.:-]+", host):
        return _api_error("invalid_node_host", 400)
    try:
        with get_db() as conn:
            diagnostics = conn.execute("""SELECT ok,created_at,result_json FROM node_diagnostic_runs
                WHERE host=? ORDER BY id DESC LIMIT 30""", (host,)).fetchall()
            audit = conn.execute("""SELECT action,outcome,created_at FROM admin_audit_events
                WHERE target_id=? AND target_type IN ('node','ssh_target')
                AND action <> 'node.diagnostic'
                ORDER BY id DESC LIMIT 50""", (host,)).fetchall()
        events = []
        for row in diagnostics:
            try:
                result = json.loads(row["result_json"] or "{}")
            except (ValueError, TypeError):
                result = {}
            ports = result.get("ports", []) if isinstance(result, dict) else []
            checks = [item for item in ports if isinstance(item, dict)
                      and isinstance(item.get("port"), int) and 1 <= item["port"] <= 65535
                      and item["port"] != 2443]
            if not checks:
                continue  # Empty diagnostics are not evidence of a node failure.
            details = []
            for item in checks:
                state = "отвечает" if item.get("ok") else "не отвечает"
                latency = item.get("latency_p50_ms")
                suffix = f", {latency:.0f} мс" if isinstance(latency, (int, float)) else ""
                details.append(f"TCP {item['port']}: {state}{suffix}")
            events.append({"action": "node.diagnostic", "outcome": "success" if row["ok"] else "failed",
                           "created_at": row["created_at"], "summary": "; ".join(details)})
        events += [dict(row) for row in audit]
        events.sort(key=lambda event: event["created_at"], reverse=True)
        return _api_no_store(jsonify({"ok": True, "host": host, "events": events[:50]}))
    except sqlite3.Error:
        logger.exception("Admin node events query failed")
        return _api_error("node_events_unavailable", 503)


@app.route('/api/admin/nodes/registry', methods=['GET'])
def api_admin_node_registry():
    """Expose only non-secret documented node roles and lifecycle hints."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    try:
        try:
            import tomllib
        except ModuleNotFoundError:
            import tomli as tomllib
        path = os.path.join(os.path.dirname(__file__), ".codex", "server-inventory.toml")
        with open(path, "rb") as stream:
            inventory = tomllib.load(stream)
        from monitoring.cdn_origin import active_origin
        nodes = [{key: item.get(key) for key in ("alias", "role", "location", "host", "status")}
                 for item in inventory.get("servers", []) if isinstance(item, dict)]
        return _api_no_store(jsonify({"ok": True, "source": "documented_inventory", "nodes": nodes,
                                      "cdn_origin": active_origin()}))
    except (OSError, ValueError):
        logger.exception("Admin node registry unavailable")
        return _api_error("node_registry_unavailable", 503)


@app.route('/api/admin/nodes/capacity', methods=['GET'])
def api_admin_node_capacity():
    """Return explainable p95 headroom only where capacity was verified."""
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    host = _clean_text(request.args.get("host"), 255).strip().lower()
    period = str(request.args.get("range") or "24h")
    windows = {"15m": "-15 minutes", "1h": "-1 hour", "6h": "-6 hours", "24h": "-24 hours", "7d": "-7 days"}
    if not host or not re.fullmatch(r"[a-z0-9.:-]+", host) or period not in windows:
        return _api_error("invalid_capacity_query", 400)
    try:
        from monitoring.node_capacity import summarize
        from monitoring.node_demand import schema as demand_schema, estimate as demand_estimate
        with get_db() as conn:
            demand_schema(conn)
            demand_rows = [dict(r) for r in conn.execute("SELECT * FROM node_demand_samples WHERE host=? AND sampled_at>=datetime('now','-7 days') ORDER BY sampled_at",(host,))]
            rows = conn.execute("""SELECT sampled_at,cpu_pct,mem_pct,net_rx_bps,net_tx_bps
                FROM server_health_samples WHERE host=? AND source='agent'
                AND sampled_at>=datetime('now',?) ORDER BY sampled_at DESC LIMIT 20000""",
                (host, windows[period])).fetchall()
            capacities = conn.execute("""SELECT direction,capacity_mbps,method,tested_at
                FROM node_capacity_measurements WHERE node_host=?
                AND verified_at>=datetime('now','-30 days')
                ORDER BY verified_at DESC LIMIT 20""", (host,)).fetchall()
            try:
                benchmark = conn.execute("SELECT output FROM node_benchmark_jobs WHERE host=? AND status='completed' AND created_at>datetime('now','-7 days') ORDER BY created_at DESC LIMIT 1",(host,)).fetchone()
            except sqlite3.OperationalError:
                benchmark = None
        latest = {}
        evidence = {}
        for row in capacities:
            if row["direction"] not in latest:
                latest[row["direction"]] = float(row["capacity_mbps"])
                evidence[row["direction"]] = {"method": row["method"], "tested_at": row["tested_at"]}
        summary = summarize([dict(row) for row in rows], latest, period)
        estimate = None
        if benchmark and rows:
            from monitoring.benchmark_jobs import results
            sampled = datetime.fromisoformat(str(rows[0]["sampled_at"]).replace("Z","+00:00"))
            age = (datetime.now(timezone.utc) - sampled.replace(tzinfo=timezone.utc)).total_seconds()
            paired_age = (datetime.now(timezone.utc) - datetime.fromisoformat(demand_rows[-1]["sampled_at"]).replace(tzinfo=timezone.utc)).total_seconds() if demand_rows else float("inf")
            if 0 <= age < 180 and 0 <= paired_age < 900:
                estimate = demand_estimate(demand_rows,results(benchmark["output"]),summary)
        summary["network_user_estimate"] = estimate
        return _api_no_store(jsonify({"ok": True, "host": host, "capacity_evidence": evidence, **summary}))
    except sqlite3.Error:
        logger.exception("Admin node capacity query failed")
        return _api_error("capacity_unavailable", 503)


@app.route('/api/admin/nodes/ssh-host-key', methods=['POST'])
def api_admin_node_ssh_host_key():
    """Show the observed key so the owner can compare it out of band."""
    if not _admin_authorized("nodes.provision"):
        return _api_error("admin_forbidden", 403)
    origin = request.headers.get("Origin", "")
    if origin not in {"https://arccnet.space", "https://panel.arccnet.space",
                      "http://127.0.0.1:5173", "http://localhost:5173"}:
        return _api_error("admin_origin_forbidden", 403)
    payload = request.get_json(silent=True) or {}
    host = _clean_text(payload.get("host"), 255).strip().lower()
    try:
        port = int(payload.get("port") or 22)
        address = ipaddress.ip_address(host)
    except (ValueError, TypeError):
        return _api_error("invalid_ssh_target", 400)
    if not address.is_global or not 1 <= port <= 65535:
        return _api_error("invalid_ssh_target", 400)
    try:
        import paramiko
    except ImportError:
        logger.error("SSH preflight dependency unavailable")
        return _api_error("ssh_dependency_unavailable", 503)
    try:
        with socket.create_connection((host, port), timeout=8) as connection:
            transport = paramiko.Transport(connection)
            try:
                transport.start_client(timeout=8)
                key = transport.get_remote_server_key()
                fingerprint = "SHA256:" + base64.b64encode(
                    hashlib.sha256(key.asbytes()).digest()).decode("ascii").rstrip("=")
                return _api_no_store(jsonify({"ok": True, "host": host, "port": port,
                    "algorithm": key.get_name(), "fingerprint": fingerprint,
                    "trusted": False}))
            finally:
                transport.close()
    except (OSError, paramiko.SSHException):
        return _api_error("ssh_unavailable", 503)


@app.route('/api/admin/nodes/preflight', methods=['POST'])
def api_admin_node_preflight():
    """Read a public VPS only after its SSH host key was verified out of band."""
    if not _admin_authorized("nodes.provision"):
        return _api_error("admin_forbidden", 403)
    origin = request.headers.get("Origin", "")
    if origin not in {"https://arccnet.space", "https://panel.arccnet.space",
                      "http://127.0.0.1:5173", "http://localhost:5173"}:
        return _api_error("admin_origin_forbidden", 403)
    payload = request.get_json(silent=True) or {}
    host = _clean_text(payload.get("host"), 255).strip().lower()
    username = _clean_text(payload.get("username") or "root", 32)
    password = str(payload.get("password") or "")
    expected_fingerprint = str(payload.get("expected_fingerprint") or "").strip()
    preset = str(payload.get("preset") or "full")
    try:
        port = int(payload.get("port") or 22)
        address = ipaddress.ip_address(host)
    except (ValueError, TypeError):
        return _api_error("invalid_ssh_target", 400)
    if preset not in {"direct", "bridge", "warp", "full"}:
        return _api_error("invalid_preset", 400)
    if not address.is_global or not 1 <= port <= 65535 or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", username):
        return _api_error("invalid_ssh_target", 400)
    if not password or len(password) > 256:
        return _api_error("invalid_ssh_password", 400)
    if not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", expected_fingerprint):
        return _api_error("ssh_fingerprint_required", 400)
    try:
        import paramiko
    except ImportError:
        logger.error("SSH preflight dependency unavailable")
        return _api_error("ssh_dependency_unavailable", 503)
    try:
        def fingerprint(key):
            return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode("ascii").rstrip("=")
        class PinnedKeyPolicy(paramiko.MissingHostKeyPolicy):
            def missing_host_key(self, client, hostname, key):
                if not hmac.compare_digest(fingerprint(key), expected_fingerprint):
                    raise paramiko.SSHException("ssh_host_key_mismatch")
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(PinnedKeyPolicy())
        try:
            client.connect(hostname=host, port=port, username=username, password=password,
                           allow_agent=False, look_for_keys=False, timeout=8, auth_timeout=8,
                           banner_timeout=8)
            _, stdout, _ = client.exec_command(
                "uname -srm; (cat /etc/os-release | head -n 4) 2>/dev/null; "
                "df -h / | tail -n 1; free -m | head -n 2; "
                "systemctl is-active remnanode docker nginx 2>/dev/null || true",
                timeout=8)
            system_info = stdout.read(2048).decode("utf-8", "replace").strip()
        finally:
            client.close()
        password = ""
        append_admin_audit(
            "node.preflight", "success",
            actor_id=str(_admin_telegram_id() or "password-session"),
            target_type="ssh_target", target_id=host,
            metadata={"port": port, "preset": preset, "ssh": True},
        )
        return _api_no_store(jsonify({
            "ok": True, "host": host, "port": port, "preset": preset,
            "system": system_info, "fingerprint": expected_fingerprint,
            "next_step": "review_route_table",
        }))
    except paramiko.AuthenticationException:
        return _api_error("ssh_auth_failed", 422)
    except paramiko.SSHException as exc:
        return _api_error("ssh_host_key_mismatch" if str(exc) == "ssh_host_key_mismatch" else "ssh_unavailable", 422)
    except (OSError, TimeoutError):
        logger.warning("Node SSH preflight unavailable for %s", host)
        return _api_error("ssh_unavailable", 503)


@app.route('/api/admin/backups', methods=['GET', 'POST'])
def api_admin_backups():
    """List or create verified, local SQLite backups for the control plane."""
    permission = "backups.create" if request.method == "POST" else "backups.read"
    if not _admin_authorized(permission):
        return _api_error("admin_unauthorized", 403)
    backup_dir = os.path.join(os.path.dirname(__file__), "backups")
    os.makedirs(backup_dir, mode=0o700, exist_ok=True)
    if request.method == 'POST':
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = os.path.join(backup_dir, f"vpn_bot-{stamp}.db")
        try:
            source = sqlite3.connect(str(DB_PATH))
            destination = sqlite3.connect(target)
            try:
                source.backup(destination)
                check = destination.execute("PRAGMA quick_check").fetchone()
                if not check or str(check[0]).lower() != "ok":
                    raise sqlite3.DatabaseError(f"backup_check:{check}")
            finally:
                destination.close()
                source.close()
            os.chmod(target, 0o600)
            _append_admin_audit_best_effort(
                "backup.create", "success", actor_id=str(_admin_telegram_id() or "password-session"),
                target_type="sqlite_backup", target_id=os.path.basename(target),
            )
        except (OSError, sqlite3.Error) as exc:
            logger.exception("Admin backup creation failed")
            try:
                if os.path.exists(target):
                    os.unlink(target)
            except OSError:
                pass
            return _api_error(type(exc).__name__, 503)
    files = []
    for name in sorted(os.listdir(backup_dir), reverse=True):
        if not re.fullmatch(r"vpn_bot-\d{8}-\d{6}\.db", name):
            continue
        path = os.path.join(backup_dir, name)
        stat = os.stat(path)
        files.append({
            "name": name,
            "size_bytes": stat.st_size,
            "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        })
    return _api_no_store(jsonify({"ok": True, "backups": files[:50]}))


@app.route('/api/admin/nodes/benchmarks', methods=['GET', 'POST'])
def api_admin_node_benchmarks():
    from monitoring.benchmark_jobs import schema, enqueue, results
    if not _admin_authorized("nodes.diagnose"):
        return _api_error("admin_forbidden", 403)
    host = _clean_text(request.args.get("host"), 255)
    with get_db() as conn:
        schema(conn)
        if request.method == "POST":
            if request.headers.get("Origin", "") not in {"https://arccnet.space", "https://www.arccnet.space"}:
                return _api_error("invalid_origin", 403)
            payload = request.get_json(silent=True) or {}
            host = _clean_text(payload.get("host"), 255)
            if payload.get("action") == "cancel":
                conn.execute("UPDATE node_benchmark_jobs SET status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END WHERE id=? AND host=? AND status IN ('queued','running')", (payload.get("id"),host))
            elif payload.get("action") == "run":
                agent = conn.execute("SELECT last_seen FROM node_benchmark_agents WHERE host=? AND last_seen>datetime('now','-5 minutes')", (host,)).fetchone()
                if not agent or not agent["last_seen"]:
                    return _api_error("benchmark_agent_unavailable", 409)
                try:
                    enqueue(conn,host)
                except ValueError as exc:
                    return _api_error(str(exc),409)
            else:
                return _api_error("invalid_action",400)
        jobs = [dict(row) for row in conn.execute("SELECT * FROM node_benchmark_jobs WHERE host=? ORDER BY created_at DESC LIMIT 20",(host,))]
        for job in jobs:
            job["results"] = results(job["output"])
        agent = conn.execute("SELECT last_seen FROM node_benchmark_agents WHERE host=? AND last_seen>datetime('now','-5 minutes')",(host,)).fetchone()
    return _api_no_store(jsonify({"ok":True,"jobs":jobs,"agent_last_seen":agent["last_seen"] if agent else None}))


@app.route('/api/internal/benchmark-agent', methods=['POST'])
def api_internal_benchmark_agent():
    from monitoring.benchmark_jobs import schema, token_hash, now, clean_output
    payload = request.get_json(silent=True) or {}
    host = _clean_text(payload.get("host"),255)
    token = request.headers.get("Authorization", "").removeprefix("Bearer ")
    with get_db() as conn:
        schema(conn)
        agent = conn.execute("SELECT token_hash FROM node_benchmark_agents WHERE host=?",(host,)).fetchone()
        if not agent or not hmac.compare_digest(token_hash(token),agent["token_hash"]):
            return _api_error("agent_forbidden",403)
        conn.execute("UPDATE node_benchmark_agents SET last_seen=? WHERE host=?",(now(),host))
        if payload.get("action") == "claim":
            # Serialized claim is a single compare-and-set update; no duplicate execution.
            conn.execute("UPDATE node_benchmark_jobs SET status='failed' WHERE host=? AND status IN ('running','cancelling') AND updated_at<datetime('now','-20 minutes')",(host,))
            if conn.execute("SELECT 1 FROM node_benchmark_jobs WHERE host=? AND status IN ('running','cancelling')",(host,)).fetchone():
                return jsonify({"ok":True,"job":None})
            job = conn.execute("SELECT id FROM node_benchmark_jobs WHERE host=? AND status='queued' ORDER BY created_at LIMIT 1",(host,)).fetchone()
            if job:
                changed = conn.execute("UPDATE node_benchmark_jobs SET status='running',started_at=?,updated_at=? WHERE id=? AND status='queued'",(now(),now(),job["id"])).rowcount
                return jsonify({"ok":True,"job":{"id":job["id"]} if changed else None})
            return jsonify({"ok":True,"job":None})
        job = conn.execute("SELECT status FROM node_benchmark_jobs WHERE id=? AND host=?",(payload.get("id"),host)).fetchone()
        if not job:
            return _api_error("job_missing",404)
        status = payload.get("status")
        if status not in {"running","failed","completed","cancelled"}:
            return _api_error("invalid_status",400)
        cancel = job["status"] == 'cancelling'
        if job["status"] in {'running','cancelling'}:
            conn.execute("UPDATE node_benchmark_jobs SET status=?,updated_at=?,output=?,exit_code=? WHERE id=? AND host=?",('cancelling' if cancel and status=='running' else status,now(),clean_output(payload.get('output','')),payload.get('exit_code'),payload.get('id'),host))
    return jsonify({"ok":True,"cancel":cancel})


def _effective_customer_profiles():
    # Representative active owner subscription: same renderer as client delivery.
    with get_db() as conn:
        row = conn.execute("""SELECT k.sub_id FROM vpn_keys k JOIN users u ON u.id=k.user_id
            WHERE lower(u.username)='progressive_dev' AND k.expires_at>datetime('now')
            ORDER BY k.expires_at DESC LIMIT 1""").fetchone()
    key = get_active_key_by_subscription_id(row["sub_id"]) if row else None
    if key is None:
        raise ValueError("representative_subscription_unavailable")
    links = ASYNC_EXECUTOR.run(_native_remnawave_links(key),timeout=20)
    return json.loads(_build_happ_json_subscription(key,"\n".join(links)))


@app.route('/api/admin/subscription-structure', methods=['GET'])
def api_admin_subscription_structure():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden",403)
    try:
        from monitoring.subscription_structure import project
        return _api_no_store(jsonify({"ok":True,"profiles":project(_effective_customer_profiles()),
            "source":"rendered_owner_subscription","note":"Product entitlements may change other users' profile sets"}))
    except Exception:
        return _api_error("rendered_structure_unavailable",503)


@app.route('/api/admin/subscription-balancers', methods=['GET', 'POST'])
def api_admin_subscription_balancers():
    from monitoring.subscription_balancers import defaults, digest, validate
    from database.db_settings import set_setting
    if not _admin_authorized("catalog.manage"):
        return _api_error("admin_forbidden", 403)
    live = json.loads(get_setting("subscription_balancers_live", "[]") or "[]")
    revision = digest(live)
    if request.method == "GET":
        draft = json.loads(get_setting("subscription_balancers_draft", "null") or "null")
        effective_defaults = defaults()
        if not live:
            try:
                rendered = _effective_customer_profiles()
                effective_defaults = []
                bypass_index = 0
                for profile in rendered:
                    balancers = (profile.get("routing") or {}).get("balancers") or []
                    if not balancers:
                        continue
                    name = profile.get("remarks", "")
                    kind = "auto" if "Автовыбор" in name else "youtube" if "Ютуб" in name else "bypass"
                    if kind == "bypass":
                        bypass_index += 1
                    identifier = kind if kind != "bypass" else f"bypass-{bypass_index}"
                    strategy = (balancers[0].get("strategy") or {}).get("type", "leastLoad")
                    effective_defaults.append({"id":identifier,"kind":kind,"name":name,
                        "members":["se","ee"],"weights":{"se":61,"ee":39},
                        "strategy":strategy,"fallback":"existing"})
            except Exception:
                return _api_error("rendered_structure_unavailable",503)
        return _api_no_store(jsonify({"ok": True, "live": live, "draft": draft,
                                     "defaults": effective_defaults, "revision": revision}))
    if request.headers.get("Origin", "") not in {"https://arccnet.space", "https://www.arccnet.space", "https://panel.arccnet.space",
                                                 "http://127.0.0.1:5173", "http://localhost:5173"}:
        return _api_error("invalid_origin", 403)
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _api_error("invalid_balancer_policy", 400)
    try:
        policy = validate(payload.get("balancers"))
    except (ValueError, TypeError):
        return _api_error("invalid_balancer_policy", 400)
    action = payload.get("action")
    if action not in {"draft", "preview", "publish"}:
        return _api_error("invalid_action", 400)
    fingerprint = digest(policy)
    if action == "publish":
        if payload.get("revision") != revision or payload.get("preview_hash") != fingerprint:
            return _api_error("preview_outdated", 409)
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT value FROM settings WHERE key='subscription_balancers_live'").fetchone()
            current_policy = json.loads(current["value"]) if current else []
            if digest(current_policy) != revision:
                return _api_error("preview_outdated",409)
            conn.execute("INSERT INTO settings(key,value) VALUES('subscription_balancers_live',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (json.dumps(policy,ensure_ascii=False),))
        _append_admin_audit_best_effort("balancers.publish", "success", target_type="subscription_catalog",
                                      metadata={"count": len(policy), "revision": fingerprint})
    elif action == "draft":
        set_setting("subscription_balancers_draft", json.dumps(policy, ensure_ascii=False))
    return _api_no_store(jsonify({"ok": True, "balancers": policy, "preview_hash": fingerprint,
                                 "revision": fingerprint if action == "publish" else revision,
                                 "impact": "Happ JSON: generated profiles replaced in displayed order; manual locations, URLs and UUIDs unchanged"}))


@app.route('/api/admin/subscription-catalog', methods=['GET', 'PATCH'])
def api_admin_subscription_catalog():
    permission = "catalog.manage" if request.method == "PATCH" else "overview.read"
    if not _admin_authorized(permission):
        return _api_error("admin_forbidden", 403)
    global _CATALOG_CACHE
    # Only profiles which actually exist in the current customer catalog are
    # editable. A catalog override never creates a Remnawave Host/inbound.
    defaults = [
        _subscription_source_name(name)
        for name in [*SUBSCRIPTION_INBOUND_ORDER, *TEMPORARY_LOCATION_ALIAS_NAMES, *SWEDEN_SPECIAL_NAMES]
    ]
    allowed_sources = set(defaults)

    def read_catalog(conn):
        rows = [dict(row) for row in conn.execute(
            "SELECT source_name,display_name,sort_order,enabled,include_in_auto "
            "FROM subscription_profile_overrides ORDER BY source_name"
        )]
        revision = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        return rows, revision

    if request.method == "PATCH":
        if request.headers.get("Origin", "") not in {"https://arccnet.space", "https://www.arccnet.space", "https://panel.arccnet.space"}:
            return _api_error("invalid_origin",403)
        payload = request.get_json(silent=True) or {}
        profiles = payload.get("profiles") if isinstance(payload, dict) else None
        if not isinstance(profiles, list) or not 1 <= len(profiles) <= 100:
            return _api_error("invalid_profiles", 400)
        parsed = []
        seen = set()
        display_names = set()
        partial = payload.get("partial") is True
        if partial and not payload.get("revision"):
            return _api_error("catalog_changed", 409)
        for index, item in enumerate(profiles):
            if not isinstance(item, dict):
                return _api_error("invalid_profile", 400)
            source = _subscription_source_name(_clean_text(item.get("source_name"), 120))
            display = _clean_text(item.get("display_name"), 120)
            display = re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}\s*", "", display).strip()
            if not source or source not in allowed_sources or not display or source in seen or display.casefold() in display_names:
                return _api_error("invalid_profile", 400)
            seen.add(source)
            display_names.add(display.casefold())
            parsed.append((
                source,
                re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}\s*", "", display).strip(),
                index,
                int(bool(item.get("enabled", True))),
                int(bool(item.get("include_in_auto", True))),
            ))
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing, current_revision = read_catalog(conn)
            if "revision" in payload and current_revision != payload["revision"]:
                return _api_error("catalog_changed", 409)
            if partial:
                # The editor only submits visible locations. Preserve the hidden entries
                # and reuse the positions of those that are being reordered.
                positions = {name: i for i, name in enumerate(dict.fromkeys(defaults))}
                positions.update({row["source_name"]: row["sort_order"] for row in existing})
                slots = sorted(positions[source] for source in seen)
                parsed = [(source, display, slots[i], enabled, auto)
                          for i, (source, display, _, enabled, auto) in enumerate(parsed)]
            else:
                conn.execute("DELETE FROM subscription_profile_overrides")
            conn.executemany("""INSERT INTO subscription_profile_overrides
                (source_name,display_name,sort_order,enabled,include_in_auto)
                VALUES(?,?,?,?,?) ON CONFLICT(source_name) DO UPDATE SET
                display_name=excluded.display_name, sort_order=excluded.sort_order,
                enabled=excluded.enabled, include_in_auto=excluded.include_in_auto""", parsed)
        _CATALOG_CACHE = (0.0, {})
        _append_admin_audit_best_effort(
            "catalog.update", "success", actor_id=str(_admin_telegram_id() or "password-session"),
            target_type="subscription_catalog", metadata={"profiles": len(parsed)},
        )
    with get_db() as conn:
        rows, revision = read_catalog(conn)
    overrides = {
        _subscription_source_name(row["source_name"]): row
        for row in rows if _subscription_source_name(row["source_name"]) in allowed_sources
    }
    names = list(dict.fromkeys(_subscription_source_name(name) for name in [*defaults, *overrides]))
    profiles = []
    for fallback_order, source in enumerate(names):
        item = overrides.get(source) or {}
        profiles.append({
            "source_name": source,
            "display_name": _safe_profile_display_name(
                item.get("display_name", _subscription_display_name(source)), source
            ),
            "sort_order": int(item.get("sort_order", fallback_order)),
            "enabled": bool(item.get("enabled", True)),
            "include_in_auto": bool(item.get("include_in_auto", True)),
            "protocol_label": _subscription_protocol_label(source),
        })
    profiles.sort(key=lambda item: (item["sort_order"], item["source_name"]))
    return _api_no_store(jsonify({
        "ok": True,
        "profiles": profiles,
        "revision": revision,
        "generated_profiles": [{
            "display_name": "Автовыбор | Самый быстрый",
            "protocol_label": "Формируется автоматически из доступных основных профилей",
            "kind": "balancer",
        }],
        "source": "effective_published_catalog",
    }))


def _add_report_months(month: str, offset: int) -> str:
    year, number = map(int, month.split("-"))
    absolute = year * 12 + number - 1 + offset
    return f"{absolute // 12:04d}-{absolute % 12 + 1:02d}"


def _monthly_subscription_revenue(conn, months: list[str]) -> dict[str, int]:
    """Allocate the paid order to its Moscow purchase month and following months."""
    revenue = dict.fromkeys(months, 0)
    amount_sql = _admin_payment_rub_sql()
    payments = conn.execute(f"""
        SELECT strftime('%Y-%m', p.paid_at, '+3 hours') AS paid_month,
               COALESCE(NULLIF(p.period_days, 0), t.duration_days, 30) AS duration_days,
               {amount_sql} AS amount_rub
        FROM payments p LEFT JOIN tariffs t ON t.id=p.tariff_id
        WHERE p.status IN ('paid','succeeded')
          AND p.operation_type IN ('new','renew','upgrade')
          AND COALESCE(p.payment_type,'') NOT IN ('trial','demo')
          AND p.paid_at IS NOT NULL
    """)
    for payment in payments:
        paid_month = payment["paid_month"]
        total_cents = round(payment["amount_rub"] * 100)
        if not paid_month or total_cents <= 0:
            continue
        duration = max(1, min(120, round(payment["duration_days"] / 30.4375)))
        base, remainder = divmod(total_cents, duration)
        for index in range(duration):
            month = _add_report_months(paid_month, index)
            if month in revenue:
                revenue[month] += base + (index < remainder)
    return revenue


def _moscow_report_month() -> str:
    return datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m")


@app.route('/api/admin/expenses', methods=['GET', 'POST'])
@app.route('/api/admin/expenses/<int:expense_id>', methods=['DELETE'])
def api_admin_expenses(expense_id: Optional[int] = None):
    permission = "expenses.manage" if request.method != "GET" else "overview.read"
    if not _admin_authorized(permission):
        return _api_error("admin_forbidden", 403)
    selected_month = _clean_text(request.args.get("month"), 20) or _moscow_report_month()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", selected_month):
        return _api_error("invalid_month", 400)

    try:
        page = max(1, int(request.args.get("page") or 1))
    except (TypeError, ValueError):
        return _api_error("invalid_pagination", 400)
    if request.method == "POST":
        from decimal import Decimal
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or payload.get("recurring_monthly", False) not in (True, False):
            return _api_error("invalid_expense", 400)
        title = _clean_text(payload.get("title"), 100)
        category = _clean_text(payload.get("category"), 32) or "other"
        note = _clean_text(payload.get("note"), 500)
        incurred_on = _clean_text(payload.get("incurred_on"), 32)
        amount = str(payload.get("amount_rub", "")).strip()
        if not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,2})?", amount):
            return _api_error("invalid_expense", 400)
        amount_cents = int(Decimal(amount.replace(",", ".")) * 100)
        try:
            if datetime.strptime(incurred_on, "%Y-%m-%d").strftime("%Y-%m-%d") != incurred_on:
                raise ValueError
        except (TypeError, ValueError):
            return _api_error("invalid_expense", 400)
        if not title or amount_cents <= 0 or amount_cents > 100_000_000_00:
            return _api_error("invalid_expense", 400)
        with get_db() as conn:
            cursor = conn.execute("""INSERT INTO service_expenses
                (title,category,amount_cents,incurred_on,recurring_monthly,note)
                VALUES(?,?,?,?,?,?)""", (
                title, category, amount_cents, incurred_on,
                int(bool(payload.get("recurring_monthly"))), note or None,
            ))
            created_id = int(cursor.lastrowid)
        _append_admin_audit_best_effort("expense.create", "success", actor_id=str(_admin_telegram_id() or "password-session"), target_type="expense", target_id=str(created_id), metadata={"amount_cents": amount_cents})
    elif request.method == "DELETE":
        with get_db() as conn:
            cursor = conn.execute("DELETE FROM service_expenses WHERE id=?", (expense_id,))
        if not cursor.rowcount:
            return _api_error("expense_not_found", 404)
        _append_admin_audit_best_effort("expense.delete", "success", actor_id=str(_admin_telegram_id() or "password-session"), target_type="expense", target_id=str(expense_id))
    series_start = _add_report_months(selected_month, -11)
    months = [_add_report_months(series_start, index) for index in range(12)]
    with get_db() as conn:
        # Aggregate all relevant entries in integer cents. The visible page is
        # deliberately independent of the 12-month report and recurring charges.
        where, values = "", []
        if request.args.get("scope") == "month":
            where = """WHERE substr(incurred_on,1,7)=?
                OR (recurring_monthly=1 AND substr(incurred_on,1,7)<?)"""
            values = [selected_month, selected_month]
        count = int(conn.execute(f"SELECT COUNT(*) FROM service_expenses {where}", values).fetchone()[0])
        page_size = 50
        pages = max(1, (count + page_size - 1) // page_size)
        page = min(page, pages)
        rows = [dict(row) for row in conn.execute(f"""SELECT id,title,category,
            amount_cents/100.0 AS amount_rub,incurred_on,recurring_monthly,note,created_at
            FROM service_expenses {where} ORDER BY incurred_on DESC,id DESC LIMIT ? OFFSET ?""",
            (*values, page_size, (page-1) * page_size))]
        revenue_cents = _monthly_subscription_revenue(conn, months)
        expense_cents = {month: 0 for month in revenue_cents}
        for entry in conn.execute("""SELECT substr(incurred_on,1,7) AS incurred_month,
                recurring_monthly, SUM(amount_cents) AS cents FROM service_expenses
            WHERE substr(incurred_on,1,7)<=? AND (recurring_monthly=1 OR substr(incurred_on,1,7)>=?)
            GROUP BY incurred_month, recurring_monthly""", (selected_month, series_start)):
            for month in expense_cents:
                if entry["incurred_month"] == month or (entry["recurring_monthly"] and entry["incurred_month"] < month):
                    expense_cents[month] += int(entry["cents"])

    monthly = [{
        "month": month,
        "recognized_revenue_rub": revenue_cents[month] / 100.0,
        "expenses_rub": expense_cents[month] / 100.0,
        "net_profit_rub": (revenue_cents[month] - expense_cents[month]) / 100.0,
    } for month in revenue_cents]
    selected = next(item for item in monthly if item["month"] == selected_month)
    return _api_no_store(jsonify({"ok": True, "expenses": rows,
        "total": count, "page": page, "pages": pages, "summary": {
        "month": selected_month,
        "month_revenue_rub": selected["recognized_revenue_rub"],
        "month_expenses_rub": selected["expenses_rub"],
        "month_net_rub": selected["net_profit_rub"],
    }, "monthly": monthly}))


@app.route('/api/admin/campaigns', methods=['GET', 'POST'])
@app.route('/api/admin/campaigns/<int:campaign_id>', methods=['PATCH'])
def api_admin_campaigns(campaign_id: Optional[int] = None):
    from database.db_campaigns import create_campaign, list_campaign_stats, update_campaign

    permission = "campaigns.manage" if request.method != "GET" else "overview.read"
    if not _admin_authorized(permission):
        return _api_error("admin_forbidden", 403)
    if request.method in {"POST", "PATCH"}:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not payload:
            return _api_error("invalid_campaign", 400)
        if "is_active" in payload and (type(payload["is_active"]) not in (int, bool) or payload["is_active"] not in (0, 1)):
            return _api_error("invalid_campaign_status", 400)
        for field in ("entry_bonus_days", "payment_bonus_days"):
            if field in payload and not re.fullmatch(r"[0-9]{1,3}", str(payload[field])):
                return _api_error("invalid_campaign_bonus", 400)
        if "name" in payload and (not isinstance(payload["name"], str) or not 1 <= len(payload["name"].strip()) <= 100):
            return _api_error("invalid_campaign_name", 400)
        if payload.get("code") is not None and (not isinstance(payload["code"], str) or len(payload["code"].strip()) > 40):
            return _api_error("invalid_campaign_code", 400)
    try:
        if request.method == "POST":
            created = create_campaign(
                _clean_text(payload.get("name"), 100),
                code=_clean_text(payload.get("code"), 40) or None,
                entry_bonus_days=int(payload.get("entry_bonus_days") or 0),
                payment_bonus_days=int(payload.get("payment_bonus_days") or 0),
            )
            _append_admin_audit_best_effort(
                "campaign.create", "success", actor_id=str(_admin_telegram_id() or "password-session"),
                target_type="campaign", target_id=str(created["id"]),
            )
        elif request.method == "PATCH":
            changes = {key: payload[key] for key in (
                "name", "is_active", "entry_bonus_days", "payment_bonus_days"
            ) if key in payload}
            if not changes:
                return _api_error("invalid_campaign", 400)
            updated = update_campaign(int(campaign_id), **changes)
            if not updated:
                return _api_error("campaign_not_found", 404)
            _append_admin_audit_best_effort(
                "campaign.update", "success", actor_id=str(_admin_telegram_id() or "password-session"),
                target_type="campaign", target_id=str(campaign_id), metadata={"fields": sorted(changes)},
            )
    except (TypeError, ValueError, sqlite3.IntegrityError) as exc:
        return _api_error(str(exc) if isinstance(exc, ValueError) else "campaign_conflict", 400)

    bot_username = _get_bot_username().lstrip("@")
    campaigns = list_campaign_stats()
    for item in campaigns:
        item["link"] = f"https://t.me/{bot_username}?start=ad_{item['code']}" if bot_username else None
    return _api_no_store(jsonify({"ok": True, "campaigns": campaigns}))


from admin_broadcast_api import register_broadcast_routes
register_broadcast_routes(app, _admin_authorized, _append_admin_audit_best_effort, ASYNC_EXECUTOR, config)


@app.route('/api/admin/promocodes', methods=['GET', 'POST'])
@app.route('/api/admin/promocodes/<int:promocode_id>', methods=['PATCH'])
def api_admin_promocodes(promocode_id: Optional[int] = None):
    from database.db_promocodes import create_promocode, get_all_promocodes, update_promocode

    permission = "promocodes.manage" if request.method != "GET" else "overview.read"
    if not _admin_authorized(permission):
        return _api_error("admin_forbidden", 403)
    if request.method in {"POST", "PATCH"}:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not payload:
            return _api_error("invalid_promocode", 400)
        if "is_active" in payload and (type(payload["is_active"]) not in (int, bool) or payload["is_active"] not in (0, 1)):
            return _api_error("invalid_promocode_status", 400)
        for field in ("max_uses", "duration_days", "discount_value"):
            if field in payload and not re.fullmatch(r"[0-9]{1,15}", str(payload[field])):
                return _api_error("invalid_promocode", 400)
    try:
        if request.method == "POST":
            if not isinstance(payload.get("code"), str):
                return _api_error("invalid_promocode_code", 400)
            code = payload["code"].strip().upper()
            discount_type = str(payload.get("discount_type") or "fixed").lower()
            discount_value = int(payload.get("discount_value") or 0)
            max_uses = int(payload.get("max_uses") or 0)
            duration_days = int(payload.get("duration_days") or 0)
            if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
                raise ValueError("invalid_promocode_code")
            if discount_type not in {"fixed", "percent"} or max_uses < 1 or not 1 <= duration_days <= 3650:
                raise ValueError("invalid_promocode")
            if discount_type == "percent" and not 1 <= discount_value <= 100:
                raise ValueError("invalid_promocode_discount")
            if discount_type == "fixed" and not 1 <= discount_value <= 1_000_000:
                raise ValueError("invalid_promocode_discount")
            created_id = create_promocode(
                code, discount_value if discount_type == "fixed" else 0, max_uses, duration_days,
                discount_type=discount_type,
                discount_percent=discount_value if discount_type == "percent" else 0,
            )
            if not created_id:
                return _api_error("promocode_conflict", 409)
            _append_admin_audit_best_effort(
                "promocode.create", "success", actor_id=str(_admin_telegram_id() or "password-session"),
                target_type="promocode", target_id=str(created_id),
            )
        elif request.method == "PATCH":
            changes = {key: payload[key] for key in ("max_uses", "expires_at", "is_active") if key in payload}
            if not changes:
                return _api_error("invalid_promocode", 400)
            if "expires_at" in changes:
                try:
                    expires = datetime.fromisoformat(str(changes["expires_at"]).replace("Z", "+00:00"))
                    # The bot compares expiration to naive server-local datetime.now().
                    if expires.tzinfo is not None:
                        expires = expires.astimezone().replace(tzinfo=None)
                    changes["expires_at"] = expires.isoformat()
                except (ValueError, OverflowError, OSError):
                    return _api_error("invalid_promocode_expiry", 400)
            updated = update_promocode(int(promocode_id), **changes)
            if not updated:
                return _api_error("promocode_not_found", 404)
            _append_admin_audit_best_effort(
                "promocode.update", "success", actor_id=str(_admin_telegram_id() or "password-session"),
                target_type="promocode", target_id=str(promocode_id), metadata={"fields": sorted(changes)},
            )
    except (TypeError, ValueError) as exc:
        return _api_error(str(exc) if isinstance(exc, ValueError) else "invalid_promocode", 400)
    promocodes = get_all_promocodes()
    now = datetime.now().astimezone()
    for promo in promocodes:
        try:
            expires = datetime.fromisoformat(promo["expires_at"]).astimezone()
            promo["expires_at_utc"] = expires.astimezone(timezone.utc).isoformat()
            promo["expired"] = expires < now
        except (ValueError, TypeError, OverflowError, OSError):
            promo["expires_at_utc"] = None
            promo["expired"] = None
    return _api_no_store(jsonify({"ok": True, "promocodes": promocodes}))


@app.route('/api/admin/friend-subscriptions', methods=['GET', 'POST'])
def api_admin_friend_subscriptions():
    if not _admin_authorized('subscriptions.manage'):
        return _api_error('admin_forbidden', 403)
    from bot.services.friend_subscriptions import validate_options, reserve_guest, provision_guest, list_guests
    created_id = None
    if request.method == 'POST':
        if request.headers.get('Origin', '') not in {'https://arccnet.space', 'https://www.arccnet.space', 'https://panel.arccnet.space',
                                                    'http://127.0.0.1:5173', 'http://localhost:5173'}:
            logger.warning('friend_create_origin_rejected origin=%r fetch_site=%r', request.headers.get('Origin', '')[:120], request.headers.get('Sec-Fetch-Site', '')[:30])
            return _api_error('invalid_origin', 403)
        try:
            options = validate_options(request.get_json(silent=True))
        except (ValueError, TypeError, AttributeError):
            return _api_error('invalid_friend_options', 400)
        row, created = reserve_guest(options, str(_admin_telegram_id() or 'password-session'))
        created_id = row['id']
        if created:
            try:
                ASYNC_EXECUTOR.run(provision_guest(row), timeout=90)
            except Exception:
                return _api_error('friend_provision_failed', 502)
            _append_admin_audit_best_effort('friend.create', 'success', target_type='friend_subscription',
                target_id=str(row['id']), metadata={'days': options['days'], 'devices': options['device_limit'],
                                                  'lte_quota_gb': options['lte_quota_gb']})
    guests = []
    guest_rows = list_guests()
    try:
        from bot.services.friend_subscriptions import guest_presence
        activity = ASYNC_EXECUTOR.run(guest_presence(guest_rows), timeout=10) if guest_rows else {}
    except Exception:
        activity = {}
    for row in guest_rows:
        active = row['state'] == 'active' and row['expires_at'] > datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        guests.append({key: row[key] for key in ('id', 'label', 'device_limit', 'lte_quota_gb', 'expires_at', 'state', 'devices_used')})
        guests[-1].update(activity.get(row['id'], {'online': None, 'last_activity': None}))
        if not active:
            guests[-1]['online'] = False
        guests[-1]['sub_url'] = shared_subscription_url(SUBSCRIPTION_URL, row['sub_id']) if active and row['sub_id'] else None
    return _api_no_store(jsonify({'ok': True, 'subscriptions': guests,
                                'created_id': created_id}))


@app.route('/api/admin/friend-subscriptions/<int:guest_id>', methods=['DELETE'])
def api_admin_delete_friend_subscription(guest_id):
    if not _admin_authorized('subscriptions.manage'):
        return _api_error('admin_forbidden', 403)
    if request.headers.get('Origin', '') not in {'https://arccnet.space', 'https://www.arccnet.space', 'https://panel.arccnet.space',
                                                'http://127.0.0.1:5173', 'http://localhost:5173'}:
        return _api_error('invalid_origin', 403)
    with get_db() as conn:
        row = conn.execute('SELECT user_id FROM friend_subscriptions WHERE id=?', (guest_id,)).fetchone()
        if not row:
            return _api_error('friend_not_found', 404)
        conn.execute("UPDATE friend_subscriptions SET state='deleting',expires_at=datetime('now') WHERE id=? AND state!='deleted'", (guest_id,))
        conn.execute("UPDATE vpn_keys SET expires_at=datetime('now') WHERE user_id=?", (row['user_id'],))
    _append_admin_audit_best_effort('friend.delete', 'success', target_type='friend_subscription', target_id=str(guest_id))
    return _api_no_store(jsonify({'ok': True}))


@app.route('/api/admin/users/<int(signed=True):telegram_id>/subscription', methods=['GET', 'PATCH'])
def api_admin_user_subscription(telegram_id: int):
    if not _admin_authorized("subscriptions.manage"):
        return _api_error("admin_forbidden", 403)
    if request.method == "GET":
        blocked = None
        with get_db() as conn:
            try:
                friend_access.validate_gift(conn, telegram_id)
            except friend_access.GiftError as error:
                blocked = error.code
        return _api_no_store(jsonify(ok=True, gift_blocked=blocked, tariffs=[
            {field: t[field] for field in ("id", "name", "duration_days", "device_limit", "lte_quota_gb")}
            for t in get_all_tariffs()
        ]))
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _api_error("invalid_action", 400)
    action = str(payload.get("action") or "")
    synchronize_panel = False
    reset_lte_username = ""
    synchronize_lte = False
    gift = action == "grant_friend"
    term_action = gift or action in {"adjust_days", "activate_days", "sync_term"}
    prepared = None
    if gift and payload.get("expected_key_id") == 0:
        from bot.services.account_gift import prepare_identity
        with get_db() as conn:
            try:
                uid, _ = friend_access.validate_gift(conn, telegram_id, payload)
            except friend_access.GiftError as error:
                return _api_error(error.code, error.status)
        try:
            prepared = ASYNC_EXECUTOR.run(prepare_identity(uid, payload["device_limit"]), timeout=25)
        except Exception:
            return _api_error("identity_unavailable", 502)
    with get_db() as conn:
        if (term_action or action == "set_plan_limits") and not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""SELECT vk.id,vk.expires_at,vk.user_id,vk.panel_disabled_at FROM vpn_keys vk JOIN users u ON u.id=vk.user_id
            WHERE u.telegram_id=? ORDER BY (vk.expires_at>datetime('now')) DESC,vk.expires_at DESC,vk.id DESC LIMIT 1""", (telegram_id,)).fetchone()
        metadata: dict[str, Any] = {"action": action}
        if gift:
            try:
                row = friend_access.save_gift(conn, telegram_id, payload, prepared)
            except friend_access.GiftError as error:
                return _api_error(error.code, error.status)
        if not row:
            return _api_error("subscription_not_found", 404)
        key_id = int(row["id"])
        if gift:
            synchronize_panel = True
            metadata.update(days=payload["days"], devices=payload["device_limit"], lte_quota_gb=payload.get("lte_quota_gb"),
                            previous_expiry=payload["expected_expires_at"], new_expiry=row["expires_at"])
        elif term_action:
            # Compare the version the operator actually saw, under the same write lock.
            # Older clients do not send a version, except that a sync always needs one.
            if (action == "sync_term" or "expected_key_id" in payload or "expected_expires_at" in payload):
                if (payload.get("expected_key_id") != key_id
                        or payload.get("expected_expires_at") != row["expires_at"]):
                    return _api_error("subscription_changed", 409)
            if conn.execute("SELECT is_banned FROM users WHERE id=?", (row["user_id"],)).fetchone()[0]:
                return _api_error("user_banned", 409)
            if row["panel_disabled_at"] and action != "activate_days":
                return _api_error("subscription_disabled", 409)

            now = datetime.now(timezone.utc).replace(microsecond=0)
            try:
                current = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
                if current.tzinfo is None:
                    current = current.replace(tzinfo=timezone.utc)
                current = current.astimezone(timezone.utc)
            except (TypeError, ValueError, AttributeError):
                return _api_error("invalid_expiry", 409)
            if action == "sync_term":
                if current <= now:
                    return _api_error("term_would_expire", 409)
            else:
                days = payload.get("days")
                if (type(days) is not int or days == 0 or abs(days) > 1095
                        or (action == "activate_days" and days < 0)):
                    return _api_error("invalid_days", 400)
                base = now if action == "activate_days" else max(current, now)
                try:
                    target = base + timedelta(days=days)
                except OverflowError:
                    return _api_error("invalid_expiry", 409)
                if target <= now:
                    return _api_error("term_would_expire", 409)
                conn.execute(
                    "UPDATE vpn_keys SET expires_at=?,panel_disabled_at=NULL WHERE id=?",
                    (target.strftime("%Y-%m-%d %H:%M:%S"), key_id),
                )
                if friend_access.enabled(conn):
                    conn.execute("""UPDATE account_friend_access SET expires_at=?
                        WHERE vpn_key_id=? AND expires_at>datetime('now') AND ? > datetime('now')""",
                        (target.strftime("%Y-%m-%d %H:%M:%S"), key_id, row["expires_at"]))
                metadata.update(days=days, previous_expiry=row["expires_at"],
                                new_expiry=target.isoformat(), from_now=base == now)
            synchronize_panel = True
        elif action == "disable":
            conn.execute("UPDATE vpn_keys SET expires_at=datetime('now'),panel_disabled_at=datetime('now') WHERE id=?", (key_id,))
            synchronize_panel = True
        elif action == "set_plan_limits":
            tariff_id = payload.get("tariff_id")
            devices = payload.get("device_limit")
            quota = payload.get("lte_quota_gb")
            if (type(devices) is not int or not 1 <= devices <= 100
                    or type(quota) is not int or not 0 <= quota <= 1000
                    or (tariff_id is not None and type(tariff_id) is not int)):
                return _api_error("invalid_limits", 400)
            if "expected_limits" in payload:
                before = conn.execute(
                    """SELECT vk.tariff_id,u.device_limit,u.lte_quota_gb FROM vpn_keys vk
                       JOIN users u ON u.id=vk.user_id WHERE vk.id=?""", (key_id,)
                ).fetchone()
                expected = {"key_id": key_id, "tariff_id": before["tariff_id"],
                            "device_limit": before["device_limit"], "lte_quota_gb": before["lte_quota_gb"] or 0}
                if payload["expected_limits"] != expected:
                    return _api_error("subscription_changed", 409)
            if tariff_id is not None:
                tariff = conn.execute(
                    "SELECT traffic_limit_gb FROM tariffs WHERE id=? AND is_active=1", (tariff_id,)
                ).fetchone()
                if tariff is None:
                    return _api_error("invalid_tariff", 400)
                traffic_gb = int(tariff["traffic_limit_gb"] or 0)
                conn.execute("UPDATE vpn_keys SET tariff_id=?,traffic_limit=? WHERE id=?",
                             (tariff_id, traffic_gb * 1024**3, key_id))
                conn.execute("UPDATE users SET traffic_monthly_limit_gb=? WHERE id=?",
                             (traffic_gb, row["user_id"]))
            conn.execute("UPDATE users SET device_limit=?,lte_quota_gb=? WHERE id=?",
                         (devices, quota, row["user_id"]))
            metadata.update(tariff_id=tariff_id, device_limit=devices, lte_quota_gb=quota)
            synchronize_panel = synchronize_lte = True
        elif action == "regenerate_url":
            if payload.get("confirm_reissue") is not True:
                return _api_error("confirmation_required", 409)
            conn.execute("UPDATE vpn_keys SET sub_id=? WHERE id=?", (secrets.token_urlsafe(32), key_id))
            conn.execute("""UPDATE user_devices SET is_active=0,revoked_at=NULL,
                device_token_hash=lower(hex(randomblob(32))),
                device_sub_id=lower(hex(randomblob(16))) WHERE user_id=? AND vpn_key_id=?""",
                (int(row["user_id"]), key_id))
        elif action == "reset_lte_traffic":
            lte = conn.execute("SELECT lte_panel_username FROM users WHERE id=?", (int(row["user_id"]),)).fetchone()
            reset_lte_username = str(lte["lte_panel_username"] or "") if lte else ""
            if not reset_lte_username:
                return _api_error("lte_identity_not_found", 404)
            metadata["counter"] = "lte"
        else:
            return _api_error("invalid_action", 400)
        result = conn.execute("""SELECT vk.*,
            CASE WHEN vk.expires_at>datetime('now') THEN 1 ELSE 0 END AS active
            FROM vpn_keys vk WHERE vk.id=?""", (key_id,)).fetchone()
    async def sync_lte_settings():
        from bot.services.lte_identity import provision_lte_identity
        from bot.services.remnawave_stats import remnawave_authority_config
        from database.db_webapp import get_lte_identity_by_id

        identity = get_lte_identity_by_id(int(row["user_id"])) or {}
        quota = int(identity.get("lte_quota_gb") or 0)
        if not quota and not identity.get("lte_panel_username"):
            return
        with get_db() as db:
            user = dict(db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone())
        client = RemnawaveClient(remnawave_authority_config())
        try:
            expiry = datetime.fromisoformat(result["expires_at"].replace("Z", "+00:00"))
            await provision_lte_identity(client, user=user, expires_at=expiry,
                quota_gb=quota if result["active"] and not user.get("is_banned") else 0,
                device_limit=user["device_limit"], persist_base_quota=False)
        finally:
            await client.close()

    if reset_lte_username:
        try:
            runtime = _load_remnawave_runtime_config()
            client = RemnawaveClient({
                "panel_api_url": runtime["REMNAWAVE_PANEL_URL"],
                "panel_api_token": runtime["REMNAWAVE_API_TOKEN"],
            })
            try:
                async def reset_lte():
                    from database.db_webapp import get_lte_identity_by_id
                    from bot.services.lte_identity import lte_quota_patch
                    identity = get_lte_identity_by_id(int(row["user_id"])) or {}
                    before = await client.get_user(reset_lte_username)
                    if not before or not identity.get("lte_client_uuid") or before.get("vlessUuid") != identity["lte_client_uuid"]:
                        return None
                    if not await client.reset_client_traffic(0, reset_lte_username):
                        return None
                    after = await client.get_user(reset_lte_username)
                    if not after or after.get("vlessUuid") != identity["lte_client_uuid"]:
                        return None
                    patch = lte_quota_patch({**identity, "subscription_expires_at": result["expires_at"]}, after)
                    if patch:
                        await client._request("PATCH", "/api/users", json=patch)
                    verified = await client.get_user(reset_lte_username)
                    if not verified or any(verified.get(field) != value for field, value in patch.items()):
                        return None
                    return (verified.get("userTraffic") or {}).get("usedTrafficBytes")

                used_after_reset = ASYNC_EXECUTOR.run(reset_lte(), timeout=25)
                panel_synced = used_after_reset is not None
            finally:
                ASYNC_EXECUTOR.run(client.close(), timeout=5)
            if panel_synced:
                with get_db() as conn:
                    conn.execute("UPDATE users SET lte_used_bytes=?,lte_notified_pct=100,lte_usage_synced_at=CURRENT_TIMESTAMP WHERE id=?", (used_after_reset, int(row["user_id"])))
        except Exception:
            logger.exception("Admin LTE traffic reset failed")
            panel_synced = False
        if not panel_synced:
            return _api_error("panel_sync_failed", 502)
    elif synchronize_panel:
        try:
            panel_synced = ASYNC_EXECUTOR.run(
                disable_key_on_panel(key_id) if action == "disable" else push_key_to_panel(key_id),
                timeout=15,
            )
            if panel_synced and (synchronize_lte or term_action or action == "disable"):
                ASYNC_EXECUTOR.run(sync_lte_settings(), timeout=25)
        except Exception:
            logger.exception("Admin subscription panel synchronization failed")
            panel_synced = False
        if not panel_synced:
            try:
                _append_admin_audit_best_effort(
                    "subscription.manage", "panel_sync_failed",
                    actor_id=str(_admin_telegram_id() or "password-session"),
                    target_type="vpn_key", target_id=str(key_id), metadata=metadata,
                )
            except Exception:
                logger.exception("Admin subscription panel-sync failure audit failed")
            if term_action:
                return _api_error("panel_sync_failed", 502, term_saved=True, key_id=key_id,
                                  expires_at=result["expires_at"], panel_synced=False)
            return _api_error("panel_sync_failed", 502)
    _append_admin_audit_best_effort("subscription.manage", "success", actor_id=str(_admin_telegram_id() or "password-session"), target_type="vpn_key", target_id=str(key_id), metadata=metadata)
    return _api_no_store(jsonify({
        "ok": True, "key_id": key_id, "expires_at": result["expires_at"],
        "active": bool(result["active"]),
        "timeline_event": {"kind": "admin", "at": datetime.now(timezone.utc).isoformat(),
            "title": "Действие администратора", "detail": f"subscription.manage · {action}"},
        "panel_synced": bool(synchronize_panel or reset_lte_username),
    }))


@app.route('/api/admin/feedback', methods=['GET'])
def api_admin_feedback():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    event = str(request.args.get("event") or "all")
    answer = str(request.args.get("answer") or "all")
    paid = str(request.args.get("paid") or "all")
    if event not in {"all", "trial", "winback"} or paid not in {"all", "yes", "no"}:
        return _api_error("invalid_filter", 400)
    valid_answers = {"all", "unanswered", "problems", "great", "connection", "speed", "service", "setup",
                     "expensive", "quality", "competitor", "other"}
    if answer not in valid_answers:
        return _api_error("invalid_filter", 400)
    try:
        cursor = max(0, int(request.args.get("cursor", "0")))
        limit = max(1, min(100, int(request.args.get("limit", "25"))))
    except ValueError:
        return _api_error("invalid_pagination", 400)
    with get_db() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lifecycle_events'").fetchone():
            return _api_no_store(jsonify({"ok": True, "summary": [], "items": [], "total": 0,
                                          "cursor": cursor, "next_cursor": None}))
        paid_sql = """EXISTS (SELECT 1 FROM payments p WHERE p.user_id=le.user_id
            AND p.status IN ('paid','succeeded') AND COALESCE(p.payment_type,'')!='trial'
            AND COALESCE(p.operation_type,'')!='trial_start'
            AND COALESCE(p.offer_code,'')!='email_paid_trial')"""
        base = f"""FROM lifecycle_events le JOIN users u ON u.id=le.user_id
            WHERE le.event_key IN ('trial_day1_rating','day5_rating','expired_winback')
              AND (le.sent_at IS NOT NULL OR (le.answer IS NOT NULL AND trim(le.answer)!=''))"""
        summary = [dict(row) for row in conn.execute(f"""
            SELECT CASE WHEN le.event_key='expired_winback' THEN 'winback' ELSE 'trial' END AS event,
                   CASE WHEN le.answer IS NULL OR trim(le.answer)='' THEN 'unanswered'
                        WHEN instr(le.answer,':')>0 THEN trim(substr(le.answer,1,instr(le.answer,':')-1))
                        ELSE trim(le.answer) END AS answer,
                   COUNT(*) AS count,
                   SUM(CASE WHEN {paid_sql} THEN 1 ELSE 0 END) AS paid_count
            {base}
            GROUP BY event,answer ORDER BY event, count DESC
        """).fetchall()]
        filters = ["(le.answer IS NULL OR trim(le.answer)='')"] if answer == 'unanswered' else ["le.answer IS NOT NULL", "trim(le.answer)!=''"]
        params: list[Any] = []
        if event != "all":
            filters.append("le.event_key='expired_winback'" if event == "winback"
                           else "le.event_key IN ('trial_day1_rating','day5_rating')")
        answer_code = "trim(CASE WHEN instr(le.answer,':')>0 THEN substr(le.answer,1,instr(le.answer,':')-1) ELSE le.answer END)"
        if answer == 'problems':
            filters.append(f"{answer_code} IN ('connection','speed','service','setup','quality')")
        elif answer not in ('all', 'unanswered'):
            filters.append(f"{answer_code}=?")
            params.append(answer)
        needle = _clean_text(request.args.get('q'), 100).lower()
        if needle:
            conn.create_function('arc_casefold', 1, lambda value: str(value or '').casefold())
            filters.append("(arc_casefold(COALESCE(u.username,'') || ' ' || COALESCE(u.first_name,'') || ' ' || CAST(u.telegram_id AS TEXT) || ' ' || COALESCE(le.answer,'')) LIKE ? ESCAPE '\\')")
            params.append('%' + needle.casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%')
        if paid != "all":
            filters.append(paid_sql if paid == "yes" else "NOT " + paid_sql)
        where = base + " AND " + " AND ".join(filters)
        total = int(conn.execute(f"SELECT COUNT(*) {where}", params).fetchone()[0])
        items = [dict(row) for row in conn.execute(f"""
            SELECT u.telegram_id,u.username,u.first_name,le.event_key,le.answer,
                   le.sent_at,le.answered_at,{paid_sql} AS has_paid
            {where} ORDER BY COALESCE(le.answered_at,le.sent_at) DESC,le.id DESC
            LIMIT ? OFFSET ?
        """, (*params, limit, cursor)).fetchall()]
    return _api_no_store(jsonify({"ok": True, "summary": summary, "items": items,
                                  "total": total, "cursor": cursor,
                                  "next_cursor": cursor + limit if cursor + limit < total else None}))


@app.route('/api/admin/users/<int(signed=True):telegram_id>', methods=['GET'])
def api_admin_user_detail(telegram_id: int):
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    try:
        payment_cursor = int(request.args.get('payment_cursor', 0))
        if not 0 <= payment_cursor <= 2_147_483_647:
            return _api_error('invalid_pagination', 400)
    except ValueError:
        return _api_error('invalid_pagination', 400)
    with get_db() as conn:
        from database.db_lte_addons import reconcile_lte_addons
        reconcile_lte_addons(conn, telegram_id=telegram_id)
        user = conn.execute("""SELECT id,telegram_id,username,first_name,created_at,
            device_limit,COALESCE(lte_quota_gb,0) AS lte_base_quota_gb,
            COALESCE(lte_quota_gb,0)+COALESCE(lte_cycle_bonus_gb,0) AS lte_quota_gb,
            COALESCE(lte_cycle_bonus_gb,0) AS lte_cycle_bonus_gb,
            COALESCE(lte_used_bytes,0) AS lte_used_bytes,
            COALESCE(enforce_device_tokens,0) AS enforce_device_tokens,
            COALESCE(personal_balance,0)/100.0 AS balance_rub
            FROM users WHERE telegram_id=?""", (telegram_id,)).fetchone()
        if not user:
            return _api_error("user_not_found", 404)
        user_id = int(user["id"])
        is_friend = friend_access.active_sql(conn, "vk.user_id")
        subscriptions = [dict(row) for row in conn.execute(f"""SELECT vk.id,vk.custom_name,vk.tariff_id,
            ({is_friend} AND vk.expires_at>datetime('now')) AS is_friend,
            vk.expires_at,vk.created_at,vk.traffic_used,vk.traffic_limit,vk.online_devices,
            vk.last_online_at,vk.panel_disabled_at,t.name AS tariff_name,s.name AS server_name,
            EXISTS(SELECT 1 FROM trial_entitlements te
              WHERE te.vpn_key_id=vk.id AND te.status='active') AS is_trial,
            CASE WHEN vk.expires_at>datetime('now') THEN 1 ELSE 0 END AS active
            FROM vpn_keys vk LEFT JOIN tariffs t ON t.id=vk.tariff_id
            LEFT JOIN servers s ON s.id=vk.server_id
            WHERE vk.user_id=? ORDER BY vk.expires_at DESC,vk.id DESC""", (user_id,)).fetchall()]
        payments = [dict(row) for row in conn.execute(f"""SELECT p.order_id,p.payment_type,p.operation_type,
            p.offer_code,p.status,p.period_days,COALESCE(p.paid_at,p.fulfilled_at) AS paid_at,p.is_custom_tariff,p.requested_device_limit,p.requested_lte_quota_gb,p.addon_kind,p.addon_units,p.addon_lte_gb,p.addon_device_units,t.device_limit AS tariff_device_limit,t.lte_quota_gb AS tariff_lte_quota_gb,t.name AS tariff_name,
            {_admin_payment_rub_sql()} AS amount_rub,
            CASE WHEN p.payment_type='crypto' THEN p.amount_cents/100.0 ELSE 0 END AS amount_usd,
            CASE WHEN p.payment_type='stars' THEN COALESCE(p.amount_stars,0) ELSE 0 END AS amount_stars
            FROM payments p LEFT JOIN tariffs t ON t.id=p.tariff_id
            WHERE p.user_id=? ORDER BY COALESCE(p.paid_at,p.fulfilled_at) DESC,p.id DESC LIMIT 100 OFFSET ?""", (user_id,payment_cursor)).fetchall()]
        from bot.services.payment_labels import payment_label
        for payment in payments:
            payment["tariff_name"] = payment_label(payment)
        devices = [dict(row) for row in conn.execute("""SELECT id,display_name,platform,model,
            COALESCE(is_active,1) AS active,imported_at,last_seen_at,revoked_at
            FROM user_devices WHERE user_id=? AND (COALESCE(is_active,1)=1 OR id IN (
                SELECT id FROM user_devices WHERE user_id=? AND is_active=0
                ORDER BY COALESCE(revoked_at,last_seen_at,imported_at) DESC,id DESC LIMIT 50))
            ORDER BY active DESC,COALESCE(last_seen_at,imported_at) DESC,id DESC""", (user_id,user_id)).fetchall()]
        referral_friends = [dict(row) for row in conn.execute("""
            WITH referral_edges AS (
              SELECT id AS referral_id FROM users WHERE referred_by=?
              UNION
              SELECT referral_id FROM referral_stats WHERE referrer_id=? AND level=1
            )
            SELECT invited.telegram_id,invited.username,invited.first_name,invited.created_at,
              EXISTS(
                SELECT 1 FROM payments p
                WHERE p.user_id=invited.id AND p.status IN ('paid','succeeded')
                  AND COALESCE(p.payment_type,'')!='trial'
                  AND COALESCE(p.operation_type,'')!='trial_start'
                  AND COALESCE(p.offer_code,'')!='email_paid_trial'
              ) AS has_paid,
              COALESCE((
                SELECT SUM(rs.total_reward_days) FROM referral_stats rs
                WHERE rs.referrer_id=? AND rs.referral_id=invited.id AND rs.level=1
              ),0) AS reward_days
            FROM referral_edges edge JOIN users invited ON invited.id=edge.referral_id
            ORDER BY invited.created_at DESC,invited.id DESC
            LIMIT 200
        """, (user_id, user_id, user_id)).fetchall()]
        referral_summary = {
            "invited_count": len(referral_friends),
            "paid_count": sum(1 for item in referral_friends if item.get("has_paid")),
            "earned_days": sum(int(item.get("reward_days") or 0) for item in referral_friends),
            "friends": referral_friends,
        }
        lifecycle_answers = []
        has_lifecycle_events = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lifecycle_events'"
        ).fetchone()
        if has_lifecycle_events:
            lifecycle_answers = [dict(row) for row in conn.execute("""
                SELECT event_key,answer,sent_at,answered_at
                FROM lifecycle_events
                WHERE user_id=? AND answer IS NOT NULL AND trim(answer)!=''
                ORDER BY COALESCE(answered_at,sent_at) DESC,id DESC
            """, (user_id,)).fetchall()]
        timeline = []
        for item in subscriptions:
            timeline.append({"kind": "subscription", "at": item.get("created_at"), "title": "Подписка создана", "detail": item.get("tariff_name") or item.get("custom_name") or f"Подписка #{item['id']}"})
            if item.get("panel_disabled_at"):
                timeline.append({"kind": "subscription", "at": item["panel_disabled_at"], "title": "Подписка отключена", "detail": "Доступ остановлен"})
        for item in payments:
            amount = item.get("amount_rub") or item.get("amount_usd") or item.get("amount_stars") or 0
            timeline.append({"kind": "payment", "at": item.get("paid_at"), "title": "Оплата", "detail": f"{item.get('tariff_name') or item.get('payment_type')} · {amount:g}"})
        for item in devices:
            timeline.append({"kind": "device", "at": item.get("imported_at"), "title": "Устройство подключено", "detail": item.get("display_name") or item.get("model") or item.get("platform") or "Устройство"})
            if item.get("revoked_at"):
                timeline.append({"kind": "device", "at": item["revoked_at"], "title": "Устройство отключено", "detail": item.get("display_name") or item.get("model") or "Устройство"})
        key_ids = [str(item["id"]) for item in subscriptions]
        if key_ids:
            placeholders = ",".join("?" for _ in key_ids)
            audit_rows = conn.execute(f"""SELECT action,outcome,metadata_json,created_at
                FROM admin_audit_events WHERE target_type='vpn_key'
                  AND target_id IN ({placeholders}) ORDER BY id DESC LIMIT 100""", key_ids).fetchall()
            for row in audit_rows:
                try:
                    metadata = json.loads(row["metadata_json"] or "{}")
                except (TypeError, ValueError):
                    metadata = {}
                timeline.append({"kind": "admin", "at": row["created_at"], "title": "Действие администратора", "detail": f"{row['action']} · {metadata.get('action') or row['outcome']}"})
        timeline = sorted((item for item in timeline if item.get("at")), key=lambda item: str(item["at"]), reverse=True)[:200]
    user_payload = dict(user)
    presence_authoritative, live_presence = _admin_live_presence()
    presence = live_presence.get(user_id) if presence_authoritative else None
    if presence:
        user_payload["online_node"] = presence.get("online_node")
        user_payload["online_at"] = presence.get("online_at")
    else:
        latest = subscriptions[0] if subscriptions else {}
        user_payload["online_node"] = latest.get("server_name")
        user_payload["online_at"] = latest.get("last_online_at")
    return _api_no_store(jsonify({
        "ok": True, "user": user_payload, "subscriptions": subscriptions,
        "payments": payments, "devices": devices, "referrals": referral_summary,
        "timeline": timeline, "lifecycle_answers": lifecycle_answers,
    }))


@app.route('/api/admin/users/<int(signed=True):telegram_id>/profile', methods=['GET'])
def api_admin_user_profile(telegram_id: int):
    response = api_admin_user_detail(telegram_id)
    if response.status_code != 200:
        return response
    payload = response.get_json()
    from bot.services.admin_profile import profile_facts
    user_id = int(payload['user']['id'])
    with get_db() as conn:
        payload['summary'] = profile_facts(conn, user_id, payload['subscriptions'])
        if any(col['name'] == 'is_banned' for col in conn.execute('PRAGMA table_info(users)')):
            payload['user']['blocked'] = bool(conn.execute(
                'SELECT is_banned FROM users WHERE id=?', (user_id,)
            ).fetchone()[0])
        payment_count = conn.execute('SELECT COUNT(*) FROM payments WHERE user_id=?', (user_id,)).fetchone()[0]
        payment_cursor = max(0, int(request.args.get('payment_cursor', 0)))
        payload['payments_page'] = {'cursor': payment_cursor, 'total': payment_count,
            'next_cursor': payment_cursor+100 if payment_cursor+100<payment_count else None}
        payload['support'] = None
        # Optional profile fields do not represent an attempted support action.
        viewer = _admin_access_context()
        if viewer and role_allows(viewer["role"], "support.read"):
            payload['support'] = [dict(row) for row in conn.execute('''
                SELECT t.id,t.status,t.created_at,t.updated_at,t.ai_handoff_reason,
                  (SELECT COUNT(*) FROM support_messages m WHERE m.thread_id=t.id) AS messages_count,
                  (SELECT COUNT(*) FROM support_messages m WHERE m.thread_id=t.id AND m.sender='user') AS user_messages
                FROM support_threads t WHERE t.user_id=? ORDER BY t.updated_at DESC
            ''', (user_id,))]
    authoritative, live = _admin_live_presence()
    observed = _ADMIN_ACTIVITY_CACHE.get(user_id, {}) if authoritative else {}
    local_dates = [str(sub['last_online_at']) for sub in payload['subscriptions'] if sub.get('last_online_at')]
    payload['presence'] = {
        'online': user_id in live if authoritative else None,
        'last_online_at': observed.get('online_at') or (max(local_dates) if local_dates else None),
        'last_node': observed.get('online_node'),
        'source': 'Remnawave' if authoritative else 'Локальный учёт; панель недоступна',
        'checked_at': datetime.now(timezone.utc).isoformat(),
    }
    return _api_no_store(jsonify(payload))


_ADMIN_PRESENCE_CACHE: tuple[float, bool, dict[int, dict[str, Any]]] = (0.0, False, {})
_ADMIN_ACTIVITY_CACHE: dict[int, dict[str, Any]] = {}
_ADMIN_CDN_CACHE: dict[int, tuple[str, float | None]] = {}
_ADMIN_ONLINE_WINDOW = timedelta(minutes=3)


async def _admin_panel_users(client):
    users = []
    for _ in range(100):
        page = await client._request("GET", "/api/users", params={"start": len(users), "size": 500})
        batch = page["users"]
        total = int(page["total"])
        users.extend(batch)
        if len(users) >= total:
            return {"users": users, "total": total}
        if not batch:
            break
    raise ValueError("Incomplete Remnawave presence snapshot")


def _panel_online_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _admin_live_presence(snapshot=None) -> tuple[bool, dict[int, dict[str, Any]]]:
    """Resolve recent panel and CDN activity once per customer."""
    global _ADMIN_PRESENCE_CACHE, _ADMIN_ACTIVITY_CACHE, _ADMIN_CDN_CACHE
    now = time.monotonic()
    if now - _ADMIN_PRESENCE_CACHE[0] < 10:
        return _ADMIN_PRESENCE_CACHE[1], _ADMIN_PRESENCE_CACHE[2]
    try:
        if snapshot is None:
            runtime = _load_remnawave_runtime_config()

            async def fetch():
                client = RemnawaveClient({
                    "panel_api_url": runtime["REMNAWAVE_PANEL_URL"],
                    "panel_api_token": runtime["REMNAWAVE_API_TOKEN"],
                })
                try:
                    return await _admin_panel_users(client), await client._request("GET", "/api/nodes")
                finally:
                    await client.close()

            snapshot = ASYNC_EXECUTOR.run(fetch(), timeout=12)
        result, nodes = snapshot
        nodes_by_uuid = {str(node["uuid"]): node for node in nodes or [] if node.get("uuid")}
        from monitoring.cdn_origin import active_origin, origin_host
        from monitoring.cdn_connections import observations

        cutoff = datetime.now(timezone.utc) - _ADMIN_ONLINE_WINDOW
        origin = active_origin()
        cdn_node = next((node for node in nodes_by_uuid.values()
                         if origin_host(node.get("address")) == origin), {})
        with get_db() as conn:
            rows = conn.execute("""
                SELECT u.id,u.telegram_id,lower(COALESCE(vk.panel_email,'')) AS panel_email
                FROM users u LEFT JOIN vpn_keys vk ON vk.user_id=u.id
            """).fetchall()
            by_telegram = {str(row["telegram_id"]): int(row["id"]) for row in rows
                           if row["telegram_id"] is not None}
            by_name = {row["panel_email"]: int(row["id"]) for row in rows if row["panel_email"]}
            customers = {int(row["id"]): row["telegram_id"] for row in rows}
            identities = {uid: [f"arc_lte_{uid}"] for uid in customers}
            activity: dict[int, dict[str, Any]] = {}
            lte_online = set()
            for item in result["users"]:
                username = str(item.get("username") or "").strip().lower()
                lte_name = re.fullmatch(r"arc_lte_([0-9]+)", username)
                uid = int(lte_name[1]) if lte_name else by_name.get(username)
                if uid not in customers:
                    uid = by_telegram.get(str(item.get("telegramId")))
                if uid is None:
                    continue
                identities[uid].extend(item.get(key) for key in ("username", "uuid", "id", "vlessUuid", "shortUuid"))
                traffic = item.get("userTraffic") or {}
                seen = _panel_online_time(traffic.get("onlineAt"))
                if seen is None:
                    continue
                if lte_name and seen >= cutoff:
                    lte_online.add(uid)
                stamp = seen.isoformat()
                if uid in activity and activity[uid]["online_at"] >= stamp:
                    continue
                node_uuid = str(traffic.get("lastConnectedNodeUuid") or "") or None
                activity[uid] = {"online_at": stamp, "online_node": nodes_by_uuid.get(node_uuid, {}).get("name"),
                                 "node_uuid": node_uuid, "username": item.get("username"),
                                 "telegram_id": customers[uid]}
            cdn = observations(conn, identities, origin)
        for uid, (kind, timestamp) in cdn.items():
            if kind != "user":
                continue
            stamp = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
            if uid not in activity or activity[uid]["online_at"] < stamp:
                activity[uid] = {"online_at": stamp, "online_node": cdn_node.get("name"),
                                 "node_uuid": cdn_node.get("uuid"), "telegram_id": customers[uid]}
        cutoff_stamp = cutoff.isoformat()
        resolved = {
            uid: {**presence, "lte_online": uid in lte_online, "lte_usage": cdn.get(uid, ("unknown", None))[0]}
            for uid, presence in activity.items() if presence["online_at"] >= cutoff_stamp
        }
        _ADMIN_ACTIVITY_CACHE = activity
        _ADMIN_CDN_CACHE = cdn
        _ADMIN_PRESENCE_CACHE = (now, True, resolved)
        return True, resolved
    except Exception:
        logger.exception("Admin live presence refresh failed")
        _ADMIN_ACTIVITY_CACHE = {}
        _ADMIN_CDN_CACHE = {}
        _ADMIN_PRESENCE_CACHE = (now, False, {})
        return False, {}


@app.route('/api/admin/users', methods=['GET'])
def api_admin_users():
    """Server-side customer search; never load the whole customer base in the browser."""
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    query = _clean_text(request.args.get("q"), 100).casefold().removeprefix("@")
    status = str(request.args.get("status") or "all")
    sort = str(request.args.get("sort") or "new")
    usage = str(request.args.get("usage") or "all")
    cohort = str(request.args.get("cohort") or "all")
    try:
        limit = min(100, max(10, int(request.args.get("limit") or 40)))
        offset = max(0, int(request.args.get("cursor") or 0))
        if offset > 2_147_483_647:
            return _api_error("invalid_pagination", 400)
    except (TypeError, ValueError):
        return _api_error("invalid_pagination", 400)
    presence_authoritative, live_presence = _admin_live_presence()
    where = []
    params: list[Any] = []
    if status == "active":
        where.append("active=1")
    elif status == "inactive":
        where.append("active=0")
    elif status == "expiring":
        where.append("active=1 AND datetime(expires_at)<=datetime('now','+7 days')")
    elif status == "expired":
        where.append("datetime(expires_at)<=datetime('now')")
    elif status == "no_subscription":
        where.append("expires_at IS NULL")
    elif status == "blocked":
        where.append("blocked=1")
    elif status == "online":
        if presence_authoritative:
            if live_presence:
                placeholders = ",".join("?" for _ in live_presence)
                where.append(f"id IN ({placeholders})")
                params.extend(live_presence)
            else:
                where.append("0=1")
        else:
            where.append("online_devices>0")
    elif status == "friend":
        where.append("active=1 AND account_friend=1")
    elif status == "trial":
        where.append("active=1 AND active_trial=1 AND account_friend=0")
    elif status in {"dormant_7", "dormant_30", "dormant_90", "never_online"}:
        if status == "never_online":
            where.append("last_online_at IS NULL")
        else:
            days = int(status.split("_")[1])
            where.append("datetime(last_online_at)<=datetime('now',?)")
            params.append(f"-{days} days")
        if live_presence:
            placeholders = ",".join("?" for _ in live_presence)
            where.append(f"id NOT IN ({placeholders})")
            params.extend(live_presence)
    elif status not in {"all", "paid"}:
        return _api_error("invalid_status", 400)
    if usage == "main":
        where.append("main_used_bytes>0")
    elif usage == "lte":
        where.append("lte_used_bytes>0")
    elif usage != "all":
        return _api_error("invalid_usage", 400)
    if cohort == "email_paid_trial":
        where.append("email_paid_trial=1")
    elif cohort != "all":
        return _api_error("invalid_cohort", 400)
    order_sql = {
        "new": "created_at DESC,id DESC",
        "top": "paid_rub DESC,id DESC",
        "online": "online_devices DESC,last_online_at DESC,id DESC",
        "expiry": "active DESC,expires_at IS NULL,expires_at ASC,id DESC",
        "main_usage": "main_used_bytes DESC,id DESC",
        "lte_usage": "lte_used_bytes DESC,id DESC",
        "oldest_activity": "last_online_at ASC,id DESC",
    }.get(sort)
    if not order_sql:
        return _api_error("invalid_sort", 400)
    rub_amount_sql = _admin_payment_rub_sql()
    with get_db() as conn:
        if query:
            conn.create_function("arc_casefold", 1, lambda value: (value or "").casefold())
        from database.db_lte_addons import reconcile_lte_addons
        reconcile_lte_addons(conn)
        user_columns = {column['name'] for column in conn.execute('PRAGMA table_info(users)')}
        if status == "paid":
            from database.paid_subscriber_stats import active_paid_subscriber_ids
            paid_sql, paid_params = active_paid_subscriber_ids(conn, admin_telegram_ids=config.ADMIN_IDS)
            where.insert(0, f"id IN ({paid_sql})")
            params[:0] = paid_params
        if query:
            # Treat underscores in Telegram handles literally. Email is exact-match only
            # and is never part of the list response.
            if query.startswith("#") and query[1:].isdecimal():
                where.append("CAST(id AS TEXT)=?")
                params.append(query[1:])
            elif "@" in query and "email" in user_columns:
                where.append("id IN (SELECT id FROM users WHERE lower(email)=?)")
                params.append(query)
            else:
                where.append("(instr(lower(username),?) OR instr(arc_casefold(first_name),?) OR instr(CAST(telegram_id AS TEXT),?))")
                params.extend((query, query, query))
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        if sort == "online" and presence_authoritative:
            # Order the whole result by the same live source that supplies the row badges.
            conn.create_function("arc_online", 1, lambda user_id: int(user_id in live_presence))
            order_sql = "arc_online(id) DESC,last_online_at DESC,id DESC"
        guest_join = guest_filter = ""
        name_expr, friend_id, guest_expiry = "u.first_name", "NULL", "NULL"
        if "identity_source" in user_columns:
            has_guests = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='friend_subscriptions'"
            ).fetchone()
            if has_guests:
                guest_join = """LEFT JOIN friend_subscriptions f ON f.id=(
                    SELECT MAX(id) FROM friend_subscriptions
                    WHERE user_id=u.id AND state='active' AND expires_at>datetime('now')
                ) AND u.identity_source='guest'"""
                name_expr, friend_id, guest_expiry = "COALESCE(f.label,u.first_name)", "f.id", "f.expires_at"
                guest_filter = "WHERE COALESCE(u.identity_source,'telegram')!='guest' OR f.id IS NOT NULL"
            else:
                guest_filter = "WHERE COALESCE(u.identity_source,'telegram')!='guest'"
        key_columns = {column['name'] for column in conn.execute('PRAGMA table_info(vpn_keys)')}
        enabled_key = " AND vk.panel_disabled_at IS NULL" if "panel_disabled_at" in key_columns else ""
        base_sql = f"""WITH customer_rows AS (
          SELECT u.id,u.telegram_id,u.username,{name_expr} AS first_name,u.created_at,
            {friend_id} AS friend_subscription_id,
            {"u.is_banned" if "is_banned" in user_columns else "0"} AS blocked,
            {friend_access.active_sql(conn, "u.id")} AS account_friend,
            {"u.device_limit" if "device_limit" in user_columns else "NULL"} AS device_limit,
            EXISTS(SELECT 1 FROM vpn_keys vk WHERE vk.user_id=u.id AND vk.expires_at>datetime('now'){enabled_key}) AS active,
            (SELECT { "vk.panel_disabled_at" if enabled_key else "NULL" } FROM vpn_keys vk
              WHERE vk.user_id=u.id ORDER BY vk.expires_at DESC,vk.id DESC LIMIT 1) AS disabled_at,
            COALESCE((SELECT SUM(vk.online_devices) FROM vpn_keys vk WHERE vk.user_id=u.id),0) AS online_devices,
            (SELECT MAX(vk.last_online_at) FROM vpn_keys vk WHERE vk.user_id=u.id) AS last_online_at,
            COALESCE({guest_expiry},
              (SELECT MAX(vk.expires_at) FROM vpn_keys vk WHERE vk.user_id=u.id AND vk.expires_at>datetime('now'){enabled_key}),
              (SELECT MAX(vk.expires_at) FROM vpn_keys vk WHERE vk.user_id=u.id)) AS expires_at,
            COALESCE((SELECT SUM(COALESCE(vk.traffic_used,0)) FROM vpn_keys vk WHERE vk.user_id=u.id),0) AS main_used_bytes,
            COALESCE(u.lte_used_bytes,0) AS lte_used_bytes,
            COALESCE(u.lte_quota_gb,0)+COALESCE(u.lte_cycle_bonus_gb,0) AS lte_quota_gb,
            EXISTS(SELECT 1 FROM payments ep WHERE ep.user_id=u.id
              AND ep.offer_code='email_paid_trial' AND ep.status IN ('paid','succeeded')) AS email_paid_trial,
            EXISTS(SELECT 1 FROM trial_entitlements te JOIN vpn_keys tvk ON tvk.id=te.vpn_key_id
              WHERE tvk.user_id=u.id AND te.status='active' AND tvk.expires_at>datetime('now')) AS active_trial,
            COALESCE((SELECT SUM({rub_amount_sql}) FROM payments p WHERE p.user_id=u.id
              AND p.status IN ('paid','succeeded') AND COALESCE(p.payment_type,'')!='trial'
              AND COALESCE(p.operation_type,'')!='trial_start'
              AND COALESCE(p.offer_code,'')!='email_paid_trial'),0) AS paid_rub
          FROM users u {guest_join} {guest_filter}
        ) SELECT * FROM customer_rows {where_sql}"""
        totals = None
        if request.args.get("totals") == "1":
            totals = dict(conn.execute(f"""SELECT COUNT(*) total, COALESCE(SUM(active),0) active,
                COALESCE(SUM(blocked),0) blocked FROM ({base_sql})""", params).fetchone())
        total = totals["total"] if totals is not None else int(conn.execute(
            f"SELECT COUNT(*) FROM ({base_sql})", params).fetchone()[0])
        rows = [dict(row) for row in conn.execute(
            f"{base_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?", [*params, limit, offset]
        ).fetchall()]
    if presence_authoritative:
        for row in rows:
            presence = live_presence.get(int(row["id"]))
            row['lte_online'] = bool(presence and presence.get('lte_usage') == 'user')
            row['lte_usage'] = _ADMIN_CDN_CACHE.get(int(row['id']), ('unknown', None))[0]
            row["online_devices"] = 1 if presence else 0
            if presence:
                row["last_online_at"] = presence["online_at"]
                row["online_node"] = presence["online_node"]
    else:
        for row in rows:
            row['lte_online'] = None
            row['lte_usage'] = 'unknown'
    next_cursor = offset + len(rows) if offset + len(rows) < total else None
    return _api_no_store(jsonify({
        "ok": True, "users": rows, "total": total, "totals": totals,
        "cursor": offset, "next_cursor": next_cursor, "limit": limit,
        "presence_source": "remnawave" if presence_authoritative else "database_fallback",
    }))


@app.route('/api/admin/acquisition', methods=['GET'])
def api_admin_acquisition():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    if request.args.get("scope") == "retention":
        # Snapshot of six first-purchase cohorts; a free entitlement is neither
        # paid retention nor a loss of access. Never infer churn from renew codes.
        from database.paid_subscriber_stats import PAYMENT
        admin_ids = tuple(config.ADMIN_IDS or ())
        exclude = ""
        if admin_ids:
            placeholders = ",".join("?" for _ in admin_ids)
            exclude = f"AND u.telegram_id NOT IN ({placeholders})"
        with get_db() as conn:
            gift = friend_access.active_sql(conn, "cohort.user_id")
            cohorts = [dict(row) for row in conn.execute(f"""
                WITH cohort AS (
                    SELECT p.user_id, MIN(datetime(p.paid_at)) AS first_at, COUNT(*) AS sales
                    FROM payments p JOIN users u ON u.id=p.user_id
                    WHERE {PAYMENT} AND datetime(p.paid_at)<=datetime('now') {exclude}
                    GROUP BY p.user_id
                    HAVING first_at >= datetime('now','+3 hours','start of month','-5 months','-3 hours')
                ), access AS (
                    SELECT cohort.user_id, cohort.first_at, cohort.sales,
                        CASE WHEN {gift} THEN 'free'
                             WHEN MAX(CASE WHEN k.id IS NOT NULL AND te.vpn_key_id IS NULL THEN 1 ELSE 0 END)=1 THEN 'paid'
                             WHEN COUNT(k.id)>0 THEN 'free'
                             ELSE 'inactive' END AS state
                    FROM cohort LEFT JOIN vpn_keys k ON k.user_id=cohort.user_id
                        AND k.panel_disabled_at IS NULL AND datetime(k.expires_at)>datetime('now')
                    LEFT JOIN trial_entitlements te ON te.vpn_key_id=k.id AND te.status='active'
                    GROUP BY cohort.user_id
                )
                SELECT strftime('%Y-%m',first_at,'+3 hours') AS month, COUNT(*) AS buyers,
                       SUM(sales>1) AS repeat_buyers, SUM(state='paid') AS active,
                       SUM(state='free') AS free, SUM(state='inactive') AS inactive
                FROM access GROUP BY month ORDER BY month DESC
            """, admin_ids)]
        return _api_no_store(jsonify(ok=True, cohorts=cohorts))
    from database.db_acquisition import acquisition_report
    now = datetime.now(timezone.utc) + timedelta(hours=3)
    start = request.args.get("from", now.strftime('%Y-%m-01'))
    end = request.args.get("to", now.strftime('%Y-%m-%d'))
    try:
        with get_db() as conn:
            report = acquisition_report(conn, start, end)
    except ValueError:
        return _api_error("invalid_period", 400)
    return _api_no_store(jsonify(ok=True, **report))


@app.route('/api/admin/referral-network', methods=['GET'])
def api_admin_referral_network():
    """Return real referral edges without subscription URLs or UUIDs."""
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    rub_amount_sql = _admin_payment_rub_sql()
    with get_db() as conn:
        edges = [dict(row) for row in conn.execute("""
            WITH referral_edges AS (
              SELECT referred_by AS referrer_id,id AS referral_id FROM users WHERE referred_by IS NOT NULL
              UNION SELECT referrer_id,referral_id FROM referral_stats WHERE level=1
            ) SELECT referrer_id,referral_id FROM referral_edges
            ORDER BY referrer_id,referral_id LIMIT 5000
        """).fetchall()]
        campaign_edges = [dict(row) for row in conn.execute("""
            SELECT campaign_id,user_id FROM user_campaign_attribution
            ORDER BY campaign_id,user_id LIMIT 5000
        """).fetchall()]
        involved_ids = sorted(
            {int(edge[key]) for edge in edges for key in ("referrer_id", "referral_id")}
            | {int(edge["user_id"]) for edge in campaign_edges}
        )
        users = []
        if involved_ids:
            placeholders = ",".join("?" for _ in involved_ids)
            users = [dict(row) for row in conn.execute(f"""
                SELECT u.id,u.telegram_id,u.username,u.first_name,u.created_at,
                  (SELECT COUNT(*) FROM (
                    SELECT x.id FROM users x WHERE x.referred_by=u.id
                    UNION SELECT rs.referral_id FROM referral_stats rs WHERE rs.referrer_id=u.id
                  )) AS direct_referrals,
                  COALESCE((SELECT SUM({rub_amount_sql}) FROM payments p
                    WHERE p.user_id=u.id AND p.status IN ('paid','succeeded')
                      AND COALESCE(p.payment_type,'')!='trial'
                      AND COALESCE(p.operation_type,'')!='trial_start'
                      AND COALESCE(p.offer_code,'')!='email_paid_trial'),0) AS personal_spent_rub,
                  (SELECT MAX(vk.expires_at) FROM vpn_keys vk WHERE vk.user_id=u.id) AS subscription_end,
                  EXISTS(SELECT 1 FROM trial_entitlements te JOIN vpn_keys tvk ON tvk.id=te.vpn_key_id
                    WHERE tvk.user_id=u.id AND te.status='active'
                      AND tvk.expires_at=(SELECT MAX(vk2.expires_at) FROM vpn_keys vk2 WHERE vk2.user_id=u.id)) AS subscription_is_trial,
                  (SELECT a.campaign_id FROM user_campaign_attribution a WHERE a.user_id=u.id LIMIT 1) AS campaign_id
                FROM users u WHERE u.id IN ({placeholders})
            """, involved_ids).fetchall()]
    user_by_id = {int(user["id"]): user for user in users}
    parent_by_child = {int(edge["referral_id"]): int(edge["referrer_id"]) for edge in edges}
    now_sql = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    graph_users = []
    for user in users:
        subscription_end = user.get("subscription_end")
        graph_users.append({
            "id": int(user["id"]), "tg_id": int(user["telegram_id"]),
            "username": user.get("username"), "email": None,
            "display_name": user.get("first_name") or user.get("username") or f"ID {user['telegram_id']}",
            "is_partner": False, "referrer_id": parent_by_child.get(int(user["id"])),
            "campaign_id": int(user["campaign_id"]) if user.get("campaign_id") is not None else None,
            "direct_referrals": int(user.get("direct_referrals") or 0),
            "total_branch_users": int(user.get("direct_referrals") or 0),
            "branch_revenue_kopeks": 0, "personal_revenue_kopeks": 0,
            "personal_spent_kopeks": round(float(user.get("personal_spent_rub") or 0) * 100),
            "subscription_name": "ArcVPN" if subscription_end else None,
            "subscription_end": subscription_end,
            "subscription_status": (
                ("trial_active" if str(subscription_end) > now_sql else "trial_expired")
                if bool(user.get("subscription_is_trial"))
                else ("paid_active" if str(subscription_end) > now_sql else "paid_expired")
            ) if subscription_end else None,
            "registered_at": user.get("created_at"),
        })
    children_by_id = {}
    for edge in edges:
        children_by_id.setdefault(int(edge["referrer_id"]), set()).add(int(edge["referral_id"]))
    spent_by_id = {int(user["id"]): round(float(user.get("personal_spent_rub") or 0) * 100)
                   for user in users}
    for node in graph_users:
        descendants, pending = set(), list(children_by_id.get(node["id"], ()))
        while pending:
            child_id = pending.pop()
            if child_id == node["id"] or child_id in descendants:
                continue
            descendants.add(child_id)
            pending.extend(children_by_id.get(child_id, ()))
        node["total_branch_users"] = len(descendants)
        node["branch_revenue_kopeks"] = sum(spent_by_id.get(child_id, 0) for child_id in descendants)
    graph_edges = [{"source": f"user_{edge['referrer_id']}",
                    "target": f"user_{edge['referral_id']}", "type": "referral"}
                   for edge in edges if int(edge["referrer_id"]) in user_by_id and int(edge["referral_id"]) in user_by_id]
    from database.db_campaigns import list_campaign_stats
    campaign_stats = list_campaign_stats()
    campaign_by_id = {int(item["id"]): item for item in campaign_stats}
    graph_campaigns = []
    for campaign in campaign_stats:
        campaign_id = int(campaign["id"])
        direct_users = sum(1 for edge in campaign_edges if int(edge["campaign_id"]) == campaign_id)
        graph_campaigns.append({
            "id": campaign_id, "name": campaign.get("name") or campaign.get("code"),
            "start_parameter": f"ad_{campaign.get('code')}",
            "is_active": bool(campaign.get("is_active")), "direct_users": direct_users,
            "total_network_users": direct_users,
            "total_revenue_kopeks": int(campaign.get("revenue_cents") or 0),
            "conversion_rate": float(campaign.get("conversion_percent") or 0),
            "avg_check_kopeks": round(int(campaign.get("revenue_cents") or 0) / max(1, int(campaign.get("paid_orders") or 0))),
            "top_referrers": [],
        })
    graph_edges.extend({
        "source": f"campaign_{edge['campaign_id']}", "target": f"user_{edge['user_id']}",
        "type": "campaign",
    } for edge in campaign_edges
      if int(edge["campaign_id"]) in campaign_by_id and int(edge["user_id"]) in user_by_id)
    return _api_no_store(jsonify({
        "ok": True, "users": graph_users, "campaigns": graph_campaigns, "edges": graph_edges,
        "total_users": len(graph_users),
        "total_referrers": sum(1 for user in graph_users if user["direct_referrals"] > 0),
        "total_campaigns": len(graph_campaigns), "total_earnings_kopeks": 0,
        "total_subscription_revenue_kopeks": sum(user["personal_spent_kopeks"] for user in graph_users),
    }))


def _admin_payment_rub_sql(alias: str = "p") -> str:
    return f"""CASE
      WHEN COALESCE({alias}.yookassa_payment_id,'')!=''
        OR COALESCE({alias}.payment_type,'') IN ('yookassa','yookassa_qr','yookassa_card','cards','balance','heleket','cryptobot')
        THEN COALESCE({alias}.amount_cents,0)/100.0
      ELSE 0 END"""


def _admin_sales_sql() -> str:
    """One completed sale per order, without counting balance funding twice."""
    return """p.status IN ('paid','succeeded') AND datetime(p.paid_at)<=datetime('now')
        AND COALESCE(p.payment_type,'') NOT IN ('trial','demo')
        AND COALESCE(p.operation_type,'')!='topup'
        AND CASE WHEN p.payment_type='stars' THEN COALESCE(p.amount_stars,0)
                 ELSE COALESCE(p.amount_cents,0) END > 0"""


@app.route('/api/admin/payments', methods=['GET'])
def api_admin_payments_registry():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    try:
        page = max(1, int(request.args.get("page") or 1))
        per_page = min(100, max(10, int(request.args.get("per_page") or 20)))
    except (TypeError, ValueError):
        return _api_error("invalid_pagination", 400)
    search = _clean_text(request.args.get("search"), 100).lower()
    status = _clean_text(request.args.get("status"), 30).lower()
    method = _clean_text(request.args.get("method"), 40).lower()
    period = _clean_text(request.args.get("period"), 20).lower()
    date_from = _clean_text(request.args.get("date_from"), 32)
    date_to = _clean_text(request.args.get("date_to"), 32)
    if period not in ("", "all", "week", "24h", "7d", "30d", "custom"):
        return _api_error("invalid_period", 400)
    try:
        for value in (date_from, date_to):
            if value and datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") != value:
                raise ValueError
        if date_from and date_to and date_from > date_to:
            raise ValueError
    except ValueError:
        return _api_error("invalid_period", 400)
    where = ["COALESCE(p.payment_type,'')!='trial'"]
    params = []
    if status == "successful":
        where.append("p.status IN ('paid','succeeded')")
    elif status == "refunded":
        where.append("p.status IN ('refund','refunded','partially_refunded')")
    elif status == "closed":
        where.append("p.status IN ('cancelled','canceled','failed','expired')")
    elif status == "waiting":
        where.append("p.status IN ('pending','waiting','waiting_for_capture','processing')")
    elif status and status not in ("all", "review"):
        where.append("lower(COALESCE(p.status,''))=?")
        params.append(status)
    if method:
        where.append("lower(COALESCE(p.payment_type,''))=?")
        params.append(method)
    modifiers = {"24h": "-1 day", "7d": "-7 days", "30d": "-30 days"}
    if period == 'week':
        where.append("datetime(p.paid_at)>=datetime('now','+3 hours','start of day','-6 days','-3 hours')")
    elif period in modifiers:
        where.append("datetime(p.paid_at)>=datetime('now',?)")
        params.append(modifiers[period])
    if date_from:
        where.append("datetime(p.paid_at)>=datetime(?,'-3 hours')")
        params.append(date_from)
    if date_to:
        where.append("datetime(p.paid_at)<datetime(?,'+1 day','-3 hours')")
        params.append(date_to)
    amount_sql = _admin_payment_rub_sql()
    with get_db() as conn:
        has_fulfillment = any(r["name"] == "fulfillment_status" for r in conn.execute("PRAGMA table_info(payments)"))
        fulfillment = "p.fulfillment_status" if has_fulfillment else "NULL"
        review_filter = f"p.status IN ('paid','succeeded') AND {fulfillment} IN ('manual_review','failed')"
        if status == "review":
            where.append(review_filter)
        if search:
            fields = ["p.order_id", "u.username", "CAST(u.telegram_id AS TEXT)"]
            if any(c["name"] == "email" for c in conn.execute("PRAGMA table_info(users)")):
                fields.append("u.email")
            search = search.removeprefix("@")
            matches = [f"instr(lower(COALESCE({f},'')),?)>0" for f in fields]
            params.extend([search] * len(fields))
            if re.fullmatch(r"#?[0-9]{1,18}", search):
                matches.append("p.id=?")
                params.append(int(search.lstrip("#")))
            where.append("(" + " OR ".join(matches) + ")")
        # Seven calendar days in Moscow, independent of filters and pagination.
        paid_filter = _admin_sales_sql()
        if request.args.get("sales_only") == "1":
            where.append(paid_filter)
        where_sql = " AND ".join(where)
        weekly = [dict(row) for row in conn.execute(f"""
            SELECT CASE WHEN datetime(p.paid_at)>=datetime('now','+3 hours','start of day','-6 days','-3 hours') THEN 0 ELSE 1 END AS previous,
                COUNT(*) orders, COUNT(DISTINCT p.user_id) buyers,
                ROUND(SUM({amount_sql}),2) rub,
                SUM(CASE WHEN p.payment_type='stars' THEN COALESCE(p.amount_stars,0) ELSE 0 END) stars,
                ROUND(SUM(CASE WHEN p.payment_type='crypto' THEN p.amount_cents/100.0 ELSE 0 END),2) usd,
                MAX(datetime(p.paid_at)) latest
            FROM payments p JOIN users u ON u.id=p.user_id
            WHERE datetime(p.paid_at)>=datetime('now','+3 hours','start of day','-13 days','-3 hours') AND {paid_filter}
            GROUP BY previous""")]
        daily = [dict(row) for row in conn.execute(f"""
            SELECT date(p.paid_at,'+3 hours') day,COUNT(*) orders,ROUND(SUM({amount_sql}),2) rub
            FROM payments p JOIN users u ON u.id=p.user_id WHERE datetime(p.paid_at) >= datetime('now','+3 hours','start of day','-6 days','-3 hours')
            AND {paid_filter}
            GROUP BY day""")]
        if request.args.get("summary_only") == "1":
            review_count = conn.execute(f"""SELECT count(*) FROM payments p JOIN users u ON u.id=p.user_id
                WHERE COALESCE(p.payment_type,'')!='trial' AND {review_filter}""").fetchone()[0] if has_fulfillment else None
            return _api_no_store(jsonify(ok=True, weekly=weekly, daily=daily, review_count=review_count))
        methods = [r[0] for r in conn.execute("""SELECT DISTINCT lower(payment_type)
            FROM payments WHERE payment_type IS NOT NULL AND payment_type NOT IN ('trial','') ORDER BY 1""")]
        # A refund status alone does not establish the amount actually refunded.
        # Keep original amounts on the ledger and count refund records separately.
        totals = dict(conn.execute(f"""
            SELECT COUNT(*) AS count,
              COUNT(CASE WHEN {paid_filter} THEN 1 END) AS sales,
              COUNT(DISTINCT CASE WHEN {paid_filter} THEN p.user_id END) AS buyers,
              ROUND(COALESCE(SUM(CASE WHEN {paid_filter} THEN {amount_sql} END),0),2) AS rub,
              ROUND(COALESCE(SUM(CASE WHEN {paid_filter} AND p.payment_type='crypto' THEN p.amount_cents END),0)/100.0,2) AS usd,
              COALESCE(SUM(CASE WHEN {paid_filter} AND p.payment_type='stars' THEN p.amount_stars END),0) AS stars,
              COUNT(CASE WHEN p.status IN ('refund','refunded','partially_refunded') THEN 1 END) AS refunds
            FROM payments p JOIN users u ON u.id=p.user_id WHERE {where_sql}
        """, params).fetchone())
        total = totals["count"]
        page = min(page, max(1, (total + per_page - 1) // per_page))
        rows = [dict(row) for row in conn.execute(f"""
            SELECT p.id,p.order_id,p.payment_type,p.operation_type,{fulfillment} AS fulfillment_status,p.period_days,p.offer_code,p.is_custom_tariff,
                   p.requested_device_limit,p.requested_lte_quota_gb,p.addon_kind,p.addon_units,p.addon_lte_gb,p.addon_device_units,
                   t.name AS tariff_name,t.device_limit AS tariff_device_limit,t.lte_quota_gb AS tariff_lte_quota_gb,p.status,p.paid_at AS created_at,p.paid_at,
                   p.amount_cents,p.amount_stars,{amount_sql} AS amount_rub,
                   u.id AS user_id,u.telegram_id,u.username,u.first_name
            FROM payments p JOIN users u ON u.id=p.user_id LEFT JOIN tariffs t ON t.id=p.tariff_id
            WHERE {where_sql}
            ORDER BY datetime(p.paid_at) DESC,p.id DESC LIMIT ? OFFSET ?
        """, [*params, per_page, (page - 1) * per_page]).fetchall()]
        from bot.services.payment_labels import payment_label
        for payment in rows:
            payment["tariff_name"] = payment_label(payment)
            stamp = _parse_db_datetime(payment["paid_at"])
            payment["paid_at_iso"] = stamp.isoformat() if stamp else None
        stats_rows = [dict(row) for row in conn.execute(f"""
            SELECT lower(COALESCE(p.status,'unknown')) status,
                   lower(COALESCE(p.payment_type,'unknown')) method,COUNT(*) count
            FROM payments p JOIN users u ON u.id=p.user_id WHERE {where_sql}
            GROUP BY status,method
        """, params).fetchall()]
    return _api_no_store(jsonify({"ok": True, "items": rows, "total": total,
        "page": page, "per_page": per_page, "pages": (total + per_page - 1) // per_page,
        "stats": stats_rows, "totals": totals, "weekly": weekly, "methods": methods, "daily": daily}))


@app.route('/api/admin/sales-stats', methods=['GET'])
def api_admin_sales_stats():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    start = _clean_text(request.args.get("start_date"), 32)
    end = _clean_text(request.args.get("end_date"), 32)
    try:
        days = min(3660, max(0, int(request.args.get("days") or 0)))
    except (TypeError, ValueError):
        return _api_error("invalid_period", 400)
    from database.paid_subscriber_stats import PAYMENT
    try:
        for value in (start, end):
            if value:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
        if start and end and start[:10] > end[:10]:
            raise ValueError
    except ValueError:
        return _api_error("invalid_period", 400)

    def period_filter(column: str) -> tuple[str, list[str]]:
        clauses, values = ["1=1"], []
        if start:
            boundary = "datetime(?,'-3 hours')" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", start) else "datetime(?)"
            clauses.append(f"datetime({column})>={boundary}")
            values.append(start)
        elif days:
            clauses.append(f"datetime({column})>=datetime('now',?)"); values.append(f"-{days} days")
        if end:
            # Date-picker days include the whole final day; a datetime end is
            # an exclusive boundary (used for previous-period comparisons).
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", end):
                clauses.append(f"datetime({column})<datetime(?,'+1 day','-3 hours')")
            else:
                clauses.append(f"datetime({column})<datetime(?)")
            values.append(end)
        return " AND ".join(clauses), values

    payment_where, payment_params = period_filter("p.paid_at")
    trial_where, trial_params = period_filter("te.activated_at")
    registration_where, registration_params = period_filter("u.created_at")
    amount_sql = _admin_payment_rub_sql()
    with get_db() as conn:
        payments = [dict(row) for row in conn.execute(f"""
            SELECT p.id,p.user_id,p.payment_type,p.operation_type,p.status,p.period_days,p.paid_at AS created_at,p.paid_at,
                   date(p.paid_at,'+3 hours') AS sale_day,p.amount_cents,p.amount_stars,p.offer_code,
                   p.tariff_id,p.is_custom_tariff,p.requested_device_limit,p.requested_lte_quota_gb,p.addon_kind,p.addon_units,p.addon_lte_gb,p.addon_device_units,t.device_limit AS tariff_device_limit,t.lte_quota_gb AS tariff_lte_quota_gb,COALESCE(t.name,'Без тарифа') tariff_name,{amount_sql} amount_rub
            FROM payments p LEFT JOIN tariffs t ON t.id=p.tariff_id
            WHERE {payment_where} ORDER BY p.paid_at,p.id LIMIT 10001
        """, payment_params).fetchall()]
        from bot.services.payment_labels import payment_label
        for payment in payments:
            payment["tariff_name"] = payment_label(payment)
        active_subscriptions = int(conn.execute("SELECT COUNT(*) FROM vpn_keys WHERE expires_at>datetime('now')").fetchone()[0])
        # First payment is a user event, independent of how the provider labelled the order.
        admin_ids = tuple(config.ADMIN_IDS or ())
        exclude = ""
        if admin_ids:
            placeholders = ",".join("?" for _ in admin_ids)
            exclude = f"AND u.telegram_id NOT IN ({placeholders})"
        first_paid_users = int(conn.execute(f"""
            WITH first_sales AS (
                SELECT p.user_id, MIN(datetime(p.paid_at)) AS paid_at
                FROM payments p JOIN users u ON u.id=p.user_id WHERE {PAYMENT} AND datetime(p.paid_at)<=datetime('now') {exclude}
                GROUP BY p.user_id)
            SELECT COUNT(*) FROM first_sales p WHERE {payment_where}
        """, (*admin_ids, *payment_params)).fetchone()[0])
        paid_trial_sql = f"""EXISTS (SELECT 1 FROM payments p WHERE p.user_id=te.user_id
            AND {PAYMENT} AND datetime(p.paid_at) BETWEEN datetime(te.activated_at) AND datetime('now'))"""
        trial_cohort = dict(conn.execute(f"""
            SELECT COUNT(*) total, SUM(CASE WHEN {paid_trial_sql} THEN 1 ELSE 0 END) converted
            FROM trial_entitlements te WHERE te.activated_at IS NOT NULL AND {trial_where}
        """, trial_params).fetchone())
        active_trials = int(conn.execute(f"""SELECT COUNT(*) FROM trial_entitlements te
            JOIN vpn_keys vk ON vk.id=te.vpn_key_id
            WHERE te.status='active' AND vk.expires_at>datetime('now')
            AND NOT ({friend_access.active_sql(conn, "te.user_id")})""").fetchone()[0])
        trial_daily = [dict(row) for row in conn.execute(f"""
            SELECT date(te.activated_at,'+3 hours') date,COUNT(*) trials FROM trial_entitlements te
            WHERE te.activated_at IS NOT NULL AND {trial_where}
            GROUP BY date(te.activated_at,'+3 hours') ORDER BY date
        """, trial_params).fetchall()]
        registration_count = int(conn.execute(f"SELECT COUNT(*) FROM users u WHERE {registration_where}", registration_params).fetchone()[0])
        registered_trial_users = int(conn.execute(f"""
            SELECT COUNT(*) FROM users u WHERE {registration_where}
            AND EXISTS (SELECT 1 FROM trial_entitlements te
                        WHERE te.user_id=u.id AND te.activated_at IS NOT NULL)
        """, registration_params).fetchone()[0])
        registration_daily = [dict(row) for row in conn.execute(f"""
            SELECT date(u.created_at,'+3 hours') date,COUNT(*) registrations FROM users u
            WHERE {registration_where} GROUP BY date(u.created_at,'+3 hours') ORDER BY date
        """, registration_params).fetchall()]
        trial_providers = [dict(row) for row in conn.execute(f"""
            SELECT COALESCE(NULLIF(u.identity_source,''),'telegram') provider,COUNT(*) count
            FROM trial_entitlements te JOIN users u ON u.id=te.user_id
            WHERE te.activated_at IS NOT NULL AND {trial_where}
            GROUP BY provider ORDER BY count DESC
        """, trial_params).fetchall()]
    return _api_no_store(jsonify({"ok": True, "payments": payments[:10000],
                                  "truncated": len(payments) > 10000,
                                  "active_subscriptions": active_subscriptions, "first_paid_users": first_paid_users,
                                  "trial_stats": {
                                      "total_trials": int(trial_cohort["total"] or 0),
                                      "converted_trials": int(trial_cohort["converted"] or 0),
                                      "active_trials": active_trials,
                                      "total_registrations": registration_count,
                                      "registered_trial_users": registered_trial_users,
                                      "trial_daily": trial_daily,
                                      "registration_daily": registration_daily,
                                      "by_provider": trial_providers,
                                  }}))


@app.route('/api/admin/traffic', methods=['GET'])
def api_admin_traffic_registry():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    try:
        limit = min(100, max(10, int(request.args.get("limit") or 50)))
        offset = max(0, int(request.args.get("offset") or 0))
    except (TypeError, ValueError):
        return _api_error("invalid_pagination", 400)
    search = _clean_text(request.args.get("search"), 100).lower()
    sort_by = str(request.args.get("sort_by") or "total_bytes")
    descending = str(request.args.get("sort_desc") or "true").lower() != "false"
    where, params = [], []
    if search:
        where.append("(lower(COALESCE(u.username,'')) LIKE ? OR lower(COALESCE(u.first_name,'')) LIKE ? OR CAST(u.telegram_id AS TEXT) LIKE ?)")
        params.extend([f"%{search}%"] * 3)
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    order_expr = {"total_bytes": "total_bytes", "username": "username", "telegram_id": "telegram_id",
                  "traffic_limit_gb": "traffic_limit_gb", "device_limit": "device_limit"}.get(sort_by, "total_bytes")
    with get_db() as conn:
        base = f"""SELECT u.id user_id,u.telegram_id,u.username,u.first_name,
          COALESCE((SELECT SUM(COALESCE(vk.traffic_used,0)) FROM vpn_keys vk WHERE vk.user_id=u.id),0) main_bytes,
          COALESCE(u.lte_used_bytes,0) lte_bytes,
          COALESCE((SELECT SUM(COALESCE(vk.traffic_limit,0)) FROM vpn_keys vk WHERE vk.user_id=u.id),0) traffic_limit_bytes,
          COALESCE(u.device_limit,2) device_limit,
          (SELECT MAX(vk.expires_at) FROM vpn_keys vk WHERE vk.user_id=u.id) subscription_end,
          COALESCE((SELECT SUM(COALESCE(vk.traffic_used,0)) FROM vpn_keys vk WHERE vk.user_id=u.id),0)+COALESCE(u.lte_used_bytes,0) total_bytes
          FROM users u {where_sql}"""
        total = int(conn.execute(f"SELECT COUNT(*) FROM ({base})", params).fetchone()[0])
        rows = [dict(row) for row in conn.execute(f"SELECT * FROM ({base}) ORDER BY {order_expr} {'DESC' if descending else 'ASC'},user_id DESC LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()]
    return _api_no_store(jsonify({"ok": True,"items": rows,"total": total,
                                  "offset": offset,"limit": limit}))


@app.route('/api/admin/traffic/today', methods=['GET'])
def api_admin_traffic_today():
    """Real UTC-day usage by ordinary/LTE Remnawave identity group."""
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    from bot.services.remnawave_stats import get_remnawave_daily_product_traffic

    today = datetime.now(timezone.utc).date().isoformat()
    try:
        groups = ASYNC_EXECUTOR.run(get_remnawave_daily_product_traffic(today), timeout=35)
    except Exception as exc:
        logger.warning("Admin daily traffic unavailable (%s)", type(exc).__name__)
        return _api_error("traffic_today_unavailable", 503)
    return _api_no_store(jsonify({
        "ok": True,
        "date": today,
        "timezone": "UTC",
        "as_of": datetime.now(timezone.utc).isoformat(),
        "groups": groups,
    }))


@app.route('/api/admin/traffic/retained-total', methods=['GET'])
def api_admin_traffic_retained_total():
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden",403)
    with get_db() as conn:
        row=conn.execute("SELECT substr(min(created_at),1,10) start FROM users").fetchone()
    start=row['start'] or datetime.now(timezone.utc).date().isoformat()
    end=datetime.now(timezone.utc).date().isoformat()
    try:
        from bot.services.remnawave_stats import get_remnawave_period_user_traffic
        panel=ASYNC_EXECUTOR.run(get_remnawave_period_user_traffic(start,end),timeout=35)
        totals={g:sum(panel['usage'][g].values()) for g in ('main','lte')}
    except Exception:
        return _api_error("historical_traffic_unavailable",503)
    return _api_no_store(jsonify({"ok":True,**totals,"scope":"panel_historical_usage",
        "start_date":start,"end_date":end}))


@app.route('/api/admin/traffic/period', methods=['GET'])
def api_admin_traffic_period():
    """Actual inclusive UTC-period usage for the React traffic console."""
    if not _admin_authorized("overview.read"):
        return _api_error("admin_forbidden", 403)
    from bot.services.remnawave_stats import get_remnawave_period_user_traffic

    today = datetime.now(timezone.utc).date()
    try:
        if request.args.get("start_date") or request.args.get("end_date"):
            start = datetime.strptime(request.args["start_date"], "%Y-%m-%d").date()
            end = datetime.strptime(request.args["end_date"], "%Y-%m-%d").date()
        else:
            days = int(request.args.get("period") or 30)
            if days not in (1, 3, 7, 14, 30):
                raise ValueError("Invalid period")
            start, end = today - timedelta(days=days - 1), today
        if start > end or end > today or (end - start).days >= 366:
            raise ValueError("Invalid date range")
        limit = min(100, max(10, int(request.args.get("limit") or 50)))
        offset = max(0, int(request.args.get("offset") or 0))
        selected_telegram = int(request.args['telegram_id']) if request.args.get('telegram_id') is not None else None
    except (KeyError, TypeError, ValueError):
        return _api_error("invalid_traffic_period", 400)
    try:
        panel = ASYNC_EXECUTOR.run(
            get_remnawave_period_user_traffic(start.isoformat(), end.isoformat()), timeout=35
        )
    except Exception as exc:
        logger.warning("Admin period traffic unavailable (%s)", type(exc).__name__)
        return _api_error("traffic_period_unavailable", 503)

    with get_db() as conn:
        users = [dict(row) for row in conn.execute("""SELECT id,telegram_id,username,first_name,
          COALESCE(device_limit,2) device_limit, COALESCE(lte_remnawave_user_id,'') lte_panel_id,
          (SELECT MAX(expires_at) FROM vpn_keys WHERE user_id=users.id) subscription_end,
          (SELECT SUM(COALESCE(traffic_limit,0)) FROM vpn_keys WHERE user_id=users.id) traffic_limit_bytes
          FROM users""")]
        key_rows = conn.execute("SELECT client_uuid,user_id FROM vpn_keys WHERE client_uuid IS NOT NULL").fetchall()
    by_id = {int(row["id"]): row for row in users}
    by_telegram = {str(row["telegram_id"]): int(row["id"]) for row in users if row["telegram_id"]}
    by_lte = {str(row["lte_panel_id"]): int(row["id"]) for row in users if row["lte_panel_id"]}
    by_uuid = {str(row["client_uuid"]).lower(): int(row["user_id"]) for row in key_rows}
    values = {user_id: {"main": 0, "lte": 0} for user_id in by_id}
    groups = {}
    for group in ("main", "lte"):
        usage = panel["usage"][group]
        unmapped = 0
        for panel_id, amount in usage.items():
            identity = panel["panel_users"].get(panel_id, {})
            local_id = (by_lte.get(str(panel_id)) if group == "lte" else
                        by_uuid.get(identity.get("vless_uuid", "")))
            if local_id is None:
                local_id = by_telegram.get(identity.get("telegram_id", ""))
            if local_id in values:
                values[local_id][group] += amount
            else:
                unmapped += amount
        groups[group] = {"bytes": sum(usage.values()),
                         "active_users": sum(amount > 0 for amount in usage.values()),
                         "unmapped_bytes": unmapped}

    selected = set(filter(None, (request.args.get("nodes") or "").split(",")))
    if selected and not selected.issubset({"main", "lte"}):
        return _api_error("invalid_traffic_group", 400)
    selected = selected or {"main", "lte"}
    needle = _clean_text(request.args.get("search"), 100).lower()
    now_sql = datetime.now(timezone.utc).isoformat()
    rows = []
    for row in users:
        if selected_telegram is not None and int(row['telegram_id'] or 0) != selected_telegram:
            continue
        if needle and not any(needle in str(row.get(field) or "").lower()
                              for field in ("username", "first_name", "telegram_id")):
            continue
        status = "active" if row["subscription_end"] and str(row["subscription_end"]) > now_sql else "expired"
        if request.args.get("statuses") and status not in request.args["statuses"].split(","):
            continue
        if request.args.get("tariffs") and "ArcVPN" not in request.args["tariffs"].split(","):
            continue
        amounts = values[int(row["id"])]
        main_bytes = amounts["main"] if "main" in selected else 0
        lte_bytes = amounts["lte"] if "lte" in selected else 0
        rows.append({"user_id": row["id"], "telegram_id": row["telegram_id"],
                     "username": row["username"], "first_name": row["first_name"],
                     "main_bytes": main_bytes, "lte_bytes": lte_bytes,
                     "total_bytes": main_bytes + lte_bytes,
                     "traffic_limit_bytes": row["traffic_limit_bytes"] or 0,
                     "device_limit": row["device_limit"], "subscription_end": row["subscription_end"]})
    sort_by = request.args.get("sort_by") or "total_bytes"
    sort_by = {"node_main": "main_bytes", "node_lte": "lte_bytes",
               "traffic_limit_gb": "traffic_limit_bytes", "full_name": "username"}.get(sort_by, sort_by)
    if sort_by not in {"total_bytes", "main_bytes", "lte_bytes", "username", "telegram_id",
                       "traffic_limit_bytes", "device_limit"}:
        sort_by = "total_bytes"
    rows.sort(key=lambda row: (row.get(sort_by) is None, row.get(sort_by) or 0, row["user_id"]),
              reverse=str(request.args.get("sort_desc") or "true").lower() != "false")
    return _api_no_store(jsonify({"ok": True, "items": rows[offset:offset + limit],
        "total": len(rows), "offset": offset, "limit": limit,
        "start_date": start.isoformat(), "end_date": end.isoformat(), "timezone": "UTC",
        "as_of": datetime.now(timezone.utc).isoformat(), "groups": groups}))


@app.route('/api/admin/overview', methods=['GET'])
def api_admin_overview():
    """Read-only first slice of ArcVPN Business Console."""
    if not _admin_authorized("overview.read"):
        return _api_error("admin_unauthorized", 403)

    with get_db() as conn:
        support_open = conn.execute(
            "SELECT COUNT(*) AS count FROM support_threads WHERE status != 'closed'"
        ).fetchone()["count"]
        pending_payments = conn.execute(
            "SELECT COUNT(*) AS count FROM payments WHERE status IN ('pending', 'created')"
        ).fetchone()["count"]
        device_security = dict(conn.execute("""
            SELECT
              (SELECT COUNT(*) FROM user_devices WHERE COALESCE(is_active,1)=1) AS active_devices,
              (SELECT COUNT(*) FROM user_devices WHERE COALESCE(is_active,1)=0) AS revoked_devices,
              (SELECT COUNT(*) FROM users WHERE COALESCE(enforce_device_tokens,0)=1) AS protected_users,
              (SELECT COUNT(*) FROM users u WHERE
                 (SELECT COUNT(*) FROM user_devices d
                  WHERE d.user_id=u.id AND COALESCE(d.is_active,1)=1) > COALESCE(u.device_limit,2)
               ) AS users_over_limit,
              (SELECT COUNT(*) FROM users u WHERE COALESCE(u.enforce_device_tokens,0)=1 AND
                 NOT EXISTS(SELECT 1 FROM user_devices d WHERE d.user_id=u.id AND COALESCE(d.is_active,1)=1)
               ) AS awaiting_reimport
        """).fetchone())
        rub_amount_sql = _admin_payment_rub_sql()
        recent_users = [dict(row) for row in conn.execute(f"""
            SELECT u.telegram_id, u.username, u.first_name, u.created_at,
                   EXISTS(SELECT 1 FROM vpn_keys vk WHERE vk.user_id=u.id AND vk.expires_at > datetime('now')) AS active,
                   COALESCE((SELECT SUM(vk.online_devices) FROM vpn_keys vk WHERE vk.user_id=u.id), 0) AS online_devices,
                   (SELECT MAX(vk.last_online_at) FROM vpn_keys vk WHERE vk.user_id=u.id) AS last_online_at,
                   COALESCE((SELECT SUM({rub_amount_sql}) FROM payments p WHERE p.user_id=u.id AND p.status IN ('paid','succeeded') AND COALESCE(p.payment_type,'') != 'trial'), 0) AS paid_rub,
                   (SELECT COUNT(DISTINCT friend_id) FROM (
                      SELECT invited.id AS friend_id FROM users invited WHERE invited.referred_by=u.id
                      UNION SELECT rs.referral_id AS friend_id FROM referral_stats rs WHERE rs.referrer_id=u.id
                    )) AS invited_count,
                   (SELECT COUNT(DISTINCT rp.user_id) FROM payments rp
                    WHERE rp.user_id IN (
                      SELECT invited.id FROM users invited WHERE invited.referred_by=u.id
                      UNION SELECT rs.referral_id FROM referral_stats rs WHERE rs.referrer_id=u.id
                    ) AND rp.status IN ('paid','succeeded')
                      AND COALESCE(rp.payment_type,'') != 'trial') AS invited_paid_count,
                   (SELECT MAX(vk.expires_at) FROM vpn_keys vk WHERE vk.user_id=u.id) AS expires_at,
                   (SELECT vk.id FROM vpn_keys vk WHERE vk.user_id=u.id ORDER BY (vk.expires_at>datetime('now')) DESC,vk.expires_at DESC,vk.id DESC LIMIT 1) AS key_id
            FROM users u
            ORDER BY u.created_at DESC LIMIT 500
        """).fetchall()]
        referral_summary = dict(conn.execute("""
            WITH referral_edges AS (
              SELECT referred_by AS referrer_id,id AS referral_id,created_at
              FROM users WHERE referred_by IS NOT NULL
              UNION
              SELECT rs.referrer_id,rs.referral_id,u.created_at
              FROM referral_stats rs JOIN users u ON u.id=rs.referral_id
            )
            SELECT
              COUNT(*) AS total_invited,
              COUNT(CASE WHEN created_at >= datetime('now','-30 days') THEN 1 END) AS month_invited,
              COUNT(CASE WHEN created_at >= datetime('now','-1 day') THEN 1 END) AS day_invited,
              COUNT(DISTINCT CASE WHEN EXISTS(
                SELECT 1 FROM payments p WHERE p.user_id=referral_edges.referral_id
                  AND p.status IN ('paid','succeeded') AND COALESCE(p.payment_type,'') != 'trial'
              ) THEN referral_id END) AS converted
            FROM referral_edges
        """).fetchone())
        referral_leaders = [dict(row) for row in conn.execute("""
            WITH referral_edges AS (
              SELECT referred_by AS referrer_id,id AS referral_id
              FROM users WHERE referred_by IS NOT NULL
              UNION
              SELECT referrer_id,referral_id FROM referral_stats
            )
            SELECT r.telegram_id,r.username,r.first_name,
                   COUNT(e.referral_id) AS invited_count,
                   COUNT(DISTINCT CASE WHEN EXISTS(
                     SELECT 1 FROM payments p WHERE p.user_id=e.referral_id
                       AND p.status IN ('paid','succeeded') AND COALESCE(p.payment_type,'') != 'trial'
                   ) THEN e.referral_id END) AS converted_count,
                   COALESCE(SUM(rs.total_reward_days),0) AS earned_days
            FROM users r
            JOIN referral_edges e ON e.referrer_id=r.id
            LEFT JOIN referral_stats rs ON rs.referrer_id=r.id AND rs.referral_id=e.referral_id
            GROUP BY r.id
            ORDER BY invited_count DESC,converted_count DESC
            LIMIT 100
        """).fetchall()]
        sale = _admin_sales_sql()
        recent_payments = [dict(row) for row in conn.execute(f"""
            SELECT p.order_id, p.status, p.amount_cents, p.amount_stars, p.payment_type, p.paid_at, p.operation_type,p.period_days,p.offer_code,p.is_custom_tariff,p.requested_device_limit,p.requested_lte_quota_gb,p.addon_kind,p.addon_units,p.addon_lte_gb,p.addon_device_units,t.device_limit AS tariff_device_limit,t.lte_quota_gb AS tariff_lte_quota_gb,
                   u.telegram_id, u.username, t.name AS tariff_name, t.price_rub AS tariff_price_rub,
                   {rub_amount_sql} AS display_amount_rub,
                   CASE WHEN COALESCE(p.payment_type,'')='crypto' THEN p.amount_cents / 100.0 ELSE 0 END AS display_amount_usd
            FROM payments p JOIN users u ON u.id=p.user_id
            LEFT JOIN tariffs t ON t.id=p.tariff_id
            WHERE {sale}
            ORDER BY datetime(p.paid_at) DESC,p.id DESC LIMIT 200
        """).fetchall()]
        from bot.services.payment_labels import payment_label
        for payment in recent_payments:
            payment["tariff_name"] = payment_label(payment)
            stamp = _parse_db_datetime(payment["paid_at"])
            payment["paid_at_iso"] = stamp.isoformat() if stamp else None
        financials = dict(conn.execute(f"""
            SELECT ROUND(COALESCE(SUM({rub_amount_sql}),0),2) AS lifetime_rub,
                   ROUND(COALESCE(SUM(CASE WHEN p.payment_type='crypto' THEN p.amount_cents END),0)/100.0,2) AS lifetime_usd,
                   COALESCE(SUM(CASE WHEN p.payment_type='stars' THEN p.amount_stars END),0) AS lifetime_stars,
                   ROUND(COALESCE(SUM(CASE WHEN p.operation_type IN ('new','renew','upgrade')
                       AND COALESCE(p.offer_code,'')!='email_paid_trial' THEN {rub_amount_sql} END),0),2) AS subscriptions_rub,
                   COUNT(DISTINCT p.user_id) AS paying_users, COUNT(*) AS successful_orders
            FROM payments p JOIN users u ON u.id=p.user_id WHERE {sale}
        """).fetchone())
        report_month = _moscow_report_month()
        financials["month_rub"] = _monthly_subscription_revenue(conn, [report_month])[report_month] / 100.0
        trial_rating_row = dict(conn.execute("""
            SELECT
              COUNT(*) AS sent,
              COUNT(answer) AS answered,
              SUM(CASE WHEN answer LIKE 'great%' THEN 1 ELSE 0 END) AS great,
              SUM(CASE WHEN answer LIKE 'connection%' THEN 1 ELSE 0 END) AS connection,
              SUM(CASE WHEN answer LIKE 'speed%' THEN 1 ELSE 0 END) AS speed,
              SUM(CASE WHEN answer LIKE 'service%' THEN 1 ELSE 0 END) AS service,
              SUM(CASE WHEN answer LIKE 'setup%' THEN 1 ELSE 0 END) AS setup,
              SUM(CASE WHEN answer LIKE 'other%' THEN 1 ELSE 0 END) AS other,
              SUM(CASE WHEN answer IN ('1','3','5') THEN 1 ELSE 0 END) AS legacy
            FROM lifecycle_events
            WHERE event_key='trial_day1_rating'
        """).fetchone())
        trial_rating_sent = int(trial_rating_row.get("sent") or 0)
        trial_rating_answered = int(trial_rating_row.get("answered") or 0)
        trial_rating_feedback = {
            "sent": trial_rating_sent,
            "answered": trial_rating_answered,
            "response_rate": round(trial_rating_answered / max(1, trial_rating_sent) * 100, 1),
            "distribution": {
                key: int(trial_rating_row.get(key) or 0)
                for key in ("great", "connection", "speed", "service", "setup", "other", "legacy")
            },
            "recent": [dict(row) for row in conn.execute("""
                SELECT u.telegram_id,u.username,u.first_name,le.answer,le.answered_at
                FROM lifecycle_events le
                JOIN users u ON u.id=le.user_id
                WHERE le.event_key='trial_day1_rating' AND le.answer IS NOT NULL
                ORDER BY le.answered_at DESC,le.id DESC LIMIT 20
            """).fetchall()],
        }
        payment_periods: dict[str, dict[str, Any]] = {}
        for period, since in (("day", "datetime(date('now','+3 hours'),'-3 hours')"),
                              ("week", "datetime('now','+3 hours','start of day','-6 days','-3 hours')"),
                              ("month", "datetime('now','-30 days')")):
            payment_periods[period] = dict(conn.execute(f"""
                SELECT COUNT(*) AS orders,
                       COALESCE(SUM({rub_amount_sql}),0) AS revenue_rub,
                       COUNT(DISTINCT p.user_id) AS paying_users
                FROM payments p JOIN users u ON u.id=p.user_id
                WHERE {sale} AND datetime(p.paid_at)>={since}
            """).fetchone())
        revenue_series = [dict(row) for row in conn.execute(f"""
            WITH RECURSIVE days(day) AS (
              SELECT date('now','+3 hours','-13 days')
              UNION ALL
              SELECT date(day,'+1 day') FROM days WHERE day<date('now','+3 hours')
            ), daily AS (
              SELECT date(p.paid_at,'+3 hours') AS day,
                     COUNT(*) AS orders,
                     COALESCE(SUM({rub_amount_sql}),0) AS revenue_rub
              FROM payments p JOIN users u ON u.id=p.user_id
              WHERE {sale}
                AND datetime(p.paid_at)>=datetime('now','+3 hours','start of day','-13 days','-3 hours')
              GROUP BY date(p.paid_at,'+3 hours')
            )
            SELECT days.day,COALESCE(daily.orders,0) AS orders,
                   COALESCE(daily.revenue_rub,0) AS revenue_rub
            FROM days LEFT JOIN daily ON daily.day=days.day
            ORDER BY days.day
        """).fetchall()]
        popular_products = [dict(row) for row in conn.execute(f"""
            SELECT COALESCE(t.product_code,'other') AS product_code,
                   COALESCE(t.name,'Без тарифа') AS product_name,
                   COUNT(*) AS orders,
                   COUNT(DISTINCT p.user_id) AS buyers,
                   COALESCE(SUM({rub_amount_sql}),0) AS revenue_rub
            FROM payments p JOIN users u ON u.id=p.user_id LEFT JOIN tariffs t ON t.id=p.tariff_id
            WHERE {sale} AND datetime(p.paid_at) >= datetime('now','-30 days')
            GROUP BY COALESCE(t.product_code,'other'),COALESCE(t.name,'Без тарифа')
            ORDER BY orders DESC,revenue_rub DESC
            LIMIT 6
        """).fetchall()]
        traffic_totals = dict(conn.execute("""
            SELECT
              COALESCE((SELECT SUM(MAX(0,COALESCE(vk.traffic_used,0)))
                        FROM vpn_keys vk WHERE vk.expires_at>datetime('now')),0) AS main_used_bytes,
              COALESCE((SELECT SUM(MAX(0,COALESCE(u.lte_used_bytes,0)))
                        FROM users u WHERE EXISTS(
                          SELECT 1 FROM vpn_keys vk WHERE vk.user_id=u.id AND vk.expires_at>datetime('now')
                        )),0) AS lte_used_bytes
        """).fetchone())
        acquisition: dict[str, dict[str, int]] = {}
        for period, modifier in (("day", "-1 day"), ("week", "-7 days"), ("month", "-30 days")):
            acquisition[period] = dict(conn.execute("""
                SELECT
                  COUNT(DISTINCT CASE WHEN u.referred_by IS NOT NULL OR EXISTS(
                    SELECT 1 FROM referral_stats rs WHERE rs.referral_id=u.id AND rs.level=1
                  ) THEN u.id END) AS referral_arrivals,
                  COUNT(DISTINCT CASE WHEN u.referred_by IS NULL
                    AND NOT EXISTS(SELECT 1 FROM referral_stats rs WHERE rs.referral_id=u.id AND rs.level=1)
                    AND EXISTS(SELECT 1 FROM user_campaign_attribution a WHERE a.user_id=u.id)
                    THEN u.id END) AS campaign_arrivals,
                  COUNT(DISTINCT CASE WHEN u.referred_by IS NULL
                    AND NOT EXISTS(SELECT 1 FROM referral_stats rs WHERE rs.referral_id=u.id AND rs.level=1)
                    AND NOT EXISTS(SELECT 1 FROM user_campaign_attribution a WHERE a.user_id=u.id)
                    THEN u.id END) AS direct_arrivals
                FROM users u WHERE u.created_at>=datetime('now',?)
            """, (modifier,)).fetchone())

    local_panel = {"healthy": False, "inbounds": 0, "detail": "unavailable"}
    try:
        panel_db = sqlite3.connect("file:/etc/x-ui/x-ui.db?mode=ro", uri=True, timeout=3)
        try:
            integrity = str(panel_db.execute("PRAGMA quick_check").fetchone()[0])
            inbound_count = int(panel_db.execute("SELECT COUNT(*) FROM inbounds").fetchone()[0])
            local_panel = {
                "healthy": integrity == "ok" and inbound_count == 8,
                "inbounds": inbound_count,
                "detail": integrity,
            }
        finally:
            panel_db.close()
    except sqlite3.Error as exc:
        local_panel["detail"] = type(exc).__name__

    server_stats = get_servers_stats()
    for server in server_stats:
        for key, value in NODE_INVENTORY.get(str(server.get("host") or ""), {}).items():
            if server.get(key) in (None, ""):
                server[key] = value
    inbound_health = []
    panel_online_total = None
    node_online_total = 0
    panel_api_healthy = False
    try:
        # Remnawave is authoritative after cutover. Do not poll the retired XUI
        # master: it only produces noisy connector/login errors in admin logs.
        master_row = None
        master = None

        async def _panel_telemetry():
            client = get_client_from_server_data(master)
            try:
                nodes = await client._request("GET", "/panel/api/nodes/list", retry=False, log_error=False)
                online = await client.get_online_emails()
                inbounds = await client.get_inbounds()
                return nodes, online, inbounds
            finally:
                await client.close()

        node_response, online_emails, panel_inbounds = (
            ASYNC_EXECUTOR.run(_panel_telemetry(), timeout=10) if master else ({}, set(), [])
        )
        panel_api_healthy = True
        panel_online_total = len(online_emails)
        for node in (node_response.get("obj") or []):
            host = str(node.get("address") or "")
            existing = next((item for item in server_stats if str(item.get("host")) == host), None)
            node_online = int(node.get("onlineCount") or 0)
            node_online_total += node_online
            values = {
                "id": f"node-{node.get('id')}", "name": node.get("name") or host, "host": host,
                "is_active": int(node.get("status") == "online" and node.get("xrayState") == "running"),
                "clients_count": int(node.get("clientCount") or 0), "active_clients": node_online,
                "total_traffic_gb": 0, "managed_externally": True, "latency_ms": int(node.get("latencyMs") or 0),
                "cpu_pct": round(float(node.get("cpuPct") or 0), 1), "mem_pct": round(float(node.get("memPct") or 0), 1),
                "inbound_count": int(node.get("inboundCount") or 0), "telemetry_available": True,
                "xray_state": node.get("xrayState") or "unknown", "source": "3x-ui node telemetry",
                **NODE_INVENTORY.get(host, {}),
            }
            if existing:
                existing.update(values)
            else:
                server_stats.append(values)

        local_client_emails = set()
        for inbound in panel_inbounds:
            node_id = inbound.get("nodeId")
            stats = inbound.get("clientStats") or []
            if node_id in (None, 0, "", "0"):
                local_client_emails.update(str(item.get("email")) for item in stats if item.get("email"))
            inbound_health.append({
                "id": int(inbound.get("id") or 0),
                "name": inbound.get("remark") or inbound.get("tag") or "Inbound",
                "location": "Финляндия" if node_id not in (None, 0, "", "0") else "Германия",
                "protocol": str(inbound.get("protocol") or "").upper(),
                "port": int(inbound.get("port") or 0),
                "enabled": bool(inbound.get("enable", True)),
                "clients": len(stats),
                "online": None,
            })

        if master_row is not None:
            master_row.update({
                "is_active": 1,
                "active_clients": max(0, panel_online_total - node_online_total),
                "clients_count": len(local_client_emails),
                "telemetry_available": True,
                "inbound_count": sum(1 for item in inbound_health if item["location"] == "Германия"),
                "xray_state": "running",
                "source": "global online − node online",
            })
    except Exception:
        logger.exception("Не удалось получить телеметрию 3x-ui nodes")
    # Prefer fresh independent agent data for host resources. Panel telemetry
    # remains the source for clients/inbounds and a fallback if an agent is stale.
    try:
        with get_db() as conn:
            latest_agents = conn.execute("""
                SELECT s.* FROM server_health_samples s
                JOIN (
                  SELECT host, MAX(id) id FROM server_health_samples
                  WHERE source='agent' GROUP BY host
                ) latest ON latest.id=s.id
                WHERE s.sampled_at >= datetime('now','-3 minutes')
            """).fetchall()
        by_host = {str(row["host"]): dict(row) for row in latest_agents}
        # RemnaNode-only hosts have no legacy 3x-ui server row. Expose their
        # independent measurements without inventing an account or capacity.
        if "136.148.220.228" in by_host and not any(str(s.get("host")) == "136.148.220.228" for s in server_stats):
            agent = by_host["136.148.220.228"]
            server_stats.append({"id": None, "host": "136.148.220.228", "name": "ArcVPN Sweden HostUp",
                                 "is_active": agent.get("state") == "healthy", "telemetry_available": True,
                                 "xray_state": agent.get("xray_state") or "unknown", "source": "independent node agent",
                                 **NODE_INVENTORY["136.148.220.228"]})
        for server in server_stats:
            agent = by_host.get(str(server.get("host") or ""))
            if not agent:
                server["agent_online"] = False
                continue
            server.update({
                "agent_online": True,
                "agent_last_seen": agent.get("sampled_at"),
                "latency_ms": agent.get("latency_ms"),
                "cpu_pct": agent.get("cpu_pct"),
                "cpu_steal_pct": agent.get("cpu_steal_pct"),
                "mem_pct": agent.get("mem_pct"),
                "load_1m": agent.get("load_1m"),
                "disk_used_pct": agent.get("disk_used_pct"),
                "net_rx_bps": agent.get("net_rx_bps"),
                "net_tx_bps": agent.get("net_tx_bps"),
                "tcp_established": agent.get("tcp_established"),
                "uptime_seconds": agent.get("uptime_seconds"),
                "xui_active": bool(agent.get("xui_active")),
                "hysteria_active": bool(agent.get("hysteria_active")),
                "boot_id": agent.get("boot_id"),
                "packet_loss_pct": agent.get("packet_loss_pct"),
                "jitter_ms": agent.get("jitter_ms"),
                "dns_ms": agent.get("dns_ms"),
                "https_ms": agent.get("https_ms"),
                "download_mbps": agent.get("download_mbps"),
                "probed_at": agent.get("probed_at"),
            })
    except sqlite3.Error:
        logger.exception("Admin latest node-agent metrics failed")

    # Keep a bounded history for provider comparison and incident analysis.
    # Observability is best-effort and must never break the admin overview.
    health_history = {}
    try:
        with get_db() as conn:
            for server in server_stats:
                host = str(server.get("host") or "")
                if not host:
                    continue
                telemetry = server.get("telemetry_available") is not False
                xray_state = str(server.get("xray_state") or "unknown")
                is_up = bool(server.get("is_active")) and xray_state in {"running", "unknown"}
                state = "healthy" if telemetry and is_up else ("degraded" if is_up else "offline")
                server["health_state"] = state
                server_id = server.get("id") if isinstance(server.get("id"), int) else None
                conn.execute("""
                    INSERT INTO server_health_samples(
                      server_id,host,state,online_count,clients_count,latency_ms,
                      cpu_pct,mem_pct,inbound_count,xray_state,telemetry_available,source
                    )
                    SELECT ?,?,?,?,?,?,?,?,?,?,?,'panel'
                    WHERE NOT EXISTS (
                      SELECT 1 FROM server_health_samples
                      WHERE host=? AND sampled_at >= datetime('now','-1 minute')
                    )
                """, (
                    server_id, host, state, server.get("active_clients"), server.get("clients_count"),
                    server.get("latency_ms"), server.get("cpu_pct"), server.get("mem_pct"),
                    server.get("inbound_count"), xray_state, int(telemetry), host,
                ))
                if server_id is not None:
                    conn.execute("UPDATE servers SET lifecycle_state=? WHERE id=?", (state, server_id))
            conn.execute("DELETE FROM server_health_samples WHERE sampled_at < datetime('now','-30 days')")
            rows = conn.execute("""
                SELECT host, COUNT(*) samples,
                       ROUND(AVG(latency_ms),1) avg_latency_ms,
                       ROUND(MAX(latency_ms),1) max_latency_ms,
                       ROUND(AVG(cpu_pct),1) avg_cpu_pct,
                       ROUND(MAX(cpu_pct),1) max_cpu_pct,
                       ROUND(AVG(mem_pct),1) avg_mem_pct,
                       ROUND(AVG(packet_loss_pct),2) avg_packet_loss_pct,
                       ROUND(AVG(jitter_ms),1) avg_jitter_ms,
                       ROUND(AVG(dns_ms),1) avg_dns_ms,
                       ROUND(AVG(https_ms),1) avg_https_ms,
                       ROUND(AVG(download_mbps),1) avg_download_mbps,
                       SUM(CASE WHEN state='healthy' THEN 1 ELSE 0 END) healthy_samples
                FROM server_health_samples
                WHERE sampled_at >= datetime('now','-24 hours')
                  AND source='agent'
                GROUP BY host
            """).fetchall()
            for row in rows:
                item = dict(row)
                count = max(1, int(item.get("samples") or 0))
                item["availability_pct"] = round(int(item.get("healthy_samples") or 0) / count * 100, 2)
                health_history[str(item["host"])] = item
    except sqlite3.Error:
        logger.exception("Admin health history persistence failed")

    def _service_active(service: str) -> bool:
        try:
            return subprocess.run(
                ["systemctl", "is-active", "--quiet", service], timeout=3, check=False
            ).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _system_uptime_seconds() -> Optional[int]:
        try:
            with open("/proc/uptime", "r", encoding="utf-8") as handle:
                return max(0, int(float(handle.read().split()[0])))
        except (OSError, ValueError, IndexError):
            return None

    guard_state = {}
    try:
        with open("/run/arcvpn-xui-health-state.json", "r", encoding="utf-8") as stream:
            guard_state = json.load(stream)
    except (OSError, ValueError):
        pass

    disk = shutil.disk_usage("/")
    memory = {"total_gb": None, "used_gb": None, "used_pct": None}
    try:
        values: dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as stream:
            for line in stream:
                name, raw = line.split(":", 1)
                values[name] = int(raw.strip().split()[0]) * 1024
        total_memory = values.get("MemTotal", 0)
        available_memory = values.get("MemAvailable", 0)
        used_memory = max(0, total_memory - available_memory)
        if total_memory:
            memory = {
                "total_gb": round(total_memory / 1024 ** 3, 1),
                "used_gb": round(used_memory / 1024 ** 3, 1),
                "used_pct": round(used_memory / total_memory * 100, 1),
            }
    except (OSError, ValueError, IndexError):
        logger.warning("Host memory telemetry unavailable")
    db_integrity = "unknown"
    try:
        with get_db() as conn:
            row = conn.execute("PRAGMA quick_check").fetchone()
            db_integrity = str(row[0] if row else "unknown")
    except Exception:
        logger.exception("Admin health: database quick_check failed")

    remnawave = {"healthy": False, "users": 0, "nodes": [], "online_users": [], "detail": "not configured"}
    try:
        remna_env: Dict[str, str] = {}
        env_path = os.path.join(os.path.dirname(__file__), ".env.remnawave-staging")
        with open(env_path, "r", encoding="utf-8") as stream:
            for raw_line in stream:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                remna_env[key.strip()] = value.strip()

        async def _remnawave_telemetry():
            client = RemnawaveClient({
                "panel_api_url": remna_env.get("REMNAWAVE_PANEL_URL", ""),
                "panel_api_token": remna_env.get("REMNAWAVE_API_TOKEN", ""),
            })
            try:
                nodes = await client._request("GET", "/api/nodes")
                users = await _admin_panel_users(client)
                squads = await client._request("GET", "/api/internal-squads")
                return nodes, users, squads
            finally:
                await client.close()

        remna_nodes, remna_users, remna_squads_payload = ASYNC_EXECUTOR.run(_remnawave_telemetry(), timeout=12)
        remna_squads = (remna_squads_payload.get("internalSquads", [])
                         if isinstance(remna_squads_payload, dict) else remna_squads_payload or [])
        online_cutoff = datetime.now(timezone.utc) - _ADMIN_ONLINE_WINDOW
        online_identity_count = sum(
            seen >= online_cutoff for item in remna_users["users"]
            if (seen := _panel_online_time((item.get("userTraffic") or {}).get("onlineAt"))) is not None
        )
        authoritative, live_presence = _admin_live_presence((remna_users, remna_nodes))
        if not authoritative:
            raise ValueError("Customer presence unavailable")
        online_users = [
            {**presence, "node_name": presence["online_node"] or "Узел не определён"}
            for presence in live_presence.values()
        ]
        latest_diagnostics = {}
        with get_db() as conn:
            rows = conn.execute("""
                SELECT d.host,d.result_json,d.ok,d.created_at
                FROM node_diagnostic_runs d
                JOIN (SELECT host,MAX(id) id FROM node_diagnostic_runs GROUP BY host) latest ON latest.id=d.id
            """).fetchall()
            for row in rows:
                try:
                    item = json.loads(row["result_json"] or "{}")
                except (TypeError, ValueError):
                    item = {}
                item.update({"ok": bool(row["ok"]), "created_at": row["created_at"]})
                latest_diagnostics[str(row["host"])] = item
        remnawave = {
            "healthy": True,
            "users": int((remna_users or {}).get("total") or 0),
            "online_identity_count": online_identity_count,
            "online_users": sorted(online_users, key=lambda item: item["online_at"], reverse=True),
            "detail": "connected",
            "nodes": [{
                "uuid": node.get("uuid"),
                "name": node.get("name") or node.get("address") or "RemnaNode",
                "address": node.get("address"),
                **NODE_INVENTORY.get(str(node.get("address") or ""), {}),
                "country_code": node.get("countryCode"),
                "connected": bool(node.get("isConnected")),
                "disabled": bool(node.get("isDisabled")),
                "users_online": int(node.get("usersOnline") or 0),
                "traffic_used_gb": round(int(node.get("trafficUsedBytes") or 0) / 1024 ** 3, 2),
                "xray_uptime_seconds": int(node.get("xrayUptime") or 0),
                "memory_used_pct": round(
                    int(((node.get("system") or {}).get("stats") or {}).get("memoryUsed") or 0)
                    / max(1, int(((node.get("system") or {}).get("info") or {}).get("memoryTotal") or 0)) * 100,
                    1,
                ),
                "load_1m": (((node.get("system") or {}).get("stats") or {}).get("loadAvg") or [None])[0],
                "rx_bps": int(((((node.get("system") or {}).get("stats") or {}).get("interface") or {}).get("rxBytesPerSec")) or 0),
                "tx_bps": int(((((node.get("system") or {}).get("stats") or {}).get("interface") or {}).get("txBytesPerSec")) or 0),
                "diagnostic": latest_diagnostics.get(str(node.get("address") or "")),
                "inbounds": [{
                    "tag": inbound.get("tag"),
                    "type": inbound.get("type"),
                    "network": inbound.get("network"),
                    "port": inbound.get("port"),
                } for inbound in ((node.get("configProfile") or {}).get("activeInbounds") or [])],
            } for node in (remna_nodes or [])],
            "squads": [{
                "uuid": squad.get("uuid"),
                "name": squad.get("name") or "Internal squad",
                "members_count": int(squad.get("membersCount") or squad.get("usersCount") or 0),
                "inbounds": squad.get("inbounds") or squad.get("activeInbounds") or [],
                "inbounds_count": len(squad.get("inbounds") or squad.get("activeInbounds") or []),
            } for squad in remna_squads],
        }
        # Only report current Remnawave nodes. Retired hosts never count as
        # available capacity or as a working CDN origin.
        remnawave["nodes"] = [
            node for node in remnawave["nodes"]
            if str(node.get("address") or "") not in RETIRED_GERMANY_ENDPOINTS
            and str(node.get("address") or "") not in RETIRED_NETHERLANDS_ENDPOINTS
        ]
        from monitoring.admin_node_topology import cdn_edges, connection_schemes
        from monitoring.cdn_origin import active_origin
        lte_edges = cdn_edges(remnawave["nodes"], active_origin())
        remnawave["lte_edges"] = lte_edges
        node_distribution: Dict[str, int] = {}
        for presence in online_users:
            node_name = str(presence.get("node_name") or "Unknown")
            node_distribution[node_name] = node_distribution.get(node_name, 0) + 1
        # Remnawave's nodes.usersOnline is a transport/session counter, while
        # the user list is unique identities seen in the same three-minute
        # window. Display the latter everywhere so node cards and the online
        # people list reconcile exactly; retain the raw counter for diagnostics.
        for node in remnawave.get("nodes", []):
            node["reported_sessions_online"] = int(node.get("users_online") or 0)
            node["users_online"] = int(node_distribution.get(str(node.get("name") or ""), 0))
            if node.get("provider") == "RoyaleHosting" and not any(s.get("host") == node["address"] for s in server_stats):
                server_stats.append({
                    "id": None, "host": node["address"], "name": node["name"],
                    "provider": node["provider"], "location": node["location"],
                    "is_active": node["connected"] and not node["disabled"],
                    "active_clients": node["users_online"], "source": "Remnawave",
                    "telemetry_available": node["connected"],
                })
        remnawave["connection_schemes"] = connection_schemes(remnawave["nodes"], node_distribution, lte_edges)
    except Exception as exc:
        remnawave["detail"] = type(exc).__name__
        logger.exception("Admin Remnawave telemetry failed")

    # Remnawave is authoritative for current presence after the panel cutover.
    # Merge it into the business user rows so the "Online" filter shows real
    # people and their last node instead of stale XUI counters.
    remna_online_by_tg = {
        str(item.get("telegram_id")): item
        for item in remnawave.get("online_users", [])
        if item.get("telegram_id") is not None
    }
    for user in recent_users:
        presence = remna_online_by_tg.get(str(user.get("telegram_id")))
        user["online_devices"] = 1 if presence else 0
        if presence:
            user["last_online_at"] = presence.get("online_at")
            user["online_node"] = presence.get("node_name")

    return _api_no_store(jsonify({
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "users": get_new_users_stats(),
        "business": {
            "payments": payment_periods,
            "revenue_series": revenue_series,
            "popular_products": popular_products,
            "traffic": {**traffic_totals, "window": "current_active_cycles"},
            "acquisition": acquisition,
        },
        "subscriptions": get_subscriptions_stats(admin_telegram_ids=config.ADMIN_IDS),
        "revenue": get_revenue_stats(),
        "conversion": get_conversion_stats(),
        "activity": get_usage_activity_stats(),
        "servers": server_stats,
        "server_health_24h": health_history,
        "operations": {
            "open_support_threads": int(support_open),
            "pending_payments": int(pending_payments),
            "panel_api_healthy": panel_api_healthy,
            "panel_online_total": panel_online_total,
            "xui_service": _service_active("x-ui.service"),
            "bot_service": _service_active("arcvpn-bot.service"),
            "subscription_service": _service_active("arcvpn-subscription.service"),
            "hysteria_service": _service_active("arcvpn-hysteria.service"),
            "guard": guard_state,
        },
        "device_security": device_security,
        "system": {
            "disk_total_gb": round(disk.total / 1024 ** 3, 1),
            "disk_used_gb": round(disk.used / 1024 ** 3, 1),
            "disk_used_pct": round(disk.used / max(1, disk.total) * 100, 1),
            "memory": memory,
            "load_1m": round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None,
            "cpu_count": os.cpu_count(),
            "uptime_seconds": _system_uptime_seconds(),
            "database_integrity": db_integrity,
        },
        "inbounds": inbound_health,
        "recent_users": recent_users,
        "recent_payments": recent_payments,
        "financials": financials,
        "referrals": {
            **referral_summary,
            "conversion_rate": round(
                int(referral_summary.get("converted") or 0)
                / max(1, int(referral_summary.get("total_invited") or 0)) * 100, 1
            ),
            "leaders": referral_leaders,
        },
        "trial_rating_feedback": trial_rating_feedback,
        "remnawave": remnawave,
        "recurring": {
            **get_recurring_summary(),
            "provider_ready": bool(get_setting("yookassa_recurring_enabled", "0") == "1"),
        },
        "integrations": {
            "smtp_ready": bool(SMTP_HOST and SMTP_FROM),
            "smtp_tls": bool(SMTP_USE_TLS),
        },
        "local_panel": local_panel,
    }))


@app.route('/api/admin/support/threads', methods=['GET'])
def api_admin_support_threads():
    if not _admin_authorized("support.read"):
        return _api_error("admin_unauthorized", 403)
    try:
        cursor = min(2**63 - 1, max(0, int(request.args.get('cursor', 0))))
        limit = min(100, max(1, int(request.args.get('limit', 100))))
    except ValueError:
        return _api_error('invalid_pagination', 400)
    status = request.args.get('status', '')
    if status and status not in {'open','pending','answered','closed','unread','handoff','waiting'}:
        return _api_error('invalid_status', 400)
    order = request.args.get('order', 'priority')
    orders = {
        'priority': "CASE WHEN status='open' THEN 0 ELSE 1 END,updated_at DESC,id DESC",
        'newest': "datetime(COALESCE(last_message_at,updated_at)) DESC,id DESC",
        'created': "datetime(COALESCE(created_at,first_message_at,updated_at)) DESC,id DESC",
        'waiting': "waiting_since IS NULL,datetime(waiting_since),datetime(COALESCE(last_message_at,updated_at)) DESC,id DESC",
        'unreviewed': "unreviewed_since IS NULL,datetime(unreviewed_since),datetime(COALESCE(last_message_at,updated_at)) DESC,id DESC",
    }
    if order not in orders:
        return _api_error('invalid_order', 400)
    filters, params = [], []
    if status == 'unread':
        filters.append('unread>0')
    elif status == 'handoff':
        filters.append("ai_handoff_reason IS NOT NULL AND status!='closed'")
    elif status == 'waiting':
        filters.append('waiting_since IS NOT NULL')
    elif status:
        filters.append('status=?'); params.append(status)
    needle = _clean_text(request.args.get('q'), 100).lstrip('@').lower()
    if needle:
        filters.append("instr(arc_casefold(COALESCE(username,'') || ' ' || COALESCE(first_name,'') || ' ' || CAST(telegram_id AS TEXT)),?)>0")
        params.append(needle.casefold())
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    with get_db() as conn:
        if needle:
            conn.create_function('arc_casefold', 1, lambda value: str(value or '').casefold())
        timeline = """WITH timeline AS (
          SELECT t.id,t.status,t.created_at,t.updated_at,t.ai_handoff_reason,u.telegram_id,u.username,u.first_name,
            (SELECT body FROM support_messages m WHERE m.thread_id=t.id ORDER BY m.id DESC LIMIT 1) last_message,
            (SELECT sender FROM support_messages m WHERE m.thread_id=t.id ORDER BY m.id DESC LIMIT 1) last_sender,
            (SELECT sender_telegram_id=0 AND sender='admin' FROM support_messages m WHERE m.thread_id=t.id ORDER BY m.id DESC LIMIT 1) last_is_ai,
            (SELECT created_at FROM support_messages m WHERE m.thread_id=t.id ORDER BY m.id DESC LIMIT 1) last_message_at,
            (SELECT MIN(created_at) FROM support_messages m WHERE m.thread_id=t.id) first_message_at,
            (SELECT MAX(id) FROM support_messages m WHERE m.thread_id=t.id AND sender='user') last_user_id,
            (SELECT MAX(id) FROM support_messages m WHERE m.thread_id=t.id AND sender='admin') last_admin_id,
            (SELECT MAX(id) FROM support_messages m WHERE m.thread_id=t.id AND sender='admin' AND COALESCE(sender_telegram_id,-1)!=0) last_human_id,
            (SELECT MIN(created_at) FROM support_messages m WHERE m.thread_id=t.id AND sender='user' AND read_at IS NULL) unreviewed_since,
            (SELECT COUNT(*) FROM support_messages m WHERE m.thread_id=t.id) messages_count,
            (SELECT COUNT(*) FROM support_messages m WHERE m.thread_id=t.id AND m.sender='user' AND m.read_at IS NULL) unread
            FROM support_threads t JOIN users u ON u.id=t.user_id
        ), queue AS (
          SELECT *, CASE WHEN status!='closed' AND
            (ai_handoff_reason IS NOT NULL OR status='pending' OR last_user_id>COALESCE(last_admin_id,0))
            THEN (SELECT MIN(created_at) FROM support_messages m WHERE m.thread_id=timeline.id AND m.sender='user'
              AND m.id>COALESCE(CASE WHEN ai_handoff_reason IS NOT NULL OR status='pending' THEN last_human_id ELSE last_admin_id END,0))
            END waiting_since FROM timeline
        ) """
        total = conn.execute(timeline + 'SELECT COUNT(*) FROM queue' + where, params).fetchone()[0]
        rows = conn.execute(timeline + 'SELECT * FROM queue' + where + ' ORDER BY ' + orders[order] + ' LIMIT ? OFFSET ?', (*params,limit,cursor)).fetchall()
    internal = {'last_user_id','last_admin_id','last_human_id','first_message_at'}
    return _api_no_store(jsonify({"ok": True, "threads": [{k:v for k,v in dict(row).items() if k not in internal} for row in rows],
        'total': total, 'cursor': cursor, 'next_cursor': cursor+limit if cursor+limit<total else None}))


@app.route('/api/admin/support/threads/<int:thread_id>', methods=['GET', 'POST'])
def api_admin_support_thread(thread_id: int):
    permission = "support.reply" if request.method == "POST" else "support.read"
    if not _admin_authorized(permission):
        return _api_error("admin_unauthorized", 403)
    thread = get_support_thread(thread_id)
    if not thread:
        return _api_error("thread_not_found", 404)
    if request.method == 'POST':
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get('body'), str):
            return _api_error("invalid_message", 400)
        body = payload['body'].strip()
        if not body or len(body) > 4000:
            return _api_error("invalid_message", 400)
        revision = payload.get('revision')
        if 'revision' in payload and (type(revision) is not int or revision < 0):
            return _api_error("invalid_revision", 400)
        if thread.get('status') == 'closed':
            return _api_error("support_reply_changed", 409)
        options = {'revision': revision} if revision is not None else {}
        message = add_admin_support_message(thread_id, int(_admin_telegram_id() or -1), body, **options)
        if not message:
            return _api_error("support_reply_changed", 409)
        try:
            append_admin_audit(
                "support.reply", "success", actor_id=str(_admin_telegram_id() or "password-session"),
                target_type="support_thread", target_id=str(thread_id), metadata={"length": len(body)},
            )
        except Exception:
            # The reply is already persisted. Returning 500 here encourages an
            # operator retry and can create a duplicate message for the user.
            logger.exception("Не удалось записать audit для ответа поддержки thread=%s", thread_id)
        token = getattr(config, 'BOT_TOKEN', '')
        notified = False
        if token:
            try:
                encoded = urllib.parse.urlencode({"chat_id": thread["telegram_id"], "text": f"💬 Поддержка ArcVPN\n\n{body}"}).encode()
                urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=encoded, timeout=8).read()
                notified = True
            except Exception:
                logger.warning("Не удалось отправить ответ поддержки thread=%s", thread_id)
        return _api_no_store(jsonify({"ok": True, "message": message, "telegram_notified": notified}))
    with get_db() as conn:
        metadata = conn.execute('SELECT created_at,updated_at,ai_handoff_reason FROM support_threads WHERE id=?', (thread_id,)).fetchone()
        thread.update(dict(metadata))
        rows = conn.execute("SELECT id,sender,body,created_at,read_at,(sender='admin' AND sender_telegram_id=0) AS is_ai FROM support_messages WHERE thread_id=? ORDER BY id", (thread_id,)).fetchall()
        revision = rows[-1]["id"] if rows else 0
        if any(row["sender"] == "user" and row["read_at"] is None for row in rows):
            conn.execute("UPDATE support_messages SET read_at=CURRENT_TIMESTAMP WHERE thread_id=? AND id<=? AND sender='user' AND read_at IS NULL", (thread_id, revision))
    return _api_no_store(jsonify({"ok": True, "thread": thread, "revision": revision, "messages": [dict(row) for row in rows]}))


@app.route('/api/admin/support/threads/<int:thread_id>/status', methods=['PATCH'])
def api_admin_support_thread_status(thread_id: int):
    if not _admin_authorized("support.reply"):
        return _api_error("admin_unauthorized", 403)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _api_error("invalid_status", 400)
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"open", "pending", "answered", "closed"}:
        return _api_error("invalid_status", 400)
    with get_db() as conn:
        exists = conn.execute("SELECT 1 FROM support_threads WHERE id=?", (thread_id,)).fetchone()
        if not exists:
            return _api_error("thread_not_found", 404)
        conn.execute("UPDATE support_threads SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (status, thread_id))
        if status == 'closed':
            conn.execute("UPDATE support_threads SET ai_handoff_reason=CASE WHEN ai_handoff_reason IN ('human','manual') THEN ai_handoff_reason ELSE NULL END WHERE id=?", (thread_id,))
            conn.execute("DELETE FROM support_ai_attempts WHERE thread_id=?", (thread_id,))
    _append_admin_audit_best_effort("support.status", "success",
        actor_id=str(_admin_telegram_id() or "password-session"),
        target_type="support_thread", target_id=str(thread_id), metadata={"status": status})
    return _api_no_store(jsonify({"ok": True, "status": status}))


@app.route('/api/admin/support/threads/<int:thread_id>/ai', methods=['PATCH'])
def api_admin_support_thread_ai(thread_id: int):
    if not _admin_authorized('support.reply'):
        return _api_error('admin_unauthorized', 403)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or type(payload.get('enabled')) is not bool:
        return _api_error('invalid_ai_enabled', 400)
    result = support_ai.db_support.set_support_ai_enabled(thread_id, payload['enabled'])
    if result is None:
        return _api_error('thread_not_found', 404)
    _append_admin_audit_best_effort('support.ai', 'success',
        actor_id=str(_admin_telegram_id() or 'password-session'),
        target_type='support_thread', target_id=str(thread_id), metadata={'enabled': payload['enabled']})
    return _api_no_store(jsonify({'ok': True, 'ai': result}))


@app.route('/legal/user-agreement')
def user_agreement():
    response = Response(
        render_user_agreement(
            profile_title=PROFILE_TITLE.replace("✨", "").strip(),
            updated_date=LEGAL_LAST_UPDATED,
            support_url=_public_links()["support_url"],
            operator_name=LEGAL_OPERATOR_NAME,
            operator_inn=LEGAL_OPERATOR_INN,
            operator_registration=LEGAL_OPERATOR_REGISTRATION,
            operator_address=LEGAL_OPERATOR_ADDRESS,
            contact_email=LEGAL_CONTACT_EMAIL,
        ),
        mimetype="text/html",
    )
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


@app.route('/invite/<code>')
def referral_invite(code: str):
    """Fast, self-contained referral landing page on the ArcVPN domain."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", code or ""):
        return Response("Referral link not found", status=404, mimetype="text/plain")

    username = _get_bot_username()
    if not username:
        return Response("ArcVPN bot is temporarily unavailable", status=503, mimetype="text/plain")

    target = f"https://t.me/{username}?start=ref_{urllib.parse.quote(code, safe='')}"
    safe_target = html.escape(target, quote=True)
    trial_bonus, purchase_bonus = get_referral_bonus_days()
    benefits = ["Перейдите по приглашению и подключите VPN."]
    if trial_bonus:
        benefits.append(
            f'За ваше первое подключение друг получит <b class="bonus">+{referral_days(trial_bonus)}</b>.'
        )
    if purchase_bonus:
        benefits.append(
            f'После вашей первой оплаты подписки вы оба получите <b class="bonus">по {referral_days(purchase_bonus)}</b>.'
        )
    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#050a12"><title>Приглашение в ArcVPN</title>
<style>
*{{box-sizing:border-box}}html,body{{margin:0;min-height:100%;font-family:Inter,system-ui,-apple-system,sans-serif}}
body{{min-height:100dvh;display:grid;place-items:center;padding:24px;color:#f5f9ff;background:#050a12;
background-image:radial-gradient(55% 65% at 0 100%,#22335455,transparent 72%),radial-gradient(50% 60% at 100% 0,#2e64ed38,transparent 74%)}}
main{{width:min(100%,520px);padding:36px 28px;border:1px solid #bfcdf71a;border-radius:36px;background:#101727e8;
box-shadow:0 30px 90px #0008;text-align:center}}.logo{{width:64px;height:64px;display:grid;place-items:center;margin:auto;
border-radius:22px;background:#2e64ed;color:#fff;font-weight:900;font-size:25px}}
h1{{margin:24px 0 12px;font-size:clamp(30px,7vw,46px);line-height:1.05;letter-spacing:-.045em}}
p{{margin:0 auto;color:#aebdca;font-size:16px;line-height:1.55}}.bonus{{color:#87aeff;white-space:nowrap}}
a{{min-height:58px;display:flex;align-items:center;justify-content:center;margin-top:28px;border-radius:999px;
color:#fff;background:linear-gradient(165deg,#326cf3,#2357dc);font-weight:800;text-decoration:none}}
small{{display:block;margin-top:16px;color:#969fb3;line-height:1.45}}
</style></head><body><main><div class="logo">A</div><h1>ArcVPN уже ждёт</h1>
<p>{' '.join(benefits)}</p>
<a href="{safe_target}">Продолжить в Telegram</a><small>Ссылка откроет официального бота ArcVPN и сохранит приглашение.</small>
</main></body></html>"""
    response = Response(page, mimetype="text/html")
    response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=86400"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@app.route('/b326312b921b70e44f45b5cd9e25e7e1.txt')
def mailjet_domain_validation():
    """Mailjet requires this exact empty file while the sending domain is verified."""
    response = Response("", status=200, mimetype="text/plain")
    response.headers["Cache-Control"] = "public, max-age=300"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route('/robots.txt')
def robots_txt():
    host = request.host.split(":", 1)[0].lower()
    if host == "panel.arccnet.space":
        body = "User-agent: *\nDisallow: /\n"
    else:
        body = "User-agent: *\nAllow: /\nDisallow: /admin\nSitemap: https://arccnet.space/sitemap.xml\n"
    return Response(body, mimetype="text/plain")


@app.route('/sitemap.xml')
def sitemap_xml():
    if request.host.split(":", 1)[0].lower() == "panel.arccnet.space":
        return Response("Not found", status=404, mimetype="text/plain")
    body = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://arccnet.space/</loc></url><url><loc>https://arccnet.space/legal/user-agreement</loc></url></urlset>\n'
    return Response(body, mimetype="application/xml")


@app.route('/')
@app.route('/app')
@app.route('/app/')
@app.route('/app/<path:path>')
def webapp(path: str = ""):
    """
    Раздаёт сборку Vite из webapp_dist/ для кабинета React и лендинга Svelte.

    Любой неизвестный путь возвращает index.html — клиентский роутинг разрулит
    его сам. send_from_directory защищает от path traversal.
    """
    if (
        not path
        and request.host.split(":", 1)[0].lower() == "panel.arccnet.space"
        and request.path.rstrip("/") == "/app"
    ):
        return Response("Not found", status=404, mimetype="text/plain")
    if path:
        candidate = os.path.join(WEBAPP_DIST_DIR, path)
        if os.path.isfile(candidate):
            return send_from_directory(WEBAPP_DIST_DIR, path)
    entry = "index.html"
    index_path = os.path.join(WEBAPP_DIST_DIR, entry)
    if not os.path.isfile(index_path):
        return Response("Mini App не собран (webapp_dist отсутствует)", status=404,
                        mimetype="text/plain")
    return send_from_directory(WEBAPP_DIST_DIR, entry)


@app.route('/partner')
def partner_webapp():
    """Independent React entry built from the existing admin frontend project."""
    response = send_from_directory(PARTNER_WEBAPP_DIST_DIR, "partner.html")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@app.route('/partner-assets/assets/<path:path>')
def partner_webapp_assets(path: str):
    # Assets only: no SPA fallback or access to admin/customer files.
    return send_from_directory(os.path.join(PARTNER_WEBAPP_DIST_DIR, "assets"), path)


@app.route('/admin')
@app.route('/admin/')
@app.route('/admin/<path:path>')
def admin_webapp(path: str = ""):
    """Serve the dedicated ArcVPN admin SPA with history fallback."""
    if path:
        candidate = os.path.join(ADMIN_WEBAPP_DIST_DIR, path)
        response = send_from_directory(
            ADMIN_WEBAPP_DIST_DIR,
            path if os.path.isfile(candidate) else "index.html",
        )
    else:
        index_path = os.path.join(ADMIN_WEBAPP_DIST_DIR, "index.html")
        if not os.path.isfile(index_path):
            return Response("Admin SPA не собран (admin_webapp_dist отсутствует)", status=404,
                            mimetype="text/plain")
        response = send_from_directory(ADMIN_WEBAPP_DIST_DIR, "index.html")
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


from partner_api import register_partner_api
register_partner_api(app, _admin_authorized, _admin_access_context, _get_bot_username)


if __name__ == '__main__':
    # Запуск сервера на внутреннем порту 8080
    # Nginx проксирует с порта 2053 на 8080
    #
    # threaded=True — обрабатываем запросы параллельно (кэши и AsyncExecutor
    # потокобезопасны). Для продакшена предпочтителен gunicorn с потоками,
    # например: gunicorn -w 1 --threads 8 -b 127.0.0.1:8080 subscription_api:app
    app.run(host='127.0.0.1', port=8080, debug=False, threaded=True,
            request_handler=PrivateRequestHandler)
