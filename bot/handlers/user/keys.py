import logging
from datetime import datetime

from aiogram import Router, F
from aiogram.types import CallbackQuery, CopyTextButton, InlineKeyboardButton, Message
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import DEFAULT_LIMIT_IP
from database.requests import is_user_banned
from bot.states.user_states import RenameKey, ReplaceKey
from bot.utils.text import escape_html, safe_edit_or_send
from bot.utils.user_ui import app_button, banner, button, lte_line, show_menu, with_lte_balance
from subscription_urls import shared_subscription_url

logger = logging.getLogger(__name__)

router = Router()


def _subscription_urls(sub_id: str) -> tuple[str, str]:
    """Return the shared subscription URL and the HTTPS import bridge."""
    import config

    base = config.SUBSCRIPTION_URL.rstrip("/")
    subscription_url = shared_subscription_url(base, sub_id)
    return subscription_url, f"{base}/import/{sub_id}"


def _traffic_line(primary: dict) -> str:
    from bot.handlers.user.start import _format_bytes

    limit = primary.get("traffic_limit")
    used = primary.get("traffic_used")
    if limit == 0:
        return "Обычный трафик · <b>без ограничений</b>"
    if limit is None or used is None:
        return "Обычный трафик · <b>—</b>"
    remaining = max(0, int(limit) - int(used))
    return f"Остаток трафика · <b>{_format_bytes(remaining)} из {_format_bytes(limit)}</b>"


async def show_my_keys(
    telegram_id: int,
    message,
    is_callback: bool = True,
    prepend_text: str = "",
):
    """Показываем основную подписку без персональной ссылки в тексте."""
    from database.requests import get_user_primary_key, is_traffic_exhausted
    from bot.handlers.user.start import _days_left, _device_line, _expiry_label, _plural_days

    if getattr(getattr(message, "chat", None), "type", "private") != "private":
        await message.answer("Откройте личный чат с ArcVPN и нажмите /start.")
        return
    primary = with_lte_balance(get_user_primary_key(telegram_id), telegram_id)
    builder = InlineKeyboardBuilder()
    text = "<b>Моя подписка</b>\n\n"
    if not primary:
        text += "Подписка ещё не оформлена. Выберите тариф, чтобы подключить VPN."
        builder.row(button("Выбрать тариф", "buy_key", primary=True))
        builder.row(app_button("Личный кабинет"))
    else:
        expiry = primary.get("expires_at")
        date = _expiry_label(expiry)
        exhausted = is_traffic_exhausted(primary)
        active = bool(primary.get("is_active")) and not exhausted
        if not primary.get("is_active"):
            text += f"Срок подписки истёк <b>{date}</b>." if date else "Срок подписки истёк."
            text += "\nПродлите подписку, чтобы снова пользоваться VPN."
        elif exhausted:
            text += "Обычный трафик закончился.\nПродлите подписку, чтобы восстановить доступ."
        else:
            days = _days_left(expiry)
            if days > 1:
                text += f"Ещё <b>{_plural_days(days)}</b> · до {date}"
            else:
                text += f"Активна до <b>{date}</b>" if date else "Подписка активна"

        if primary.get("is_active"):
            text += (
                f"\n\n<blockquote>{_device_line({'telegram_id': telegram_id})}\n"
                f"{_traffic_line(primary)}\n"
                f"{lte_line(primary)}</blockquote>"
            )

        builder.row(button("Продлить подписку", f"key_renew:{primary['id']}", primary=True))
        if active:
            builder.row(button("Подключить VPN", "bot_connect"), button("📱 Устройства", "bot_devices"))
            builder.row(app_button("Пополнить LTE", "addons&addon=traffic"), app_button("Купить места", "addons&addon=devices"))
        else:
            builder.row(app_button("Личный кабинет"))

    builder.row(button("На главную", "start"))
    markup = builder.as_markup()
    if prepend_text:
        # Payment receipts can contain custom HTML outside the card template.
        text = f"{prepend_text}\n\n{text}"
        return await safe_edit_or_send(
            message, text, reply_markup=markup, force_new=not is_callback,
            photo=banner("subscription", text),
        )
    await show_menu(
        message, text, markup=markup, force_new=not is_callback,
        photo=banner("subscription", text), divider_before=len(markup.inline_keyboard) - 1,
    )


