import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, Request

from .. import db
from ..agent_client import run_turn
from ..errors import AppError
from ..models import ChatRequest
from .reminders import confirm_draft

router = APIRouter(prefix="/api/v1", tags=["chat"])


def _latest_pending(conn: sqlite3.Connection, user_id: str, session_id: str, draft_id: str | None):
    if draft_id:
        return conn.execute(
            """SELECT * FROM pending_reminders
               WHERE draft_id = ? AND user_id = ? AND consumed = 0""",
            (draft_id, user_id),
        ).fetchone()
    return conn.execute(
        """SELECT * FROM pending_reminders
           WHERE user_id = ? AND session_id = ? AND consumed = 0
           ORDER BY created_at DESC LIMIT 1""",
        (user_id, session_id),
    ).fetchone()


@router.post("/chat")
def chat(body: ChatRequest, request: Request) -> dict[str, Any]:
    session_id = body.session_id or f"s_{uuid.uuid4().hex[:12]}"
    user_id = body.user_id

    conn = db.connect()
    try:
        db.ensure_session(conn, session_id, user_id)
        conn.execute(
            """INSERT INTO messages
               (session_id, user_id, role, content, created_at)
               VALUES (?, ?, 'user', ?, ?)""",
            (session_id, user_id, body.text, db.utcnow()),
        )
        pending_row = _latest_pending(conn, user_id, session_id, body.draft_id)
    finally:
        conn.close()

    pending = dict(pending_row) if pending_row else None
    result = run_turn(body.text, session_id, user_id, pending)

    if result["intent"] == "create_reminder":
        draft_id = uuid.uuid4().hex
        conn = db.connect()
        try:
            conn.execute(
                """INSERT INTO pending_reminders
                   (draft_id, user_id, session_id, title, remind_at, repeat_rule,
                    raw_text, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    draft_id,
                    user_id,
                    session_id,
                    result["data"]["title"],
                    result["data"]["remind_at"],
                    result["data"]["repeat_rule"],
                    body.text,
                    db.utcnow(),
                ),
            )
        finally:
            conn.close()
        result["data"]["draft_id"] = draft_id

    elif result["intent"] == "confirm_reminder" and result["action_status"] == "completed":
        draft_id = result["data"]["draft_id"]
        try:
            reminder_id = confirm_draft(draft_id, user_id)
        except ValueError as exc:
            raise AppError(404, "NOT_FOUND", str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise AppError(409, "CONFLICT", "同一用户同一事项同一时间已存在，未重复写入") from exc
        result["data"]["reminder"]["reminder_id"] = reminder_id

    conn = db.connect()
    try:
        conn.execute(
            """INSERT INTO messages
               (session_id, user_id, role, content, intent, action_status, created_at)
               VALUES (?, ?, 'assistant', ?, ?, ?, ?)""",
            (
                session_id,
                user_id,
                result["reply"],
                result["intent"],
                result["action_status"],
                db.utcnow(),
            ),
        )
    finally:
        conn.close()

    result["request_id"] = request.state.request_id
    return result
