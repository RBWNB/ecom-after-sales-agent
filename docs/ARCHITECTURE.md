# 项目交接：架构与技术基线

整理日期：2026-10-29。以下区分**用户确认的方向/选型**和**当前代码锁定的版本/实现细节**，不是重新选择技术栈，也未进行新一轮联网版本查询。历史来源见 [讨论记录](../outputs/毕业设计-设计讨论与技术选型记录.md)，决策状态见 [DECISIONS](DECISIONS.md)。

正式实施根目录现为 `ecom-after-sales-agent`；原型从旧目录按源文件摘要一致迁入，业务源码、依赖锁和V1—V4保持原基线。S1环境入口、独立验证数据库和复现证据见[S1报告](S1_REPORT.md)。

2026-10-29确认的U07/U08方向见C22—C24，具体未来状态、工具、会话存储与接口建议见[S2计划](S2_PLAN.md)。该计划尚未实施，下文图/API/表结构仍描述现有代码，不将历史列表、摘要或30天清理写成已实现能力。

## 1. 技术栈及选择理由

| 组件 | 当前基线 | 确认/验证性质与理由 |
|---|---|---|
| 分层架构 | Java + Python，LangGraph Agent | 用户明确确认；Java 管业务规则/事务，Python 管模型与编排 |
| Java | JDK 21；既有本机记录 21.0.12/21.0.12.1 | 当前构建基线；厂商/补丁号不是用户单独确认的部署约束 |
| Java 框架 | Spring Boot 3.5.16 + WebFlux | 当前锁定实现；保留 WebFlux SSE 与专用 JDBC 阻塞池是用户确认方案 |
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
| RAG | ChromaDB 1.5.9 PersistentClient | 当前锁定、检索已验证；适合单机原型，非已确认的多实例生产方案 |
| 辅助 Python 依赖 | httpx 0.28.1；Pydantic 2.14.1 等 | 以 requirements.lock/uv.lock 为准，不逐个视作用户选型决策 |
| Web | Vue 3.5.43 + Element Plus 2.14.7 | 前端方向来自材料并被原型采用；精确版本已锁定、构建通过 |
| Web 构建 | Vite 8.3.4 + @vitejs/plugin-vue 6.0.10 | 当前 package.json/package-lock 基线 |
| Node | 24.19.0；engines 为 >=24.19.0 <25 | .nvmrc 固定开发版本；已有本机构建记录 |
| 部署 | 本机脚本 + MySQL Docker Compose | 当前只有 mysql:8.4.13 的 Compose；Engine 29.7.2/Compose 5.4.0 是既有本机记录 |
| 完整多服务部署 | Docker Compose 方向来自开题材料 | Java/Python/Web 容器与网关、卷、服务网络设计未定稿、未实现 |
| Redis / WebSocket | 当前不引入 | Redis 首版暂缓；实时坐席聊天未进入 MVP，现有流式事件采用 SSE |

精确依赖来源：[pom.xml](../java-business-api/pom.xml)、[pyproject.toml](../agent/pyproject.toml)、[requirements.lock](../agent/requirements.lock)、[uv.lock](../agent/uv.lock)、[package.json](../web/package.json)、[package-lock.json](../web/package-lock.json)。以上是本项目版本快照，不宣称这些是当前最新发行版。

## 2. 系统分层与数据流

~~~mermaid
flowchart LR
    UI[Vue：聊天 / HITL / 时间线 / 坐席] -->|HTTP POST，SSE 回传| J[Java 接口层：WebFlux]
    J -->|HTTP，SSE 代理| A[Python 接口：FastAPI]
    A --> G[LangGraph 编排与业务守卫]
    G --> M[模型适配层：Qwen / Mock]
    M --> Q[百炼 Qwen Plus]
    G -->|工具 HTTP| B[Java 业务规则与事务]
    J -->|工单 REST| B
    B -->|阻塞池内 JDBC / MyBatis-Plus| DB[(MySQL 业务 / 审计 / 调用日志)]
    G --> R[RAG 检索与证据核验]
    R --> E[Embedding V4 / 1024]
    R --> C[(Chroma 派生索引)]
    G --> S[(SQLite checkpoint)]
    M --> L[Python 有界日志队列]
    E --> L
    L -->|后台批量 HTTP| B
~~~

