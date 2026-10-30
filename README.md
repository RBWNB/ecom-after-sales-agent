# 基于大语言模型的智能电商客服系统：项目说明与原型运行

当前项目已有可运行的纵向原型：Vue 聊天与事件时间线 → Java 业务 API → Python FastAPI / LangGraph → Java 业务工具，以及 FAQ 证据核验、坐席流转和可选 MySQL 持久化。演示只使用模拟用户、订单、物流、退款和投诉工单数据，不连接真实支付、物流或生产业务。

正式开发根目录为 `/Users/flnyxx/projects/hybird/ecom-after-sales-agent`。原型与讨论来源保留在 `/Users/flnyxx/Documents/Codex/2026-10-15/java-python-langgraph-agent`；后续源码、文档与运行记录在正式根目录增量维护。迁入不删除旧目录、SQLite、Chroma、MySQL 数据卷或历史实验结果；依赖环境和构建产物按锁文件重建。

## 开发交接入口（2026-10-30）

| 文档 | 用途 |
|---|---|
| [AGENTS.md](AGENTS.md) | Codex 开发约束与阅读顺序 |
| [项目范围](docs/PROJECT_BRIEF.md) | 已确认需求、MVP 与当前完成状态 |
| [架构基线](docs/ARCHITECTURE.md) | 实际技术版本、图/API/数据库/线程设计 |
| [决策与开放问题](docs/DECISIONS.md) | 确认、实现、历史替换、建议与待定的区分 |
| [实施计划](PLANS.md) | 分阶段目标、依赖和验收标准 |
| [文件清单](docs/FILE_INVENTORY.md) | 实际文件路径、用途、验证性质和本地生成物 |
| [S1验收](docs/S1_REPORT.md) | 新根迁入、环境重建、本轮验证证据及后续确认边界 |
| [S2实施计划](docs/S2_PLAN.md) | 受控规划、会话记忆、历史列表及闲置30天清理的契约与切片 |
| [S2验收](docs/S2_REPORT.md) | 当前实现、自动/浏览器验证与真实Qwen未验收边界 |
| [S3实施计划](docs/S3_PLAN.md) | 已确认U03方向下的FAQ维护、权威源、同步恢复及删除契约；待实施确认 |

本页保留运行说明，`outputs/` 保留详细讨论和实验来源。S2已接入模型结构化计划、代码守卫、统一工具执行与有界只读重试；Mock/Fake验证不等于真实Qwen规划能力验收；FAQ 简化维护页是已确认但未实现的 MVP 内容。完整需求与原型能力的差异以交接文档明确列示。

2026-10-30用户认可U03推荐方案（C26—C28）：由Java/MySQL保存FAQ权威正文及持久同步状态，Python异步增量维护Chroma；保留演示标识和维护者明确确认，删除先使权威源失效、再清理向量，引用使用经核对的版本快照。当前仅完成设计与[S3计划](docs/S3_PLAN.md)，尚无新增表/API/页面，实施仍待确认；本轮未重跑业务测试、迁移、清理、重建索引或调用付费模型。

## 原型能力与验证边界

- 模型适配器生成结构化计划，代码校验依赖、参数和本轮授权；LangGraph执行订单/物流查询、退款预检和用户主动请求的工单。
- 当前演示身份可新建、选择、分页查看会话；刷新恢复消息、时间线与待确认表单，浏览器仅保存会话引用。
- 写入出站前留证，结果未知时暂停且不自动重提；闲置30天自动清理，活动/HITL/未知写入受保护。
- Python Agent 通过 HTTP 调用 Java 工具；Java 作为业务事实和退款规则的权威端。
- 退款预检通过后，LangGraph 使用 SQLite checkpoint 中断；用户能编辑退款原因和补充说明、查看只读金额，再确认或取消。
- 确认后 Java 重新校验规则并以幂等键创建模拟申请；取消不写入退款申请。
- Java 代理 Python SSE 事件到 Vue，界面展示 FAQ 检索、证据等级与引用、工具调用、规则检查和 HITL 决定。
- FAQ 使用 ChromaDB 检索已审核的演示政策；Qwen Plus 独立判断 FAQ 证据支持等级。应用侧校验引用 ID 和精确原文后，才向答复与界面透传来源。
- 默认使用确定性 MockModelAdapter，便于无密钥运行业务图流程；Mock 的证据核验 fail-closed。`AGENT_MODEL_PROVIDER` 只选择聊天/核验适配器，FAQ Embedding 仍是独立的 DashScope 调用。即使聊天为 Mock，配置有效百炼密钥后检索仍可能产生 Embedding 费用；无密钥时 FAQ 路径返回 `verification_error`，不代表政策不支持。

