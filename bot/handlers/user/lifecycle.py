"""Feedback and win-back callbacks for lifecycle messages."""

from aiogram import F, Router
from aiogram.types import CallbackQuery, ForceReply, Message, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.formatting import Text, Bold

from database.connection import get_db
from database.db_keys import extend_vpn_key
from bot.services.vpn_api import extend_key_on_server

router = Router()

RATING_MESSAGE = Text(
    Bold("Как работает ArcVPN?"), "\n\n",
    "Выберите один ответ. Если проблем несколько, отметьте главную.",
)
RATING_CAPTION = RATING_MESSAGE.as_html()
RATING_THANK_YOU = Text(Bold("Спасибо за отзыв"))
WINBACK_MESSAGE = Text(
    Bold("Подписка закончилась"), "\n\n",
    "Почему вы решили не продлевать подписку? За ответ добавим ",
    Bold("3 дня ArcVPN"), ".",
)
RATING_CHOICES = {"great", "connection", "speed", "service", "setup", "other"}


def rating_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Всё работает", callback_data="lifecycle_rating:great")],
        [InlineKeyboardButton(text="Проблемы с подключением", callback_data="lifecycle_rating:connection")],
        [InlineKeyboardButton(text="Низкая скорость", callback_data="lifecycle_rating:speed")],
        [InlineKeyboardButton(text="Не работает нужный сервис", callback_data="lifecycle_rating:service")],
        [InlineKeyboardButton(text="Сложно настроить", callback_data="lifecycle_rating:setup")],
        [InlineKeyboardButton(text="Другое", callback_data="lifecycle_rating:other")],
    ])


def winback_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Дорого", callback_data="lifecycle_winback:expensive")],
        [InlineKeyboardButton(text="VPN работал нестабильно", callback_data="lifecycle_winback:quality")],
        [InlineKeyboardButton(text="Пользуюсь другим VPN", callback_data="lifecycle_winback:competitor")],
        [InlineKeyboardButton(text="Другая причина", callback_data="lifecycle_winback:other")],
    ])


def _rating_event(conn, telegram_id: int):
    return conn.execute("""
        SELECT le.id, le.answer FROM lifecycle_events le JOIN users u ON u.id=le.user_id
        WHERE u.telegram_id=? AND le.event_key IN ('trial_day1_rating','day5_rating')
        ORDER BY le.id DESC
        LIMIT 1
    """, (telegram_id,)).fetchone()


def _record_answer(telegram_id: int, event_key: str, answer: str) -> tuple[bool, int | None]:
    with get_db() as conn:
        row = conn.execute("SELECT id FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if not row:
            return False, None
        user_id = int(row["id"])
        event = conn.execute(
            "SELECT id, answer FROM lifecycle_events WHERE user_id = ? AND event_key = ?",
            (user_id, event_key),
        ).fetchone()
        if not event:
            return False, user_id
        if event["answer"]:
            return False, user_id
        conn.execute(
            "UPDATE lifecycle_events SET answer = ?, answered_at = CURRENT_TIMESTAMP WHERE id = ?",
            (answer, event["id"]),
        )
        return True, user_id


def _record_rating_answer(telegram_id: int, answer: str) -> tuple[bool, int | None]:
    """Save one current answer; legacy numeric buttons are no longer accepted."""
    if answer not in RATING_CHOICES:
        return False, None
    with get_db() as conn:
        row = conn.execute("SELECT id FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if not row:
            return False, None
        user_id = int(row["id"])
        event = _rating_event(conn, telegram_id)
        if not event or event["answer"]:
            return False, user_id
        conn.execute(
            "UPDATE lifecycle_events SET answer = ?, answered_at = CURRENT_TIMESTAMP WHERE id = ?",
            (answer, event["id"]),
        )
        return True, user_id


def _reset_rating_answer(telegram_id: int) -> bool:
    """Let a user undo a provisional free-text choice and choose again."""
    with get_db() as conn:
        event = _rating_event(conn, telegram_id)
        if not event or str(event["answer"] or "").split(":", 1)[0] not in {"other", "service"}:
            return False
        conn.execute("UPDATE lifecycle_events SET answer=NULL, answered_at=NULL WHERE id=?", (event["id"],))
        return True


def _record_rating_detail(telegram_id: int, details: str) -> bool:
    details = details.strip()[:500]
    if not details:
        return False
    with get_db() as conn:
        event = _rating_event(conn, telegram_id)
        if not event or event["answer"] not in {"other", "service"}:
            return False
        conn.execute(
            "UPDATE lifecycle_events SET answer=?, answered_at=CURRENT_TIMESTAMP WHERE id=?",
            (f"{event['answer']}: {details}", event["id"]),
        )
        return True


@router.callback_query(F.data.startswith("lifecycle_rating:"))
async def lifecycle_rating(callback: CallbackQuery):
    answer = callback.data.rsplit(":", 1)[-1]
    if answer == "back":
        if _reset_rating_answer(callback.from_user.id):
            await callback.message.edit_caption(**RATING_MESSAGE.as_caption_kwargs(), reply_markup=rating_keyboard())
            await callback.answer("Выберите другой вариант")
        else:
            await callback.answer("Этот опрос уже закрыт")
        return
    if answer in {"1", "3", "5"}:
        await callback.message.edit_caption(**RATING_MESSAGE.as_caption_kwargs(), reply_markup=rating_keyboard())
        await callback.answer("Выберите ответ в обновлённом опросе")
        return
    saved, _ = _record_rating_answer(callback.from_user.id, answer)
    await callback.answer(None if saved else "Этот опрос уже закрыт")
    if saved:
        if answer in {"other", "service"}:
            await callback.message.edit_caption(
                **Text(Bold("Расскажите подробнее"), "\n\nОтветьте на вопрос ниже или выберите другой вариант.").as_caption_kwargs(),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Изменить ответ", callback_data="lifecycle_rating:back")],
                ]),
            )
            # Keep the matching phrases below so replies to earlier prompts also work.
            prompt = ("Напишите, что именно стоит улучшить."
                      if answer == "other" else "Напишите, какой сайт или приложение не работает.")
            await callback.message.answer(
                prompt,
                reply_markup=ForceReply(input_field_placeholder="Коротко опишите проблему"),
            )
        else:
            await callback.message.edit_caption(**RATING_THANK_YOU.as_caption_kwargs(), reply_markup=None)


