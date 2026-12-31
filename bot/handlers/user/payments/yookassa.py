import logging
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, PreCheckoutQuery, LabeledPrice, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from bot.utils.text import escape_html, safe_edit_or_send
from bot.utils.payment_flow_ui import rubles, sbp_payment_text
from bot.utils.user_ui import show_menu
from config import ADMIN_IDS
from bot.handlers.user.payments.base import finalize_payment_ui

logger = logging.getLogger(__name__)

router = Router()


def _can_save_payment_method(order: dict) -> bool:
    """Only request provider-side saving after YooKassa enables recurring payments."""
    from database.requests import get_setting
    setting = 'yookassa_sbp_recurring_enabled' if order.get('payment_type') == 'yookassa_qr' else 'yookassa_recurring_enabled'
    return bool(order.get('auto_renew_requested')) and get_setting(setting, '0') == '1'


@router.callback_query(F.data.startswith('sc:'))
async def sbp_recurring_confirmation(callback: CallbackQuery):
    """Ask for explicit recurring consent immediately before an SBP payment."""
    from aiogram.types import InlineKeyboardButton
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    parts = callback.data.split(':')
    if len(parts) != 4:
        await callback.answer('Не удалось открыть подтверждение оплаты', show_alert=True)
        return
    _, key_id_raw, tariff_id_raw, order_id = parts
    key_id = int(key_id_raw)
    tariff_id = int(tariff_id_raw)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(
        text='С автопродлением',
        callback_data=f'sr:1:{key_id}:{tariff_id}:{order_id}',
        style='primary',
    ))
    builder.row(InlineKeyboardButton(
        text='Оплатить один раз',
        callback_data=f'sr:0:{key_id}:{tariff_id}:{order_id}',
    ))
    builder.row(InlineKeyboardButton(
        text='Назад',
        callback_data=f'payment_return:{key_id}:{tariff_id}:{order_id}',
    ))
    await show_menu(
        callback.message,
        '<b>Как оплатить через СБП?</b>\n\n'
        'При автопродлении следующий платёж спишется перед окончанием подписки. '
        'Отключить автопродление и удалить способ оплаты можно в настройках ArcVPN.\n\n'
        '<blockquote>Нажимая «С автопродлением», вы поручаете ArcVPN выполнять регулярные списания '
        'по выбранному тарифу и соглашаетесь с Пользовательским соглашением.</blockquote>',
        markup=builder.as_markup(), inline_from=-1,
    )
    await callback.answer()


@router.callback_query(F.data.startswith('sr:'))
async def sbp_recurring_choice(callback: CallbackQuery):
    """Persist consent and continue to the existing QR creation flow."""
    from database.requests import get_setting, set_order_auto_renew

    parts = callback.data.split(':')
    if len(parts) != 5:
        await callback.answer('Не удалось продолжить оплату', show_alert=True)
        return
    _, enabled_raw, key_id_raw, tariff_id_raw, order_id = parts
    enabled = enabled_raw == '1'
    if enabled and get_setting('yookassa_sbp_recurring_enabled', '0') != '1':
        await callback.answer(
            'Автопродление сейчас недоступно. Выберите «Оплатить один раз».',
            show_alert=True,
        )
        return
    if not set_order_auto_renew(order_id, enabled):
        await callback.answer('Заказ уже завершён или не найден', show_alert=True)
        return

    key_id = int(key_id_raw)
    tariff_id = int(tariff_id_raw)
    next_data = (
        f'renew_pay_qr:{key_id}:{tariff_id}:{order_id}'
        if key_id else
        f'pay_qr_tariff:{tariff_id}:{order_id}'
    )
    forwarded = callback.model_copy(update={'data': next_data})
    if key_id:
        await renew_qr_create(forwarded)
    else:
        await pay_qr_handler(forwarded)

