# 项目交接：文件与完成状态清单

> 2026-12-13 本地目录更新。下文阶段清单沿用历史路径。本机保留的实验资料按原层级放入 `experiments/work/`。当前开发目录见 [运行手册](LOCAL_SETUP.md#店铺开发)，备份在本地 `backups/`。旧容器依赖 `work/s7/demo` 兼容链接，清理临时文件时须保留。

盘点及真实联调规划更新日期：2026-10-31。正式项目根目录：

`/Users/flnyxx/projects/hybird/ecom-after-sales-agent`

原型、讨论及历史运行产物保留在 `/Users/flnyxx/Documents/Codex/2026-10-15/java-python-langgraph-agent`，以下简称“旧来源目录”。S1将原始103个可维护文件迁入正式根目录，初始逐文件SHA-256与旧来源一致；摘要清单保存在本地 `work/s1/source-baseline.json`。旧目录及原数据库保留，后续在正式根目录增量开发。

第1节链接与未专门注明的源码路径均相对正式根目录；第2—5节中明确标记为历史的本地资产仍位于旧来源目录，不代表已整目录复制。依赖库、缓存和编译输出按目录归类，不作为业务实现逐一列出；私密配置和原始数据库备份不公开。

2026-11-05 S4按C44实施并完成无付费工程验收。最新边界与证据见[S4报告](S4_REPORT.md)，历史真实联调以LIVE_REPORT第10节为准。

“已实现”说明存在对应源码，不自动等于完整验收；本清单保留的原型、S1、S2验证均标明阶段，不能冒充S3新结果。**S1环境重建与现状复现见[S1_REPORT](S1_REPORT.md)，S2实现及Mock验证见[S2_REPORT](S2_REPORT.md)，S3实现和分层证据见[S3_REPORT](S3_REPORT.md)。** S3实施时使用Fake Embedding/核验、真实隔离Chroma与独立MySQL。本轮仅按C30整理真实工程联调计划，未执行付费调用或新的应用验收。所有未确认范围见[DECISIONS](DECISIONS.md)。文件存在、Git提交与实际测试通过分别核对。

## 1. 可维护的项目文件

原始交接清单103项，S1/S2与S3规划后132项，S3交付后165项，C37真实联调结束时187项。S4计划、契约、实现和报告新增25项后共212项。按Git可维护文件统计，排除本地数据、配置、依赖、构建和work证据。

### 根目录与运行配置

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [.env.mysql.example](../.env.mysql.example) | MySQL本地配置示例（非实际私密配置） | 已存在；示例密码仅本地演示 |
| [.gitignore](../.gitignore) | 现有依赖、work、密钥和生成物排除规则 | 已存在；正式根已建立私有单仓库 |
| [.nvmrc](../.nvmrc) | Node24.19.0开发版本 | 已锁定 |
| [.python-version](../.python-version) | Python3.13.16开发版本 | 已锁定 |
| [AGENTS.md](../AGENTS.md) | Codex长期开发约束、阅读顺序和验证边界 | S3按用户授权增量实施，真实模型/公开部署边界继续保留 |
| [PLANS.md](../PLANS.md) | S0—S7依赖计划、交付和验收 | S1/S2工程基线保留，S3实施与分层结果见S3_REPORT；真实模型未验收 |
| [README.md](../README.md) | 安装、运行、API、模式与文档导航 | S3补FAQ维护、同步开关、种子初始化及隔离恢复说明 |
| [docker-compose.yml](../docker-compose.yml) | 唯一Compose，release/infra/mysql/full四模式，保留各自数据与恢复映射 | C107配置兼容核对，独立C99及演示组Redis实际运行；旧文件已删除 |

### 交接文档

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [docs/KNOWLEDGE_RAG_PROPOSAL.md](KNOWLEDGE_RAG_PROPOSAL.md) | 店铺文档导入、版本/分块、混合检索、多跳及有据回答方案，含源码核对和公开原始资料 | C98 提案；C99 已采纳，原调研状态保留历史性质 |
| [docs/KNOWLEDGE_RAG_PLAN.md](KNOWLEDGE_RAG_PLAN.md) | C99/C100 表/API/快照/限额与分片验收契约 | K1–K4完成，C110 K5无付费与离线准备完成，停在确认包 |
| [docs/KNOWLEDGE_RAG_K5_LIVE_PLAN.md](KNOWLEDGE_RAG_K5_LIVE_PLAN.md) | K5付费小批前置门禁、18次分层对照设计、12题/合成语料/指标/调用与费用草案 | C109设计、C110/C111冻结、C112已逐项授权并在Q04停测，结果见报告第12节 |
| [docs/KNOWLEDGE_RAG_REPORT.md](KNOWLEDGE_RAG_REPORT.md) | K1/K2实现、离线/独立MySQL/Chrome与双服务重启、发布/清理证据 | 含单轮混合检索、K4受控补查/逐结论门禁、浏览器与预算对账；Mock/Fake不证明真实效果 |
| [docs/ADMIN_LOG_CENTER_PLAN.md](ADMIN_LOG_CENTER_PLAN.md) | 管理员登录、操作、智能体运行日志现状、页面/API/数据建议、口径与验收 | C96 实施范围与原方案 |
| [docs/ADMIN_LOG_CENTER_REPORT.md](ADMIN_LOG_CENTER_REPORT.md) | 管理员日志中心实际接口、字段口径、V11 迁移及验收 | C96 登录模式 |
| [docs/STAFF_REFUND_REVIEW_PROPOSAL.md](STAFF_REFUND_REVIEW_PROPOSAL.md) | 客服退款表单及实质审核的现有接口、缺口、建议契约和新对话实施提示词 | 2026-12-03 静态检查及方案交接；具体业务选择待确认，未改业务代码或运行应用验收 |
| [docs/STAFF_REFUND_REVIEW_PLAN.md](STAFF_REFUND_REVIEW_PLAN.md) | 执行交接提示词后的六项集中业务选择、状态映射、兼容和验收切片 | 2026-12-03 源码复核及待确认计划；确认后实施 |
| [docs/STAFF_REFUND_REVIEW_REPORT.md](STAFF_REFUND_REVIEW_REPORT.md) | 客服退款实施契约及独立验收 | C95 登录模式 |
| [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | 当前锁定栈、实际图/API/数据/线程模型 | 本轮整理；区分确认与实现 |
| [docs/DECISIONS.md](../docs/DECISIONS.md) | C/I/X/U/R决策与风险登记 | 本轮整理 |
| [docs/FILE_INVENTORY.md](../docs/FILE_INVENTORY.md) | 本文件：完整源文件及生成物目录清单 | 本轮整理 |
| [docs/PROJECT_BRIEF.md](../docs/PROJECT_BRIEF.md) | 项目目标、已确认MVP、材料差异与进度 | 本轮整理 |
| [docs/S1_REPORT.md](../docs/S1_REPORT.md) | S1迁移、锁定环境、数据保护、验证结果与边界 | S1新增；记录本轮实际通过项、诊断与未覆盖边界 |
| [docs/S2_PLAN.md](../docs/S2_PLAN.md) | U07/U08具体实施切片、状态/工具/历史/30天清理设计与验收矩阵 | 已按用户授权实施；结果见S2_REPORT |
| [docs/S3_PLAN.md](../docs/S3_PLAN.md) | C26—C28下FAQ权威源、同步恢复、删除及引用契约、实施切片和验收矩阵 | 用户确认后实施；计划不是测试结果，实际边界见S3_REPORT |
| [docs/S3_REPORT.md](../docs/S3_REPORT.md) | S3实现、迁移、故障/集成验证与未覆盖边界 | 记录当前源码的新验证，区分Fake/真实存储与未验收的真实模型 |
| [docs/S4_PLAN.md](S4_PLAN.md) | 规划时差异、C38—C44及获批切片 | 实际验证见S4_REPORT |
| [docs/S2_S3_LIVE_ACCEPTANCE_PLAN.md](../docs/S2_S3_LIVE_ACCEPTANCE_PLAN.md) | S2/S3小规模真实工程联调场景、隔离环境、调用/费用上限、停止条件和证据 | C32—C34确认范围、10元及实际端点/Key来源；费用预留已补齐，真实证据另行记录 |
| [docs/S2_S3_LIVE_REPORT.md](../docs/S2_S3_LIVE_REPORT.md) | 真实批次场景、原失败/停止、修复及最终独立复核、日志/费用和未覆盖边界 | 第10节为当前结论：L1—L7分批业务通过，原拒绝/OPEN/halt保留；不是S6或整体验收通过 |

| [docs/S4_CONTRACTS.md](S4_CONTRACTS.md) | 状态/接口/幂等/事项/兼容工程契约 | C44实施基线 |
| [docs/S4_REPORT.md](S4_REPORT.md) | 实际测试、独立库、跨服务、浏览器及重启证据 | S4工程验收完成 |
| [docs/S5_PLAN.md](S5_PLAN.md) | 浏览器组合主线、独立无付费复现、U01交付边界与真实冒烟门禁 | C45 实施基线 |
| [docs/S5_REPORT.md](S5_REPORT.md) | 桌面与窄屏主线、三个对照、数据库复核和测试证据 | C45 无付费验收完成 |
| [docs/S6_PLAN.md](S6_PLAN.md) | 当前版本真实冒烟、正式数据划分、指标、日志对账及费用门禁 | C47/C48 确认评测口径，冒烟结果见 S6_SMOKE_REPORT |
| [docs/S6_FORMAL_RUN_PLAN.md](S6_FORMAL_RUN_PLAN.md) | 独立题单、夹具、采集、分母及正式批次额度提案 | 离线准备，正式批次待批准 |
| [docs/S6_C73_PLAN.md](S6_C73_PLAN.md) | 独立盲题、授权、逐段门禁、预算与继承清单 | S05B 通过，S06 停测 |
| [docs/S6_S06_FOLLOWUP.md](S6_S06_FOLLOWUP.md) | S06 离线补验、S06B 静态复核及下一批预算 | 原 C73 证据封存；下一批待批准 |
| [docs/RBAC_SELECTION_PROPOSAL.md](RBAC_SELECTION_PROPOSAL.md) | 轻量用户权限选型对比、最小设计与兼容约束 | 建议稿，未确认；仅供 S7 后参考 |

### 原始讨论、契约与评测资料

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [outputs/Agent业务核验与FAQ证据分离路由契约-v1.md](../outputs/Agent业务核验与FAQ证据分离路由契约-v1.md) | FAQ/Java独立信号、业务守卫、HITL契约 | 已接入原型；当前实现差距看ARCHITECTURE |
| [outputs/FAQ-RAG最小召回验证记录.md](../outputs/FAQ-RAG最小召回验证记录.md) | 2026-10-16六FAQ/14题召回冒烟 | 历史报告，非整系统验收 |
| [outputs/FAQ-RAG标签语义复核-建议稿-v1.md](../outputs/FAQ-RAG标签语义复核-建议稿-v1.md) | partial语义及逐例标签复核来源 | 历史分析；partial已确认、标签已进入v2 |
| [outputs/FAQ-RAG检索基线-v1.json](../outputs/FAQ-RAG检索基线-v1.json) | 50题冻结Top-3候选及距离/检索指标 | 已从本地结果归档；正式校准脚本输入 |
| [outputs/FAQ-RAG证据核验保留集-v1.md](../outputs/FAQ-RAG证据核验保留集-v1.md) | 20题冻结标签/当时的独立评估 | 已于2026-10-21使用；以后复测为回归 |
| [outputs/FAQ-RAG证据核验校准与保留集评测-v1.md](../outputs/FAQ-RAG证据核验校准与保留集评测-v1.md) | 92%校准/85%保留集结果、prompt指纹与限制 | 历史真实模型报告；非业务任务/时延指标 |
| [outputs/FAQ-RAG证据核验节点评测记录-v1.md](../outputs/FAQ-RAG证据核验节点评测记录-v1.md) | 首轮Qwen证据核验72%基线和错例 | 历史报告；影子状态已被后续接图替换 |
| [outputs/FAQ-RAG证据门控评测记录-v1.md](../outputs/FAQ-RAG证据门控评测记录-v1.md) | 50题检索/距离分布与阈值诊断 | 历史报告，扫描阈值未采用 |
| [outputs/FAQ-RAG证据门控评测集-v1.md](../outputs/FAQ-RAG证据门控评测集-v1.md) | 30正+20负的原始检索标注 | 历史数据保留；不再直接映射为FAQ支持等级 |
| [outputs/FAQ-RAG证据门控评测集-v2.md](../outputs/FAQ-RAG证据门控评测集-v2.md) | 同50题的独立FAQ支持度/Java需求标注 | 当前校准/回归标签；非独立盲测 |
| [outputs/数据库概念模型与表关系草案-v1.md](../outputs/数据库概念模型与表关系草案-v1.md) | 概念模型、候选比较、物理字段和落地记录 | 已完善；当前看第11/12节，前段草案标识已纠正 |
| [outputs/模拟电商售后政策语料-草案.md](../outputs/模拟电商售后政策语料-草案.md) | demo-policy-v0.1，六条演示FAQ来源档案 | 全部虚构；S3受控初始化保留原ID/正文，在线权威由Java/MySQL维护 |
| [outputs/毕业设计-设计讨论与技术选型记录.md](../outputs/毕业设计-设计讨论与技术选型记录.md) | 全部讨论的历史来源与本轮交接记录 | 持续维护；旧轮次不是当前决策表 |
| [outputs/聊天界面原型与执行事件映射-v1.md](../outputs/聊天界面原型与执行事件映射-v1.md) | 界面/事件/通信边界和原型验证 | 已生成并补当前状态说明 |

### 正式运行/验证/评测脚本

S5 使用 [独立演示启动器](../scripts/run_s5_demo.py) 创建隔离的 MySQL/SQLite/Chroma 并读取白名单快照。实际运行日志和浏览器证据归入忽略的 `work/s5/`。

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [scripts/evaluate_evidence_v2.py](../scripts/evaluate_evidence_v2.py) | 正式校准/旧保留集回归入口、日志预探测与排空对账 | 已实现；无日志/无服务提前退出已验证；新真实落库评测待跑 |
| [eval/s6](../eval/s6) 与 [scripts/prepare_s6_evaluation.py](../scripts/prepare_s6_evaluation.py) | 独立问询、任务、安全对照、夹具与清单校验 | 120 条题、144 个主计时请求段，独立于历史回归 |
| [scripts/run_s6_eval_rehearsal.py](../scripts/run_s6_eval_rehearsal.py) | S6 离线串行演练，连接独立 MySQL、实际浏览器、证据核验和本地供应商替身 | 不计费，真实出站另行接入 |
| [scripts/run_s6_eval_c73.py](../scripts/run_s6_eval_c73.py) | C73 独立冻结、继承复算、四场本地放行及正式执行/计分入口 | 缺单独批准时拒绝付费，旧 C72 入口仍保留 |
| [scripts/run-demo.sh](../scripts/run-demo.sh) | 启动Java/Python/Vite，日志到work | 已验证本机Mock启动；依赖本机环境 |
| [scripts/run-mysql-demo.sh](../scripts/run-mysql-demo.sh) | 启动MySQL并启用business-mysql/调用日志，再运行demo | 已实现；业务模式联调已有记录 |
| [scripts/verify-business-mysql.sh](../scripts/verify-business-mysql.sh) | 启动MySQL、设置环境并运行业务集成测试 | S2业务4项通过、0跳过 |
| [scripts/verify-mysql-persistence.sh](../scripts/verify-mysql-persistence.sh) | 独立smoke数据库连接/事务/幂等验证 | S2独立smoke1项通过、0跳过 |

### Python Agent

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [agent/.env.example](../agent/.env.example) | Mock/Qwen、百炼端点、Embedding、受管Chroma及同步开关模板 | S3默认关闭同步、隔离受管集合；不含实际API Key |
| [agent/pyproject.toml](../agent/pyproject.toml) | Python项目元数据和直接依赖固定版本 | 已锁定；uv配置为virtual/package=false |
| [agent/requirements.lock](../agent/requirements.lock) | Python直接/传递依赖版本清单 | 已存在；既有安装验证 |
| [agent/src/after_sales_agent/__init__.py](../agent/src/after_sales_agent/__init__.py) | Python包入口标记 | 已存在 |
| [agent/src/after_sales_agent/api.py](../agent/src/after_sales_agent/api.py) | FastAPI、生命周期、SSE、SQLite与HITL恢复、内部FAQ索引同步 | S3注册同步器和安全错误协议；仍为演示身份，无完整鉴权 |
| [agent/src/after_sales_agent/business_routing.py](../agent/src/after_sales_agent/business_routing.py) | 保守识别Java必检需求与当前明确人工授权 | 与模型TaskPlan共同受守卫控制；含糊诉求追问 |
| [agent/src/after_sales_agent/call_logging.py](../agent/src/after_sales_agent/call_logging.py) | CallTimer、有界队列、批量重试、排空/对账 | 原型已实现；合成跨服务投递通过 |
| [agent/src/after_sales_agent/evidence.py](../agent/src/after_sales_agent/evidence.py) | 证据schema、提示词、来源ID/精确引用校验 | S3绑定内容版本/hash/索引指纹/演示标识并拒绝重复候选ID；真实语义评测仍为历史记录 |
| [agent/src/after_sales_agent/evidence_graph.py](../agent/src/after_sales_agent/evidence_graph.py) | 独立LangGraph证据核验子图与安全降级 | 已接主图；历史独立评测通过 |
| [agent/src/after_sales_agent/faq_index.py](../agent/src/after_sales_agent/faq_index.py) | Java权威源读取、索引只读核对与显式隔离重建，保留Markdown种子解析 | S3不再默认删除既有集合；新目录/集合恢复可用Fake验证，真实Embedding须明确授权 |
| [agent/src/after_sales_agent/graph.py](../agent/src/after_sales_agent/graph.py) | 主图、工具守卫/执行、事件、退款HITL和工单摘要 | S3统一答复出口复核来源，失效时同步改写公开事件/记忆并保留Java结果；真实模型未验收 |
| [agent/src/after_sales_agent/models.py](../agent/src/after_sales_agent/models.py) | ModelAdapter、Qwen/Mock、结构化规划与注册工具投影 | 已接入；真实Qwen规划未验收 |
| [agent/src/after_sales_agent/rag.py](../agent/src/after_sales_agent/rag.py) | 有界Chroma候选、Java有效性校验、权威正文构造及输出前复核 | S3在最多10候选中保留至多3条有效源；Java/索引故障不伪报unsupported，真实模型链路未验收 |
| [agent/tests/test_human_handoff_after_failed_lookup.py](../agent/tests/test_human_handoff_after_failed_lookup.py) | 查询失败后人工、同会话新操作/退款键回归 | 纳入S2记录的64项Python回归通过 |
| [agent/uv.lock](../agent/uv.lock) | uv解析锁及包来源/文件哈希 | 已存在；不自行重解析升级 |

### Java构建、接口与服务

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [java-business-api/.mvn/wrapper/maven-wrapper.properties](../java-business-api/.mvn/wrapper/maven-wrapper.properties) | Wrapper元数据与Maven3.9.16下载地址 | 已存在/已使用 |
| [java-business-api/mvnw](../java-business-api/mvnw) | Unix Maven Wrapper入口 | 已有构建验证 |
| [java-business-api/mvnw.cmd](../java-business-api/mvnw.cmd) | Windows Maven Wrapper入口 | 文件已生成；未在Windows验证 |
| [java-business-api/pom.xml](../java-business-api/pom.xml) | Boot3.5.16、WebFlux、MyBatisPlus、JDBC/Flyway依赖 | 编译/集成验证通过；描述仍带早期mock字样 |
| [java-business-api/src/main/java/edu/demo/aftersales/AfterSalesApplication.java](../java-business-api/src/main/java/edu/demo/aftersales/AfterSalesApplication.java) | Java应用启动入口 | 已编译/启动验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/config/HttpClientConfig.java](../java-business-api/src/main/java/edu/demo/aftersales/config/HttpClientConfig.java) | Python Agent WebClient配置 | 已用于本机SSE代理 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/BusinessService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/BusinessService.java) | 内存/MySQL复用业务服务契约 | 已实现 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/DemoBusinessService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/DemoBusinessService.java) | 默认内存演示业务规则/记录 | 已保留离线模式；重启业务数据清空 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/AgentProxyController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/AgentProxyController.java) | Web聊天/恢复入口、固定演示身份、Python SSE代理 | 原型已实现；无真实登录/thread归属认证 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/BusinessToolController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/BusinessToolController.java) | 内部业务工具REST入口及JDBC阻塞池调度 | 原型已实现；MySQL集成路径覆盖 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/TicketController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/TicketController.java) | 坐席列表/状态推进与错误映射 | 原型已实现 |

