"""
Клавиатуры для пользовательской части бота.

Inline-клавиатуры для обычных пользователей.
"""
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu_kb(is_admin: bool = False, show_trial: bool = False, show_referral: bool = False) -> InlineKeyboardMarkup:
    """
    Главное меню пользователя.
    
    Args:
        is_admin: Показывать ли кнопку админ-панели
        show_trial: Показывать ли кнопку «Пробная подписка»
        show_referral: Показывать ли кнопку «Реферальная система»
    """
    builder = InlineKeyboardBuilder()
    
    # Первая строка: Мои подписки
    builder.row(
        InlineKeyboardButton(text="Моя подписка", callback_data="my_keys")
    )
    
    # Вторая строка: Купить подписку
    builder.row(
        InlineKeyboardButton(text="💳 Купить подписку", callback_data="buy_key")
    )
    
    # Третья строка: Партнерская программа (если включена)
    if show_referral:
        builder.row(
            InlineKeyboardButton(text="🤝 Партнерская программа", callback_data="referral_system")
        )
    
    # Четвертая строка: О сервисе
    builder.row(
        InlineKeyboardButton(text="ℹ️ О сервисе", callback_data="help")
    )
    
    # Пробная подписка - УДАЛЕНО (теперь показывается в стартовом сообщении)
    
    # Админ-панель (если админ)
    if is_admin:
        builder.row(
            InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="admin_panel")
        )
    
    return builder.as_markup()



def help_kb(
    news_link: str, 
    support_link: str, 
    news_hidden: bool = False, 
    support_hidden: bool = False,
    news_name: str = "Новости",
    support_name: str = "Поддержка"
) -> InlineKeyboardMarkup:
    """
    Клавиатура справки с внешними ссылками.
    
    Args:
        news_link: Ссылка на канал новостей
        support_link: Ссылка на чат поддержки
        news_hidden: Скрыта ли кнопка новостей
        support_hidden: Скрыта ли кнопка поддержки
        news_name: Название кнопки новостей
        support_name: Название кнопки поддержки
    """
    builder = InlineKeyboardBuilder()
    
    # Формируем ряд с кнопками-ссылками (только нескрытые)
    visible_buttons = []
    if not news_hidden:
        visible_buttons.append(InlineKeyboardButton(text=news_name, url=news_link))
    if not support_hidden:
        visible_buttons.append(InlineKeyboardButton(text=support_name, url=support_link))
    
    if visible_buttons:
        builder.row(*visible_buttons)
    
    # На главную
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def support_kb(support_link: str) -> InlineKeyboardMarkup:
    """
    Клавиатура с кнопкой поддержки и возвратом на главную.
    
    Args:
        support_link: Ссылка на поддержку
    """
    builder = InlineKeyboardBuilder()
    
    builder.row(
        InlineKeyboardButton(text="💬 Support", url=support_link)
    )
    
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def buy_key_kb(
    crypto_url: str = None,
    crypto_mode: str = 'standard',
    crypto_configured: bool = False,
    stars_enabled: bool = False,
    cards_enabled: bool = False,
    yookassa_qr_enabled: bool = False,
    order_id: str = None,
    show_balance_button: bool = False,
    demo_enabled: bool = False
) -> InlineKeyboardMarkup:
    """
    Клавиатура для страницы «Купить ключ».
    УСТАРЕЛА - используется только для обратной совместимости.
    Новая логика: buy_key -> tariff_select_kb -> payment_method_kb

    Args:
        crypto_url: URL для оплаты криптой (только для стандартного режима)
        crypto_mode: Режим интеграции с Ya.Seller ('simple' или 'standard')
        crypto_configured: Настроена ли крипто-оплата
        stars_enabled: Показывать ли кнопку оплаты Stars
        cards_enabled: Показывать ли кнопку оплаты картой ЮКасса
        yookassa_qr_enabled: Показывать ли кнопку QR-оплаты через ЮКассу
        order_id: ID созданного ордера (для оптимизации Stars/Cards)
        show_balance_button: Показывать ли кнопку «Использовать баланс»
    """
    builder = InlineKeyboardBuilder()

    # Кнопки оплаты (показываем только включённые методы)
    # USDT
    if crypto_configured:
        if crypto_mode == 'simple':
            cb_data = f"pay_crypto:{order_id}" if order_id else "pay_crypto"
            builder.row(InlineKeyboardButton(text="🪙 Оплатить USDT", callback_data=cb_data))
        elif crypto_url:
            builder.row(InlineKeyboardButton(text="🪙 Оплатить USDT", url=crypto_url))

    # Stars — переход к выбору тарифа
    if stars_enabled:
        cb_data = f"pay_stars:{order_id}" if order_id else "pay_stars"
        builder.row(
            InlineKeyboardButton(text="⭐ Оплатить звёздами", callback_data=cb_data)
        )

    # Карты (Telegram Payments) — переход к выбору тарифа
    if cards_enabled:
        cb_data = f"pay_cards:{order_id}" if order_id else "pay_cards"
        builder.row(
            InlineKeyboardButton(text="💳 Оплатить картой", callback_data=cb_data)
        )

    # QR ЮКасса — переход к выбору тарифа
    if yookassa_qr_enabled:
        builder.row(
            InlineKeyboardButton(text="📱 QR-оплата (Карта/СБП)", callback_data="pay_qr")
        )

    # Демо оплата (РФ) — переход к выбору тарифа
    if demo_enabled:
        cb_data = f"demo_tariffs:{order_id}" if order_id else "demo_tariffs"
        builder.row(
            InlineKeyboardButton(text="🏦 Демо оплата (РФ карта)", callback_data=cb_data)
        )

    # Кнопка «Использовать баланс» — только при выполнении всех трёх условий
    # (is_referral_enabled + reward_type='balance' + personal_balance > 0)
    # На этом экране больше ничего про баланс не показывать
    if show_balance_button:
        builder.row(
            InlineKeyboardButton(text="💎 Использовать баланс", callback_data="pay_use_balance")
        )

    # Кнопка «На главную» — последний ряд
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )

    return builder.as_markup()


