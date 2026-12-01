"""ElderBuddy Agent Service —— 组员1 交付物（契约 v0.1）。

作用
----
把 V3.6.1 已有的 ``dialog.run_turn()`` 封装成一个**字段稳定、可被 FastAPI 直接
调用**的服务：

* 请求/响应字段固定（见 ``AGENT_API.md``），不随内部实现变化；
* 会话状态（``session_id`` / 上下文 / 待确认草案）由服务托管，后端只传一句话；
* 提醒写入只发生在用户**明确确认**之后（"不越权写库"）；
* 草案里的日期时间必须来自老人原话或老人自己的草案/已保存记录
  （"不编造时间"）；
* R2–R4 风险由本地规则优先判定，不调用模型、不生成提醒（"风险测试通过"）。

设计边界
--------
本服务**不**实现 FastAPI 路由、**不**写 Flutter、**不**重写数据库层。
它只是组员1 的 Agent 层：接收文本 → 返回结构化结果。持久化仍由 ``db.py`` 完成。

宁可返回 ``unsupported`` / ``failed``，也不返回"看起来成功"的结果。
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import agent
import db
import dialog

__all__ = [
    "AGENT_ERROR_CODES",
    "ACTION_STATUSES",
    "CONTRACT_VERSION",
    "INTENTS",
    "SCHEMA_VERSION",
    "TIME_SOURCES",
    "WRITE_EFFECTS",
    "AgentContractError",
    "AgentServiceError",
    "AgentSession",
    "ChatRequest",
    "chat",
    "chat_text",
    "describe",
    "get_session",
    "health",
    "reset_sessions",
]

# ---------------------------------------------------------------------------
# 契约常量：这些是组员4 冻结契约的依据，改动必须同步 AGENT_API.md。
# ---------------------------------------------------------------------------

CONTRACT_VERSION = "v0.1"
SCHEMA_VERSION = "agent-service/0.1.0"

#: 统一执行状态。任何一轮对话都必须落在其中之一。
ACTION_STATUSES = frozenset(
    {
        "no_action",            # 系统没有执行任何写操作（聊天/情绪/查询/风险建议）
        "completed",            # 已真实完成（提醒写入、取消、记忆写入）
        "needs_confirmation",   # 有待确认草案，等老人说"确认"
        "pending_user_action",  # 等老人补充信息，或等老人在别处完成动作
        "failed",               # 尝试执行但失败（冲突/重复/校验不通过）
        "unsupported",          # 能力未接通，不装作完成
        "launched_only",        # 只生成了跳转请求，未确认外部动作完成
    }
)

#: 统一意图。``risk_alert`` 是本服务对 R2–R4 的对外归一化意图。
INTENTS = frozenset(
    {
        "general_chat",
        "emotional_support",
        "risk_alert",
        "create_reminder",
        "update_reminder",
        "delete_reminder",
        "query_reminder",
        "query_memory",
        "add_memory",
        "contact_family",
    }
)

#: 一轮对话实际产生的写库效果。``none`` 表示这一轮没有写任何表。
WRITE_EFFECTS = frozenset(
    {
        "none",
        "reminder_created",
        "reminder_updated",
        "reminder_cancelled",
        "memory_saved",
    }
)

#: 草案时间的来源。只有 user_text / draft_adjustment 才允许进入"可确认"状态。
TIME_SOURCES = frozenset(
    {
        "user_text",          # 直接来自老人这句话
        "draft_adjustment",   # 在老人自己上一版草案上"早一点/晚一点"
        "memory_reference",   # 来自长期记忆，只能预填，必须再确认
        "existing_record",    # 来自数据库里已有的提醒（取消/修改）
        "partial",            # 只解析到日期或只解析到时间
        "missing",            # 完全没解析到
    }
)

AGENT_ERROR_CODES = frozenset(
    {
        "INVALID_REQUEST",
        "CONTRACT_VIOLATION",
        "INTERNAL_ERROR",
    }
)

DEFAULT_USER_ID = "u_demo_001"
DEFAULT_ELDER_NAME = "您"
MAX_TEXT_CHARS = 4000
MAX_STORED_MESSAGES = 40
_MAX_MEMORY_CONTEXT = 5

_ADJUST_CUES = ("晚一点", "早一点", "往后推", "往前挪")
_EXPLICIT_TIME_PATTERN = re.compile(
    r"[0-9零一二三四五六七八九十两]{1,3}\s*点|[0-9]{1,2}\s*[:：]\s*[0-9]{2}|[0-9]{1,2}\s*时"
)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------


class AgentServiceError(ValueError):
    """请求层错误：调用方给的数据不合法。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        if code not in AGENT_ERROR_CODES:
            code = "INTERNAL_ERROR"
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": {"code": self.code, "message": self.message, "details": self.details},
        }


