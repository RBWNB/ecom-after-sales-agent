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
