# Java 配置速查表

2026-12-15 · [下载 CSV 表格](JAVA_CONFIGURATION.csv) · [返回架构说明](ARCHITECTURE.md)

以下路径以 `java-business-api/` 为起点。改本机设置后重启 Java。配置快照不能证明当前进程已重启或连接成功。

## 先按启动方式找入口

| 运行方式 | 激活的 Profile | 数据源 | 功能 |
|---|---|---|---|
| 内存演示 | 不指定 | 无，排除 JDBC 自动配置 | 内存业务，Flyway 关闭 |
| IDEA 的 Storefront Dev 或 Maven 的 dev | dev + business-mysql | runtime/dev/config/java.properties | 店铺开发、MySQL 业务、Flyway、知识库 |
| MySQL 演示 | business-mysql | 演示脚本导出的 MYSQL_* | MySQL 业务、Flyway、FAQ 配置 |
| 持久化验证 | persistence-smoke | 验证脚本导出的 MYSQL_* | 验证服务、Flyway，不激活业务模式 |

IDEA 以 Java 模块为工作目录，VM 参数为 `-Dspring.profiles.active=dev`。从仓库根目录启动的等价命令如下。

```sh
(cd java-business-api && ./mvnw spring-boot:run -Dspring-boot.run.profiles=dev)
```

### 按修改目的找文件

| 文件 | 管理范围 | 提交 Git |
|---|---|---|
| [application.yml](../java-business-api/src/main/resources/application.yml) | 通用默认值、dev 分组、内存模式 JDBC 排除条件 | 是 |
| [application-dev.yml](../java-business-api/src/main/resources/application-dev.yml) | 引入本机文件、文档和检索默认值 | 是 |
| [application-business-mysql.yml](../java-business-api/src/main/resources/application-business-mysql.yml) | 引入 mysql.yml、配置 FAQ | 是 |
| [application-persistence-smoke.yml](../java-business-api/src/main/resources/application-persistence-smoke.yml) | 仅引入 mysql.yml，独立验证 | 是 |
| [mysql.yml](../java-business-api/src/main/resources/mysql.yml) | 两种 MySQL 模式共用的连接池、迁移、字段映射。仅非 dev 加载演示连接参数 | 是 |
| runtime/dev/config/java.properties | dev 必需。连接地址、账号、密码、登录、服务端口、Agent 地址、媒体目录 | 否 |
| runtime/dev/config/knowledge.properties | dev 可选。覆盖知识库索引模式、集合和回答开关 | 否 |
| runtime/dev/config/media.properties | 本机 java.properties 可选导入，覆盖媒体存储方式 | 否 |
| runtime/dev/config/oss-media.env | 当前 media.properties 导入的 OSS 凭据文件。保留该导入时必须提供 | 否 |
| 仓库根目录的 .env.mysql 或 MYSQL_ENV_FILE 指定的文件 | 演示和验证脚本读取。写入测试必须指定隔离库 | 否 |

本机开发库为 `127.0.0.1:3309/after_sales_storefront_dev`。dev 不读取 mysql.yml 的演示连接段。请在 java.properties 同时配置 spring.datasource.url、username 和 password。命令行参数及 SPRING_DATASOURCE_URL 等直接覆盖项仍可能改变实际连接。演示脚本可用 MYSQL_HOST_PORT 和 MYSQL_DATABASE 组合出 MYSQL_JDBC_URL，单独启动非 dev 的 MySQL 模式须提供 MYSQL_PASSWORD，已移除仓库中的兜底密码。

当前本机采用 sa-token 和 Redis 验证码，客户订单已开启，聊天附件走本地，门户媒体由 media.properties 覆盖为 OSS。文档使用 store-live 和 shop_rag_live_v1，已启用文档回答。未提供可选知识库覆盖时，dev 回到 fake 索引且回答默认关闭。FAQ 同步、文档检索和文档回答分别控制。真实模型、Embedding 密钥由 Agent 单独管理。

## 逐项配置表

各表列出项目 YAML 和 Java 显式读取的应用参数。默认值按来源分别列出，空值表示未设置。环境变量列仅列项目显式引用的变量。密钥和内部令牌不展示值。Spring 框架自身的全部可选参数不在此表范围内。

### application.yml