Java 业务默认保留无数据库的内存演示；启用 `business-mysql` profile 后，订单/物流查询、退款预检与模拟申请、工单及操作审计写入 MySQL。LangGraph 会话状态继续写入 `agent/data/agent-checkpoints.sqlite`，ChromaDB 保存 FAQ 向量。FAQ 维护后台尚未实现。

## 当前代码锁定的版本

| 层 | 版本 |
|---|---|
| JDK | Java 21（本轮 Microsoft OpenJDK 21.0.12.1） |
| Spring Boot | 3.5.16 |
| MyBatis-Plus Spring Boot 3 Starter | 3.5.17 |
| MySQL Community Server | 8.4.13 LTS + InnoDB |
| MySQL Connector/J | Spring Boot 3.5.16 BOM 管理（解析为 9.7.0） |
| Flyway | Spring Boot BOM 管理 `flyway-core` 11.7.2；MySQL 模块 `flyway-mysql` 11.7.2 |
| Maven（Wrapper distribution） | 3.9.16；Wrapper 脚本元数据为 3.3.4 |
| Python | 3.13.16 |
| FastAPI | 0.143.1 |
| LangGraph | 1.2.15 |
| langgraph-checkpoint-sqlite | 3.1.2 |
| langchain-openai | 1.7.1 |
| ChromaDB | 1.5.9 |
| FAQ Embedding | DashScope `text-embedding-v4`，1024 维 |
| Vue | 3.5.43 |
| Element Plus | 2.14.7 |
| Vite | 8.3.4 |
| @vitejs/plugin-vue | 6.0.10 |
| Node.js | 24.19.0 LTS；本机验证 |

上述是当前源码/锁文件及既有验证的版本快照，不表示用户逐项确认了所有依赖补丁号，也不宣称最新。选择状态和理由见架构/决策文档；后续版本变更需记录原因与验证结果。

## 本地启动

前置环境：JDK 21、uv、Python 3.13.16、Node.js 24.19.0、npm、curl；MySQL 模式另需 Docker 与 Compose。Maven 由 Wrapper 自动下载。首次安装需要网络访问 Python 发行源、PyPI、npm 和 Maven Central。

先通过本机版本管理器激活 `.nvmrc` 与 `.python-version` 对应的运行时（例如已有 nvm 时在根目录执行 `nvm use`），并设置 JDK 21 的 `JAVA_HOME/PATH`。启动脚本核验 Java 主版本 21、Python 精确版本 3.13.16、Node `>=24.19.0 <25`；系统默认 Node 26 不满足本项目约束。

以下命令从正式项目根目录执行。

1. 使用现有锁文件重建 Python 与前端依赖，不复制旧 `.venv` 或 `node_modules`：

   ```bash
   cd agent
   uv sync --frozen
   cd ../web
   npm ci
   cd ..
   ```

   `agent/pyproject.toml` 当前为 `package=false` 的虚拟项目；运行时通过 `PYTHONPATH=agent/src`（在 `agent/` 内则为 `PYTHONPATH=src`）加载源码，不执行 `pip install -e .`。`uv.lock` 是本步骤的锁定输入，保留 `requirements.lock` 供历史验证追溯。uv 选择的解释器须为 3.13.16，版本不满足时先安装该版本，不更改项目版本约束。

   本机 S1 使用的 uv 0.12.1 尚不能通过 managed download 安装 3.13.16；须先准备该版本解释器，必要时在 `agent/` 内执行 `uv sync --frozen --python /absolute/path/to/python3.13`。本机独立运行时可放在新根的 `work/tooling/`，不依赖旧目录 Framework；该目录仍是本地产物，不作为可移植源码交付。

