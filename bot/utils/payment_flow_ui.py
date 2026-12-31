from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Dict, Any, NamedTuple

from aiogram.types import FSInputFile
from aiogram.types import InlineKeyboardButton, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.keyboards.admin_misc import home_button
from bot.utils.text import escape_html, safe_edit_or_send
from bot.utils.user_ui import banner, show_menu


def payment_cover(text: str) -> Optional[FSInputFile]:
    """Use the current ArcVPN cover where the message fits a Telegram caption."""
    return banner("payment", text)


def _pluralize_days(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} день"
    if n % 10 in [2, 3, 4] and n % 100 not in [12, 13, 14]:
        return f"{n} дня"
    return f"{n} дней"


PRODUCT_NAMES = {"economy": "Эконом", "standard": "Стандарт", "family": "Семейный"}
PRODUCT_ICONS = {"economy": "🌱", "standard": "⭐", "family": "👪"}


def rubles(value) -> str:
    """Format the supplied amount without changing the order or currency."""
    return f"{float(value):,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",") + " ₽"


def _count(n: int, forms: tuple[str, str, str]) -> str:
    unit = forms[2]
    if not 11 <= n % 100 <= 14:
        if n % 10 == 1:
            unit = forms[0]
        elif n % 10 in (2, 3, 4):
            unit = forms[1]
    return f"{n} {unit}"


def _months(plan: Dict[str, Any]) -> int:
    days = int(plan.get("duration_days") or 0)
    months = int(plan.get("period_months") or 0)
    if not months and days > 0 and days % 30 == 0:
        months = days // 30
    return months


def period_label(plan: Dict[str, Any]) -> str:
    months = _months(plan)
    if not months:
        days = int(plan.get("duration_days") or 0)
        return _pluralize_days(days) if days else ""
    return _count(months, ("месяц", "месяца", "месяцев"))


class PeriodComparison(NamedTuple):
    note: str
    table: list[tuple[str, str, str]]
    percentages: dict[int, int]


def _monthly_rubles(monthly: Decimal, *, approximate=False) -> str:
    rounded = monthly.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if not rounded:
        return rubles(monthly)
    prefix = "≈" if approximate and monthly != rounded else ""
    return prefix + rubles(rounded)


