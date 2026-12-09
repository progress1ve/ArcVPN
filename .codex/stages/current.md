# Рост ArcVPN — три скидки на первую подписку

## Решение владельца от 2026-12-09

25-дневный Telegram-триал. Отсчёт от подтверждённой активации в UTC, дедлайн для клиента в МСК. Через 72, 168 и 312 часов открываются соответственно 10%, 15% и 20% на 48 часов. Интервалы [72,120), [168,216), [312,360) часов. Между окнами и после последнего применяется обычная цена. Новая цепочка доступна Telegram-триалисту с действующим ключом и до первой коммерческой оплаты. Отсутствие зафиксированного трафика само по себе её не блокирует. Включение обрабатывает текущих 25-дневных Telegram-триалистов в их текущем окне. Просроченные окна не рассылаются. Прежние назначенные офферы и платежи обслуживаются до их собственного срока.

Один процент на весь первый заказ любого доступного тарифа и срока, в том числе «Свой тариф» по цене серверного расчёта. Доплата за трафик/устройства и платный триал не относятся к покупке подписки. Промокод применяется отдельно. Подписка добавляется к действующему сроку, оплата завершает цепочку. Срок и сумма зафиксированного ожидающего заказа не меняются при смене окна. Базовая цена следующего продления сохраняется.

В каждом окне Telegram отправляет до одного сообщения, если есть время до дедлайна и включены уведомления. Ожидающий скидочный заказ, блокировка и подтверждённая покупка останавливают отправку. Текст подаётся как «Успейте подключить со скидкой» с реальными процентом и временем окончания. Кнопка открывает выбор тарифа. Кабинет показывает текущий процент и срок, позволяет переключать все планы и периоды, показывает точную сумму до подтверждения. Старая кнопка может открыть текущую цену с явным обновлением условий. Обычные уведомления о продлении платных подписок сохраняются.

## Реализация и проверка

Точки изменения: движок скидок, подтверждение оплаты YooKassa, планировщик Telegram, API кабинета, экран выбора и подтверждения подписки. Миграция только аддитивная при необходимости. Проверить UTC-границы каждого окна, 25 дней и прежние назначения, корректные цены и повторные запросы СБП и карты, поздние события, сохранение остатка триала, особый тариф и минимум два разных срока, дедупликацию и блокировку рассылки. Проверить карточки и подтверждение на 360/768/1280/1600 px, смену окна в открытом кабинете и переход по старой ссылке. Выкатить код, затем включить новую цепочку отдельной настройкой. Аварийный откат через выключение её настройки с сохранением созданных заказов и прав доступа.


## Выложено 2026-12-09

- Код 82562794 и кабинет 7f4cdec2 применены в Poland. Сохранили проверенную копию SQLite v81 и применили аддитивную миграцию v82. Перезапущены bot и subscription API. Оба сервиса и nginx активны. Public health, кабинет и новые ассеты вернули HTTP 200. Выдача Telegram-триала остаётся 25 дней.
- trial_price_early_sequence_enabled = 1. Предыдущая цепочка завершает пять существующих назначений и не добавляет участников при активной новой цепочке. A/B выключен. Для новых выдач заявленная длительность фиксируется при активации независимо от последующих продлений ключа.
- 60 целевых тестов (один пропущен) и отдельно 27 тестов расчёта конструктора прошли. Проверены границы и разрывы окон, сроки, каталог, особенно годовой «Семейный» и шестимесячный «Свой тариф», СБП, карта, сохранение прежних сроков и сумм, конкурирующие запросы, отмена и повторная сверка, дедупликация и блокировка бота. Chrome проверил четыре ширины и требование повторно подтвердить актуальную цену при смене условий. Оплата проверялась с имитацией YooKassa.
- На производственной проверке после включения было ноль новых назначений, попыток отправки и отправок. Первый живой проход нового сценария зависит от достижения 72 часов после активации 25-дневного триала. Служебные журналы после запуска сервисов без ошибок схемы и блокировок БД.
- Откат: выключить trial_price_early_sequence_enabled. База и созданные заказы остаются. При откате цены старый флаг оставлен для соблюдения старых назначений. Для отката исходников — revert двух runtime-коммитов и перезапуск затронутых сервисов. Восстановление копии БД при штатном отключении не требуется.
- Следующий разбор по фактам — сколько назначений, отправок, оплаченных первых заказов и рублей пришло с каждого окна и срока. Учитывать полное окно для новых 25-дневных триалистов.

---

