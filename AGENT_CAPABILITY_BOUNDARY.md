# Agent 能力边界说明（组员1 · 一页版）

> 用途：联调对齐、答辩口径、防止"说了但没做"。
> 代码：`agent_service.py`　契约：`AGENT_API.md`　测试：`tests/test_agent_service.py`

---

## 一、能做什么（已实现，有测试）

| 能力 | 表现 | 证据 |
|---|---|---|
| 情绪连续陪伴 | 两轮以上情绪表达都走 `emotional_support`，不转功能列表、不建任务 | `test_two_round_emotional_conversation_keeps_context` |
| 从"说出来"到"做下去" | "提醒我……" → 草案 → 老人确认 → 真实写库 → 可查询 | `test_reminder_create_edit_confirm_query_writes_exactly_once` |
| 改时间/取消 | 草案上"改成五点"、取消提案都只生成草案，确认后才动库 | `test_update_flow_targets_existing_row`、`test_delete_flow_requires_confirmation` |
| 防重复 | 重复确认不新增；唯一/冲突检查兜底 | `test_confirming_twice_does_not_duplicate` |
| 记忆查询 | "你记得我什么" 只读检索，可列出已保存记忆 | `test_memory_query_is_read_only` |
| 记忆写入 | 只认显式"记住……"，普通聊天/情绪/风险绝不写 | `test_explicit_memory_command_writes_once`、`test_plain_chat_never_writes_memory` |
| R1–R4 风险 | 本地规则优先；R3 给"停止转账"，R4 给安全建议；不调模型、不建提醒 | `test_r3_fraud_gives_stop_transfer_advice`、`test_r4_is_risk_alert_and_never_calls_model` |
| 诚实工具状态 | 天气未接通 → `unsupported`；不编造气温 | `test_unsupported_weather_is_not_reported_as_done` |
| 不编造时间 | 可确认草案的 `time_source` 必须是 `user_text`/`draft_adjustment` | `test_every_confirmable_draft_has_grounded_time`、`test_model_cannot_invent_reminder_time` |
| 不越权写库 | 确认前 `reminders` 不变；非显式记忆不写 `memories` | `test_guard_blocks_unconfirmed_reminder_write`、`test_guard_blocks_unrequested_memory_write` |

**统一对外契约**：`intent / reply / action_status / confirmation_required / data`，
共 10 个意图、7 种执行状态，字段固定（见 `AGENT_API.md` §4–§6）。

---

## 二、不能做什么（明确不做，不装做得到）

| 不能做 | 现在的行为 | 为什么 | 后续 |
|---|---|---|---|
| 实时天气/地图/新闻 | 返回 `unsupported` + 替代建议 | 没有真实接口，编造比不回答更危险 | 第二阶段接真实天气工具 |
| 打电话/发消息给家属 | `contact_family` 只查看联系人设置，不拨号 | 涉及真实通信与授权 | 第二阶段：`tel:` 跳转标 `launched_only` |
| 自动拨打 120 / 自动报警 | 只给建议，明确说"不会自动联系任何人" | 急救责任边界 | 不做，只做提示与家属联动 |
| 跌倒/燃气/水浸检测 | 不做 | 依赖硬件与安装服务 | 与硬件厂商/社区合作 |
| 医疗诊断/心理诊断 | 情绪陪伴但不诊断、不替代专业服务 | 合规与安全 | 第二阶段转介资源 |
| 替老人决定时间 | 缺时间就 `pending_user_action`，不猜 | 猜错会误事 | 保持 |
| 后台偷偷记忆 | 只有显式"记住……"才写 | 隐私与老人控制权 | 第二阶段逐条授权 |
| 多用户登录/权限 | MVP 固定 `u_demo_001` | 时间不够 | 第二阶段 |
| 跨机构档案互通 | 不做 | 需要行业标准与机构接口 | 第三阶段 |

---

## 三、四条硬不变量（违反会直接报错）

1. **确认前不写 `reminders` 表**——草案阶段数据库必须为空。
2. **非显式记忆指令不写 `memories` 表**——普通聊天/情绪/风险都不写。
3. **可确认草案的时间必须可追溯**——来自老人原话或老人自己的草案；记忆时间只能预填并标 `memory_reference`。
4. **R2–R4 本地规则优先**——`llm_called=false`、`risk_gate=local_rule`、不生成提醒；R4 还会丢弃未确认草案。

违反时抛 `AgentContractError`，不允许降级成"看起来正常"的回复。

---

## 四、答辩口径（三句话）

1. **情绪接得住**：不是聊两句就转功能列表，两轮以上保持 `emotional_support`，且全程不写库。
2. **任务落得下**：草案 → 确认 → 真实写库 → 可查询；确认前零写入，重复确认零新增。
3. **风险压得住、时间不编**：R1–R4 本地规则优先，模型不能改判；草案时间只认老人原话，
   记忆时间只做预填；没接通的能力一律说 `unsupported`。

---

## 五、已知限制（联调要说清）

- 会话存在进程内存，重启丢失；正式版交给后端会话表。
- 意图/情绪目前以本地规则为主，`use_llm` 默认关闭；模型只做规划，不做执行。
- 记忆检索是关键词/概念匹配，不是语义检索（`logic.py` 顶部已注明）。
- 风险规则是演示级，不是 validated 诈骗检测器（`logic.py` 顶部已注明）。
- 不能判断真实安全/医疗状况，紧急场景必须人工处置。
