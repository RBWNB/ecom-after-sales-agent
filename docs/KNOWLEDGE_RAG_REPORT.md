# C99/C100 文档知识库实施记录

日期：2026-12-05。当前已交付K1–K3及C108 K4受控多跳/逐结论回答门禁，停在K4，K5未开始。当前事实见第10节；第1–9节保留此前阶段历史性质。能力默认关闭，本轮全部Mock/Fake，真实语义、多跳与注入效果未验收，须另批。

需求以 [KNOWLEDGE_RAG_PROPOSAL](KNOWLEDGE_RAG_PROPOSAL.md) 为准；工程契约见 [实施计划](KNOWLEDGE_RAG_PLAN.md)。C99 批准四格式、单店、明确证据关系、无付费实施。实际发现 macOS 在沙箱内外均拒绝进程地址空间硬限后，C100 确认改用本地 Linux 解析容器。没有擅自放宽为采样内存监测。

## 1. 实现与当前边界

| 切片 | 当前结果 |
|---|---|
| K1 | 管理员上传、解析预览、已保存元数据/版本识别、明确确认、状态、失败重试、新版本上传和逻辑删除；Java 权威快照与原件摘要；Linux 禁网受限解析。相关离线和浏览器验证见下文 |
| K2 | 未开始。V12 预留 chunk 和 INDEX/DELETE 任务结构；目前确认只产生 INDEX_PENDING，**没有索引执行器，没有发布指针切换** |
| K3 | 未开始。旧 FAQ 检索不变，文档尚不进入检索；无 BM25、统一候选或父段展开 |
| K4 | 未开始。未改聊天路由/提示词/退款/工单/HITL，没有知识多跳子图或逐结论语义核验 |
| K5 | 完整矩阵未执行。本轮只完成 K1 浏览器导入/确认/重启/删除/刷新；没有问答、索引恢复及跨文档证据链验收 |

Java 新增导入内容校验、私有文件存储、短事务、持久解析任务、工作线程和管理员/内部接口。`knowledge.enabled=false` 默认关闭，启用要求登录模式和 business-mysql。演示入口与 FAQ 表/API 保留；管理员登录页原“FAQ 维护”导航扩为“知识库”，其中保留 FAQ 子入口。已有浏览器回归脚本的入口标签同步更新，但本轮未运行该旧脚本的完整退款主线。

原件以随机 UUID 键保存至受配置的数据目录，目录/文件权限为 0700/0600；不以用户文件名寻址。multipart 在解码阶段限制单部分落盘体积及部分数，FilePart 再做有界接收和空文件拒绝。读取原件重新核对 SHA256；公开详情不返回文件键或租约。

Java 保存规范化解析快照并计算权威 hash；确认绑定该 hash，确认与 INDEX 任务创建及成功审计同事务。删除提交墓碑、清空发布指针、退役全部版本并阻止旧解析回执。超时/丢回执保留 PARSE_CONFIRMATION_PENDING，有限派发三次；手动重试恢复原版本任务。失败审计独立且不替换原异常。

解析任务通过认证 HTTP 回取原件；Python 不写 MySQL。每次执行独立 Linux 容器：`--network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --user=65534:65534 --pids-limit=32 --cpus=1`，内存及内存+交换合计上限均为 512 MiB；无宿主目录、凭据或 Docker socket 挂载。原件经 stdin，JSON 经 stdout；取消/超时清理服务生成 UUID 名称的本次容器。

TXT/MD 严格 UTF-8，DOCX 用标准库解析段落/标题/简单表格并重复表头，PDF 用锁定 `pypdf==6.4.2` 提取文字和页/段定位。拒绝空文本 PDF、加密文件、无效结构、宏/二进制嵌入、DTD/实体、ZIP 膨胀及超限。复杂合并 DOCX 表格拒绝；PDF 阅读顺序和表格仍需管理员预览核对，不能把提取成功当作排版语义完全正确。没有 OCR。

唯一新增 Python 依赖为 pypdf，pyproject、uv.lock、requirements.lock 及解析镜像带哈希 requirements 对齐；已有依赖未升级。Python 基础镜像沿用 S7 已锁定的 3.13.16 镜像摘要。镜像须显式构建，解析时 `--pull=never`，不会临时联网拉取。

## 2. 实际验证

独立环境为新 Compose 项目 `after-sales-knowledge-c99`、MySQL `after_sales_knowledge_c99`、回环端口 3339，使用全新数据卷和本轮 `.env.mysql.knowledge`。未读取原演示/封存库配置，未操作这些库或旧 checkpoint。配置、原件、SQLite、构建及证据均保留在忽略路径，不提交。

| 检查 | 最终结果 | 证据及口径 |
|---|---|---|
| 完整 Python 离线回归 | **457 通过，0 失败，0 跳过** | `work/knowledge/k1-python-tests.log`；其中新增 8 项解析/隔离/配置用例。真实本地解析，Mock/Fake 流程，不是模型语义验证 |
| K1 Java 与相关契约 | **14 通过，0 失败，0 跳过** | `work/knowledge/k1-java-tests.log` 及 surefire XML：独立 MySQL 6、内容/文件 3、迁移 1、角色边界 4 |
| Java 打包 | **通过** | 使用 mvnw 和原 Maven 缓存；该次 `-DskipTests package` 不计测试通过项 |
| Node 前端回归 | **41 通过，0 失败，0 跳过** | `work/knowledge/k1-web-tests.log`，含新增 4 项元数据白名单、文件限制、multipart/确认 hash、错误脱敏 |
| Vue 生产构建 | **通过** | `work/knowledge/k1-web-build.log`，最终 UI 修正后执行 |
| 历史迁移 | **V1–V11 正文逐字节不变，追加 V12** | `work/knowledge/migration-audit.json`；独立库 Flyway 实际校验/应用 12 段，未迁移原库 |
| Chrome 导入主线 | **通过** | `k1-browser-import.json`：真实管理员登录、上传、解析预览、确认后 INDEX_PENDING 且不可回答 |
| 同状态服务重启与删除 | **通过** | `k1-browser-restore.json`：实际停止/重启 Java 与 Agent，保留同 MySQL/SQLite/原件；重新登录可读原版本/确认状态，删除后刷新仍失效 |
| 慢详情切换和分页 | **通过** | `k1-switch-audit.json`：A 勾选后切换 B，拦截 B 响应期间无确认操作，B 到达未继承勾选；显示 B 元数据；28 行展开列表刷新后仍保留 |
| 窄屏 | **390×844 已检查，无横向溢出** | `k1-layout-audit.json`：单页首/单表单、复选框 18×18；原始截图见 `k1-mobile*.png`、`k1-desktop.png` |
| 模型/业务写入只读核对 | **模型调用日志 0、退款申请 0、工单 0、已发布知识文档 0** | `k1-database-audit.json`；K1 仅产生知识/登录/操作审计。零日志与代码/隔离配置共同说明本轮范围，不将 Fake 计为真实日志 |

全部验证没有读取/加载供应商 API Key，没有调用 Qwen 或 Embedding，没有运行真实索引重建。构建时的公开依赖下载不属于模型调用。浏览器请求也仅访问本轮回环入口。没有复用任何旧预算、解除 halt 或改写 S6 结果。

## 3. 实际发现与修正

