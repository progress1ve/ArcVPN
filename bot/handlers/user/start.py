import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramForbiddenError
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import ADMIN_IDS
from database.requests import get_or_create_user, is_user_banned, get_setting, is_referral_enabled, get_user_by_referral_code, set_user_referrer
from bot.utils.user_ui import app_button, button, keyboard, lte_line, show_menu, with_lte_balance
from bot.utils.text import safe_edit_or_send

logger = logging.getLogger(__name__)

router = Router()


async def _restore_pending_start_attribution(
    user: Dict[str, Any],
    created: bool,
    state: FSMContext,
    *,
    allow_pre_consent_recovery: bool = False,
    payload_override: str | None = None,
):
    """Apply an attribution payload consumed by the agreement gate exactly once."""
    state_data = await state.get_data()
    payload = str(payload_override or state_data.get("pending_start_args") or "").strip()
    if not payload:
        return {"advertising": False, "referral": False}

    is_new_entry = bool(created or allow_pre_consent_recovery)
    result = {"advertising": False, "referral": False}
    if payload.startswith("ad_") and len(payload) > 3:
        from database.db_campaigns import attribute_user_to_campaign
        attributed, _ = attribute_user_to_campaign(
            user["id"], payload[3:], is_new_user=is_new_entry,
        )
        result["advertising"] = attributed
    elif is_new_entry and payload.startswith("ref_") and len(payload) > 4:
        referrer = get_user_by_referral_code(payload[4:])
        if referrer and referrer["id"] != user["id"]:
            result["referral"] = set_user_referrer(user["id"], referrer["id"])
    await state.update_data(pending_start_args=None)
    return result


def _format_bytes(value: int) -> str:
    value = max(0, int(value or 0))
    gb = value / (1024 ** 3)
    if gb >= 100:
        return f"{gb:.0f} ГБ"
    if gb >= 10:
        return f"{gb:.1f} ГБ".replace(".0 ", " ").replace(".", ",")
    if gb >= 1:
        return f"{gb:.1f} ГБ".replace(".0 ", " ").replace(".", ",")
    return f"{value / (1024 ** 2):.0f} МБ"


def _plural_days(value: int) -> str:
    value = max(0, int(value))
    last_two = value % 100
    last = value % 10
    if 11 <= last_two <= 14:
        word = "дней"
    elif last == 1:
        word = "день"
    elif 2 <= last <= 4:
        word = "дня"
    else:
        word = "дней"
    return f"{value} {word}"


def _expiry(expires_at: Any) -> Optional[datetime]:
    if not expires_at:
        return None
    try:
        dt = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _days_left(expires_at: Any) -> int:
    expires = _expiry(expires_at)
    if not expires:
        return 0
    import math
    return max(0, math.ceil((expires - datetime.now(timezone.utc)).total_seconds() / 86400))


def _expiry_label(expires_at: Any) -> str:
    expires = _expiry(expires_at)
    if not expires:
        return ""
    msk = timezone(timedelta(hours=3))
    dt = expires.astimezone(msk)
    months = ("января", "февраля", "марта", "апреля", "мая", "июня",
              "июля", "августа", "сентября", "октября", "ноября", "декабря")
    date = f"{dt.day} {months[dt.month - 1]}"
    if dt.year != datetime.now(msk).year:
        date += f" {dt.year}"
    if _days_left(expires_at) <= 1:
        date += f", {dt:%H:%M} МСК"
    return date


def _device_line(user: dict) -> str:
    from database.db_webapp import get_device_usage

    try:
        usage = get_device_usage(user["telegram_id"]) if user.get("telegram_id") else None
    except Exception:
        logger.warning("Device summary unavailable for the start menu")
        usage = None
    if usage is None:
        return "Устройства · <b>—</b>"
    used, limit = usage
    return f"Устройства · <b>{used} из {limit}</b>"


def _cabinet_banner() -> Optional[FSInputFile]:
    cover = Path(__file__).resolve().parents[2] / "assets" / "arc-home-v1.jpg"
    return FSInputFile(cover) if cover.is_file() else None


