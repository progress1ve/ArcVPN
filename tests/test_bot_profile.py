from unittest.mock import Mock

import pytest

from bot.utils import bot_profile


SHORT = "VPN для телефона и компьютера. Управляйте подпиской и устройствами прямо в Telegram."
FULL = (
    "ArcVPN — одна подписка для телефона и компьютера.\n\n"
    "Подключите VPN в личном кабинете. Там можно добавить устройство, "
    "выбрать тариф и написать в поддержку."
)


@pytest.mark.parametrize("days, label", [(1, "1 день"), (2, "2 дня"), (11, "11 дней"), (25, "25 дней")])
def test_bot_profile_uses_trial_days(monkeypatch, days, label):
    monkeypatch.setattr(bot_profile, "is_trial_enabled", lambda: True)
    monkeypatch.setattr(bot_profile, "get_trial_days", lambda: days)
    short, full = bot_profile.build_bot_descriptions()
    assert short == SHORT
    assert full == FULL + f"\n\n🎁 Новым пользователям — {label} бесплатно."
    assert len(short) <= 120 and len(full) <= 512


def test_bot_profile_without_trial(monkeypatch):
    monkeypatch.setattr(bot_profile, "is_trial_enabled", lambda: False)
    days = Mock()
    monkeypatch.setattr(bot_profile, "get_trial_days", days)
    assert bot_profile.build_bot_descriptions() == (SHORT, FULL)
    days.assert_not_called()


@pytest.mark.parametrize("days", [0, 10**512])
def test_bot_profile_omits_empty_or_oversized_offer(monkeypatch, days):
    monkeypatch.setattr(bot_profile, "is_trial_enabled", lambda: True)
    monkeypatch.setattr(bot_profile, "get_trial_days", lambda: days)
    assert bot_profile.build_bot_descriptions() == (SHORT, FULL)
