"""Приглашения друзей и фактически начисленные дни."""
from urllib.parse import quote

from aiogram import Router, F
from aiogram.types import CallbackQuery, CopyTextButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.requests import (
    is_referral_enabled,
    get_referral_stats,
    get_referral_earned_days,
    get_user_internal_id,
    ensure_user_referral_code,
    get_referral_bonus_days,
)
from bot.utils.text import escape_html
from bot.utils.referral_text import referral_days as _plural_days
from bot.utils.user_ui import banner, button, show_menu

router = Router()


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

    benefits = []
    if trial_bonus:
        benefits.append(f"За первое подключение друга вы получите <b>{_plural_days(trial_bonus)}</b>.")
    if purchase_bonus:
        event = "его первую оплату" if trial_bonus else "первую оплату друга"
        benefits.append(f"За {event} вы оба получите <b>по {_plural_days(purchase_bonus)}</b>.")

    text = "<b>Пригласить друга</b>\n\n"
    if benefits:
        text += "\n".join(benefits) + "\n\n"
    text += (
        f"<blockquote>Приглашено · <b>{total_invited}</b>\n"
        f"Начислено · <b>{_plural_days(earned_days)}</b></blockquote>"
    )
    share_text = "Приглашаю в ArcVPN."
    if purchase_bonus:
        share_text += f" После твоей первой оплаты подписки мы оба получим по {_plural_days(purchase_bonus)}."
    share_url = (
        f"https://t.me/share/url?url={quote(referral_link, safe='')}"
        f"&text={quote(share_text, safe='')}"
    )

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="Поделиться в Telegram",
            url=share_url,
            style="primary",
        )
    )
    if 1 <= len(referral_link) <= 256:
        builder.row(InlineKeyboardButton(
            text="Скопировать ссылку",
            copy_text=CopyTextButton(text=referral_link),
        ))
    else:
        text += f"\n\n<code>{escape_html(referral_link)}</code>"
    builder.row(button("На главную", "start"))
    return text, builder.as_markup()


@router.callback_query(F.data == "referral_system")
async def show_referral_system(callback: CallbackQuery):
    """Показывает раздел партнерской программы."""
    telegram_id = callback.from_user.id
    
    if not is_referral_enabled():
        await callback.answer("Приглашения сейчас недоступны.", show_alert=True)
        return
    
    user_internal_id = get_user_internal_id(telegram_id)
    if not user_internal_id:
        await callback.answer("Не удалось найти ваш профиль. Нажмите /start.", show_alert=True)
        return
    
    referral_code = ensure_user_referral_code(user_internal_id)
    bot_username = callback.bot.my_username if hasattr(callback.bot, 'my_username') else callback.bot.username
    referral_link = f"https://t.me/{bot_username}?start=ref_{referral_code}"
    
    stats = get_referral_stats(user_internal_id)
    earned_days = get_referral_earned_days(user_internal_id)

    # Подсчитываем общее количество приглашенных
    total_invited = sum(s['count'] for s in stats) if stats else 0

    trial_bonus, purchase_bonus = get_referral_bonus_days()

    text, markup = build_referral_screen(
        referral_link,
        trial_bonus=trial_bonus,
        purchase_bonus=purchase_bonus,
        total_invited=total_invited,
        earned_days=earned_days,
    )
    
    await callback.answer()
    await show_menu(
        callback.message, text, markup, photo=banner("referral", text),
        divider_before=len(markup.inline_keyboard) - 1,
    )