@router.callback_query(F.data.startswith('pay_cards'))
async def pay_cards_handler(callback: CallbackQuery):
    """Обработчик оплаты картой - создает инвойс напрямую если тариф уже выбран."""
    from aiogram.types import LabeledPrice
    from database.requests import (
        get_tariff_by_id, get_user_internal_id, get_setting, get_all_tariffs,
        prepare_payment_order
    )
    from bot.keyboards.user import tariff_select_kb
    from bot.keyboards.admin import home_only_kb
    from aiogram.exceptions import TelegramBadRequest
    
    # Парсим callback_data
    parts = callback.data.split(':')
    
    # Если формат pay_cards_tariff:tariff_id:order_id - тариф уже выбран
    if len(parts) >= 3 and parts[0] == 'pay_cards_tariff':
        tariff_id = int(parts[1])
        order_id = parts[2] if len(parts) > 2 else None
        
        tariff = get_tariff_by_id(tariff_id)
        if not tariff:
            await callback.answer('Тариф не найден', show_alert=True)
            return
        
        user_id = get_user_internal_id(callback.from_user.id)
        provider_token = get_setting('cards_provider_token', '')
        
        if not provider_token:
            await callback.answer('Оплата картой временно недоступна', show_alert=True)
            return
        
        days = tariff['duration_days']
        
        if not user_id:
            await callback.answer('Не удалось найти ваш профиль. Откройте /start.', show_alert=True)
            return

        prepared_order = prepare_payment_order(
            user_id=user_id,
            tariff_id=tariff_id,
            payment_type='cards',
            order_id=order_id,
        )
        order_id = prepared_order['order_id']
        price_rub = float(tariff.get('price_rub') or 0)
        discount_rub = prepared_order.get('discount_rub', 0) or 0
        if discount_rub > 0:
            price_rub = max(0, price_rub - discount_rub)
            logger.info(f"Применена скидка промокода: {discount_rub} руб, итоговая цена: {price_rub} руб")
        
        price_kopecks = int(round(price_rub * 100))
        
        if price_kopecks <= 0:
            await callback.answer('Для этого тарифа недоступна оплата в рублях.', show_alert=True)
            return
        
        try:
            bot_info = await callback.bot.get_me()
            bot_name = bot_info.first_name
            
            await callback.message.answer_invoice(
                title=bot_name,
                description=f"Оплата тарифа «{tariff['name']}» ({days} дн.).",
                payload=f'vpn_key:{order_id}',
                provider_token=provider_token,
                currency='RUB',
                prices=[LabeledPrice(label=f"Тариф {tariff['name']}", amount=price_kopecks)],
                reply_markup=InlineKeyboardBuilder().row(
                    InlineKeyboardButton(text=f'Оплатить {rubles(price_kopecks / 100)}', pay=True)
                ).row(
                    InlineKeyboardButton(text='К тарифам', callback_data=f'pay_cards:{order_id}')
                ).as_markup()
            )
            
            await callback.message.delete()
            await callback.answer()
            
        except TelegramBadRequest as e:
            if 'CURRENCY_TOTAL_AMOUNT_INVALID' in str(e):
                logger.warning(f"Ошибка платежа (CARDS): сумма меньше лимита. Тариф ID {tariff['id']}, Цена {price_rub} руб.")
                await callback.answer('Сумма меньше минимальной для оплаты картой. Выберите другой способ.', show_alert=True)
                return
            logger.exception('Ошибка при отправке инвойса картой.')
            raise e
    
    else:
        # Старая логика - показываем выбор тарифа (для обратной совместимости)
        order_id = parts[1] if len(parts) > 1 else None
        tariffs = get_all_tariffs(include_hidden=False)
        
        if not tariffs:
            await safe_edit_or_send(
                callback.message,
                '<b>Оплата картой</b>\n\nНет доступных тарифов.\n\nПопробуйте позже.',
                reply_markup=home_only_kb()
            )
            await callback.answer()
            return
        
        await safe_edit_or_send(
            callback.message,
            '<b>Оплата картой</b>\n\nВыберите тариф:',
            reply_markup=tariff_select_kb(tariffs, order_id=order_id, is_cards=True)
        )
        await callback.answer()