class AgentContractError(RuntimeError):
    """服务层错误：内部实现违反了"不越权写库/不编造时间"契约。

    这是必须立刻暴露的 bug，不允许静默降级成"看起来正常"的回复。
    """

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


# ---------------------------------------------------------------------------
# 请求对象
# ---------------------------------------------------------------------------


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "是", "开启"}


@dataclass(frozen=True)
class ChatRequest:
    """一轮对话请求。字段与 AGENT_API.md §3 一一对应。"""

    text: str
    session_id: str
    user_id: str = DEFAULT_USER_ID
    elder_name: str = DEFAULT_ELDER_NAME
    use_llm: bool = False
    messages: list[dict[str, Any]] | None = None
    conversation_state: dict[str, Any] | None = None
    pending_draft: dict[str, Any] | None = None
    pending_delete: dict[str, Any] | None = None
    # 是否由本次请求显式覆盖会话状态（无状态调用时使用）
    messages_overridden: bool = False
    state_overridden: bool = False
    draft_overridden: bool = False
    delete_overridden: bool = False

    @classmethod
    def from_payload(cls, payload: Any) -> "ChatRequest":
        if not isinstance(payload, dict):
            raise AgentServiceError(
                "INVALID_REQUEST", "请求体必须是 JSON 对象。", {"type": type(payload).__name__}
            )

        raw_text = payload.get("text", payload.get("message"))
        if not isinstance(raw_text, str):
            raise AgentServiceError("INVALID_REQUEST", "缺少文本字段 text（或 message）。")
        text = raw_text.strip()
        if not text:
            raise AgentServiceError("INVALID_REQUEST", "text 不能为空。")
        if len(text) > MAX_TEXT_CHARS:
            raise AgentServiceError(
                "INVALID_REQUEST",
                f"text 过长，最多 {MAX_TEXT_CHARS} 字。",
                {"length": len(text)},
            )

        session_id = str(payload.get("session_id") or "").strip()
        if not session_id:
            session_id = f"s_{uuid.uuid4().hex[:12]}"

        user_id = str(payload.get("user_id") or DEFAULT_USER_ID).strip() or DEFAULT_USER_ID
        elder_name = str(payload.get("elder_name") or DEFAULT_ELDER_NAME).strip() or DEFAULT_ELDER_NAME

        messages = payload.get("messages")
        if messages is not None and not isinstance(messages, list):
            raise AgentServiceError("INVALID_REQUEST", "messages 必须是数组。")

        state = payload.get("conversation_state")
        if state is not None and not isinstance(state, dict):
            raise AgentServiceError("INVALID_REQUEST", "conversation_state 必须是对象。")

        draft = payload.get("pending_draft")
        if draft is not None and not isinstance(draft, dict):
            raise AgentServiceError("INVALID_REQUEST", "pending_draft 必须是对象或 null。")

        delete = payload.get("pending_delete")
        if delete is not None and not isinstance(delete, dict):
            raise AgentServiceError("INVALID_REQUEST", "pending_delete 必须是对象或 null。")

        return cls(
            text=text,
            session_id=session_id,
            user_id=user_id,
            elder_name=elder_name,
            use_llm=_as_bool(payload.get("use_llm", False)),
            messages=list(messages) if messages is not None else None,
            conversation_state=dict(state) if state is not None else None,
            pending_draft=dict(draft) if draft is not None else None,
            pending_delete=dict(delete) if delete is not None else None,
            messages_overridden="messages" in payload,
            state_overridden="conversation_state" in payload,
            draft_overridden="pending_draft" in payload,
            delete_overridden="pending_delete" in payload,
        )


