"""Private device controls, backed by the same device store as the cabinet."""
import logging
import re
import secrets
import sqlite3
import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InaccessibleMessage, InlineKeyboardButton, Message

from bot.keyboards.admin_misc import home_button
from bot.utils.datetime_utils import utc_to_msk
from bot.utils.text import escape_html
from bot.utils.user_ui import banner, button, keyboard, show_menu
from database import db_webapp as devices
from database.requests import is_user_banned

router = Router()
logger = logging.getLogger(__name__)
_PAGE_SIZE = 5
_PENDING = "device_prompt"
_STALE = "Данные изменились или кнопка устарела. Выберите устройство заново."
_RETRY = "Не удалось обновить устройства. Проверьте список ещё раз."


async def _dismiss(state: FSMContext):
    """Do not clear unrelated FSM data such as a checkout in progress."""
    data = await state.get_data()
    pending = data.pop(_PENDING, None)
    if pending:
        await state.set_data(data)
    return pending


@router.callback_query.outer_middleware()
async def leave_devices(handler, event: CallbackQuery, data: dict):
    # This router runs before other user routers. An old navigation button must
    # not leave the next text message destined for a device rename.
    if event.data != "bot_devices" and not (event.data or "").startswith("dev:") and data.get("state"):
        await _dismiss(data["state"])
    return await handler(event, data)


def _allowed(message, uid: int) -> bool:
    return bool(message and not isinstance(message, InaccessibleMessage)
                and message.chat.type == "private" and message.chat.id == uid
                and not is_user_banned(uid))


def _name(device: dict) -> str:
    name = device.get("display_name") or device.get("model") or device.get("platform") or ""
    label = " ".join(str(name).split())[:60]
    return label if label and label.lower() != "unknown" else "Устройство"


def _label(device: dict) -> str:
    name = _name(device)
    platform = str(device.get("platform") or "").lower()
    icon = "💻" if any(p in platform for p in ("mac", "windows", "linux")) else "📱"
    return f"{icon} {name if len(name) <= 32 else name[:31] + '…'}"


def _version(device: dict) -> tuple:
    # Ignore activity counters and last_seen_at, which change in the background.
    return tuple(device.get(k) for k in ("id", "display_name", "first_seen_at", "revoked_at"))