@router.callback_query(F.data.startswith('cards_pay:'))
async def pay_cards_invoice(callback: CallbackQuery):
    """Создание инвойса для оплаты Картой (Новый ключ)."""
    from aiogram.types import LabeledPrice
    from database.requests import get_tariff_by_id, get_user_internal_id, get_setting, prepare_payment_order
    parts = callback.data.split(':')
    tariff_id = int(parts[1])
    order_id = parts[2] if len(parts) > 2 else None
    tariff = get_tariff_by_id(tariff_id)
    if not tariff:
        await callback.answer('Тариф не найден', show_alert=True)
        return
    user_id = get_user_internal_id(callback.from_user.id)
    provider_token = get_setting('cards_provider_token', '')
    if not provider_token:
        await callback.answer('Оплата картой временно недоступна', show_alert=True)
        return
    days = tariff['duration_days']
    if not user_id:
        await callback.answer('Не удалось найти ваш профиль. Откройте /start.', show_alert=True)
        return
    prepared_order = prepare_payment_order(
        user_id=user_id,
        tariff_id=tariff_id,
        payment_type='cards',
        order_id=order_id,
    )
    order_id = prepared_order['order_id']
    price_rub = float(tariff.get('price_rub') or 0)
    discount_rub = prepared_order.get('discount_rub', 0) or 0
    if discount_rub > 0:
        price_rub = max(0, price_rub - discount_rub)
    price_kopecks = int(round(price_rub * 100))
    if price_kopecks <= 0:
        await callback.answer('Для этого тарифа недоступна оплата в рублях.', show_alert=True)
        return
    from aiogram.exceptions import TelegramBadRequest
    try:
        bot_info = await callback.bot.get_me()
        bot_name = bot_info.first_name
        await callback.message.answer_invoice(title=bot_name, description=f"Оплата тарифа «{tariff['name']}» ({days} дн.).", payload=f'vpn_key:{order_id}', provider_token=provider_token, currency='RUB', prices=[LabeledPrice(label=f"Тариф {tariff['name']}", amount=price_kopecks)], reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text=f'Оплатить {rubles(price_kopecks / 100)}', pay=True)).row(InlineKeyboardButton(text='К тарифам', callback_data=f'pay_cards:{order_id}')).as_markup())
    except TelegramBadRequest as e:
        if 'CURRENCY_TOTAL_AMOUNT_INVALID' in str(e):
            logger.warning(f"Ошибка платежа (CARDS): Неправильная сумма (меньше лимита ~$1). Тариф: ID {tariff['id']}, Цена {price_rub} руб. Подробности: {e}")
            await callback.answer('Сумма меньше минимальной для оплаты картой. Выберите другой способ.', show_alert=True)
            return
        logger.exception('Ошибка при отправке инвойса картой (новый ключ).')
        raise e
    await callback.message.delete()
    await callback.answer()

@router.callback_query(F.data.startswith('renew_cards_tariff:'))
async def renew_cards_select_tariff(callback: CallbackQuery):
    """Выбор тарифа для продления (Картой)."""
    from database.requests import get_key_details_for_user, get_all_tariffs
    from bot.keyboards.user import renew_tariff_select_kb
    parts = callback.data.split(':')
    key_id = int(parts[1])
    order_id = parts[2] if len(parts) > 2 else None
    telegram_id = callback.from_user.id
    key = get_key_details_for_user(key_id, telegram_id)
    if not key:
        await callback.answer('Подписка не найдена', show_alert=True)
        return
    from bot.utils.groups import get_tariffs_for_renewal
    tariffs = get_tariffs_for_renewal(key.get('tariff_id', 0))
    if not tariffs:
        await callback.answer('Нет доступных тарифов', show_alert=True)
        return
    await safe_edit_or_send(callback.message, f"<b>Оплата картой</b>\n\nПодписка <b>{escape_html(key['display_name'])}</b>\n\nВыберите тариф для продления:", reply_markup=renew_tariff_select_kb(tariffs, key_id, order_id=order_id, is_cards=True))
    await callback.answer()

