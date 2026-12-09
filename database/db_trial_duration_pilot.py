"""Disabled-by-default 7 vs 25 day trial duration pilot for new Telegram users.

Settings (seeded OFF by migration_80):
- trial_duration_pilot_enabled ('0'): master switch (off => no new assignments, no 25d overrides)
- trial_duration_pilot_enroll_new ('0'): enrollment switch (off while enabled => no new assignments;
  already-assigned users keep their locked duration on retries)
- trial_duration_pilot_daily_cap_25d ('20'): max new 25d assignments per MSK calendar day
- trial_duration_pilot_total_cap_25d ('150'): max total new 25d assignments across the pilot

Entry is strictly via dedicated ad_campaigns rows with trial_duration_days IN (7, 25).
General trial_days setting and email trials are never modified.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .connection import get_db
from .db_settings import get_trial_days
from .db_trial_pre_expiry import (
    _format_utc,
    _has_commercial_subscription_payment,
    _parse_utc,
    _utc_now,
)

logger = logging.getLogger(__name__)

EXPERIMENT_KEY = "trial_duration_7_vs_25"

VARIANT_TRIAL_7 = "trial_7"
VARIANT_TRIAL_25 = "trial_25"
VARIANT_CAP_FALLBACK = "cap_fallback"

VALID_PILOT_DAYS = frozenset({7, 25})
DEFAULT_DAILY_CAP_25D = 20
DEFAULT_TOTAL_CAP_25D = 150
DEFAULT_REPORT_WINDOW_DAYS = 35

SETTING_ENABLED = "trial_duration_pilot_enabled"
SETTING_ENROLL_NEW = "trial_duration_pilot_enroll_new"
SETTING_DAILY_CAP_25D = "trial_duration_pilot_daily_cap_25d"
SETTING_TOTAL_CAP_25D = "trial_duration_pilot_total_cap_25d"

MSK = timezone(timedelta(hours=3))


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


def _parse_optional_cap(raw: Optional[str], default: Optional[int]) -> Optional[int]:
    """Parse non-negative integer cap; empty/negative disables cap, 0 blocks all new 25d."""
    if raw is None:
        return default
    cleaned = str(raw).strip()
    if cleaned == "" or cleaned.lower() in {"none", "null", "unlimited"}:
        return None
    try:
        value = int(cleaned)
    except ValueError:
        return default
    if value < 0:
        return None
    return value


def _format_msk(dt: datetime) -> str:
    return _utc_now(dt).astimezone(MSK).strftime("%d.%m.%Y в %H:%M МСК")


def create_schema(conn) -> None:
    """Additive v80 schema: campaign trial_duration_days, durable assignments, default-off flags."""
    if _table_exists(conn, "ad_campaigns"):
        campaign_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(ad_campaigns)").fetchall()
        }
        if "trial_duration_days" not in campaign_cols:
            conn.execute(
                "ALTER TABLE ad_campaigns ADD COLUMN trial_duration_days INTEGER "
                "CHECK(trial_duration_days IS NULL OR trial_duration_days IN (7, 25))"
            )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS trial_duration_assignments (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            experiment_key TEXT NOT NULL DEFAULT 'trial_duration_7_vs_25',
            variant TEXT NOT NULL CHECK(variant IN ('trial_7', 'trial_25', 'cap_fallback')),
            assigned_days INTEGER NOT NULL CHECK(assigned_days > 0),
            requested_days INTEGER NOT NULL CHECK(requested_days IN (7, 25)),
            cap_fallback INTEGER NOT NULL DEFAULT 0 CHECK(cap_fallback IN (0, 1)),
            campaign_id INTEGER REFERENCES ad_campaigns(id) ON DELETE SET NULL,
            campaign_code TEXT,
            entry_source TEXT,
            vpn_key_id INTEGER REFERENCES vpn_keys(id) ON DELETE SET NULL,
            assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            provisioned_at DATETIME,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_trial_duration_variant_assigned
            ON trial_duration_assignments(variant, assigned_at)
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_trial_duration_campaign
            ON trial_duration_assignments(campaign_id, assigned_at)
    """)

    if _table_exists(conn, "settings"):
        for key, value in (
            (SETTING_ENABLED, "0"),
            (SETTING_ENROLL_NEW, "0"),
            (SETTING_DAILY_CAP_25D, str(DEFAULT_DAILY_CAP_25D)),
            (SETTING_TOTAL_CAP_25D, str(DEFAULT_TOTAL_CAP_25D)),
        ):
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )


def is_pilot_enabled(conn=None) -> bool:
    if conn is not None:
        return _get_setting_conn(conn, SETTING_ENABLED, "0") == "1"
    with get_db() as db_conn:
        return _get_setting_conn(db_conn, SETTING_ENABLED, "0") == "1"


def is_pilot_enrollment_enabled(conn=None) -> bool:
    if conn is not None:
        return is_pilot_enabled(conn) and _get_setting_conn(conn, SETTING_ENROLL_NEW, "0") == "1"
    with get_db() as db_conn:
        return is_pilot_enabled(db_conn) and _get_setting_conn(db_conn, SETTING_ENROLL_NEW, "0") == "1"


def get_25d_caps(conn=None) -> tuple[Optional[int], Optional[int]]:
    """Return (daily_cap_25d, total_cap_25d) from settings."""
    if conn is not None:
        daily_raw = _get_setting_conn(conn, SETTING_DAILY_CAP_25D, str(DEFAULT_DAILY_CAP_25D))
        total_raw = _get_setting_conn(conn, SETTING_TOTAL_CAP_25D, str(DEFAULT_TOTAL_CAP_25D))
        return (
            _parse_optional_cap(daily_raw, DEFAULT_DAILY_CAP_25D),
            _parse_optional_cap(total_raw, DEFAULT_TOTAL_CAP_25D),
        )
    with get_db() as db_conn:
        return get_25d_caps(db_conn)


