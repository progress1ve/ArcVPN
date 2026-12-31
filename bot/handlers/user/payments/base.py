import logging
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, PreCheckoutQuery, LabeledPrice, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from bot.utils.text import safe_edit_or_send
from bot.utils.payment_flow_ui import rubles
from config import ADMIN_IDS

logger = logging.getLogger(__name__)
router = Router()


@router.callback_query(F.data.startswith('payment_recurring:'))
async def toggle_payment_recurring(callback: CallbackQuery):
    """Toggle explicit recurring consent on the prepared payment order."""
    from database.requests import get_setting, set_order_auto_renew
    from bot.utils.payment_flow_ui import show_payment_method_selection_screen

    parts = callback.data.split(':')
    if len(parts) != 5:
        await callback.answer('Не удалось обновить настройку', show_alert=True)
        return
    _, order_id, enabled_raw, key_id_raw, tariff_id_raw = parts
    enabled = enabled_raw == '1'
    if enabled and get_setting('yookassa_recurring_enabled', '0') != '1':
        await callback.answer(
            'Автопродление пока недоступно. Выберите разовый платёж.',
            show_alert=True,
        )
        return
    if not set_order_auto_renew(order_id, enabled):
        await callback.answer('Заказ уже завершён или не найден', show_alert=True)
        return
    key_id = int(key_id_raw) or None
    tariff_id = int(tariff_id_raw)
    await show_payment_method_selection_screen(
        callback.message,
        callback.from_user.id,
        tariff_id,
        key_id=key_id,
        order_id=order_id,
    )
    await callback.answer('Автопродление включено' if enabled else 'Автопродление отключено')


@router.callback_query(F.data.startswith('payment_return:'))
async def return_to_payment_methods(callback: CallbackQuery):
    """Return from provider QR to the modern payment-method screen."""
    from bot.utils.payment_flow_ui import show_payment_method_selection_screen

    parts = callback.data.split(':')
    if len(parts) != 4:
        await callback.answer('Не удалось вернуться к оплате', show_alert=True)
        return
    _, key_id_raw, tariff_id_raw, order_id = parts
    await show_payment_method_selection_screen(
        callback.message,
        callback.from_user.id,
        int(tariff_id_raw),
        key_id=int(key_id_raw) or None,
        order_id=order_id,
    )
    await callback.answer()

def _format_price_compact(cents: int) -> str:
    """Форматирование цены в компактном виде."""
    return rubles(cents / 100)


def _is_cards_via_yookassa_direct() -> bool:
    """
    Проверяет, используется ли оплата картами через ЮKassa напрямую (webhook).
    
    Returns:
        True если карты через ЮKassa напрямую (минимум 1₽),
        False если через Telegram Payments API (минимум ~100₽)
    """
    from database.requests import get_setting
    return get_setting('cards_via_yookassa_direct', '0') == '1'

@router.pre_checkout_query()
async def pre_checkout_handler(pre_checkout: PreCheckoutQuery):
    """Подтверждение pre-checkout для Telegram Stars."""
    await pre_checkout.answer(ok=True)

@router.message(F.successful_payment)
async def successful_payment_handler(message: Message, state: FSMContext):
    """
    Обработка успешной оплаты Stars или Cards.
    
    Делегирует общую post-payment логику в complete_payment_flow().
    """
    from bot.services.billing import complete_payment_flow, apply_paid_order
    from database.requests import find_order_by_order_id, get_user_balance
    
    payment = message.successful_payment
    payload = payment.invoice_payload
    currency = payment.currency
    payment_type = 'stars' if currency == 'XTR' else 'cards'
    logger.info(f'Успешная оплата {payment_type}: {payload}, charge_id={payment.telegram_payment_charge_id}')
    
    if payload.startswith('renew:'):
        order_id = payload.split(':')[1]
    elif payload.startswith('vpn_key:'):
        order_id = payload.split(':')[1]
    else:
        order_id = payload
    
    # Проверяем, это пополнение баланса или покупка подписки
    order = find_order_by_order_id(order_id)
    
    if order and order.get('tariff_id') is None and order.get('vpn_key_id') is None:
        # Это пополнение баланса (tariff_id=None и vpn_key_id=None)
        logger.info(f"Обработка пополнения баланса: order_id={order_id}")
        success, _, updated_order = await apply_paid_order(order_id)
        if not success or not updated_order:
            await message.answer(
                "Оплату получили, но баланс пока не обновился. Напишите в поддержку. Повторно платить не нужно.",
                parse_mode="HTML"
            )
            return

        user_internal_id = updated_order['user_id']
        amount_cents = updated_order.get('amount_cents', 0)
        new_balance = get_user_balance(user_internal_id)
        
        from aiogram.types import InlineKeyboardButton
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="Мой баланс", callback_data="referral_system"))
        builder.row(InlineKeyboardButton(text="🏠 На главную", callback_data="start"))
        
        await message.answer(
            f"<b>Баланс пополнен</b>\n\n"
            f"<b>Зачислено:</b> {_format_price_compact(amount_cents)}\n"
            f"<b>Ваш баланс:</b> {_format_price_compact(new_balance)}",
            reply_markup=builder.as_markup(),
            parse_mode="HTML"
        )
        
        await state.clear()
    else:
        # Обычная покупка подписки
        await complete_payment_flow(
            order_id=order_id,
            message=message,
            state=state,
            telegram_id=message.from_user.id,
            payment_type=payment_type,
            referral_amount=payment.total_amount
        )

