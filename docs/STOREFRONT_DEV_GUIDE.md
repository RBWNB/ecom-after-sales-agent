# 店铺前台日常开发与联调指南

本指南承接 README 移出的操作细节：IDE 启动、体验数据导入、聊天照片与商品图/头像的本地及 OSS 联调。README 只保留概览与入口。

## 日常 IDE 开发（5173 / 8080 / 8000）

用这套启动方式体验新版「我的订单」「店铺客服」和聊天照片。VS Code 管理 Vue 和 Agent，IDEA 管理 Java，Docker Desktop 保持基础设施运行。

| 服务 | 启动入口 | 本机地址 |
| --- | --- | --- |
| Vue | VS Code 的 **Storefront Dev · Web (5173)** | [5173 登录页](http://127.0.0.1:5173/) |
| Agent | VS Code 的 **Storefront Dev · Agent (8000)** | [Agent 健康检查](http://127.0.0.1:8000/health) |
| Java | IDEA 的 **AfterSalesApplication - Dev** | [Java 登录模式](http://127.0.0.1:8080/api/auth/mode) |

### 1. 准备依赖和开发数据目录

1. 打开 Docker Desktop，等待 Docker Engine 就绪。
2. 在 VS Code 选 **File → Open Folder…**，打开包含 `web/`、`agent/` 和 `java-business-api/` 的仓库根目录。通过 **Terminal → New Terminal** 打开终端，确认终端所在目录是仓库根目录。
3. 首次使用时，安装项目依赖。如果使用 nvm，先运行 `nvm use`。用 `node -v` 确认是 `v24.19.0`。

   ```bash
   uv sync --project agent --frozen
   npm --prefix web ci
   ```

4. 启动共享基础设施，再生成店铺开发配置。MySQL、Chroma、Redis 已就绪时，可以直接运行第二条命令。两套环境并行运行时，在[发布演示](LOCAL_SETUP.md#发布演示)的 `.env` 中配置另一组端口。

   ```bash
   python3 scripts/s7.py up --infrastructure-only
   python3 scripts/storefront_dev.py prepare
   ```

   第一次 `prepare` 会创建独立的 `after_sales_storefront_dev` 库，并在 `java-business-api/runtime/dev/config/` 生成 Java 配置。体验账号口令及共享凭据位于 `infra/local/`。重复执行会沿用已有的口令。

### 2. 在 VS Code 启动前端和 Agent

1. 按 **⌘⇧P** 打开命令面板，输入并选择 **Tasks: Run Task**。也可从顶部菜单 **Terminal → Run Task…** 进入。
2. 选择 **Storefront Dev · Web + Agent**。VS Code 会打开两个任务终端。只重启其中一个服务时，分别选择 **Storefront Dev · Web (5173)** 或 **Storefront Dev · Agent (8000)**。
3. 前端终端出现 `http://127.0.0.1:5173/`，Agent 终端出现 `Uvicorn running on http://127.0.0.1:8000` 后，打开 [Agent 健康检查](http://127.0.0.1:8000/health)，确认返回 `status: ok`。`model_provider` 会显示当前 Agent 使用的模式，VS Code 启动任务沿用本机[真实或离线模式](LOCAL_SETUP.md#店铺开发切换真实模型)。5173 的 API 请求由 Vite 转发到 Java 8080。

Web 任务还会在私网 8443 启动顾客 H5。点击电脑登录页右上角「手机体验」扫码。请只在可信网络使用，关闭方法及环境要求见[手机扫码演示](LOCAL_SETUP.md#手机扫码演示)。

### 3. 在 IDEA 启动 Java

1. 选 **File → Open…**，打开仓库里的 `java-business-api/`，等待 IDEA 导入 Maven 项目并解析依赖。
2. 选 **File → Project Structure… → Project**，确认项目 SDK 是 **JDK 21**。打开 [AfterSalesApplication.java](../java-business-api/src/main/java/edu/demo/aftersales/AfterSalesApplication.java)。如果运行配置列表还没有 **AfterSalesApplication - Dev**，用类名旁的绿色三角创建它。
3. 在运行配置中选仓库提供的 **AfterSalesApplication - Dev**。如果用自建配置，在 **Run → Edit Configurations…** 把工作目录设为 `$PROJECT_DIR$`（即 Java 模块），VM options 使用 `-Dspring.profiles.active=dev`。删除旧的 `-Dspring.config.additional-location` 参数，保留无关选项。不要再指向旧配置。
4. 在 IDEA 运行 **AfterSalesApplication - Dev**。在 Run 控制台看到 `Netty started on port 8080` 后，打开 [Java 登录模式](http://127.0.0.1:8080/api/auth/mode)，确认返回 `mode: sa-token` 和 `captcha_enabled: true`。首次启动会自动用 Flyway 创建业务表。

### 4. 首次导入体验订单和账号

已有体验订单时可以跳过本节。新建开发库时，执行一次以下操作。

1. 在 IDEA 停止 **AfterSalesApplication - Dev**。进入 **Run → Edit Configurations…**，选中该配置，在 **Program arguments** 加入 `--after-sales.auth.captcha.enabled=false`。保留上一步设置的 **VM options**。
2. 启动 Java。控制台出现 8080 监听后，回到 VS Code 的普通终端，在仓库根目录执行 `python3 scripts/storefront_dev.py seed`。看到 `Demo orders and accounts ready` 后即完成导入。
3. 停止 Java，删除第 1 步追加的参数，再启动同一个运行配置。打开 [Java 登录模式](http://127.0.0.1:8080/api/auth/mode)，确认 `captcha_enabled` 已恢复为 `true`。

### 5. 登录新版页面并测试聊天照片

1. 在 VS Code 内置浏览器或普通浏览器打开 [5173 登录页](http://127.0.0.1:5173/)。打开仓库中的 `infra/local/login.txt`，用 `buyer-lin` 及对应口令登录并完成滑块验证。
2. 登录后会进入「我的订单」。在任一订单上点击「问问有应」，再点击输入框左侧的图片按钮，确认预览后点击发送。刷新聊天窗口可核对图片是否仍能读取。
3. 如需同时看坐席端，用另一个浏览器配置或无痕窗口登录 `qinghe-one` 或 `muchuan-one`。同一浏览器配置的多个普通标签页共享登录状态。

未配置 OSS 的新环境默认将聊天照片保存在 `java-business-api/runtime/dev/storage/chat-photos/`，Agent 会话保存在 `agent/runtime/dev/checkpoints.sqlite`。新安装默认 Mock，切换真实文档模式后自动加载 Agent 模型配置，FAQ 批量向量同步仍关闭。配置、口令、图片和会话均由 Git 忽略。

商品图和头像默认保存在 `java-business-api/runtime/dev/storage/media/`。已有日常环境从旧版更新后，在仓库根目录执行 `python3 scripts/storefront_dev.py prepare`，再从 IDEA 重启 **AfterSalesApplication - Dev**。Flyway 会追加 V20，原账号仍可登录。坐席在「本店商品」展开商品后更新主图，也可通过顶部账号按钮编辑头像。顾客在「我的」更换头像，并可在本人订单及聊天中看到商品图。

日常环境可通过私有 `java-business-api/runtime/dev/config/media.properties` 单独切换商品图和头像的存储。原来的 **AfterSalesApplication - Dev** 启动项继续读取 `java.properties`，`prepare` 会保留这份私有覆盖配置。OSS 模式在覆盖文件设置 `after-sales.portal-media.storage=oss`，并用 `spring.config.import=file:<本机私有 OSS 环境文件的绝对路径>[.properties]` 导入凭证。该凭证文件只保留 `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET` 和可选的 `OSS_SESSION_TOKEN`。切换已有商品图或头像的环境前，需先将这些图片按原对象键复制到目标存储并校验读取。聊天照片有独立的存储开关，可共用上面的私有凭证导入。在同一份 `media.properties` 中加入下列设置，按实际私有 Bucket 和地域调整。

```properties
after-sales.chat-attachments.storage=oss
after-sales.chat-attachments.bucket=after-sale-agent
after-sales.chat-attachments.region=cn-beijing
```

切换前暂停上传，按 `media_chat_attachment.object_key` 将历史照片无覆盖复制到目标存储并回读核对内容，保留原键和数据库记录。重启 IDEA 的 **AfterSalesApplication - Dev** 后，5173 通过 Java 读写私有照片。新照片只写当前存储。回切本地前也要先补齐并核验新增照片，旧备份不会自动同步。

| 遇到的问题 | 从哪里检查 |
| --- | --- |
| 5173 还是旧的「演示客户」界面 | 查看 **AfterSalesApplication - Dev** 是否启用了 `dev` profile。重启后刷新 5173，以 `buyer-lin` 重新登录。 |
| 前端打开了，登录提示服务不可用或 API 返回 502 | 先打开 [Java 登录模式](http://127.0.0.1:8080/api/auth/mode)；连不上时检查 IDEA 的 Run 控制台。 |
| 可以登录，但历史或智能客服报错 | 打开 [Agent 健康检查](http://127.0.0.1:8000/health)，检查 VS Code 的 Agent 任务终端。 |
| 滑块加载失败 | 确认 Docker Desktop 的 S7 Redis 容器已启动，回环端口是 6379。 |
| 启动项提示端口已占用 | 在相应 IDE 中停止同端口的旧进程，再启动所需服务。 |
| Web 任务找不到 `npm` | 如果用 nvm，从已经执行 `nvm use` 的终端运行 `code .` 打开仓库。也可在该终端直接执行 `npm --prefix web run dev -- --port 5173 --strictPort`。 |

## 顾客多店订单联调

登录顾客可从自己的模拟订单打开店铺客服，查询订单或物流，从「客服消息」恢复会话。启用此阶段的独立部署使用 `AFTER_SALES_CUSTOMER_ORDERS_ENABLED=true`，需要登录模式、V14 和与该业务库配套的独立 Agent 状态。管理员创建坐席时选择一家店，也可在账号列表调店。顾客可从登记店铺的订单转人工，同店坐席共享等待记录，领取后由一人接待。调店时仍在接待的顾客回到原店等待队列。待确认退款以只读历史卡显示。

本机复跑使用已配置的 Java 21、仓库锁定的 Node、Agent 虚拟环境、本地 MySQL 8.4.13 镜像、Chrome 和 Playwright。先构建 Java JAR，再执行以下命令；将两个浏览器环境变量指向本机安装。启动器运行 Mock、创建独立库和两名模拟顾客。通过后访问终端打印的网址，用所示私有文件里的顾客账号登录。同目录的 `staff-login.txt` 保存本次管理员、两名青禾坐席、一名木川坐席和顾客的登录资料。可用 `--base-port` 指定连续三个端口的起点。

~~~bash
java-business-api/mvnw -f java-business-api/pom.xml -DskipTests package
export S6_CHROMIUM_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
export S6_PLAYWRIGHT_MODULE="$PWD/web/runtime/browser/node_modules/playwright"
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --serve
~~~

仅做验收时去掉 `--serve`。启动器退出时停止本次服务及数据库容器，运行目录和卷保留。旧的可点击静态原型仍位于 `/prototype/customer/`。

## 聊天照片

顾客在已登记店铺的订单会话中可上传一张 JPEG、PNG 或 WebP 照片，单张最多 5 MiB。照片保存到私有存储，本店负责该会话的坐席接入后可查看。Java 核对顾客订单和会话，校验实际格式、限制原始像素数与输出尺寸，重编码以清除原文件元数据。图片不进入模型，附件与会话一起恢复。按既有会话保留规则到期后，Java 先停止提供访问，再清理对象。

登录模式运行 V19 及以上迁移，且启用 `AFTER_SALES_CUSTOMER_ORDERS_ENABLED=true`。手动启动 Java 时可使用以下配置。OSS 凭证由 Java 启动环境或部署密钥管理器注入，环境变量名为 `OSS_ACCESS_KEY_ID` 和 `OSS_ACCESS_KEY_SECRET`，使用 STS 时还需 `OSS_SESSION_TOKEN`。Bucket 保持私有，RAM 仅授权业务前缀 `chat-attachments/*` 的对象读、写、删除。商品图、头像可在未来使用同一 Bucket 下各自的前缀与读权限策略。

~~~bash
export CHAT_ATTACHMENTS_ENABLED=true
export CHAT_ATTACHMENTS_STORAGE=oss
export CHAT_ATTACHMENTS_BUCKET=after-sale-agent
export CHAT_ATTACHMENTS_REGION=cn-beijing
~~~

无需访问 OSS 的验收沿用上面的浏览器环境变量和 Java 构建步骤，运行：

~~~bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --attachments --serve
~~~

### 独立 OSS 联调

无论日常 IDE 使用哪种存储，需要独立验证真实 OSS 时，从仓库根目录运行下面的独立入口。它使用与日常开发不同的端口、MySQL 库、Agent 会话和 `chat-attachments/smoke/<运行编号>/` 对象前缀。现有 5173、8080 和 8000 可以继续运行。

1. 在私有的 `agent/.env` 中设置 `OSS_ACCESS_KEY_ID` 和 `OSS_ACCESS_KEY_SECRET`。使用临时凭证时同时设置 `OSS_SESSION_TOKEN`。当前目标是北京地域 `cn-beijing` 的私有 Bucket `after-sale-agent`。
2. 确认 JDK 21、项目锁定的 Node 版本和 Docker Desktop 可用。以下示例把 Playwright 装在 Git 忽略的 `web/runtime/` 下，并使用 macOS 默认位置的 Chrome。已有 Playwright 或 Chrome 安装时，可将环境变量指向实际路径。

~~~bash
npm install --prefix web/runtime/browser playwright
export S6_PLAYWRIGHT_MODULE="$PWD/web/runtime/browser/node_modules/playwright"
export S6_CHROMIUM_EXECUTABLE="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
./java-business-api/mvnw -f java-business-api/pom.xml -DskipTests package
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py \
  --attachments --oss-attachment-env agent/.env --base-port 18530
~~~

脚本只将 OSS 字段注入验收用 Java，以一张合成图片验证上传、读取、跨店隔离和对象清理。顾客在转人工前发送照片。坐席接入后，脚本对比两端读取的图片字节，检查缩略图和大图解码、刷新重开及结束接待后的权限回收。成功时终端显示「两端照片、跨店隔离、重试与清理验收通过」，失败时可在终端提示的独立运行目录查看 `java.log` 中的 OSS 状态码和错误类别。脚本结束后会停止联调服务。若示例端口已占用，可把 `--base-port` 改为一组连续三个空闲端口的起点。

### 商品主图与头像联调

沿用上面的 Java 构建、Chrome 和 Playwright 环境变量。本地验收同时跑聊天照片回归，OSS 验收为每类上传一张合成图片。

~~~bash
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py \
  --product-media --attachments --base-port 18540
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py \
  --product-media --oss-media-env agent/.env --base-port 18560
~~~

OSS 仅访问 `product-images/smoke/<运行编号>/` 和 `user-avatars/smoke/<运行编号>/`，凭证需有对应对象的读、写和删除权限。两个验收命令均使用独立端口和数据库。

## 模拟购物与余额

用 AfterSalesApplication - Dev 启动 8080，Flyway V21 自动添加购物车、顾客余额和订单数量。顾客登录后进入[商城](http://127.0.0.1:5173/customer/#mall)，点商品右下角的加号，在[购物车](http://127.0.0.1:5173/customer/#cart)勾选并确认。每款商品生成一笔模拟订单，同款多件合并计价。下架商品可删除，不能结算。

「我的」显示模拟余额，初始值为 5000.00。要模拟余额不足，在 IDEA 的 Database 中选择日常库 `after_sales_storefront_dev`，打开 `user_customer`，按 `customer_id` 找到目标顾客，编辑 `simulated_balance` 为非负金额并提交，再刷新页面。修改前记下原值，测试结束后可手动恢复。

### 模拟配送与退款

日常库升级到 V24 后，新结算订单约 20 秒发货，运输、派送各约 30 秒，后台每 3 秒扫描一次。到「我的订单」展开进度查看模拟路线。送达后点击「确认收货」，再次确认才会签收。订单页约每 5 秒同步。

演示停滞退款时，在运输中点击「模拟停滞」。从该次事件起满 72 小时，进入本单客服会话申请退款，确认后由本店坐席领取审核。审核中锁定配送。通过后实付金额一次性退回「我的」模拟余额，配送终止。驳回后可以恢复运输。恢复会结束当前停滞计时。历史订单无扣款记录，保留原有审核流程，不补发余额。

验收可用本指南中的 `verify_customer_orders.py`（去掉 `--serve`），脚本只在独立库调整时间验证满 72 小时的场景。

## 本地目录迁移

以下步骤只适用于尚未迁移的旧机器。新安装使用上面的准备流程。

1. 保持共享容器和卷不变。备份开发库、IDE 设置、私有配置、原图和实验目录。停止本机应用写入后，用 SQLite 在线备份接口复制会话，检查 `PRAGMA integrity_check`。不可只拷贝一个正在写入的 SQLite 主文件。
2. 将 `work/s7/demo` 同卷迁入 `infra/dev/demo`，原路径保留指向新目录的相对符号链接，兼容既有 MySQL 密钥挂载。不要变更 Compose 名称、密钥内容或卷名。已有实例使用 `--infrastructure-only`，该模式不重建现有容器。健康检查仅验证登录和查询，还应另外确认开发库可读。
3. 复制旧 `work/storefront-dev/` 中的 `credentials.json` 和 `login.txt` 到 `infra/local/`，会话到 `agent/runtime/dev/checkpoints.sqlite`，本地照片与媒体到 `java-business-api/runtime/dev/storage/`。将媒体覆盖配置和私有 OSS 文件移入 Java 的 `runtime/dev/config/`，更新其导入路径。旧库需保留原口令。核对自定义项后生成或迁移 `java.properties`，删除其 `spring.profiles.active`，以模块的 `dev` 配置组为准。
4. 若旧虚拟环境指向 `work/tooling/`，先安装锁定版本的 Python，再用 `uv sync --project agent --frozen` 重建虚拟环境。离线分词器放到 `agent/runtime/dev/tokenizers/`。旧评测目录按原相对层级存入 `experiments/work/`，保留原始摘要、用量账本和停止证据。不得改写冻结清单或借迁移重新派发付费评测。
5. 用 README 的启动命令验证登录模式、Mock 健康检查与前端代理，对比数据库行数、会话和文件哈希。回退时先停写并另存新数据，再恢复原版本和相应配置。若切换后已产生新记录，先对账，不用旧快照直接覆盖。
