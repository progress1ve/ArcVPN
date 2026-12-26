"""Хранилище диалогов поддержки между WebApp и администраторами Telegram."""

from typing import Any, Dict, Optional

from .connection import get_db

MANAGER_ASSIGNED = frozenset({"requested", "human", "manual"})
SPAM_HANDOFF = "Вы отправили много сообщений подряд. Зовём на помощь менеджера — он ответит в этом чате. ИИ пока приостановлен."

def _thread_for_telegram_id(telegram_id: int, create: bool = False) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        user = conn.execute("SELECT id FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if not user:
            return None
        if create:
            conn.execute("INSERT OR IGNORE INTO support_threads(user_id) VALUES (?)", (user["id"],))
        row = conn.execute("SELECT * FROM support_threads WHERE user_id = ?", (user["id"],)).fetchone()
        return dict(row) if row else None


def get_support_messages(telegram_id: int, after_id: int = 0, limit: int = 100) -> Dict[str, Any]:
    thread = _thread_for_telegram_id(telegram_id)
    if not thread:
        return {"thread_id": None, "messages": [], "manager_message_id": None, "manager_requested": False}
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, sender, body, created_at, read_at,
                      (sender = 'admin' AND sender_telegram_id = 0) AS is_ai FROM support_messages
               WHERE thread_id = ? AND id > ? ORDER BY id ASC LIMIT ?""",
            (thread["id"], max(0, after_id), min(max(1, limit), 200)),
        ).fetchall()
        conn.execute(
            "UPDATE support_messages SET read_at = CURRENT_TIMESTAMP "
            "WHERE thread_id = ? AND sender = 'admin' AND read_at IS NULL",
            (thread["id"],),
        )
        latest = _latest_support_reply(conn, thread["id"])
        active_ai = (
            thread["status"] == "open"
            and latest
            and latest["sender_telegram_id"] == 0
            and latest["id"] >= thread["ai_context_start_id"]
        )
        return {
            "thread_id": thread["id"],
            "messages": [dict(row) for row in rows],
            "manager_message_id": latest["id"] if active_ai else None,
            "manager_requested": thread["ai_handoff_reason"] in MANAGER_ASSIGNED,
        }


def _latest_support_reply(conn, thread_id):
    return conn.execute(
        "SELECT id, sender_telegram_id FROM support_messages WHERE thread_id=? AND sender='admin' ORDER BY id DESC LIMIT 1",
        (thread_id,),
    ).fetchone()


def request_support_manager(telegram_id: int, message_id: int):
    """Claim the active conversation once, even if AI already proposed a handoff."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        thread = conn.execute(
            """SELECT t.id, t.status, t.ai_handoff_reason, t.ai_context_start_id
               FROM support_threads t JOIN users u ON u.id=t.user_id WHERE u.telegram_id=?""",
            (telegram_id,),
        ).fetchone()
        if not thread or thread["status"] != "open" or message_id < thread["ai_context_start_id"]:
            return None
        latest = _latest_support_reply(conn, thread["id"])
        if not latest or latest["id"] != message_id or latest["sender_telegram_id"] != 0:
            return None
        notify = thread["ai_handoff_reason"] not in MANAGER_ASSIGNED
        if notify:
            conn.execute(
                "UPDATE support_threads SET ai_handoff_reason='requested', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (thread["id"],),
            )
        return thread["id"], notify


