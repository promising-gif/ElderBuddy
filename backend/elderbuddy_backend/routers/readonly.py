"""只读接口骨架：按分工属于组员4，组员2 仅提供本地联调版本，待组员4 覆盖。"""

from typing import Any

from fastapi import APIRouter, Request

from .. import db
from ..config import DEMO_USER_ID
from ..errors import ok_response

router = APIRouter(prefix="/api/v1", tags=["readonly"])


@router.get("/reminders")
def list_reminders(
    request: Request,
    user_id: str = DEMO_USER_ID,
    status: str | None = None,
    date: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    clauses = ["user_id = ?"]
    params: list[Any] = [user_id]
    if status:
        clauses.append("status = ?")
        params.append(status)
    if date:
        clauses.append("remind_at LIKE ?")
        params.append(f"{date}%")
    params.append(limit)

    conn = db.connect()
    try:
        rows = conn.execute(
            f"SELECT * FROM reminders WHERE {' AND '.join(clauses)} "
            "ORDER BY remind_at ASC LIMIT ?",
            params,
        ).fetchall()
        data = [db.row_to_dict(row) for row in rows]
    finally:
        conn.close()
    return ok_response(request, data)


@router.get("/memories")
def list_memories(
    request: Request,
    user_id: str = DEMO_USER_ID,
    limit: int = 50,
) -> dict[str, Any]:
    conn = db.connect()
    try:
        rows = conn.execute(
            """SELECT * FROM memories
               WHERE user_id = ? AND deleted_at IS NULL
               ORDER BY created_at DESC LIMIT ?""",
            (user_id, limit),
        ).fetchall()
        data = [db.row_to_dict(row) for row in rows]
    finally:
        conn.close()
    return ok_response(request, data)
