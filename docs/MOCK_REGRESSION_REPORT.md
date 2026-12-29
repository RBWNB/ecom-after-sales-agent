# 第一阶段全系统回归记录

## 修复后复测

2026-12-30，在本地 `23744bc` 基础上只调整验证脚本和测试。原始问题和首次运行编号保留在[首轮记录](#首轮记录)。**当前仍缺 C66 历史账本原件，不能给出该批次的金额复核结论。**

| 原问题 | 本轮改动与结果 |
|---|---|
| 01 历史证据 | [C73 测试](../scripts/tests/test_s6_eval_c73.py)把故障回放、原件复核、继承计算和计分分开。合成数据验证继承金额相加、金额变化拒绝、停测分母和未派发数。原件缺失或摘要不符时仍拒绝读取。实际归档复算因缺件跳过 1 项。未修改正式评分器、账本或旧分数 |
| 02 FAQ | [S3 脚本](../scripts/verify_faq_s3.py)默认使用第五版 Mock 支持的固定问题，正文保留随机来源标记。旧协议服务搭配 `--legacy` 保留原问句。两个独立库各 7/7 通过，包含引用版本、删除后排除、旧会话重问、同步失败和重试 |
| 03 个人中心 | [五档视口](../scripts/verify_customer_profile.cjs)全部通过，分别核验减少动态效果下的隐藏开关、弹窗内提醒、券数和优先咨询订单。正常模式开关由动效专项覆盖。`--assets` 直接打开隔离前端，脱离日常 5173 |
| 04 头像 | [媒体脚本](../scripts/verify_product_media.cjs)按坐席按钮的可访问名称定位。媒体上传、替换、越权拒绝、删除与回收通过。另用故障注入验证清理超时不会覆盖首个浏览器错误 |
| 05 验证码 | [验证码脚本](../scripts/verify_captcha.py)按宿主回环端口唯一定位并复核容器，容器内使用实际端口。专用 Redis 从 28691 映射至 6382，登录、重放拒绝及关闭验证码的路径通过。[脚本单测](../scripts/tests/test_regression_runners.py)覆盖歧义和映射变化 |
| 06 第五版 | [顾客回归](../scripts/verify_customer_orders.py)的 `--unified-intent` 增加购物、签收、物流停滞、新订单退款、审核与余额核对。直接读取本轮独立 SQLite 审批检查点，核实意图、业务图、语义版本为 2、2、5。确认前无申请，余额上限冲突回滚，重复批准仅退款一次，最后只有一笔批准记录。通过 |

### 本轮结果及复跑说明

- Agent 796/796，Web 106/106，Node 评测脚本 3/3。Python 验证脚本共 89 项，88 通过、1 项原件复核跳过。Java 打包和前端生产构建成功。Java 常规 77 项通过，另 47 项在独立 MySQL 和 Redis 分组补测全部通过。
- 登录与后台、实时接待、九项领域查询、升级与未读、个人中心、新店、跨店文档、聊天照片及界面专项均通过。新店完整流程沿用兼容协议，不能代替第五版的独立测试。账号和服务面板原型测试仅在临时副本替换静态服务地址，动效测试读取本轮临时构建。
- 使用[本机测试环境](LOCAL_SETUP.md#测试与验证)、Node 24.19.0、独立 MySQL 8.4.13 容器、专用 Redis、本地测试向量、Mock 与 Chrome。未接日常业务库，未调用真实模型、云端解析、OSS 或付费向量服务。未进行真机、并发压测或正式 S6 复评。
- 归档原件应在 `experiments/work/s6-eval/6aba0edb-af7b-4ff4-a9eb-07bac78fab67/budget.sqlite`。本机迁移包中的分段预算 JSON 无法替代它。原件恢复后仍须通过完整的继承链校验。不能把合成用例结果当作历史实测证据。

在项目根目录准备好 Playwright、Chrome、锁定的 Node 和最新 Java JAR 后，可分别运行以下检查。两条顾客命令串行使用同一组回环端口，各自新建验证库。

~~~bash
PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s scripts/tests -v
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py --unified-intent
PYTHONPATH=agent/src agent/.venv/bin/python scripts/verify_customer_orders.py
~~~

本机运行编号可在 `experiments/work/s6-eval/` 核对。

| 场景 | 本轮运行编号 |
|---|---|
| 第五版购物与退款 / 兼容模式购物与退款 | `fed54b9b-aa30-47b2-a429-6a0386b111a5` / `b3e6e48f-c9e7-4cad-bbae-f33e539e70d3` |
| 默认 FAQ / 旧版 FAQ | `e76a7365-2565-46bc-83c9-c44981f11e70` / `a89c1bb5-eb59-4105-81b0-830693bae0ac` |
| 个人中心 / 本地媒体 | `5842e07e-d2bd-470b-93cf-9cbdd62f069c` / `11cf0437-5c12-4ee9-868f-09736b94570a` |
| 新店 / 跨店文档与照片 | `2486b6ca-d2d0-4e9e-8e23-6335a6cb6203` / `07763e73-fb5e-41a7-928c-2e181f193c82` |
| 登录与后台 / 实时接待 | `7f43354a-90e6-4763-aad1-3a7c9af204c1` / `19d084ff-6ded-4b8d-aa5d-05e4c6ce22c2` |
| 审核升级 / 收件箱 | `14818626-1281-47fb-9645-a3790cc7362e` / `213c6eec-85b8-4d86-bf81-01676f186576` |

## 首轮记录

2026-12-30 · 被测提交 `4626e79` · 本机隔离测试

顾客下单、申请模拟退款、坐席审核、余额退回及再次核对均通过。**整套回归仍有未通过项**。下列失败集中在验证脚本、Mock 输入和历史评测证据。未发现可重复的业务写入错误或越权，也不能据此排除其他场景的缺陷。本轮只整理问题，仓库内业务代码和测试脚本均未修改。

## 问题清单

优先级按对后续回归和评测的影响建议。临时副本的对照结果单列，原失败保留。

| 优先级 | 复现与影响 | 定位及对照结果 | 建议 |
|---|---|---|---|
| 高 | [C73 继承与计分测试](../scripts/tests/test_s6_eval_c73.py#L143)两项报错，无法复核历史使用量和停止时的分母 | 两条调用链均在 [C66 校验](../scripts/s6_followup_resume.py#L79)报 `s6_c66_artifact_invalid`。本机 C66 目录 `6aba0edb-af7b-4ff4-a9eb-07bac78fab67` 下缺少 `budget.sqlite`。未改旧账本或分数 | 在获准复核历史批次时核对原始归档与摘要。缺少原件时保留阻塞，避免伪造账本或跳过校验。日常单测可另用合成夹具 |
| 高 | [S3 验收](../scripts/verify_faq_s3.py#L73)在默认协议首轮问答失败，后续删除和恢复断言未执行 | 原题带随机标识，第五版 [Mock 固定问句](../agent/src/after_sales_agent/models/mock.py#L30)未命中，事件为 `no_action` 和 `faq_status=not_checked`。保留原题关闭统一意图，7 项通过。另起新库保留默认协议，仅将合成问题换为「这款耳机能防水吗？」，7 项也通过 | 分开维护默认和旧版入口的测试问句，保留原文引用、删除复核和重试断言。该对照只核验流程 |
| 中 | [个人中心浏览器测试](../scripts/verify_customer_profile.cjs#L43)原脚本在 1209 像素处超时 | 菜单遍历包含动效开关，通知开关选择器也未限定弹窗。调整后又发现原型券数已为「1 张可用」，[优先咨询订单](../web/src/customer/CustomerProfile.vue#L102)为首个有进行中事项的 QH12050318。按现有行为对照后，1209、900、407、365、320 五档和原型跳转通过 | 动效和弹窗分别断言，核对产品期望后从样例订单状态推导目标 |
| 中 | [媒体浏览器测试](../scripts/verify_product_media.cjs#L129)等待旧头像元素超时，随后清理失败覆盖首个异常 | [坐席栏](../web/src/staff/StaffBar.vue#L47)已使用 `.seat-person`。临时副本只替换旧类名，新库下上传、替换、访问隔离、删除及回收通过 | 按可访问名称定位头像，清理失败另报并保留首个错误 |
| 中 | [验证码验证脚本](../scripts/verify_captcha.py#L23)无法直接使用本次独立 Redis 端口 | 容器查找按内部端口匹配，[容器内读取](../scripts/verify_captcha.py#L116)又默认使用 6379。独立端口下读取失败。临时副本给 redis-cli 显式传入本次内部端口后，缺票、假票、错误挑战、成功登录和票据重放均符合预期 | 区分宿主端口和容器端口，确认目标容器身份后再读取挑战 |
| 中 | 通用顾客回归通过时仍存在默认版本覆盖缺口 | [顾客测试启动器](../scripts/verify_customer_orders.py#L585)仅在 `--unified-intent` 下打开统一意图。常规端到端与新店用例走兼容路径。单独的统一意图专项已通过 | 在第五版增加从申请到审核、退款回执的完整链路，保留旧版对照 |

## 测试结果

| 范围 | 实测结果 |
|---|---|
| Agent | `PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s agent/tests`，796 项通过，包含本地禁网解析镜像测试 |
| Web | 项目锁定 Node 24.19.0，106 项通过，禁用 dotenv 的生产构建成功，产物在临时目录 |
| Java | JDK 21 离线 Maven package 成功。常规 124 项中 77 项通过、47 项跳过。后者在独立环境分组补测全部通过，明细如下 |
| 评测脚本 | `PYTHONPATH=agent/src agent/.venv/bin/python -m unittest discover -s scripts/tests`，83 项中 81 项通过，2 项错误见上表 |
| 浏览器离线与原型 | 账号管理、资产面板、登录、动效、音效、移动布局和减少动态效果通过。个人中心原脚本失败，见上表 |

Java 补测包含 S4 升级 1、退款与工单 8、业务与 FAQ 11、持久化 1、验证码 Redis 2、知识库 24。知识库首次使用随机端口触发专用库保护。改用 K5 指定的独立库及 Redis 后，默认 Redis 策略下淘汰用例失败。按[项目 Compose 配置](../docker-compose.yml#L66)使用 128 MB 和 allkeys-lfu，新库重跑 24/24。保留原断言。启动日志仍有 macOS Netty 原生 DNS 回退及 Flyway 对 MySQL 8.4 的兼容范围提示。

## 跨服务验证与追溯

使用本地 MySQL 8.4.13 新容器、独立 Redis、SQLite、Chroma、本地媒体及合成账号。模型使用 Mock 或测试替身，向量使用本地测试实现。按[运行手册](LOCAL_SETUP.md#测试与验证)准备环境，浏览器使用项目 Playwright 与本机 Chrome。下表为本机隔离运行编号，位于 `experiments/work/s6-eval/`，不随仓库提交。

| 入口 | 核对结果 | 运行编号 |
|---|---|---|
| [登录与管理后台](../scripts/verify_portal.py) | 账号启停、归属、跨用户历史审计、日志、过期、重启后登录及继续办理通过 | `6f68c6e7-f3ac-4d0b-b84a-8bba3ecfe187` |
| [实时接待](../scripts/verify_live_handoff.py) | V9→V10→V21→V33，接待与取消竞态、两渠道退款和审核通过 | `158140f7-a8b5-4449-81e3-ce05631a388e` |
| [顾客订单](../scripts/verify_customer_orders.py) --documents --attachments | 两店文档发布、隔离检索、删除复核、照片及会话恢复通过 | `49377ed7-31b5-4afe-9619-4fe58fadaad0` |
| --reviews | V31 升级、快照回填、重启、改址冲突和调店释放通过 | `7bc76d2c-5216-4595-86ac-1a91a4f8837b` |
| --inbox | 旧会话、乱序回执、人工去重和跨用户隔离通过 | `f3e7536b-d4db-4a0f-840f-4baf294387f6` |
| --assets | 临时副本将页面从 5173 指向隔离前端。地址、用券、回滚、补证、撤销、保修建单与防重通过 | `83ee37aa-f93d-46a9-9f38-bf7b0fd50525` |
| --unified-intent | 接待、取消后重排、仅登记投诉和隔离通过 | `f4dd0772-a168-4345-b7d9-f932d65f0e8d` |
| [九项领域查询](../scripts/verify_domain_reads.py) | 九项只读工具、接待及重放检查通过 | `cebd9fdc-dea0-48ab-af53-933f69bec26d` |
| --new-shop | 商品、购物车、文档引用、签收、退款取消与确认、审核、模拟余额和历史引文通过，模型日志为零 | `349933cb-7df4-45e6-81ad-f721318cc267` |
| --product-media | 原脚本失败，临时选择器对照通过 | `cecac212-09f8-4598-b9a0-cca426d101bc`、`8d7e43ce-4a11-4053-b083-226cb4b13f46` |
| S3 FAQ | 默认原题失败、旧协议原题通过、默认固定问句通过 | `896b5763-9ce5-4477-9095-81e4f15fdc7d`、`38539a96-569e-4ae5-9d0b-8113a49e66ae`、`c8d6065f-89cb-4245-bc9c-4b0020c26e75` |

本轮未使用日常业务库、付费模型、真实向量、云端 OCR 或 OSS。未做手机真机、在线地图、长时间压测及多实例故障切换。跨会话记忆随 Agent 测试运行，未重复以前的真实模型专项。S6 覆盖、完成率与时延仍按[各自正式批次](PROJECT_BRIEF.md#7-效果目标与证据边界)记录。