1. 初始原生 macOS 解析子进程设置 RLIMIT_AS 被拒绝，四格式子进程测试失败；纯解析函数正常。沙箱外最小复现仍失败后请求架构选择，按 C100 使用 Linux 容器，保留内存硬限。
2. 首次沙箱内 MySQL 测试无法建立连接，没有把失败算通过；外部连接独立 3339 后完成迁移和测试。
3. JDBC 租约时间实际为 LocalDateTime，原 Timestamp 强转导致过期租约测试失败；按驱动实测类型修正，复验通过。
4. 新 multipart 测试最初假设登录返回 200，实际旧接口为 204；仅修正测试预期，未改变登录行为。空 FilePart 另加失败关闭并通过 HTTP 用例。
5. 第一次浏览器脚本无法按 region 定位预览，补齐实际可访问区域角色后主线通过。一次长截图产生重复瓦片，独立复核要求重取证；全新手机上下文关闭 GPU 后重拍，DOM 确认单页首/单表单，没有将损坏截图当成通过。
6. 独立界面复核发现版本切换可继承旧勾选的风险、详情缺元数据、同名版本难辨、列表压低详情及刷新丢分页。已增加加载冻结/意图清除、已保存元数据与版本 ID、限高列表/窄屏焦点、当前范围分页刷新，并由真实 Chrome 慢响应及分页用例复验。辅助字号回归另恢复到项目 12px token。独立复核最终 disposition=ship，仅覆盖已评分的这些修正，不代表全部状态/浏览器均已独立验收。
7. 切换回归脚本曾在清理合成资料时因相对 URL 失败；业务断言已执行但该轮不记最终通过，修正绝对回环 URL 后整段通过。首次遗留的合成资料保留在独立验证库，没有借此清理其他数据。

## 4. 运行和接续

- `./scripts/build-knowledge-parser.sh` 显式构建本地解析镜像；Docker 服务须可访问。Agent 仅在文档解析时创建短时容器，不额外启动常驻解析服务。
- 登录版 Java 配置 `knowledge.enabled=true`、`knowledge.storage-path` 及 `knowledge.scope-id`；Agent 配置 `KNOWLEDGE_ENABLED=true`，双方按已有方式配置内部认证。本轮测试入口显式使用 Mock 且禁止 dotenv，生产启动不能照抄测试管理员口令。
- 本机独立库 K1 可用 `python3 scripts/verify-knowledge-k1.py` 复验；该入口只接受专门的 `.env.mysql.knowledge` 和受控库名前缀，不加载任意 .env。
- `scripts/knowledge-k1-server.py`、`verify_knowledge_k1_browser.cjs`、`verify_knowledge_k1_switch.cjs`、`capture_knowledge_k1.cjs` 是本轮本机验收工具。Chrome/Playwright 路径属于现有本机工具边界，不宣称已提供跨机器自动安装。手动 Ctrl-C 停止该启动器管理的应用进程，保留验证数据。
- K2 从已确认的 INDEX_PENDING 开始：实现结构化块、向量/词法双清单、幂等任务恢复、原子发布与清理；必须先通过 K2 矩阵才进入 K3。当前没有任何接口能把文档手动改成 READY 来绕过它。

尚未覆盖复杂 PDF 的阅读顺序泛化、全部 DOCX 表格变体、解析器漏洞安全证明、多实例、全部浏览器/读屏组合或大型资源压测。默认限额仅有边界用例，不是容量承诺。K2–K5 的索引、检索、问答、语义核验和完整故障矩阵全部保留待实施，真实效果另行授权。没有改变 C97 及此前正式指标和停止记录。

收尾：本轮 Java/Agent/Vite 及独立 MySQL 已停止，解析短时容器无残留；独立数据卷、原件、配置和本地证据保留。未推送远端。类头、日期、Python职责说明、迁移原文及敏感路径检查通过。

## 5. K2 接续准备（2026-12-05，未完成）

用户要求先推送 K1 d4d0fc7，已推送至 origin/main；本节新增准备工作不推送。沿用 C99/C100，不重做 K1、不进入 K3。

已实现未接线的 `knowledge_lexical.py` 与 `knowledge_encoding.py`：本地 BM25 派生统计及稳定来源清单，和仅允许指定本地、固定哈希词表的 cl100k_base 加载器。词法4项、编码缺失/错误/符号链接拒绝2项，合计 **6项针对性测试通过**。测试未下载词表，未调用模型/Embedding，没有伪造模型日志。没有把这6项叠加冒充新的完整Python回归。

本机锁定 tiktoken 包不含词表；项目与默认/配置缓存检查未找到可用资产。已向用户请求来源选择：准备阶段明确下载并校验，或指定本地已有词表。等待回答，不以运行时隐式下载或假token计数继续。缺少资产的正向编码/分块尚未验证。

本轮未启动服务/独立MySQL、未执行数据库迁移或写入、未构建任何向量collection，未运行双清单发布、恢复或浏览器验收；Java、UI和既有FAQ/聊天链路未改。完整K2仍待实现验收，不能宣称分块/整版发布完成。断点及候选资产摘要见计划第7节。

## 6. C101 后分块基础验证（K2 仍未完成）

用户随后允许准备阶段明确下载并校验词表，登记 C101；第5节的来源等待已解除。实际获取固定cl100k_base，1681126字节，SHA256 `223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`。资产仅保存在忽略目录，运行时不下载，不读Key、不调用模型。

新增结构化分块与清单基础函数，未接线到业务任务。使用真实本地tiktoken编码执行4项分块用例通过：Unicode连续span/token上限/重叠、表头单位定位、父块及版本隔离、超限拒绝。结合前次6项，共10项针对性测试通过；不将它们称为完整回归或双索引发布验收。

本轮未完成K2：没有Java INDEX/DELETE执行器、双清单原子发布、chunk表写入或UI索引状态接线；未启动独立MySQL/服务，未跑浏览器和双服务重启故障矩阵，未写向量collection。后续必须完成这些内容才可交付K2。新增准备提交仅本地保存，未推送；只推送了用户指定的K1 d4d0fc7。K3未开始，历史指标及旧库/账本不变。

## 7. C104 K2 完成交付（2026-12-05）

本节是当前实现与验收结果。第1–6节保留K1及分块准备时的历史性质。用户本轮要求按计划第9节改造并完成K2，完成即停；**本轮已完成K2，不进入K3，文档仍未接入客服检索或问答。** C99/C104的无付费授权沿用，没有读取/加载供应商Key，没有Qwen或真实Embedding调用，不继承旧账本。

### 7.1 实现内容与发布边界

父块严格绑定已确认解析快照中的原始段落；段内子块优先3句，4句为2+2、5句为3+2、7句为3+2+2，单句父段允许单句子块。列表按条目保存，表格保留结构、表头与单位；不跨父段/商品凑句。保留标点、空白、Unicode代码点span和原定位，超600本地token或父子合计1000块失败关闭。cl100k_base只作本地保护，不是千问分词或计费依据。

Java校验并保存不可变父/子块，适用商品/材料沿版本外键继承。全源摘要覆盖父子关系、顺序、hash及定位；Fake Chroma和本地BM25只含同一组子块，父块不重复向量化。指纹使用`split-c104-v1`和`fake-knowledge-v1`，与旧FAQ及未来真实向量隔离。整个迁移入口文件未改，仍使用K1已迁移的V12四表；无V13、无依赖升级。

Java执行“短事务领取→Agent PREPARE→短事务暂存→事务外BUILD→短事务双清单对账及原子切换”。Agent只经认证HTTP取Java快照和块，不直接写业务MySQL；本地Chroma、BM25是派生索引。每次写入前后核验当前租约/目标/状态，后台线程最多2个，同版本串行且取消不提前释放锁。自动重试最多3次；失败保留安全码与暂存块，原任务可重试。较旧版本迟到不能替换较新发布版；旧发布版在新版失败时保留，新版发布后旧版退役并清理。

删除提交先撤销发布指针、退役全部版本，旧INDEX回执无效；双索引后台清理及重试不会复活来源。锁后使用当前读防止重复读旧快照覆盖删除。公开接口没有手动设置READY的入口。详情增加`index_published/effective/test_only/cleanup_state`，本片`effective=false`且`test_only=true`；页面明确“索引已发布（问答尚未接入）”，展示失败/清理状态和对应重试。

`knowledge.enabled`、`knowledge.index.enabled`默认关闭；K2索引模式仅显式Fake及`knowledge_k2_verify_`独立collection。没有接线FAQ检索、聊天路由、退款、工单或HITL。Redis父正文缓存仍是计划第9.4节建议；K2没有父段检索/展开读路径，本片不新增Redis运行组件或把缓存作为发布许可。

### 7.2 实际测试与证据

以下均为本轮真实运行结果；Fake只证明流程、幂等和门禁，不证明真实向量召回、中文语义或多跳效果。证据保存在本机忽略目录`work/knowledge/`，不把原件、运行凭据或数据库提交Git。

