from aiogram import Router, F
from aiogram.types import CallbackQuery

from bot.utils.text import escape_html, safe_edit_or_send
from bot.utils.user_ui import banner

router = Router()

@router.callback_query(F.data == 'buy_key')
async def buy_key_handler(callback: CallbackQuery):
    """Показывает список тарифов для покупки."""
    from database.requests import get_all_tariffs, get_user_primary_key
    from bot.utils.payment_flow_ui import tariff_product_keyboard, build_tariff_catalog_text
    from bot.keyboards.admin import home_only_kb

    telegram_id = callback.from_user.id

    # Модель «одна подписка»: если у пользователя уже есть ключ — не покупаем
    # новый, а ведём на продление существующего.
    primary = get_user_primary_key(telegram_id)
    if primary:
        from bot.utils.payment_flow_ui import show_tariff_selection_screen
        await callback.answer('У вас уже есть подписка. Выберите срок продления.')
        await show_tariff_selection_screen(callback.message, telegram_id, key_id=primary['id'])
        return

    # Получаем список активных тарифов
    tariffs = get_all_tariffs(include_hidden=False)
    
    if not tariffs:
        await safe_edit_or_send(
            callback.message,
            'Сейчас нет доступных тарифов. Попробуйте позже.',
            reply_markup=home_only_kb()
        )
        await callback.answer()
        return
    
    text = build_tariff_catalog_text(tariffs)
    
    await safe_edit_or_send(
        callback.message,
        text,
        photo=banner("tariffs", text),
        reply_markup=tariff_product_keyboard(tariffs)
    )
    await callback.answer()


@router.callback_query(F.data.startswith('select_product:'))
async def select_product_handler(callback: CallbackQuery):
    """Step two: show periods only for the selected product family."""
    from database.requests import get_all_tariffs
    from bot.keyboards.user import tariff_select_kb

    _, product_code, target = callback.data.split(':', 2)
    tariffs = [item for item in get_all_tariffs(include_hidden=False) if item.get('product_code') == product_code]
    if not tariffs:
        await callback.answer('Тариф временно недоступен', show_alert=True)
        return
    key_id = int(target) if target.isdigit() else None
    from bot.utils.payment_flow_ui import PRODUCT_NAMES, plan_limits

    selected = tariffs[0]
    name = PRODUCT_NAMES.get(product_code) or str(selected.get("name") or "Тариф").split("·")[0].strip()
    limits = plan_limits(selected)
    if any(plan_limits(plan) != limits for plan in tariffs):
        limits = ""
    text = f"<b>{escape_html(name)}</b>" + (f"\n{limits}" if limits else "")
    text += "\n\nВыберите срок. Цена указана за весь период."
    markup = tariff_select_kb(
        tariffs,
        back_callback='buy_key' if key_id is None else f'key_renew:{key_id}',
        is_select_only=True,
        select_callback_prefix='select_tariff' if key_id is None else 'key_renew_tariff',
        select_callback_suffix='' if key_id is None else f':{key_id}',
    )
    await safe_edit_or_send(callback.message, text, photo=banner("tariffs", text), reply_markup=markup)
    await callback.answer()


@router.callback_query(F.data.startswith('select_tariff:'))
async def select_tariff_handler(callback: CallbackQuery):
    """Показывает способы оплаты для выбранного тарифа (единый экран)."""
    from bot.utils.payment_flow_ui import show_payment_method_selection_screen, show_tariff_selection_screen
    from bot.utils.message_editor import get_message_data
    from database.requests import get_user_primary_key

    tariff_id = int(callback.data.split(':')[1])
    telegram_id = callback.from_user.id

    # Гард модели «одна подписка»: если ключ уже есть — это должно быть продление.
    primary = get_user_primary_key(telegram_id)
    if primary:
        await callback.answer('У вас уже есть подписка. Выберите срок продления.')
        await show_tariff_selection_screen(callback.message, telegram_id, key_id=primary['id'])
        return

    # Кастомный текст экрана оплаты грузим здесь и передаём как intro:
    intro = (get_message_data('payment_select_text', '').get('text', '') or '').strip() or None

    await show_payment_method_selection_screen(
        callback.message,
        telegram_id,
        tariff_id,
        intro_text=intro,
    )
    await callback.answer()