| 配置项 | 默认值或说明 | 显式环境变量 |
|---|---|---|
| `server.port` | 8080 | — |
| `server.address` | 127.0.0.1 | — |
| `spring.profiles.group.dev` | business-mysql | — |
| `spring.application.name` | after-sales-business-api | — |
| `spring.flyway.enabled` | false | — |
| `agent.base-url` | http://127.0.0.1:8000 | PYTHON_AGENT_URL |
| `after-sales.chat-attachments.enabled` | false | CHAT_ATTACHMENTS_ENABLED |
| `after-sales.chat-attachments.storage` | oss | CHAT_ATTACHMENTS_STORAGE |
| `after-sales.chat-attachments.bucket` | after-sale-agent | CHAT_ATTACHMENTS_BUCKET |
| `after-sales.chat-attachments.region` | cn-beijing | CHAT_ATTACHMENTS_REGION |
| `after-sales.chat-attachments.local-root` | work/chat-attachments | CHAT_ATTACHMENTS_LOCAL_ROOT |
| `after-sales.customer-orders.enabled` | false | AFTER_SALES_CUSTOMER_ORDERS_ENABLED |
| `after-sales.portal-media.enabled` | false | PORTAL_MEDIA_ENABLED |
| `after-sales.portal-media.storage` | local | PORTAL_MEDIA_STORAGE |
| `after-sales.portal-media.bucket` | after-sale-agent | PORTAL_MEDIA_BUCKET |
| `after-sales.portal-media.region` | cn-beijing | PORTAL_MEDIA_REGION |
| `after-sales.portal-media.local-root` | work/portal-media | PORTAL_MEDIA_LOCAL_ROOT |
| `after-sales.portal-media.smoke-run` | 空 | PORTAL_MEDIA_SMOKE_RUN |
| `after-sales.auth.mode` | demo | AFTER_SALES_AUTH_MODE |
| `after-sales.auth.internal-token` | 私有，勿提交 | AFTER_SALES_INTERNAL_TOKEN |
| `after-sales.auth.admin-username` | admin | AFTER_SALES_ADMIN_USERNAME |
| `after-sales.auth.admin-password` | 私有，勿提交 | AFTER_SALES_ADMIN_PASSWORD |
| `after-sales.auth.secure-cookie` | false | AFTER_SALES_SECURE_COOKIE |
| `after-sales.auth.captcha.enabled` | true | AFTER_SALES_AUTH_CAPTCHA_ENABLED |
| `after-sales.auth.captcha.type` | SLIDER | AFTER_SALES_AUTH_CAPTCHA_TYPE |
| `after-sales.auth.captcha.ticket-ttl-seconds` | 120 | AFTER_SALES_AUTH_CAPTCHA_TICKET_TTL_SECONDS |
| `after-sales.auth.captcha.store` | local | AFTER_SALES_AUTH_CAPTCHA_STORE |
| `after-sales.auth.captcha.redis.host` | 127.0.0.1 | AFTER_SALES_AUTH_CAPTCHA_REDIS_HOST |
| `after-sales.auth.captcha.redis.port` | 6379 | AFTER_SALES_AUTH_CAPTCHA_REDIS_PORT |
| `after-sales.auth.captcha.redis.timeout-ms` | 300 | AFTER_SALES_AUTH_CAPTCHA_REDIS_TIMEOUT_MS |
| `after-sales.auth.captcha.redis.key-prefix` | after-sales:captcha | AFTER_SALES_AUTH_CAPTCHA_REDIS_KEY_PREFIX |
| `sa-token.timeout` | 28800 | — |
| `sa-token.token-style` | random-64 | — |
| `sa-token.is-share` | false | — |
| `spring.autoconfigure.exclude` | 非业务、非验证模式排除 DataSourceAutoConfiguration | — |

### application-dev.yml

| 配置项 | 默认值或说明 | 显式环境变量 |
|---|---|---|
| `spring.config.import` | file:./runtime/dev/config/java.properties, optional:file:./runtime/dev/config/knowledge.properties | — |
| `knowledge.enabled` | true | — |
| `knowledge.index.enabled` | true | — |
| `knowledge.index.mode` | fake | — |
| `knowledge.index.collection` | knowledge_k2_verify_storefront_dev | — |
| `knowledge.search.enabled` | true | — |
| `knowledge.search.intent-terms` | 资料,说明,材料,规格,参数,政策,保养,清洁,维护,使用,质保,保修,退换,运费,尺寸,材质,安装,配对,连接,充电 | — |

### application-business-mysql.yml