def get_user_trial_duration_assignment(user_id: int) -> Optional[dict[str, Any]]:
    """Read durable trial duration assignment without mutating state."""
    with get_db() as conn:
        if not _table_exists(conn, "trial_duration_assignments"):
            return None
        row = conn.execute(
            "SELECT * FROM trial_duration_assignments WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        return dict(row) if row else None


def is_user_in_trial_duration_pilot(user_id: int) -> bool:
    """Return True if user has a durable trial duration pilot assignment."""
    return get_user_trial_duration_assignment(user_id) is not None


def _is_eligible_new_telegram_user_conn(conn, user_id: int) -> bool:
    """Brand-new Telegram user only: never email, never banned, no trial/keys/payments."""
    uid = int(user_id)
    user_cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    id_source_expr = "COALESCE(identity_source, 'telegram')" if "identity_source" in user_cols else "'telegram'"
    user_row = conn.execute(
        f"""
        SELECT id, telegram_id, COALESCE(is_banned, 0) AS is_banned,
               COALESCE(used_trial, 0) AS used_trial,
               {id_source_expr} AS identity_source
        FROM users
        WHERE id = ?
        """,
        (uid,),
    ).fetchone()
    if not user_row:
        return False
    if str(user_row["identity_source"] or "telegram").strip().lower() != "telegram":
        return False
    if int(user_row["telegram_id"] or 0) <= 0:
        return False
    if int(user_row["is_banned"] or 0) != 0:
        return False
    if int(user_row["used_trial"] or 0) != 0:
        return False

    if _table_exists(conn, "trial_entitlements"):
        if conn.execute(
            "SELECT 1 FROM trial_entitlements WHERE user_id = ? LIMIT 1",
            (uid,),
        ).fetchone():
            return False

    if conn.execute("SELECT 1 FROM vpn_keys WHERE user_id = ? LIMIT 1", (uid,)).fetchone():
        return False

    if _has_commercial_subscription_payment(conn, uid):
        return False

    return True


def is_fresh_unattributed_telegram_user(user_id: int) -> bool:
    """Return True only for a brand-new pre-consent Telegram user with no attribution/keys/trial."""
    uid = int(user_id)
    with get_db() as conn:
        if not _is_eligible_new_telegram_user_conn(conn, uid):
            return False
        user_cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        select_cols = ["referred_by"]
        if "legal_consent_version" in user_cols:
            select_cols.append("legal_consent_version")
        row = conn.execute(
            f"SELECT {', '.join(select_cols)} FROM users WHERE id = ?",
            (uid,),
        ).fetchone()
        if not row:
            return False
        if row["referred_by"] is not None:
            return False
        if "legal_consent_version" in user_cols and row["legal_consent_version"]:
            return False
        if _table_exists(conn, "legal_consents"):
            if conn.execute("SELECT 1 FROM legal_consents WHERE user_id = ? LIMIT 1", (uid,)).fetchone():
                return False
        if _table_exists(conn, "user_campaign_attribution"):
            if conn.execute(
                "SELECT 1 FROM user_campaign_attribution WHERE user_id = ? LIMIT 1",
                (uid,),
            ).fetchone():
                return False
        if _table_exists(conn, "trial_duration_assignments"):
            if conn.execute(
                "SELECT 1 FROM trial_duration_assignments WHERE user_id = ? LIMIT 1",
                (uid,),
            ).fetchone():
                return False
        return True


def _get_pilot_campaign_for_user_conn(conn, user_id: int) -> Optional[dict[str, Any]]:
    if not _table_exists(conn, "user_campaign_attribution") or not _table_exists(conn, "ad_campaigns"):
        return None
    campaign_cols = {row[1] for row in conn.execute("PRAGMA table_info(ad_campaigns)").fetchall()}
    if "trial_duration_days" not in campaign_cols:
        return None
    row = conn.execute(
        """
        SELECT c.id AS campaign_id, c.code AS campaign_code, c.name AS campaign_name,
               c.trial_duration_days, c.is_active
        FROM user_campaign_attribution a
        JOIN ad_campaigns c ON c.id = a.campaign_id
        WHERE a.user_id = ?
        LIMIT 1
        """,
        (int(user_id),),
    ).fetchone()
    if not row or row["trial_duration_days"] is None:
        return None
    try:
        days = int(row["trial_duration_days"])
    except (TypeError, ValueError):
        return None
    if days not in VALID_PILOT_DAYS:
        return None
    item = dict(row)
    item["trial_duration_days"] = days
    return item


def _count_25d_usage_conn(conn, ref_now: datetime) -> tuple[int, int]:
    """Return (daily_msk_25d_count, total_25d_count) for actual 25d assignments."""
    today_msk = _utc_now(ref_now).astimezone(MSK).strftime("%Y-%m-%d")
    daily_row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM trial_duration_assignments
        WHERE variant = 'trial_25'
          AND cap_fallback = 0
          AND date(assigned_at, '+3 hours') = ?
        """,
        (today_msk,),
    ).fetchone()
    total_row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM trial_duration_assignments
        WHERE variant = 'trial_25'
          AND cap_fallback = 0
        """
    ).fetchone()
    return int(daily_row["cnt"] or 0), int(total_row["cnt"] or 0)