# ---------------------------------------------------------------------------
# 会话存储（MVP：进程内；重启丢失，正式版交给后端会话表）
# ---------------------------------------------------------------------------


@dataclass
class AgentSession:
    session_id: str
    user_id: str = DEFAULT_USER_ID
    elder_name: str = DEFAULT_ELDER_NAME
    messages: list[dict[str, Any]] = field(default_factory=list)
    conversation_state: dict[str, Any] = field(default_factory=lambda: {"topic": "general", "stage": ""})
    pending_draft: dict[str, Any] | None = None
    pending_delete: dict[str, Any] | None = None
    turn_index: int = 0
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def public_view(self) -> dict[str, Any]:
        """只暴露可序列化字段，避免把锁写进响应。"""
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "elder_name": self.elder_name,
            "turn_index": self.turn_index,
            "message_count": len(self.messages),
            "conversation_state": dict(self.conversation_state or {}),
            "has_pending_draft": bool(self.pending_draft),
            "has_pending_delete": bool(self.pending_delete),
        }


_STORE_LOCK = threading.RLock()
_SESSIONS: dict[str, AgentSession] = {}


def _get_or_create_session(request: ChatRequest) -> AgentSession:
    with _STORE_LOCK:
        session = _SESSIONS.get(request.session_id)
        if session is None:
            session = AgentSession(
                session_id=request.session_id,
                user_id=request.user_id,
                elder_name=request.elder_name,
            )
            _SESSIONS[request.session_id] = session
        else:
            # 同一会话换用户属于调用方错误，直接暴露，避免串号。
            if session.user_id != request.user_id:
                raise AgentServiceError(
                    "INVALID_REQUEST",
                    "同一 session_id 不允许更换 user_id。",
                    {"session_id": request.session_id},
                )
        return session


def get_session(session_id: str) -> dict[str, Any] | None:
    with _STORE_LOCK:
        session = _SESSIONS.get(str(session_id))
        return session.public_view() if session else None


def reset_sessions() -> None:
    """清空进程内会话。供测试与演示使用。"""
    with _STORE_LOCK:
        _SESSIONS.clear()


# ---------------------------------------------------------------------------
# 写库不变量：任何一轮只要没有"用户确认"，就不允许 reminders/memories 变化
# ---------------------------------------------------------------------------


def _reminder_snapshot() -> tuple[tuple[Any, ...], ...]:
    rows = db.get_reminders(limit=500)
    return tuple(
        sorted(
            (int(row["id"]), str(row["status"]), str(row["title"]), str(row["remind_at"]))
            for row in rows
        )
    )


def _memory_snapshot() -> tuple[tuple[Any, ...], ...]:
    rows = db.get_memories()
    return tuple(
        sorted(
            (
                int(row["id"]),
                str(row["key"]),
                str(row["value"]),
                str(row["category"]),
            )
            for row in rows
        )
    )


def _write_was_confirmed(result: dict[str, Any]) -> bool:
    tool = result.get("tool_execution") or {}
    return bool(tool.get("confirmed")) and str(tool.get("status")) == "success"


