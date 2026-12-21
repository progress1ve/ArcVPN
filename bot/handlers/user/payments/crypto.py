"""Telegram bot payment handlers for Heleket (Crypto) and CryptoBot."""
import logging
from typing import Optional

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

import config
from bot.handlers.user.payments.base import finalize_payment_ui
from bot.keyboards.admin import home_only_kb
from bot.keyboards.user import crypto_payment_kb
from bot.services.billing import complete_payment_flow
from bot.services.crypto_payments import (
    create_cryptobot_invoice,
    create_heleket_payment,
    get_crypto_payment_details,
)
from bot.utils.text import escape_html, safe_edit_or_send

logger = logging.getLogger(__name__)

router = Router()

_GATEWAY_TITLES = {
    "heleket": "🪙 <b>Оплата криптовалютой</b>",
    "cryptobot": "💠 <b>Оплата через CryptoBot</b>",
}


def _clean_order_id(raw: Optional[str]) -> Optional[str]:
    val = str(raw or "").strip()
    if not val or val.lower() == "none":
        return None
    return val


def _back_or_home_kb(key_id: Optional[int], tariff_id: Optional[int], order_id: Optional[str]):
    if tariff_id:
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(
            text="← К способам оплаты",
            callback_data=f"payment_return:{key_id or 0}:{tariff_id}:{order_id or ''}",
        ))
        builder.row(InlineKeyboardButton(text="🏠 На главную", callback_data="start"))
        return builder.as_markup()
    return home_only_kb()


async def _create_bot_crypto_payment(
    callback: CallbackQuery,
    *,
    gateway: str,
    tariff_id: int,
    key_id: Optional[int] = None,
    existing_order_id: Optional[str] = None,
) -> None:
    from database.requests import (
        find_order_by_order_id,
        get_key_details_for_user,
        get_tariff_by_id,
        get_user_internal_id,
        is_cryptobot_configured,
        is_heleket_configured,
        prepare_payment_order,
        save_provider_payment_id,
        set_order_auto_renew,
    )

    is_enabled = is_heleket_configured() if gateway == "heleket" else is_cryptobot_configured()
    if not is_enabled:
        await callback.answer("❌ Этот способ оплаты временно недоступен", show_alert=True)
        return

    tariff = get_tariff_by_id(tariff_id)
    if not tariff:
        await callback.answer("❌ Тариф не найден", show_alert=True)
        return

    base_price_rub = float(tariff.get("price_rub") or 0)
    if base_price_rub <= 0:
        await callback.answer("❌ Цена в рублях не задана для этого тарифа", show_alert=True)
        return

    user_id = get_user_internal_id(callback.from_user.id)
    if not user_id:
        await callback.answer("❌ Пользователь не найден", show_alert=True)
        return

    key = None
    if key_id is not None:
        key = get_key_details_for_user(key_id, callback.from_user.id)
        if not key:
            await callback.answer("❌ Подписка не найдена", show_alert=True)
            return

    reuse_order_id = None
    inherited_promo_id = None
    inherited_discount_rub = 0
    candidate_id = _clean_order_id(existing_order_id)
    if candidate_id:
        existing = find_order_by_order_id(candidate_id)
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
                reuse_order_id = candidate_id
            else:
                inherited_promo_id = existing.get("promocode_id")
                inherited_discount_rub = int(existing.get("discount_rub") or 0)

    prepared_order = prepare_payment_order(
        user_id=user_id,
        tariff_id=tariff_id,
        payment_type=gateway,
        vpn_key_id=key_id,
        order_id=reuse_order_id,
        promocode_id=inherited_promo_id,
        discount_rub=inherited_discount_rub,
    )
    order_id = prepared_order["order_id"]
    set_order_auto_renew(order_id, False)

    discount_rub = int(prepared_order.get("discount_rub") or 0)
    amount_cents = int(prepared_order.get("amount_cents") or 0)
    if amount_cents <= 0:
        await callback.answer("❌ Некорректная сумма к оплате", show_alert=True)
        return
    final_price_rub = amount_cents / 100.0

    await safe_edit_or_send(callback.message, "⏳ Создаём счёт...")
    try:
        base_url = config.SUBSCRIPTION_URL.rstrip("/")
        bot_info = await callback.bot.get_me()
        bot_username = getattr(bot_info, "username", None)
        return_url = f"https://t.me/{bot_username}" if bot_username else f"{base_url}/app"
        action_prefix = "Продление" if key else "Подписка"
        description = f"{action_prefix} «{tariff['name']}» ({tariff['duration_days']} дн.)"

        if gateway == "heleket":
            result = await create_heleket_payment(
                amount_cents,
                order_id,
                return_url=return_url,
                callback_url=f"{base_url}/api/payments/heleket/webhook",
            )
        else:
            result = await create_cryptobot_invoice(
                amount_cents,
                order_id,
                description=description,
                return_url=return_url,
                prefer_mini_app=True,
            )

        provider_id = result["provider_payment_id"]
        payment_url = result.get("confirmation_url") or ""
        save_provider_payment_id(order_id, provider_id, payment_url or None)

        if not payment_url:
            await safe_edit_or_send(
                callback.message,
                "❌ Платёжный шлюз не вернул ссылку для оплаты. Попробуйте ещё раз.",
                reply_markup=_back_or_home_kb(key_id, tariff_id, order_id),
            )
            await callback.answer()
            return

        duration_line = (
            f"Продление на {tariff['duration_days']} дней"
            if key
            else f"Срок: {tariff['duration_days']} дней"
        )
        action_verb = "продлится" if key else "активируется"
        if gateway == "cryptobot":
            instructions = (
                "Нажмите кнопку ниже, чтобы оплатить счёт в CryptoBot.\n\n"
                f"<i>Подписка {action_verb} автоматически сразу после оплаты.</i>"
            )
        else:
            instructions = (
                "Нажмите кнопку ниже, выберите монету (USDT, TON, BTC и др.) и сеть для перевода.\n\n"
                f"<i>Подписка {action_verb} автоматически после подтверждения транзакции.</i>"
            )

        if discount_rub > 0:
            price_block = (
                f"<b>{escape_html(tariff['name'])}</b>\n"
                f"💵 Цена: <s>{base_price_rub:g} ₽</s> → <b>{final_price_rub:g} ₽</b>\n"
                f"🎟️ Скидка по промокоду: <b>{discount_rub} ₽</b>"
            )
        else:
            price_block = f"<b>{escape_html(tariff['name'])}</b> · {final_price_rub:g} ₽"

        text = (
            f"{_GATEWAY_TITLES[gateway]}\n\n"
            f"{price_block}\n"
            f"{duration_line}\n\n"
            f"{instructions}"
        )

        await safe_edit_or_send(
            callback.message,
            text,
            reply_markup=crypto_payment_kb(
                order_id=order_id,
                payment_url=payment_url,
                gateway=gateway,
                back_callback=f"payment_return:{key_id or 0}:{tariff_id}:{order_id}",
                amount_rub=final_price_rub,
            ),
        )
    except Exception as exc:
        logger.exception("Ошибка создания криптоплатежа (%s) order=%s: %s", gateway, order_id, exc)
        await safe_edit_or_send(
            callback.message,
            "❌ <b>Не удалось создать счёт</b>\n\n"
            "Платёжный сервис временно недоступен. Попробуйте ещё раз или выберите другой способ оплаты.",
            reply_markup=_back_or_home_kb(key_id, tariff_id, order_id),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("pay_heleket:"))
