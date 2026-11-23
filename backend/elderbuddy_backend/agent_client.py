"""本地 mock Agent：组员1 的 agent_service 接入前，保证后端链路可独立验证。"""

from datetime import datetime, timedelta
from typing import Any, Optional


def _parse_remind_at(text: str) -> str:
    today = datetime.now().date()
    target = today
    if "后天" in text:
        target = today + timedelta(days=2)
    elif "明天" in text:
        target = today + timedelta(days=1)

    hour = 9
    if "下午" in text or "三点" in text or "15点" in text or "15:00" in text:
        hour = 15
    elif "晚上" in text:
        hour = 19
    elif "上午" in text:
        hour = 9
    elif "八点" in text or "8点" in text:
        hour = 8
    return f"{target.isoformat()} {hour:02d}:00:00"


def _extract_title(text: str) -> str:
    if "提醒我" in text:
        title = text.split("提醒我", 1)[1].strip(" 。！,，")
        return title or "待办提醒"
    return "待办提醒"


def run_turn(
    text: str,
    session_id: str,
    user_id: str,
    pending_draft: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    content = text.strip()

    if content in {"确认", "确定", "好的", "保存", "确认提醒"}:
        if not pending_draft:
            return {
                "intent": "confirm_reminder",
                "reply": "当前没有待确认的提醒，没有写入数据库。",
                "action_status": "failed",
                "confirmation_required": False,
                "data": {"reason": "no_pending_draft"},
            }
        return {
            "intent": "confirm_reminder",
            "reply": "好的，已经为您保存提醒。",
            "action_status": "completed",
            "confirmation_required": False,
            "data": {
                "draft_id": pending_draft["draft_id"],
                "reminder": {
                    "title": pending_draft["title"],
                    "remind_at": pending_draft["remind_at"],
                    "repeat_rule": pending_draft["repeat_rule"],
                },
            },
        }

    if "提醒" in content or "记得" in content:
        draft = {
            "title": _extract_title(content),
            "remind_at": _parse_remind_at(content),
            "repeat_rule": "none",
        }
        return {
            "intent": "create_reminder",
            "reply": f"{draft['remind_at']} 提醒您{draft['title']}，可以吗？请回复“确认”。",
            "action_status": "needs_confirmation",
            "confirmation_required": True,
            "data": draft,
        }

    if any(word in content for word in ("难过", "心情不好", "孤独", "不舒服", "想哭")):
        return {
            "intent": "emotional_support",
            "reply": "我在呢，听您这么说我也挺挂心的。愿意的话跟我多说两句，我陪着您。",
            "action_status": "no_action",
            "confirmation_required": False,
            "data": {},
        }

    return {
        "intent": "chat",
        "reply": f"我听见了：{content}",
        "action_status": "no_action",
        "confirmation_required": False,
        "data": {},
    }