def payment_method_kb(
    tariff_id: int,
    crypto_url: str = None,
    crypto_mode: str = 'standard',
    crypto_configured: bool = False,
    stars_enabled: bool = False,
    cards_enabled: bool = False,
    yookassa_qr_enabled: bool = False,
    order_id: str = None,
    show_balance_button: bool = False,
    demo_enabled: bool = False,
    has_promocode: bool = False,
    auto_renew: bool = False,
    recurring_available: bool = False,
    heleket_enabled: bool = False,
    cryptobot_enabled: bool = False,
) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора способа оплаты для конкретного тарифа.

    Args:
        tariff_id: ID выбранного тарифа
        crypto_url: URL для оплаты криптой (только для стандартного режима)
        crypto_mode: Режим интеграции с Ya.Seller ('simple' или 'standard')
        crypto_configured: Настроена ли крипто-оплата
        stars_enabled: Показывать ли кнопку оплаты Stars
        cards_enabled: Показывать ли кнопку оплаты картой ЮКасса
        yookassa_qr_enabled: Показывать ли кнопку QR-оплаты через ЮКассу
        order_id: ID созданного ордера
        show_balance_button: Показывать ли кнопку «Использовать баланс»
        demo_enabled: Показывать ли демо-оплату
        has_promocode: Уже применен промокод (скрывает кнопку промокода)
    """
    builder = InlineKeyboardBuilder()

    # Единый порядок с WebApp: СБП → карта → криптовалюта.
    if yookassa_qr_enabled:
        builder.row(InlineKeyboardButton(
            text="⚡ СБП",
            callback_data=f"sc:0:{tariff_id}:{order_id}",
            style="primary",
        ))

    if cards_enabled:
        builder.row(InlineKeyboardButton(
            text="💳 Картой",
            callback_data=f"pay_cards_tariff:{tariff_id}:{order_id}",
        ))

    if heleket_enabled:
        cb = f"pay_heleket:{tariff_id}:{order_id}" if order_id else f"pay_heleket:{tariff_id}"
        builder.row(InlineKeyboardButton(
            text="🪙 Crypto · USDT и др.",
            callback_data=cb,
        ))

    if cryptobot_enabled:
        cb = f"pay_cbot:{tariff_id}:{order_id}" if order_id else f"pay_cbot:{tariff_id}"
        builder.row(InlineKeyboardButton(
            text="💠 CryptoBot",
            callback_data=cb,
        ))

    if crypto_configured:
        if crypto_mode == 'simple':
            builder.row(
                InlineKeyboardButton(
                    text="₿ Криптовалютой",
                    callback_data=f"pay_crypto_tariff:{tariff_id}:{order_id}"
                )
            )
        elif crypto_url:
            builder.row(
                InlineKeyboardButton(text="₿ Криптовалютой", url=crypto_url)
            )

    # Stars
    if stars_enabled:
        builder.row(
            InlineKeyboardButton(
                text="⭐ Оплатить звёздами",
                callback_data=f"pay_stars_tariff:{tariff_id}:{order_id}"
            )
        )

    # Демо оплата
    if demo_enabled:
        builder.row(
            InlineKeyboardButton(
                text="🏦 Демо оплата (РФ карта)", 
                callback_data=f"demo_pay_tariff:{tariff_id}:{order_id}"
            )
        )

    # Использовать баланс
    if show_balance_button:
        balance_callback = f"pay_balance_tariff:{tariff_id}"
        if order_id:
            balance_callback = f"balance_pay:{tariff_id}:0:{order_id}"
        builder.row(
            InlineKeyboardButton(
                text="💎 Использовать баланс", 
                callback_data=balance_callback
            )
        )
    
    # Использовать промокод (только если еще не применен)
    if not has_promocode:
        builder.row(
            InlineKeyboardButton(
                text="🎟️ Использовать промокод",
                callback_data=f"use_promocode:{tariff_id}:{order_id}"
            )
        )

    # Назад к списку тарифов
    builder.row(
        InlineKeyboardButton(text="◀️ Назад", callback_data="buy_key")
    )
    
    # На главную
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )

    return builder.as_markup()


def balance_payment_kb(
    tariff_id: int,
    key_id: int = None,
    balance_cents: int = 0,
    tariff_price_cents: int = 0,
    balance_to_deduct: int = 0,
    remaining_cents: int = 0,
    cards_enabled: bool = False,
    yookassa_qr_enabled: bool = False,
    cards_via_yookassa_direct: bool = False,
    order_id: str = None
) -> InlineKeyboardMarkup:
    """
    Клавиатура оплаты с учётом баланса.
    
    Показывается когда referral_reward_type='balance' и personal_balance > 0.
    
    ВАЖНО: Только рублёвые методы доплаты (Cards/QR), без Stars/Crypto!
    
    Логика минимальных сумм:
    - QR (ЮKassa напрямую): минимум 1 ₽ — всегда доступен
    - Card через Telegram Payments: минимум ~100 ₽ (10000 копеек)
    - Card через ЮKassa напрямую (webhook): минимум 1 ₽
    
    Args:
        tariff_id: ID выбранного тарифа
        key_id: ID ключа при продлении (None для нового ключа)
        balance_cents: Баланс пользователя в копейках
        tariff_price_cents: Цена тарифа в копейках
        balance_to_deduct: Сколько будет списано с баланса
        remaining_cents: Сколько нужно доплатить
        cards_enabled: Доступна ли оплата Картами
        yookassa_qr_enabled: Доступна ли QR-оплата
        cards_via_yookassa_direct: True если карты через ЮKassa напрямую (минимум 1₽),
                                   False если через Telegram Payments (минимум ~100₽)
        order_id: ID заказа (для промокодов)
    """
    builder = InlineKeyboardBuilder()
    
    can_pay_full = remaining_cents == 0
    
    if can_pay_full:
        suffix = f":{tariff_id}:{key_id}" if key_id else f":{tariff_id}"
        builder.row(
            InlineKeyboardButton(
                text="💎 Оплатить балансом",
                callback_data=f"pay_with_balance{suffix}"
            )
        )
    else:
        available_methods = []
        
        if yookassa_qr_enabled:
            available_methods.append('qr')
        
        if cards_enabled:
            if cards_via_yookassa_direct:
                available_methods.append('card')
            elif remaining_cents >= 10000:
                available_methods.append('card')
        
        if 'card' in available_methods:
            builder.row(
                InlineKeyboardButton(
                    text="💳 Доплатить картой",
                    callback_data=f"pay_card_balance:{tariff_id}:{key_id if key_id else '0'}"
                )
            )
        
        if 'qr' in available_methods:
            builder.row(
                InlineKeyboardButton(
                    text="📱 Доплатить по QR (СБП)",
                    callback_data=f"pay_qr_balance:{tariff_id}:{key_id if key_id else '0'}:{order_id if order_id else '0'}"
                )
            )
    
    back_cb = f"key_renew:{key_id}" if key_id else "buy_key"
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb)
    )
    
    return builder.as_markup()


def tariff_select_kb(tariffs: list, back_callback: str = "buy_key", order_id: str = None, is_cards: bool = False, is_crypto: bool = False, is_balance: bool = False, is_qr: bool = False, groups_data: list = None, is_demo: bool = False, is_select_only: bool = False, select_callback_prefix: str = "select_tariff", select_callback_suffix: str = "") -> InlineKeyboardMarkup:
    """
    Клавиатура выбора тарифа для оплаты Stars, Картами, Криптой или Балансом.
    
    Args:
        tariffs: Список тарифов из БД (используется только если groups_data=None)
        back_callback: Callback для кнопки «Назад»
        order_id: ID существующего ордера (для оптимизации)
        is_cards: True если выбор тарифа для оплаты картой
        is_crypto: True если выбор тарифа для оплаты криптой (простой режим)
        is_balance: True если выбор тарифа для оплаты с баланса
        is_qr: True если выбор тарифа для QR-оплаты (ЮКасса)
        is_demo: True если выбор тарифа для демонстрационной РФ оплаты
        is_select_only: True если просто выбор тарифа (без привязки к способу оплаты)
        select_callback_prefix: Префикс callback для режима is_select_only
                                (по умолчанию 'select_tariff' — покупка;
                                 'key_renew_tariff' — продление)
        select_callback_suffix: Доп. суффикс callback для is_select_only
                                (например ':{key_id}' при продлении)
        groups_data: Список dict с ключами 'group' и 'tariffs' для группировки.
                     Если None — tariffs отображаются без группировки.
    """
    builder = InlineKeyboardBuilder()
    
    def _add_tariff_buttons(tariff_list):
        """Добавляет кнопки тарифов в builder."""
        for tariff in tariff_list:
            # Если is_select_only - показываем все тарифы с callback select_tariff
            if is_select_only:
                # Определяем цену для отображения
                price_rub = tariff.get('price_rub', 0)
                if price_rub and price_rub > 0:
                    price_display = f"{price_rub} ₽"
                else:
                    price_usd = tariff['price_cents'] / 100
                    price_str = f"{price_usd:g}".replace('.', ',')
                    price_display = f"${price_str}"
                
                duration_days = int(tariff.get("duration_days") or 0)
                months = max(1, round(duration_days / 30))
                icon = {1: "🔹", 3: "⭐", 6: "💎", 12: "👑"}.get(months, "✨")
                monthly = ""
                if price_rub and price_rub > 0 and months > 1:
                    monthly = f" · {round(price_rub / months)} ₽/мес"
                text = f"{icon} {months} мес. · {price_display}{monthly}"
                cb_data = f"{select_callback_prefix}{select_callback_suffix}:{tariff['id']}"
                
                builder.row(
                    InlineKeyboardButton(text=text, callback_data=cb_data)
                )
                continue
            
            # Старая логика для конкретных способов оплаты
            if is_crypto:
                price_usd = tariff['price_cents'] / 100
                price_str = f"{price_usd:g}".replace('.', ',')
                price_display = f"${price_str}"
                prefix = "crypto_pay"
                emoji = '🪙'
            elif is_cards:
                price_rub = tariff.get('price_rub')
                if price_rub is None or price_rub <= 1:
                    continue
                price_display = f"{price_rub} ₽"
                prefix = "cards_pay"
                emoji = '💳'
            elif is_demo:
                price_rub = tariff.get('price_rub')
                if price_rub is None or price_rub <= 1:
                    continue
                price_display = f"{price_rub} ₽"
                prefix = "demo_pay_tariff"
                emoji = '🏦'
            elif is_qr:
                price_rub = tariff.get('price_rub')
                if price_rub is None or price_rub <= 0:
                    continue
                price_display = f"{price_rub} ₽"
                prefix = "qr_pay"
                emoji = '📱'
            elif is_balance:
                price_rub = tariff.get('price_rub')
                if price_rub is None or price_rub <= 1:
                    continue
                price_display = f"{price_rub} ₽"
                prefix = "balance_pay"
                emoji = '💎'
            else:
                price_display = f"{tariff['price_stars']} звёзд"
                prefix = "stars_pay"
                emoji = '⭐'
                
            cb_data = f"{prefix}:{tariff['id']}:{order_id}" if order_id else f"{prefix}:{tariff['id']}"
            
            builder.row(
                InlineKeyboardButton(
                    text=f"{emoji} {tariff['name']} — {price_display}",
                    callback_data=cb_data
                )
            )
    
    if groups_data:
        # Группированный режим: заголовки + тарифы
        for group_item in groups_data:
            group = group_item['group']
            group_tariffs = group_item['tariffs']
            
            if not group_tariffs:
                continue
            
            # Заголовок группы (кнопка-noop)
            builder.row(
                InlineKeyboardButton(
                    text=f"📂⬇ {group['name']}",
                    callback_data="noop"
                )
            )
            _add_tariff_buttons(group_tariffs)
    else:
        # Обычный режим без группировки
        _add_tariff_buttons(tariffs)
    
    builder.row(
        InlineKeyboardButton(text="← Назад", callback_data=back_callback),
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def back_button_kb(back_callback: str = "start") -> InlineKeyboardMarkup:
    """Клавиатура с кнопкой 'На главную'."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data=back_callback)
    )
    return builder.as_markup()