### Java业务持久化

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [java-business-api/src/main/java/edu/demo/aftersales/service/business/FailedBusinessAudit.java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/FailedBusinessAudit.java) | 独立事务失败审计与安全错误码 | S3复用并补FAQ维护失败审计；不据此扩大其他未决业务审计范围 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlBusinessService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlBusinessService.java) | MySQL订单/物流、合格退款预检、提交与工单委托 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlRefundTransaction.java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlRefundTransaction.java) | 确认时锁行复验、申请/消费预检/成功审计事务 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlTicketService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlTicketService.java) | 工单参数/幂等重试、JSON组装与UI投影 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlTicketTransaction.java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlTicketTransaction.java) | 工单创建/状态推进/历史/审计事务 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/OrderLogistics.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/OrderLogistics.java) | 当前物流快照实体 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/OrderLogisticsMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/OrderLogisticsMapper.java) | 物流查询及锁行SQL | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/ServiceTicket.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/ServiceTicket.java) | 含context_snapshot的工单实体 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/ServiceTicketMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/ServiceTicketMapper.java) | 工单MyBatis映射 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/TicketStatusHistory.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/TicketStatusHistory.java) | 工单历史实体 | 原型已实现；业务集成路径验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/TicketStatusHistoryMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/TicketStatusHistoryMapper.java) | 工单历史MyBatis映射 | 原型已实现；业务集成路径验证 |

