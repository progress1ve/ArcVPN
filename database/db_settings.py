import os
import sqlite3
import logging
import secrets
import string
import datetime
from typing import Optional, List, Dict, Any, Tuple
from .connection import get_db

logger = logging.getLogger(__name__)

__all__ = [
    'get_setting',
    'set_setting',
    'delete_setting',
    'is_crypto_enabled',
    'is_stars_enabled',
    'is_crypto_configured',
    'get_crypto_integration_mode',
    'set_crypto_integration_mode',
    'is_cards_enabled',
    'is_cards_configured',
    'is_yookassa_qr_enabled',
    'is_yookassa_qr_configured',
    'get_yookassa_credentials',
    'get_heleket_credentials',
    'is_heleket_configured',
    'get_heleket_api_url',
    'get_cryptobot_token',
    'is_cryptobot_configured',
    'get_cryptobot_api_url',
    'is_trial_enabled',
    'get_trial_tariff_id',
    'get_trial_days',
    'set_trial_days',
    'get_trial_traffic_gb',
    'set_trial_traffic_gb',
    'is_demo_payment_enabled',
    'get_cdn_traffic_limit_gb',
    'set_cdn_traffic_limit_gb',
]

def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """
    Получает значение настройки.
    
    Args:
        key: Ключ настройки
        default: Значение по умолчанию
        
    Returns:
        Значение настройки или default
    """
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT value FROM settings WHERE key = ?",
            (key,)
        )
        row = cursor.fetchone()
        return row['value'] if row else default

def set_setting(key: str, value: str) -> None:
    """
    Устанавливает значение настройки.
    
    Args:
        key: Ключ настройки
        value: Значение настройки
    """
    with get_db() as conn:
        conn.execute("""
            INSERT INTO settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """, (key, value))
        logger.info(f"Настройка обновлена: {key}")

def delete_setting(key: str) -> bool:
    """
    Удаляет настройку.
    
    Args:
        key: Ключ настройки
        
    Returns:
        True если настройка была удалена
    """
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        return cursor.rowcount > 0

def is_crypto_enabled() -> bool:
    """Проверяет, включены ли крипто-платежи."""
    return get_setting('crypto_enabled', '0') == '1'

def is_stars_enabled() -> bool:
    """Проверяет, включены ли Telegram Stars."""
    return get_setting('stars_enabled', '0') == '1'

def is_crypto_configured() -> bool:
    """
    Проверяет, настроены ли крипто-платежи полностью.
    
    Returns:
        True если крипто включены И есть ссылка на товар (для стандартного режима) или просто включены
    """
    if not is_crypto_enabled():
        return False
    crypto_item_url = get_setting('crypto_item_url')
    return bool(crypto_item_url and crypto_item_url.strip())

def get_crypto_integration_mode() -> str:
    """
    Возвращает текущий режим интеграции с Ya.Seller.
    Возможные значения: 'simple' или 'standard'.
    """
    # Если настройка не задана (миграция почему-то не прошла), то по умолчанию "standard",
    # чтобы не сломать текущим пользователям
    return get_setting('crypto_integration_mode', 'standard')

def set_crypto_integration_mode(mode: str) -> None:
    """
    Устанавливает режим интеграции с Ya.Seller.
    """
    if mode not in ('simple', 'standard'):
        raise ValueError("Invalid crypto integration mode")
    set_setting('crypto_integration_mode', mode)

def is_cards_enabled() -> bool:
    """Проверяет, включена ли оплата картами (ЮКасса)."""
    return get_setting('cards_enabled', '0') == '1'

def is_cards_configured() -> bool:
    """
    Проверяет, настроена ли оплата картами.
    
    Returns:
        True если оплата картами включена И есть provider_token
    """
    if not is_cards_enabled():
        return False
    token = get_setting('cards_provider_token')
    return bool(token and token.strip())

def is_yookassa_qr_enabled() -> bool:
    """Проверяет, включена ли QR-оплата через ЮКассу."""
    return get_setting('yookassa_qr_enabled', '0') == '1'

def is_yookassa_qr_configured() -> bool:
    """
    Проверяет, настроена ли QR-оплата через ЮКассу полностью.

    Returns:
        True если QR включена И есть shop_id и secret_key
    """
    if not is_yookassa_qr_enabled():
        return False
    shop_id = get_setting('yookassa_shop_id', '')
    secret_key = get_setting('yookassa_secret_key', '')
    return bool(shop_id and shop_id.strip() and secret_key and secret_key.strip())