# Рост ArcVPN — триал 25 дней и две скидки

## 25-дневный Telegram-триал и две последовательные скидки

Решение владельца от 2026-12-09. Все новые пробные подписки Telegram рассчитаны на 25 дней. Сайт показывает фактический срок из публичного конфига. Описание бота использует ту же настройку. Срок действующих ключей, квота 5 ГБ по специальным профилям и отдельные предложения сайта сохраняются. Сравнение групп заменяется последовательным сценарием для подключившихся триалистов без первой коммерческой оплаты. В последние 48 часов триала становится доступен первый месяц «Стандарта» за 130,50 ₽ на 72 часа. После окончания первого окна цена составляет 116 ₽ ещё 48 часов. Бот объединяет первый оффер со штатным напоминанием и отправляет второй по одному разу. Цена округляется до копеек. Чекаут проверяет срок, цену, активный платёж и факт предыдущей оплаты. Перед деплоем проверяются миграции, повторные запросы, оба окна, частота сообщений, лендинг и кабинет. Аварийное отключение через настройку описано ниже.

Локальная проверка 25-дневного триала: 26 тестов прошли, один пропущен. Интеграционный тест выдал старому пользователю 7 дней до смены настройки, новому 25 после неё и доказал сохранение даты ранее выданного ключа. Публичный конфиг возвращает 25, обе выдачи имеют по 5 ГБ по специальным профилям. Vite собрал 184 модуля.

### Итог выкладки 2026-12-09

- 25 дней в Telegram работают с 3e02a7e8. SQLite v81. Действующие ключи и отдельный однодневный триал сайта сохранены. Приветствие объясняет условия 5 ГБ по специальным профилям и даёт кнопку помощи. Описание Telegram-бота и публичная страница используют фактический срок.
- Последовательность на сервере и в кабинете работает с e52b8876 и сборкой aba1ea4c на Poland. Настройка trial_price_sequence_enabled = 1. Старые флаги распределения по группам выключены. Подключившийся триалист без первой коммерческой оплаты видит 10% в последние 48 часов триала, если открывает кабинет или получает штатное напоминание. Срок этой цены составляет 72 часа с момента назначения, затем действуют 20% ещё 48 часов. Для обеих цен кабинет показывает срок по Москве. Ранее выданные ваучеры прежней акции сохраняются.
- Не более двух сообщений со скидкой. Уведомления учитывают настройку продлений и блокировку бота. Подтверждённая покупка прекращает предложения. Пока скидочный заказ ожидает подтверждения, следующее сообщение не отправляется. Уведомления о продлении платных подписок сохраняются.
- 48 целевых тестов прошли, один пропущен. В Chrome на ширине 360, 768, 1280 и 1600 px проверены суммы в баннере и подтверждении, обе стадии покупки с локальными данными, успешный экран и закрытие старой цены по прямой ссылке. У всех экранов отсутствовали горизонтальная прокрутка и ошибки JavaScript. Публичный конфиг возвращает 25, сайт, кабинет, новые ассеты и health ответили HTTP 200. Бот, API и nginx активны. На контрольной сверке после выкладки было пять назначений в кабинете. В журналах по этим назначениям подтверждённых промосообщений в Telegram и оплат ещё не было.
- Для аварийной остановки отключить trial_price_sequence_enabled. Это сразу снимет текущие офферы, а выданные ключи и заказы останутся в БД. Для проблем с кодом откатить оба коммита последовательности и перезапустить бот и API. Длительность новых триалов управляется отдельно через trial_days.
- На следующем месячном разборе сверить путь от активации триала до первого подключения, назначения, отправки, заказа и оплаты. Отдельно оценить число блокировок и продлений. Учитывать полное окно наблюдения после активации триала. Следующая точка работы с ботом — триал выдан, а трафика по ключу ещё нет.

### Первый запуск в Telegram

За 90 дней из 144 пользователей с подтверждённой выдачей триала у 43 нет признаков подключения. Кнопка «Подключиться» в первом сообщении должна сразу открывать штатный выбор устройства. Если выдача временно не удалась, приветствие должно вести в кабинет для восстановления доступа. Сборка c1792870 выложена, перезапущен только бот. Проверены обе ветки клавиатуры на production и переход на экран устройства в Chrome на четырёх ширинах. 52 целевых теста прошли, один пропущен. Бот, API и nginx активны. Дополнительные сообщения при первом запуске не добавлялись.

### Ориентир до вычета расходов