### Java共享实体与smoke切片

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [java-business-api/src/main/java/edu/demo/aftersales/config/PersistenceSmokeConfiguration.java](../java-business-api/src/main/java/edu/demo/aftersales/config/PersistenceSmokeConfiguration.java) | 全局jdbc-blocking scheduler，smoke和业务模式共同复用 | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/PersistenceSmokeController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/PersistenceSmokeController.java) | 隔离smoke数据库验证接口 | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/dto/PersistenceSmokeModels.java](../java-business-api/src/main/java/edu/demo/aftersales/dto/PersistenceSmokeModels.java) | smoke请求/响应模型 | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/smoke/PersistenceSmokeService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/smoke/PersistenceSmokeService.java) | smoke订单/预检与事务调用 | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/RefundApplication.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/RefundApplication.java) | 退款申请实体（业务模式复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/RefundApplicationMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/RefundApplicationMapper.java) | 退款申请查询/幂等SQL（业务复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/RefundPreview.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/RefundPreview.java) | 退款预检实体（业务模式复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/RefundPreviewMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/RefundPreviewMapper.java) | token查询/锁行/消费SQL（业务复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/smoke/RefundSubmissionTransaction.java](../java-business-api/src/main/java/edu/demo/aftersales/service/smoke/RefundSubmissionTransaction.java) | smoke规则下申请/预检/审计与回滚验证 | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/SalesOrder.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/SalesOrder.java) | 订单实体（业务模式复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/SalesOrderMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/SalesOrderMapper.java) | 归属查询及锁行SQL（业务复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/entity/SysOperationLog.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/SysOperationLog.java) | 业务审计实体（业务模式复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/SysOperationLogMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/SysOperationLogMapper.java) | 审计MyBatis映射（业务模式复用） | 已实现；smoke/业务有关路径验证，非逐文件独测 |

### Java模型调用遥测

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [java-business-api/src/main/java/edu/demo/aftersales/entity/AiLlmCallLog.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/AiLlmCallLog.java) | 模型调用元数据实体与同内容比较 | 已实现；集成及合成跨语言投递验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/AiLlmCallLogMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/AiLlmCallLogMapper.java) | call_id查询与turn计数 | 已实现；集成及合成跨语言投递验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/LlmCallLogController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/LlmCallLogController.java) | 批量写入/按turn计数与阻塞池调度 | 已实现；集成及合成跨语言投递验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/telemetry/LlmCallLogService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/telemetry/LlmCallLogService.java) | 字段/状态/批次验证、安全错误、幂等冲突重试 | 已实现；集成及合成跨语言投递验证 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/telemetry/LlmCallLogWriteTransaction.java](../java-business-api/src/main/java/edu/demo/aftersales/service/telemetry/LlmCallLogWriteTransaction.java) | 批量写入与去重事务 | 已实现；集成及合成跨语言投递验证 |