2. 创建本地配置：

   ```bash
   test -f agent/.env || cp agent/.env.example agent/.env
   ```

   S1 只复现 Mock 流程：在 `agent/.env` 中保留 `AGENT_MODEL_PROVIDER=mock` 与空的 `DASHSCOPE_API_KEY`，并确保启动终端没有另行注入真实密钥。聊天 Mock 不会禁用独立 Embedding；本阶段不建索引、不运行真实模型评测。启动脚本会加载该本地文件。

   当前本机的依赖已在新根重建；新终端可先执行 `export PATH="$PWD/work/tooling/node-v24.19.0-darwin-arm64/bin:$PATH"` 激活本轮Node，再启动服务。Python由新根 `agent/.venv` 调用新根独立运行时；该本机路径不作为其他机器的安装前提。现有本地配置已保留，不要用模板覆盖。

3. 启动三个服务：

   ```bash
   ./scripts/run-demo.sh
   ```

   脚本先检查 `8000/8080/5173` 可用，再启动 Python、Java、Vue 并探测 HTTP 就绪；Vite 不自动换端口。任一子服务提前退出或启动超时都会结束本轮服务并打印日志位置。默认每个就绪探测最长等待 180 秒，首次 Maven 下载较慢时可设置 `DEMO_STARTUP_TIMEOUT_SECONDS`。

4. 打开 `http://127.0.0.1:5173`，可试订单/物流、退款确认/取消，以及明确请求“转人工”。Mock 只证明图流程；FAQ 为 `verification_error` 时应显示核验不可用，不能算真实 RAG 验收。

真实 FAQ/Qwen 的配置与建索引留待另行授权。届时配置本地百炼 Key；聊天/核验选择 `qwen`，索引使用既定的 `text-embedding-v4` / 1024 维。以下命令会联网、可能计费，并删除重建选定的演示 collection，不属于本次 S1：

   ```bash
   cd agent
   set -a
   source .env
   set +a
   PYTHONPATH=src .venv/bin/python -m after_sales_agent.faq_index
   cd ..
   ```

脚本把日志写入 `work/`，按 Ctrl+C 会停止本轮启动的进程及其 Maven/npm 子进程；MySQL 容器与数据卷保留。也可以分别启动：

- Java API：`cd java-business-api && MAVEN_USER_HOME=../work/cache/maven-home ./mvnw -Dmaven.repo.local=../work/cache/m2 spring-boot:run`
- Python Agent：`cd agent && PYTHONPATH=src .venv/bin/python -m uvicorn after_sales_agent.api:app --host 127.0.0.1 --port 8000`
- Vue：`cd web && npm run dev`

## 核心 API

| 调用方 | 路由 | 用途 |
|---|---|---|
| Web → Java | `POST /api/agent/sessions`；`GET /api/agent/sessions` | 新建会话；分页目录 |
| Web → Java | `GET /api/agent/sessions/{thread_id}` | 只读历史/审批/任务状态，after_sequence/limit分页 |
| Web → Java | `POST /api/agent/chat` | 提交消息，返回 SSE |
| Web → Java | `POST /api/agent/resume` | 确认或取消退款 HITL |
| Java → Python | `POST /agent/chat/stream` | 启动 LangGraph |
| Java → Python | `POST /agent/resume` | 按 `thread_id` 恢复图状态 |
| Python → Java | `POST /internal/tools/orders/query` | 查询演示订单 |
| Python → Java | `POST /internal/tools/logistics/query` | 查询演示物流 |
| Python → Java | `POST /internal/tools/refunds/preview` | 退款资格预检与表单草稿 |
| Python → Java | `POST /internal/tools/refunds/preview-status` | 内部只读核对预检有效性，不生成新预检 |
| Python → Java | `POST /internal/tools/refunds/submit` | 重验规则并写入模拟退款申请 |
| Python → Java | `POST /internal/tools/tickets` | 幂等创建待处理投诉工单 |
| Python → Java | `POST /internal/telemetry/llm-calls/batch` | 仅 MySQL 模式接收真实模型调用元数据 |
| 评测脚本 → Java | `GET /internal/telemetry/llm-calls/count?turn_id=...` | 按轮次核对日志入库数 |

会话通过Java创建；未知或已清理thread不会被聊天接口隐式复活。发送/恢复可带state_version；确认/取消必须带该表单的approval_id，确认只接受reason/notes。状态冲突409后先重新GET，不自动换键重提。详情/列表读取不执行图、不调用模型或写工具。