| 验证 | 最终结果 | 证据/范围 |
|---|---|---|
| Python全量unittest | **477通过，0失败，0跳过** | `k2-python-tests.log`；含C104分句5项、词表/词法已有用例、真实本地Chroma派生写入故障7项及索引服务认证2项，原业务回归同跑 |
| Java针对性测试 | **23通过，0失败，0跳过** | `k2-java-tests.log`、`k2-java-summary.json`和surefire XML：独立MySQL K1 6、K2 9、内容/存储3、迁移1、权限4。不是全部历史MySQL库的回归 |
| Node全部现有测试 | **42通过，0失败，0跳过** | `k2-node-tests.log`；包含READY明确不代表文档问答接入 |
| Web构建、Java打包 | **通过** | `k2-web-build.log`、`k2-java-build.log`；打包使用`-DskipTests`，不计为额外测试通过 |
| 解析镜像 | **显式构建通过** | 锁定镜像与依赖缓存构建；实际解析仍`--pull=never`、禁网及资源限制，不在请求时下载 |
| 独立库迁移/校验 | **通过** | Java实际校验V1–V12；`k2-db-evidence.json`记录12项success及checksum，V12为`-1115550784`。`k2-migration-bytes.json`证明入口全文与`eb7c01e`逐字节一致 |
| Chrome上传→确认→待索引 | **通过** | `k2-browser-prepare.json`及`k2-pending.png`；实际Java保存原件、Linux解析容器预览、页面显式确认 |
| 过期任务及首轮双服务恢复 | **通过** | `k2-recovery-before.json`：应用停止时，仅对本轮版本注入过期RUNNING租约模拟领取后中断；实际重启Java/Agent后领取第2次并发布。`k2-browser-publish.json`记录恢复 |
| 新版失败、重试及整版替换 | **通过** | 同一publish证据：超长句FAILED、不发布，原发布版继续；页面重试原失败版本后仍失败，修正版READY，旧版RETIRED且DELETE READY |
| 两路实际存储对账 | **通过** | `k2-indices-published.json`：版本`09478921-115e-4afc-98f9-ee4db5f9c710`有2父/2子；仅2子向量，Java全源摘要`71af4050f0bf286fa99c38d3995b2586b7e1ac144289786181668fbfb9c911b4`与两路清单匹配，所有向量1024维有限值 |
| 第二次双服务重启与界面 | **通过** | 实际停止/重启同Java/Agent/MySQL数据与K2状态后，`k2-browser-capture.json`和`k2-ready-final.png`仍显示原READY版本；`k2-mobile-final.png`为390px完整详情、无横向溢出 |
| 最终完整Chrome主线 | **通过** | `k2-browser-lifecycle.json`：新合成文档上传→预览→确认→READY→删除→页面重新加载，状态RETIRED、清理READY、index_published=false；`k2-deleted.png`。浏览器pageerror=0、external_requests=0 |
| 最终双索引清空 | **通过** | `k2-indices-deleted.json`：独立collection记录数0、词法JSON文件0；不是仅检查页面状态 |
| 数据库只读对账 | **通过** | 最后一次浏览器复跑后重新核对：`ai_llm_call_log=0`、`refund_application=0`、`service_ticket=0`，本轮浏览器范围两份文档、四个版本均退役且无当前指针，清理完成；不可变快照/块保留为历史 |

故障矩阵按执行层区分：Python实际本地Chroma/BM25测试覆盖向量部分写入后失败、词法写入失败、重建执行器复用已有派生数据、重复BUILD不重算已合格向量、向量元数据损坏修复/目标漂移拒绝、在途删除和取消等待实际线程完成后清理。这里的“重建执行器”是同一测试进程内重新创建builder，不伪称为实际进程崩溃恢复；实际Java/Agent进程停止重启由上表两次主线单独证明。

Java独立MySQL矩阵覆盖跨语言规范清单/Unicode原文位置、不可变块重复暂存与改写拒绝、缺任一路清单/错快照不发布、过期/旧ACK拒绝、新租约复用暂存块、三次自动重试耗尽及手动重试、旧版保留/替换/清理、较旧版本迟到不得倒切、删除后旧回执不得复活、清理重试、指纹变化不自动改目标，以及重复读事务与并发删除交叠。SQL事务测试的索引回执是合成替身，物理索引证据另列，未混算成真实模型能力。

### 7.3 本轮失败与修正记录

1. C104分句初测发现URL查询中的`?`被误判为句末，先复现边界再保护完整URL span，新增用例后通过；后补列表条目/Markdown表格结构用例，不用旧token主切分测试代替C104验收。
2. 浏览器脚本第一次在登录表单尚未出现时判为已有导航，等待知识库按钮超时；后一次刷新遇到短暂登录表单随后切换已登录界面，口令框等待超时。两次均是验收脚本的登录等待竞态，未算通过。最终改为等待`/api/auth/me`结果再操作；新合成文档完整lifecycle复跑通过，原删除与首轮重启证据保留，未复活或复用已删除来源。
3. Java并发回归真实复现：事务先建立重复读视图，再由另一事务删除，旧retry把版本改回INDEX_PENDING（发布指针仍为空且墓碑仍在）。修正为文档锁后当前读；首次复验按旧测试预期未接受合法的状态冲突而报错，随后将预期明确为拒绝当前无须重试的清理任务。最终23项通过。原失败保存`k2-java-retry-race-before.log`，没有把失败那次测试写成通过。
4. macOS Netty原生DNS和Flyway已测试数据库版本范围仍有既有启动提示；本轮未升级依赖。离线本地链路通过不泛化为任意部署或数据库兼容证明。

### 7.4 复跑入口与未覆盖范围

仅使用`.env.mysql.knowledge`的七个白名单字段，限定`after-sales-knowledge-c99`、端口3339及`after_sales_knowledge_c99`，不读其他`.env`。`scripts/verify-knowledge-k2.py`显式启用独立MySQL测试；普通Maven跳过的集成测试不计通过。

复跑依次：显式构建解析镜像并启动该独立MySQL；用mvnw打包；`knowledge-k2-server.py --pause-index`配合浏览器`prepare`；停止应用后`verify-knowledge-k2-evidence.py expire`注入本次夹具；重启正常server后浏览器`publish`及`verify-knowledge-k2-indices.py published`；再次停止/重启后浏览器`capture`、`delete`，并作`verify-knowledge-k2-indices.py deleted`及`verify-knowledge-k2-evidence.py audit`。浏览器命令为`node scripts/verify_knowledge_k2_browser.cjs <phase>`，`lifecycle`可对新合成文档独立复跑完整发布/删除/刷新主线。索引检查脚本用`PYTHONPATH=agent/src agent/.venv/bin/python`，浏览器脚本仅复用本机既有Playwright/Chrome；`work`中的测试运行时不是可移植生产依赖。原件/快照与测试证据留在独立环境，不自动清理历史失败夹具。

本轮没有真实Embedding适配器接入、文档检索/RRF/父段展开、问答、Redis缓存、LangGraph知识子图或多跳语义核验。K3接续点是读取READY/current_version与子块候选，经Java权威复核后融合，再按已核验parent_id有界展开；不可绕过发布和删除门禁。真实百炼效果须使用新的题单、语料、费用限额及单独授权。

本轮还未证明多Agent实例共享嵌入式Chroma、进程在底层文件系统任意指令处被强杀/断电的全部恢复性质、大规模容量、全部文档排版泛化、完整读屏/浏览器组合或真实语义效果；默认限额待实测校准，不承诺时延指标。目标漂移任务不会自动改写指纹，需恢复原配置或新建版本；本片没有整库换目标重建入口。没有改写S6封存材料、旧halt/账本、旧checkpoint或原演示/封存库。

收尾停止本轮Java/Agent/Web及独立MySQL，保留独立数据卷、原件和证据；仅本地Conventional Commit，不推送。类头/日期/职责说明、迁移字节、敏感路径和差异自查完成后提交。

## 8. C105 K3统一单轮检索交付（2026-12-05）

