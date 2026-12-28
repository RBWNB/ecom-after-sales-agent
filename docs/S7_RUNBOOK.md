# S7 基础设施与应用手动启动

本文用于历史 S7 命名卷实例及其备份。日常开发见 [店铺开发](LOCAL_SETUP.md#店铺开发)，只启动共享基础设施。发布版安装见 [发布演示](LOCAL_SETUP.md#发布演示)。

Compose 管理本机 MySQL 8.4.13、Chroma 1.5.9 和 Redis 7.4.12。Vue、Java、Agent 分别在宿主机手动启动。SQLite 会话和 LangGraph checkpoint 仍由 Agent 写入本地文件。所有端口只绑定回环，演示使用 Mock，FAQ 同步关闭。[S7 环境确认](S7_PLAN.md)

## 一键启动基础设施

在正式项目根准备本机 Docker Desktop、Docker Compose 和 Python 3.11 或更高版本，然后执行。

```bash
python3 scripts/s7.py up
python3 scripts/s7.py status
```

命令在 `after-sales-s7-demo` 同组启动 MySQL `127.0.0.1:3309`、Chroma `127.0.0.1:8001` 和 Redis `127.0.0.1:6379`，等待数据库认证查询和 Chroma heartbeat，通过后生成 `infra/dev/demo/java.env` 和 `infra/dev/demo/agent.env`。首次使用新实例时会创建独立配置和私有口令文件。端口冲突时可以在 `up` 加 `--mysql-port`、`--chroma-port` 或 `--redis-port`，重新 `source` 生成的配置后再启动对应应用。

从 C89 全栈切换时，脚本停止同一 S7 实例的旧网关、Agent、Java，复制原 SQLite 工作流状态到 `infra/dev/demo/data/checkpoints.sqlite`，并沿用该实例原有的 MySQL 和 Chroma 卷。原应用容器保留为停止状态。浏览器入口改为下方 Vite 的 `5173`。旧 Java 进程的登录态会失效，仍可使用原业务账号和口令重新登录。

## 统一配置与旧入口迁移（C107）

仓库只保留根 `docker-compose.yml`。直接 `docker compose up` 延续发布版 after-sales-v10/data 绑定目录；日常 S7 命名卷实例请继续用上面的 `python3 scripts/s7.py up`，不要混用两种数据布局。两个项目默认端口相同，按所需模式启动一个，或显式配置不同端口。

| 原配置文件 | 同文件中的模式及当前入口 |
|---|---|
| compose.s7.yml | infra，`python3 scripts/s7.py up`；启动/状态/备份/恢复仍用同一脚本 |
| compose.mysql.yml、compose.knowledge.yml | mysql，`python3 scripts/mysql-compose.py --env-file .env.mysql.knowledge up -d --wait mysql redis`；既有独立验证脚本已迁移 |
| deploy/s7/compose.full.yml、bootstrap.yml | full，`python3 scripts/s7_full_stack.py --instance 新实例 up`；保留C89 format=1备份恢复，不能与infra共用同一实例 |
| 后端目录docker-compose.yml转发副本 | 删除；Docker自动向父目录发现根配置 |

`x-compose-modes` 中的模式由 `scripts/compose_config.py` 用 Docker 原生解析、投影执行，不引入 YAML 库；临时JSON在私有work目录生成并在命令结束删除。命令保留SQL导入/恢复的stdin。旧报告中的路径描述当时配置，可从 `1c0ab59` 查阅；当前入口不再依赖那些文件。

Redis只缓存Java已核验的版本父段，128MiB/allkeys-lfu、无AOF/RDB、无权威备份内容。停机或清空后回同一MySQL正文，发布指针仍只认MySQL。K3开关默认关闭；启动Redis不会调用模型、重建索引或开启K4。三服务由Compose作为同组独立容器管理，Docker Desktop展开 `after-sales-s7-demo` 可看到redis。

## 分别启动 Agent、Java 和 Vue

使用 `.python-version`、`.nvmrc` 和 JDK 21。首次安装应用依赖按 [项目本地启动](../README.md#本地启动) 使用 `uv sync --frozen` 和 `npm ci`。以下每段从项目根在独立终端运行，依次启动 Agent、Java、Vue。

**Agent**

以下命令启动 S7 的离线 Mock。接入 Qwen 和 DeepSeek 时，使用下方的 [S7 真实模型启动方式](#s7-真实模型启动方式)。

```bash
source infra/dev/demo/agent.env
PYTHONPATH=agent/src agent/.venv/bin/python -m uvicorn after_sales_agent.api:app \
  --host 127.0.0.1 --port 8000 --workers 1
```

**Java**

```bash
source infra/dev/demo/java.env
cd java-business-api
MAVEN_USER_HOME=../work/cache/maven-home \
  ./mvnw -Dmaven.repo.local=../work/cache/m2 spring-boot:run
```

Java 监听 `127.0.0.1:8080`，在 `after_sales_s7` 执行 Flyway V1–V11。Java 与 Agent 的内部认证使用生成的同一服务凭据。新建库首次 Java 启动会使用 `secrets/admin_password` 初始化 `admin`，已有账号的实例沿用原口令。下次运行 `up` 会从生成的 Java 环境文件移除一次性管理员口令值。继续把这些配置和凭据文件保留在私有目录。
登录模式默认开启 SLIDER 滑块验证码。`python3 scripts/s7.py up` 会生成带 `AFTER_SALES_AUTH_CAPTCHA_ENABLED=true`、`AFTER_SALES_AUTH_CAPTCHA_STORE=redis` 和 Redis 端口的 `java.env`；启动 Java 前必须确认 Redis 已在 6379 健康。挑战和 ticket 的 TTL 均为 120 秒，登录前由 Java 消费；Redis 不可用时登录接口返回 503，不会退回无验证码。需要临时关闭时显式设 `AFTER_SALES_AUTH_CAPTCHA_ENABLED=false` 并重启 Java；C89 全栈回放已由脚本显式关闭。

Java 控制台默认以 INFO 记录 HTTP 方法、路径、状态码和耗时，查询参数、请求头及正文均省略。聊天和审批的 SSE 请求在流结束时记录。需要关闭时，可添加应用参数 `--logging.level.reactor.netty.http.server.AccessLog=OFF`。

**Vue**

```bash
cd web
S5_VITE_DISABLE_DOTENV=1 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

可选的[实时退款辅助](LIVE_ASSIST_PLAN.md)默认关闭。使用 Mock 演示时，在 Java 和 Agent 两个终端分别加载原有配置后、启动服务前执行 `export LIVE_ASSIST_ENABLED=true`，保持 Agent 的 `AGENT_MODEL_PROVIDER=mock`。修改开关后重启两个服务，重新登录并接入人工会话。顾客发送“我要退款”，坐席端按业务状态显示模拟建议。关闭时在两个终端取消该变量后重启。无需更改数据库或重建索引。

打开 `http://127.0.0.1:5173/`。Vite 将 `/api` 同源代理至 Java，Java 代理 Agent SSE。现有 `demo` 实例的管理员、客户 `demo-customer` 和坐席 `demo-operator` 沿用原口令。新实例可用管理员创建客户和坐席，客户绑定合成订单所属的 `demo-user`。客户创建组合预检，确认后检查退款与工单双回执，再用坐席推进工单及管理员核对查阅审计。Java 重启后重新登录，原会话和业务数据从各自存储恢复。

## S7 真实模型启动方式

沿用当前 S7 实例的 MySQL、Chroma、Redis、Java 和 Vue。切换时只需重启 Agent，启动命令会沿用 S7 的内部认证和 SQLite 会话路径。本节仍使用本机模拟业务数据。

在项目根目录的 `agent/.env` 设置以下五项。已有同名配置时更新原行，密钥填写自己的真实值。

```dotenv
AGENT_MODEL_PROVIDER=failover
QWEN_MODEL=qwen-plus
DASHSCOPE_API_KEY='你的 DashScope API Key'
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_API_KEY='你的 DeepSeek API Key'
```

在原 Agent 终端按 `Ctrl+C`，然后从项目根目录运行以下命令。先加载 S7 基础配置，再只覆盖模型相关变量。S7 生成的配置可能在下次 `s7.py up` 时刷新，模型配置保存在 `agent/.env` 即可。

```bash
(
  source infra/dev/demo/agent.env || exit 1
  PYTHONPATH=agent/src agent/.venv/bin/python - <<'PY'
import os
import sys

from dotenv import dotenv_values

settings = dotenv_values("agent/.env", interpolate=False)
required = ("AGENT_MODEL_PROVIDER", "DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY")
if settings.get("AGENT_MODEL_PROVIDER") != "failover" or any(
    not settings.get(name) for name in required
):
    raise SystemExit("请在 agent/.env 设置 failover 并填写两家 API Key")

for name in (*required, "QWEN_MODEL", "DEEPSEEK_MODEL"):
    value = settings.get(name)
    if value:
        os.environ[name] = value

os.execv(sys.executable, [
    sys.executable, "-m", "uvicorn", "after_sales_agent.api:app",
    "--host", "127.0.0.1", "--port", "8000", "--workers", "1",
])
PY
)
```

打开 [Agent 健康检查](http://127.0.0.1:8000/health)，确认 `status` 为 `ok`、`model_provider` 为 `failover`。健康检查只确认策略已加载。发送消息后实际发生的模型或 Embedding 调用可能计费。回到离线演示时，停止 Agent 并使用上面的 [Mock 启动命令](#分别启动-agentjava-和-vue)。

## 体验实时人工接待

选定升级的登录模式实例后，按上节用新版源码启动三个应用。新版 Java 首次启动会在该实例追加适用的 V9–V11。既有工单继续按原状态展示。可按下节备份流程为日常实例保留升级前快照。

1. 用两个独立浏览器配置或一个普通窗口和一个无痕窗口分别登录客户与坐席账号。普通标签页共享登录 Cookie。
2. 客户在原会话输入「转人工」或点击同名按钮，看到工单号和等待提示。等待期间可补充文字或取消。明确投诉同样进入队列。
3. 坐席在「人工接待」点击「接入」，客户能看到坐席名称，双方在原窗口收发文字。坐席「结束接待」后，客户可以继续向 AI 咨询。坐席还可单独推进或解决工单。

本机启动方式、独立验收结果及复验入口见[实时接待报告](LIVE_HANDOFF_REPORT.md)。

## 体验客服退款表单和审核

登录模式 V10 增加退款审核。在人工接待中点击「核对订单与物流」和「发送退款表单」，顾客在原会话填写后预检并确认。此前由智能客服提交的申请也进入「退款审核」。坐席领取后查看确认版本和当前规则，可以填写意见并通过、退回补充或驳回。审核通过是模拟结果。填写工单结论后可办结已结束接待且退款处理完毕的关联工单。

独立复验运行 `agent/.venv/bin/python scripts/verify_live_handoff.py`，沿用 Chrome 与 Playwright 环境配置。录入合成账号和业务数据，详见[审核报告](STAFF_REFUND_REVIEW_REPORT.md)。

## FAQ 与数据保护

Agent 使用 `FAQ_CHROMA_URL` 连接独立 Chroma。MySQL 保留 FAQ 正文和同步回执，Chroma 保存派生向量，内部认证的 Java 来源校验继续生效。关闭同步或没有有效向量时，可演示 FAQ 来源维护及核验不可用的降级。`seed_demo_faq.py` 可以在 Java 启动后从加载了 Agent 环境的终端显式运行，只写六条合成权威源。Chroma 使用独立卷，宿主机应用无需挂载该目录。

```bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/seed_demo_faq.py --confirm-demo-seed
PYTHONPATH=agent/src agent/.venv/bin/python -m after_sales_agent.faq_index check \
  --collection after_sales_faq_managed_v1
```

检查命令沿用已加载的 `FAQ_CHROMA_URL`。HTTP 模式的显式重建必须使用未占用的集合和新的本地清单目录，真实文档向量须另行授权。部署启动不会自动索引、重建或调用模型。[FAQ 维护与恢复](S3_REPORT.md#2-生效删除与恢复契约)

备份前手动退出 Vue、Java 和 Agent，给 MySQL、Chroma 和 SQLite 留出一致的快照时点。快照含账号哈希及私有会话，按私有数据保存。恢复到新实例和空卷，保持当时的门户账号与口令。选择恢复实例时，在手动启动命令中把 `demo` 换成对应实例名。

```bash
python3 scripts/s7.py backup infra/dev/demo/snapshot-01
python3 scripts/s7.py --instance recovered restore infra/dev/demo/snapshot-01 \
  --mysql-port 3310 --chroma-port 8002 --redis-port 6380
python3 scripts/s7.py stop
```

`stop` 停止基础设施容器，`down` 同时移除这三个容器和本模式的网络，二者都保留命名卷。回退时保留原实例，先用与备份配套的镜像恢复到新卷，再手动启动对应版本的应用验证。C89 全栈验收的方式和格式见 [历史实施报告](S7_REPORT.md)。

## 独立复验

下列命令使用临时实例和合成向量，涉及两组 MySQL、Chroma 与 Redis 回环端口，结束后停止测试容器并保留卷。

```bash
PYTHONPATH=agent/src:agent/tests agent/.venv/bin/python scripts/verify_s7_infrastructure.py
```

参照[日志中心交付说明](ADMIN_LOG_CENTER_REPORT.md)查看管理员日志。已有真实模型配置时，设置 `AI_CALL_LOG_ENABLED=true` 可采集供应商返回的用量。Mock 演练仍可查运行时间与结果。

### 坐席文档版本控制

先更新并重启 Agent，再用现有启动配置重启 Java 加载 V27。等两者都更新后再重建，旧 Agent 不会返回重建代次。登录坐席进入「本店语料 → 文档资料」，在当前发布版设置检索问答许可。若全局能力未开启，按页面提示检查服务配置。更多操作中可停用、启用和重新索引。重建时该版暂不可检索，云端模式会重新计费，按项目授权范围操作。

本地验证可在已配置 Chrome 和 Playwright 的环境运行 `PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --documents`。加 `CHECK_DOCUMENTS_VITE=5173` 时，商品与文档验收页面使用已运行的本机 5173，独立 Chrome 上下文将业务请求转向隔离环境，使用本地测试向量。

### 顾客未读提醒升级与验证

本功能用于登录店铺模式。暂停聊天写入，备份 MySQL 和 Agent SQLite。重启新版 Agent 初始化空的 AI 回复位置表，再启动新版 Java，让 Flyway 追加 V28 并将已有人工文字的最高序号记为已读。确认两端启动成功后更新 Web 并恢复写入。这样两端的存量边界覆盖同一停写窗口。无需清空聊天记录，固定身份 V7 库不升级。

先用仓库 Maven 包装器打包 Java，使用项目锁定的 Node 版本，设置 `S6_PLAYWRIGHT_MODULE` 和 `S6_CHROMIUM_EXECUTABLE` 指向 Playwright 和 Chrome。执行下列命令验证升级与收件箱。脚本新建 MySQL 8.4.13 隔离容器和独立 SQLite，启动 Mock，先写入 V27 合成历史再升级到 V28。结束时停止本批进程和容器，保留验证数据。

```bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --inbox
```

### 可选的 5173 高德地图开发模式

在本机 `web/.env.development.local` 设置 `VITE_AMAP_JS_KEY`、`AMAP_SECURITY_JS_CODE` 和 `VITE_AMAP_SERVICE_HOST=http://127.0.0.1:5173/_AMapService`。前两项为高德 Web 端公开 Key 和配套安全密钥。不要提交配置。需要联网地图时，在 web 目录使用 `S5_VITE_DISABLE_DOTENV=0 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`，使用 127.0.0.1 访问。改动配置后重启 Vite。隔离测试沿用禁用 dotenv 的原命令。部署环境另设同源代理，勿公开开发服务器。