def back_and_home_kb(back_callback: str) -> InlineKeyboardMarkup:
    """
    Клавиатура с кнопками 'Назад' и 'На главную'.
    
    Args:
        back_callback: Callback для кнопки 'Назад'
    """
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback),
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    return builder.as_markup()


def cancel_kb(cancel_callback: str) -> InlineKeyboardMarkup:
    """
    Клавиатура с кнопкой 'Отмена'.
    
    Args:
        cancel_callback: Callback для кнопки 'Отмена'
    """
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_callback)
    )
    return builder.as_markup()


def my_keys_list_kb(keys: list) -> InlineKeyboardMarkup:
    """
    Клавиатура со списком ключей пользователя.
    
    Args:
        keys: Список ключей из get_user_keys_for_display()
    """
    builder = InlineKeyboardBuilder()
    
    for key in keys:
        # Эмодзи статуса: 🟢 активен, 🔴 истёк, ⚪ выключен
        if key['is_active']:
            status_emoji = ""
        else:
            status_emoji = ""
        
        builder.row(
            InlineKeyboardButton(
                text=f"{key['display_name']}",
                callback_data=f"key:{key['id']}"
            )
        )
    
    # Кнопка «На главную» — последний ряд
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def key_manage_kb(key_id: int, is_unconfigured: bool = False, is_active: bool = True, is_traffic_exhausted: bool = False) -> InlineKeyboardMarkup:
    """
    Клавиатура управления ключом.
    
    Args:
        key_id: ID ключа
        is_unconfigured: True, если ключ не настроен (Draft)
        is_active: True, если ключ активен (срок действия не истек)
        is_traffic_exhausted: True, если трафик исчерпан
    """
    builder = InlineKeyboardBuilder()
    
    # Для активных подписок показываем кнопку "Показать подписку"
    if is_active and not is_unconfigured and not is_traffic_exhausted:
        builder.row(
            InlineKeyboardButton(text="🔗 Показать подписку", callback_data=f"key:{key_id}")
        )
    
    # Для неактивных или с исчерпанным трафиком - кнопка продлить
    if not is_active or is_traffic_exhausted:
        builder.row(
            InlineKeyboardButton(text="📈 Продлить", callback_data=f"key_renew:{key_id}")
        )
    
    # Для ненастроенных - кнопка настроить
    if is_unconfigured:
        builder.row(
            InlineKeyboardButton(text="⚙️ Настроить", callback_data=f"key_replace:{key_id}")
        )
    
    # Последний ряд: Мои подписки и На главную
    builder.row(
        InlineKeyboardButton(text="Моя подписка", callback_data="my_keys"),
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def key_show_kb(key_id: int = None) -> InlineKeyboardMarkup:
    """
    Клавиатура на странице отображения ключа (QR-код).
    Теперь универсальная.
    """
    return key_issued_kb()


def key_renew_tariff_list_kb(tariffs: list, key_id: int) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора тарифа для продления подписки (первый шаг).
    После выбора тарифа показываются способы оплаты.
    
    Args:
        tariffs: Список активных тарифов
        key_id: ID ключа для продления
    """
    builder = InlineKeyboardBuilder()
    
    for tariff in tariffs:
        # Показываем цену в рублях если есть, иначе в долларах
        if tariff.get('price_rub') and tariff['price_rub'] > 0:
            price_display = f"{tariff['price_rub']} ₽"
        else:
            price_usd = tariff['price_cents'] / 100
            price_str = f"{price_usd:g}".replace('.', ',')
            price_display = f"${price_str}"
        
        builder.row(
            InlineKeyboardButton(
                text=f"📦 {tariff['name']} ({tariff['duration_days']} дн.) — {price_display}",
                callback_data=f"key_renew_tariff:{key_id}:{tariff['id']}"
            )
        )
    
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data=f"key:{key_id}"),
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def renew_tariff_select_kb(tariffs: list, key_id: int, order_id: str = None, is_cards: bool = False, is_crypto: bool = False, is_balance: bool = False, is_qr: bool = False, is_demo: bool = False) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора тарифа для продления ключа (для Stars, Карт или Баланса).
    
    Args:
        tariffs: Список активных тарифов
        key_id: ID ключа для продления
        order_id: ID ордера (для оптимизации)
        is_cards: True если выбор тарифа для оплаты картой
        is_crypto: True если выбор тарифа для оплаты криптой (простой режим)
        is_balance: True если выбор тарифа для оплаты с баланса
        is_qr: True если выбор тарифа для QR-оплаты (ЮКасса)
        is_demo: True если выбор тарифа для демонстрационной РФ оплаты
    """
    builder = InlineKeyboardBuilder()
    
    for tariff in tariffs:
        if is_crypto:
            price_usd = tariff['price_cents'] / 100
            price_str = f"{price_usd:g}".replace('.', ',')
            price_display = f"${price_str}"
            prefix = "renew_pay_crypto"
            emoji = '🪙'
        elif is_cards:
            price_rub = tariff.get('price_rub')
            if price_rub is None or price_rub <= 1:
                continue
            price_display = f"{price_rub} ₽"
            prefix = "renew_pay_cards"
            emoji = '💳'
        elif is_qr:
            price_rub = tariff.get('price_rub')
            if price_rub is None or price_rub <= 0:
                continue
            price_display = f"{price_rub} ₽"
            prefix = "renew_pay_qr"
            emoji = '📱'
        elif is_demo:
            price_rub = tariff.get('price_rub')
            if price_rub is None or price_rub <= 1:
                continue
            price_display = f"{price_rub} ₽"
            prefix = "renew_demo_pay"
            emoji = '🏦'
        elif is_balance:
            price_rub = tariff.get('price_rub')
            if price_rub is None or price_rub <= 1:
                continue
            price_display = f"{price_rub} ₽"
            prefix = "balance_pay"
            emoji = '💎'
        else:
            price_display = f"{tariff['price_stars']} звёзд"
            prefix = "renew_pay_stars"
            emoji = '⭐'
            
        if is_balance:
            cb_data = f"{prefix}:{tariff['id']}:{key_id}"
        else:
            cb_data = f"{prefix}:{key_id}:{tariff['id']}"
        if order_id:
            cb_data += f":{order_id}"
            
        builder.row(
            InlineKeyboardButton(
                text=f"{emoji} {tariff['name']} — {price_display}",
                callback_data=cb_data
            )
        )
    
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data=f"key_renew:{key_id}"),
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def renew_payment_method_kb(
    key_id: int,
    tariff_id: int = None,
    crypto_url: str = None,
    crypto_mode: str = 'standard',
    crypto_configured: bool = False,
    stars_enabled: bool = False,
    cards_enabled: bool = False,
    yookassa_qr_enabled: bool = False,
    show_balance_button: bool = False,
    demo_enabled: bool = False,
    order_id: str = None,
    has_promocode: bool = False,
    auto_renew: bool = False,
    recurring_available: bool = False,
    heleket_enabled: bool = False,
    cryptobot_enabled: bool = False,
) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора способа оплаты для продления.

    Args:
        key_id: ID ключа
        tariff_id: ID выбранного тарифа (если уже выбран)
        crypto_url: URL для оплаты криптой (с placeholder тарифом)
        crypto_mode: Режим интеграции с Ya.Seller ('simple' или 'standard')
        crypto_configured: Настроена ли крипто-оплата
        stars_enabled: Доступна ли оплата Stars
        cards_enabled: Доступна ли оплата Картами
        yookassa_qr_enabled: Доступна ли QR-оплата через ЮКассу
        show_balance_button: Показывать ли кнопку «Использовать баланс»
        demo_enabled: Доступна ли демо-оплата
        order_id: ID заказа (для промокодов)
        has_promocode: Уже применен промокод (скрывает кнопку промокода)
    """
    builder = InlineKeyboardBuilder()

    # Единый порядок с WebApp: СБП → карта → криптовалюта.
    if yookassa_qr_enabled:
        callback_data = (f"sc:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_pay_qr:{key_id}:{tariff_id}") if tariff_id else f"renew_qr_tariff:{key_id}"
        builder.row(InlineKeyboardButton(text="⚡ СБП", callback_data=callback_data, style="primary"))

    if cards_enabled:
        callback_data = (f"renew_pay_cards:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_pay_cards:{key_id}:{tariff_id}") if tariff_id else f"renew_cards_tariff:{key_id}"
        builder.row(InlineKeyboardButton(text="💳 Картой", callback_data=callback_data))

    if heleket_enabled:
        if tariff_id:
            cb = f"renew_heleket:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_heleket:{key_id}:{tariff_id}"
        else:
            cb = f"key_renew:{key_id}"
        builder.row(InlineKeyboardButton(text="🪙 Crypto · USDT и др.", callback_data=cb))

    if cryptobot_enabled:
        if tariff_id:
            cb = f"renew_cbot:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_cbot:{key_id}:{tariff_id}"
        else:
            cb = f"key_renew:{key_id}"
        builder.row(InlineKeyboardButton(text="💠 CryptoBot", callback_data=cb))

    if crypto_configured:
        if crypto_mode == 'simple':
            if tariff_id:
                builder.row(
                    InlineKeyboardButton(text="₿ Криптовалютой", callback_data=f"renew_pay_crypto:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_pay_crypto:{key_id}:{tariff_id}")
                )
            else:
                builder.row(
                    InlineKeyboardButton(text="₿ Криптовалютой", callback_data=f"renew_crypto_tariff:{key_id}")
                )
        elif crypto_url:
            builder.row(
                InlineKeyboardButton(text="₿ Криптовалютой", url=crypto_url)
            )

    # Stars
    if stars_enabled:
        if tariff_id:
            builder.row(
                InlineKeyboardButton(
                    text="⭐ Оплатить звёздами",
                    callback_data=f"renew_pay_stars:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_pay_stars:{key_id}:{tariff_id}"
                )
            )
        else:
            builder.row(
                InlineKeyboardButton(
                    text="⭐ Оплатить звёздами",
                    callback_data=f"renew_stars_tariff:{key_id}"
                )
            )

    # Демо оплата (РФ)
    if demo_enabled:
        if tariff_id:
            builder.row(
                InlineKeyboardButton(
                    text="🏦 Демо оплата (РФ карта)",
                    callback_data=f"renew_demo_pay:{key_id}:{tariff_id}:{order_id}" if order_id else f"renew_demo_pay:{key_id}:{tariff_id}"
                )
            )
        else:
            builder.row(
                InlineKeyboardButton(
                    text="🏦 Демо оплата (РФ карта)",
                    callback_data=f"renew_demo_tariffs:{key_id}"
                )
            )

    # Кнопка «Использовать баланс»
    if show_balance_button:
        if tariff_id:
            balance_callback = f"balance_pay:{tariff_id}:{key_id}"
            if order_id:
                balance_callback = f"balance_pay:{tariff_id}:{key_id}:{order_id}"
            builder.row(
                InlineKeyboardButton(text="💎 Использовать баланс", callback_data=balance_callback)
            )
        else:
            builder.row(
                InlineKeyboardButton(text="💎 Использовать баланс", callback_data=f"pay_use_balance:{key_id}")
            )
    
    # Кнопка «Использовать промокод» (только если еще не применен)
    if tariff_id and not has_promocode:
        builder.row(
            InlineKeyboardButton(
                text="🎟️ Использовать промокод",
                callback_data=f"use_promocode_renew:{key_id}:{tariff_id}:{order_id}" if order_id else f"use_promocode_renew:{key_id}:{tariff_id}"
            )
        )

    # Последний ряд: назад и на главную
    if tariff_id:
        # Если тариф выбран - возвращаемся к выбору тарифа
        builder.row(
            InlineKeyboardButton(text="⬅️ Назад", callback_data=f"key_renew:{key_id}"),
            InlineKeyboardButton(text="🏠 На главную", callback_data="start")
        )
    else:
        # Если тариф не выбран - возвращаемся к ключу
        builder.row(
            InlineKeyboardButton(text="⬅️ Назад", callback_data=f"key:{key_id}"),
            InlineKeyboardButton(text="🏠 На главную", callback_data="start")
        )

    return builder.as_markup()


# ============================================================================
# ЗАМЕНА КЛЮЧА
# ============================================================================

def replace_server_list_kb(servers: list, key_id: int) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора сервера для замены ключа.
    
    Args:
        servers: Список серверов
        key_id: ID ключа
    """
    builder = InlineKeyboardBuilder()
    
    for server in servers:
        # Для пользователя не показываем сложные детали, только имя и статус
        status_emoji = "" if server.get('is_active') else "🔴"
        text = f"{server['name']}"
        
        builder.row(
            InlineKeyboardButton(
                text=text,
                callback_data=f"replace_server:{server['id']}"
            )
        )
    
    builder.row(
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"key:{key_id}")
    )
    
    return builder.as_markup()


