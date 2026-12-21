"""First-purchase discount engine: legacy A/B pilot, 10%->20% sequence, and early 10%->15%->20% sequence.

Disabled by default via settings:
- trial_price_early_sequence_enabled ('0'): independent early 25-day Telegram trial sequence switch
  When enabled, eligible 25-day Telegram trialists (without connection requirement) receive three
  UTC-anchored windows from trial activated_at (inclusive start, exclusive end) for any active
  paid public plan or commercial custom constructor on their first commercial order:
  +72h..+120h (-10%), +168h..+216h (-15%), +312h..+360h (-20%). Ordinary price between windows
  and after +360h. Supersedes creating legacy discounts and old marketing duplicates for this cohort.
- trial_price_sequence_enabled ('0'): unified two-stage pre-expiry sequence switch (off => legacy A/B or off)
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
EARLY_SEQUENCE_EXPERIMENT_KEY = "first_purchase_early_seq_10_15_20"
OFFER_CODE = "first_purchase_discount_10"
OFFER_CODE_STAGE_15 = "first_purchase_discount_15"
OFFER_CODE_STAGE2 = "first_purchase_discount_20"
OFFER_ENTRY_REMINDER = "first_purchase_discount_10_reminder"
OFFER_ENTRY_STAGE2 = "first_purchase_discount_20"
OFFER_ENTRY_EARLY_SEQUENCE = "trial_first_purchase"
DISCOUNT_OFFER_CODES = frozenset({OFFER_CODE, OFFER_CODE_STAGE_15, OFFER_CODE_STAGE2})

VARIANT_CONTROL = "control"
VARIANT_DISCOUNT_10 = "discount_10"
DISCOUNT_PERCENT = 10
STAGE2_DISCOUNT_PERCENT = 20
EARLY_STAGE1_DISCOUNT_PERCENT = 10
EARLY_STAGE2_DISCOUNT_PERCENT = 15
EARLY_STAGE3_DISCOUNT_PERCENT = 20
OFFER_WINDOW_HOURS = 72
STAGE2_WINDOW_HOURS = 48
REMINDER_LEAD_HOURS = 24
EARLY_SEQUENCE_WINDOWS = (
    (1, 72, 120, EARLY_STAGE1_DISCOUNT_PERCENT, OFFER_CODE),
    (2, 168, 216, EARLY_STAGE2_DISCOUNT_PERCENT, OFFER_CODE_STAGE_15),
    (3, 312, 360, EARLY_STAGE3_DISCOUNT_PERCENT, OFFER_CODE_STAGE2),
)
EARLY_SEQUENCE_END_HOURS = 360
EARLY_TRIAL_REQUIRED_DAYS = 25
EARLY_TRIAL_MIN_SPAN_DAYS = 24

PUBLIC_COMMERCIAL_PRODUCT_CODES = frozenset({"economy", "standard", "family"})

SETTING_ENABLED = "trial_price_pilot_enabled"
SETTING_ENROLL_NEW = "trial_price_pilot_enroll_new"
SETTING_REMINDER_ENABLED = "trial_price_pilot_reminder_enabled"
SETTING_SEQUENCE_ENABLED = "trial_price_sequence_enabled"
SETTING_EARLY_SEQUENCE_ENABLED = "trial_price_early_sequence_enabled"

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
    create_early_sequence_schema(conn)


def create_early_sequence_schema(conn) -> None:
    """Additive v82 schema: default-off early sequence flag and atomic per-stage promo dedup table."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS first_purchase_discount_notifications (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            experiment_key TEXT NOT NULL,
            discount_stage INTEGER NOT NULL CHECK(discount_stage IN (1, 2, 3)),
            offer_code TEXT NOT NULL,
            discount_percent INTEGER NOT NULL CHECK(discount_percent IN (10, 15, 20)),
            expires_at DATETIME NOT NULL,
            attempt_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            sent_at DATETIME,
            PRIMARY KEY (user_id, experiment_key, discount_stage)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_fpd_notifications_exp_stage
            ON first_purchase_discount_notifications(experiment_key, discount_stage, sent_at)
    """)
    has_settings = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'settings'"
    ).fetchone()
    if has_settings:
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            (SETTING_EARLY_SEQUENCE_ENABLED, "0"),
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


def is_early_sequence_enabled(conn=None) -> bool:
    if conn is not None:
        return _get_setting_conn(conn, SETTING_EARLY_SEQUENCE_ENABLED, "0") == "1"
    with get_db() as db_conn:
        return _get_setting_conn(db_conn, SETTING_EARLY_SEQUENCE_ENABLED, "0") == "1"


def is_discount_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) or is_sequence_enabled(conn) or is_early_sequence_enabled(conn)
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) or is_sequence_enabled(db_conn) or is_early_sequence_enabled(db_conn)


def is_pilot_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_ENROLL_NEW, "0") == "1"
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) and _get_setting_conn(db_conn, SETTING_ENROLL_NEW, "0") == "1"


def is_sequence_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        if not is_sequence_enabled(conn) or is_early_sequence_enabled(conn):
            return False
        if is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_ENROLL_NEW, "0") != "1":
            return False
        return True
    with get_db() as db_conn:
        return is_sequence_enrollment_enabled(db_conn)


def is_any_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        return (
            is_early_sequence_enabled(conn)
            or is_sequence_enrollment_enabled(conn)
            or is_pilot_enrollment_enabled(conn)
        )
    with get_db() as db_conn:
        return (
            is_early_sequence_enabled(db_conn)
            or is_sequence_enrollment_enabled(db_conn)
            or is_pilot_enrollment_enabled(db_conn)
        )


def is_pilot_reminder_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_REMINDER_ENABLED, "0") == "1"
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) and _get_setting_conn(db_conn, SETTING_REMINDER_ENABLED, "0") == "1"


def is_sequence_assignment(assignment: Optional[dict[str, Any]]) -> bool:
    return bool(assignment and str(assignment.get("experiment_key") or "") == SEQUENCE_EXPERIMENT_KEY)


def is_early_sequence_assignment(assignment: Optional[dict[str, Any]]) -> bool:
    return bool(assignment and str(assignment.get("experiment_key") or "") == EARLY_SEQUENCE_EXPERIMENT_KEY)


def _stage2_expires_dt(stage1_expires_dt: datetime) -> datetime:
    return stage1_expires_dt + timedelta(hours=STAGE2_WINDOW_HOURS)


def _resolve_early_window(source_dt: datetime, ref_now: datetime) -> Optional[dict[str, Any]]:
    """Resolve active early-sequence window using inclusive start and exclusive end in UTC."""
    base = _utc_now(source_dt)
    now_utc = _utc_now(ref_now)
    for stage, start_h, end_h, pct, code in EARLY_SEQUENCE_WINDOWS:
        start_dt = base + timedelta(hours=start_h)
        end_dt = base + timedelta(hours=end_h)
        if start_dt <= now_utc < end_dt:
            return {
                "discount_stage": stage,
                "start_hours": start_h,
                "end_hours": end_h,
                "start_dt": start_dt,
                "expires_dt": end_dt,
                "discount_percent": pct,
                "offer_code": code,
            }
    return None


def _resolve_early_window_by_percent(source_dt: datetime, discount_percent: int) -> dict[str, Any]:
    """Return the early-sequence window metadata matching a locked pending order's discount percent."""
    base = _utc_now(source_dt)
    pct_int = int(discount_percent)
    for stage, start_h, end_h, pct, code in EARLY_SEQUENCE_WINDOWS:
        if pct == pct_int:
            return {
                "discount_stage": stage,
                "start_hours": start_h,
                "end_hours": end_h,
                "start_dt": base + timedelta(hours=start_h),
                "expires_dt": base + timedelta(hours=end_h),
                "discount_percent": pct,
                "offer_code": code,
            }
    stage, start_h, end_h, pct, code = EARLY_SEQUENCE_WINDOWS[0]
    return {
        "discount_stage": stage,
        "start_hours": start_h,
        "end_hours": end_h,
        "start_dt": base + timedelta(hours=start_h),
        "expires_dt": base + timedelta(hours=end_h),
        "discount_percent": pct,
        "offer_code": code,
    }


