# 智能电商售后客服系统

> 基于大语言模型与 LangGraph 的电商售后客服系统：AI 负责理解诉求、检索政策、编排工具，业务规则和数据安全由 Java 服务端把关，退款等关键操作必须经用户确认后才执行。

![v1.5.0](https://img.shields.io/badge/release-v1.5.0-blue)
![Java 21](https://img.shields.io/badge/Java-21-orange)
![Spring Boot](https://img.shields.io/badge/Spring%20Boot-3.5-6DB33F?logo=springboot&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.143-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C)
![Vue](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white)
![Element Plus](https://img.shields.io/badge/Element%20Plus-2.14-409EFF?logo=element&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7.4-DC382D?logo=redis&logoColor=white)
![Chroma](https://img.shields.io/badge/Chroma-1.5-FF6F61)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

## 目录

[项目简介](#项目简介) · [功能特性](#功能特性) · [系统架构](#系统架构) · [技术栈](#技术栈) · [本地启动](#本地启动) · [测试与验证](#测试与验证) · [文档知识能力](#文档知识能力) · [目录结构](#目录结构) · [常见问题](#常见问题) · [版本历史](#版本历史) · [更多文档](#更多文档) · [说明](#说明) · [V22](#v22-升级) / [V23 升级](#v23-升级)

## 项目简介

这是一个模拟完整电商售后场景的项目：客户在聊天窗口里说"快递没收到，帮我退款并投诉"，系统会查询订单和物流、检索售后政策并给出带引用的回答，符合退款条件时生成退款草稿，等客户明确确认后才真正提交；客户明确要求投诉或转人工时，系统创建工单或进入人工排队，由坐席领取后实时聊天。

系统由三个服务组成：Vue 前端、Java 业务服务、Python 智能体，MySQL、Chroma 和 Redis 由 Docker Compose 提供。仓库按 Monorepo（单仓库多模块）组织，三个业务模块各自独立开发运行，共享 `infra/` 中的跨服务凭据与基础设施配置。默认使用 Mock 模型，不需要任何 API Key 就能离线跑通全部流程。所有订单、物流、退款均为合成演示数据，不接真实支付和物流。

## 功能特性

**客户端**

- 商城与购物车：浏览商品、加入购物车、模拟结算下单（合成演示，不接真实支付）
- 「我的订单」：按订单进入对应店铺客服，物流轨迹卡片、可读订单号一目了然，离开后可从「客服消息」恢复会话
- 多轮对话与订单 / 物流查询，会话历史刷新和重启后可恢复
- FAQ 政策问答：RAG 检索 + 证据支持度分级 + 原文引用
- 文档知识问答：混合召回 + 来源卡原文引用 + 追问，受控多跳跨文档推理逐结论核验（店铺开发开启单轮检索，默认关闭多跳）
- 退款预检 → 草稿确认（HITL）→ 幂等提交，金额由服务端计算，客户只能改原因和备注
- 明确投诉自动建单，支持"退款并投诉"组合诉求，确认后返回双回执
- 会话内申请转人工，同店坐席共享等待队列；聊天中可发送一张私有照片（JPEG / PNG / WebP，≤5 MiB），接入的坐席可见，图片不进入模型
- 个人头像、商品主图展示；退款确认卡置顶带阶段进度，关键操作不会被消息流刷走
- 登录滑块拼图验证；暖纸色视觉与新标识，明暗主题跨端记忆，移动端窄屏与无障碍细节修正

**坐席端**

- 坐席归属店铺，共享本店工单与人工等待队列；领取会话后与客户双向文字聊天，可查看客户发来的照片
- 接待关联订单上下文与公开交接轨迹；结束接待后可进入关联工单，核对建单交接和补充记录、填写处理结果；办结工单不会自动发消息或批准退款，客户可继续 AI 咨询
- 人工退款表单：接待中代客发送 / 撤回退款表单，顾客在原会话确认，金额仍由服务端计算；系统会向坐席建议退款动作
- 统一退款审核：人工表单与 AI 渠道的申请进入同一队列，可领取、通过、驳回、退回补充，批准前复验规则与事实；改址在独立审核页处理
- 工单「AI 辅写」：读取当前坐席可见的工单快照，生成回复草稿和内部核查要点，建议只填空白字段并核实实际结果；Mock 显示模拟模板，真实模式会把筛选后的交接文本发送到配置的模型服务，可能计费；草稿在工单间切换保留，刷新后不保留
- 「本店商品」维护商品主图；「本店语料」维护问答与文档；账号头像编辑

**管理端**

- 客户 / 坐席账号管理（Sa-Token 登录，角色隔离），创建坐席时指定店铺、可随时调店
- 跨用户对话记录分页查阅，每次查阅写入审计
- 日志中心：登录、业务操作、智能体运行、模型调用四类日志分页查询，运行可关联调用明细与公开执行事件，读取留审计；新增日志诊断、按条件导出与智能体运行时间线，客户端 / 工具 / 故障转移元数据脱敏入库
- 文档知识库：TXT / MD / DOCX / PDF 上传、禁网容器解析与预览确认、父子分块整版发布、版本管理与逻辑删除
- FAQ 知识库维护：新增、查看、删除，向量索引增量同步与失败重试
- 接口文档：Springdoc OpenAPI UI，登录后才能查看

## 系统架构

修改 Python 智能体时，可按任务查看 [Agent 子包导航](docs/ARCHITECTURE.md#agent-子包导航)。

```mermaid
flowchart LR
    U["Vue 3 前端<br/>客户 / 坐席 / 管理员"] -->|"HTTP / SSE / WebSocket"| J["Java 业务服务<br/>Spring Boot WebFlux"]
    J -->|"SSE 事件代理"| A["Python 智能体<br/>FastAPI + LangGraph"]
    A -->|"内部工具调用"| J
    J --> DB[("MySQL 8.4<br/>订单 / 账号 / 退款 / 工单")]
    J --> RD[("Redis 7.4<br/>父段缓存 / 验证码，可重建")]
    J --> OS[("对象存储<br/>照片 / 商品图 / 头像，本地或 OSS")]
    A --> CH[("Chroma<br/>FAQ / 文档向量索引")]
    A --> SQ[("SQLite<br/>会话 checkpoint")]
    A -.->|"可选，默认 Mock"| LLM["Qwen / DashScope"]
```

店铺开发的真实文档 RAG 使用 Agent 模块内的本地 Chroma（`agent/runtime/dev/knowledge-live/`），Docker 中的 Chroma 供发布演示等环境使用，两者是不同的存储实例。

几个关键设计：

- Java 是唯一的业务权威端：订单归属、退款资格和金额都由 Java 校验计算，模型和前端传什么都不能直接改业务数据
- 模型只输出结构化计划，由代码守卫校验依赖、参数和授权后再执行工具，退款提交必须经过用户显式确认；客户意图统一规划，明确查询漏调或超时可由规则补齐
- FAQ 的证据核验与业务核验相互独立，回答引用必须来自本轮检索到的真实原文
- 写入操作带幂等键和审计，结果未知时暂停等待核对，不自动重提；中断轨迹可对齐恢复，模拟送达与退款入账只记一次
- 人工与 AI 两渠道退款共用同一审核队列，顾客补充产生版本，批准前在订单锁内复验金额与规则
- 文档解析在禁网、只读、无特权的 Linux 容器内执行；知识结论逐条门禁，缺证移除、冲突失败关闭，输出前 Java 最后复核
- 照片、商品图与头像存私有对象存储（默认本地目录，可切 OSS）：上传时重编码清除元数据、限制尺寸，会话到期先停访问再清理对象
- 模型故障转移：主模型遇到暂时性故障时按配置试一次备用供应商，不延长本轮执行期限；默认 Mock 不走该路径
- 登录滑块拼图与一次性票据存 Redis，Redis 不可用时明确拒绝登录，不跳过验证放行
- Redis 只做可重建的父段缓存和登录验证码挑战 / 一次性票据，不承载会话状态、向量或消息队列

## 技术栈

| 层 | 技术 | 版本 |
| --- | --- | --- |
| 前端 | Vue 3 + Element Plus + Vite | 3.5 / 2.14 / 8.3 |
| 业务服务 | Spring Boot WebFlux + MyBatis-Plus + Sa-Token + Flyway | 3.5.16 / 3.5.17 / 1.46 |
| 登录验证码 | tianai-captcha（SLIDER，Apache-2.0） | 1.5.6 |
| 接口文档 | Springdoc OpenAPI（WebFlux UI，登录守卫） | 2.8.9 |
| 智能体 | FastAPI + LangGraph（SQLite checkpoint） | 0.143 / 1.2 |
| 存储 | MySQL（业务数据）+ Chroma（FAQ / 文档向量）+ Redis（父段缓存 / 验证码） | 8.4.13 / 1.5.9 / 7.4.12 |
| 模型 | Qwen Plus + text-embedding-v4（可选，默认 Mock） | DashScope |
| 运行时 | JDK 21 · Python 3.13.16 · Node 24.19.0 | 见 `.python-version` / `.nvmrc` |

## 本地启动

日常改代码和体验顾客订单、店铺客服，使用**店铺开发**。答辩或验证全新安装，使用**发布演示**。两套默认使用相同的回环端口，并行运行时为发布演示配置另一组端口。

**店铺开发库升级提示**　新版 Java 首次启动会自动执行 [V23 表名迁移](#v23-升级)。请先停写并备份，旧版 Java 无法使用改名后的登录库。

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

仅首次安装或确实需要重新生成配置时，在仓库根目录执行 `python3 scripts/storefront_dev.py prepare`。已有迁移数据无需重新 prepare 或 seed。旧版工作区请先按[迁移说明](docs/STOREFRONT_DEV_GUIDE.md#本地目录迁移)处理，避免空白配置或新会话文件。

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

第五版新任务默认开启[有限闲聊](docs/BOUNDED_CHAT_PLAN.md#7-实施与离线验证)。类别来自同一次规划，回复由本地选句，闲聊子图不调用模型或工具。Mock 模式仅演示固定输入，例如“你好”“你是谁”“谢谢”。

以上 Agent 命令任选一条。修改环境变量后重启 Agent，新任务按第五、第四、第三、第二版的优先顺序选择。默认情况下仅设置 `RECEPTION_INTENT_ENABLED=false` 即可回到第二版。已有待答和待确认任务按原检查点恢复。模型出错不会在同一轮自动切换旧版。默认切换仅做离线回归，[验证范围与已知风险](docs/ARCHITECTURE.md)见架构基线。

| 用途 | 本地位置 |
| --- | --- |
| Java 配置、聊天图片与本地媒体 | `java-business-api/runtime/dev/config/`、`java-business-api/runtime/dev/storage/` |
| Agent 会话、分词器和本地索引 | `agent/runtime/dev/` |
| 体验账号与跨服务凭据 | `infra/local/login.txt`、`infra/local/credentials.json` |
| 共享实例与挂载密钥 | `infra/dev/demo/`，Compose 项目仍为 `after-sales-s7-demo` |
| 本地备份与历史实验 | `backups/`、`experiments/work/`，均不提交 |

旧机器上保留的 `work/s7/demo` 是现有容器挂载的兼容入口，保持原样。不要整目录删除 `work/`。发布演示仍使用下文的独立部署流程。

打开 [店铺开发登录页](http://127.0.0.1:5173/)。IDEA 首次设置、体验账号导入和 OSS 联调见[店铺前台开发指南](docs/STOREFRONT_DEV_GUIDE.md)。

#### 店铺开发切换真实模型

在 `agent/.env` 设置 `AGENT_MODEL_PROVIDER=qwen` 或 `failover`，配置 `DASHSCOPE_API_KEY`、`DASHSCOPE_BASE_URL`、`QWEN_MODEL` 和北京区 `DASHSCOPE_EMBEDDING_URL`。索引使用 `FAQ_EMBEDDING_MODEL=text-embedding-v4` 和 `FAQ_EMBEDDING_DIMENSION=1024`。故障转移另需 `DEEPSEEK_API_KEY` 和 `DEEPSEEK_MODEL`。

首次切换前停止 Java 和 Agent，在仓库根目录运行以下命令，然后按上节启动。切换保存在本机 `java-business-api/runtime/dev/config/knowledge.properties`，无需每次执行。恢复离线文档模式将命令末尾换成 `knowledge-offline`，并清除终端里额外导出的真实聊天配置。

```bash
agent/.venv/bin/python scripts/storefront_dev.py knowledge-live
```

真实模式从 `agent/.env` 读取模型配置并开启调用日志。确认发布文档时会将文本分块发送至百炼生成向量。顾客问题可能用于查询向量，相关文档摘录和问题会发送给生成模型，故障转移时也可能发给 DeepSeek。上述操作可能计费。普通聊天、文档回答和 Embedding 各自按实际请求记账。开发 Embedding 沿用项目估算费率，使用独立本地账本，累计预留和结算上限 5 元、最多 1000 次请求，用量未知时停止新派发。该上限不覆盖聊天模型费用。

打开 [Agent 健康检查](http://127.0.0.1:8000/health)，真实模式应有 `document_retrieval=store-live`、`document_answer=true`。健康检查只反映运行配置。核对供应商实际调用请查看管理员模型调用明细。

点击「查订单」「查物流」直接查 Java，订单按钮卡片只保留在当前页面。输入框发送「查物流」通常会调用模型两次，先选工具，再根据 Java 回执答复。模型漏调或超时时，明确查询可由规则补齐。核对实际调用请查看模型调用日志与本轮工具事件。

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

在同一可信 Wi-Fi 内，保持店铺开发环境正常运行。macOS 需要 Node 24、OpenSSL 3 和 Swift 命令行工具。在仓库根目录执行以下命令，网卡默认为 en0。该命令只监听所选私网 IPv4 的 8443，沿用 IDEA 的 8080、Agent 和原有地图代理。请勿多次并行启动。

```bash
web/runtime/node/bin/node scripts/h5.mjs en0
```

用手机系统相机扫描 `work/h5/youying.png`，在 Safari 或 Chrome 用顾客演示账号登录。二维码包含临时入口，请勿公开。证书为本地自签名，首次访问可能出现警告。可在电脑用 `openssl x509 -in work/h5/cert.pem -noout -fingerprint -sha256` 核对手机显示的指纹。只在可信网络上使用，勿输入真实账号或安装全局根证书。部分浏览器可能限制定位等能力。手机和电脑须允许局域网互访。

前台运行时用 Ctrl+C 关闭。后台运行时先用 `lsof -nP -iTCP:8443 -sTCP:LISTEN` 及 `ps -p "$(cat work/h5/pid)" -o args=` 核对进程，确认是本次 H5 服务再执行 `kill -TERM "$(cat work/h5/pid)"`。地址变更、证书过期或更新源码后重新启动并扫描新二维码。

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

启动 MySQL、Chroma 和 Redis 并等待健康检查通过。业务表由 Java 启动时通过 Flyway 自动创建或升级，迁移与逐版说明集中在 [db/migrations.sql](java-business-api/src/main/resources/db/migrations.sql)。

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
6. 管理员在"知识库"上传文档并确认发布；按下文开关启用知识能力后，客户可问文档问题并拿到来源卡与追问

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

- Java 构建与测试用 `java-business-api/mvnw`，完整命令见 [S7 操作手册](docs/S7_RUNBOOK.md)；普通 Maven 测试可能按环境开关跳过数据库集成套件，验证脚本会显式启用，报告须如实区分通过与跳过
- FAQ 证据评测入口为 `scripts/evaluate_evidence_v2.py`，真实调用须另行授权并核对调用日志，历史评测见[更多文档](#更多文档)

## 文档知识能力

店铺开发默认打开文档管理、索引发布和按订单所属店铺检索；其他部署须单独配置。首次变更配置后重启 Java 与 Agent，坐席重新登录以刷新权限信息。

1. 坐席进入「本店语料 → 文档资料」，上传 TXT、Markdown、DOCX 或文字型 PDF。新页面默认勾选 PDF 云端解析和 Qwen 预填。前者将原件发送到 MinerU，后者将正文片段发送到百炼。仅处理允许外发的资料。离线使用请取消两项，使用本地解析镜像和人工填写。核对预览、商品编号、资料性质和字段建议后，勾选确认并点击“确认并建立索引”。
2. 状态变为「已发布」后，顾客在同店订单会话中询问文档中的具体内容，例如「耳机怎么保养？」，展开来源卡查看原文。空库不会自动导入演示政策。
3. 离线模式使用 BM25 和隔离测试向量，须词项命中才展示摘录；真实模式使用语义向量和 BM25 混合检索，引用逐字匹配并在返回前复核。两种模式都不开启多跳，切换模式不会自动重建旧索引。

开发环境使用真实文档模式时，店铺启动器从 `agent/.env` 读取 `MINERU_TOKEN`，Qwen 沿用 `DASHSCOPE_API_KEY` 和 `QWEN_MODEL`。配置变化后按上方方式重启 Agent，升级本次接口需同步重启 Java 并刷新页面。Token 不放在前端。MinerU 缺少凭据不会自动改用本地。Qwen 无建议、超时或不可用时仍可手填。确认前页面中的修改未持久化。若提示向量用量未知，先对账，勿重复上传或清空账本。详见[实施记录](docs/RAG_DOCUMENT_CLEANING_PLAN.md)。

本地原件、离线索引与真实索引分别位于 `java-business-api/runtime/dev/storage/knowledge/`、`agent/runtime/dev/knowledge-index/`、`agent/runtime/dev/knowledge-live/`。文档名、分类和商品编号等元数据应与实际资料一致。模式细节与验收边界见[知识库实施记录](docs/KNOWLEDGE_RAG_REPORT.md)。

## 目录结构

单仓库多模块（Monorepo）：三个业务模块独立开发运行，共享 Docker 基础设施与 `infra/` 凭据。

```text
├── java-business-api/    # Java 业务服务：权限、事务、Flyway、WebSocket、对象存储
├── agent/                # Python 智能体：LangGraph、RAG、工具执行、checkpoint
├── web/                  # Vue 前端：顾客 / 坐席 / 管理员三端
├── infra/                # 共享开发基础设施：跨服务凭据、体验账号、共享实例配置
├── scripts/              # 启动、初始化、验证与评测脚本
├── deploy/               # 部署模板、端口配置与禁网解析镜像
├── docs/                 # 架构、决策记录、实施报告与开发指南
├── eval/                 # 评测数据集与配置
├── outputs/              # 毕业设计记录与实验报告
├── experiments/          # 历史实验数据（归档保留）
├── backups/              # 本地备份（不提交）
├── work/                 # 缓存与临时产物（含兼容链接，勿整目录删除）
└── docker-compose.yml    # 唯一 Compose：MySQL + Chroma + Redis
```

| 分类 | 目录 |
| --- | --- |
| 业务开发 | `java-business-api/`、`agent/`、`web/` |
| 环境配置 | `infra/`、各模块 `runtime/` |
| 工程管理 | `scripts/`、`deploy/` |
| 毕设研究 | `docs/`、`eval/`、`outputs/` |
| 历史与备份 | `experiments/`、`backups/`、`work/` |

各模块运行数据保存在各自 `runtime/`（不提交）：Java 配置与媒体在 `java-business-api/runtime/dev/`，Agent 会话、分词器与索引在 `agent/runtime/dev/`，前端 Node 运行时在 `web/runtime/`。IDEA 启动配置在 Java 模块内，VS Code 启动任务在 `.vscode/tasks.json`。

**Agent 子包导航**（路径相对 `agent/src/after_sales_agent/`，完整对照见[架构文档](docs/ARCHITECTURE.md#agent-子包导航)）：

| 要改什么 | 去哪里 |
| --- | --- |
| 退款确认与提交 | `graph/refunds.py` |
| 工作流路由与规划 | `graph/workflow.py`、`graph/planning.py` |
| 工具注册与执行 | `tools/tool_registry.py`、`tools/execution.py` |
| 文档切分与召回 | `rag/documents/split.py`、`rag/documents/retrieval.py` |
| 更换模型 / 提示词 | `models/providers.py`、`models/prompts.py` |
| 会话恢复与记忆 | `memory/conversations.py`、`memory/session_store.py` |

## 常见问题

- **端口被占用**：两套环境并行时，在发布演示的根目录 `.env` 中为各服务指定空闲端口。
- **重启后要重新登录**：Java 登录态在内存中，重启或过期后重新登录、重做一次滑块即可。对话、退款、工单都持久化在 MySQL / SQLite 里，不会丢。
- **滑块加载失败**：先看 Redis 容器是否在跑（回环 6379）；基础设施没起时登录会报服务不可用，起好后刷新重试。
- **关闭滑块验证**：离线演示和自动化测试可设 `AFTER_SALES_AUTH_CAPTCHA_ENABLED=false`，日常建议保持开启。拼图与一次性票据寿命 2 分钟，超时刷新重来；Redis 不可用时登录明确报"服务不可用"，不会跳过验证放行。实现细节见[登录验证码实施记录](docs/CAPTCHA_REPORT.md)。
- **如何停止**：先退出三个应用。店铺开发的共享容器用 `python3 scripts/s7.py stop` 停止，发布演示的容器用 `docker compose stop` 停止。

## 版本历史

- `v1.0.0`　首发基线
- `v1.1.0`　人工退款审核与日志中心
- `v1.2.0`　文档知识库与 Redis 父段缓存
- `v1.3.0`　我的订单与店铺客服、聊天照片与商品图 / 头像、登录滑块验证码、模型故障转移、OpenAPI 接口文档与暖纸色新视觉
- `v1.4.0`　商城购物车与模拟结算、店铺语料与真实文档问答、工单 AI 辅写与接待订单上下文、日志诊断 / 导出 / 运行时间线、逐轮处理轨迹与店铺欢迎语、明暗主题记忆、Monorepo 与 Agent 子包重构、V22/V23 表迁移
- `v1.5.0`　结算重设计与优惠券 / 地址簿原子结算、顾客案件 / 保修 / 发票面板与店铺未读标记、高德物流视图、坐席持久审核队列与文档版本管理、Agent 域子图与第五代意图规划（语义授权回执）、知识索引按代重建

## 更多文档

| 文档 | 内容 |
| --- | --- |
| [v1.0 版本说明](docs/RELEASE_V1.0.md) | v1.0 功能范围、环境基线与验收记录 |
| [客服退款表单与统一审核](docs/STAFF_REFUND_REVIEW_REPORT.md) | v1.1 人工表单、审核队列与验收证据 |
| [管理员日志中心](docs/ADMIN_LOG_CENTER_REPORT.md) | v1.1 四类日志、关联明细与读取审计 |
| [文档知识库实施记录](docs/KNOWLEDGE_RAG_REPORT.md) | v1.2 导入、父子分块、混合召回、受控多跳与真实小批边界 |
| [S6 正式评测记录](docs/S6_FORMAL_REPORT.md) | FAQ 证据正式评测、停测与补测边界 |
| [登录验证码实施记录](docs/CAPTCHA_REPORT.md) | v1.3 滑块验证、一次性票据与 Redis 故障语义 |
| [店铺前台开发指南](docs/STOREFRONT_DEV_GUIDE.md) | IDE 启动、体验数据、照片 / 商品图 / 头像与 OSS 联调 |
| [架构基线](docs/ARCHITECTURE.md) | 技术版本、图流程、API 与数据库设计 |
| [项目范围](docs/PROJECT_BRIEF.md) | 需求、MVP 与完成状态 |
| [S7 操作手册](docs/S7_RUNBOOK.md) | 部署、备份与恢复 |
| [第三方组件声明](docs/THIRD_PARTY_NOTICES.md) | 依赖组件与许可证 |
| [AGENTS.md](AGENTS.md) | 开发约定与文档阅读顺序 |

## 说明

- 本项目为毕业设计演示系统，所有业务数据均为合成数据，退款不涉及真实资金
- 默认只绑定本机回环地址，公网部署需要自行补充 HTTPS、会话与多实例方案
- 仓库暂未附加开源许可证，默认保留所有权利，仅供学习与交流；第三方组件及其许可见[第三方组件声明](docs/THIRD_PARTY_NOTICES.md)

## V22 升级

登录模式从 V21 的 41 张表合并至 37 张，包含 Flyway 历史表。[字段归属和约束](docs/ARCHITECTURE.md#登录模式的业务表合并v22) 适用于店铺开发库及其他 Sa-Token 登录库。

1. 先停止旧版 Java 及其他写入，备份整个目标库（包含 Flyway 历史），并在独立 MySQL 实例验证可恢复。备份可能含账号和用户数据，须限制权限且不得提交。
2. 用新版 Java 单实例启动。Flyway 先回填四组字段并重建外键，随后删除旧扩展表。不要手动整份执行 migrations.sql，也不要让新旧服务混跑。
3. 检查 Flyway V22 成功，核对订单、工单、退款申请和预检总数。按原扩展表行数分别核对订单 shop_id、工单 resolved_at、申请 review_id、预检 binding_version 的非空数量，复核店铺、工单和审核历史后再恢复写入。
4. MySQL 多条 DDL 无法整体回滚。若中途失败，保持停写，在独立空库恢复升级前备份并核验后，配套切回旧版 Java。若已恢复写入，须先保留并对账新增数据，避免用旧备份直接覆盖。

## V23 升级

仅登录模式生效。请先停止旧版 Java 和其他写入，完整备份并在独立库验证可恢复。随后用新版 Java 单实例启动，Flyway 自动执行。固定身份 V7 库不需要手工改名。

核对 Flyway V23 成功、37 张表、36 条中文业务表注释，并按[表名对照](docs/ARCHITECTURE.md#登录模式表名与注释v23)核对迁移前后的数据和外键。外部 SQL、数据库客户端收藏和报表中的旧表名需要同步调整。

改名与后续注释不在同一事务中。失败时保持停写，先检查迁移历史及实际表名，勿直接重放改名语句。需要回退时，在独立空库恢复升级前完整备份，核对后配套切回旧版 Java。已恢复写入时先保留并核对增量数据。
