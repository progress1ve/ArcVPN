"""Verify the chat checkout without creating a real order or provider payment."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.types import InlineKeyboardMarkup

from bot.keyboards import user as keyboards
from bot.utils import payment_flow_ui as ui


PLAN = {
    "id": 13, "name": "Стандарт · 3 мес.", "product_code": "standard",
    "period_months": 3, "duration_days": 90, "price_rub": 641,
    "device_limit": 4, "lte_quota_gb": 27, "traffic_limit_gb": 0,
}


def buttons(markup):
    return [button for row in markup.inline_keyboard for button in row]


def test_catalog_uses_the_same_variant_for_limits_and_monthly_price():
    plans = [PLAN, dict(PLAN, id=14, period_months=12, price_rub=2280, device_limit=11, lte_quota_gb=60)]
    assert buttons(ui.tariff_product_keyboard(plans))[0].text == "⭐ Стандарт · от 190 ₽/мес"
    assert ui.tariff_comparison(plans) == [("Тариф", "Устройств", "LTE"), ("Стандарт", "11", "60 ГБ")]
    assert ui.plan_limits(plans[1]) == "11 устройств · 60 ГБ LTE"
    assert ui.plan_limits({"device_limit": 21, "lte_quota_gb": 0}) == "21 устройство · без LTE"
    assert ui.plan_limits({}) == ""
    assert buttons(ui.tariff_product_keyboard([{"duration_days": 7, "price_rub": 59}]))[0].text == "⭐ Стандарт · от 59 ₽"


def test_period_keyboard_keeps_full_totals_and_exact_routes():
    plans = [PLAN, {"id": 17, "duration_days": 7, "price_cents": 180}]
    buy = buttons(keyboards.tariff_select_kb(plans, is_select_only=True))
    assert [(b.text, b.callback_data) for b in buy[:2]] == [
        ("3 месяца · 641 ₽", "select_tariff:13"), ("7 дней · $1,8", "select_tariff:17"),
    ]
    renew = keyboards.tariff_select_kb(
        plans, is_select_only=True, select_callback_prefix="key_renew_tariff", select_callback_suffix=":8",
    )
    assert buttons(renew)[0].callback_data == "key_renew_tariff:8:13"
    assert ui.period_label({"duration_days": 360}) == "12 месяцев"


def term_plans(code="standard", prices=(145, 399, 759, 1469)):
    return [
        dict(PLAN, id=i, product_code=code, price_rub=price, period_months=months,
             duration_days=365 if months == 12 else months * 30)
        for i, (months, price) in enumerate(zip((1, 3, 6, 12), prices), start=1)
    ]


@pytest.mark.parametrize("code,prices,savings,percent", [
    ("economy", (93, 259, 499, 931), ("20 ₽", "59 ₽", "185 ₽"), (7, 10, 16)),
    ("standard", (145, 399, 759, 1469), ("36 ₽", "111 ₽", "271 ₽"), (8, 12, 15)),
    ("family", (345, 939, 1789, 3389), ("96 ₽", "281 ₽", "751 ₽"), (9, 13, 18)),
])
def test_savings_use_full_period_prices_and_round_percent_down(code, prices, savings, percent):
    comparison = ui.period_comparison(term_plans(code, prices))
    assert comparison.table[1] == ("1 мес.", f"{prices[0]} ₽", "—")
    assert tuple(row[2] for row in comparison.table[2:]) == savings
    assert comparison.percentages == dict(zip((2, 3, 4), percent))
    assert savings[-1] in comparison.note and "помесячно" in comparison.note


@pytest.mark.parametrize("change", [
    {"product_code": "family"}, {"group_id": 88}, {"device_limit": 8},
    {"lte_quota_gb": 10}, {"lte_cycle_days": 60}, {"traffic_limit_gb": 500},
    {"price_rub": 0, "price_cents": 400}, {"period_months": 0, "duration_days": 7},
    {"period_months": 1},
])
def test_no_saving_claim_for_incomparable_terms(change):
    month, quarter = term_plans()[:2]
    assert ui.period_comparison([month, dict(quarter, **change)]) is None


def test_no_claim_without_savings_or_one_month_reference():
    plans = term_plans(prices=(100, 300, 610, 1200))
    assert ui.period_comparison(plans) is None
    assert ui.period_comparison(term_plans()[1:]) is None
    assert ui.period_comparison([]) is None
    assert ui.period_comparison(plans[:1]) is None


def test_saving_not_calculated_from_rounded_monthly_value_or_longest_term():
    plans = term_plans(prices=(145.50, 436.50, 759, 1790))
    comp = ui.period_comparison(plans[::-1])
    assert comp.table[1:] == [
        ("12 мес.", "≈149 ₽", "—"), ("6 мес.", "≈127 ₽", "114 ₽"),
        ("3 мес.", "≈146 ₽", "—"), ("1 мес.", "145,5 ₽", "—"),
    ]
    assert "6 месяцев" in comp.note and "114 ₽" in comp.note
    assert comp.percentages == {3: 13}
    assert "127 ₽/мес" in buttons(ui.tariff_product_keyboard(plans))[0].text


@pytest.mark.parametrize("target", ["new", "8"])
@pytest.mark.parametrize("fallback", [False, True])
def test_both_term_screens_compare_prices_and_preserve_every_callback(monkeypatch, target, fallback):
    from aiogram.exceptions import TelegramBadRequest
    from bot.handlers.user.tariffs import select_product_handler
    from database import requests

    plans = term_plans()
    monkeypatch.setattr(requests, "get_all_tariffs", lambda include_hidden: plans + term_plans("family"))
    message = SimpleNamespace(
        chat=SimpleNamespace(type="private"), photo=None, video=None, document=None,
        animation=None, edit_text=AsyncMock(), edit_media=AsyncMock(),
    )
    if fallback:
        message.edit_text.side_effect = TelegramBadRequest(method=None, message="unsupported")
    callback = SimpleNamespace(data=f"select_product:standard:{target}", message=message, answer=AsyncMock())
    asyncio.run(select_product_handler(callback))
    callback.answer.assert_awaited_once()
    if fallback:
        args = message.edit_media.await_args.kwargs
        caption = args["media"].caption
        assert "12 мес. · ≈122 ₽ · 271 ₽" in caption and "помесячно" in caption
        rows = args["reply_markup"].inline_keyboard
        choices = [row[0] for row in rows[:-2]]
        nav = rows[-2:]
    else:
        args = message.edit_text.await_args.kwargs
        blocks = args["rich_message"].blocks
        assert blocks[0].photo.media.path.name == "arc-tariffs-v3.png"
        assert "271 ₽" in str(blocks[2].text) and "помесячно" in str(blocks[2].text)
        table, = [b for b in blocks if b.type == "table"]
        assert table.is_compact and [[c.text for c in row] for row in table.cells] == [
            ["Срок", "В месяц", "Экономия"], ["1 мес.", "145 ₽", "—"],
            ["3 мес.", "133 ₽", "36 ₽"], ["6 мес.", "≈127 ₽", "111 ₽"],
            ["12 мес.", "≈122 ₽", "271 ₽"],
        ]
        choices = [b for block in blocks if block.type == "buttons" for b in block.buttons]
        nav = args["reply_markup"].inline_keyboard
    assert [b.text for b in choices] == [
        "1 месяц · 145 ₽", "3 месяца · 399 ₽ · −8%",
        "6 месяцев · 759 ₽ · −12%", "12 месяцев · 1 469 ₽ · −15%",
    ]
    prefix = "select_tariff" if target == "new" else "key_renew_tariff:8"
    assert [b.callback_data for b in choices] == [f"{prefix}:{p['id']}" for p in plans]
    (back,), (home,) = nav
    assert back.callback_data == ("buy_key" if target == "new" else "key_renew:8")
    assert home.callback_data == "start" and home.text == "🏠 На главную"


def test_discount_amount_matches_sbp_receipt_and_pay_button():
    summary = ui._format_payment_context_text(PLAN, key={"id": 8}, discount_rub=50)
    receipt = ui.sbp_payment_text(PLAN, 591, 50, True, renewal=True)
    for page in [summary, receipt]:
        assert "Стандарт · 3 месяца" in page and "4 устройства · 27 ГБ LTE" in page
        assert "Скидка по промокоду −50 ₽" in page and "К оплате 591 ₽" in page
        assert "Я оплатил" not in page
    assert "С автопродлением" in receipt
    assert "Разовая оплата" in ui.sbp_payment_text(PLAN, 641, 0, False, renewal=False)
    back = "payment_return:8:13:TEST"
    pay, ret = buttons(keyboards.yookassa_qr_kb("TEST", back, "https://example.test/pay", 591))
    assert pay.url == "https://example.test/pay" and "591 ₽" in pay.text
    assert ret.callback_data == back and ret.text == "К способам оплаты"
    assert ui.rubles(1201.75) == "1 201,75 ₽"
    assert "&lt;тариф&gt;" in ui.order_summary({"name": "<тариф>"}, "10 ₽")


@pytest.mark.parametrize("renew", [False, True])
def test_payment_methods_follow_configuration_and_keep_order(renew):
    options = dict(tariff_id=13, order_id="TEST", cards_enabled=True, yookassa_qr_enabled=True)
    def render(**extra):
        if renew:
            return buttons(keyboards.renew_payment_method_kb(key_id=8, **options, **extra))
        return buttons(keyboards.payment_method_kb(**options, **extra))

    rows = render()
    assert [b.text for b in rows[:3]] == ["🏦 СБП", "💳 Банковская карта", "🎟 Ввести промокод"]
    assert [b.callback_data for b in rows[:3]] == (
        ["sc:8:13:TEST", "renew_pay_cards:8:13:TEST", "use_promocode_renew:8:13:TEST"]
        if renew else ["sc:0:13:TEST", "pay_cards_tariff:13:TEST", "use_promocode:13:TEST"]
    )
    assert rows[-1].callback_data == "start" and len(rows) == 5
    assert len(render(has_promocode=True)) == 4


def test_sbp_consent_labels_and_both_choices(monkeypatch):
    from bot.handlers.user.payments import yookassa

    edit = AsyncMock()
    monkeypatch.setattr(yookassa, "show_menu", edit)
    cb = SimpleNamespace(data="sc:8:13:TEST", message=object(), answer=AsyncMock())
    asyncio.run(yookassa.sbp_recurring_confirmation(cb))
    text = edit.await_args.args[1]
    assert edit.await_args.kwargs["inline_from"] == -1
    actions = buttons(edit.await_args.kwargs["markup"])
    assert "регулярные списания" in text and "Пользовательским соглашением" in text
    assert "«" + actions[0].text + "»" in text
    assert [b.callback_data for b in actions] == [
        "sr:1:8:13:TEST", "sr:0:8:13:TEST", "payment_return:8:13:TEST",
    ]
    assert actions[1].text == "Оплатить один раз"


@pytest.mark.parametrize("action,expected", [
    ("buy", "activate_free_sub:13:TEST:10"),
    ("renew", "activate_free_renew:8:13:10"),
])
def test_zero_total_is_serializable_and_explains_manual_help(monkeypatch, action, expected):
    import database.requests as db
    from bot.handlers.user import promocode, start

    monkeypatch.setattr(promocode, "get_message_text_for_storage", lambda *args: "test")
    monkeypatch.setattr(promocode, "get_user_internal_id", lambda _: 123)
    promo = {"id": 10, "discount_type": "percent", "discount_percent": 100}
    monkeypatch.setattr(promocode, "is_promocode_valid", lambda *_: (True, None, promo))
    monkeypatch.setattr(db, "get_tariff_by_id", lambda _: PLAN)
    prepare = Mock(return_value={"order_id": "TEST"})
    monkeypatch.setattr(db, "prepare_payment_order", prepare)
    message = SimpleNamespace(from_user=SimpleNamespace(id=1), answer=AsyncMock(), delete=AsyncMock())
    state = SimpleNamespace(get_data=AsyncMock(return_value={
        "promocode_action": action, "promocode_tariff_id": 13, "promocode_key_id": 8,
    }), clear=AsyncMock())
    asyncio.run(promocode.process_promocode_input(message, state))
    assert prepare.call_args.kwargs["discount_rub"] == 641
    assert "К оплате 0 ₽" in message.answer.await_args.args[0]
    markup = message.answer.await_args.kwargs["reply_markup"]
    assert isinstance(markup, InlineKeyboardMarkup)
    assert [b.callback_data for b in buttons(markup)] == [expected, "start"]
    state.clear.assert_awaited_once()

    help_screen = AsyncMock()
    monkeypatch.setattr(start, "show_fallback_help", help_screen)
    cb = SimpleNamespace(data=expected, message=object(), answer=AsyncMock())
    handler = promocode.activate_free_subscription if action == "buy" else promocode.activate_free_renewal
    asyncio.run(handler(cb))
    assert "поддержке" in cb.answer.await_args.args[0]
    help_screen.assert_awaited_once_with(cb.message)
    prepare.assert_called_once()


def test_manual_review_does_not_claim_activation_or_show_draft(monkeypatch):
    from bot.handlers.user.payments import base

    edit = AsyncMock()
    monkeypatch.setattr(base, "safe_edit_or_send", edit)
    order = {"fulfillment_status": "manual_review", "fulfillment_error": "internal testing detail"}
    asyncio.run(base.finalize_payment_ui(object(), object(), "Подписка активирована", order, 1))
    text = edit.await_args.args[1]
    assert "Повторно платить не нужно" in text and "Подписка активирована" not in text
    assert "internal testing detail" not in text
    assert [b.callback_data for b in buttons(edit.await_args.kwargs["reply_markup"])] == ["bot_help", "start"]


@pytest.mark.parametrize("renew", [False, True])
def test_sbp_handoff_keeps_total_return_path_and_consent(monkeypatch, renew):
    import database.requests as db
    from bot.handlers.user.payments import yookassa
    from bot.services import billing

    order = {
        "order_id": "TEST", "discount_rub": 50,
        "payment_type": "yookassa_qr", "auto_renew_requested": renew,
    }
    monkeypatch.setattr(db, "get_tariff_by_id", lambda _: PLAN)
    monkeypatch.setattr(db, "get_user_internal_id", lambda _: 123)
    monkeypatch.setattr(db, "get_key_details_for_user", lambda *_: {"display_name": "Test"})
    monkeypatch.setattr(db, "get_setting", lambda *_: "1")
    monkeypatch.setattr(db, "prepare_payment_order", lambda **_: order)
    monkeypatch.setattr(db, "save_yookassa_payment_id", Mock())
    link = "https://example.test/pay"
    payment = AsyncMock(return_value={"yookassa_payment_id": "mock", "qr_url": link})
    monkeypatch.setattr(billing, "create_yookassa_qr_payment", payment)
    edit = AsyncMock()
    msg = SimpleNamespace(
        chat=SimpleNamespace(type="private"), edit_text=edit,
        photo=None, video=None, document=None, animation=None,
    )

    cb = SimpleNamespace(
        data="renew_pay_qr:8:13:TEST" if renew else "pay_qr_tariff:13:TEST",
        message=msg, from_user=SimpleNamespace(id=1), answer=AsyncMock(),
        bot=SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(username="test"))),
    )
    asyncio.run(yookassa.renew_qr_create(cb) if renew else yookassa.pay_qr_handler(cb))
    assert payment.await_args.kwargs["amount_rub"] == 591
    assert payment.await_args.kwargs["save_payment_method"] is renew
    blocks = edit.await_args.kwargs["rich_message"].blocks
    assert "591 ₽" in str(blocks[1].text)
    assert ("С автопродлением" if renew else "Разовая оплата") in str(blocks[1].text)
    pay, = blocks[-1].buttons
    ret, = buttons(edit.await_args.kwargs["reply_markup"])
    assert pay.url == link and "591 ₽" in pay.text
    assert ret.callback_data == ("payment_return:8:13:TEST" if renew else "payment_return:0:13:TEST")


def test_card_invoice_has_pay_first_and_keeps_discount_in_kopecks(monkeypatch):
    import database.requests as db
    from bot.handlers.user.payments import yookassa

    monkeypatch.setattr(db, "get_tariff_by_id", lambda _: PLAN)
    monkeypatch.setattr(db, "get_user_internal_id", lambda _: 123)
    monkeypatch.setattr(db, "get_setting", lambda *_: "test")
    monkeypatch.setattr(db, "prepare_payment_order", lambda **_: {"order_id": "TEST", "discount_rub": 50})
    invoice = AsyncMock()
    cb = SimpleNamespace(
        data="pay_cards_tariff:13:TEST", from_user=SimpleNamespace(id=1), answer=AsyncMock(),
        message=SimpleNamespace(answer_invoice=invoice, delete=AsyncMock()),
        bot=SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(first_name="test"))),
    )
    asyncio.run(yookassa.pay_cards_handler(cb))
    fields = invoice.await_args.kwargs
    assert fields["currency"] == "RUB" and fields["prices"][0].amount == 59100
    assert fields["payload"] == "vpn_key:TEST"
    pay, ret = buttons(fields["reply_markup"])
    assert pay.pay is True and "591 ₽" in pay.text
    assert ret.callback_data == "pay_cards:TEST"
