"""Telegram profile text, generated from the current public trial settings."""

from database.db_settings import get_trial_days, is_trial_enabled
from bot.utils.referral_text import referral_days as day_label


def build_bot_descriptions() -> tuple[str, str]:
    """Return short and full descriptions for Telegram Bot Info."""
    short = "VPN для телефона и компьютера. Управляйте подпиской и устройствами прямо в Telegram."
    full = (
        "ArcVPN — одна подписка для телефона и компьютера.\n\n"
        "Подключите VPN в личном кабинете. Там можно добавить устройство, "
        "выбрать тариф и написать в поддержку."
    )
    days = get_trial_days() if is_trial_enabled() else 0
    if days > 0:
        offer = f"\n\n🎁 Новым пользователям — {day_label(days)} бесплатно."
        if len(full + offer) <= 512:
            full += offer
    return short, full
