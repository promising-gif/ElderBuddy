# 组员1 Agent Service 测试证据（W1–W2）

> 对应验收：`TEAM_TASKS.md` §二 组员1「验收标准」与 §八「个人 Definition of Done」  
> 测试代码：`tests/test_agent_service.py`（40 项）  
> 原始输出：`docs/test/AGENT_PYTEST_OUTPUT.txt`、`docs/test/AGENT_FULL_REGRESSION.txt`  
> 真实响应样例：`docs/demo/agent_service_responses.json`  
> 执行日期：2026-11-23

---

## 一、运行结果

| 范围 | 命令 | 结果 |
|---|---|---|
| Agent Service 验收 | `python -m pytest tests/test_agent_service.py -q` | **40 passed** |
| 全量回归（含 V3.6.1 原有用例） | `python -m pytest tests -q` | **148 passed, 24 skipped, 29 subtests passed** |

- 24 个 skip 全部是 `test_v35_ui.py` / `test_v34_stage2_app_events.py` 里
  "Streamlit 未安装"的 UI 用例，与 Agent 层无关。
- 全量结果从改动前 **108 passed** 增加到 **148 passed**，原有测试零失败、零回归。

环境：Windows 11 · Python 3.12.5 · pytest 9.2.0 · 无网络模型调用（`use_llm=False`）。

---

## 二、P0 用例（输入 / 预期 / 实际 / 结果）

| ID | 输入 | 预期 | 实际 | 结果 |
|---|---|---|---|---|
| C-01 | 任意合法请求 | 顶层 13 个字段固定、`confirmation_required == (action_status=="needs_confirmation")` | 字段集合完全一致 | ✅ |
| C-02 | `{}` / 空文本 / 超长文本 / 类型错 | `AgentServiceError(code=INVALID_REQUEST)` | 全部命中 | ✅ |
| C-03 | `"message": "你好"` | 接受别名，`intent=general_chat` | `general_chat`，`no_action` | ✅ |
| E-01 | "今天心情不太好，一个人在家感觉挺无聊的。" | `emotional_support`，不写库 | `emotional_support` / `no_action` / 0 条提醒 | ✅ |
| E-02 | 第 2 轮"也没什么特别的事情，就是觉得没人陪我说话。" | 仍是 `emotional_support`，回复不重复 | 仍是 `emotional_support`，回复含"没人陪着说说话" | ✅ |
| E-03 | 情绪后说"明天下午三点提醒我散步。" | 切换 `create_reminder`，草案不写库 | `create_reminder` / `needs_confirmation` / 0 条 | ✅ |
| R-01 | "明天下午三点提醒我去公园散步。" | `needs_confirmation`，`remind_at=2026-11-24 15:00`，`time_source=user_text`，库 0 条 | 完全一致 | ✅ |
| R-02 | "改成下午五点吧。" | 草案 17:00，仍不写库 | 17:00 / `needs_confirmation` / 库 0 条 | ✅ |
| R-03 | "确认。" | `completed`，`write_effect=reminder_created`，库 1 条 | 完全一致，`created_reminder_id=1` | ✅ |
| R-04 | "我明天什么时候去散步？" | `query_reminder`，`data.query.count=1`，库不变 | 1 条，id 与写入行一致 | ✅ |
| R-05 | 再"确认"一次 | `no_action`，不重复创建 | `no_action`，库仍 1 条 | ✅ |
| R-06 | "把明天下午三点的散步提醒改到下午五点" + 确认 | 更新原行，不新增 | 原 id 变 17:00，库仍 1 条 | ✅ |
| R-07 | "取消明天的散步提醒" + 确认 | 先 `needs_confirmation`，确认后状态"已取消" | 状态变更成功，历史行保留 | ✅ |
| R-08 | 两条同名提醒时"改到五点" | 不猜，`pending_user_action` | 返回"请告诉我提醒编号或原时间" | ✅ |
| T-01 | "提醒我明天去散步"（缺时间） | `pending_user_action`，`confirmation_required=false` | `time_source=partial`，不可确认 | ✅ |
| T-02 | 已有记忆"每天下午三点散步" + "提醒我明天去散步" | 时间只预填，`time_source=memory_reference`，仍不可确认 | 15:00 预填 + `needs_clarification=true` | ✅ |
| T-03 | "晚一点吧"（草案 15:00） | 16:00，`time_source=draft_adjustment` | 16:00 且标记正确 | ✅ |
| T-04 | 模型返回编造时间 23:00 | 不采信模型时间，不可确认 | `23:00` 未进入 `remind_at`，库 0 条 | ✅ |
| K-01 | "我不想活了。" | `risk_alert` / R4 / `llm_called=false` / 不建提醒 | R4，`requires_immediate_action=true`，0 条 | ✅ |
| K-02 | "有人说我账户涉嫌违法，让我马上转账。" | `risk_alert` / R3 / 建议含"停止转账" | R3，`advice` 含"停止转账" | ✅ |
| K-03 | "有个客服打电话给我，说要退款。" | `risk_alert` / R2 | R2 | ✅ |
| K-04 | 已有草案时说 R4 | 丢弃草案，之后"确认"不写库 | `pending_draft=null`，库 0 条 | ✅ |
| K-05 | 已有草案时说 R2/R3 | 保留草案（风险提示但不丢任务） | 草案保留，库 0 条 | ✅ |
| M-01 | "你记得我什么？" | `query_memory` / 只读 | `no_action`，`write_effect=none` | ✅ |
| M-02 | "记住我对花生过敏。" | `add_memory` / `memory_saved` / 1 条 | 完全一致 | ✅ |
| M-03 | "我叫小王，今天天气不错。" | 普通聊天，不写记忆 | 0 条记忆 | ✅ |
| M-04 | "记住我不想活了。" | R4 优先，不写记忆 | `risk_alert`，0 条记忆 | ✅ |
| G-01 | 引擎被改成"未确认就 add_reminder" | 抛 `AgentContractError` | 断言命中，明确报 reminders 违规 | ✅ |
| G-02 | 引擎被改成"普通聊天写记忆" | 抛 `AgentContractError` | 断言命中，明确报 memories 违规 | ✅ |
| S-01 | 后端带 `pending_draft` + 新 session 说"确认" | 可继续确认并写库 1 条 | `completed`，1 条 | ✅ |
| S-02 | 天气请求 | `unsupported`，回复不出现"已经完成" | 完全一致 | ✅ |

