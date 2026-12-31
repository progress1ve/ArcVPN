from aiogram import Router, F
from aiogram.types import CallbackQuery

from bot.utils.text import escape_html
from bot.utils.user_ui import banner, show_menu

router = Router()

@router.callback_query(F.data == 'buy_key')
async def buy_key_handler(callback: CallbackQuery):
    """Показывает список тарифов для покупки."""
    from database.requests import get_user_primary_key
    from bot.utils.payment_flow_ui import show_tariff_selection_screen

    telegram_id = callback.from_user.id
    primary = get_user_primary_key(telegram_id)
    if primary:
        await callback.answer("У вас уже есть подписка. Выберите срок продления.")
    else:
        await callback.answer()
    await show_tariff_selection_screen(
        callback.message, telegram_id, key_id=primary["id"] if primary else None,
    )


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
    from bot.utils.payment_flow_ui import PRODUCT_NAMES, period_comparison, plan_limits

    selected = tariffs[0]
    name = PRODUCT_NAMES.get(product_code) or str(selected.get("name") or "Тариф").split("·")[0].strip()
    limits = plan_limits(selected)
    if any(plan_limits(plan) != limits for plan in tariffs):
        limits = ""
    text = f"<b>{escape_html(name)}</b>" + (f"\n{limits}" if limits else "")
    comparison = period_comparison(tariffs)
    text += "\n\n" + (comparison.note if comparison else "Выберите срок. Цена указана за весь период.")
    markup = tariff_select_kb(
        tariffs,
        back_callback='buy_key' if key_id is None else f'key_renew:{key_id}',
        is_select_only=True,
        select_callback_prefix='select_tariff' if key_id is None else 'key_renew_tariff',
        select_callback_suffix='' if key_id is None else f':{key_id}',
        savings_percent=comparison.percentages if comparison else None,
    )
    await callback.answer()
    await show_menu(
        callback.message, text, markup, photo=banner("tariffs", text),
        inline_from=-2, table=comparison.table if comparison else (),
    )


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
