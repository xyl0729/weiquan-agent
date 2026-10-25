# 给 Codex：2026-10-25 部署结果与三批法规候选交接（入库与接线）

接续 [原分阶段交接](zcode-statute-collection-handoff-2026-10-24.md)：Zcode 已完成阶段 A（线上部署）和阶段 B（法规采集与审核）。本文写给 Codex 做入库与咨询接线时使用。工作目录 `D:\agent development\weiquan-agent`，分支 `feat/v2-vue-frontend`，交接时工作区干净。

## 0. 一句话现状

线上已运行 v2（Vue 前端版）；三批共 **83 部法规、6069 条**现行官方条文候选已采集并机器核验，全部为
`pending_human_review` 状态，放在 `data/legal_candidates/2026-10-25-batch-0{1,2,3}/`，**未动现有
97 条法条库、未动检索/路由/前端任何代码**。等你复核数据、升级存储结构、入库并接线后，交回 Zcode
做增量发布。

## 1. 阶段 A：线上部署（已完成，详见 [部署报告](zcode-deploy-report-2026-10-25.md)）

- 服务器 `120.26.49.206`（SSH 密钥在本机 `~/.ssh/weiquan-120.26.49.206-ed25519`），站点
  `https://weiquan.072988.xyz`，镜像 `weiquan-agent:20261024-1`（代码基线 `68ee374`）。
- 迁移 `20260810_0006 → 20261024_0010` 全部成功；迁移前加密备份已上传 OSS
  （`backups/daily/weiquan-20261025T014034Z.dump.age`）。
- 回退：`previous-image=weiquan-agent:2026.08.28-1`，`rollback.sh` 即可切回；迁移为向前兼容增量。
- 配置唯一变更：`PRIVACY_POLICY_VERSION=2026-10-23`（原值备份在服务器 env 备份文件里）。
- 未验证（不冒称通过）：真实模型调用、邮件发送、注册/登录/上传/文书等业务深度流程、恢复演练；
  PostgreSQL 容器仍为 16.4（升级需另开维护窗口）。
- **注意：服务器上 `/root/legal-collector/` 只是采集工作目录（批次数据+脚本+日志+tar 包），
  与线上应用无关；`/srv/weiquan/` 应用体系未再改动。**

## 2. 阶段 B：三批候选数据（已完成）

### 2.1 数量与构成

| 批次 | 目录 | 部数 | 条数 | 构成 |
|---|---|---:|---:|---|
| batch-01 | `data/legal_candidates/2026-10-25-batch-01/` | 32 | 3131 | 法律 12、行政法规 5、司法解释 15（含 P0 全部 12 部现行版：民法典 1260 条全文、民诉法 306、食品安全法 2025 版 154 等） |
| batch-02 | `data/legal_candidates/2026-10-25-batch-02/` | 28 | 1445 | 司法解释 16（含民诉法解释 550 条）、行政法规 6（物业/工伤/诉讼费/快递/建设工程质量等）、法律 6 |
| batch-03 | `data/legal_candidates/2026-10-25-batch-03/` | 23 | 1493 | 法律 9（旅游/道交/保险/药品/反家暴/妇女/未成年人/老年人/城市房地产）、行政法规 6（交强险/医疗纠纷/化妆品/食品安全实施条例/不动产/中小企业款项）、司法解释 8 |
| 合计 | | **83** | **6069** | |

三批目标清单无重叠；目标定义见 `scripts/legal_collection/targets_2026-10-25-batch-0*.json`。

### 2.2 来源与采集通道

- 唯一来源：国家法律法规数据库 `flk.npc.gov.cn` 公开接口（`/law-search/search/list` 搜索、
  `/law-search/search/flfgDetails` 详情、`/law-search/download/pc` 返回带签名 OSS 直链下载官方
  Word/PDF）。未使用任何转载、模型生成文本。
- 通道：batch-01/02 在采集服务器上运行（`scripts/legal_collection/collect_flk.py`，Python 标准库）；
  batch-03 在本机运行（`collect_local.mjs`，Node fetch——本机 curl/Python 直连被 WAF 拦而 Node 可直连）。
  两者共用同一套拆条/校验语义（`build_batch.py` 复用 `collect_flk.py` 的解析函数）。
- 限速：串行、间隔 1.5 秒、重试 3-4 次（2/4/8 秒退避）；无并发、无代理、无验证码绕过。