K3已完成，停在切片边界，K4未开始。本节是当前知识能力基线；第7节的“尚未检索”保留为K2交付时事实。新路径默认关闭，启用时只做单轮来源检索、原文摘录和商品追问，不生成或语义认证知识结论。全程Mock/Fake，零供应商调用/Key加载，无真实召回效果结论。

### 8.1 实现

Java新增当前发布目录和批量来源核验接口，按服务scope、current_version_id、未删除、READY、完整指纹/清单及正文hash接纳子块，按明确商品/材料元数据限制适用范围。两路候选分别Java核验后才去重和RRF（常数60），不相加距离与BM25分数。FAQ适配器复用原检索及政策覆盖补偿、旧faq-v1指纹/权威核验，派生词法统计不搬迁旧源。K3验证专用Fake FAQ目标与真实目标隔离。

文档向量只查当前目录的目标版本；BM25读取同一版派生清单，保留中文二元组、款号、数字单位。配置同义词只扩展检索语言，不补造商品事实。实体来自显式编号、可唯一识别的元数据别名或仍存在于当前目录的会话内唯一实体；无明确唯一对应则追问，不用最近邻选商品。没有商品→材料推导或依赖式补查。

按合格子块parent_id读取父段，Java请求内去重、Python上下文去重；正文hash和定位再次核对，全部展开正文计6000固定本地编码token预算。Java另有24000字符父段传输保护；超长父段不展开，可使用已核验子块；超过token预算的上下文不入选。公开quote由代码从规范化原文取最多240代码点连续子串，正文/解析快照/存储键/租约不投影到公开事件。输出来源卡前再次Java复核，删除和版本切换不得复用旧来源。

Java独占Redis父段缓存，先MySQL核验资格/版/hash，再读版本化键并校验schema、身份、hash和定位；未命中、损坏或故障回同一MySQL正文。删除提交后事务外尽力清键，清理异常不能掩盖已提交删除；旧键迟到回填不改变资格。TTL1800秒+0–120抖动、128MiB/allkeys-lfu、256MiB容器内存、200ms客户端连接/命令超时均为待校准默认。缓存不持久化、不承担发布许可或恢复权威。

仅新增直接依赖Lettuce6.6.0.RELEASE及其锁定传递依赖redis-authx-core0.1.1-beta2。`dependency-comparison.json`对比接续前POM的110项既有依赖，版本均未改变。Redis镜像为官方7.4.12-bookworm，manifest摘要见计划第11节。C106已将Redis接入原S7一键启动及统一发布配置，未启动原演示实例；C107后续统一Compose范围另记。

LangGraph在原路由前接只读知识节点；知识路径不调用模型规划/生成或写工具。混合消息的知识事件独立产生，文档正文不送业务模型上下文，合法业务分支继续原Java核验/HITL。公开schema=1提供三个knowledge事件，assistant_message/done兼容，来源卡保留真实synthetic标识和定位，历史/刷新投影同样白名单过滤。旧演示在开关关闭时保持原路径。

### 8.2 实际验证

| 验证 | 最终结果 | 证据（work/knowledge下，运行材料不提交） |
|---|---|---|
| Python应用全量unittest | 489通过，0失败/0跳过 | `k3/python-tests.log`；新增K3 12项，含真实本地Chroma/BM25、来源先验、RRF、商品/预算、在途删除、FAQ共存及图分支 |
| Java相关全量 | 58通过，0失败/0跳过，15套件 | `k3-java-tests.log`、`k3/java-summary.json`；全部普通单元/契约及K1/K2/K3知识库MySQL集成。其他旧阶段数据库集成不在本批，不计为通过或跳过 |
| Node全量及构建 | 43通过，0失败/0跳过；Web构建通过 | `k3-node-tests.log`、`k3-web-build.log`；新增公开卡/事件脱敏检查 |
| Java打包 | 通过 | `k3-java-build.log`；skipTests打包不算额外测试通过 |
| S7启动脚本回归 | 2通过，0跳过 | `scripts/tests/test_s7_redis.py`；旧两端口配置兼容、三服务一键启动、Redis端口隔离；只用替身，不读S7私有配置 |
| Redis真实故障矩阵 | 通过 | MySQL搜索套件6项含命中/未命中、毒化摘要、TTL、同父单次读取、实际停止/重启、实际allkeys-lfu内存淘汰、删除交叠/旧键回填和清理异常；仅操作C99 Redis |
| Chrome顾客主线 | 通过 | `k3/browser-query.json`：5轮覆盖来源卡、中文问法/单位、错商品排除、保温杯污染场景不黑名单、混合查单、FAQ共存、歧义追问；pageerror/external_requests均0 |
| Java/Agent实际重启及删除刷新 | 通过 | `k3/browser-restore.json`：同一会话的追问重启后恢复，补充A17后来源可用，390px无横向溢出，删除三份资料和FAQ后重新加载，再问无新来源；两轮pageerror/external_requests均0 |
| 两路清理和数据库对账 | 通过 | `k3/final-evidence.json`：文档向量0、FAQ向量0、词法文件0，三个版本RETIRED/清理READY，无发布指针；ai_llm_call_log=0、refund_application=0、service_ticket=0 |
| 迁移完整性 | 通过 | V1–V12实库校验success，入口文件与1c0ab59逐字节相同，SHA256仍为`fe1bc25b1add205dd04dbafdf81cdcf95422519a0122c4584f4cad990b81e89a` |

观测而非性能承诺：首轮浏览器cold快照hits3/parent_reads4，后续warm为5/6；最后一次重启后为2/2，父段两次累计88.131ms、均值44.065ms。首轮五个浏览器操作从发送到SSE done和输入恢复约577.346/439.894/484.664/431.971/399.697ms；恢复后的两轮约617.781/392.360ms。只是本机微型Fake流程及客户端等待口径，不能推广为真实模型时延、缓存容量或≤3秒保证。

### 8.3 失败、边界与接续

首次Redis淘汰压力测试在极小maxmemory下产生OOM：Redis淘汰可淘汰键后仍可能不足以分配下一大值。原失败保留`k3-java-eviction-pressure-before.log`；测试改为接受该明确压力出口，并继续验证目标键确实被淘汰、evicted_keys增加及MySQL同版回填，再通过58项。没有把OOM首跑写成通过。

系统Python未安装httpx，夹具准备首次在导入时停止、无写入；改用锁定agent/.venv。浏览器先后误等空输入时的发送按钮和移动端隐藏订单标签，来源SSE或追问恢复子步骤虽完成，脚本整体未计通过；修正等待、保留失败JSON后重新保存追问并实际重启，最终query/restore完整通过。Maven沙箱DNS/插件前缀解析失败后显式使用受控网络及锁定插件完成依赖比较，不升级应用依赖。

运行使用`scripts/knowledge-k3-server.py`和专用work/knowledge/k3状态、scope、Fake collection，白名单加载C99七个MySQL字段及合成服务凭据，无dotenv或供应商配置。夹具经Java HTTP准备；Python不写业务MySQL。浏览器入口`verify_knowledge_k3_browser.cjs query/restore`，首次部署后再按报告重启应用；失败接续可用rearm保存新追问。独立SQL/双索引审计入口为`verify-knowledge-k3-evidence.py`。历史来源卡保留为历史，不当作删除后的新依据。

未验证真实Embedding或中文语义泛化、自然语言范围识别泛化、语义结论支持、多跳依赖、真实注入效果和大规模容量；K3路由为可配置词与元数据的确定性实现。没有知识生成式答复、knowledge_answer或逐结论语义核验，K4仍从受控多跳子图/预算及回答门禁接续。Redis客户端与本机流程通过不代表多实例/网络分区/断电全部性质。原演示库、封存库、S6材料及旧checkpoint未动，未推送。

## 9. C106/C107 单一Compose与演示组Redis交付（2026-12-05）