@router.message(F.reply_to_message.text.contains("что именно стоит улучшить") | F.reply_to_message.text.contains("какой сайт или приложение"))
async def lifecycle_rating_details(message: Message):
    if _record_rating_detail(message.from_user.id, message.text or ""):
        await message.answer("Спасибо за подробности.")
    else:
        await message.answer("Ответить на этот вопрос уже нельзя. Вернитесь к опросу.")


@router.callback_query(F.data.startswith("lifecycle_winback:"))
async def lifecycle_winback(callback: CallbackQuery):
    reason = callback.data.rsplit(":", 1)[-1]
    saved, user_id = _record_answer(callback.from_user.id, "expired_winback", reason)
    if not saved or user_id is None:
        await callback.answer("Этот опрос уже закрыт", show_alert=True)
        return
    with get_db() as conn:
        key = conn.execute(
            "SELECT id FROM vpn_keys WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1", (user_id,)
        ).fetchone()
    extended = False
    if key:
        key_id = int(key["id"])
        extended = extend_vpn_key(key_id, 3)
        await extend_key_on_server(key_id, 3)
    await callback.answer()
    if extended:
        result = Text(Bold("Подписку продлили на 3 дня"), "\n\nСпасибо за отзыв.")
        action = InlineKeyboardButton(text="Моя подписка", callback_data="my_keys", style="primary")
    else:
        result = Text(Bold("Отзыв сохранён"), "\n\nНе удалось добавить 3 дня. Напишите в поддержку.")
        action = InlineKeyboardButton(text="Помощь", callback_data="bot_help", style="primary")
    await callback.message.edit_caption(
        **result.as_caption_kwargs(),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[action]]),
    )
    if reason == "competitor":
        await callback.message.answer(
            "Если хотите, напишите название VPN и почему вы его выбрали.",
            reply_markup=ForceReply(input_field_placeholder="Название VPN и причина выбора"),
        )


@router.callback_query(F.data == "lifecycle_offer:reason")
async def lifecycle_offer_reason(callback: CallbackQuery):
    """Open the existing reason survey from a trial conversion offer."""
    await callback.answer()
    await callback.message.edit_caption(**WINBACK_MESSAGE.as_caption_kwargs(), reply_markup=winback_keyboard())


@router.message(F.reply_to_message.text.contains("название VPN"))
async def lifecycle_competitor_details(message: Message):
    details = (message.text or "").strip()[:500]
    if not details:
        return
    with get_db() as conn:
        conn.execute("""
            UPDATE lifecycle_events SET answer = 'competitor: ' || ?
            WHERE user_id=(SELECT id FROM users WHERE telegram_id=?)
              AND event_key='expired_winback' AND answer='competitor'
        """, (details, message.from_user.id))
    await message.answer("Спасибо за подробности.")
