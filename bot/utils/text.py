from aiogram.types import Message, InputMediaPhoto, LinkPreviewOptions
from aiogram.exceptions import TelegramBadRequest
from typing import Literal, Optional, Union
import logging

logger = logging.getLogger(__name__)


def escape_html(text: str) -> str:
    """Экранирование спецсимволов для HTML parse_mode."""
    if not text:
        return ""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def get_message_text_for_storage(
    message: Message,
    text_type: Literal['html', 'plain'] = 'html'
) -> str:
    """Извлекает текст из сообщения для сохранения в БД.
    
    Поддерживает как обычные текстовые сообщения (html_text/text),
    так и медиа-сообщения (html_caption/caption).
    
    Args:
        text_type: 'html' — тексты с форматированием (использует html_text/html_caption),
                   'plain' — технические значения (URL, секреты, числа).
    """
    if text_type == 'html':
        # html_text сохраняет форматирование пользователя в HTML-тегах
        if message.html_text:
            return message.html_text.strip()
        if message.text:
            return message.text.strip()
        if hasattr(message, 'html_caption') and message.html_caption:
            return message.html_caption.strip()
        if message.caption:
            return message.caption.strip()
        return ""
    else:  # plain
        if message.text:
            return message.text.strip()
        if message.caption:
            return message.caption.strip()
        return ""


async def safe_edit_or_send(
    message: Message,
    text: str = None,
    reply_markup=None,
    photo: Optional[Union[str, object]] = None,
    show_web_page_preview: bool = False,
    force_new: bool = False,
) -> Message:
    """Универсальная функция редактирования/отправки сообщения.
    
    parse_mode='HTML' зашит внутри — вызывающий код не может передать другой режим.
    
    Автоматически определяет тип текущего сообщения и целевой формат,
    выбирая оптимальную стратегию:
    
    - текст → текст: edit_text
    - медиа → текст: отправить текст, затем убрать старое медиа
    - текст или медиа → фото: edit_media с подписью
    
    Обрабатывает ошибки Telegram API:
    - 'there is no text in the message to edit'
    - 'message is not modified'
    
    Args:
        message: Сообщение для редактирования
        text: Текст сообщения (или caption для медиа)
        reply_markup: Клавиатура
        photo: Фото (file_id, URL или InputFile). Если передано — отправляем медиа-сообщение
    """
    is_current_media = bool(message.photo or message.video or message.document or message.animation)
    want_media = photo is not None
    
    # Отключаем превью ссылок по умолчанию. Включаем только если show_web_page_preview=True
    link_preview = LinkPreviewOptions(is_disabled=not show_web_page_preview)
    
    async def send_new():
        if want_media:
            return await message.answer_photo(
                photo=photo, caption=text, reply_markup=reply_markup, parse_mode="HTML",
            )
        return await message.answer(
            text=text, reply_markup=reply_markup, parse_mode="HTML",
            link_preview_options=link_preview,
        )

    if force_new or getattr(getattr(message, "from_user", None), "is_bot", None) is False:
        return await send_new()

    if want_media or not is_current_media:
        try:
            if want_media:
                return await message.edit_media(
                    media=InputMediaPhoto(media=photo, caption=text, parse_mode="HTML"),
                    reply_markup=reply_markup,
                )
            return await message.edit_text(
                text=text, reply_markup=reply_markup, parse_mode="HTML",
                link_preview_options=link_preview,
            )
        except TelegramBadRequest as exc:
            detail = str(exc).lower()
            if "message is not modified" in detail:
                return message
            if not any(reason in detail for reason in (
                "there is no text in the message", "message can't be edited",
                "there is no media in the message", "message to edit not found",
                "type of message content cannot be changed",
            )):
                raise

    # Оставляем старые действия доступными, пока Telegram не подтвердит отправку.
    result = await send_new()
    try:
        await message.delete()
    except Exception:
        logger.debug("Could not remove the previous bot screen")
    return result