@router.callback_query(F.data == 'my_keys')
async def my_keys_handler(callback: CallbackQuery):
    """Карточка текущей подписки."""
    telegram_id = callback.from_user.id
    if is_user_banned(telegram_id):
        await callback.answer("Доступ ограничен", show_alert=True)
        return
    await show_my_keys(telegram_id, callback.message)
    await callback.answer()

async def show_key_details(telegram_id: int, key_id: int, message, is_callback: bool = True, prepend_text: str=''):
    """Совместимость с платёжными сценариями старого интерфейса."""
    await show_my_keys(
        telegram_id,
        message,
        is_callback=is_callback,
        prepend_text=prepend_text,
    )

@router.callback_query(F.data.startswith('key_delete:'))
async def key_delete_handler(callback: CallbackQuery):
    """Удаление истекшей подписки пользователем."""
    key_id = int(callback.data.split(':')[1])
    telegram_id = callback.fromuser.id if hasattr(callback, 'fromuser') else callback.from_user.id
    from database.requests import get_key_details_for_user, delete_vpn_key
    from bot.services.vpn_api import get_client
    import logging
    logger = logging.getLogger(__name__)
    key = get_key_details_for_user(key_id, telegram_id)
    if not key:
        await callback.answer('Подписка не найдена. Откройте «Моя подписка».', show_alert=True)
        return
    if key['is_active']:
        await callback.answer('Активную подписку удалить нельзя.', show_alert=True)
        return
    if key.get('server_id') and key.get('panel_inbound_id') and key.get('client_uuid'):
        try:
            client = await get_client(key['server_id'])
            await client.delete_client(key['panel_inbound_id'], key['client_uuid'])
            logger.info(f"Клиент {key.get('panel_email', 'unknown')} удален с сервера 3X-UI")
        except Exception as e:
            logger.warning(f"Не удалось удалить клиента {key.get('panel_email', 'unknown')} с сервера 3X-UI: {e}")
    success = delete_vpn_key(key_id)
    if success:
        await callback.answer("Подписка удалена.", show_alert=True)
        await show_my_keys(telegram_id, callback.message)
    else:
        await callback.answer('Не удалось удалить подписку. Попробуйте позже.', show_alert=True)

@router.callback_query(F.data.startswith('key:'))
async def key_details_handler(callback: CallbackQuery):
    """Совместимость со старыми сообщениями: сразу открывает новую подписку."""
    await my_keys_handler(callback)


async def _allow_private_import(callback: CallbackQuery) -> bool:
    """Кнопка импорта содержит личную ссылку, в группе её увидят другие."""
    if not callback.message or callback.message.chat.type != "private":
        await callback.answer("Откройте личный чат с ArcVPN для подключения.", show_alert=True)
        return False
    if is_user_banned(callback.from_user.id):
        await callback.answer("Доступ ограничен", show_alert=True)
        return False
    return True

@router.callback_query(F.data.startswith('key_show:'))
async def key_show_handler(callback: CallbackQuery):
    """Показать subscription ссылку (заменяет показ отдельной подписки)."""
    from bot.utils.key_sender import send_subscription_link
    from bot.keyboards.user import back_and_home_kb
    from database.requests import get_user_primary_key

    if not await _allow_private_import(callback):
        return
    telegram_id = callback.from_user.id
    primary = get_user_primary_key(telegram_id)
    if not primary:
        await callback.answer("Подписка не найдена", show_alert=True)
        return
    await send_subscription_link(callback, primary["id"], back_and_home_kb(back_callback="my_keys"))
    await callback.answer()

@router.callback_query(F.data == 'device_instructions')
async def device_instructions_handler(callback: CallbackQuery):
    """Выбор платформы без перехода в личный кабинет."""
    from bot.keyboards.user import device_instructions_kb

    await show_menu(
        callback.message,
        "<b>Настройка VPN</b>\n\nНа каком устройстве вы хотите подключить VPN?",
        markup=device_instructions_kb(), photo=banner("subscription"), divider_before=3,
    )
    await callback.answer()


