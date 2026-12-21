"""
Сервис биллинга — обработка платежей.

Проверка подписей, создание/продление ключей после оплаты.
Создание QR-платежей через ЮКасса REST API.
Реферальные начисления.
"""
import hmac
import hashlib
import logging
import uuid
import base64
import asyncio
import aiohttp
import qrcode
import io
import math
import socket
from datetime import datetime, timezone
from typing import Optional, Dict, Any, Tuple

import config

from database.requests import (
    find_order_by_order_id, complete_order, is_order_already_paid,
    get_vpn_key_by_id, extend_vpn_key, get_setting,
    get_yookassa_credentials,
    is_referral_enabled, get_referral_reward_type, get_active_referral_levels,
    get_user_referrer, get_user_referral_coefficient, get_user_balance,
    add_to_balance, deduct_from_balance, add_days_to_first_active_key,
    update_referral_stat, get_user_by_id, update_order_fulfillment,
    infer_order_operation_type, apply_payment_entitlements,
    get_user_entitlements_by_id,
    apply_payment_addon,
    start_or_preserve_traffic_cycle,
    validate_email_paid_trial_claim, update_email_paid_trial_claim,
    complete_trial_entitlement,
)
from bot.services.exchange_rate import get_usd_rub_rate

logger = logging.getLogger(__name__)

STAR_TO_USD = 0.013
USDT_TO_USD = 1.0

YOOKASSA_API_URL = "https://api.yookassa.ru/v3/payments"


class PaymentPreCallError(ValueError):
    """Proven failure before any HTTP request is sent to the payment provider."""


# Таймауты и ретраи для запросов к ЮКассе. DNS отдаёт несколько A-записей,
# и один из адресов периодически не отвечает — короткий connect-таймаут
# позволяет быстро повторить попытку через другой IP.
# Рабочий адрес отвечает за доли секунды, а один из A-адресов YooKassa
# периодически зависает на TLS. Не ждём его 6 секунд: быстро переходим к
# следующей попытке, сохраняя тот же Idempotence-Key.
_YK_TIMEOUT = aiohttp.ClientTimeout(total=18, connect=4, sock_connect=4, sock_read=14)
_YK_MAX_ATTEMPTS = 4
# The provider DNS sometimes returns only one address on this host. These are
# appended as fallbacks; normal DNS answers always remain first and TLS still
# validates the api.yookassa.ru hostname. Review if YooKassa changes its edges.
_YK_FALLBACK_IPV4 = ("185.71.78.133", "109.235.165.99")


class _YooKassaAddressResolver(aiohttp.abc.AbstractResolver):
    """Pin one YooKassa IPv4 route for a single retry attempt."""

    def __init__(self, address: str):
        self.address = address

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET):
        return [{
            "hostname": host,
            "host": self.address,
            "port": port,
            "family": socket.AF_INET,
            "proto": socket.IPPROTO_TCP,
            "flags": 0,
        }]

    async def close(self) -> None:
        return None


async def _yookassa_ipv4_addresses() -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(
        "api.yookassa.ru", 443,
        family=socket.AF_INET,
        type=socket.SOCK_STREAM,
    )
    addresses: list[str] = []
    for info in infos:
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    for address in _YK_FALLBACK_IPV4:
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise OSError("YooKassa IPv4 address was not resolved")
    return addresses


def _yookassa_session(address: str) -> aiohttp.ClientSession:
    connector = aiohttp.TCPConnector(
        resolver=_YooKassaAddressResolver(address),
        family=socket.AF_INET,
        use_dns_cache=False,
    )
    return aiohttp.ClientSession(timeout=_YK_TIMEOUT, connector=connector)


