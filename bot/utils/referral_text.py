"""Shared Russian day labels for referral offers."""


def referral_days(value: int) -> str:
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
