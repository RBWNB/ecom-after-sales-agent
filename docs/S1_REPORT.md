# S1：正式根目录迁入与复现验收

日期：2026-10-28（Asia/Shanghai）。**状态：已完成本轮批准的迁入、环境重建和现状复现。** 后续业务开发仍按阶段先对齐方案。

用户在只读审查和S1实施建议后回复“按照你说的来吧”。本次范围为迁入正式根、重建锁定环境、复现Mock内存/MySQL闭环、运行既有验证和登记后续依赖。

## 资产与数据边界

- 正式根：`/Users/flnyxx/projects/hybird/ecom-after-sales-agent`。
- 原型/讨论来源：`/Users/flnyxx/Documents/Codex/2026-10-15/java-python-langgraph-agent`；旧目录保持原状。
- 103个可维护文件初始SHA-256逐项一致，清单保存于本地 `work/s1/source-baseline.json`。
- MySQL保留Compose项目 `java-python-langgraph-agent`、容器 `java-python-langgraph-agent-mysql-1` 和卷 `java-python-langgraph-agent_after_sales_mysql_data`。
- 原演示库先作本地备份（`work/s1/private/mysql-before.sql`，文件权限600）；S1测试/跨服务复现使用独立库 `after_sales_s1_verify`，不以原演示库作测试目标。
- `.env.mysql` 是原演示配置的本地副本，`.env.mysql.s1` 指定独立验证库；两者固定原Compose项目名并均忽略，不公开凭据。
- 旧SQLite/Chroma未复制；新验证使用独立SQLite及空派生索引，保留原会话与实验数据。

## 环境与入口调整

版本与业务架构沿用[ARCHITECTURE](ARCHITECTURE.md)，未升级依赖或更换技术产品。

| 环境 | 本轮实际结果 |
|---|---|
| Java/Maven | Microsoft JDK 21.0.12.1；Wrapper Maven 3.9.16；在新根重新构建，下载缓存可复用 |
| Python | 新根独立3.13.16运行时及 `agent/.venv`；uv 0.12.1按 `uv.lock` frozen安装110包；与 `requirements.lock` 逐项一致，离线frozen审计无变更 |
| Node/Web | 官方Node 24.19.0 darwin-arm64包，核对官方SHA-256；npm 11.17.0按原 `package-lock.json` 执行 `npm ci`，安装57包 |
| MySQL | 8.4.13，沿用原容器/卷；独立空验证库应用V1—V4，九张业务表（不含Flyway历史表） |

本机uv没有3.13.16 managed download条目，因此从旧目录缓存的官方安装器展开资产提取Framework运行时到新根，修正新副本的动态库相对路径并本地签名；未复制旧虚拟环境、未修改旧运行时。新解释器的prefix/sys.path及动态库均指向新根，已独立验证。`work/tooling/` 是本机生成物，不代表跨机器可移植发行包；其他机器按README准备相同版本。

正式入口的修改仅用于新根可复现运行：`run-demo.sh` 改用新根虚拟环境，核验Java/Python/Node版本与端口，探测三个HTTP服务就绪，监测子进程退出并清理进程组；Vite固定5173。三个MySQL入口支持 `MYSQL_ENV_FILE`，在Compose前解析项目身份，避免根目录改名导致误用新卷。README、忽略规则与交接文档同步调整。

业务Java/Python/Vue源码、SQL迁移、依赖锁、正式测试源码及评测样本未变。原103文件中13个环境入口/文档文件作了上述调整，另新增本报告，当前可维护文件104项；本地验收脚本/日志在忽略的 `work/s1/`，运行时在 `work/tooling/`，不作为正式业务源码或新增产品功能。当前根目录没有Git元数据，本轮未产生提交。

## 验证结果

| 项目 | 本轮结果 | 证据与限制 |
|---|---|---|
| 103文件初始复制 | 通过 | SHA-256逐项一致；后续环境/文档修改另行记录 |
| 独立MySQL V1—V4 | 通过 | 在空验证库应用4个迁移，九张业务表；历史迁移未修改 |
| MySQL业务集成 | 通过 | 新根执行3项，0失败/错误/跳过；`work/s1/java-business.log` |
| MySQL smoke | 通过 | 1项，0失败/错误/跳过；`work/s1/java-smoke.log` |
| Python图回归 | 通过 | 既有2项，覆盖查询失败后主动人工及同线程多次预检键隔离；`work/s1/python-unittest.log` |
| Web构建 | 通过 | Node24.19.0、Vite8.3.4，1582模块；`work/s1/web-build.log` |
| Mock＋内存跨服务 | 通过 | 8项实际HTTP/SSE；`work/s1/cross-service-memory.json` |
| Mock＋MySQL跨服务 | 通过 | 同8项及数据库行数对账；`work/s1/cross-service-mysql.json`、`database-audit.json` |
| MySQL模式重启恢复 | 通过 | 同一SQLite/业务库，实际停止后启动另一进程；预检至确认约5.744秒；`work/s1/restart-cycle.json`、`restart-resume.json` |
| 运行入口负例/清理 | 通过 | 系统Node26与占用端口均退出2；四脚本语法检查通过；停止后8000/8080/5173释放，MySQL保留 |
| 原演示数据保全 | 通过 | 原九表计数相同；逻辑导出仅忽略导出完成时间后与备份一致；`work/s1/database-audit.json` |
| 源文件与清单 | 通过 | 旧103文件摘要不变；受保护业务/锁/迁移/测试不变；104项清单与本地链接核对见 `work/s1/source-audit.json`、`final-audit.json` |