async def _yookassa_post(url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
    """
    POST к API ЮКассы с таймаутом и ретраями на сетевых сбоях.

    Idempotence-Key в headers остаётся неизменным между попытками, поэтому
    повтор не создаёт дубль платежа — ЮКасса вернёт тот же объект.
    Ошибки клиента 4xx возвращаются сразу, временные 429/5xx повторяются.
    """
    last_err: Optional[Exception] = None
    addresses = await _yookassa_ipv4_addresses()
    for attempt in range(1, _YK_MAX_ATTEMPTS + 1):
        address = addresses[(attempt - 1) % len(addresses)]
        try:
            async with _yookassa_session(address) as session:
                async with session.post(url, json=payload, headers=headers) as response:
                    data = await response.json()
                    if response.status not in (200, 201):
                        error_desc = data.get('description', 'Неизвестная ошибка')
                        logger.error(f"ЮКасса API ошибка {response.status}: {error_desc}")
                        if response.status == 429 or response.status >= 500:
                            last_err = RuntimeError(
                                f"ЮКасса временно недоступна ({response.status}): {error_desc}"
                            )
                            if attempt < _YK_MAX_ATTEMPTS:
                                await asyncio.sleep(0.5 * attempt)
                                continue
                            raise last_err
                        raise RuntimeError(f"ЮКасса API ошибка: {error_desc}")
                    return data
        except (aiohttp.ClientConnectionError, aiohttp.ClientConnectorError,
                aiohttp.ServerTimeoutError, TimeoutError, asyncio.TimeoutError) as e:
            last_err = e
            logger.warning(
                "ЮКасса POST попытка %s/%s через %s — сетевой сбой: %s",
                attempt, _YK_MAX_ATTEMPTS, address, e,
            )
            if attempt < _YK_MAX_ATTEMPTS:
                await asyncio.sleep(0.5 * attempt)
    raise RuntimeError(
        "ЮКасса временно не ответила. Попробуйте создать оплату ещё раз."
    ) from last_err


async def _yookassa_get(url: str, headers: Dict[str, str]) -> Dict[str, Any]:
    """GET к API ЮКассы с таймаутом и ретраями на сетевых сбоях."""
    last_err: Optional[Exception] = None
    addresses = await _yookassa_ipv4_addresses()
    for attempt in range(1, _YK_MAX_ATTEMPTS + 1):
        address = addresses[(attempt - 1) % len(addresses)]
        try:
            async with _yookassa_session(address) as session:
                async with session.get(url, headers=headers) as response:
                    data = await response.json()
                    if response.status != 200:
                        error_desc = data.get('description', 'Неизвестная ошибка')
                        logger.error(f"ЮКасса статус ошибка {response.status}: {error_desc}")
                        if response.status == 429 or response.status >= 500:
                            last_err = RuntimeError(
                                f"ЮКасса временно недоступна ({response.status}): {error_desc}"
                            )
                            if attempt < _YK_MAX_ATTEMPTS:
                                await asyncio.sleep(0.5 * attempt)
                                continue
                            raise last_err
                        raise RuntimeError(f"ЮКасса API ошибка: {error_desc}")
                    return data
        except (aiohttp.ClientConnectionError, aiohttp.ClientConnectorError,
                aiohttp.ServerTimeoutError, TimeoutError, asyncio.TimeoutError) as e:
            last_err = e
            logger.warning(
                "ЮКасса GET попытка %s/%s через %s — сетевой сбой: %s",
                attempt, _YK_MAX_ATTEMPTS, address, e,
            )
            if attempt < _YK_MAX_ATTEMPTS:
                await asyncio.sleep(0.5 * attempt)
    raise RuntimeError(
        "ЮКасса временно не ответила. Попробуйте создать оплату ещё раз."
    ) from last_err


# Алфавит для Base62 кодирования
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"




def encode_base62(data: bytes) -> str:
    """
    Кодирует бинарные данные в Base62.
    
    Используется для формирования подписи callback от Ya.Seller.
    
    Args:
        data: Бинарные данные
        
    Returns:
        Строка в формате Base62
    """
    if not data:
        return ""
    
    num = int.from_bytes(data, 'big')
    if num == 0:
        return "0"
    
    res = []
    while num > 0:
        num, rem = divmod(num, 62)
        res.append(ALPHABET[rem])
    
    return "".join(reversed(res))


def verify_crypto_signature(data_part: str, received_signature: str, secret_key: str) -> bool:
    """
    Проверяет подпись callback от криптопроцессинга Ya.Seller.
    
    Подпись = Base62(HMAC-SHA256(data_part, secret_key)[:11]).
    
    Алгоритм согласно документации https://yadreno.ru/seller/integration.php:
    1. Вычисляем HMAC-SHA256 от data_part с секретным ключом
    2. Берем первые 11 байт бинарного результата
    3. Кодируем в Base62
    
    Args:
        data_part: Все сегменты кроме последнего (например bill1-aZ1-bY-1-_-1000)
        received_signature: Полученная подпись (последний сегмент)
        secret_key: Секретный ключ продавца
        
    Returns:
        True если подпись валидна
    """
    # Вычисляем HMAC-SHA256
    h = hmac.new(
        secret_key.encode('utf-8'),
        data_part.encode('utf-8'),
        hashlib.sha256
    ).digest()
    
    # Берем первые 11 байт и кодируем в Base62
    truncated = h[:11]
    expected = encode_base62(truncated)
    
    # Сравниваем подписи
    is_valid = hmac.compare_digest(expected, received_signature)
    
    if not is_valid:
        logger.warning(f"Неверная подпись! expected={expected}, received={received_signature}")
    
    return is_valid


def parse_crypto_callback(start_param: str) -> Optional[Dict[str, Any]]:
    """
    Парсит параметр start из callback криптопроцессинга.
    
    Формат: bill1-ORDER_ID-ITEM_ID-TARIFF-PROMO-PRICE-SIGNATURE
    
    Args:
        start_param: Значение параметра start из deep link
        
    Returns:
        Словарь с полями: order_id, item_id, tariff, promo, price, signature, data_part
        или None если формат неверный
    """
    if not start_param or not start_param.startswith('bill'):
        return None
    
    parts = start_param.split('-')
    
    # Минимум: bill1-ORDER_ID-ITEM_ID-TARIFF-PROMO-PRICE-SIGNATURE (7 частей)
    if len(parts) < 7:
        logger.warning(f"Неверный формат callback: {start_param} (частей: {len(parts)})")
        return None
    
    try:
        # Последняя часть — подпись
        signature = parts[-1]
        # Остальное — данные для проверки подписи
        data_part = start_param.rsplit('-', 1)[0]
        
        return {
            'prefix': parts[0],        # bill1 или bill0
            'order_id': parts[1],      # наш invoice_id
            'item_id': parts[2],       # ID товара в Ya.Seller
            'tariff': parts[3],        # номер тарифа (1-9) или '_'
            'promo': parts[4],         # промокод или '_'
            'price': int(parts[5]) if parts[5] != '_' else 0,  # цена в центах
            'signature': signature,
            'data_part': data_part
        }
    except (ValueError, IndexError) as e:
        logger.error(f"Ошибка парсинга callback: {e}")
        return None


def _get_order_operation_type(order: Dict[str, Any]) -> str:
    return infer_order_operation_type(
        vpn_key_id=order.get('vpn_key_id'),
        payment_type=order.get('payment_type'),
        explicit_operation_type=order.get('operation_type'),
        tariff_id=order.get('tariff_id'),
    )


def _reload_order(order_id: str) -> Optional[Dict[str, Any]]:
    return find_order_by_order_id(order_id)


async def _apply_topup_order(order_id: str, order: Dict[str, Any]) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    from bot.services.user_locks import user_locks

    user_internal_id = order['user_id']
    amount_cents = order.get('amount_cents', 0)

    async with user_locks[user_internal_id]:
        add_to_balance(user_internal_id, amount_cents)

    update_order_fulfillment(order_id, 'applied')
    logger.info("Баланс пополнен на %s коп для user %s (order %s)", amount_cents, user_internal_id, order_id)
    return True, f"✅ Баланс успешно пополнен на {amount_cents // 100} ₽!", _reload_order(order_id)


async def _apply_addon_order(order_id: str, order: Dict[str, Any]) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Apply and synchronize a month-long traffic boost or a device add-on."""
    entitlements = apply_payment_addon(order_id)
    if not entitlements:
        update_order_fulfillment(order_id, 'manual_review', 'failed to apply addon')
        return True, "✅ Оплата принята. Докупку проверит поддержка.", _reload_order(order_id)
    try:
        from bot.services.lte_identity import provision_lte_identity
        from bot.services.panels.remnawave import RemnawaveClient
        from bot.services.remnawave_stats import remnawave_authority_config
        user = get_user_by_id(int(order['user_id']))
        key = get_vpn_key_by_id(int(order['vpn_key_id'])) if order.get('vpn_key_id') else None
        if not user or not key:
            raise RuntimeError('addon owner has no subscription')
        expiry = datetime.fromisoformat(str(key['expires_at']).replace('Z', '+00:00'))
        client = RemnawaveClient(remnawave_authority_config())
        try:
            await provision_lte_identity(
                client, user=user, expires_at=expiry,
                quota_gb=int(entitlements['lte_quota_gb']),
                device_limit=int(entitlements['device_limit']),
                persist_base_quota=False,
            )
        finally:
            await client.close()
        if int(order.get('addon_device_units') or (order.get('addon_units') if order.get('addon_kind') == 'device' else 0) or 0):
            from bot.services.vpn_api import push_key_to_panel
            if not await push_key_to_panel(int(order['vpn_key_id'])):
                raise RuntimeError('main device limit synchronization failed')
    except Exception as exc:
        logger.exception("Add-on synchronization failed for order %s", order_id)
        update_order_fulfillment(order_id, 'manual_review', str(exc)[:500])
        return True, "✅ Оплата принята. Применение докупки проверит поддержка.", _reload_order(order_id)
    update_order_fulfillment(order_id, 'applied')
    labels = []
    lte_gb = int(order.get('addon_lte_gb') or (order.get('addon_units') if order.get('addon_kind') == 'lte' else 0) or 0)
    devices = int(order.get('addon_device_units') or (order.get('addon_units') if order.get('addon_kind') == 'device' else 0) or 0)
    if lte_gb:
        labels.append(f"{lte_gb} ГБ обхода")
    if devices:
        labels.append(f"{devices} устр.")
    label = " + ".join(labels)
    return True, f"✅ Докупка активирована: {label}.", _reload_order(order_id)


async def _apply_renew_order(order_id: str, order: Dict[str, Any]) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    from database.requests import get_tariff_by_id as _get_tariff, update_key_tariff
    from bot.services.vpn_api import push_key_to_panel, restore_traffic_limit_in_db

    user_internal_id = order['user_id']
    key_id = order.get('vpn_key_id')
    days = order.get('period_days') or order.get('duration_days') or 30

    if not key_id:
        update_order_fulfillment(order_id, 'failed', 'renew order without vpn_key_id')
        return False, "❌ Ошибка исполнения заказа.", order

    before = get_vpn_key_by_id(key_id)
    before_expiry = before.get('expires_at') if before else None
    was_active = False
    if before_expiry:
        try:
            parsed_expiry = datetime.fromisoformat(str(before_expiry).replace('Z', '+00:00'))
            parsed_expiry = parsed_expiry.replace(tzinfo=parsed_expiry.tzinfo or timezone.utc)
            was_active = parsed_expiry > datetime.now(timezone.utc)
        except (TypeError, ValueError):
            logger.warning("Invalid expiry for key %s; renewal starts a new traffic cycle", key_id)

    if days and extend_vpn_key(key_id, days):
        logger.info("Ключ %s продлён на %s дней (order=%s)", key_id, days, order_id)
        if order.get('tariff_id'):
            tariff = _get_tariff(order['tariff_id'])
            traffic_limit_bytes = (tariff.get('traffic_limit_gb', 0) or 0) * (1024**3) if tariff else 0
            update_key_tariff(key_id, order['tariff_id'], traffic_limit_bytes)

        restore_traffic_limit_in_db(key_id)
        # Early renewal must not silently discard the current month's quota.
        # A lapsed key starts clean and receives a new calendar anchor.
        panel_updated = await push_key_to_panel(key_id, reset_traffic=not was_active)
        if not panel_updated:
            logger.error(
                "Ключ %s продлён в БД, но панель не обновлена (order=%s)",
                key_id,
                order_id,
            )
            update_order_fulfillment(
                order_id,
                'manual_review',
                'vpn key extended in DB but panel update failed',
            )
            return True, (
                "✅ Оплата принята!\n\n"
                "⚠️ Подписка продлена, но её активация требует проверки поддержки."
            ), _reload_order(order_id)
        try:
            from bot.services.lte_identity import provision_lte_identity
            from bot.services.panels.remnawave import RemnawaveClient
            from bot.services.remnawave_stats import remnawave_authority_config

            refreshed_key = get_vpn_key_by_id(key_id) or {}
            refreshed_user = get_user_by_id(user_internal_id)
            entitlements = get_user_entitlements_by_id(user_internal_id)
            expiry = datetime.fromisoformat(str(refreshed_key['expires_at']).replace('Z', '+00:00'))
            client = RemnawaveClient(remnawave_authority_config())
            try:
                await provision_lte_identity(
                    client, user=refreshed_user, expires_at=expiry,
                    quota_gb=int(entitlements.get('lte_quota_gb') or 0),
                    device_limit=int(entitlements.get('device_limit') or 1),
                    persist_base_quota=False,
                )
            finally:
                await client.close()
        except Exception:
            logger.exception("LTE entitlement sync failed for order %s", order_id)
            update_order_fulfillment(order_id, 'manual_review', 'main updated but LTE entitlement sync failed')
            return True, (
                "✅ Оплата принята!\n\n"
                "⚠️ Основная подписка продлена, LTE-доступ проверит поддержка."
            ), _reload_order(order_id)
        start_or_preserve_traffic_cycle(
            user_internal_id, preserve_existing=was_active, reset_panel_on_activation=True
        )
        update_order_fulfillment(order_id, 'applied')

        return True, f"✅ Оплата прошла успешно!\n\nВаш ключ продлён на {days} дней.", _reload_order(order_id)

    logger.error("Не удалось продлить ключ %s после оплаты!", key_id)
    update_order_fulfillment(order_id, 'manual_review', 'failed to extend vpn key')
    return True, "✅ Оплата принята!\n\n⚠️ Возникла проблема с продлением. Мы разберёмся.", _reload_order(order_id)


async def _apply_new_subscription_order(order_id: str, order: Dict[str, Any]) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    from database.requests import (
        create_initial_vpn_key, update_payment_key_id, get_tariff_by_id as _get_tariff,
        get_active_servers, create_vpn_key_admin, update_vpn_key_config,
    )
    from bot.services.vpn_api import get_client

    if not order.get('tariff_id'):
        logger.error("Ордер %s: тариф не найден или неактивен в БД.", order_id)
        update_order_fulfillment(order_id, 'failed', 'tariff missing for new subscription')
        from bot.errors import TariffNotFoundError
        raise TariffNotFoundError()

    user_internal_id = order['user_id']
    days = order.get('period_days') or order.get('duration_days') or 30
    tariff = _get_tariff(order['tariff_id'])
    traffic_limit_bytes = (tariff.get('traffic_limit_gb', 0) or 0) * (1024**3) if tariff else 0
    device_limit = get_user_entitlements_by_id(user_internal_id)['device_limit']

    try:
        key_id = create_initial_vpn_key(order['user_id'], order['tariff_id'], days, traffic_limit=traffic_limit_bytes)
        update_payment_key_id(order_id, key_id)
        order['vpn_key_id'] = key_id

        logger.info("Создан черновик ключа %s для заказа %s", key_id, order_id)

        try:
            logger.info("🔧 Начало автоматической настройки ключей для заказа %s", order_id)
            servers = get_active_servers()
            if not servers:
                logger.warning("⚠️  Нет доступных серверов для автоматической настройки ключа %s", key_id)
            else:
                user = get_user_by_id(user_internal_id)
                telegram_id = user['telegram_id']
                username = user.get('username')
                created_keys = []

                for idx, server in enumerate(servers):
                    server_id = server['id']
                    server_name = server['name']
                    try:
                        logger.info("[%s/%s] 🔄 Настройка на сервере %s (ID: %s)", idx + 1, len(servers), server_name, server_id)
                        client = await get_client(server_id)
                        base = f"user_{username}" if username else f"user_{telegram_id}"
                        suffix = uuid.uuid4().hex[:8]
                        panel_email = f'{base}_{suffix}'
                        limit_gb = (tariff.get('traffic_limit_gb', 0) or 0)

                        # Создаём клиента во ВСЕХ inbound сервера (одна подписка =
                        # все протоколы). primary_inbound_id пишем в БД.
                        res = await client.provision_client_all_inbounds(
                            email=panel_email,
                            total_gb=limit_gb,
                            expire_days=days,
                            limit_ip=device_limit,
                            enable=True,
                            tg_id=str(telegram_id),
                        )
                        inbound_id = res['primary_inbound_id']
                        client_uuid = res['uuid']

                        if idx == 0:
                            update_vpn_key_config(
                                key_id=key_id,
                                server_id=server_id,
                                panel_inbound_id=inbound_id,
                                panel_email=panel_email,
                                client_uuid=client_uuid
                            )
                            created_keys.append(key_id)
                        else:
                            new_key_id = create_vpn_key_admin(
                                user_id=user_internal_id,
                                server_id=server_id,
                                tariff_id=order['tariff_id'],
                                panel_inbound_id=inbound_id,
                                panel_email=panel_email,
                                client_uuid=client_uuid,
                                days=days,
                                traffic_limit=traffic_limit_bytes
                            )
                            created_keys.append(new_key_id)
                    except Exception as e:
                        logger.error("❌ Ошибка настройки на сервере %s: %s", server.get('name'), e, exc_info=True)
                        continue

                if created_keys:
                    start_or_preserve_traffic_cycle(
                        user_internal_id, preserve_existing=False, reset_panel_on_activation=True
                    )
                    logger.info("🎉 Успешно создано %s ключей для заказа %s", len(created_keys), order_id)
                else:
                    logger.error("❌ Не удалось создать ни одного ключа на панелях для заказа %s", order_id)
        except Exception as e:
            logger.error("❌ Критическая ошибка автоматической настройки ключей: %s", e, exc_info=True)
            logger.error("   Order ID: %s, Key ID: %s, User ID: %s", order_id, key_id, user_internal_id)

        update_order_fulfillment(order_id, 'applied')

        return True, "✅ Оплата прошла успешно!", _reload_order(order_id)
    except Exception as e:
        logger.error("Ошибка создания черновика ключа: %s", e)
        update_order_fulfillment(order_id, 'manual_review', str(e))
        return True, "✅ Оплата принята, но произошла ошибка при создании ключа. Обратитесь в поддержку.", _reload_order(order_id)


async def apply_paid_order(order_id: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Единая post-payment оркестрация:
    1. Подтверждает оплату ордера
    2. Вычисляет доменную операцию
    3. Выполняет fulfillment
    4. Сохраняет lifecycle-статус исполнения
    """
    from database.db_promocodes import use_promocode

    order = find_order_by_order_id(order_id)
    if not order:
        logger.warning("Ордер не найден: %s", order_id)
        return False, "⚠️ Ордер не найден. Обратитесь в поддержку.", None

    from database.db_partners import needs_verified_amount
    if needs_verified_amount(order_id):
        # Covers bot confirmation, reconciliation and recurring charges, including
        # paths which previously checked only status and kept legacy RUB units.
        payment_type = str(order.get('payment_type') or '')
        if payment_type in {'heleket', 'cryptobot'}:
            from bot.services.crypto_payments import get_crypto_payment_details
            from database.db_payments import record_provider_rub_amount
            details = await get_crypto_payment_details(
                payment_type,
                str(order.get('provider_payment_id') or ''),
                order_id=order_id,
            )
            if details.get('status') != 'succeeded':
                return False, "Оплата ещё не подтверждена.", order
            if details.get('currency') != 'RUB' or not details.get('amount_cents'):
                return False, "Валюта оплаты требует проверки поддержки.", order
            if not record_provider_rub_amount(order_id, int(details['amount_cents']), currency="RUB"):
                return False, "Сумма оплаты не сохранена.", order
            order = _reload_order(order_id) or order
        else:
            from decimal import Decimal, InvalidOperation
            from database.db_payments import record_yookassa_amount
            details = await get_yookassa_payment_details(order['yookassa_payment_id'])
            if details.get('status') != 'succeeded':
                return False, "Оплата ещё не подтверждена.", order
            provider_amount = details.get('amount') or {}
            if provider_amount.get('currency') != 'RUB':
                return False, "Валюта оплаты требует проверки поддержки.", order
            try:
                exact_cents = Decimal(str(provider_amount.get('value'))) * 100
                if not exact_cents.is_finite() or exact_cents != exact_cents.to_integral_value() or exact_cents <= 0:
                    raise ValueError()
            except (InvalidOperation, ValueError, TypeError):
                return False, "Сумма оплаты требует проверки поддержки.", order
            if not record_yookassa_amount(order_id, int(exact_cents), currency="RUB"):
                return False, "Сумма оплаты не сохранена.", order
            order = _reload_order(order_id) or order

    fulfillment_status = order.get('fulfillment_status')
    if order.get('status') == 'paid' and fulfillment_status in {'applied', 'manual_review'}:
        # A manual-review renewal may already have extended the database before
        # its panel update failed. Retrying it automatically would add the same
        # period again. Only an operator may reconcile and release such orders.
        if fulfillment_status == 'manual_review':
            return True, "✅ Оплата принята и ожидает проверки поддержки.", order
        if _get_order_operation_type(order) in {'new', 'renew', 'upgrade'} and int(order.get('amount_cents') or 0) > 0:
            await process_referral_reward(int(order['user_id']))
        return True, "✅ Этот платёж уже был обработан ранее.", order

    payment_marked_paid = False
    if not is_order_already_paid(order_id):
        if not complete_order(order_id):
            if order.get('status') != 'paid':
                return False, "❌ Ошибка обновления статуса платежа.", order
        else:
            payment_marked_paid = True

    order = _reload_order(order_id)
    if not order:
        return False, "⚠️ Ордер не найден. Обратитесь в поддержку.", None

    operation_type = _get_order_operation_type(order)
    if operation_type in {'addon_lte', 'addon_device', 'addon_combined'}:
        return await _apply_addon_order(order_id, order)

    if operation_type == 'trial_start' and order.get('offer_code') == 'email_paid_trial':
        from bot.services.email_trials import paid_trial_eligible
        if not paid_trial_eligible(get_user_by_id(int(order['user_id'])) or {}):
            # A normal purchase may have won the race after trial checkout began.
            # Keep its access intact and route the received money to reconciliation.
            update_order_fulfillment(order_id, 'manual_review', 'trial eligibility changed after checkout')
            update_email_paid_trial_claim(order_id, 'paid')
            return True, '✅ Оплата принята. Поддержка проверит пробник; действующая подписка сохранена.', _reload_order(order_id)

    entitlements = apply_payment_entitlements(order_id)
    if not entitlements:
        update_order_fulfillment(order_id, 'manual_review', 'failed to apply entitlements')
        return True, (
            "✅ Оплата принята!\n\n"
            "⚠️ Лимиты заказа требуют проверки поддержки."
        ), _reload_order(order_id)

    if operation_type in {'new', 'renew', 'upgrade'}:
        complete_trial_entitlement(int(order['user_id']))
    if order.get('offer_code') == 'first_purchase_discount_10':
        from database.db_first_purchase_discount import mark_discount_order_redeemed
        mark_discount_order_redeemed(int(order['user_id']), order_id)

    update_order_fulfillment(order_id, 'pending', None, increment_attempt_count=True)

    if payment_marked_paid and order.get('promocode_id'):
        use_promocode(order['promocode_id'], order['user_id'])
        logger.info("Промокод %s отмечен как использованный для user %s", order['promocode_id'], order['user_id'])

    logger.info("Order %s apply started: operation=%s, payment_type=%s", order_id, operation_type, order.get('payment_type'))

    if operation_type == 'topup':
        return await _apply_topup_order(order_id, order)
    if operation_type == 'trial_start' and order.get('offer_code') == 'email_paid_trial':
        if not validate_email_paid_trial_claim(int(order['user_id']), order_id):
            update_order_fulfillment(order_id, 'failed', 'email paid-trial claim mismatch')
            return False, "❌ Предложение уже используется другим платежом.", _reload_order(order_id)
        from database.db_trials import get_trial_entitlement
        existing_trial = get_trial_entitlement(int(order['user_id']))
        if existing_trial and existing_trial.get('vpn_key_id'):
            # Add the paid seven days to the free day, reusing the same key/UUID/URL.
            order = {**order, 'vpn_key_id': existing_trial['vpn_key_id']}
            success, message, updated = await _apply_renew_order(order_id, order)
            update_email_paid_trial_claim(order_id, 'applied' if updated and updated.get('fulfillment_status') == 'applied' else 'paid')
            return success, message, updated
        from bot.handlers.user.trial import provision_trial_for_user
        user = get_user_by_id(int(order['user_id']))
        provisioned = await provision_trial_for_user(
            user, trial_days_override=7, grant_referral_reward=False
        ) if user else None
        if not provisioned:
            # Payment is already confirmed: keep the one-time offer sealed while
            # support/reconciliation retries provisioning, otherwise a customer
            # could be charged for a second checkout.
            update_email_paid_trial_claim(order_id, 'paid')
            update_order_fulfillment(order_id, 'manual_review', 'paid email trial provisioning failed')
            return True, "✅ Оплата принята. Активацию проверит поддержка.", _reload_order(order_id)
        update_order_fulfillment(order_id, 'applied')
        update_email_paid_trial_claim(order_id, 'applied')
        return True, "✅ Standard активирован на 7 дней. LTE: 5 ГБ.", _reload_order(order_id)
    if operation_type in {'renew', 'upgrade'}:
        result = await _apply_renew_order(order_id, order)
    else:
        result = await _apply_new_subscription_order(order_id, order)
    if result[0] and result[2] and result[2].get('fulfillment_status') == 'applied':
        await process_campaign_bonus(order['user_id'], 'payment')
        if int(order.get('amount_cents') or 0) > 0:
            await process_referral_reward(int(order['user_id']))
    return result


async def process_payment_order(order_id: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Backwards-compatible alias для единого post-payment lifecycle."""
    return await apply_paid_order(order_id)


async def process_crypto_payment(start_param: str, user_id: Optional[int] = None) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Обрабатывает платёж от криптопроцессинга (parse + verify + confirm).
    """
    # Парсим callback
    parsed = parse_crypto_callback(start_param)
    if not parsed:
        return False, "❌ Неверный формат платёжных данных", None
    
    # Получаем секретный ключ
    secret_key = get_setting('crypto_secret_key')
    if not secret_key:
        logger.error("Секретный ключ криптопроцессинга не настроен!")
        return False, "❌ Ошибка конфигурации. Обратитесь в поддержку.", None
    
    # Проверяем подпись
    if not verify_crypto_signature(parsed['data_part'], parsed['signature'], secret_key):
        return False, "❌ Неверная подпись платежа. Попробуйте снова.", None
    
    order_id = parsed['order_id']
    
    # --- ЛОГИКА ОБРАБОТКИ ОРДЕРОВ (Внешние/Внутренние) ---
    is_internal_order = order_id.startswith("00")
    order = find_order_by_order_id(order_id)
    
    from database.requests import get_crypto_integration_mode
    crypto_mode = get_crypto_integration_mode()
    
    if order and crypto_mode == 'simple':
        # Простая интеграция: строго сверяем сумму, переданную в Ya.Seller с тарифом
        from database.requests import get_tariff_by_id
        order_tariff = get_tariff_by_id(order['tariff_id'])
        if order_tariff:
            expected_cents = order_tariff['price_cents']
            received_cents = parsed.get('price', 0)
            if received_cents < expected_cents:
                logger.error(f"Ордер {order_id}: Сумма платежа недостаточна. Ожидалось {expected_cents}, получено {received_cents}")
                return False, "❌ Сумма платежа не совпадает с тарифом.", None
    
    # Если это внутренний ордер (и стандартный режим), но пользователь оплатил другой тариф (выбрал в UI процессинга)
    elif order and parsed.get('tariff') and parsed['tariff'] != '_':
        try:
            tariff_ext_id = int(parsed['tariff'])
            from database.requests import get_tariff_by_external_id, update_order_tariff
            real_tariff = get_tariff_by_external_id(tariff_ext_id)
            
            # Если тариф найден и он отличается от того, что в ордере (или тарифа нет)
            if real_tariff and (real_tariff['id'] != order['tariff_id'] or order.get('payment_type') != 'crypto'):
                logger.info(f"Обновление тарифа ордера {order_id}: {order['tariff_id']} -> {real_tariff['id']} (из callback)")
                if update_order_tariff(order_id, real_tariff['id'], payment_type='crypto'):
                    # Перезагружаем ордер из базы, чтобы получить обновленные данные
                    order = find_order_by_order_id(order_id)
                    logger.info(f"Ордер {order_id} перезагружен: tariff_id={order['tariff_id']}, period_days={order.get('period_days')}")
        except Exception as e:
            logger.error(f"Не удалось обновить тариф из callback: {e}")
    
    if not order:
        if is_internal_order:
             return False, "❌ Ордер не найден в системе.", None
        
        # Внешний ордер -> Создаем PAID order в базе ПЕРЕД обработкой
        if not user_id:
             return False, "⚠️ Ошибка обработки внешнего заказа (нет user_id).", None
        
        logger.info(f"Новый внешний ордер: {order_id}")
        
        # Нам нужен тариф для создания ордера
        tariff_id = None
        amount_cents = 0
        amount_stars = 0
        period_days = 30 # Default
        
        if parsed.get('tariff') and parsed['tariff'] != '_':
            try:
                tariff_external_id = int(parsed['tariff'])
                from database.requests import get_tariff_by_external_id
                tariff = get_tariff_by_external_id(tariff_external_id)
                if tariff:
                    tariff_id = tariff['id']
                    amount_cents = tariff['price_cents']
                    amount_stars = tariff['price_stars']
                    period_days = tariff['duration_days']
            except Exception as e:
                logger.error(f"Ошибка получения тарифа для внешнего ордера: {e}")
        
        # Если тариф не определен, мы не можем создать ордер корректно
        if not tariff_id:
             logger.error(f"Внешний ордер {order_id} без валидного тарифа!")
             from bot.errors import TariffNotFoundError
             raise TariffNotFoundError()
             
        # Используем цену из callback если она там есть (PRICE)
        if parsed.get('price') and parsed['price'] > 0:
            amount_cents = parsed['price']
            
        from database.requests import create_paid_order_external
        
        success = create_paid_order_external(
            order_id=order_id,
            user_id=user_id,
            tariff_id=tariff_id,
            payment_type='crypto',
            amount_cents=amount_cents,
            amount_stars=amount_stars,
            period_days=period_days
        )
        
        if not success:
             return False, "❌ Ошибка сохранения внешнего заказа.", None
    
    # Delegate to unified logic
    return await process_payment_order(order_id)


def build_crypto_payment_url(
    item_id: str,
    invoice_id: str,
    tariff_external_id: Optional[int] = None,
    price_cents: Optional[int] = None
) -> str:
    """
    Формирует ссылку на криптопроцессинг с нашим invoice.
    
    Формат: https://t.me/Ya_SellerBot?start=item-{item_id}-{ref}-{promo}-{invoice}-{price}
    
    Args:
        item_id: ID товара в Ya.Seller (из настроек)
        invoice_id: Наш уникальный invoice (макс 8 символов)
        tariff_external_id: Номер тарифа (1-9) для фиксации цены
        price_cents: Цена в центах (если нужно переопределить)
        
    Returns:
        URL для перехода в криптопроцессинг
    """
    # Формат: item-{item_id}-{ref_code}-{promo}-{invoice}-{price}
    # Пустые параметры заменяем прочерками
    
    ref_code = ""  # Реффералку не используем
    promo = ""     # Промокод не используем
    
    parts = [
        "item",
        item_id,
        ref_code,
        promo,
        invoice_id
    ]
    
    # Добавляем цену если нужно зафиксировать
    if price_cents:
        parts.append(str(price_cents))
    
    start_param = "-".join(parts)
    
    return f"https://t.me/Ya_SellerBot?start={start_param}"


def extract_item_id_from_url(crypto_item_url: str) -> Optional[str]:
    """
    Извлекает item_id из ссылки на товар в Ya.Seller.
    
    Формат ссылки: https://t.me/Ya_SellerBot?start=item-{item_id}...
    
    Args:
        crypto_item_url: Полная ссылка на товар
        
    Returns:
        item_id или None
    """
    if not crypto_item_url:
        return None
    
    # Ищем start= параметр
    if '?start=' in crypto_item_url:
        start_param = crypto_item_url.split('?start=')[1]
        parts = start_param.split('-')
        if len(parts) >= 2 and parts[0] == 'item':
            return parts[1]
    
    return None


# ============================================================================
# ЮКАССА QR-ОПЛАТА (прямой REST API без Telegram Payments)
# ============================================================================

async def create_yookassa_qr_payment(
    amount_rub: float,
    order_id: str,
    description: str,
    bot_name: str,
    metadata: Optional[Dict[str, Any]] = None,
    return_url: str = "https://t.me",
    save_payment_method: bool = False,
    payment_method_type: str = "sbp",
    amount_cents: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Создаёт платёж в ЮКасса REST API с подтверждением через QR-код.

    Возвращает изображение QR-кода (PNG) по ссылке, которую можно
    отправить пользователю прямо в Telegram как фото.

    Args:
        amount_rub: Сумма в рублях (например, 299.00)
        order_id: Наш внутренний ордер (для metadata)
        description: Описание платежа (показывается в форме оплаты)
        metadata: Дополнительные метаданные (необязательно)

    Returns:
        Словарь с ключами:
            - yookassa_payment_id: ID платежа в системе ЮКасса
            - qr_image_url: URL изображения QR-кода (PNG)
            - qr_url: Ссылка, зашитая в QR (для открытия в браузере)

    Raises:
        ValueError: Если учётные данные не настроены
        aiohttp.ClientError: Если API недоступен
        RuntimeError: Если API вернул ошибку
    """
    shop_id, secret_key = get_yookassa_credentials()
    if not shop_id or not secret_key:
        raise PaymentPreCallError("ЮКасса: не настроены shop_id или secret_key")

    # Заголовок Basic Auth: base64(shop_id:secret_key)
    credentials = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()

    # Ключ идемпотентности — уникальный для этого ордера
    # Один order_id всегда соответствует одному платежу. Стабильный ключ не
    # создаст дубль, если WebApp повторит запрос после сетевого таймаута.
    idempotence_key = f"sbp-{order_id}"

    if payment_method_type not in {"sbp", "bank_card"}:
        raise PaymentPreCallError("Unsupported YooKassa payment method")

    from decimal import Decimal, ROUND_HALF_UP
    if amount_cents is not None:
        exact_amount = (Decimal(int(amount_cents)) / Decimal(100)).quantize(Decimal("0.01"))
    else:
        exact_amount = Decimal(str(amount_rub)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amount_value = f"{exact_amount:.2f}"

    payload = {
        "amount": {
            "value": amount_value,
            "currency": "RUB"
        },
        "capture": True,
        "save_payment_method": bool(save_payment_method),
        "payment_method_data": {
            "type": payment_method_type
        },
        "confirmation": {
            "type": "redirect",
            "return_url": return_url
        },
        "description": description,
        "receipt": {
            "customer": {
                "email": f"user_{order_id}@t.me"
            },
            "items": [
                {
                    "description": description[:128],
                    "quantity": "1.00",
                    "amount": {
                        "value": amount_value,
                        "currency": "RUB"
                    },
                    "vat_code": 1,
                    "payment_mode": "full_prepayment",
                    "payment_subject": "service"
                }
            ]
        },
        "metadata": {
            "order_id": order_id,
            **(metadata or {})
        }
    }

    headers = {
        "Authorization": f"Basic {credentials}",
        "Idempotence-Key": idempotence_key,
        "Content-Type": "application/json"
    }

    # DNS ЮКассы отдаёт несколько A-записей, и один из адресов периодически
    # не отвечает (ConnectionTimeout). Короткий connect-таймаут + ретраи с тем
    # же Idempotence-Key дают быстрый повтор через другой IP без риска дубля платежа.
    data = await _yookassa_post(YOOKASSA_API_URL, payload, headers)
    payment_status = str(data.get('status') or 'pending')
    confirmation = data.get('confirmation') or {}
    qr_url = confirmation.get('confirmation_url', '')

    if not qr_url:
        if payment_status in {'canceled', 'succeeded'}:
            return {
                'yookassa_payment_id': data['id'],
                'qr_image_data': b'',
                'qr_url': '',
                'status': payment_status,
            }
        logger.error(f"ЮКасса API не вернул confirmation_url: {data}")
        raise RuntimeError("ЮКасса API не вернул данные для QR-кода")

    # Генерируем QR-код из строки оплаты через локальную библиотеку qrcode
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(qr_url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    qr_image_data = bio.getvalue()

    logger.info(
        f"ЮКасса QR создан: payment_id={data['id']}, order_id={order_id}, "
        f"amount={amount_rub} RUB"
    )

    return {
        'yookassa_payment_id': data['id'],
        'qr_image_data': qr_image_data,
        'qr_url': qr_url,
        'status': data.get('status', 'pending')
    }


async def create_yookassa_recurring_payment(
    amount_rub: float,
    order_id: str,
    payment_method_id: str,
    description: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Charge a previously saved YooKassa bank card without user confirmation."""
    shop_id, secret_key = get_yookassa_credentials()
    if not shop_id or not secret_key:
        raise ValueError("YooKassa credentials are not configured")
    if not payment_method_id:
        raise ValueError("Saved payment method is required")
    credentials = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()
    payload = {
        "amount": {"value": f"{amount_rub:.2f}", "currency": "RUB"},
        "capture": True,
        "payment_method_id": payment_method_id,
        "description": description[:128],
        "receipt": {
            "customer": {"email": f"user_{order_id}@t.me"},
            "items": [{
                "description": description[:128], "quantity": "1.00",
                "amount": {"value": f"{amount_rub:.2f}", "currency": "RUB"},
                "vat_code": 1, "payment_mode": "full_prepayment", "payment_subject": "service",
            }],
        },
        "metadata": {"order_id": order_id, "source": "recurring", **(metadata or {})},
    }
    return await _yookassa_post(
        YOOKASSA_API_URL,
        payload,
        {
            "Authorization": f"Basic {credentials}",
            "Idempotence-Key": f"recurring-{order_id}",
            "Content-Type": "application/json",
        },
    )


async def check_yookassa_payment_status(yookassa_payment_id: str) -> str:
    """
    Проверяет статус платежа в ЮКасса REST API.

    Args:
        yookassa_payment_id: ID платежа в системе ЮКасса

    Returns:
        Строка статуса: 'pending', 'waiting_for_capture', 'succeeded', 'canceled'

    Raises:
        ValueError: Если учётные данные не настроены
        aiohttp.ClientError: Если API недоступен
        RuntimeError: Если API вернул ошибку
    """
    shop_id, secret_key = get_yookassa_credentials()
    if not shop_id or not secret_key:
        raise ValueError("ЮКасса: не настроены shop_id или secret_key")

    credentials = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()
    headers = {
        "Authorization": f"Basic {credentials}",
        "Content-Type": "application/json"
    }

    url = f"{YOOKASSA_API_URL}/{yookassa_payment_id}"

    data = await _yookassa_get(url, headers)
    status = data.get('status', 'pending')
    logger.debug(f"ЮКасса payment {yookassa_payment_id}: status={status}")
    return status


async def get_yookassa_payment_details(yookassa_payment_id: str) -> Dict[str, Any]:
    """Return the verified payment object including saved payment metadata."""
    shop_id, secret_key = get_yookassa_credentials()
    if not shop_id or not secret_key:
        raise ValueError("ЮKassa: не настроены shop_id или secret_key")
    credentials = base64.b64encode(f"{shop_id}:{secret_key}".encode()).decode()
    return await _yookassa_get(
        f"{YOOKASSA_API_URL}/{yookassa_payment_id}",
        {"Authorization": f"Basic {credentials}", "Content-Type": "application/json"},
    )


def convert_to_rub_cents(amount_raw: int, payment_type: str, usd_rub_rate: int) -> int:
    """
    Конвертировать сырую сумму в копейки рублей.
    
    Args:
        amount_raw: сырая сумма (звёзды/центы USDT/копейки рублей)
        payment_type: тип платежа ('stars', 'crypto', 'cards', 'yookassa_qr')
        usd_rub_rate: курс USD/RUB в копейках
    
    Returns:
        Сумма в копейках рублей
    """
    if payment_type == 'stars':
        usd_cents = int(amount_raw * STAR_TO_USD * 100)
        return usd_cents * usd_rub_rate // 100
    elif payment_type == 'crypto':
        usd_cents = amount_raw
        return usd_cents * usd_rub_rate // 100
    else:
        return amount_raw


def _days_word(n: int) -> str:
    """Русское склонение слова «день» для уведомлений."""
    n = abs(int(n)) % 100
    d = n % 10
    if 10 < n < 20 or d == 0 or d >= 5:
        return 'дней'
    return 'день' if d == 1 else 'дня'


async def grant_bonus_days(user_internal_id: int, days: int) -> bool:
    """
    Продлевает основную подписку пользователя на N бонус-дней и пушит на панель.

    Используется реферальной моделью «5 за вход + 15 обоим за покупку». После обязательного авто-триала
    у пользователя всегда есть ключ, поэтому почти всегда есть что продлевать.

    Returns:
        True — дни применены к ключу; False — ключа нет / ошибка.
    """
    if days <= 0:
        return False
    from database.requests import get_user_by_id, get_user_primary_key
    from bot.services.vpn_api import push_key_to_panel

    user = get_user_by_id(user_internal_id)
    if not user:
        return False
    primary = get_user_primary_key(user['telegram_id'])
    if not primary:
        logger.info("grant_bonus_days: у пользователя %s нет ключа — %s дн. не применены", user_internal_id, days)
        return False

    if not extend_vpn_key(primary['id'], days):
        return False
    try:
        await push_key_to_panel(primary['id'])
    except Exception as e:
        logger.error("grant_bonus_days: ключ %s не запушен на панель: %s", primary['id'], e)
    logger.info("Бонус +%s дн. применён к ключу %s (user %s)", days, primary['id'], user_internal_id)
    return True


async def process_campaign_bonus(user_internal_id: int, kind: str) -> bool:
    """Apply a configured ad-campaign bonus once, with retryable durable state."""
    from database.db_campaigns import finish_campaign_bonus, reserve_campaign_bonus

    grant = reserve_campaign_bonus(user_internal_id, kind)
    if not grant:
        return False
    try:
        applied = await grant_bonus_days(user_internal_id, int(grant["days"]))
        finish_campaign_bonus(user_internal_id, kind, applied, None if applied else "no_active_key")
        return applied
    except Exception as exc:
        finish_campaign_bonus(user_internal_id, kind, False, type(exc).__name__)
        logger.exception("Campaign bonus failed user=%s kind=%s", user_internal_id, kind)
        return False


async def process_referral_reward(
    payer_id: int,
    period_days: int = 0,
    amount_raw: int = 0,
    payment_type: str = ""
) -> None:
    """
    Реф-бонус за ПЕРВУЮ покупку приглашённого друга.

    Начисляет +N дней рефереру И +N дней самому другу, ОДИН раз на друга
    (идемпотентно через grant_referral_bonus_once). Размер — настройка
    referral_purchase_bonus_days (по умолчанию 5). Старое начисление 50₽ на
    баланс убрано.

    Args:
        payer_id: внутренний ID друга, совершившего покупку.
        остальные параметры оставлены для обратной совместимости вызовов.
    """
    if not is_referral_enabled():
        return

    from database.requests import get_user_referrer, grant_referral_bonus_once, get_setting

    referrer_id = get_user_referrer(payer_id)
    if not referrer_id:
        return

    try:
        bonus_days = int(get_setting('referral_purchase_bonus_days', '15'))
    except (TypeError, ValueError):
        bonus_days = 15
    if bonus_days <= 0:
        return

    # Один раз на друга: дальше идём только при первом срабатывании.
    if not grant_referral_bonus_once(referrer_id, payer_id, 'purchase', bonus_days):
        logger.info("Реф-бонус за покупку уже выдавался: реферер %s, друг %s", referrer_id, payer_id)
        return

    await _sync_referral_reward_keys(referrer_id, payer_id)
    await _notify_referral_bonus(referrer_id, payer_id, bonus_days, kind='purchase')


async def process_referral_trial_reward(referee_internal_id: int) -> None:
    """
    Реф-бонус за ПЕРВОЕ ПОДТВЕРЖДЁННОЕ ПОДКЛЮЧЕНИЕ устройства друга.

    Один раз на друга. Размер — настройка referral_trial_bonus_days (по умолч. 5).
    """
    if not is_referral_enabled():
        return

    from database.requests import get_user_referrer, grant_referral_bonus_once, get_setting

    referrer_id = get_user_referrer(referee_internal_id)
    if not referrer_id:
        return

    try:
        bonus_days = int(get_setting('referral_trial_bonus_days', '5'))
    except (TypeError, ValueError):
        bonus_days = 5
    if bonus_days <= 0:
        return

    if not grant_referral_bonus_once(referrer_id, referee_internal_id, 'trial', bonus_days):
        return

    await _sync_referral_reward_keys(referrer_id)
    await _notify_referral_bonus(referrer_id, referee_internal_id, bonus_days, kind='trial')


async def _sync_referral_reward_keys(*user_ids: int) -> None:
    """Publish the already-committed local reward; never extend keys here."""
    from database.requests import get_user_by_id, get_user_primary_key
    from bot.services.vpn_api import push_key_to_panel

    for user_id in user_ids:
        user = get_user_by_id(user_id)
        key = get_user_primary_key(user['telegram_id']) if user else None
        if not key:
            logger.error("Referral key missing after committed reward for user %s", user_id)
            continue
        try:
            if not await push_key_to_panel(key['id']):
                logger.error("Referral key sync returned false for user %s", user_id)
        except Exception:
            logger.exception("Referral key sync failed for user %s", user_id)


async def _notify_referral_bonus(referrer_id: int, friend_id: int, days: int, kind: str) -> None:
    """
    Уведомляет о начислении реферальных бонус-дней.

    kind='trial'    — рефереру: друг запустил бота (+N дней рефереру).
    kind='purchase' — рефереру: друг купил подписку (+N), и самому другу (+N).
    """
    try:
        from aiogram import Bot
        from config import BOT_TOKEN
        from aiogram.types import InlineKeyboardButton
        from aiogram.utils.keyboard import InlineKeyboardBuilder

        referrer = get_user_by_id(referrer_id)
        friend = get_user_by_id(friend_id)
        if not referrer:
            return

        from bot.utils.text import escape_html
        friend_name = escape_html(f"@{friend['username']}") if (friend and friend.get('username')) else "ваш друг"
        word = _days_word(days)

        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="👥 Партнёрская программа", callback_data="referral_system"))
        builder.row(InlineKeyboardButton(text="🏠 На главную", callback_data="start"))

        if kind == 'trial':
            ref_text = (
                f"🎁 <b>+{days} {word} подписки!</b>\n\n"
                f"По вашей ссылке пришёл новый друг ({friend_name}) и активировал VPN.\n"
                f"Мы продлили вашу подписку на {days} {word}. Приглашайте ещё!"
            )
        else:
            ref_text = (
                f"🎉 <b>+{days} {word} подписки!</b>\n\n"
                f"Ваш друг {friend_name} оформил подписку.\n"
                f"Продлили вашу подписку на {days} {word} — спасибо, что приглашаете!"
            )

        from bot.middlewares.parse_mode_fallback import SafeParseSession
        bot = Bot(token=BOT_TOKEN, session=SafeParseSession())
        try:
            await bot.send_message(
                chat_id=referrer['telegram_id'], text=ref_text,
                reply_markup=builder.as_markup(), parse_mode="HTML",
            )
            # Друга благодарим за покупку по приглашению (только на purchase).
            if kind == 'purchase' and friend:
                await bot.send_message(
                    chat_id=friend['telegram_id'],
                    text=(
                        f"🎁 <b>+{days} {word} в подарок!</b>\n\n"
                        f"Вы оформили подписку по приглашению — добавили {days} {word} к вашему сроку."
                    ),
                    parse_mode="HTML",
                )
        finally:
            await bot.session.close()

        logger.info("Уведомление о реф-бонусе (%s, +%s дн.) отправлено рефереру %s", kind, days, referrer['telegram_id'])
    except Exception as e:
        logger.error("Ошибка уведомления о реф-бонусе: %s", e)


def calculate_balance_discount(user_id: int, tariff_price_cents: int) -> tuple[int, int]:
    """
    Рассчитать скидку с баланса. БЕЗ списания!
    
    Args:
        user_id: Внутренний ID пользователя
        tariff_price_cents: Цена тарифа в копейках
    
    Returns:
        Кортеж (remaining_to_pay_cents, to_deduct_cents):
        - remaining_to_pay_cents: сколько нужно оплатить внешним способом
        - to_deduct_cents: сколько будет списано с баланса ПРИ УСПЕШНОЙ оплате
    """
    balance = get_user_balance(user_id)
    
    if balance >= tariff_price_cents:
        return 0, tariff_price_cents
    else:
        return tariff_price_cents - balance, balance


async def complete_payment_flow(
    order_id: str,
    message,
    state,
    telegram_id: int,
    payment_type: str,
    referral_amount: int
) -> None:
    """
    Единый post-payment поток после подтверждения оплаты.
    
    Выполняет:
    1. Обработку ордера (process_payment_order)
    2. Списание баланса (если частичная оплата)
    3. Начисление реферального вознаграждения
    4. Финализацию UI (выдача ключа / показ результата)
    
    Вызывается из:
    - successful_payment_handler (Stars/Cards) — base.py
    - check_yookassa_payment (QR/СБП) — yookassa.py
    
    Args:
        order_id: ID ордера
        message: Сообщение для ответа пользователю
        state: FSM-контекст (для баланса и очистки)
        telegram_id: Telegram ID пользователя
        payment_type: Тип платежа ('stars', 'cards', 'yookassa_qr')
        referral_amount: Сырая сумма для реферального вознаграждения:
            - 'stars': количество звёзд
            - 'cards': копейки рублей
            - 'yookassa_qr': копейки рублей
    """
    from bot.handlers.user.payments.base import finalize_payment_ui
    from bot.keyboards.admin import home_only_kb
    from bot.services.user_locks import user_locks
    
    state_data = await state.get_data()
    balance_to_deduct = state_data.get('balance_to_deduct', 0)
    
    try:
        (success, text, order) = await process_payment_order(order_id)
        
        if success and order:
            user_internal_id = order['user_id']
            days = order.get('period_days') or order.get('duration_days') or 30
            
            # Списание баланса при частичной оплате
            if balance_to_deduct > 0:
                async with user_locks[user_internal_id]:
                    current_balance = get_user_balance(user_internal_id)
                    actual_deduct = min(balance_to_deduct, current_balance)
                    if actual_deduct > 0:
                        deduct_from_balance(user_internal_id, actual_deduct)
                        logger.info(
                            f'Списано {actual_deduct} коп с баланса user '
                            f'{user_internal_id} при частичной оплате ({payment_type})'
                        )
            
            # Очистка FSM данных о балансе
            await state.update_data(balance_to_deduct=0, remaining_cents=0)
            
            # Финализация UI
            await finalize_payment_ui(message, state, text, order, user_id=telegram_id)
        else:
            await message.answer(text, reply_markup=home_only_kb(), parse_mode='HTML')
    
    except Exception as e:
        from bot.errors import TariffNotFoundError
        if isinstance(e, TariffNotFoundError):
            from bot.keyboards.user import support_kb
            support_link = get_setting('support_channel_link', 'https://t.me/ArcVPN_support')
            await message.answer(str(e), reply_markup=support_kb(support_link), parse_mode='HTML')
        else:
            logger.exception(f'Ошибка обработки {payment_type} платежа: {e}')
            await message.answer('❌ Произошла ошибка при обработке платежа.', parse_mode='HTML')
