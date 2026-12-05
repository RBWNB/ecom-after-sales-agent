# C99 文档知识库实施计划

当前进度：K1 已交付；K2 准备与分块基础测试已推进，C101 词表已校验，整版发布尚未完成；K3–K5 未开始。K2 断点见第7节，实际验证边界见 [实施记录](KNOWLEDGE_RAG_REPORT.md)。

2026-12-05。唯一需求基线：[已采纳方案](KNOWLEDGE_RAG_PROPOSAL.md)。范围和授权见 DECISIONS C99。当前仅冻结工程契约，不代表实现或验收通过；实际结果见 KNOWLEDGE_RAG_REPORT。

## 1. 数据与迁移

追加 `portal V12__create_knowledge_library.sql` 至 `db/migrations.sql`；V1–V11 段正文不变，演示模式不读 V12。新表：

- `knowledge_document`：document_id PK、scope_id（服务配置）、title、current_version_id（可空）、deleted_at、created_at；发布指针只由 Java 原子更新。
- `knowledge_version`：version_id PK、document_id FK、actor_id、request_id（与 actor_id 联合唯一）、request_hash、metadata_json、file_key（不投影）、file_hash、file_bytes、file_format、state、snapshot_json（不可变解析段与定位）、snapshot_hash、confirmed_at、created_at。版本正文和元数据不可变；更新文件新增版本。状态为 PARSE_PENDING/PARSING/AWAITING_CONFIRMATION/INDEX_PENDING/INDEXING/READY/FAILED/RETIRED。
- `knowledge_chunk`：chunk_id PK、version_id FK、ordinal（版本内唯一）、parent_id、text、text_hash、locator_json、metadata_json；K2 建立，不变块归属版本。
- `knowledge_task`：task_id PK、version_id FK、kind（PARSE/INDEX/DELETE）、state（PENDING/RUNNING/READY/FAILED）、attempts、lease_token、lease_until、safe_error_code、target_fingerprint、manifest_hash、updated_at；(version_id,kind)唯一。领取和 ACK 短事务；外部工作在事务外。

原件在 `knowledge.storage-path`（默认 `./data/knowledge-originals`）以随机 UUID 键独占写入、私有权限保存，不用文件名寻址；磁盘不可用则不创建可派发版本。原件、MySQL、指纹配置共同备份。孤立原件保留，不在本轮自动清理。Java/MySQL 的已确认快照为在线权威，Python 只经 HTTP。

## 2. API 与权限

能力开关 `knowledge.enabled=false`，同时必须 `business-mysql` + `after-sales.auth.mode=sa-token` 才提供入口。管理员权限沿用 `/api/admin` 与防跨站请求头，内部接口沿用双向服务凭据。

| API | 契约 |
|---|---|
| GET `/api/admin/knowledge/documents` | 分页文档/版本及状态，不返回存储键，不派发检索 |
| POST `/api/admin/knowledge/documents` | multipart `file` + JSON `metadata`：request_id/title/category/product_refs/material_refs/aliases/synthetic；首个版本。scope_id 仅服务配置 |
| POST `/api/admin/knowledge/documents/{id}/versions` | 同上传格式新增版本，不能修改旧版 |
| GET `/api/admin/knowledge/versions/{id}` | 元数据、解析预览、状态、安全错误及快照摘要，不暴露内部租约 |
| POST `/api/admin/knowledge/versions/{id}/confirm` | 显式 confirmed=true + snapshot_hash；匹配当前解析快照才进入 INDEX_PENDING，不表示已发布 |
| POST `/api/admin/knowledge/versions/{id}/retry` | 原任务重新进入有限重试周期；不得复活删除/退役版本 |
| DELETE `/api/admin/knowledge/documents/{id}` | Java 墓碑及撤销当前指针，立即失效，异步双索引清理 |
| GET `/internal/knowledge/versions/{id}/file` | 受认证原件字节，无用户路径参数 |
| GET `/internal/knowledge/versions/{id}/source` | 原件格式/hash/受控元数据及解析/索引目标 |
| POST `/internal/knowledge/validate` | 核对来源类型/版本/块/hash/指纹/范围，返回权威片段 |
| POST Agent `/internal/admin/knowledge/parse` | Java 派发 version_id/file_hash；Python 回取原件，返回规范化段落、定位、parser_version；不读 Key、不调用模型 |
| POST Agent `/internal/admin/knowledge/index` | 固定版本/hash/目标/清单幂等构建，K2 接入 |

