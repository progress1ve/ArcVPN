"""
Роутер раздела «Реферальная система» для пользователей.

Отображение реферальной ссылки и статистики по уровням.
"""
import logging
from pathlib import Path
from urllib.parse import quote
from aiogram import Router, F
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.requests import (
    is_referral_enabled,
    get_referral_reward_type,
    get_referral_conditions_text,
    get_referral_levels,
    get_referral_stats,
    get_referral_earned_days,
    get_user_internal_id,
    ensure_user_referral_code,
    get_active_referral_levels,
    get_setting,
)
from bot.keyboards.user import referral_menu_kb
from bot.utils.text import safe_edit_or_send, escape_html

logger = logging.getLogger(__name__)

router = Router()


def format_price_compact(cents: int) -> str:
    """Форматирует копейки в компактную строку рублей."""
    if cents >= 10000:
        return f"{cents // 100} ₽"
    else:
        return f"{cents / 100:.2f} ₽".replace(".", ",")


# Дефолтные условия в HTML (актуальная механика начисления дней)
DEFAULT_CONDITIONS_DAYS = (
    "Делитесь персональной ссылкой с друзьями: после первого подключения друга на устройстве "
    "вы получаете бонусные дни, а после его первой оплаты подписки бонус начисляется и вам, и другу. "
    "Дни автоматически добавляются к текущему сроку подписки."
)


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


def build_referral_screen(
    referral_link: str,
    *,
    trial_bonus: int,
    purchase_bonus: int,
    total_invited: int,
    earned_days: int,
) -> tuple[str, InlineKeyboardMarkup]:
    """Build dynamic referral text and keyboard from live settings."""
    trial_bonus = max(0, int(trial_bonus))
    purchase_bonus = max(0, int(purchase_bonus))
    total_invited = max(0, int(total_invited))
    earned_days = max(0, int(earned_days))

    benefit_lines = []
    if trial_bonus > 0:
        benefit_lines.append(
            f"✨ <b>+{_plural_days(trial_bonus)} вам</b> — после первого подключения друга на устройстве."
        )
    if purchase_bonus > 0:
        benefit_lines.append(
            f"🚀 <b>+{_plural_days(purchase_bonus)} вам и другу</b> — после его первой оплаты подписки."
        )
    if not benefit_lines:
        benefit_lines.append("Делитесь персональной ссылкой с друзьями и копите бонусные дни.")

    benefit_block = "\n".join(benefit_lines)
    text = (
        "🎁 <b>Бесплатные дни за друзей</b>\n\n"
        f"{benefit_block}\n"
        "Дни добавляются к текущему сроку подписки автоматически.\n\n"
        f"<blockquote>👥 Приглашено: <b>{escape_html(str(total_invited))}</b>\n"
        f"⭐ Получено: <b>{escape_html(_plural_days(earned_days))}</b></blockquote>\n\n"
        "🔗 Ваша персональная ссылка:\n"
        f"<code>{escape_html(referral_link)}</code>"
    )

    if trial_bonus > 0 and purchase_bonus > 0:
        cta_text = f"🎁 Пригласить друга (+{trial_bonus} и +{purchase_bonus} дн.)"
    elif trial_bonus > 0:
        cta_text = f"🎁 Пригласить друга (+{_plural_days(trial_bonus)})"
    elif purchase_bonus > 0:
        cta_text = f"🎁 Пригласить друга (+{_plural_days(purchase_bonus)})"
    else:
        cta_text = "📨 Поделиться ссылкой"

    share_text = (
        f"Подключайся к ArcVPN — после первой оплаты получим по +{_plural_days(purchase_bonus)}!"
        if purchase_bonus > 0
        else "Подключайся к ArcVPN!"
    )
    share_url = (
        f"https://t.me/share/url?url={quote(referral_link, safe='')}"
        f"&text={quote(share_text, safe='')}"
    )

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=cta_text,
            url=share_url,
            style="primary",
        )
    )
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    return text, builder.as_markup()


@router.callback_query(F.data == "referral_system")
async def show_referral_system(callback: CallbackQuery):
    """Показывает раздел партнерской программы."""
    telegram_id = callback.from_user.id
    
    if not is_referral_enabled():
        await callback.answer("❌ Партнерская программа недоступна", show_alert=True)
        return
    
    user_internal_id = get_user_internal_id(telegram_id)
    if not user_internal_id:
        await callback.answer("❌ Ошибка пользователя", show_alert=True)
        return
    
    referral_code = ensure_user_referral_code(user_internal_id)
    bot_username = callback.bot.my_username if hasattr(callback.bot, 'my_username') else callback.bot.username
    referral_link = f"https://t.me/{bot_username}?start=ref_{referral_code}"
    
    stats = get_referral_stats(user_internal_id)
    earned_days = get_referral_earned_days(user_internal_id)

    # Подсчитываем общее количество приглашенных
    total_invited = sum(s['count'] for s in stats) if stats else 0

    # Размеры бонусов (динамические настройки)
    try:
        trial_bonus = int(get_setting('referral_trial_bonus_days', '5'))
    except (TypeError, ValueError):
        trial_bonus = 5
    try:
        purchase_bonus = int(get_setting('referral_purchase_bonus_days', '15'))
    except (TypeError, ValueError):
        purchase_bonus = 15

    text, markup = build_referral_screen(
        referral_link,
        trial_bonus=trial_bonus,
        purchase_bonus=purchase_bonus,
        total_invited=total_invited,
        earned_days=earned_days,
    )
    
    cover = Path(__file__).resolve().parents[2] / "assets" / "arc-referral-v2.png"
    await safe_edit_or_send(callback.message,
        text,
        reply_markup=markup,
        photo=FSInputFile(cover) if cover.exists() else None,
    )
    await callback.answer()
