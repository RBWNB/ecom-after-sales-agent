# 项目交接：文件与完成状态清单

盘点及S3规划更新日期：2026-10-30。正式项目根目录：

`/Users/flnyxx/projects/hybird/ecom-after-sales-agent`

原型、讨论及历史运行产物保留在 `/Users/flnyxx/Documents/Codex/2026-10-15/java-python-langgraph-agent`，以下简称“旧来源目录”。S1将原始103个可维护文件迁入正式根目录，初始逐文件SHA-256与旧来源一致；摘要清单保存在本地 `work/s1/source-baseline.json`。旧目录及原数据库保留，后续在正式根目录增量开发。

第1节链接与未专门注明的源码路径均相对正式根目录；第2—5节中明确标记为历史的本地资产仍位于旧来源目录，不代表已整目录复制。依赖库、缓存和编译输出按目录归类，不作为业务实现逐一列出；私密配置和原始数据库备份不公开。

“已实现”只说明有相应原型源码；未标注S1的“验证通过”均指交接前记录。**S1环境重建与现状复现已完成，实际结果与证据统一见[S1_REPORT](S1_REPORT.md)。** S1未修改业务Java/Python/Vue源码、SQL迁移或锁文件，未运行付费模型/Embedding评测。所有未确认范围见[DECISIONS](DECISIONS.md)。已建立私有GitHub单仓库；S2实现/验证另见[S2_REPORT](S2_REPORT.md)，文件存在、提交与测试通过仍分别核对。

## 1. 可维护的项目文件

原始交接清单为103个文件；S1/S2增量及S3_PLAN新增后当前维护132个文件（含本报告索引、S2_REPORT及S3_PLAN）。排除SQLite、依赖/构建/缓存、私密配置和 `work/s1/` 本地验证资产；这些本地资产不计入源码文件数。

### 根目录与运行配置

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [.env.mysql.example](../.env.mysql.example) | MySQL本地配置示例（非实际私密配置） | 已存在；示例密码仅本地演示 |
| [.gitignore](../.gitignore) | 现有依赖、work、密钥和生成物排除规则 | 已存在；正式根已建立私有单仓库 |
| [.nvmrc](../.nvmrc) | Node24.19.0开发版本 | 已锁定 |
| [.python-version](../.python-version) | Python3.13.16开发版本 | 已锁定 |
| [AGENTS.md](../AGENTS.md) | Codex长期开发约束、阅读顺序和验证边界 | 已同步S3确认方向及待实施边界 |
| [PLANS.md](../PLANS.md) | S0—S7依赖计划、交付和验收 | S1已完成；S2实现/Mock验收落地；S3方向确认、计划待实施；真实模型未验收 |
| [README.md](../README.md) | 安装、运行、API、模式与文档导航 | 沿用既有入口；S1复现状态见S1_REPORT |
| [compose.mysql.yml](../compose.mysql.yml) | mysql:8.4.13、3307回环端口、健康检查和数据卷 | 本机容器已验证；只有MySQL服务 |