def build_fallback_home_text(user: dict, primary_key: Optional[Dict[str, Any]], *,
                             recurring: bool = False) -> str:
    from database.requests import is_traffic_exhausted

    if not primary_key:
        return "<b>У вас пока нет подписки</b>\n\nВыберите тариф по числу устройств и объёму LTE."
    expiry = primary_key.get("expires_at")
    date = _expiry_label(expiry)
    if not primary_key.get("is_active"):
        when = f"Срок истёк {date}. " if date else ""
        return f"<b>Подписка закончилась</b>\n\n{when}Продлите подписку, чтобы снова пользоваться VPN."
    if is_traffic_exhausted(primary_key):
        return "<b>Обычный трафик закончился</b>\n\nЧтобы восстановить доступ, продлите подписку."
    days = _days_left(expiry)
    term = f"До {date}" if date else ""
    if days > 1:
        term = f"Ещё <b>{_plural_days(days)}</b> · до {date}"
    if recurring:
        term += "\nАвтопродление включено"
    text = "<b>Подписка активна</b>"
    if term:
        text += "\n\n" + term.strip()
    return text + f"\n\n<blockquote>{_device_line(user)}\n{lte_line(primary_key)}</blockquote>"


def create_onboarding_kb(*, trial_ready: bool) -> InlineKeyboardMarkup:
    return keyboard(
        [app_button("Настроить устройство", "connect", primary=True) if trial_ready
         else app_button("Открыть кабинет", primary=True)],
        [button("Главное меню", "start"), button("Помощь", "bot_help")],
    )


def trial_welcome_text(user: dict, trial_result: Optional[dict]) -> str:
    if not trial_result:
        return "<b>Проверить подписку</b>\n\nОткройте кабинет, чтобы узнать, доступно ли подключение."
    days = int(trial_result.get("trial_days") or 0)
    traffic = int(trial_result.get("trial_traffic_gb") or 0)
    title = f"{_plural_days(days)} бесплатно" if days else "Пробная подписка активна"
    lte = f"\nДля режима обхода · <b>{traffic} ГБ LTE</b>" if traffic > 0 else ""
    return (
        f"<b>{title}</b>\n\nВыберите устройство, чтобы установить приложение и добавить подписку."
        f"\n\n<blockquote>{_device_line(user)}{lte}</blockquote>"
    )