За сентябрь–ноябрь 2026 выручка от подписок в учёте кабинета составила 5 277,03 ₽ за 45 платящих пользователь-месяцев, или 117,27 ₽ за месяц на плательщика. Предоплата за несколько месяцев разнесена по периодам по текущим правилам кабинета. Для 5 000 / 10 000 / 15 000 ₽ в месяц при том же составе продаж нужны примерно 43 / 86 / 128 платящих пользователей в месяц. В ноябре таких было 19 и выручка составила 2 299,59 ₽. При цене «Стандарта» 145 ₽ получаются 35 / 69 / 104.

---

# Historical — Next Growth Stage: First-Purchase 10% Discount Pilot & Next-Pilot Contracts, 2026-12-09

## Goal
1. Deliver a **local, disabled-by-default** candidate for the first commercial price A/B test (`control` 145 ₽ vs `discount_10` 10% = 130,50 ₽ on first monthly Standard) without breaking the live Stage 1 pre-expiry renewal offer, its observational telemetry, access, UUIDs, subscription URLs, or existing catalog prices.
2. Prepare executable contracts for the next growth pilots:
   - Trial duration A/B (`7` vs `25` days for new Telegram users only)
   - Referral activation + first-month acquisition budget plan tied to residual surplus, prepayment reserve, and 15 000 ₽/month recognized revenue target
   - Post-10% follow-up design for a separate `15–20%` discount comparison (no escalation in code)

## Baseline
- Branch / worktree: `codex/growth-pilots` from `3f817d2f` (production Stage 1 pre-expiry offer live on Poland `5327790d`, DB v78).
- Production deploy, Git push, real payments, broadcasts, and ad purchases are **strictly out of scope** for this pass.
- No manual edits to `webapp_dist/`; build, tests, and commit are executed by Codex.

## Pilot 1 Contract — First-Purchase 10% Discount A/B (Implemented, Default OFF)

### Flags & Operating States
Stored in `settings` (seeded by additive `migration_79`, all `'0'` by default):
- `trial_price_pilot_enabled` (`'0'`): Master switch. When `'0'`, no groups are assigned, no discount is shown, and no discount is applied at checkout.
- `trial_price_pilot_enroll_new` (`'0'`): Enrollment switch. When `trial_price_pilot_enabled='1'` and `trial_price_pilot_enroll_new='0'`, new users are not assigned, while already-assigned `discount_10` users keep their original 72-hour deadline and can still redeem once.
- `trial_price_pilot_reminder_enabled` (`'0'`): Optional 24h-before-expiry Telegram reminder switch. Requires `trial_price_pilot_enabled='1'` and `trial_price_pilot_reminder_enabled='1'`. Remains `'0'` by default.

### Assignment, Pricing & Window
- **Target group**: Identical to Stage 1 connected pre-expiry trial users (active bound trial key, confirmed VPN traffic/connection on that key, 0 commercial subscription payments, not banned, no active friend subscription, `0 < remaining <= 48h`, active server monthly Standard tariff).
- **Stable group**: One immutable row per `user_id` in `first_purchase_discount_assignments` (`PRIMARY KEY (user_id)`), deterministic 50/50 split via `SHA-256("first_purchase_std1m_10pct:<user_id>")` (orthogonal to `user_id % 2` used by legacy `trial_winback_offers`).
- **Control (`control`, 0%)**: Monthly Standard at live server catalog price (currently `145 ₽` / `14500` kop).
- **Test (`discount_10`, 10%)**: 10% off first commercial purchase of monthly Standard only. Exact kopeck arithmetic via `Decimal` (`ROUND_HALF_UP`): `14500` → discount `1450` kop (`14,50 ₽`) → final `13050` kop (`130,50 ₽`), never rounded to `131 ₽`. Dynamic catalog changes automatically update both base and discounted prices.
- **Same CTA & purchase path**: Both groups see the same offer CTA structure and go through the same WebApp/YooKassa checkout flow for `Standard · 1 мес.`.
- **Window**: Real `72 hours` from `assigned_at` (`expires_at = assigned_at + 72h` UTC), displayed with exact Moscow time (`DD.MM.YYYY в HH:MM МСК`).
- **Single-use, no stacking, normal renewals**:
  - Applies strictly once per user and only to monthly Standard (`product_code='standard'`, `period_months=1`, non-custom).
  - Never stacks with promocodes or `ARCTRIAL20`.
  - Subsequent purchases and saved recurring renewals use the ordinary catalog price (`renewal_amount_cents = base_amount_cents`, `renewal_period_days = 30`).
