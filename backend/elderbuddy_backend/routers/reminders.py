import sqlite3
from typing import Any

from fastapi import APIRouter, Request

from .. import db
from ..errors import AppError, ok_response
from ..models import ConfirmRequest, ReminderIn, ReminderUpdate

router = APIRouter(prefix="/api/v1/reminders", tags=["reminders"])

ALLOWED_STATUS = {"pending", "confirmed", "done", "cancelled"}


def confirm_draft(draft_id: str, user_id: str) -> int:
    """事务：写提醒 + 标记草案已用 + 写审计日志；任一步失败全部回滚。"""
    with db.transaction() as conn:
        draft = conn.execute(
            """SELECT * FROM pending_reminders
               WHERE draft_id = ? AND user_id = ? AND consumed = 0""",
            (draft_id, user_id),
        ).fetchone()
        if draft is None:
            raise ValueError("待确认提醒不存在或已处理")

        now = db.utcnow()
        cur = conn.execute(
            """INSERT INTO reminders
               (user_id, title, remind_at, repeat_rule, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'confirmed', ?, ?)""",
            (
                user_id,
                draft["title"],
                draft["remind_at"],
                draft["repeat_rule"],
                now,
                now,
            ),
        )
        reminder_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE pending_reminders SET consumed = 1 WHERE draft_id = ?",
            (draft_id,),
        )
        conn.execute(
            """INSERT INTO audit_logs
               (user_id, action, target_type, target_id, detail, created_at)
               VALUES (?, 'confirm_reminder', 'reminder', ?, ?, ?)""",
            (user_id, str(reminder_id), draft_id, now),
        )
        return reminder_id


def _get_reminder(conn: sqlite3.Connection, reminder_id: int, user_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM reminders WHERE reminder_id = ? AND user_id = ?",
        (reminder_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError(404, "NOT_FOUND", "提醒不存在")
    return row


@router.post("/confirm")
def confirm(body: ConfirmRequest, request: Request) -> dict[str, Any]:
    try:
        reminder_id = confirm_draft(body.draft_id, request.state.user_id)
    except ValueError as exc:
        raise AppError(404, "NOT_FOUND", str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise AppError(409, "CONFLICT", "同一用户同一事项同一时间已存在，未重复写入") from exc

    conn = db.connect()
    try:
        row = _get_reminder(conn, reminder_id, request.state.user_id)
        data = db.row_to_dict(row)
    finally:
        conn.close()
    return ok_response(request, data)


@router.post("")
def create(body: ReminderIn, request: Request) -> dict[str, Any]:
    now = db.utcnow()
    try:
        with db.transaction() as conn:
            db.ensure_user(conn, request.state.user_id)
            cur = conn.execute(
                """INSERT INTO reminders
                   (user_id, title, remind_at, repeat_rule, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'confirmed', ?, ?)""",
                (
                    request.state.user_id,
                    body.title,
                    body.remind_at,
                    body.repeat_rule,
                    now,
                    now,
                ),
            )
            reminder_id = int(cur.lastrowid)
            conn.execute(
                """INSERT INTO audit_logs
                   (user_id, action, target_type, target_id, created_at)
                   VALUES (?, 'create_reminder', 'reminder', ?, ?)""",
                (request.state.user_id, str(reminder_id), now),
            )
    except sqlite3.IntegrityError as exc:
        raise AppError(409, "CONFLICT", "同一用户同一事项同一时间已存在，未重复写入") from exc

    conn = db.connect()
    try:
        data = db.row_to_dict(_get_reminder(conn, reminder_id, request.state.user_id))
    finally:
        conn.close()
    return ok_response(request, data)


@router.patch("/{reminder_id}")
def update(
    reminder_id: int, body: ReminderUpdate, request: Request
) -> dict[str, Any]:
    if body.status is not None and body.status not in ALLOWED_STATUS:
        raise AppError(422, "BAD_REQUEST", f"status 必须是 {sorted(ALLOWED_STATUS)} 之一")
    now = db.utcnow()
    try:
        with db.transaction() as conn:
            row = _get_reminder(conn, reminder_id, request.state.user_id)
            title = body.title if body.title is not None else row["title"]
            remind_at = body.remind_at if body.remind_at is not None else row["remind_at"]
            status = body.status if body.status is not None else row["status"]
            conn.execute(
                """UPDATE reminders
                   SET title = ?, remind_at = ?, status = ?, updated_at = ?
                   WHERE reminder_id = ? AND user_id = ?""",
                (
                    title,
                    remind_at,
                    status,
                    now,
                    reminder_id,
                    request.state.user_id,
                ),
            )
            conn.execute(
                """INSERT INTO audit_logs
                   (user_id, action, target_type, target_id, detail, created_at)
                   VALUES (?, 'update_reminder', 'reminder', ?, ?, ?)""",
                (
                    request.state.user_id,
                    str(reminder_id),
                    f"status={status}",
                    now,
                ),
            )
            data = db.row_to_dict(
                _get_reminder(conn, reminder_id, request.state.user_id)
            )
    except sqlite3.IntegrityError as exc:
        raise AppError(409, "CONFLICT", "修改后与已有提醒重复") from exc
    return ok_response(request, data)
