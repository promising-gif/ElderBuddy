"""记忆写入：按分工属于组员4，组员2 仅提供本地联调版本，待组员4 覆盖。"""

from typing import Any

from fastapi import APIRouter, Request

from .. import db
from ..errors import ok_response
from ..models import MemoryIn

router = APIRouter(prefix="/api/v1/memories", tags=["memories"])


@router.post("")
def create_memory(body: MemoryIn, request: Request) -> dict[str, Any]:
    user_id = request.state.user_id
    with db.transaction() as conn:
        db.ensure_user(conn, user_id)
        cur = conn.execute(
            """INSERT INTO memories(user_id, content, source, created_at)
               VALUES (?, ?, ?, ?)""",
            (user_id, body.content, body.source, db.utcnow()),
        )
        memory_id = int(cur.lastrowid)
        conn.execute(
            """INSERT INTO audit_logs
               (user_id, action, target_type, target_id, created_at)
               VALUES (?, 'create_memory', 'memory', ?, ?)""",
            (user_id, str(memory_id), db.utcnow()),
        )
        row = conn.execute(
            "SELECT * FROM memories WHERE memory_id = ?", (memory_id,)
        ).fetchone()
        data = db.row_to_dict(row)
    return ok_response(request, data)