- **Reminder (24h before end, max 1)**:
  - Integrated into hourly `_send_lifecycle_batch` in `bot/services/scheduler.py` via `send_first_purchase_discount_reminders(bot)`, gated behind `trial_price_pilot_enabled='1'` AND `trial_price_pilot_reminder_enabled='1'` (OFF by default).
  - Targets only `discount_10` users in `(expires_at - 24h, expires_at)` with zero commercial payments, not banned/blocked/friend, `notification_allowed(..., "expiry")`.
  - Uses atomic `reminder_attempt_at` stamp before send to enforce strict at-most-once delivery even across crashes/retries.
- **Metrics (14-day completed windows)**:
  - `get_first_purchase_discount_metrics(window_days=14)` reports `overall`, `control`, and `discount_10`: `assigned_users` (completed 14d window only), `immature_assigned_users`, `first_paid_users`, `first_paid_rate`, `first_paid_revenue_cents` / `first_paid_revenue_rub` (from exact `payments.amount_cents`), and `revenue_per_assigned_cents` / `revenue_per_assigned_rub`, plus honest UTC/MSK evaluation timestamps.
  - No discount escalation in code.

### Cancellation Handling & Known Dependency (`pending -> canceled`)
- **Reuse existing order pipeline**: Uses `prepare_payment_order`, `create_yookassa_qr_payment`, `api_yookassa_webhook`, `api_sbp_payment_status`, and `billing.process_payment_order`.
- **Safe release paths implemented (without mutating general `payments.status` transitions)**:
  1. Provider failure before YooKassa payment creation → immediate claim release.
  2. `GET /api/payments/sbp/<order_id>` observes provider-verified `status == 'canceled'` → releases `claimed_order_id` on `first_purchase_discount_assignments`.
  3. `POST /api/payments/yookassa/webhook` (`payment.canceled`) for `first_purchase_discount_10` verifies `get_yookassa_payment_details(provider_id)` returns `'canceled'` → releases `claimed_order_id` on `first_purchase_discount_assignments`.
- **Explicit dependency on separate `pending -> canceled` billing fix**:
  - **Reproducible case**: User in `discount_10` creates a discounted order (`claimed_order_id = order_1`) → cancels payment at YooKassa/bank → closes WebApp without calling `GET /api/payments/sbp/<order_1>` AND YooKassa `payment.canceled` webhook is lost/undelivered. Because `reconcile_yookassa_payments` currently skips any `provider_status != "succeeded"` and does not transition `pending -> canceled`, `order_1` stays `pending` and `claimed_order_id` stays held until the user polls `order_1` or the separate `pending -> canceled` reconciliation task lands.
  - Per stage rules, the general `pending -> canceled` fix is **excluded** from this stage, and the pilot remains **disabled by default**.

## Mapped Components
- `database/db_first_purchase_discount.py` (new isolated pilot module: schema, settings, deterministic assignment, exact kopeck math, atomic claim/release/redeem, reminder queue, 14-day metrics)
- `database/migrations.py` (additive `migration_79`, `LATEST_VERSION = 79`)
- `bot/services/billing.py` (exact `Decimal` / kopeck formatting in `create_yookassa_qr_payment`; idempotent `mark_discount_order_redeemed` in `apply_paid_order`)
- `subscription_api.py` (`/api/account`, `/api/payments/sbp|card`, `/api/payments/yookassa/webhook`, `/api/payments/sbp/<order_id>`, recurring renewal regular-price preservation)
- `bot/services/scheduler.py` (optional enrollment scan + default-off 24h reminder hook + `expiring_1d` test-group price reflection when pilot enabled)
- `webapp/src/lib/api.js`, `webapp/src/views/HomeFlowPreview.svelte` (exact kopeck display `130,50 ₽`, MSK deadline, non-stacking notice, same CTA/flow)
- `tests/test_first_purchase_discount_pilot.py` (unit + real SQLite migration/checkout/billing/scheduler integration suite)

