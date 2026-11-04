# S2/S3真实联调：无付费准备记录

日期：2026-10-31。承接[真实联调计划](S2_S3_LIVE_ACCEPTANCE_PLAN.md)第四节。用户在明确“先完成无付费准备，配置/预算确认后才真实调用”后回复“进行吧”，本轮据此实施，见C31。**本报告记录准备工具与离线验证，不是七个真实场景的验收结果，也不是付费授权。**

2026-11-04后续确认：C32已批准七场景及独立库受控写入，C33已指定总费用上限10元，C34进一步提供dashscope.aliyuncs.com及agent/.env目标Key来源。第1—4节保留C31交付证据，新增费用门禁见第5节；当前执行条件以[联调计划第9节](S2_S3_LIVE_ACCEPTANCE_PLAN.md#9-执行授权与当前开跑门禁)为准，真实结果另行记录，不代表金额软停止已被接受。

随后的真实批次已执行并按L2失败停止；实际结果见[真实联调报告](S2_S3_LIVE_REPORT.md)。本报告中的182/235项始终为相应轮次的离线证据，不冒充真实场景全部通过。

## 1. 已实现的准备

| 准备项 | 实现及边界 |
|---|---|
| 持久预算 | 独立SQLite预算账本，出站前原子领取适配器/HTTP尝试额度；32次Qwen、4次文档/7次查询Embedding及场景子额度为计划工程默认。SDK一次重试单独扣HTTP额度；预约未进入适配器单列，错误/取消不退额度，重启不清零 |
| 分段恢复 | 旧进程先对账/导出/封存，新段才可继续；未封存的已派发段拒绝重启继续。L4跨段汇总使用旧段保存证据，新sink只核对本段UUID，不拿新0计数核对旧累计 |
| 同进程日志 | 观察真实app持有的同一sink；独立派发账本预分配call_id，与实际CallTimer日志逐笔匹配；flush及逐turn入库计数不符、缺日志/丢弃或核对期间新增工作均停止。零调用子阶段不能冒充整个真实场景通过 |
| 索引关联 | 同一索引目标/进程段复用phase-turn UUID，新段使用新UUID；关联FAQ/hash/revision/操作摘要及call_id。批准hash首次绑定FAQ ID，不能复制第三条同正文记录消耗备用额度 |
| SDK与HTTP接线 | 验收入口注入真实Qwen异步SDK客户端与1536输出token上限；查询/文档Embedding使用独立受控transport，精确核对批准端点，每次重试出站前扣额。同步SDK路径拒绝出站；最终适配器异常持久停止后续派发 |
| 工作互斥 | 命令受理、等待Java/SQLite的会话job、权威读取和同步均算活动；对账期间关闭新命令受理，禁止旧任务串到下一场景。停止付费派发后仍允许原HITL取消，普通历史GET不受此控制 |
| L7本地故障 | 仅在L7精确POST物流只读路径注入两次503，计数跨重启保留；其他路径、退款/工单/FAQ/日志均不替换，不计入供应商付费额度 |
| 隔离与启动 | 准备器只生成未授权manifest及空凭据模板，不读取/source旧.env。真实路径、schema和集合独立登记；付费启动需单独开关及审批，冻结HEAD/锁摘要并要求工作区干净。常规服务默认不挂载验收runtime |

`live_launcher.py`提供Python受控入口和同进程stdin的begin/checkpoint/status/stop控制，不增加公开日志导出HTTP接口。Java/Vue沿用既有程序，真实阶段按显式独立配置启动；本轮没有启动这些服务、建真实验收库或执行V1—V5迁移。

checkpoint只证明调用/日志前提，返回的业务验收状态仍为`operator_review_required`。真实阶段还必须按计划独立核对Java业务、来源/删除与浏览器断言，不能仅凭日志相等判整个场景通过。

## 2. 实际离线验证

本轮使用空真实Key、临时SQLite、测试专用sink/Java计数替身及httpx.MockTransport。真实异步SDK和应用生命周期参与接线测试，但供应商响应由本地替身提供；这些测试元数据没有写入实际Java/MySQL，不代表真实Qwen/Embedding能力。

- Python完整回归：**182项通过，0失败**；包含原S3的100项及本轮预算、隔离、证据、SDK/应用/启动器、物流故障测试。日志在`work/live-preparation/verification/python-tests.log`。
- 验证了并发抢最后额度、重启不重置、SDK重试计数、只读故障精确隔离、缺日志停止、索引phase、跨段汇总、HITL取消受理及普通app入口兼容。
- 真实app的离线lifespan绑定同一sink，离线文件仅写self-test目录，未来真实RUN目录不被创建；`/health`明确标记offline-preparation。
- 启动器默认仅做manifest结构检查；无单独付费开关、无完整审批或工作树不干净时拒绝付费启动，且拒绝发生在Key加载/服务启动之前。
- Java、Vue、SQL和依赖锁没有本轮修改，因此未重复执行Java/前端测试；S3报告中的计数仍是历史记录，不叠加为本轮结果。
- 交付核对通过：181项维护文件与清单一致，356个本地链接有效，24个新增Python类型均有职责docstring；敏感路径/密钥模式检查无命中，锁文件及V1—V5未变。结果在`work/live-preparation/verification/final-audit.json`。

没有读取真实.env/Key、发起供应商请求、启动常驻服务、迁移或清理数据库、复用S3 Fake索引，也未执行七个真实场景或S6评测。临时测试目录会按测试生命周期清理，不涉及用户旧资产。

## 3. 准备工具用法

从项目根执行以下离线命令：

~~~bash
agent/.venv/bin/python scripts/prepare_live_acceptance.py
agent/.venv/bin/python scripts/prepare_live_acceptance.py --check /absolute/path/to/manifest.json
agent/.venv/bin/python scripts/run_live_acceptance.py --manifest /absolute/path/to/manifest.json
~~~

首条命令生成`work/live-preparation/<UUID>/manifest.json`及Java/Python空凭据模板，目录700、文件600；`work/live-smoke/<UUID>`只登记，不创建。实际检查时替换为生成的路径。生成草案不代表Java已连接正确schema、端口可用、Key/费率有效或付费门禁已获批准。

`run_live_acceptance.py`默认只检查；真实启动还要求`--serve`、独立的`--confirm-paid-requests`及完整执行manifest。准备器没有写入批准状态的选项，不自动加载其他项目Key。当前入口只接受未来明确批准的`environment:DASHSCOPE_API_KEY`来源；若用户选择本地文件来源，先确认并按需实现显式加载，不静默回退。

真实运行时，同进程stdin按冻结场景发送JSON命令，例如`{"command":"begin","scene":"L1"}`、`{"command":"checkpoint","scene":"L1"}`，`status`查看累计额度，`stop`正常收尾。无新工作时完成日志核对并保存；不能靠关闭浏览器中断后台调用。模板/账本/证据被Git忽略。

## 4. 进入真实阶段前仍需确认

1. 本批区域、账号、Key的批准加载方式与既定模型配置。
2. 七场景、两份源hash和独立库内的模拟写入/受控重启范围。
3. 场景/全程调用上限、1536输出上限及SDK一次重试。
4. 实际费率、可用额度及金额边界。10元仍是计划讨论值；启动器实现调用/尝试硬限，**没有实时人民币硬封顶**。选择金额软停止时须明确接受，供应商侧硬限另需实际核验，不能凭manifest文字宣称已生效。
5. 最终提交后重新生成/冻结执行manifest，并完成真实环境的无付费只读门禁核对；不能把开发中生成的脏工作树草案直接改成付费批准。

确认与授权齐备后才执行计划中的L1—L7，形成另一个真实验收报告。S4业务问题、其他U项与S6指标没有由本轮准备自动定稿。

## 5. C34后的费用门禁与凭据加载补齐

日期：2026-11-04。用户提供的dashscope.aliyuncs.com在[官方接入表](https://help.aliyun.com/zh/model-studio/base-url)归属北京，本批沿用该域名的Chat/原生Embedding端点；没有构造上海地址或切换模型。

`live_cost.py`冻结[模型容量](https://help.aliyun.cn/zh/model-studio/qwen-plus)、[最高阶梯费率](https://help.aliyun.com/zh/model-studio/model-pricing)及[单条Embedding规格](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api)：Qwen按输入100万、完整最大回答32768及非思考输入4.8/输出48元每百万Token，预留6.372864元；Embedding按8192输入、0.5元每百万Token预留0.004096元。保留实际1536输出限额，但金额预留不依赖它缩小容量。

- 每个供应商HTTP及SDK重试在同一SQLite事务中领取次数和整数微元预留，`已结算上界＋未结算预留＋下一次预留≤10元`才允许出站。费用配置/摘要不可更改，跨连接/重启累计；已发HTTP的旧无金额账本不能追补为零费用。
- 仅成功且有效usage以最高阶梯原价向上取整结算，忽略免费额度/优惠/缓存折扣；这是保守费用上界，不能冒充精确账单。失败、超时、取消、未知/畸形usage保留全额预留并停止新派发；SDK虽仍配置一次重试，遇计量不明后重试也会被挡住。
- 出站严格普通文本、非思考、单候选、非流式、仅本地function工具，禁止搜索/代码解释器/显式缓存等未纳入计费类别。Embedding仅一条、1024维、无instruct。模式、响应模型或usage越界停止，不按NULL=0处理。
- 锁定LangChain把max_tokens改写成max_completion_tokens；本批Qwen兼容层只将顶层整数1536转换回支持的max_tokens，双字段/其他值拒绝，转换后再完整校验并重算Content-Length。未升级依赖，也未修改普通入口参数。
- 付费manifest只接受10元及local_worst_case_reservation，精确费用策略和过去24小时的带时区费率核对记录；旧soft/provider_hard_limit字段不能放行。供应商规格/费率发生变化需重新核对，上界仅涵盖本批受控调用，不能限制同Key其他进程或追溯旧账单。
- 受控启动先核对非秘密条件，再仅解析项目agent/.env的DASHSCOPE_API_KEY并注入后端环境；拒绝重复/插值/多行/符号链接，不执行其他赋值或回退其他Key。默认prepare/check不读取Key。

本轮完整Python **235项离线回归通过**（4.636秒），包含预算并发/重启、SDK实序列化/费用结算、失败HTTP阻止重试、缺usage保留和仅目标Key加载等。供应商/Java仍为本地替身，未把替身能力写成真实模型效果；Java/Vue/SQL/锁文件无修改，未重复其应用测试。日志位于本批忽略准备目录的python-tests.log。真实调用及Java/MySQL日志对账须另行执行并报告；不足下次预留时可能在10元之前结束。