### 2.3 数据格式（候选约定 v1）

- `documents.jsonl` 每行一个法规版本；`articles.jsonl` 每行一条。字段定义见原交接文档
  「候选数据约定 v1」一节，全部字段已落齐（没有的值保留 null 并注明原因）。
- **ID 规则**：`version_id = "flkv-" + bbbs`（bbbs 是 flk 官方版本标识，**必须用完整值**——flk 的
  id 有超长公共前缀，截断会碰撞，batch-01 曾因此丢数据，已修复并从 `source_url` 的 `id` 参数重建）；
  `document_id = "flkdoc-" + sha256(law_name)[:12]`；`article_id = version_id + ":" + article_no`。
- `source_url/canonical_url` 为官方详情页（`/detail?title=…&id=bbbs`），`source_file/source_sha256`
  指向 `sources/` 内官方 docx（另有 `source_pdf`）。
- 效力状态：仅收录标题精确匹配 + flk `sxx=3`（有效）+ 施行日期最新的版本；同法规其他版本只记元数据
  于 `other_versions_seen`（未采集正文）。

### 2.4 已做的机器核验（结果：全部通过，零异常）

- 官方内容树交叉校验：docx 拆出的条号 vs flk 详情结构树逐条比对（有树的法规全部一致，如民法典
  1260=1260、消保法 63=63、民诉法 306=306、民诉法解释 550=550）。
- **与已核验种子对照：batch-01 中现有 97 条种子与现行官方全文逐字一致（规范化空白后 97/97，
  0 差异 0 缺失）**；其中民法典 docx 的 SHA256 与 2026-08-16 人工核验记录哈希一致
  （`6926a597…`），文件级血缘吻合。
- 条号去重（目录页防重复）、空正文、乱码字符、哈希一致性、schema 字段完整性检查。
- 三批 review-report.md 均为 issues=0；batch-02/03 报告中「种子 97 条 missing」属预期（种子法规在
  batch-01）。
- wishlist 六条缺口（民法典 731/729/703/721/1209/578）已全部包含于现行民法典全文；734 此前已入库。

### 2.5 特殊标记的含义（入库前必须逐项理解）

- `review_status = pending_human_review`：**全部 6069 条都未取得人工逐条签核**。机器检查不能替代
  docs/legal-data-verification-checklist.md 的人工对照流程；不要在未核验前把数据当作可用咨询语料。
- `legacy_doc_format_no_text_split`（13 部）：2020 修正批司法解释在 flk 只有老版 .doc/扫描 PDF，
  无法可靠拆分，只保存了原始文件（清单见各批报告）。处理路径：`doc_extract_catdoc.py` 已备好
  （Docker 一次性容器 + catdoc，输出到独立的 `*-catdoc-extracted.jsonl`，**不得直接并入主 jsonl**），
  服务器上跑一次即可（`python3 doc_extract_catdoc.py --batch-dir <批次目录>`，两批目录都要跑）；
  提取结果同样需人工核验后才能入库。涉及：民间借贷、城镇房屋租赁、精神损害赔偿、商品房买卖、
  买卖合同、物业服务、建筑物区分所有权、交通事故损害赔偿、医疗损害、网络人身权益、旅游纠纷、
  人身安全保护令（仅扫描 PDF）、消费公益诉讼。
- `effective_date_from_final_article_text`（5 部）：flk 元数据缺施行日期，日期从该法规官方正文末条
  「自X年X月X日起施行」提取（可追溯，非猜测）；劳动合同法实施条例正文只写「自公布之日起施行」，
  保留 null 待人工核定。
- `detail_unavailable_metadata_from_search`（15 部）：详情接口超时，公布/施行日期取自搜索行，
  入库前建议对这 15 部重核日期（重跑一次采集器即可自动补全，raw 缓存机制会跳过已成功项）。
- `document_number` 大量为 null：flk docx 不含文号段落；司法解释多数已抓到（法释〔20XX〕X号），
  法律/行政法规的文号需从公报类官方文件补核。

### 2.6 数据包位置与校验

- Git 内：三个批次的 `manifest.json`（含分批运行记录）、`documents.jsonl`、`articles.jsonl`、
  `samples.jsonl`（每批 10 条分散抽样）、`review-report.md`、`checksums.sha256`。
