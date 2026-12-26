from unittest.mock import Mock

import pytest

from bot.utils import bot_profile


DETAILS = (
    "В личном кабинете можно подключить телефон и компьютер, "
    "продлить подписку или написать в поддержку."
)


@pytest.mark.parametrize("days, label", [
    (1, "1 дня"), (2, "2 дней"), (11, "11 дней"), (21, "21 дня"),
    (25, "25 дней"), (111, "111 дней"),
])
def test_bot_profile_uses_trial_days(monkeypatch, days, label):
    monkeypatch.setattr(bot_profile, "is_trial_enabled", lambda: True)
    monkeypatch.setattr(bot_profile, "get_trial_days", lambda: days)
    full = bot_profile.build_bot_description()
    assert full == f"Попробуйте ArcVPN бесплатно в течение {label}.\n\n{DETAILS}"
    assert len(full) <= 512


def test_bot_profile_without_trial(monkeypatch):
    monkeypatch.setattr(bot_profile, "is_trial_enabled", lambda: False)
    days = Mock()
    monkeypatch.setattr(bot_profile, "get_trial_days", days)
    assert bot_profile.build_bot_description() == DETAILS
    days.assert_not_called()


@pytest.mark.parametrize("days", [0, 10**512])
def test_bot_profile_omits_empty_or_oversized_offer(monkeypatch, days):
    monkeypatch.setattr(bot_profile, "is_trial_enabled", lambda: True)
    monkeypatch.setattr(bot_profile, "get_trial_days", lambda: days)
    assert bot_profile.build_bot_description() == DETAILS