@router.callback_query(F.data.startswith('renew_pay_cards:'))
async def renew_cards_invoice(callback: CallbackQuery):
    """Инвойс для продления (Картой)."""
    from aiogram.types import LabeledPrice
    from database.requests import get_tariff_by_id, get_user_internal_id, get_key_details_for_user, get_setting, prepare_payment_order
    parts = callback.data.split(':')
    key_id = int(parts[1])
    tariff_id = int(parts[2])
    order_id = parts[3] if len(parts) > 3 else None
    tariff = get_tariff_by_id(tariff_id)
    key = get_key_details_for_user(key_id, callback.from_user.id)
    if not tariff or not key:
        await callback.answer('Тариф или подписка недоступны', show_alert=True)
        return
    user_id = get_user_internal_id(callback.from_user.id)
    provider_token = get_setting('cards_provider_token', '')
    if not provider_token:
        await callback.answer('Оплата картой временно недоступна', show_alert=True)
        return
    if not user_id:
        return
    prepared_order = prepare_payment_order(
        user_id=user_id,
        tariff_id=tariff_id,
        payment_type='cards',
        vpn_key_id=key_id,
        order_id=order_id,
    )
    order_id = prepared_order['order_id']
    price_rub = float(tariff.get('price_rub') or 0)
    discount_rub = prepared_order.get('discount_rub', 0) or 0
    if discount_rub > 0:
        price_rub = max(0, price_rub - discount_rub)
    price_kopecks = int(round(price_rub * 100))
    if price_kopecks <= 0:
        await callback.answer('Для этого тарифа недоступна оплата в рублях.', show_alert=True)
        return
    from aiogram.exceptions import TelegramBadRequest
    try:
        bot_info = await callback.bot.get_me()
        bot_name = bot_info.first_name
        await callback.message.answer_invoice(title=bot_name, description=f"Продление ключа «{key['display_name']}»: {tariff['name']}.", payload=f'renew:{order_id}', provider_token=provider_token, currency='RUB', prices=[LabeledPrice(label=f"Тариф {tariff['name']}", amount=price_kopecks)], reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text=f"Оплатить {rubles(price_kopecks / 100)}", pay=True)).row(InlineKeyboardButton(text='К способам оплаты', callback_data=f'renew_invoice_cancel:{key_id}:{tariff_id}:{order_id}')).as_markup())
    except TelegramBadRequest as e:
        if 'CURRENCY_TOTAL_AMOUNT_INVALID' in str(e):
            logger.warning(f"Ошибка платежа (CARDS_RENEW): Неправильная сумма (меньше лимита ~$1). Тариф: ID {tariff['id']}, Цена {price_rub} руб. Подробности: {e}")
            await callback.answer('Сумма меньше минимальной для оплаты картой. Выберите другой способ.', show_alert=True)
            return
        logger.exception('Ошибка при отправке инвойса картой (продление ключа).')
        raise e
    await callback.message.delete()
    await callback.answer()

@router.callback_query(F.data.startswith('pay_qr'))
async def pay_qr_handler(callback: CallbackQuery):
    """Обработчик QR-оплаты - создает платеж напрямую если тариф уже выбран."""
    from database.requests import (
        get_tariff_by_id, get_user_internal_id, save_yookassa_payment_id,
        get_all_tariffs, prepare_payment_order
    )
    from bot.services.billing import create_yookassa_qr_payment
    from bot.keyboards.user import yookassa_qr_kb, tariff_select_kb
    from bot.keyboards.admin import home_only_kb
    
    # Парсим callback_data
    parts = callback.data.split(':')
    existing_order_id = parts[1] if len(parts) > 1 else None
    
    # Если формат pay_qr_tariff:tariff_id:order_id - тариф уже выбран
    if len(parts) >= 3 and parts[0] == 'pay_qr_tariff':
        tariff_id = int(parts[1])
        order_id = parts[2] if len(parts) > 2 and parts[2] != 'None' else None
        
        tariff = get_tariff_by_id(tariff_id)
        if not tariff:
            await callback.answer('Тариф не найден', show_alert=True)
            return
        
        price_rub = float(tariff.get('price_rub') or 0)
        if price_rub <= 0:
            await callback.answer('Для этого тарифа недоступна оплата в рублях.', show_alert=True)
            return
        
        user_id = get_user_internal_id(callback.from_user.id)
        if not user_id:
            await callback.answer('Не удалось найти ваш профиль. Откройте /start.', show_alert=True)
            return
        
        prepared_order = prepare_payment_order(
            user_id=user_id,
            tariff_id=tariff_id,
            payment_type='yookassa_qr',
            order_id=order_id,
        )
        order_id = prepared_order['order_id']
        discount_rub = prepared_order.get('discount_rub', 0) or 0
        if discount_rub > 0:
            price_rub = max(0, price_rub - discount_rub)
            logger.info(f"Применена скидка промокода: {discount_rub} руб, итоговая цена: {price_rub} руб")
        
        try:
            # Создаем платеж в ЮКассе
            bot_info = await callback.bot.get_me()
            bot_name = bot_info.username
            
            result = await create_yookassa_qr_payment(
                amount_rub=price_rub,
                order_id=order_id,
                description=f"Тариф {tariff['name']}",
                bot_name=bot_name,
                save_payment_method=_can_save_payment_method(prepared_order),
            )
            
            payment_id = result['yookassa_payment_id']
            qr_url = result.get('qr_url', '')
            
            save_yookassa_payment_id(order_id, payment_id)
            
            text = sbp_payment_text(
                tariff, price_rub, discount_rub, _can_save_payment_method(prepared_order), renewal=False,
            )
            await show_menu(
                callback.message,
                text,
                inline_from=-1, markup=yookassa_qr_kb(
                    order_id,
                    back_callback=f'payment_return:0:{tariff_id}:{order_id}',
                    qr_url=qr_url,
                    amount_rub=price_rub,
                ),
            )
            await callback.answer()
            
        except Exception as e:
            logger.exception(f'Ошибка создания QR ЮКасса: {e}')
            await callback.answer('Не удалось создать счёт. Попробуйте позже.', show_alert=True)

    else:
        # Совместимость со старыми сообщениями: сразу открываем новый выбор тарифа.
        from bot.utils.payment_flow_ui import show_tariff_selection_screen
        await show_tariff_selection_screen(
            callback.message,
            callback.from_user.id,
            order_id=existing_order_id,
        )
        await callback.answer()