### Java配置、迁移与测试

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [java-business-api/src/main/resources/application-business-mysql.yml](../java-business-api/src/main/resources/application-business-mysql.yml) | 启用Flyway/MyBatis及FAQ目标索引、同步预算/开关 | S3默认关闭真实同步；独立库验证V1—V5 |
| [java-business-api/src/main/resources/application-persistence-smoke.yml](../java-business-api/src/main/resources/application-persistence-smoke.yml) | 独立smoke profile配置 | 已在smoke集成验证 |
| [java-business-api/src/main/resources/application.yml](../java-business-api/src/main/resources/application.yml) | 本机端口、数据源、Flyway默认关闭、Agent地址 | 已存在；默认配置不是生产凭据方案 |
| [db/migrations.sql](../java-business-api/src/main/resources/db/migrations.sql) | MySQL V1–V11 迁移与逐段说明 | 演示使用 V1–V7，Sa-Token 追加 V8–V11。Flyway 仍按原脚本名逐段校验。 |
| [java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlBusinessIntegrationTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlBusinessIntegrationTest.java) | 规则/退款幂等及冲突、JSON/流转、并发工单、日志验证 | S2业务4项通过、0跳过；含跨订单同键冲突 |
| [java-business-api/src/test/java/edu/demo/aftersales/service/smoke/PersistenceSmokeIntegrationTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/smoke/PersistenceSmokeIntegrationTest.java) | 连接/线程/原子事务/回滚/幂等的独立验证 | S2独立smoke1项通过、0跳过 |
| [java-business-api/src/test/resources/mockito-extensions/org.mockito.plugins.MockMaker](../java-business-api/src/test/resources/mockito-extensions/org.mockito.plugins.MockMaker) | 测试MockMaker配置，规避本机attach限制 | 已配置；测试环境专用 |

### Vue前端

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [web/index.html](../web/index.html) | Vite HTML入口 | 原型已存在 |
| [web/package-lock.json](../web/package-lock.json) | npm依赖锁 | 已存在；既有生产构建通过 |
| [web/package.json](../web/package.json) | Vue/ElementPlus/Vite依赖、脚本和Node约束 | 已锁定 |
| [web/src/App.vue](../web/src/App.vue) | 聊天、SSE、历史、来源、HITL、时间线、坐席工单与FAQ入口 | S3接入FAQ维护页及版本/演示来源展示；浏览器具体已检场景以S3_REPORT为准 |
| [web/src/main.js](../web/src/main.js) | Vue入口、ElementPlus组件按需注册 | 原型已实现 |
| [web/src/style.css](../web/src/style.css) | 聊天/工单/来源卡/时间线、FAQ维护与响应式样式 | S3构建通过；不把构建当全部视口/浏览器验收 |
| [web/vite.config.js](../web/vite.config.js) | Vue插件及/api到Java8080代理 | 已实现开发配置 |

### S2新增模块与验收资产

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [agent/src/after_sales_agent/conversations.py](../agent/src/after_sales_agent/conversations.py) | 命令互斥、版本归属、历史与启动恢复 | S2基线继续回归；S3在新轮覆盖事件前标记旧政策历史，公开原文保留 |
| [agent/src/after_sales_agent/execution.py](../agent/src/after_sales_agent/execution.py) | deadline/调用预算、只读重试、出站留证/UNKNOWN | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/history_projection.py](../agent/src/after_sales_agent/history_projection.py) | 公开历史/事件/结果/审批白名单投影 | S3扩展引用版本/hash/指纹/演示字段，兼容旧历史，不公开私有操作 |
| [agent/src/after_sales_agent/memory.py](../agent/src/after_sales_agent/memory.py) | 完整轮裁剪、限长历史摘要与模型脱敏预算 | S3新增旧政策历史标记及模型上下文隔离，保留显式非政策标记，公开原文不改写 |
| [agent/src/after_sales_agent/planning.py](../agent/src/after_sales_agent/planning.py) | TaskPlan/PlanStep、规划提示与代码校验 | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/retention.py](../agent/src/after_sales_agent/retention.py) | 30天候选复查、分步删除及后台扫描 | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/session_store.py](../agent/src/after_sales_agent/session_store.py) | SQLite会话目录、事件/审批/私有操作与清理事务 | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/state_contracts.py](../agent/src/after_sales_agent/state_contracts.py) | 状态版本、会话/操作枚举和安全异常 | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/tool_registry.py](../agent/src/after_sales_agent/tool_registry.py) | ToolSpec及输入/输出/依赖/副作用统一注册 | 已实现；对应验证见S2_REPORT |
| [agent/tests/test_conversations.py](../agent/tests/test_conversations.py) | 真实saver应用集成、规划守卫、HITL/UNKNOWN/投影恢复 | 已实现；对应验证见S2_REPORT |
| [agent/tests/test_execution_memory.py](../agent/tests/test_execution_memory.py) | 执行预算/未派发、写入保护与记忆完整配对 | 已实现；对应验证见S2_REPORT |
| [agent/tests/test_human_authorization.py](../agent/tests/test_human_authorization.py) | 当前明确人工授权、否定/引述/第三方与撤销 | 已实现；对应验证见S2_REPORT |
| [agent/tests/test_retention.py](../agent/tests/test_retention.py) | 时间边界、竞争、删除两窗口失败/重启故障注入 | 已实现；对应验证见S2_REPORT |
| [agent/tests/test_session_store.py](../agent/tests/test_session_store.py) | 真实临时SQLite的目录、隐私、版本、写入与兼容契约 | 已实现；对应验证见S2_REPORT |
| [agent/tests/test_tool_registry.py](../agent/tests/test_tool_registry.py) | 统一输出契约、新增工具与依赖注册验证 | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/AgentSessionController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/AgentSessionController.java) | 可信身份的会话创建/目录/详情代理 | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/main/java/edu/demo/aftersales/dto/LlmCallLogModels.java](../java-business-api/src/main/java/edu/demo/aftersales/dto/LlmCallLogModels.java) | AI调用元数据请求DTO | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/main/java/edu/demo/aftersales/dto/RefundPreviewStatus.java](../java-business-api/src/main/java/edu/demo/aftersales/dto/RefundPreviewStatus.java) | 只读预检有效性投影DTO | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/test/java/edu/demo/aftersales/controller/AgentProxyControllerTest.java](../java-business-api/src/test/java/edu/demo/aftersales/controller/AgentProxyControllerTest.java) | 身份/参数白名单、会话代理及大历史响应 | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/test/java/edu/demo/aftersales/controller/BusinessPreviewStatusControllerTest.java](../java-business-api/src/test/java/edu/demo/aftersales/controller/BusinessPreviewStatusControllerTest.java) | 只读预检控制器的JDBC线程调度 | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/test/java/edu/demo/aftersales/service/RefundPreviewMetadataTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/RefundPreviewMetadataTest.java) | 内存预检到期/只读/消费/归属元数据 | 已实现；对应验证见S2_REPORT |
| [java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlPreviewMetadataTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlPreviewMetadataTest.java) | MySQL预检只读查询、到期/归属判断 | 已实现；对应验证见S2_REPORT |
| [web/src/conversationTransport.js](../web/src/conversationTransport.js) | API/SSE传输、白名单、稳定ID与审批有效性 | S3保留新增引用元数据；原会话/审批隔离契约继续回归 |
| [web/src/useConversations.js](../web/src/useConversations.js) | 会话目录/选择、分页、恢复、命令与流状态 | 已实现；对应验证见S2_REPORT |
| [web/tests/conversations.test.mjs](../web/tests/conversations.test.mjs) | 19项前端历史、隔离、流/审批恢复契约 | 已实现；对应验证见S2_REPORT |
| [docs/S2_REPORT.md](../docs/S2_REPORT.md) | S2实现、实际验证、仓库与未验收边界 | S2实际证据与限制 |

### S3新增实现与验收入口

