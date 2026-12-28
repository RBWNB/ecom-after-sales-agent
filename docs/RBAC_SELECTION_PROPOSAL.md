# 轻量用户权限（RBAC）选型建议

**当前方案：C88 采用 Sa-Token。** 2026-11-20 的技术比较和 C87 的实施建议保留在前 13 节。当前代码与验证见[第 14 节](#14-sa-token-实现与验证)。

## 1. 结论摘要

| 位置 | 方案 | 理由 |
|---|---|---|
| 推荐主线 | **Spring Security 6 + 自签 JWT** | 与 Spring Boot 3.5.16 同版本线，不引入第三方框架；认证/角色/方法级校验是官方能力，答辩时不需要解释“为什么选这个框架” |
| 快速替代 | **Sa-Token 1.46.0**（19.1k stars，Apache-2.0） | 代码量约为前者的 1/3；多账号体系天然贴合“客户 / 员工”两套身份；中文文档完整 |
| 不建议 | Keycloak、Casdoor | 独立 IAM 服务 + 独立数据库 + 管理控制台，属于“上一套系统”，不是“轻量区分” |
| 不建议 | OpenFGA、SpiceDB、Permify | 关系型（Zanzibar）授权，解决的是“把某个文档共享给某个人”，本项目没有这种授权图 |
| 仅作参考 | RuoYi-Vue-Plus、eladmin、JeecgBoot、vhr | 整站脚手架/教学项目，集成会替换现有 Vue 单页与 Java 分层，与“在当前仓库增量开发”冲突 |

**一句话判据**：如果权限规则能用三四个 `if` 说清，就不要引入授权引擎。本项目属于这一类。

## 2. 现状事实（2026-11-20 代码核对）

| 事实 | 位置 |
|---|---|
| 无任何认证依赖（pom 只有 webflux/validation/mybatis-plus/mysql/flyway） | `java-business-api/pom.xml` |
| 聊天与恢复入口硬编码 `demo-user` 和固定订单；客户端传入的身份字段被丢弃 | `controller/AgentProxyController.java` |
| 会话入口同样硬编码，目录/详情固定查询演示身份 | `controller/AgentSessionController.java` |
| FAQ 维护身份固定 `demo-maintainer`；坐席工作台没有坐席身份 | `service/faq/FaqTransaction.java`、`TicketController.java` |
| Python 的 `/agent/*`、`/internal/faq-index/sync` 无鉴权；Java→Python 无服务凭据 | `agent/src/after_sales_agent/api.py`、`config/HttpClientConfig.java` |
| Web 无 vue-router、无登录页，靠 `v-if` 在两个视图间切换 | `web/src/App.vue`、`web/src/main.js` |
| 已有 `customer_account(customer_id, display_name, status, created_at)` 可作客户主体锚点；`sys_operation_log` 可作审计载体 | `V3__create_after_sales_business_tables.sql` |

已有边界要保留：客户端伪造的 `user_id`/`order_id`/金额在 Java 侧被覆盖，这条不能被新方案削弱。

## 3. 范围：只做 RBAC 的 20%

| 要做 | 不做 |
|---|---|
| 登录、登出、会话有效期 | 注册、找回密码、邮箱/短信验证 |
| 4 个角色的功能准入 | 菜单权限树、按钮级权限、权限配置界面 |
| 客户只能访问自己的订单/会话/退款 | 组织架构、部门数据权限、审批流 |
| 坐席推进工单、跨用户查看（带审计） | 多租户、SSO、OAuth2 授权服务器 |
| 维护者 FAQ 增删 | 动态权限热更新、权限版本回滚 |

C46 的三项差距需要的是“身份 + 角色 + 数据归属 + 审计”，不需要权限平台。把这点写进论文反而更好解释。

## 4. 三层职责不能混

1. **认证**：你是谁。JWT/会话，本层新增。
2. **角色权限**：你能用哪些功能。`CUSTOMER`/`AGENT`/`MAINTAINER`/`ADMIN`，本层新增。
3. **数据归属与业务规则**：这笔订单是不是你的、退款资格够不够、模型能不能直接提交退款。

第 3 层已经实现（退款预检的 `user_id` 归属校验、会话 owner 核对、Python 核对目录归属、FAQ 删除的权威来源复核），**RBAC 不能替代也不能削弱它**。反过来，第 3 层也不能当中做权限：角色是 `AGENT` 不代表能推进任意工单，仍要按分配关系判断。

论文里建议按这三层叙述，评审最容易问的“模型会不会越权”就能直接对应到第 3 层已有的证据。

## 5. GitHub 候选对比

star 为 2026-11-20 GitHub API 实测，只代表社区热度，不代表适配度；同一项目在 Gitee/镜像的计数可能不同。

| 项目 | stars | 语言/许可 | 定位 | 适配结论 |
|---|---|---|---|---|
| [dromara/Sa-Token](https://github.com/dromara/Sa-Token) | 19,127 | Java / Apache-2.0 | 轻量认证鉴权框架（登录、权限、SSO、JWT、多账号体系） | **备选主线**。有 `sa-token-reactor-spring-boot3-starter`，WebFlux 可用 |
| [apache/casbin](https://github.com/apache/casbin) | 20,504 | Go / Apache-2.0 | 模型化授权（ACL/RBAC/ABAC） | 仅当策略要外置、要 ABAC 或 Java+Python 共用一套模型时值得；主库是 Go，Java 用 [casbin-jcasbin](https://github.com/apache/casbin-jcasbin)（2,652） |
| [spring-projects/spring-security](https://github.com/spring-projects/spring-security) | 9,667 | Java / Apache-2.0 | 官方安全框架 | **推荐主线**。star 数低估实际使用量，Spring Boot 3.5 自带同版本线 |
| [keycloak/keycloak](https://github.com/keycloak/keycloak) | 37,973 | Java / Apache-2.0 | 完整 IAM、SSO、OIDC 授权服务器 | 不适合。独立服务 + 独立库 + 控制台，运维成本远超需求 |
| [casdoor/casdoor](https://github.com/casdoor/casdoor) | 14,911 | Go / Apache-2.0 | IAM + 管理界面 | 不适合。能力比 Keycloak 轻，但仍是独立服务 |
| [openfga/openfga](https://github.com/openfga/openfga) | 6,163 | Go / Apache-2.0 | Zanzibar 关系授权 | 不适合。为“资源间关系”设计，本项目是角色 + 范围 |
| [authzed/spicedb](https://github.com/authzed/spicedb) | 7,229 | Go / Apache-2.0 | 同上 | 不适合 |
| [Permify/permify](https://github.com/Permify/permify) | 5,975 | Go / AGPL-3.0 | 同上 | 不适合，且 AGPL 对分发有额外义务 |
| [dromara/RuoYi-Vue-Plus](https://github.com/dromara/RuoYi-Vue-Plus) | 2,882 | Java+Vue / MIT | 多租户后台脚手架（内含 Sa-Token + RBAC） | 读代码可以，不集成 |
| [elunez/eladmin](https://github.com/elunez/eladmin) | 21,898 | Java+Vue / Apache-2.0 | 后台脚手架，含菜单/按钮/数据权限 | 读代码可以，不集成 |
| [jeecgboot/JeecgBoot](https://github.com/jeecgboot/JeecgBoot) | 48,535 | Java+Vue / Apache-2.0 | 低代码平台 | 范围过大 |
| [lenve/vhr](https://github.com/lenve/vhr) | 28,012 | Java+Vue / 无许可文件 | Spring Security + Vue 的 RBAC 教学项目 | 只作 Spring Security 配法的参考 |

## 6. 推荐方案 A：Spring Security 6 + 自签 JWT

### 6.1 依赖

```xml
spring-boot-starter-security
spring-boot-starter-oauth2-resource-server   <!-- 带 nimbus-jose-jwt，用于签发与校验 HS256 -->
```

不引入外部授权服务器：密钥放配置/环境变量，自己签发。

### 6.2 表（V8 迁移，沿用现有 MySQL 与 Flyway 约定）

轻量版本只要三张表，权限点先用常量枚举，不上 `sys_permission`：

```sql
CREATE TABLE sys_user (
    user_id       VARCHAR(64)  NOT NULL,
    username      VARCHAR(64)  NOT NULL,
    password_hash VARCHAR(100) NOT NULL,   -- BCrypt
    user_type     VARCHAR(24)  NOT NULL,   -- CUSTOMER/AGENT/MAINTAINER/ADMIN
    customer_id   VARCHAR(64)  NULL,       -- CUSTOMER 关联 customer_account
    status        VARCHAR(16)  NOT NULL,
    created_at    DATETIME(6)  NOT NULL,
    PRIMARY KEY (user_id),
    UNIQUE KEY uk_sys_user_username (username),
    CONSTRAINT fk_sys_user_customer FOREIGN KEY (customer_id)
        REFERENCES customer_account (customer_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE sys_role (
    role_code VARCHAR(32) NOT NULL,
    role_name VARCHAR(64) NOT NULL,
    PRIMARY KEY (role_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE sys_user_role (
    user_id   VARCHAR(64) NOT NULL,
    role_code VARCHAR(32) NOT NULL,
    PRIMARY KEY (user_id, role_code),
    CONSTRAINT fk_sys_user_role_user FOREIGN KEY (user_id) REFERENCES sys_user (user_id),
    CONSTRAINT fk_sys_user_role_role FOREIGN KEY (role_code) REFERENCES sys_role (role_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

`user_type` 与 `sys_user_role` 并存看似冗余：前者决定“是哪套主体的登录”（客户还是员工），后者允许员工兼任角色。如果确定不做兼岗，可以只留 `user_type`，把角色表砍掉——这是本项目最轻的形态，建议先按三表设计但不急着用满。

### 6.3 令牌

- HS256 自签，`sub`=user_id、`utype`、`roles`、`cid`（客户 ID）、`exp` 2 小时。
- 首版不做 refresh token，过期重新登录；坐席端可放宽到 8 小时。
- 令牌只放标识，不放业务数据；Java 每次按 `user_id` 从库里取状态，禁用的用户立即失效。

### 6.4 拦截点

- `SecurityWebFilterChain`：白名单 `/api/auth/login`、`/actuator/health`、静态资源；其余 `authenticated()`。
- 角色用 `pathMatcher` 或方法级 `@PreAuthorize("hasRole('AGENT')")`。
- **WebFlux 陷阱（重要）**：本项目的阻塞 JDBC 调用被调度到 `jdbc-blocking` 线程池，`SecurityContextHolder` 是 ThreadLocal，不会自动带过去。因此：
  - 角色注解放在返回 `Mono`/`Flux` 的入口（Controller），不要放在被调度到阻塞池的 Service 方法上；
  - 数据归属校验一律**显式传参** `actorId`/`actorType`，不要在 Service 内部读上下文；
  - 需要往 Python 转发时，在入口处把身份取出、作为参数传下去，而不是在异步链里回读。

### 6.5 数据归属

- 客户查询统一追加 `customer_id = actor.customerId`，不接受客户端传入的 `customer_id`。
- 跨用户查看必须走单独的 Service 方法（`requireRole(AGENT/ADMIN)`），并写 `sys_operation_log`：谁、在什么时间、看了哪个客户的哪条会话。
- 坐席推进工单要先判断分配关系，角色不等于可操作任意工单。

### 6.6 前端

- 新增登录视图 + 一个 `auth.js` 存 token（内存 + `sessionStorage` 二选一，选一个写清理由）。
- 按 `user_type` 显隐入口：客户只进聊天，坐席进工作台，维护者进 FAQ 页，管理员进用户管理。
- 不做路由权限树。现有 Web 没有 vue-router，加登录**不必**先引入路由；等管理页多到三个以上再考虑。

### 6.7 服务间

- Java→Python 增加 `X-Service-Token`（共享密钥，常量时间比较），Python 校验后**覆盖**请求体里的 `user_id`/`order_id`。
- 生产部署时 Python 的 8000 端口不对外暴露，只允许 Java 容器访问。
- 这条与用户 RBAC 独立，但公开部署（U11）前必须补，否则绕过 Java 直接打 Python 就能伪造身份。

## 7. 方案 B：Sa-Token（如果不想写 JWT 那一段）

- 依赖 `cn.dev33:sa-token-reactor-spring-boot3-starter`（1.46.0 已确认存在该模块）。
- 路由级校验用 `SaReactorFilter`；注解校验需额外引入 AOP 支持，建议先做一次最小验证再铺开。
- **多账号体系**正好对应“客户”和“员工”两套登录：自定义 `StpLogic` 子类，`@SaCheckRole(type = "staff", value = "AGENT")`，1.46.0 的注解已支持 `type` 属性。
- 省掉的部分：JWT 编解码、续期、踢人下线、会话查询、密码加密工具。
- 代价：多一个第三方依赖；WebFlux 场景的社区案例明显少于 Servlet；答辩需要说明选型理由。
- 换取的是实现量：整体大约是方案 A 的 1/3。

选择规则：

| 你的偏好 | 选 |
|---|---|
| 论文强调“标准、官方、无额外框架”，时间充足 | Spring Security |
| 想一周内落地，代码越少越好 | Sa-Token |
| 权限规则要外部化、要 ABAC（金额/时段/部门）、Python 也要判权 | 加 Casbin，但认证仍用上面两者之一 |

## 8. 什么时候才值得上更重的方案

- **Casbin**：策略要能不改代码、不重启就改；规则涉及属性（金额阈值、时间窗）；Java 与 Python 需要共用一套 `model.conf`。代价是多一个策略文件和一次同步设计。
- **Keycloak / Casdoor**：要多应用 SSO、要接企业目录、要社交登录、要给别人发 OAuth2 授权。代价是独立服务、独立库、备份与升级。
- **OpenFGA / SpiceDB**：资源是层级结构（团队→项目→文档），需要“共享给某人”“可传递的可见性”。本项目没有这层关系。
- 判断标准不是 star 数，而是：**权限规则会不会在毕业前改三次以上**。会，才考虑外置；不会，写死在 Service 里最好维护。

## 9. 与 S1—S6 现有资产的兼容约束

这一条比选型本身更重要，现有证据链全部依赖固定演示身份：

- 所有脚本、浏览器取证、S6 题单都假定 Java 注入 `demo-user` + 固定订单。
- 方案必须提供 `app.security.mode=demo|jwt`，**默认 `demo`**。demo 模式保留当前写死身份的行为，jwt 模式才要求登录。
- Python 接口契约不变；`X-Service-Token` 校验在 demo 模式可关闭。
- 现有测试不改断言；越权用例单独一组，不混进已有 400+ 项里。
- 部署配置要强制 `jwt`，不能把 demo 模式带进公开环境；这一点写进部署文档而不是代码注释。
- 开关本身是风险：两套身份来源并存，必须有一个启动日志或健康检查端点能看出当前处于哪一模式。

## 10. 验收清单（以越权为主）

| 用例 | 期望 |
|---|---|
| 未登录访问业务接口 | 401 |
| 客户 A 查客户 B 的会话/订单 | 403 或 404（不泄漏存在性） |
| 客户伪造 `user_id`/`order_id` | 被 Java 覆盖，落库为真实身份 |
| 坐席推进未分配工单 | 403 |
| 维护者调用用户管理接口 | 403 |
| 管理员跨用户查看会话 | 通过，且 `sys_operation_log` 有记录 |
| 直接请求 Python 8000 无服务令牌 | 401 |
| 禁用账号持旧令牌 | 401（每次请求查状态） |
| demo 模式下 S1—S6 回归 | 不退化 |

## 11. 待确认问题

1. 管理员是否单列角色，还是复用“维护者”？（U01 未定）
2. 坐席是“按工单分配”还是“全员可见所有工单”？前者要加 `assigned_agent_id`。
3. 跨用户查看是否要求填写查看理由、是否要二次确认？
4. 是否允许客户注册，还是只由管理员建号？（影响是否要做注册页）
5. U11 的部署形态：是否只有一台机器、Python 是否只在内网？
6. 是否接受 `demo`/`jwt` 双模式？如果要求“直接切成真实登录、不保留演示身份”，需要同步重做 S1—S6 的取证脚本，成本要单独评估。

## 12. 建议的落地顺序

1. 先补服务间令牌（改动最小，独立于用户体系，立刻消除“直连 Python”漏洞）。
2. 再补 `sys_user` 三表与登录接口，`demo` 模式不动。
3. 然后是角色拦截 + 数据归属校验，按 `CUSTOMER → AGENT → MAINTAINER → ADMIN` 的顺序逐个启用。
4. 管理页最后做，它依赖前三步。

每一步都保留旧路径可用，避免一次性切断答辩主线。

## 13. 毕业交付实施切片（待确认）

当前 Java 聊天和历史入口使用同一个固定演示身份，会话归属与公开事件保存在 Python。坐席可用现有工单列表推进状态，MySQL 已有客户主体及操作审计。按赶进度的顺序，建议先在独立 MySQL 模式验证 Java 身份和单次跨用户查阅，再接管理页面。

| 顺序 | 最小范围建议 | 验收 |
| --- | --- | --- |
| 1. Java 登录与权限 | 沿用本文的 Spring Security 方案。客户、坐席、管理员按已有业务入口授权，FAQ 维护继续使用已有独立维护者身份。登录态和服务调用凭据在服务器端核验；现有演示模式继续用于 S1–S6 回归。 | 建立两个独立客户和一个管理员。客户只能读取本人订单和会话；跨用户管理接口及直接传入其他客户标识均无法越权。 |
| 2. 用户和坐席管理 | 管理员可列表、创建、启用或禁用客户与坐席账号；客户关联现有业务主体。坐席复用当前共享工单队列及状态流转。 | 禁用后旧登录态失效，历史记录保留；客户无法进入坐席和账号管理接口，坐席可正常推进工单。 |
| 3. 跨用户会话查阅 | 仅管理员可按指定客户分页查阅公开会话与消息。Java 单独按管理员权限放行，Python 继续投影公开历史；Java 记录操作者、目标客户、会话和时间。 | 管理员能查阅指定客户，且审计可核对；客户和坐席无法借该入口查看其他客户的对话；审批凭据、内部工具数据和私有操作记录不会进入响应。 |

当前需要确认的业务边界是**坐席是否继续使用共享工单队列，以及跨用户会话是否仅管理员可查**。首版建议共享队列、仅管理员查阅，账号由管理员维护。服务发布范围沿 U11 确认。

## 14. Sa-Token 实现与验证

C88 按用户指定接入 `sa-token-reactor-spring-boot3-starter` 1.46.0。Sa-Token 创建、校验和注销会话，Java WebFilter 按数据库中的当前角色放行接口。口令使用 JDK 带盐 PBKDF2，浏览器使用 HttpOnly SameSite Cookie。账号停用或重新启用后，旧会话仍无效。会话令牌存放在单个 Java 实例的内存中，服务重启后需要重新登录。[Sa-Token WebFlux 接入说明](https://github.com/dromara/Sa-Token/blob/v1.46.0/sa-token-doc-new/docs/start/download.md)

| 角色 | 能力 |
| --- | --- |
| 客户 | 进入本人的订单聊天和历史，Java 绑定首笔归属订单。创建账号时可关联已有业务档案，也可创建新档案。 |
| 坐席 | 查看共享队列，按既有顺序推进工单。工单状态历史可以识别实际坐席。 |
| 管理员 | 分页管理客户和坐席账号、新建、启用和停用。可查阅指定客户的公开对话消息，也可进入现有 FAQ 维护页。 |

登录模式的 Flyway V8 添加账号表及审计操作者字段。Java 与 Agent 的内部接口使用同一服务凭据。Java 校验管理员与目标客户，Agent 按客户归属读取公开会话和消息；每页成功读取须先在 Java 保存操作者、目标客户、时间及详情会话编号，再返回给浏览器。独立登录库与原 S1–S6 演示库分别运行；部署机器及公网访问范围按 U11 处理。

2026-12-01 在独立 MySQL、Agent SQLite 和 Chrome 完成运行 `eee35d06-40b7-46c3-aa26-16f60c68f2ec`。API 验证 V1–V8 两类账号初始化、两个客户的独立订单及会话、客户和坐席跨用户访问拒绝、管理员查阅与逐条审计、停用与重启用后旧登录态失效、主动登出。第二位客户的订单由 Java 核验，投诉工单由坐席按顺序推进至已处理，状态历史关联实际坐席。Chrome 验证管理员新建与停用账号、查看消息、切换至坐席工作台、切换至客户工作台及刷新恢复。Agent 使用 Mock，供应商请求为零。

Agent 437 项、S6 评测脚本 71 项、Web 37 项与生产构建通过。普通 Maven 共 53 项，32 项通过，21 项按独立库条件跳过；上述独立 MySQL 浏览器/API 验收另计。默认演示模式另跑隔离浏览器对照 `d9d70ca3-95e6-4208-bcb7-59546ae5e77b`，S17–S20 四场通过，供应商 HTTP 为零。

## 15. 登录模式完整验收

2026-12-01 按 C88 的管理员、坐席、客户三种角色，在全新 MySQL 8.4.13、独立 SQLite 和真实 Chrome 下完成本地验收。业务调用经过 Vue、Java WebFlux 和 Python Agent 的正常入口，使用 Mock 模型并关闭 FAQ 索引同步。两轮端到端测试均通过，业务代码版本为 `3139c7a`。

| 验收项 | 实测结果 |
| --- | --- |
| 登录与账号管理 | 错误口令与未登录访问均返回 401。登录 Cookie 具备 HttpOnly、SameSite=Strict 与 /api 路径。管理员可建客户与坐席、关联现有客户或新建业务档案。重复账号或档案绑定返回 409，事务回滚后客户档案数仍为 3。账号列表跨 20 条分页无重复。 |
| 登录态失效 | 停用后现有登录态失效，停用期间无法登录。重新启用须重新登录，主动退出后原会话返回 401。将隔离实例的有效期设为 4 秒，Chrome 会话过期后点击刷新回到登录页，再次登录恢复本人工作台。应用默认有效期为 8 小时。 |
| 角色与归属 | 两名有订单的客户各自读取本人的订单与会话，交叉读取会话返回 404。无订单客户在浏览器看到空状态，创建会话返回 404。客户、坐席、管理员对各自职责外的业务接口返回 403。Java 与 Agent 的内部接口拒绝无服务凭据访问。 |
| 客户退款与服务重启 | 客户甲取消第一份预检，MySQL 记录 CANCELLED，该客户零退款申请、零工单。另建会话预检组合请求后刷新，草稿金额为只读的 199 元，同样零申请、零工单。保留原数据库及 SQLite，重启 Java 和 Agent 后旧登录态返回 401。客户重新登录打开原会话，明确确认后生成一笔 199 元模拟申请和一张工单，刷新仍可看到相同编号。 |
| 坐席工单 | 共享队列接收两位客户各一张工单。一张通过 API 流转，一张在 Chrome 中从待处理推进至处理中、已处理。两张均在 MySQL 为 RESOLVED，状态变更记录关联实际坐席。 |
| 管理员对话与审计 | 同一客户的 21 条会话分两页读取，同一会话的 28 条公开消息分两页读取，编号无重复。逐页检查公开字段。四次分页读取对应四条新增成功审计，另有单次详情审计核对操作者、目标客户和会话编号。 |
| FAQ 维护 | 管理员在浏览器核对合成内容后保存 FAQ，再明确删除。界面显示已失效，MySQL 保存删除时间。 |
| Java 回归 | 独立 MySQL 容器内分两库运行，迁移回归 1 项、其余 Java 测试 52 项，合计 53 项通过，失败、错误和跳过均为 0。覆盖上轮普通 Maven 跳过的 21 项数据库测试。 |

**复核依据。** 首轮 `ce1f73fa-2b7c-44d2-b72e-1ec75470b51f` 验证 Java 重启。完整复验 `3b7ded8f-0d58-4d7d-b25d-39d2131cc493` 加入 Agent 同状态重启及短时会话过期。复验中，重启前后的待确认会话均为 `644c16cb-ffbf-4a91-8e51-fa0ee22129b7`，界面回执与 MySQL 均为退款 `17b275ad-6ef1-45ca-a79e-8c984942f70e`、工单 `TK-6458f27a-bc49-455f-9c3e-584ac9a8d2c7`。Java 回归运行号为 `b7b3aaea-364d-4ef5-907d-14ae3e42258f`。本机运行摘要在 `work/s6-eval/<运行号>/portal-result.json`，Java 回归的两份日志在其运行目录下。各轮结束时已停止测试服务并保留独立数据卷。

本次通过范围为本机单实例登录模式的功能及持久化。供应商调用为零；公网 HTTPS 部署列入 U11，真实模型效果沿用 S6 记录。[登录模式验收脚本](../scripts/verify_portal.py) · [浏览器依赖与接待复验](LIVE_HANDOFF_REPORT.md#复验入口)
