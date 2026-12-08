# Active — Trial Pre-Expiry Offer (Stage 1 Growth), 2026-12-08

## Goal
Increase conversion from first confirmed trial connection to first commercial subscription payment without changing tariffs, discounts, trial duration, referral rules, or payment status transitions.

## Production baseline
- Verified production commit on `pl-control` (`/root/ArcVPN`): `a334636490fc4c8caea75cfb4c414cca39ef32f1` (`Show Germany Turtle in admin node views`).
- Services on `pl-control`: `arcvpn-bot.service`, `arcvpn-subscription.service`, `nginx.service` all `active`.
- Isolated branch/worktree: `codex/trial-pre-expiry-offer` at `C:\Users\babay\.codex\worktrees\trial-pre-expiry-offer` (dirty primary owner checkout untouched).

## Scope & Contract
- **Eligible user**: active trial (`used_trial=1` or active `trial_entitlements`), confirmed traffic/connection (`traffic_used > 0` or `normal_used_bytes > 0` or `lte_used_bytes > 0` or `connect_notified = 1` or `last_online_at IS NOT NULL`), zero successful commercial subscription payments, not banned, not active friend subscription, active key with `0 < remaining_seconds <= 48 * 3600`.
- **WebApp / Cabinet (`HomeFlowPreview.svelte`)**: show compact offer block when `0 < remaining <= 48h` with button `Продлить на месяц за {price_rub} ₽` (server catalog price for `standard / 1 мес.`, currently `145 ₽`) and subtext `Оставшиеся дни триала сохранятся. Подписка добавит 30 дней к текущему сроку`. Opens existing purchase flow with `Standard · 1 мес.` preselected. Disappears after confirmed payment.
- **Telegram (`bot/services/scheduler.py`)**: reuse existing `expiring_1d` notification and schedule. For eligible users, replace the renewal button with WebApp button `Продлить на месяц за {price_rub} ₽` pointing to `/app/?screen=tariffs&product=standard&months=1&offer_entry=trial_pre_expiry_tg` and include the remaining-days preservation note.
- **Telemetry**: additive migration v78 (`payments.created_at` nullable for historical rows; `trial_pre_expiry_events` table for `eligible_first`, `offer_shown_webapp`, `offer_shown_telegram`, `offer_clicked_webapp`, `offer_clicked_telegram`, `order_created`). First confirmed payment reuses `payments.paid_at`. Opening generic `/app/?screen=tariffs` does NOT count as offer click.
- **Metrics**: 14-day completed-window conversion rate (`first_paid_users / eligible_users`) and revenue per eligible user (`first_paid_revenue_rub / eligible_users`), observational (no control group), with absolute counts and diagnostic clicks/orders.

## Non-Goals
- No changes to tariffs, discounts, promocodes, trial duration, referrals, or mass broadcasts.
- No changes to YooKassa/billing `pending` -> `canceled` status transitions (documented as a separate billing task).
- No production deploy or live messages in this stage (review-ready branch + local QA only).

## Mapped Components
- `database/migrations.py` (v78 additive migration)
- `database/db_payments.py` (populate `payments.created_at` for new orders)
- `database/db_trial_pre_expiry.py` (eligibility, event logging, 14-day observational metrics)
- `subscription_api.py` (`/api/account`, `/api/offers/trial-pre-expiry/event`, order_created hook)
- `bot/services/scheduler.py` (`expiring_1d` button replacement for eligible users)
- `webapp/src/lib/api.js`, `webapp/src/views/HomeFlowPreview.svelte`, `webapp_dist/`
- `tests/test_trial_pre_expiry_offer.py`

## Acceptance Criteria
1. Boundary checks: `0s` (expired) -> ineligible, `1s` -> eligible, `48h` -> eligible, `48h + 1s` -> ineligible.
2. Exclusions: paid users, trial users without traffic, banned/friend users -> ineligible.
3. Server-driven price: button displays live `standard / 1 мес.` price from server catalog (`145 ₽`) and opens purchase flow with `Standard · 1 мес.` preselected.
4. Early renewal math: confirmed payment during active trial adds `+30 days` to existing `expires_at` (remaining trial preserved), and offer disappears.
5. Cancellation return: `?payment=<order_id>` with `canceled` shows cancel state and allows retry; YooKassa `pending` cancellation behavior documented separately without mutating billing status transitions.
6. Telemetry integrity: `eligible_first`, `offer_shown_webapp`, `offer_shown_telegram`, `offer_clicked_webapp`, `offer_clicked_telegram`, `order_created`, and `payments.paid_at` recorded; generic tariff open not counted as offer click; historical `payments.created_at` stays `NULL`.
7. Responsive browser QA at `360`, `768`, `1280`, `1600` px: no horizontal overflow, no JS/console errors, readable hierarchy, verified mobile + desktop preview screenshots.

## Risks & Rollback
- **Risks**: Additive SQLite migration v78 (`ALTER TABLE payments ADD COLUMN created_at DATETIME` + new table `trial_pre_expiry_events`) is backward-compatible and does not modify existing rows, UUIDs, URLs, or quotas.
- **Separate billing note**: Confirmed YooKassa cancellation leaves `payments.status='pending'` in the local DB because `api_yookassa_webhook` (`payment.canceled`) and `reconcile_yookassa_payments` do not transition regular orders from `pending` to `canceled`. Left unchanged per stage boundary; tracked for a separate billing task.
- **Rollback**: Revert this commit (or checkout `a334636490fc4c8caea75cfb4c414cca39ef32f1`) and restart `arcvpn-bot.service` + `arcvpn-subscription.service`; keep additive schema columns/table and old `webapp_dist/assets/*` chunks (no DB restore needed).

## Local Verification (2026-12-08)
- `pytest tests/test_trial_pre_expiry_offer.py tests/test_trial_winback_offer.py -v`: **5 passed** (boundaries `0s`/`1s`/`48h`/`48h+1s`, paid/no-traffic/friend exclusions, dynamic server price, early renewal `+30d` preserving trial remainder + offer hiding, Telegram `expiring_1d` button replacement preserving schedule, historical `payments.created_at IS NULL`, 14-day completed-window observational metrics).
- `webapp` build (`vite build`): **passed** (`184 modules`, `4.88s`); old `webapp_dist/assets/*` preserved alongside new chunks.
- Headless Chromium QA (`360`, `768`, `1280`, `1600` px): **passed**, `overflow=false`, `0` console/page errors; verified cabinet CTA click (`Standard · 1 мес.`, `145 ₽`, `clicked/webapp`), Telegram deep-link (`clicked/telegram`, `offer_entry` stripped), generic `/app/?screen=tariffs` (`clicked_recorded=false`), canceled/pending return states, and confirmed payment (`+30d`, offer hidden).
- Review-ready only: **not pushed, not deployed, no live broadcasts sent**.
