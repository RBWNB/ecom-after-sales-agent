# 本地安装与运行手册

[返回首页](../README.md) · [环境要求](#环境要求) · [店铺开发](#店铺开发) · [手机扫码](#手机扫码演示) · [发布演示](#发布演示) · [测试](#测试与验证) · [文档知识库](#文档知识能力) · [常见问题](#常见问题) · [V22](#v22-升级) / [V23](#v23-升级)

## 本地启动

日常改代码和体验顾客订单、店铺客服，使用**店铺开发**。答辩或验证全新安装，使用**发布演示**。两套默认使用相同的回环端口，并行运行时为发布演示配置另一组端口。

**店铺开发库升级提示**　登录库的[迁移清单](../java-business-api/src/main/resources/db/migrations.sql)已到 V33。升级前先停写并备份，Java 启动时由 Flyway 执行尚未应用的迁移。从 V22 或更早版本升级会经过 [V23 表名迁移](#v23-升级)，旧版 Java 无法使用改名后的登录库。

### 环境要求

- macOS（Apple Silicon）+ Docker Desktop：发布镜像固定为 ARM64，其他平台需自行替换镜像
- JDK 21、Python 3.13.16（由 uv 管理）、Node 24.19.0（可用 `nvm use`）、uv、npm
- 首次安装需要联网下载依赖和镜像

### 安装依赖

```bash
git clone https://github.com/RBWNB/ecom-after-sales-agent.git
cd ecom-after-sales-agent

uv sync --project agent --frozen
npm --prefix web ci
```

如果 uv 没有自动准备好 Python 3.13.16，先自行安装该版本再重试。

### 店铺开发

**已有登录库请先查看 [V23 升级](#v23-升级)**。V21 及更早版本还需先阅读 [V22 升级](#v22-升级)。

**日常启动**。Java 用 IDEA 打开 `java-business-api/`，选择 **AfterSalesApplication - Dev**。VS Code 打开仓库根目录，执行 **Storefront Dev · Web + Agent**。任务沿用本机选择的文档模式，新安装默认离线。每个端口只启动一次。

已有开发库沿用 `after_sales_storefront_dev`。三个共享服务均已运行时直接启动应用即可。容器停止后，在仓库根目录运行下列命令，复用现有容器与数据卷。

```bash
python3 scripts/s7.py up --infrastructure-only
```

仅首次安装或确实需要重新生成配置时，在仓库根目录执行 `python3 scripts/storefront_dev.py prepare`。已有迁移数据无需重新 prepare 或 seed。旧版工作区请先按[迁移说明](STOREFRONT_DEV_GUIDE.md#本地目录迁移)处理，避免空白配置或新会话文件。

店铺开发默认启用[文档管理与单轮检索](#文档知识能力)。新机器首次启动前，在仓库根目录准备本地分词器和禁网解析镜像。已有这两项资源时可跳过。

```bash
python3 scripts/prepare-knowledge-tokenizer.py
bash scripts/build-knowledge-parser.sh
```

**命令行启动**。以下每条命令分别在仓库根目录的独立终端运行。Java 使用 Maven 默认缓存，`dev` 同时启用 `business-mysql`，从 Java 模块内导入本地配置。

```bash
# Java · 8080
(cd java-business-api && ./mvnw spring-boot:run -Dspring-boot.run.profiles=dev)

# Agent · 8000（默认开启统一意图、业务子图和第五版语义，沿用本机模型配置）
(cd agent && .venv/bin/python ../scripts/storefront_dev.py agent)

# 仅关闭有限闲聊，继续使用第五版意图和业务子图
(cd agent && SERVICE_CHAT_ENABLED=false .venv/bin/python ../scripts/storefront_dev.py agent)

# 回退到此前默认的第二版统一意图，保留业务子图
(cd agent && RECEPTION_INTENT_ENABLED=false ACTION_INTENT_ENABLED=false SEMANTIC_AUTHORIZATION_ENABLED=false .venv/bin/python ../scripts/storefront_dev.py agent)

# 第四版规范动作协议仅供隔离验证（默认关闭，已发现错误排队计划）
(cd agent && RECEPTION_INTENT_ENABLED=false ACTION_INTENT_ENABLED=true .venv/bin/python ../scripts/storefront_dev.py agent)

# 试用第三版授权语义（默认关闭，需保持统一意图和业务子图开启）
(cd agent && RECEPTION_INTENT_ENABLED=false ACTION_INTENT_ENABLED=false SEMANTIC_AUTHORIZATION_ENABLED=true .venv/bin/python ../scripts/storefront_dev.py agent)

# 如需新任务回退到旧版规划，改用下面这条启动 Agent，已有待办沿用原版本
(cd agent && UNIFIED_INTENT_ENABLED=false .venv/bin/python ../scripts/storefront_dev.py agent)

# Vue · 5173（优先使用本机已有的模块内 Node，其他机器按 .nvmrc 准备 Node）
(cd web && PATH="$PWD/runtime/node/bin:$PATH" S5_VITE_DISABLE_DOTENV=1 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort)
```

第五版新任务默认开启[有限闲聊](BOUNDED_CHAT_PLAN.md#7-实施与离线验证)。类别来自同一次规划，回复由本地选句，闲聊子图不调用模型或工具。Mock 模式仅演示固定输入，例如“你好”“你是谁”“谢谢”。

以上 Agent 命令任选一条。修改环境变量后重启 Agent，新任务按第五、第四、第三、第二版的优先顺序选择。默认情况下仅设置 `RECEPTION_INTENT_ENABLED=false` 即可回到第二版。已有待答和待确认任务按原检查点恢复。模型出错不会在同一轮自动切换旧版。默认切换仅做离线回归，[验证范围与已知风险](ARCHITECTURE.md)见架构基线。

| 用途 | 本地位置 |
| --- | --- |
| Java 配置、聊天图片与本地媒体 | `java-business-api/runtime/dev/config/`、`java-business-api/runtime/dev/storage/` |
| Agent 会话、分词器和本地索引 | `agent/runtime/dev/` |
| 体验账号与跨服务凭据 | `infra/local/login.txt`、`infra/local/credentials.json` |
| 共享实例与挂载密钥 | `infra/dev/demo/`，Compose 项目仍为 `after-sales-s7-demo` |
| 本地备份与历史实验 | `backups/`、`experiments/work/`，均不提交 |

旧机器上保留的 `work/s7/demo` 是现有容器挂载的兼容入口，保持原样。不要整目录删除 `work/`。发布演示仍使用下文的独立部署流程。

打开 [店铺开发登录页](http://127.0.0.1:5173/)。IDEA 首次设置、体验账号导入和 OSS 联调见[店铺前台开发指南](STOREFRONT_DEV_GUIDE.md)。

#### 店铺开发切换真实模型

在 `agent/.env` 设置 `AGENT_MODEL_PROVIDER=qwen` 或 `failover`，配置 `DASHSCOPE_API_KEY`、`DASHSCOPE_BASE_URL`、`QWEN_MODEL` 和北京区 `DASHSCOPE_EMBEDDING_URL`。索引使用 `FAQ_EMBEDDING_MODEL=text-embedding-v4` 和 `FAQ_EMBEDDING_DIMENSION=1024`。故障转移另需 `DEEPSEEK_API_KEY` 和 `DEEPSEEK_MODEL`。

首次切换前停止 Java 和 Agent，在仓库根目录运行以下命令，然后按上节启动。切换保存在本机 `java-business-api/runtime/dev/config/knowledge.properties`，无需每次执行。恢复离线文档模式将命令末尾换成 `knowledge-offline`，并清除终端里额外导出的真实聊天配置。

```bash
agent/.venv/bin/python scripts/storefront_dev.py knowledge-live
```

真实模式从 `agent/.env` 读取模型配置并开启调用日志。确认发布文档时会将文本分块发送至百炼生成向量。顾客问题可能用于查询向量，相关文档摘录和问题会发送给生成模型，故障转移时也可能发给 DeepSeek。上述操作可能计费。普通聊天、文档回答和 Embedding 各自按实际请求记账。开发 Embedding 沿用项目估算费率，使用独立本地账本，累计预留和结算上限 5 元、最多 1000 次请求，用量未知时停止新派发。该上限不覆盖聊天模型费用。

打开 [Agent 健康检查](http://127.0.0.1:8000/health)，真实模式应有 `document_retrieval=store-live`、`document_answer=true`。健康检查只反映运行配置。核对供应商实际调用请查看管理员模型调用明细。

点击「查订单」「查物流」直接查 Java，订单按钮卡片只保留在当前页面。输入框发送「查物流」会经过统一意图识别，已有完整回执时可以直接组织答复。模型调用次数取决于实际路径。核对实际调用请查看模型调用日志与本轮工具事件。

#### 店铺对话与欢迎语

改动生效需要重启 IDEA 的 Java 和 VS Code 的 Agent，再刷新顾客页面。店铺开发模式请求关闭 Qwen 思考，主模型超时为 12 秒，备用模型为 8 秒。进入对话无需调模型。发送后可继续编辑草稿，等待时会显示当前步骤。发生接口异常可在浏览器控制台按 `[portal]` 查找操作、HTTP 状态和请求编号。

店铺坐席维护「本店语料」后，Java 每分钟从有效问答和可选的已发布通用知识中预生成最多三条推荐。客户打开页面或展开问题时按订单校验归属与版本。没有可用来源时只展示基础服务说明。店铺知识检索和索引需要单独启用，默认开发配置可直接使用 FAQ。

下面的可选操作只在本批真实调用已获授权、已核对费用上限和日志要求后使用。Java 需已启动，替换为获准的店铺编号。存在候选时最多发起一次 Qwen 请求，输出上限 128 Token，不会自动重试。服务启动和客户访问均不会触发该命令。

```bash
agent/.venv/bin/dotenv -f agent/.env run -- \
  agent/.venv/bin/python scripts/storefront_dev.py welcome --shop qinghe
```

模型结合本店候选问题组织开场白、选取推荐。仅通过校验的结果进入 Java 单实例内存。Java 重启或来源变化后重新生成本地版本，需要模型文案时另行授权执行。

### 手机扫码演示

macOS 开发机需要 Node 24、OpenSSL 3 和 Swift 命令行工具。手机和电脑连接同一个允许设备互访的可信 Wi-Fi。不要在公共网络上运行手机演示。只需电脑端时，将 Web 任务的 `STOREFRONT_H5` 设为 `0` 后重启任务。

1. 保留 IDEA 管理的 Java 8080，运行 VS Code 的 **Storefront Dev · Web + Agent**。若 Agent 已运行，只启动 **Storefront Dev · Web (5173)**。Web 任务自动管理私网 8443，停止 Web 任务时一起停止。若 8443 已占用，服务不会替你终止其他进程。
2. 打开[电脑登录页](http://127.0.0.1:5173/)，点右上角「手机体验」。从普通命令行启动的 Vite 默认不开启手机监听，可在弹窗内手动启动。生产构建和手机页面不显示此入口。
3. 用手机系统相机扫码，在 Safari 或 Chrome 使用顾客演示账号登录。二维码含临时入口，请勿转发。首次访问可能出现本地自签名证书提示，可在电脑用 `openssl x509 -in work/h5/cert.pem -noout -fingerprint -sha256` 对照手机显示的指纹。不要输入真实账号或安装全局根证书。部分浏览器可能限制定位等能力。
4. 前端内容变化时自动重新构建，成功后在手机刷新。更新失败继续使用上次成功版本。更换私网 IP、证书更新或重启前端后，请重新打开弹窗扫码。网络不可用时电脑登录仍可使用。

如需指定网卡单独运行，可关闭自动启动后在仓库根目录运行 `web/runtime/node/bin/node scripts/h5.mjs en0`，扫描 `work/h5/youying.png`，使用 Ctrl+C 停止。独立模式不会跟随 Web 任务监听源码。两种模式勿同时使用。

本机 Web 任务就绪后，设置 Playwright 模块路径 `S6_PLAYWRIGHT_MODULE`，执行 `node scripts/verify_h5.cjs --dev` 验证电脑二维码弹窗、手机登录页和验证码。验证只生成临时挑战，不提交口令。

### 发布演示

#### 1. 初始化配置与凭据

```bash
test -e .env || cp deploy/release.env.example .env
./scripts/release-v1.sh init
```

`init` 会在 `data/secrets/` 下生成 MySQL 口令、服务间凭据和初始管理员口令，重复执行不会覆盖已有凭据。默认端口被占用时，修改根目录 `.env` 即可。

#### 2. 启动基础设施

```bash
docker compose up -d --wait --wait-timeout 120
```

启动 MySQL、Chroma 和 Redis 并等待健康检查通过。业务表由 Java 启动时通过 Flyway 自动创建或升级，迁移与逐版说明集中在 [db/migrations.sql](../java-business-api/src/main/resources/db/migrations.sql)。

#### 3. 启动三个应用

开三个终端，按顺序启动，等上一个就绪再启动下一个：

```bash
./scripts/release-v1.sh agent   # Python 智能体
./scripts/release-v1.sh java    # Java 业务服务（首次会下载 Maven 依赖）
./scripts/release-v1.sh web     # Vue 前端
```

#### 访问地址

| 服务 | 地址 |
| --- | --- |
| 前端入口 | http://127.0.0.1:5173/ |
| Java API | http://127.0.0.1:8080/ |
| Agent 健康检查 | http://127.0.0.1:8000/health |
| MySQL | 127.0.0.1:3309，库名 `after_sales_v10` |
| Chroma | http://127.0.0.1:8001/ |
| Redis | 127.0.0.1:6379，父段缓存 + 登录验证码票据，可随时重建 |

发布入口固定使用 Mock。FAQ 证据核验可能显示不可用，FAQ 来源仍可维护。

#### 默认账号与演示流程

1. 用 `admin` 登录管理后台（完成滑块拼图），初始口令查看 `cat data/secrets/admin_password`
2. 管理员创建客户和坐席账号（坐席选一家店）；把客户绑定到 `demo-user`，即可使用内置的合成订单
3. 另开一个浏览器（或无痕窗口）登录客户，在「我的订单」挑一单进入店铺客服，发送"快递没收到，帮我退款并投诉"：先出现金额只读的退款草稿，确认后拿到退款 + 工单双回执，刷新页面数据仍在
4. 顺手发一张照片试试：选图、预览、发送；登录同店坐席，在"人工接待"领取会话后就能看到这张图，也可以实时文字聊天、推进工单状态
5. 坐席在接待中发送人工退款表单，或在"退款审核"领取队列（通过 / 驳回 / 退回补充）；管理员在"日志中心"查看四类日志
6. 按[文档知识能力](#文档知识能力)启用相关服务，坐席在「本店语料」上传文档并确认发布后，客户可问文档问题并拿到来源卡与追问

## 测试与验证

日常改动后按风险运行对应测试，以下命令默认离线、不调用付费模型：

```bash
# Python 单元与集成测试
PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s agent/tests -v

# 前端逻辑测试与生产构建
node --test web/tests/*.test.mjs
npm --prefix web run build
```

MySQL 集成验证必须使用独立验证库和独立 SQLite / 索引状态，不要用日常开发库。先按 `.env.mysql.example` 准备独立库配置，再执行（路径按本机实际替换）：

```bash
MYSQL_ENV_FILE="$PWD/.env.mysql.verify" ./scripts/verify-business-mysql.sh
MYSQL_ENV_FILE="$PWD/.env.mysql.verify" ./scripts/verify-mysql-persistence.sh
```

- Java 构建与测试用 `java-business-api/mvnw`，完整命令见 [S7 操作手册](S7_RUNBOOK.md)；普通 Maven 测试可能按环境开关跳过数据库集成套件，验证脚本会显式启用，报告须如实区分通过与跳过
- FAQ 证据评测入口为 `scripts/evaluate_evidence_v2.py`，真实调用须另行授权并核对调用日志，历史评测见[正式评测记录](S6_FORMAL_REPORT.md)

## 文档知识能力

店铺开发默认打开文档管理、索引发布和按订单所属店铺检索；其他部署须单独配置。首次变更配置后重启 Java 与 Agent，坐席重新登录以刷新权限信息。

1. 坐席进入「本店语料 → 文档资料」，上传 TXT、Markdown、DOCX 或文字型 PDF。PDF 云端解析和 Qwen 预填默认关闭。前者将原件发送到 MinerU，后者将正文片段发送到百炼。仅处理允许外发的资料。离线使用请保持两项关闭，使用本地解析镜像和人工填写。核对预览、商品编号、资料性质和字段建议后，勾选确认并点击“确认并建立索引”。
2. 状态变为「已发布」后，顾客在同店订单会话中询问文档中的具体内容，例如「耳机怎么保养？」，展开来源卡查看原文。空库不会自动导入演示政策。
3. 离线模式使用 BM25 和隔离测试向量，须词项命中才展示摘录；真实模式使用语义向量和 BM25 混合检索，引用逐字匹配并在返回前复核。两种模式都不开启多跳，切换模式不会自动重建旧索引。

开发环境使用真实文档模式时，店铺启动器从 `agent/.env` 读取 `MINERU_TOKEN`，Qwen 沿用 `DASHSCOPE_API_KEY` 和 `QWEN_MODEL`。配置变化后按上方方式重启 Agent，升级本次接口需同步重启 Java 并刷新页面。Token 不放在前端。MinerU 缺少凭据不会自动改用本地。Qwen 无建议、超时或不可用时仍可手填。确认前页面中的修改未持久化。若提示向量用量未知，先对账，勿重复上传或清空账本。详见[实施记录](RAG_DOCUMENT_CLEANING_PLAN.md)。

本地原件、离线索引与真实索引分别位于 `java-business-api/runtime/dev/storage/knowledge/`、`agent/runtime/dev/knowledge-index/`、`agent/runtime/dev/knowledge-live/`。文档名、分类和商品编号等元数据应与实际资料一致。模式细节与验收边界见[知识库实施记录](KNOWLEDGE_RAG_REPORT.md)。

## 常见问题

- **端口被占用**：两套环境并行时，在发布演示的根目录 `.env` 中为各服务指定空闲端口。
- **重启后要重新登录**：Java 登录态在内存中，重启或过期后重新登录、重做一次滑块即可。对话、退款、工单都持久化在 MySQL / SQLite 里，不会丢。
- **滑块加载失败**：先看 Redis 容器是否在跑（回环 6379）；基础设施没起时登录会报服务不可用，起好后刷新重试。
- **关闭滑块验证**：离线演示和自动化测试可设 `AFTER_SALES_AUTH_CAPTCHA_ENABLED=false`，日常建议保持开启。拼图与一次性票据寿命 2 分钟，超时刷新重来；Redis 不可用时登录明确报"服务不可用"，不会跳过验证放行。实现细节见[登录验证码实施记录](CAPTCHA_REPORT.md)。
- **如何停止**：先退出三个应用。店铺开发的共享容器用 `python3 scripts/s7.py stop` 停止，发布演示的容器用 `docker compose stop` 停止。

## V22 升级

登录模式从 V21 的 41 张表合并至 37 张，包含 Flyway 历史表。[字段归属和约束](ARCHITECTURE.md#登录模式的业务表合并v22) 适用于店铺开发库及其他 Sa-Token 登录库。

1. 先停止旧版 Java 及其他写入，备份整个目标库（包含 Flyway 历史），并在独立 MySQL 实例验证可恢复。备份可能含账号和用户数据，须限制权限且不得提交。
2. 用新版 Java 单实例启动。Flyway 先回填四组字段并重建外键，随后删除旧扩展表。不要手动整份执行 migrations.sql，也不要让新旧服务混跑。
3. 检查 Flyway V22 成功，核对订单、工单、退款申请和预检总数。按原扩展表行数分别核对订单 shop_id、工单 resolved_at、申请 review_id、预检 binding_version 的非空数量，复核店铺、工单和审核历史后再恢复写入。
4. MySQL 多条 DDL 无法整体回滚。若中途失败，保持停写，在独立空库恢复升级前备份并核验后，配套切回旧版 Java。若已恢复写入，须先保留并对账新增数据，避免用旧备份直接覆盖。

## V23 升级

仅登录模式生效。请先停止旧版 Java 和其他写入，完整备份并在独立库验证可恢复。随后用新版 Java 单实例启动，Flyway 自动执行。固定身份 V7 库不需要手工改名。

V23 当时的验收基线为 37 张表和 36 条中文业务表注释。升级至后续版本时，按[迁移清单](../java-business-api/src/main/resources/db/migrations.sql)核对实际版本与新增表，按[表名对照](ARCHITECTURE.md#登录模式表名与注释v23)核对迁移前后的数据和外键。外部 SQL、数据库客户端收藏和报表中的旧表名需要同步调整。

改名与后续注释不在同一事务中。失败时保持停写，先检查迁移历史及实际表名，勿直接重放改名语句。需要回退时，在独立空库恢复升级前完整备份，核对后配套切回旧版 Java。已恢复写入时先保留并核对增量数据。
