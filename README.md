# ElderBuddy V3.6.1（对话与任务可靠性修复版）

V3.6.1 基于 `V3.6_stage2_tool_routing` 的完整源码，在**独立目录**中修复实际使用中暴露的对话质量、上下文衔接、模型授权、提醒任务判断和工具执行反馈问题。

原始 V3.5.1 与 V3.6 项目均保留，未被覆盖。

- 原始工程：`../eldercare_agent_mvp_v3_5_1`（V3.6 源码所在目录）
- 本修复工程：`ElderBuddy_V3_6_1_repair`
- 修改记录：[CHANGELOG_V3_6_1.md](CHANGELOG_V3_6_1.md)
- 问题与修复说明：[BUG_FIX_REPORT.md](BUG_FIX_REPORT.md)
- 测试报告：[TEST_REPORT_V3_6_1.md](TEST_REPORT_V3_6_1.md)

## 一、本次修复的核心问题

| 问题 | V3.6.1 的处理 |
|---|---|
| 情绪交流第二轮突然变成功能介绍 | 新增显式对话状态（`topic/stage`）；情绪话题结合上一轮助手回应和本轮内容延续，不再只靠关键词或短句长度 |
| 情绪交流后无法自然接续 | 对“没人陪我说话”“孩子都很忙”“算了，不说了”等内容分别自然回应，不诊断、不写记忆、不建提醒 |
| 用户明确提出新任务时被情绪话题吞掉 | 明确的提醒/查询/记忆请求优先切换意图 |
| 模型开关重启后自动关闭 | 新增增量 `settings` 表；用户主动开启/关闭后持久化，下次启动恢复；默认仍为关闭 |
| 页面显示模型已配置，但实际没走模型 | 增加 `processing_source`：`local_rule` / `llm` / `tool` / `fallback`；只有真实调用成功后才标记 `llm` |
| 模型只收到当前一句话 | 授权调用时携带最近 8 条、每条最多 300 字的真实对话历史 |
| 模型返回纯文本导致整轮回退 | 普通聊天可安全采用模型纯文本回复；任务/提醒仍必须通过本地槽位校验 |
| 普通聊天被误判为提醒 | 创建提醒必须有明确“提醒我/设置提醒”等表达；日期、活动、天气单词都不再单独触发 |
| 提醒查询被误判为创建 | “我明天什么时候去散步”等自然时间问法进入只读查询；查询只读数据库 |
| “改成下午五点”丢上下文 | 未保存的提醒草案支持“改成…”“确认”“算了”三种后续动作 |
| “确认”后没有真正写入 | 文本确认和确认面板都走同一个工具执行函数；确认前不写库，确认后写库并返回真实编号 |
| 修改任务没有关联原任务 | 修改草案携带 `reminder_id`；无法唯一确定时要求补充编号/原时间，不猜测 |
| 同一提醒重复创建 | 数据库重复检查 + 确认后清空草案；重复确认不会产生第二条 |
| 天气/地图/豆包关键词劫持普通聊天 | 收紧外部工具路由，必须同时有服务领域和明确请求语义 |
| 未接通的工具被说成已完成 | 统一状态：`success/failed/pending_user_action/launched_only/unsupported`；只有 `success` 才能说完成 |
| 回复机械、反复介绍功能 | 普通聊天改为直接、简短、自然的本地回复；模型提示词明确禁止功能列表；默认不再无故称呼“王奶奶” |

## 二、目录结构

```text
ElderBuddy_V3_6_1_repair/
├── app.py                     # Streamlit 入口 + 导航（V3.6.1）
├── app_pages/                 # 老人端、家属端、记忆、提醒、调试、设置
├── ui_common.py               # 老人端界面、模型开关持久化、草案/确认状态
├── ui_admin.py                # 家属端、记忆、提醒、调试、设置页
├── dialog.py                  # 与 Streamlit 无关的对话回合管线（真实业务流程）
├── agent.py                   # 风险优先、对话状态、模型调用、提醒草案、工具
├── logic.py                   # 风险规则、意图识别、任务/记忆/联系判断
├── reminder_logic.py          # 提醒标题归一化、重复/冲突判断
├── db.py                      # SQLite；增量 settings 表
├── core/
│   ├── request_router.py      # 外部工具请求识别（收窄）
│   └── dispatcher.py          # 统一工具状态与确认门
├── tools/                     # 工具注册表与本地/占位适配器
├── tests/                     # 原有回归测试 + V3.6.1 新增测试
├── tests_v36/                 # V3.6 工具层测试
├── pytest.ini
├── conftest.py
├── requirements.txt
├── requirements-dev.txt
├── run_app.bat
├── run_tests.bat
├── .env.example
├── CHANGELOG_V3_6_1.md
├── BUG_FIX_REPORT.md
└── TEST_REPORT_V3_6_1.md
```

## 三、启动

### 1. 安装依赖

```powershell
cd ElderBuddy_V3_6_1_repair
python -m pip install -r requirements.txt
```

需要 Python 3.11+（本机验证环境为 Python 3.14.2）。

### 2. 配置模型（可选）

复制 `.env.example` 为 `.env`，填入自己的配置：

```ini
LLM_API_KEY=你的API_KEY
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
LLM_TIMEOUT_SECONDS=30
```

`.env` **不会**被打进交付 ZIP。API Key 只从 `.env` / 系统环境变量读取，不会写入 SQLite，也不会显示在页面或调试日志里。

### 3. 运行

```powershell
.\run_app.bat
```

或：