用户先要求Redis加入after-sales-s7-demo一次启动，随后明确选择全部Compose合成一个并迁移启动、验收、恢复脚本。本节替代第8节中“后续合并/未启动演示Redis”的中间状态。仅保留根docker-compose.yml；compose.s7.yml、compose.mysql.yml、compose.knowledge.yml、deploy/s7/compose.full.yml、bootstrap.yml、后端转发副本和新建中间redis-service.yml均已删除。

同一个文件保留release/infra/mysql/full四种已有契约。默认直接Compose仍为发布版after-sales-v10绑定data目录；S7入口仍是 `python3 scripts/s7.py up`，after-sales-s7-{instance}项目及mysql/chroma命名卷不变。独立MySQL入口改为 `scripts/mysql-compose.py`；三个MySQL启动/验证shell、K2/K3证据脚本、S7基础设施与C89全栈启动/验收/恢复调用均已迁移。C89管理员首启secret与短登录过期覆盖改为有界参数投影，不再写额外YAML。format=1/2备份格式和权威内容不变，Redis无持久数据不进入备份。

使用Docker原生config解析同文件的模式扩展，Python标准库选定完整模式并以私有临时JSON运行，不增加YAML库。临时目录0700、文件0600，结束或异常清理，SQL导入/快照stdin不被占用；不输出解析后的真实配置。Docker原生JSON已保留美元符号转义，不再次转义。根目录自动发现兼容后端目录，无第二份维护入口。当前运行手册区分release与S7，避免两者默认端口相同却误连另一数据布局。

实际证据：

- `verify-knowledge-compose.py`在删除旧文件前、后均通过：以虚构凭据将四种模式与1c0ab59旧配置逐项比较，已有服务完整定义及所有volume/network/secret相同，允许新增Redis；full仍仅gateway/java/agent/mysql、MySQL无宿主端口、agent保留嵌入式chroma卷。首启secret添加/移除、过期覆盖和后端父目录发现均通过。此项是配置验证，不是四模式实际重建恢复。
- 新增投影回归5项及S7回归2项，共7通过、0失败/0跳过；涵盖异常后私有文件清理、stdin可用、固定项目/字段白名单、不继承模型/Docker覆盖、首次secret和登录覆盖不污染普通模式。脚本py_compile和3个shell的bash -n通过。
- 独立C99经统一mysql模式 `up --no-recreate --wait mysql redis`通过，两容器健康。新入口再次只读审计：V1–V12校验和未变、模型日志/退款/工单均0，删除/派生索引清理计数保持第8节结果。证据 `k3/final-evidence.json`。
- 实际执行S7仅 `up --no-deps --pull never --wait redis`：`after-sales-s7-demo-redis-1`创建并健康，127.0.0.1:6379，PING=PONG。MySQL容器ID仍以9140bffdbc9e开头，Chroma仍以efeee1919448开头，未重建两者、未更换卷、未读取其私有口令或启动原应用。证据 `k3/demo-redis.json`，Docker Desktop同组可见。
- 配置回归首次对mem_limit使用整数严格比较失败（Docker config返回字符串）；改为等值数值校验后通过。美元符号初次重复转义被虚构密码用例发现，移除额外转义，原生JSON往返对比通过。初次失败不计通过。

本轮未在原演示库执行查询/迁移/夹具写入，未重新跑C89/C90整套建库、浏览器、快照导入或全栈恢复；旧报告保留历史路径和结果，现行手册列迁移映射。配置及单元回归不能替代完整实际恢复复验。K3既有Chrome来源卡/390px截图已视觉核对，删除后保留历史卡但新检索无来源；未引入K4。无模型/Embedding调用，无Key读取或远端推送。

## 10. C108 K4受控多跳与回答门禁（2026-12-05）

K4已完成，停在切片边界，未进入K5。按用户单独指示，开工先将既有4a2e5fd推送origin/main；K4新增只本地提交，不推送。没有读取/加载供应商Key，没有真实Qwen/Embedding调用，不新增依赖、表或迁移；V12文件与4a2e5fd逐字节相同。原演示/封存库、S6材料及旧checkpoint未改动。

### 10.1 实现与边界

`knowledge_graph.py`在LangGraph中增加prepare→retrieve→assess→draft→verify→publish子图，与父图共享受限状态及checkpointer。输入不带旧事件和历史模型消息，输出只追加本轮增量，避免重复拼接。状态只保存结构化子问题、绑定来源的实体/关系/事实、证据引用和有界原文、缺口、轮次/额度、固定停止码，不保存自由推理链。新用户补充是新轮次；同turn重入只复用已花额度并做当前性复核，不重新检索/生成。原有会话服务不自动续派重启中的知识任务；本轮验证的是已完成追问/答复/待确认状态的恢复，不宣称中途任意断电均可无损续算。

初始并列问题按Java配置的方面词表拆分，同一轮完成；依赖查询只能引用本轮已Java核验原文中的关系，关系对象须在该来源元数据内。元数据只帮助定位，不能自行授权商品→材料推导。查询由代码从已绑定关系及方面构造，模型不能自由发新工具或查别的店铺。各轮使用初始目录固定版本，来源返回/最终输出均由Java复核，版本切换或删除不偷换证据。

商品到材料、洗护适用条件和组合结论分开核定。混纺或未知纯度不得套纯料规则；未建模的限定条件在Mock下失败关闭。当前来源存在矛盾即停止：包括相同方面取值相反、纯料/通用规则在同一商品上的冲突，以及跨来源材料关系不一致；不把两个材料声明擅自当混纺。明确新版本替代由MySQL当前发布指针决定，跨文档的自行替代文字不会撤销其他当前来源。

`knowledge_budget.py`全请求共享额度：3轮、6子查询、每路每查询≤10候选、60去重来源子块、6000本地cl100k_base证据token，父段/FAQ跨查询去重；最终证据JSON中的标识、定位和元数据也受6000约束，计数可保守高估。规划/补查3、草稿1、语义核验1，既有业务规划、生成、FAQ核验及重试同类调用共同计入；不足时原业务用确定性兜底。时间取60秒和现有窗口剩余时间较小值，重复/无进展/冲突/异常/达限停止补查，不另开预算。环境参数只能收紧，默认值仍待真实规模校准。

Mock通过已有MockModelAdapter新增knowledge结构化操作，复用Mock不造模型日志的契约。真实提供方在应用初始化时即拒绝回答能力配置，早于适配器构造；不接付费路径。Fake文档目标为knowledge_k2_verify_k4_c108，FAQ测试目标允许严格的K3/K4隔离前缀，禁止真实/历史目标。并非将子查询数直接当作未来供应商HTTP数，未来真实Embedding/重试须另批额度并逐实际适配器调用对账。

通用知识先生成严格结构化claim，只能选择允许事实ID、实体和依赖链；不接受自由答复字段。语义节点逐项返回完整绑定、实体/条件/组合核验和来源ID，代码校对实际claim/引用集合，再从Java规范原文按连续位置取摘录，以固定模板渲染。supported标签不能释放自由文本；缺证或不通过项移除，遗漏方面重新计算，部分有据标partial。输出前最后Java复核，失败转固定服务异常答复，无结论泄漏。缺证、明确越界、服务异常三个固定礼貌出口分开，冲突另有固定说明；未检出不宣称资料库绝对不存在。

纯政策继续原确定性FAQ路径；统一FAQ/文档结论有独立替身共存用例。混合消息的知识答复不进业务模型上下文，合法查单/退款预检仍经Java与原HITL，知识节点无写工具。提示词落实方案第6节，将文档、工具文本及用户引述视为数据。范围由Java正向主题/元数据和结构化判断驱动，无“水杯”等黑名单。

### 10.2 开关与公开契约

| 配置 | 默认/作用 |
|---|---|
| Java knowledge.answer.enabled / Agent KNOWLEDGE_ANSWER_ENABLED | false，开启K4回答门禁；要求检索已开启且本轮为Mock |
| Java knowledge.multihop.enabled / Agent KNOWLEDGE_MULTIHOP_ENABLED | false，允许有证据依赖补查；关闭时仍可单轮回答核验 |
| Java knowledge.search.scope-description / scope-subjects / aspect-terms-json | 服务端范围描述、正向主题、方面词表，不由浏览器指定店铺 |
| KNOWLEDGE_MAX_ROUNDS/QUERIES/BLOCKS/TOKENS | 3/6/60/6000，只能收紧 |
| KNOWLEDGE_MAX_PLANS/DRAFTS/VERIFICATIONS/SECONDS | 3/1/1/60，只能收紧 |