- **接口服务层**：Vue 只调用 Java；Java 代理 Agent SSE，提供业务与坐席接口。Python 提供图运行和恢复入口。
- **业务规则层**：Java 是订单归属、业务事实、退款资格/金额、幂等与业务事务的权威端。Python 里的守卫约束调用流程，不复制最终业务判定权。
- **Agent 编排层**：维护图状态、拆分 FAQ 与业务事实需求、调用允许工具、检查结果、进入 HITL 和组织答复。
- **模型适配层**：包装 provider/model、消息、工具调用、能力声明、usage、结束原因及异常，降低图对供应商的依赖。当前公共类型仍含 LangChain AIMessage，不是完全脱离 LangChain 的自定义消息协议。
- **RAG 子系统**：源文件是政策依据；向量索引是可重建派生物。证据核验独立于最终答复，也独立于 Java 业务许可。
- **部署层**：当前为本机单进程 Python、Java 服务、Vite 和本地 MySQL 容器，未完成全栈容器化。

## 3. 当前 Agent 流程及目标差距

~~~mermaid
flowchart TD
    START[接收请求 / 加载 checkpoint] --> RP[route_plan：当前为关键词与正则]
    RP --> F{需要 FAQ?}
    F -->|是| SEARCH[search_faq：Top-3]
    SEARCH --> EV[evidence_check：同一 Qwen，独立调用]
    EV --> BG[business_guard]
    F -->|否| BG
    BG -->|缺少必需结果| T[tools：Java 查询 / 预检 / 主动请求工单]
    T --> BG
    BG -->|失败| FAIL[安全答复；主动人工可尝试建单]
    BG -->|预检通过且必需工具完成| H[approval：interrupt]
    H -->|确认| SUB[Java 重验并提交模拟申请]
    H -->|取消| CAN[不提交]
    SUB --> ANS[agent：组织答复]
    CAN --> ANS
    BG -->|核验完成或无需核验| ANS
    ANS --> BG
    FAIL --> END[结束 / 保存状态]
    BG -->|已有最终答复| END
~~~

[graph.py](../agent/src/after_sales_agent/graph.py) 中有模型建议工具的代码，但当前入口先经过 business_guard，通常由守卫逐项补齐并执行必需 Java 工具，再调用模型组织答复。**不得据此描述为已经验证了 LLM 自主拆解、自由多工具规划和结果反思。** C22已确认受控模型规划方向，保留Java必检、白名单与用户授权；具体重构方案见[S2计划](S2_PLAN.md)，尚未实施。

当前工具定义在 models.py 的静态 TOOLS 列表，HTTP 路由映射位于 graph.py。新增工具通常要同时修改两处；已有协议/白名单不等同动态插件注册体系。submit_refund 是确认后专用图节点，不出现在模型可选工具中。

当前图请求 recursion_limit=30、agent_node 调用计数上限为 12；这些是原型实现参数。Java 工具异常转安全分支，尚无通用业务工具重试/重新规划策略。Qwen 客户端 max_retries=1 与日志队列重试不能替代业务层异常策略。

## 4. 状态、记忆与标识

- AgentState 包括 messages、events、thread_id、turn_id、可信用户/订单、工具队列、FAQ 候选与证据状态、Java 必检工具/事实、退款草稿和确认决定。
- messages/events 使用累加 reducer；每轮 API 重置本轮业务/FAQ字段，业务事实从最后一条 HumanMessage 之后的工具结果计算。
- SQLite 文件默认位于 `agent/data/agent-checkpoints.sqlite`，支持 LangGraph interrupt/resume；完整对话历史管理、摘要压缩、长期记忆、保留期限与清理未实现。
- MySQL 的 agent_thread_id 只做业务关联，不对 SQLite 建外键；工单 JSON 是建单时业务快照，不是第二份 Agent 全量状态。
- 新轮次的业务幂等键由 thread_id + 图状态 turn_id + action 生成，HITL 恢复保留原业务键；旧 checkpoint 无 turn_id 时兼容旧键。
- 恢复 HTTP 请求的日志上下文会生成新的 turn_id，和图里原操作轮次不同。跨确认前后的“同一业务操作”与“同一请求耗时”应区分统计，尚无额外 trace 映射表。
- Vue 的 thread_id、消息和事件当前只在组件内存中；刷新后没有可用的会话找回页面或 API。

## 5. HTTP / SSE 交互

所有路由均为**已实现接口**，不代表完整鉴权已实现。