```powershell
python -m streamlit run app.py
```

浏览器打开 `http://localhost:8501`。

### 4. 打开模型授权

- 默认：**关闭**，只使用本地规则。
- 到“设置与隐私”页打开“允许将本次输入和相关记忆发送给已配置的大模型”。
- 打开后写入本地 SQLite `settings` 表；下次启动自动恢复。
- 关闭后，后续输入和相关记忆不会再发送给模型。
- 高风险输入始终先由本地规则处理，模型不能覆盖风险等级。

## 四、对话行为说明

### 情绪交流

```text
用户：今天心情不太好，一个人在家感觉挺无聊的。
助手：听起来您今天不太开心。一个人在家，想找个人说说话，这种滋味确实不好受。我在这儿，您想说什么都行，不想说也没关系。

用户：也没什么特别的事情，就是觉得没人陪我说话。
助手：我明白，您说的是身边没人陪着说说话。一个人待久了，心里会空落落的。您愿意说说今天都做了些什么吗？不想说也没关系。

用户：有时候觉得孩子都很忙。
助手：孩子们忙起来，想见一面也不容易，心里惦记他们，这很正常。您愿意的话，跟我说说他们最近的事，我听着。

用户：算了，不说了。
助手：好，不说了，没关系。我就在这儿陪着您，您想安静一会儿，或者待会儿再聊都行。
```

情绪支持全程 `read_only=true`，不自动写长期记忆、不创建提醒、不通知家属。

### 提醒流程

```text
用户：明天下午三点提醒我去公园散步。
助手：明天下午三点提醒您去散步，可以吗？您说“确认”我就保存；想改时间就直接说“改成……”。

用户：改成下午五点吧。
助手：好的，把散步提醒改到明天下午五点。您确认后我再保存。

用户：确认。
助手：已经为您创建明天下午五点的散步提醒。

用户：我明天什么时候去散步？
助手：明天下午五点，您有“散步”这条提醒。
```

- 确认前：只生成草案，数据库没有记录。
- 确认后：调用本地工具写入数据库，返回真实提醒编号。
- 修改：草案关联原提醒编号；无法唯一确定时要求补充信息。
- 查询：只读 `reminders` 表，不使用长期记忆冒充任务。

### 外部工具

- 天气、地图、豆包当前均标记为 `unavailable`，不会虚构结果。
- 只有真实 `success` 才能回复“已完成”。
- `launched_only` 只表示“已生成跳转请求”，不表示应用内操作完成。
- 失败或未接通时会说明原因并给出替代做法。

## 五、测试

安装测试依赖：

```powershell
python -m pip install -r requirements-dev.txt
```

运行：

```powershell
python -m pytest -q
```

本机验证结果（Python 3.14.2 / pytest 9.2.0 / Streamlit 1.67.0）：

```text
140 passed, 29 subtests passed
failed: 0
skipped: 0
```

其中新增 V3.6.1 回归测试 46 项，原有 94 项测试全部保留并通过。详细分类、输入/预期/实际结果见 [TEST_REPORT_V3_6_1.md](TEST_REPORT_V3_6_1.md)。

另有一份在运行中应用上执行的 11 项业务流程验收记录：[ACCEPTANCE_RUN_V3_6_1.md](ACCEPTANCE_RUN_V3_6_1.md)。

## 六、数据与隐私

- 数据库：本地 SQLite `eldercare_demo.db`，首次运行自动创建。
- V3.6.1 只增量新增 `settings` 表，不删除、不重建原有 `memories`、`reminders`、`events`。
- `settings` 表只允许保存：`use_llm`、`elder_name`、`dialect`、`family_authorized`。
- API Key 不写入 SQLite；调试日志与页面只显示“已配置（隐藏）”。
- 交付 ZIP 不包含 `.env`、真实 API Key、`.venv`、`.deps*`、`__pycache__`、测试临时目录。

## 七、当前限制

- 天气、地图、豆包等外部工具尚未接通真实接口/设备端跳转，仍为诚实占位。
- 家属通知仍是本地摘要模拟，不会发送真实短信、微信或电话。
- 没有系统级定时推送、语音识别或方言识别。
- 自动化测试不调用真实模型，避免把真实 API Key 和网络依赖写入测试；本机已额外做过一次真实 DeepSeek 连接测试和一次真实授权对话验证，详见测试报告。
- 模型只负责理解、规划和自然回复；提醒写入必须经过本地校验和用户确认。

## 八、组员2 后端接入（新增，feature-backend）

- 新增 `backend/`：FastAPI + SQLite 服务，提供 `/health`、`/api/v1/chat`、提醒确认事务写库、只读查询、统一错误格式与 `request_id` 日志。
- 新增 `docs/DB_DESIGN.md`、`docs/API.md`、`planning/`：数据库设计、API 文档、分工与规划文档。
- 启动：
  ```bash
  cd backend
  python -m pip install -r requirements.txt
  python -m uvicorn elderbuddy_backend.main:app --reload --port 8765
  ```
- 验证：
  ```bash
  cd backend
  PYTHONPATH=. python -m pytest tests -q
  ```
  结果：3 passed；真实 HTTP 确认提醒后数据库新增 1 条、重复确认不新增。
- `backend/elderbuddy_backend/agent_client.py` 是本地 mock Agent；组员1 的 `agent_service.chat()` 就绪后替换即可，接口字段不变。
- 文件所有权：`backend/elderbuddy_backend/routers/readonly.py`、`memories.py` 为联调骨架，最终由组员4 接管。