下列32个源/测试/迁移/脚本是S3新增项，另有上节交接文档中的S3_REPORT一项。S3当前通过Python100项、Java36项（24单元/契约＋旧5项和新7项数据库集成，均0跳过）、前端33项及1587模块构建，Fake跨服务7项；实际命令与边界统一见S3_REPORT。浏览器和进程重启仅按报告中实际完成的场景记载，不由自动测试结果推断。

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [java-business-api/src/main/java/edu/demo/aftersales/entity/FaqDocument.java](../java-business-api/src/main/java/edu/demo/aftersales/entity/FaqDocument.java) | FAQ权威源记录与同步元数据实体 | 已接Java/MySQL源服务，不将Chroma作为正文权威 |
| [java-business-api/src/main/java/edu/demo/aftersales/mapper/FaqDocumentMapper.java](../java-business-api/src/main/java/edu/demo/aftersales/mapper/FaqDocumentMapper.java) | 锁行、创建键查询、同步领取/条件回执/失败及目标换代SQL | S3数据库集成覆盖幂等、旧ACK、预算和换代 |
| [java-business-api/src/main/java/edu/demo/aftersales/dto/FaqModels.java](../java-business-api/src/main/java/edu/demo/aftersales/dto/FaqModels.java) | 受控创建/种子、候选校验等HTTP契约 | snake_case接口；浏览器不能指定内部源/同步状态 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/FaqController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/FaqController.java) | FAQ新增、分页查看、逻辑删除与原目标同步重试 | business-mysql下经jdbc-blocking执行，读取无向量化副作用 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/InternalFaqController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/InternalFaqController.java) | 内部源读取、有效候选批量校验及受控六条种子初始化 | Python经HTTP调用；演示接口不等于完整服务鉴权 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/FaqUnavailableController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/FaqUnavailableController.java) | 非MySQL模式的FAQ不可用响应 | 明确503，不切换另一份可写权威正文 |
| [java-business-api/src/main/java/edu/demo/aftersales/controller/FaqErrorHandler.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/FaqErrorHandler.java) | FAQ参数、冲突、缺失及不可用错误映射 | 安全摘要，不透传数据库异常或请求正文 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqContent.java](../java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqContent.java) | 规范化、跨语言内容哈希、不可变源与创建摘要 | 覆盖换行/Unicode空白与黄金哈希，保持六条旧来源版本 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqIndexSettings.java](../java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqIndexSettings.java) | 索引指纹、默认关闭的同步及预算配置 | 不混用Embedding型号/维度/集合代次 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqService.java](../java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqService.java) | FAQ创建/查看/删除/重试及权威有效性投影 | Java判定有效源，创建幂等与删除不可逆 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqTransaction.java](../java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqTransaction.java) | FAQ源与审计事务、领取/ACK/失败/换代条件更新 | 外部HTTP不进入源事务；旧任务不能复活删除 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqSyncClient.java](../java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqSyncClient.java) | Java→Python固定同步标识请求和安全错误分类 | 超时保留确认未完成，不宣称确定未写入 |
| [java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqSyncWorker.java](../java-business-api/src/main/java/edu/demo/aftersales/service/faq/FaqSyncWorker.java) | 单扫描器、持久有限尝试、到期领取恢复及关闭 | 同目标默认最多3次派发，手动重试原revision |
| [java-business-api/src/test/java/edu/demo/aftersales/controller/FaqControllerTest.java](../java-business-api/src/test/java/edu/demo/aftersales/controller/FaqControllerTest.java) | FAQ维护/内部接口、模式不可用与调度契约 | 纳入S3本轮Java新测试结果 |
| [java-business-api/src/test/java/edu/demo/aftersales/service/faq/FaqContentTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/faq/FaqContentTest.java) | 规范化、哈希、字段边界及创建内容契约 | 不依赖数据库或付费模型 |
| [java-business-api/src/test/java/edu/demo/aftersales/service/faq/FaqSyncWorkerTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/faq/FaqSyncWorkerTest.java) | 同步开关、完整回执、超时/永久错误和过期派发边界 | Fake客户端故障注入，不调用真实Embedding |
| [java-business-api/src/test/java/edu/demo/aftersales/service/faq/MysqlFaqIntegrationTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/faq/MysqlFaqIntegrationTest.java) | FAQ持久化/并发幂等、墓碑、租约/重启、旧回执及回滚 | S3独立库7项通过、0跳过 |
| [agent/src/after_sales_agent/faq_contracts.py](../agent/src/after_sales_agent/faq_contracts.py) | 源/hash/索引指纹契约、Java权威HTTP客户端与旧引用识别 | 与Java黄金规范一致，Python不直连MySQL |
| [agent/src/after_sales_agent/faq_sync.py](../agent/src/after_sales_agent/faq_sync.py) | 每FAQ锁、固定目标增量UPSERT/DELETE、实际向量核对及取消保护 | Fake Embedding＋真实临时Chroma覆盖迟到/丢ACK/线程写入竞态 |
| [agent/src/after_sales_agent/faq_publication.py](../agent/src/after_sales_agent/faq_publication.py) | 答复入checkpoint/SSE前的最后来源准入与失效改写 | 保留Java成功/取消/UNKNOWN结果，公开答复与后续记忆一致 |
| [agent/tests/faq_fake_server.py](../agent/tests/faq_fake_server.py) | 单独验收进程注入Fake文档/查询向量与证据适配器 | 仅测试入口；不把Fake provider暴露为产品能力或真实日志 |
| [agent/tests/test_faq_index_sync.py](../agent/tests/test_faq_index_sync.py) | 增量协议、真实临时Chroma、删除/取消竞态、权威召回及隔离恢复 | 纳入S3 Python测试，无Key/付费调用 |
| [agent/tests/test_faq_publication.py](../agent/tests/test_faq_publication.py) | 输出前删除、业务回执保留、HITL续接与全部投影一致性 | Fake模型故意复述旧政策，验证应用守卫而非模型自律 |
| [agent/tests/test_ticket_publication.py](../agent/tests/test_ticket_publication.py) | 成功工单回执、待办语义、FAQ组合与UNKNOWN优先 | 仅合成替身回归；真实checkpoint回放证据留在私密work，不能冒充完整真实重跑 |
| [agent/tests/test_faq_frozen_regression.py](../agent/tests/test_faq_frozen_regression.py) | 六条源与50题冻结候选/引用的离线兼容回归 | 不改标签，不将离线检查计为真实语义准确率 |
| [agent/tests/test_legacy_faq_memory.py](../agent/tests/test_legacy_faq_memory.py) | S2无标记历史、间接续问、旧事件缺口及工具配对回归 | 旧政策只隔离模型输入，用户历史原文保留 |
| [scripts/seed_demo_faq.py](../scripts/seed_demo_faq.py) | 经Java受控初始化六条演示源，保持ID/版本/正文 | 显式确认，只创建幂等，不复活删除墓碑，不调用Embedding |
| [scripts/verify_faq_s3.py](../scripts/verify_faq_s3.py) | 新增/引用/删除/失败/原目标重试的跨服务验收 | 真实Java/MySQL/Chroma＋Fake适配器7项通过，报告为白名单摘要 |
| [web/src/FaqMaintenance.vue](../web/src/FaqMaintenance.vue) | 最简FAQ新增/列表/详情/删除、来源与同步状态/重试 | 仅调用Java，不提供编辑、启停或独立审核流 |
| [web/src/faqTransport.js](../web/src/faqTransport.js) | FAQ字段白名单、创建稳定键、HTTP/安全错误与状态标签 | 同步/删除状态与超时未知分开呈现 |
| [web/src/useFaqMaintenance.js](../web/src/useFaqMaintenance.js) | 维护页状态、轮询、并发选择隔离、重复动作保护与恢复 | 与会话/HITL状态分离，网络重试保留原创建键 |
| [web/tests/faqs.test.mjs](../web/tests/faqs.test.mjs) | FAQ传输、状态、创建幂等、删除与迟到响应等界面契约 | 与既有会话测试共33项通过；不是全部浏览器交互证明 |

### C31验收准备及C34费用门禁

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [agent/src/after_sales_agent/live_budget.py](../agent/src/after_sales_agent/live_budget.py) | 独立SQLite出站配额、进程段封存、phase/故障记录与安全导出 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/src/after_sales_agent/live_config.py](../agent/src/after_sales_agent/live_config.py) | 全新隔离manifest、空凭据模板及执行审批/干净HEAD验证 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/src/after_sales_agent/live_evidence.py](../agent/src/after_sales_agent/live_evidence.py) | 实际app同sink观察、独立账本逐笔/逐turn对账与停止 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/src/after_sales_agent/live_faults.py](../agent/src/after_sales_agent/live_faults.py) | L7精确物流只读503注入与持久两次边界 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/src/after_sales_agent/live_launcher.py](../agent/src/after_sales_agent/live_launcher.py) | 默认只检查的受控Python入口与同进程stdin场景控制 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/src/after_sales_agent/live_runtime.py](../agent/src/after_sales_agent/live_runtime.py) | 显式预算/SDK接线、索引hash关联、工作互斥及跨段证据 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/tests/test_live_budget.py](../agent/tests/test_live_budget.py) | 配额并发、重启/封存、HTTP尝试与原操作关联回归 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/tests/test_live_config.py](../agent/tests/test_live_config.py) | 隔离配置、审批/金额声明、冻结及脏工作树拒绝 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/tests/test_live_evidence.py](../agent/tests/test_live_evidence.py) | 同sink、缺失/重复/丢弃、入库/分段和安全导出回归 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/tests/test_live_faults.py](../agent/tests/test_live_faults.py) | 精确故障匹配、其他路径委托及跨重启次数验证 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/tests/test_live_launcher.py](../agent/tests/test_live_launcher.py) | 默认零调用检查及付费开关/审批前置拒绝 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/tests/test_live_runtime.py](../agent/tests/test_live_runtime.py) | 真实异步SDK+本地transport、API生命周期/互斥与跨段恢复 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [docs/S2_S3_LIVE_PREPARATION_REPORT.md](../docs/S2_S3_LIVE_PREPARATION_REPORT.md) | C31无付费准备、离线证据与执行前待确认边界 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [scripts/prepare_live_acceptance.py](../scripts/prepare_live_acceptance.py) | 仅生成未授权草案/空凭据模板及只读结构检查 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [scripts/run_live_acceptance.py](../scripts/run_live_acceptance.py) | 默认只检查；真实分支须独立审批与付费开关的入口 | C31已实现；C34后全Python235项离线通过，真实证据另记 |
| [agent/src/after_sales_agent/live_cost.py](../agent/src/after_sales_agent/live_cost.py) | 冻结官方容量/最高费率、完整请求模式校验、SDK限额兼容与usage上界结算 | C34后新增；20项独立离线用例，纳入全Python235项 |
| [agent/tests/test_live_cost.py](../agent/tests/test_live_cost.py) | 费用单位、未知usage/模式拒绝及SDK别名转换回归 | 测试专用合成请求，不调用供应商 |