## 关键架构边界

- 模型适配器统一输出 LangChain `AIMessage`、工具调用、provider/model、能力声明、用量和结束原因。LangGraph 不直接创建厂商客户端；后续可增加其他 provider adapter。
- 当前 SSE 流式展示的是 LangGraph 节点和工具执行事件；LLM token 逐字输出暂未实现。
- Java 代理端覆盖客户端提交的用户/订单字段，注入演示身份；Agent 工具参数也由可信图状态覆盖。Java 在退款预检和提交时都执行规则。
- HITL 只允许修改 `reason` 与 `notes`。确认 API 不接受退款金额；Java 根据订单事实重算金额。
- 执行时间线展示可验证事件与工具摘要，不展示模型隐藏推理文本。
- 工单使用幂等键并沿用可扩展结构，初始为“待处理”，坐席可继续推进状态。“投诉”措辞与主动建单的识别存在差异，见 DECISIONS 的 U02；当前组合示例不能作为已验证投诉建单的证明。

## MySQL 业务模式

`business-mysql` profile 使用 MySQL 8.4.13、MyBatis-Plus 3.5.17 和 Flyway `V1`—`V4`，共九张表。工单 `context_snapshot` 是带 `schema_version` 的 JSON；Java 将其投影为当前坐席界面的四个摘要字段。退款确认在一个事务里重新校验订单、物流停滞规则、预检令牌和金额，再写申请、消费预检和成功审计。同步 JDBC 均调度到 `jdbc-blocking` 线程池。

1. 准备本地 MySQL 配置：

   ```bash
   test -f .env.mysql || cp .env.mysql.example .env.mysql
   ```

2. Docker Desktop 启动后，运行持久化演示：

   ```bash
   ./scripts/run-mysql-demo.sh
   ```

三个 MySQL 脚本支持 `MYSQL_ENV_FILE=/absolute/path/to/local-config`，未指定时使用根目录 `.env.mysql`。配置采用简单 `KEY=value` 行，脚本不会把内容作为 Shell 执行；不要在值中加入 Shell 命令、引号或行尾注释。`COMPOSE_PROJECT_NAME` 可写入该本地文件或从终端导出。

**保留旧 MySQL 数据时**，先核对已有容器的 Compose 项目标识和实际挂载卷，再使用同一 `COMPOSE_PROJECT_NAME` 与既有本地凭据。Compose 配置中的 `after_sales_mysql_data` 是逻辑卷名，不能仅凭它认定迁入后连接的是原卷。不要用 `down -v`、删除旧卷或修改 V1—V4 迁移来处理目录迁移。S1 的具体数据保留与隔离验证结果见实施记录。

脚本将启动本地 MySQL 容器，再启动 Java、Python 和 Vue。`AI_CALL_LOG_ENABLED=true` 随此模式启用：真实 Qwen/Embedding 调用只记录模型名、类型、用量、耗时、状态和关联 ID；不保存 Prompt、回复或密钥。Python 用有界内存队列批量投递，同一 `call_id` 的重试由 MySQL 唯一键去重。独立运行 FAQ 评测脚本时，正式评测要求显式开启 `AI_CALL_LOG_ENABLED=true`，启动前探测 Java 对账接口，结束时排空并按轮次核对数量；探索性试运行可显式传 `--allow-unlogged`，结果标注为无日志试运行。进程意外退出仍可能丢失未发送记录。默认 Mock 不写 AI 调用日志。Java 业务模式运行、FAQ 索引已建立且百炼 Key 可用时，可在另一个终端执行：

```bash
AI_CALL_LOG_ENABLED=true PYTHONPATH=agent/src agent/.venv/bin/python scripts/evaluate_evidence_v2.py --mode holdout
```

要单独重跑业务验证：

   ```bash
   MYSQL_ENV_FILE=/absolute/path/to/test-config ./scripts/verify-business-mysql.sh
   ```

**集成测试必须使用独立演示测试库**：已有用例会写入/清理测试业务数据，不应指向需保留的原型库。可从 `.env.mysql.example` 创建被忽略的 `.env.mysql.test`，为测试分配单独的 `COMPOSE_PROJECT_NAME`、`MYSQL_DATABASE`、`MYSQL_HOST_PORT` 与对应 `MYSQL_JDBC_URL`（如显式配置）。端口、凭据和数据库必须与该独立容器一致；两个验证脚本依次运行，测试库保留供核对。默认配置入口仍保留，但运行前须确认其指向可写的独立测试库。

