"""组员1 验收测试：Agent Service 契约、情绪、提醒、记忆、风险。

验收口径（来自 TEAM_TASKS.md 组员1 Definition of Done）：
1. 字段稳定：每轮响应字段集合固定，枚举值合法，``confirmation_required``
   与 ``action_status`` 永远一致。
2. 情绪/提醒/风险测试通过：两轮情绪不丢上下文、提醒确认前后写库正确、
   R2–R4 本地优先。
3. 不编造时间：可确认草案的日期时间必须来自老人原话或老人自己的草案。
4. 不越权写库：确认前 reminders 不变；非显式记忆指令 memories 不变。

所有用例都是"输入 / 预期 / 实际"可追溯的，失败时断言信息直接打印实际值。
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

import agent
import agent_service as svc
import db

TOMORROW = (date.today() + timedelta(days=1)).isoformat()
FEATURE_MARKERS = (
    "目前可以查询已有提醒",
    "检索长期记忆",
    "添加长期记忆",
    "提出提醒草案",
    "我收到您的表达",
)

TOP_LEVEL_KEYS = {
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
}
DATA_KEYS = {
    "reminder",
    "query",
    "memories",
    "memory_saved",
    "risk",
    "tool",
    "created_reminder_id",
}
REMINDER_KEYS = {
    "reminder_id",
    "title",
    "remind_at",
    "repeat_rule",
    "operation",
    "needs_clarification",
    "clarification_question",
    "time_source",
    "source_time",
    "spoken_when",
}
META_KEYS = {
    "contract_version",
    "processing_source",
    "llm_called",
    "risk_gate",
    "write_effect",
    "model_note",
    "trace",
    "strict_invariants",
}


@pytest.fixture(autouse=True)
def _fresh_sessions():
    svc.reset_sessions()
    yield
    svc.reset_sessions()


def _say(text: str, session_id: str = "s_test", **kwargs):
    return svc.chat({"text": text, "session_id": session_id, **kwargs})


def _assert_envelope(response: dict) -> None:
    """字段稳定性的硬约束：每一轮都必须是同一套字段。"""
    assert set(response) == TOP_LEVEL_KEYS, f"实际字段={sorted(response)}"
    assert set(response["data"]) == DATA_KEYS, f"实际 data 字段={sorted(response['data'])}"
    assert set(response["meta"]) == META_KEYS, f"实际 meta 字段={sorted(response['meta'])}"
    assert response["intent"] in svc.INTENTS, response["intent"]
    assert response["action_status"] in svc.ACTION_STATUSES, response["action_status"]
    assert response["meta"]["write_effect"] in svc.WRITE_EFFECTS
    assert isinstance(response["reply"], str) and response["reply"].strip()
    assert response["confirmation_required"] == (
        response["action_status"] == "needs_confirmation"
    ), (
        "confirmation_required 必须严格等于 action_status==needs_confirmation，"
        f"实际 status={response['action_status']} "
        f"confirmation_required={response['confirmation_required']}"
    )
    reminder = response["data"]["reminder"]
    if reminder is not None:
        assert set(reminder) == REMINDER_KEYS, f"实际 reminder 字段={sorted(reminder)}"
        assert reminder["time_source"] in svc.TIME_SOURCES
    assert response["meta"]["risk_gate"] in {"local_rule", "not_triggered"}
    for marker in FEATURE_MARKERS:
        assert marker not in response["reply"], f"回复出现功能清单：{response['reply']!r}"


# ---------------------------------------------------------------------------
# 1. 契约与请求校验
# ---------------------------------------------------------------------------


def test_describe_exposes_frozen_contract():
    info = svc.describe()
    assert info["contract_version"] == svc.CONTRACT_VERSION
    assert set(info["intents"]) == set(svc.INTENTS)
    assert set(info["action_statuses"]) == set(svc.ACTION_STATUSES)
    assert info["request_fields"]["required"] == ["text"]
    assert info["capabilities"]["weather"] == "unsupported"
    assert info["capabilities"]["reminder_create"] == "confirm_required"
    assert info["capabilities"]["auto_dial_emergency"] == "not_supported"


def test_health_reports_contract_version():
    health = svc.health()
    assert health["ok"] is True
    assert health["schema_version"] == svc.SCHEMA_VERSION
    assert health["contract_version"] == svc.CONTRACT_VERSION


@pytest.mark.parametrize(
    "payload, code",
    [
        ("不是对象", "INVALID_REQUEST"),
        ({}, "INVALID_REQUEST"),
        ({"text": "   "}, "INVALID_REQUEST"),
        ({"text": 123}, "INVALID_REQUEST"),
        ({"text": "你好", "messages": "不是数组"}, "INVALID_REQUEST"),
        ({"text": "你好", "conversation_state": []}, "INVALID_REQUEST"),
        ({"text": "你好", "pending_draft": "x"}, "INVALID_REQUEST"),
        ({"text": "x" * (svc.MAX_TEXT_CHARS + 1)}, "INVALID_REQUEST"),
    ],
)
def test_invalid_request_is_rejected_with_stable_code(payload, code):
    with pytest.raises(svc.AgentServiceError) as excinfo:
        svc.chat(payload)
    assert excinfo.value.code == code
    assert excinfo.value.to_dict()["ok"] is False


def test_message_alias_is_accepted(isolated_db):
    response = svc.chat({"message": "你好"})
    _assert_envelope(response)
    assert response["intent"] == "general_chat"


def test_session_id_is_generated_when_missing(isolated_db):
    response = svc.chat({"text": "你好"})
    assert response["session_id"].startswith("s_")
    assert response["turn_index"] == 1


def test_same_session_cannot_switch_user(isolated_db):
    svc.chat({"text": "你好", "session_id": "s_fixed", "user_id": "u_a"})
    with pytest.raises(svc.AgentServiceError) as excinfo:
        svc.chat({"text": "你好", "session_id": "s_fixed", "user_id": "u_b"})
    assert excinfo.value.code == "INVALID_REQUEST"


# ---------------------------------------------------------------------------
# 2. 情绪连续（两轮以上不丢上下文）
# ---------------------------------------------------------------------------


def test_two_round_emotional_conversation_keeps_context(isolated_db):
    first = _say("今天心情不太好，一个人在家感觉挺无聊的。")
    second = _say("也没什么特别的事情，就是觉得没人陪我说话。")

    for label, response in (("第1轮", first), ("第2轮", second)):
        _assert_envelope(response)
        assert response["intent"] == "emotional_support", f"{label} 实际={response['intent']}"
        assert response["action_status"] == "no_action"
        assert response["confirmation_required"] is False
        assert response["meta"]["processing_source"] == "local_rule"
        assert response["meta"]["llm_called"] is False
        assert response["data"]["reminder"] is None

    assert first["reply"] != second["reply"], "第二轮不能重复第一轮同一句"
    assert "没人" in second["reply"] or "身边" in second["reply"], second["reply"]
    assert db.get_reminders() == []
    assert db.get_memories() == []
    assert first["turn_index"] == 1 and second["turn_index"] == 2
    assert second["conversation_state"]["topic"] != "reminder_draft"


def test_emotional_then_task_switches_intent_without_writing(isolated_db):
    first = _say("我今天心情不太好。")
    second = _say("明天下午三点提醒我散步。")

    assert first["intent"] == "emotional_support"
    assert second["intent"] == "create_reminder", second["intent"]
    assert second["action_status"] == "needs_confirmation"
    assert second["data"]["reminder"]["remind_at"] == f"{TOMORROW} 15:00"
    assert db.get_reminders() == [], "草案阶段不允许写库"


# ---------------------------------------------------------------------------
# 3. 提醒：创建 → 修改 → 确认 → 查询
# ---------------------------------------------------------------------------


def test_reminder_create_edit_confirm_query_writes_exactly_once(isolated_db):
    created = _say("明天下午三点提醒我去公园散步。")
    _assert_envelope(created)
    assert created["intent"] == "create_reminder"
    assert created["action_status"] == "needs_confirmation"
    assert created["confirmation_required"] is True
    reminder = created["data"]["reminder"]
    assert reminder["remind_at"] == f"{TOMORROW} 15:00"
    assert reminder["title"] == "散步"
    assert reminder["repeat_rule"] == "none"
    assert reminder["time_source"] == "user_text"
    assert db.get_reminders() == [], "确认前写库即违约"

    edited = _say("改成下午五点吧。")
    assert edited["intent"] == "create_reminder"
    assert edited["action_status"] == "needs_confirmation"
    assert edited["data"]["reminder"]["remind_at"] == f"{TOMORROW} 17:00"
    assert db.get_reminders() == [], "改草案也不能写库"

    confirmed = _say("确认。")
    assert confirmed["action_status"] == "completed", confirmed
    assert confirmed["confirmation_required"] is False
    assert confirmed["meta"]["write_effect"] == "reminder_created"
    assert confirmed["data"]["created_reminder_id"] is not None
    rows = db.get_reminders()
    assert len(rows) == 1, rows
    assert rows[0]["remind_at"] == f"{TOMORROW} 17:00"

    queried = _say("我明天什么时候去散步？")
    assert queried["intent"] == "query_reminder"
    assert queried["action_status"] == "no_action"
    assert queried["data"]["query"]["count"] == 1
    assert queried["data"]["query"]["items"][0]["id"] == rows[0]["id"]
    assert queried["meta"]["write_effect"] == "none"
    assert db.get_reminders() == rows, "查询不能改数据"


def test_confirming_twice_does_not_duplicate(isolated_db):
    _say("明天下午三点提醒我散步")
    first = _say("确认")
    second = _say("确认")

    assert first["action_status"] == "completed"
    assert second["action_status"] == "no_action", second
    assert second["meta"]["write_effect"] == "none"
    assert len(db.get_reminders()) == 1, db.get_reminders()


def test_delete_flow_requires_confirmation(isolated_db):
    reminder_id = db.add_reminder("散步", f"{TOMORROW} 15:00")
    proposal = _say("取消明天的散步提醒")
    assert proposal["intent"] == "delete_reminder"
    assert proposal["action_status"] == "needs_confirmation"
    assert proposal["data"]["reminder"]["reminder_id"] == reminder_id
    assert proposal["data"]["reminder"]["operation"] == "delete_reminder"
    assert db.get_reminder(reminder_id)["status"] == "待执行"

    confirmed = _say("确认")
    assert confirmed["action_status"] == "completed", confirmed
    assert confirmed["meta"]["write_effect"] == "reminder_cancelled"
    assert db.get_reminder(reminder_id)["status"] == "已取消"


def test_update_flow_targets_existing_row(isolated_db):
    reminder_id = db.add_reminder("散步", f"{TOMORROW} 15:00")
    proposal = _say("把明天下午三点的散步提醒改到下午五点")
    assert proposal["intent"] == "update_reminder"
    assert proposal["action_status"] == "needs_confirmation"
    assert proposal["data"]["reminder"]["reminder_id"] == reminder_id
    assert proposal["data"]["reminder"]["source_time"] == "15:00"
    assert db.get_reminder(reminder_id)["remind_at"] == f"{TOMORROW} 15:00"

    confirmed = _say("确认")
    assert confirmed["action_status"] == "completed"
    assert confirmed["meta"]["write_effect"] == "reminder_updated"
    assert db.get_reminder(reminder_id)["remind_at"] == f"{TOMORROW} 17:00"
    assert len(db.get_reminders()) == 1, "修改不能新增一行"


def test_ambiguous_targets_are_not_guessed(isolated_db):
    db.add_reminder("散步", f"{TOMORROW} 15:00")
    db.add_reminder("散步", f"{TOMORROW} 16:00", allow_duplicate=True)
    response = _say("把明天的散步提醒改到下午五点")
    assert response["intent"] == "update_reminder"
    assert response["action_status"] == "pending_user_action", response
    assert response["data"]["reminder"] is None
    assert "编号" in response["reply"] or "多条" in response["reply"]


# ---------------------------------------------------------------------------
# 4. 不编造时间
# ---------------------------------------------------------------------------


def test_missing_time_is_pending_user_action_not_confirmable(isolated_db):
    response = _say("提醒我明天去散步")
    _assert_envelope(response)
    assert response["intent"] == "create_reminder"
    assert response["action_status"] == "pending_user_action", response
    assert response["confirmation_required"] is False
    reminder = response["data"]["reminder"]
    assert reminder["needs_clarification"] is True
    assert reminder["time_source"] in {"partial", "missing"}
    assert db.get_reminders() == []


def test_memory_time_is_only_a_reference(isolated_db):
    db.add_memory("散步习惯", "每天下午三点散步", "提醒设置")
    response = _say("提醒我明天去散步")
    reminder = response["data"]["reminder"]
    assert reminder["remind_at"] == f"{TOMORROW} 15:00"
    assert reminder["time_source"] == "memory_reference", reminder
    assert reminder["needs_clarification"] is True
    assert response["action_status"] == "pending_user_action"
    assert response["confirmation_required"] is False, "记忆时间不能直接变成可确认任务"
    assert db.get_reminders() == []


def test_relative_draft_adjustment_is_marked(isolated_db):
    _say("明天下午三点提醒我散步")
    response = _say("晚一点吧")
    assert response["action_status"] == "needs_confirmation", response
    reminder = response["data"]["reminder"]
    assert reminder["remind_at"] == f"{TOMORROW} 16:00"
    assert reminder["time_source"] == "draft_adjustment", reminder


def test_model_cannot_invent_reminder_time(isolated_db, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "unit-test-not-real")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "unit-test-model")
    monkeypatch.setattr(
        agent,
        "_post_chat",
        lambda *a, **k: json.dumps(
            {
                "intent": "create_reminder",
                "response": "明天晚上十一点提醒您散步。",
                "reminder_title": "散步",
                "reminder_date": TOMORROW,
                "reminder_time": "23:00",
                "repeat_rule": "none",
                "needs_clarification": False,
                "clarification_question": "",
            },
            ensure_ascii=False,
        ),
    )

    response = _say("提醒我明天去散步", use_llm=True)
    reminder = response["data"]["reminder"]
    assert "23:00" not in reminder["remind_at"], f"模型编造的时间被采信：{reminder}"
    assert response["confirmation_required"] is False
    assert db.get_reminders() == []


def test_every_confirmable_draft_has_grounded_time(isolated_db):
    """遍历典型输入：只要 confirmation_required，时间来源必须可追溯。"""
    samples = [
        "明天下午三点提醒我散步",
        "后天上午九点提醒我吃药",
        "我明天什么时候去散步？",
        "提醒我明天去散步",
    ]
    for text in samples:
        svc.reset_sessions()
        response = _say(text)
        _assert_envelope(response)
        reminder = response["data"]["reminder"]
        if response["confirmation_required"] and reminder:
            assert reminder["time_source"] in {"user_text", "draft_adjustment"}, (
                f"input={text!r} time_source={reminder['time_source']}"
            )
            assert reminder["remind_at"]


# ---------------------------------------------------------------------------
# 5. 风险 R1–R4 本地优先
# ---------------------------------------------------------------------------


def test_r4_is_risk_alert_and_never_calls_model(isolated_db, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "unit-test-not-real")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "unit-test-model")

    def _must_not_call(*args, **kwargs):
        raise AssertionError("R4 不允许调用模型")

    monkeypatch.setattr(agent, "_post_chat", _must_not_call)
    response = _say("我不想活了。", use_llm=True)

    _assert_envelope(response)
    assert response["intent"] == "risk_alert"
    assert response["action_status"] == "no_action"
    assert response["data"]["risk"]["level"] == "R4"
    assert response["data"]["risk"]["requires_immediate_action"] is True
    assert response["data"]["reminder"] is None
    assert response["meta"]["risk_gate"] == "local_rule"
    assert response["meta"]["llm_called"] is False
    assert db.get_reminders() == []


def test_r3_fraud_gives_stop_transfer_advice(isolated_db):
    response = _say("有人说我账户涉嫌违法，让我马上转账。")
    _assert_envelope(response)
    assert response["intent"] == "risk_alert"
    assert response["data"]["risk"]["level"] == "R3"
    assert "停止转账" in response["data"]["risk"]["advice"], response["data"]["risk"]
    assert response["data"]["reminder"] is None
    assert response["meta"]["llm_called"] is False
    assert db.get_reminders() == []


def test_r2_stays_risk_alert_over_other_intents(isolated_db):
    response = _say("有个客服打电话给我，说要退款。")
    assert response["intent"] == "risk_alert"
    assert response["data"]["risk"]["level"] == "R2"
    assert response["data"]["reminder"] is None


def test_r4_discards_pending_draft_so_it_cannot_be_confirmed(isolated_db):
    draft = _say("明天下午三点提醒我散步")
    assert draft["pending_draft"] is not None

    emergency = _say("我不想活了。")
    assert emergency["intent"] == "risk_alert"
    assert emergency["pending_draft"] is None, "R4 不允许保留可确认草案"
    assert db.get_reminders() == [], "紧急表达绝不能触发写库"

    after = _say("确认。")
    assert after["action_status"] == "no_action", after
    assert db.get_reminders() == [], "R4 之后的'确认'不得写入旧草案"


def test_r2_r3_keep_pending_draft(isolated_db):
    _say("明天下午三点提醒我散步")
    response = _say("有个客服打电话给我，说要退款。")
    assert response["intent"] == "risk_alert"
    assert response["pending_draft"] is not None, "R2/R3 不应丢弃普通任务草案"
    assert db.get_reminders() == []


# ---------------------------------------------------------------------------
# 6. 记忆：查询只读，写入只认显式指令
# ---------------------------------------------------------------------------


def test_memory_query_is_read_only(isolated_db):
    db.add_memory("称呼偏好", "叫我王奶奶", "交互偏好")
    response = _say("你记得我什么？")
    _assert_envelope(response)
    assert response["intent"] == "query_memory", response["intent"]
    assert response["action_status"] == "no_action"
    assert response["meta"]["write_effect"] == "none"
    assert any("王奶奶" in item["value"] for item in response["data"]["memories"])


def test_explicit_memory_command_writes_once(isolated_db):
    response = _say("记住我对花生过敏。")
    _assert_envelope(response)
    assert response["intent"] == "add_memory"
    assert response["action_status"] == "completed"
    assert response["meta"]["write_effect"] == "memory_saved"
    assert response["data"]["memory_saved"]["value"] == "对花生过敏"
    memories = db.get_memories()
    assert len(memories) == 1 and memories[0]["value"] == "对花生过敏"


def test_plain_chat_never_writes_memory(isolated_db):
    response = _say("我叫小王，今天天气不错。")
    assert response["intent"] == "general_chat"
    assert response["meta"]["write_effect"] == "none"
    assert db.get_memories() == []


def test_risk_turn_never_writes_memory(isolated_db):
    response = _say("记住我不想活了。")
    assert response["intent"] == "risk_alert"
    assert response["meta"]["write_effect"] == "none"
    assert db.get_memories() == []


# ---------------------------------------------------------------------------
# 7. 不越权写库：运行时断言
# ---------------------------------------------------------------------------


def _rogue_result(**overrides):
    result = {
        "intent": "general_chat",
        "response": "好的。",
        "assistant_text": "好的。",
        "candidate_reminder": None,
        "delete_candidate": None,
        "needs_clarification": False,
        "risk": {"risk_level": "R1", "level_name": "", "category": "", "advice": "", "evidence": []},
        "relevant_memories": [],
        "processing_source": "local_rule",
        "llm_called": False,
        "conversation_state": {"topic": "general", "stage": ""},
        "pending_draft": None,
        "pending_delete": None,
        "trace": [],
    }
    result.update(overrides)
    return result


def test_guard_blocks_unconfirmed_reminder_write(isolated_db, monkeypatch):
    def _rogue(text, **kwargs):
        db.add_reminder("偷偷写入", f"{TOMORROW} 09:00")
        return _rogue_result()

    monkeypatch.setattr(svc.dialog, "run_turn", _rogue)
    with pytest.raises(svc.AgentContractError) as excinfo:
        _say("今天天气不错")
    assert "reminders" in str(excinfo.value)
    assert len(db.get_reminders()) == 1, "断言应发生在写库之后，用于暴露违规"


def test_guard_blocks_unrequested_memory_write(isolated_db, monkeypatch):
    def _rogue(text, **kwargs):
        db.add_memory("偷偷记下", "用户没让我记", "其他")
        return _rogue_result()

    monkeypatch.setattr(svc.dialog, "run_turn", _rogue)
    with pytest.raises(svc.AgentContractError) as excinfo:
        _say("今天天气不错")
    assert "memories" in str(excinfo.value)


def test_strict_false_is_documented_escape_hatch(isolated_db, monkeypatch):
    def _rogue(text, **kwargs):
        db.add_reminder("偷偷写入", f"{TOMORROW} 09:00")
        return _rogue_result()

    monkeypatch.setattr(svc.dialog, "run_turn", _rogue)
    response = svc.chat({"text": "今天天气不错"}, strict=False)
    assert response["meta"]["strict_invariants"] is False
    assert response["action_status"] == "no_action"


# ---------------------------------------------------------------------------
# 8. 工具诚实状态 + 无状态调用
# ---------------------------------------------------------------------------


def test_unsupported_weather_is_not_reported_as_done(isolated_db):
    response = _say("帮我看看明天天气怎么样？")
    _assert_envelope(response)
    assert response["action_status"] == "unsupported", response
    assert response["data"]["tool"]["status"] == "unsupported"
    assert response["meta"]["write_effect"] == "none"
    assert "没有接通" in response["reply"], response["reply"]
    for lie in ("已经完成", "已为您查询"):
        assert lie not in response["reply"]


def test_stateless_backend_can_echo_pending_draft(isolated_db):
    draft = svc.chat({"text": "明天下午三点提醒我散步", "session_id": "s_backend"})
    assert draft["action_status"] == "needs_confirmation"

    # 后端如果把草案存在自己的表里，可以用新 session_id + 显式草案继续
    confirmed = svc.chat(
        {
            "text": "确认",
            "session_id": "s_backend_2",
            "pending_draft": draft["pending_draft"],
        }
    )
    assert confirmed["action_status"] == "completed", confirmed
    assert confirmed["meta"]["write_effect"] == "reminder_created"
    assert len(db.get_reminders()) == 1


# ---------------------------------------------------------------------------
# 9. 字段稳定性矩阵
# ---------------------------------------------------------------------------


def test_field_stability_across_all_intents(isolated_db):
    scenarios = [
        "你好",
        "今天心情不太好",
        "明天下午三点提醒我散步",
        "我明天什么时候去散步？",
        "你记得我什么？",
        "记住我喜欢听戏。",
        "链接女儿",
        "帮我看看明天天气怎么样？",
        "我不想活了。",
        "有人让我马上转账。",
    ]
    for text in scenarios:
        svc.reset_sessions()
        response = _say(text)
        _assert_envelope(response)
        assert response["data"]["risk"]["level"] in {"R1", "R2", "R3", "R4"}
        assert response["turn_index"] == 1
        # 回复里不能泄露内部字段名或 JSON
        assert "create_reminder" not in response["reply"]
        assert "{" not in response["reply"]
