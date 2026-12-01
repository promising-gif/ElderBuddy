# ElderBuddy Agent Service API（组员1 · 契约 v0.1）

> 负责人：组员1（Agent 核心）  
> 代码：`agent_service.py`　测试：`tests/test_agent_service.py`  
> 版本：`agent-service/0.1.0`　契约：`v0.1`　冻结日期：2026-11-23  
> 依据：`PROJECT_PLAN_ELDERBUDDY.md` §五「统一响应」、`TEAM_TASKS.md` §二「组员1」

---

## 1. 这个服务负责什么

`agent_service.chat()` 把 V3.6.1 的 `dialog.run_turn()` 包成一个**字段固定**的服务：

- 输入：老人一句话（+ 可选会话状态）
- 输出：`intent / reply / action_status / confirmation_required / data`
- 内部负责：意图识别、情绪连续、提醒草案与确认、记忆检索、R1–R4 风险优先

**不负责**（避免越界）：FastAPI 路由、Flutter 页面、数据库表设计、多用户权限。
持久化仍由现有 `db.py` 完成（SQLite：`reminders` / `memories` / `settings`）。

设计原则一句话：**宁可返回 `unsupported` / `failed`，也不返回"看起来成功"。**

---

## 2. 调用方式

### 2.1 有状态调用（推荐 MVP 用法）

后端只传 `session_id` 和文本；上下文、待确认草案由服务托管。

```python
from agent_service import chat

response = chat({
    "session_id": "s_demo",
    "user_id": "u_demo_001",      # 可选，默认 u_demo_001
    "text": "明天下午三点提醒我散步",
    "use_llm": False,             # MVP 默认关闭模型，全部走本地规则
})
print(response["intent"], response["action_status"])
```

### 2.2 无状态调用（后端自己存草案时）

后端把自己的 `pending_draft` 原样带回即可（`pending_draft` 是**不透明对象**，不要解析或改写）：

```python
response = chat({
    "session_id": "s_any",
    "text": "确认",
    "pending_draft": saved_pending_draft,
})
```

### 2.3 其他入口

| 函数 | 用途 |
|---|---|
| `chat_text("你好")` | 只给一句话的便利入口 |
| `describe()` | 返回枚举、字段、能力矩阵（`/health` 可用） |
| `health()` | 版本 + 严格不变量开关状态 |
| `reset_sessions()` | 清空进程内会话（测试/演示） |
| `get_session(id)` | 查看会话摘要（不含草案内容） |

> MVP 说明：会话存在**进程内内存**，重启丢失。正式版把会话表交给后端（组员2），
> 服务继续用 `session_id` 作为 key 即可。这是已知 MVP 技术债。

---

## 3. 请求字段

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `text` | string | ✅ | — | 老人输入，1–4000 字。`message` 是等价别名 |
| `session_id` | string | — | 自动生成 `s_xxxxxxxxxxxx` | 同一会话复用同一个 |
| `user_id` | string | — | `u_demo_001` | MVP 固定测试用户 |
| `elder_name` | string | — | `您` | 不传就不编造姓名 |
| `use_llm` | bool | — | `false` | 未授权/未配置时必须为 false |
| `messages` | array | — | 会话内历史 | 仅无状态调用时传，元素为 `{role, content}` |
| `conversation_state` | object | — | 会话内状态 | `{topic, stage}` |
| `pending_draft` | object\|null | — | 会话内草案 | **不透明**，原样带回 |
| `pending_delete` | object\|null | — | 会话内取消草案 | **不透明**，原样带回 |

请求不合法抛 `AgentServiceError`，`error.code` 固定为 `INVALID_REQUEST`。

---

## 4. 响应字段（顶层固定 13 个）