错误固定码：KNOWLEDGE_INVALID/NOT_FOUND/CONFLICT/DISABLED/STORAGE_UNAVAILABLE/PARSE_REJECTED/PARSE_CONFIRMATION_PENDING。未知内部错误不得带原文/路径。保存、确认、删除及重试成功审计与状态同事务；失败审计另起事务。

## 3. 解析、分块、指纹与默认硬限

所有上限是可配置工程默认，待实测校准：10 MiB、PDF 200 页、规范化正文 500000 Unicode 字符、1000 个段/块。按 C100 使用本地 Linux 解析容器（应用服务仍手动启动），禁网/只读根文件系统/无挂载/non-root，内存与交换内存合计硬限 512 MiB、CPU 配额 1 核、进程数 32；容器内地址空间 512 MiB、CPU 15 秒，解析工作超时 20 秒（取消清理另限 5 秒，Java RPC 45 秒、租约 90 秒）、最多 2 个并发解析；DOCX 最多 2000 ZIP 条目、解压总量 50 MiB、单条 10 MiB、膨胀比 100，拒绝 DTD/实体和宏，绝不访问远程资源。PDF 无文本、加密及结构无法可靠预览时拒绝发布，不做 OCR。原文定位为页/段/表格行，DOCX 不伪造页码。

TXT/MD 用标准库 UTF-8 严格解码；DOCX 用 zipfile + ElementTree，保留表头与行上下文。PDF 仅新增锁定 `pypdf==6.4.2`（纯 Python、无需 OCR 模型）；实现前验证 Python 3.13 兼容与安装锁，不升级原依赖。BM25 采用本地实现加中文字符二元组和完整款号/数字单位 token，不新增 BM25/中文分词依赖；K3 测词法边界。已锁定的 tiktoken 用于 token 限额，词表资产不可运行时下载；K2 冻结可用本地编码及离线装载规则。

解析快照 JSON schema=1：parser_version、blocks（ordinal/kind/heading_path/text/locator）；Java 重新校验序号、长度、字段白名单和定位，再计算规范 JSON SHA256。正文规范化仅 CRLF→LF、Unicode NFC、段边空白裁剪，保留原文映射。

K2 以结构段为父块，子块目标 300–600 token，同父段最多 50 token 重叠，表格每行携带表头与单位；商品边界不跨段合并。指纹 `knowledge-v1|parser-v1|split-v1|embedding_model|dimension|cosine|collection|lexical-v1`，与 faq-v1 分开。每个版本快照、块 ID/hash、两路索引清单匹配后才能 READY + 原子切换 current_version_id。失败保留旧发布版，删除/撤销绝不回退。

Java 导入设置可用 `knowledge.max-bytes/max-characters/max-blocks` 收紧；Python 解析设置用 `KNOWLEDGE_PARSE_FILE_BYTES/PAGES/CHARACTERS/BLOCKS/ZIP_ENTRIES/ZIP_BYTES/ZIP_ENTRY_BYTES/ZIP_RATIO/MEMORY_BYTES/CPU_SECONDS`，及 `KNOWLEDGE_PARSE_TIMEOUT_SECONDS/CONCURRENCY` 收紧。首版禁止突破上述安全上限，增大须重新校准；镜像用 `KNOWLEDGE_PARSER_IMAGE` 显式指定，不在解析时自动拉取。

## 4. 检索与公开契约

知识只读子图；FAQ 和文档分别经 Java 验证后以统一候选汇合，原 FAQ API/表/演示/历史保持兼容。向量和 BM25 每路每查询最多 10 个，权威校验后去重/RRF，不直接相加分数。有界父段展开也核验并计预算。

最多 3 轮、6 子查询、60 去重块、6000 token 最终证据；规划/补查最多 3 次、生成 1 次、语义核验 1 次，含原节点及重试。知识 deadline=60 秒，与现有 90 秒执行窗口取较小值。重复查询、无进展、冲突、不可核验或任何额度用尽即停；每文档版本全程固定。无新增付费配置或运行入口，本轮供应商计数恒为零。

公开事件 schema=1：`knowledge_search_started`（round/subquery_count）、`knowledge_search_result`（round/status/source_refs）、`knowledge_evidence_result`（status/missing_aspects）、`knowledge_answer`（content/citations/status）。引用由代码绑定 source_type/document_id/version_id/chunk_id/hash/title/locator/quote/synthetic；不公开文件键、租约、原件全文、隐藏推理。现有 `assistant_message/done` 兼容，状态与图内消息同步。

范围由配置和元数据驱动，禁止服装关键词黑名单；不明确商品先追问。文档、工具、用户引述都是数据，不能增加工具权限。知识缺证、越界、服务异常分别固定答复；混合业务继续走原 Java/HITL，知识路径不调用写工具。