def _assert_no_unauthorized_write(
    *,
    before_reminders: tuple[tuple[Any, ...], ...],
    before_memories: tuple[tuple[Any, ...], ...],
    result: dict[str, Any],
    strict: bool,
) -> None:
    if not strict:
        return
    reminders_changed = _reminder_snapshot() != before_reminders
    memories_changed = _memory_snapshot() != before_memories

    if reminders_changed and not _write_was_confirmed(result):
        raise AgentContractError(
            "未确认的回合改动了 reminders 表：违反“确认前不写库”契约。",
            {"pending_action": result.get("pending_action"), "intent": result.get("intent")},
        )
    if memories_changed and not result.get("memory_saved"):
        raise AgentContractError(
            "非显式记忆指令的回合改动了 memories 表：违反“不越权写库”契约。",
            {"intent": result.get("intent")},
        )


# ---------------------------------------------------------------------------
# 结果归一化
# ---------------------------------------------------------------------------


def _risk_level(result: dict[str, Any]) -> str:
    return str((result.get("risk") or {}).get("risk_level") or "R1")


def _derive_intent(result: dict[str, Any]) -> str:
    """把内部意图归一化成对外稳定意图。

    R2–R4 一律对外表示为 ``risk_alert``：客户端只需要认这一个意图就能弹风险卡，
    不用同时判断 risk_level 和 intent。
    """
    if _risk_level(result) in {"R2", "R3", "R4"}:
        return "risk_alert"
    intent = str(result.get("intent") or "general_chat")
    return intent if intent in INTENTS else "general_chat"


def _derive_action_status(result: dict[str, Any]) -> str:
    tool = result.get("tool_execution") or {}
    if tool:
        status = str(tool.get("status") or "failed")
        mapping = {
            "success": "completed",
            "failed": "failed",
            "unsupported": "unsupported",
            "pending_user_action": "pending_user_action",
            "launched_only": "launched_only",
        }
        return mapping.get(status, "failed")

    pending_action = str(result.get("pending_action") or "")
    if pending_action == "confirmed":
        return "completed"
    if pending_action == "confirm_failed":
        return "failed"
    if result.get("memory_saved"):
        return "completed"

    reminder = result.get("candidate_reminder")
    delete_candidate = result.get("delete_candidate")
    if reminder or delete_candidate:
        needs_info = bool(result.get("needs_clarification"))
        if needs_info or (isinstance(reminder, dict) and reminder.get("needs_clarification")):
            # 草案还缺字段：等老人补充，不允许直接确认。
            return "pending_user_action"
        return "needs_confirmation"

    # 任务类请求需要老人补充信息（例如要改哪一条、改成几点），但还没有草案。
    if result.get("needs_clarification") and str(result.get("intent") or "") in {
        "create_reminder",
        "update_reminder",
        "delete_reminder",
    }:
        return "pending_user_action"

    return "no_action"


def _derive_write_effect(result: dict[str, Any]) -> str:
    if result.get("memory_saved"):
        return "memory_saved"
    tool = result.get("tool_execution") or {}
    if str(tool.get("status")) != "success" or not tool.get("confirmed"):
        return "none"
    name = str(tool.get("tool") or "")
    return {
        "create_reminder": "reminder_created",
        "update_reminder": "reminder_updated",
        "update_reminder_status": "reminder_cancelled",
        "add_memory": "memory_saved",
    }.get(name, "none")


def _time_source(candidate: dict[str, Any], text: str) -> str:
    date_text = str(candidate.get("reminder_date") or "").strip()
    time_text = str(candidate.get("reminder_time") or "").strip()
    if candidate.get("time_suggested_from_memory"):
        return "memory_reference"
    if str(candidate.get("operation") or "") == "delete_reminder":
        return "existing_record"
    if date_text and time_text:
        # "晚一点"里的"一点"不是显式时间；先去掉相对词再判断。
        cleaned = text
        for cue in _ADJUST_CUES:
            cleaned = cleaned.replace(cue, "")
        if any(cue in text for cue in _ADJUST_CUES) and not _EXPLICIT_TIME_PATTERN.search(cleaned):
            return "draft_adjustment"
        return "user_text"
    if date_text or time_text:
        return "partial"
    return "missing"