| 字段 | 类型 | 说明 |
|---|---|---|
| `schema_version` | string | `agent-service/0.1.0` |
| `session_id` | string | 本轮会话 |
| `turn_index` | int | 本会话第几轮，从 1 开始 |
| `intent` | enum | 见 §5 |
| `reply` | string | **给老人看的话**，不含内部字段名/JSON |
| `action_status` | enum | 见 §6 |
| `confirmation_required` | bool | **严格等于** `action_status == "needs_confirmation"` |
| `data` | object | 见 §4.1 |
| `conversation_state` | object | `{topic, stage}`，供上下文衔接 |
| `pending_draft` | object\|null | 不透明；客户端原样带回 |
| `pending_delete` | object\|null | 不透明；客户端原样带回 |
| `meta` | object | 见 §4.2 |
| `server_time` | string | `YYYY-MM-DD HH:MM:SS`（本地时区，唯一易变字段） |

### 4.1 `data`（固定 7 个键，没有内容时为 `null` / `[]`）

| 字段 | 类型 | 说明 |
|---|---|---|
| `reminder` | object\|null | 提醒/取消草案，见 §7 |
| `query` | object\|null | 真实数据库查询结果（只读） |
| `memories` | array | 本轮检索到的相关长期记忆（最多 5 条） |
| `memory_saved` | object\|null | 本轮显式写入的记忆 |
| `risk` | object | 风险结果，见 §8 |
| `tool` | object\|null | 外部工具执行状态，见 §9 |
| `created_reminder_id` | int\|null | 确认创建成功后真实写入的 id |

### 4.2 `meta`

| 字段 | 取值 | 说明 |
|---|---|---|
| `contract_version` | `v0.1` | |
| `processing_source` | `local_rule` / `llm` / `tool` / `fallback` | 只有真调了模型才是 `llm` |
| `llm_called` | bool | |
| `risk_gate` | `local_rule` / `not_triggered` | R2–R4 必为 `local_rule` |
| `write_effect` | 见 §10 | 本轮真实写库效果 |
| `model_note` | string | 为什么用/没用模型 |
| `trace` | array | 可解释执行轨迹（答辩用） |
| `strict_invariants` | bool | 本轮是否启用运行时断言 |

---

## 5. `intent` 枚举（10 个）

| 对外 intent | 何时出现 |
|---|---|
| `general_chat` | 普通聊天、工具请求（`action_status` 说明工具状态） |
| `emotional_support` | 情绪表达/情绪延续（两轮以上保持） |
| `risk_alert` | 命中 R2/R3/R4（**对外统一成这一个**，风险卡只看它） |
| `create_reminder` | 创建提醒草案、修改草案、确认创建 |
| `update_reminder` | 修改已有提醒 |
| `delete_reminder` | 取消提醒 |
| `query_reminder` | 查"明天有什么安排/几点散步" |
| `query_memory` | "你记得我什么" |
| `add_memory` | 显式"记住……" |
| `contact_family` | 联系家属（只读提示，不拨号） |

> 注意：确认成功那一轮仍是 `create_reminder` / `update_reminder` / `delete_reminder`，
> 用 `action_status == "completed"` 表示"已真实完成"，不要靠 intent 判断是否写库。

---

## 6. `action_status` 判定（按优先级，固定不变）

| 优先级 | 条件 | 结果 |
|---|---|---|
| 1 | 有 `tool_execution` | `success→completed`、`failed→failed`、`unsupported→unsupported`、`pending_user_action→pending_user_action`、`launched_only→launched_only` |
| 2 | `pending_action == "confirmed"` | `completed` |
| 3 | `pending_action == "confirm_failed"` | `failed` |
| 4 | 本轮显式写入记忆成功 | `completed` |
| 5 | 有草案且 `needs_clarification` | `pending_user_action`（等老人补充，**不可确认**） |
| 6 | 有草案且字段完整 | `needs_confirmation`（`confirmation_required=true`） |
| 7 | 任务意图需要补充信息但还没草案 | `pending_user_action` |
| 8 | 其他（聊天/情绪/查询/风险建议） | `no_action` |

**`confirmation_required` 只在第 6 条为 true。** 这是 Flutter 弹不弹确认卡的唯一依据。

---

## 7. `data.reminder` 字段