def _users_table_columns(conn) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}


def _payments_table_columns(conn) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(payments)").fetchall()}


def _resolve_claimed_order_details(
    conn,
    user_id: int,
    claimed_order_id: Optional[str],
    *,
    allow_15: bool = False,
) -> Optional[dict[str, Any]]:
    """Preserve locked terms and selected plan metadata of an open pending discounted order."""
    if not claimed_order_id:
        return None
    pay_cols = _payments_table_columns(conn)
    custom_expr = "COALESCE(is_custom_tariff, 0) AS is_custom_tariff" if "is_custom_tariff" in pay_cols else "0 AS is_custom_tariff"
    dev_expr = "requested_device_limit" if "requested_device_limit" in pay_cols else "NULL AS requested_device_limit"
    lte_expr = "requested_lte_quota_gb" if "requested_lte_quota_gb" in pay_cols else "NULL AS requested_lte_quota_gb"
    order_row = conn.execute(
        f"""
        SELECT status, tariff_id, vpn_key_id, amount_cents, discount_cents,
               renewal_amount_cents, renewal_period_days,
               {custom_expr}, {dev_expr}, {lte_expr}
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
    _, disc_15 = compute_discounted_price_cents(order_base, EARLY_STAGE2_DISCOUNT_PERCENT)
    _, disc_20 = compute_discounted_price_cents(order_base, STAGE2_DISCOUNT_PERCENT)
    if order_disc == disc_20 and order_disc != disc_10 and (not allow_15 or order_disc != disc_15):
        pct = STAGE2_DISCOUNT_PERCENT
    elif allow_15 and order_disc == disc_15 and order_disc != disc_10:
        pct = EARLY_STAGE2_DISCOUNT_PERCENT
    else:
        pct = DISCOUNT_PERCENT
    return {
        "discount_percent": pct,
        "base_amount_cents": order_base,
        "final_amount_cents": order_final,
        "discount_cents": order_disc,
        "claimed_order_id": str(claimed_order_id),
        "claimed_tariff_id": int(order_row["tariff_id"]) if order_row["tariff_id"] is not None else None,
        "vpn_key_id": int(order_row["vpn_key_id"]) if order_row["vpn_key_id"] is not None else None,
        "is_custom_tariff": bool(order_row["is_custom_tariff"]),
        "requested_device_limit": (
            int(order_row["requested_device_limit"])
            if order_row["requested_device_limit"] is not None
            else None
        ),
        "requested_lte_quota_gb": (
            int(order_row["requested_lte_quota_gb"])
            if order_row["requested_lte_quota_gb"] is not None
            else None
        ),
    }


def _resolve_claimed_order_terms(
    conn,
    user_id: int,
    claimed_order_id: Optional[str],
) -> Optional[tuple[int, int, int]]:
    """Preserve locked (discount_percent, final_amount_cents, discount_cents) of an open pending order."""
    details = _resolve_claimed_order_details(conn, user_id, claimed_order_id, allow_15=False)
    if details is None:
        return None
    return details["discount_percent"], details["final_amount_cents"], details["discount_cents"]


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


def is_public_commercial_tariff(tariff: Optional[dict[str, Any]]) -> bool:
    """Check whether a tariff row is an active paid public commercial plan of any period."""
    if not tariff:
        return False
    if not bool(tariff.get("is_active", 1)):
        return False
    code = str(tariff.get("product_code") or "").strip().lower()
    if code not in PUBLIC_COMMERCIAL_PRODUCT_CODES:
        return False
    period_raw = tariff.get("period_months")
    try:
        period = int(period_raw) if period_raw is not None else int(tariff.get("duration_days") or 0)
        if period <= 0 or int(tariff.get("duration_days") or 0) <= 0:
            return False
    except (TypeError, ValueError):
        return False
    try:
        return int(tariff.get("price_rub") or 0) > 0
    except (TypeError, ValueError):
        return False


def _known_trial_bonus_days(conn, user_id: int) -> int:
    """Sum recorded non-trial bonus days (referrals + campaign entry grants) for a trialist."""
    uid = int(user_id)
    total = 0
    if _table_exists(conn, "referral_stats"):
        row = conn.execute(
            "SELECT COALESCE(SUM(total_reward_days), 0) AS days FROM referral_stats WHERE referrer_id = ?",
            (uid,),
        ).fetchone()
        if row:
            total += max(0, int(row["days"] or 0))
    if _table_exists(conn, "campaign_bonus_grants"):
        row = conn.execute(
            "SELECT COALESCE(SUM(days), 0) AS days FROM campaign_bonus_grants WHERE user_id = ? AND status = 'applied'",
            (uid,),
        ).fetchone()
        if row:
            total += max(0, int(row["days"] or 0))
    return total


def _resolve_early_sequence_trial_context(
    conn,
    user: dict[str, Any],
    keys: list[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    """Reliably identify a 25-day Telegram trialist and their UTC source timestamp.

    Rules:
    - Telegram identity only (`identity_source == 'telegram'` and `telegram_id > 0`).
    - Confirmed via `trial_entitlements` (active/activated) and/or trial payment (`payment_type='trial'`
      or `operation_type='trial_start'`, excluding `email_paid_trial`).
    - No VPN connection / traffic requirement.
    - Source time is `trial_entitlements.activated_at`; for legacy rows without `activated_at`,
      a reliable confirmation timestamp (`payments.paid_at`/`created_at` or `trial_duration_assignments.provisioned_at`)
      is accepted. Never inferred from `vpn_keys.expires_at` or `users.created_at`.
    - Confirms 25-day Telegram trial via `trial_duration_assignments.assigned_days == 25`,
      trial `payments.period_days == 25`, or active entitlement span `(expires_at - activated_at) - bonus_days >= 24d`.
    """
    uid = int(user["id"])
    identity_source = str(user.get("identity_source") or "telegram").strip().lower()
    if identity_source != "telegram":
        return None
    if int(user.get("telegram_id") or 0) <= 0:
        return None
    if not keys:
        return None

    trial_ent = None
    if _table_exists(conn, "trial_entitlements"):
        ent_row = conn.execute(
            "SELECT status, vpn_key_id, activated_at, duration_days FROM trial_entitlements WHERE user_id = ?",
            (uid,),
        ).fetchone()
        if ent_row is not None:
            trial_ent = dict(ent_row)
            if str(trial_ent.get("status") or "") not in {"active", "activated"}:
                return None

    pay_cols = _payments_table_columns(conn)
    created_expr = "created_at" if "created_at" in pay_cols else "NULL AS created_at"
    offer_expr = "COALESCE(offer_code, '')" if "offer_code" in pay_cols else "''"
    op_expr = "COALESCE(operation_type, '')" if "operation_type" in pay_cols else "''"
    trial_pay_row = conn.execute(
        f"""
        SELECT id, vpn_key_id, period_days, paid_at, {created_expr}
        FROM payments
        WHERE user_id = ?
          AND (
              COALESCE(payment_type, '') = 'trial'
              OR {op_expr} = 'trial_start'
          )
          AND {offer_expr} != 'email_paid_trial'
          AND status IN ('paid', 'succeeded')
        ORDER BY id DESC
        LIMIT 1
        """,
        (uid,),
    ).fetchone()
    trial_pay = dict(trial_pay_row) if trial_pay_row else None

    if trial_ent is None and trial_pay is None:
        return None

    trial_key: Optional[dict[str, Any]] = None
    if trial_ent is not None and trial_ent.get("vpn_key_id") is not None:
        target_kid = int(trial_ent["vpn_key_id"])
        for key in keys:
            if int(key["id"]) == target_kid:
                if int(key.get("tariff_id") or 0) != 1:
                    trial_key = key
                break
    elif trial_pay is not None and trial_pay.get("vpn_key_id") is not None:
        target_kid = int(trial_pay["vpn_key_id"])
        for key in keys:
            if int(key["id"]) == target_kid:
                if int(key.get("tariff_id") or 0) != 1:
                    trial_key = key
                break
    else:
        trial_key = _resolve_trial_key(conn, user, keys)

    if not trial_key or trial_key.get("panel_disabled_at"):
        return None

    tda = None
    if _table_exists(conn, "trial_duration_assignments"):
        tda_row = conn.execute(
            "SELECT assigned_days, provisioned_at FROM trial_duration_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()
        if tda_row is not None:
            tda = dict(tda_row)

    source_dt: Optional[datetime] = None
    if trial_ent is not None and trial_ent.get("activated_at"):
        source_dt = _parse_utc(trial_ent.get("activated_at"))
    if source_dt is None and trial_pay is not None:
        source_dt = _parse_utc(trial_pay.get("paid_at")) or _parse_utc(trial_pay.get("created_at"))
    if source_dt is None and tda is not None and int(tda.get("assigned_days") or 0) == EARLY_TRIAL_REQUIRED_DAYS:
        source_dt = _parse_utc(tda.get("provisioned_at"))
    if source_dt is None:
        return None

    # Confirm 25-day Telegram trial duration reliably.
    confirmed_25d = False
    if trial_ent is not None and trial_ent.get("duration_days") is not None:
        if int(trial_ent["duration_days"]) != EARLY_TRIAL_REQUIRED_DAYS:
            return None
        confirmed_25d = True
    elif tda is not None:
        if int(tda.get("assigned_days") or 0) != EARLY_TRIAL_REQUIRED_DAYS:
            return None
        confirmed_25d = True
    elif trial_pay is not None and trial_pay.get("period_days") is not None and int(trial_pay.get("period_days") or 0) > 0:
        if int(trial_pay["period_days"]) != EARLY_TRIAL_REQUIRED_DAYS:
            return None
        confirmed_25d = True
    elif trial_ent is not None and trial_ent.get("activated_at"):
        exp_dt = _parse_utc(trial_key.get("expires_at"))
        if not exp_dt:
            return None
        bonus_days = _known_trial_bonus_days(conn, uid)
        effective_span = (exp_dt - source_dt) - timedelta(days=bonus_days)
        if effective_span < timedelta(days=EARLY_TRIAL_MIN_SPAN_DAYS):
            return None
        confirmed_25d = True

    if not confirmed_25d:
        return None

    return {
        "vpn_key_id": int(trial_key["id"]),
        "trial_key": trial_key,
        "source_dt": source_dt,
    }


def _load_user_for_discount(conn, user_id: int) -> Optional[dict[str, Any]]:
    user_cols = _users_table_columns(conn)
    id_src_expr = "COALESCE(identity_source, 'telegram') AS identity_source" if "identity_source" in user_cols else "'telegram' AS identity_source"
    row = conn.execute(
        f"""
        SELECT id, telegram_id, is_banned, used_trial, normal_used_bytes, lte_used_bytes, {id_src_expr}
        FROM users
        WHERE id = ?
        """,
        (int(user_id),),
    ).fetchone()
    return dict(row) if row else None


def is_user_in_early_sequence_cohort(user_id: int, conn=None) -> bool:
    """Return True if user is in or eligible for the early 10/15/20 25-day Telegram trial cohort."""
    uid = int(user_id)

    def _check(c) -> bool:
        if _table_exists(c, "first_purchase_discount_assignments"):
            row = c.execute(
                "SELECT experiment_key FROM first_purchase_discount_assignments WHERE user_id = ?",
                (uid,),
            ).fetchone()
            if row is not None:
                return str(row["experiment_key"] or "") == EARLY_SEQUENCE_EXPERIMENT_KEY
        if not is_early_sequence_enabled(c):
            return False
        user = _load_user_for_discount(c, uid)
        if not user or user.get("is_banned"):
            return False
        if _has_active_friend_subscription(c, uid):
            return False
        if _has_commercial_subscription_payment(c, uid):
            return False
        key_rows = c.execute(
            """
            SELECT id, tariff_id, expires_at, traffic_used, connect_notified, last_online_at, panel_disabled_at
            FROM vpn_keys
            WHERE user_id = ?
            ORDER BY expires_at DESC, id DESC
            """,
            (uid,),
        ).fetchall()
        keys = [dict(r) for r in key_rows]
        return _resolve_early_sequence_trial_context(c, user, keys) is not None

    if conn is not None:
        return _check(conn)
    with get_db() as db_conn:
        return _check(db_conn)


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


def _has_any_public_commercial_tariff(conn) -> bool:
    rows = conn.execute("""
        SELECT is_active, product_code, period_months, duration_days, price_rub
        FROM tariffs
        WHERE is_active = 1 AND COALESCE(price_rub, 0) > 0
    """).fetchall()
    return any(is_public_commercial_tariff(dict(r)) for r in rows)


def get_first_purchase_discount_offer(
    user_id: int,
    *,
    now: Optional[datetime] = None,
    allow_assign: bool = True,
    surface: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Evaluate active pilot/sequence/early-sequence offer for a user, enrolling once when enabled."""
    ref_now = _utc_now(now)
    uid = int(user_id)

    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return None
        if not is_discount_enabled(conn):
            return None

        user = _load_user_for_discount(conn, uid)
        if not user or user["is_banned"]:
            return None
        if _has_active_friend_subscription(conn, uid):
            return None
        if _has_commercial_subscription_payment(conn, uid):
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
            early_enabled = is_early_sequence_enabled(conn)
            if early_enabled:
                early_ctx = _resolve_early_sequence_trial_context(conn, user, keys)
                if early_ctx is not None:
                    # Early 25-day Telegram trial cohort supersedes creating legacy discounts.
                    if not allow_assign or not _has_any_public_commercial_tariff(conn):
                        return None
                    source_dt = early_ctx["source_dt"]
                    window = _resolve_early_window(source_dt, ref_now)
                    key_expiry = _parse_utc(early_ctx["trial_key"].get("expires_at"))
                    if window is None or not key_expiry or key_expiry <= ref_now:
                        return None
                    assigned_sql = _format_utc(source_dt)
                    expires_sql = _format_utc(source_dt + timedelta(hours=EARLY_SEQUENCE_END_HOURS))
                    now_sql = _format_utc(ref_now)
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
                        EARLY_SEQUENCE_EXPERIMENT_KEY,
                        VARIANT_DISCOUNT_10,
                        DISCOUNT_PERCENT,
                        int(early_ctx["vpn_key_id"]),
                        surface,
                        assigned_sql,
                        expires_sql,
                        now_sql,
                    ))
                    assignment_row = conn.execute(
                        "SELECT * FROM first_purchase_discount_assignments WHERE user_id = ?",
                        (uid,),
                    ).fetchone()
                    if assignment_row is None:
                        return None

            if assignment_row is None:
                if not allow_assign or not (is_sequence_enrollment_enabled(conn) or is_pilot_enrollment_enabled(conn)):
                    return None
                tariff = _get_standard_monthly_tariff(conn)
                if not tariff or not keys:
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

        if is_early_sequence_assignment(assignment):
            if not is_early_sequence_enabled(conn):
                return None

            claimed_order_id = assignment.get("claimed_order_id")
            claimed_details = _resolve_claimed_order_details(
                conn, uid, claimed_order_id, allow_15=True
            )
            if claimed_details is not None:
                discount_percent = int(claimed_details["discount_percent"])
                win = _resolve_early_window_by_percent(assigned_dt, discount_percent)
                discount_stage = int(win["discount_stage"])
                stage_offer_code = str(win["offer_code"])
                expires_dt = win["expires_dt"]
                remaining_seconds = max(0, int((expires_dt - ref_now).total_seconds()))
                expires_msk = format_msk_datetime(expires_dt)
                base_cents = int(claimed_details["base_amount_cents"])
                disc_cents = int(claimed_details["discount_cents"])
                final_cents = int(claimed_details["final_amount_cents"])
                base_formatted = format_rub_from_cents(base_cents)
                final_formatted = format_rub_from_cents(final_cents)
                disc_formatted = format_rub_from_cents(disc_cents)
                subtext = (
                    f"Скидка {discount_percent}% закреплена за ожидающим заказом на {final_formatted} "
                    f"(вместо {base_formatted}) до {expires_msk}."
                )
                return {
                    "active": True,
                    "experiment_key": assignment["experiment_key"],
                    "sequence_mode": True,
                    "early_schedule": True,
                    "all_tariffs": True,
                    "supports_custom": True,
                    "discount_stage": discount_stage,
                    "variant": assignment["variant"],
                    "has_discount": True,
                    "offer_code": stage_offer_code,
                    "discount_percent": discount_percent,
                    "tariff_id": None,
                    "product_code": None,
                    "period_months": None,
                    "duration_days": None,
                    "base_amount_cents": base_cents,
                    "discount_cents": disc_cents,
                    "final_amount_cents": final_cents,
                    "base_price_formatted": base_formatted,
                    "final_price_formatted": final_formatted,
                    "discount_formatted": disc_formatted,
                    "assigned_at_utc": _format_utc(assigned_dt),
                    "expires_at_utc": _format_utc(expires_dt),
                    "expires_at_unix": int(expires_dt.timestamp()),
                    "expires_at_msk": expires_msk,
                    "remaining_seconds": remaining_seconds,
                    "vpn_key_id": claimed_details["vpn_key_id"] if claimed_details.get("vpn_key_id") is not None else bound_key_id,
                    "claimed_order_id": claimed_details["claimed_order_id"],
                    "claimed_tariff_id": claimed_details["claimed_tariff_id"],
                    "claimed_is_custom": claimed_details["is_custom_tariff"],
                    "claimed_devices": claimed_details["requested_device_limit"],
                    "claimed_lte_gb": claimed_details["requested_lte_quota_gb"],
                    "claim_pending": True,
                    "button_text": f"Оплатить со скидкой {discount_percent}%",
                    "subtext": subtext,
                }

            if claimed_order_id is not None:
                # Claimed order is not a valid pending discounted order (e.g. already paid or broken) -> fail closed.
                return None

            if not trial_still_active or not _has_any_public_commercial_tariff(conn):
                return None

            window = _resolve_early_window(assigned_dt, ref_now)
            if window is None:
                return None

            discount_stage = int(window["discount_stage"])
            discount_percent = int(window["discount_percent"])
            stage_offer_code = str(window["offer_code"])
            expires_dt = window["expires_dt"]
            remaining_seconds = max(0, int((expires_dt - ref_now).total_seconds()))
            expires_msk = format_msk_datetime(expires_dt)
            if trial_still_active:
                subtext = (
                    f"Скидка {discount_percent}% на любой тариф или свой план до {expires_msk}. "
                    "Оставшиеся дни триала сохранятся."
                )
            else:
                subtext = f"Скидка {discount_percent}% на любой тариф или свой план до {expires_msk}."
            return {
                "active": True,
                "experiment_key": assignment["experiment_key"],
                "sequence_mode": True,
                "early_schedule": True,
                "all_tariffs": True,
                "supports_custom": True,
                "discount_stage": discount_stage,
                "variant": assignment["variant"],
                "has_discount": True,
                "offer_code": stage_offer_code,
                "discount_percent": discount_percent,
                "tariff_id": None,
                "product_code": None,
                "period_months": None,
                "duration_days": None,
                "base_amount_cents": None,
                "discount_cents": None,
                "final_amount_cents": None,
                "base_price_formatted": None,
                "final_price_formatted": None,
                "discount_formatted": None,
                "assigned_at_utc": _format_utc(assigned_dt),
                "expires_at_utc": _format_utc(expires_dt),
                "expires_at_unix": int(expires_dt.timestamp()),
                "expires_at_msk": expires_msk,
                "remaining_seconds": remaining_seconds,
                "vpn_key_id": bound_key_id,
                "claimed_order_id": None,
                "claimed_tariff_id": None,
                "claim_pending": False,
                "button_text": f"Выбрать тариф со скидкой {discount_percent}%",
                "subtext": subtext,
            }

        tariff = _get_standard_monthly_tariff(conn)
        if not tariff:
            return None

        sequence_mode = is_sequence_assignment(assignment)
        stage2_expires_dt = _stage2_expires_dt(stage1_expires_dt) if sequence_mode else stage1_expires_dt
        if ref_now >= stage2_expires_dt:
            return None

        base_amount_cents = int(tariff["price_rub"]) * 100
        claimed_details = (
            _resolve_claimed_order_details(conn, uid, assignment.get("claimed_order_id"), allow_15=False)
            if assignment.get("claimed_order_id")
            else None
        )
        claimed_tariff_id = claimed_details["claimed_tariff_id"] if claimed_details is not None else None
        if sequence_mode:
            if claimed_details is not None:
                discount_percent = int(claimed_details["discount_percent"])
                final_amount_cents = int(claimed_details["final_amount_cents"])
                discount_cents = int(claimed_details["discount_cents"])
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
            "early_schedule": False,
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
            "claimed_tariff_id": claimed_tariff_id,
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

        row_dict = dict(row)
        if is_early_sequence_assignment(row_dict):
            if not is_early_sequence_enabled(conn):
                return False
            source_dt = _parse_utc(row_dict.get("assigned_at"))
            if not source_dt:
                return False
            window = _resolve_early_window(source_dt, ref_now)
            if window is None:
                return False
            active_percent = int(window["discount_percent"])
        else:
            stage1_expires_dt = _parse_utc(row["expires_at"])
            if not stage1_expires_dt:
                return False
            sequence_mode = is_sequence_assignment(row_dict)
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
        pay_cols = _payments_table_columns(conn)
        provider_clause = (
            "(COALESCE(p.yookassa_payment_id, '') != '' OR COALESCE(p.provider_payment_id, '') != '')"
            if "provider_payment_id" in pay_cols
            else "COALESCE(p.yookassa_payment_id, '') != ''"
        )
        rows = conn.execute(f"""
            SELECT p.*
            FROM first_purchase_discount_assignments a
            JOIN payments p ON p.order_id = a.claimed_order_id AND p.user_id = a.user_id
            WHERE a.redeemed_order_id IS NULL
              AND (
                  a.expires_at > CURRENT_TIMESTAMP
                  OR (
                      a.experiment_key IN (?, ?)
                      AND datetime(a.expires_at, '+{STAGE2_WINDOW_HOURS} hours') > CURRENT_TIMESTAMP
                  )
              )
              AND p.offer_code = ?
              AND p.status = 'pending'
              AND p.paid_at IS NULL
              AND p.payment_type IN ('yookassa_qr', 'yookassa_card', 'heleket', 'cryptobot')
              AND {provider_clause}
            ORDER BY RANDOM()
            LIMIT ?
        """, (SEQUENCE_EXPERIMENT_KEY, EARLY_SEQUENCE_EXPERIMENT_KEY, OFFER_CODE, safe_limit)).fetchall()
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
        pay_cols = _payments_table_columns(conn)
        if "provider_payment_id" in pay_cols:
            cur = conn.execute("""
                UPDATE payments
                SET status = 'canceled', fulfillment_error = NULL
                WHERE user_id = ? AND order_id = ?
                  AND (yookassa_payment_id = ? OR provider_payment_id = ?)
                  AND offer_code = ? AND status = 'pending' AND paid_at IS NULL
            """, (uid, oid, provider_id, provider_id, OFFER_CODE))
        else:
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
            pay_cols = _payments_table_columns(conn)
            unconfirmed_clause = (
                "COALESCE(yookassa_payment_id, '') = '' AND COALESCE(provider_payment_id, '') = ''"
                if "provider_payment_id" in pay_cols
                else "COALESCE(yookassa_payment_id, '') = ''"
            )
            cur = conn.execute(f"""
                UPDATE payments
                SET fulfillment_error = ?
                WHERE order_id = ?
                  AND user_id = ?
                  AND status = 'pending'
                  AND offer_code = ?
                  AND {unconfirmed_clause}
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
    is_custom_tariff: Optional[bool] = None,
    devices: Optional[int] = None,
    lte_gb: Optional[int] = None,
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

        assignment_dict = dict(assignment)
        expires_dt = _parse_utc(assignment["expires_at"])
        if not expires_dt:
            return "claimed", None
        if is_early_sequence_assignment(assignment_dict):
            if not is_early_sequence_enabled(conn):
                return "claimed", None
            effective_end_dt = _stage2_expires_dt(expires_dt)
        elif is_sequence_assignment(assignment_dict):
            effective_end_dt = _stage2_expires_dt(expires_dt)
        else:
            effective_end_dt = expires_dt
        if ref_now >= effective_end_dt:
            return "claimed", None

        order_row = conn.execute(
            "SELECT * FROM payments WHERE order_id = ? AND user_id = ?",
            (oid, uid),
        ).fetchone()
        if not order_row:
            return "pending_reconciliation", None

        order = dict(order_row)
        has_provider_id = bool((order.get("yookassa_payment_id") or "").strip()) or bool(
            (order.get("provider_payment_id") or "").strip()
        )
        if order.get("status") != "pending" or has_provider_id:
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
            and (
                is_custom_tariff is None
                or bool(order.get("is_custom_tariff")) == bool(is_custom_tariff)
            )
            and (
                devices is None
                or not bool(is_custom_tariff)
                or int(order.get("requested_device_limit") or 0) == int(devices)
            )
            and (
                lte_gb is None
                or not bool(is_custom_tariff)
                or int(order.get("requested_lte_quota_gb") or 0) == int(lte_gb)
            )
        )
        if not same_params:
            return "pending_reconciliation", None

        pay_cols = _payments_table_columns(conn)
        unconfirmed_clause = (
            "COALESCE(yookassa_payment_id, '') = '' AND COALESCE(provider_payment_id, '') = ''"
            if "provider_payment_id" in pay_cols
            else "COALESCE(yookassa_payment_id, '') = ''"
        )
        cur = conn.execute(f"""
            UPDATE payments
            SET fulfillment_error = ?
            WHERE order_id = ?
              AND user_id = ?
              AND status = 'pending'
              AND {unconfirmed_clause}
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
        pay_cols = _payments_table_columns(conn)
        offer_expr = "COALESCE(p.offer_code, '')" if "offer_code" in pay_cols else "''"
        op_expr = "COALESCE(p.operation_type, '')" if "operation_type" in pay_cols else "''"
        candidates = conn.execute(f"""
            SELECT DISTINCT u.id
            FROM users u
            JOIN vpn_keys vk ON vk.user_id = u.id
            WHERE COALESCE(u.is_banned, 0) = 0
              AND vk.panel_disabled_at IS NULL
              AND vk.expires_at > ?
              AND (
                  u.used_trial = 1
                  OR EXISTS (
                      SELECT 1 FROM trial_entitlements te
                      WHERE te.user_id = u.id AND te.status IN ('active', 'activated')
                  )
                  OR EXISTS (
                      SELECT 1 FROM payments p
                      WHERE p.user_id = u.id
                        AND (COALESCE(p.payment_type, '') = 'trial' OR {op_expr} = 'trial_start')
                        AND {offer_expr} != 'email_paid_trial'
                  )
              )
              AND NOT EXISTS (
                  SELECT 1 FROM first_purchase_discount_assignments a
                  WHERE a.user_id = u.id
              )
        """, (_format_utc(ref_now),)).fetchall()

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


def claim_due_early_sequence_offers(*, now: Optional[datetime] = None, limit: int = 25) -> list[dict[str, Any]]:
    """Atomically claim at most one Telegram promo per active early-sequence stage (10/15/20)."""
    ref_now = _utc_now(now)
    now_sql = _format_utc(ref_now)
    safe_limit = max(1, min(int(limit), 100))

    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_assignments"):
            return []
        if not _table_exists(conn, "first_purchase_discount_notifications"):
            return []
        if not is_early_sequence_enabled(conn):
            return []
        if not _has_any_public_commercial_tariff(conn):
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
        identity_clause = (
            "AND LOWER(COALESCE(u.identity_source, 'telegram')) = 'telegram'"
            if "identity_source" in user_cols
            else ""
        )

        rows = conn.execute(f"""
            SELECT a.user_id, a.assigned_at, a.vpn_key_id, u.telegram_id
            FROM first_purchase_discount_assignments a
            JOIN users u ON u.id = a.user_id
            WHERE a.experiment_key = ?
              AND a.variant = 'discount_10'
              AND a.claimed_order_id IS NULL
              AND a.redeemed_order_id IS NULL
              AND COALESCE(u.is_banned, 0) = 0
              {active_clause}
              {notify_clause}
              {identity_clause}
              AND u.telegram_id IS NOT NULL
              AND u.telegram_id > 0
              {blocked_clause}
            ORDER BY a.assigned_at ASC, a.user_id ASC
        """, (EARLY_SEQUENCE_EXPERIMENT_KEY,)).fetchall()

        claimed: list[dict[str, Any]] = []
        for row in rows:
            if len(claimed) >= safe_limit:
                break
            uid = int(row["user_id"])
            source_dt = _parse_utc(row["assigned_at"])
            if not source_dt:
                continue
            window = _resolve_early_window(source_dt, ref_now)
            if window is None:
                continue
            if _has_active_friend_subscription(conn, uid):
                continue
            if _has_commercial_subscription_payment(conn, uid):
                continue
            bound_kid = row["vpn_key_id"]
            if bound_kid is not None:
                key_row = conn.execute(
                    "SELECT id, tariff_id, panel_disabled_at FROM vpn_keys WHERE id = ? AND user_id = ?",
                    (int(bound_kid), uid),
                ).fetchone()
                if not key_row or int(key_row["tariff_id"] or 0) == 1 or key_row["panel_disabled_at"]:
                    continue

            stage = int(window["discount_stage"])
            pct = int(window["discount_percent"])
            offer_code = str(window["offer_code"])
            expires_dt = window["expires_dt"]
            expires_sql = _format_utc(expires_dt)

            cur = conn.execute("""
                INSERT OR IGNORE INTO first_purchase_discount_notifications (
                    user_id, experiment_key, discount_stage, offer_code,
                    discount_percent, expires_at, attempt_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (uid, EARLY_SEQUENCE_EXPERIMENT_KEY, stage, offer_code, pct, expires_sql, now_sql))
            if cur.rowcount != 1:
                continue

            claimed.append({
                "user_id": uid,
                "telegram_id": int(row["telegram_id"]),
                "vpn_key_id": int(bound_kid) if bound_kid is not None else None,
                "discount_stage": stage,
                "discount_percent": pct,
                "offer_code": offer_code,
                "expires_at_utc": expires_sql,
                "expires_at_msk": format_msk_datetime(expires_dt),
            })
        return claimed


def mark_early_discount_notification_sent(
    user_id: int,
    discount_stage: int,
    *,
    now: Optional[datetime] = None,
) -> bool:
    """Mark a claimed early-sequence stage promo as successfully delivered to Telegram."""
    now_sql = _format_utc(_utc_now(now))
    with get_db() as conn:
        if not _table_exists(conn, "first_purchase_discount_notifications"):
            return False
        cur = conn.execute("""
            UPDATE first_purchase_discount_notifications
            SET sent_at = ?
            WHERE user_id = ?
              AND experiment_key = ?
              AND discount_stage = ?
              AND sent_at IS NULL
        """, (now_sql, int(user_id), EARLY_SEQUENCE_EXPERIMENT_KEY, int(discount_stage)))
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
        user = _load_user_for_discount(conn, uid)
        if not user or user["is_banned"]:
            return False
        if _has_active_friend_subscription(conn, uid):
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
        if is_early_sequence_enabled(conn) and _resolve_early_sequence_trial_context(conn, user, keys) is not None:
            # Early-sequence cohort preserves ordinary service expiry notifications.
            return False
        if not _get_standard_monthly_tariff(conn):
            return False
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
    "DISCOUNT_OFFER_CODES",
    "DISCOUNT_PERCENT",
    "EARLY_SEQUENCE_END_HOURS",
    "EARLY_SEQUENCE_EXPERIMENT_KEY",
    "EARLY_SEQUENCE_WINDOWS",
    "EARLY_STAGE1_DISCOUNT_PERCENT",
    "EARLY_STAGE2_DISCOUNT_PERCENT",
    "EARLY_STAGE3_DISCOUNT_PERCENT",
    "EARLY_TRIAL_MIN_SPAN_DAYS",
    "EARLY_TRIAL_REQUIRED_DAYS",
    "EXPERIMENT_KEY",
    "MSK",
    "OFFER_CODE",
    "OFFER_CODE_STAGE2",
    "OFFER_CODE_STAGE_15",
    "OFFER_ENTRY_EARLY_SEQUENCE",
    "OFFER_ENTRY_REMINDER",
    "OFFER_ENTRY_STAGE2",
    "OFFER_WINDOW_HOURS",
    "PROVIDER_INIT_RETRYING",
    "PROVIDER_INIT_UNCONFIRMED",
    "PUBLIC_COMMERCIAL_PRODUCT_CODES",
    "REMINDER_LEAD_HOURS",
    "SEQUENCE_EXPERIMENT_KEY",
    "SETTING_EARLY_SEQUENCE_ENABLED",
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
    "claim_due_early_sequence_offers",
    "claim_due_stage2_discount_offers",
    "clear_discount_order_unconfirmed",
    "compute_discounted_price_cents",
    "create_early_sequence_schema",
    "create_schema",
    "format_msk_datetime",
    "format_rub_from_cents",
    "get_claimed_discount_orders_for_reconciliation",
    "get_first_purchase_discount_metrics",
    "get_first_purchase_discount_offer",
    "get_user_assignment",
    "is_any_enrollment_enabled",
    "is_discount_enabled",
    "is_early_sequence_assignment",
    "is_early_sequence_enabled",
    "is_pilot_enabled",
    "is_pilot_enrollment_enabled",
    "is_pilot_reminder_enabled",
    "is_public_commercial_tariff",
    "is_sequence_assignment",
    "is_sequence_enabled",
    "is_sequence_enrollment_enabled",
    "is_standard_monthly_tariff",
    "is_user_in_discount_sequence",
    "is_user_in_early_sequence_cohort",
    "mark_discount_order_redeemed",
    "mark_discount_order_unconfirmed",
    "mark_discount_reminder_sent",
    "mark_early_discount_notification_sent",
    "reconcile_canceled_discount_order",
    "release_discount_claim",
    "scan_and_assign_discount_pilot_users",
    "should_suppress_expired_notification_for_key",
    "should_suppress_service_expiry_notification",
]