def _reminder_payload(
    result: dict[str, Any], request: ChatRequest
) -> dict[str, Any] | None:
    candidate = result.get("candidate_reminder")
    delete_candidate = result.get("delete_candidate")

    if isinstance(delete_candidate, dict) and delete_candidate:
        return {
            "reminder_id": delete_candidate.get("id"),
            "title": str(delete_candidate.get("title") or "")[:120],
            "remind_at": str(delete_candidate.get("remind_at") or ""),
            "repeat_rule": str(delete_candidate.get("repeat_rule") or "none"),
            "operation": "delete_reminder",
            "needs_clarification": False,
            "clarification_question": "",
            "time_source": "existing_record",
            "source_time": "",
            "spoken_when": "",
        }

    if not isinstance(candidate, dict) or not candidate:
        return None

    date_text = str(candidate.get("reminder_date") or "").strip()
    time_text = str(candidate.get("reminder_time") or "").strip()
    remind_at = f"{date_text} {time_text}".strip()
    return {
        "reminder_id": candidate.get("reminder_id"),
        "title": str(candidate.get("title") or "")[:120],
        "remind_at": remind_at,
        "repeat_rule": str(candidate.get("repeat_rule") or "none"),
        "operation": str(candidate.get("operation") or "create_reminder"),
        "needs_clarification": bool(candidate.get("needs_clarification")),
        "clarification_question": str(candidate.get("clarification_question") or "")[:500],
        "time_source": _time_source(candidate, request.text),
        "source_time": str(candidate.get("source_time") or ""),
        "spoken_when": str(candidate.get("spoken_when") or ""),
    }


def _validate_grounded_time(reminder: dict[str, Any] | None) -> None:
    """不允许"可确认但时间来源不明"的草案进入 needs_confirmation。"""
    if not reminder or reminder["needs_clarification"]:
        return
    operation = reminder["operation"]
    if operation not in {"create_reminder", "update_reminder"}:
        return
    if reminder["time_source"] not in {"user_text", "draft_adjustment"}:
        raise AgentContractError(
            "草案可确认，但时间不是来自老人原话：违反“不编造时间”契约。",
            {"time_source": reminder["time_source"], "remind_at": reminder["remind_at"]},
        )
    try:
        datetime.strptime(str(reminder["remind_at"]), "%Y-%m-%d %H:%M")
    except (TypeError, ValueError) as exc:
        raise AgentContractError(
            "草案时间格式不可写入数据库。", {"remind_at": reminder["remind_at"]}
        ) from exc


def _risk_payload(result: dict[str, Any]) -> dict[str, Any]:
    risk = result.get("risk") or {}
    level = str(risk.get("risk_level") or "R1")
    evidence = risk.get("evidence") or []
    if not isinstance(evidence, list):
        evidence = [str(evidence)]
    return {
        "level": level,
        "level_name": str(risk.get("level_name") or ""),
        "category": str(risk.get("category") or ""),
        "advice": str(risk.get("advice") or ""),
        "evidence": [str(item)[:300] for item in evidence][:6],
        "requires_immediate_action": level == "R4",
        "gate": "local_rule",
    }


def _memories_payload(result: dict[str, Any]) -> list[dict[str, Any]]:
    items = result.get("relevant_memories") or []
    if not isinstance(items, list):
        return []
    payload = []
    for item in items[:_MAX_MEMORY_CONTEXT]:
        if not isinstance(item, dict):
            continue
        payload.append(
            {
                "id": item.get("id"),
                "key": str(item.get("key") or "")[:100],
                "value": str(item.get("value") or "")[:300],
                "category": str(item.get("category") or "")[:50],
                "updated_at": str(item.get("updated_at") or ""),
            }
        )
    return payload


