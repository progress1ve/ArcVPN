"""Small, shared primitives for private ArcVPN chat screens."""
import logging
import os
import re
from html import unescape
from pathlib import Path

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto,
    InputRichBlockBlockQuotation, InputRichBlockButtons, InputRichBlockParagraph,
    InputRichBlockPhoto, InputRichBlockSectionHeading, InputRichMessage,
    Message, RichMessageButton, RichTextBold, WebAppInfo,
)

from bot.utils.text import safe_edit_or_send

logger = logging.getLogger(__name__)


# Original full-width 16:9 artwork, shared by rich and photo menus.
BANNERS = {
    "cabinet": "arc-cabinet-v10.png",
    "subscription": "arc-subscription-v4.png",
    "referral": "arc-referral-v5.png",
    "settings": "arc-settings-v4.png",
    "help": "arc-help-v3.png",
    "tariffs": "arc-tariffs-v3.png",
    "payment": "arc-payment-v5.png",
}


def banner(section: str, caption: str = "") -> FSInputFile | None:
    path = Path(__file__).resolve().parents[1] / "assets" / BANNERS[section]
    return FSInputFile(path) if len(caption) <= 1024 and path.is_file() else None


def app_button(text: str, screen: str = "", *, primary: bool = False) -> InlineKeyboardButton:
    import config

    base = os.getenv("WEBAPP_URL", config.SUBSCRIPTION_URL).rstrip("/")
    target = f"{base}/app/" + (f"?screen={screen}" if screen else "")
    return InlineKeyboardButton(
        text=text, web_app=WebAppInfo(url=target), style="primary" if primary else None,
    )


def button(text: str, callback: str, *, primary: bool = False) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text, callback_data=callback, style="primary" if primary else None,
    )


def keyboard(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(row) for row in rows if row])


def with_lte_balance(key: dict | None, telegram_id: int) -> dict | None:
    """Read the same base + unexpired purchased allowance as the cabinet."""
    if not key or not key.get("is_active") or not telegram_id:
        return key
    from database.db_webapp import refresh_lte_cycle

    try:
        usage = refresh_lte_cycle(telegram_id)
        return {**key, "lte_quota_gb": usage["lte_quota_gb"], "lte_used_bytes": usage["lte_used_bytes"]}
    except Exception:
        logger.warning("LTE balance unavailable for the subscription screen")
        return {**key, "lte_quota_gb": None, "lte_used_bytes": None}


def lte_line(key: dict) -> str:
    """LTE is a separate allowance. Missing telemetry is not a zero balance."""
    if key.get("lte_quota_gb") is None:
        return "Остаток LTE · <b>—</b>"
    quota = max(0, int(key["lte_quota_gb"]))
    if not quota:
        return "LTE не входит в тариф"
    if key.get("lte_used_bytes") is None:
        return "Остаток LTE · <b>—</b>"
    remaining = max(0, quota * 1024**3 - max(0, int(key["lte_used_bytes"])))
    if not remaining:
        return "Трафик LTE закончился"
    if remaining < 1024**3:
        value = f"{max(1, round(remaining / 1024**2))} МБ"
    else:
        value = f"{remaining / 1024**3:.1f}".removesuffix(".0").replace(".", ",")
    return f"Остаток LTE · <b>{value} из {quota} ГБ</b>"


def _bold_parts(line: str):
    """Only for our own small templates. Never parse editable or user-supplied HTML."""
    parts = re.split(r"<b>([^<>]+)</b>", line)
    return [
        RichTextBold(text=unescape(t)) if i % 2 else unescape(t)
        for i, t in enumerate(parts) if t
    ]


def rich_menu(text: str, markup: InlineKeyboardMarkup, photo=None) -> InputRichMessage:
    """Compile the same trusted menu copy and actions into native Bot API 10.3 blocks."""
    blocks = []
    if photo is not None:
        blocks.append(InputRichBlockPhoto(photo=InputMediaPhoto(media=photo, parse_mode=None)))
    for i, part in enumerate(text.split("\n\n")):
        if not part:
            continue
        if not i and re.fullmatch(r"<b>[^<>]+</b>", part):
            blocks.append(InputRichBlockSectionHeading(size=3, text=unescape(part[3:-4])))
        elif part.startswith("<blockquote>") and part.endswith("</blockquote>"):
            inner = part.removeprefix("<blockquote>").removesuffix("</blockquote>")
            blocks.append(InputRichBlockBlockQuotation(
                blocks=[InputRichBlockParagraph(text=_bold_parts(inner))]
            ))
        else:
            blocks.append(InputRichBlockParagraph(text=_bold_parts(part)))
    for row in markup.inline_keyboard:
        blocks.append(InputRichBlockButtons(buttons=[
            RichMessageButton(
                text=b.text, callback_data=b.callback_data, url=b.url,
                web_app=b.web_app, style=b.style, copy_text=b.copy_text,
            ) for b in row
        ]))
    return InputRichMessage(blocks=blocks)


async def show_menu(message: Message, text: str, markup: InlineKeyboardMarkup, *,
                    photo=None, force_new=False):
    """Keep the secondary row on a regular inline keyboard, including on older clients."""
    if getattr(getattr(message, "chat", None), "type", None) == "private":
        media = any((message.photo, message.video, message.document, message.animation))
        if force_new or not media:
            first, *secondary = markup.inline_keyboard
            payload = rich_menu(text, keyboard(first), photo)
            controls = keyboard(*secondary) if secondary else None
            try:
                if force_new:
                    return await message.answer_rich(rich_message=payload, reply_markup=controls)
                return await message.edit_text(rich_message=payload, reply_markup=controls, parse_mode=None)
            except TelegramBadRequest as exc:
                if "message is not modified" in str(exc).lower():
                    return message
                # A definite rejection is safe to retry. Never double-send on timeouts.
                logger.warning("Telegram rejected the rich menu, using inline controls")
        elif media:
            # A caption cannot become a rich message with editMessageText.
            result = await show_menu(message, text, markup, photo=photo, force_new=True)
            try:
                await message.delete()
            except Exception:
                logger.debug("Could not remove previous media after sending menu")
            return result
    return await safe_edit_or_send(
        message, text, photo=photo, reply_markup=markup, force_new=force_new,
    )