def period_comparison(tariffs) -> PeriodComparison | None:
    """Compare like-for-like periods using the public one-month price."""
    terms = ("product_code", "group_id", "device_limit", "lte_quota_gb", "lte_cycle_days", "traffic_limit_gb")
    if len({tuple(plan.get(field) for field in terms) for plan in tariffs}) != 1:
        return None

    prices = {}
    for plan in tariffs:
        months = _months(plan)
        amount = Decimal(str(plan.get("price_rub") or 0))
        if months <= 0 or months in prices or not amount.is_finite() or amount <= 0:
            return None
        prices[months] = amount
    if 1 not in prices:
        return None

    rows = [("Срок", "В месяц", "Экономия")]
    percentages = {}
    best_saving = Decimal(0)
    best_term = ""
    for plan in tariffs:
        months = _months(plan)
        amount = prices[months]
        regular = prices[1] * months
        saving = regular - amount
        # Round only the displayed equivalent. The total and saving stay exact.
        per_month = rubles(amount) if months == 1 else _monthly_rubles(amount / months, approximate=True)
        rows.append((f"{months} мес.", per_month, rubles(saving) if saving > 0 else "—"))
        if saving > 0:
            percentages[plan["id"]] = int(saving * 100 // regular)
        if saving > best_saving:
            best_saving = saving
            best_term = "год" if months == 12 else period_label(plan)

    if not best_saving:
        return None
    note = f"💡 За {best_term} на <b>{rubles(best_saving)}</b> дешевле, чем помесячно."
    return PeriodComparison(note, rows, percentages)


def plan_limits(plan: Dict[str, Any]) -> str:
    parts = []
    if plan.get("device_limit") is not None:
        parts.append(_count(int(plan["device_limit"]), ("устройство", "устройства", "устройств")))
    if plan.get("lte_quota_gb") is not None:
        quota = int(plan["lte_quota_gb"])
        parts.append(f"{quota} ГБ LTE" if quota else "без LTE")
    return " · ".join(parts)


def _plans(tariffs):
    by_code = {}
    for plan in tariffs:
        code = str(plan.get("product_code") or "standard")
        by_code.setdefault(code, []).append(plan)
    for code, name in PRODUCT_NAMES.items():
        if code in by_code:
            plans = by_code[code]
            prices = [
                (Decimal(str(plan["price_rub"])) / max(1, _months(plan)), plan)
                for plan in plans if float(plan.get("price_rub") or 0) > 0
            ]
            # The monthly price and both limits must refer to the same period.
            if prices:
                monthly, plan = min(prices, key=lambda pair: pair[0])
                price = f"{_monthly_rubles(monthly)}/мес" if _months(plan) else rubles(monthly)
                yield code, name, plan, f"{name} · от {price}"
            else:
                yield code, name, plans[0], name


def tariff_product_keyboard(tariffs, *, key_id: Optional[int] = None):
    import os
    import config

    builder = InlineKeyboardBuilder()
    suffix = str(key_id) if key_id is not None else "new"
    for code, _, _, label in _plans(tariffs):
        builder.row(InlineKeyboardButton(text=f"{PRODUCT_ICONS[code]} {label}", callback_data=f"select_product:{code}:{suffix}"))
    webapp_url = os.getenv("WEBAPP_URL", config.SUBSCRIPTION_URL).rstrip("/")
    if key_id is not None:
        builder.row(
            InlineKeyboardButton(
                text="📱 Купить места",
                web_app=WebAppInfo(url=f"{webapp_url}/app/?screen=addons&addon=devices"),
            ),
            InlineKeyboardButton(
                text="📶 Купить LTE",
                web_app=WebAppInfo(url=f"{webapp_url}/app/?screen=addons&addon=traffic"),
            ),
        )
    builder.row(
        InlineKeyboardButton(
            text="🛠 Собрать тариф", web_app=WebAppInfo(url=f"{webapp_url}/app?screen=custom-tariff"),
        ),
    )
    builder.row(home_button())
    return builder.as_markup()


def tariff_comparison(tariffs):
    rows = []
    for _, name, plan, _ in _plans(tariffs):
        devices = plan.get("device_limit")
        quota = plan.get("lte_quota_gb")
        lte = "—" if quota is None else (f"{int(quota)} ГБ" if int(quota) else "нет")
        rows.append((name, str(int(devices)) if devices is not None else "—", lte))
    return [("Тариф", "Устройств", "LTE"), *rows] if rows else []


async def show_catalog(message, tariffs, *, key_id=None, heading="Выберите тариф", active=False):
    text = f"<b>{heading}</b>"
    notes = []
    if active:
        notes.append("Оставшиеся дни сохранятся.")
    if tariffs and all(item.get("traffic_limit_gb") == 0 for item in tariffs):
        notes.append("Обычный трафик без ограничений.")
    if notes:
        text += "\n\n" + "\n".join(notes)
    markup = tariff_product_keyboard(tariffs, key_id=key_id)
    table = tariff_comparison(tariffs)
    await show_menu(
        message, text, markup, photo=banner("tariffs", text),
        table=table, inline_from=max(0, len(table) - 1),
    )


def order_summary(tariff: Dict[str, Any], amount: str, discount_rub=0) -> str:
    name = PRODUCT_NAMES.get(tariff.get("product_code"))
    if not name:
        name = str(tariff.get("name") or "Подписка").split("·")[0].strip()
    title = " · ".join(filter(None, (escape_html(name), period_label(tariff))))
    parts = [title, plan_limits(tariff)]
    if discount_rub > 0:
        parts.append(f"Скидка по промокоду −{rubles(discount_rub)}")
    parts.append(f"<b>К оплате {amount}</b>")
    return "\n".join(filter(None, parts))


def _format_payment_context_text(
    tariff: Dict[str, Any],
    key: Optional[Dict[str, Any]] = None,
    discount_rub: int = 0,
    intro_text: Optional[str] = None,
    auto_renew: bool = False,
    recurring_available: bool = False,
    yookassa_qr_enabled: bool = True,
    heleket_enabled: bool = False,
    cryptobot_enabled: bool = False,
) -> str:
    if tariff.get("price_rub") and tariff["price_rub"] > 0:
        amount = rubles(max(0, float(tariff["price_rub"]) - discount_rub))
    else:
        amount = "$" + f"{tariff['price_cents'] / 100:g}".replace(".", ",")
    title = "Продление подписки" if key is not None else "Оплата подписки"
    parts = [f"<b>{title}</b>", order_summary(tariff, amount, discount_rub if tariff.get("price_rub") else 0)]
    if intro_text and intro_text.strip():
        parts.append(intro_text.strip())
    if yookassa_qr_enabled:
        parts.append("Для СБП выберите разовую оплату или автопродление на следующем шаге.")
    return "\n\n".join(parts)


def sbp_payment_text(tariff: Dict[str, Any], price_rub, discount_rub, recurring: bool, *, renewal: bool) -> str:
    title = "Продление через СБП" if renewal else "Оплата через СБП"
    mode = "С автопродлением" if recurring else "Разовая оплата"
    return (
        f"<b>{title}</b>\n\n{order_summary(tariff, rubles(price_rub), discount_rub)}\n"
        f"{mode}\n\nПодтвердите оплату в приложении банка."
    )


async def show_trial_discount_catalog(message, telegram_id: int, key_id: int) -> bool:
    from os import getenv

    from config import SUBSCRIPTION_URL
    from database.db_first_purchase_discount import get_first_purchase_discount_offer
    from database.requests import get_user_internal_id

    user_id = get_user_internal_id(telegram_id)
    if not user_id:
        return False
    offer = get_first_purchase_discount_offer(user_id, allow_assign=True, surface="telegram")
    if not offer or not offer.get("early_schedule") or offer.get("vpn_key_id") != key_id:
        return False

    base_url = getenv("WEBAPP_URL", SUBSCRIPTION_URL).rstrip("/")
    keyboard = InlineKeyboardBuilder()
    keyboard.row(InlineKeyboardButton(
        text="🎁 Выбрать тариф со скидкой",
        web_app=WebAppInfo(url=f"{base_url}/app/?screen=tariffs&offer_entry=trial_first_purchase"),
        style="primary",
    ))
    keyboard.row(home_button())
    text = (
        f"<b>Скидка {offer['discount_percent']}% на первую подписку</b>\n\n"
        f"Выберите любой тариф и срок до <b>{offer['expires_at_msk']}</b>. "
        "Оставшиеся дни пробной подписки сохранятся."
    )
    await show_menu(
        message, text, keyboard.as_markup(), photo=payment_cover(text), inline_from=1,
    )
    return True


async def show_tariff_selection_screen(message, telegram_id: int, key_id: Optional[int] = None, order_id: Optional[str] = None) -> bool:
    from bot.keyboards.admin import home_only_kb
    from bot.keyboards.user import back_and_home_kb
    from bot.utils.groups import get_tariffs_for_renewal
    from database.requests import get_all_tariffs, get_key_details_for_user

    if key_id is None:
        tariffs = get_all_tariffs(include_hidden=False)
        if not tariffs:
            await safe_edit_or_send(
                message,
                'Сейчас нет доступных тарифов. Попробуйте позже.',
                reply_markup=home_only_kb()
            )
            return False

        await show_catalog(message, tariffs)
        return True

    key = get_key_details_for_user(key_id, telegram_id)
    if not key:
        return False
    if await show_trial_discount_catalog(message, telegram_id, key_id):
        return True

    tariffs = get_tariffs_for_renewal(key.get('tariff_id', 0))
    if not tariffs:
        await safe_edit_or_send(
            message,
            'Сейчас нет доступных тарифов для продления. Попробуйте позже.',
            reply_markup=back_and_home_kb(back_callback=f'key:{key_id}')
        )
        return False

    heading = "Продление подписки"
    active = False
    if key.get("expires_at"):
        from bot.utils.datetime_utils import utc_to_local
        expires = utc_to_local(datetime.fromisoformat(key["expires_at"]))
        if expires > datetime.now(expires.tzinfo):
            active = True
            heading = f"Подписка до {expires:%d.%m.%Y}"
        else:
            heading = f"Подписка закончилась {expires:%d.%m.%Y}"
    await show_catalog(message, tariffs, key_id=key_id, heading=heading, active=active)
    return True


async def show_payment_method_selection_screen(
    message,
    telegram_id: int,
    tariff_id: int,
    key_id: Optional[int] = None,
    order_id: Optional[str] = None,
    intro_text: Optional[str] = None,
    has_promocode: bool = False,
) -> Optional[Dict[str, Any]]:
    from bot.keyboards.admin import home_only_kb
    from bot.keyboards.user import payment_method_kb, renew_payment_method_kb, back_and_home_kb
    from database.requests import (
        find_order_by_order_id,
        get_key_details_for_user, get_setting, get_tariff_by_id,
        get_user_internal_id, is_cards_enabled,
        is_demo_payment_enabled,
        is_yookassa_qr_configured, is_heleket_configured, is_cryptobot_configured,
        prepare_payment_order,
    )

    tariff = get_tariff_by_id(tariff_id)
    if not tariff:
        return None

    key = None
    if key_id is not None:
        key = get_key_details_for_user(key_id, telegram_id)
        if not key:
            return None

    crypto_configured = False
    crypto_mode = 'disabled'
    stars_enabled = False  # Stars убраны из пользовательского UI ArcVPN.
    cards_enabled = is_cards_enabled()
    yookassa_qr_enabled = is_yookassa_qr_configured()
    heleket_enabled = is_heleket_configured()
    cryptobot_enabled = is_cryptobot_configured()
    demo_enabled = is_demo_payment_enabled()

    if (
        not heleket_enabled
        and not cryptobot_enabled
        and not crypto_configured
        and not stars_enabled
        and not cards_enabled
        and not yookassa_qr_enabled
        and not demo_enabled
    ):
        error_title = 'Продление подписки' if key else 'Оплата'
        back_callback = f'key_renew:{key_id}' if key_id else 'buy_key'
        await safe_edit_or_send(
            message,
            f'<b>{error_title}</b>\n\nСейчас оплатить не получится. Попробуйте позже.',
            reply_markup=back_and_home_kb(back_callback=back_callback) if key else home_only_kb()
        )
        return None

    user_id = get_user_internal_id(telegram_id)
    prepared_order = None
    crypto_url = None

    if user_id:
        reuse_order_id = None
        inherited_promo_id = None
        inherited_discount = 0
        if order_id:
            existing = find_order_by_order_id(order_id)
            if (
                existing
                and int(existing.get("user_id") or 0) == int(user_id)
                and existing.get("status") == "pending"
            ):
                has_provider = bool(
                    (existing.get("yookassa_payment_id") or "").strip()
                    or (existing.get("provider_payment_id") or "").strip()
                )
                if not has_provider:
                    reuse_order_id = order_id
                else:
                    inherited_promo_id = existing.get("promocode_id")
                    inherited_discount = int(existing.get("discount_rub") or 0)
        prepared_order = prepare_payment_order(
            user_id=user_id,
            tariff_id=tariff_id,
            payment_type=None,
            vpn_key_id=key_id,
            order_id=reuse_order_id,
            promocode_id=inherited_promo_id,
            discount_rub=inherited_discount,
        )
        order_id = prepared_order['order_id']

    # Баланс выведен из обращения (рефералка теперь начисляет дни, не баланс).
    show_balance_button = False

    discount_rub = (prepared_order or {}).get('discount_rub', 0) or 0
    auto_renew = bool((prepared_order or {}).get('auto_renew_requested'))
    recurring_available = get_setting('yookassa_recurring_enabled', '0') == '1'
    payment_text = _format_payment_context_text(
        tariff=tariff,
        key=key,
        discount_rub=discount_rub,
        intro_text=intro_text,
        auto_renew=auto_renew,
        recurring_available=recurring_available,
        yookassa_qr_enabled=yookassa_qr_enabled,
        heleket_enabled=heleket_enabled,
        cryptobot_enabled=cryptobot_enabled,
    )

    if key is None:
        kb = payment_method_kb(
            tariff_id=tariff_id,
            crypto_url=crypto_url,
            crypto_mode=crypto_mode,
            crypto_configured=crypto_configured,
            stars_enabled=stars_enabled,
            cards_enabled=cards_enabled,
            yookassa_qr_enabled=yookassa_qr_enabled,
            order_id=order_id,
            show_balance_button=show_balance_button,
            demo_enabled=demo_enabled,
            has_promocode=has_promocode or discount_rub > 0,
            auto_renew=auto_renew,
            recurring_available=recurring_available,
            heleket_enabled=heleket_enabled,
            cryptobot_enabled=cryptobot_enabled,
        )
    else:
        kb = renew_payment_method_kb(
            key_id=key_id,
            tariff_id=tariff_id,
            crypto_url=crypto_url,
            crypto_mode=crypto_mode,
            crypto_configured=crypto_configured,
            stars_enabled=stars_enabled,
            cards_enabled=cards_enabled,
            yookassa_qr_enabled=yookassa_qr_enabled,
            show_balance_button=show_balance_button,
            demo_enabled=demo_enabled,
            order_id=order_id,
            has_promocode=has_promocode or discount_rub > 0,
            auto_renew=auto_renew,
            recurring_available=recurring_available,
            heleket_enabled=heleket_enabled,
            cryptobot_enabled=cryptobot_enabled,
        )

    # Custom introductions may contain arbitrary owner-authored HTML.
    if intro_text and not has_promocode:
        await safe_edit_or_send(message, payment_text, photo=payment_cover(payment_text), reply_markup=kb)
    else:
        await show_menu(
            message, payment_text, kb, photo=payment_cover(payment_text),
            inline_from=-2 if has_promocode or discount_rub > 0 else -3,
        )
    return prepared_order
