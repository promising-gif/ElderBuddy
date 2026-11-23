# ElderBuddy API v0.1（组员2）

Base URL：`http://127.0.0.1:8765`（本地演示）

## 统一格式

成功（非 `/chat`）：

```json
{
  "ok": true,
  "data": {},
  "request_id": "32位十六进制"
}
```

失败（所有接口一致）：

```json
{
  "ok": false,
  "error": {
    "code": "BAD_REQUEST | NOT_FOUND | CONFLICT | HTTP_ERROR | INTERNAL",
    "message": "给人看的话",
    "request_id": "32位十六进制",
    "details": {}
  }
}
```

`/chat` 保持项目契约的扁平字段，并额外带 `request_id`：

```json
{
  "intent": "create_reminder",
  "reply": "...",
  "action_status": "needs_confirmation",
  "confirmation_required": true,
  "data": { "title": "买药", "remind_at": "2026-11-24 15:00:00", "repeat_rule": "none", "draft_id": "..." },
  "request_id": "..."
}
```

`action_status`：`no_action / completed / needs_confirmation / pending_user_action / failed / unsupported / launched_only`

## 接口

| Method | Path | 说明 | 负责人 |
|---|---|---|---|
| GET | `/health` | 健康检查 + schema 版本 | 组员2 |
| POST | `/api/v1/chat` | 对话；提醒草案；确认后真实写库 | 组员2 |
| POST | `/api/v1/reminders` | 直接创建提醒（唯一约束） | 组员2 |
| POST | `/api/v1/reminders/confirm` | 用 draft_id 确认，事务写库 | 组员2 |
| PATCH | `/api/v1/reminders/{id}` | 修改/取消（update status） | 组员2 |
| GET | `/api/v1/reminders` | 查询，支持 `status`、`date`、`limit` | 组员4 接管（本地骨架） |
| GET | `/api/v1/memories` | 查询记忆 | 组员4 接管（本地骨架） |
| POST | `/api/v1/memories` | 简单写入记忆 | 组员4 接管（本地骨架） |

## curl 示例

```bash
# 健康检查
curl http://127.0.0.1:8765/health

# 生成提醒草案（此时不写库）
curl -X POST http://127.0.0.1:8765/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id":"s_demo","text":"明天下午三点提醒我买药"}'

# 确认（写入 reminders + audit_logs）
curl -X POST http://127.0.0.1:8765/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id":"s_demo","text":"确认"}'

# 查询真实数据
curl "http://127.0.0.1:8765/api/v1/reminders?status=confirmed"

# 查看日志（含 request_id、耗时、错误）
tail -20 backend/logs/backend.log
```

## 日志

- 每个请求生成 `request_id`，同时出现在响应体、响应头 `X-Request-ID`、日志行。
- 日志落盘 `backend/logs/backend.log`，单文件 2MB 轮转。
- 格式：时间 级别 `[request_id=...] logger: 方法 路径 -> 状态码 (耗时 ms)`。
- 未处理异常记完整堆栈，返回给客户端的只有通用文案，不泄露 Key。
