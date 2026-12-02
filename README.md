# 基于大语言模型的智能电商客服系统

v1.0 面向本机单实例演示与阶段交付。使用合成订单演示查询、物流、模拟退款审批、投诉工单、人工排队与双向聊天，以及 FAQ 权威来源维护。Vue 通过 Java WebFlux 访问业务及管理接口，Java 经 SSE 对接 FastAPI / LangGraph Agent。人工消息经同源 WebSocket 由 Java 持久化。版本验收与 S6 历史指标见 [v1.0 版本说明](docs/RELEASE_V1.0.md)。

## v1.0 首次配置与启动

锁定运行时为 JDK 21、Python 3.13.16、Node 24.19.0、Maven Wrapper 3.9.16。版本环境和依赖细目见下文。v1.0 的 Chroma 镜像使用 ARM64，目标环境为 macOS ARM64 和 Docker Desktop。首次安装还需 uv、npm、openssl 和下载依赖及镜像的网络。请从 release/v1.0 的独立检出目录开始。

```bash
uv sync --project agent --frozen
npm --prefix web ci
test -e .env || cp deploy/release.env.example .env
./scripts/release-v1.sh init
docker compose up -d
docker compose up -d --wait --wait-timeout 120
docker compose ps
```

根目录 `.env` 只填写项目名及端口。初始化在 `data/secrets/` 生成 MySQL 根口令、应用口令、Java/Agent 内部凭据及初始管理员口令，重复执行会保留已有凭据。若默认端口已占用，先用 `docker ps` 和 `lsof -nP -iTCP -sTCP:LISTEN` 识别实例，再修改本检出的 `.env`。并行检出需使用不同的 Compose 项目名和空闲端口。

也可以从 Java 后端根目录启动同一套服务。初始化仍在仓库根目录执行一次，Compose 从同一份根配置载入 MySQL 和 Chroma，两个入口使用同一组数据与凭据。已有根目录 `.env` 时，从后端入口也显式传入它，使项目名和端口一致。

```bash
cd java-business-api
docker compose --env-file ../.env up -d
```

如果使用全部默认值且未创建根目录 `.env`，可在后端目录直接运行 `docker compose up -d`。Compose 使用已固定的 MySQL 和 Chroma 镜像，本机已有对应镜像时直接复用。首次缺少镜像时由 Compose 拉取。Java、Agent 和 Vue 仍由下面的宿主机命令启动。

看到两个基础设施服务均为 healthy 后，在三个终端从同一个根目录依次手动运行以下命令。先等 Agent 启动，再等 Java 完成 Flyway 和管理员初始化，最后启动 Vue。

```bash
./scripts/release-v1.sh agent
./scripts/release-v1.sh java
./scripts/release-v1.sh web
```

| 服务 | 默认回环地址 |
| --- | --- |
| Vue | http://127.0.0.1:5173/ |
| Java | http://127.0.0.1:8080/api/auth/mode |
| Agent | http://127.0.0.1:8000/health |
| MySQL | 127.0.0.1:3309，库名 `after_sales_v10` |
| Chroma | http://127.0.0.1:8001/api/v2/heartbeat |

Compose 只管理两项基础设施，宿主机应用的启动顺序由操作者负责。Agent 使用 Mock，应用入口不读 `agent/.env`，清除继承的供应商 Key，关闭 FAQ 自动同步。起步时 Chroma 尚无演示向量，无 Key 的 Embedding 核验会显示不可用。可通过管理员页面演示 FAQ 源记录维护。真实模型、建索引和公网开放各自另行授权。

## v1.0 账号与演示

