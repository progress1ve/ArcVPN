"""Account gifts never create guest identities, payments or trial entitlements."""

from datetime import datetime, timedelta, timezone


# A pre-existing pending invoice may settle after a newer invoice. Compare both
# the latest successful purchase and the number, including same-second changes.
PURCHASE = """p.status IN ('paid','succeeded') AND (p.operation_type IN ('new','renew','upgrade') OR p.offer_code='email_paid_trial')
    AND COALESCE(p.payment_type,'') NOT IN ('trial','demo')
    AND CASE WHEN p.payment_type='stars' THEN COALESCE(p.amount_stars,0)
             ELSE COALESCE(p.amount_cents,0) END > 0"""


def enabled(conn):
    return bool(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_friend_access'"
    ).fetchone())


def active_sql(conn, user, now="datetime('now')"):
    """SQL fragments here are application-owned names, never request parameters."""
    if not enabled(conn):
        return "0"
    return f"""EXISTS (
        SELECT 1 FROM account_friend_access gift JOIN vpn_keys gk ON gk.id=gift.vpn_key_id
        WHERE gift.user_id={user} AND gk.user_id=gift.user_id AND gk.panel_disabled_at IS NULL
          AND datetime(gift.expires_at)>{now} AND datetime(gk.expires_at)>{now}
          AND (SELECT COUNT(*)=gift.purchase_count AND COALESCE(MAX(p.id),0)=gift.last_purchase
               FROM payments p WHERE p.user_id=gift.user_id AND {PURCHASE})
    )"""


class GiftError(ValueError):
    def __init__(self, code, status=409):
        self.code, self.status = code, status
        super().__init__(code)


def validate_gift(conn, telegram_id, payload=None):
    """Read eligibility without a payload. Always recheck the version on writes."""
    if not enabled(conn):
        raise GiftError("gift_unavailable", 503)
    user = conn.execute("SELECT id, is_banned, identity_source FROM users WHERE telegram_id=?",
                        (telegram_id,)).fetchone()
    if not user or user["identity_source"] == "guest":
        raise GiftError("account_required", 404)
    if user["is_banned"]:
        raise GiftError("user_banned")
    if payload is not None:
        days, devices = payload.get("days"), payload.get("device_limit")
        if type(days) is not int or not 1 <= days <= 1095:
            raise GiftError("invalid_days", 400)
        if type(devices) is not int or not 1 <= devices <= 100:
            raise GiftError("invalid_limits", 400)
        quota = payload.get("lte_quota_gb")
        if quota is not None and (type(quota) is not int or not 0 <= quota <= 1000):
            raise GiftError("invalid_limits", 400)
    uid = user["id"]
    key = conn.execute("""SELECT id,user_id,expires_at,panel_disabled_at,
        datetime(expires_at)>datetime('now') AS active
        FROM vpn_keys WHERE user_id=? ORDER BY datetime(expires_at) DESC,id DESC LIMIT 1""", (uid,)).fetchone()
    if payload is not None and (payload.get("expected_key_id") != (key["id"] if key else 0)
            or payload.get("expected_expires_at") != (key["expires_at"] if key else "")):
        raise GiftError("subscription_changed")
    if key and key["panel_disabled_at"]:
        raise GiftError("subscription_disabled")
    if key and key["active"] is None:
        raise GiftError("invalid_expiry")
    trial = conn.execute("SELECT status,vpn_key_id FROM trial_entitlements WHERE user_id=?", (uid,)).fetchone()
    if trial and trial["status"] == "provisioning":
        raise GiftError("subscription_changed")
    if key and key["active"]:
        trial_key = trial and trial["status"] == "active" and trial["vpn_key_id"] == key["id"]
        friend = conn.execute(f"SELECT {active_sql(conn, 'u.id')} FROM users u WHERE u.id=?", (uid,)).fetchone()[0]
        if not friend and conn.execute("""SELECT 1 FROM payments p WHERE p.user_id=?
            AND p.status IN ('paid','succeeded') AND p.offer_code='email_paid_trial'
            AND datetime(p.paid_at,'+' || p.period_days || ' days')>datetime('now') LIMIT 1""", (uid,)).fetchone():
            raise GiftError("paid_access_active")
        if not friend and not trial_key and conn.execute(
            f"SELECT 1 FROM payments p WHERE p.user_id=? AND {PURCHASE} LIMIT 1", (uid,)
        ).fetchone():
            raise GiftError("paid_access_active")
        if conn.execute("""SELECT 1 FROM vpn_keys WHERE user_id=? AND id!=?
                            AND datetime(expires_at)>datetime('now') LIMIT 1""", (uid, key["id"])).fetchone():
            raise GiftError("multiple_subscriptions")
    return uid, key


def save_gift(conn, telegram_id, payload, prepared=None):
    """Caller owns BEGIN IMMEDIATE. All validation precedes any writes."""
    if not isinstance(payload, dict):
        raise GiftError("invalid_action", 400)
    uid, key = validate_gift(conn, telegram_id, payload)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    base = now
    if key and key["active"]:
        base = datetime.fromisoformat(key["expires_at"].replace("Z", "+00:00"))
        base = base.replace(tzinfo=timezone.utc) if base.tzinfo is None else base.astimezone(timezone.utc)
    try:
        expiry = (base + timedelta(days=payload["days"])).strftime("%Y-%m-%d %H:%M:%S")
    except OverflowError as error:
        raise GiftError("invalid_expiry") from error
    if key:
        key_id = key["id"]
        conn.execute("UPDATE vpn_keys SET expires_at=? WHERE id=?", (expiry, key_id))
    else:
        if not prepared or prepared["uid"] != uid:
            raise GiftError("subscription_changed")
        from database.db_keys import _generate_subscription_token
        key_id = conn.execute("""INSERT INTO vpn_keys
            (user_id,tariff_id,server_id,panel_inbound_id,panel_email,client_uuid,expires_at,traffic_limit,sub_id)
            VALUES (?,?,?,0,?,?,?,0,?)""", (uid, prepared["tariff"], prepared["server"],
            prepared["name"], prepared["uuid"], expiry, _generate_subscription_token())).lastrowid
    conn.execute("UPDATE users SET device_limit=? WHERE id=?", (payload["device_limit"], uid))
    if payload.get("lte_quota_gb") is not None:
        conn.execute("UPDATE users SET lte_quota_gb=? WHERE id=?", (payload["lte_quota_gb"], uid))
    conn.execute("""UPDATE trial_entitlements SET status='completed',updated_at=CURRENT_TIMESTAMP
                    WHERE user_id=? AND status='active'""", (uid,))
    conn.execute(f"""INSERT INTO account_friend_access
        (user_id, vpn_key_id, expires_at, last_purchase, purchase_count)
        SELECT ?,?,?,COALESCE(MAX(p.id),0),COUNT(*) FROM payments p WHERE user_id=? AND {PURCHASE}
        ON CONFLICT(user_id) DO UPDATE SET vpn_key_id=excluded.vpn_key_id,
        expires_at=excluded.expires_at, granted_at=CURRENT_TIMESTAMP,
        last_purchase=excluded.last_purchase,purchase_count=excluded.purchase_count""",
        (uid, key_id, expiry, uid))
    return conn.execute("SELECT id,user_id,expires_at FROM vpn_keys WHERE id=?", (key_id,)).fetchone()