### 交接文档

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | 当前锁定栈、实际图/API/数据/线程模型 | 本轮整理；区分确认与实现 |
| [docs/DECISIONS.md](../docs/DECISIONS.md) | C/I/X/U/R决策与风险登记 | 本轮整理 |
| [docs/FILE_INVENTORY.md](../docs/FILE_INVENTORY.md) | 本文件：完整源文件及生成物目录清单 | 本轮整理 |
| [docs/PROJECT_BRIEF.md](../docs/PROJECT_BRIEF.md) | 项目目标、已确认MVP、材料差异与进度 | 本轮整理 |
| [docs/S1_REPORT.md](../docs/S1_REPORT.md) | S1迁移、锁定环境、数据保护、验证结果与边界 | S1新增；记录本轮实际通过项、诊断与未覆盖边界 |
| [docs/S2_PLAN.md](../docs/S2_PLAN.md) | U07/U08具体实施切片、状态/工具/历史/30天清理设计与验收矩阵 | 已按用户授权实施；结果见S2_REPORT |
| [docs/S3_PLAN.md](../docs/S3_PLAN.md) | C26—C28下FAQ权威源、同步恢复、删除及引用契约、实施切片和验收矩阵 | 仅计划，待用户确认实施；无新增业务实现或付费验收 |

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
| [outputs/模拟电商售后政策语料-草案.md](../outputs/模拟电商售后政策语料-草案.md) | demo-policy-v0.1，六条演示FAQ源 | 用户确认暂用；全部虚构，可后续替换 |
| [outputs/毕业设计-设计讨论与技术选型记录.md](../outputs/毕业设计-设计讨论与技术选型记录.md) | 全部讨论的历史来源与本轮交接记录 | 持续维护；旧轮次不是当前决策表 |
| [outputs/聊天界面原型与执行事件映射-v1.md](../outputs/聊天界面原型与执行事件映射-v1.md) | 界面/事件/通信边界和原型验证 | 已生成并补当前状态说明 |

### 正式运行/验证/评测脚本

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [scripts/evaluate_evidence_v2.py](../scripts/evaluate_evidence_v2.py) | 正式校准/旧保留集回归入口、日志预探测与排空对账 | 已实现；无日志/无服务提前退出已验证；新真实落库评测待跑 |
| [scripts/run-demo.sh](../scripts/run-demo.sh) | 启动Java/Python/Vite，日志到work | 已验证本机Mock启动；依赖本机环境 |
| [scripts/run-mysql-demo.sh](../scripts/run-mysql-demo.sh) | 启动MySQL并启用business-mysql/调用日志，再运行demo | 已实现；业务模式联调已有记录 |
| [scripts/verify-business-mysql.sh](../scripts/verify-business-mysql.sh) | 启动MySQL、设置环境并运行业务集成测试 | S2业务4项通过、0跳过 |
| [scripts/verify-mysql-persistence.sh](../scripts/verify-mysql-persistence.sh) | 独立smoke数据库连接/事务/幂等验证 | S2独立smoke1项通过、0跳过 |

