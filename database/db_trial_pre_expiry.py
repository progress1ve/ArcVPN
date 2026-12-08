"""Pre-expiry trial conversion offer: eligibility, event tracking, and 14-day observational metrics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .connection import get_db

OFFER_CODE = "trial_pre_expiry_std_1m"
OFFER_ENTRY_TELEGRAM = "trial_pre_expiry_tg"
OFFER_SUBTEXT = "Оставшиеся дни триала сохранятся. Подписка добавит 30 дней к текущему сроку"
MAX_REMAINING_SECONDS = 48 * 3600

VALID_EVENT_TYPES = frozenset({
    "eligible_first",
    "offer_shown_webapp",
    "offer_shown_telegram",
    "offer_clicked_webapp",
    "offer_clicked_telegram",
    "order_created",
})


def _utc_now(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _format_utc(dt: datetime) -> str:
    return _utc_now(dt).strftime("%Y-%m-%d %H:%M:%S")


def _parse_utc(value: Any) -> Optional[datetime]:
    if not value:
        return None
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:26], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def create_schema(conn) -> None:
    """Additive schema for pre-expiry trial offer events and payment creation timestamps."""
    payment_cols = {row[1] for row in conn.execute("PRAGMA table_info(payments)").fetchall()}
    if "created_at" not in payment_cols:
        # Leave historical rows NULL so unknown creation timestamps are never fabricated.
        conn.execute("ALTER TABLE payments ADD COLUMN created_at DATETIME")

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS trial_pre_expiry_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL CHECK(event_type IN (
                'eligible_first',
                'offer_shown_webapp',
                'offer_shown_telegram',
                'offer_clicked_webapp',
                'offer_clicked_telegram',
                'order_created'
            )),
            surface TEXT,
            order_id TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_trial_pre_expiry_events_user_type
            ON trial_pre_expiry_events(user_id, event_type, created_at);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_trial_pre_expiry_eligible_once
            ON trial_pre_expiry_events(user_id)
            WHERE event_type = 'eligible_first';
    """)


def _get_standard_monthly_tariff(conn) -> Optional[dict]:
    row = conn.execute("""
        SELECT id, name, duration_days, price_rub, product_code, period_months, device_limit, lte_quota_gb
        FROM tariffs
        WHERE is_active = 1
          AND product_code = 'standard'
          AND period_months = 1
          AND COALESCE(price_rub, 0) > 0
        ORDER BY display_order ASC, id ASC
        LIMIT 1
    """).fetchone()
    return dict(row) if row else None


def _has_commercial_subscription_payment(conn, user_id: int) -> bool:
    row = conn.execute("""
        SELECT 1
        FROM payments
        WHERE user_id = ?
          AND status IN ('paid', 'succeeded')
          AND operation_type IN ('new', 'renew', 'upgrade')
          AND addon_kind IS NULL
          AND COALESCE(payment_type, '') NOT IN ('trial', 'demo')
          AND COALESCE(offer_code, '') != 'email_paid_trial'
        LIMIT 1
    """, (int(user_id),)).fetchone()
    return bool(row)


def _has_active_friend_subscription(conn, user_id: int) -> bool:
    try:
        row = conn.execute("""
            SELECT 1 FROM friend_subscriptions
            WHERE user_id = ? AND state = 'active' AND deleted_at IS NULL
            LIMIT 1
        """, (int(user_id),)).fetchone()
        return bool(row)
    except Exception:
        return False