## Acceptance Criteria (Pilot 1)
1. Pilot OFF by default (`trial_price_pilot_enabled='0'`, `trial_price_pilot_enroll_new='0'`, `trial_price_pilot_reminder_enabled='0'`): zero assignments, zero price changes, existing Stage 1 `trial_pre_expiry_offer` and telemetry untouched.
2. Stable 50/50 assignment per user; stopping new enrollments (`enroll_new='0'`) stops new users while honoring already-issued 72h offers until `expires_at`.
3. Exact kopeck pricing end-to-end: `145 ₽` → `130,50 ₽` (`13050` cents in DB, `"130.50"` in YooKassa `amount` and `receipt`, `130,50 ₽` in UI); dynamic catalog change (e.g., `179 ₽` → `161,10 ₽`) reflected automatically.
4. No stacking with promocodes / `ARCTRIAL20`; applies only to first monthly Standard (non-custom); next purchase and saved recurring method use ordinary `14500` cents.
5. Edge cases verified:
   - Two concurrent checkout requests → strictly 1 succeeds (`13050`), 2nd gets `409 offer_not_available`.
   - Provider-confirmed canceled payment → claim released → retry succeeds at `13050` within 72h.
   - Duplicate confirmation (`process_payment_order` × 2) → `+30d` applied once, offer sealed as redeemed.
   - Expiry (`now >= assigned_at + 72h`) → discount unavailable (`409` on explicit offer / ordinary price on normal checkout).
   - Normal payment (control or non-Standard-1m or post-first-purchase) → ordinary catalog price.
   - Payment while pilot disabled → ordinary catalog price, no assignment.
6. Reminder: max 1 reminder in final 24h only for active `discount_10` before purchase; skipped when disabled, for `control`, after purchase, or outside `(48h, 72h)`.
7. 14-day metrics: accurate `overall`, `control`, and `discount_10` completed-window counts, exact kopeck revenue, and revenue per assigned user; immature cohorts excluded from denominator.

## Risks & Rollback (Pilot 1)
- **Risks**: Additive `migration_79` adds `payments.discount_cents` (`DEFAULT 0`), default-off settings, and `first_purchase_discount_assignments`. No existing rows, UUIDs, URLs, or quotas are modified. Residual canceled-claim lock if both WebApp polling and `payment.canceled` webhook are missed (tracked under separate `pending -> canceled` task).
- **Kill switch / drain**:
  - Stop new assignments only: set `trial_price_pilot_enroll_new='0'` (existing 72h offers finish naturally).
  - Immediate hard off: set `trial_price_pilot_enabled='0'`, `trial_price_pilot_enroll_new='0'`, `trial_price_pilot_reminder_enabled='0'`.
  - Code rollback: revert commit, restart `arcvpn-bot.service` + `arcvpn-subscription.service`, keep additive schema.

---

## Next Stage Executable Contracts (Prepared, Not Implemented in Code Yet)

### Contract A — Trial 7 vs 25 Days (New Telegram Users Only)
- **Scope**: Brand-new Telegram users only (`identity_source='telegram'`, `used_trial=0`, no `trial_entitlements`, no `vpn_keys`, no commercial payments). Existing trials and email users are never modified.
- **Equal onboarding & quotas**: Both arms receive identical trial quotas (`5 GiB` LTE/XHTTP, unlimited ordinary traffic, Standard `device_limit=3`), identical Remnawave provisioning (`provision_trial_for_user`), and identical onboarding copy except the displayed trial days (`trial_welcome_text` already renders `trial_result['trial_days']`).
- **Pre-launch code prerequisites found in audit**:
  1. **Persist pre-consent start payload in SQLite**: `main.py` uses `MemoryStorage()` for FSM, so `pending_start_args` in `SubscriptionCheckMiddleware` is lost on bot restart. Persist `(telegram_id, start_payload, click_token, expires_at)` in SQLite before the legal consent gate, and accept a new `td_` prefix alongside `ad_` / `ref_`.
  2. **First-attempt duration lock**: Assign variant (`trial_7` / `trial_25`) in a dedicated `trial_duration_assignments(user_id PRIMARY KEY, variant, trial_days, click_token, source_code, assigned_at)` table BEFORE calling `provision_trial_for_user(user, trial_days_override=assigned_days)`. Retries after panel failure read the stored `trial_days`, guaranteeing exact duration on first successful provisioning and zero mutation on retries.
  3. **Campaign bonus isolation**: `start.py` runs `process_campaign_bonus(user['id'], 'entry')` right after trial creation. For experiment integrity, links entering the 7 vs 25 experiment must have `entry_bonus_days=0` (and exclude users arriving from campaigns with `entry_bonus_days > 0` from the experiment cohort so arms stay strictly `7` vs `25`).
  4. **Neutralize stale bot profile description**: `main.py` line 85 currently hardcodes `"🎁 Новым пользователям — 5 дней бесплатно."` — update before launch so users do not see conflicting numbers.
  5. **Early purchase preservation**: Already verified in `billing.py` (`_apply_renew_order` → `extend_vpn_key` adds `+30d` to active `expires_at` and preserves active traffic cycle). Add regression test confirming day-5 purchase on 25-day trial yields `50` remaining days and marks `trial_entitlements.status='completed'`.