本机S1已保留原Compose容器/卷，在其中创建独立库 `after_sales_s1_verify`；本地 `.env.mysql.s1` 的JDBC连接指向该库。复现本轮MySQL演示或两个验证脚本时，使用 `MYSQL_ENV_FILE="$PWD/.env.mysql.s1"`。默认 `.env.mysql` 仍连接原演示库，勿将其用作集成测试目标。

新根S1已实际通过：Flyway 4 个迁移、九张业务表，MySQL业务集成3项、smoke1项、Python图回归2项及Web构建；Mock内存/MySQL各8项跨服务和MySQL模式重启恢复通过。覆盖退款HITL/幂等、客户端金额不可影响写入、主动人工/状态流转及FAQ失败降级；原演示数据保持不变。证据与局限见[S1报告](docs/S1_REPORT.md)，真实模型及整轮时延仍待后续验收。

## MySQL 最小持久化验证（保留的独立切片）

`persistence-smoke` profile 保留了先前验证连接/事务/幂等的独立接口，不作为完整业务规则实现。验证范围是演示订单读取、退款申请/预检消费/成功审计事务、事务回滚、幂等重放与冲突，并核对同步数据库调用运行在 `jdbc-blocking` 线程池。

使用上节同一份独立测试库配置，确认 Docker Desktop 已启动后运行：

   ```bash
   MYSQL_ENV_FILE=/absolute/path/to/test-config ./scripts/verify-mysql-persistence.sh
   ```

脚本会启动 `mysql:8.4.13` 并等待健康检查，然后用 `persistence-smoke` profile 执行可选集成测试。退款预检在该切片中明确标记为 `PERSISTENCE-SMOKE-1`，只用于验证数据库写入链路，不代表已接入完整退款规则。正常 `run-demo.sh` 不启动 MySQL，也不会切换掉现有内存业务 API。

原始最小验证曾在 `V1`/`V2` 下通过；新增业务表后又在四个迁移版本上复跑，仍为 1 项通过、0 失败。其预检规则标识 `PERSISTENCE-SMOKE-1`，只检验数据库事务，不代表完整售后规则。

Python回归、前端契约与构建从项目根目录执行（先激活Node24）：

```bash
PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s agent/tests -v
node --test web/tests/*.test.mjs
npm --prefix web run build
```

## 版本管理与当前验证

私有单仓库：[RBWNB/ecom-after-sales-agent](https://github.com/RBWNB/ecom-after-sales-agent)。Java/Python/Vue及文档一起维护；每个逻辑更新检查差异、运行相关验证，再提交Conventional Commits并推送main。不要提交本地.env、SQLite、work、原始SSE、依赖或构建结果。当前没有CI，提交不等于自动验收。

S2实际通过Python64项、Java单元12项及MySQL集成5项、前端19项与构建；Mock内存/MySQL各8项、同状态重启与Safari历史/HITL交互通过。详细命令、证据及边界见[S2_REPORT](docs/S2_REPORT.md)。本机S2独立库为after_sales_s2_verify，配置.env.mysql.s2；需要复现时将MYSQL_ENV_FILE显式指向该配置，默认.env.mysql仍是需保留的原库。

会话清理只作用于AGENT_CHECKPOINT_DB指定SQLite；默认30天，启动及每小时扫描。过期预检仍受待确认保护，不能用清理伪造取消；UNKNOWN保留原信息，自动写入恢复另列任务。新版本首次启动为已有SQLite建立.pre-s2.bak备份；备份和数据库一样按私密本地数据保存。

## 当前限制与下一切片

真实 Qwen Plus 与 DashScope Embedding 调用需要本地百炼账号、可用区域和 API key；若未配置，FAQ 检索/证据核验会安全失败关闭。`business-mysql` 可选业务模式已跑通，但尚未做并发压力、真实模型调用日志对账或单轮 SSE 响应时间基准。`ai_llm_call_log.duration_ms` 是单次外部模型调用耗时，不能直接证明开题中的“单次对话平均响应时间≤3 秒”；该指标需要从请求入口到 SSE 完成另行测量。
