# 商品图与账号头像接入方案

2026-12-11，C118 已确认。日常 5173 默认使用本地存储，独立验证真实 OSS 后将功能接入 5173。

## 功能与权限

| 功能 | 建议范围 | 读写规则 |
| --- | --- | --- |
| 商品主图 | 坐席从「本店商品」展开详情，选择、预览、更换或移除单张主图。顾客在订单列表、聊天顶部、订单卡片和本店订单中查看。 | Java 从坐席账号核对当前店铺，更新时校验商品版本。顾客通过自己订单的图片入口查看，商品下架后仍可查看已购商品图。 |
| 账号头像 | 顾客从「我的」更换或移除本人头像，顶部同步显示。坐席从工作台账号区更换本人头像。 | 由登录身份决定头像归属，接口无目标账号参数。首版显示在本人页面，头像缺失或加载失败时显示现有默认图标。 |

当前商品和订单通过 `photo_key` 映射内置图片。建议为订单明细追加可空的 `product_id`，新夹具显式关联商品，存量演示订单只补齐能核实的对应关系。已关联订单展示商品当前主图，订单名称、规格和金额继续取订单数据。未关联的旧订单和未上传的商品沿用内置图或占位图。

## 存储与切换

- 复用 `ObjectStorage`、OSS Java SDK V2 和实际解码、尺寸限制、重编码逻辑。Java 通过同源接口授权读取图片，MySQL 保存资源绑定、对象键、媒体类型和清理状态。头像按较小尺寸输出。
- 使用私有 Bucket `after-sale-agent` 和地域 `cn-beijing`。商品图使用 `product-images/`，头像使用 `user-avatars/`，独立验收分别使用其中的 `smoke/<运行编号>/`。真实联调需要这两个测试前缀的对象读、写、删除权限。
- 替换时先保留旧图，写入新对象后重查归属与版本，在同一数据库事务切换绑定。替换成功后异步清理旧对象，失败或超时由持久记录驱动重试。新图使用带版本的图片地址。
- 新图片有各自独立的配置。日常模式写入 Git 忽略的 `java-business-api/runtime/dev/storage/media/`。OSS 验收使用不同端口、数据库和 Agent 状态，只将私有 `agent/.env` 中的 OSS 字段注入联调 Java。聊天附件继续走原有配置。

## 文件影响

| 区域 | 修改现有文件 | 计划新增 |
| --- | --- | --- |
| Java 存储与配置 | `ChatAttachmentConfig.java`、`ChatAttachmentImage.java` 及调用方、`application.yml` | `LocalObjectStorage.java`、`PortalMediaConfig.java`、`StaticImage.java` |
| Java 接口与权限 | `ShopProductController.java`、`ShopProducts.java`、`PortalController.java`、`PortalAccounts.java`、`PortalAccessFilter.java` | `PortalMediaController.java`、`PortalMediaService.java`、`PortalMediaCleanup.java` |
| MySQL | `java-business-api/src/main/resources/db/migrations.sql` 追加 V20，包含媒体记录、商品和头像绑定、可空的订单商品关联 | 沿用现有 Flyway 迁移组织方式 |
| Vue | `web/src/ShopProductDesk.vue`、`web/src/customer/CustomerPortal.vue`、`web/src/App.vue`。订单卡和聊天复用现有图片数据入口 | `web/src/AccountAvatar.vue` |
| 启动与验收 | `scripts/storefront_dev.py`、`scripts/fixtures/customer-orders/orders.sql`、`scripts/verify_customer_orders.py`、`README.md` | `scripts/verify_product_media.cjs` 和媒体权限与生命周期的 Java 回归用例 |

## 实施和验收

1. 追加 V20 并完成本地读写。在独立库验证 V19 升级、旧订单图片、预览、更换、移除、刷新恢复、旧版本冲突，以及跨店、跨订单、跨账号权限。
2. 用每类一张合成图片做独立 OSS 联调，验证上传、Java 读取、越权拒绝和清理回执。复跑聊天照片用例覆盖共用存储和图片处理的回归。
3. 联调通过后将新版 Java 和 Vue 接到日常 5173，沿用店铺开发库、账号和本地存储。用日常账号确认「本店商品」和「我的」可用。

## 实施与验收记录

商品图片读写由 `PortalMediaController` 提供，原商品控制器继续提供清单和上下架。Vue 新增共用的 `ManagedImage.vue` 与 `MediaEditor.vue`，订单列表、订单卡及聊天布局使用同一图片回退逻辑。

- 本地独立库 `6d4a4b2b-3804-48c9-a3d0-d9012804b225` 通过桌面坐席商品图、手机顾客商品图与头像、坐席本人头像、刷新恢复、重复版本、跨店跨单跨账号、非法图片、清理及 V19 聊天照片回归。独立升级库 `8c57126f-7703-4103-8928-638929c76fda` 从 V19 升到 V20，三笔可核实订单完成关联，一笔旧款订单保留内置图键。
- OSS 运行 `3fd8551e-2ae7-49e8-b3fe-cb3d595682cc` 对北京 `after-sale-agent` 两个测试前缀分别上传一张合成图。授权读取、越权拒绝和对象删除回执通过，运行服务已停止。
- Java 目标测试 11 项及 Vue 构建通过。日常 IDEA 后端已重启，Flyway 迁移到 V20，原六个体验账号和四笔商品关联均可查。5173 保持滑块登录，商品图与头像使用本地存储。登录后的图片流程在独立 Chrome 验收取证。

### 日常环境切换到 OSS

2026-12-11 用户明确批准在原 `AfterSalesApplication` 内把商品图和头像切到北京 `after-sale-agent`，保留本地聊天照片。选用私有 `media.properties` 覆盖存储，并从 `agent/.env` 提取 OSS 专用字段供 Java 加载。切换前核对商品图和头像绑定均为零，保留一张本地聊天照片及内置商品图。实际运行的 Java 环境已核实为商品图与头像 OSS、聊天照片本地。用正式对象前缀各上传一张合成图片，逐字节读回并删除。通过 5173 确认登录、订单入口和三张内置商品图可达。