两端开关须一致；目录capabilities独立核定，错误配置失败关闭。回答/多跳关闭时K3单轮行为不变，旧演示默认仍不接知识能力。新增公开schema=1 `knowledge_answer(content/citations/status)`，兼容三种K3事件及assistant_message/done。Agent公开历史和Web均白名单投影，隐藏状态、提示词、原件键、租约和全文不公开。管理员READY文案改为“索引已发布（检索与回答需单独开启）”，不将索引READY冒充可回答或生产生效。

### 10.3 实际验证证据

运行材料仅保存在work/knowledge，原件、凭据、SQLite、日志和截图不提交。

| 项目 | 最终结果与证据 |
|---|---|
| K4针对性离线 | 33通过，0跳过；`k4-gates-final.log`。真实本地Chroma/BM25＋测试权威协议：双来源依赖、并列比较、断链/错实体/混纺/纯料限定、部分有据、中文/款号、注入/越界/混合查单、原政策路径、统一FAQ/文档、冲突/限定重叠、最终删除/版本切换、伪造claim/自由文本/只给supported标签拒绝、额度/重入/共享调用、元数据token及提供方启动拒绝 |
| Python全量 | 522通过，0失败/0错误/0跳过；`k4-python-final-all.log`，含原K1–K3与退款/工单/HITL回归 |
| Java相关全量 | 59通过，0失败/0错误/0跳过，15套件；`k4-java-final-tests.log`、`k4-java-summary.json`。选择全部普通单元/契约及知识库MySQL集成，新增默认关闭/范围契约；旧阶段未选择的数据库套件不算通过或跳过，target中的旧XML不混入计数 |
| Node全量/Web构建 | 44通过，0失败/0跳过；`k4-node-final.log`、`k4-web-final-build.log`。含新答复事件严格白名单和中性READY文案 |
| Java打包 | 通过；`k4-java-build.log`。skipTests打包不计额外测试通过 |
| 独立索引/数据库 | 仅after-sales-knowledge-c99、3339及Redis6339，未重建卷。K4专用scope九版本READY，9权威子块=9实际Fake向量，9本地词法清单；`k4/final-evidence.json` |
| Chrome首段 | `k4/browser-query.json`10轮通过：A17→F03双引用、部分支持、混纺/断链拒答、越界、保温杯污染洗护、冲突、文档/用户引述不触发写工具、越界＋合法查单、歧义追问 |
| 实际重启/刷新 | `k4/browser-restore.json`2轮通过：Java/Agent重启后同会话追问恢复，补充A17后引用回答，刷新与390px显示；随后混合退款到Java预检/显式确认页，未点击确认 |
| 确认前二次重启 | `k4/browser-approval-restored.json`通过，Java再次复核后确认按钮可用，仍未点击；`approval-after-restart.png`已视觉核对 |
| 最终代码Chrome抽查 | `k4/browser-smoke.json`3轮通过，多跳/冲突/混纺；合计15轮，所有浏览器阶段pageerror=0/external_requests=0 |
| 管理员文案 | `k4/browser-admin-copy.json`只读通过；桌面/390px截图视觉核对、无横向溢出。不把文案检查当成K5导入全链路验收 |
| 只读对账 | `k4/db-before-refund.json`→`final-evidence.json`：ai_llm_call_log=0、refund_application=0、service_ticket=0；refund_preview由0→1，未确认。15个独立轮次checkpoint预算逐项核对，最大2轮/2查询/3去重块/2056证据token；同类调用最大plan3/draft1/verify1 |
| 迁移/依赖 | V1–V12实库success及checksum未变，入口SHA256仍fe1bc25b1add205dd04dbafdf81cdcf95422519a0122c4584f4cad990b81e89a；未改依赖锁或Compose映射 |

仅本机Fake流程观测：15轮从发送到done及UI恢复约351.472–744.275ms，多跳轮平均490.342ms，单轮检索平均430.712ms；追问无检索单列，不混作单轮检索。不是模型时延、真实检索效果或≤3秒承诺。默认最大3轮等硬限由收紧限额/拒绝扩大/无进展/重入用例验证；这15条实际题单最多2轮，不冒称浏览器跑满3轮、6查询或6000token压力。

### 10.4 首跑与保留边界

Java首跑因C99容器停止而连接拒绝，58项中21错误，未记通过；经统一Compose mysql模式 `--no-recreate --pull never`启动原两个容器后相关59项通过。Python首次沙箱内3个容器解析用例PARSE_REJECTED，改在允许本地Docker的环境运行全量通过，原失败日志保留。早期伪造claim测试出现partial与missing差异，随后细化烘干方面覆盖和丢弃结论后的缺口重算，最终回归通过。

K4服务首启被K3专用Fake FAQ前缀守卫拒绝，加入严格K4隔离目标并新增拒绝历史目标测试后恢复。夹具新建第二个demo-user绑定账号收到409，未改原账号，明确复用C99已有K3合成顾客；K4文档/索引/checkpoint仍独立。退款浏览器等待由“按钮存在”加强为“Java复核后按钮可用”，仍未操作。文案技能context引擎未安装且缓存目录无写权限，未安装/下载引擎，按已有源码和浏览器视觉核对，不宣称技能扫描通过。

Mock仅识别可审计合成语法，真实范围识别、关系提取、中文泛化、组合结论质量和注入绕过率均未验证；未知条件失败关闭。当前受控关系类型围绕明确商品→材料与洗护适用，不能冒称支持任意领域关系或任意长链。固定提示词与语义节点不是数学正确性保证。本轮没有真实供应商调用日志，也不造Fake日志证明效果。

未重新执行原演示环境、封存S6评测、K5新独立库的完整导入→问答→删除/刷新矩阵、大规模/多实例/断电压力或付费效果对照。旧通用业务时间线仍采用既有五阶段展示；knowledge事件与答复卡已兼容，不把时间线“done”当成退款提交证据，以Java回执/数据库为准。独立K4应用服务验收后停止，C99 MySQL/Redis也恢复为开工前的停止状态；卷、夹具、索引、待确认状态和本地证据保留。

### 10.5 K5接续点（未开始）

下一片按原计划新建独立MySQL/配置及Fake状态，完整走浏览器导入到问答/删除/刷新、故障与预算全矩阵、双服务恢复和日志对账；不要把本轮15轮替身验证当K5已完成。可复用K4离线矩阵及启动/只读审计脚本，替换为新环境并冻结新夹具。真实模型、真实多跳/注入效果仍需新题单、语料、额度和单独授权，不继承C97或任何旧账本；当前不执行。

## 11. C110/C111 K5无付费验收与离线真实接线准备（2026-12-05—06）

本轮完成K5_LIVE_PLAN第1–3步，输出冻结确认包后停止；未进入付费C项、新账本领用或派发。用户指定的ec37e69已推送（原SSH22连接失败，改用GitHub官方SSH443成功；未永久修改远端配置），本轮新增只本地提交。C111另确认窄范围混合路由修正，不是付费授权。

### 11.1 新独立环境与实现

统一根Compose mysql模式创建`after-sales-knowledge-k5-verify`，全新MySQL卷、database=`after_sales_knowledge_k5_verify`、MySQL3349、Redis6349；私密`.env.mysql.knowledge-k5`仅MySQL白名单字段，由本轮随机生成，未加载旧配置或任何供应商Key。应用18094/18095/15181，独立`work/knowledge/k5`原件/SQLite/派生目录，scope=`knowledge-k5-browser`，文档Fake collection=`knowledge_k2_verify_k5_c110`、FAQ=`knowledge_k5_verify_faq_c110`。C99停止状态、演示S7容器/数据、封存S6/旧账本/旧halt未修改。V1–V12迁移入口字节与ec37e69一致，无新表/依赖升级。