| 调用方向 | 路由 | 约定 |
|---|---|---|
| Web→Java | POST /api/agent/chat | JSON message、可选 thread_id；响应 text/event-stream |
| Web→Java | POST /api/agent/resume | thread_id、confirm/cancel；确认可带 reason/notes，不能提交金额 |
| Web→Java | GET /api/tickets | 获取演示用户工单 |
| Web→Java | PATCH /api/tickets/{ticketId}/status | 推进状态，重复当前状态幂等 |
| Java→Python | POST /agent/chat/stream | 注入固定 demo-user / OD20261015001 后运行图 |
| Java→Python | POST /agent/resume | 恢复 checkpoint |
| 运维探测→Python | GET /health | 服务状态和模型 provider |
| Python→Java | POST /internal/tools/orders/query | 查询归属订单 |
| Python→Java | POST /internal/tools/logistics/query | 查询当前物流 |
| Python→Java | POST /internal/tools/refunds/preview | 资格/金额/草稿和内部短期凭据 |
| Python→Java | POST /internal/tools/refunds/submit | 用户确认后的规则复验和模拟写入 |
| Python→Java | POST /internal/tools/tickets | 幂等建单 |
| Python→Java | POST /internal/telemetry/llm-calls/batch | MySQL 模式下接收 1—50 条调用元数据 |
| 评测→Java | GET /internal/telemetry/llm-calls/count?turn_id=... | 按 UUID 轮次核对入库数 |

Vue 使用 fetch 读取 **POST 响应中的 SSE 数据**，不是浏览器原生 EventSource GET。用户命令与恢复是 HTTP，事件/最终答复通过同一响应流返回。现在传输节点事件和最终文本，未接入模型 token 增量。未来实时坐席聊天若纳入范围，可再设计 WebSocket；当前没有该通道。

关键事件：agent_started、route_plan、business_check_planned、business_check_tool_scheduled、search_faq_started/result、evidence_check_result、tool_start/result、rule_result、business_check_completed/failed、approval_required/decision、refund_cancelled、model_step、assistant_message、done/error。完整 UI 字段见 [事件映射](../outputs/聊天界面原型与执行事件映射-v1.md)。

普通聊天遇到已有未处理 interrupt 时返回 409；无待确认状态的恢复也返回 409。Java 代理丢弃客户端传入的身份/订单/金额字段；当前是固定演示身份，尚不构成真实登录和 thread 归属校验。服务间接口也尚无鉴权，不能直接按生产安全能力描述。

## 6. 存储、物理表及事务

### 三类存储

| 数据 | 存储 | 权威边界 |
|---|---|---|
| 订单/物流/退款/工单/业务审计/AI 调用元数据 | MySQL after_sales_demo | Java 负责读写 |
| 图状态/会话上下文/HITL | SQLite | Python LangGraph 负责；含业务凭据等敏感状态 |
| FAQ/政策来源与向量 | 当前 Markdown + Chroma | 源文件保留正文，Chroma 可重建；FAQ 管理持久化/同步尚待定 |

MySQL 已有九张表，来自 Flyway V1—V4；V1 虽名为 smoke，部分表已被正式 business-mysql 模式复用，不能删除重建或随意修改已执行迁移。

| 表 | 用途与核心关系 |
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

InnoDB、utf8mb4/utf8mb4_0900_ai_ci；UTC DATETIME(6)，UI 按本地时区展示；金额用 Java BigDecimal / SQL DECIMAL。状态代码由 Java 验证并映射中文，不用 MySQL ENUM。

**退款**：MySQL 预检当前只在符合规则时入库，发随机 token、数据库存 SHA-256，默认有效 5 分钟；演示资格为有正支付金额且物流 STALLED 并停滞至少 3 个整天。确认事务锁预检/订单/物流，再核验客户、订单、凭据、有效期、状态、资格、金额，插入申请、消费预检、写成功审计。相同键、相同内容及订单重放；冲突拒绝。当前不限制同一订单用不同有效预检发起多笔模拟申请，这项业务限制尚未确定。

取消只在图中记录并不提交，没有更新数据库预检为 CANCELLED；不符合预检的尝试也不保存成完整预检行。数据库草案里的完整状态机并未全部实现。

**工单**：schema_version=1 的 JSON 保存 facts(kind/source/summary)、completed_actions、unresolved_issues、next_action；Java 将其投影回现有 UI 字符串字段。现阶段 Python 仍发送摘要字符串，Java 拆分转 JSON，尚非端到端结构化事实协议。建单+初始历史+成功审计同事务；状态更新锁行后同事务写当前状态、历史和审计。仅 PENDING→PROCESSING→RESOLVED，重复当前状态不新增历史。并发同键建单已有集成测试；跨轮次相同事项的语义合并尚未实现。