| 配置项 | 默认值或说明 | 显式环境变量 |
|---|---|---|
| `spring.config.import` | classpath:mysql.yml | — |
| `faq.index.sync-enabled` | false | FAQ_INDEX_SYNC_ENABLED |
| `faq.index.model` | text-embedding-v4 | FAQ_EMBEDDING_MODEL |
| `faq.index.dimension` | 1024 | FAQ_EMBEDDING_DIMENSION |
| `faq.index.collection` | after_sales_faq_managed_v1 | FAQ_COLLECTION_NAME |
| `faq.index.poll-ms` | 1000 | — |

### application-persistence-smoke.yml

| 配置项 | 默认值或说明 | 显式环境变量 |
|---|---|---|
| `spring.config.import` | classpath:mysql.yml | — |

### mysql.yml

| 配置项 | 默认值或说明 | 显式环境变量 |
|---|---|---|
| `spring.datasource.hikari.initialization-fail-timeout` | -1 | — |
| `spring.datasource.hikari.minimum-idle` | 0 | — |
| `spring.flyway.enabled` | true | — |
| `spring.flyway.locations` | classpath:db | — |
| `mybatis-plus.configuration.map-underscore-to-camel-case` | true | — |

### mysql.yml（非 dev）

| 配置项 | 默认值或说明 | 显式环境变量 |
|---|---|---|
| `spring.datasource.url` | jdbc:mysql://127.0.0.1:3307/after_sales_demo（查询参数见文件） | MYSQL_JDBC_URL |
| `spring.datasource.username` | after_sales_app | MYSQL_USER |
| `spring.datasource.password` | 私有，勿提交 | MYSQL_PASSWORD |

### Java 代码中的补充项

| 配置项 | 默认值或说明 | 来源类 |
|---|---|---|
| `after-sales.chat-attachments.cleanup-ms` | 60000 | ChatAttachmentCleanup.java |
| `after-sales.chat-attachments.object-prefix` | chat-attachments/ | ChatAttachmentService.java |
| `after-sales.portal-media.cleanup-ms` | 60000 | PortalMediaCleanup.java |
| `refund.expiry.enabled` | true | RefundExpiryWorker.java |
| `refund.expiry.poll-ms` | 30000 | RefundExpiryWorker.java |
| `knowledge.index.poll-ms` | 1000 | KnowledgeIndexWorker.java |
| `knowledge.redis.enabled` | false | KnowledgeParentCache.java |
| `knowledge.redis.host` | 127.0.0.1 | KnowledgeParentCache.java |
| `knowledge.redis.port` | 6379 | KnowledgeParentCache.java |
| `knowledge.redis.ttl-seconds` | 1800 | KnowledgeParentCache.java |
| `knowledge.redis.jitter-seconds` | 120 | KnowledgeParentCache.java |
| `knowledge.redis.timeout-ms` | 200 | KnowledgeParentCache.java |
| `knowledge.poll-ms` | 1000 | KnowledgeParseWorker.java |
| `knowledge.search.synonyms-json` | {} | KnowledgeSearchSettings.java |
| `knowledge.search.max-parent-characters` | 24000 | KnowledgeSearchSettings.java |
| `knowledge.answer.enabled` | false | KnowledgeSearchSettings.java |
| `knowledge.multihop.enabled` | false | KnowledgeSearchSettings.java |
| `knowledge.search.scope-description` | 本店已发布资料与售后服务 | KnowledgeSearchSettings.java |
| `knowledge.search.scope-subjects` | 空 | KnowledgeSearchSettings.java |
| `knowledge.search.aspect-terms-json` | 材料、洗护、晾干、尺寸、政策词表 | KnowledgeSearchSettings.java |
| `knowledge.storage-path` | ./data/knowledge-originals | KnowledgeSettings.java |
| `knowledge.scope-id` | default-store | KnowledgeSettings.java |
| `knowledge.max-bytes` | 10485760 | KnowledgeSettings.java |
| `knowledge.max-characters` | 500000 | KnowledgeSettings.java |
| `knowledge.max-blocks` | 1000 | KnowledgeSettings.java |
| `OSS_ACCESS_KEY_ID` | OSS 模式必填 | PortalMediaConfig.java |
| `OSS_ACCESS_KEY_SECRET` | OSS 模式必填 | PortalMediaConfig.java |
| `OSS_SESSION_TOKEN` | 临时凭据可选 | PortalMediaConfig.java |