async def pay_heleket_handler(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) < 2 or not parts[1].isdigit():
        await callback.answer("❌ Неверные параметры оплаты", show_alert=True)
        return
    tariff_id = int(parts[1])
    order_id = parts[2] if len(parts) > 2 else None
    await _create_bot_crypto_payment(
        callback,
        gateway="heleket",
        tariff_id=tariff_id,
        existing_order_id=order_id,
    )


@router.callback_query(F.data.startswith("renew_heleket:"))
async def renew_heleket_handler(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await callback.answer("❌ Неверные параметры продления", show_alert=True)
        return
    key_id = int(parts[1])
    tariff_id = int(parts[2])
    order_id = parts[3] if len(parts) > 3 else None
    await _create_bot_crypto_payment(
        callback,
        gateway="heleket",
        tariff_id=tariff_id,
        key_id=key_id,
        existing_order_id=order_id,
    )


@router.callback_query(F.data.startswith("pay_cbot:"))
async def pay_cryptobot_handler(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) < 2 or not parts[1].isdigit():
        await callback.answer("❌ Неверные параметры оплаты", show_alert=True)
        return
    tariff_id = int(parts[1])
    order_id = parts[2] if len(parts) > 2 else None
    await _create_bot_crypto_payment(
        callback,
        gateway="cryptobot",
        tariff_id=tariff_id,
        existing_order_id=order_id,
    )


@router.callback_query(F.data.startswith("renew_cbot:"))
async def renew_cryptobot_handler(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await callback.answer("❌ Неверные параметры продления", show_alert=True)
        return
    key_id = int(parts[1])
    tariff_id = int(parts[2])
    order_id = parts[3] if len(parts) > 3 else None
    await _create_bot_crypto_payment(
        callback,
        gateway="cryptobot",
        tariff_id=tariff_id,
        key_id=key_id,
        existing_order_id=order_id,
    )


@router.callback_query(F.data.startswith("check_crypto:"))
async def check_crypto_payment(callback: CallbackQuery, state: FSMContext):
    """Verify Heleket or CryptoBot invoice status on user click and fulfill idempotently."""
    from database.requests import (
        find_order_by_order_id,
        get_user_internal_id,
        is_order_already_paid,
        mark_order_terminal_status,
        record_provider_rub_amount,
    )

    order_id = callback.data.split(":", 1)[1].strip()
    user_id = get_user_internal_id(callback.from_user.id)
    order = find_order_by_order_id(order_id)
    if not order or not user_id or int(order.get("user_id") or 0) != int(user_id):
        await callback.answer("❌ Ордер не найден", show_alert=True)
        return

    if is_order_already_paid(order_id) and order.get("fulfillment_status") == "applied":
        await finalize_payment_ui(
            callback.message,
            state,
            "✅ Оплата уже подтверждена.",
            order,
            user_id=callback.from_user.id,
        )
        await callback.answer()
        return

    payment_type = str(order.get("payment_type") or "").strip().lower()
    provider_payment_id = str(order.get("provider_payment_id") or "").strip()
    if payment_type not in {"heleket", "cryptobot"} or not provider_payment_id:
        await callback.answer("⚠️ Нет данных о счёте. Создайте оплату заново.", show_alert=True)
        return

    try:
        details = await get_crypto_payment_details(
            payment_type,
            provider_payment_id,
            order_id=order_id,
            prefer_mini_app=True,
        )
    except Exception as exc:
        logger.warning("Ошибка проверки статуса %s order=%s: %s", payment_type, order_id, exc)
        await callback.answer("❌ Не удалось проверить оплату. Попробуйте чуть позже.", show_alert=True)
        return

    status = str(details.get("status") or "pending")
    if status == "succeeded":
        provider_order_id = str(details.get("order_id") or "").strip()
        if provider_order_id and provider_order_id != order_id:
            logger.warning(
                "Crypto check order_id mismatch: expected=%s provider=%s",
                order_id,
                provider_order_id,
            )
            await callback.answer("⚠️ Не удалось сверить счёт. Обратитесь в поддержку.", show_alert=True)
            return

        expected_cents = int(order.get("amount_cents") or 0)
        paid_cents = details.get("amount_cents")
        currency = details.get("currency")
        if expected_cents > 0 and (paid_cents is None or int(paid_cents) < expected_cents):
            logger.warning(
                "Crypto underpayment on bot check: order=%s expected=%s paid=%s",
                order_id,
                expected_cents,
                paid_cents,
            )
            await callback.answer(
                "⚠️ Оплаченная сумма меньше суммы заказа. Напишите в поддержку.",
                show_alert=True,
            )
            return

        if paid_cents:
            record_provider_rub_amount(order_id, int(paid_cents), currency=currency)

        await callback.answer("✅ Оплата подтверждена!")
        await complete_payment_flow(
            order_id=order_id,
            message=callback.message,
            state=state,
            telegram_id=callback.from_user.id,
            payment_type=payment_type,
            referral_amount=int(paid_cents or expected_cents),
        )
        return

    if status == "waiting_for_capture":
        await callback.answer(
            "⏳ Транзакция получена и ждёт подтверждения в сети. Подписка активируется автоматически.",
            show_alert=True,
        )
        return

    if status in {"canceled", "expired"}:
        mark_order_terminal_status(order_id, status)
        try:
            from database.db_first_purchase_discount import reconcile_canceled_discount_order
            reconcile_canceled_discount_order(order_id)
        except Exception:
            logger.exception("Failed to release discount claim for order=%s", order_id)
        await safe_edit_or_send(
            callback.message,
            "❌ <b>Счёт истёк или отменён</b>\n\n"
            "Выберите способ оплаты заново, чтобы создать новый счёт.",
            reply_markup=_back_or_home_kb(
                order.get("vpn_key_id"),
                order.get("tariff_id"),
                order_id,
            ),
        )
        await callback.answer()
        return

    await callback.answer(
        "⏳ Оплата ещё не поступила. Если вы только что перевели — подождите пару секунд и нажмите снова.",
        show_alert=True,
    )