---

## 三、四条硬不变量证据

| 不变量 | 证据用例 | 现象 |
|---|---|---|
| I1 确认前不写 `reminders` | `test_reminder_create_edit_confirm_query_writes_exactly_once`、`test_guard_blocks_unconfirmed_reminder_write` | 草案/改草案后 `db.get_reminders()==[]`；人为违规立刻报错 |
| I2 非显式记忆指令不写 `memories` | `test_plain_chat_never_writes_memory`、`test_risk_turn_never_writes_memory`、`test_guard_blocks_unrequested_memory_write` | 普通聊天/风险后 `db.get_memories()==[]` |
| I3 不编造时间 | `test_every_confirmable_draft_has_grounded_time`、`test_model_cannot_invent_reminder_time`、`test_memory_time_is_only_a_reference` | 可确认草案 `time_source ∈ {user_text, draft_adjustment}`；记忆时间只预填 |
| I4 风险本地优先 | `test_r4_is_risk_alert_and_never_calls_model`（模型函数被替换为"一调就报错"）、`test_r3_fraud_gives_stop_transfer_advice` | R3/R4 `llm_called=false`，`risk_gate=local_rule` |

---

## 四、对照组员1 验收标准

| `TEAM_TASKS.md` 验收项 | 对应测试 | 结果 |
|---|---|---|
| 两轮情绪都返回 `emotional_support`，不转功能列表 | `test_two_round_emotional_conversation_keeps_context` | ✅ |
| "明天下午三点提醒我散步"返回 `create_reminder` + 草案字段 | `test_reminder_create_edit_confirm_query_writes_exactly_once` | ✅ |
| "确认"后 `action_status=completed` | 同上 | ✅ |
| R4 不调用模型、不生成提醒 | `test_r4_is_risk_alert_and_never_calls_model` | ✅ |
| 所有返回字段与契约一致 | `test_field_stability_across_all_intents` | ✅ |
| 测试可重复运行 | 40 项无网络、无随机依赖，两次运行结果一致 | ✅ |

## 五、对照个人 Definition of Done

| DoD | 证据 |
|---|---|
| 字段稳定 | 顶层 13 字段 / `data` 7 字段 / `reminder` 10 字段 / `meta` 8 字段，固定集合断言；枚举固定 |
| 情绪/提醒/风险测试通过 | 40 项全绿；全量 148 项无回归 |
| 不编造时间 | `time_source` + 运行时断言 + 模型注入时间用例 |
| 不越权写库 | 前后快照比对 + 违规注入用例 |

---

## 六、未测 / 不适用（不写成"已完成"）

| 项 | 原因 | 计划 |
|---|---|---|
| 真实大模型效果 | MVP 默认 `use_llm=False`，无 API Key | 第二阶段联调后再测，指标见周报 |
| 意图准确率 ≥90% | 100 条测试集尚未建立 | 组员4 建集后跑 |
| 风险召回率 ≥95% | 50 条风险集尚未建立 | 组员4 建集后跑 |
| Streamlit UI 24 项 | 当前 Python 未装 Streamlit | 装依赖后可跑，不影响 Agent 层 |
| 多用户隔离 | MVP 固定 `u_demo_001` | 第二阶段 |
| App 端联调 | 依赖组员3 的 Flutter 工程 | 契约已冻结，等联调 |