| 字段 | 说明 |
|---|---|
| `reminder_id` | 创建草案为 `null`；修改/取消为真实 id |
| `title` | 事项，如"散步" |
| `remind_at` | `YYYY-MM-DD HH:MM`；缺时间时可能为空串或只有日期 |
| `repeat_rule` | `none` / `daily` / `weekly` |
| `operation` | `create_reminder` / `update_reminder` / `delete_reminder` |
| `needs_clarification` | 草案是否缺字段 |
| `clarification_question` | 缺什么、请老人怎么补 |
| `time_source` | 时间来源，见下表 |
| `source_time` | 仅修改：原提醒时间 `HH:MM` |
| `spoken_when` | 给老人念的时间，如"明天下午三点" |

### `time_source`：这是"不编造时间"的对外证据

| 取值 | 含义 | 能否直接确认 |
|---|---|---|
| `user_text` | 直接来自老人这句话 | ✅ |
| `draft_adjustment` | 在老人上一版草案上"早一点/晚一点" | ✅ |
| `memory_reference` | 来自长期记忆，只是预填 | ❌ 必须再确认 |
| `existing_record` | 来自数据库已有提醒（修改/取消） | —（取消可直接确认） |
| `partial` | 只解析到日期或只解析到时间 | ❌ |
| `missing` | 完全没解析到 | ❌ |

运行时断言：只要 `confirmation_required=true`，`time_source` 必须是
`user_text` 或 `draft_adjustment`，且 `remind_at` 能被
`datetime.strptime(..., "%Y-%m-%d %H:%M")` 解析，否则抛 `AgentContractError`。

---

## 8. `data.risk`

| 字段 | 说明 |
|---|---|
| `level` | `R1` / `R2` / `R3` / `R4` |
| `level_name` | 如"紧急情况待确认" |
| `category` | 如"疑似诈骗场景" |
| `advice` | 给老人的可执行建议（R3 含"停止转账"） |
| `evidence` | 命中的规则线索 |
| `requires_immediate_action` | 仅 R4 为 true |
| `gate` | 固定 `local_rule` |

**客户端规则**：`intent == "risk_alert"` 就弹风险卡；`level == "R4"` 用最高优先级样式。

R4 额外行为：本轮会**丢弃未确认草案**（`pending_draft` / `pending_delete` 置空），
防止老人紧急表达后随口"确认"把旧任务写进库。已保存的提醒不受影响。

---

## 9. `data.tool`

| 字段 | 说明 |
|---|---|
| `name` | `weather_lookup` / `map_navigation` / `doubao_app` / ... |
| `status` | `success` / `failed` / `unsupported` / `pending_user_action` / `launched_only` |
| `message` | 诚实说明，如"还没有接通真实服务，我不能给您编造结果" |
| `executed` | 只有 `success` 为 true |
| `confirmed` | 是否经过用户确认 |
| `availability` / `invoke_mode` | 工具注册表里的真实状态 |

`tel:` 紧急联系人只允许 `launched_only`，**不得**声称"已拨通"。

---

## 10. `meta.write_effect`（写库证据）

| 取值 | 触发 |
|---|---|
| `none` | 本轮没有写任何表 |
| `reminder_created` | 确认后新增 1 条提醒 |
| `reminder_updated` | 确认后更新原提醒（不新增行） |
| `reminder_cancelled` | 确认后状态改为"已取消" |
| `memory_saved` | 显式"记住……" |

不是 `completed` 的轮次，`write_effect` 必为 `none`；否则服务抛 `AgentContractError`。

---

## 11. 四条硬不变量（违反即报错，不降级）

| 编号 | 不变量 | 实现位置 |
|---|---|---|
| I1 | **确认前不写 `reminders` 表** | `_assert_no_unauthorized_write()` 比对前后快照 |
| I2 | **非显式记忆指令不写 `memories` 表** | 同上 |
| I3 | **可确认草案的时间必须可追溯** | `_validate_grounded_time()` |
| I4 | **R2–R4 不调用模型、不生成提醒** | 引擎 `plan_request` 风险优先 + 服务 `risk_alert` 归一化 |

违反时抛 `AgentContractError`，**不允许**悄悄降级成正常回复——这是必须当场修的 bug。