### S4新增实现与验收资产

- V6 退款生命周期和操作回执与 V7 事项和补充记录由 Flyway 依版本执行，见 [迁移脚本](../java-business-api/src/main/resources/db/migrations.sql)。
- [RefundPolicy](../java-business-api/src/main/java/edu/demo/aftersales/service/RefundPolicy.java)、[MysqlRefundTransaction](../java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlRefundTransaction.java)及[RefundExpiryWorker](../java-business-api/src/main/java/edu/demo/aftersales/service/business/RefundExpiryWorker.java)负责Java规则、锁行复验、状态变更和到期收敛。
- [MysqlTicketTransaction](../java-business-api/src/main/java/edu/demo/aftersales/service/business/MysqlTicketTransaction.java)、[TicketPayloads](../java-business-api/src/main/java/edu/demo/aftersales/service/business/TicketPayloads.java)及[ticket_matters.py](../agent/src/after_sales_agent/ticket_matters.py)负责事项操作、可追溯事实及保守续接。内存实现共享退款规则和工单投影。
- [S4RefundIntegrationTest](../java-business-api/src/test/java/edu/demo/aftersales/service/business/S4RefundIntegrationTest.java)、[MysqlTicketMatterIntegrationTest](../java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlTicketMatterIntegrationTest.java)、[MysqlS4UpgradeIntegrationTest](../java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlS4UpgradeIntegrationTest.java)显式要求本机S4专用JDBC目标。
- [S4演示政策包](../outputs/模拟电商售后政策语料-S4-v0.2.json)新增两条版本化源及退役映射。实际替换只在S4独立库和Fake索引验证。
- `work/s4/`保留本机启动与验收脚本、SQL和应用验证结果、独立SQLite及Fake索引。测试凭据和运行文件仅本地保存。

## 2. 本地数据、私密配置与生成目录

以下保留旧来源目录的历史本地资产分类。S1没有整体复制旧虚拟环境、依赖库、缓存、checkpoint或实验运行时；新根当前产生的资产另见第2.1节。不基于文件存在推断数据有效、服务在线或代码版本一致。

| 实际路径/目录 | 用途 | 状态与处理 |
|---|---|---|
| `.env.mysql` | 本机数据库连接/密码 | 旧来源存在；正式根已单独复制本地配置并固定Compose项目名，实际值不公开 |
| `agent/.env` | 服务模型/向量配置 | **盘点时不存在**；不应因为外部.env有Key就假定Agent进程已配置 |
| `agent/data/agent-checkpoints.sqlite` | 当前LangGraph文件库 | 存在；含工作流/消息/内部状态，不自动公开 |
| `agent/data/agent-checkpoints.sqlite-wal` | SQLite WAL | 存在；属于数据库运行状态，不能单独当备份 |
| `agent/data/agent-checkpoints.sqlite-shm` | SQLite共享内存文件 | 存在；运行辅助 |
| `agent/data/poc-checkpoint.sqlite` | 早期验证checkpoint | 历史本地产物；不默认用于当前服务 |
| `agent/data/validation-checkpoint.sqlite` | 验证checkpoint | 历史本地产物；不默认用于当前服务 |
| `agent/.venv/` | 应用锁定Python环境 | 旧环境保留；正式根按锁重新安装，不复制旧venv；状态见第2.1节 |
| `python/.venv/` | 早期Python环境残留 | 没有独立业务源码；当前运行入口在agent |
| `web/node_modules/` | npm安装依赖 | 旧来源已生成；正式根按lock重装，S1结果见报告 |
| `web/dist/` | Vite构建结果 | 历史产物未复制；正式根重新构建后才形成S1证据 |
| `java-business-api/target/` | classes、jar、测试报告 | 历史产物未复制；正式根重新构建/测试，S1结果见报告 |
| `work/rag-eval/chroma/` | 六FAQ本地Chroma持久集合 | 存在；可重建，不能代替政策源文档 |
| `work/tooling/` | 下载/解包的Python Framework等本机运行时 | 本地环境资产；脚本有兼容路径，移机需重装 |
| `work/python-runtime/` | 早期运行时辅助目录 | 本地环境资产，未作为独立业务模块 |
| `work/cache/` | Maven等下载缓存 | 可再生成，不交付整套缓存 |
| `work/tmp/` | 本机测试临时文件 | 可再生成；不当业务数据 |
| `**/__pycache__/`、`*.egg-info/` | Python编译/安装元数据 | 生成物，不作为源文件逐条盘点 |
| `.DS_Store` | macOS目录元数据 | 无业务意义 |

MySQL原数据保存在Docker管理的既有Compose卷中，逻辑卷名为 `after_sales_mysql_data`。正式根本地配置固定 `COMPOSE_PROJECT_NAME=java-python-langgraph-agent`，复用原容器 `java-python-langgraph-agent-mysql-1`，避免目录改名造成项目/卷漂移。S1不删除或重置原卷；测试使用同容器中的独立库 `after_sales_s1_verify`。数据库备份、原库前后计数与验证证据见下节及S1_REPORT。

### 2.1 正式根目录本地资产（S1环境与后续核对）

以下是本地生成物，不计入第1节的可维护文件；环境/验证目录已被忽略，IDE配置另行注明。私密配置和备份只供本机使用，不应复制到公开交付物。列入本表本身不代表某项安装或测试成功。

| 路径/对象 | 用途 | 状态与处理 |
|---|---|---|
| `work/s1/source-baseline.json` | 原103文件的源/目标路径及初始SHA-256 | 已生成；支持迁入一致性核对，后续文档更新不覆盖原始基线 |
| `work/s1/private/mysql-before.sql` | S1开始前原数据库逻辑备份 | 本地私密备份；文件权限600、父目录700，不读取内容到公开报告 |
| `work/s1/original-database-before.json`、原库结束后计数文件 | 原数据库各表前后计数 | 前置基线已采集；结束后核对状态见S1_REPORT，不把验证库新增行混入原库 |
| `after_sales_s1_verify`（MySQL库） | 同一既有MySQL容器中的S1独立验证库 | 主任务负责创建、迁移和校验；不是新增数据产品或变更技术选型 |
| `.env.mysql` | 复制原本地演示连接配置并固定Compose项目名 | 已忽略；保留原库/卷身份，不公开实际密钥 |
| `.env.mysql.s1` | 同容器独立JDBC验证库的本地配置 | 已忽略；本地使用，不计入源码或公开报告 |
| `work/s1/prepare_local_database.py`、`work/s1/run-java-verification.sh` | S1本地数据库准备与既有Java测试执行辅助 | 临时验收资产；正式入口仍为scripts/下原脚本 |
| `work/s1/verify_cross_service.py` | 标准库HTTP/SSE跨服务验收脚本 | 两模式各8项通过；结果见对应JSON和S1_REPORT |
| `work/s1/CROSS_SERVICE_CHECKS.md`、`work/s1/verify_restart.py` | 脚本前提、8项场景、重启恢复及独立数据库对账预期 | 本地验收说明，不替代当前需求/决策文档 |
| `work/s1/cross-service-*.json` | 跨服务断言结果与合成线程/业务ID | 运行后生成；仅白名单摘要，不保存原始SSE/预检token |
| `work/s1/python-install-audit.md`、`work/s1/python-runtime.json`、`work/s1/verify-python-runtime.py` | Python运行时、依赖重建核对与辅助脚本 | 本地环境核对资产；具体结果见S1_REPORT |
| `work/s1/*.log`及其他验证摘要 | 本轮安装、构建、测试与服务日志 | 本地生成物，发布前按内容筛选；存在日志不等于测试通过 |
| `work/tooling/python-3.13.16/` | 新根本机Python3.13.16运行时 | S1新建本地运行时；不作为可移植源码依赖 |
| `work/tooling/node-v24.19.0-*`及解包运行时 | 锁定Node24.19.0下载、校验及本地安装 | S1下载、官方摘要校验及安装完成；不升级锁定版本 |
| `agent/.venv/` | 正式根应用Python依赖环境 | 按现有锁重建；没有复制旧venv，不将工作区运行时当发布方案 |
| `web/node_modules/`、`web/dist/`、`java-business-api/target/`、`work/cache/` | 正式根依赖、构建与测试生成物 | 按锁安装/重新生成；S1各项验收状态见S1_REPORT |
| `java-business-api/.idea/` | 本机IDE工程/工作区元数据 | 本机IDE元数据保留，Git忽略；不计入可维护源码 |