# Ссылки соответствуют webapp/src/cabinet/screens/ConnectScreen.tsx.
INSTRUCTION_DEVICES = {
    "instruction_apple": {
        "title": "iPhone, iPad и Mac",
        "download_url": "https://apps.apple.com/us/app/happ-proxy-utility/id6504287215",
        "incy_url": "https://apps.apple.com/us/app/incy/id6756943388",
    },
    "instruction_android": {
        "title": "Android",
        "download_url": "https://github.com/Happ-proxy/happ-android/releases/latest/download/Happ.apk",
        "incy_url": "https://play.google.com/store/apps/details?id=llc.itdev.incy",
    },
    "instruction_windows": {
        "title": "Windows",
        "download_url": "https://github.com/Happ-proxy/happ-desktop/releases/latest/download/setup-Happ.x64.exe",
        "incy_url": "https://github.com/INCY-DEV/incy-platforms/releases/latest/download/incy-windows-setup.exe",
    },
    "instruction_linux": {
        "title": "Linux",
        "download_url": "https://happ.info/",
        "incy_url": "https://github.com/INCY-DEV/incy-platforms/releases/latest",
    },
}


async def _import_links(callback: CallbackQuery) -> tuple[str, str] | None:
    """Старые кнопки тоже используют актуальную подписку нажавшего."""
    from database.requests import get_user_primary_key, is_traffic_exhausted

    if not await _allow_private_import(callback):
        return None
    primary = get_user_primary_key(callback.from_user.id)
    if not primary or not primary.get("is_active") or is_traffic_exhausted(primary):
        await show_my_keys(callback.from_user.id, callback.message)
        await callback.answer()
        return None
    if not primary.get("sub_id"):
        await callback.answer(
            "Ссылка пока недоступна. Попробуйте позже или напишите в поддержку.",
            show_alert=True,
        )
        return None
    return _subscription_urls(str(primary["sub_id"]))


def _import_buttons(builder: InlineKeyboardBuilder, import_url: str) -> None:
    builder.row(
        InlineKeyboardButton(text="Добавить в Happ", url=import_url),
        InlineKeyboardButton(text="Добавить в INCY", url=import_url + "?client=incy"),
    )


@router.callback_query(F.data.in_(INSTRUCTION_DEVICES.keys()))
async def instruction_device_handler(callback: CallbackQuery):
    cfg = INSTRUCTION_DEVICES[callback.data]
    links = await _import_links(callback)
    if not links:
        return

    text = (
        f"<b>VPN на {cfg['title']}</b>\n\n"
        "1. Установите Happ или INCY.\n"
        "2. Вернитесь сюда и нажмите «Добавить» для выбранного приложения.\n"
        "3. Подтвердите добавление и включите VPN."
    )
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="Скачать Happ", url=cfg["download_url"]),
        InlineKeyboardButton(text="Скачать INCY", url=cfg["incy_url"]),
    )
    _import_buttons(builder, links[1])
    builder.row(button("Добавить вручную", "show_subscription"))
    builder.row(button("Назад", "device_instructions"), button("На главную", "start"))
    await show_menu(
        callback.message, text, markup=builder.as_markup(), photo=banner("subscription", text),
        divider_before=3,
    )
    await callback.answer()


@router.callback_query(F.data == 'show_subscription')
async def show_subscription_handler(callback: CallbackQuery):
    """Ручной импорт. Полный адрес показываем только по отдельному запросу."""
    links = await _import_links(callback)
    if not links:
        return
    subscription_url, import_url = links
    builder = InlineKeyboardBuilder()
    if len(subscription_url) <= 256:
        copy_button = InlineKeyboardButton(
            text="Скопировать ссылку",
            copy_text=CopyTextButton(text=subscription_url),
            style="primary",
        )
    else:
        copy_button = button("Показать ссылку", "subscription_reveal", primary=True)
    builder.row(copy_button)
    _import_buttons(builder, import_url)
    builder.row(
        InlineKeyboardButton(text="Скачать Happ", url="https://happ.info/"),
        InlineKeyboardButton(text="Скачать INCY", url="https://incy.cc/"),
    )
    builder.row(button("Назад", "bot_connect"), button("На главную", "start"))
    text = (
        "<b>Добавить подписку вручную</b>\n\n"
        "Скопируйте ссылку. В Happ или INCY добавьте подписку из буфера обмена и включите VPN.\n\n"
        "Ссылка даёт доступ к вашей подписке. Не пересылайте её."
    )
    await show_menu(
        callback.message, text, markup=builder.as_markup(), photo=banner("subscription", text),
        divider_before=3,
    )
    await callback.answer()