复用测试代码在新库重新执行，不复用C99数据当基线。知识MySQL测试增加明确库/Redis双白名单和本轮原件路径，阻止故障测试命中演示资源。TXT/Markdown/DOCX/PDF仍经既有禁网Linux解析容器；分块/索引/权威职责、阻塞调度器和后台容量不改变。

离线接线新增独立候选费用策略与模拟持久预约器、Qwen结构化plan/draft/verify、既有DashScope文档/查询Embedding显式注入入口、worker线程向量桥接和真实目标描述。没有在线派发器或付费账本；普通服务保留K4 Mock守卫，`KNOWLEDGE_LIVE_ENABLED=false`，单独设true直接拒绝启动。离线入口只允许准确类型MockTransport＋字面测试凭据，不可fallback到真实客户端。Key仅准备纯字段解析及全门禁后的路径检查，本轮从未打开agent/.env。

候选费用与端点/请求/模型/usage/条数/text_type/索引/维度/有限数值守卫独立于2026-11-04旧qwen-plus费率；每HTTP先模拟持久预约，HTTP错误/usage未知或不合法保留预约并halt，重启不清停测。并行向量worker与FAQ lane共用线程锁。Mock响应经真实SDK序列化和Pydantic解析，模型调用日志通过受控skip_publish抑制，不伪造真实记录。真实Supplier Tokenizer/已领用账本/在线运行能力仍须在将来的完整授权后安装复核；测试oracle不作供应商计费证据。

本轮发现并修正：方面覆盖须逐目标实体检查，防止只答一个商品就标完整；完整证据JSON恰好6000 token时记录停止；“F03材料的洗护”不制造未问的成分子问题；Fake FAQ语法不得用不相关的寄回政策填保修缺口。草稿/核验输入现在均带本题问题以判断相关性。

C111：只有已核验的知识问＋一个明确退款预检、没有额外售后政策/投诉/引述/含糊目标时，省去旧规划强制的重复FAQ；Java依赖、权限、金额和HITL不变。反例保留旧路径，未全局改变退款/工单授权。此修改解决知识verify1耗尽后重复FAQ核验被额度守卫拒绝的问题，不扩大预算。

### 11.2 实际验证

所有原始日志、原件、SQLite和截图仅留`work/knowledge/k5`，不提交。以下为本轮实际运行，跳过不计通过。

| 项目 | 本轮最终证据 |
|---|---|
| Python全量 | **545通过，0失败/错误/跳过**，`python-final-policy.log`；含16项新真实接线准备、4项压力/相关性及3项C111回归。此前522/526仅中间基线，不替代最终545 |
| 脚本Python全量 | **82通过，0跳过**，`scripts-full.log`，包含Compose/S7/旧评测入口回归；不执行旧付费批次 |
| Java相关 | **59通过，0失败/错误/跳过，15套件**，`java-final.log`、`java-suites.json`；全普通单元/契约＋知识MySQL集成，全部在新K5库。其他历史阶段数据库套件未选择，不冒称通过或计作本次跳过 |
| 前端/脚本Node | **44＋3通过，0跳过**，`node-full.log`、`node-scripts-full.log`；原条件跳过的Chrome计时测试显式提供本机模块/浏览器后实际通过，其确认按钮仅本地桩页面，不访问业务库 |
| 构建 | Vue构建通过`web-build.log`；Java mvnw打包通过`java-build.log`，打包的skipTests不计额外测试通过 |
| 预算实际压力 | `pressure-final.log`及最终全量测试：真实LangGraph＋新临时Chroma/Fake权威协议触达**3轮/6查询、60块、完整证据JSON6000本地token**及对应停止码；不是浏览器题单或供应商token压力，也不复用C99数据 |
| 新库故障矩阵 | MySQL导入/解析租约与旧ACK、幂等/快照回滚/删除；双清单对账、索引部分失败/新版保旧/旧版迟到/有限重试/退役不复活/配置漂移；权限/当前版/hash/错商品校验。Java实库＋Python新临时派生索引分别验证，未声称每个故障都在浏览器注入 |
| Redis实故障 | 新6349容器停止/重启、实际淘汰、污染/旧键/TTL、删除并发与迟到回填、缓存清理失败；仍以MySQL同版为准，相关MySQL套件实际通过，未承诺3秒 |
| 解析/长句/表格/硬限 | Python全量实际运行Linux容器解析TXT/MD/DOCX/文字PDF、解压/资源/注入拒绝，父子分块/表头单位/定位/长句拒绝及工程限额；Fake不证明真实模型语义 |
| 管理员Chrome | `browser-import.json`：实际上传UI-T17→解析预览→确认→索引READY；`browser-delete.json`：删除→异步双索引清理→刷新仍失效。D01–D08/F01另经Java API实际解析/确认/发布，不冒称全部人工逐文件上传 |
| 顾客Chrome | `browser-query.json`11轮：单轮来源、UI-T17/A17双引用、部分有据、混纺/断链缺口、越界、保温杯污染的洗护、注入引述无写工具、混合查单、商品歧义。`browser-deleted-check.json`删除后新会话无来源，回原路由安全追问 |
| 双服务实际重启 | `browser-restore.json`：Java/Agent重启后同会话知识追问恢复、补充A17、来源刷新及390px；混合退款Java预检至可用确认页。`browser-approval-restored.json`：再重启后待确认状态恢复且未点击 |
| 后台中断实际恢复 | `recovery-evidence.json`：独立REC31夹具已确认INDEX_PENDING，在暂停调度并停止进程后，用相同任务重启发布READY，再删除/清理；不混进付费语料 |
| C111最终Chrome | `browser-c111.json`3轮：F03单轮1查询、A17/C20两链4文档、混合预检至确认页；没有重复FAQ或verification_error事件，未点击确认 |
| 视口与截图 | 桌面1360、390px断言无横向溢出；已核对管理员移动长图、顾客桌面和`customer-mobile-viewport.png`实际390px视口。顾客早期fullPage长图有Chrome拼接重复，保留但不作为视觉无缺陷证明；视口截图显示两来源及预检过期状态（截图时自然过期），未重新发预检 |
| 最终只读对账 | `free-evidence.json`：**ai_llm_call_log=0，refund_application=0，service_ticket=0，refund_preview=8**；8次为浏览器及多轮排练/诊断的已授权预检，不隐去失败轮。13轮所选公开会话checkpoint额度核对；所有知识/业务均未提交 |
| 语料与清单 | D01–D08各1父块＋1子块，8当前权威子块＝8 Fake向量＝8词法清单，F01 READY；实际文件/快照/块hash逐项核对；任务及sys_operation_log分组保留在`free-evidence.json` |

冲突来源、错实体/混纺、版本固定/在途删除、注入、最终Java复核/伪造claim、查询重复/无进展/服务异常等在本轮全量Fake矩阵重新通过；测试协议/分块/门禁正确不等于真实多跳或注入防护效果通过。

### 11.3 失败记录与修正边界

首轮压力发现多实体覆盖和恰好6000 token停止码问题，原失败保留`pressure-before.log`。Python首次沙箱内3项容器解析错误，另有1项FAQ相关性回归失败；调整Docker运行权限与FAQ元数据相关性后最终全量通过，保留`python-before.log`。

Chrome多次测试脚本沿用了旧夹具带空格标题、误把删除状态写DELETED（实际契约RETIRED＋deleted）、已消费追问后重复恢复、服务刚启动未就绪；均核对实际SSE/API后修正脚本，未改业务状态迎合断言。部分早期同名失败文件在修正重跑时被覆盖，后续改为时间戳归档；保留当前可用失败文件，但不声称每次失败均有独立完整归档。数据库文本hash首次导出为问号，服务端SHA2/HEX证明原字节正确；MySQL客户端改显式utf8mb4后逐块一致。

真实SDK离线首跑发现base_url多了一层chat及空limits默认处理，修正后16项适配器/费用门禁通过。Q12诊断实际已到LangGraph interrupt，脚本最初误期待只在SSE投影时生成的approval_required；同时确认重复FAQ核验触达共享额度，按用户C111修正并补正反例，最终浏览器与18次排练均无该错误。F03方面判定与A档引文复核也分别修正后完整重跑。原rehearsal目录和模拟预约状态均保留，不清旧失败/停测，不把失败替换成语义通过。

