"""First-purchase discount engine: legacy 10% A/B pilot and unified 10% -> 20% sequence.

Disabled by default via settings:
- trial_price_sequence_enabled ('0'): unified two-stage sequence switch (off => legacy A/B or off)
  When enabled, every eligible connected trial user receives the same sequence:
  stage 1 (-10% for 72h, stored in expires_at) -> stage 2 (-20% for 48h, derived as expires_at + 48h).
- trial_price_pilot_enabled ('0'): legacy master switch (off while sequence off => no assignments, no price changes)
- trial_price_pilot_enroll_new ('0'): enrollment switch (off while pilot enabled => drain mode: no new assignments;
  already-assigned users keep their original offer window)
- trial_price_pilot_reminder_enabled ('0'): legacy 24h-before-expiry Telegram reminder switch (legacy A/B only)
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from .connection import get_db
from .db_trial_pre_expiry import (
    MAX_REMAINING_SECONDS,
    OFFER_SUBTEXT as BASE_PRE_EXPIRY_SUBTEXT,
    _format_utc,
    _get_standard_monthly_tariff,
    _has_active_friend_subscription,
    _has_commercial_subscription_payment,
    _parse_utc,
    _resolve_trial_key,
    _trial_key_has_confirmed_traffic,
    _utc_now,
)

logger = logging.getLogger(__name__)

EXPERIMENT_KEY = "first_purchase_std1m_10pct"
SEQUENCE_EXPERIMENT_KEY = "first_purchase_std1m_seq_10_20"
OFFER_CODE = "first_purchase_discount_10"
OFFER_CODE_STAGE2 = "first_purchase_discount_20"
OFFER_ENTRY_REMINDER = "first_purchase_discount_10_reminder"
OFFER_ENTRY_STAGE2 = "first_purchase_discount_20"

VARIANT_CONTROL = "control"
VARIANT_DISCOUNT_10 = "discount_10"
DISCOUNT_PERCENT = 10
STAGE2_DISCOUNT_PERCENT = 20
OFFER_WINDOW_HOURS = 72
STAGE2_WINDOW_HOURS = 48
REMINDER_LEAD_HOURS = 24

SETTING_ENABLED = "trial_price_pilot_enabled"
SETTING_ENROLL_NEW = "trial_price_pilot_enroll_new"
SETTING_REMINDER_ENABLED = "trial_price_pilot_reminder_enabled"
SETTING_SEQUENCE_ENABLED = "trial_price_sequence_enabled"

PROVIDER_INIT_UNCONFIRMED = "provider_init_unconfirmed"
PROVIDER_INIT_RETRYING = "provider_init_retrying"

MSK = timezone(timedelta(hours=3))


def create_schema(conn) -> None:
    """Additive v79 schema: kopeck discount column, default-off flags, assignment table."""
    payment_cols = {row[1] for row in conn.execute("PRAGMA table_info(payments)").fetchall()}
    if "discount_cents" not in payment_cols:
        conn.execute("ALTER TABLE payments ADD COLUMN discount_cents INTEGER NOT NULL DEFAULT 0")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS first_purchase_discount_assignments (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            experiment_key TEXT NOT NULL DEFAULT 'first_purchase_std1m_10pct',
            variant TEXT NOT NULL CHECK(variant IN ('control', 'discount_10')),
            discount_percent INTEGER NOT NULL DEFAULT 0 CHECK(discount_percent IN (0, 10)),
            vpn_key_id INTEGER,
            assigned_surface TEXT,
            assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at DATETIME NOT NULL,
            claimed_order_id TEXT UNIQUE,
            claimed_at DATETIME,
            redeemed_order_id TEXT UNIQUE,
            redeemed_at DATETIME,
            reminder_attempt_at DATETIME,
            reminder_sent_at DATETIME,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_fpd_variant_assigned
            ON first_purchase_discount_assignments(variant, assigned_at)
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_fpd_expires_reminder
            ON first_purchase_discount_assignments(variant, expires_at, reminder_attempt_at)
    """)

    has_settings = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'settings'"
    ).fetchone()
    if has_settings:
        for key, value in (
            (SETTING_ENABLED, "0"),
            (SETTING_ENROLL_NEW, "0"),
            (SETTING_REMINDER_ENABLED, "0"),
            (SETTING_SEQUENCE_ENABLED, "0"),
        ):
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return bool(row)


def _get_setting_conn(conn, key: str, default: str = "0") -> str:
    if not _table_exists(conn, "settings"):
        return default
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if not row or row["value"] is None:
        return default
    return str(row["value"]).strip()


def is_pilot_enabled(conn=None) -> bool:
    if conn is not None:
        return _get_setting_conn(conn, SETTING_ENABLED, "0") == "1"
    with get_db() as db_conn:
        return _get_setting_conn(db_conn, SETTING_ENABLED, "0") == "1"


def is_sequence_enabled(conn=None) -> bool:
    if conn is not None:
        return _get_setting_conn(conn, SETTING_SEQUENCE_ENABLED, "0") == "1"
    with get_db() as db_conn:
        return _get_setting_conn(db_conn, SETTING_SEQUENCE_ENABLED, "0") == "1"


def is_discount_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) or is_sequence_enabled(conn)
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) or is_sequence_enabled(db_conn)


def is_pilot_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_ENROLL_NEW, "0") == "1"
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) and _get_setting_conn(db_conn, SETTING_ENROLL_NEW, "0") == "1"


def is_sequence_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        if not is_sequence_enabled(conn):
            return False
        if is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_ENROLL_NEW, "0") != "1":
            return False
        return True
    with get_db() as db_conn:
        return is_sequence_enrollment_enabled(db_conn)


def is_any_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        return is_sequence_enrollment_enabled(conn) or is_pilot_enrollment_enabled(conn)
    with get_db() as db_conn:
        return is_sequence_enrollment_enabled(db_conn) or is_pilot_enrollment_enabled(db_conn)


def is_pilot_reminder_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_REMINDER_ENABLED, "0") == "1"
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) and _get_setting_conn(db_conn, SETTING_REMINDER_ENABLED, "0") == "1"


def is_sequence_assignment(assignment: Optional[dict[str, Any]]) -> bool:
    return bool(assignment and str(assignment.get("experiment_key") or "") == SEQUENCE_EXPERIMENT_KEY)


def _stage2_expires_dt(stage1_expires_dt: datetime) -> datetime:
    return stage1_expires_dt + timedelta(hours=STAGE2_WINDOW_HOURS)


def _users_table_columns(conn) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}