- **Acquisition & Day-35 evaluation**:
  - Track pre-registration offer exposure + unique click via dedicated landing/redirect token (`trial_offer_clicks`, deduped without raw PII) linked to `/start td_<token>` so both acquisition lift (`click -> start -> trial -> paid`) and post-start conversion (`start -> connected -> paid`) are measured.
  - Evaluate purchases at **Day 35** (completed 35-day cohorts only: gives the 25-day arm a full 10-day post-expiry conversion window alongside the 7-day arm).
  - Primary KPIs: `first_paid_rate_d35`, `revenue_per_new_user_d35`, and (for acquisition creatives) `revenue_per_unique_click_d35`.
- **Load & Issuance Cap (Circuit Breaker)**:
  - Steady-state active free seats grow up to `25 / 7 ≈ 3.57×` in the 25-day arm; LTE CDN (5 GiB cap per user) is the main variable cost, and Cherry LT has a `1 TB` reported monthly cap.
  - Mandatory default-off flags & caps:
    - `trial_duration_pilot_enabled='0'`
    - `trial_duration_pilot_daily_cap_25d` (recommended initial cap: `20` new 25d trials / MSK day)
    - `trial_duration_pilot_total_cap_25d` (recommended pilot cap: `150` total 25d trials)
    - When cap hit → fall back to standard `7` days and exclude from experiment denominator.
    - Auto-pause guardrails: node p95 CPU/bandwidth `> 75%`, LT traffic `> 70%` of 1 TB, or CDN spend anomaly.

### Contract B — Referral Activation & First-Month Acquisition Budget Plan
- **Existing referral rules (verified & preserved)**:
  - `+5 дней` (`referral_trial_bonus_days=5`) to referrer after friend's **first confirmed device connection** (`scheduler.py:_process_first_device_connection` → `process_referral_trial_reward`).
  - `+15 дней каждому` (`referral_purchase_bonus_days=15`) to BOTH referrer and friend after friend's **first commercial payment** (`billing.py:process_referral_reward`).
  - **Copy alignment fix needed next pass**: `subscription_api.py` (announce lines 205/709) and `HomeFlowPreview.svelte` (line 1711) currently say `"за вход друга в бот"` / `"за первый вход друга"`, while real backend logic (`bot/handlers/user/referral.py` + `scheduler.py`) rewards **after first confirmed connection**. All new CTAs and posts must state the exact trigger (`после подключения друга`).
- **Higher-visibility CTA proposals (next UI/bot pass, no broadcast now)**:
  1. Cabinet Home shortcut card: `"Пригласи друга"` + compact badge `"+5 и +15 дней"`.
  2. Post-first-connection Telegram notification (`_process_first_device_connection`): add inline button `"🎁 Пригласить друга (+5 / +15 дн.)"` → `referral_system`.
  3. Post-payment Telegram confirmation (`_notify_payment_applied`): add secondary button `"🎁 Продлить бесплатно за друзей"`.
- **Draft channel/share post (exact rules, ready for owner review — NOT published)**:
  > **Бесплатные дни ArcVPN за друзей**
  >
  > Делитесь персональной ссылкой из раздела «Друзья» в приложении или боте:
  > • **+5 дней вам** — как только друг подключит ArcVPN на своём устройстве;
  > • **+15 дней и вам, и другу** — после первой оплаты подписки другом.
  >
  > Дни начисляются автоматически и добавляются к текущему сроку вашей подписки — остаток не сгорает. Ограничений по числу приглашённых друзей нет.
  >
  > Открыть ссылку: кнопка «Друзья» в ArcVPN.
- **Strict 1-link-per-source attribution policy**:
  - Use `ad_campaigns` (`https://t.me/<bot>?start=ad_<code>`) with **exactly one unique code per allowed source/placement**:
    - Own channel `@arcvpn1` post/pin: `ad_tg_own_channel_202612` (`entry_bonus_days=0`, `payment_bonus_days=0`)
    - Website / Arccnet Tools organic: `ad_site_organic_202612`
    - Paid Telegram placements: `ad_tg_seed_01`, `ad_tg_seed_02`, ... (never reuse across channels!)
    - Personal referrals: existing `ref_<code>` (exclusive `referral` channel in `db_acquisition.py`)