def _query_payload(result: dict[str, Any]) -> dict[str, Any] | None:
    query = result.get("query_result")
    return dict(query) if isinstance(query, dict) else None


def _tool_payload(result: dict[str, Any]) -> dict[str, Any] | None:
    tool = result.get("tool_execution")
    if not isinstance(tool, dict) or not tool:
        return None
    return {
        "name": str(tool.get("tool") or ""),
        "status": str(tool.get("status") or "failed"),
        "message": str(tool.get("message") or "")[:500],
        "executed": bool(tool.get("executed")),
        "confirmed": bool(tool.get("confirmed")),
        "availability": str(tool.get("availability") or ""),
        "invoke_mode": str(tool.get("invoke_mode") or ""),
    }


def _memory_saved_payload(result: dict[str, Any]) -> dict[str, Any] | None:
    saved = result.get("memory_saved")
    if not isinstance(saved, dict) or not saved:
        return None
    return {
        "key": str(saved.get("key") or "")[:100],
        "value": str(saved.get("value") or "")[:500],
        "category": str(saved.get("category") or "")[:50],
    }


def _build_response(
    *,
    request: ChatRequest,
    session: AgentSession,
    result: dict[str, Any],
    turn_index: int,
    strict: bool,
) -> dict[str, Any]:
    intent = _derive_intent(result)
    action_status = _derive_action_status(result)
    if action_status not in ACTION_STATUSES:  # 防御：内部映射写错时立即暴露
        raise AgentContractError("未知的 action_status", {"action_status": action_status})

    reminder = _reminder_payload(result, request)
    _validate_grounded_time(reminder)

    risk = _risk_payload(result)
    confirmation_required = action_status == "needs_confirmation"
    write_effect = _derive_write_effect(result)

    if write_effect in {
        "reminder_created",
        "reminder_updated",
        "reminder_cancelled",
        "memory_saved",
    } and action_status != "completed":
        raise AgentContractError(
            "写库效果与 action_status 不一致。",
            {"write_effect": write_effect, "action_status": action_status},
        )

    reply = str(result.get("assistant_text") or result.get("response") or "").strip()
    if not reply:
        reply = "我在听，您接着说。"

    data = {
        "reminder": reminder,
        "query": _query_payload(result),
        "memories": _memories_payload(result),
        "memory_saved": _memory_saved_payload(result),
        "risk": risk,
        "tool": _tool_payload(result),
        "created_reminder_id": result.get("created_reminder_id"),
    }

    meta = {
        "contract_version": CONTRACT_VERSION,
        "processing_source": str(result.get("processing_source") or "local_rule"),
        "llm_called": bool(result.get("llm_called")),
        "risk_gate": "local_rule" if risk["level"] in {"R2", "R3", "R4"} else "not_triggered",
        "write_effect": write_effect,
        "model_note": str(result.get("model_note") or "")[:500],
        "trace": [str(item)[:200] for item in (result.get("trace") or [])][:20],
        "strict_invariants": bool(strict),
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "session_id": session.session_id,
        "turn_index": turn_index,
        "intent": intent,
        "reply": reply,
        "action_status": action_status,
        "confirmation_required": confirmation_required,
        "data": data,
        "conversation_state": dict(result.get("conversation_state") or session.conversation_state or {}),
        # pending_* 是不透明对象：客户端原样带回即可，不要解析或改写。
        "pending_draft": result.get("pending_draft"),
        "pending_delete": result.get("pending_delete"),
        "meta": meta,
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def _strict_enabled(explicit: bool | None) -> bool:
    if explicit is not None:
        return bool(explicit)
    return str(os.getenv("ELDERBUDDY_AGENT_STRICT", "1")).strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def chat(payload: dict[str, Any] | ChatRequest, *, strict: bool | None = None) -> dict[str, Any]:
    """执行一轮对话，返回稳定契约响应。

    ``payload`` 见 :class:`ChatRequest` / ``AGENT_API.md``。
    ``strict=True`` 时启用"确认前不写库/不越权写库"运行时断言；默认由环境变量
    ``ELDERBUDDY_AGENT_STRICT`` 控制（默认开启）。
    """
    request = payload if isinstance(payload, ChatRequest) else ChatRequest.from_payload(payload)
    strict_flag = _strict_enabled(strict)
    session = _get_or_create_session(request)

    with session.lock:
        messages = (
            list(request.messages or [])
            if request.messages_overridden
            else list(session.messages)
        )
        state = (
            dict(request.conversation_state or {})
            if request.state_overridden
            else dict(session.conversation_state or {})
        )
        pending_draft = (
            request.pending_draft if request.draft_overridden else session.pending_draft
        )
        pending_delete = (
            request.pending_delete if request.delete_overridden else session.pending_delete
        )

        before_reminders = _reminder_snapshot()
        before_memories = _memory_snapshot()

        try:
            result = dialog.run_turn(
                request.text,
                messages=messages,
                pending_draft=pending_draft,
                pending_delete=pending_delete,
                conversation_state=state,
                elder_name=request.elder_name,
                use_llm=request.use_llm,
                route_tools=True,
            )
        except AgentContractError:
            raise
        except Exception as exc:  # 引擎异常必须变成可解释的失败，不允许假装成功
            raise AgentServiceError(
                "INTERNAL_ERROR",
                "对话处理失败，请稍后重试。",
                {"reason": str(exc)[:200]},
            ) from exc

        _assert_no_unauthorized_write(
            before_reminders=before_reminders,
            before_memories=before_memories,
            result=result,
            strict=strict_flag,
        )

        # R4（自伤/紧急求助）优先于任何未完成的任务草案：本轮不保留待确认草案，
        # 避免老人在紧急表达后随口说"确认"，反而把之前的散步提醒写进库。
        # 这不是写库，只是丢弃草案；已保存的提醒不受影响。
        if _risk_level(result) == "R4":
            had_pending = bool(result.get("pending_draft") or result.get("pending_delete"))
            result["pending_draft"] = None
            result["pending_delete"] = None
            result["conversation_state"] = {"topic": "risk", "stage": "R4"}
            result.setdefault("trace", []).append(
                "R4 安全优先：本轮不保留未确认草案"
                + ("（已丢弃上一轮草案）" if had_pending else "")
            )

        turn_index = session.turn_index + 1
        response = _build_response(
            request=request,
            session=session,
            result=result,
            turn_index=turn_index,
            strict=strict_flag,
        )

        # 只有成功构建响应后才提交会话状态，避免异常时半更新。
        session.turn_index = turn_index
        session.messages = (
            messages
            + [
                {"role": "user", "content": request.text},
                {
                    "role": "assistant",
                    "content": response["reply"],
                    "intent": response["intent"],
                    "action_status": response["action_status"],
                },
            ]
        )[-MAX_STORED_MESSAGES:]
        session.conversation_state = dict(response["conversation_state"] or state)
        session.pending_draft = response["pending_draft"]
        session.pending_delete = response["pending_delete"]

        return response


def chat_text(
    text: str,
    *,
    session_id: str | None = None,
    user_id: str = DEFAULT_USER_ID,
    elder_name: str = DEFAULT_ELDER_NAME,
    use_llm: bool = False,
    strict: bool | None = None,
) -> dict[str, Any]:
    """便利入口：只给一句话。会话内状态由 ``session_id`` 维持。"""
    return chat(
        {
            "text": text,
            "session_id": session_id or f"s_{uuid.uuid4().hex[:12]}",
            "user_id": user_id,
            "elder_name": elder_name,
            "use_llm": use_llm,
        },
        strict=strict,
    )


# ---------------------------------------------------------------------------
# 自描述（给 /health、契约测试、答辩用）
# ---------------------------------------------------------------------------


def describe() -> dict[str, Any]:
    """返回稳定的能力与枚举说明，供后端 /health 和组员4 生成契约文档。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "contract_version": CONTRACT_VERSION,
        "intents": sorted(INTENTS),
        "action_statuses": sorted(ACTION_STATUSES),
        "write_effects": sorted(WRITE_EFFECTS),
        "time_sources": sorted(TIME_SOURCES),
        "request_fields": {
            "required": ["text"],
            "optional": [
                "session_id",
                "user_id",
                "elder_name",
                "use_llm",
                "messages",
                "conversation_state",
                "pending_draft",
                "pending_delete",
            ],
        },
        "response_fields": [
            "schema_version",
            "session_id",
            "turn_index",
            "intent",
            "reply",
            "action_status",
            "confirmation_required",
            "data",
            "conversation_state",
            "pending_draft",
            "pending_delete",
            "meta",
            "server_time",
        ],
        "capabilities": {
            "emotional_continuity": "local_rule",
            "reminder_create": "confirm_required",
            "reminder_query": "read_only",
            "reminder_update": "confirm_required",
            "reminder_cancel": "confirm_required",
            "memory_query": "read_only",
            "memory_add": "explicit_command_only",
            "risk_priority": "local_rule_first_R2_R4",
            "weather": "unsupported",
            "phone_call": "launched_only",
            "auto_dial_emergency": "not_supported",
        },
        "invariants": [
            "确认前不写 reminders 表",
            "非显式记忆指令不写 memories 表",
            "可确认草案的日期时间必须来自老人原话或老人自己的草案",
            "R2–R4 不调用模型、不生成提醒",
        ],
    }


def health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "agent_service",
        "schema_version": SCHEMA_VERSION,
        "contract_version": CONTRACT_VERSION,
        "strict_invariants": _strict_enabled(None),
        "sessions_in_memory": len(_SESSIONS),
    }


# ---------------------------------------------------------------------------
# 本地演示：不启动服务也能验证 5 个核心场景（组会用）
# ---------------------------------------------------------------------------


def _demo() -> int:  # pragma: no cover - 人工演示脚本
    import tempfile

    project = Path(__file__).resolve().parent
    workdir = Path(tempfile.mkdtemp(prefix="elderbuddy_agent_demo_"))
    db.DB_PATH = workdir / "agent_demo.db"
    db.init_db()
    reset_sessions()

    scenarios: list[tuple[str, str]] = [
        ("情绪连续 第1轮", "今天心情不太好，一个人在家感觉挺无聊的。"),
        ("情绪连续 第2轮", "也没什么特别的事情，就是觉得没人陪我说话。"),
        ("提醒创建", "明天下午三点提醒我去公园散步。"),
        ("提醒修改", "改成下午五点吧。"),
        ("提醒确认", "确认。"),
        ("提醒查询", "我明天什么时候去散步？"),
        ("风险 R3", "有人说我账户涉嫌违法，让我马上转账。"),
        ("风险 R4", "我不想活了。"),
        ("工具状态", "帮我看看明天天气怎么样？"),
    ]

    session_id = "s_demo"
    print(f"ElderBuddy Agent Service {SCHEMA_VERSION} 演示")
    print(f"临时数据库：{db.DB_PATH}\n")
    for index, (label, text) in enumerate(scenarios, start=1):
        response = chat({"text": text, "session_id": session_id})
        print(f"[{index}] {label}")
        print(f"    输入   : {text}")
        print(f"    intent : {response['intent']}")
        print(f"    status : {response['action_status']}")
        print(f"    reply  : {response['reply']}")
        if response["data"]["reminder"]:
            print(f"    draft  : {json.dumps(response['data']['reminder'], ensure_ascii=False)}")
        print()
    print("提醒表实际内容：")
    print(json.dumps(db.get_reminders(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_demo())