八项跨服务场景为订单/物流、无主动人工时不建单、退款取消、确认退款并忽略客户端伪造身份/金额、主动人工与坐席状态流转、FAQ核验失败降级、无待确认状态的恢复拒绝、无效预检凭据拒绝。覆盖待确认期间新消息冲突、重复确认/取消、非法状态跳转及重复当前状态；未确认不提交，取消不写申请，最终退款金额为Java确定的199.00。

独立数据库对账确认：本轮成功确认线程申请/已消费预检/成功提交审计各1；取消和无效凭据线程申请各0；明确人工线程工单1、历史3、成功状态更新2、失败更新审计2；无授权及FAQ失败线程工单各0。有效期内重启恢复同样申请/已消费预检/成功审计各1。验证库AI日志总数1，为既有Java测试直接投递的合成TIMEOUT失败记录，非真实模型请求；Mock跨服务没有新增真实调用日志。

本轮保留了两次验证诊断记录：

- MySQL首轮第8项因验证脚本统一期待409而失败；现有内存实现映射409，MySQL映射400，两者均拒绝无效凭据。只修正本地验证脚本的分模式预期，未改业务错误行为；首轮记录保留为 `cross-service-mysql-initial.json`。
- 手工分步重启首次从预检到恢复相隔5分6秒，超过现有5分钟有效期，申请0笔；数据库确认凭据已过期且未消费。原结果保留为 `restart-*-expired.json`。随后用连续生命周期脚本在有效期内完成重启恢复，仍保持5分钟规则。

已知环境提示仍保留：Flyway11.7.2提示MySQL8.4高于其已测试最高8.1；Netty本机DNS原生库加载失败后回退系统解析；Mockito测试动态agent提示。它们未阻止本轮验证，本轮没有为消除提示而升级依赖。npm提示可选fsevents安装脚本未获allowlist允许，构建仍通过，未额外放行该脚本。

## 复现入口与证据位置

当前机器在正式根执行，先激活本轮本地Node；Python虚拟环境已经重建，JDK21须在PATH：

~~~bash
export PATH="$PWD/work/tooling/node-v24.19.0-darwin-arm64/bin:$PATH"
./scripts/run-demo.sh
~~~

停止内存模式后，再按需运行隔离MySQL演示；两种入口不同时启动：

~~~bash
MYSQL_ENV_FILE="$PWD/.env.mysql.s1" ./scripts/run-mysql-demo.sh
~~~

两个数据库验证脚本也必须使用上述独立配置，依次运行：

~~~bash
MYSQL_ENV_FILE="$PWD/.env.mysql.s1" ./scripts/verify-business-mysql.sh
MYSQL_ENV_FILE="$PWD/.env.mysql.s1" ./scripts/verify-mysql-persistence.sh
PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s agent/tests -v
npm --prefix web run build
~~~

本轮Mock进程显式使用空Key、隔离SQLite和空Chroma。对应本地入口为 `work/s1/run-stack.sh memory|mysql`；八项HTTP/SSE检查见 `work/s1/CROSS_SERVICE_CHECKS.md`，连续重启检查见 `work/s1/verify_restart_cycle.py`。这些仅是本机S1验收资产；重复运行会向隔离库增加合成记录，正式业务使用仍走 `scripts/`。完整环境安装步骤见[README](../README.md)。

验收结束已停止本轮Java/Python/Vite进程，原MySQL容器与数据卷继续保留。备份、配置和SQLite可能含私密信息，仅保留在本地，不在报告中公开凭据、checkpoint内容或原始SSE。

## 下阶段范围

S1复现当前行为，不自动决定[DECISIONS](DECISIONS.md)的U项。S2前需要对齐U07/U08的规划、工具、异常与记忆方案；U03在S3前确认。投诉语义、退款时间/重复申请、最终毕业范围和指标口径仍保持开放；R02凭据进入模型上下文等风险未在S1修复。

本次不进行付费Qwen/Embedding评测，不声称FAQ语义效果或80%/75%/3秒指标通过。

本轮前端证据为生产构建和页面HTTP就绪；业务证据为Java公开接口至Python/工具/数据库的HTTP/SSE验证，不替代后续浏览器交互、窄屏布局或刷新恢复验收。服务端重启恢复通过，也不代表前端已实现历史会话找回。S1完成不代表目标MVP或整项毕业设计完成。