### 2.2 S2隔离验证资产

- `.env.mysql.s2`、`after_sales_s2_verify`：同一既有容器中的独立测试配置/库，默认.env.mysql仍为原演示库。
- `work/s2/checkpoints-{memory,mysql}.sqlite*`、`*.pre-s2.bak`、`chroma-*`：隔离会话、备份及检索目录；不提交或公开原始状态。
- `work/s2/python-tests.log`、`web-tests.log`、`web-build.log`、`java-{business,smoke}.log`：实际测试日志。
- `work/s2/cross-service-*.json`、`final-restart-*.json`、`browser-acceptance.json`、`database-audit.json`：仅白名单的合成验收摘要；结果与局限见S2_REPORT。
- `work/s2/`辅助脚本及文档核对记录：本机验收资产，不作为跨机器运行前提。旧S1证据与原数据库备份保留。

### 2.3 S3隔离验证资产

- `.env.mysql.s3`、`after_sales_s3_verify`：沿用既有容器/数据卷中的S3独立测试配置和数据库；配置被忽略，默认`.env.mysql`仍是需保留的原演示库。V5在独立库追加，不自动迁移原演示库。
- `work/s3/`下SQLite、备份、受管Chroma及隔离重建目录：均为本轮本地验收状态，含会话或派生索引，不提交Git；不替代MySQL权威正文，不扫描旧来源或S1/S2数据。
- `work/s3/python-tests.log`、`java-tests.log`、`java-faq-tests.log`、`web-tests.log`、`web-build.log`：本轮实际测试/构建输出；分层通过数及覆盖边界见S3_REPORT，不与S1/S2次数相加冒充新结果。
- `work/s3/cross-service.json`：7项Java/MySQL/Python/Chroma跨服务白名单摘要；Fake文档/查询向量及证据适配器，不能作为真实Qwen或计费日志完整性证明。
- `work/s3/original-database-before.json`及本轮后续对账摘要：原演示库保护证据；仅按S3_REPORT实际前后核对结果报告，不因文件存在宣称数据未变。
- `work/s3/`服务日志、浏览器/重启摘要和辅助脚本：保持本地，浏览器及进程重启只列实际完成场景；不公开原始SSE、用户正文、凭据或数据库。

## 3. 本地实验脚本与结果

work被忽略；保留它用于追溯，不把临时脚本当正式入口。以下为旧来源目录已有实验，未整体复制到正式根；S1本地资产看第2.1节。

| 路径 | 用途 | 状态 |
|---|---|---|
| `work/rag-eval/evaluate_chroma.py` | 最小召回试验 | 历史实验 |
| `work/rag-eval/evaluate_gate_v1.py` | 50题检索/距离评测 | 历史实验 |
| `work/rag-eval/evaluate_evidence_gate_qwen.py` | 早期Qwen核验实验 | 历史实验 |
| `work/rag-eval/evaluate_evidence_v2.py` | 兼容旧命令路径 | 薄包装，正式源码在scripts/evaluate_evidence_v2.py |
| `work/rag-eval/results_gate_v1.json` | 50题固定候选和召回结果 | 相同基线已复制到outputs/FAQ-RAG检索基线-v1.json |
| `work/rag-eval/results_evidence_qwen_v1.json` | 72%原始核验结果 | 历史原始记录 |
| `work/rag-eval/results_evidence_qwen_v2_labels.json` | 按v2标签离线重算 | 历史记录，不是新模型调用 |
| `work/rag-eval/results_evidence_qwen_v2_calibration_prompt1.json` | 第一轮提示词校准结果 | 历史记录 |
| `work/rag-eval/results_evidence_qwen_v2_calibration_prompt2.json` | 第二轮提示词校准结果 | 历史记录 |
| `work/rag-eval/results_evidence_qwen_v2_calibration.json` | 最终校准结果 | 历史92%证据分类结果，后续命令可能覆盖同路径 |
| `work/rag-eval/results_evidence_qwen_holdout_v1.json` | 20题评估结果 | 历史85%结果，旧保留题已用过；后续命令可能覆盖 |

这些结果未重新运行，也没有为了交接修改标签、指标或提示词。正式归档需保存运行时间和指纹，不能把未来覆盖后的结果冒充历史原始数据。

## 4. 本地HTTP/SSE验证痕迹

以下为旧来源目录的历史手工验证痕迹，仅按文件名和既有讨论归类，未复制原始流到正式根交付文档。S1跨服务结果采用新生成的白名单JSON摘要，不能把旧痕迹作为S1通过证据。

| 路径 | 用途/阶段 | 状态 |
|---|---|---|
| `work/confirm-start.sse` | 早期退款确认前事件 | 历史痕迹 |
| `work/confirm-resume.sse` | 早期确认后事件 | 历史痕迹 |
| `work/cancel-start.sse` | 早期取消前事件 | 历史痕迹 |
| `work/cancel-resume.sse` | 早期取消后事件 | 历史痕迹 |
| `work/final-start.sse` | 纵向闭环开始 | 历史痕迹 |
| `work/final-resume.sse` | 纵向闭环恢复 | 历史痕迹 |
| `work/gate-start.sse` | 守卫接入时开始 | 历史痕迹 |
| `work/gate-cancel.sse` | 守卫接入时取消 | 历史痕迹 |
| `work/gate-final-start.sse` | 守卫收尾验证 | 历史痕迹 |
| `work/gate-final-cancel.sse` | 守卫收尾取消 | 历史痕迹 |
| `work/gate-verified-start.sse` | 守卫核对开始 | 历史痕迹 |
| `work/gate-verified-cancel.sse` | 守卫核对取消 | 历史痕迹 |
| `work/multiturn-second.sse` | 多轮第二次请求 | 历史痕迹 |
| `work/multiturn-verified-second.sse` | 多轮事实刷新核对 | 历史痕迹 |
| `work/multiturn-final.sse` | 多轮收尾 | 历史痕迹 |
| `work/pending-chat.response` | 有待确认任务时再次聊天的响应 | 历史痕迹 |
| `work/unapproved-submit.response` | 缺有效确认凭据的提交响应 | 历史痕迹 |
| `work/agent.log` | 本地Python日志 | 可变运行日志，可能有用户文本 |
| `work/java.log` | 本地Java日志 | 可变运行日志 |
| `work/web.log` | 本地Vite日志 | 可变运行日志 |

## 5. 已有测试报告与验证证据

下表保留旧来源目录中的历史证据，不能冒充正式根新复测。S1、S2、S3的实际通过/失败/跳过数分别见[S1_REPORT](S1_REPORT.md)、[S2_REPORT](S2_REPORT.md)、[S3_REPORT](S3_REPORT.md)；计划验收矩阵本身不是运行结果。

| 路径/来源 | 能证明的既有结果 | 不能据此宣称 |
|---|---|---|
| `java-business-api/target/surefire-reports/edu.demo.aftersales.persistence.business.MysqlBusinessIntegrationTest.txt` | 3 tests、0 failure/error/skip | 全部售后场景通过或生产并发能力完成 |
| `java-business-api/target/surefire-reports/TEST-edu.demo.aftersales.persistence.business.MysqlBusinessIntegrationTest.xml` | 同次JUnit机器可读报告 | 独立一轮新测试 |
| `java-business-api/target/surefire-reports/edu.demo.aftersales.persistence.smoke.PersistenceSmokeIntegrationTest.txt` | 1 test、0 failure/error/skip | PERSISTENCE-SMOKE-1等于完整业务资格规则 |
| `java-business-api/target/surefire-reports/TEST-edu.demo.aftersales.persistence.smoke.PersistenceSmokeIntegrationTest.xml` | 同次JUnit机器可读报告 | 全量业务表新环境全部兼容 |
| `java-business-api/target/surefire-reports/2026-10-28T00-21-50_502-jvmRun1.dumpstream` | 早期测试环境问题输出 | 不是最终成功报告，也非业务数据 |
| Python unittest终端记录与讨论第26轮 | 两项图回归通过 | 历史记录不是正式根S1结果 |
| 讨论第26轮Mock联调/合成日志记录 | 订单/物流、建单、退款HITL，合成expected/delivered/DB=1 | 当前真实Qwen全链路日志已验证 |

## 6. 当前缺失的交付物（不是本次自动创建的需求）