def replace_inbound_list_kb(inbounds: list, key_id: int) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора протокола для замены ключа.
    
    Args:
        inbounds: Список inbound
        key_id: ID ключа
    """
    builder = InlineKeyboardBuilder()
    
    for inbound in inbounds:
        remark = inbound.get('remark', 'VPN') or "VPN"
        protocol = inbound.get('protocol', 'vless').upper()
        text = f"{remark} ({protocol})"
        
        builder.row(
            InlineKeyboardButton(
                text=text,
                callback_data=f"replace_inbound:{inbound['id']}"
            )
        )
    
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data=f"key_replace:{key_id}")
    )
    
    return builder.as_markup()


def replace_confirm_kb(key_id: int) -> InlineKeyboardMarkup:
    """
    Клавиатура подтверждения замены.
    
    Args:
        key_id: ID ключа
    """
    builder = InlineKeyboardBuilder()
    
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, заменить",
            callback_data="replace_confirm"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"key:{key_id}"
        )
    )
    
    return builder.as_markup()

# ============================================================================
# НОВЫЙ КЛЮЧ (ПОСЛЕ ОПЛАТЫ)
# ============================================================================

def new_key_server_list_kb(servers: list) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора сервера для создания нового ключа.
    
    Args:
        servers: Список серверов
    """
    builder = InlineKeyboardBuilder()
    
    for server in servers:
        status_emoji = "" if server.get('is_active') else "🔴"
        text = f"{server['name']}"
        
        builder.row(
            InlineKeyboardButton(
                text=text,
                callback_data=f"new_key_server:{server['id']}"
            )
        )
    
    # Кнопка «На главную» — на случай если передумал (ключ можно создать потом через поддержку, 
    # но логика бота пока этого не предусматривает -> pending order останется paid но без vpn_key_id.
    # TODO: Реализовать "досоздание" ключа позже.
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def new_key_inbound_list_kb(inbounds: list) -> InlineKeyboardMarkup:
    """
    Клавиатура выбора протокола для создания нового ключа.
    
    Args:
        inbounds: Список inbound
    """
    builder = InlineKeyboardBuilder()
    
    for inbound in inbounds:
        remark = inbound.get('remark', 'VPN') or "VPN"
        protocol = inbound.get('protocol', 'vless').upper()
        text = f"{remark} ({protocol})"
        
        builder.row(
            InlineKeyboardButton(
                text=text,
                callback_data=f"new_key_inbound:{inbound['id']}"
            )
        )
    
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_server_select") # спец. callback для возврата
    )
    
    return builder.as_markup()