- **First-month acquisition budget formula & 15 000 ₽/mo revenue bridge**:
  - **Inputs to read live from `/api/admin/expenses` before allocating spend** (not fabricated here): `cash_balance_rub`, `month_expenses_rub` (all active VPS + CDN + tools; only partial costs like Moscow `250 ₽` and NL dhost `300 ₽` exist in repo inventory), and `unearned_prepaid_rub` (remaining multi-month obligations for 3m/6m/12m orders).
  - **Budget guardrail formula**:
    - `Reserve_Rub = max(unearned_prepaid_rub, 2 * month_expenses_rub)`
    - `Surplus_Rub = max(0, cash_balance_rub - month_expenses_rub - Reserve_Rub)`
    - `Month1_Ad_Budget = min(0.5 * Surplus_Rub, owner_approved_cap)`
    - Release in 3 gated tranches (`25%` micro-tests across 3–4 sources → `25%` double-down only on sources with `CAC <= 145–220 ₽` per first buyer → `50%` scale winners; pause any source with `0` paid users after `2×` target CAC).
  - **Path to 15 000 ₽/month recognized revenue**:
    - At `145 ₽` monthly Standard anchor: `15 000 / 145 ≈ 104` active paying subscribers (`~111` at `135 ₽` blended ARPU; `~94` at `160 ₽` with Family/addons).
    - From ~19–25 active paid baseline (2026-11-09 handoff: 19 paid), net gap is `+80..85` active paying subscribers.
    - Renewal-rate sensitivity to sustain `104` active paid:
      - At `70%` monthly renewal (`30%` churn): need `~31` new first buyers/month (`~155` connected trials at `20%` conv, or `~124` at `25%` conv).
      - At `80%` monthly renewal (`20%` churn): need `~21` new first buyers/month (`~105` connected trials at `20%` conv, or `~84` at `25%` conv).
    - Channel mix target: organic/referral (`15–25%` of new buyers at `0 ₽` cash CAC, boosting retention via `+5/+15` bonus days) + paid Telegram placements (`75–85%`, strictly bounded by `CAC <= 1.0–1.5 × Month1_ARPU`), multiplied by conversion lift from Stage 1 pre-expiry offer + validated discount/trial pilots.

### Contract C — Post-10% Follow-Up Comparison (`15–20%`, Plan Only)
- Run ONLY after Pilot 1 (`10%`) finishes its mature 14-day evaluation window.
- Decision gate before designing 15–20%:
  - If `10%` increases `first_paid_rate` AND `revenue_per_assigned_rub` ≥ `control` → run a clean new experiment (`experiment_key='first_purchase_std1m_15_20'`), fresh cohort of unassigned eligible users split 3 ways (`control` 0% vs `discount_15` 15% vs `discount_20` 20% on first monthly Standard, exact kopecks: `123,25 ₽` and `116,00 ₽` at `145 ₽`, same 72h window, single-use, no escalation).
  - If `10%` lowers `revenue_per_assigned_rub` without meaningful volume lift → do NOT increase discounts; shift focus to Contract A (trial duration) and onboarding/connection activation.

## Codex review and local verification — 2026-12-09

- The final repair keeps the assigned monthly Standard offer usable through its own 72-hour deadline, including after the Stage 1 trial ends. An explicit offer is checked before purchase. Checkout validates a malformed Stage 1 key before accessing optional pilot data.
- An ambiguous provider timeout retains the claimed local order. A compatible retry reuses that order and provider idempotency key. A proven failure before the provider call can release the claim. Provider-confirmed cancellation may release it through verified status polling or webhook. Automatic handling when both signals are missed remains a release dependency. Do not enable enrollment before that dependency is resolved.
- 18 focused pytest checks passed on file-backed SQLite: first-purchase pilot, Stage 1 offer, trial winback and YooKassa reconciliation. Vite built 184 modules in a separate local output directory. Headless browser checks on 360/768/1280/1600 px covered disabled, control and discount states, correct monthly checkout context and post-payment success using local fixtures. The live catalogue, payment provider, production DB and notifications were not changed by this stage.
- Rollback for the unpublished candidate is to retain the current production commit. Trial length and referral rollout contracts above are planning outputs and were not applied.

### Release dependency — discount cancellation reconciliation