### Python Agent

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [agent/.env.example](../agent/.env.example) | Mock/Qwen、百炼端点、Embedding与Chroma配置模板 | 已存在；不含实际API Key |
| [agent/pyproject.toml](../agent/pyproject.toml) | Python项目元数据和直接依赖固定版本 | 已锁定；uv配置为virtual/package=false |
| [agent/requirements.lock](../agent/requirements.lock) | Python直接/传递依赖版本清单 | 已存在；既有安装验证 |
| [agent/src/after_sales_agent/__init__.py](../agent/src/after_sales_agent/__init__.py) | Python包入口标记 | 已存在 |
| [agent/src/after_sales_agent/api.py](../agent/src/after_sales_agent/api.py) | FastAPI、生命周期、SSE、SQLite与HITL恢复 | S2生命周期/会话代理/归属与恢复已实现；仍为演示身份 |
| [agent/src/after_sales_agent/business_routing.py](../agent/src/after_sales_agent/business_routing.py) | 保守识别Java必检需求与当前明确人工授权 | 与模型TaskPlan共同受守卫控制；含糊诉求追问 |
| [agent/src/after_sales_agent/call_logging.py](../agent/src/after_sales_agent/call_logging.py) | CallTimer、有界队列、批量重试、排空/对账 | 原型已实现；合成跨服务投递通过 |
| [agent/src/after_sales_agent/evidence.py](../agent/src/after_sales_agent/evidence.py) | 证据schema、提示词、来源ID/精确引用校验 | 已实现；历史真实Qwen核验评测通过 |
| [agent/src/after_sales_agent/evidence_graph.py](../agent/src/after_sales_agent/evidence_graph.py) | 独立LangGraph证据核验子图与安全降级 | 已接主图；历史独立评测通过 |
| [agent/src/after_sales_agent/faq_index.py](../agent/src/after_sales_agent/faq_index.py) | 从演示Markdown生成向量并重建collection | 命令已实现；不是FAQ管理后台 |
| [agent/src/after_sales_agent/graph.py](../agent/src/after_sales_agent/graph.py) | 主图、工具守卫/执行、事件、退款HITL和工单摘要 | S2规划/守卫、私有凭据隔离、记忆与HITL回归通过；真实模型未验收 |
| [agent/src/after_sales_agent/models.py](../agent/src/after_sales_agent/models.py) | ModelAdapter、Qwen/Mock、结构化规划与注册工具投影 | 已接入；真实Qwen规划未验收 |
| [agent/src/after_sales_agent/rag.py](../agent/src/after_sales_agent/rag.py) | FAQRetriever、DashScope查询向量、Chroma Top-3 | 已接主图；当前真实UI链路待复测 |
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
| [java-business-api/src/main/java/edu/demo/aftersales/service/business/FailedBusinessAudit.java](../java-business-api/src/main/java/edu/demo/aftersales/service/business/FailedBusinessAudit.java) | 独立事务失败审计与安全错误码 | 原型已实现；业务集成路径验证 |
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
| [java-business-api/src/main/resources/application-business-mysql.yml](../java-business-api/src/main/resources/application-business-mysql.yml) | 启用Flyway和MyBatis映射 | 已在本机业务集成模式验证 |
| [java-business-api/src/main/resources/application-persistence-smoke.yml](../java-business-api/src/main/resources/application-persistence-smoke.yml) | 独立smoke profile配置 | 已在smoke集成验证 |
| [java-business-api/src/main/resources/application.yml](../java-business-api/src/main/resources/application.yml) | 本机端口、数据源、Flyway默认关闭、Agent地址 | 已存在；默认配置不是生产凭据方案 |
| [java-business-api/src/main/resources/db/migration/V1__create_persistence_smoke_schema.sql](../java-business-api/src/main/resources/db/migration/V1__create_persistence_smoke_schema.sql) | 客户/订单/预检/申请/审计五表 | 已迁移；业务模式也复用，勿按smoke名删除 |
| [java-business-api/src/main/resources/db/migration/V2__seed_demo_order.sql](../java-business-api/src/main/resources/db/migration/V2__seed_demo_order.sql) | 演示客户和订单种子 | 已迁移 |
| [java-business-api/src/main/resources/db/migration/V3__create_after_sales_business_tables.sql](../java-business-api/src/main/resources/db/migration/V3__create_after_sales_business_tables.sql) | 物流/工单/状态历史/AI日志四表 | 已迁移；含JSON、唯一键与turn索引 |
| [java-business-api/src/main/resources/db/migration/V4__seed_demo_logistics.sql](../java-business-api/src/main/resources/db/migration/V4__seed_demo_logistics.sql) | 迁移时相对UTC停滞五天的物流种子 | 已迁移；时间随运行日期老化 |
| [java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlBusinessIntegrationTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/business/MysqlBusinessIntegrationTest.java) | 规则/退款幂等及冲突、JSON/流转、并发工单、日志验证 | S2业务4项通过、0跳过；含跨订单同键冲突 |
| [java-business-api/src/test/java/edu/demo/aftersales/service/smoke/PersistenceSmokeIntegrationTest.java](../java-business-api/src/test/java/edu/demo/aftersales/service/smoke/PersistenceSmokeIntegrationTest.java) | 连接/线程/原子事务/回滚/幂等的独立验证 | S2独立smoke1项通过、0跳过 |
| [java-business-api/src/test/resources/mockito-extensions/org.mockito.plugins.MockMaker](../java-business-api/src/test/resources/mockito-extensions/org.mockito.plugins.MockMaker) | 测试MockMaker配置，规避本机attach限制 | 已配置；测试环境专用 |