def key_issued_kb() -> InlineKeyboardMarkup:
    """
    Универсальная клавиатура после выдачи или при показе ключа (QR-код).
    
    Layout:
    1. Инструкция | Мои ключи
    2. На главную
    """
    builder = InlineKeyboardBuilder()
    
    # Первый ряд
    builder.row(
        InlineKeyboardButton(text="📄 Инструкция", callback_data="device_instructions"),
        InlineKeyboardButton(text="Моя подписка", callback_data="my_keys")
    )
    
    # Второй ряд
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    
    return builder.as_markup()


def device_instructions_kb() -> InlineKeyboardMarkup:
    """
    Клавиатура выбора устройства для инструкции.
    
    Layout:
    1. Apple
    2. Android
    3. Windows
    4. Назад | На главную
    """
    builder = InlineKeyboardBuilder()
    
    builder.row(
        InlineKeyboardButton(text="Apple", callback_data="instruction_apple")
    )
    builder.row(
        InlineKeyboardButton(text="Android", callback_data="instruction_android")
    )
    builder.row(
        InlineKeyboardButton(text="Windows", callback_data="instruction_windows")
    )
    builder.row(
        InlineKeyboardButton(text="Назад", callback_data="my_keys"),
        InlineKeyboardButton(text="На главную", callback_data="start")
    )
    
    return builder.as_markup()