@router.callback_query(F.data == "subscription_reveal")
async def reveal_subscription_handler(callback: CallbackQuery):
    """Резерв для ссылок длиннее лимита Telegram CopyTextButton."""
    links = await _import_links(callback)
    if not links:
        return

    builder = InlineKeyboardBuilder()
    builder.row(button("Скрыть ссылку", "show_subscription"))
    await show_menu(
        callback.message,
        "<b>Личная ссылка</b>\n\nНажмите на ссылку, чтобы скопировать. Не пересылайте её.\n\n"
        f"<code>{escape_html(links[0])}</code>",
        markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == 'show_cdn_subscription')
async def show_cdn_subscription(callback: CallbackQuery):
    """Old Telegram messages still have the former reserve button."""
    await show_subscription_handler(callback)


@router.callback_query(F.data.startswith('key_renew:'))
async def key_renew_select_tariff(callback: CallbackQuery):
    """Выбор тарифа для продления подписки (единый UI с покупкой)."""
    from bot.utils.payment_flow_ui import show_tariff_selection_screen

    key_id = int(callback.data.split(':')[1])
    telegram_id = callback.from_user.id

    ok = await show_tariff_selection_screen(callback.message, telegram_id, key_id=key_id)
    if not ok:
        await callback.answer('Не удалось загрузить тарифы. Откройте «Моя подписка» и попробуйте снова.', show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data.startswith('key_renew_tariff:'))
async def key_renew_select_payment(callback: CallbackQuery):
    """Выбор способа оплаты после выбора тарифа (единый экран)."""
    from bot.utils.payment_flow_ui import show_payment_method_selection_screen

    parts = callback.data.split(':')
    key_id = int(parts[1])
    tariff_id = int(parts[2])
    telegram_id = callback.from_user.id

    await show_payment_method_selection_screen(
        callback.message,
        telegram_id,
        tariff_id,
        key_id=key_id,
    )
    await callback.answer()

@router.callback_query(F.data.startswith('key_replace:'))
async def key_replace_start_handler(callback: CallbackQuery, state: FSMContext):
    """Начало процедуры замены ключа."""
    from database.requests import get_key_details_for_user, get_active_servers
    from bot.services.vpn_api import get_client
    from bot.keyboards.user import replace_server_list_kb
    from bot.utils.groups import get_servers_for_key
    key_id = int(callback.data.split(':')[1])
    telegram_id = callback.from_user.id
    key = get_key_details_for_user(key_id, telegram_id)
    if not key:
        await callback.answer('Ключ не найден. Откройте «Моя подписка».', show_alert=True)
        return
    if not key['is_active']:
        await callback.answer('Срок подписки истёк. Сначала продлите её.', show_alert=True)
        return
    if key.get('server_active') and key.get('panel_email'):
        try:
            client = await get_client(key['server_id'])
            stats = await client.get_client_stats(key['panel_email'])
            if stats and stats['total'] > 0:
                used = stats['up'] + stats['down']
                percent = used / stats['total']
                if percent > 0.2:
                    await callback.answer('Заменить ключ можно, пока использовано не больше 20% трафика.', show_alert=True)
                    return
            elif stats and stats['total'] == 0:
                pass
        except Exception as e:
            logger.warning(f'Ошибка проверки трафика для замены: {e}')
            pass
    tariff_id = key.get('tariff_id')
    servers = get_servers_for_key(tariff_id) if tariff_id else get_active_servers()
    if not servers:
        await callback.answer('Нет доступных серверов. Попробуйте позже.', show_alert=True)
        return
    await state.set_state(ReplaceKey.users_server)
    await state.update_data(replace_key_id=key_id)
    await safe_edit_or_send(
        callback.message,
        '<b>Замена ключа</b>\n\nВыберите сервер. Можно оставить текущий.\n'
        'Старый ключ перестанет работать. Срок подписки сохранится.',
        reply_markup=replace_server_list_kb(servers, key_id),
    )
    await callback.answer()