### 11.4 冻结包与下一步

[确认包](KNOWLEDGE_RAG_K5_LIVE_PLAN.md#9-c110-排练冻结确认包输出后停止)及[`freeze.json`](../scripts/fixtures/knowledge-k5/freeze.json)包含12题/锚题/分母、原件/快照/父子块/FAQhash、代码/配置/提示词hash、候选规格/费用、全部逐HTTP模拟序列与整数微元预约。C12/A3/B3共18次，**45 Qwen＋58 Embedding（文档9）＝103 HTTP**，相对49/58/107草案减少4次Qwen，原因见确认包。模拟usage算术¥0.406004不是真实费用；候选输入65536/输出1536的接受usage费用上界合计¥2.783488，峰值待结预约¥1.147341。

候选qwen3.8-flash非思考/北京输入0.8输出2.7元每百万token、text-embedding-v4/1024/0.5元每百万token、输入输出限额及¥10/120/50/70/文档10仍待逐项明确确认。当前模型是别名，不声称权重不可变。18题Fake状态不计真实正确率/拒答率，不给真实效果评分或性能承诺。

真实付费入口尚未安装；需要后续明确确认冻结包后登记新付费C项、创建并领用独立新账本、校验实际token计数/费率与冻结摘要、接入在线运行能力及日志对账后才能读取agent/.env目标Key并派发。旧C97/S6额度与halt不继承/不解除。用户提出转真实测试时已告知当前无付费已通过，不需要跳过；本轮仍无完整本批付费数字授权，未试发任何真实请求。

本轮应用及K5 MySQL/Redis均已停止，原件/卷/Fake索引/SQLite/待确认（后自然过期）状态及全部现存证据保留。当前停在第3步确认包，等待用户逐项确认，不推送本轮新增提交。


## 12. C112真实小批（2026-12-06）

### 12.1 授权与启动前结果

用户已对题单/语料/18次分母、模型/Token限额/费率/完整预约、¥10/120HTTP/50Qwen/70Embedding（文档10）与Key/写入/停止/对账逐项确认，登记C112；不是继承C97或解除旧halt。原C110准备提交065e6bd及冻结摘要保留，C112在线入口另做实现摘要。

新增固定路径新SQLite账本、已领用能力对象与C112真实指纹/collection/Java接线，普通默认Mock守卫保留。仅允许冻结题目一次新会话，逐HTTP事务预约、总量/逐题硬限与禁止重试；HTTP/usage/Schema/Java源核验/代码守卫失败立即停止，未知保留完整预约。Java业务HTTP额外只许查单/物流/预检/预检状态，提交退款/建单即使模型或UI尝试也被拦截。

模型关系ID与连续文本跨度由代码提供候选，模型不计算SHA或字符位置；候选共现不自动成为事实，仍须模型提议完整事实、原文绑定及逐结论核验。此处不增模型调用或关系类型，提示词与Schema摘要不变；内部增加候选数据以完成真实接线。

新scope与新UUID的同一合成语料经Java重新解析确认，原件/规范快照/父子块正文hash与C110冻结值相同，仍8子块＋1FAQ，保存在work/knowledge/k5-live-c112/sources.json；原Fake数据与证据不重命名或复用。新真实目标为knowledge_k5_live_c112及knowledge_k5_live_faq_c112，派生目录独立，测试能力只用临时目录/MockTransport并带test_only隔离，不能给真实库写Fake向量。

启动前全量Python556项、Java相关60项零失败/跳过，Java打包通过；最后增加worker主循环回传、停止闸门和候选跨度后，12项在线运行器替身、109项知识矩阵（Docker权限环境）以及5项路由/关系/跨度契约分别通过，记录work/knowledge/k5/c112-*.log。曾有一次知识矩阵沙箱内3项解析被拒，保留原日志并在Docker权限下复跑通过，不计作实现错误或通过。新代码未加载Key或出站时，公开费率/容量复核与TLS证书验证握手通过；不会把TLS握手计作HTTP或模型调用。

本地Token预检采用有明确标识的UTF-8 byte-BPE保守上界（聊天另加模板余量），不冒称供应商精确词表或计费；真实usage逐次必须不超过该上界与已确认限制，否则保留完整容量预约并停。实际费用只用供应商usage按最高原价结算；cl100k仍仅本地证据/分块保护。在线启动在全部启动检查/源码摘要相符后先领取新账本，再只解析agent/.env的DASHSCOPE_API_KEY。实际结果见随后追加记录。


### 12.2 实际结果与停测

C112 独立账本已领用，启动器通过冻结摘要与实现哈希检查后仅解析指定文件中的 DASHSCOPE_API_KEY。上次自动审批因额度不足中断在只读基线，本次按同一授权重新获准完成该核对。启动前模型日志、退款申请、工单均为 0，库内已有 8 条 C110 预检。

C112 八个文档子块和一条 FAQ 已由百炼真实向量化。Java 确认全部 READY，8 个向量元数据与目标版本/子块哈希匹配，8 份词法清单存在，FAQ 同步 READY。索引阶段 9 次 Embedding 对上 9 条 Java 日志，整数费用上界 109 微元。

| 题目 | 浏览器结果 | 发请求到 done | Qwen / 查询 Embedding | 输入 / 输出 Token | 费用上界 |
|---|---|---:|---:|---:|---:|
| C/Q01 | 通过，FAQ 引用支持保留寄回凭据 | 2.4423 s | 2 / 1 | 2452 / 148 | ¥0.002358 |
| C/Q02 | 通过，A17 的长度为 72cm，原文引用正确 | 5.0367 s | 3 / 2 | 12274 / 290 | ¥0.010595 |
| C/Q03 | 通过，B18 使用 F04 且为混纺，两条原文都被引用 | 8.4298 s | 3 / 4 | 9771 / 528 | ¥0.009227 |
| C/Q04 | 执行错误，已找到 F03 洗护资料，评估阶段失败并返回安全答复，无引文 | 2.2551 s | 1 / 2 | 5020 / 173 | ¥0.004470 |

Q04 没有抵达草稿或语义核验。账本与 Java 日志显示本题三次供应商 HTTP 都成功并有合法 usage。检查点显示评估停止码 assessment_failure，进入评估的相关来源为 e1「F03统一洗护」，同时召回 e2「店铺寄回政策」。进入输出时未绑定任何事实。该版本将评估异常统一记录为 C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE，未保留可定位具体字段的错误码或模型事实提议，因此无法从本批证据判定具体失败的事实或字段。后续离线诊断可在保持门禁的前提下区分来源 ID、跨度、实体和关系错误，避免再次只得到通用停测码。

整批 27 次 HTTP，其中 9 次 Qwen、18 次 Embedding（索引 9、查询 9）。费用上界 **¥0.026759**，27 条均结清，未知预留 ¥0。27 个 call_id、模型、usage 与 turn_id 逐笔匹配 Java 持久日志。问答请求对应各题浏览器 done，包括已记录为执行错误的 Q04。C/Q05–Q12 与 A、B 的 6 个锚题共 14 场未执行。保留原 C12/A3/B3 分母，真实多跳、三档对照、拒答与注入效果没有本批测量结果。

独立库最终 ai_llm_call_log=27、refund_application=0、service_ticket=0、refund_preview=8，C112 新增预检为 0。Java、Agent、Web、独立 MySQL 和 Redis 已停止，卷、真实索引和账本 halt 保留。未重跑或补派。启动前检查新增了文档正文哈希复核、同源第二次文档调用禁止和仅 C/Q12 允许预检写入，追加的 13 项在线运行器替身测试通过。

证据保存在 `work/knowledge/k5-live-c112/`。索引见 `index-evidence.json` 与 `index-audit.json`，四场浏览器记录见 `browser-results.json`，最终核对见 `final-audit.json` 与 `run-summary.json`，账本见 `ledger/budget.sqlite`。本地证据、原件和 Key 不随提交发布。