def instruction_apple_kb() -> InlineKeyboardMarkup:
    """
    Клавиатура для инструкции Apple с кнопками скачивания Hiddify.
    УСТАРЕЛА - используется только для обратной совместимости.
    Новая логика генерирует клавиатуру прямо в обработчике.
    """
    builder = InlineKeyboardBuilder()
    
    # Кнопка скачивания Hiddify
    builder.row(
        InlineKeyboardButton(text="📥 Скачать Hiddify", url="https://apps.apple.com/app/hiddify-proxy-vpn/id6596777532")
    )
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data="device_instructions")
    )
    
    return builder.as_markup()


def instruction_android_kb() -> InlineKeyboardMarkup:
    """
    Клавиатура для инструкции Android с кнопками скачивания Hiddify.
    УСТАРЕЛА - используется только для обратной совместимости.
    Новая логика генерирует клавиатуру прямо в обработчике.
    """
    builder = InlineKeyboardBuilder()
    
    # Кнопка скачивания Hiddify
    builder.row(
        InlineKeyboardButton(text="📥 Скачать Hiddify", url="https://play.google.com/store/apps/details?id=app.hiddify.com")
    )
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data="device_instructions")
    )
    
    return builder.as_markup()


def instruction_windows_kb() -> InlineKeyboardMarkup:
    """
    Клавиатура для инструкции Windows с кнопкой скачивания НАРР.
    """
    builder = InlineKeyboardBuilder()
    
    # Кнопка скачивания НАРР
    builder.row(
        InlineKeyboardButton(text="1️⃣Скачать НАРР", url="https://github.com/hiddify/hiddify-next/releases/latest")
    )
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data="device_instructions")
    )
    
    return builder.as_markup()