@router.callback_query(ReplaceKey.users_server, F.data.startswith('replace_server:'))
async def key_replace_server_handler(callback: CallbackQuery, state: FSMContext):
    """Выбор сервера для замены."""
    from database.requests import get_server_by_id
    from bot.services.vpn_api import get_client, VPNAPIError
    from bot.keyboards.user import replace_inbound_list_kb
    server_id = int(callback.data.split(':')[1])
    server = get_server_by_id(server_id)
    if not server:
        await callback.answer('Сервер не найден', show_alert=True)
        return
    await state.update_data(replace_server_id=server_id)
    try:
        client = await get_client(server_id)
        inbounds = await client.get_inbounds()
        if not inbounds:
            await callback.answer('На этом сервере нет доступных протоколов. Выберите другой сервер.', show_alert=True)
            return
        data = await state.get_data()
        key_id = data.get('replace_key_id')
        await state.set_state(ReplaceKey.users_inbound)
        await safe_edit_or_send(callback.message, f"<b>{escape_html(server['name'])}</b>\n\nВыберите протокол.", reply_markup=replace_inbound_list_kb(inbounds, key_id))
    except VPNAPIError:
        await callback.answer('Сервер недоступен. Выберите другой или попробуйте позже.', show_alert=True)
        return
    await callback.answer()

@router.callback_query(ReplaceKey.users_inbound, F.data.startswith('replace_inbound:'))
async def key_replace_inbound_handler(callback: CallbackQuery, state: FSMContext):
    """Выбор inbound и подтверждение."""
    from database.requests import get_server_by_id, get_key_details_for_user
    from bot.keyboards.user import replace_confirm_kb
    inbound_id = int(callback.data.split(':')[1])
    await state.update_data(replace_inbound_id=inbound_id)
    data = await state.get_data()
    key_id = data.get('replace_key_id')
    server_id = data.get('replace_server_id')
    key = get_key_details_for_user(key_id, callback.from_user.id)
    server = get_server_by_id(server_id)
    await state.set_state(ReplaceKey.confirm)
    await safe_edit_or_send(
        callback.message,
        f"<b>Заменить ключ «{escape_html(key['display_name'])}»?</b>\n\n"
        f"Сервер · <b>{escape_html(server['name'])}</b>\n\n"
        "Старый ключ удалится. Настройки в приложении нужно будет обновить.",
        reply_markup=replace_confirm_kb(key_id),
    )
    await callback.answer()

