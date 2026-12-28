# S4工程契约（C44实施基线）

> **适用范围**　以下为固定身份 V7 基线。登录模式下，待处理和已批准的全额退款均阻止重复申请。顾客补充资料产生新版本，驳回后须重新预检并确认。详见[统一审核契约](STAFF_REFUND_REVIEW_REPORT.md#数据与接口契约)与[模拟入账](ARCHITECTURE.md#模拟配送与退款入账v24)。

日期：2026-11-05。业务依据C38—C43，实施授权C44。字段/码名是工程实现，不冒充用户逐字段指定。实际结果见[S4报告](S4_REPORT.md)。

- Java时钟UTC；规则版本`STALLED-72H-2`。资格顺序为订单归属→待收货→正实付→物流事实完整→STALLED且最后事件非未来→时差>=72小时→无PENDING申请。稳定结果码：ELIGIBLE、ORDER_STATUS、UNPAID、FACTS_UNAVAILABLE、LOGISTICS_STATUS、STALLED_TOO_SHORT、ALREADY_HAS_PENDING；事实缺失是不可核验错误，不入不合格预检。
- `refund_preview`：ELIGIBLE唯一可转CANCELLED/EXPIRED/INVALIDATED/CONSUMED；其余均终态。先识别已成功操作重放，再核验预检归属及终态，ELIGIBLE先判断到期再判断取消/复验。有效期5分钟；缺旧版本/不兼容版本不按当前版提交。
- 合格才有原始提交token，数据库仅存哈希；INELIGIBLE无token/有效期，金额可空。快照包含schema_version、rule_version、UTC核验时间、订单状态/实付、物流状态/最后事件和判定码，确认另存复验快照。
- 取消接口`POST /internal/tools/refunds/cancel`：user_id/order_id/preview_token/idempotency_key/agent_thread_id；仅HITL专用节点，不进入模型工具目录。响应含ok、preview_status、cancelled、decision_code，已到期/已消费返回真实状态，不能称取消成功。
- 提交成功含`result_kind=created`；不同预检命中已有申请含`already_exists`，不消费该预检、不新建申请。同操作同内容重放原结果；同键异内容409。Java以领域结果提交终态/审计后，Controller映射确定拒绝HTTP，不在更新状态后抛错导致回滚。
- 退款应用PENDING订单生成列唯一，原preview唯一和操作键唯一继续保留。锁顺序预检→订单→物流；取消/到期仅锁预检。操作回执customer/操作类型/键唯一，保存请求摘要/安全结果，不存token。
- 工单操作响应`created/reused/follow_up`。事项标识由服务端持久管理，客户/会话/可核验订单绑定；相同订单不等于相同事项。只在明确续接且唯一候选时关联，否则追问，明确新事项独立建单。跨会话不自动合单。
- 工单JSON新写schema_version=2，旧v1继续读；原创建快照不改，补充记录按新操作键去重；已处理不回退，后续单关联前单。事项锁→工单锁；复用不新增状态历史。未知写入不自动查账/重放/解除。
- 内部工单上下文只读接口`POST /internal/tools/tickets/context`仅返回当前可信客户/会话的事项摘要/工单状态，不能返回其他身份数据。不是模型任意检索/复用全局工单的授权。
- QUERY_ORDER/QUERY_LOGISTICS每次工具查询各一条审计；PREVIEW_REFUND每次确定结论一条；CANCEL/EXPIRE/INVALIDATE首次转换各一条；SUBMIT_REFUND一条覆盖消费；ALREADY_EXISTS/REUSE分别独立审计。相同操作成功重放不重复审计；状态推进重复当前状态0条；普通历史GET/列表0条。技术失败安全摘要、独立失败审计，传输未知不能伪造Java已知失败。
- Web只调用Java；旧approval/version/操作键不变；新增字段只做白名单投影。过期/取消/失效/消费分别展示，不把valid=false都称为过期。纯政策引文/工单代码回执/原始诉求门禁继续生效。
- 测试必须明确全新S4库，拒绝demo/S1/S2/S3/live目标；独立SQLite/Fake索引，Key不加载，供应商请求0。旧迁移、种子、真实账本/日志不改。审计/事务、竞争、异常/恢复及旧v1分别验证，跳过不计通过。

### 个人中心扩展（V33）

保修卡显式提交产生独立的人工协助工单，保留 v2 上下文，按维修、换货区分进行中的事项，不排队接待。补充凭证只追加到指定的未结束工单或待处理退款，不推断新事项、不更改金额和原确认。顾客可在个人中心二次确认撤销本人待处理申请，审核状态与申请状态同事务改为 CANCELLED。撤销后重提须重新预检并确认。退回补充需要重新确认的场景继续沿用原 LangGraph 流程。