- 用 `admin` 及 `data/secrets/admin_password` 中的初始口令登录。管理员在后台创建客户和坐席账号，将一位客户绑定已有的 `demo-user` 以使用合成订单。管理员可分页查阅客户公开对话，每次成功查阅记审计，也可维护 FAQ。
- 用两个互相隔离的浏览器配置分别登录客户与坐席。客户选择「快递没收到，帮我退款并投诉」，在只读金额的草稿明确确认后，查看模拟退款和工单双回执，刷新核对。
- 客户在原会话申请人工，坐席在「人工接待」领取，双方可发文字。明确投诉通常也排队，客户明确只登记投诉时只建单。结束接待后客户可继续 AI 咨询；坐席在共享队列单独推进工单至已处理。本版坐席能力包括聊天、查阅授权上下文和工单状态管理，模拟退款提交仍由客户显式确认。
- Java 重启或登录过期后重新登录。对话、退款和工单仍可从持久存储恢复。角色越权返回 403，客户访问其他客户的对话按会话归属拒绝。新建无订单客户会看到无订单提示。[登录模式完整验收](docs/RBAC_SELECTION_PROPOSAL.md#15-登录模式完整验收) · [实时人工接待](docs/LIVE_HANDOFF_REPORT.md)

## v1.0 数据与恢复

Java 登录模式从空库执行 Flyway V1–V9，V8 引入门户账号，V9 增加接待、关联工单、排队申请与聊天事件。MySQL 使用 `data/mysql/`，Chroma 使用 `data/chroma/`，Agent 写入 `data/agent/checkpoints.sqlite` 及 SQLite 附属文件。`data/`、`backups/` 和根目录 `.env` 均为私有本地资产。

查看状态用 `docker compose ps`。手动停止三个宿主应用后，可用 `docker compose stop` 停基础设施，需要重启时执行 `docker compose up -d --wait --wait-timeout 120`，按上文再启动应用。C90 命名卷与 C89 全栈仍有各自的历史入口。[S7 操作手册](docs/S7_RUNBOOK.md)

备份使用同版本冷快照。退出 Vue、Java 和 Agent，执行 `docker compose stop` 并确认两容器已停止，然后在源检出目录执行以下命令。快照包含数据库、会话、派生索引及配套凭据，应私有保存。

```bash
umask 077
mkdir -p backups
snapshot="backups/v1-$(date +%Y%m%d-%H%M%S).tar.gz"
test ! -e "$snapshot" && tar -czf "$snapshot" data &&
  shasum -a 256 "$snapshot" > "$snapshot.sha256"
```

恢复时先在原路径执行 `shasum -a 256 -c <快照路径>.sha256` 验证可信快照。另取同版本的新检出，确认尚无 `data/`，复制端口模板为 `.env`，设置不同的项目名和空闲端口，再在新根执行 `test ! -e data && tar -xzf /absolute/path/to/snapshot.tar.gz`。随后用同版本镜像启动，并重新登录核对回执和接待历史。继续使用快照内配套的私有凭据。历史 S7 逻辑备份用原 S7 脚本恢复。

## v1.0 验收与现有限制

部署复核按上面的启动、账号演示与冷恢复步骤执行。代码回归使用项目锁定依赖。

```bash
PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s agent/tests
(cd java-business-api && ./mvnw package)
node --test web/tests/*.test.mjs
npm --prefix web run build
```

普通 Maven 会跳过依赖专用数据库配置的测试。独立角色与实时接待的 Chrome 脚本及实际通过、跳过计数见 [v1.0 版本说明](docs/RELEASE_V1.0.md)。本机单实例采用 HTTP 回环与内存登录态，公网 HTTPS、多实例会话与接待广播均待独立验证。所有业务处置使用合成数据，退款不涉及真实资金流。S6 的历史正式覆盖未达标，任务与完整主时延仍有未验收项。[S6 历史记录](docs/S6_S06_FOLLOWUP.md#c86-实测与预算停测)

## 项目目录

| 路径 | 用途 |
| --- | --- |
| `docker-compose.yml`、`deploy/release.env.example`、`scripts/release-v1.sh` | 版本基础设施、端口模板及宿主应用入口 |
| `web/` | Vue 客户聊天、坐席工作台和管理员后台，含前端测试 |
| `java-business-api/` | Java 业务、权限、事务和 WebSocket，含 Flyway 迁移及测试 |
| `agent/` | FastAPI、LangGraph、SQLite checkpoint、模型与 FAQ 适配及测试 |
| `scripts/`、`deploy/s7/` | 验收、历史部署、备份恢复和受控评测入口 |
| `docs/`、`outputs/` | 决策、报告、讨论、政策样例与可追溯评测材料 |

## 开发交接入口（2026-10-30）

| 文档 | 用途 |
|---|---|
| [AGENTS.md](AGENTS.md) | Codex 开发约束与阅读顺序 |
| [项目范围](docs/PROJECT_BRIEF.md) | 已确认需求、MVP 与当前完成状态 |
| [架构基线](docs/ARCHITECTURE.md) | 实际技术版本、图/API/数据库/线程设计 |
| [决策与开放问题](docs/DECISIONS.md) | 确认、实现、历史替换、建议与待定的区分 |
| [实时人工接待](docs/LIVE_HANDOFF_REPORT.md) | 登录模式下体验排队、坐席接入与双向聊天，含独立验证入口 |
| [实施计划](PLANS.md) | 分阶段目标、依赖和验收标准 |
| [文件清单](docs/FILE_INVENTORY.md) | 实际文件路径、用途、验证性质和本地生成物 |
| [S1验收](docs/S1_REPORT.md) | 新根迁入、环境重建、本轮验证证据及后续确认边界 |
| [S2实施计划](docs/S2_PLAN.md) | 受控规划、会话记忆、历史列表及闲置30天清理的契约与切片 |
| [S2验收](docs/S2_REPORT.md) | 当前实现、自动/浏览器验证与真实Qwen未验收边界 |
| [S3实施计划](docs/S3_PLAN.md) | 已获实施授权的FAQ维护、权威源、同步恢复及删除契约与验收矩阵 |
| [S3验收](docs/S3_REPORT.md) | 当前实现、独立库/Fake/浏览器/重启证据及真实模型未验收边界 |
| [S4计划](docs/S4_PLAN.md)与[工程契约](docs/S4_CONTRACTS.md) | C44批准的8个切片、状态、事务、回执和兼容口径 |
| [S4报告](docs/S4_REPORT.md) | S4独立MySQL、Mock/Fake跨服务、浏览器和重启结果 |
| [S5计划与复现](docs/S5_PLAN.md) | 独立 MySQL、Mock/Fake 的组合确认主线、三个对照和只读取证 |
| [S5报告](docs/S5_REPORT.md) | 两次完整浏览器主线、三个对照及独立库核验 |
| [S2/S3真实联调计划](docs/S2_S3_LIVE_ACCEPTANCE_PLAN.md) | 七场景和10元上限已确认；实际域名/Key来源明确，费用预留已补齐，真实结果单独记录 |
| [真实联调无付费准备](docs/S2_S3_LIVE_PREPARATION_REPORT.md) | 专用启动/预算/证据工具、182项离线回归及执行前待确认项 |
| [真实联调结果](docs/S2_S3_LIVE_REPORT.md) | L1—L7分批业务通过，原失败/验收器拒绝保留；45HTTP/0.325583元上界、284项及独立证据复核 |

本页保留运行说明，`outputs/` 保留详细讨论和实验来源。S2已接入模型结构化计划、代码守卫、统一工具执行与有界只读重试；Mock/Fake验证不等于真实Qwen规划能力验收。S3增量接入FAQ维护页、MySQL权威源与索引同步；实际验证结果按本阶段报告记录，不能沿用S2测试计数充当新结果。完整需求与原型能力的差异以交接文档明确列示。

2026-11-06 S5 无付费答辩主线已完成，见 [S5 报告](docs/S5_REPORT.md)。S4 的退款和投诉契约仍见 [S4 报告](docs/S4_REPORT.md)。既有真实 L1—L7 以 [真实报告第 10 节](docs/S2_S3_LIVE_REPORT.md#10-最终独立复核与本次结论2026-11-05)为准。

2026-10-30用户认可U03推荐方案（C26—C28），随后明确“可以开始执行”[S3计划](docs/S3_PLAN.md)：由Java/MySQL保存FAQ权威正文及持久同步状态，Python异步增量维护Chroma；保留演示标识和维护者明确确认，删除先使权威源失效、再清理向量，引用使用经核对的版本快照。实施与离线验证已获授权，真实Qwen/Embedding及正式索引重建仍需按明确授权范围执行。

S3工程实现及无付费验收已完成：Python100项、Java36项（含12项独立数据库，0跳过）、前端33项及构建通过；Fake跨服务、实际页面和同状态服务重启通过。具体场景与未覆盖边界见[S3报告](docs/S3_REPORT.md)，不据此宣称真实Qwen/RAG或日志完整对账通过。

本轮按用户要求先整理[S2/S3小规模真实工程联调计划](docs/S2_S3_LIVE_ACCEPTANCE_PLAN.md)：只补真实工程链路证据，不进行S6正式效果评测。独立环境、场景、调用/费用上限和停止条件须确认后再执行；暂不调用付费模型、不迁移原演示库，也不复用S3的Fake向量索引。

## 原型能力与验证边界

- 模型适配器生成结构化计划，代码校验依赖、参数和本轮授权；LangGraph执行订单/物流查询、退款预检和用户主动请求的工单。
- 当前演示身份可新建、选择、分页查看会话；刷新恢复消息、时间线与待确认表单，浏览器仅保存会话引用。
- 写入出站前留证，结果未知时暂停且不自动重提；闲置30天自动清理，活动/HITL/未知写入受保护。
- Python Agent 通过 HTTP 调用 Java 工具；Java 作为业务事实和退款规则的权威端。
- 退款预检通过后，LangGraph 使用 SQLite checkpoint 中断；用户能编辑退款原因和补充说明、查看只读金额，再确认或取消。
- 确认后 Java 重新校验规则并以幂等键创建模拟申请；取消不写入退款申请。
- Java 代理 Python SSE 事件到 Vue，界面展示 FAQ 检索、证据等级与引用、工具调用、规则检查和 HITL 决定。
- FAQ维护只提供新增、查看、删除及同步恢复。Java保存不可变正文、来源/版本和删除墓碑；Chroma只提供派生候选，候选与输出前均向Java核对有效性，引用ID/版本/哈希与原文绑定。Qwen Plus仍独立判断证据支持等级，不能替代业务许可。
- 默认使用确定性 MockModelAdapter，便于无密钥运行业务图流程；Mock 的证据核验 fail-closed。`AGENT_MODEL_PROVIDER` 只选择聊天/核验适配器，FAQ Embedding 仍是独立的 DashScope 调用。即使聊天为 Mock，配置有效百炼密钥后检索仍可能产生 Embedding 费用；无密钥时 FAQ 路径返回 `verification_error`，不代表政策不支持。

Java业务默认保留无数据库的内存演示；启用`business-mysql`后，业务记录和FAQ权威源写入MySQL。内存模式的FAQ维护接口明确返回503，不把本地Markdown或旧向量当成第二份在线权威。LangGraph会话状态继续写入`agent/data/agent-checkpoints.sqlite`，Chroma保存可重建的FAQ派生索引。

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

以下是保留的固定身份演示入口。v1.0 登录模式请使用本文顶部的发布启动流程。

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

   无付费调用的业务演示保留`AGENT_MODEL_PROVIDER=mock`、空的`DASHSCOPE_API_KEY`和`FAQ_INDEX_SYNC_ENABLED=false`，并确保启动终端没有另行注入真实密钥。聊天Mock不禁用独立查询Embedding；关闭同步只阻止自动文档向量化，不是整个系统的费用开关。启动脚本会加载该本地文件，并把共享配置传给Java和Python。

   当前本机的依赖已在新根重建；新终端可先执行 `export PATH="$PWD/work/tooling/node-v24.19.0-darwin-arm64/bin:$PATH"` 激活本轮Node，再启动服务。Python由新根 `agent/.venv` 调用新根独立运行时；该本机路径不作为其他机器的安装前提。现有本地配置已保留，不要用模板覆盖。

3. 启动三个服务：

   ```bash
   ./scripts/run-demo.sh
   ```

   脚本先检查 `8000/8080/5173` 可用，再启动 Python、Java、Vue 并探测 HTTP 就绪；Vite 不自动换端口。任一子服务提前退出或启动超时都会结束本轮服务并打印日志位置。默认每个就绪探测最长等待 180 秒，首次 Maven 下载较慢时可设置 `DEMO_STARTUP_TIMEOUT_SECONDS`。

4. 打开 `http://127.0.0.1:5173`，可试订单/物流、退款确认/取消，以及明确请求“转人工”。Mock 只证明图流程；FAQ 为 `verification_error` 时应显示核验不可用，不能算真实 RAG 验收。

真实FAQ/Qwen调用仍按明确授权范围执行。S3改为Java权威源和增量同步，原先不带子命令的整集合删除重建入口已撤下；源初始化、同步开关和隔离恢复见下节。

脚本把日志写入 `work/`，按 Ctrl+C 会停止本轮启动的进程及其 Maven/npm 子进程；MySQL 容器与数据卷保留。也可以分别启动：

- Java API：`cd java-business-api && MAVEN_USER_HOME=../work/cache/maven-home ./mvnw -Dmaven.repo.local=../work/cache/m2 spring-boot:run`
- Python Agent：`cd agent && PYTHONPATH=src .venv/bin/python -m uvicorn after_sales_agent.api:app --host 127.0.0.1 --port 8000`
- Vue：`cd web && npm run dev`

## 毕业后台 Sa-Token 模式

历史 S7 命名卷入口按 C90 使用 `python3 scripts/s7.py up` 一键启动本机 MySQL 和 Chroma。Agent、Java 和 Vue 分别手动启动，浏览器使用 `http://127.0.0.1:5173/`。独立账号库及会话目录、Mock 与无供应商 Key 的配置见 [S7 操作手册](docs/S7_RUNBOOK.md)。下列命令保留给本机开发及 C88 验收复跑。

准备独立 MySQL 数据库和独立 Agent 数据目录。在 Java 及 Python 两个进程设置相同的 `AFTER_SALES_AUTH_MODE=sa-token`、`AFTER_SALES_INTERNAL_TOKEN`，服务凭据可用 `openssl rand -hex 32` 生成并由环境传入。Java 另设 `SPRING_PROFILES_ACTIVE=business-mysql` 和该独立库的 `MYSQL_JDBC_URL`、`MYSQL_USER`、`MYSQL_PASSWORD`，首次启动设置 `AFTER_SALES_ADMIN_PASSWORD`（至少 12 字符）；管理员名默认 `admin`，可在首次初始化前通过 `AFTER_SALES_ADMIN_USERNAME` 指定。Python 设置独立的 `AGENT_CHECKPOINT_DB`、`FAQ_CHROMA_PATH`，无付费演练使用 `AGENT_MODEL_PROVIDER=mock` 和关闭 FAQ 同步。然后按上面的三个命令分别启动。

打开 `http://127.0.0.1:5173`，用管理员账号创建客户与坐席。将一个客户账号绑定已有的 `demo-user` 业务档案，即可复用种子订单。新建业务档案需要该客户已有订单才会开放聊天工作台。坐席登录后进入共享工单队列；管理员可从账号列表分页查阅客户对话，成功读取会写入 Java 审计。Web、Java 和 Python 本地运行，正式 HTTPS 环境应启用 `AFTER_SALES_SECURE_COOKIE=true`。

登录模式执行独立的 Flyway V1–V9，默认演示模式继续用原数据库和 `demo` 配置。切换运行模式时使用对应的数据库及 Agent 状态目录。实现及验证见 [后台交付记录](docs/RBAC_SELECTION_PROPOSAL.md#14-sa-token-实现与验证)。

### 复跑登录模式完整验收

启用项目锁定的 Node 和 JDK，在本机准备 Chrome 或 Chromium、可由 Node 加载的 Playwright 模块、MySQL 8.4.13 容器镜像及项目依赖缓存。设置下面两个变量为本机绝对路径，保证 5173、8080、8000 三个回环端口空闲，然后在项目根目录执行。

```bash
export S6_CHROMIUM_EXECUTABLE="/absolute/path/to/chrome"
export S6_PLAYWRIGHT_MODULE="/absolute/path/to/node_modules/playwright"
agent/.venv/bin/python scripts/verify_portal.py
```

脚本创建独立库、随机测试口令和 Agent 数据目录，使用 Mock 执行角色、退款、工单、对话审计与登录过期检查。结束后停止本轮服务和容器，汇总保存在本机 `work/s6-eval/<运行号>/portal-result.json`。详细结果见[登录模式完整验收](docs/RBAC_SELECTION_PROPOSAL.md#15-登录模式完整验收)。

## S5 无付费答辩演示

先激活锁定 Node 24.19.0 和 JDK 21，准备 Python 虚拟环境、前端依赖、本地 Maven 缓存和 MySQL 8.4.13 镜像。终端在项目根目录运行：

```bash
agent/.venv/bin/python scripts/run_s5_demo.py start main
```

看到 `S5 ready` 后打开 `http://127.0.0.1:5173/`，新建会话并点击「快递没收到，帮我退款并投诉」。用同一会话完成确认、刷新和坐席流转。启动器为每场创建独立库和 Fake 索引，并打印快照入口所需的运行目录。第二遍主线及三个对照的场景参数、核验步骤见 [S5 计划](docs/S5_PLAN.md#3-独立-mysql-与-mockfake-复现步骤)。Ctrl+C 停止本场应用，保留本场 MySQL 和证据。

## FAQ维护与索引恢复

页面的“FAQ维护”入口用于新增、查看、删除演示内容。新增须明确确认内容与来源；“已保存、待索引”不等于已经可用，只有匹配当前版本的同步完成后才参与回答。删除在Java事务提交时先使来源失效，再清理派生向量；清理失败仍不供新的检索使用。生成中的答复输出前复核，已通过最后复核的请求按原来源快照结束，历史引用继续保留。

受管集合默认`after_sales_faq_managed_v1`，与旧`after_sales_faq_demo_v01`隔离。Python默认目录为`work/faq-index/chroma`；模板中的相对路径`../work/faq-index/chroma`以`agent/`为工作目录。实际运行配置中的`FAQ_CHROMA_PATH`、Java/Python共同使用的Embedding型号、维度和集合名必须一致。不要覆盖已有真实`.env`或扫描旧目录来自动搬迁数据。

S7 生成的 `FAQ_CHROMA_URL` 使用独立 Chroma 服务器。清空该变量时使用前述嵌入式目录。下面的目录操作示例适用于嵌入式索引。独立服务的只读核对与备份见 [S7 FAQ 与数据保护](docs/S7_RUNBOOK.md#faq-与数据保护)。

`FAQ_INDEX_SYNC_ENABLED=false`是Java扫描器和Python写索引接口的默认值；普通启动不会因为已有FAQ源记录就自动调用文档Embedding。需要真实新增/重试同步时，在获准后明确为**两个进程**启用该项并重启；单独启动服务时须分别传入相同配置。开启后会对待同步记录和有限重试调用既定`text-embedding-v4`/1024维，可能计费。即使开关关闭，配置有效Key后发起FAQ查询仍可能产生查询Embedding费用。

首次初始化六条固定演示源时，先把Java连接到选定的演示/独立测试库，并保持同步关闭，再从仓库根执行：

```bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/seed_demo_faq.py \
  --java-url http://127.0.0.1:8080 --confirm-demo-seed
```

该脚本只通过Java写入`FAQ-DEMO-001`—`006`的权威源，保留`demo-policy-v0.1`和Markdown来源定位；不调用模型、不创建/重建向量索引。重复执行使用固定创建标识，不覆盖不同内容，也不复活已删除条目。若另行开启扫描器，它可能随后处理新保存的源，因此初始化时应明确核对开关。

源已保存但同步失败时，页面显示安全原因，可刷新状态并重试原记录；超时显示“结果待核对”，不宣称Python确定未写入。后台同目标最多自动派发3次，手动重试开启新的有限周期，沿用原目标，不重新创建FAQ。删除记录的重试只做清理，不恢复正文。FAQ列表/详情读取不触发同步或模型调用。

索引丢失或配置变更时，先核对权威源与显式目标目录。以下`check`不调用Embedding、不修改MySQL源，也不把向量反向当作源记录：

```bash
JAVA_BUSINESS_API=http://127.0.0.1:8080 PYTHONPATH=agent/src \
  agent/.venv/bin/python -m after_sales_agent.faq_index check \
  --path "$PWD/work/faq-index/chroma" --collection after_sales_faq_managed_v1
```

命令需使用与目标服务一致的模型/维度配置；没有自动加载`agent/.env`。源、集合、指纹或记录不一致会非零退出，不能把缺索引当成政策不支持。单个物理向量丢失时，可通过Java的`POST /api/faqs/{id}/sync-retry`受控重检原记录；同步开关关闭时只进入待处理，不会直接派发。即使原记录标为READY，显式请求重检仍会核对实际索引。

全量恢复使用**尚不存在的新目录和新集合**，不能指定当前目录、当前集合或旧演示集合。下列命令会发起真实文档Embedding，可能计费，只在明确获准后执行；`--confirm-paid-embedding`是独立于同步开关的费用确认，不能用`FAQ_INDEX_SYNC_ENABLED=false`推断该命令不会收费：

```bash
JAVA_BUSINESS_API=http://127.0.0.1:8080 PYTHONPATH=agent/src \
  agent/.venv/bin/python -m after_sales_agent.faq_index rebuild \
  --path "$PWD/work/faq-index/recovery-01" --collection after_sales_faq_recovery_01 \
  --confirm-paid-embedding
```

执行前载入已获授权的本地Key和既定模型配置，不输出密钥；`recovery-01`仅是新目标示例，已存在时必须另选未使用的目标。构建从Java读取当前源和墓碑，检查构建期间的源变化，生成`rebuild-manifest.json`，不删除任何既有集合。完成后可对同一新目标运行`check`核对。

切换时先暂停服务并核对manifest，再把Python目录及Java/Python集合、模型/维度配置一起切到该目标；重新启动后逐条显式调用`sync-retry`确认新的目标回执。已有相同不可变内容的重建向量可复用，仍需核对revision/元数据。普通扫描器只处理当前配置已指向的任务，**改变fingerprint不会自动把整库旧记录改成新目标并重新向量化**；未显式恢复的旧目标记录不会被当作当前有效来源。切换及恢复完成前，FAQ可能明确不可用，不提供在线无中断发布保证。

## 核心 API

| 调用方 | 路由 | 用途 |
|---|---|---|
| Web → Java | `POST /api/agent/sessions`；`GET /api/agent/sessions` | 新建会话；分页目录 |
| Web → Java | `GET /api/agent/sessions/{thread_id}` | 只读历史/审批/任务状态，after_sequence/limit分页 |
| Web → Java | `POST /api/agent/chat` | 提交消息，返回 SSE |
| Web → Java | `POST /api/agent/resume` | 确认或取消退款 HITL |
| Web → Java | `POST/GET /api/faqs`；`GET/DELETE /api/faqs/{id}` | 新增、列表、详情及逻辑删除演示FAQ；仅MySQL模式 |
| Web → Java | `POST /api/faqs/{id}/sync-retry` | 核对/重试原索引目标，不编辑或恢复已删除内容 |
| Java → Python | `POST /internal/faq-index/sync` | 版本/哈希/索引指纹绑定的增量写入或清理 |
| Python → Java | `GET /internal/faqs/{id}/source`；`POST /internal/faqs/validate` | 读取权威源与批量核验有效候选/输出引用 |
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

`business-mysql`使用MySQL 8.4.13、MyBatis-Plus 3.5.17和Flyway。V5新增FAQ源表，V6追加退款生命周期和操作回执，V7新增工单事项及补充记录。Flyway会自动向所选库执行待应用迁移。**S4启动和集成验证须显式选择全新的独立库，避免默认配置指向需保留的原演示库。**

1. 准备本地 MySQL 配置：

   ```bash
   test -f .env.mysql.s4 || cp .env.mysql.example .env.mysql.s4
   ```

2. 为本机 `.env.mysql.s4` 配置新的Compose项目、数据卷、独立端口和 `after_sales_s4_verify_<后缀>` 数据库，核对JDBC目标后启动：

   ```bash
   MYSQL_ENV_FILE="$PWD/.env.mysql.s4" ./scripts/run-mysql-demo.sh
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

私有单仓库：[RBWNB/ecom-after-sales-agent](https://github.com/RBWNB/ecom-after-sales-agent)。Java/Python/Vue及文档一起维护；每个逻辑更新检查差异、运行相关验证，再按目标分支提交 Conventional Commits。v1.0 发布在独立 release/v1.0 分支。不要提交本地.env、SQLite、work、原始SSE、依赖或构建结果。当前没有CI，提交不等于自动验收。

S2实际通过Python64项、Java单元12项及MySQL集成5项、前端19项与构建；Mock内存/MySQL各8项、同状态重启与Safari历史/HITL交互通过。详细命令、证据及边界见[S2_REPORT](docs/S2_REPORT.md)。本机S2独立库为after_sales_s2_verify，配置.env.mysql.s2；需要复现时将MYSQL_ENV_FILE显式指向该配置，默认.env.mysql仍是需保留的原库。

会话清理只作用于AGENT_CHECKPOINT_DB指定SQLite；默认30天，启动及每小时扫描。过期预检仍受待确认保护，不能用清理伪造取消；UNKNOWN保留原信息，自动写入恢复另列任务。新版本首次启动为已有SQLite建立.pre-s2.bak备份；备份和数据库一样按私密本地数据保存。

## 当前限制与下一切片

真实 Qwen Plus 与 DashScope Embedding 调用需要本地百炼账号、可用区域和 API key；若未配置，FAQ 检索/证据核验会安全失败关闭。`business-mysql` 可选业务模式已跑通，但尚未做并发压力或单轮 SSE 响应时间基准；小规模真实模型调用日志已完成逐ID/逐UUID对账，见LIVE_REPORT。`ai_llm_call_log.duration_ms` 是单次外部模型调用耗时，不能直接证明开题中的“单次对话平均响应时间≤3 秒”；该指标需要从请求入口到 SSE 完成另行测量。

## 小规模真实联调：先无付费准备

C31已授权的准备实现及Python182项离线验证见[准备报告](docs/S2_S3_LIVE_PREPARATION_REPORT.md)。生成草案和只读检查可以从根目录执行：

~~~bash
agent/.venv/bin/python scripts/prepare_live_acceptance.py
agent/.venv/bin/python scripts/prepare_live_acceptance.py --check /absolute/path/to/manifest.json
agent/.venv/bin/python scripts/run_live_acceptance.py --manifest /absolute/path/to/manifest.json
~~~

将占位路径替换为生成的manifest。prepare只写work/live-preparation中的未授权草案/空凭据模板，不读/source旧.env，不创建真实库/索引或启动服务；run脚本默认也只检查。真实分支须单独的serve/付费确认开关、完整审批、干净并冻结的HEAD及显式独立数据库环境；普通run-demo入口不会自动启用验收控制。

C32确认7场景及独立库受控写入，C33要求总费用不超过10元；C34给定dashscope.aliyuncs.com（官方北京接入）且仅授权从agent/.env读取DASHSCOPE_API_KEY。受控入口已补每HTTP最坏费用预留、成功usage最高费率结算上界及未知停派发；不足下一次预留时提前停止，不靠延迟账单硬停，也不控制同Key其他进程。235项离线回归通过，公式和边界见准备报告第5节。每个日志checkpoint仅证明日志前提，业务/来源/浏览器断言仍独立核对，不自动进入S6。

L2政策误触预检已按[修改计划](docs/L2_REFUND_GUARD_FIX_PLAN.md)修复并通过243项Python离线回归；真实Qwen补验尚未执行，原真实失败报告保持。

C36真实补验与最新修复见[报告第7—8节](docs/S2_S3_LIVE_REPORT.md#7-c36第二次补验l2l7实际结果)。L2—L6已完成小规模真实工程验证和日志对账；成功工单只发布Java回执与坐席待办，271项Python及真实checkpoint回放通过。修复版L7完整真实复验待额度安排，S6语义/性能指标仍未完成。上述早期“未验收”说明保留其阶段性质，当前进度以最新报告为准。

最新结论（2026-11-05）：L1—L7小规模真实工程场景已分批通过，费用上界0.325583元；完整Python284项通过。C37末轮原验收器日志假设拒绝保留，后续纯门禁对同一封存真实日志/checkpoint独立复核通过，没有补假调用或解除halt。服务已关闭，MySQL/证据保留。阶段历史“未验收/待复验”说明不代表当前状态，详见[最终报告](docs/S2_S3_LIVE_REPORT.md#10-最终独立复核与本次结论2026-11-05)。S6泛化和性能仍按该阶段范围推进。