def trial_sub_kb() -> InlineKeyboardMarkup:
    """
    Клавиатура экрана «Пробная подписка».

    Две кнопки:
    - Активировать (trial_activate)
    - На главную (start)
    """
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Активировать", callback_data="trial_activate")
    )
    builder.row(
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    return builder.as_markup()


# ============================================================================
# QR-ОПЛАТА ЮКАССА (direct API)
# ============================================================================

def yookassa_qr_kb(
    order_id: str,
    back_callback: str = "buy_key",
    qr_url: str = None,
    amount_rub: float | None = None,
) -> InlineKeyboardMarkup:
    """
    Клавиатура страницы QR-оплаты ЮКассы.

    Args:
        order_id: Наш внутренний order_id
        back_callback: Каллбэк для кнопки «Назад»
        qr_url: Ссылка на оплату (URL)
    """
    builder = InlineKeyboardBuilder()
    
    if qr_url:
        amount_label = f" {amount_rub:g} ₽" if amount_rub is not None else ""
        builder.row(
            InlineKeyboardButton(text=f"💳 Оплатить{amount_label} через СБП", url=qr_url)
        )
    builder.row(
        InlineKeyboardButton(text="✕ Отменить", callback_data=back_callback),
    )
    return builder.as_markup()


def crypto_payment_kb(
    order_id: str,
    payment_url: str,
    gateway: str,
    back_callback: str = "buy_key",
    amount_rub: float | None = None,
) -> InlineKeyboardMarkup:
    """Клавиатура счёта криптовалютой (Heleket или CryptoBot)."""
    builder = InlineKeyboardBuilder()
    amount_label = f" {amount_rub:g} ₽" if amount_rub is not None else ""
    if gateway == "cryptobot":
        pay_label = f"💠 Оплатить{amount_label} в CryptoBot"
    else:
        pay_label = f"🪙 Оплатить{amount_label} криптой"
    if payment_url:
        builder.row(InlineKeyboardButton(text=pay_label, url=payment_url, style="primary"))
    builder.row(InlineKeyboardButton(text="✅ Проверить оплату", callback_data=f"check_crypto:{order_id}"))
    builder.row(InlineKeyboardButton(text="✕ Отменить", callback_data=back_callback))
    return builder.as_markup()


# renew_yookassa_qr_tariff_kb и qr_tariff_select_kb удалены —
# QR-оплата теперь использует общие renew_tariff_select_kb(is_qr=True) и tariff_select_kb(is_qr=True)


def referral_menu_kb() -> InlineKeyboardMarkup:
    """Клавиатура для раздела реферальной системы."""
    builder = InlineKeyboardBuilder()
    
    builder.row(
        InlineKeyboardButton(text="⬅️ Назад", callback_data="start"),
        InlineKeyboardButton(text="🏠 На главную", callback_data="start")
    )
    return builder.as_markup()