def add_user_support_message(telegram_id: int, body: str) -> Optional[Dict[str, Any]]:
    thread = _thread_for_telegram_id(telegram_id, create=True)
    if not thread:
        return None
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = conn.execute("SELECT * FROM support_threads WHERE id=?", (thread['id'],)).fetchone()
        if state['status'] == 'closed':
            start_id = conn.execute("SELECT COALESCE(MAX(id),0)+1 FROM support_messages WHERE thread_id=?", (thread['id'],)).fetchone()[0]
            conn.execute("UPDATE support_threads SET ai_handoff_reason=CASE WHEN ai_handoff_reason IN ('human','manual') THEN ai_handoff_reason ELSE NULL END,ai_context_start_id=? WHERE id=?", (start_id,thread['id']))
            conn.execute("DELETE FROM support_ai_attempts WHERE thread_id=?", (thread['id'],))
        handoff = state['ai_handoff_reason'] if state['status'] != 'closed' or state['ai_handoff_reason'] in ('human','manual') else None
        handoff_started = False
        if not handoff:
            conn.execute("DELETE FROM support_ai_attempts WHERE thread_id=? AND created_at<datetime('now','-5 minutes')", (thread['id'],))
            conn.execute("INSERT INTO support_ai_attempts(thread_id) VALUES (?)", (thread['id'],))
            attempts = conn.execute("SELECT COUNT(*) FROM support_ai_attempts WHERE thread_id=?", (thread['id'],)).fetchone()[0]
            if attempts >= 10:
                handoff = 'spam'
                handoff_started = True
                conn.execute("UPDATE support_threads SET ai_handoff_reason='spam' WHERE id=?", (thread['id'],))
        recent = conn.execute(
            """SELECT COUNT(*) count FROM support_messages WHERE thread_id = ?
               AND sender = 'user' AND created_at >= datetime('now', '-1 minute')""",
            (thread["id"],),
        ).fetchone()["count"]
        if int(recent) >= 6 and not handoff_started:
            return {"rate_limited": True, "thread_id": thread["id"]}
        cur = conn.execute(
            "INSERT INTO support_messages(thread_id, sender, sender_telegram_id, body) VALUES (?, 'user', ?, ?)",
            (thread["id"], telegram_id, body),
        )
        conn.execute("UPDATE support_threads SET status = 'open', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (thread["id"],))
        row = conn.execute(
            "SELECT id, sender, body, created_at, read_at FROM support_messages WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        result = {"thread_id": thread["id"], "message": dict(row), "ai_handoff": bool(handoff), "handoff_reason": handoff, "handoff_started": handoff_started}
        if handoff_started:
            notice = conn.execute("INSERT INTO support_messages(thread_id,sender,sender_telegram_id,body) VALUES (?,'admin',0,?)", (thread['id'], SPAM_HANDOFF))
            result['assistant_message'] = dict(conn.execute("SELECT id,sender,body,created_at,read_at,1 AS is_ai FROM support_messages WHERE id=?", (notice.lastrowid,)).fetchone())
        return result


def get_support_thread(thread_id: int) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute(
            """SELECT t.id, t.status, u.telegram_id, u.username, u.first_name
               FROM support_threads t JOIN users u ON u.id = t.user_id WHERE t.id = ?""",
            (thread_id,),
        ).fetchone()
        return dict(row) if row else None


def add_admin_support_message(
    thread_id: int, admin_telegram_id: int, body: str, *, revision: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # A dashboard reply is valid only for the turn the manager actually saw.
        # Check under the same write lock as the insert so two operators cannot both win.
        thread = conn.execute("SELECT status FROM support_threads WHERE id=?", (thread_id,)).fetchone()
        if not thread:
            return None
        if revision is not None:
            latest = conn.execute(
                "SELECT COALESCE(MAX(id),0) FROM support_messages WHERE thread_id=?", (thread_id,),
            ).fetchone()[0]
            if thread["status"] == "closed" or latest != revision:
                return None
        cur = conn.execute(
            "INSERT INTO support_messages(thread_id, sender, sender_telegram_id, body) VALUES (?, 'admin', ?, ?)",
            (thread_id, admin_telegram_id, body),
        )
        conn.execute("UPDATE support_threads SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (thread_id,))
        conn.execute("UPDATE support_threads SET ai_handoff_reason='human' WHERE id=?", (thread_id,))
        conn.execute("DELETE FROM support_ai_attempts WHERE thread_id=?", (thread_id,))
        row = conn.execute(
            "SELECT id, sender, body, created_at, read_at FROM support_messages WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)


def get_assistant_context(thread_id: int, message_id: int):
    """Return only conversation text when the requested turn is still latest."""
    with get_db() as conn:
        latest = conn.execute("SELECT id,sender FROM support_messages WHERE thread_id=? ORDER BY id DESC LIMIT 1", (thread_id,)).fetchone()
        if not latest or latest["id"] != message_id or latest["sender"] != "user":
            return []
        thread = conn.execute("SELECT status,ai_handoff_reason,ai_context_start_id FROM support_threads WHERE id=?", (thread_id,)).fetchone()
        if not thread or thread['status'] != 'open' or thread['ai_handoff_reason']:
            return []
        rows = conn.execute("SELECT sender,body FROM support_messages WHERE thread_id=? AND id>=? ORDER BY id DESC LIMIT 16", (thread_id,thread['ai_context_start_id'])).fetchall()
        return [dict(row) for row in reversed(rows)]


def add_assistant_support_message(thread_id: int, message_id: int, body: str):
    """Zero sender ID identifies AI; existing sender CHECK and human IDs stay intact."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        latest = conn.execute("SELECT id,sender FROM support_messages WHERE thread_id=? ORDER BY id DESC LIMIT 1", (thread_id,)).fetchone()
        thread = conn.execute("SELECT status,ai_handoff_reason,ai_context_start_id FROM support_threads WHERE id=?", (thread_id,)).fetchone()
        if not thread or thread["status"] != "open" or thread['ai_handoff_reason'] or message_id < thread['ai_context_start_id'] or not latest or latest["id"] != message_id or latest["sender"] != "user":
            return False
        conn.execute("INSERT INTO support_messages(thread_id,sender,sender_telegram_id,body) VALUES (?,'admin',0,?)", (thread_id, body[:2000]))
        conn.execute("UPDATE support_threads SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (thread_id,))
        return True


def assistant_handoff_reason(thread_id):
    if not thread_id:
        return None
    with get_db() as conn:
        row = conn.execute('SELECT ai_handoff_reason FROM support_threads WHERE id=?', (thread_id,)).fetchone()
        return row['ai_handoff_reason'] if row else None


def handoff_to_manager(thread_id, message_id, body, reason):
    """Latch once and discard any stale AI work racing a human or a newer turn."""
    with get_db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        latest = conn.execute('SELECT id,sender FROM support_messages WHERE thread_id=? ORDER BY id DESC LIMIT 1', (thread_id,)).fetchone()
        thread = conn.execute('SELECT status,ai_handoff_reason,ai_context_start_id FROM support_threads WHERE id=?', (thread_id,)).fetchone()
        if not thread or thread['status'] != 'open' or thread['ai_handoff_reason'] or message_id < thread['ai_context_start_id'] or not latest or latest['id'] != message_id or latest['sender'] != 'user':
            return False
        conn.execute('UPDATE support_threads SET ai_handoff_reason=?,updated_at=CURRENT_TIMESTAMP WHERE id=?', (reason,thread_id))
        conn.execute("INSERT INTO support_messages(thread_id,sender,sender_telegram_id,body) VALUES (?,'admin',0,?)", (thread_id,body[:2000]))
        return True


def set_support_ai_enabled(thread_id: int, enabled: bool):
    """Explicit owner switch; only future messages may start a new AI generation."""
    with get_db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT status,ai_handoff_reason FROM support_threads WHERE id=?', (thread_id,)).fetchone()
        if not row:
            return None
        reason = None if enabled else row['ai_handoff_reason'] or 'manual'
        if enabled or not row['ai_handoff_reason']:
            cutoff = conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM support_messages WHERE thread_id=?', (thread_id,)).fetchone()[0]
            conn.execute('UPDATE support_threads SET ai_handoff_reason=?,ai_context_start_id=? WHERE id=?', (reason,cutoff,thread_id))
        conn.execute('DELETE FROM support_ai_attempts WHERE thread_id=?', (thread_id,))
        return {'enabled': enabled, 'reason': reason}

def support_plan_summary(thread_id):
    """Resolve the owner from the conversation; expose only customer-facing facts."""
    from sqlite3 import OperationalError
    from bot.services.admin_profile import profile_facts
    from .db_lte_addons import active_lte_addons

    with get_db() as conn:
        try:
            owner = conn.execute("""
                SELECT u.id, u.device_limit, u.lte_quota_gb
                FROM support_threads st JOIN users u ON u.id=st.user_id
                WHERE st.id=? AND NOT COALESCE(u.is_banned,0)
            """, (thread_id,)).fetchone()
            if not owner or owner["device_limit"] is None or owner["lte_quota_gb"] is None:
                return None
            subs = [dict(row) for row in conn.execute("""
                SELECT k.id,k.tariff_id,k.created_at,t.name AS tariff_name,
                       k.expires_at>datetime('now') AND k.panel_disabled_at IS NULL AS active,
                       EXISTS(SELECT 1 FROM trial_entitlements e WHERE e.vpn_key_id=k.id
                              AND e.status='active') AS is_trial
                FROM vpn_keys k LEFT JOIN tariffs t ON t.id=k.tariff_id WHERE k.user_id=?
            """, (owner["id"],))]
            current = [s for s in subs if s["active"]]
            if len(current) != 1:
                return None
            profile_facts(conn, owner["id"], subs)
            addon = active_lte_addons(conn, owner["id"])
            if addon is None or current[0]["plan_kind"] == "unknown":
                return None
            return current[0]["plan_name"], owner["device_limit"], owner["lte_quota_gb"] + addon["bonus_gb"]
        except OperationalError:
            return None