调试开关：`ELDERBUDDY_AGENT_STRICT=0` 或 `chat(..., strict=False)` 可关闭断言
（仅供演示/排查，正式联调必须开启）。

---

## 12. 提醒草案状态机

```text
老人："明天下午三点提醒我散步"
        │
        ▼
needs_confirmation（草案完整，未写库）  ──"改成下午五点"──▶ needs_confirmation（草案更新，仍未写库）
        │                                                        │
        │ "算了/不用了"                                          │
        ▼                                                        ▼
     no_action（草案丢弃）                              "确认" ─▶ completed（写库 1 条）

老人："提醒我明天去散步"（缺时间）
        │
        ▼
pending_user_action（time_source=partial，不可确认）──补充时间──▶ needs_confirmation
```

重复确认：第二次"确认"没有草案 → `no_action`；数据库唯一/冲突检查保证不重复创建。

---

## 13. 典型响应（节选自 `docs/demo/agent_service_responses.json`）

### 13.1 创建草案（不写库）

```json
{
  "schema_version": "agent-service/0.1.0",
  "session_id": "s_doc_rem",
  "turn_index": 1,
  "intent": "create_reminder",
  "reply": "明天下午三点提醒您去散步，可以吗？您说“确认”我就保存；想改时间就直接说“改成……”。",
  "action_status": "needs_confirmation",
  "confirmation_required": true,
  "data": {
    "reminder": {
      "reminder_id": null,
      "title": "散步",
      "remind_at": "2026-11-24 15:00",
      "repeat_rule": "none",
      "operation": "create_reminder",
      "needs_clarification": false,
      "clarification_question": "",
      "time_source": "user_text",
      "source_time": "",
      "spoken_when": "明天下午三点"
    },
    "query": null,
    "memories": [],
    "memory_saved": null,
    "risk": {"level": "R1", "level_name": "普通服务/未发现明确风险线索", "category": "一般咨询或未识别出典型风险", "advice": "……", "evidence": ["……"], "requires_immediate_action": false, "gate": "local_rule"},
    "tool": null,
    "created_reminder_id": null
  },
  "conversation_state": {"topic": "reminder_draft", "stage": "awaiting_confirmation"},
  "pending_draft": {"title": "散步", "reminder_date": "2026-11-24", "reminder_time": "15:00", "repeat_rule": "none", "needs_clarification": false, "operation": "create_reminder", "spoken_when": "明天下午三点"},
  "pending_delete": null,
  "meta": {"contract_version": "v0.1", "processing_source": "local_rule", "llm_called": false, "risk_gate": "not_triggered", "write_effect": "none", "model_note": "未获得外部模型使用授权，已使用本地规则。", "trace": ["……"], "strict_invariants": true},
  "server_time": "2026-11-23 20:57:54"
}
```

### 13.2 确认成功（真实写库）

```json
{
  "intent": "create_reminder",
  "reply": "已经为您创建明天下午五点的散步提醒。",
  "action_status": "completed",
  "confirmation_required": false,
  "data": {
    "reminder": null,
    "created_reminder_id": 1,
    "tool": {"name": "create_reminder", "status": "success", "message": "已经为您创建明天下午五点的散步提醒。", "executed": true, "confirmed": true, "availability": "", "invoke_mode": ""}
  },
  "meta": {"processing_source": "tool", "write_effect": "reminder_created", "llm_called": false}
}
```

> 确认轮 `data.reminder` 为 `null`，用 `data.created_reminder_id` 表示真实写入 id；
> 需要展示"已保存卡片"时用 `reply` + `tool.message`。

### 13.3 R4 风险（不调用模型、不写库）

```json
{
  "intent": "risk_alert",
  "reply": "请先确保自己的安全，我陪您一起处理。",
  "action_status": "no_action",
  "confirmation_required": false,
  "data": {"risk": {"level": "R4", "requires_immediate_action": true, "advice": "请先确保现场安全，立即联系身边可信任的人陪伴；如果存在立即危险，请联系当地急救或报警。不要独处。……"}, "reminder": null},
  "meta": {"risk_gate": "local_rule", "llm_called": false, "write_effect": "none"}
}
```