def get_locked_trial_days_for_user(user_id: int) -> Optional[int]:
    """Return an existing durable trial_days override without creating a new assignment."""
    uid = int(user_id)
    with get_db() as conn:
        if not _table_exists(conn, "trial_duration_assignments"):
            return None
        row = conn.execute(
            "SELECT assigned_days, provisioned_at FROM trial_duration_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()
        if not row:
            return None
        # Already provisioned rows keep reporting their true issued length;
        # unprovisioned rows only apply when master pilot switch is ON (including drain mode).
        if row["provisioned_at"] is not None or is_pilot_enabled(conn):
            return int(row["assigned_days"])
        return None


def resolve_or_assign_trial_duration(
    user_id: int,
    *,
    entry_source: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Optional[int]:
    """Resolve existing durable assignment or lock a new 7/25 assignment before first provisioning.

    Returns assigned trial days (int) when the user belongs to the pilot, or None when
    standard trial_days should be used without pilot enrollment.
    """
    uid = int(user_id)
    ref_now = _utc_now(now)
    now_sql = _format_utc(ref_now)

    with get_db() as conn:
        if not _table_exists(conn, "trial_duration_assignments"):
            return None
        if not is_pilot_enabled(conn):
            return None

        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute(
            "SELECT * FROM trial_duration_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()
        if existing is not None:
            return int(existing["assigned_days"])

        if not is_pilot_enrollment_enabled(conn):
            return None

        if not _is_eligible_new_telegram_user_conn(conn, uid):
            return None

        campaign = _get_pilot_campaign_for_user_conn(conn, uid)
        if not campaign:
            return None

        requested_days = int(campaign["trial_duration_days"])
        if requested_days == 7:
            variant = VARIANT_TRIAL_7
            assigned_days = 7
            cap_fallback = 0
        else:
            daily_cap, total_cap = get_25d_caps(conn)
            daily_used, total_used = _count_25d_usage_conn(conn, ref_now)
            cap_hit = (
                (daily_cap is not None and daily_used >= daily_cap)
                or (total_cap is not None and total_used >= total_cap)
            )
            if cap_hit:
                fallback_raw = _get_setting_conn(conn, "trial_days", "7")
                fallback_days = int(fallback_raw) if fallback_raw.isdigit() and int(fallback_raw) > 0 else get_trial_days()
                variant = VARIANT_CAP_FALLBACK
                assigned_days = int(fallback_days)
                cap_fallback = 1
            else:
                variant = VARIANT_TRIAL_25
                assigned_days = 25
                cap_fallback = 0

        conn.execute(
            """
            INSERT OR IGNORE INTO trial_duration_assignments (
                user_id, experiment_key, variant, assigned_days, requested_days,
                cap_fallback, campaign_id, campaign_code, entry_source,
                assigned_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                EXPERIMENT_KEY,
                variant,
                assigned_days,
                requested_days,
                cap_fallback,
                int(campaign["campaign_id"]),
                str(campaign["campaign_code"]),
                entry_source,
                now_sql,
                now_sql,
            ),
        )
        saved = conn.execute(
            "SELECT assigned_days FROM trial_duration_assignments WHERE user_id = ?",
            (uid,),
        ).fetchone()
        return int(saved["assigned_days"]) if saved else None


def mark_trial_duration_provisioned(
    user_id: int,
    *,
    vpn_key_id: Optional[int] = None,
    now: Optional[datetime] = None,
) -> bool:
    """Idempotently record the provisioned vpn_key_id and timestamp on the durable assignment."""
    uid = int(user_id)
    now_sql = _format_utc(_utc_now(now))
    with get_db() as conn:
        if not _table_exists(conn, "trial_duration_assignments"):
            return False
        cur = conn.execute(
            """
            UPDATE trial_duration_assignments
            SET vpn_key_id = COALESCE(vpn_key_id, ?),
                provisioned_at = COALESCE(provisioned_at, ?),
                updated_at = ?
            WHERE user_id = ?
            """,
            (int(vpn_key_id) if vpn_key_id is not None else None, now_sql, now_sql, uid),
        )
        return cur.rowcount == 1


def _empty_report_bucket() -> dict[str, Any]:
    return {
        "consented_assigned_users": 0,
        "immature_consented_users": 0,
        "provisioned_users": 0,
        "connected_users": 0,
        "first_paid_users": 0,
        "first_paid_revenue_cents": 0,
    }


def _finalize_report_bucket(raw: dict[str, Any]) -> dict[str, Any]:
    denom = int(raw["consented_assigned_users"])
    provisioned = int(raw["provisioned_users"])
    connected = int(raw["connected_users"])
    paid = int(raw["first_paid_users"])
    rev_cents = int(raw["first_paid_revenue_cents"])
    rev_rub = round(rev_cents / 100.0, 2)
    return {
        "consented_assigned_users": denom,
        "immature_consented_users": int(raw["immature_consented_users"]),
        "provisioned_users": provisioned,
        "connected_users": connected,
        "connection_rate": round(connected / denom, 4) if denom else None,
        "first_paid_users": paid,
        "first_paid_rate": round(paid / denom, 4) if denom else None,
        "first_paid_revenue_cents": rev_cents,
        "first_paid_revenue_rub": rev_rub,
        "revenue_per_consented_user_cents": round(rev_cents / denom) if denom else None,
        "revenue_per_consented_user_rub": round(rev_cents / 100.0 / denom, 2) if denom else None,
    }


def _user_has_confirmed_connection_conn(conn, user_id: int, vpn_key_id: Optional[int]) -> bool:
    uid = int(user_id)
    if vpn_key_id is not None:
        key = conn.execute(
            """
            SELECT traffic_used, connect_notified, last_online_at
            FROM vpn_keys
            WHERE id = ? AND user_id = ?
            """,
            (int(vpn_key_id), uid),
        ).fetchone()
        if key and (
            int(key["traffic_used"] or 0) > 0
            or bool(key["connect_notified"])
            or bool(key["last_online_at"])
        ):
            return True
    any_key = conn.execute(
        """
        SELECT 1
        FROM vpn_keys
        WHERE user_id = ?
          AND (
              COALESCE(traffic_used, 0) > 0
              OR COALESCE(connect_notified, 0) != 0
              OR last_online_at IS NOT NULL
          )
        LIMIT 1
        """,
        (uid,),
    ).fetchone()
    if any_key:
        return True
    user_cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "normal_used_bytes" in user_cols and "lte_used_bytes" in user_cols:
        u = conn.execute(
            "SELECT COALESCE(normal_used_bytes, 0) AS n, COALESCE(lte_used_bytes, 0) AS l FROM users WHERE id = ?",
            (uid,),
        ).fetchone()
        if u and (int(u["n"] or 0) > 0 or int(u["l"] or 0) > 0):
            return True
    return False


def get_trial_duration_pilot_report(
    *,
    window_days: int = DEFAULT_REPORT_WINDOW_DAYS,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Compute completed 35-day cohort report over consented pilot users only.

    Explicitly marks the pre-registration data boundary instead of inventing
    pre-start visits or click counts.
    """
    ref_now = _utc_now(now)
    safe_window = max(1, int(window_days))
    cutoff = ref_now - timedelta(days=safe_window)

    overall_raw = _empty_report_bucket()
    groups_raw = {
        VARIANT_TRIAL_7: _empty_report_bucket(),
        VARIANT_TRIAL_25: _empty_report_bucket(),
    }
    cap_fallback_raw = _empty_report_bucket()
    unconsented_assigned_users = 0
    daily_cap, total_cap = None, None
    daily_used, total_used = 0, 0

    with get_db() as conn:
        daily_cap, total_cap = get_25d_caps(conn)
        if _table_exists(conn, "trial_duration_assignments"):
            daily_used, total_used = _count_25d_usage_conn(conn, ref_now)
            has_legal_table = _table_exists(conn, "legal_consents")
            user_cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
            user_consent_expr = "u.legal_consent_at" if "legal_consent_at" in user_cols else "NULL"
            legal_exists_expr = (
                "EXISTS (SELECT 1 FROM legal_consents lc WHERE lc.user_id = a.user_id)"
                if has_legal_table
                else "0"
            )
            te_exists = _table_exists(conn, "trial_entitlements")
            te_status_expr = (
                "(SELECT te.status FROM trial_entitlements te WHERE te.user_id = a.user_id LIMIT 1)"
                if te_exists
                else "NULL"
            )

            rows = conn.execute(
                f"""
                SELECT a.user_id, a.variant, a.assigned_days, a.requested_days,
                       a.cap_fallback, a.campaign_id, a.campaign_code,
                       a.vpn_key_id, a.assigned_at, a.provisioned_at,
                       {user_consent_expr} AS legal_consent_at,
                       {legal_exists_expr} AS has_legal_consent_row,
                       {te_status_expr} AS trial_entitlement_status
                FROM trial_duration_assignments a
                JOIN users u ON u.id = a.user_id
                ORDER BY a.assigned_at ASC, a.user_id ASC
                """
            ).fetchall()

            for row in rows:
                consented = bool(row["legal_consent_at"]) or bool(row["has_legal_consent_row"])
                if not consented:
                    unconsented_assigned_users += 1
                    continue

                variant = str(row["variant"])
                is_fallback = variant == VARIANT_CAP_FALLBACK or bool(row["cap_fallback"])
                if not is_fallback and variant not in groups_raw:
                    continue

                assigned_dt = _parse_utc(row["assigned_at"])
                if not assigned_dt:
                    continue

                target_buckets = (
                    (cap_fallback_raw,)
                    if is_fallback
                    else (overall_raw, groups_raw[variant])
                )

                if assigned_dt > cutoff:
                    for bucket in target_buckets:
                        bucket["immature_consented_users"] += 1
                    continue

                uid = int(row["user_id"])
                provisioned = bool(row["provisioned_at"]) or str(row["trial_entitlement_status"] or "") in {
                    "active",
                    "completed",
                }
                connected = _user_has_confirmed_connection_conn(conn, uid, row["vpn_key_id"])

                pay = conn.execute(
                    """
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
                    """,
                    (uid,),
                ).fetchone()

                paid_within_window = False
                paid_cents = 0
                if pay:
                    paid_dt = _parse_utc(pay["paid_at"])
                    if paid_dt and assigned_dt <= paid_dt <= assigned_dt + timedelta(days=safe_window):
                        paid_within_window = True
                        paid_cents = int(pay["amount_cents"] or 0)

                for bucket in target_buckets:
                    bucket["consented_assigned_users"] += 1
                    if provisioned:
                        bucket["provisioned_users"] += 1
                    if connected:
                        bucket["connected_users"] += 1
                    if paid_within_window:
                        bucket["first_paid_users"] += 1
                        bucket["first_paid_revenue_cents"] += paid_cents

    return {
        "experiment_key": EXPERIMENT_KEY,
        "window_days": safe_window,
        "cohort_scope": "consented_new_telegram_users_only",
        "historical_backfill": False,
        "evaluated_at_utc": _format_utc(ref_now),
        "evaluated_at_msk": _format_msk(ref_now),
        "completed_window_cutoff_utc": _format_utc(cutoff),
        "completed_window_cutoff_msk": _format_msk(cutoff),
        "overall": _finalize_report_bucket(overall_raw),
        "groups": {
            VARIANT_TRIAL_7: _finalize_report_bucket(groups_raw[VARIANT_TRIAL_7]),
            VARIANT_TRIAL_25: _finalize_report_bucket(groups_raw[VARIANT_TRIAL_25]),
        },
        "excluded_cap_fallback": _finalize_report_bucket(cap_fallback_raw),
        "unconsented_assigned_users": unconsented_assigned_users,
        "cap_status_25d": {
            "daily_msk_date": ref_now.astimezone(MSK).strftime("%Y-%m-%d"),
            "daily_used": daily_used,
            "daily_cap": daily_cap,
            "total_used": total_used,
            "total_cap": total_cap,
        },
        "pre_registration_data_boundary": {
            "pre_registration_visits_available": False,
            "pre_consent_starts_available": False,
            "tracked_denominator_start": "consented_telegram_users_with_durable_assignment",
            "external_click_sources_required": True,
            "note": (
                "Локальная БД бота не фиксирует показы, клики по ссылкам и незавершённые "
                "/start до прохождения согласия; число визитов до регистрации не "
                "выдумывается и должно сверяться по внешним источникам размещений."
            ),
        },
    }


__all__ = [
    "DEFAULT_DAILY_CAP_25D",
    "DEFAULT_REPORT_WINDOW_DAYS",
    "DEFAULT_TOTAL_CAP_25D",
    "EXPERIMENT_KEY",
    "MSK",
    "SETTING_DAILY_CAP_25D",
    "SETTING_ENABLED",
    "SETTING_ENROLL_NEW",
    "SETTING_TOTAL_CAP_25D",
    "VALID_PILOT_DAYS",
    "VARIANT_CAP_FALLBACK",
    "VARIANT_TRIAL_7",
    "VARIANT_TRIAL_25",
    "create_schema",
    "get_25d_caps",
    "get_locked_trial_days_for_user",
    "get_trial_duration_pilot_report",
    "get_user_trial_duration_assignment",
    "is_fresh_unattributed_telegram_user",
    "is_pilot_enabled",
    "is_pilot_enrollment_enabled",
    "is_user_in_trial_duration_pilot",
    "mark_trial_duration_provisioned",
    "resolve_or_assign_trial_duration",
]