def get_yookassa_credentials() -> tuple[str, str]:
    """
    Возвращает учётные данные ЮКасса для прямого API.

    Returns:
        Кортеж (shop_id, secret_key)
    """
    shop_id = get_setting('yookassa_shop_id', '')
    secret_key = get_setting('yookassa_secret_key', '')
    return shop_id, secret_key


def _resolve_secret_setting(setting_key: str, env_key: str) -> str:
    value = (get_setting(setting_key, '') or '').strip()
    if value:
        return value
    env_value = (os.getenv(env_key, '') or '').strip()
    if env_value:
        return env_value
    try:
        import config
        return str(getattr(config, env_key, '') or '').strip()
    except Exception:
        return ''


def get_heleket_credentials() -> tuple[str, str]:
    """Возвращает учётные данные Heleket: (merchant_id, api_key)."""
    merchant_id = _resolve_secret_setting('heleket_merchant_id', 'HELEKET_MERCHANT_ID')
    api_key = _resolve_secret_setting('heleket_api_key', 'HELEKET_API_KEY')
    return merchant_id, api_key


def is_heleket_configured() -> bool:
    """Проверяет, включена и настроена ли криптооплата через Heleket."""
    if get_setting('heleket_enabled', '1') == '0':
        return False
    merchant_id, api_key = get_heleket_credentials()
    return bool(merchant_id and api_key)


def get_heleket_api_url() -> str:
    """Базовый URL Heleket API v1."""
    return _resolve_secret_setting('heleket_api_url', 'HELEKET_API_URL') or 'https://api.heleket.com/v1'


def get_cryptobot_token() -> str:
    """Возвращает API-токен CryptoBot (Crypto Pay API)."""
    return _resolve_secret_setting('cryptobot_api_token', 'CRYPTOBOT_API_TOKEN')


def is_cryptobot_configured() -> bool:
    """Проверяет, включена и настроена ли оплата через CryptoBot."""
    if get_setting('cryptobot_enabled', '1') == '0':
        return False
    return bool(get_cryptobot_token())


def get_cryptobot_api_url() -> str:
    """Базовый URL Crypto Pay API (@CryptoBot)."""
    return _resolve_secret_setting('cryptobot_api_url', 'CRYPTOBOT_API_URL') or 'https://pay.crypt.bot/api'

def is_trial_enabled() -> bool:
    """Включена ли функция пробной подписки."""
    return get_setting('trial_enabled', '1') == '1'

def get_trial_tariff_id() -> Optional[int]:
    """
    Возвращает ID тарифа для пробной подписки.
    УСТАРЕЛО: Используется для обратной совместимости.
    
    Returns:
        ID тарифа или None если тариф не задан
    """
    val = get_setting('trial_tariff_id', '')
    return int(val) if val and val.isdigit() else None

def get_trial_days() -> int:
    """
    Возвращает количество дней пробного периода.
    
    Returns:
        Количество дней (по умолчанию 25)
    """
    val = get_setting('trial_days', '25')
    return int(val) if val and val.isdigit() else 25

def set_trial_days(days: int) -> bool:
    """
    Устанавливает количество дней пробного периода.
    
    Args:
        days: Количество дней
        
    Returns:
        True если успешно
    """
    return set_setting('trial_days', str(days)) is not None

def get_trial_traffic_gb() -> int:
    """
    Возвращает количество гигабайт трафика для пробного периода.
    
    Returns:
        Количество гигабайт (по умолчанию 10, 0 = безлимит)
    """
    val = get_setting('trial_traffic_gb', '10')
    return int(val) if val and val.isdigit() else 10

def set_trial_traffic_gb(gb: int) -> bool:
    """
    Устанавливает количество гигабайт трафика для пробного периода.
    
    Args:
        gb: Количество гигабайт (0 = безлимит)
        
    Returns:
        True если успешно
    """
    return set_setting('trial_traffic_gb', str(gb)) is not None

def is_demo_payment_enabled() -> bool:
    """Включена ли демонстрационная оплата РФ картой."""
    return get_setting('demo_payment_enabled', '0') == '1'

def get_cdn_traffic_limit_gb() -> int:
    """Возвращает лимит трафика для CDN-обхода БС в ГБ (0 = безлимит)."""
    val = get_setting('cdn_traffic_limit_gb', '10')
    return int(val) if val and val.isdigit() else 10

def set_cdn_traffic_limit_gb(gb: int) -> bool:
    """Устанавливает лимит трафика для CDN-обхода БС в ГБ."""
    return set_setting('cdn_traffic_limit_gb', str(gb)) is not None