Acceptance before enabling enrollment: a pending discount order linked to a YooKassa payment is found by the existing scheduled reconciliation even if the client and webhook are absent. A verified provider cancellation atomically marks only that matching pending order canceled and releases its reservation without changing access. Repeats and stale/wrong provider IDs are safe. A paid order or payment still pending at YooKassa is preserved. Cover card and SBP data, existing reconciliation, same-payment reuse and ordinary checkout. Existing orders without a verified provider ID stay reserved for safe retry. Production rollout remains gated on separate local verification and the initial observation window.

Verification: 19 focused file-backed SQLite tests pass. The new scheduler fixture suppresses the ordinary YooKassa poll list, verifies that a still-pending SBP payment keeps its reservation, then simulates a verified cancellation with neither webhook nor app polling. The scheduler marks the matching order canceled, frees the claim, and the same user can retry by card at 13050 kopecks. Wrong provider IDs, duplicate cancellation, and already-paid orders are preserved. No production reads or writes for this fix.

### Staged deployment

Deploy schema v79 and the rebuilt cabinet with trial_price_pilot_enabled, trial_price_pilot_enroll_new and trial_price_pilot_reminder_enabled remaining 0. No new offer assignments or messages are expected. Database backup and verified v78 to v79 upgrade precede the service restart. The known lost-webhook dependency for a stored provider ID is resolved by the scheduled check above. When a provider ID is still unknown after timeout, safe retry remains tied to the same order and idempotency key. Review the first Stage 1 14-day window before enrolling the price pilot. Use only a scoped application revert if necessary and retain the additive schema.

## Выкладка реферального сценария и подготовка триала 7/25

Цена и длительность запускаются последовательными пилотами. Миграция 80 добавляет кампании с ограниченным 25-дневным триалом. Флаги длительности и цены при выкладке имеют значение 0. Кнопка согласия сохраняет исходную кампанию при перезапуске бота. Старые кнопки принимаются. Кабинет показывает действующие бонусы и даёт отправить выбранную ссылку на сайт или Telegram. Бот показывает ту же механику.

Проверки перед выкладкой: 44 теста прошли, один пропущен. Браузер 360, 768, 1280 и 1600 px подтвердил текст, открытие выбранной ссылки с клавиатуры и отсутствие горизонтальной прокрутки. Vite собрал 184 модуля. Рабочая ветка основана на актуальном продакшен-коммите 3fdffc85. При откате вернуть только коммиты триала и рефералки, сохранив схему и выданные права.

Порядок запуска: проверить первые завершённые окна исходного оффера, затем открыть набор в сравнение 145 ₽ и 130,50 ₽. Сравнить первую покупку и выручку на участника за 14 дней. Пилот 7/25 запускается отдельными кампанийными ссылками с одинаковым лимитом трафика. Условие 25 дней публиковать как ограниченное предложение и закрывать размещение при исчерпании мест. Оценивать первую покупку и выручку на зарегистрированного участника к дню 35. Данные об охвате и переходах до входа в бот поступают из отчётов площадок.

Черновик поста для действующих клиентов: «Пригласите друга в ArcVPN. После первого подключения друга на устройстве добавим вам 5 дней. После его первой покупки вы оба получите по 15 дней. Откройте раздел „Друзья“ и отправьте персональную ссылку».

Отчёт за месяц: по каждому источнику зафиксировать затраты, новых пользователей, первое подключение, первую оплату, выручку и продление. На размещения выделять только свободный остаток после текущих расходов и резерва на обслуживание предоплат. Цель считать по месячной выручке от действующих подписок. Порог для теста 15–20% определяется после замера 10% по выручке на участника.

### Результат выкладки 2026-12-09

Релиз 6103af9e применён на Poland через fast-forward, резервная копия SQLite проверена перед миграцией 79 → 80. Бот, API и nginx активны. Проверка журнала на ошибки схемы и блокировки дала 0 совпадений. Пять флагов цены и длительности выключены, назначений в новых пилотах 0. Цена Стандарта составляет 145 ₽ за 30 дней. В кабинете действуют бонусы 5 и 15 дней. Публичный сайт, кабинет и health отвечают HTTP 200, анонимный аккаунт возвращает HTTP 401. Старый и новый JS доступны. Браузер повторно проверил опубликованную сборку с локальными тестовыми ответами API на 360, 768, 1280 и 1600 px. Тестовые платежи и приглашения в этой браузерной проверке использовали локальные данные.

Исходное предложение: 5 участников. Первое 14-дневное окно заканчивается 23 декабря 2026 около 12:00 МСК. Следующий шаг — сверить выручку и первые покупки после закрытия окна и запускать пилоты по одному.
