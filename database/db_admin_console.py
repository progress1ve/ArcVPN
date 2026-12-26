"""Conditional admin changes and a redacted projection of the append-only audit log."""
import json
from typing import Optional

from .connection import get_db
from .db_admin_roles import ROLE_PERMISSIONS


def change_role(telegram_id: int, role: Optional[str], expected: Optional[str], actor: str) -> bool:
    if role is not None and role not in ROLE_PERMISSIONS:
        raise ValueError("invalid_role")
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT role FROM admin_role_assignments WHERE telegram_id=?",
                           (telegram_id,)).fetchone()
        current = row["role"] if row else None
        if current != expected or current == role:
            return False
        if role is None:
            conn.execute("DELETE FROM admin_role_assignments WHERE telegram_id=?", (telegram_id,))
        else:
            conn.execute("""INSERT INTO admin_role_assignments(telegram_id,role,assigned_by)
                VALUES(?,?,?) ON CONFLICT(telegram_id) DO UPDATE SET role=excluded.role,
                assigned_by=excluded.assigned_by,updated_at=CURRENT_TIMESTAMP""",
                (telegram_id, role, int(actor) if actor.isdecimal() else None))
        conn.execute("""INSERT INTO admin_audit_events(actor_type,actor_id,action,target_type,
            target_id,outcome,metadata_json) VALUES('admin_console',?,?,'telegram_admin',?,'success',?)""",
            (actor, "rbac.assign" if role else "rbac.revoke", str(telegram_id),
             json.dumps({"previous": current, "role": role})))
        return True


def change_trial_enabled(enabled: bool, expected: bool, actor: str) -> bool:
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM settings WHERE key='trial_enabled'").fetchone()
        current = row is None or row["value"] == "1"
        if current != expected or current == enabled:
            return False
        conn.execute("""INSERT INTO settings (key,value) VALUES ('trial_enabled',?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value""", ("1" if enabled else "0",))
        conn.execute("""INSERT INTO admin_audit_events(actor_type,actor_id,action,target_type,outcome,
            metadata_json) VALUES('admin_console',?,?,'settings','success',?)""",
            (actor, "trial.enable" if enabled else "trial.disable", json.dumps({"previous": current})))
        return True


def audit_page(*, days: int, status: str, phrase: str, before: int, limit: int) -> dict:
    # Do not expose target IDs, request payloads, or free-form metadata to the list.
    condition = "created_at >= datetime('now', ?)"
    args = [f"-{days} days"]
    if phrase:
        condition += " AND (instr(lower(action),?) OR instr(coalesce(actor_id,''),?))"
        args.extend([phrase.lower(), phrase])
    category = """CASE WHEN outcome IN ('success','ok','started','completed','passed') THEN 'success'
        WHEN outcome IN ('denied','forbidden') THEN 'denied' ELSE 'issue' END"""
    with get_db() as conn:
        conn.execute("BEGIN")
        counts = {"success": 0, "denied": 0, "issue": 0}
        for row in conn.execute(f"""SELECT {category} AS kind, COUNT(*) AS n FROM admin_audit_events
                                    WHERE {condition} GROUP BY kind""", args):
            counts[row["kind"]] = row["n"]
        if status:
            condition += f" AND ({category})=?"
            args.append(status)
        if before:
            condition += " AND id<?"
            args.append(before)
        rows = conn.execute(f"""SELECT id, action, actor_type,
            CASE WHEN actor_id='password-session' OR actor_id NOT GLOB '*[^0-9]*' THEN actor_id END actor_id,
            outcome, {category} AS category, created_at
            FROM admin_audit_events WHERE {condition} ORDER BY id DESC LIMIT ?""",
            [*args, limit + 1]).fetchall()
    return {"events": [dict(row) for row in rows[:limit]], "counts": counts,
            "next": rows[limit - 1]["id"] if len(rows) > limit else None}