FAQ新增/查看/删除页面、MySQL权威源、管理API、持久同步恢复、引用和删除门控已按用户确认的[S3_PLAN](S3_PLAN.md)增量实现，当前覆盖及未完成验收见[S3_REPORT](S3_REPORT.md)。仍缺真实Qwen规划、真实RAG全链路和真实模型日志完整对账的新证据，以及整系统指标报告；Fake/真实存储闭环不等于模型效果或毕业指标验收。

C22—C24 范围已在 S2 实现，实际验证见 S2_REPORT。C46 已将基础用户管理、坐席管理及跨用户对话记录查看列为 [毕业交付差距](PROJECT_BRIEF.md#毕业交付差距清单)。工单流转已验收，实时会话接管留作扩展。完整部署、CI 和跨会话长期记忆另按 U07/U08/U11 跟踪。

## 7. 工作区之外的原始引用

| 实际路径 | 用途 | 状态 |
|---|---|---|
| `/Users/flnyxx/Docs/学校的文件/2026.09/毕设相关/毕业设计选题(定稿)【软件1234 202311701418 林幸辉】.docx` | 开题背景/研究内容/三项效果目标 | 本轮重新抽取文本核对；未复制或修改 |
| `/Users/flnyxx/Docs/学校的文件/2026.09/毕设相关/附件6：毕业设计选题答辩【软件1234 202311701418 林幸辉】-20261007.docx` | 原始角色/模块/候选技术范围 | 同上；候选不自动成为当前方案 |
| `/Users/flnyxx/projects/python/trip-planner-agent/.env` | 用户曾授权的百炼Key本地来源 | 本轮不读取值；评测脚本保留兼容读取路径 |

## 8. 原始交接及S1变更范围

原始S0交接新增：第1节列出的AGENTS、PLANS及docs下四份交接文件，形成103文件交接基线。

原始S0完善：README；outputs中的讨论记录、数据库文档、Agent路由契约、聊天事件映射、v1原始评测集状态标识、已使用保留集状态标识。原文档链接/文件覆盖/摘要核对结果保留在讨论记录第27轮。

S1已完成授权范围：103文件初始一致迁入正式根，保留旧目录与原数据；重建锁定环境；使用独立验证数据库复现内存/MySQL闭环并运行已有验证；同步正式根路径、执行状态和验收证据。S1结束时新增 `docs/S1_REPORT.md` 后为104项；第2.1节环境/备份/验收资产另行归类。实际通过项与未覆盖范围以该报告为准。

S1修改正式启动/验证脚本、README、忽略规则及交接文档，以支持新根环境、运行时/端口/就绪检查和独立数据库配置。业务Java/Python/Vue源码、SQL迁移、锁文件、正式测试源码和数据集样本行未作开发修改。环境生成物和本地私密配置不属于源码迁入数量；真实模型/Embedding付费评测及U项定稿不包含在本次S1授权中。

S2规划时新增S2_PLAN形成105项；随后用户授权实施，S2结束时131项。实际实现、契约测试、两模式/浏览器结果及真实模型未验收边界见S2_REPORT；未运行付费调用。

2026-10-30用户认可U03推荐方向后新增S3_PLAN，当时132项；该次只整理计划，未创建业务实现或运行付费调用。随后用户明确回复“可以开始执行”，才按计划增量开发S3；两次授权与对应证据分开记载。

S3新增33项（含S3_REPORT），合计165项：Java源/迁移/测试18项，Python模块及验收文件8项，正式脚本2项，Vue模块/测试4项，报告1项。已有API/检索/主图/历史/记忆/界面、同步配置与交接文档按实现更新。V1—V4及依赖版本/锁文件保留；测试使用S3独立MySQL和临时/隔离Chroma，不改写旧实验。实际通过记录见S3_REPORT，本轮未运行真实Qwen/Embedding或付费索引重建。

2026-10-30按C30新增S2_S3_LIVE_ACCEPTANCE_PLAN后为166项；计划编制轮次只读核对并整理工程联调计划，当时没有修改业务代码、运行应用测试/服务、执行迁移或付费调用。S2/S3历史测试计数不冒充当前HEAD的新测试结果，配置与预算建议仍待用户确认。


C31在2026-10-31新增上述15项准备模块、测试与报告，当前181项。Python182项离线通过，Key/数据库/供应商/常驻服务均未实际调用。work/live-preparation中的未授权manifest、空凭据模板和离线日志被忽略；work/live-smoke只在草案登记，真实目录未创建。既有S1/S2/S3证据和依赖/迁移保留。

2026-11-04按代码3ea1640真实执行L1/L2；L2政策误触预检后停止，L3—L7未执行。新增LIVE_REPORT后184项维护文件；费用上界0.034175元、六条日志完整对账、新库申请/工单0，原库计数及迁移不变。真实SQLite/向量/白名单事件和L1截图只留本批私密work，不入Git；本批Java/Python/Vue已停止。

### C35退款预检门禁修复新增

| 路径 | 用途 | 状态 |
|---|---|---|
| [docs/L2_REFUND_GUARD_FIX_PLAN.md](../docs/L2_REFUND_GUARD_FIX_PLAN.md) | 修改计划、验收、实施结果和未覆盖边界 | 已实施，243项Python离线通过，真实未补验 |
| [agent/tests/test_refund_authorization.py](../agent/tests/test_refund_authorization.py) | 原始诉求/计划/执行/重规划权限和离线FAQ替身 | 新增测试，不调用供应商 |

该轮186项；原批次证据与费用保留，本轮未修改Java/Vue/SQL/锁文件或进行付费调用。


C36后当前187项。真实补验、失败及271项/真实checkpoint回放边界见LIVE_REPORT第6—8节；本轮仅Python/测试与基线文档变更，Java/Vue/SQL/锁文件未改。私密账本、截图和源/业务证据仍只留work。

C37最终仍187项维护文件；5项预算继承及8项确定性证据回归均追加既有测试文件，全Python284项通过。live_runtime现有纯证据门禁支持L7确定性工单checkpoint与真实规划日志绑定，私密新库/账本/截图/独立验证仍只留work。最终真实场景与原拒绝/停止边界见LIVE_REPORT第10节。

### C117 登录滑块验证码

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| `java-business-api/src/main/java/edu/demo/aftersales/config/LoginCaptchaConfiguration.java` | 条件装配 SLIDER、默认资源、local/redis 缓存与关闭 | Java 单测与真实生成通过 |
| `java-business-api/src/main/java/edu/demo/aftersales/service/portal/LoginCaptcha.java` | 生成/校验、一次性 ticket、登录前消费、fail-closed | 17 项 captcha Java 单测通过 |
| `java-business-api/src/main/java/edu/demo/aftersales/service/portal/CaptchaRedisCacheStore.java` | Lettuce + Jackson、GETDEL、PSETEX、PING | 真实 Redis 2 项通过 |
| `java-business-api/src/main/java/edu/demo/aftersales/controller/LoginCaptchaController.java` | 匿名 generate/check 端点与 WebFlux 调度 | WebFlux 2 项通过 |
| `java-business-api/src/test/java/edu/demo/aftersales/service/portal/LoginCaptchaTest.java` | ticket 一次性、失败码、关闭放行 | 5 项通过 |
| `java-business-api/src/test/java/edu/demo/aftersales/service/portal/LoginCaptchaGenerationTest.java` | 真实默认资源生成 SLIDER | 1 项通过 |
| `java-business-api/src/test/java/edu/demo/aftersales/service/portal/CaptchaRedisCacheStoreTest.java` | Redis 往返、GETDEL、计数、PING | 2 项真实 Redis 通过 |
| `java-business-api/src/test/java/edu/demo/aftersales/controller/LoginCaptchaControllerTest.java` | 路由/JSON/ticket 透传 | 2 项通过 |
| `java-business-api/src/test/java/edu/demo/aftersales/controller/PortalControllerLoginTest.java` | ticket 缺失时先拒绝登录 | 1 项通过 |
| `web/src/loginCaptcha.js` | 自托管 SDK 懒加载、滑块打开/关闭、ticket 提取 | 构建与纯函数测试通过 |
| `web/public/vendor/tianai/tac/**` | 官方 1.5.6 构建的 tac JS/CSS/图片 | SHA256 见 THIRD_PARTY_NOTICES |
| `web/tests/loginCaptcha.test.mjs` | ticket 解析边界 | 2 项通过 |
| `scripts/verify_captcha.py` | 独立 MySQL + 现有 Redis 的生成、ticket、重放与登录验证 | 真实运行通过 |
| `docs/CAPTCHA_REPORT.md` | 实施、证据和未覆盖边界 | 已记录 |
| `docs/THIRD_PARTY_NOTICES.md` | tianai Apache-2.0、资产哈希与字体提醒 | 已记录 |