@router.callback_query(ReplaceKey.confirm, F.data == 'replace_confirm')
async def key_replace_execute(callback: CallbackQuery, state: FSMContext):
    """Выполнение замены ключа."""
    from database.requests import get_key_details_for_user, get_server_by_id, update_vpn_key_connection
    from bot.services.vpn_api import get_client, VPNAPIError
    from bot.handlers.admin.users_keys import generate_unique_email
    if not await _allow_private_import(callback):
        return
    data = await state.get_data()
    key_id = data.get('replace_key_id')
    new_server_id = data.get('replace_server_id')
    new_inbound_id = data.get('replace_inbound_id')
    telegram_id = callback.from_user.id
    current_key = get_key_details_for_user(key_id, telegram_id)
    new_server_data = get_server_by_id(new_server_id)
    if not current_key or not new_server_data:
        await callback.answer('Не удалось найти ключ или сервер. Начните замену заново.', show_alert=True)
        return
    await safe_edit_or_send(callback.message, 'Заменяем ключ…')
    try:
        is_same_server = current_key['server_id'] == new_server_id
        if current_key.get('server_id') and current_key.get('server_active') and current_key.get('panel_email'):
            try:
                old_client = await get_client(current_key['server_id'])
                await old_client.delete_client(current_key['panel_inbound_id'], current_key['client_uuid'])
                logger.info(f"Старый ключ {key_id} успешно удалён (uuid: {current_key['client_uuid']})")
            except Exception as e:
                error_msg = str(e)
                logger.warning(f'Ошибка удаления старого ключа {key_id}: {error_msg}')
                if is_same_server:
                    if 'not found' in error_msg.lower() or 'не найден' in error_msg.lower() or 'no client remained' in error_msg.lower():
                        logger.info('Ключ не найден на сервере, считаем удаленным.')
                    else:
                        raise VPNAPIError(f'Не удалось удалить старый ключ: {error_msg}. Замена отменена во избежание дублей.')
                else:
                    pass
        new_client = await get_client(new_server_id)
        user_fake_dict = {'telegram_id': telegram_id, 'username': current_key.get('username')}
        new_email = generate_unique_email(user_fake_dict)
        traffic_limit = current_key.get('traffic_limit', 0) or 0
        traffic_used = current_key.get('traffic_used', 0) or 0
        traffic_notified_pct = current_key.get('traffic_notified_pct', 100) or 100
        if traffic_limit > 0:
            remaining_bytes = max(0, traffic_limit - traffic_used)
            limit_gb = max(1, int(remaining_bytes / 1024 ** 3))
        else:
            remaining_bytes = 0
            limit_gb = 0
        expires_at = datetime.fromisoformat(current_key['expires_at'])
        now = datetime.now()
        delta = expires_at - now
        days_left = delta.days
        if delta.seconds > 0:
            days_left += 1
        if days_left < 1:
            days_left = 1
        flow = await new_client.get_inbound_flow(new_inbound_id)
        res = await new_client.add_client(inbound_id=new_inbound_id, email=new_email, total_gb=limit_gb, expire_days=days_left, limit_ip=DEFAULT_LIMIT_IP, enable=True, tg_id=str(telegram_id), flow=flow)
        new_uuid = res['uuid']
        update_vpn_key_connection(key_id=key_id, server_id=new_server_id, panel_inbound_id=new_inbound_id, panel_email=new_email, client_uuid=new_uuid)
        if traffic_limit > 0:
            from database.requests import bulk_update_traffic, update_key_notified_pct
            bulk_update_traffic([(traffic_used, key_id)])
            logger.info(f'Перенос трафика ключа {key_id}: остаток {remaining_bytes / 1024 ** 3:.1f} ГБ (totalGB на сервере), полный тариф {traffic_limit / 1024 ** 3:.1f} ГБ, использовано {traffic_used / 1024 ** 3:.1f} ГБ')
        await state.clear()
        
        # Показываем subscription ссылку вместо отдельного ключа
        from bot.utils.key_sender import send_subscription_link
        from bot.keyboards.user import back_and_home_kb
        await send_subscription_link(callback, key_id, back_and_home_kb(back_callback="my_keys"))
    except Exception as e:
        logger.error(f'Ошибка при замене ключа (user={callback.from_user.id}, key={key_id}): {e}')
        await safe_edit_or_send(callback.message, 'Не удалось заменить ключ. Попробуйте позже или напишите в поддержку.')

@router.callback_query(F.data.startswith('key_rename:'))
async def key_rename_start_handler(callback: CallbackQuery, state: FSMContext):
    """Начало переименования ключа."""
    from database.requests import get_key_details_for_user
    from bot.keyboards.user import cancel_kb
    key_id = int(callback.data.split(':')[1])
    telegram_id = callback.from_user.id
    key = get_key_details_for_user(key_id, telegram_id)
    if not key:
        await callback.answer('Ключ не найден. Откройте «Моя подписка».', show_alert=True)
        return
    await state.set_state(RenameKey.waiting_for_name)
    await state.update_data(key_id=key_id)
    await safe_edit_or_send(
        callback.message,
        f"<b>Переименовать ключ «{escape_html(key['display_name'])}»</b>\n\n"
        "Пришлите новое название одним сообщением, до 30 символов.",
        reply_markup=cancel_kb(cancel_callback=f'key:{key_id}'),
    )
    await callback.answer()

@router.message(RenameKey.waiting_for_name)
async def key_rename_submit_handler(message: Message, state: FSMContext):
    """Обработка ввода нового имени ключа."""
    from database.requests import update_key_custom_name
    from bot.utils.text import get_message_text_for_storage
    data = await state.get_data()
    key_id = data.get('key_id')
    new_name = get_message_text_for_storage(message, 'plain')
    if not key_id:
        await state.clear()
        await safe_edit_or_send(message, 'Откройте ключ и начните переименование заново.', force_new=True)
        return
    if len(new_name) > 30:
        await safe_edit_or_send(message, 'Сократите название до 30 символов и отправьте ещё раз.', force_new=True)
        return
    success = update_key_custom_name(key_id, message.from_user.id, new_name)
    if success:
        prepend = f'Новое название ключа · <b>{escape_html(new_name)}</b>'
    else:
        prepend = 'Не удалось переименовать ключ. Попробуйте позже.'
    await state.clear()
    await show_key_details(message.from_user.id, key_id, message, is_callback=False, prepend_text=prepend)