@router.callback_query(F.data.startswith('qr_pay:'))
async def qr_pay_create(callback: CallbackQuery):
    """Создаёт QR-платёж ЮКасса для нового ключа и отправляет QR-фото."""
    from database.requests import get_tariff_by_id, get_user_internal_id, save_yookassa_payment_id, prepare_payment_order
    from bot.services.billing import create_yookassa_qr_payment
    from bot.keyboards.user import yookassa_qr_kb
    from bot.keyboards.admin import home_only_kb
    parts = callback.data.split(':')
    tariff_id = int(parts[1])
    order_id = parts[2] if len(parts) > 2 else None
    tariff = get_tariff_by_id(tariff_id)
    if not tariff:
        await callback.answer('Тариф не найден', show_alert=True)
        return
    price_rub = float(tariff.get('price_rub') or 0)
    if price_rub <= 0:
        await callback.answer('Для этого тарифа недоступна оплата в рублях.', show_alert=True)
        return
    user_id = get_user_internal_id(callback.from_user.id)
    if not user_id:
        await callback.answer('Пользователь не найден', show_alert=True)
        return
    prepared_order = prepare_payment_order(
        user_id=user_id,
        tariff_id=tariff_id,
        payment_type='yookassa_qr',
        order_id=order_id,
    )
    order_id = prepared_order['order_id']
    discount_rub = prepared_order.get('discount_rub', 0) or 0
    if discount_rub > 0:
        price_rub = max(0, price_rub - discount_rub)
    await safe_edit_or_send(callback.message, 'Готовим счёт…')
    try:
        bot_info = await callback.bot.get_me()
        bot_name = bot_info.username
        description = f"Покупка «{tariff['name']}» — {tariff['duration_days']} дней"
        result = await create_yookassa_qr_payment(
            amount_rub=price_rub,
            order_id=order_id,
            description=description,
            bot_name=bot_name,
            save_payment_method=_can_save_payment_method(prepared_order),
        )
        save_yookassa_payment_id(order_id, result['yookassa_payment_id'])
        qr_url = result.get('qr_url', '')
        if not qr_url:
            await safe_edit_or_send(callback.message, 'Не удалось открыть оплату. Попробуйте позже.', reply_markup=home_only_kb())
            return
        text = sbp_payment_text(
            tariff, price_rub, discount_rub, _can_save_payment_method(prepared_order), renewal=False,
        )
        await show_menu(
            callback.message,
            text,
            inline_from=-1, markup=yookassa_qr_kb(
                order_id,
                back_callback=f'payment_return:0:{tariff_id}:{order_id}',
                qr_url=qr_url,
                amount_rub=price_rub,
            ),
        )
    except Exception as e:
        logger.exception(f'Ошибка создания QR ЮКасса: {e}')
        await safe_edit_or_send(callback.message, 'Не удалось создать счёт. Попробуйте позже.', reply_markup=home_only_kb())
    await callback.answer()