**审计**：成功退款/建单/状态变更和业务写入同事务；对应失败另起事务追加，失败审计不能掩盖原业务错误。当前还记录成功订单查询；物流查询、退款预检及所有查询失败尚未完整审计。IP 留空，不用模拟 IP 冒充真实值。

### 运行 profile 与 JDBC 调度

- 默认：DemoBusinessService 内存模式，重启会丢业务记录；仍可作为无数据库验证入口。
- S1在原MySQL容器中新建 `after_sales_s1_verify` 独立验证库，原演示库保留；通过本地 `MYSQL_ENV_FILE=.env.mysql.s1` 选择连接。三个MySQL脚本在Compose前解析配置中的 `COMPOSE_PROJECT_NAME`，避免更换项目根时误用新数据卷。示例配置供新环境初始化，现有卷必须沿用匹配的本地凭据。
- `business-mysql`：MysqlBusinessService、MySQL 工单、AI 日志接口和 Flyway。
- `persistence-smoke`：保留的独立数据库验证切片，规则标识 PERSISTENCE-SMOKE-1 不是完整退款规则。
- 控制器把同步服务调用包装成 Mono.fromCallable 并 subscribeOn(jdbcBlockingScheduler)；scheduler 当前为 newBoundedElastic(8,1000,"jdbc-blocking")。
- 同一事务内所有 JDBC 操作留在一个同步线程、独立事务 bean 内，不能在事务内部拆成跨线程响应式调用。

物理字段和关系的详细参考保留在 [数据库文档第11、12节](../outputs/数据库概念模型与表关系草案-v1.md)。

## 7. RAG 与证据门控

当前六条虚构 FAQ 按一问一答切片；标题、分类、常见问法、答复、标签参与索引，cosine Top-3，只过滤 review_status=approved 且 active=true。metadata 保存来源、FAQ ID、版本和 synthetic 标识；正式文档的生效日期、长文切片与版本发布系统尚未实现。

`AGENT_MODEL_PROVIDER=mock` 只替换聊天/核验适配器，不禁用DashScope查询Embedding。S1显式使用空API Key验证FAQ的 `verification_error` 降级，未复制旧Chroma、未建索引或发起付费调用。聊天provider、Embedding和业务存储模式须分别记录。

证据核验由同一 Qwen Plus 的独立 LangGraph 子图调用，使用 JSON Object + Pydantic 结构校验，再检查来源 ID 与逐字连续子串。当前分类：

- supported：有直接来源支持所问政策点。
- partial：能引用直接有用的事实说明覆盖范围和缺口，主题相似不足以成立。
- unsupported：候选无足够直接依据。
- verification_error：检索/调用/解析/引文校验失败；不按 supported 放行。
- not_checked：本轮不需要 FAQ，与无依据不同。

FAQ 状态与 Java 必检字段相互独立。当前没有固定距离放行阈值，也没有已选混合检索/重排服务。替换 Embedding 型号或维度必须重建索引，不能混用向量空间。

FAQ 新增/查看/删除管理界面是已确认需求，但正文持久化方案、Java→Python 索引同步与失败恢复是待决 U03。当前 faq_index 命令会删除并重建整个演示 collection，不应在未设计并发更新时等同在线发布流程。

## 8. AI 调用观测与评测

Python CallTimer 记录 AGENT_CHAT、EVIDENCE_CHECK、QUERY_EMBEDDING、INDEX_EMBEDDING；默认 Mock 和确定性路由不伪造模型记录。当前一行对应一次**适配器调用**，耗时包含 SDK 内部重试，不保证一行对应一条实际 HTTP 尝试。

已确认有界内存队列、后台批量 POST、固定 call_id 重试/去重，MVP 不加持久 outbox。实现默认队列 256、批次 20、最多四次投递；溢出/最终未送达记数。Java 只按稳定错误码存通用错误消息，不采信原始错误文本；不保存 Prompt/回复原文/API Key。未知 Token 用 NULL；当前 v4 total_tokens 映射输入 Token，输出为未知。

`scripts/evaluate_evidence_v2.py` 是正式入口：默认要求 AI_CALL_LOG_ENABLED=true，调用模型前检查 Java count 接口，结束 flush 和逐 turn 入库对账；失败写结果后非零退出。`--allow-unlogged` 仅显式探索运行，标为 unlogged_preview。50 条校准集复用已保存候选，20 条旧保留集做实时查询；旧保留集再次运行只能当回归集。

日志 duration_ms 不是整轮时延。当前没有常驻完整请求到 SSE 结束的指标采集，也没有准确费用结算表；真实费用还取决于账号/地区/费率/缓存和重试统计口径。

