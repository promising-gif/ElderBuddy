# ElderBuddy 数据库设计 v0.1（组员2 主导）

> 选型：SQLite（比赛演示单机版）。固定演示用户 `u_demo_001`；所有业务表带 `user_id`，为后续多用户隔离留好字段。
> 数据库文件：`backend/data/elderbuddy.db`（不在 Git 中提交）。

## 1. ER 关系

```mermaid
erDiagram
    users ||--o{ sessions : has
    users ||--o{ messages : writes
    users ||--o{ reminders : owns
    users ||--o{ pending_reminders : drafts
    users ||--o{ memories : owns
    users ||--o{ risk_events : has
    users ||--o{ audit_logs : logs
    sessions ||--o{ messages : contains
    sessions ||--o{ pending_reminders : starts
```

## 2. 表结构

| 表 | 主键 | 关键字段 | 约束/说明 |
|---|---|---|---|
| `users` | `user_id` | `display_name`, `created_at` | 演示用户 |
| `sessions` | `session_id` | `user_id`, `created_at`, `updated_at` | 一次会话 |
| `messages` | `message_id` | `session_id`, `role`, `content`, `intent`, `action_status` | `role in ('user','assistant')` |
| `pending_reminders` | `draft_id` | `user_id`, `session_id`, `title`, `remind_at`, `consumed` | 待确认草案；确认后置 1 |
| `reminders` | `reminder_id` | `user_id`, `title`, `remind_at`, `status` | `UNIQUE(user_id,title,remind_at)` 防重复 |
| `memories` | `memory_id` | `user_id`, `content`, `deleted_at` | 软删除；查看/删除写审计 |
| `risk_events` | `event_id` | `user_id`, `level`, `detail` | R1–R4 本地规则结果 |
| `audit_logs` | `log_id` | `user_id`, `action`, `target_type`, `target_id` | 记忆查看/删除、授权、风险、提醒写操作 |
| `schema_migrations` | `version` | `applied_at` | 迁移版本，当前 v1 |

## 3. 索引

```sql
idx_sessions_user_created      (user_id, created_at)
idx_messages_session_created   (session_id, created_at)
idx_reminders_user_remind_at   (user_id, remind_at)
idx_reminders_user_status      (user_id, status)
idx_memories_user_created      (user_id, created_at)
idx_audit_user_action          (user_id, action)
```

## 4. 事务：确认提醒

确认一次提醒 = **三件事在一个事务里**，失败全部回滚：

1. 校验 `pending_reminders.consumed = 0`
2. `INSERT reminders`（唯一约束保证重复不新增）
3. `UPDATE pending_reminders SET consumed = 1` + `INSERT audit_logs`

代码：`backend/elderbuddy_backend/routers/reminders.py::confirm_draft`。

## 5. 用户隔离

MVP 阶段所有查询强制带 `user_id`；`X-User-ID` 请求头可切换演示用户，默认 `u_demo_001`。
后续接真实登录时，只需把 `request.state.user_id` 从 token 解析出来，SQL 不用改。

## 6. 备份 / 恢复

```bash
# 在线备份（WAL 模式下安全）
sqlite3 backend/data/elderbuddy.db "VACUUM INTO 'backend/data/backup.db'"

# 恢复
cp backend/data/backup.db backend/data/elderbuddy.db
```

## 7. 迁移

`backend/elderbuddy_backend/db.py::SCHEMA` 用 `CREATE TABLE IF NOT EXISTS` 幂等建表；
`schema_migrations` 记录已应用版本，后续变更按版本追加 SQL，不直接手改库。