@router.callback_query(F.data.startswith('show_yookassa_qr:'))
async def show_yookassa_qr(callback: CallbackQuery):
    """Show a QR only on demand, primarily for payment from another device."""
    import io
    import qrcode
    from aiogram.types import BufferedInputFile
    from database.requests import find_order_by_order_id, get_user_internal_id
    from bot.services.billing import get_yookassa_payment_details

    order_id = callback.data.split(':', 1)[1]
    order = find_order_by_order_id(order_id)
    user_id = get_user_internal_id(callback.from_user.id)
    if not order or not user_id or int(order.get('user_id') or 0) != int(user_id):
        await callback.answer('Платёж не найден', show_alert=True)
        return
    provider_id = str(order.get('yookassa_payment_id') or '')
    if not provider_id:
        await callback.answer('Платёж ещё не создан', show_alert=True)
        return
    try:
        details = await get_yookassa_payment_details(provider_id)
        qr_url = str((details.get('confirmation') or {}).get('confirmation_url') or '')
        if not qr_url:
            await callback.answer('QR-код уже недоступен', show_alert=True)
            return
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=8,
            border=3,
        )
        qr.add_data(qr_url)
        qr.make(fit=True)
        image = qr.make_image(fill_color='black', back_color='white')
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text='Открыть оплату', url=qr_url))
        builder.row(InlineKeyboardButton(text='Закрыть QR-код', callback_data='close_yookassa_qr'))
        await callback.message.answer_photo(
            BufferedInputFile(buffer.getvalue(), filename='arcvpn-sbp.png'),
            caption=(
                '<b>QR-код для оплаты</b>\n\n'
                'Отсканируйте его банковским приложением на другом устройстве.'
            ),
            reply_markup=builder.as_markup(),
            parse_mode='HTML',
        )
        await callback.answer()
    except Exception:
        logger.exception('Не удалось показать QR для order=%s', order_id)
        await callback.answer('Не удалось загрузить QR-код', show_alert=True)


@router.callback_query(F.data == 'close_yookassa_qr')
async def close_yookassa_qr(callback: CallbackQuery):
    try:
        await callback.message.delete()
    finally:
        await callback.answer()


@router.callback_query(F.data.startswith('check_yookassa_qr:'))
async def check_yookassa_payment(callback: CallbackQuery, state: FSMContext):
    """
    Проверяет статус QR-платежа ЮКасса по нажатию «Я оплатил».
    При успехе — делегирует обработку в complete_payment_flow().
    """
    from database.requests import find_order_by_order_id, is_order_already_paid, update_payment_type
    from bot.services.billing import check_yookassa_payment_status
    from bot.keyboards.admin import home_only_kb
    order_id = callback.data.split(':', 1)[1]
    if is_order_already_paid(order_id):
        order = find_order_by_order_id(order_id)
        if order and order.get('fulfillment_status') == 'applied':
            await finalize_payment_ui(callback.message, state, 'Оплата уже подтверждена.', order, user_id=callback.from_user.id)
            await callback.answer()
            return
    order = find_order_by_order_id(order_id)
    if not order:
        await callback.answer('Заказ не найден', show_alert=True)
        return
    yookassa_payment_id = order.get('yookassa_payment_id')
    if not yookassa_payment_id:
        await callback.answer('Статус платежа пока неизвестен. Если деньги списались, не платите повторно.', show_alert=True)
        return
    await callback.answer('Проверяем платёж…')
    try:
        status = await check_yookassa_payment_status(yookassa_payment_id)
    except Exception as e:
        logger.error(f'Ошибка проверки статуса ЮКасса {yookassa_payment_id}: {e}')
        await safe_edit_or_send(callback.message, 'Статус платежа пока неизвестен. Если деньги списались, не платите повторно.', reply_markup=home_only_kb(), force_new=True)
        return
    if status == 'succeeded':
        update_payment_type(order_id, 'yookassa_qr')
        # Определяем сумму для реферального вознаграждения
        state_data = await state.get_data()
        remaining_cents = state_data.get('remaining_cents', 0)
        if remaining_cents > 0:
            referral_amount = remaining_cents
        else:
            # Обычная QR-оплата без частичной — берём цену тарифа в копейках рублей
            from database.requests import get_tariff_by_id
            _tariff = get_tariff_by_id(order.get('tariff_id'))
            referral_amount = int((_tariff.get('price_rub', 0) or 0) * 100) if _tariff else 0
        logger.info(f"Yookassa QR referral: order={order_id}, referral_amount={referral_amount}")
        # Удаляем QR-фото перед показом результата
        try:
            await callback.message.delete()
        except Exception:
            pass
        from bot.services.billing import complete_payment_flow
        await complete_payment_flow(
            order_id=order_id,
            message=callback.message,
            state=state,
            telegram_id=callback.from_user.id,
            payment_type='yookassa_qr',
            referral_amount=referral_amount
        )
    elif status == 'canceled':
        await safe_edit_or_send(callback.message, '<b>Платёж отменён</b>\n\nЕсли деньги не списались, можно создать новый счёт.', reply_markup=home_only_kb(), force_new=True)
    else:
        await safe_edit_or_send(callback.message, '<b>Ждём подтверждения от банка</b>\n\nЕсли деньги списались, не платите повторно.', force_new=True)