### Vue前端

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [web/index.html](../web/index.html) | Vite HTML入口 | 原型已存在 |
| [web/package-lock.json](../web/package-lock.json) | npm依赖锁 | 已存在；既有生产构建通过 |
| [web/package.json](../web/package.json) | Vue/ElementPlus/Vite依赖、脚本和Node约束 | 已锁定 |
| [web/src/App.vue](../web/src/App.vue) | 聊天、SSE、历史、来源、HITL、时间线、坐席工单 | S2历史与恢复已实现；FAQ维护页缺失 |
| [web/src/main.js](../web/src/main.js) | Vue入口、ElementPlus组件按需注册 | 原型已实现 |
| [web/src/style.css](../web/src/style.css) | 聊天/工单/来源卡/时间线与响应式样式 | 已有浏览器与构建验证；窄屏收起按钮未实现 |
| [web/vite.config.js](../web/vite.config.js) | Vue插件及/api到Java8080代理 | 已实现开发配置 |

### S2新增模块与验收资产

| 路径 | 用途 | 完成/验证状态 |
|---|---|---|
| [agent/src/after_sales_agent/conversations.py](../agent/src/after_sales_agent/conversations.py) | 命令互斥、版本归属、历史与启动恢复 | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/execution.py](../agent/src/after_sales_agent/execution.py) | deadline/调用预算、只读重试、出站留证/UNKNOWN | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/history_projection.py](../agent/src/after_sales_agent/history_projection.py) | 公开历史/事件/结果/审批白名单投影 | 已实现；对应验证见S2_REPORT |
| [agent/src/after_sales_agent/memory.py](../agent/src/after_sales_agent/memory.py) | 完整轮裁剪、限长历史摘要与模型脱敏预算 | 已实现；对应验证见S2_REPORT |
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
| [web/src/conversationTransport.js](../web/src/conversationTransport.js) | API/SSE传输、白名单、稳定ID与审批有效性 | 已实现；对应验证见S2_REPORT |
| [web/src/useConversations.js](../web/src/useConversations.js) | 会话目录/选择、分页、恢复、命令与流状态 | 已实现；对应验证见S2_REPORT |
| [web/tests/conversations.test.mjs](../web/tests/conversations.test.mjs) | 19项前端历史、隔离、流/审批恢复契约 | 已实现；对应验证见S2_REPORT |
| [docs/S2_REPORT.md](../docs/S2_REPORT.md) | S2实现、实际验证、仓库与未验收边界 | S2实际证据与限制 |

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

以下是本地生成物，不计入第1节的132项可维护文件；环境/验证目录已被忽略，IDE配置另行注明。私密配置和备份只供本机使用，不应复制到公开交付物。列入本表本身不代表某项安装或测试成功。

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

下表保留旧来源目录中的历史证据，不能冒充正式根S1复测。S1已完成新根验证，具体通过/失败/跳过数见[S1_REPORT](S1_REPORT.md)。S2实际结果见S2_REPORT；计划验收矩阵本身不是运行结果。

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

已确认但尚无对应实现：FAQ新增/查看/删除页面、权威源表、管理API及索引同步恢复。知识源、删除生效及同步方向已按C26—C28确认，具体契约和验收见[S3_PLAN](S3_PLAN.md)，计划仍待实施确认。整系统指标报告尚缺；S2工具注册、结构化规划/有限调整已有实现，真实模型效果仍未验收。

C22—C24范围已在S2实现，实际验证见S2_REPORT。用户/坐席账号及权限、跨用户历史后台/接管、完整Dockerfiles/Compose、CI和跨会话长期记忆仍未完全确定。未发现对应文件不等于取消材料要求，见U01/U07/U08/U11。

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

2026-10-30用户认可U03推荐方向后新增S3_PLAN，当前132项；同步本文件及导航/决策基线。本轮只整理计划，没有创建表、业务模块/API/页面，未运行服务、业务测试、迁移、清理、正式索引或付费调用。S2测试记录仍是对应阶段的历史证据。