def _resolve_claimed_order_terms(
    conn,
    user_id: int,
    claimed_order_id: Optional[str],
) -> Optional[tuple[int, int, int]]:
    """Preserve locked (discount_percent, final_amount_cents, discount_cents) of an open pending order."""
    if not claimed_order_id:
        return None
    order_row = conn.execute(
        """
        SELECT status, amount_cents, discount_cents, renewal_amount_cents
        FROM payments
        WHERE order_id = ? AND user_id = ?
        LIMIT 1
        """,
        (str(claimed_order_id), int(user_id)),
    ).fetchone()
    if not order_row or str(order_row["status"] or "") != "pending":
        return None
    order_final = int(order_row["amount_cents"] or 0)
    order_disc = int(order_row["discount_cents"] or 0)
    if order_final <= 0 or order_disc <= 0:
        return None
    order_base = int(order_row["renewal_amount_cents"] or (order_final + order_disc))
    _, disc_10 = compute_discounted_price_cents(order_base, DISCOUNT_PERCENT)
    _, disc_20 = compute_discounted_price_cents(order_base, STAGE2_DISCOUNT_PERCENT)
    if order_disc == disc_20 and order_disc != disc_10:
        return STAGE2_DISCOUNT_PERCENT, order_final, order_disc
    return DISCOUNT_PERCENT, order_final, order_disc


def assign_variant_for_user(user_id: int) -> str:
    """Deterministic 50/50 split orthogonal to legacy user_id % 2 cohorts."""
    digest = hashlib.sha256(f"{EXPERIMENT_KEY}:{int(user_id)}".encode("utf-8")).digest()
    return VARIANT_DISCOUNT_10 if (digest[0] & 1) else VARIANT_CONTROL