@router.callback_query(F.data.startswith('renew_qr_tariff:'))
async def renew_qr_select_tariff(callback: CallbackQuery):
    """Compatibility route: old QR buttons now open the modern payment screen."""
    from database.requests import find_order_by_order_id, get_key_details_for_user
    from bot.utils.payment_flow_ui import show_payment_method_selection_screen, show_tariff_selection_screen
    parts = callback.data.split(':')
    key_id = int(parts[1])
    order_id = parts[2] if len(parts) > 2 else None
    key = get_key_details_for_user(key_id, callback.from_user.id)
    if not key:
        await callback.answer('Подписка не найдена', show_alert=True)
        return
    order = find_order_by_order_id(order_id) if order_id else None
    if order and order.get('tariff_id'):
        await show_payment_method_selection_screen(
            callback.message,
            callback.from_user.id,
            int(order['tariff_id']),
            key_id=key_id,
            order_id=order_id,
        )
    else:
        await show_tariff_selection_screen(callback.message, callback.from_user.id, key_id=key_id)
    await callback.answer()

@router.callback_query(F.data.startswith('renew_pay_qr:'))
async def renew_qr_create(callback: CallbackQuery):
    """Создаёт QR-платёж ЮКасса для продления ключа."""
    from database.requests import get_tariff_by_id, get_user_internal_id, save_yookassa_payment_id, get_key_details_for_user, prepare_payment_order
    from bot.services.billing import create_yookassa_qr_payment
    from bot.keyboards.user import yookassa_qr_kb
    from bot.keyboards.admin import home_only_kb
    parts = callback.data.split(':')
    key_id = int(parts[1])
    tariff_id = int(parts[2])
    order_id = parts[3] if len(parts) > 3 else None
    tariff = get_tariff_by_id(tariff_id)
    key = get_key_details_for_user(key_id, callback.from_user.id)
    if not tariff or not key:
        await callback.answer('Тариф или подписка недоступны', show_alert=True)
        return
    price_rub = float(tariff.get('price_rub') or 0)
    if price_rub <= 0:
        await callback.answer('Цена в рублях не задана', show_alert=True)
        return
    user_id = get_user_internal_id(callback.from_user.id)
    if not user_id:
        await callback.answer('Пользователь не найден', show_alert=True)
        return
    prepared_order = prepare_payment_order(
        user_id=user_id,
        tariff_id=tariff_id,
        payment_type='yookassa_qr',
        vpn_key_id=key_id,
        order_id=order_id,
    )
    order_id = prepared_order['order_id']
    discount_rub = prepared_order.get('discount_rub', 0) or 0
    if discount_rub > 0:
        price_rub = max(0, price_rub - discount_rub)
    await safe_edit_or_send(callback.message, 'Готовим счёт…')
    try:
        bot_info = await callback.bot.get_me()
        bot_name = bot_info.username
        description = f"Продление Ключа «{key['display_name']}»: «{tariff['name']}» ({tariff['duration_days']} дн.)"
        result = await create_yookassa_qr_payment(
            amount_rub=price_rub,
            order_id=order_id,
            description=description,
            bot_name=bot_name,
            save_payment_method=_can_save_payment_method(prepared_order),
        )
        save_yookassa_payment_id(order_id, result['yookassa_payment_id'])
        qr_url = result.get('qr_url', '')
        if not qr_url:
            await safe_edit_or_send(callback.message, 'Не удалось открыть оплату. Попробуйте позже.', reply_markup=home_only_kb())
            return
        text = sbp_payment_text(
            tariff, price_rub, discount_rub, _can_save_payment_method(prepared_order), renewal=True,
        )
        await show_menu(
            callback.message,
            text,
            inline_from=-1, markup=yookassa_qr_kb(
                order_id,
                back_callback=f'payment_return:{key_id}:{tariff_id}:{order_id}',
                qr_url=qr_url,
                amount_rub=price_rub,
            ),
        )
    except Exception as e:
        logger.exception(f'Ошибка QR ЮКасса (продление): {e}')
        await safe_edit_or_send(callback.message, 'Не удалось создать счёт. Попробуйте позже.', reply_markup=home_only_kb())
    await callback.answer()
