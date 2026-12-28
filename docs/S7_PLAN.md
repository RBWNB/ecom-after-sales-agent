# S7 环境对齐与部署方案草案

**历史方案**　C89 为早期全栈验收，C90 改由宿主机启动应用。C107 后使用[统一 Compose](../docker-compose.yml)运行 MySQL、Chroma、Redis。实际命令见 [S7 操作手册](S7_RUNBOOK.md)。

2026-12-01 · **C89 已确认环境并完成本机实施与验收**。使用现有 macOS ARM 电脑，16 GiB 内存，磁盘充足，具备安装权限与 Docker Compose。仅本机回环 HTTP，不配置域名或证书。使用新的合成库和会话，历史数据迁移留待另议。S7 聚焦部署、演示、恢复和交付证据。下列调查保留为设计时基线，远程和原生备选为设计记录。[C89 决策](DECISIONS.md#1-已确认决策) · [S7 操作手册](S7_RUNBOOK.md) · [实施与验收](S7_REPORT.md)

## 1. 部署基础调查

核对基线 `f477e54`。业务实现为 `3139c7a`，`f477e54` 增加登录模式完整验收脚本及记录。本轮只读复核两次本地浏览器验收的汇总及两份 Java 测试计数。两次都有一笔模拟退款、两张已处理工单，管理员会话和消息各读两页，四次分页读取各有一条成功审计。Java 独立升级库 1 项及当前库 52 项合计 53 项通过，零失败、错误和跳过。[登录模式完整验收](RBAC_SELECTION_PROPOSAL.md#15-登录模式完整验收)

| 范围 | 已具备及证据边界 | S7 需交付或复核 |
|---|---|---|
| Web | Vue/Vite 已有 `npm ci`、`npm run build` 及本地产物 `web/dist`。Node 24.19.0、`package-lock.json` 为构建基线。浏览器调用相对路径 `/api`，本机由 Vite 开发代理转发。C88 已验证角色、分页、短期会话过期及刷新恢复。 | 打包静态产物并验证同源入口、HTTPS Cookie 和真实代理下的 SSE。Node 用于构建和浏览器验收。 |
| Java | JDK 21，Maven Wrapper 3.9.16，Spring Boot 3.5.16/WebFlux。现有入口是 `spring-boot:run`，默认监听 `127.0.0.1:8080`。Java 负责登录、角色、业务规则和 JDBC。 | 以 Wrapper 构建可执行 JAR，运行时仅提供 JRE。容器内显式配置绑定地址及 Agent URL。补最小就绪探测。 |
| Python | Python 精确锁定 3.13.16，按 `uv.lock` 执行 `uv sync --frozen`，通过 `PYTHONPATH=src` 运行 `after_sales_agent.api:app`，本机使用 Uvicorn `127.0.0.1:8000`。 | 在目标 OS/CPU 验证运行时与锁定依赖可安装，尤其是 Chroma 的平台依赖。独立构建新环境，固定一个 Uvicorn worker。 |
| MySQL、模式隔离 | `compose.mysql.yml` 只运行 MySQL 8.4.13，命名卷及健康探测已具备，本机端口只绑定回环。当前代码 `business-mysql` 在 demo 模式应用 V1–V7，登录模式额外加载 `db/portal` 的 V8，添加 `portal_account` 和 `sys_operation_log.actor_id`。V2、V4 注入合成订单与物流。本机通过空库 V1–V8 和独立 V7 升级回归。历史原演示库按记录保留 V1–V4。 | 新建独立登录库、Compose 项目和卷，同一库不切换模式。保留既有迁移校验和，在目标环境复核空库、重启重复启动和隔离 V7 副本升级。Flyway 11.7.2 对 MySQL 8.4 的支持提示仍需记录验证结果。 |
| 内部认证 | 登录模式 Java `/internal/*` 与 Python `/agent/*`、`/internal/*` 校验同一 `X-After-Sales-Internal` 服务凭据。Java 向 Python 注入可信客户及订单，Python 继续校验会话归属。C88 已验证无凭据拒绝和跨角色、跨客户拒绝。 | 对浏览器只开放 `/api`，入口丢弃浏览器传入的服务凭据头。验证两端认证模式一致、内部路由不可从入口到达。 |
| 浏览器登录态 | Sa-Token 1.46.0 会话在 Java 内存，默认有效 8 小时。Cookie 为 `HttpOnly`、`SameSite=Strict`、路径 `/api`，可用 `AFTER_SALES_SECURE_COOKIE` 启用 `Secure`。浏览器写接口使用 `X-After-Sales-Request` 请求头。C88 验证登录、停用、登出、过期及重启触发的重新登录。 | 远程入口验证 HTTPS 下的 Cookie、同源请求和账户隔离。回环 HTTP 用独立配置。 |
| 对话、索引及日志 | checkpoint、公开会话目录/消息和私有操作共同位于 `AGENT_CHECKPOINT_DB`，应用表使用 SQLite WAL，本机脚本默认 `agent/data/agent-checkpoints.sqlite`。MySQL 保存订单、回执、工单、审计、FAQ 权威源及启用时的 `ai_llm_call_log`。Chroma 以本机 `PersistentClient` 保存于 `FAQ_CHROMA_PATH`，默认 `work/faq-index/chroma`。本机启动日志在 `work/*.log`，验收产物在独立 `work/s6-eval/<运行号>/`。 | 挂载独立持久目录和部署日志，验证文件权限、重启、备份以及由源记录恢复索引的路径。已验证的应用恢复来自独立本机 SQLite/MySQL。 |
| 本机启动依赖 | `run-demo.sh` 使用仓库相对路径、`agent/.venv`、`work/cache/maven-home`、`work/cache/m2`、本机 Java/Node，并把 `agent/.env` 当 Shell 源加载。`run-mysql-demo.sh` 默认读取 `.env.mysql` 后调用 MySQL Compose，再交给 `run-demo.sh`。`work/tooling` 是本机运行时。`verify_portal.py` 依赖离线 Maven 缓存、固定回环端口及 Chrome/Playwright 本机路径。 | 生产启动与本地脚本分开。干净构建通过锁文件、Wrapper 及可访问的依赖源完成。禁止把本机配置、缓存、旧运行时或测试证据打进构建上下文。测试脚本作为场景和断言来源。 |

调查入口见 [README 启动及验收命令](../README.md#本地启动) · [项目架构](ARCHITECTURE.md) · 原 `compose.mysql.yml`（现用[统一编排](../docker-compose.yml)）。

## 2. U11 待确认问题

以下是用户确认前的六项问题与原建议。C89 的实际答复见页首，U11 在本机部署范围内已关闭。

| 优先级 | 需要决定 | 推荐和理由 |
|---|---|---|
| 1 | 访问范围。只在部署机演示、指定设备/老师远程访问，还是开放公网？ | 首次用部署机回环。如老师确需跨设备访问，优先受限网络或指定来源的 HTTPS，便于验证实际入口并控制账号和演示数据访问范围。 |
| 2 | 目标机器。现有电脑、实验室机器或已有云主机？请给 OS/版本、CPU 架构、核数、内存、可用磁盘，以及是否有安装与端口管理权限。 | 答辩只在本机时优先已有机器。长期远程访问优先已有 Linux 主机。演示可先以 2 vCPU、4 GiB RAM、20 GiB 可用空间作为起步估算，若同机做镜像构建和浏览器回归优先 4 vCPU、8 GiB，目标机实测后修正。 |
| 3 | 域名和 HTTPS。远程访问时是否有现成子域名、DNS/证书管理权限或可信 HTTPS 入口？ | 优先使用已有域名和受信任证书，沿用同源 `/api`。只在部署机演示时，回环 HTTP 足以验证 Mock 主线。 |
| 4 | Docker。目标机是否允许安装和运行 Docker Engine/Compose，能否获取构建依赖和镜像？ | 允许时采用全栈 Compose，便于把构建、网络、配置及持久卷一起复现。受限时先确认允许的原生服务与 MySQL 安装方式。 |
| 5 | 迁移数据。新建合成库和会话即可，还是要迁移明确指定的账号、订单/工单、对话或 FAQ？ | 首轮新库及新 Agent 目录，便于取证并隔离原演示数据。需迁移时请先列数据范围及源库类型，后续在副本做归属与兼容性演练。 |
| 6 | U01 与毕业交付范围。除 C46 既有三项必交外，是否还要求运行数据后台？ | 建议 S7 仅补部署、演示、运维文档和证据。若另有硬性要求，先列交付项及验收口径。 |

## 3. 单机部署建议

### 3.1 构建、进程和网络

采用独立 S7 Compose 项目。入口容器用 Nginx 托管从 `web/dist` 打包的静态文件，并将同源 `/api` 转发至 Java。Java 运行单实例 JAR，经 `PYTHON_AGENT_URL=http://agent:8000` 调用 Agent，经内部网络访问 MySQL 3306。Python 运行单实例 Uvicorn，经 `JAVA_BUSINESS_API=http://java:8080` 调用 Java。Java 分别接入入口、Agent 和数据库所需网络，Agent 无需加入 MySQL 网络。Compose 容器内 Java/Agent 监听 `0.0.0.0`，Java、Agent 和 MySQL 均不发布宿主机端口。默认入口仅绑定 `127.0.0.1`。受限远程或公网分支由已确认的 HTTPS 入口发布，HTTP 可仅用于重定向或证书验证。Nginx 仅允许静态文件和 `/api` 进入应用，显式拒绝内部路由，保留 Cookie 及浏览器保护请求头。

浏览器发送消息会调用 `crypto.randomUUID()`。据前端代码与浏览器安全上下文规范，远程设备访问时应使用受信任 HTTPS，并设 `AFTER_SALES_SECURE_COOKIE=true`。回环 HTTP 独立使用 `false`。如批准公网访问，增加登录频控、最小访问范围和外部访问复核。无需跨站部署前端及 API。[Web Crypto 规范](https://w3c.github.io/webcrypto/#Crypto-method-randomUUID) · [安全上下文规范](https://w3c.github.io/webappsec-secure-contexts/)

用现有锁文件多阶段构建 Web、Java、Python，记录源提交、架构和镜像版本，目标机验证基础镜像与依赖可用。单机原生备选沿用生产静态站、JAR、独立虚拟环境和系统服务管理，后端绑定回环，配置和数据目录仍独立。现有 `compose.mysql.yml` 和脚本继续用于本地开发、演示及历史验收。

### 3.2 配置、凭据和初始化

提交无值模板，分配入口地址、服务 URL、业务库名、卷路径、模型开关。Java 和 Python 明确设 `AFTER_SALES_AUTH_MODE=sa-token`，同用一份随机 `AFTER_SALES_INTERNAL_TOKEN`。Java 明确设 `SPRING_PROFILES_ACTIVE=business-mysql`，传入 `MYSQL_JDBC_URL`、`MYSQL_USER`、`MYSQL_PASSWORD`，应用使用独立库的非 root 用户。部署启动前校验模式和数据库目标，配置缺失或不匹配则停止启动，防止落到本机默认值。MySQL root 仅供初始化和受控运维，将凭据只提供给需要的服务。

凭据由宿主机私有目录管理，建议目录 `0700`、密钥文件 `0600` 或等价的按运行身份授权。Compose 通过每服务授权的只读 secret 文件提供凭据。MySQL 使用官方镜像支持的 `_FILE`。Java、Python 当前读取环境变量，实施时由入口将所需文件映射成既有运行时环境，校验权限与缺失行为，进程启动时关闭跟踪并保持外部环境隔离。凭据不放构建参数、镜像层、前端、版本库或日志。单独验证进程及容器权限下的可见性，并省略静态配置中的本机演示默认值。[Compose 凭据文件](https://docs.docker.com/compose/how-tos/use-secrets/)

首次空库启动在入口开放前完成 Flyway 迁移，再用 Java 启动时注入的 `AFTER_SALES_ADMIN_USERNAME`（默认 `admin`）和 `AFTER_SALES_ADMIN_PASSWORD` 建立管理员。启动口令要求 12–128 字符，保存为带盐口令哈希。确认管理员可登录后移除一次性注入并验证重启。现有管理员存在时 bootstrap 跳过，重设该变量不会重置口令。管理员创建坐席，并为客户账号关联合成订单对应的档案。第二客户的独立订单用隔离验收夹具准备。新建无订单档案的空状态也纳入验收。

### 3.3 数据、迁移和 FAQ

| 位置 | 建议内容 |
|---|---|
| MySQL 持久卷 | `mysql:8.4.13` 的 `/var/lib/mysql`。保存 V1–V8 历史、账号/业务记录、FAQ 源与审计。启动就绪后核对实际 schema、版本和校验和。首发与升级均先验证目标库。 |
| Agent 状态卷 | 独立目录，例如 `/data/conversations`，`AGENT_CHECKPOINT_DB=/data/conversations/checkpoints.sqlite`。目录允许 Agent 运行身份创建 SQLite、WAL、SHM 和自动生成的 `.pre-s2.bak`，其他服务无挂载权限。 |
| Chroma 卷 | 独立 Agent 可写目录，例如 `/data/chroma`。Java/Python 对齐 `FAQ_COLLECTION_NAME`、`FAQ_EMBEDDING_MODEL`、`FAQ_EMBEDDING_DIMENSION`，维护来源版本和索引指纹。 |
| 配置、输出版和日志 | 代理配置及静态资产只读，日志走容器 stdout/stderr 并设置轮转与保留。备份单独保存，访问权限与源数据相同。业务日志、应用日志和测试证据按环境标记。 |

首发 Mock 默认可用管理员页面维护合成 FAQ 权威记录，同步关闭。六条固定演示源若纳入交付，在部署目标服务里使用带内部认证的显式幂等初始化。现有 `seed_demo_faq.py` 调用 `/internal/faqs/seed` 时使用无凭据的客户端，登录模式会拒绝。S7 应复用受认证的内部客户端并验证固定 ID、重复运行及已删除记录不复活。种子需要受版本管理的 Markdown 来源文件。若只需验证 FAQ 维护，也可通过管理员界面显式创建和删除合成源。[FAQ 维护与恢复](S3_REPORT.md#2-生效删除与恢复契约)

Chroma 从权威源和目标配置派生。无付费时可用独立 Fake 索引验证恢复链路，或者让空索引明确显示 FAQ 核验不可用。真实索引恢复需先核对已备份且兼容的索引及来源回执。涉及新向量时，另获授权后在新目录、新集合显式重建，校验 manifest、来源 revision、墓碑与指纹，再停服一起切换 Java/Python 配置并按已有契约逐条完成目标确认。

如确认迁移，先固定源版本和数据选择，在独立副本演练。同一批迁移保留客户、订单和会话标识及其归属映射，核对已有回执、审批有效期、FAQ 源与墓碑。原库若没有 V8 账号，则在目标库建立对应登录账号并验证档案绑定。旧 Sa-Token 内存会话须重新登录。迁移及切换行为另列验收，原演示库继续只作为保留数据。

### 3.4 SSE 和恢复语义

Java `/api/agent/chat` 与 `/api/agent/resume` 是 POST SSE，代理状态码和事件流。入口仅对这两条流采用上游 HTTP/1.1，关闭响应缓冲、缓存和压缩，并禁用上游自动重试。读取超时是相邻两次读取的空闲间隔，建议先以 120 秒为 Mock 演练候选值，再按最长服务端静默间隔与外层 TLS/代理限制校核。现有应用没有周期性心跳，超时选择需要拿入口实测验证。验收记录首事件、`done`、主动断连及空闲超时。[Nginx 代理指令](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)

当前浏览器流结束后刷新会话详情与列表，断线时 Agent 的图任务可能继续收尾。S7 验收以持久状态、公开事件及 Java 回执核对结果。连接关闭、读到 EOF 和完整的 `done` 分别取证，入口和浏览器均不自动重放确认或其他写入。刷新回到原会话后，可继续有效的审批。过期审批按 Java 规则提示重新预检；结果未知保留原操作与核查状态。服务重启时允许短窗口停机，持久化的业务事实及对话状态可重读，在途流会中断。重启 Java 导致 Sa-Token 内存登录态失效，用户须重新登录，保留相同账号归属、业务单号及历史定位。单独重启 Agent 保留仍有效的 Java 登录态，SQLite 启动恢复先核对中断状态，不自动重放私有操作。现有闲置 30 天清理仍适用，保护中的会话按既有规则保留。

### 3.5 就绪、日志、备份和回退

- 启动顺序建议先 MySQL、再 Java 迁移与管理员初始化、再 Agent、最后入口。Compose 用 `service_healthy` 等待依赖。MySQL 用目标库的认证查询验证就绪。Java 当前 `/api/auth/mode` 只能探测 HTTP 和配置模式，建议补内部就绪探测或等价部署探针，核对目标库可查询、迁移完成及登录模式正确。Agent `/health` 可核对启动与模型 provider，补一条认证后的低成本联通检查。最终入口探测分别核对静态页面、登录和服务链路，避免 Java 与 Agent 相互等待造成启动环。探测不触发模型/Embedding。[Compose 启停顺序](https://docs.docker.com/compose/how-tos/startup-order/)
- 应用记录状态码、耗时、服务错误码及必要关联 ID。访问日志和异常日志不落 Cookie、服务凭据、私有 payload 或对话正文。业务审计与 AI 调用元数据保存在 MySQL，真实调用验证须排空队列并逐条对账，进程异常退出可能丢失未提交的内存日志。例行检查卷容量、备份是否可读、服务状态及证书有效期。
- 第一版备份用短维护窗口确保跨存储同一恢复点。先关闭入口写入、排空在途操作并有序停止 Java/Agent，再从 MySQL 做 InnoDB 一致逻辑导出，使用 SQLite Backup API 生成 checkpoint 和会话快照，关闭写入后归档 Chroma 目录及索引 manifest。保留版本、环境名、恢复点时间、文件校验和和非密配置，凭据走独立保管渠道。实施时用独立卷验证恢复并记录耗时和可恢复的数据范围。[MySQL InnoDB 备份](https://dev.mysql.com/doc/refman/8.4/en/innodb-backup.html) · [SQLite Backup API](https://sqlite.org/backup.html)
- 版本回退前保留上版镜像、非密配置及迁移前整套快照。仅在验证旧版可读取当前 schema 和状态格式时复用数据。遇到迁移或 checkpoint 不兼容，先在独立卷恢复同一恢复点的 MySQL、SQLite、Chroma，再用对应旧版验证并切换。维护窗口内保留新版卷以备核对，记录恢复点之后写入的影响。历史 Flyway 脚本和校验和保持完整。

### 3.6 Mock 和真实模型

日常 S7 基线显式使用 `AGENT_MODEL_PROVIDER=mock`、无 `DASHSCOPE_API_KEY`、两个进程都设 `FAQ_INDEX_SYNC_ENABLED=false`。运行环境可用出口限制把供应商请求排除在 Mock 容器之外。启动和验收只启用合成夹具，索引同步、重试和重建保留为独立人工操作入口。验证时使用脱敏的出口事件及日志计数核对零供应商请求。

启用真实模型需要另行确认部署目标、地域/端点、确切模型、允许的场景、费用及请求上限。Key 只交给 Agent，先验证目标机 DNS/TLS 和受控出站，再按新授权使用相应预算门禁与日志对账。普通应用启动没有 S6 专用账本保护。即使聊天用 Mock，只要配置有效 Key，FAQ 查询也可能调用查询 Embedding；关闭同步只禁用自动文档向量化，显式重建仍能产生费用。公开用户可用的真实模式需要另定出站预算边界。历史 Key 加载授权和 S6 账本按原批范围保留。[真实联调与费用边界](S2_S3_LIVE_PREPARATION_REPORT.md)

## 4. 建议实施顺序及验收

C89 授权按 1–6 在本机使用 Mock 执行。访问范围和数据迁移有变化时，先复核对应的入口与数据验收。

| 顺序 | 前置条件 | 交付物及通过证据 |
|---|---|---|
| 1. 固定构建基线 | 确认 U11、目标 OS/CPU、资源与 Docker 权限 | 版本清单、生产构建及启动说明。干净 checkout 从锁文件构建 Web 静态资源、可执行 JAR 和 Agent 环境，核对产物与私密目录排除。脱离原工作目录、依赖缓存和本机绝对路径复现。 |
| 2. 组装独立环境 | 1、目标数据范围已确认 | Compose 或原生服务配置、空值模板、独立卷、就绪探测。空库 V1–V8、重复启动及隔离 V7 副本升级通过。核对无对原库的连接、内部凭据配置、服务未对外发布、无私密值进镜像/日志/前端、Mock 零供应商出站。 |
| 3. 验证入口和权限 | 2，若有远程入口则域名/证书可用 | 真实浏览器走生产静态页及代理。验证未登录/错口令、客户归属、坐席共享队列、管理员逐页查阅与审计、停用/登出/过期、无服务凭据拒绝。远程时核对证书、Cookie 和 `/internal`、Agent、MySQL 的网络隔离。 |
| 4. 验证售后主线和流恢复 | 3、合成订单与测试账号就绪 | 客户查订单物流，退款预检展示 Java 金额，取消场景零申请。另一路完成退款加投诉，确认前零申请、零工单，显式确认后一笔模拟退款和同一工单双回执。坐席流转至已处理。验证入口逐事件发出、完整 `done`、断流或刷新后回到原会话，并核对无重复写入。 |
| 5. 验证重启和持久性 | 4、保留同一组数据库与 Agent 卷 | 待审批时分别重启 Agent、Java，再重启全栈或重建容器保留卷。校验 Agent-only 时仍有效的登录、Java 重启后 401/重新登录、有效审批继续办理、过期审批按规则处理。业务单号、审计与历史一致。验证管理端 FAQ 源和删除墓碑保留。 |
| 6. 完成恢复演练与交付 | 5、独立恢复目标与可用备份位置 | 备份及回退手册、独立恢复演练记录。校验恢复账号、业务回执、历史/审计、FAQ 源与指纹。用合成源/Fake 验证派生索引恢复和删除后的来源校验。输出 README、答辩步骤、部署版本和脱敏验收证据，复查敏感路径及边界。 |
| 7. 可选真实验证 | 1–6 通过并另获明确授权 | 独立小规模试验记录真实接口、模型、TLS、日志及预算对账。若需正式效果/性能验收，按 C48 另立样本、口径、停止条件和授权。 |

## 5. 交付证据口径

S7 验收报告记录实际目标、构建版本、镜像标识、配置模式、执行日期与各项证据。C88 是本机登录功能基线。C86 最新正式证据为覆盖 **26/60（43.33%）**，低于 **48/60** 门槛；安全封存通过 **8/20**；40 条任务未派发；时延只完成覆盖组 **60/171** 主段，均值 **4.779 秒**，完整主时延未测得。C87 仅作无付费回归，C88 仅作功能与持久化依据。毕业交付保留指标未达标、未测及材料范围差异，由用户按需与指导老师确认说明。[C86 实测与预算停测](S6_S06_FOLLOWUP.md#c86-实测与预算停测) · [C87 无付费修复](S6_S06_FOLLOWUP.md#c87-无付费修复) · [S7 阶段验收要求](../PLANS.md#s7部署复现与毕业交付)
