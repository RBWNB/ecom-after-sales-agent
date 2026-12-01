# S7 本机 Compose 操作手册

C89 的运行目标为 macOS ARM 上的单机回环演示。浏览器入口是 `http://127.0.0.1:18080`，静态文件与 `/api` 同源。Nginx、Java、Agent、MySQL 各一个实例。Agent 使用 Mock 并处于 Docker 内部网络，FAQ 同步关闭，数据库和 Agent 不发布宿主机端口。独立项目名、库和卷隔离所有历史演示数据。[S7 环境确认](S7_PLAN.md)

## 干净启动

主机准备 Docker Desktop、Docker Compose、Python 3.11 或更高版本以及可用的本机 Docker context。构建经 Docker 获取官方基础镜像、Maven Central、npm、PyPI 和锁文件指定的制品。Web 使用 Node 24.19.0 和 `npm ci`，Java 使用 JDK 21 和 Wrapper，Agent 使用 Python 3.13.16 和 `uv sync --frozen`。三个应用镜像的基础镜像按摘要固定。项目 `.dockerignore` 只发送各服务构建所需配置、源码、锁文件及合成 FAQ 来源。

从仓库根执行下列命令。`--tag` 选择新的发布标签，示例使用当前提交前 12 位。`init` 只接受新的实例名，`--port` 可指定空闲的回环端口。

```bash
python3 scripts/s7.py init --tag "$(git rev-parse --short=12 HEAD)"
python3 scripts/s7.py build
python3 scripts/s7.py up
python3 scripts/s7.py status
python3 scripts/s7.py seed-faq
```

`init` 写 `work/s7/demo/settings.json` 和私有 `secrets` 目录，非密配置示例见 [settings.example.json](../deploy/s7/settings.example.json)。首次 `up` 等待 MySQL 认证查询，再由 Java Flyway 应用 V1–V8 并初始化 `admin`。初始口令保存在该实例的 `secrets/admin_password`，由部署者本地读取。首次初始化完成后，脚本按普通配置重建 Java 容器，去除一次性口令挂载，其余凭据按服务分配。运行中的 Java 和 Agent 使用非 root 身份。Agent 卷包含 SQLite 主文件及相关 WAL 文件，Chroma 使用另一个卷，两者由 Agent 身份写入。MySQL 业务数据与 Flyway 历史使用独立 MySQL 卷。

先确认管理员可登录，再将口令转入自己的安全保管位置。已有管理员时，仅修改本地初始口令文件不会改变已保存的账号口令。`seed-faq` 经内部认证写入六条合成权威源，重复运行保留原记录及墓碑。种子保持待索引状态。无向量场景可演示 FAQ 来源维护与核验不可用的降级。受控 Fake 索引只用于验收。模型和向量的真实验证另行明确授权。[FAQ 维护与恢复](../README.md#faq维护与索引恢复)

## 浏览器演示

1. 使用管理员工作台创建一个客户账号和一个坐席账号。客户绑定已有 `demo-user` 档案以获得合成订单 `OD20261015001`。
2. 客户登录并点击「快递没收到，帮我退款并投诉」。检查退款金额只读，刷新后能看到同一待确认草稿。
3. 点击「确认并提交模拟申请」，核对同一会话的模拟退款回执和投诉工单。坐席登录，在共享队列依次推进到处理中、已处理。
4. 管理员在客户账号项打开「查看对话」，读取公开消息。数据库每次成功分页读取均记录操作者、客户及适用的会话标识。

退款预检按业务规则到期。Java 重启后旧 Cookie 失效，重新登录可回到同一会话与回执。只重启 Agent 时，有效的 Java 登录态可继续使用。SSE 出错或断线时，以刷新后的会话和 Java 回执为准。对结果未知的写入保留原操作，由既有核查流程处理。

## 日常操作及排查

```bash
python3 scripts/s7.py status
python3 scripts/s7.py stop
python3 scripts/s7.py up
python3 scripts/s7.py down
```

`stop` 停止实例，`down` 另移除该实例的容器及网络，两者均保留命名卷。可使用 `docker logs --tail 100 after-sales-s7-demo-java-1` 查看本机服务日志。各服务日志自动轮转。排查先看 MySQL 就绪和 V8、再看 Java readiness、Agent `/health` 及网关。Nginx 的聊天和确认流关闭缓冲、压缩、缓存及上游重试，读取空闲超时 120 秒。当前 Agent 通过业务事件发送数据，未设置周期心跳。服务长时间无事件或断开时，刷新后从持久会话状态继续核对。

启动失败时保留卷和日志。检查回环端口是否冲突、镜像标签是否已构建、公有依赖源是否可访问、私有文件是否仍存在及服务网络是否完整。迁移失败时优先在新卷复现并检查 Flyway，历史 SQL 和校验和仍按版本管理。在启动演示前核对容器配置无供应商 Key、Agent 网络为 internal、FAQ 同步关闭。[S7 运行配置](../compose.s7.yml)

## 备份、恢复与版本回退

维护窗口先结束演示中的操作。备份命令停止网关、Agent 和 Java，MySQL 保持可用，从同一暂停点导出其 InnoDB 数据并使用 SQLite Backup API 获取图状态及公开会话。Chroma 目录一并归档。备份完成后服务重新上线，原 Java 登录态需要重新登录。备份含业务数据、口令哈希和私有 checkpoint，按私有目录保管。manifest 记录镜像 ID 和两份数据文件的 SHA-256。

```bash
python3 scripts/s7.py backup work/s7/demo/snapshot-01
python3 scripts/s7.py --instance recovered restore work/s7/demo/snapshot-01 --port 18081
python3 scripts/s7.py --instance recovered status
```

恢复只接受新的实例名和空卷，要求本地镜像与 manifest 的标签和 ID 匹配。新实例生成独立数据库及服务凭据。用快照中原有的门户账号和口令重新登录，验证账号归属、退款、工单、历史、审计与 FAQ 来源。兼容索引可直接校验。索引损坏时以 MySQL 来源和索引指纹为依据另选新目录恢复。若需要真实向量，费用授权后才执行对应恢复入口。

发行前为每个版本保留唯一镜像标签、源提交及整套快照，可用 `docker image save` 私有归档配套镜像。版本回退时加载旧镜像，恢复对应旧版快照至新的回环实例并验证，随后切换演示入口。保留原实例及卷以核对快照之后的写入。涉及 schema 或 checkpoint 格式变化时，使用旧版的配套快照完成回退。

## 浏览器与恢复验收复跑

准备项目 Agent 测试虚拟环境、锁定 Node、Chrome 或 Chromium 和本机 Playwright。它们只用于发起验收，实际请求走 Compose 的生产入口。下方变量表示本机现有依赖绝对路径。验收使用三个新的 Compose 项目和三个可用的连续回环端口，结束后停止并保留验收卷及私有摘要。

```bash
export S6_CHROMIUM_EXECUTABLE="/absolute/path/to/chrome"
export S6_PLAYWRIGHT_MODULE="/absolute/path/to/node_modules/playwright"
agent/.venv/bin/python scripts/verify_s7.py --tag "$(git rev-parse --short=12 HEAD)" --port 18087
```