def compute_discounted_price_cents(base_amount_cents: int, discount_percent: int) -> tuple[int, int]:
    """Compute (final_amount_cents, discount_cents) using exact Decimal kopeck math."""
    base = int(base_amount_cents)
    pct = int(discount_percent)
    if base <= 0:
        return 0, 0
    if pct <= 0:
        return base, 0
    discount_cents = int(
        (Decimal(base) * Decimal(pct) / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    discount_cents = max(0, min(max(0, base - 100), discount_cents))
    return base - discount_cents, discount_cents


def format_rub_from_cents(amount_cents: int) -> str:
    """Format exact kopeck amount in Russian notation (e.g. 14500 -> '145 ₽', 13050 -> '130,50 ₽')."""
    cents = int(amount_cents)
    sign = "-" if cents < 0 else ""
    rubles, kop = divmod(abs(cents), 100)
    if kop == 0:
        return f"{sign}{rubles} ₽"
    return f"{sign}{rubles},{kop:02d} ₽"


def format_msk_datetime(dt: datetime) -> str:
    """Format an aware UTC datetime in Moscow time (UTC+3)."""
    msk_dt = _utc_now(dt).astimezone(MSK)
    return msk_dt.strftime("%d.%m.%Y в %H:%M МСК")


def is_standard_monthly_tariff(tariff: Optional[dict[str, Any]]) -> bool:
    """Check whether a tariff row is the active commercial monthly Standard plan."""
    if not tariff:
        return False
    if not bool(tariff.get("is_active", 1)):
        return False
    code = str(tariff.get("product_code") or "").strip().lower()
    if code != "standard":
        return False
    period = tariff.get("period_months")
    if period is not None:
        try:
            if int(period) != 1:
                return False
        except (TypeError, ValueError):
            return False
    else:
        try:
            if int(tariff.get("duration_days") or 0) != 30:
                return False
        except (TypeError, ValueError):
            return False
    try:
        return int(tariff.get("price_rub") or 0) > 0
    except (TypeError, ValueError):
        return False


def _evaluate_enrollment_trial_key(
    conn,
    user: dict[str, Any],
    keys: list[dict[str, Any]],
    ref_now: datetime,
) -> Optional[dict[str, Any]]:
    """Use the exact Stage 1 connected pre-expiry trial target-group predicate."""
    trial_key = _resolve_trial_key(conn, user, keys)
    if not trial_key:
        return None
    if trial_key["panel_disabled_at"]:
        return None
    if not _trial_key_has_confirmed_traffic(user, trial_key, len(keys)):
        return None
    exp_dt = _parse_utc(trial_key["expires_at"])
    if not exp_dt:
        return None
    remaining_seconds = (exp_dt - ref_now).total_seconds()
    if remaining_seconds <= 0 or remaining_seconds > MAX_REMAINING_SECONDS:
        return None
    return trial_key


def get_user_assignment(user_id: int) -> Optional[dict[str, Any]]:
    """Read the persisted experiment assignment for a user without mutating state."""
    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return None
        row = conn.execute(
            "SELECT * FROM first_purchase_discount_assignments WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        return dict(row) if row else None


def get_first_purchase_discount_offer(
    user_id: int,
    *,
    now: Optional[datetime] = None,
    allow_assign: bool = True,
    surface: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Evaluate active pilot offer for a user, enrolling once when enabled."""
    ref_now = _utc_now(now)
    uid = int(user_id)

    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return None
        if not is_discount_enabled(conn):
            return None

        user_row = conn.execute("""
            SELECT id, is_banned, used_trial, normal_used_bytes, lte_used_bytes
            FROM users
            WHERE id = ?
        """, (uid,)).fetchone()
        if not user_row or user_row["is_banned"]:
            return None
        user = dict(user_row)
        if _has_active_friend_subscription(conn, uid):
            return None
        if _has_commercial_subscription_payment(conn, uid):
            return None

        tariff = _get_standard_monthly_tariff(conn)
        if not tariff:
            return None

        key_rows = conn.execute("""
            SELECT id, tariff_id, expires_at, traffic_used, connect_notified, last_online_at, panel_disabled_at
            FROM vpn_keys
            WHERE user_id = ?
            ORDER BY expires_at DESC, id DESC
        """, (uid,)).fetchall()
        keys = [dict(r) for r in key_rows]

        assignment_row = conn.execute(
            "SELECT * FROM first_purchase_discount_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()

        if assignment_row is None:
            if not allow_assign or not is_any_enrollment_enabled(conn):
                return None
            if not keys:
                return None
            trial_key = _evaluate_enrollment_trial_key(conn, user, keys, ref_now)
            if not trial_key:
                return None

            if is_sequence_enrollment_enabled(conn):
                experiment_key = SEQUENCE_EXPERIMENT_KEY
                variant = VARIANT_DISCOUNT_10
                discount_percent = DISCOUNT_PERCENT
            else:
                experiment_key = EXPERIMENT_KEY
                variant = assign_variant_for_user(uid)
                discount_percent = DISCOUNT_PERCENT if variant == VARIANT_DISCOUNT_10 else 0
            assigned_sql = _format_utc(ref_now)
            expires_sql = _format_utc(ref_now + timedelta(hours=OFFER_WINDOW_HOURS))

            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            conn.execute("""
                INSERT OR IGNORE INTO first_purchase_discount_assignments (
                    user_id, experiment_key, variant, discount_percent,
                    vpn_key_id, assigned_surface, assigned_at, expires_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                uid,
                experiment_key,
                variant,
                discount_percent,
                int(trial_key["id"]),
                surface,
                assigned_sql,
                expires_sql,
                assigned_sql,
            ))
            assignment_row = conn.execute(
                "SELECT * FROM first_purchase_discount_assignments WHERE user_id = ?",
                (uid,),
            ).fetchone()
            if assignment_row is None:
                return None

        assignment = dict(assignment_row)
        if assignment.get("redeemed_order_id"):
            return None

        assigned_dt = _parse_utc(assignment.get("assigned_at"))
        stage1_expires_dt = _parse_utc(assignment.get("expires_at"))
        if not assigned_dt or not stage1_expires_dt:
            return None

        sequence_mode = is_sequence_assignment(assignment)
        stage2_expires_dt = _stage2_expires_dt(stage1_expires_dt) if sequence_mode else stage1_expires_dt
        if ref_now >= stage2_expires_dt:
            return None

        bound_key_id: Optional[int] = None
        bound_key: Optional[dict[str, Any]] = None
        if assignment.get("vpn_key_id") is not None:
            for key in keys:
                if int(key["id"]) == int(assignment["vpn_key_id"]) and int(key["tariff_id"] or 0) != 1:
                    bound_key_id = int(key["id"])
                    bound_key = key
                    break

        trial_still_active = False
        if bound_key and not bound_key.get("panel_disabled_at"):
            key_exp = _parse_utc(bound_key.get("expires_at"))
            trial_still_active = bool(key_exp and key_exp > ref_now)

        base_amount_cents = int(tariff["price_rub"]) * 100
        claimed_terms = (
            _resolve_claimed_order_terms(conn, uid, assignment.get("claimed_order_id"))
            if sequence_mode
            else None
        )
        if sequence_mode:
            if claimed_terms is not None:
                discount_percent, final_amount_cents, discount_cents = claimed_terms
                discount_stage = 2 if discount_percent == STAGE2_DISCOUNT_PERCENT else 1
                expires_dt = stage1_expires_dt if discount_stage == 1 else stage2_expires_dt
                has_discount = discount_percent > 0 and discount_cents > 0
            elif ref_now < stage1_expires_dt:
                discount_stage = 1
                discount_percent = DISCOUNT_PERCENT
                expires_dt = stage1_expires_dt
                final_amount_cents, discount_cents = compute_discounted_price_cents(base_amount_cents, discount_percent)
                has_discount = discount_cents > 0
            else:
                discount_stage = 2
                discount_percent = STAGE2_DISCOUNT_PERCENT
                expires_dt = stage2_expires_dt
                final_amount_cents, discount_cents = compute_discounted_price_cents(base_amount_cents, discount_percent)
                has_discount = discount_cents > 0
        else:
            discount_stage = 1 if assignment["variant"] == VARIANT_DISCOUNT_10 else 0
            discount_percent = int(assignment.get("discount_percent") or 0)
            expires_dt = stage1_expires_dt
            final_amount_cents, discount_cents = compute_discounted_price_cents(base_amount_cents, discount_percent)
            has_discount = assignment["variant"] == VARIANT_DISCOUNT_10 and discount_percent > 0 and discount_cents > 0

        remaining_seconds = max(0, int((expires_dt - ref_now).total_seconds()))

        base_formatted = format_rub_from_cents(base_amount_cents)
        final_formatted = format_rub_from_cents(final_amount_cents)
        discount_formatted = format_rub_from_cents(discount_cents)
        expires_msk = format_msk_datetime(expires_dt)

        if has_discount:
            if trial_still_active:
                subtext = (
                    f"Скидка {discount_percent}%: {final_formatted} вместо {base_formatted} "
                    f"на первый месяц «Стандарта» до {expires_msk}. Оставшиеся дни триала сохранятся."
                )
            else:
                subtext = (
                    f"Скидка {discount_percent}%: {final_formatted} вместо {base_formatted} "
                    f"на первый месяц «Стандарта» до {expires_msk}."
                )
        else:
            subtext = (
                BASE_PRE_EXPIRY_SUBTEXT
                if trial_still_active
                else "Месячный тариф «Стандарт» — 30 дней доступа."
            )

        return {
            "active": True,
            "experiment_key": assignment["experiment_key"],
            "sequence_mode": sequence_mode,
            "discount_stage": discount_stage,
            "variant": assignment["variant"],
            "has_discount": has_discount,
            "offer_code": (OFFER_CODE_STAGE2 if discount_stage == 2 else OFFER_CODE) if has_discount else None,
            "discount_percent": discount_percent if has_discount else 0,
            "tariff_id": int(tariff["id"]),
            "product_code": "standard",
            "period_months": 1,
            "duration_days": int(tariff.get("duration_days") or 30),
            "base_amount_cents": base_amount_cents,
            "discount_cents": discount_cents if has_discount else 0,
            "final_amount_cents": final_amount_cents,
            "base_price_formatted": base_formatted,
            "final_price_formatted": final_formatted,
            "discount_formatted": discount_formatted if has_discount else "0 ₽",
            "assigned_at_utc": _format_utc(assigned_dt),
            "expires_at_utc": _format_utc(expires_dt),
            "expires_at_unix": int(expires_dt.timestamp()),
            "expires_at_msk": expires_msk,
            "stage1_expires_at_utc": _format_utc(stage1_expires_dt),
            "stage2_expires_at_utc": _format_utc(stage2_expires_dt) if sequence_mode else None,
            "stage2_expires_at_msk": format_msk_datetime(stage2_expires_dt) if sequence_mode else None,
            "remaining_seconds": remaining_seconds,
            "vpn_key_id": bound_key_id,
            "claimed_order_id": assignment.get("claimed_order_id"),
            "claim_pending": bool(assignment.get("claimed_order_id")),
            "button_text": f"Продлить на месяц за {final_formatted}",
            "subtext": subtext,
        }


def claim_discount_offer(
    user_id: int,
    order_id: str,
    *,
    discount_cents: int,
    renewal_amount_cents: int,
    renewal_period_days: int = 30,
    expected_discount_percent: Optional[int] = None,
    now: Optional[datetime] = None,
) -> bool:
    """Atomically reserve the single discount checkout for one pending order."""
    ref_now = _utc_now(now)
    uid = int(user_id)
    now_sql = _format_utc(ref_now)

    with get_db() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        if not is_discount_enabled(conn):
            return False
        if _has_commercial_subscription_payment(conn, uid):
            return False

        row = conn.execute(
            "SELECT * FROM first_purchase_discount_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()
        if not row:
            return False
        if row["variant"] != VARIANT_DISCOUNT_10 or int(row["discount_percent"] or 0) != DISCOUNT_PERCENT:
            return False
        if row["claimed_order_id"] is not None or row["redeemed_order_id"] is not None:
            return False

        stage1_expires_dt = _parse_utc(row["expires_at"])
        if not stage1_expires_dt:
            return False
        sequence_mode = is_sequence_assignment(dict(row))
        effective_end_dt = _stage2_expires_dt(stage1_expires_dt) if sequence_mode else stage1_expires_dt
        if ref_now >= effective_end_dt:
            return False

        active_percent = (
            (DISCOUNT_PERCENT if ref_now < stage1_expires_dt else STAGE2_DISCOUNT_PERCENT)
            if sequence_mode
            else int(row["discount_percent"] or 0)
        )
        if expected_discount_percent is not None and int(expected_discount_percent) != active_percent:
            return False

        cur = conn.execute("""
            UPDATE first_purchase_discount_assignments
            SET claimed_order_id = ?,
                claimed_at = ?,
                updated_at = ?
            WHERE user_id = ?
              AND variant = 'discount_10'
              AND claimed_order_id IS NULL
              AND redeemed_order_id IS NULL
        """, (str(order_id), now_sql, now_sql, uid))
        if cur.rowcount != 1:
            return False

        order_cur = conn.execute("""
            UPDATE payments
            SET offer_code = ?,
                discount_cents = ?,
                renewal_amount_cents = ?,
                renewal_period_days = ?
            WHERE order_id = ? AND user_id = ? AND status = 'pending'
        """, (
            OFFER_CODE,
            max(0, int(discount_cents)),
            max(0, int(renewal_amount_cents)),
            max(1, int(renewal_period_days)),
            str(order_id),
            uid,
        ))
        if order_cur.rowcount != 1:
            conn.execute("""
                UPDATE first_purchase_discount_assignments
                SET claimed_order_id = NULL, claimed_at = NULL, updated_at = ?
                WHERE user_id = ? AND claimed_order_id = ? AND redeemed_order_id IS NULL
            """, (now_sql, uid, str(order_id)))
            return False
        return True


def _release_discount_claim(conn, user_id: int, order_id: str, now_sql: str) -> bool:
    cur = conn.execute("""
        UPDATE first_purchase_discount_assignments
        SET claimed_order_id = NULL,
            claimed_at = NULL,
            updated_at = ?
        WHERE user_id = ?
          AND claimed_order_id = ?
          AND redeemed_order_id IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM payments p
              WHERE p.order_id = ? AND p.status IN ('paid', 'succeeded')
          )
    """, (now_sql, user_id, order_id, order_id))
    return cur.rowcount == 1


def release_discount_claim(user_id: int, order_id: str, *, now: Optional[datetime] = None) -> bool:
    """Release an unpaid reservation when provider initialization provably did not start."""
    with get_db() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        return _release_discount_claim(conn, int(user_id), str(order_id), _format_utc(_utc_now(now)))


def get_claimed_discount_orders_for_reconciliation(*, limit: int = 5) -> list[dict[str, Any]]:
    """Give active discount reservations their own bounded polling slots."""
    safe_limit = max(1, min(int(limit), 10))
    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return []
        rows = conn.execute(f"""
            SELECT p.*
            FROM first_purchase_discount_assignments a
            JOIN payments p ON p.order_id = a.claimed_order_id AND p.user_id = a.user_id
            WHERE a.redeemed_order_id IS NULL
              AND (
                  a.expires_at > CURRENT_TIMESTAMP
                  OR (
                      a.experiment_key = ?
                      AND datetime(a.expires_at, '+{STAGE2_WINDOW_HOURS} hours') > CURRENT_TIMESTAMP
                  )
              )
              AND p.offer_code = ?
              AND p.status = 'pending'
              AND p.paid_at IS NULL
              AND p.payment_type IN ('yookassa_qr', 'yookassa_card')
              AND COALESCE(p.yookassa_payment_id, '') != ''
            ORDER BY RANDOM()
            LIMIT ?
        """, (SEQUENCE_EXPERIMENT_KEY, OFFER_CODE, safe_limit)).fetchall()
        return [dict(row) for row in rows]


def reconcile_canceled_discount_order(user_id: int, order_id: str, provider_id: str) -> bool:
    """Apply a provider-confirmed cancellation and free the same reservation atomically."""
    if not provider_id:
        return False
    uid, oid = int(user_id), str(order_id)
    with get_db() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        cur = conn.execute("""
            UPDATE payments
            SET status = 'canceled', fulfillment_error = NULL
            WHERE user_id = ? AND order_id = ? AND yookassa_payment_id = ?
              AND offer_code = ? AND status = 'pending' AND paid_at IS NULL
        """, (uid, oid, provider_id, OFFER_CODE))
        if cur.rowcount != 1:
            return False
        _release_discount_claim(conn, uid, oid, _format_utc(_utc_now()))
        return True


def mark_discount_order_unconfirmed(user_id: int, order_id: str) -> bool:
    """Mark a claimed pending discount order without provider ID as awaiting safe retry/reconciliation."""
    uid = int(user_id)
    oid = str(order_id)
    try:
        with get_db() as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            if not _table_exists(conn, "first_purchase_discount_assignments"):
                return False
            cur = conn.execute("""
                UPDATE payments
                SET fulfillment_error = ?
                WHERE order_id = ?
                  AND user_id = ?
                  AND status = 'pending'
                  AND offer_code = ?
                  AND COALESCE(yookassa_payment_id, '') = ''
                  AND EXISTS (
                      SELECT 1 FROM first_purchase_discount_assignments a
                      WHERE a.user_id = ?
                        AND a.claimed_order_id = ?
                        AND a.redeemed_order_id IS NULL
                  )
            """, (PROVIDER_INIT_UNCONFIRMED, oid, uid, OFFER_CODE, uid, oid))
            return cur.rowcount == 1
    except Exception:
        logger.warning(
            "Failed to mark discount order unconfirmed user=%s order=%s",
            uid,
            oid,
            exc_info=True,
        )
        return False


def clear_discount_order_unconfirmed(user_id: int, order_id: str) -> bool:
    """Clear temporary provider-init reconciliation marker once provider ID is persisted."""
    uid = int(user_id)
    oid = str(order_id)
    try:
        with get_db() as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("""
                UPDATE payments
                SET fulfillment_error = NULL
                WHERE order_id = ?
                  AND user_id = ?
                  AND status = 'pending'
                  AND fulfillment_error IN (?, ?)
            """, (oid, uid, PROVIDER_INIT_UNCONFIRMED, PROVIDER_INIT_RETRYING))
            return cur.rowcount == 1
    except Exception:
        logger.warning(
            "Failed to clear discount order unconfirmed marker user=%s order=%s",
            uid,
            oid,
            exc_info=True,
        )
        return False


def acquire_unconfirmed_discount_order_for_retry(
    user_id: int,
    order_id: str,
    *,
    tariff_id: int,
    payment_type: str,
    amount_cents: int,
    vpn_key_id: Optional[int],
    auto_renew_requested: bool,
    now: Optional[datetime] = None,
) -> tuple[str, Optional[dict[str, Any]]]:
    """Atomically claim an unconfirmed discount order for idempotent retry with the same order_id."""
    ref_now = _utc_now(now)
    uid = int(user_id)
    oid = str(order_id)

    with get_db() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return "claimed", None
        if not is_discount_enabled(conn):
            return "claimed", None
        if _has_commercial_subscription_payment(conn, uid):
            return "claimed", None

        assignment = conn.execute(
            "SELECT * FROM first_purchase_discount_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()
        if (
            not assignment
            or assignment["variant"] != VARIANT_DISCOUNT_10
            or assignment["redeemed_order_id"] is not None
            or str(assignment["claimed_order_id"] or "") != oid
        ):
            return "claimed", None

        expires_dt = _parse_utc(assignment["expires_at"])
        if not expires_dt:
            return "claimed", None
        effective_end_dt = _stage2_expires_dt(expires_dt) if is_sequence_assignment(dict(assignment)) else expires_dt
        if ref_now >= effective_end_dt:
            return "claimed", None

        order_row = conn.execute(
            "SELECT * FROM payments WHERE order_id = ? AND user_id = ?",
            (oid, uid),
        ).fetchone()
        if not order_row:
            return "pending_reconciliation", None

        order = dict(order_row)
        if order.get("status") != "pending" or (order.get("yookassa_payment_id") or "").strip():
            return "claimed", None

        marker = str(order.get("fulfillment_error") or "")
        if marker == PROVIDER_INIT_RETRYING:
            return "pending_reconciliation", None
        if marker != PROVIDER_INIT_UNCONFIRMED:
            return "claimed", None

        same_params = (
            str(order.get("offer_code") or "") == OFFER_CODE
            and int(order.get("tariff_id") or 0) == int(tariff_id)
            and str(order.get("payment_type") or "") == str(payment_type)
            and int(order.get("amount_cents") or 0) == int(amount_cents)
            and (
                (order.get("vpn_key_id") is None and vpn_key_id is None)
                or (
                    order.get("vpn_key_id") is not None
                    and vpn_key_id is not None
                    and int(order["vpn_key_id"]) == int(vpn_key_id)
                )
            )
            and bool(order.get("auto_renew_requested")) == bool(auto_renew_requested)
        )
        if not same_params:
            return "pending_reconciliation", None

        cur = conn.execute("""
            UPDATE payments
            SET fulfillment_error = ?
            WHERE order_id = ?
              AND user_id = ?
              AND status = 'pending'
              AND COALESCE(yookassa_payment_id, '') = ''
              AND fulfillment_error = ?
        """, (PROVIDER_INIT_RETRYING, oid, uid, PROVIDER_INIT_UNCONFIRMED))
        if cur.rowcount != 1:
            return "pending_reconciliation", None

        order["fulfillment_error"] = PROVIDER_INIT_RETRYING
        return "retry", order


def mark_discount_order_redeemed(user_id: int, order_id: str, *, now: Optional[datetime] = None) -> bool:
    """Idempotently seal a user's single discount redemption on confirmed payment."""
    ref_now = _utc_now(now)
    now_sql = _format_utc(ref_now)
    uid = int(user_id)

    with get_db() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        cur = conn.execute("""
            UPDATE first_purchase_discount_assignments
            SET redeemed_order_id = ?,
                redeemed_at = COALESCE(redeemed_at, ?),
                claimed_order_id = ?,
                updated_at = ?
            WHERE user_id = ?
              AND variant = 'discount_10'
              AND (redeemed_order_id IS NULL OR redeemed_order_id = ?)
        """, (str(order_id), now_sql, str(order_id), now_sql, uid, str(order_id)))
        return cur.rowcount == 1


def scan_and_assign_discount_pilot_users(*, now: Optional[datetime] = None) -> int:
    """Enroll currently eligible pre-expiry trial users so non-cabinet visitors enter the A/B denominator."""
    ref_now = _utc_now(now)
    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return 0
        if not is_any_enrollment_enabled(conn):
            return 0
        candidates = conn.execute("""
            SELECT DISTINCT u.id
            FROM users u
            JOIN vpn_keys vk ON vk.user_id = u.id
            WHERE COALESCE(u.is_banned, 0) = 0
              AND vk.panel_disabled_at IS NULL
              AND vk.expires_at IS NOT NULL
              AND (
                  u.used_trial = 1
                  OR EXISTS (
                      SELECT 1 FROM trial_entitlements te
                      WHERE te.user_id = u.id AND te.status IN ('active', 'activated')
                  )
              )
              AND NOT EXISTS (
                  SELECT 1 FROM first_purchase_discount_assignments a
                  WHERE a.user_id = u.id
              )
        """).fetchall()

    assigned = 0
    for row in candidates:
        uid = int(row["id"])
        try:
            before = get_user_assignment(uid)
            if before is not None:
                continue
            offer = get_first_purchase_discount_offer(
                uid,
                now=ref_now,
                allow_assign=True,
                surface="background_scan",
            )
            if offer is not None:
                assigned += 1
        except Exception:
            logger.warning("Discount pilot scan failed for user=%s", uid, exc_info=True)
    return assigned


def claim_due_discount_reminders(*, now: Optional[datetime] = None, limit: int = 25) -> list[dict[str, Any]]:
    """Atomically claim at most one 24h-before-expiry reminder per active discount_10 user."""
    ref_now = _utc_now(now)
    now_sql = _format_utc(ref_now)
    safe_limit = max(1, min(int(limit), 100))

    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return []
        if not is_pilot_reminder_enabled(conn):
            return []
        tariff = _get_standard_monthly_tariff(conn)
        if not tariff:
            return []

        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")

        has_blocked = _table_exists(conn, "lifecycle_delivery_blocked")
        blocked_clause = (
            "AND NOT EXISTS (SELECT 1 FROM lifecycle_delivery_blocked b "
            "WHERE b.user_id = u.id AND b.telegram_id = u.telegram_id)"
            if has_blocked
            else ""
        )
        user_cols = _users_table_columns(conn)
        active_clause = "AND COALESCE(u.is_active, 1) != 0" if "is_active" in user_cols else ""
        notify_clause = "AND COALESCE(u.notify_expiry, 1) != 0" if "notify_expiry" in user_cols else ""
        rows = conn.execute(f"""
            SELECT a.user_id, a.discount_percent, a.expires_at, u.telegram_id
            FROM first_purchase_discount_assignments a
            JOIN users u ON u.id = a.user_id
            WHERE a.experiment_key = ?
              AND a.variant = 'discount_10'
              AND a.discount_percent = 10
              AND a.claimed_order_id IS NULL
              AND a.redeemed_order_id IS NULL
              AND a.reminder_attempt_at IS NULL
              AND a.reminder_sent_at IS NULL
              AND COALESCE(u.is_banned, 0) = 0
              {active_clause}
              {notify_clause}
              AND u.telegram_id IS NOT NULL
              AND u.telegram_id > 0
              {blocked_clause}
            ORDER BY a.expires_at ASC, a.user_id ASC
        """, (EXPERIMENT_KEY,)).fetchall()

        base_amount_cents = int(tariff["price_rub"]) * 100
        claimed: list[dict[str, Any]] = []
        for row in rows:
            if len(claimed) >= safe_limit:
                break
            uid = int(row["user_id"])
            expires_dt = _parse_utc(row["expires_at"])
            if not expires_dt:
                continue
            remaining_seconds = (expires_dt - ref_now).total_seconds()
            if remaining_seconds <= 0 or remaining_seconds > REMINDER_LEAD_HOURS * 3600:
                continue
            if _has_active_friend_subscription(conn, uid):
                continue
            if _has_commercial_subscription_payment(conn, uid):
                continue

            cur = conn.execute("""
                UPDATE first_purchase_discount_assignments
                SET reminder_attempt_at = ?,
                    updated_at = ?
                WHERE user_id = ?
                  AND reminder_attempt_at IS NULL
                  AND reminder_sent_at IS NULL
                  AND redeemed_order_id IS NULL
                  AND claimed_order_id IS NULL
            """, (now_sql, now_sql, uid))
            if cur.rowcount != 1:
                continue

            pct = int(row["discount_percent"] or DISCOUNT_PERCENT)
            final_cents, discount_cents = compute_discounted_price_cents(base_amount_cents, pct)
            claimed.append({
                "user_id": uid,
                "telegram_id": int(row["telegram_id"]),
                "discount_percent": pct,
                "base_amount_cents": base_amount_cents,
                "discount_cents": discount_cents,
                "final_amount_cents": final_cents,
                "base_price_formatted": format_rub_from_cents(base_amount_cents),
                "final_price_formatted": format_rub_from_cents(final_cents),
                "expires_at_utc": _format_utc(expires_dt),
                "expires_at_msk": format_msk_datetime(expires_dt),
            })
        return claimed


def mark_discount_reminder_sent(user_id: int, *, now: Optional[datetime] = None) -> bool:
    """Mark a claimed reminder or stage-2 offer as successfully delivered to Telegram."""
    ref_now = _utc_now(now)
    now_sql = _format_utc(ref_now)
    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        cur = conn.execute("""
            UPDATE first_purchase_discount_assignments
            SET reminder_sent_at = ?,
                updated_at = ?
            WHERE user_id = ? AND reminder_sent_at IS NULL
        """, (now_sql, now_sql, int(user_id)))
        return cur.rowcount == 1


def claim_due_stage2_discount_offers(*, now: Optional[datetime] = None, limit: int = 25) -> list[dict[str, Any]]:
    """Atomically claim at most one stage-2 (-20%, 48h) Telegram message per sequence user."""
    ref_now = _utc_now(now)
    now_sql = _format_utc(ref_now)
    safe_limit = max(1, min(int(limit), 100))

    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return []
        if not is_discount_enabled(conn):
            return []
        tariff = _get_standard_monthly_tariff(conn)
        if not tariff:
            return []

        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")

        has_blocked = _table_exists(conn, "lifecycle_delivery_blocked")
        blocked_clause = (
            "AND NOT EXISTS (SELECT 1 FROM lifecycle_delivery_blocked b "
            "WHERE b.user_id = u.id AND b.telegram_id = u.telegram_id)"
            if has_blocked
            else ""
        )
        user_cols = _users_table_columns(conn)
        active_clause = "AND COALESCE(u.is_active, 1) != 0" if "is_active" in user_cols else ""
        notify_clause = "AND COALESCE(u.notify_expiry, 1) != 0" if "notify_expiry" in user_cols else ""

        rows = conn.execute(f"""
            SELECT a.user_id, a.expires_at, a.vpn_key_id, u.telegram_id
            FROM first_purchase_discount_assignments a
            JOIN users u ON u.id = a.user_id
            WHERE a.experiment_key = ?
              AND a.variant = 'discount_10'
              AND a.claimed_order_id IS NULL
              AND a.redeemed_order_id IS NULL
              AND a.reminder_attempt_at IS NULL
              AND a.reminder_sent_at IS NULL
              AND COALESCE(u.is_banned, 0) = 0
              {active_clause}
              {notify_clause}
              AND u.telegram_id IS NOT NULL
              AND u.telegram_id > 0
              {blocked_clause}
            ORDER BY a.expires_at ASC, a.user_id ASC
        """, (SEQUENCE_EXPERIMENT_KEY,)).fetchall()

        base_amount_cents = int(tariff["price_rub"]) * 100
        claimed: list[dict[str, Any]] = []
        for row in rows:
            if len(claimed) >= safe_limit:
                break
            uid = int(row["user_id"])
            stage1_expires_dt = _parse_utc(row["expires_at"])
            if not stage1_expires_dt:
                continue
            stage2_expires_dt = _stage2_expires_dt(stage1_expires_dt)
            if ref_now < stage1_expires_dt or ref_now >= stage2_expires_dt:
                continue
            if _has_active_friend_subscription(conn, uid):
                continue
            if _has_commercial_subscription_payment(conn, uid):
                continue

            cur = conn.execute("""
                UPDATE first_purchase_discount_assignments
                SET reminder_attempt_at = ?,
                    updated_at = ?
                WHERE user_id = ?
                  AND experiment_key = ?
                  AND reminder_attempt_at IS NULL
                  AND reminder_sent_at IS NULL
                  AND redeemed_order_id IS NULL
                  AND claimed_order_id IS NULL
            """, (now_sql, now_sql, uid, SEQUENCE_EXPERIMENT_KEY))
            if cur.rowcount != 1:
                continue

            final_cents, discount_cents = compute_discounted_price_cents(base_amount_cents, STAGE2_DISCOUNT_PERCENT)
            claimed.append({
                "user_id": uid,
                "telegram_id": int(row["telegram_id"]),
                "vpn_key_id": int(row["vpn_key_id"]) if row["vpn_key_id"] is not None else None,
                "discount_stage": 2,
                "discount_percent": STAGE2_DISCOUNT_PERCENT,
                "base_amount_cents": base_amount_cents,
                "discount_cents": discount_cents,
                "final_amount_cents": final_cents,
                "base_price_formatted": format_rub_from_cents(base_amount_cents),
                "final_price_formatted": format_rub_from_cents(final_cents),
                "expires_at_utc": _format_utc(stage2_expires_dt),
                "expires_at_msk": format_msk_datetime(stage2_expires_dt),
            })
        return claimed


def claim_stage1_discount_notification(user_id: int, vpn_key_id: int) -> bool:
    """Reserve the initial message before delivery so worker retries cannot duplicate it."""
    uid = int(user_id)
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""
            SELECT a.expires_at, u.telegram_id FROM first_purchase_discount_assignments a
            JOIN users u ON u.id = a.user_id
            WHERE a.user_id = ? AND a.vpn_key_id = ? AND a.experiment_key = ?
              AND a.claimed_order_id IS NULL AND a.redeemed_order_id IS NULL
              AND COALESCE(u.is_banned, 0) = 0 AND COALESCE(u.notify_expiry, 1) != 0
        """, (uid, int(vpn_key_id), SEQUENCE_EXPERIMENT_KEY)).fetchone()
        if not row or _has_commercial_subscription_payment(conn, uid):
            return False
        deadline = _parse_utc(row["expires_at"])
        if not deadline or _utc_now() >= deadline:
            return False
        if _table_exists(conn, "lifecycle_delivery_blocked") and conn.execute("""
            SELECT 1 FROM lifecycle_delivery_blocked WHERE user_id = ? AND telegram_id = ?
        """, (uid, row["telegram_id"])).fetchone():
            return False
        cur = conn.execute("""
            INSERT OR IGNORE INTO lifecycle_events (user_id, event_key)
            VALUES (?, 'first_purchase_sequence_stage1_attempt')
        """, (uid,))
        return cur.rowcount == 1


def is_user_in_discount_sequence(user_id: int) -> bool:
    """Return True if the user is assigned to the unified 10% -> 20% discount sequence."""
    assignment = get_user_assignment(user_id)
    return is_sequence_assignment(assignment)


def should_suppress_service_expiry_notification(
    user_id: int,
    vpn_key_id: int,
    stage: str,
    *,
    now: Optional[datetime] = None,
) -> bool:
    """Suppress service expiring_3d/expired notices for sequence trialists without affecting paid users."""
    if stage not in {"expiring_3d", "expired"}:
        return False
    ref_now = _utc_now(now)
    uid = int(user_id)
    kid = int(vpn_key_id)

    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        if not is_discount_enabled(conn):
            return False
        if _has_commercial_subscription_payment(conn, uid):
            return False

        row = conn.execute(
            """
            SELECT experiment_key, vpn_key_id, redeemed_order_id
            FROM first_purchase_discount_assignments
            WHERE user_id = ?
            """,
            (uid,),
        ).fetchone()
        if row is not None:
            if row["redeemed_order_id"] is not None:
                return False
            if str(row["experiment_key"] or "") != SEQUENCE_EXPERIMENT_KEY:
                return False
            bound_key_id = row["vpn_key_id"]
            if bound_key_id is not None and int(bound_key_id) != kid:
                return False
            return True

        if stage != "expiring_3d" or not is_sequence_enrollment_enabled(conn):
            return False
        user_row = conn.execute(
            """
            SELECT id, is_banned, used_trial, normal_used_bytes, lte_used_bytes
            FROM users
            WHERE id = ?
            """,
            (uid,),
        ).fetchone()
        if not user_row or user_row["is_banned"]:
            return False
        user = dict(user_row)
        if _has_active_friend_subscription(conn, uid):
            return False
        if not _get_standard_monthly_tariff(conn):
            return False
        key_rows = conn.execute(
            """
            SELECT id, tariff_id, expires_at, traffic_used, connect_notified, last_online_at, panel_disabled_at
            FROM vpn_keys
            WHERE user_id = ?
            ORDER BY expires_at DESC, id DESC
            """,
            (uid,),
        ).fetchall()
        keys = [dict(r) for r in key_rows]
        trial_key = _resolve_trial_key(conn, user, keys)
        if not trial_key or int(trial_key["id"]) != kid:
            return False
        if trial_key["panel_disabled_at"]:
            return False
        if not _trial_key_has_confirmed_traffic(user, trial_key, len(keys)):
            return False
        exp_dt = _parse_utc(trial_key["expires_at"])
        return bool(exp_dt and exp_dt > ref_now)


def should_suppress_expired_notification_for_key(vpn_key_id: int) -> bool:
    """Suppress service 'expired' notification for an unredeemed sequence trial key."""
    kid = int(vpn_key_id)
    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return False
        if not is_discount_enabled(conn):
            return False
        row = conn.execute(
            """
            SELECT a.user_id
            FROM first_purchase_discount_assignments a
            JOIN vpn_keys vk ON vk.user_id = a.user_id AND vk.id = ?
            WHERE a.experiment_key = ?
              AND a.redeemed_order_id IS NULL
              AND (a.vpn_key_id IS NULL OR a.vpn_key_id = ?)
            LIMIT 1
            """,
            (kid, SEQUENCE_EXPERIMENT_KEY, kid),
        ).fetchone()
        if not row:
            return False
        if _has_commercial_subscription_payment(conn, int(row["user_id"])):
            return False
        return True


def _empty_bucket() -> dict[str, Any]:
    return {
        "assigned_users": 0,
        "immature_assigned_users": 0,
        "first_paid_users": 0,
        "discounted_first_paid_users": 0,
        "first_paid_revenue_cents": 0,
        "reminders_sent": 0,
    }


def _finalize_bucket(raw: dict[str, Any]) -> dict[str, Any]:
    denom = int(raw["assigned_users"])
    paid = int(raw["first_paid_users"])
    rev_cents = int(raw["first_paid_revenue_cents"])
    rev_rub = round(rev_cents / 100.0, 2)
    return {
        "assigned_users": denom,
        "immature_assigned_users": int(raw["immature_assigned_users"]),
        "first_paid_users": paid,
        "discounted_first_paid_users": int(raw["discounted_first_paid_users"]),
        "first_paid_rate": round(paid / denom, 4) if denom else None,
        "first_paid_revenue_cents": rev_cents,
        "first_paid_revenue_rub": rev_rub,
        "revenue_per_assigned_cents": round(rev_cents / denom) if denom else None,
        "revenue_per_assigned_rub": round(rev_cents / 100.0 / denom, 2) if denom else None,
        "reminders_sent": int(raw["reminders_sent"]),
    }


def get_first_purchase_discount_metrics(
    *,
    window_days: int = 14,
    now: Optional[datetime] = None,
    experiment_key: Optional[str] = None,
) -> dict[str, Any]:
    """Compute completed 14-day metrics across assigned users (optionally filtered by experiment_key)."""
    ref_now = _utc_now(now)
    safe_window = max(1, int(window_days))
    cutoff = ref_now - timedelta(days=safe_window)

    overall_raw = _empty_bucket()
    groups_raw = {
        VARIANT_CONTROL: _empty_bucket(),
        VARIANT_DISCOUNT_10: _empty_bucket(),
    }

    with get_db() as conn:
        if _table_exists(conn, "first_purchase_discount_assignments"):
            if experiment_key:
                rows = conn.execute("""
                    SELECT user_id, variant, assigned_at, reminder_sent_at
                    FROM first_purchase_discount_assignments
                    WHERE experiment_key = ?
                    ORDER BY assigned_at ASC, user_id ASC
                """, (str(experiment_key),)).fetchall()
            else:
                rows = conn.execute("""
                    SELECT user_id, variant, assigned_at, reminder_sent_at
                    FROM first_purchase_discount_assignments
                    ORDER BY assigned_at ASC, user_id ASC
                """).fetchall()

            for row in rows:
                variant = str(row["variant"])
                if variant not in groups_raw:
                    continue
                assigned_dt = _parse_utc(row["assigned_at"])
                if not assigned_dt:
                    continue
                if assigned_dt > cutoff:
                    overall_raw["immature_assigned_users"] += 1
                    groups_raw[variant]["immature_assigned_users"] += 1
                    continue

                uid = int(row["user_id"])
                overall_raw["assigned_users"] += 1
                groups_raw[variant]["assigned_users"] += 1

                if row["reminder_sent_at"]:
                    rem_dt = _parse_utc(row["reminder_sent_at"])
                    if rem_dt and assigned_dt <= rem_dt <= assigned_dt + timedelta(days=safe_window):
                        overall_raw["reminders_sent"] += 1
                        groups_raw[variant]["reminders_sent"] += 1

                pay = conn.execute("""
                    SELECT amount_cents, paid_at, offer_code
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
                    if paid_dt and assigned_dt <= paid_dt <= assigned_dt + timedelta(days=safe_window):
                        cents = int(pay["amount_cents"] or 0)
                        is_disc = str(pay["offer_code"] or "") == OFFER_CODE
                        for bucket in (overall_raw, groups_raw[variant]):
                            bucket["first_paid_users"] += 1
                            bucket["first_paid_revenue_cents"] += cents
                            if is_disc:
                                bucket["discounted_first_paid_users"] += 1

    return {
        "experiment_key": experiment_key or EXPERIMENT_KEY,
        "window_days": safe_window,
        "evaluated_at_utc": _format_utc(ref_now),
        "evaluated_at_msk": format_msk_datetime(ref_now),
        "completed_window_cutoff_utc": _format_utc(cutoff),
        "completed_window_cutoff_msk": format_msk_datetime(cutoff),
        "overall": _finalize_bucket(overall_raw),
        "groups": {
            VARIANT_CONTROL: _finalize_bucket(groups_raw[VARIANT_CONTROL]),
            VARIANT_DISCOUNT_10: _finalize_bucket(groups_raw[VARIANT_DISCOUNT_10]),
        },
    }


__all__ = [
    "DISCOUNT_PERCENT",
    "EXPERIMENT_KEY",
    "MSK",
    "OFFER_CODE",
    "OFFER_CODE_STAGE2",
    "OFFER_ENTRY_REMINDER",
    "OFFER_ENTRY_STAGE2",
    "OFFER_WINDOW_HOURS",
    "PROVIDER_INIT_RETRYING",
    "PROVIDER_INIT_UNCONFIRMED",
    "REMINDER_LEAD_HOURS",
    "SEQUENCE_EXPERIMENT_KEY",
    "SETTING_ENABLED",
    "SETTING_ENROLL_NEW",
    "SETTING_REMINDER_ENABLED",
    "SETTING_SEQUENCE_ENABLED",
    "STAGE2_DISCOUNT_PERCENT",
    "STAGE2_WINDOW_HOURS",
    "VARIANT_CONTROL",
    "VARIANT_DISCOUNT_10",
    "acquire_unconfirmed_discount_order_for_retry",
    "assign_variant_for_user",
    "claim_discount_offer",
    "claim_due_discount_reminders",
    "claim_due_stage2_discount_offers",
    "clear_discount_order_unconfirmed",
    "compute_discounted_price_cents",
    "create_schema",
    "format_msk_datetime",
    "format_rub_from_cents",
    "get_claimed_discount_orders_for_reconciliation",
    "get_first_purchase_discount_metrics",
    "get_first_purchase_discount_offer",
    "get_user_assignment",
    "is_any_enrollment_enabled",
    "is_discount_enabled",
    "is_pilot_enabled",
    "is_pilot_enrollment_enabled",
    "is_pilot_reminder_enabled",
    "is_sequence_assignment",
    "is_sequence_enabled",
    "is_sequence_enrollment_enabled",
    "is_standard_monthly_tariff",
    "is_user_in_discount_sequence",
    "mark_discount_order_redeemed",
    "mark_discount_order_unconfirmed",
    "mark_discount_reminder_sent",
    "reconcile_canceled_discount_order",
    "release_discount_claim",
    "scan_and_assign_discount_pilot_users",
    "should_suppress_expired_notification_for_key",
    "should_suppress_service_expiry_notification",
]
