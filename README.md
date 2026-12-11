# 智能电商售后客服系统

> 基于大语言模型与 LangGraph 的电商售后客服系统：AI 负责理解诉求、检索政策、编排工具，业务规则和数据安全由 Java 服务端把关，退款等关键操作必须经用户确认后才执行。

![Java 21](https://img.shields.io/badge/Java-21-orange)
![Spring Boot](https://img.shields.io/badge/Spring%20Boot-3.5-6DB33F?logo=springboot&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C)
![Vue](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white)

## 项目简介

这是一个模拟完整电商售后场景的项目：客户在聊天窗口里说"快递没收到，帮我退款并投诉"，系统会查询订单和物流、检索售后政策并给出带引用的回答，符合退款条件时生成退款草稿，等客户明确确认后才真正提交；客户明确要求投诉或转人工时，系统创建工单或进入人工排队，由坐席领取后实时聊天。

系统由三个服务组成：Vue 前端、Java 业务服务、Python 智能体，MySQL、Chroma 和 Redis 由 Docker Compose 提供。默认使用 Mock 模型，不需要任何 API Key 就能离线跑通全部流程。所有订单、物流、退款均为合成演示数据，不接真实支付和物流。

## 功能特性

**客户端**

- 订单 / 物流查询，多轮对话，会话历史刷新和重启后可恢复
- FAQ 政策问答：RAG 检索 + 证据支持度分级 + 原文引用
- 文档知识问答：混合召回 + 来源卡原文引用 + 追问，受控多跳跨文档推理逐结论核验（能力默认关闭）
- 退款预检 → 草稿确认（HITL）→ 幂等提交，金额由服务端计算，客户只能改原因和备注
- 明确投诉自动建单，支持"退款并投诉"组合诉求，确认后返回双回执
- 会话内申请转人工，排队等待坐席接入
- 退款确认卡置顶固定并带阶段进度视图，关键操作不会被消息流刷走
- 移动端窄屏与无障碍细节修正，退款事实与恢复入口更清晰

**坐席端**

- 共享工单队列，推进工单状态（待处理 → 处理中 → 已处理）
- 实时人工接待：领取排队会话、查看授权上下文、与客户双向文字聊天
- 人工退款表单：接待中代客发送 / 撤回退款表单，顾客在原会话确认，金额仍由服务端计算
- 统一退款审核：人工表单与 AI 渠道的申请进入同一队列，可领取、通过、驳回、退回补充，批准前复验规则与事实
- 结束接待后客户可继续 AI 咨询

**管理端**

- 客户 / 坐席账号管理（Sa-Token 登录，角色隔离）
- 跨用户对话记录分页查阅，每次查阅写入审计
- 日志中心：登录、业务操作、智能体运行、模型调用四类日志分页查询，运行可关联调用明细与公开执行事件，读取留审计
- 文档知识库：TXT / MD / DOCX / PDF 上传、禁网容器解析与预览确认、父子分块整版发布、版本管理与逻辑删除
- FAQ 知识库维护：新增、查看、删除，向量索引增量同步与失败重试

## 系统架构

```mermaid
flowchart LR
    U["Vue 3 前端<br/>客户 / 坐席 / 管理员"] -->|"HTTP / SSE / WebSocket"| J["Java 业务服务<br/>Spring Boot WebFlux"]
    J -->|"SSE 事件代理"| A["Python 智能体<br/>FastAPI + LangGraph"]
    A -->|"内部工具调用"| J
    J --> DB[("MySQL 8.4<br/>订单 / 账号 / 退款 / 工单")]
    J --> RD[("Redis 7.4<br/>父段缓存 / 验证码，可重建")]
    A --> CH[("Chroma<br/>FAQ / 文档向量索引")]
    A --> SQ[("SQLite<br/>会话 checkpoint")]
    A -.->|"可选，默认 Mock"| LLM["Qwen / DashScope"]
```

几个关键设计：

- Java 是唯一的业务权威端：订单归属、退款资格和金额都由 Java 校验计算，模型和前端传什么都不能直接改业务数据
- 模型只输出结构化计划，由代码守卫校验依赖、参数和授权后再执行工具，退款提交必须经过用户显式确认
- FAQ 的证据核验与业务核验相互独立，回答引用必须来自本轮检索到的真实原文
- 写入操作带幂等键和审计，结果未知时暂停等待核对，不自动重提
- 人工与 AI 两渠道退款共用同一审核队列，顾客补充产生版本，批准前在订单锁内复验金额与规则
- 文档解析在禁网、只读、无特权的 Linux 容器内执行；知识结论逐条门禁，缺证移除、冲突失败关闭，输出前 Java 最后复核
- Redis 只做可重建的父段缓存和登录验证码挑战/一次性 ticket，不承载会话状态、向量或消息队列

## 技术栈

| 层 | 技术 | 版本 |
| --- | --- | --- |
| 前端 | Vue 3 + Element Plus + Vite | 3.5 / 2.14 / 8.3 |
| 业务服务 | Spring Boot WebFlux + MyBatis-Plus + Sa-Token + Flyway | 3.5.16 / 3.5.17 / 1.46 |
| 登录验证码 | tianai-captcha（SLIDER，Apache-2.0） | 1.5.6 |
| 智能体 | FastAPI + LangGraph（SQLite checkpoint） | 0.143 / 1.2 |
| 存储 | MySQL（业务数据）+ Chroma（FAQ / 文档向量）+ Redis（父段缓存 / 验证码） | 8.4.13 / 1.5.9 / 7.4.12 |
| 模型 | Qwen Plus + text-embedding-v4（可选，默认 Mock） | DashScope |
| 运行时 | JDK 21 · Python 3.13.16 · Node 24.19.0 | 见 `.python-version` / `.nvmrc` |

## 快速开始

### 环境要求

- macOS（Apple Silicon）+ Docker Desktop：发布镜像固定为 ARM64，其他平台需自行替换镜像
- JDK 21、Python 3.13.16（由 uv 管理）、Node 24.19.0（可用 `nvm use`）、uv、npm
- 首次安装需要联网下载依赖和镜像

### 1. 克隆并安装依赖

```bash
git clone -b release/v1.0 https://github.com/RBWNB/ecom-after-sales-agent.git
cd ecom-after-sales-agent

uv sync --project agent --frozen
npm --prefix web ci
```

如果 uv 没有自动准备好 Python 3.13.16，先自行安装该版本再重试。

### 2. 初始化配置与凭据

```bash
test -e .env || cp deploy/release.env.example .env
./scripts/release-v1.sh init
```

`init` 会在 `data/secrets/` 下生成 MySQL 口令、服务间凭据和初始管理员口令，重复执行不会覆盖已有凭据。默认端口被占用时，修改根目录 `.env` 即可。

### 3. 启动基础设施

```bash
docker compose up -d --wait --wait-timeout 120
```

启动 MySQL、Chroma 和 Redis 并等待健康检查通过。业务表由 Java 启动时通过 Flyway 自动创建或升级，迁移与逐版说明集中在 [db/migrations.sql](java-business-api/src/main/resources/db/migrations.sql)。

### 4. 启动三个应用

开三个终端，按顺序启动，等上一个就绪再启动下一个：

```bash
./scripts/release-v1.sh agent   # Python 智能体
./scripts/release-v1.sh java    # Java 业务服务（首次会下载 Maven 依赖）
./scripts/release-v1.sh web     # Vue 前端
```

### 访问地址

| 服务 | 地址 |
| --- | --- |
| 前端入口 | http://127.0.0.1:5173/ |
| Java API | http://127.0.0.1:8080/ |
| Agent 健康检查 | http://127.0.0.1:8000/health |
| MySQL | 127.0.0.1:3309，库名 `after_sales_v10` |
| Chroma | http://127.0.0.1:8001/ |
| Redis | 127.0.0.1:6379，父段缓存 + 登录验证码票据，可随时重建 |

### 默认账号与演示流程

1. 用 `admin` 登录管理后台，初始口令查看 `cat data/secrets/admin_password`
2. 管理员创建客户和坐席账号；把客户绑定到 `demo-user`，即可使用内置的合成订单
3. 另开一个浏览器（或无痕窗口）登录客户，发送"快递没收到，帮我退款并投诉"：先出现金额只读的退款草稿，确认后拿到退款 + 工单双回执，刷新页面数据仍在
4. 客户在同一会话里申请人工；登录坐席，在"人工接待"领取会话即可实时聊天，也可以在共享队列里推进工单状态
5. 坐席在接待中发送人工退款表单，或在"退款审核"领取队列（通过 / 驳回 / 退回补充）；管理员在"日志中心"查看四类日志
6. 管理员在"知识库"上传文档并确认发布；按下文开关启用知识能力后，客户可问文档问题并拿到来源卡与追问

### 登录验证码

登录模式默认启用 tianai-captcha 的 **SLIDER 滑块拼图**。Java 生成背景图和拼图块，浏览器完成拖动后由 Java 校验位置，校验成功签发一次性 ticket，登录接口在密码校验前消费该 ticket。

- `AFTER_SALES_AUTH_CAPTCHA_ENABLED` 默认 `true`；`scripts/verify_portal.py`、S6、知识库等离线/测试启动器显式设为 `false`。
- `AFTER_SALES_AUTH_CAPTCHA_STORE=local|redis`；S7 手动模式由 `scripts/s7.py` 设为 `redis`，使用现有的 `127.0.0.1:6379`。`local` 只用于单实例测试/离线。
- 挑战数据和 ticket 的 TTL 都是 120 秒，读取后立即删除；Redis 故障时登录返回 503，不降级放行。
- `full` C89 全栈回放由 `scripts/s7_full_stack.py` 显式关闭验证码，避免历史验收依赖 Redis；S7 手动模式才是本次的验证码目标。
- 当前 Sa-Token 会话仍在 Java 内存，Redis 只解决验证码状态；没有实现 Java 多实例会话共享。

## 默认 Mock 与真实模型

发布入口默认使用确定性 Mock 模型，并主动清除环境里的 API Key，整个演示离线运行、不产生任何费用。此模式下 FAQ 证据核验会显示"不可用"，属于预期行为，FAQ 来源维护不受影响。

要接入真实 Qwen 和 DashScope Embedding，使用开发入口配置 `agent/.env`（Embedding 调用会计费），具体配置见[架构文档](docs/ARCHITECTURE.md)。仓库还保留了无需 Docker 的内存演示入口 `./scripts/run-demo.sh`（固定演示身份），适合快速体验 AI 对话流程。

## 文档知识能力开关

文档知识能力默认关闭，索引发布、检索回答、多跳补查各有独立开关：Java 侧 `knowledge.enabled` / `knowledge.answer.enabled` / `knowledge.multihop.enabled` 与 Agent 侧 `KNOWLEDGE_ANSWER_ENABLED` / `KNOWLEDGE_MULTIHOP_ENABLED` 须两端一致，且要求登录模式。关闭回答时保留单轮来源卡，关闭多跳时仍可单轮核验；索引"已发布"不等于可回答。当前回答路径只允许 Mock，真实模型调用须另行授权，不能靠打开开关启动付费调用。配置与验收边界见[知识库实施记录](docs/KNOWLEDGE_RAG_REPORT.md)。

## 目录结构

```
├── web/                  # Vue 前端：客户聊天、坐席工作台、管理后台
├── java-business-api/    # Java 业务服务：权限、事务、Flyway 迁移、WebSocket
├── agent/                # Python 智能体：LangGraph、RAG、知识子图、工具执行、checkpoint
├── scripts/              # 启动、验证与评测脚本
├── deploy/               # 端口模板、部署配置与禁网解析镜像
├── docs/                 # 架构、决策记录与阶段报告
└── docker-compose.yml    # 唯一 Compose，MySQL + Chroma + Redis
```

## 常见问题

- **端口被占用**：修改根目录 `.env` 里的端口；多套实例并行时给每套设置不同的 `COMPOSE_PROJECT_NAME` 和空闲端口。
- **重启后要重新登录**：Java 登录态在内存中，重启或过期后重新登录即可；验证码挑战/票据也在 Redis 短 TTL 内失效，重做一次滑块即可。对话、退款、工单都持久化在 MySQL / SQLite 里，不会丢。
- **如何停止**：三个应用终端分别 Ctrl+C，再 `docker compose stop` 停基础设施。数据全部保存在 `data/` 目录，备份与恢复见 [S7 操作手册](docs/S7_RUNBOOK.md)。

## 更多文档

| 文档 | 内容 |
| --- | --- |
| [v1.0 版本说明](docs/RELEASE_V1.0.md) | v1.0 功能范围、环境基线与验收记录 |
| [客服退款表单与统一审核](docs/STAFF_REFUND_REVIEW_REPORT.md) | v1.1 人工表单、审核队列与验收证据 |
| [管理员日志中心](docs/ADMIN_LOG_CENTER_REPORT.md) | v1.1 四类日志、关联明细与读取审计 |
| [文档知识库实施记录](docs/KNOWLEDGE_RAG_REPORT.md) | v1.2 导入、父子分块、混合召回、受控多跳与真实小批边界 |
| [架构基线](docs/ARCHITECTURE.md) | 技术版本、图流程、API 与数据库设计 |
| [项目范围](docs/PROJECT_BRIEF.md) | 需求、MVP 与完成状态 |
| [S7 操作手册](docs/S7_RUNBOOK.md) | 部署、备份与恢复 |
| [AGENTS.md](AGENTS.md) | 开发约定与文档阅读顺序 |

## 说明

- 本项目为毕业设计演示系统，所有业务数据均为合成数据，退款不涉及真实资金
- 默认只绑定本机回环地址，公网部署需要自行补充 HTTPS、会话与多实例方案
- 版本以 tag 标记：`v1.0.0` 为首发基线，`v1.1.0` 新增人工退款审核与日志中心，当前 `v1.2.0` 新增文档知识库（导入 / 父子分块 / 混合召回 / 受控多跳）、Redis 父段缓存与移动端体验修正

## 演示组一次启动（S7）

已有命名卷演示实例可用下面的命令同时管理 MySQL、Chroma、Redis；Vue / Java / Agent 仍手动启动。仓库只保留根目录一份 Compose，启动与恢复脚本按模式读取同一文件。

```bash
python3 scripts/s7.py up
python3 scripts/s7.py status
```

默认回环端口 3309 / 8001 / 6379，Redis 提供可重建父段缓存和登录验证码票据。`docker compose up` 用于上文发布版的 `after-sales-v10` / `data` 布局，不能当作命名卷实例的替代命令。旧配置迁移及备份恢复见 [S7 操作手册](docs/S7_RUNBOOK.md#统一配置与旧入口迁移c107)。

## 日常 IDE 开发（5173 / 8080 / 8000）

用这套启动方式体验新版「我的订单」「店铺客服」和聊天照片。VS Code 管理 Vue 和 Agent，IDEA 管理 Java，Docker Desktop 保持基础设施运行。

| 服务 | 启动入口 | 本机地址 |
| --- | --- | --- |
| Vue | VS Code 的 **Storefront Dev · Web (5173)** | [5173 登录页](http://127.0.0.1:5173/) |
| Agent | VS Code 的 **Storefront Dev · Agent (8000)** | [Agent 健康检查](http://127.0.0.1:8000/health) |
| Java | IDEA 的 **AfterSalesApplication** | [Java 登录模式](http://127.0.0.1:8080/api/auth/mode) |

### 1. 准备依赖和开发数据目录

1. 打开 Docker Desktop，等待 Docker Engine 就绪。
2. 在 VS Code 选 **File → Open Folder…**，打开包含 `web/`、`agent/` 和 `java-business-api/` 的仓库根目录。通过 **Terminal → New Terminal** 打开终端，确认终端所在目录是仓库根目录。
3. 首次使用时，安装项目依赖。如果使用 nvm，先运行 `nvm use`。用 `node -v` 确认是 `v24.19.0`。

   ```bash
   uv sync --project agent --frozen
   npm --prefix web ci
   ```

4. 启动 S7 基础设施，再生成日常开发配置。S7 的 MySQL、Chroma、Redis 已就绪时，直接运行第二条命令。若已经用「快速开始」启动发布版 Compose，两套栈默认会占用同一组基础设施端口，先停止发布版容器再启动 S7。

   ```bash
   python3 scripts/s7.py up
   python3 scripts/storefront_dev.py prepare
   ```

   第一次 `prepare` 会创建独立的 `after_sales_storefront_dev` 库，并在 `work/storefront-dev/` 生成 Java 配置和体验账号口令。重复执行会沿用该目录已有的口令。

### 2. 在 VS Code 启动前端和 Agent

1. 按 **⌘⇧P** 打开命令面板，输入并选择 **Tasks: Run Task**。也可从顶部菜单 **Terminal → Run Task…** 进入。
2. 选择 **Storefront Dev · Web + Agent**。VS Code 会打开两个任务终端。只重启其中一个服务时，分别选择 **Storefront Dev · Web (5173)** 或 **Storefront Dev · Agent (8000)**。
3. 前端终端出现 `http://127.0.0.1:5173/`，Agent 终端出现 `Uvicorn running on http://127.0.0.1:8000` 后，打开 [Agent 健康检查](http://127.0.0.1:8000/health)，确认返回 `status: ok`。`model_provider` 会显示当前 Agent 使用的模式，仓库提供的 VS Code 启动任务默认使用 `mock`。5173 的 API 请求由 Vite 转发到 Java 8080。

### 3. 在 IDEA 启动 Java

1. 选 **File → Open…**，打开仓库里的 `java-business-api/`，等待 IDEA 导入 Maven 项目并解析依赖。
2. 选 **File → Project Structure… → Project**，确认项目 SDK 是 **JDK 21**。打开 [AfterSalesApplication.java](java-business-api/src/main/java/edu/demo/aftersales/AfterSalesApplication.java)。如果运行配置列表还没有 **AfterSalesApplication**，用类名旁的绿色三角创建它。
3. 首次配置时，进入 **Run → Edit Configurations…**，选中 **AfterSalesApplication**。展开 **Modify options → Add VM options**，填入下面这条。已有 `spring.config.additional-location` 时把它替换成这条，其他 VM 参数保留。这里的 `$PROJECT_DIR$` 是 IDEA 打开的 `java-business-api/`。

   ```text
   -Dspring.config.additional-location=file:$PROJECT_DIR$/../work/storefront-dev/java.properties
   ```

4. 点 **OK** 保存。以后直接在 IDEA 右上角运行 **AfterSalesApplication**。在 Run 控制台看到 `Netty started on port 8080` 后，打开 [Java 登录模式](http://127.0.0.1:8080/api/auth/mode)，确认返回 `mode: sa-token` 和 `captcha_enabled: true`。首次启动会自动用 Flyway 创建业务表。

### 4. 首次导入体验订单和账号

已有体验订单时可以跳过本节。新建开发库时，执行一次以下操作。

1. 在 IDEA 停止 **AfterSalesApplication**。进入 **Run → Edit Configurations…**，选中该配置，在 **Program arguments** 加入 `--after-sales.auth.captcha.enabled=false`。保留上一步设置的 **VM options**。
2. 启动 Java。控制台出现 8080 监听后，回到 VS Code 的普通终端，在仓库根目录执行 `python3 scripts/storefront_dev.py seed`。看到 `Demo orders and accounts ready` 后即完成导入。
3. 停止 Java，删除第 1 步追加的参数，再启动同一个运行配置。打开 [Java 登录模式](http://127.0.0.1:8080/api/auth/mode)，确认 `captcha_enabled` 已恢复为 `true`。

### 5. 登录新版页面并测试本地照片

1. 在 VS Code 内置浏览器或普通浏览器打开 [5173 登录页](http://127.0.0.1:5173/)。打开仓库中的 `work/storefront-dev/login.txt`，用 `buyer-lin` 及对应口令登录并完成滑块验证。
2. 登录后会进入「我的订单」。在任一订单上点击「联系店铺客服」，再点击「选择照片」，确认预览后点击「发送照片」。刷新聊天窗口可核对图片是否仍能读取。
3. 如需同时看坐席端，用另一个浏览器配置或无痕窗口登录 `qinghe-one` 或 `muchuan-one`。同一浏览器配置的多个普通标签页共享登录状态。

聊天照片保存在 `work/storefront-dev/chat-photos/`，Agent 会话保存在 `work/storefront-dev/checkpoints.sqlite`。日常环境使用 Mock，FAQ 向量同步关闭。配置、口令、图片和会话均在 Git 忽略的 `work/` 中。

商品图和头像默认保存在 `work/storefront-dev/media/`。已有日常环境从旧版更新后，在仓库根目录执行 `python3 scripts/storefront_dev.py prepare`，再从 IDEA 重启 **AfterSalesApplication**。Flyway 会追加 V20，原账号仍可登录。坐席在「本店商品」展开商品后更新主图，也可通过顶部账号按钮编辑头像。顾客在「我的」更换头像，并可在本人订单及聊天中看到商品图。

日常环境可通过私有 `work/storefront-dev/media.properties` 单独切换商品图和头像的存储。原来的 **AfterSalesApplication** 启动项继续读取 `java.properties`，`prepare` 会保留这份私有覆盖配置。OSS 模式在覆盖文件设置 `after-sales.portal-media.storage=oss`，并用 `spring.config.import=file:<本机私有 OSS 环境文件的绝对路径>[.properties]` 导入凭证。该凭证文件只保留 `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET` 和可选的 `OSS_SESSION_TOKEN`。切换已有商品图或头像的环境前，需先将这些图片按原对象键复制到目标存储并校验读取。聊天照片的存储按自身配置运行。

| 遇到的问题 | 从哪里检查 |
| --- | --- |
| 5173 还是旧的「演示客户」界面 | 查看 **AfterSalesApplication** 的 VM options 是否指向 `work/storefront-dev/java.properties`。重启后刷新 5173，以 `buyer-lin` 重新登录。 |
| 前端打开了，登录提示服务不可用或 API 返回 502 | 先打开 [Java 登录模式](http://127.0.0.1:8080/api/auth/mode)；连不上时检查 IDEA 的 Run 控制台。 |
| 可以登录，但历史或智能客服报错 | 打开 [Agent 健康检查](http://127.0.0.1:8000/health)，检查 VS Code 的 Agent 任务终端。 |
| 滑块加载失败 | 确认 Docker Desktop 的 S7 Redis 容器已启动，回环端口是 6379。 |
| 启动项提示端口已占用 | 在相应 IDE 中停止同端口的旧进程，再启动所需服务。 |
| Web 任务找不到 `npm` | 如果用 nvm，从已经执行 `nvm use` 的终端运行 `code .` 打开仓库。也可在该终端直接执行 `npm --prefix web run dev -- --port 5173 --strictPort`。 |

### 顾客多店订单联调

登录顾客可从自己的模拟订单打开店铺客服，查询订单或物流，从「客服消息」恢复会话。启用此阶段的独立部署使用 `AFTER_SALES_CUSTOMER_ORDERS_ENABLED=true`，需要登录模式、V14 和与该业务库配套的独立 Agent 状态。管理员创建坐席时选择一家店，也可在账号列表调店。顾客可从登记店铺的订单转人工，同店坐席共享等待记录，领取后由一人接待。调店时仍在接待的顾客回到原店等待队列。待确认退款以只读历史卡显示。

本机复跑使用已配置的 Java 21、仓库锁定的 Node、Agent 虚拟环境、本地 MySQL 8.4.13 镜像、Chrome 和 Playwright。先构建 Java JAR，再执行以下命令；将两个浏览器环境变量指向本机安装。启动器运行 Mock、创建独立库和两名模拟顾客。通过后访问终端打印的网址，用所示私有文件里的顾客账号登录。同目录的 `staff-login.txt` 保存本次管理员、两名青禾坐席、一名木川坐席和顾客的登录资料。可用 `--base-port` 指定连续三个端口的起点。

~~~bash
java-business-api/mvnw -f java-business-api/pom.xml -DskipTests package
export S6_CHROMIUM_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
export S6_PLAYWRIGHT_MODULE="$PWD/work/c78-browser/node_modules/playwright"
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --serve
~~~

仅做验收时去掉 `--serve`。启动器退出时停止本次服务及数据库容器，运行目录和卷保留。旧的可点击静态原型仍位于 `/prototype/customer/`。

### 聊天照片

顾客在已登记店铺的订单会话中可上传一张 JPEG、PNG 或 WebP 照片，单张最多 5 MiB。照片保存到私有存储，本店负责该会话的坐席接入后可查看。Java 核对顾客订单和会话，校验实际格式、限制原始像素数与输出尺寸，重编码以清除原文件元数据。图片不进入模型，附件与会话一起恢复。按既有会话保留规则到期后，Java 先停止提供访问，再清理对象。

登录模式运行 V19 及以上迁移，且启用 `AFTER_SALES_CUSTOMER_ORDERS_ENABLED=true`。手动启动 Java 时可使用以下配置。OSS 凭证由 Java 启动环境或部署密钥管理器注入，环境变量名为 `OSS_ACCESS_KEY_ID` 和 `OSS_ACCESS_KEY_SECRET`，使用 STS 时还需 `OSS_SESSION_TOKEN`。Bucket 保持私有，RAM 仅授权业务前缀 `chat-attachments/*` 的对象读、写、删除。商品图、头像可在未来使用同一 Bucket 下各自的前缀与读权限策略。

~~~bash
export CHAT_ATTACHMENTS_ENABLED=true
export CHAT_ATTACHMENTS_STORAGE=oss
export CHAT_ATTACHMENTS_BUCKET=after-sale-agent
export CHAT_ATTACHMENTS_REGION=cn-beijing
~~~

无需访问 OSS 的验收沿用上面的浏览器环境变量和 Java 构建步骤，运行：

~~~bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --attachments --serve
~~~

#### 独立 OSS 联调

日常 IDE 配置使用本地存储。需要连真实 OSS 时，从仓库根目录运行下面的独立入口。它使用与日常开发不同的端口、MySQL 库、Agent 会话和 `chat-attachments/smoke/<运行编号>/` 对象前缀。现有 5173、8080 和 8000 可以继续运行。

1. 在私有的 `agent/.env` 中设置 `OSS_ACCESS_KEY_ID` 和 `OSS_ACCESS_KEY_SECRET`。使用临时凭证时同时设置 `OSS_SESSION_TOKEN`。当前目标是北京地域 `cn-beijing` 的私有 Bucket `after-sale-agent`。
2. 确认 JDK 21、项目锁定的 Node 版本和 Docker Desktop 可用。以下示例把 Playwright 装在 Git 忽略的 `work/` 下，并使用 macOS 默认位置的 Chrome。已有 Playwright 或 Chrome 安装时，可将环境变量指向实际路径。

~~~bash
npm install --prefix work/storefront-dev/browser playwright
export S6_PLAYWRIGHT_MODULE="$PWD/work/storefront-dev/browser/node_modules/playwright"
export S6_CHROMIUM_EXECUTABLE="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
./java-business-api/mvnw -f java-business-api/pom.xml -DskipTests package
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py \
  --attachments --oss-attachment-env agent/.env --base-port 18530
~~~

脚本只将 OSS 字段注入验收用 Java，以一张合成图片验证上传、读取、跨店隔离和对象清理。成功时终端显示「两端照片、跨店隔离、重试与清理验收通过」，失败时可在终端提示的独立运行目录查看 `java.log` 中的 OSS 状态码和错误类别。脚本结束后会停止联调服务。若示例端口已占用，可把 `--base-port` 改为一组连续三个空闲端口的起点。

#### 商品主图与头像联调

沿用上面的 Java 构建、Chrome 和 Playwright 环境变量。本地验收同时跑聊天照片回归，OSS 验收为每类上传一张合成图片。

~~~bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py \
  --product-media --attachments --base-port 18540
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py \
  --product-media --oss-media-env agent/.env --base-port 18560
~~~

OSS 仅访问 `product-images/smoke/<运行编号>/` 和 `user-avatars/smoke/<运行编号>/`，凭证需有对应对象的读、写和删除权限。两个验收命令均使用独立端口和数据库。