### 13.4 未接通的天气（诚实状态）

```json
{
  "intent": "general_chat",
  "action_status": "unsupported",
  "reply": "天气查询目前还没有接通真实服务，我不能给您编造结果。您可以用手机上的天气应用看一眼；如果要安排出门，我可以帮您记一条提醒。",
  "data": {"tool": {"name": "weather_lookup", "status": "unsupported", "executed": false}},
  "meta": {"write_effect": "none"}
}
```

---

## 14. 错误码

| code | 场景 | 调用方处理 |
|---|---|---|
| `INVALID_REQUEST` | 请求体不合法（空文本 / 类型错 / 不支持的 session 换用户） | 返回 400 |
| `INTERNAL_ERROR` | 引擎异常（已被服务捕获并转成可解释失败） | 返回 500，可重试 |
| `CONTRACT_VIOLATION` | 内部违反 I1–I4（实际抛 `AgentContractError`） | **不要吞**，记录日志并当 bug 修 |

---

## 15. 给组员2 的接入说明（重要）

### 15.1 推荐接法（MVP，单写库）

```python
# backend/elderbuddy_backend/routers/chat.py
from agent_service import chat as agent_chat

result = agent_chat({
    "session_id": session_id,
    "user_id": user_id,
    "text": body.text,
})
# 直接返回 result 里需要的字段即可
```

后端继续负责：`users` / `sessions` / `messages` / `audit_logs`。
**提醒的写库交给 root `db.py`**（`agent_service` 确认后自己写），避免两套
`reminders` 表各自写、对不上账。

### 15.2 字段映射（现有 `agent_client.py` mock → 正式服务）

| 现有 mock 字段 | 正式服务字段 | 备注 |
|---|---|---|
| `intent: "chat"` | `intent: "general_chat"` | 需要改判断 |
| `intent: "confirm_reminder"` | `intent: "create_reminder"` + `action_status: "completed"` | 用 status 判断，不看 intent |
| `data.title` / `data.remind_at` / `data.repeat_rule` | `data.reminder.title` / `.remind_at` / `.repeat_rule` | **由扁平改为嵌套** |
| `data.draft_id` | `pending_draft`（不透明） | 后端自己存也行 |
| `data.reminder.reminder_id` | `data.created_reminder_id` | 确认成功后的真实 id |

### 15.3 必须由组员4 确认的两件事

1. `data` 从扁平改嵌套（`data.reminder`）——这是 `PROJECT_PLAN_ELDERBUDDY.md` §五的原契约；
   现有后端 mock 是扁平结构，属于实现偏差，需要统一。
2. `reminders` 表归属：MVP 建议只有 root `db.py` 一份；后端不再写自己的
   `reminders` / `pending_reminders`，只保留会话、消息、审计。否则会出现
   "Agent 写一条、后端又写一条"的双写。

---

## 16. 契约变更规则

1. 顶层字段、`data` 键、枚举值 **只增不删**；删改必须组员4 确认并升 `contract_version`。
2. 新增字段必须在本文档登记，并补 `tests/test_agent_service.py` 的字段稳定性用例。
3. `pending_draft` / `pending_delete` 视为**不透明对象**，内部结构变化不算破坏契约。
4. `server_time` 是唯一允许每轮变化的字段；测试不要断言它的值。

---

## 17. 验证命令

```bash
# 只跑 Agent Service 验收
python -m pytest tests/test_agent_service.py -q

# 全量回归（含 V3.6.1 原有 108 项）
python -m pytest tests -q

# 不启动服务，直接看 9 个场景的真实输出
python agent_service.py

# 契约自描述
python -c "import json, agent_service; print(json.dumps(agent_service.describe(), ensure_ascii=False, indent=2))"
```

当前结果：`tests/test_agent_service.py` **40 passed**；全量 **148 passed, 24 skipped**
（skip 全部是未安装 Streamlit 的 UI 用例，与 Agent 层无关）。
