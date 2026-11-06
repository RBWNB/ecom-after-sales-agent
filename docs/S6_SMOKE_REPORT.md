# S6 当前版本单场冒烟记录

2026-11-06。[范围和标准](S6_PLAN.md#1-当前版本真实-qwen-单场冒烟c49c50)依据 C49、C50。以下无付费工程演练与正式 S6 评测分开记录。

## 1. 无付费完整演练

- 独立运行 `a38033a6-be42-42bb-834d-5971f772fa3a`。实际 Chrome 156（1440×1050）、Vue→Java→Python、MySQL 8.4.13（V1–V7）、新 SQLite 和新 Chroma。固定的两个 v0.2 权威来源 READY。真实供应商适配器连接本进程的合成响应，未读取项目 Key 或发出供应商网络请求。
- 浏览器发送批准的原句。确认前核对订单、物流、¥199 只读草稿和投诉待办，MySQL 只有原 ELIGIBLE 预检、零退款和零工单。通过可见的确认按钮继续，原预检 CONSUMED，新增一笔模拟退款申请和一张投诉工单。刷新仅发 GET、两项回执哈希和业务/审计/调用快照一致。坐席对同一工单推进两次至 RESOLVED，状态历史与审计相符。
- 合成传输记录 5 条（规划和证据核验各 1、文档向量 2、查询向量 1），同进程日志排空后逐条与 MySQL、账本绑定，`expected=delivered=accepted=5`，无丢失、未交付或待处理。浏览器与工作流回执、最终 SQL 相符，运行段已封存。Python 318 项通过。
- 本地证据位于 `work/s6-smoke/<RUN_ID>/`，保留快照、双回执 SHA-256 和调用元数据；不提交原始运行产物或凭据。应用服务已停止，验证库和证据保留。

## 2. 复现入口

按项目锁定版本准备 Java、Node、Python 虚拟环境、本机 Docker 的 `mysql:8.4.13` 镜像及依赖；确认三个服务端口空闲。执行 `agent/.venv/bin/python scripts/run_s6_smoke.py offline`，出现 `ready` 后，另一终端执行 `node scripts/verify_s6_smoke_browser.cjs <RUN_DIR> --offline`。浏览器脚本可通过 `S6_PLAYWRIGHT_MODULE` 和 `S6_CHROMIUM_EXECUTABLE` 指定本机安装。浏览器通过后在启动器输入 `checkpoint`、`stop`，依次生成联合证据并停止应用。

真实模式只适用于已授权的单场及清洁提交：`agent/.venv/bin/python scripts/run_s6_smoke.py start --expected-sha <SHA> --rates-checked-at <UTC时间> --confirm-paid-s6-smoke`。费率按当天[快照规格及定价](https://help.aliyun.com/zh/model-studio/qwen-plus)、[向量规格](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api)和[北京计费表](https://help.aliyun.com/zh/model-studio/model-pricing)重新核对。入口先验证数据库和日志零基线，再持久领取本次一次性授权；任何失败均不得删除领取记录或另建 RUN 重试。浏览器默认由操作者点击确认，也可用 `--operator-stdin` 在确认前证据就绪后输入 `confirm`，由浏览器点击同一按钮。故障时保留首次结果并停止新派发。

## 3. C49/C50 真实首跑：Qwen 鉴权失败，未通过

运行 `a946b621-397e-436a-ab57-74df61073ea3`，冻结提交 `598bcaf`。2026-11-06 19:57:33（北京时间）完成[北京接入](https://help.aliyun.com/zh/model-studio/beijing-access-information)、固定快照规格和费率核对。仅使用项目批准的 Key 来源，新 MySQL 核对 V1–V7 与日志零基线后开跑。两个 `text-embedding-v4` 文档请求成功，合计 320 输入 Token，两个 Java 权威来源 READY。供应商未返回向量响应型号，按未知保留。

Chrome 在新会话发送固定原句。`route_plan` 对 `qwen-plus-2025-12-01` 的第一次 HTTP 请求记录为 `AUTH_FAILED`；账本以 `supplier_http_cost_unknown` 立即停止新派发。公开事件终态为 `WAITING_USER`，无 `approval_required`。浏览器验收在等待确认阶段失败，未点击确认，未进入刷新或坐席流转。现有证据不能区分具体 HTTP 状态及供应商鉴权原因；模型没有成功响应，不能把这次结果归为模型效果失败。可按[百炼错误码说明](https://help.aliyun.com/zh/model-studio/error-code)核对北京业务空间和当前 Key 对固定快照的访问权限。补验如有需要，应独立批准，保留本批全部消费、失败和停止记录。

停机后用合成 Key 和本地替身复核同一 Qwen SDK 请求。冻结端点、快照请求和 `Authorization` 请求头在参数转换后保持正确；复核未读取真实 Key、未新增供应商请求，也不能证明实际账号的模型权限。

| 核对项 | 真实首跑结果 |
|---|---|
| 出站和日志 | 3 次 HTTP：2 次文档向量成功、1 次 Qwen 失败；无查询向量、无 FAQ 核验、无重试。停机排空后 3 条日志与出站及独立 MySQL 按 `call_id`、类型、状态和轮次逐条核对一致，pending/dropped/undelivered 均为 0。日志对账通过不代表业务冒烟通过。 |
| 业务写入 | MySQL 预检、退款申请、工单、事项、状态历史及业务回执均为 0。两条 FAQ 和两条对应审计保留。 |
| 费用 | 成功文档请求费用上界 ¥0.000161；Qwen 用量未知，继续保留 ¥6.372864 整笔预留。账本占用上界合计 ¥6.373025，低于 ¥7.00 硬限，未把预留当实际账单。 |
| 时延 | 失败的 Qwen 适配器 272 ms，仅供诊断；未取得有效的端到端确认段或 HITL 等待样本，不计入正式 3 秒指标。 |

受控应用服务已停，运行段已封存，首次场景 `OPEN` 和持久 halt 保留。证据仅在本机 `work/s6-smoke/<RUN_ID>/`（含 `browser-error.json`、`stopped-snapshot.json`、`evidence/`）。未改原演示库或 S2/S3 账本与历史记录。S6 正式题单、实际覆盖率、完成率和时延仍待验收。

## 4. C51 北京专属端点补跑

用户提供控制台截图确认华北 2（北京）的默认业务空间及专属 API 域名，批准按同一场景新增最多 ¥7 和 7 次供应商 HTTP。Qwen 固定快照、向量模型与维度、凭据来源及业务写入范围沿用 C49/C50。两个供应商接口均按[百炼北京接入文档](https://help.aliyun.com/zh/model-studio/beijing-access-information)切换到同一专属域名。实际域名留在本机清单，启动器核对域名摘要。

启动器只读核验首跑账本摘要、封存和 halt、出站与独立库日志，以及零个案写入。首跑账本占用 ¥6.373025，补跑拥有自己的 ¥7 硬限，合计上限 ¥13.373025。补跑须使用独立 MySQL、SQLite、Chroma 和浏览器上下文，专属授权持久领取一次。两批的请求次数分别核对并合并统计。补跑入口为 `scripts/run_s6_smoke.py retry`，通过 `--workspace-host` 传入已确认的专属域名，另需干净提交、当日费率核对时间及 `--confirm-paid-s6-retry` 开关。

使用同一专属端点配置的无付费演练 `43b35d43-a86f-4682-bc60-02ebca2078e8` 已通过完整浏览器和独立 MySQL 联合检查。本地供应商替身验证 5 条调用元数据、确认前零退款和工单、确认后各一笔、刷新只读和同工单两次流转。321 项 Python 测试通过。补跑授权占用检查拒绝第二次领取。

真实补跑 `bdd95fd5-0f2c-4039-a067-5cc06031c49a` 冻结于 `edfb8f7`，2026-11-06 20:17:15（北京时间）完成费率复核。专属端点上的两次文档向量请求成功，合计 320 输入 Token，两个 FAQ 来源 READY。实际 Chrome 发送同一原句后，固定快照的首次 Qwen 请求返回 **HTTP 403**，归类为 `AUTH_FAILED`。账本以 `supplier_http_cost_unknown` 停止派发。浏览器终态为 `WAITING_USER`，缺少退款确认事件，补跑未通过。保留的状态码能确认访问被拒，无法区分具体供应商原因。百炼将模型访问范围和服务开通状态列为此类错误的核对项。见[官方错误码](https://help.aliyun.com/zh/model-studio/error-code)。

| 核对项 | 补跑结果 |
|---|---|
| 出站及对账 | 新增 3 次 HTTP，文档向量 2 次成功，Qwen 规划 1 次失败。停机后 3 条日志与出站及 MySQL 逐条一致，pending、dropped 和 undelivered 均为 0。两批累计 6 次 HTTP。 |
| 业务状态 | 独立库保留两个 FAQ 及其审计。退款预检、申请、工单、事项、状态历史、业务回执均为 0。没有有效的确认段或正式评测样本。 |
| 费用 | 补跑已结算费用上界 ¥0.000161，失败请求预留 ¥6.372864，本批占用 ¥6.373025。两批合计占用 **¥12.746050**，其中 ¥0.000322 已结算上界，¥12.745728 为未知用量预留。供应商实际账单未知。 |

应用服务已停，首跑与补跑各自保留 halt、封存运行段及独立库。补跑本地证据包含 `stopped-snapshot.json`、`cumulative-budget.json`、浏览器失败记录和调用证据。首跑账本摘要复核一致。C51 的补跑已执行一次，正式评测仍按独立计划推进。

## 5. C52 Qwen3.8 Flash 接入探测

2026-11-06 在 `f8905fb` 基线上用同一北京专属端点发送一次 `qwen3.8-flash` 合成 JSON 请求。关闭思考，输出上限 32 Token。执行前按[北京规格与原价](https://help.aliyun.com/zh/model-studio/qwen3-8-flash)核对费用，以 100 万输入和 131,072 输出 Token 保守预留 ¥1.153895，低于 ¥2 硬限。首跑及补跑账本摘要验证通过。一次性探测先使用本地合成响应验证，再领取持久授权并加载项目目标 Key。

供应商返回 **HTTP 200**，实际响应型号为 `qwen3.8-flash`，预期 JSON 校验通过。用量为 36 输入和 5 输出 Token，费用保守上界 ¥0.000043。HTTP 耗时 528 ms。探测只发一条 HTTP 请求，独立于应用和数据库，未执行向量索引或售后流程。两次冒烟与此次探测合计 7 次 HTTP，账本占用 ¥12.746093，包含历史未结预留 ¥12.745728。证据位于本机 `work/s6-smoke/qwen38-probe-result.json`，保留请求摘要和响应元数据。

## 6. C53 Qwen3.8 Flash 完整冒烟

用户批准用 `qwen3.8-flash` 跑一次完整售后链路，新增 ¥7 和 7 次供应商 HTTP 硬限，沿用 C49 合成订单、政策源和业务写入边界。单次 Qwen 预留 ¥1.153895，单次向量预留 ¥0.004096。新账本核对并保留首跑、补跑和探测的费用与请求证据。正式型号当前由百炼以 `qwen3.8-flash` 对外提供，出站请求和实际响应型号逐次比对。见[北京原价与模型规格](https://help.aliyun.com/zh/model-studio/qwen3-8-flash)。

启动入口为 `scripts/run_s6_smoke.py flash`，需要干净提交、当日费率核对时间、已确认的 `--workspace-host` 和 `--confirm-paid-s6-flash`。无付费演练使用 `offline --flash --workspace-host <已确认域名>`。

无付费演练 `61fd981d-a106-4636-8f4e-b404e64619b2` 通过浏览器和独立 MySQL 联合检查。合成传输共 5 条日志，退款确认前零个案写入，确认后各一笔，刷新 SQL 和回执哈希一致，坐席同单两次流转通过。Python 323 项通过，包含新版响应型号和费用上界校验。

真实完整冒烟 `a5799721-b6cf-4090-acbb-461b963d6cbe` 在 `4f5ab30` **通过**。2026-11-06 20:32:38（北京时间）核对费率。独立 MySQL 应用 V1–V7，两个 v0.2 权威来源 READY。实际 Chrome 使用同一合成会话发送「快递没收到，帮我退款并投诉」。订单和物流核验、FAQ 两条权威引用、退款确认卡和投诉待办均通过检查。确认前独立库仅有一条合格预检，退款申请和工单均为零。

操作员通过浏览器显式确认后，原预检变为 CONSUMED，新增一笔 ¥199 模拟退款和一张投诉工单。界面展示两个独立回执。刷新只发 GET，恢复同一会话、编号和时间线，数据库快照及两条持久回执 SHA-256 保持一致。坐席在同一工单上依次推进至 PROCESSING 和 RESOLVED，历史共三条。浏览器、工作流和独立 MySQL 联合检查通过，应用服务停止，运行段封存。

| 核对项 | 真实结果 |
|---|---|
| 供应商与日志 | 5 次 HTTP。Qwen 规划和 FAQ 核验各一次，文档向量两次，查询向量一次。同进程 5 条日志全部排空，按 `call_id`、轮次、节点和状态与 MySQL 和出站账本逐条对齐。pending、dropped、undelivered 均为 0。 |
| 模型 | 两条生成请求与实际响应型号均为 `qwen3.8-flash`。百炼返回该型号 ID，具体服务端快照未知。三条向量响应的模型字段缺失，按未知保留。 |
| 本批费用 | 按保守费率结算上界 **¥0.003755**，未结预留为 0。实际扣费以供应商账单为准。 |
| 累计占用 | 旧冒烟、探测与本次合计 12 次 HTTP。账本占用上界 **¥12.749848**，其中 ¥0.004120 为已结算上界、¥12.745728 为旧批未结预留。 |

本机证据位于 `work/s6-smoke/<RUN_ID>/`，含浏览器结果、两条回执哈希、最终 SQL、同进程对账和累计账本摘要。本场提供完整工程链路证据，正式 S6 覆盖率、任务完成率和端到端时延仍由独立评估集判定。
