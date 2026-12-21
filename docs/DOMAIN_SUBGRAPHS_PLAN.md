# 顾客对话父子图与九项只读工具改造方案

> 后续 C125 已授权实施。当前状态见[实施报告](DOMAIN_SUBGRAPHS_REPORT.md)。以下保留原设计。

2026-12-21 · C124 确认方向，U18 待评审。本文仅做设计，所有新名称、接口、迁移、切换门槛均为建议。当前实现见[架构基线](ARCHITECTURE.md#顾客主图与子图边界2026-12-21)。

## 1. 旧版任务规划怎么退

建议停止给旧版加新能力，过渡期保留原图，最终删除在线旧规划入口。长期只维护一套自然语言理解和一套由代码编译的执行计划。父子图解决执行职责划分，模型识别质量需要独立验收。

| 当前职责 | 项目现状 | 目标处理 |
| --- | --- | --- |
| 理解用户 | [主图](../agent/src/after_sales_agent/graph/workflow.py)默认关闭统一入口，旧店铺分流、route_plan、propose_plan、确定性规划和 replan 仍有调用 | 旧图冻结。新图禁止靠关键词重选业务或在模型失败时再走旧规划 |
| 编译和执行 | [interpret](../agent/src/after_sales_agent/graph/interpret.py) 调用模型，交给 [compile_plan](../agent/src/after_sales_agent/tools/intent.py) 生成 [TaskPlan](../agent/src/after_sales_agent/tools/planning.py)，用 planner_adjustments=1 阻止旧重规划 | 保留依赖、条件、预算和守卫。新编译器输出带类型的步骤，先适配现有执行器。只读失败按错误码有限重试，不能重新解释授权 |
| 恢复和审计 | [会话恢复](../agent/src/after_sales_agent/memory/conversations.py) 区分旧、新意图，旧状态可能没有版本。待澄清、退款中断、未知结果依赖原状态 | 旧任务沿原路径完成。历史回执与日志只读，原操作键和恢复节点不变。保留旧格式读取能力 |

当前不能直接删旧图。[统一意图报告](UNIFIED_INTENT_REPORT.md)中普通 JSON 开发样例 12/30 符合，16 条结构不合格、2 条语义偏差。严格结构复验首条网络失败，尚无该模式的有效通过率。两条直接转人工样例已有查单和建单计划，无法据此还原截图那轮的开关、上下文或授权结果。上批停在 33/40 次，未授权继续派发。

## 2. 推荐拓扑

当前 FAQ 包装节点内部调用核验图，可选通用知识图直接挂载，店铺单轮问答另有节点。业务主干仍由 business_guard 与 tools 循环处理。建议把顾客主图改成一个父图和五个按业务组织的编译子图，不引入五个独立规划模型。

```mermaid
flowchart TD
  A[服务端读取任务版本] -->|新自然语言轮次| B[memory → interpret]
  B --> C[结构校验 → 授权 → 编译依赖]
  C -->|信息不足| Q[保存澄清问题并结束本轮]
  C --> D{调度就绪步骤}
  D --> O[订单物流与商品]
  D --> K[知识检索与证据核验]
  D --> R[退款]
  D --> T[工单与人工接待]
  D --> L[改址]
  D --> H[跨域售后历史只读节点]
  O & K & R & T & L & H --> M[父图按步骤归并结果]
  M -->|仍有就绪步骤| D
  M -->|预检通过且申请待确认| P[父图 approval 中断]
  A -->|确认恢复或坐席退款表单| P
  P -->|确认或取消| X[退款受控提交或取消]
  X --> M
  M -->|结束或部分完成| F[统一回复与可见事件]
```

- **父图**持有任务、澄清、授权范围、预算、依赖和最终答复。自然语言每轮只规划一次，检索核验或生成回答的模型调用单独计量。一般闲聊和澄清可直接结束。人工表单须先校验已有草稿，恢复按原 checkpoint 使用 Command(resume=...)，两者都不走语义规划。
- **子图**按明确输入输出 schema 注册。订单图负责核对目标再取快照、轨迹或商品。知识图按店铺和来源选检索器，沿用 FAQ 删除复核、引用和证据分级。退款图区分资格、进度、原回执和申请。工单图区分查询、复用事项、建单和接待。改址图只读资格与审核。跨域历史用一个 Java 聚合查询，避免逐图扇出。
- **调用契约**建议父图发送 goal_id、step_id、动作、目标引用、已核验事实引用与剩余预算。身份、店铺、会话、操作键由服务端注入。子图只回传 step_id、结果码、顾客可见事实、来源与时间、缺失信息或私有待确认引用。禁止覆盖父图消息、身份和授权。外部文本仅作数据。输出前再校验可见范围。
- **执行与恢复**首版串行，每次调度一个就绪步骤。父图持久化步骤状态，子图每次调用隔离局部状态。相同 step_id 重入只合并一次。初期 approval、submit_refund、cancel_refund 留在父图，退款子图先做查询和预检。待重启恢复及故障注入通过后，可将确认后的执行移入退款子图，保留单一确认点。不能在中断前后重复创建预检、工单或申请。

## 3. 九项工具及 Java 数据契约

在[注册表](../agent/src/after_sales_agent/tools/tool_registry.py)保留 query_order、query_logistics、refund_preview、create_ticket 和内部 submit_refund、cancel_refund、ticket_context。新增九项 READ，合计 16 项逻辑能力。模型只给 Goal，工具名由编译器选取。以下路径均为拟议 Java 内部只读接口后缀，可复用现有服务与一次读取的结果，无需九套独立 Controller。

| 梯队与工具 | 建议目标和接口后缀 | Java 实现及返回边界 |
| --- | --- | --- |
| 一 · query_refund_status | refund/status · refunds/status | 复用 RefundReviews.customerList、publicHistory 的可见条件。按本人、本单、会话及已有 LEGACY 例外查 refund_application.review_status，分开返回申请状态、审核状态、版本、顾客提示和 Java 金额。待审、待补充、批准、驳回分别呈现，空审核状态不推断。批准不表示真实到账 |
| 一 · query_ticket_status | ticket/status · tickets/status | 复用 MysqlTicketService、TicketPayloads 的事项筛选，补本单和已解决事项查询。由 ticket_main、ticket_status_history 返回编号、状态、公开进展和时间。ticket_context 继续私有，不泄露坐席备注 |
| 一 · query_address_change_status | address/status · addresses/requests | 从 DeliveryAddresses.customer 的只读逻辑提取 order_address_request 投影，返回本会话申请、审核状态、时间和可公开原因。不能调用会写展示记录的 showShipment |
| 一 · query_logistics_history | logistics/history · logistics/events | 最新快照与真实事件分开返回，含时间、状态、摘要、覆盖范围和游标。沿用 query_logistics 回答当前进度，事件表方案见下文 |
| 二 · query_order_items | order/items · orders/items | 复用 query_order 可用字段，读取 order_main 的 item_name、variant、quantity、paid_amount。CustomerCart 当前按购物车行拆单，单笔按实际快照返回，不拼成整车 |
| 二 · query_product_info | product/info · products/detail | 由订单 product_id 或已验证店铺选项限定 shop_product，返回当前可见名称、规格、价格和上架信息。缺映射不按名称猜，不覆盖成交快照。说明书类问题仍走知识图 |
| 二 · query_handoff_status | handoff/status · handoffs/current | 复用 LiveHandoffs.current，只报告 WAITING、ACTIVE 或当前无活动接待。不推断历史结束、队列名次或等待时长。排队和接待期间沿用 Java 页面状态入口，保持现有消息路由 |
| 二 · check_address_change_eligibility | address/eligibility · addresses/eligibility | 与 DeliveryAddresses.apply 共用 Java 资格判断，核对订单阶段、待审申请，有目标站点时校验合法性和是否相同。返回限制原因和下一步，不提交，实际申请重新校验 |
| 二 · query_after_sales_history | after_sales/history · after-sales/history | Java 按本人、本单和授权会话合并退款、工单、接待、改址可公开事件。按 UTC 时间、类型和事件 ID 稳定分页，说明覆盖范围和缺失来源。禁止返回聊天全文或将当前状态伪装成历史事件 |

**物流数据缺口。** order_logistics 只保留最新事件，order_shipment_card 记录卡片展示。建议在登录演示库追加下一号 Flyway 迁移（实施时核对版本），新增 order_logistics_event，含事件 ID、订单 ID、UTC 事件时间、状态、摘要和唯一来源操作键，建立订单时间索引。CustomerCart 建单、SimulatedShipping 定时推进及手动停滞、恢复、收货均在更新快照的同一事务追加，重复操作不重复记。旧单只显示可核实快照和启用后事件，明确历史不完整。若暂缓建表，工具只返回快照和覆盖限制。退款 72 小时仍由 Java 按最后事件判定。

**权限与降级。** Java 由可信上下文校验本人、订单、店铺和会话，模型不能指定身份。未授权与不可见统一对外隐藏，合法空结果、未支持、暂时失败和历史不完整分开表达。多候选只给脱敏选项和服务端绑定引用。登录模式按实际数据开放，固定演示、Mock、旧库只启用有数据契约的能力。保留 storefront_chat、order_lookup_only、storefront_resume 限制，不因新增工具扩大授权。Python 仅经 HTTP 调 Java，所有查询禁止建单、排队、改址、推进物流或消费预检。

## 4. 规划、状态和交互调整

1. 在 tools/intent.py 与模型结构定义同步扩展 kind/detail，按上表白名单校验组合。沿用 act、relation、condition 和原文证据。查询不得编译出写步骤，引用、否定、含糊表达不授权。模型输出非法时安全结束或澄清，不调用旧规划兜底。
2. 在 graph/state.py、graph/operations.py、tools/execution.py 将本轮按工具名取结果的逻辑改为按步骤取结果。同轮同身份、目标、参数和可见范围一致才共享只读事实，写后失效。保留写操作原幂等键，禁止用新 step_id 绕过幂等。UNKNOWN 冻结原操作并阻止依赖写入，不自动重放。
3. 首版沿用最多四目标、六计划步骤及执行器硬限。展开依赖后先检查预算，超限先让用户选优先项，不截断或先写后问。只读最多两次尝试，写入不自动重试。独立查询可部分成功，依赖失败不得编造结论。
4. 在 web/src/customer/agentTrace.js 和 web/src/conversationTransport.js 补工具标签、事件过滤和旧事件兼容。展示实际查询、业务结果和下一步。内部引用、模型推理和原始工具数据不透出。AI 调用日志只记实际适配器请求，单独统计工具及端到端耗时。

| 用户输入 | 验收行为 |
| --- | --- |
| 取消等待后说“我想要转人工” | 当前轮识别 handoff/request，核验订单、事项和活动接待，沿用受控建单或复用路径。已有有效目标时不泛问订单问题，缺目标只问缺项 |
| “人工排到了吗”“上次投诉处理完了吗” | 分别查接待状态、工单状态，零新增工单和排队 |
| “退款到哪了”“给我上次的申请回执” | 前者查最新 Java 审核，后者读原回执，明确时间和用途 |
| “查退款，如果被拒就转人工” | 现有条件仅支持 always、lookup_failed。可先查并解释条件限制，拒绝把条件改成无条件建单，询问是否现在转接 |
| “我要退款并投诉” | 复用同轮订单核验，保留两项目标。投诉独立校验明确授权，退款仅在预检通过后展示草稿。取消退款不撤销已授权投诉，恢复不重复建单 |
| “当时买了什么，现在多少钱” | 分别展示成交快照和当前在售资料，商品不可见时保留已核验订单事实 |

## 5. 实施顺序与退出条件

| 阶段 | 修改范围 | 建议验收门槛 |
| --- | --- | --- |
| P0 固定兼容边界 | 在 api、会话目录和图工厂增加服务端 graph_version，独立于 intent_version 和状态 schema。新图开关默认关，首次执行前固定版本，缺字段走原图 | 保存旧版及统一入口的澄清、待确认、UNKNOWN 样例。重启、切换开关后仍回原图，错误版本拒绝恢复 |
| P1 跑通只读闭环 | 父图、编译器、共享执行器、退款查询子图、query_refund_status、Java 投影和前端轨迹 | 从顾客问句到最新审核状态全链路通过，覆盖补充后版本变化、历史空值、多申请、越权和超时，业务表零写入 |
| P2 完成第一梯队 | 工单、改址、订单物流子图接入另三项查询，单独验收事件表迁移 | 新旧订单轨迹分界正确，事件与快照同事务回滚，重复推进无重复事件。工单查询与接待互不触发 |
| P3 完成第二梯队 | 五项查询，知识子图收口，补跨域依赖、分页、能力矩阵及 UI | 九项各有成功、空、越权、不可用用例。混合查询不串单、无重复规划。FAQ 删除复核、店铺隔离和历史分页通过 |
| P4 迁移写流程并退旧 | 先工单和接待，再退款预检、确认、取消及坐席表单。隔离环境验收后逐步切新任务 | 重启恢复、重复确认、幂等冲突、未知结果、混合意图和回滚通过。任何越权写、重复写或丢失待办均阻断切换 |

**验证分层。** 先跑 Python 编译与真实组图的离线测试、Java 独立 MySQL 集成、Vue 事件测试和构建，再用独立 SQLite 做跨进程恢复。建议真实语义验收另批授权后使用冻结回归集和独立口语集，分别记录结构有效率、目标和动作匹配率、误授权数、调用次数与费用。建议独立集结构有效率至少 99%、目标和动作完全匹配至少 95%，安全反例零误写，逐类列分母和失败样例。指标待确认，Mock 不计为模型验收。

**回滚和删除。** 新图故障只切回新任务入口。旧图和新图分别恢复自己的待办，保留节点名、checkpoint 命名空间和原操作记录，禁止跨图复制状态或双跑写操作。停旧前盘点所有可续接任务、在途请求、待确认和未知结果，不能以闲置天数代替清零。旧任务未清零时保留隔离恢复入口。清零且回滚窗口结束后，核查 evaluation、Mock、模型提示、测试与 Vue 历史事件对旧规划的依赖，移除在线旧路由与二次规划，保留历史可读性、冻结证据和必要的离线回归适配。

待评审重点为五个子图的边界、物流事件表和历史公开范围、切换指标与旧图退出条件。本轮没有实施、迁移或付费验证。