- 不在 Git：`sources/`（官方原文 docx/doc/pdf/详情 JSON，batch-01 53MB / batch-02 47MB / batch-03
  见目录）。原始文件在本机工作区；服务器备份
  `/root/legal-collector/batch-20261025.tar.gz`（sha256 `f83fdc6360e31054b3d9cde3b3586eb5cd47b3d4caec5fe80eef849db3152212`）
  与 `batch-20261025-02.tar.gz`（batch-03 仅存在于本机）。恢复后以各批 `checksums.sha256` 逐文件核对。

### 2.7 未采集缺口（如实声明）

- **部门规章**（三包规定、住宅室内装饰装修管理办法、商品房屋租赁管理办法、单用途商业预付卡管理办法、
  网络交易监督管理办法、明码标价和禁止价格欺诈规定等）：在「国家规章库」（gov.cn），其搜索网关
  （`sousuoht.www.gov.cn/athena/forward/...`）带 RSA 加密 appKey 与 T-SIGN 签名，本次未破解。
  这是预付卡/三包/装修场景的重要补充来源，建议后续批次专门处理（可浏览器人工下载或继续逆向）。
- 地方法规、历史版本正文、其他版本（仅存元数据）均未采集。

## 3. 你（Codex）要做的：入库与接线

1. **核验数据包**：对三批 `checksums.sha256` 逐文件验哈希；按 review-report 的抽样方法人工对照
   至少每批 10 条（来源详情页 Word 与 content 逐字比对）；确认 `pending_human_review` 语义未被破坏。
   未完成人工核验的数据不得标记为已核验，更不得混入 `data/seed_statutes.yaml`。
2. **升级数据结构**：现有法条 SQLite 的 `(law_short, article_no)` 唯一约束无法承载多版本与地域
   信息。建议候选库/现行库/历史库分离，落 `document_id/version_id/effective_date/validity_status/
   jurisdiction/document_number/source_sha256` 等字段；导入适配由你写（现有 `scripts/ingest_statutes.py`
   是重建整库语义，不能只拿新增片段覆盖现库，也不能把候选直接塞进 `seed_statutes.yaml` 绕过
   `extra=forbid`）。
3. **选择入库范围**：建议首版只入「人工核验通过 + validity_status=effective + 全国」的条文；
   13 部 RAW 司法解释在 catdoc 提取+核验完成后再入；历史版本一律隔离。
4. **检索与引用接线**：接入 `app/tools/laws.py` 的法规查询与检索召回、`app/agent/grounding.py` 的
   受控引用与 GENERAL_BASIS_REFS、`app/agent/routing.py` 的主题路由与时效计算；新领域（旅游、
   医疗、保险、道交、物业、执行程序等）需要补主题路由和案情要素，不是只加关键词。
5. **评测**：原基准 `data/retrieval_benchmark.yaml`（Recall@5=0.989）必须保持不回归；另建覆盖新
   领域的独立问题集评测（近似条文干扰、多版本并存、跨法规同名条文、否认/假设/换案等场景）。
   扩库后的召回阈值不能沿用旧值直接放宽。
6. **回归与交付**：完成引用、检索、后端 pytest、PostgreSQL、Node、类型构建、后台浏览器验证后
   交付新发布候选；到时由 Zcode 做增量发布（届时一起补跑 13 部 catdoc 提取与验收）。
7. **明确不要做**：不覆盖线上现库或生产数据卷；不为新数据删除失败样本或降低门禁；不改
   `data/seed_statutes.yaml`/`data/retrieval_benchmark.yaml`/playbooks 的既有内容；机器检查结果
   不冒称人工签核。

## 4. Git 提交索引（本次交接相关）

| 提交 | 内容 |
|---|---|
| `68ee374` | v2 代码验收基线（部署所用） |
| `1515043` | 部署报告与部署前核查文档 |
| `7a6f7ae` | batch-01（32 部 3131 条）+ 采集脚本 |
| `c56f98a` | batch-02（28 部 1445 条）+ version_id 截断修复 |
| `beb8819` | batch-03（23 部 1493 条）+ 本地采集器 |

采集脚本：`scripts/legal_collection/{collect_flk.py, collect_local.mjs, build_batch.py,
qc_and_package.py, doc_extract_catdoc.py}`，均可重跑（raw 缓存跳过已成功项），换批次只需新
targets 文件与新输出目录。