@router.message(Command('start'), StateFilter('*'))
async def cmd_start(message: Message, state: FSMContext, command: CommandObject):
    """Обработчик команды /start."""
    if getattr(getattr(message, "chat", None), "type", "private") != "private":
        await message.answer("Откройте личный чат с ArcVPN и нажмите /start.")
        return
    user_id = message.from_user.id
    username = message.from_user.username
    logger.info(f'CMD_START: User {user_id} started bot')
    state_data = await state.get_data()
    pending_start_args = str(state_data.get("pending_start_args") or "").strip()
    await state.clear()
    
    (user, is_new) = get_or_create_user(user_id, username)
    # An incoming /start proves that this user can receive bot messages again.
    from database.connection import get_db
    with get_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS lifecycle_delivery_blocked (
            user_id INTEGER PRIMARY KEY, telegram_id INTEGER NOT NULL,
            blocked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        conn.execute("DELETE FROM lifecycle_delivery_blocked WHERE user_id=? AND telegram_id=?", (user['id'], user_id))
    if user.get('is_banned'):
        await safe_edit_or_send(message, '<b>Доступ к аккаунту ограничен</b>\n\nОбратитесь в поддержку.', force_new=True)
        return
    
    # Сохраняем имя пользователя
    if message.from_user.first_name:
        from database.requests import update_user_name
        update_user_name(user_id, message.from_user.first_name)
        user['first_name'] = message.from_user.first_name

    # Пробный период теперь выдаётся АВТОМАТИЧЕСКИ при первом /start (см. ниже),
    # поэтому кнопки/оффера «получить триал» в меню больше нет.
    from database.requests import is_trial_enabled, has_used_trial, get_user_primary_key

    raw_command_args = (command.args or "").strip()
    args = raw_command_args or pending_start_args
    used_pending_args = (not raw_command_args) and bool(pending_start_args)
    if args == "help":
        await show_fallback_help(message)
        return
    if args and args.startswith('ad_'):
        from database.db_campaigns import attribute_user_to_campaign
        from database.db_trial_duration_pilot import is_fresh_unattributed_telegram_user
        campaign_code = args[3:]
        allow_attr = bool(is_new or (used_pending_args and is_fresh_unattributed_telegram_user(user['id'])))
        attributed, campaign = attribute_user_to_campaign(
            user['id'], campaign_code, is_new_user=allow_attr,
        )
        if attributed:
            logger.info(
                "User %s attributed to advertising campaign %s",
                user_id,
                campaign.get('id') if campaign else 'unknown',
            )
    # Глубокая ссылка из Mini App: ?start=buy_<tariff_id> — сразу открываем
    # оплату выбранного тарифа (или продление, если подписка уже есть).
    if args and args.startswith('buy_'):
        tariff_part = args[4:]
        if tariff_part.isdigit():
            tariff_id = int(tariff_part)
            from database.requests import get_tariff_by_id, get_user_primary_key
            if get_tariff_by_id(tariff_id):
                from bot.utils.payment_flow_ui import (
                    show_payment_method_selection_screen,
                )
                from bot.utils.message_editor import get_message_data
                primary = get_user_primary_key(user_id)
                if primary:
                    # Mini App уже получил явный выбор тарифа. Сохраняем его и
                    # сразу открываем оплату продления существующей подписки.
                    await show_payment_method_selection_screen(
                        message,
                        user_id,
                        tariff_id,
                        key_id=primary['id'],
                    )
                else:
                    intro = (get_message_data('payment_select_text', '').get('text', '') or '').strip() or None
                    await show_payment_method_selection_screen(message, user_id, tariff_id, intro_text=intro)
                return
        # Неизвестный/битый id — не падаем, просто показываем главное меню ниже.
        logger.warning(f"Mini App buy deeplink с неизвестным тарифом: {args!r}")

    if is_new and args and args.startswith('ref_'):
        ref_code = args[4:]
        referrer = get_user_by_referral_code(ref_code)
        if referrer and referrer['id'] != user['id']:
            if set_user_referrer(user['id'], referrer['id']):
                logger.info(f"User {user_id} привязан к рефереру {referrer['telegram_id']}")

    # Обязательный авто-триал: новый пользователь сразу получает пробную подписку
    # (без кнопки). Делаем ПОСЛЕ привязки реферера — чтобы начислить рефереру +N дней.
    # Пользователь мог быть создан middleware'ом/проверкой канала до первого
    # полноценного /start. Поэтому is_new здесь не подходит: выдаём триал
    # идемпотентно всем, кто ещё его не получал.
    pilot_trial_days = None
    try:
        from database.db_trial_duration_pilot import resolve_or_assign_trial_duration
        pilot_trial_days = resolve_or_assign_trial_duration(
            user['id'],
            entry_source='telegram_start',
        )
    except Exception:
        logger.exception("Trial duration pilot resolution failed for user %s", user_id)

    trial_result = None
    try:
        if is_trial_enabled() and not has_used_trial(user_id):
            from bot.handlers.user.trial import provision_trial_for_user
            trial_result = await provision_trial_for_user(
                user,
                trial_days_override=pilot_trial_days,
            )
            if trial_result:
                logger.info(f"Авто-триал выдан пользователю {user_id}")
            else:
                logger.warning(f"Авто-триал не создан для {user_id} (серверы недоступны?)")
    except Exception as e:
        logger.error(f"Ошибка авто-триала при /start для {user_id}: {e}")

    try:
        from database.db_trial_duration_pilot import is_user_in_trial_duration_pilot
        if not is_user_in_trial_duration_pilot(user['id']):
            from bot.services.billing import process_campaign_bonus
            await process_campaign_bonus(user['id'], 'entry')
    except Exception:
        logger.exception("Advertising entry bonus failed for user %s", user_id)

    # Ключ мог появиться только что при авто-триале — собираем приветствие после
    # выдачи, чтобы пользователь сразу увидел актуальное состояние подписки.
    primary_key = get_user_primary_key(user_id)

    try:
        if trial_result or (is_new and not primary_key and is_trial_enabled()):
            await show_menu(message, trial_welcome_text(user, trial_result),
                            create_onboarding_kb(trial_ready=bool(trial_result)),
                            force_new=True, photo=_cabinet_banner())
        else:
            await _show_home(message, user, primary_key, force_new=True)
    except TelegramForbiddenError:
        logger.info("User blocked the bot during /start")


def create_main_menu_kb(primary: Optional[dict], *, recurring=False) -> InlineKeyboardMarkup:
    """Three buttons. The native Telegram menu already opens the cabinet."""
    from database.requests import is_traffic_exhausted

    second = button("Моя подписка", "my_keys")
    if not primary:
        first = button("Выбрать тариф", "buy_key", primary=True)
        second = button("Помощь", "bot_help")
    else:
        days = _days_left(primary.get("expires_at"))
        inactive = not primary.get("is_active") or is_traffic_exhausted(primary)
        if inactive or (0 < days <= 3 and not recurring):
            first = button("Продлить подписку", f"key_renew:{primary['id']}", primary=True)
            if inactive:
                second = button("Помощь", "bot_help")
        elif (primary.get("lte_quota_gb") and primary.get("lte_used_bytes") is not None
              and int(primary["lte_used_bytes"]) >= int(primary["lte_quota_gb"]) * 1024**3 > 0):
            first = app_button("Пополнить LTE", "addons", primary=True)
        else:
            first = button("Подключить VPN", "bot_connect", primary=True)
    return keyboard([first], [second, button("Все разделы", "bot_sections")])


async def _show_home(message, user, primary, *, force_new=False):
    from database.db_recurring import get_active_recurring_method

    primary = with_lte_balance(primary, user.get("telegram_id"))
    recurring = False
    if primary and primary.get("is_active") and user.get("id"):
        recurring = bool(get_active_recurring_method(user["id"]))
    await show_menu(
        message, build_fallback_home_text(user, primary, recurring=recurring),
        create_main_menu_kb(primary, recurring=recurring),
        photo=_cabinet_banner(), force_new=force_new,
    )


@router.callback_query(F.data == 'start')
async def callback_start(callback: CallbackQuery, state: FSMContext):
    """Возврат на главный экран по кнопке."""
    if getattr(getattr(callback.message, "chat", None), "type", "private") != "private":
        await callback.answer("Откройте личный чат с ArcVPN.", show_alert=True)
        return
    user_id = callback.from_user.id
    if is_user_banned(user_id):
        await callback.answer('Доступ ограничен', show_alert=True)
        return
    await state.clear()
    from database.requests import get_user, get_user_primary_key
    user = get_user(user_id)
    if not user:
        await callback.answer("Не удалось открыть профиль. Нажмите /start.", show_alert=True)
        return
    await callback.answer()
    await _show_home(callback.message, user, get_user_primary_key(user_id))


@router.callback_query(F.data == "bot_sections")
async def bot_sections(callback: CallbackQuery):
    from aiogram.types import WebAppInfo
    from database.requests import get_user_primary_key, is_traffic_exhausted

    uid = callback.from_user.id
    if getattr(getattr(callback.message, "chat", None), "type", "private") != "private":
        await callback.answer("Откройте личный чат с ArcVPN.", show_alert=True)
        return
    if is_user_banned(uid):
        await callback.answer("Доступ ограничен", show_alert=True)
        return
    await callback.answer()
    primary = get_user_primary_key(uid)
    rows = []
    if primary:
        rows.append([button("Моя подписка", "my_keys"), button("Продлить", f"key_renew:{primary['id']}")])
        if primary.get("is_active") and not is_traffic_exhausted(primary):
            rows.append([app_button("Устройства", "devices"), app_button("Пополнить LTE", "addons")])
    else:
        rows.append([button("Выбрать тариф", "buy_key", primary=True)])
    if is_referral_enabled():
        rows.append([button("Пригласить друга", "referral_system")])
    rows.append([button("Настройки", "bot_settings"), button("Помощь", "bot_help")])
    rows.append([app_button("Личный кабинет")])
    if uid in ADMIN_IDS:
        rows.append([InlineKeyboardButton(text="Business Console",
                     web_app=WebAppInfo(url="https://panel.arccnet.space/")),
                     button("Сервисы", "admin_panel")])
    rows.append([button("На главную", "start")])
    await safe_edit_or_send(callback.message, "<b>Все разделы</b>", reply_markup=keyboard(*rows))


def _bot_settings_keyboard(user_internal_id: int, *, is_admin: bool = False) -> InlineKeyboardMarkup:
    """Compact bot fallback settings, matching the WebApp billing controls."""
    from database.db_recurring import get_active_recurring_method

    method = get_active_recurring_method(user_internal_id) if user_internal_id else None
    recurring_available = get_setting("yookassa_recurring_enabled", "0") == "1"
    builder = InlineKeyboardBuilder()
    if method:
        builder.row(button("Отключить и отвязать", "bot_recurring_confirm"))
    elif recurring_available:
        builder.row(button("Выбрать тариф", "bot_recurring_setup", primary=True))
    elif is_admin:
        builder.row(button("Предпросмотр отвязки", "bot_recurring_preview"))
    builder.row(button("Назад", "bot_settings"), button("На главную", "start"))
    return builder.as_markup()


@router.callback_query(F.data == "bot_settings")
async def bot_settings_menu_handler(callback: CallbackQuery):
    await safe_edit_or_send(
        callback.message, "<b>Настройки</b>",
        reply_markup=keyboard(
            [app_button("Устройства", "devices"), app_button("Почта", "email")],
            [button("Автопродление", "bot_recurring_settings")],
            [button("Все разделы", "bot_sections"), button("На главную", "start")],
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "bot_recurring_settings")
async def bot_settings_handler(callback: CallbackQuery, answer: bool = True):
    from database.db_recurring import get_active_recurring_method
    from database.requests import get_user_internal_id

    user_internal_id = get_user_internal_id(callback.from_user.id)
    method = get_active_recurring_method(user_internal_id) if user_internal_id else None
    recurring_available = get_setting("yookassa_recurring_enabled", "0") == "1"
    if method:
        status = "Автопродление включено"
        detail = "Чтобы остановить следующие списания, отвяжите сохранённый способ оплаты."
    elif recurring_available:
        status = "Автопродление выключено"
        detail = "Автопродление можно выбрать при следующей оплате."
    else:
        status = "Автопродление недоступно"
        detail = "Подписку можно продлить вручную."
    await safe_edit_or_send(
        callback.message, f"<b>{status}</b>\n\n{detail}",
        reply_markup=_bot_settings_keyboard(
            user_internal_id or 0,
            is_admin=callback.from_user.id in ADMIN_IDS,
        ),
    )
    if answer:
        await callback.answer()


@router.callback_query(F.data == "bot_recurring_preview")
async def bot_recurring_preview_handler(callback: CallbackQuery):
    """Admin-only review screen for YooKassa recurring-payment approval."""
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Недоступно", show_alert=True)
        return

    await safe_edit_or_send(
        callback.message,
        "<b>Автопродление включено</b>\n\n"
        "Чтобы остановить следующие списания, отвяжите сохранённый способ оплаты.",
        reply_markup=keyboard(
            [button("Отключить и отвязать", "bot_recurring_preview_delete")],
            [button("Назад", "bot_recurring_settings")],
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "bot_recurring_preview_delete")
async def bot_recurring_preview_delete_handler(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Недоступно", show_alert=True)
        return
    await callback.answer(
        "Дальше бот запросит подтверждение. В предпросмотре настройки сохраняются.",
        show_alert=True,
    )


@router.callback_query(F.data == "bot_recurring_confirm")
async def confirm_disable(callback: CallbackQuery):
    await callback.answer()
    await safe_edit_or_send(
        callback.message, "<b>Отключить автопродление?</b>\n\n"
        "Способ оплаты будет отвязан. Подписка сохранится до конца оплаченного срока.",
        reply_markup=keyboard(
            [InlineKeyboardButton(text="Отключить и отвязать", callback_data="bot_recurring_disable", style="danger")],
            [button("Отмена", "bot_recurring_settings")],
        ),
    )


@router.callback_query(F.data == "bot_recurring_disable")
async def bot_recurring_disable_handler(callback: CallbackQuery):
    from database.db_recurring import disable_recurring_methods
    from database.requests import get_user_internal_id

    user_internal_id = get_user_internal_id(callback.from_user.id)
    disabled = disable_recurring_methods(user_internal_id) if user_internal_id else 0
    await callback.answer("Автопродление отключено" if disabled else "Автопродление уже отключено", show_alert=True)
    await bot_settings_handler(callback, answer=False)


@router.callback_query(F.data == "bot_recurring_unavailable")
async def bot_recurring_unavailable_handler(callback: CallbackQuery):
    await callback.answer(
        "Автопродление сейчас недоступно. Подписку можно продлить вручную.",
        show_alert=True,
    )


@router.callback_query(F.data == "bot_recurring_setup")
async def bot_recurring_setup_handler(callback: CallbackQuery):
    from database.requests import get_user_primary_key
    from bot.utils.payment_flow_ui import show_tariff_selection_screen

    primary = get_user_primary_key(callback.from_user.id)
    await show_tariff_selection_screen(
        callback.message,
        callback.from_user.id,
        key_id=primary.get("id") if primary else None,
    )
    await callback.answer()


@router.callback_query(F.data == "bot_connect")
async def fallback_connect_handler(callback: CallbackQuery):
    from database.requests import get_user_primary_key, is_traffic_exhausted
    from bot.handlers.user.keys import _subscription_urls

    uid = callback.from_user.id
    if getattr(getattr(callback.message, "chat", None), "type", "private") != "private":
        await callback.answer("Откройте личный чат с ArcVPN.", show_alert=True)
        return
    if is_user_banned(uid):
        await callback.answer("Доступ ограничен", show_alert=True)
        return
    await callback.answer()
    primary = get_user_primary_key(uid)
    if not primary or not primary.get("is_active") or is_traffic_exhausted(primary):
        from bot.handlers.user.keys import show_my_keys
        await show_my_keys(uid, callback.message)
        return
    rows = [[app_button("Настроить устройство", "connect", primary=True)]]
    text = "<b>Подключить VPN</b>\n\nДля первой настройки выберите устройство в кабинете."
    if primary.get("sub_id"):
        _, url = _subscription_urls(str(primary["sub_id"]))
        text += "\n\nЕсли приложение уже установлено, добавьте подписку в Happ или INCY."
        rows.append([InlineKeyboardButton(text="Добавить в Happ", url=url),
                     InlineKeyboardButton(text="Добавить в INCY", url=url + "?client=incy")])
        rows.append([button("Добавить вручную", "show_subscription")])
    else:
        text += "\n\nСсылка пока недоступна. Если доступ не появится, напишите в поддержку."
    rows.append([button("Инструкции", "device_instructions"), button("Помощь", "bot_help")])
    rows.append([button("На главную", "start")])
    await safe_edit_or_send(callback.message, text, reply_markup=keyboard(*rows))


FAQ_ANSWERS = {
    "connect": (
        "<b>VPN не подключается</b>\n\nОбновите подписку в приложении и попробуйте «Автовыбор». "
        "Если подключиться не удаётся, напишите в поддержку. Укажите модель устройства и текст ошибки."
    ),
    "lte": (
        "<b>Как расходуется LTE</b>\n\nЛимит расходуется в режиме обхода. "
        "Остаток можно проверить в разделе «Моя подписка». "
        "Когда LTE закончится, обычные серверы останутся доступны при действующей подписке."
    ),
    "speed": (
        "<b>Низкая скорость</b>\n\nСравните соединение с VPN и без него. "
        "Попробуйте «Автовыбор». Если скорость не изменилась, сообщите поддержке, "
        "на каком устройстве и в какой сети возникла проблема."
    ),
    "payment": (
        "<b>Оплата и подписка</b>\n\nЕсли деньги списались, проверьте статус платежа. "
        "Повторно платить не нужно. Если подписка не обновилась, сообщите поддержке сумму и время платежа."
    ),
}


def _support():
    from database.requests import get_setting
    url = get_setting("support_channel_link", "") or ""
    if not url.startswith(("https://", "http://")):
        url = "https://t.me/ArcVPN_support"
    return InlineKeyboardButton(text="Написать в поддержку", url=url, style="primary")


@router.callback_query(F.data == "bot_help")
async def fallback_help_handler(callback: CallbackQuery):
    await show_fallback_help(callback.message)
    await callback.answer()


async def show_fallback_help(message: Message):
    from bot.middlewares.subscription_check import REQUIRED_CHANNEL_LINK

    await safe_edit_or_send(
        message, "<b>Помощь ArcVPN</b>",
        reply_markup=keyboard(
            [button("VPN не подключается", "bot_faq:connect")],
            [button("Как расходуется LTE", "bot_faq:lte")],
            [button("Низкая скорость", "bot_faq:speed")],
            [button("Оплата и подписка", "bot_faq:payment")],
            [_support()],
            [InlineKeyboardButton(text="Новости ArcVPN", url=REQUIRED_CHANNEL_LINK)],
            [button("Все разделы", "bot_sections"), button("На главную", "start")],
        ),
        force_new=bool(getattr(getattr(message, "from_user", None), "is_bot", True) is False),
    )


@router.callback_query(F.data.startswith("bot_faq:"))
async def fallback_faq_handler(callback: CallbackQuery):
    topic = callback.data.partition(":")[2]
    answer = FAQ_ANSWERS.get(topic)
    if not answer:
        await callback.answer("Раздел не найден", show_alert=True)
        return
    await safe_edit_or_send(
        callback.message,
        answer,
        reply_markup=keyboard([_support()], [button("Назад", "bot_help"), button("На главную", "start")]),
    )
    await callback.answer()

async def show_help(message: Message):
    """Показывает тот же шаблон справки, что и в редакторе бота."""
    from bot.keyboards.user import help_kb
    from database.requests import get_setting
    from bot.utils.message_editor import send_editor_message

    default_news = 'https://t.me/ArcVPN'
    default_support = 'https://t.me/ArcVPN_support'
    news_link = get_setting('news_channel_link', default_news)
    support_link = get_setting('support_channel_link', default_support)
    if not news_link or not news_link.startswith(('http://', 'https://')):
        news_link = default_news
    if not support_link or not support_link.startswith(('http://', 'https://')):
        support_link = default_support
    news_hidden = get_setting('news_hidden', '0') == '1'
    support_hidden = get_setting('support_hidden', '0') == '1'
    news_name = get_setting('news_button_name', 'Новости')
    support_name = get_setting('support_button_name', 'Поддержка')
    kb = help_kb(news_link, support_link, news_hidden=news_hidden, support_hidden=support_hidden, news_name=news_name, support_name=support_name)
    await send_editor_message(
        message, key="help_page_text", default_text="<b>Помощь ArcVPN</b>", reply_markup=kb,
    )


@router.callback_query(F.data == 'help')
async def help_handler(callback: CallbackQuery):
    """Показывает справку по кнопке."""
    await show_help(callback.message)
    await callback.answer()

@router.callback_query(F.data == 'noop')
async def noop_handler(callback: CallbackQuery):
    """Заглушка: нажатие на заголовок группы ничего не делает."""
    await callback.answer()

@router.callback_query(F.data.startswith("accept_legal:"))
@router.callback_query(F.data.in_({'accept_legal', 'check_subscribe'}))
async def check_subscribe_handler(callback: CallbackQuery, state: FSMContext):
    """Record agreement acceptance and continue onboarding."""
    from database.requests import (
        get_or_create_user,
        get_setting,
        has_used_trial,
        is_trial_enabled,
        update_user_name,
    )
    from bot.middlewares.subscription_check import legal_callback_payload
    from database.db_legal_consent import get_legal_consent, record_legal_consent
    from database.db_trial_duration_pilot import (
        is_fresh_unattributed_telegram_user,
        is_user_in_trial_duration_pilot,
        resolve_or_assign_trial_duration,
    )

    if getattr(getattr(callback.message, "chat", None), "type", "private") != "private":
        await callback.answer("Откройте личный чат с ArcVPN.", show_alert=True)
        return
    user_id = callback.from_user.id
    answered = False
    try:
        had_prior_consent = get_legal_consent(user_id) is not None
        # Middleware intercepts the first /start before the normal handler, so
        # the user may not exist yet when this callback arrives.
        user, created = get_or_create_user(
            telegram_id=user_id,
            username=callback.from_user.username
        )
        if getattr(callback.from_user, "first_name", None):
            update_user_name(user_id, callback.from_user.first_name)
            user["first_name"] = callback.from_user.first_name

        can_recover_pre_consent = (
            (not created)
            and (not had_prior_consent)
            and is_fresh_unattributed_telegram_user(user["id"])
        )

        consent_version = get_setting('legal_consent_version', '2026-09-10')
        if not record_legal_consent(user_id, consent_version, 'telegram_agreement_gate'):
            logger.error("Не удалось сохранить согласие пользователя %s", user_id)
            await callback.answer("Не удалось сохранить согласие. Попробуйте ещё раз.", show_alert=True)
            return

        # Persist consent before consuming pending_start_args so a retry never drops attribution.
        attribution = await _restore_pending_start_attribution(
            user,
            created,
            state,
            allow_pre_consent_recovery=can_recover_pre_consent,
            payload_override=legal_callback_payload(callback.data),
        )
        await callback.answer("Соглашение принято")
        answered = True

        pilot_trial_days = None
        try:
            pilot_trial_days = resolve_or_assign_trial_duration(
                user["id"],
                entry_source="telegram_agreement_gate",
            )
        except Exception:
            logger.exception("Trial duration pilot resolution failed for user %s", user_id)

        # После принятия соглашения триал тоже выдаётся сам. Это
        # покрывает пользователя, которого middleware успел создать раньше
        # первого /start, и не оставляет в интерфейсе устаревший CTA.
        trial_result = None
        if is_trial_enabled() and not has_used_trial(user_id):
            from bot.handlers.user.trial import provision_trial_for_user
            try:
                trial_result = await provision_trial_for_user(
                    user,
                    trial_days_override=pilot_trial_days,
                )
                if not trial_result:
                    logger.warning("Авто-триал после принятия соглашения не создан для %s", user_id)
            except Exception:
                logger.exception("Ошибка авто-триала после принятия соглашения для %s", user_id)
        if attribution["advertising"] and not is_user_in_trial_duration_pilot(user["id"]):
            try:
                from bot.services.billing import process_campaign_bonus
                await process_campaign_bonus(user['id'], 'entry')
            except Exception:
                logger.exception("Advertising entry bonus failed for user %s", user_id)
        from database.requests import get_user_primary_key
        primary = get_user_primary_key(user_id)
        if not trial_result and (primary or not is_trial_enabled() or has_used_trial(user_id)):
            await _show_home(callback.message, user, primary)
        else:
            await show_menu(
                callback.message, trial_welcome_text(user, trial_result),
                create_onboarding_kb(trial_ready=bool(trial_result)), photo=_cabinet_banner(),
            )

    except Exception as exc:
        logger.error("Agreement screen failed (%s)", type(exc).__name__)
        if not answered:
            await callback.answer("Не удалось продолжить. Нажмите /start.", show_alert=True)