## 5. 切片门槛

| 切片 | 必须实际通过后才进入下一片 |
|---|---|
| K1 | 四格式与错误/超限/ZIP/XML/无文本 PDF；存储键/权限/幂等；Java 事务、过期领取/旧回执/删除阻断；上传/预览/确认/重试 UI；相关 Python/Java/Node 测试和构建 |
| K2 | 块与原文定位、表头/单位、指纹、部分索引失败不发布、全清单对账、旧 ACK/重启/新版发布与删除 |
| K3 | 中文/款号/单位混合召回、权威先验、RRF、FAQ兼容、父段预算/校验、错商品/歧义追问 |
| K4 | 跨文档依赖、错实体/混纺、缺中间关系、部分有据、注入/越界与混合请求、版本固定/预算/无进展停、语义核验与最终复核 |
| K5 | 新独立 MySQL 与配置、真实浏览器上传→问答→删除→刷新、Java/Agent 重启、日志对账和全部无付费矩阵。Fake 只证明流程 |

每片验证后 Conventional Commit，仅暂存自己修改内容。报告逐项记录通过、失败、跳过及未执行，未完成时停在切片边界；不推送。`.agents/`、skills-lock.json、私密配置、work/数据库/原件/构建产物不提交。

## 6. C100 解析运行补充

本机 macOS 沙箱内外均拒绝 RLIMIT_AS/DATA/RSS，未绕过限制。用户选择本地 Linux 容器；新增 deploy/knowledge/parser.Dockerfile 和 scripts/build-knowledge-parser.sh，使用与 S7 相同的锁定 Python 基础镜像及唯一 pypdf 版本。原件只经 stdin，容器无网络且不挂宿主目录；取消/超时按服务生成的容器名删除本次容器。测试中的本地纯函数只检验提取逻辑，实际隔离另用 Docker 运行验证。

## 7. K2 接续准备与待确认资产来源（2026-12-05）

用户明确要求接续 K2、完成即停、不进入 K3；C99 无付费授权沿用，无需再次申请实施。用户另明确推送 K1 的 d4d0fc7，已完成；K2 新提交不推送。

实际核对：tiktoken 0.14.0 已锁定安装，但项目/agent/work 内未找到 `.tiktoken` 词表，默认临时缓存不存在，TIKTOKEN_CACHE_DIR 和 DATA_GYM_CACHE_DIR 未配置。不能调用可能隐式下载词表的标准工厂，也不以字符数冒充 token 数。

已准备本地 BM25 构建（中文二元组、完整款号与数字单位，固定 k1=1.5、b=0.75、稳定来源清单）和严格离线编码加载器。编码候选是锁定包中的 cl100k_base，词表 SHA256 为 `223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`。加载器不调用 get_encoding，不隐式联网，缺失/错误文件失败关闭。编码资产来源尚未确认；已询问是否允许准备阶段显式下载校验（运行时仍禁下载），或由用户指定已有本地路径。没有下载词表，不把提问或等待视为同意。

当前 K2 未完成：这两个模块尚未接入任务执行或发布，未改 Java、数据库、运行配置和 UI。后续先解决词表资产来源，验证真实本地 tokenizer 的正向装载与分块，再完成全部 K2 门槛；K3 不启动。

## 8. C101 资产与分块准备结果（K2 未完成）

用户已选择允许准备阶段明确下载并校验固定词表，登记 C101。`scripts/prepare-knowledge-tokenizer.py` 实际获取 cl100k_base，1681126字节，SHA256与第7节候选一致；资产位于忽略目录 work/knowledge/tokenizers，不提交词表、不加载Key。运行时 loader 只读指定本地文件，不导入或调用准备脚本；不使用带隐式下载能力的编码工厂。

新增未接线的 `knowledge_split.py`：同结构段不合并，父记录与子记录共同计入1000块上限，Unicode字符边界保留连续原文span，子块最多600 token、重叠最多50；短段允许不足300 token。过大表格行拒绝，避免切掉表头或制造非连续引文。父/子ID归属固定版本，清单绑定父子关系、定位、span与正文hash。span的start/end以Unicode代码点计数，后续Java验证须使用codePoint/offsetByCodePoints而非直接UTF-16下标。

真实离线编码分块4项通过，加上前次词法4项与编码负向2项，共10项针对性用例。本轮尚未接入Java任务、knowledge_chunk写入、双索引执行与整版发布；独立库、浏览器和重启故障矩阵未运行，K2不可标完成。后续从Java INDEX/DELETE领取与权威块验收入手，保持K3不启动。
