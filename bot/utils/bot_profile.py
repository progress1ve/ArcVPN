"""Telegram Bot Info. The short profile bio is managed separately in BotFather."""

from database.db_settings import get_trial_days, is_trial_enabled


def build_bot_description() -> str:
    details = (
        "В личном кабинете можно подключить телефон и компьютер, "
        "продлить подписку или написать в поддержку."
    )
    days = get_trial_days() if is_trial_enabled() else 0
    if days > 0:
        # «В течение» requires the genitive, including for 1, 21, 31…
        unit = "дня" if days % 10 == 1 and days % 100 != 11 else "дней"
        description = f"Попробуйте ArcVPN бесплатно в течение {days} {unit}.\n\n{details}"
        if len(description) <= 512:
            return description
    return details
