# 登录滑块验证码实施记录（C117）

## 1. 范围与结论

登录模式（`AFTER_SALES_AUTH_MODE=sa-token`）接入 tianai-captcha 的 **SLIDER 滑块拼图**。挑战数据和一次性 ticket 都保存到 Redis；`enabled` 默认开启，测试/离线启动器显式关闭；S7 手动模式使用现有 `127.0.0.1:6379`；Sa-Token 多实例会话不在本次范围。

本实现没有新增 Flyway 迁移，没有修改 Python Agent，也没有改变退款、工单或会话业务规则。

## 2. 实现

| 位置 | 内容 |
|---|---|
| [pom.xml](../java-business-api/pom.xml) | 仅引入 `cloud.tianai.captcha:tianai-captcha:1.5.6` core，不引 starter |
| [application.yml](../java-business-api/src/main/resources/application.yml) | `after-sales.auth.captcha.enabled` 默认 true；`type=SLIDER`；`store=local|redis`；ticket TTL 120 秒 |
| `LoginCaptchaConfiguration` | 条件装配 `ImageCaptchaApplication`；[暖光阅读桌底图和两套拼图模板](../java-business-api/src/main/resources/captcha/)；本地或 Redis `CacheStore` |
| `CaptchaRedisCacheStore` | Lettuce + Jackson；`GETDEL` 消费；`PSETEX` TTL；PING 就绪探测；Redis 错误向上抛出 |
| `LoginCaptcha` | 生成/校验、一次性 ticket、登录前原子消费、关闭时 no-op、Redis 故障 fail-closed |
| `LoginCaptchaController` | 匿名 `POST /api/auth/captcha/generate` 与 `/check`；阻塞调用调度到 boundedElastic |
| [PortalController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/PortalController.java) | 登录 DTO 增加 `captcha_ticket`；先消费 ticket 再校验密码；缺失/无效返回 428 |
| [PortalAccessFilter.java](../java-business-api/src/main/java/edu/demo/aftersales/config/PortalAccessFilter.java) | 两个 captcha POST 加入匿名白名单，仍要求 `X-After-Sales-Request: 1` |
| [PortalModeController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/PortalModeController.java) | `/api/auth/mode` 返回 `captcha_enabled` |
| [DeploymentReadinessController.java](../java-business-api/src/main/java/edu/demo/aftersales/controller/DeploymentReadinessController.java) | Redis 模式下把 PING 纳入就绪探测 |
| [Portal.vue](../web/src/Portal.vue)、`loginCaptcha.js` | 懒加载自托管 `tac`；成功回调 ticket 后提交登录；关闭/加载失败恢复按钮；失败不绕过 |
| `web/public/vendor/tianai/tac/**` | 官方 1.5.6 源码构建的 `tac.min.js`、`tac.css`、`dun.jpeg`；记录 SHA256 |
| [gateway.Dockerfile](../deploy/s7/gateway.Dockerfile)、[.dockerignore](../.dockerignore) | 放行并复制 `web/public`，同时补齐 Vite 已有的 `web/customer`、`web/prototype` 入口，避免容器内 404/构建缺入口 |
| [s7.py](../scripts/s7.py) | `java.env` 写入 `enabled=true`、`store=redis`、Redis host/port |
| [s7_full_stack.py](../scripts/s7_full_stack.py) | C89 全栈回放显式 `enabled=false`，避免历史验收依赖 Redis |
| 测试启动器 | 15 个登录脚本在共享 launcher/guard 显式 `AFTER_SALES_AUTH_CAPTCHA_ENABLED=false` |

Redis key：

```text
after-sales:captcha:challenge:<id>   # AnyMap JSON，TTL 120s，check 时 GETDEL
after-sales:captcha:ticket:<uuid>    # 空标记，TTL 120s，login 时 GETDEL
```

## 3. 验证结果

| 验证 | 结果 |
|---|---|
| Java captcha 相关单测 | 17 项通过：filter 6、service 5、Redis store 2、真实生成 1、controller 2、login gate 1 |
| `node --test web/tests/*.test.mjs` | 46 项通过（含新增 ticket 解析 2 项） |
| `npm --prefix web run build` | 1647 modules 构建通过；`dist/vendor/tianai/tac/**` 存在 |
| 真实 Java + 独立 MySQL + 现有 Redis | mode 为 sa-token/true；生成 `SLIDER`；缺 ticket 428；伪造 ticket 428；错误轨迹 4001 |
| 真实有效轨迹 | 从 Redis 挑战数据构造合法百分比后 check 200，拿到 ticket；admin 登录 204；`/api/auth/me` 为 ADMIN；同一 ticket 重放 428 |
| 验证码关闭 | mode false；captcha 接口 404；admin 不带 ticket 登录 204 |
| 日志 | Java 输出 `登录验证码已开启: type=SLIDER, store=redis` |
| Gateway 镜像 | `docker build -f deploy/s7/gateway.Dockerfile .` 通过；镜像内 `/srv/web/vendor/tianai/tac/js/tac.min.js`、`tac.css`、`customer/index.html` 均存在 |
| 独立脚本 | `agent/.venv/bin/python scripts/verify_captcha.py` 通过；`--disabled` 也通过（mode false、接口 404、无 ticket 登录 204） |

真实有效轨迹来自 **Redis 中服务端挑战数据的合法百分比**，用于验证服务端链路和 Redis 往返；没有替代真实浏览器拖动证据。

## 4. 未验证/保留边界

- 未在 Chrome/Safari 实际拖动真实滑块，也未做 320px 移动端手工验收；前端构建和 SDK 资产已就绪。
- 未在 Docker `full` 模式实际生成滑块；`full` C89 回放保持关闭，S7 手动模式是本次目标。
- 未验证 Redis 宕机时的 HTTP 503（单测覆盖错误抛出，未做容器停机演练）；未验证 `allkeys-lfu` 淘汰和 Redis 重启。
- 未把 Sa-Token 会话迁 Redis，因此不是 Java 多实例登录方案。
- 未验证远程 Redis 的密码/TLS；当前配置只覆盖本地无认证 Redis。
- 滑块是单缺口拼图，tianai 默认校验位置，不等同于强行为分析或 MFA。