async def finalize_payment_ui(message: Message, state: FSMContext, text: str, order: dict, user_id: int):
    """
    Завершает UI после успешной оплаты.
    Показывает сообщение и либо перекидывает на настройку (draft), либо на главную.
    """
    if order.get("fulfillment_status") == "manual_review":
        from bot.utils.user_ui import button, keyboard

        detail = "Поддержка проверит активацию."
        if order.get("fulfillment_error") == "main updated but LTE entitlement sync failed":
            detail = "Подписка продлена. Поддержка проверит доступ к LTE."
        elif order.get("fulfillment_error") == "trial eligibility changed after checkout":
            detail = "Текущая подписка сохранена. Поддержка проверит пробный период."
        await safe_edit_or_send(
            message,
            f"<b>Оплату получили</b>\n\n{detail} Повторно платить не нужно.",
            reply_markup=keyboard([button("❓ Помощь", "bot_help")], [button("🏠 На главную", "start")]),
            force_new=True,
        )
        return

    # Legacy billing responses also reach other channels. Keep chat copy local.
    text = text.removeprefix("✅ ")
    if text == "Оплата прошла успешно!":
        text = "<b>Оплата подтверждена</b>"
    elif text.startswith("Оплата прошла успешно!\n\nВаш ключ продлён"):
        text = text.replace("Оплата прошла успешно!\n\nВаш ключ", "<b>Оплата подтверждена</b>\n\nСрок подписки")
    elif text.startswith("Докупка активирована: "):
        text = text.replace("Докупка активирована: ", "Добавлено · ", 1)

    from database.requests import get_key_details_for_user
    import logging
    logger = logging.getLogger(__name__)
    from bot.handlers.user.payments.keys_config import start_new_key_config
    key_id = order.get('vpn_key_id')
    logger.info(f"finalize_payment_ui: Order={order.get('order_id')}, Key={key_id}, User={user_id}")
    is_draft = False
    if key_id:
        key = get_key_details_for_user(key_id, user_id)
        if key:
            logger.info(f"Key details found: ID={key['id']}, ServerID={key.get('server_id')}")
            if not key.get('server_id'):
                is_draft = True
        else:
            logger.warning(f'Key {key_id} not found for user {user_id} via details check!')
    else:
        logger.info('No key_id in order object.')
    logger.info(f'Result: is_draft={is_draft}')
    if is_draft:
        await safe_edit_or_send(message, text, force_new=True)
        await start_new_key_config(message, state, order['order_id'], key_id)
    else:
        from bot.handlers.user.keys import show_key_details
        await show_key_details(telegram_id=user_id, key_id=key_id, message=message, is_callback=False, prepend_text=text)

@router.callback_query(F.data.startswith('renew_invoice_cancel:'))
async def renew_invoice_cancel_handler(callback: CallbackQuery):
    """Отмена инвойса и возврат к выбору способа оплаты."""
    from bot.keyboards.user import renew_payment_method_kb
    from database.requests import (
        get_key_details_for_user, is_crypto_configured, is_stars_enabled, is_cards_enabled,
        get_user_internal_id, prepare_payment_order, get_setting, is_yookassa_qr_configured,
        is_heleket_configured, is_cryptobot_configured,
        get_crypto_integration_mode, is_referral_enabled, get_referral_reward_type,
        get_user_balance, is_demo_payment_enabled,
    )
    from bot.services.billing import build_crypto_payment_url, extract_item_id_from_url
    parts = callback.data.split(':')
    key_id = int(parts[1])
    tariff_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
    order_id = parts[3] if len(parts) > 3 else None
    telegram_id = callback.from_user.id

    key = get_key_details_for_user(key_id, telegram_id)
    if not key:
        await callback.answer('Подписка не найдена', show_alert=True)
        return

    # Если тариф известен — рисуем тот же единый экран способов оплаты,
    # что и обычный renew flow (сохраняем order_id и скидку).
    if tariff_id:
        from bot.utils.payment_flow_ui import show_payment_method_selection_screen
        await show_payment_method_selection_screen(
            callback.message,
            telegram_id,
            tariff_id,
            key_id=key_id,
            order_id=order_id,
        )
        await callback.answer()
        return

    crypto_configured = is_crypto_configured()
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
        and (not stars_enabled)
        and (not cards_enabled)
        and (not yookassa_qr_enabled)
        and (not demo_enabled)
    ):
        await safe_edit_or_send(callback.message, 'Способы оплаты временно недоступны.', force_new=True)
        return

    crypto_url = None
    crypto_mode = get_crypto_integration_mode()
    user_id = get_user_internal_id(telegram_id)
    if crypto_configured and user_id:
        if tariff_id:
            prepared_order = prepare_payment_order(
                user_id=user_id,
                tariff_id=tariff_id,
                payment_type='crypto',
                vpn_key_id=key_id,
                order_id=order_id,
            )
            order_id = prepared_order['order_id']
            if crypto_mode == 'standard':
                item_url = get_setting('crypto_item_url')
                item_id = extract_item_id_from_url(item_url)
                if item_id:
                    crypto_url = build_crypto_payment_url(item_id=item_id, invoice_id=order_id, tariff_external_id=None, price_cents=None)
                    
    # Баланс выведен из обращения (рефералка теперь начисляет дни, не баланс).
    show_balance_button = False

    await safe_edit_or_send(
        callback.message,
        f"<b>Продление подписки</b>\n\n<b>{escape_html(key['display_name'])}</b>\n\nВыберите способ оплаты:",
        reply_markup=renew_payment_method_kb(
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
            heleket_enabled=heleket_enabled,
            cryptobot_enabled=cryptobot_enabled,
        ),
        force_new=True
    )
    await callback.answer()