def _record_event_conn(
    conn,
    user_id: int,
    event_type: str,
    *,
    surface: Optional[str] = None,
    order_id: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
) -> bool:
    if event_type not in VALID_EVENT_TYPES:
        return False
    ts = _format_utc(_utc_now(occurred_at))
    uid = int(user_id)

    if event_type == "eligible_first":
        cur = conn.execute("""
            INSERT OR IGNORE INTO trial_pre_expiry_events (user_id, event_type, surface, order_id, created_at)
            VALUES (?, 'eligible_first', ?, NULL, ?)
        """, (uid, surface, ts))
        return cur.rowcount > 0

    if event_type == "offer_shown_webapp":
        day_prefix = ts[:10]
        exists = conn.execute("""
            SELECT 1 FROM trial_pre_expiry_events
            WHERE user_id = ? AND event_type = 'offer_shown_webapp' AND substr(created_at, 1, 10) = ?
            LIMIT 1
        """, (uid, day_prefix)).fetchone()
        if exists:
            return False

    if event_type == "order_created" and order_id:
        exists = conn.execute("""
            SELECT 1 FROM trial_pre_expiry_events
            WHERE user_id = ? AND event_type = 'order_created' AND order_id = ?
            LIMIT 1
        """, (uid, str(order_id))).fetchone()
        if exists:
            return False

    conn.execute("""
        INSERT INTO trial_pre_expiry_events (user_id, event_type, surface, order_id, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (uid, event_type, surface, str(order_id) if order_id else None, ts))
    return True


def record_offer_event(
    user_id: int,
    event_type: str,
    *,
    surface: Optional[str] = None,
    order_id: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
) -> bool:
    """Persist one pre-expiry offer telemetry event."""
    if event_type not in VALID_EVENT_TYPES:
        return False
    with get_db() as conn:
        return _record_event_conn(
            conn,
            user_id,
            event_type,
            surface=surface,
            order_id=order_id,
            occurred_at=occurred_at,
        )


def is_user_recorded_eligible(user_id: int) -> bool:
    with get_db() as conn:
        row = conn.execute("""
            SELECT 1 FROM trial_pre_expiry_events
            WHERE user_id = ? AND event_type = 'eligible_first'
            LIMIT 1
        """, (int(user_id),)).fetchone()
        return bool(row)


def get_trial_pre_expiry_offer(
    user_id: int,
    *,
    now: Optional[datetime] = None,
    record_eligible: bool = False,
    surface: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """
    Evaluate whether a user qualifies for the pre-expiry Standard 1m trial offer.

    Conditions:
    - Active trial user (used_trial=1 or trial_entitlements status in active/activated)
    - Confirmed traffic / connection
    - Zero successful commercial subscription payments
    - Active key with 0 < remaining_seconds <= 48 hours
    - Active server tariff for Standard · 1 мес.
    """
    ref_now = _utc_now(now)
    uid = int(user_id)

    with get_db() as conn:
        user = conn.execute("""
            SELECT id, is_banned, used_trial, normal_used_bytes, lte_used_bytes
            FROM users
            WHERE id = ?
        """, (uid,)).fetchone()
        if not user or user["is_banned"]:
            return None
        if _has_active_friend_subscription(conn, uid):
            return None
        if _has_commercial_subscription_payment(conn, uid):
            return None

        trial_row = conn.execute("""
            SELECT status, vpn_key_id FROM trial_entitlements WHERE user_id = ?
        """, (uid,)).fetchone()
        has_trial = bool(user["used_trial"]) or (
            trial_row is not None and str(trial_row["status"] or "") in {"active", "activated"}
        )
        if not has_trial:
            return None

        keys = conn.execute("""
            SELECT id, tariff_id, expires_at, traffic_used, connect_notified, last_online_at, panel_disabled_at
            FROM vpn_keys
            WHERE user_id = ?
            ORDER BY expires_at DESC, id DESC
        """, (uid,)).fetchall()
        if not keys:
            return None

        has_confirmed_traffic = (
            int(user["normal_used_bytes"] or 0) > 0
            or int(user["lte_used_bytes"] or 0) > 0
            or any(
                int(k["traffic_used"] or 0) > 0
                or bool(k["connect_notified"])
                or bool(k["last_online_at"])
                for k in keys
            )
        )
        if not has_confirmed_traffic:
            return None

        active_key = None
        remaining_seconds = 0.0
        for key in keys:
            if key["panel_disabled_at"] or int(key["tariff_id"] or 0) == 1:
                continue
            exp_dt = _parse_utc(key["expires_at"])
            if not exp_dt:
                continue
            rem = (exp_dt - ref_now).total_seconds()
            if rem > 0:
                active_key = key
                remaining_seconds = rem
                break

        if not active_key:
            return None
        if remaining_seconds <= 0 or remaining_seconds > MAX_REMAINING_SECONDS:
            return None

        tariff = _get_standard_monthly_tariff(conn)
        if not tariff:
            return None

        if record_eligible:
            _record_event_conn(conn, uid, "eligible_first", surface=surface, occurred_at=ref_now)

        price_rub = int(tariff["price_rub"])
        duration_days = int(tariff.get("duration_days") or 30)
        return {
            "eligible": True,
            "offer_code": OFFER_CODE,
            "tariff_id": int(tariff["id"]),
            "product_code": "standard",
            "period_months": 1,
            "duration_days": duration_days,
            "price_rub": price_rub,
            "button_text": f"Продлить на месяц за {price_rub} ₽",
            "subtext": OFFER_SUBTEXT,
            "remaining_seconds": int(remaining_seconds),
            "expires_at": active_key["expires_at"],
            "vpn_key_id": int(active_key["id"]),
        }


def get_trial_pre_expiry_metrics(
    *,
    window_days: int = 14,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """
    Compute 14-day observational metrics for completed cohorts only.

    - Denominator includes ONLY users whose `eligible_first` occurred at least `window_days` ago.
    - Primary metrics: first confirmed purchase share and first-purchase revenue per eligible user.
    - Observational only (no control group -> no causal claim).
    """
    ref_now = _utc_now(now)
    cutoff = ref_now - timedelta(days=int(window_days))
    cutoff_sql = _format_utc(cutoff)

    with get_db() as conn:
        elig_rows = conn.execute("""
            SELECT user_id, created_at
            FROM trial_pre_expiry_events
            WHERE event_type = 'eligible_first'
            ORDER BY created_at ASC, user_id ASC
        """).fetchall()

        matured: dict[int, datetime] = {}
        immature_count = 0
        for row in elig_rows:
            dt = _parse_utc(row["created_at"])
            if not dt:
                continue
            if dt <= cutoff:
                matured[int(row["user_id"])] = dt
            else:
                immature_count += 1

        first_paid_users = 0
        first_paid_revenue_cents = 0
        diag_counts = {
            "offer_shown_webapp": 0,
            "offer_shown_telegram": 0,
            "offer_clicked_webapp": 0,
            "offer_clicked_telegram": 0,
            "order_created": 0,
        }

        for uid, elig_dt in matured.items():
            window_end_sql = _format_utc(elig_dt + timedelta(days=int(window_days)))
            elig_sql = _format_utc(elig_dt)

            # Diagnostic events within the same 14-day window
            ev_rows = conn.execute("""
                SELECT DISTINCT event_type
                FROM trial_pre_expiry_events
                WHERE user_id = ? AND created_at >= ? AND created_at <= ?
            """, (uid, elig_sql, window_end_sql)).fetchall()
            for ev in ev_rows:
                et = ev["event_type"]
                if et in diag_counts:
                    diag_counts[et] += 1

            # First confirmed commercial subscription payment within the 14-day window
            pay = conn.execute("""
                SELECT amount_cents, paid_at
                FROM payments
                WHERE user_id = ?
                  AND status IN ('paid', 'succeeded')
                  AND operation_type IN ('new', 'renew', 'upgrade')
                  AND addon_kind IS NULL
                  AND COALESCE(payment_type, '') NOT IN ('trial', 'demo')
                  AND COALESCE(offer_code, '') != 'email_paid_trial'
                  AND paid_at IS NOT NULL
                ORDER BY paid_at ASC, id ASC
                LIMIT 1
            """, (uid,)).fetchone()
            if pay:
                paid_dt = _parse_utc(pay["paid_at"])
                if paid_dt and elig_dt <= paid_dt <= elig_dt + timedelta(days=int(window_days)):
                    first_paid_users += 1
                    first_paid_revenue_cents += int(pay["amount_cents"] or 0)

        denom = len(matured)
        revenue_rub = round(first_paid_revenue_cents / 100.0, 2)
        return {
            "method": "observational_no_control_group",
            "window_days": int(window_days),
            "evaluated_at_utc": _format_utc(ref_now),
            "completed_window_cutoff_utc": cutoff_sql,
            "eligible_users": denom,
            "immature_eligible_users": immature_count,
            "first_paid_users": first_paid_users,
            "first_paid_rate": round(first_paid_users / denom, 4) if denom else None,
            "first_paid_revenue_rub": revenue_rub,
            "revenue_per_eligible_rub": round(revenue_rub / denom, 2) if denom else None,
            "diagnostics": diag_counts,
        }
