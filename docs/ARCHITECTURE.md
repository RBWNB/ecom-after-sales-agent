# 项目交接：架构与技术基线

[功能概览](OVERVIEW.md) · [系统分层](#2-系统分层与数据流) · [Agent 流程](#3-当前-agent-流程及目标差距) · [状态恢复](#4-状态记忆与标识) · [知识检索](#7-rag-与证据门控) · [源码导航](#agent-子包导航)

默认工作流、存储边界及专项验证核对至 C189。下文以登录店铺为主，固定身份演示、历史验收和可选配置单独说明。用户确认的选择见[决策记录](DECISIONS.md)，环境参数见[运行手册](LOCAL_SETUP.md)与[Java 配置表](JAVA_CONFIGURATION.md)。

## 1. 技术栈及选择理由

| 组件 | 当前基线 | 确认/验证性质与理由 |
|---|---|---|
| 分层架构 | Java + Python，LangGraph Agent | 用户明确确认；Java 管业务规则/事务，Python 管模型与编排 |
| Java | JDK 21；既有本机记录 21.0.12/21.0.12.1 | 当前构建基线；厂商/补丁号不是用户单独确认的部署约束 |
| Java 框架 | Spring Boot 3.5.16 + WebFlux | 当前锁定实现；保留 WebFlux SSE 与专用 JDBC 阻塞池是用户确认方案 |
| 登录验证码 | tianai-captcha 1.5.6（SLIDER，Apache-2.0） | C117；只引 core，不引 Boot starter；挑战/票据可落本地或 Redis |
| 持久层 | MyBatis-Plus 3.5.17，Spring Boot 3 Starter | 用户明确确认；契合现有 Java 工程，显式 SQL 支撑事务和锁行 |
| 业务库 | MySQL Community Server 8.4.13 LTS + InnoDB | 用户明确确认；关系约束、事务、JSON 足以支撑本 MVP |
| JDBC 驱动 | Connector/J 由 Boot BOM 管理；已解析为 9.7.0 | BOM 管理策略已确认；解析值是既有构建事实，不另行手工覆盖 |
| 迁移 | Flyway；flyway-core/flyway-mysql 11.7.2 | 用户确认 Flyway；版本由 Boot BOM/对齐模块形成 |
| Java 构建 | Maven 3.9.16；Wrapper 脚本元数据 wrapperVersion=3.3.4 | 固定构建工具；两个版本字段不要混淆 |
| Python | 3.13.16 | .python-version / pyproject / lock 的当前固定值；已有本地安装验证 |
| Agent HTTP | FastAPI 0.143.1 + Uvicorn 0.52.0 | 当前锁定、启动与 SSE 已验证；适合 Python 异步接口 |
| 编排 | LangGraph 1.2.15 | 当前锁定；状态、条件路由、中断恢复已验证 |
| checkpoint | langgraph-checkpoint-sqlite 3.1.2 / AsyncSqliteSaver | 用户确认首版 SQLite、暂缓 Redis；本地暂停恢复使用文件存储 |
| 聊天模型接入 | langchain-openai 1.7.1，ChatOpenAI compatible API | 当前实现；统一 ModelAdapter 包装供应商调用 |
| 对话/核验模型 | 百炼 qwen-plus | 用户确认首版与同模型独立核验；别名不是不可变模型快照 |
| Embedding | 百炼 text-embedding-v4，1024 维 | 用户明确确认；document/query 类型分别用于建索引/查询，已实际连通 |
| RAG | ChromaDB 1.5.9 | C90 S7 使用 HTTP 连接单机 Chroma；历史演示和受控评测使用 PersistentClient |
| 辅助 Python 依赖 | httpx 0.28.1；Pydantic 2.14.1 等 | 以 requirements.lock/uv.lock 为准，不逐个视作用户选型决策 |
| Web | Vue 3.5.43 + Element Plus 2.14.7，坐席审核局部使用 React 19.3.1 + Tailwind CSS 4.3.5 | 前端方向来自材料并被原型采用；精确版本已锁定、构建通过 |
| Web 构建 | Vite 8.3.4 + @vitejs/plugin-vue 6.0.10 | 当前 package.json/package-lock 基线 |
| Node | 24.19.0；engines 为 >=24.19.0 <25 | .nvmrc 固定开发版本；已有本机构建记录 |
| 本地开发 | 本机脚本 + MySQL Docker Compose | 历史演示与评测沿用既有脚本和环境隔离 |
| S7 本机部署 | Compose 启动 MySQL、Chroma 与可重建Redis父段缓存；Vue、Java 与单 worker Agent 在宿主机手动启动 | C89 确认 macOS ARM 回环和独立数据，C90 确认应用手动启动，默认 Mock。见 [S7 操作手册](S7_RUNBOOK.md) |
| 实时人工接待 | Java WebFlux WebSocket + MySQL | 登录模式由 Java 接入同源连接、核验角色并提交消息。MySQL 保存队列和补读序号。单实例运行，无 MQ 和 Redis 依赖。 |

精确依赖来源：[pom.xml](../java-business-api/pom.xml)、[pyproject.toml](../agent/pyproject.toml)、[requirements.lock](../agent/requirements.lock)、[uv.lock](../agent/uv.lock)、[package.json](../web/package.json)、[package-lock.json](../web/package-lock.json)。以上是本项目版本快照，不宣称这些是当前最新发行版。

## 2. 系统分层与数据流

~~~mermaid
flowchart LR
    UI["顾客 / 坐席 / 管理员"] -->|HTTP · SSE · WebSocket| J["Java · WebFlux"]
    J -->|对话与恢复| A["Python · LangGraph"]
    A -->|工具调用与来源复核| J
    J -->|JDBC 阻塞线程池| DB[(MySQL)]
    J -->|父段缓存与验证码| R[(Redis)]
    J -->|附件与图片| O[(本地对象存储或 OSS)]
    A -->|检查点与会话| S[(SQLite)]
    A -->|向量检索| C[(Chroma)]
    A -->|关键词检索| B[文档 BM25 索引]
    A -.->|按配置启用| M[模型与嵌入服务]
~~~

顾客对话经 Java 代理 SSE，人工接待通过 Java WebSocket 传递消息。Java 校验身份、店铺和订单归属。Agent 只通过内部 HTTP 使用业务能力，实际模型调用的日志通过有界队列批量送回 Java。

- **接口服务层**：Vue只调用Java；Java代理Agent SSE，提供业务、坐席及FAQ维护接口。Python提供图运行/恢复和仅供服务间调用的派生索引同步入口，维护动作不进入模型工具目录。
- **业务规则层**：Java 是订单归属、业务事实、退款资格/金额、幂等与业务事务的权威端。Python 里的守卫约束调用流程，不复制最终业务判定权。
- **Agent 编排层**：维护图状态、拆分 FAQ 与业务事实需求、调用允许工具、检查结果、进入 HITL 和组织答复。
- **模型适配层**：包装 provider/model、消息、工具调用、能力声明、usage、结束原因及异常，降低图对供应商的依赖。当前公共类型仍含 LangChain AIMessage，不是完全脱离 LangChain 的自定义消息协议。
- **RAG子系统**：Java/MySQL保存在线权威政策正文，Markdown为种子来源档案；向量索引是可重建派生物。候选与输出前均核对Java来源快照，证据支持度仍独立于Java业务许可。
- **部署层**　[发布演示](LOCAL_SETUP.md#发布演示)用 Compose 启动 MySQL、Chroma 和 Redis，应用在宿主机运行。[店铺开发](LOCAL_SETUP.md#店铺开发)可复用基础设施，店铺文档索引使用独立目录。S7 命名卷的备份和恢复见[操作手册](S7_RUNBOOK.md)。

### 毕业后台登录模式

全站外观由 [theme.js](../web/public/theme.js) 在首屏渲染前恢复。[ThemeToggle.vue](../web/src/ThemeToggle.vue) 提供手动切换的起点，支持 View Transitions 且允许动态效果时播放圆形过渡。

管理员入口 [AdminWorkspace.vue](../web/src/AdminWorkspace.vue) 以分页账号列表为首页。新建账号、客户会话查阅、坐席调店和启停操作按需打开对话框。调店与启停在管理员明确提交后调用 Java 接口。日志中心的分类、筛选和分页分别作用于当前日志列表。

Web 入口 [Portal.vue](../web/src/Portal.vue) 用 Vue 实现「有应」登录页，沿用顾客与坐席端的暖白底、砖红主色。表单按系统偏好切换深浅色，口令可临时显示，提交时恢复遮挡。各角色页使用同一透明方形标志，门户和顾客入口都声明 32px PNG favicon。

`AFTER_SALES_AUTH_MODE=sa-token` 在 MySQL 模式下追加独立 Flyway V8–V33。Java 签发 Sa-Token 登录会话并持久校验账号角色；Web 通过 Java 访问业务和管理 API。Java 绑定当前客户及其归属订单，Python 校验会话归属，业务请求仍由 Java 的订单、退款与工单事务落库。跨用户查阅使用单独的管理员接口，Agent 返回公开消息，Java 完成逐次读取审计。Java 与 Python 内部接口通过共享服务凭据相互认证。固定身份演示仍使用 V1–V7 迁移。[后台交付](RBAC_SELECTION_PROPOSAL.md#14-sa-token-实现与验证)

登录页默认使用 SLIDER 滑块拼图。Java 提供匿名的 `POST /api/auth/captcha/generate` 和 `/api/auth/captcha/check`，两者仍要求 `X-After-Sales-Request`；校验成功后签发 120 秒一次性 ticket，登录接口在密码校验前消费 ticket。挑战数据和 ticket 由 `after-sales.auth.captcha.store=local|redis` 选择存储；S7 手动模式使用 Redis，C89 全栈回放显式关闭。Redis 异常按 fail-closed 返回 503；Sa-Token 会话仍在 Java 内存，不构成多实例会话共享。[实施记录](CAPTCHA_REPORT.md)

MySQL 迁移集中在一个 [db/migrations.sql](../java-business-api/src/main/resources/db/migrations.sql)。Flyway 按分段标记读取 SQL 正文，以原迁移名分别解析、校验和执行。每版的中文说明放在段外。演示和持久化冒烟模式读取 V1–V7，Sa-Token 业务模式额外读取 V8–V33，已有库可按原历史升级。新增迁移应追加新段，并使用 `base` 或 `portal` 标明模式。

### 登录模式的业务表合并（V22）

登录模式全新库共 40 张表，包含 Flyway 历史。旧版迁移仍按原顺序执行。登录模式下用下表定位原有字段。

| 旧表 | V22 表名 | 读取与写入约束 |
|---|---|---|
| `store_order_detail` | `sales_order` | 有店铺的订单才有商品快照、数量和配送站点。改址申请和物流卡片引用生成键 `store_order_id`，普通演示订单不能被误引用。 |
| `ticket_resolution` | `service_ticket` | 以 `resolved_at` 标识已有结论，只允许首次办结写入。内部备注仍由坐席接口单独投影。 |
| `refund_review` | `refund_application` | `review_status` 独立于申请状态，保留审核时间、版本、修订号、审核人和历史关联。生成键 `review_id` 只允许引用已进入审核的申请。 |
| `refund_review_preview` | `refund_preview` | 普通预检无绑定。绑定预检须保留版本，且只能指向人工表单或补充审核中的一个。 |

物流快照、退款修订、审核历史、工单历史和回执继续独立维护。固定身份模式 V1–V7 不依赖合并字段。V22 表名仅用于追溯迁移，当前登录模式请查下表。

### 模拟配送与退款入账（V24）

登录模式仅在 `order_main` 增加模拟扣款、退回时间和下一次配送时间。Java 在 JDBC 调度器上按到期时间分批锁定订单，跳过已加锁行，按物流节点更新订单与物流。顾客操作按身份和订单加锁校验。暂停运输按真实 UTC 记录停滞起点，不修改 72 小时门槛。

审核通过在原裁决事务中核对扣款、实付和本次确认金额，写入唯一退回时间，原子增加 `user_customer.simulated_balance` 并终止配送。重放沿用审核回执。无扣款快照的旧订单不入账，退回失败会回滚本次审核。固定身份模式保持 V1–V7。

### 登录模式表名与注释（V23）

登录模式使用小写英文和下划线，按业务模块统一前缀。V23 用一条 MySQL RENAME TABLE 语句同时改名 24 张表，随后逐表写入 36 条中文表注释。Flyway 自管的 `flyway_schema_history` 保持原样。字段、业务编号、接口及原有显式约束名称不变。MySQL 可随表名更新自动生成的外键和检查约束名称。

固定身份演示和持久化冒烟库继续使用 V1–V7。共享 Mapper 在固定身份模式用 MyBatis-Plus 表名处理器映射回 V7 的六个旧表名。该处理器不作用于 JdbcTemplate，新增跨模式查询时要分别验证两个库。历史评测证据保留原键名。升级要求见 [运行手册](LOCAL_SETUP.md#v23-升级)。

| V22 表名 | V23 表名 | MySQL 表注释 |
|---|---|---|
| `customer_account` | `user_customer` | 客户业务信息、模拟余额及购物车版本 |
| `portal_account` | `user_account` | 登录账号、角色、店铺归属及会话状态 |
| `service_shop` | `shop_info` | 店铺基础信息 |
| `shop_product` | `shop_product` | 店铺商品、规格及上下架状态 |
| `customer_cart_item` | `shop_cart_item` | 客户购物车商品及数量 |
| `sales_order` | `order_main` | 订单主体、实付金额及商城商品快照 |
| `order_logistics` | `order_logistics` | 订单物流状态和最近一次物流事件 |
| `delivery_address_request` | `order_address_request` | 订单收货地址变更申请及审核结果 |
| `storefront_shipment_card` | `order_shipment_card` | 订单物流卡片在会话中的展示记录 |
| `refund_application` | `refund_application` | 模拟退款申请及当前审核信息 |
| `refund_preview` | `refund_preview` | 模拟退款资格预检、金额快照及确认状态 |
| `staff_refund_form` | `refund_staff_form` | 人工客服发出的模拟退款表单 |
| `refund_review_revision` | `refund_revision` | 模拟退款申请历次修订及确认信息 |
| `refund_review_history` | `refund_review_history` | 模拟退款审核操作历史 |
| `refund_review_ticket` | `refund_ticket` | 模拟退款申请与工单的关联 |
| `service_ticket` | `ticket_main` | 售后工单主体及办结信息 |
| `ticket_matter` | `ticket_matter` | 工单事项及当前工单关联 |
| `ticket_status_history` | `ticket_status_history` | 工单状态变更历史 |
| `ticket_supplement` | `ticket_supplement` | 工单补充信息 |
| `business_operation_receipt` | `sys_operation_receipt` | 业务写入操作回执及幂等校验信息 |
| `live_handoff` | `handoff_session` | 人工接管会话及坐席分配状态 |
| `live_handoff_event` | `handoff_event` | 人工接管会话消息及事件 |
| `live_handoff_request` | `handoff_request` | 人工接管请求与会话的幂等映射 |
| `live_handoff_ticket` | `handoff_ticket` | 人工接管会话与工单的关联 |
| `faq_document` | `faq_global` | 平台通用常见问题及政策文档 |
| `shop_faq` | `faq_shop` | 店铺专属常见问题与解答 |
| `knowledge_document` | `knowledge_document` | 知识库文档主体 |
| `knowledge_version` | `knowledge_version` | 知识库文档版本及发布状态 |
| `knowledge_chunk` | `knowledge_chunk` | 知识文档分块及来源定位 |
| `knowledge_task` | `knowledge_task` | 知识文档解析及索引处理任务 |
| `chat_attachment` | `media_chat_attachment` | 客户聊天附件及发布和清理状态 |
| `portal_media` | `media_asset` | 商品图片及用户头像等媒体资源 |
| `sys_login_log` | `log_login` | 账号登录审计日志 |
| `sys_operation_log` | `log_operation` | 业务操作及结果审计日志 |
| `agent_run_log` | `log_agent_run` | 智能体工作流运行摘要及耗时 |
| `ai_llm_call_log` | `log_llm_call` | 模型调用及用量日志 |

## 3. 当前 Agent 流程及目标差距

[会话入口](../agent/src/after_sales_agent/memory/conversations.py)为新任务选择协议。店铺默认使用统一意图和领域子图（`intent_version=2`、`graph_version=2`），语义协议为第五版。模型提供本轮目标和证据，[interpret](../agent/src/after_sales_agent/graph/interpret.py) 校验并编译步骤。图中实线表示控制流，虚线表示顾客下一次请求。

~~~mermaid
flowchart TD
    M[会话记忆] --> FU{明确回访或紧接上轮的选择}
    FU -->|命中只读规则| RO[核对允许范围与本单记录]
    RO --> E
    FU -->|进入规划| I{语义理解与计划编译}
    I -->|语义回访| RO
    I -->|纯闲聊| C[校验类别和入口范围 · 选择本地短句]
    C --> P[publish_chat] --> E([本轮结束])
    I -->|需要补充| Q[保存待答问题]
    Q -.->|绑定问题的回复| M
    I -->|直接答复| E
    I -->|知识咨询| K[按入口选择 FAQ、店铺或通用文档]
    K -->|已独立答复| E
    K -->|FAQ 证据或混合任务| G{业务守卫}
    I -->|业务办理| G
    G -->|下一步| D[订单物流 / 退款 / 工单接待 / 改址 / 共享工具]
    D -->|步骤回执| G
    D -->|需明确事项| Q
    D -->|合格退款草稿| H{{等待确认}}
    F[坐席表单确认入口] --> H
    H -.->|确认| S[提交模拟申请]
    H -.->|取消| X[取消预检]
    S --> R{确定结果的去向}
    X --> R
    R -->|普通对话| G
    R -->|坐席表单| E
    G -->|失败或写入未决| U[说明缺口 · 未知写入保留原操作] --> E
    G -->|需要答复| A[整理事实与引文] --> G
    G -->|答复完成| E
~~~

- **闲聊**　C161 默认开启。父图确认单目标、整句证据、无待办冲突后，只向 [service_chat](../agent/src/after_sales_agent/graph/service_chat.py) 传类别和入口范围。子图不再调用模型，由父图统一发布回复。空计划本身不能触发闲聊。[离线验证](BOUNDED_CHAT_PLAN.md#7-实施与离线验证)
- **业务**　[父图](../agent/src/after_sales_agent/graph/workflow.py)串行调度。[领域子图](../agent/src/after_sales_agent/graph/domains.py)校验当前授权步骤并复用执行器。[守卫](../agent/src/after_sales_agent/graph/operations.py)按步骤编号和工具名核对回执。独立扩展查询可以部分成功，明确投诉才可按对应授权建单。
- **退款**　Java 预检通过才展示草稿。父图负责[中断与恢复](../agent/src/after_sales_agent/graph/refunds.py)。确认后提交申请，取消不建申请。结果确定后可继续同一任务中已授权的投诉。写入结果未知时保留原键，禁止自动重放。坐席审核与顾客确认分开，见[退款审核](STAFF_REFUND_REVIEW_REPORT.md)。
- **商品问题**　[第五版只读分流](SHOP_RAG_ANSWER_PLAN.md#7-p2-商品分流与消息顺序)区分购买快照、在售资料和文档属性。编译器只将满足条件的商品读取改为文档查询，保留独立目标下标及已有授权校验。顾客端未取得序号的问题随同轮回复定位，服务端序号到达后按历史排序。
- **兼容**　旧任务保留原协议。统一入口将 `planner_adjustments` 初始化为 1，常规失败不会触发旧图的 `replan`。模型失败不会在同轮自动改用旧授权逻辑。第五版关闭后按第四、第三、第二版顺序看配置，详见[启动和回退](LOCAL_SETUP.md#店铺开发)。

历史依据按问题查阅：[统一入口](UNIFIED_INTENT_REPORT.md) · [子图切换](DOMAIN_SUBGRAPHS_REPORT.md) · [口语复测](SPOKEN_RETEST.md) · [语义授权](SEMANTIC_AUTHORIZATION_REPORT.md) · [第四版](ACTION_INTENT_REPORT.md) · [第五版](RECEPTION_INTENT_REPORT.md) · [D78 错分及复测](INTENT_GOAL_COVERAGE_REPORT.md)。定向复测不能替代全量准确率。

`tool_registry.py`的ToolSpec统一schema、输出模型、路径、依赖、副作用和模型可见性，`execution.py`集中派发和预算。启动时注册并检查重复/缺依赖/循环；不是运行时热加载插件。`submit_refund`只供HITL后的专用节点，不能由模型计划选择。

当前默认同任务8次工具调用，同一只读步骤最多2次尝试；旧规划路径的格式修正和重规划合计最多 1 次；每段执行90秒deadline，图recursion_limit=60，答复节点还有12次防循环上限。预检为副作用操作，不自动重试，并为确认保留调用额度。Qwen SDK的max_retries=1包含在该段deadline内，日志按适配器调用而非底层HTTP重试记数。

## 4. 状态、记忆与标识

[服务启动](../agent/src/after_sales_agent/api.py)时，`AsyncSqliteSaver` 和 [SessionStore](../agent/src/after_sales_agent/memory/session_store.py) 打开同一个 SQLite 文件。店铺开发默认在 `agent/runtime/dev/checkpoints.sqlite`，发布演示在 `data/agent/checkpoints.sqlite`。以下以顾客确认退款为例。

1. 父图在执行步边界保存状态。按 `thread_id` 找会话，`checkpoint_ns` 区分父图和子图调用，`checkpoint_id` 定位快照。`writes` 保存任务写入，行数不能用来统计业务办理次数。
2. 审批节点调用 `interrupt` 暂停。刷新只读取可公开的表单，不能凭历史消息恢复授权。
3. 收到确认后重新核对身份、订单、会话版本、审批编号和预检有效性。用 `Command(resume=...)` 恢复原任务。Java 用幂等键和事务防止重复申请，最终业务状态以 MySQL 为准。

- 图schema_version=2；缺版本按legacy兼容，未知版本/不明归属只读隔离。保留旧节点、turn和原操作键，不清空重建旧任务。
- thread标识会话，task连接追问及HITL续接，turn区分请求，operation/approval/question/event各有独立标识。图中原turn的幂等键在HITL恢复时保留，请求日志可使用新的turn。
- `conversations.py`负责命令互斥、版本/归属、后台执行、公开事件先存后发及读取投影。断开流的显示不取消可能已提交的业务请求；新请求并发/旧表单冲突返回409。
- [记忆投影](../agent/src/after_sales_agent/memory/context.py)保留近期8轮完整对话和约1500字符结构化历史摘要；输入含系统提示/工具目录受12000保守字符预算限制。不可在裁剪时拆开工具调用/结果；必要当前轮超预算则安全退出。摘要只记录历史目标/动作ID，不继承授权或升级成当前事实。
- 同一配置SQLite中，LangGraph自管checkpoints/writes；应用独立管理app_schema_version、app_sessions、app_public_events、app_inbox_ai、app_operations、app_approval_bindings、app_deleted_sessions。私有操作有原键/固定payload/摘要；公开历史白名单投影，不暴露凭据或完整请求。
- 出站前记录IN_FLIGHT；重启将残留写入转UNKNOWN，不自动重放或生成新键。启动先核对已有checkpoint的中断表单，修复目录保护，再运行清理；确定成功回执缺公开结果时只补本地投影。
- 旧状态登记前做一次SQLite备份；缺活动时间用首次登记时间。DELETING/已删除墓碑不能被旧checkpoint重导入。SQLite/备份仍含私有状态，不提交Git。
- `retention.py`启动及每小时扫描闲置30天候选；历史GET/列表不续期，用户动作与执行结束续期。同thread锁下重查，DELETING提交→saver删除提交→应用清理；失败重启继续。活动、HITL、IN_FLIGHT/UNKNOWN、隔离状态受保护。不是跨库原子事务，也未验证多worker。
- Vue通过Java分页读取历史，localStorage仅保存thread引用；刷新不运行业务图。选择新会话使旧请求/迟到SSE失效；确认绑定原thread/approval/version。Java只读预检状态决定valid/expired/unknown，后两者禁确认、允许取消。
- MySQL的agent_thread_id仅业务关联，不对SQLite建外键；清理会话不删除MySQL业务/审计/日志，也不扫描Chroma、旧目录或S1资产。不承诺SQLite逻辑删除后文件立即缩小。

### 同订单跨会话跟进

[C193 会话续办复验](STAGE4_CONTINUATION_OFFLINE.md)补充明确的本单退款进度和紧邻的原号回查。选定工单后，下一轮明确要求补充须重新通过授权和本会话事项校验。指定目标随请求摘要绑定，Java 锁内拒绝目标变化或结案后的精确补充。登录订单的人工排队阶段继续使用 WebSocket，由 Java 在唯一关联工单范围内处理明确的补充与进度指令。AI 聊天入口仍拒绝排队中的新消息。

[C173 稳定性实测](MEMORY_STABILITY_REPORT.md)在独立 MySQL 和顾客浏览器完成 16 次真实规划，业务结果 16/16 符合预期。连续改口时规划有变化。并发只覆盖一次坐席更新前后读取，未验证多实例或持续负载。

C169 [真实 Qwen4 Max 口语实测](MEMORY_QWEN_BROWSER_REPORT.md)中，4 道故障题均召回，两道历史工单题漏查，一道明确拒查仍走普通读取。当时的回访守卫未覆盖全部普通查询。

[独立 MySQL 与 Computer Use 实测](../outputs/毕业设计-设计讨论与技术选型记录.md#同订单记忆独立库实测)覆盖重启、同订单新会话、进度复查和隔离。C168 已针对第三个会话和带商品名的追问完成[独立库复测](../outputs/毕业设计-设计讨论与技术选型记录.md#多会话召回与语义触发复测)。

C167 登录店铺顾客普通进入仍复用本单最近会话。空闲时点「新对话」通过 Java 的 `POST /api/agent/sessions?fresh=true` 创建同订单新会话。Java 从登录身份和订单头核验归属。历史下拉可返回原会话。新会话不继承审批、工单选择或排队授权。

- C170 第五版模型规划后、普通查询和历史回访分流前，[拒查守卫](../agent/src/after_sales_agent/tools/read_scope.py)按本轮分句限制读取。混合意图只保留模型已提出且顾客独立要求的查询。工单或退款拒查与另一项历史查询并存时，可用完整肯定分句作为该查询的证据，拒查分句不提供历史范围。工单进度动作缺少回访标记时，明确旧工单指代可补判，当前会话指代除外。Java 对单类回访只查指定类别，省略 scope 兼容原双类查询。见[真实复测和离线补修](MEMORY_READ_SCOPE_REPORT.md)。
- C171 [混合意图实测](MEMORY_MIXED_BROWSER_REPORT.md)确认按编号续查时会回到双类读取，可能重新读取上一轮排除的类别。首句携带完整编号也未必命中，多个肯定目标可能只查当前会话。以上为该批被测版本的限制。
- C172 [四项修复实测](MEMORY_MIXED_FIX_REPORT.md)。只读候选保存在 checkpoint 的 followup_choices，绑定顾客、订单和会话，紧接候选答复时只接受所列编号和类别。选错时保留原候选，不读库。按类别缩小范围仍重查并与原候选取交集。完整 TK、RF 编号可由本轮原文提取，Java 校验编号类型，按顾客、订单和编号精确查询，不受最近十条窗口限制。明确并列的退款与工单历史查询可合并一次只读调用，分项展示每类最近十条状态。口语拒查覆盖“甭管了”“先放一边”“先搁一搁”。
- 第五版 [interpret](../agent/src/after_sales_agent/graph/interpret.py) 在模型规划前对当前完整原话做[回访匹配](../agent/src/after_sales_agent/graph/followup.py)。例如「上次那件事怎么样了」「之前的退款呢」。有待答、待审批、结果未知或混合写入诉求时不走此分支。未匹配时复用第五版[语义规划](../agent/src/after_sales_agent/tools/reception.py)。模型可返回 `followup=progress` 或 `episode`，缺省为 `none`。常规单目标语义回访要求本人、本单、无条件且证据等于本轮完整原话，类型与目标必须一致。语义回访只派发只读工具，记录 `semantic_followup`。历史进度可跨轮询问，故障经历仅在新会话首句召回。
- 只读工具 `query_order_followup` 复用调用预算、重试和轨迹。[DomainReads](../java-business-api/src/main/java/edu/demo/aftersales/service/business/DomainReads.java) 校验本人订单和店铺关联，订单主键跨店唯一。按本人和本单查询退款、工单各最近十条供选择。多项时回复编号再查，不写入工单选择范围，不影响原会话查询及 C43 的合单边界。
- 新会话首句「我的耳机还是不行，怎么办」等复发描述先经 Java 核验，再按活动时间倒序读取同人同单最近五个有效旧会话，每个最多八条顾客消息。跳过无关会话，遇明确纠正或解决标记停止向前查，识别到多种冲突故障时追问。仅使用最近匹配会话内的尝试，不跨会话拼接操作。[固定词表](../agent/src/after_sales_agent/memory/episodes.py)仅识别部分设备问题、明确做过的操作，最多列三项，向顾客核对。无可靠线索就询问现象，不从客服建议或“都试过了”推断尝试。仅取 IDLE、WAITING_USER 且未受迁移保护、闲置不足 30 天的来源。
- 按需提取，不另存聊天索引，不续期。来源删除后不再读取，已发到新会话的答复按新会话历史保留。MySQL 业务事实仍按业务生命周期查询。此路径无新增模型调用或数据库迁移。

## 5. HTTP / SSE 交互

所有路由均为**已实现接口**，不代表完整鉴权已实现。

| 调用方向 | 路由 | 约定 |
|---|---|---|
| Web→Java | POST /api/agent/sessions；GET /api/agent/sessions | 显式新建；当前身份目录，cursor/limit分页 |
| Web→Java | GET /api/agent/sessions/{thread_id} | 安全历史/表单/任务状态；after_sequence/limit分页，不运行图 |
| Web→Java | POST /api/agent/chat | JSON message、thread_id、state_version及可选question_id；响应SSE |
| Web→Java | POST /api/agent/resume | thread_id、approval_id、state_version、confirm/cancel；确认仅reason/notes |
| Web→Java | GET /api/tickets | 获取演示用户工单 |
| Web→Java | PATCH /api/tickets/{ticketId}/status | 推进状态，重复当前状态幂等 |
| Web→Java | POST/GET /api/faqs；GET/DELETE /api/faqs/{id} | 新增、分页查看/详情、逻辑删除；创建返回202，不代表已生效 |
| Web→Java | POST /api/faqs/{id}/sync-retry | 原目标有限重试/核对；目标指纹切换须显式请求，不恢复已删除内容 |
| Java→Python | POST/GET /agent/sessions；GET /agent/sessions/{thread_id} | Java覆盖身份/订单，Python核对目录归属 |
| Java→Python | POST /agent/chat/stream | 注入固定 demo-user / OD20261015001 后运行图 |
| Java→Python | POST /agent/resume | 恢复 checkpoint |
| 运维探测→Python | GET /health | 服务状态和模型 provider |
| Python→Java | POST /internal/tools/orders/query | 查询归属订单 |
| Python→Java | POST /internal/tools/logistics/query | 查询当前物流 |
| Python→Java | POST /internal/tools/refunds/preview | 资格/金额/草稿和内部短期凭据 |
| Python→Java | POST /internal/tools/refunds/preview-status | 受控请求体传凭据/可信上下文；只读有效期元数据，不进模型工具目录 |
| Python→Java | POST /internal/tools/refunds/submit | 用户确认后的规则复验和模拟写入 |
| Python→Java | POST /internal/tools/refunds/cancel | 显式取消后的条件转换及幂等回执，结果未知时保留原操作 |
| Python→Java | POST /internal/tools/tickets/context | 只读核对本会话已关联事项，供明确授权后的保守续接 |
| Python→Java | POST /internal/tools/tickets | Java按事项建单、复用或关联后续单，操作键回执可重放 |
| Python→Java | POST /internal/telemetry/llm-calls/batch | MySQL 模式下接收 1—50 条调用元数据 |
| 评测→Java | GET /internal/telemetry/llm-calls/count?turn_id=... | 按 UUID 轮次核对入库数 |
| 初始化→Java | POST /internal/faqs/seed | 仅固定六条演示ID的显式幂等初始化，不覆盖正文或复活墓碑 |
| Python→Java | GET /internal/faqs；GET /internal/faqs/{id}/source | 分页读取全部权威源/墓碑及当前单条同步目标 |
| Python→Java | POST /internal/faqs/validate | 批量核对版本/hash/目标指纹及有效状态，返回权威来源快照 |
| Java→Python | POST /internal/faq-index/sync | 带固定操作标识的UPSERT/DELETE，完整匹配回执后确认同步 |

Vue 使用 fetch 读取 **POST 响应中的 SSE 数据**，不是浏览器原生 EventSource GET。用户命令与恢复是 HTTP，事件/最终答复通过同一响应流返回。店铺问候与本单查询的回复阶段支持模型流式读取，按已检查的片段发送临时预览。人工聊天使用同源 /api/handoffs/ws，客户与领取坐席的文字直接通过 Java 落库并推送。Agent 在交接点复核接待状态，管理员与客户历史按公开事件编号合并。[实时人工接待](LIVE_HANDOFF_REPORT.md)

关键事件：agent_started、plan_created/adjusted/validated、clarification_required、tool_retry、route_plan、business_check_planned、business_check_tool_scheduled、search_faq_started/result、evidence_check_result、tool_start/result、rule_result、business_check_completed/failed、approval_required/decision、refund_cancelled、model_step、assistant_message、done/error。完整 UI 字段见 [事件映射](../outputs/聊天界面原型与执行事件映射-v1.md)。

普通聊天遇到已有未处理 interrupt 时返回 409；无待确认状态的恢复也返回 409。Java 代理丢弃客户端传入的身份/订单/金额字段；Python已核对thread的owner/order及approval/version；仍为固定演示身份，不构成真实登录鉴权。服务间接口也尚无鉴权，不能直接按生产安全能力描述。

### 人工接待实时辅助

C119 在登录模式下使用[独立的私有建议请求](LIVE_ASSIST_PLAN.md)。工作台仅对当前接待的新顾客文字发起 POST /api/handoffs/{id}/suggestions，提交 seq 和 refresh。Java 从本次接待读取内容，校验 ACTIVE、领取人和店铺，向 Python 的 POST /internal/handoffs/intent 发送脱敏文字。模型没有业务工具。分类前后的 JDBC 工作分别调度，网络调用不持有业务事务。建议不写入聊天事件、公开历史或工作流。

[业务建议接口](../java-business-api/src/main/java/edu/demo/aftersales/service/business/HandoffAdvisor.java)按意图注册，重复注册启动失败。退款实现复核接待与最新序号，根据当前订单、物流、申请和表单状态生成受限动作。新增领域需扩展 Python 分类契约和 Java 枚举，注册只读处理器并显式接入坐席动作。不会根据模型返回的路径或指令直接调用接口。

### 坐席工单辅助

登录模式的 MySQL 坐席可对处理中的工单按需调用 `POST /api/tickets/{id}/draft?updated=...`。Java 在 JDBC 线程复用工单列表的店铺范围读取单张快照，检查更新时间，将建单诉求、业务事实、动作、待核实项、下一步和最近一次补充诉求传入受服务凭据保护的 `POST /internal/tickets/draft`。不传入坐席正在编辑的表单、照片和完整对话。自由文本截断并遮盖长数字和常规邮箱，无法保证消除所有个人信息。

Agent 复用当前模型适配器及调用日志，不提供工具，受控评测运行时不开放。Mock 显示模拟模板。Java 返回前再次读取并比对快照。建议仅用于填写空白字段，人工核对后走原状态接口，不能代发消息、审核退款或变更地址。该功能依据历史交接信息，不查询实时订单，不代表已办结。草稿暂存于当前工作台内存，刷新页面或退出登录会丢失。

坐席资料中的 `documents_enabled` 只反映 Java 文档管理开关。店铺问答维护、文档索引、检索与回答分别判断，不根据管理入口推断 RAG 可用性。

### 顾客端小应

订单目录与咨询欢迎区共用 `ServiceSteps.vue`，按 Java 返回的订单、物流与退款状态展示进度。已登记店铺只显示「问问有应」，未登记的历史订单保留「查看本单咨询」。前者在无草稿时预填首个建议，不触发发消息、建单或退款。店铺咨询沿用原有会话创建、FAQ 重读、人工转接和退款确认流程。建议由 `serviceGuide.js` 按商品名称和订单状态本地选择，不代表模型推断或服务资格。文字草稿在顾客页面内按订单入口、指定历史会话分别保留，刷新清空。

正式顾客端与原型共用 `Xiaoying.vue`。跟随站点主题，浅色显示琥珀气泡，深色显示青瓷灯笼。进入咨询时先用已有订单信息挂载欢迎卡，店铺指南与会话并行读取。首个成功快照将历史消息与欢迎卡位置一起更新，历史消息不播放新回复的入场动画。会话就绪后才展示接入状态并启用对应操作。卡片在聊天流中，位于已有记录之后、本次新消息之前，视口从卡片顶部开始。它不写入历史、不遮挡输入区，选题只预填。人工接待或排队、退款待确认、待补充信息及只读会话保持原有消息优先。进度条突出当前节点，运输中和派送中播放两次流光。欢迎形象单独参加视图过渡，消息中的小头像不占用过渡名称。支持减少动态效果，主题变化不重建会话。

### Web 交互动效

登录、顾客端、坐席端、管理端及顾客原型共用 `web/src/motion.css` 与 `web/src/motion.js`。按压、控件、内容和场景的基准时长分别为 90、160、220、300 毫秒，属于本项目的界面参数。Vue TransitionGroup 按订单 ID 排列筛选结果。导航选中背景、主从详情、单条新消息和进入咨询时的商品图使用局部指令，避免为动效重新挂载表单或随 SSE 文本增量反复播放。商品过渡仅在来源可见、订单匹配且时间间隔不超过 700 毫秒时启用。

[登录页](../web/src/Portal.vue)使用[独立样式](../web/src/login.css)与[内联 SVG 小应](../web/src/LoginFriend.vue)，保留原日月切换，夜间复用顾客端灯笼小应。顾客、坐席与管理员共用入口。Java 从 classpath 加载 600×360 家居插画和两套 110×110 暖棕缺口及高光拼图模板，仍由 Tianai 随机定位和裁切。验证时在卡片中收起输入区，挂载同源 Tianai 拼图，保留 SDK 原始尺寸、采样与票据流程。取消时销毁组件，当前挂载已失效的成功回调不能提交。服务端登录成功且已取得身份后才播放暖光转场。系统减少动态效果时跳过新增动画与转场等待。

C156 已接入[正式顾客端](../web/src/customer/CustomerPortal.vue)。保留原 ThemeToggle、主题扩散与小应深浅色变身。顾客页使用[局部样式](../web/src/customer/echo.css)与[动效函数](../web/src/customer/echo.js)，退场 160ms，入场 300ms，列表错峰 40ms、最多延迟 240ms。头像转场只记来源位置、订单键、类型和时间，超出 700ms 或目标不匹配即放弃。个人中心数字列只在视觉层滚动，原值供读屏读取。顾客端动效默认开启，开关位于「我的 → 我的服务 → 界面动效」，只影响当前页面会话，系统减少动态效果优先。未读提醒由 C157 的独立接口提供。

商城下拉复用购物车读取接口。加购成功后显示价格旁的 +1、弧线气泡与 2 秒提示。数量和合计只显示更新后的数值，不插值金额。仅对已从服务端返回列表消失的商品或店铺播放退场，并禁用退出中的控件。物流进度按现有步骤逐段展示，展开时按实际位置补位，不生成额外物流事件。

保留原主题切换与原生 dialog 的焦点、键盘行为。浏览器缺少离散属性过渡支持时，弹窗直接关闭。系统开启减少动态效果时停用新增动效。界面状态和业务请求均无需等待动画结束。构建后可设置 `S6_PLAYWRIGHT_MODULE` 指向本地 Playwright 模块，运行 `node scripts/verify_motion.cjs`，通过本机 Chrome 和离线接口数据验证关键交互。

[有应动效预览](../web/prototype/echo/Preview.vue)保留为独立的历史样例。运行 Web 开发服务器后访问 `/prototype/echo/`，从「我的」体验六个页面。沿用 Vue 3，使用 CSS 和 Web Animations API，不读取正式账户、主题或会话。购物车、余额和聊天仅在内存里演示，刷新即重置。预览参数不改变上述正式端基线。

### 顾客店铺未读提醒

C157 以店铺为展示单位，以登录顾客和消息来源为已读记录单位。店铺头像、手机导航、桌面侧栏及最近联系显示红点。进入聊天后，前台页面首次成功加载即确认进入时的全店快照，包括未逐条打开的其他订单。随后仅确认当前会话进入消息流可视区的回复。后台页面、加载失败和只访问列表不提交回执。普通页面前台每 15 秒刷新，切页、回到前台及看到新回复时对账。读取出错保留上次状态。进度以服务端为准，跨设备在下次同步时更新。

- [Agent](../agent/src/after_sales_agent/memory/session_store.py) 的内部 `GET /internal/storefront/inbox` 按当前顾客返回有效订单会话。SQLite 的 `app_inbox_ai` 只在新增非空正式 `assistant_message` 的事务内记录会话、序号和接收时间，随会话删除。重放、导入旧 checkpoint、流式预览、工具事件和人工历史投影均不推进该位置。
- [Java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/CustomerInbox.java) 从登录身份和本人订单确定店铺。未登记店铺的历史订单按订单隔离。人工文字只统计 MySQL 中每个接待的 `AGENT/MESSAGE`，通过 `handoff:<event_id>` 关联 WebSocket 消息和历史投影。用户发言、系统通知和退款表单不计入。AI 的 `sequence` 和人工接待的 `seq` 各自比较，时间只用于排序。
- `GET /api/customer/inbox` 返回 `has_unread`、`unread_shop_count` 与每店一项的 `items`。有未读时优先定位最近未读回复所属的订单与会话。具体订单入口保留原上下文。`/api/customer/recent` 继续供个人中心使用。
- `POST /api/customer/inbox/read` 接收 `shop_id` 和 `read_snapshot`，每项含 `source_type`、`source_id`、`sequence`。[前端](../web/src/customer/inbox.js) 每批至多 500 项。Java 等内部读取完成后将同步事务调度到 JDBC 线程，整批校验归属及上限，冲突返回 409。独立的 `customer_message_read` 表按顾客、来源类型和来源会话唯一，取较大值防止乱序回退。已读操作不改变会话活跃时间。清理后的会话不再参与收件箱聚合，MySQL 进度不包含正文。

上线和独立验证见[操作手册](S7_RUNBOOK.md#顾客未读提醒升级与验证)。

## 6. 存储、物理表及事务

### 存储职责

| 数据 | 存储 | 权威边界 |
|---|---|---|
| 订单、物流、工单、退款、知识版本、操作审计 | MySQL | Java 读写，登录库和固定身份库分开迁移 |
| 图状态、人工确认、会话历史、未决操作 | SQLite | 用户只能读取公开投影 |
| FAQ 与文档检索 | Chroma、文档 BM25 | 派生索引可重建，候选资格与引用须经 Java 复核 |
| 版本父段、验证码挑战和一次性票据 | Redis | 父段可回源，验证码不可用时拒绝登录 |
| 附件、商品图、头像 | 本地对象存储或 OSS | Java 校验访问范围 |

登录库按[迁移清单](../java-business-api/src/main/resources/db/migrations.sql)核对。V22 合并业务表，V23 更名，V26 引入物流事件，V27 增加知识版本控制，V32、V33 分别扩展审核工作台和顾客售后操作。下表和早期报告中的 V7 表名仅适用于固定身份模式。

原演示库仍为Flyway V1—V4九表。S3独立库追加V5后为十表，S4代码追加V6和V7后为十三表。V1部分表由business-mysql复用，V1—V5脚本保留原样。

S7 登录模式使用独立 MySQL `after_sales_s7`。V8 增加认证账号及审计操作者列，V9 增加接待、关联工单、排队申请与聊天事件。V10 增加客服退款表单、审核与资料版本、关联工单及办结记录。[审核契约与验收](STAFF_REFUND_REVIEW_REPORT.md)MySQL 与 Chroma 使用各自的 Compose 命名卷。SQLite 会话由宿主机 Agent 写入 `infra/dev/<实例>/data/checkpoints.sqlite`。

| 固定身份 V7 表 | 用途与核心关系 |
|---|---|
| customer_account | 一条演示客户，非账号认证表 |
| sales_order | 客户订单；单商品展示摘要，paid_amount 为 DECIMAL(12,2) |
| order_logistics | order_id 同时为 PK/FK，一订单一份当前快照 |
| refund_preview | 客户/订单 FK；唯一 token_hash、规则版本、金额快照、有效期和消费状态 |
| refund_application | 客户/订单/预检 FK；preview_id 唯一、idempotency_key 唯一 |
| service_ticket | 客户 FK、可空订单 FK；(customer_id,idempotency_key) 唯一；版本化 context_snapshot JSON |
| ticket_status_history | 工单 FK；初始历史及每次有效状态变更 |
| sys_operation_log | 多态 biz_type/biz_id 和会话关联，不设置业务强外键 |
| ai_llm_call_log | call_id 唯一、turn_id 索引及会话/模型/状态索引，不设置跨存储外键 |
| faq_document | 稳定ID、不可变正文/来源及内容hash、创建幂等唯一键、删除墓碑、目标/确认revision、索引指纹与持久同步租约/预算 |
| business_operation_receipt | 保存退款提交/取消及工单操作的稳定键、请求摘要和确定回执 |
| ticket_matter | 以客户、会话及受控事项标识为范围，序列化同一事项操作 |
| ticket_supplement | 在已有工单上按操作去重追加结构化事实，保留原上下文与状态历史 |

InnoDB、utf8mb4/utf8mb4_0900_ai_ci；UTC DATETIME(6)，UI 按本地时区展示；金额用 Java BigDecimal / SQL DECIMAL。状态代码由 Java 验证并映射中文，不用 MySQL ENUM。

**退款**：已归属订单须为待收货且实付为正，物流STALLED、有效末次事件起满72小时，金额为实付全额。预检保存规则/金额/事实快照及确定状态，合格凭据只存摘要。确认锁预检、订单和物流复验，金额或规则变化使草稿失效。订单锁及待处理订单唯一键共同限制一笔PENDING；命中已有申请返回其编号与状态。提交、消费、成功审计及回执同事务。

取消和到期通过Java条件更新，仅转换仍可操作的预检，转换与对应审计同事务。有效期投影只读，可先于后台收敛显示过期。旧草稿规则/事实不足时要求重新预检；HITL和UNKNOWN仍按原会话保护。

**对话建单**：当前明确投诉、要求建单或请求人工才有写入授权。[个人中心换货和维修](#v33-个人中心售后操作)另由顾客显式提交。Java限定客户/会话/事项，未结单复用，可幂等追加补充事实；已处理后可按确认口径建关联后续单。新v2快照保存可追溯本轮事实，旧v1继续投影，缺关联的旧单保守处理。创建、初始历史、成功审计及回执同事务；状态仅PENDING→PROCESSING→RESOLVED，重复状态无新增历史。

**审计**：批准范围覆盖订单/物流工具查询、预检结论、取消/过期/失效转换、退款提交或已有申请、工单创建/复用/状态推进和明确失败。成功写入与对应审计同事务，失败审计独立且保留原错误。普通历史GET/列表轮询无业务审计，敏感凭据和私有请求体保持隔离。

**FAQ**：创建源记录和成功审计、删除墓碑/新目标revision和成功审计分别同事务；失败审计另起事务且不覆盖原异常。维护者为`demo-maintainer`，与既有业务演示客户`demo-user`分开；不是完整账号权限。源正文不编辑，删除不物理清理。Java短事务领取/确认同步，HTTP和Embedding在事务外执行，旧ACK受当前revision/hash/目标指纹/租约令牌条件更新约束。

### 运行 profile 与 JDBC 调度

- 默认：DemoBusinessService 内存模式，重启会丢业务记录；仍可作为无数据库验证入口。
- S1在原MySQL容器中新建 `after_sales_s1_verify` 独立验证库，原演示库保留；通过本地 `MYSQL_ENV_FILE=.env.mysql.s1` 选择连接。三个MySQL脚本在Compose前解析配置中的 `COMPOSE_PROJECT_NAME`，避免更换项目根时误用新数据卷。示例配置供新环境初始化，现有卷必须沿用匹配的本地凭据。
- `business-mysql`：MysqlBusinessService、MySQL 工单、AI 日志接口和 Flyway。
- S3使用本地`.env.mysql.s3`选择独立库，验证V5及FAQ功能；默认`.env.mysql`仍指原演示库，不作为本阶段验证目标。FAQ维护在非business-mysql模式明确返回503。
- `persistence-smoke`：保留的独立数据库验证切片，规则标识 PERSISTENCE-SMOKE-1 不是完整退款规则。
- 控制器把同步服务调用包装成 Mono.fromCallable 并 subscribeOn(jdbcBlockingScheduler)；scheduler 当前为 newBoundedElastic(8,1000,"jdbc-blocking")。
- 同一事务内所有 JDBC 操作留在一个同步线程、独立事务 bean 内，不能在事务内部拆成跨线程响应式调用。

物理字段和关系的详细参考保留在 [数据库文档第11、12节](../outputs/数据库概念模型与表关系草案-v1.md)。

## 7. RAG 与证据门控

C151（2026-12-23）更新导入流程。新页面先提交原件和草稿选项，PDF 可选择由 Python 调用 MinerU 云端精准解析，其他格式或关闭云端时走 C100。云端解析和 Qwen 预填默认关闭，可独立选择。Java 以 metadata_json 暂存建议和原文依据，按店校验商品，确认时按版本、上传请求标识与不可变快照摘要冻结最终字段并创建 INDEX 任务。无单独草稿修改接口。分块、整版发布和删除契约不变。详见[清洗实施记录](RAG_DOCUMENT_CLEANING_PLAN.md)。

**店铺文档的单轮检索**

~~~mermaid
flowchart LR
    D[确认后的文档快照] --> P[父段保留原文和定位]
    P --> C[按句组或结构生成子块]
    C --> V[向量召回]
    C --> B[BM25 召回]
    V --> J[同订单候选合批核验]
    B --> J
    J --> F[还原各路排名后 RRF 排序]
    F --> H[回取同版本父段并去重]
    H --> T[证据预算与逐字引文]
    T --> A[输出前复核来源]
~~~

[分块器](../agent/src/after_sales_agent/rag/documents/split.py)每个源块建立一个父段。普通段落通常两三句成组，短段允许单句，列表按项处理。子块不跨父段、无重叠，默认上限 600 Token，超限句组或表格行会被拒绝。仅子块进入[文档索引](../agent/src/after_sales_agent/rag/documents/index.py)。

[检索器](../agent/src/after_sales_agent/rag/documents/retrieval.py)合并两路候选后校验父子绑定与内容哈希，同一父段只计一次。默认证据预算 6000 Token，放不下的整段跳过。Java 负责 Redis 父段缓存及 MySQL 资格核验。离线测试向量需词法命中才能展示店铺文档。

[C174 店铺单轮回答](SHOP_RAG_ANSWER_PLAN.md#6-c174-实施与验证)在开发目标开启回答时区分检索状态和证据状态。一般由模型一次选择有据询问项、候选序号、连续引文和缺项。服务端校验后用原文与固定提示生成答复，按原订单复核。检索命中后仍可能没有可展示引用。混合业务走已有摘录与业务守卫，未改变个案判断。历史事件保存白名单计时、计数及稳定原因，不回写旧消息。

[C175 离线提速](SHOP_RAG_ANSWER_PLAN.md#8-c175-离线响应速度优化)在单次订单检索内复用 Java 客户端。每轮重读目录，合批核验两路文档候选，父段读取、检索复核和回答最终复核继续分开。进程内[有界缓存](../agent/src/after_sales_agent/rag/documents/lexical_cache.py)仅复用分店铺、分版本的 BM25 统计与子块标识，文件变动后重验。单商品单文档单子块的明确容量问句可直接引用原文，仍执行 Java 末次校验。

[C176 商店验收](SHOP_RAG_ACCEPTANCE_PLAN.md#5-c176-统一预算门禁)通过专用 Agent 实例显式注入门禁。规划、查询向量、文档回答和索引向量在 HTTP 派发前共用 SQLite 预算，适配器上报后通过 Java 内部逐笔回读核对。验收账本与业务 MySQL、工作流 checkpoint 各自独立。默认演示和其他评测的费用规则保持原状。

[C177 演练](SHOP_RAG_ACCEPTANCE_PLAN.md#6-c177-离线演练)使用专用启动器在 HTTP 传输层替换模型，限制 Agent 只连接回环地址。Chrome 从顾客界面提问，评分器读取页面、SSE、订单回执和已结账本。离线回答和用量均为测试数据。

[C178](SHOP_RAG_ACCEPTANCE_PLAN.md#7-c178-修复与复验) 独立核对清洁用品限定和随盒件数。商店验收区分内存 Mock 上界与供应商公开硬上限，后者超过批次限制时要求覆盖完整请求的独立证据。当前真实批次在索引前即停止。

[C179 Flash 离线验收](SHOP_RAG_ACCEPTANCE_PLAN.md#8-c179-flash-离线适配)在新账本固定模型，HTTP 请求、回执和 Java 记录均按本批型号核对。离线演练中的 Flash 仅允许内存传输，按北京区最大输入和限定输出预留。原 Max 使用独立配置，仍受 C178 约束。

[C180 三题试测](SHOP_RAG_ACCEPTANCE_PLAN.md#9-c180-flash-三题真实试测)使用独立入口和新账本，真实出口仅限北京区 Flash 规划与回答，各至多三次。向量为单文档测试替身，不计供应商调用。真实试测须逐批授权，不得沿用本批授权。

C181 全量入口使用真实 Flash 与 text-embedding-v4，复用同一账本，记录检索核验后与实际送入模型的资料摘要。C182 续测只允许已核准的父批快照，复用独立 MySQL，复制封账前四轮证据与索引。父账本只读，子账本逐笔继承并与 Java 记录复核，累计核算费用和次数。只允许使用一次续测授权。普通演练和日常配置不开放该出口。

[C183 店铺离线回归](SHOP_STAGE3_REPORT.md)复用只读验收证据。订单会话中的独立天文周期问题与强行要求用容量证明保温时长的指令，分别校正为范围提示与资料核验。仅在 Java 同店目录的商品别名唯一对应本单商品时消除误填的款式提示。钢号追问可补足紧邻上轮的部件名，仅用于检索。无候选且明确问项时给出具体缺口，仍保留 no_sources。直接摘录扩展到满足严格条件的杯身材质和单项清洁保养问句，仍需原文绑定和 Java 末次复核。

[C184/C185 真实复验](SHOP_STAGE3_LIVE_REPORT.md)在验收脚本中兼容经最终核验的材质直引。续测仅允许核对指定封账快照、阶段用量和原停测记录后继承证据与费用。47 轮通过 46 轮，X11 的单价与清洁混合问题漏查 Java 单价并触发核验错误，未修改业务逻辑。

[C186 离线修复](SHOP_X11_OFFLINE_REPORT.md)在商品目标的价格判定中纳入单价，避免整句证据含清洁属性时把既有价格读取误改为资料查询。商品价格仍取 Java，资料仍需核验。异常轨迹默认立即显示终态摘要，用户手动展开时保留选择。

[C187 离线提速](SHOP_P2_SPEED_REPORT.md)在单商品、唯一完整资料段下对部分双问直接绑定原文并指出未知项，对确无赠品数量或清洁用品限制依据的问句可直接说明缺口。保留 Java 末次复核。其他情况沿用原流程。

[C189 最终真实验收](SHOP_STAGE3_FINAL_LIVE_REPORT.md)使用独立库及真实 Flash 和 Embedding，X11 的 Java 单价与核验资料卡均恢复。47/47 通过，必引 17/17，平均完成时间 2.382 秒，P95 3.119 秒。仅覆盖冻结的店铺问答题单。

店铺单轮检索与可选的[通用多跳知识图](../agent/src/after_sales_agent/rag/documents/graph.py)分开配置。K5 已有离线验收和受限真实小批，结论见[实施记录第 11 至 15 节](KNOWLEDGE_RAG_REPORT.md#11-c110c111-k5无付费验收与离线真实接线准备2026-12-0506)。[早期设计依据](KNOWLEDGE_RAG_PROPOSAL.md) · [导入与开关](LOCAL_SETUP.md#文档知识能力)

**FAQ 检索与核验**

受管FAQ由Java权威源记录提供，六条旧演示FAQ通过显式种子脚本导入，保留原ID/版本及逐字正文。仍按一问一答切片，标题、分类、常见问法、答复、标签参与索引；Chroma在有界候选窗口内检索，再经Java权威校验形成至多3条有效候选。来源版本`version`与记录内容版`content_version=1`分开，删除同步revision不冒充正文版本。FAQ仍无独立政策生效日期；文档分块与整版发布属上述K2，尚未接入这条FAQ检索路径。

`AGENT_MODEL_PROVIDER=mock` 只替换聊天/核验适配器，不禁用DashScope查询Embedding。S1显式使用空API Key验证FAQ的 `verification_error` 降级，未复制旧Chroma、未建索引或发起付费调用。聊天provider、Embedding和业务存储模式须分别记录。

证据核验由同一 Qwen Plus 的独立 LangGraph 子图调用，使用 JSON Object + Pydantic 结构校验，再检查来源 ID 与逐字连续子串。当前分类：

- supported：有直接来源支持所问政策点。
- partial：能引用直接有用的事实说明覆盖范围和缺口，主题相似不足以成立。
- unsupported：候选无足够直接依据。
- verification_error：检索/调用/解析/引文校验失败；不按 supported 放行。
- not_checked：本轮不需要 FAQ，与无依据不同。

FAQ 状态与 Java 必检字段相互独立。当前没有固定距离放行阈值，也没有已选混合检索/重排服务。替换 Embedding 型号或维度必须重建索引，不能混用向量空间。

### S3已实现的维护与一致性

- **权威源与维护边界**：按C26，Java在MySQL单张FAQ源表保存不可变正文、来源及版本、演示标识和持久同步状态；维护依赖business-mysql。现有Markdown保留来源档案，不能与在线源形成两个可写权威副本；Chroma仍是可重建派生物。
- **最小认可与生效**：按C27，维护者明确确认内容可用于演示回答后保存为待索引；完成向量写入并由Java核对回执后才可用。维护者确认不宣称独立审核。本阶段仍只新增、查看、删除，不加入编辑、批量导入、复杂审核流、启停按钮或账号权限后台。
- **同步与恢复**：Java先在事务中保存源记录/待同步状态，提交后调用Python增量写入/清理。同步绑定FAQ ID、revision、内容哈希及索引指纹，同标识同内容幂等；HTTP超时保留确认未完成，旧ACK不能覆盖删除。当前每轮最多3次派发，90秒租约、60秒HTTP等待，有限失败后可手动原目标重试；这些是工程默认，不是用户逐参数指定。扫描只领取当前指纹，配置变化不会自动retarget整库；显式retry/受控恢复才更换目标，墓碑始终保留。
- [本地索引初始化](FAQ_CHROMA_CONCURRENCY_REPORT.md)在同一 Agent 进程内按解析后的索引目录串行构造 PersistentClient。FAQ 同步、检索和店铺文档共用该入口。目录锁不覆盖查询、向量计算或业务写入，不改变 HTTP 部署方式。
- **权威有效性与引用**：候选经Java检查有效状态、版本及哈希后，使用权威正文构造证据；无法核验时按verification_error处理。模型仅选择本轮候选ID和摘录，版本/来源/哈希由代码绑定，不由模型生成。
- **删除与在途口径**：按C28，删除由Java事务先提交失效/墓碑，再异步清理向量。删除提交后开始的新检索必须排除该条目；在途答复输出前复核，已通过最后复核的请求按原快照结束。历史对话保留当时版本和摘录，新轮次不据此沿用失效政策；不承诺删除回执后撤回所有在途或已发送内容。
- **输出与历史**：`faq_publication.py`统一在答复节点返回前校验，失效时同时改写本轮公开答复、引用和后续模型记忆，保留已核实Java业务结果且不重跑动作。政策历史在模型投影中隔离；旧checkpoint缺S3标记时采用保守投影，原公开历史保留。
- **初始化与重建**：`scripts/seed_demo_faq.py`显式幂等初始化；`faq_index.py`仅从Java读取源，在明确指定的隔离目录/新集合重建，不删除当前受管集合或从Chroma恢复唯一正文。旧Markdown/实验集合不自动清理；同步默认关闭，缺权威服务、索引或指纹不符时安全关闭政策回答。

上述工程实现已通过单元/故障注入及Fake跨服务检查；真实Qwen/Embedding全链路和日志完整对账仍未验收。实际证据、浏览器与重启进度见[S3报告](S3_REPORT.md)，具体契约及切片见[S3计划](S3_PLAN.md)。

## 8. AI 调用观测与评测

C96 新增管理员日志查询。登录模式 V11 保存登录结果和 Agent 运行摘要。运行身份由 Java 从登录态登记，Python 经内部接口上报执行关联与终态，Java 代理耗时单独记录。模型调用按会话和轮次关联，详情按权限读取公开事件。[接口和口径](ADMIN_LOG_CENTER_REPORT.md)


Python CallTimer 记录 AGENT_CHAT、EVIDENCE_CHECK、QUERY_EMBEDDING、INDEX_EMBEDDING；默认 Mock 和确定性路由不伪造模型记录。当前一行对应一次**适配器调用**，耗时包含 SDK 内部重试，不保证一行对应一条实际 HTTP 尝试。

已确认有界内存队列、后台批量 POST、固定 call_id 重试/去重，MVP 不加持久 outbox。实现默认队列 256、批次 20、最多四次投递；溢出/最终未送达记数。Java 只按稳定错误码存通用错误消息，不采信原始错误文本；不保存 Prompt/回复原文/API Key。未知 Token 用 NULL；当前 v4 total_tokens 映射输入 Token，输出为未知。

`scripts/evaluate_evidence_v2.py` 是正式入口：默认要求 AI_CALL_LOG_ENABLED=true，调用模型前检查 Java count 接口，结束 flush 和逐 turn 入库对账；失败写结果后非零退出。`--allow-unlogged` 仅显式探索运行，标为 unlogged_preview。50 条校准集复用已保存候选，20 条旧保留集做实时查询；旧保留集再次运行只能当回归集。

日志 duration_ms 不是整轮时延。当前没有常驻完整请求到 SSE 结束的指标采集，也没有准确费用结算表；真实费用还取决于账号/地区/费率/缓存和重试统计口径。


## 9. 显式真实验收控制（C31无付费准备）

> 本节保留历史批次配置和停止记录。日常启动请看[本地运行手册](LOCAL_SETUP.md)，历史授权不延续到新批次。

`live_config/live_budget/live_evidence/live_runtime/live_launcher/live_faults`提供独立验收工具。正常api生命周期没有runtime时仍用原模型/检索/同步工厂；只有显式受控入口绑定runtime后才注入预算transport、1536输出限额与同sink证据。CallContext可选call_id默认仍自动生成，不改变普通日志口径。

预算记录使用独立本地SQLite，属于本批验收证据，不是新增业务数据库或日志持久outbox。适配器及供应商HTTP尝试分别出站前扣额，SDK一次重试累计；旧段必须导出并封存，新段不能清零。索引phase使用UUID关联目标，L4跨重启只汇总旧段已保存证据，不混算新sink与旧数据库计数。

场景完成要求非零调用类型/节点及HTTP证据；关闭新命令受理后检查会话job和同步活动。L7故障仅精确替换两次物流只读请求，其余Java路径保留。HITL取消和只读状态不以供应商预算耗尽为由丢失。

本轮182项离线回归通过，真实供应商/MySQL对账及七场景未执行；金额硬封顶不在实现保证内，当前调用上限是工程默认而非付费授权。使用和边界见[准备报告](S2_S3_LIVE_PREPARATION_REPORT.md)。

C34后增加`live_cost`和账本金额表：冻结官方北京qwen-plus非思考/单候选规格与最高费率，每HTTP按完整模型容量预留6.372864元，单条text-embedding-v4预留0.004096元；成功usage最高费率结算上界，未知保留并停派发，跨重启累加，不足下一次则提前拒绝。严格请求模式/模型/usage校验，Qwen顶层1536限额由SDK别名转换为max_tokens后再验，不影响普通入口。付费入口只接受本批10元策略，先非秘密核对后仅加载获准的agent/.env目标Key，不source其他值。当前235项离线通过；冻结供应商规格/费率下的本批上界不等于实时账单硬停或同Key其他进程限额，具体见准备报告第5节，真实结果另行记录。

真实批次3ea1640的L1通过、L2失败后停止：规则仅要求FAQ，但模型refund意图经planning补退款预检和依赖，执行器未独立复核refund_intent，导致纯政策问题进入HITL。预检/最终提交仍经Java且未产生退款申请；不能把最终写入保护等同所有工具授权正确。六条真实日志及索引phase完整对账；L3—L7和修复均未执行，见[真实报告](S2_S3_LIVE_REPORT.md)。

C35后已在business_routing/planning/execution/graph落实退款预检原始诉求门禁：模型intent/goal/步骤不授予权限，执行前再验；重规划合并后重新净化。plan_proposed只公开原意图及工具名，plan_created为守卫后步骤，不暴露args。旧状态回退最近用户消息，243项离线通过；真实补验未执行，见[L2修复结果](L2_REFUND_GUARD_FIX_PLAN.md)。

C36受控续验增加live_budget_carry：只读封存且费用结清的前代预算，经字节SHA冻结累计金额/全局次数和祖先链，当前段仅核本批日志。单父唯一后继通过独立O_EXCL登记防分叉，原账本不写；launcher和runtime双重校验。全Python256项离线通过，响应模型只导出白名单可得值，缺失留空。

C36真实补验发现纯政策虽无业务调用，模型仍可能附不存在的预检陈述。因此无本轮业务动作/事实、无HITL/未知写入的纯政策答复只发布复核后的标题/quote及partial缺口，统一修正事件/记忆；混合结果保留原路径。全Python264项离线。预算可继承有真实规划/答复HTTP证据且完成封存的L1，单独标来源，不复制日志或继承失败L2。

C36最新真实工程结果见[报告第7—8节](S2_S3_LIVE_REPORT.md#7-c36第二次补验l2l7实际结果)：L2—L6通过，L7回执文案失败后新增本轮成功工单确定性发布，UNKNOWN优先，有政策时只组合权威quote和代码摘要；不调用最终答复模型、不造调用日志。271项离线和真实checkpoint回放通过，完整修复版L7仍未重新真实执行；不代表S6语义泛化/指标完成。

C37执行前：兼容配额及连续L1—L6真实证据继承已实现，5项新增回归、全Python276项通过；真实父账本只读核对确认累计42HTTP/298557微元、L7未继承。金额/其他额度不扩，付费结果在后续记录。

C37真实L7的确定性建单回执无最终模型调用，原验收工具“每场必须agent模型日志”的假设因此拒绝。后续门禁仅L7可用绑定实际规划turn的真实成功工单checkpoint及正文一致性证明替代该不存在的模型调用；仍须非零规划HTTP/同sink逐ID与数据库对账。复审纯函数不改旧halt/场景或伪造日志，独立真实证据复核与原在线拒绝分别保留。

验收工具的确定性工单证据门禁新增8项回归，全Python284项通过；尚未改写a558原在线拒绝/持久halt，后续 [C37 独立复核](S2_S3_LIVE_REPORT.md#10-最终独立复核与本次结论2026-11-05)已完成，原记录保留。

C37最终状态：L1—L7分批业务及日志独立复核闭环，284项Python通过；Qwen34/34、文档4/4、查询7/7、45HTTP，费用上界0.325583元。实际执行aed2800与复核67fbbac分开记录；原scene_evidence_failed/OPEN未改写。验收器修复后仅复核封存真实数据，不重跑付费/业务。当前证据不代表S6效果泛化、多实例或性能完成，见[报告第10节](S2_S3_LIVE_REPORT.md#10-最终独立复核与本次结论2026-11-05)。

## 基础设施与知识库阶段记录

### C105–C107 接线补充

Redis7.4.12镜像摘要、Lettuce6.6.0.RELEASE和redis-authx-core0.1.1-beta2锁定；原110项Java依赖无版本变化。同步Redis/JDBC只在jdbc-blocking任务访问，Python只经认证Java HTTP。独立Fake检索目标与真实FAQ/文档目标隔离。公开知识事件schema=1只有检索/来源核验状态，不暴露原件键、租约、全文或隐藏推理。

根docker-compose.yml为唯一配置；scripts/compose_config.py以原生Compose解析并选择既有release/infra/mysql/full契约，私有临时JSON不是维护入口。S7默认命名卷/项目不变，一键管理MySQL/Chroma/Redis；旧C89嵌入式Chroma仍限full模式，禁止HTTP服务共挂其卷。实际验证与未覆盖边界见知识库报告第8/9节。

### C108 K4 阶段配置

> 以下为 K4 当时的实验配置。后续 K5 和店铺单轮路径见[知识检索](#7-rag-与证据门控)。

LangGraph知识子图与主图共享受限checkpoint及调用额度，按prepare/retrieve/assess/draft/verify/publish处理。Java目录增加可信范围/方面词表和默认关闭的answer/multihop能力；同文档版本固定于本轮目录，不用元数据或相似度代替原文关系。结构化claim只选择本轮事实及关系ID，逐项复核实体/限定/组合后由代码从规范文本取连续引文，输出前再次Java验证。知识与业务上下文隔离，原HITL与权威写入规则不变。

统一上限为3轮/6查询/60去重块/6000完整证据JSON本地token、plan3/draft1/verify1、min(60秒,原窗口剩余)，包含旧节点同类适配器尝试。knowledge_answer为schema=1白名单事件；没有公开自由推理链。真实模型在本轮配置阶段即拒绝，不把Mock标签当真实语义效果。具体默认、无付费证据与K5接续边界见知识库报告第10节。

## 顾客对话与订单交互

### V13 顾客订单与会话

登录模式的 V13 追加店铺及订单展示映射，旧订单允许没有店铺信息。独立部署设置 `AFTER_SALES_CUSTOMER_ORDERS_ENABLED=true` 后，顾客从登录页进入 `/customer/`。管理员、坐席沿用现有入口。顾客模式按部署启用，默认关闭。

Java 根据登录身份列出 `GET /api/customer/orders`。打开订单时用请求头 `X-After-Sales-Order` 指定候选订单，Java 按本人重新核对，再向 Agent 提供权威身份与订单。Agent 在一个 SQLite 写事务中打开或新建本单最近会话。历史查询先过滤顾客及订单再分页，详情继续核对两者。`GET /api/customer/recent` 将每笔订单最近会话与现有归属相交，页面按店展示入口。

V13 当时启用的工具为订单与物流只读查询，执行器在派发前按本轮模式限制。已有审批随原单公开快照恢复。后续扩展见[接待](LIVE_HANDOFF_REPORT.md)和[退款审核](STAFF_REFUND_REVIEW_REPORT.md)。入口、复跑方式与演示凭据位置见 [运行手册](LOCAL_SETUP.md#店铺开发)。

2026-12-07 登录分店模式升级至 V14。Java 从已核验的订单确定接待所属店铺。领取与管理员调店都先锁坐席账号，领取再锁接待行。队列的 HTTP 和 WebSocket 使用同一服务查询，消息与上下文验证参与者。调店重排在办接待并释放在办退款审核。旧账号可由管理员补分店铺，归属无法确定的历史接待不进入分店队列。

### 小应的处理轨迹（2026-12-16，P2）

顾客端复用 Java 代理的聊天与审批 SSE、会话详情和公开历史。LangGraph 的 custom 流发送工具实际派发、只读重试和确定进入的检索步骤，updates 流保留节点回执。同一节点提前发布的检索开始在本次运行内按类型与原时间戳去重。工具及审批去重见下文。探测性检索等到节点确定返回公开事件再展示。会话层沿用现有事件编号与顺序落库，无新增表。

| 事件 | 顾客端处理 |
|---|---|
| agent_started、route_plan、plan_validated | 按当前会话的 turn_id 聚合，只描述可观察阶段，不把计划当作已执行工具 |
| tool_start、tool_retry、tool_result | call_id 为本次逻辑调用随机生成的 32 位十六进制串，独立于模型、日志和业务幂等键。attempt 从 1 起。duration_ms 用单调时钟计算首次派发至执行器返回的毫秒数，包含重试及相关记录开销。dispatched=false 表示未发起新调用 |
| search_faq_*、knowledge_search_*、证据与规则结果 | 用固定标签区分检索、核验和预检，不显示推理、原始参数或候选正文 |
| approval_required、clarification_required、done、error | 区分等待确认、待补充、结果未知和中断。确认或取消使用独立轮次，上一轮保留历史动作 |

Vue 先按事件身份合并流与快照，再按轮次把卡片挂到最后一条回复下。正文尚未到达或只有审批时使用同一渲染键。旧历史缺少调用编号时仅按本轮同名工具顺序匹配，缺少耗时则省略。没有轮次起始事件的记录不补造轨迹。回放不触发调用，人工消息和快捷查询不生成 AI 轨迹。

#### 轨迹 P3 至 P6 补充（2026-12-19）

- Python 在单轮内按事件类型与调用编号去重，重试区分 attempt，审批区分 approval_id。浏览器再以会话、轮次、调用编号和事件类型区分工具进度，保留不同重试。旧事件缺少调用编号时仍使用事件编号或序号。Java 继续透传 SSE。
- 顾客端 [useAgentTrace](../web/src/customer/useAgentTrace.js) 将实时流、断流后的只读同步与历史快照交给同一个[轨迹投影](../web/src/customer/agentTrace.js)。来源数只取本轮答复引用的不同文档编号，工单及退款摘要复用公开业务回执。失败、结果未知、同步中和等待决定分别显示。
- SSE 正常 EOF 缺少 done 或网络异常时，已收到轮次的请求只用 GET 核对会话状态，服务仍在执行时沿用现有轮询。首帧前中断且历史已追平时，仅用游标后新增的同文用户消息辅助判断接收。缺少依据时保留草稿供用户核对。没有自动重发或自动确认。
- 发送和手动查询触发定位，自动进度仅在接近底部时跟随。已完成历史默认收起，不重播轨迹节点动画。验证范围和限制见[实施记录](../outputs/毕业设计-设计讨论与技术选型记录.md#2026-12-19-小应的处理轨迹-p3-至-p6)。

### 顾客聊天输入（2026-12-20）

[ChatComposer.vue](../web/src/customer/ChatComposer.vue) 管理文字输入、键盘事件、照片预览和移除操作。父组件继续按会话维护草稿、图片请求编号和上传状态，文字和单张照片分别发送。Enter 发送，Shift+Enter 换行，输入法确认候选时不触发提交。仅外层容器显示输入焦点，文本区最多四行。查订单和查物流移至当前商品旁，常见问题与人工客服入口放在欢迎卡，等待接待时保留取消操作。

### 顾客会话交互（2026-12-12）

- 快捷按钮直接调用 Java 查询接口。查物流沿用物流卡入口，查订单复用顾客订单查询，只在当前页面保留最新卡片，不写 Agent 历史。输入框发送的文字统一进入对话流，人工接待期间沿用人工消息通道。
- 在店铺非 Mock 顾客聊天中，模型可以根据本轮话语和会话上下文提出 `query_order`、`query_logistics` 工具调用。Agent 校验调用并补齐必要依赖，Java 核验当前登录顾客和订单。明确的只读查询遇到模型超时或漏调时，现有规则仍可完成查询，日志记录实际调用路径。
- 查询成功后，模型基于本轮核验事实生成简短答复。订单状态、时间和金额以 Java 回执为准，模型使用占位符，由服务端填充已核验字段。占位符缺失或触发冲突规则时回退到确定性摘要。规则不能识别所有语义冲突。问候不提供工具，模糊问题允许模型选只读工具或追问。开启店铺检索时，非明确查询沿用店铺知识分支。未接入检索时，识别出的政策问题提示缺少依据。
- 首批范围是店铺顾客端的问候与订单、物流只读对话，复用现有工具和适配器。退款预检、人工确认、审核及写入沿用现有契约。真实模型调用另按项目授权执行。[设计讨论](../outputs/毕业设计-设计讨论与技术选型记录.md#2026-12-12-店铺聊天实施记录)

店铺开发启动脚本对 qwen 和 failover 使用独立的 `STOREFRONT_AI_CALL_LOG_ENABLED`（默认 true），映射为 Agent 子进程的 `AI_CALL_LOG_ENABLED`。运行段的 `expected_calls` 在投递开关判断前计数。后台按轮次和会话关联已入库明细，关闭投递也可能出现运行完成但记录尚未对齐。

### 店铺对话进度与导览（2026-12-13）

- 顾客输入提交后立即清空，传输失败仅在没有新草稿时恢复。工具执行与完成事件驱动进度，`assistant_preview` 传当前已核验前缀，只在 SSE 中显示。模型选工具阶段不输出半截参数，回执占位符由 Java 事实替换。最终 `assistant_message` 替换预览并进入历史，订单卡在 `order_receipt` 携带展示字段。工具成功事件触发原物流卡接口，回放不重复写展示记录。未留卡片的旧物流查询可显示当前本人订单快照。顾客端按来源区分历史回放和本次查询。地址同步及旧工具回执恢复的物流卡位于欢迎卡之前，不依赖浏览器与服务端的时钟比较。本次点击查物流或实时查询成功后，结果替换已有物流卡并显示在欢迎卡之后。
- 店铺开发主模型限时 12 秒，备选 8 秒。模型流读取仍服从整轮执行期限。聊天适配器区分供应商超时、取消、DNS 和 TLS 错误。门户 API 返回请求编号，前端错误诊断只保留操作类别、HTTP 方法、状态、时间与请求编号。物流轮询连续失败才提示，恢复后清除。
- Java 在本地定时预生成店铺导览，客户通过 `GET /api/customer/orders/{order}/welcome` 读取。候选包含本店有效短 FAQ 和检索已启用、索引指纹一致、已确认发布且无商品或材料限制的短售后父段。导览用限定主题和版本选取，未启动付费向量检索。可选单店生成任务从内部接口取候选问题，用 Qwen 生成受限欢迎语及排序，Java 复核版本、编号和可用措辞，展示原文。缓存按店铺保存在 Java 内存，读取前复核候选版本。无资料或失效时展示基础说明。

### 分店订单的模拟改址（登录库 V16）

顾客从订单物流卡选择预置收货点。Java 以登录顾客和订单核验归属，受理时检查订单、物流阶段与待审申请。坐席经本店改址队列审核，同店共享待审记录。批准事务再次核对物流阶段，更新订单收货点并记录审核人；驳回保留原因与原终点。顾客会话定期读取本单改址记录。四条演示路线以原折线累计里程的 82%、91%、100% 表示三个可选终点，已行的原路线 62% 在运输中保持不变。

## 店铺开发目录（2026-12-13）

Java 在 `java-business-api/` 启动，Spring 的 `dev` 配置组启用 `business-mysql`，必须导入模块内 `runtime/dev/config/java.properties`。本地图片和文档原件目录归 Java 管理。Agent 的会话、分词器和本地索引归 `agent/runtime/dev/`，Web 的可选 Node 与浏览器工具归 `web/runtime/`。

店铺开发沿用 `after_sales_storefront_dev`，跨服务身份文件在 `infra/local/`。共享容器配置在 `infra/dev/demo/`。已迁移机器保留旧挂载入口。MySQL 健康探针只检查认证与查询，业务库可用性需单独验证。普通店铺启动不切换文档、索引同步或模型开关。详见[开发指南](STOREFRONT_DEV_GUIDE.md#本地目录迁移)。

### 店铺开发文档检索（2026-12-13）

Java 的 dev 配置组开启文档、索引与搜索。离线模式使用独立的 `knowledge_k2_verify_storefront_dev` 集合，解析与分块沿用现有实现。店铺聊天中的资料问题和订单文档查询接口共用单轮检索器。订单上下文覆盖目录读取、候选核验及返回前复核。离线测试向量不能独立产生来源，要求 BM25 词项命中。资料无依据时不生成政策结论。普通聊天的 failover、受控付费检索和多跳回答保持各自边界。开发库不自动导入资料，发布流程见 [运行手册](LOCAL_SETUP.md#文档知识能力)。

真实开发模式通过本机 `runtime/dev/config/knowledge.properties` 同时选择 Java 与店铺 Agent 的 `store-live` 目标。新确认文档使用 text-embedding-v4、1024 维、独立的 shop_rag_live_v1 集合。文档与查询分别指定 document 与 query。语义与 BM25 候选交由 Java 校验后合并，需要生成时，适配器只收到问题、询问项与最多四个已核验段落，不提供业务工具。回答返回前逐条检查引文、来源编号和当前版本。检查能确认原文存在，不能代替语义正确性评测。

开发 Embedding 账本与历史实验分开，按既有费率估算和预留，累计上限 5 元或 1000 次，未知用量停止后续派发。生成复用店铺聊天适配器与日志，费用不计入该 Embedding 上限。历史实验与多跳开关保持独立。切换配置不批量重建旧索引。

## Agent 子包导航

2026-12-14 起，[Agent 源码](../agent/src/after_sales_agent/)按职责组织。启动命令与工作目录保持不变。FastAPI 入口为 `after_sales_agent.api:app`，FAQ 索引与受控验收仍通过 `python -m after_sales_agent.faq_index` 和 `python -m after_sales_agent.live_launcher` 进入。文档隔离容器继续直接复制 `knowledge_parser_worker.py`。

| 维护任务 | 先看这里 |
| --- | --- |
| 修改工作流入口、路由与边 | [graph/workflow.py](../agent/src/after_sales_agent/graph/workflow.py) 组装节点，`state.py` 定义共享状态，`events.py` 输出公开事件 |
| 修改统一入口、闲聊或授权 | [interpret.py](../agent/src/after_sales_agent/graph/interpret.py)、[service_chat.py](../agent/src/after_sales_agent/graph/service_chat.py)、[第五版计划编译](../agent/src/after_sales_agent/tools/reception_plan.py) |
| 调整计划、业务核验、退款确认或回复 | `graph/planning.py`、`operations.py`、`refunds.py`、`responses.py`，本轮回执与上下文整理在 `turn.py` |
| 注册工具、调整依赖和执行限制 | [tools/](../agent/src/after_sales_agent/tools/) 的 `tool_registry.py`、`planning.py`、`execution.py`、`business_routing.py` |
| 处理文档、检索和引用 | [rag/documents/](../agent/src/after_sales_agent/rag/documents/) 的 `ingestion.py`、`split.py`、`index.py`、`retrieval.py`，店铺生成与引文复核在 `rag/shop_rag.py`，FAQ 在 `rag/faq/` |
| 修改模型、提示词或故障转移 | [models/](../agent/src/after_sales_agent/models/) 的 `factory.py`、`providers.py`、`prompts.py`、`mock.py` 与 `contracts.py` |
| 调试会话恢复和记忆 | [memory/](../agent/src/after_sales_agent/memory/) 的 `conversations.py`、`session_store.py`、`history_projection.py`、`context.py` |
| 人工接待、店铺导览、工单辅写 | [services/](../agent/src/after_sales_agent/services/) |
| 模型调用与运行记录 | [telemetry/](../agent/src/after_sales_agent/telemetry/) |
| 评测与预算控制 | [evaluation/](../agent/src/after_sales_agent/evaluation/) |

`graph/documents.py` 是主图的单轮文档节点，`rag/documents/graph.py` 是独立知识子图。新增节点时在对应职责模块实现并在主图注册。保持已存检查点依赖的节点名和状态键稳定。仓库路径统一从 `after_sales_agent.PROJECT_ROOT` 获取。

### 顾客主图与子图边界（2026-12-21）

[主图](../agent/src/after_sales_agent/graph/workflow.py)按配置组装。旧店铺入口可直接分流，新版任务先经过 memory 和 interpret，开关与验收限制见[统一意图报告](UNIFIED_INTENT_REPORT.md)。FAQ 的 [evidence_check 包装节点](../agent/src/after_sales_agent/graph/faq.py)在需要时调用[独立核验图](../agent/src/after_sales_agent/rag/evidence_graph.py)。通用文档问答在提供知识检索器并开启答案生成时将[编译后的知识子图](../agent/src/after_sales_agent/rag/documents/graph.py)直接注册为 knowledge。店铺 store_documents 使用单轮节点。订单、物流、工单与退款共用主图业务守卫和执行器，退款确认与提交、取消也是主图节点。

C125 在原主图内保留旧节点，服务端按任务保存 graph_version。统一入口启用后默认选 2，DOMAIN_SUBGRAPHS_ENABLED=false 可单独关闭新任务的子图。旧检查点缺版本按 1。新版把订单物流与商品、退款、工单接待、改址、知识接入[编译子图](../agent/src/after_sales_agent/graph/domains.py)，按配置另挂店铺知识分支。父图守卫串行调度、按步骤校验回执，跨域售后历史走共享执行器。预检进入退款图，approval 和提交取消保留在父图。

[工具注册表](../agent/src/after_sales_agent/tools/tool_registry.py)共 16 项，旧模型目录仍为四项，三项内部能力和九个新增只读工具均不开放模型直接调用。登录模式 Java V26 追加物流事件表，模拟建单和状态推进同事务记录。既有轨迹不回填。[实施及验收边界](DOMAIN_SUBGRAPHS_REPORT.md)

四个业务子图均为 validate → execute。[子图测试](../agent/tests/test_domain_graph.py)覆盖混合查询部分失败和退款确认跨 SQLite 重开恢复。[闲聊测试](../agent/tests/test_service_chat.py)覆盖纯闲聊、待答冲突和版本回退。完整路径见[默认工作流](#3-当前-agent-流程及目标差距)。

常用导入如 `from after_sales_agent.graph import build_graph` 保留。直接导入旧内部模块的外部脚本需更新，例如 `after_sales_agent.session_store` 现为 `after_sales_agent.memory.session_store`。冻结报告与历史授权清单保留当时的源码路径和摘要，旧批次不能直接套用重构后的代码。

## 坐席工作台

### 坐席退款与改址审核

坐席登录入口和独立演示共用[审核工作台](../web/src/staff/reviews/ReviewDesk.jsx)。Vue 按需挂载 React，离开时卸载。Tailwind 使用 tw 前缀，只扫描该组件，不加载全站重置。独立入口为 `/prototype/staff/#review` 和 `/prototype/staff/#address`。两组样例各有两条申请，预审说明由本地规则生成，凭证为模拟物流记录。样例只保存在当前工作台内存，刷新页面重置，不调用写接口。预览空态不删除记录。

#### 审核后端与小应预审

C160 沿用 C95 的退款确认和复验约束。登录坐席默认读取业务数据，空队列显示空态，主动点击「演示样例」才进入单独样例。多店模式只展示本店未领取、本人审核中、待补证和本人已处理的申请。旧单店登录模式沿用原退款范围，不提供改址入口。

两类接口分别以 `/api/staff/refund-reviews` 和 `/api/staff/address-requests` 为根路径。GET 根路径支持 status（all、open、waiting、active、info、history、approved、rejected）和 before（上一页末笔编号），每页最多 50 条。GET /summary 采用相同可见范围统计，GET /{id} 和 /{id}/history 限本人领取。POST /{id}/claim、/release、/decisions 传 version 和 request_id，裁决另传 action、opinion 和批准依据 fingerprint。改址旧直写入口关闭。退回补证仅用于退款。坐席停用或调店时释放未结领取。

V32 为改址追加版本和历史，复用 sys_operation_receipt。order_destination 的零号为当前履约地址，正申请号保存目标，负申请号保存申请前地址。仅为升级时仍待审的申请回填原地址，历史缺失标明未留存。Java 先锁订单再重读申请，复核配送状态、地址和指纹。改址更新或退款入账与历史、成功审计、回执、会话通知在同一事务内提交。review_notice 只为有关联会话的新裁决和退回补证写入，按顾客订单、会话与店铺接入 REVIEW 已读游标。聊天正文复用原退款事件及改址时间线。

队列展示 Java 规则标签。领取后页面异步 POST /{id}/assistance，可传 refresh=true 主动刷新。Java 在网络调用前后分别读取受理人、版本与事实，旧结果拒绝显示。Agent 在进程内按申请、版本、事实指纹和适配器配置合并并发，成功建议缓存五分钟、最多 256 项，重启后清空。模型只接收规则及订单状态等白名单字段，无工具、姓名、电话、地址、坐标、图片和聊天原文。规则依据来自 Java，未检索知识库。建议可填入空白回复，必须由坐席提交。Mock 明示模拟，真实适配器须另行授权并显式开启 REVIEW_ASSIST_ALLOW_REAL，默认仅返回规则。超时或生成失败仍允许人工核验。

日常店铺启动器在真实文档模式下从本机 `agent/.env` 读取 `REVIEW_ASSIST_ALLOW_REAL=true`。未设置、拼写错误或 Mock 均不启用真实预审。修改后只需重启 Agent，检查 `/health` 的 `review_assist_real`。此字段只表示调用开关和适配器就绪，不验证供应商可用性。领取、打开本人待办详情和刷新预审都可能产生模型费用。

### 坐席接待工作区（2026-12-20）

[接待组件](../web/src/staff/StaffInbox.vue)按接待编号合并队列，在线状态来自队列连接，负载只统计本人接待中的会话。Java 依照原店铺范围关联顾客昵称和订单摘要。接入后仍由 Java 两次检查领取资格，Python 只投影关联工单轮次的消息和已派发工具的公开状态与耗时。按钮转人工没有关联轮次时显示工单事实。话术只填草稿，工单入口打开已关联的工单。独立样例在 `/prototype/staff/` 和 `/prototype/staff/#active`。

### 三端共用下拉选择（2026-12-20）

[PortalSelect](../web/src/PortalSelect.vue) 统一管理端日志筛选、分页、账号资料及店铺选择，也用于顾客本单历史和改址。坐席端现有状态筛选使用平铺按钮。原生模态框中的选择器将菜单挂载到所在 dialog，其他场景使用默认浮层，避免被滚动容器裁切。空字符串可以表示有效选项，未选店铺和收货点用 null，收货点保留数字类型。独立离线历史原型不参与 Vue 构建。

### 坐席文档资料与答辩演示

[文档工作区](../web/src/KnowledgeLibrary.vue) 沿用 Vue 和 PortalSelect。按店铺授权的版本列表增加类别、别名、解析块数、任务更新时间、索引发布回执时间、确认人显示名和检索与回答的服务配置。确认人取成功确认审计，自动发布没有独立的人工发布人。列表不携带正文，前端按需读取选中版本，搜索、筛选和历史只覆盖已加载的分页。商品名取坐席可见商品目录，缺失时保留编号。检索配置和索引就绪均不能保证个案命中。

原件上传默认关闭两项云端处理。核对并确认快照后异步建索引，成功后自动发布。正式页允许失败任务重试，重新解析要求重新选择原件并走新版本流程，删除仍使整份文档失效。[独立样例](../web/prototype/staff/documents.js) 使用内存数据。正式页通过版本 control 接口提交动作和修订号，Java 按当前店铺加文档锁，核对当前发布版、状态与修订号，成功审计与控制写入同一事务。已删除或已被新版替代的旧版不能恢复。

V27 追加版本启停、问答许可、控制修订号、索引代次和时间字段。保留存量版本和原有非草稿导入的许可行为。坐席新上传的草稿须在发布后明确允许问答。停用可逆，保留原许可。停用或撤销许可后，目录、候选核验、引用复核和欢迎资料均排除本版。版本许可不覆盖全局检索、回答与来源门禁。

主动重建只允许当前索引指纹，沿用原确认快照和分块清单。任务重新排队时提高代次，重建期间暂停引用。Agent 重新嵌入旧代向量，同代失败重试复用合法记录，重写关键词索引。Java 校验租约、代次、快照与双清单后才恢复发布，保留首次发布时间和版本开关。失败可按原任务重试。

## 顾客服务

### 顾客个人中心

顾客端与顾客原型共享顶栏吸附样式，手机会话保留独立会话栏。坐席和管理后台不引入该样式。[个人中心](../web/src/customer/CustomerProfile.vue) 使用现有账号、购物车、订单和最近会话数据。余额明细仅列出有模拟扣款标识的订单与退回记录。登录顾客通过 `GET /api/customer/assets` 获取本人订单、模拟收货站点、最近改址状态及售后记录。改址申请仍需在原会话物流卡提交。进行中按事项计数，包含 PENDING 退款及 PENDING、PROCESSING 工单，同一订单可以有多件。已结束记录可查，不返回内部备注或工单快照。个人中心提醒偏好仅保存在当前浏览器，不发送系统通知。独立顾客原型提供模拟保修、工单与优惠券。


#### 顾客模拟服务凭证

[顾客资产服务](../java-business-api/src/main/java/edu/demo/aftersales/service/business/CustomerAssets.java) 按登录身份校验订单。V29 增加 `customer_service_asset`。个人中心调用 `POST /api/customer/assets/{order}/invoice` 或 `POST /api/customer/assets/{order}/coupon`，仅签收且无在审或已批准退款的订单可新签发。订单锁和订单、类型联合主键保证重试不重复签发。模拟个人发票按订单实付展示。当前演示规则为模拟优惠券领取后 30 天有效，保修从签收物流事件起一年，已退款不再计入可用保障。均不接真实税务、物流抵扣或品牌保修系统。

### 物流卡地图

高德在线底图可选。启动或构建 Web 时配置公开的 Web 端 JS API Key（`VITE_AMAP_JS_KEY`）及自有签名代理地址（`VITE_AMAP_SERVICE_HOST`，例如同源绝对地址加 `/_AMapService`）。按[高德安全密钥说明](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode)在代理侧保管安全密钥，限制来源和转发路径。禁止把安全密钥或生成路线用的 Web 服务 Key 写入前端。缺配置、加载失败或超时时保留本地路线快照。旧订单沿用公开演示路线与 Java 物流状态。地图不定位快递员，不触发订单变更。旧路线以公开起点估算中心经度，重新生成的路线保存中心经度。

本机 Vite 开发使用 [高德代理](../web/amapProxy.js)。普通开发模式读取 Git 忽略的 `web/.env.development.local`，配置上述两个公开变量及仅服务器读取的 `AMAP_SECURITY_JS_CODE`。代理只接受回环访问、同源 GET，仅转发初始化、地图样式、坐标转换、逆地理编码、地点搜索和驾车规划到固定高德主机，不转发用户 Cookie。生产构建不含该中间件。S5 隔离启动仍跳过 dotenv 与此代理。

## 顾客购物车模拟支付（2026-12-27）

ShoppingDesk 将勾选商品、模拟余额和展示名传入 CheckoutDialog。每次打开读取本人的服务资产，预览以整数分计算。免运费，七天无理由为演示标签。提交购物车修订号、商品版本及可选的 addressId、addressRevision、coupon，由 Java 核价和结算。CustomerPortal 收到成功响应后播放反馈并刷新订单。独立样例位于 `/prototype/checkout/`，复用同一弹窗，使用本地数据和模拟回调，不提交订单。

V30 从历史订单导入可识别的模拟站点。旧版 `POST /api/customer/assets/addresses/{route}/{stop}` 仅供演示站点兼容。Java 校验站点归属，在新订单保存路线和站点快照，物流卡优先使用该路线，不改变旧订单。

沿用原券号和有效期。每次结算最多一张满 100 元减 10 元券，默认不使用。Java 根据本人购物车核算门槛，锁定并复验发券订单、核销状态和有效期。多商品按商品编号顺序以剩余金额比例分摊至分，尾单吸收舍入差额，订单记录券号、分摊额与实付金额。核销、建单、余额扣减及移除购物车在同一事务内。失败回滚，退款金额沿用实付口径，不自动返券。

### 顾客地址簿与配送快照（V31）

个人中心与结算共用地址编辑器。仅在点击定位后请求浏览器权限，按高德坐标转换、逆地理编码回填街道。搜索和地图拖动同样可用。地图服务只需搜索词或坐标，电话和门牌字段不传给高德。手填街道会清除坐标，无坐标时展示物流状态。定位需安全上下文或本机回环。部署方须限制代理路径并避免记录含位置的查询串。

`GET /api/customer/assets` 返回本人 book，电话脱敏。POST 到 addresses 保存，编辑必须提交原版本，电话留空保留原号码。默认与删除通过地址 ID、版本及动作提交。顾客行锁及唯一键保证默认项唯一。已有地址默认选中，可切换或临时新增，无地址时保留模拟配送兜底。历史站点不混入地址簿。

结算按归属和版本复制到 order_destination，零号记录是当前履约快照。申请改址时按申请编号另存，店铺审核只展示街道。批准事务替换当前快照，地址簿后续变更不追溯订单。手机号和详细门牌不进入 Agent、物流响应或日志。地址簿删除不清除已生成的订单和申请快照。当前为本机模拟环境，地址、电话存于业务库，未实施字段级加密。

带坐标的顾客订单使用南京玄武演示仓作为固定起点。物流卡按已批准的终点规划高德驾车路线，状态百分比来自模拟物流。轮询仅在目标变化后重新规划，失败不套用旧城市底图。

### 顾客个人中心的服务记录

CustomerProfile 管理弹窗和资产请求，CustomerAssets 将订单商品资料和 Java 返回的资产、退款及工单按订单号关联，按需挂载 React 组件 ServiceLedger。优惠券、进度、保修、发票共用商品卡和编号展开复制控件。同款合并只影响展示，领取和开票仍按订单提交。选择「去使用」后仅在当前页面内传递券号，购物车为空先去商城，结算重新读取可用券并核对门槛，金额和核销由 Java 决定。

独立顾客原型使用 serviceSamples，刷新重置。登录模式通过下节 V33 接口直接提交补证、换货、维修和退款撤销。模拟发票下载在浏览器生成文本，邮箱重发仅本地演示。

### V33 个人中心售后操作

登录顾客在保修卡明确提交换货或维修，或在售后进度提交凭证、撤销退款。Vue 宿主管理资产刷新，React 表单通过 Java 的 `POST /api/customer/assets/cases/{id}` 提交。换货和维修路径使用订单号，其他操作使用退款号或工单号。Java 从登录会话获取顾客，按操作目标加行锁，同一顾客及请求号绑定操作摘要和结果回执。

- 换货、维修按订单和物流签收时间复核一年演示保修期。退款审核期间、已退款或未签收时不建单。沿用工单事务、状态历史、审计与店铺权限，每单每类限一张未办结工单，无需创建客服对话。店铺审核后由坐席填写处理结论。
- 撤销仅允许本人仍在审核或待补充的申请。校验审核版本，原子写入 CANCELLED、审核历史、审计及回执，释放申请名额。旧预检不能用于新申请。
- 文字及可选照片追加到 case_evidence，禁止替换已确认的退款资料。退款补证递增审核版本。照片沿用聊天附件存储驱动，在独立的凭证范围上传，最终提交再次验证顾客、订单、事项及请求号。一天后清理未绑定的暂存照片。顾客仅能读取本人凭证，工单凭证对本店坐席开放，退款凭证另需为对应审核人。前端不暴露对象键。

顾客打开「售后进度与工单」时读取最新资产，页面可见期间每 5 秒刷新一次，从后台返回时立即核对。退出弹窗、卸载组件或开始主动请求时取消旧读取。网络中断保留上次成功结果，凭证和撤销表单固定使用打开时的审核版本，防止静默刷新替换确认依据。坐席退款审核列表仍通过刷新队列更新。

## 管理端与跨端体验

### 2026-12-28 管理端账号与对话

[账号目录](../web/src/accounts/Directory.jsx)由管理后台按需挂载，使用 React、带前缀的 Tailwind 工具样式与站内 PortalSelect。现有 Java 接口按 20 条取完整目录，浏览器按名称、账号、店铺及状态过滤后每页显示 8 条，适用于当前演示规模。账号创建、启停和分店分配沿用原有 Java 写接口。客户会话和公开消息保留游标与审计路径，默认展示首个会话。搜索范围为已加载的数据，订单数按已加载会话去重。意图和工具次数按会话及轮次关联默认近 7 天最多 100 条运行日志。日志缺失时仍可查看消息和已有引用。

[答辩入口](../web/prototype/accounts/index.html)使用独立内存样例，刷新复原。演示数据不回填正式页。

### 界面音效

C162。独立试听入口 `/prototype/sound/`、登录页和顾客端复用 `web/src/sound/` 下的音色、情景和 Web Audio 合成器。实验室单独保存试听设置。正式页首次用户手势激活音频，缓存按需合成的单声道 PCM。隐藏页面停止播放，音频能力不可用时仍可正常操作。登录音效只在登录根元素内绑定，坐席、管理工作区没有通用点击音。

「我的 → 声音设置」提供总开关、音量、操作反馈、消息收发、小应互动和手动试听。当前实现默认开启、音量 30%，同源浏览器通过 `youying-feedback-v1` 共享偏好，不上传账号或操作记录。浏览器禁止存储时仅在当前页生效。动效开关独立。

加购成功后播放合成情景。验证、登录、结算按实际结果触发。聊天仅在仍等待回复时触发一次思考音。实时回复和收件箱以消息源和递增序号在内存中去重，首次加载和恢复可见时的存量快照静默。提示音不产生已读回执。构建后设置 Playwright 模块路径 `S6_PLAYWRIGHT_MODULE`，执行 `node scripts/verify_motion.cjs --sound` 可在本机 Chrome 使用离线接口回归。

### 手机演示入口

C163。顾客 H5 在 macOS 上使用 `scripts/h5.mjs` 构建独立静态目录并监听选定私网 IPv4 的 8443。每次启动生成新的随机入口和一天有效的自签名证书。扫码后由 HttpOnly、Secure Cookie 保留入口权限，仍须经过 Java 滑块验证和账号登录。只转发顾客所需的 API 和 WebSocket，SSE 按流返回，地图走现有回环代理的指定路径。开发服务、数据库和 Agent 不直接面向局域网。此入口只适用于可信网络临时演示，不用于公网发布。

C164。VS Code Web 任务通过 `STOREFRONT_H5=1` 启用 `web/h5Dev.js`。网关和 Vite 在同一进程，Vite 关闭时释放监听与现有连接。每 5 秒检测物理网卡的私网 IPv4，地址变化或证书即将过期时重新签发临时入口。源码变化合并后异步构建到独立目录，成功才切换。开发登录页从受回环地址和同源限制的接口获取二维码，关闭弹窗后停止轮询。服务只转发到现有 Java，不启动 Java。

启动和扫码说明见 [运行手册](LOCAL_SETUP.md#手机扫码演示)。二维码、证书、私钥和构建目录留在本地 work/h5。未实施 PWA 安装或离线缓存。

### 2026-12-29 账号与对话统计

管理员打开调店或会话弹窗后读取 `GET /api/admin/accounts/{id}/activity`，每次完成后 5 秒再查，关闭时取消。失败显示缺省值并重试。Java 按当前账号登录代次和本进程通过认证的接待 WebSocket 连接判断在线，多标签页独立移除。此口径适合单 Java 实例，不代表坐席正在操作。接待中仅计本人 ACTIVE 会话，待处理工单为店内 PENDING 和 PROCESSING，退款为本人领取或未分配的待审、待补证申请。客户累计售后按全部工单和退款申请相加，含已结束记录，不受会话分页限制。