def _find(uid: int, device_id: int, *, removed=False):
    items = devices.get_restorable_devices(uid) if removed else devices.get_user_devices(uid)
    for position, item in enumerate(items):
        if item["id"] == device_id:
            return {**item, "page": position // _PAGE_SIZE}
    return None


def _listing(uid: int, *, removed=False, page=0, notice=""):
    active = devices.get_user_devices(uid)
    inactive = devices.get_restorable_devices(uid)
    usage = devices.get_device_usage(uid)
    if usage is None:
        return "<b>Устройства</b>\n\nОткройте профиль через /start.", keyboard([home_button()]), 0
    used, limit = usage
    items = inactive if removed else active
    tab = "off" if removed else "list"
    pages = max(1, (len(items) + _PAGE_SIZE - 1) // _PAGE_SIZE)
    page = min(page, pages - 1)
    title = "Отключённые устройства" if removed else "Мои устройства"
    parts = [f"<b>{title}</b>", notice, f"Занято мест · <b>{used} из {limit}</b>"]
    if not items:
        parts.append("Отключённых устройств нет." if removed else "Вы ещё не добавили устройства.")
    elif removed:
        parts.append("Все места заняты. Для восстановления освободите место." if used >= limit
                     else "Выберите устройство, чтобы восстановить доступ.")
    else:
        parts.append("Выберите устройство, чтобы изменить название или освободить место.")
    rows = []
    action = "restore" if removed else "view"
    for item in items[page * _PAGE_SIZE:(page + 1) * _PAGE_SIZE]:
        rows.append([button(_label(item), f"dev:{action}:{item['id']}")])
    if not removed and used < limit and not active:
        rows.append([button("➕ Подключить устройство", "bot_connect", primary=True)])
    inline_from = len(rows)
    if pages > 1:
        parts.append(f"Страница {page + 1} из {pages}")
        nav = []
        if page:
            nav.append(button("‹ Назад", f"dev:{tab}:{page - 1}"))
        if page + 1 < pages:
            nav.append(button("Далее ›", f"dev:{tab}:{page + 1}"))
        rows.append(nav)
    if removed:
        rows.append([button("📱 К устройствам", "bot_devices")])
    else:
        if inactive:
            rows.append([button(f"Отключённые · {len(inactive)}", "dev:off:0")])
        if active and used < limit:
            rows.append([button("➕ Подключить устройство", "bot_connect")])
    rows.append([button("🗓 Моя подписка", "my_keys")])
    rows.append([home_button()])
    return "\n\n".join(filter(None, parts)), keyboard(*rows), inline_from


def _device_screen(device: dict):
    name = _name(device)
    details = []
    for field in ("platform", "model", "browser"):
        value = " ".join(str(device.get(field) or "").split())[:48]
        if value and value not in (name, "unknown") and value not in details:
            details.append(value)
    text = f"<b>{escape_html(name)}</b>"
    if details:
        text += "\n\n" + escape_html(" · ".join(details))
    connected = utc_to_msk(device.get("first_seen_at"))
    if connected:
        text += f"\n\nПодключено {connected:%d.%m.%Y в %H:%M} МСК"
    return text, keyboard(
        [button("✏️ Переименовать", f"dev:rename:{device['id']}")],
        [button("➖ Освободить место", f"dev:release:{device['id']}")],
        [button("📱 К устройствам", f"dev:list:{device['page']}")],
        [home_button()],
    ), 2


async def _prompt(state, uid, device, action):
    name = escape_html(_name(device))
    nonce = secrets.token_urlsafe(9)
    await state.update_data({_PENDING: {
        "uid": uid, "id": device["id"], "version": _version(device), "action": action,
        "nonce": nonce, "expires": time.monotonic() + 300,
    }})
    cancel = button("Отмена", f"dev:off:{device['page']}" if action == "restore" else f"dev:view:{device['id']}")
    if action == "rename":
        return (
            f"<b>Переименовать устройство</b>\n\nСейчас — «{name}».\n"
            "Пришлите новое название одним сообщением, от 2 до 60 символов.",
            keyboard([cancel]), 0,
        )
    restore = action == "restore"
    if restore:
        text = f"<b>Восстановить доступ?</b>\n\n«{name}» снова займёт одно место. Старая ссылка даст доступ к подписке."
    else:
        text = f"<b>Освободить место?</b>\n\n«{name}» потеряет доступ к подписке. Вы сможете подключить другое устройство."
    confirm = InlineKeyboardButton(
        text="Восстановить" if restore else "Освободить место",
        callback_data=f"dev:ok:{nonce}", style="primary" if restore else "danger",
    )
    return text, keyboard([confirm], [cancel]), 1


def _current(uid, pending):
    if not pending or pending["uid"] != uid or time.monotonic() >= pending["expires"]:
        return None
    device = _find(uid, pending["id"], removed=pending["action"] == "restore")
    return device if device and _version(device) == pending["version"] else None


async def _screen(uid: int, data: str, state: FSMContext):
    pending = await _dismiss(state)
    if data.startswith("dev:ok:"):
        if not pending or pending["action"] not in ("release", "restore") or data != f"dev:ok:{pending['nonce']}":
            return _listing(uid, notice=_STALE)
        device = _current(uid, pending)
        if not device:
            return _listing(uid, notice=_STALE)
        if pending["action"] == "restore":
            try:
                changed = devices.restore_user_device(uid, device["id"], device["revoked_at"])
            except devices.DeviceLimitReached:
                return _listing(uid, notice="Все места заняты. Сначала освободите место.")
            notice = "Доступ восстановлен. Обновите подписку в приложении."
        else:
            changed = devices.revoke_user_device(uid, device["id"])
            notice = "Место освобождено."
        return _listing(uid, notice=notice if changed else _STALE)

    if data == "bot_devices":
        return _listing(uid)
    match = re.fullmatch(r"dev:(list|off|view|rename|release|restore):([0-9]{1,19})", data)
    if not match:
        return _listing(uid, notice=_STALE)
    action, value = match.groups()
    if action in ("list", "off"):
        return _listing(uid, removed=action == "off", page=int(value))
    device = _find(uid, int(value), removed=action == "restore")
    if not device:
        return _listing(uid, notice=_STALE)
    if action == "view":
        return _device_screen(device)
    if action == "restore":
        usage = devices.get_device_usage(uid)
        if not usage or usage[0] >= usage[1]:
            return _listing(uid, notice="Все места заняты. Сначала освободите место.")
    return await _prompt(state, uid, device, action)


@router.callback_query((F.data == "bot_devices") | F.data.startswith("dev:"))
async def device_callback(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    try:
        if not _allowed(callback.message, uid):
            await _dismiss(state)
            await callback.answer("Устройства доступны владельцу в личном чате с ботом.", show_alert=True)
            return
        text, markup, inline_from = await _screen(uid, callback.data, state)
    except sqlite3.Error:
        logger.warning("Device store unavailable")
        await _dismiss(state)
        await callback.answer(_RETRY, show_alert=True)
        return
    await callback.answer()
    await show_menu(
        callback.message, text, markup, photo=banner("subscription", text),
        inline_from=inline_from,
    )


async def _waiting_for_name(message: Message, state: FSMContext) -> bool:
    pending = await state.get_value(_PENDING)
    return bool(pending and pending["action"] == "rename")


@router.message(F.text, ~F.text.startswith("/"), _waiting_for_name)
async def rename_device(message: Message, state: FSMContext):
    uid = message.from_user.id
    pending = await state.get_value(_PENDING)
    if not pending or pending["action"] != "rename":
        return
    try:
        if not _allowed(message, uid):
            await _dismiss(state)
            return
        device = _current(uid, pending)
        name = " ".join(message.text.split())
        if device and not 2 <= len(name) <= 60:
            await message.answer(
                "Укажите название от 2 до 60 символов.",
                reply_markup=keyboard([button("Отмена", f"dev:view:{device['id']}")]),
            )
            return
        await _dismiss(state)
        if device and devices.rename_user_device(uid, device["id"], name):
            text, markup, inline_from = _listing(uid, notice="Название изменено.")
        else:
            text, markup, inline_from = _listing(uid, notice=_STALE)
    except sqlite3.Error:
        logger.warning("Device store unavailable during rename")
        await _dismiss(state)
        await message.answer(_RETRY, reply_markup=keyboard([button("К устройствам", "bot_devices")]))
        return
    await show_menu(
        message, text, markup, photo=banner("subscription", text), force_new=True,
        inline_from=inline_from,
    )
