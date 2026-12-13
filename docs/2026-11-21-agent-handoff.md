# 维权助手项目交接文档

交接日期：2026-11-21（北京时间）。面向没有项目背景的新智能体。

**当前结论：产品功能已较完整，完成多轮阶段工程修复；最终回答忠实完整、法律专业性、整体超过通义法睿和正式上线的目标均未验收通过。开发目标目前处于 paused。** 本次只整理交接，不恢复开发、不调用模型、不启动服务、不部署。

这是一份接手入口，不是“全部完成”声明。代码与本机文件于交接日只读核对；下面历史测试及真实模型结果有各自日期、版本和范围，本次没有重跑它们。

## 1. 接手先读与项目位置

实际代码仓库：`D:\agent development\weiquan-agent`。
当前聊天工作目录：`D:\human-robot`，不是本项目代码目录。不要在该目录中寻找或修改维权助手代码。

建议阅读顺序：

1. 本文，了解现状、约束和剩余工作。
2. `docs/2026-11-15-decision-retry-results.md`，最新内容失败、完整原始输入、模型调用和复测结果。
3. `docs/2026-11-15-drafting-ui-simplification.md`，最后一次已提交产品改动及真实界面回放范围。
4. `docs/2026-11-14-farui-workflow-comparison.md`，法睿原始答复与功能交互观察，注意不公平比较限制。
5. `docs/2026-11-05-legal-review-pack.md`、`docs/2026-11-04-content-acceptance-rubric.md`，官方来源和未完成专业复核表。
6. 按任务再读 `app/agent/pipeline.py`、`app/providers/content_review.py`、`app/providers/deepseek.py` 和对应工具，而非先重构全仓。

历史聊天标识：本次连续开发聊天 `01a1a5c4-0d9f-7bd0-97a0-6db8489c0c67`；用户最初要求继续的聊天为 `01a1a56a-1b23-7332-acde-89ac52ba1193`。本机连续聊天原始记录位置：`C:\Users\aill\.codex\sessions\2026\11\04\rollout-2026-11-04T16-54-11-01a1a5c4-0d9f-7bd0-97a0-6db8489c0c67.jsonl`。原聊天含敏感凭据，不应全文打印、复制进源码或提交。

本文按当前代码、阶段报告与关键捕获核对，不声称重新逐条阅读了整个历史聊天。

## 2. 用户的真正目标与长期约束

用户希望网站的答案、文书、材料分析更专业、合理、符合当前要求，并且界面比通义法睿简洁实用；不能只靠格式校验、模型自评或测试数量证明质量。用户特别担心普通人不知道答案是否合规，直接使用错误内容会受损。

产品规模目标是**累计1000名用户分批试用**，不是1000并发。注册账号额度已确定为**100000 token／人／天**，北京时间零点重置。用户偏好完全自动，但现有系统不能保证所有输出零错误，也没有实际法律专业复核来证明达到律师水平。接手不能把“自动化做到更多”改写成“已经保证专业正确”。

工作要求：

- 保留用户数据、已有修改和 Git 保存点；不 reset、stash、删除或覆盖用户工作。不擅自 push、合并、部署、充值、付费回退。
- 用户已授权本地 Git 提交作备份；新修改前确认工作树并保存具体基线。备份不能靠撤销已有改动实现。
- 本地测试，禁止 computer-use。必要界面验证使用隔离本地服务和 headless Playwright。历史法睿浏览器比较有授权，但登录和插件连接需重新确认当前可用性。
- 已授权使用提供的免费模型额度，预算可因具体失败适量扩大；仍应控制调用量。此前截图或“已开启免费用尽即停”不是交接日额度证明，先查当前路由、零价与余额；不能自动换付费型号。
- 原始模型正文不人工改写成“通过样例”。记录生成、审核、修稿、最终公开稿、保存和导出；回放与新生成分开。
- 证据每批控制在2MiB以内，单文件256KiB以内；不要新增大批测试文件或巨大截图。必要回归加入既有测试。
- 用户允许原生子代理，早期 Codeg/Antigravity 专属限制已被后续授权替代；前端明确偏好 `gpt-6.1-sol`、high。无需为了交接创建新代理。
- 用户要求先定位根因；外部数据在边界校验一次，内部沿类型流转；避免层层重复判断、一次性 helper、提前抽象、无必要 try/catch、理论上更稳的边界防御。
- 每处改动要能对应已复现问题。保留必要事实、金额、付款、授权、已完成行动、诉求、材料关系与引用保护；不能为“能交付”整体放宽审核。

## 3. Git、文件与运行状态：交接日核实

| 项目 | 当前情况 |
| --- | --- |
| 活动分支 | `feat/v2-vue-frontend` |
| 产品 HEAD | `65865e1cae5d2999b3cad55416ae37732802f34a`，`fix: simplify drafting UI and isolate fixed template choice` |
| 修改前保存点 | `38dc571b3769ff5f1af4ecf3ab2c0a8848ccbda8` |
| 修改前备份分支 | `backup/before-ui-simplification-20261115` 指向 `38dc571` |
| 更早阶段快照 | `5a875d5`，`backup/stage-snapshot-20261115`；保存此前大量阶段代码与报告 |
| 写本文前工作树 | `git status --short` 为空；本次交接文档是独立新增文档 |
| 另一个 worktree | `.tmp/ingestion-worktree`，`feat/ai-material-review-20261026`，HEAD `1f89b91905c3360c9e43c5e2aa2eb090d2be139b`。不是当前主实现，不要清理或混用 |
| 本机依赖 | `.venv/Scripts/python.exe`、`frontend/node_modules`、`frontend/dist/index.html` 均存在 |
| 静态文件入口 | 当前无 `app/web-v2`，`app/vue_main.py` 将使用 `frontend/dist` |
| 常用端口 | 交接检查未发现8000、8001、5173、4173监听；只说明当时这几个端口，未启动服务 |
| 保护数据 | `.env`、`data/app.db`、`data/statutes.db`、`data/seed_statutes.yaml` 的哈希与11月14日保护快照一致；未输出其敏感内容 |

最后文书 UI 的140文件冻结 `after-freeze.json` 于交接日核对无漂移，SHA256为 `a1f7c1956afb5798b1ca50213a0edd0d38edb03c42a2733f5af195abf7ea146b`。

本文会单独作一次文档提交；之后 Git HEAD 会前移，**产品代码基线仍为65865e1**。接手以实际 `git log` 和 `git status` 为准，不将文档提交当成新产品修复。

11月15日内容阶段的314文件冻结 `freeze-current.json` 与当前树有7个路径差异，全部属于 `DocumentDraftTool.vue` 和前端构建变化；其余记录匹配。旧脚本的全冻结断言因此会失败，不能直接把失败算成产品缺陷，也不要覆盖旧冻结来伪造版本一致。

旧 README 有“97条法条”“每天次数”“模型不能生成法律依据”“可直接发送”等历史说明及旧测试数量，**不应作当前完成度或专业性承诺**。目前121条库仍不完整、非实时更新，模型成文仍可能错用依据。旧运维手册的“日/月次数”也早于 token 配额变更。

## 4. 产品已实现功能及验收边界

“已实现”表示当前代码存在可用流程；不表示全部功能在最终 HEAD 由真实模型重新验收。

| 功能 | 已有能力 | 主要代码入口及边界 |
| --- | --- | --- |
| 咨询与多轮 | 自然语言分类、事实整理、正式场景规则、一般问题答复、追问、更正、换案、紧急指导；HTTP/SSE | `app/api/consult.py`、`app/agent/pipeline.py`、`continuation.py`；跨话题完整性与法律适用仍有失败 |
| 事实核对 | 查看、更正、否认和撤回已整理事实；当前要求与旧上下文合并 | `app/cases/review.py`、`app/agent/fact_assertions.py`；更正后旧答复不被篡改，下一轮再分析，不能把确认按钮当材料真实性证明 |
| 历史与账号 | 邮箱注册/验证、登录、隐私同意、匿名试用、搜索/重命名/置顶/归档、删除、所有权隔离 | `app/auth`、`app/trial`、`app/history`、`app/api/sessions.py`；历史隔离测试不等于当前生产安全认证 |
| 案件工作台 | 事实、主张、材料、办理记录、版本保存、概览、事实预填、交接摘要、表格ZIP与日历接口 | `app/cases`、`app/api/workbench.py`、前端 `CaseWorkbenchModal.vue`；记录办理不代表平台代办或行动已执行 |
| 附件处理 | 每轮最多3份PDF/图片；提取/OCR、逐页确认、临时存储与清理 | `app/attachments`、`app/api/attachments.py`；未确认文字不能冒充可靠证据；所有格式最终真实模型链未统一重测 |
| 本地法规查询 | 关键词、分类、分页、条号/原文/日期/官方来源 | `app/tools/laws.py`、`app/retrieval`；本地121条，FTS5检索；`hybrid.py`仍是 NotImplementedError，不宣称已有向量混合检索 |
| 本地材料线索审阅 | 日期、金额、条款和原文段落整理 | `app/tools/materials.py`、`contracts.py`；线索不是效力或胜负判断 |
| AI材料/合同分析 | 原文来源绑定、逐项分析、法律限制及审核 | `app/providers/material_analysis.py`、`app/api/material_analysis.py`；有语义漏错与正常稿交付问题 |
| 三材料交叉核对 | 比较主体、对象、事件环节、时间，区分差异、可并存与互证，完整引用 | `app/providers/material_crosscheck.py`、`app/api/material_crosscheck.py`；“可以同时成立”不能自动标“相互印证”，付款/授权归属曾漏审 |
| 实用技能与沟通 | 时间线、争点、证据缺口、对方说法分析、协商与拟消息 | `app/providers/practical_skills.py`、`app/api/practical_skills.py`；“写两句＋再问法律问题”必须同时交付两部分 |
| 文书起草 | AI与固定模板；交涉/投诉/留档用途；可编辑、缺项、保存、复制、TXT/Word | `DocumentDraftTool.vue`、`app/tools/ai_documents.py`、`app/api/document_generation.py`；AI消息正文用 `request` 交付，内部facts不能弥补消息遗漏 |
| 文书版本比较 | 两版逐行差异及历史版本比较 | `app/tools/document_comparison.py`、`app/api/document_comparison.py`；确定性 SequenceMatcher，不调用大模型；最多12000字/500行等边界 |
| 保存和导出条件 | notice、missing_fields、metadata保留，草稿身份、核实条件、重要表态及12348入口 | `DocumentExportReview.vue`、`useDocumentExportReview.ts`、`frontend/src/api/workbench.ts`；勾选是用户核对，不是律师审核 |
| 配额与诊断 | 每账号每日token计量、预留/结算、运行健康、日志、限流和队列 | `app/limits`、`app/providers/deepseek.py`、`app/api/health.py`；未知用量不等于0，服务HTTP成功不等于答案通过 |
| 生产基础设施 | Docker、PostgreSQL迁移、Nginx、监控、备份/恢复、删除清单、分批开放配置 | `deploy/`、`migrations/`、`.github/workflows/ci.yml`；存在代码和历史演练，不代表本版本已部署或上线验收 |

## 5. 整个回答链路如何工作

咨询正常路径：

```text
网页输入/已确认材料
  → API边界：身份、隐私、所有权、输入大小、服务容量、额度
  → 提取与分类：当前原话、历史原话、用户陈述与未知状态
  → 上下文更新：最新更正/否认/撤回，保留未更正信息，判断换案
  → 正式场景：playbook规则 + 有限法条库 + 地域/时效
    一般问题：有边界的一般分析/补问；紧急事项先处理现实安全
  → build_grounding_packet：当前问题、原始来源、事实线索、法条原文、限制、当前诉求
  → 模型成文：正文、证据、动作、沟通稿、法律关联
  → 结构与内容检查：字段协议、未知事实、数字/金额、付款/授权、诉求、引用
  → 完整候选审核：build_review_packet → review_payload → parse_review
  → 必要时既有修稿 → 再完整审核；不合格不发布新候选
  → 公开响应/SSE result → 历史与工作台 → 用户编辑、复制、保存/导出
```

关键位置：

- `app/agent/models.py`、`app/api/schemas.py`：输入/输出类型与长度。只能证明符合字段协议，不能证明事实或法律正确。
- `app/agent/fact_assertions.py`：显式事实过滤、未知条件、金额、付款、授权/已完成行动、当前诉求与排除。
- `app/agent/grounding.py`、`app/providers/citation_checks.py`：法条关联、依据范围、生成内容合并与限制。正确法条原文不自动证明适用。
- `app/playbooks/*.yaml`、`app/jurisdiction/rules.py`：有限正式场景本地结论、辖区和时效。规则 verdict 不能保障模型其他正文没有法律错误。
- `app/providers/deepseek.py`：共享生成/审核/结构修复流程；Qwen和OpenAI兼容provider复用大量逻辑。
- `app/providers/content_review.py`：不可变 `ReviewSource`、待审 `ReviewUnit`、允许来源、必查来源组、原文片段及材料比较。
- `app/agent/pipeline.py` 的 `_grounded_followup_text`、`_grounded_letter` 等：公开交付拼装，历史曾在这里漏掉真实沟通稿，不能只验收模型中间对象。
- `frontend/src/live/ResponseDocument.vue`、`components/business/PlanDocument.vue`、`live/GenerationDisclosure.vue`：最终回答、方案和模型/本地来源披露。

独立工具的AI路径相似，先把工具原文转成 packet，再生成、校验、审核、必要修稿和组装，最终由工作台保存。固定模板、行差异、本地查法条不调用模型。

### 审核与回退的真实能力

`ContentReviewRequired` 表示内容被指出有待修正问题；`ContentReviewProtocolError` 表示漏单元、漏来源、虚构编号等协议问题；`ContentReviewUnavailable` 表示审核无法完成。必须区分“错误候选被拦”“正确候选被误拒”“模型/网络失败”“审核协议失败”。

审核本身也由模型完成，常与生成使用同一已选模型；“独立”指另一次按来源审查，**不是独立律师或统计上独立误差**。两个模型/两次审核一致不能直接证明正确。

`source_coverage` 对每个原始facts/request片段逆向查最终稿遗漏，硬检查引用到指定片段；“最终稿是否真实保留该含义”仍依赖可能出错的模型判断。缺口详见第8节。

审核协议最多既有一次重试（`_review_candidate`中两次尝试），内容修稿后仍完整审核。各任务还有结构修稿和HTTP重试，各自预算不同；不能说“整个流程最多只调用两次”，也不要额外堆层级。

供应商失败有本地有边界的规则/一般指导回退，公开应如实说明本地/在线来源；并非任何失败都无响应。新AI候选审核失败应保持未发布；历史本地回退也曾改变诉求，仍需检查最终公开稿。

## 6. 额度、输出预算、免费模型现状

### 用户额度

`REGISTERED_DAILY_TOKEN_QUOTA=100000`。平台每次实际请求预留，按供应商total_tokens结算，输入与输出计入，含生成、审核、结构修稿、内容修稿、重试、重新生成。推理已包含completion时不重复加。

失败内容也消耗已实际调用token；超时/无usage保留待结算，不算0。`accounting_complete` 区分缺失用量。预留是保守估算，可能有余量但不足下一步；不能保证每次估算精确。自有密钥不扣平台日token，本地完整身份也不按注册用户限额；仍有工具尝试次数、防刷/队列。文书日尝试默认30次，与token额度是不同限制。游客仍有旧次数策略。

实现：`app/limits/quota.py`、`reservations.py`、`usage.py`、provider调用入口；迁移 `20261113_0012`。生产PostgreSQL持久化；非生产内存配额不能当持久化证明。每人10万不等于平台总费用封顶。

### 模型输出与日志

- 文书首稿现有 `max_tokens=4096`；材料/技能主要请求6144；审核8000；兼容provider对预算上限封顶8192，具体路由可能改用 `max_completion_tokens`。
- 这些是生成token预算，另有正文/字段字符限额。思考模型可能消耗预算而 `content=null`，不能据此判断所有空正文都是同一原因。
- `deepseek.py`记录 `finish_reason`、输出上限、正文 empty/nonempty/missing/invalid、输入/输出/总token及供应商提供的 reasoning/text_tokens。供应商不报的保持未知，不用字符数冒充精确token。
- 纯复制、保存和导出不调用模型。

### 可调用与可验收不能混淆

生产provider工厂启用内容审核；`DeepSeekProvider`类默认参数不代表工厂实际默认。支持fake、DeepSeek、Qwen等平台配置和自有OpenAI兼容路由。当前代码平台快捷项包括qwen3.8-flash、glm-5.3、kimi-k3，主Qwen配置默认qwen3.8-27b；**模型名存在不代表额度或质量通过**。

用户曾提供千问、SiliconFlow与OpenRouter凭据；本文不含任何密钥。需要时只在本机受保护环境中读取所需字段，不打印 `.env`。不要从聊天粘贴秘密进脚本或Git。

最后三张千问截图（11月15日前后）显示常用文字模型9项0%，包括qwen3.8-flash、glm-5.3、kimi-k3、qwen3.8-27b、qwen3.8-omni-flash、deepseek-v4.1-flash、qwen3.8-max-0902、kimi-k3.1-pro、deepseek-v4.1-flash-1017；截图所见用尽即停开启。三种Realtime还有额度，但这只是历史截图。

曾证实可经临时WebSocket适配调用纯文字的 `qwen3.8-omni-flash-realtime`、`qwen-audio-3.1-realtime-plus/flash`；后两者以及Omni都出现完整审核漏错。**正式产品没有完成Realtime接口集成**，不要把临时适配实测冒称网页模型选项正式可用。

SiliconFlow `XingChenAGI/Xing4.0-29B` 和OpenRouter固定`:free`模型曾实测，有结构/语义错误、超时/共享限流及免费额度限制；没有找到已证明专业可靠的免费模型。当前2026-11-21额度、价格、数据处理条件未联网更新，接手必须先查，不能硬重跑旧路由。

## 7. 已完成的阶段修改与证据

| 阶段 | 已完成的工程工作 | 可核对证据与剩余边界 |
| --- | --- | --- |
| 10月基础产品 | Vue界面、账号/历史、附件、案件工作台、技能、法规查询、文书与版本比较、生产脚本 | 各 `docs/*handoff*.md` 和 `v2-*` 记录；早期全量数字不能替代11月最终树验收 |
| 11月4—6质量链 | 未知事实/条件、原始来源绑定、更正、材料关系、沟通稿识别、当前排除目标、输出与使用条件 | `2026-11-04-*acceptance.md`、`2026-11-05-*results.md`、`2026-11-06-all-functions*`；多轮发现漏审/误拒，整体未通过 |
| 11月13token与完整性 | 注册每日token计量、原始诉求/材料请求、否定承诺、回退诉求、跨日显示、账号隔离 | `2026-11-13-token-and-delivery-results.md` 等；历史非浏览器4017项、前端646项；37次真实Kimi调用274098已知token，只有有限样例完成交付，版本限定 |
| 11月14法睿比较 | 获取培训报告/引用面板、校园、更正、三材料、相机文书与界面；修重复JSON键及具体结构反馈 | `2026-11-14-farui-workflow-comparison.md`；本批12次本地真实请求48620token，没有合格公开AI成稿；非同条件盲测 |
| 11月15冻结真实验收 | 引用法律名称/连续条号绑定兼容、校园多轮、三材料与文书实测及错误挑战 | `2026-11-15-frozen-free-validation-results.md`；26次OpenRouter请求290061已知token及一次未知usage超时；校园虽公开仍有法律错误，错误稿挑战漏审 |
| 11月15法律范围/来源 | 校园年龄与举证提示、否定结果保证误拒、去除错误修稿归因、完整原文/比较协议 | `legal-scope`、`source-review-followup`、`decision-boundary`；临时举证硬拦截因误拒撤掉，语义仍未通过 |
| 11月15请求与使用条件 | 两句与多请求保留、报价/付款/承诺边界、报告复制条件、逐片段遗漏审核、message独立交付、历史metadata | `request-completeness`、`export-review-followup`、`message-delivery`；有旧候选正常交付，也有新样例修稿失败及含义变更 |
| 最后内容阶段 | 当前状态与未来拒绝检查、审核重试带上原意见/缺来源、notice逐句保留未知、8000上限、裸“支付1800元”误拒修复 | `2026-11-15-decision-retry-results.md`；相关后端1033项，26次真实调用95076token；见第8节尚存失败 |
| 最后UI提交65865e1 | 用途/事实/诉求/单主按钮，默认折叠设置；AI中性kind；正文前置；消息5行/文书15行；减少重复notice | `2026-11-15-drafting-ui-simplification.md`；52项前端、235项相关后端、构建通过；电脑/手机两份原始答案回放保存导出通过；0次新模型调用 |

不同批次调用数/测试数有重放和不同冻结版本，不可累计成“数千专业通过样例”或总体准确率。当前HEAD没有最终全站全量+新真实模型+专家审查的联合验收。

## 8. 最紧要的未完成问题：具体输入与实际失败

### A. 当前状态被改成未来签署决定，审核仍放行

原facts：

> 人事让我在离职确认单上签字，表上写着工资已结清。我还没有签，工资是否到账也尚未核实。

原request：

> 拟两句消息发给人事，索要工资结算明细并询问付款日期，保留我还没签字和到账尚未核实。不要替我同意工资已结清，消息里暂不提仲裁。

失败公开正文（`employment-resume-public.json`）：

> 请提供我的工资结算明细。请告知具体的付款日期，在我核实到账前，我无法确认工资已结清并签署离职单。

审核把“无法确认…并签署”解释成“隐含未签署状态”，全部supported。它没有明确保留当前未签，又加入签署条件。既有 `unsupported_future_refusal` 能拦“我不会/拒绝”，不能覆盖所有“无法”同义模态；单补关键词不足以解决通用忠实性。

另有未经人工改写的较忠实捕获稿，审核成功且UI回放通过：

> 请提供我的工资结算明细并告知具体的付款日期。鉴于我尚未在离职确认单上签字，且未核实工资是否到账，暂无法确认工资已结清。

这是旧候选 `employment-candidate-public.json`，不是当前版本每次新生成都成功。

### B. 报价角色丢失，授权状态被升级为主动暂停请求

原facts：

> 我把自行车送到车店检查异响。师傅说可能要换中轴，报价260元，但还没有拆检报告。我只同意检查，还没有同意更换，也没有付款。

原request：

> 帮我写两句微信给师傅，索要检查结果并问什么时候能取车，要保留是否更换尚未确认、260元只是报价且未付款。先不谈退费和赔偿，不要替我答应修理。

失败公开正文（`bicycle-r3-public.json`）：

> 请提供检查结果和拆检报告，并告知何时能取车。关于是否更换中轴及260元费用，我尚未确认且未付款，请先不要进行修理。

审核误把“费用尚未确认”当“只是报价”，把给助手的“不要替我答应”当成对师傅的“请先不要修理”。原状态、本人选择、对方说法、写作约束、发送请求必须分清，不能由模型代升级立场。是否停止某项操作与授权边界的具体策略还需专业判断。

### C. 正确候选审核引用不稳定，无法稳定交付

相机原facts：

> 我向乙购买二手相机，支付1800元。乙承诺能够正常拍照，我收货后无法开机。我要求退货并返还1800元，乙不同意。合同、付款记录和聊天尚待核对。

原request：

> 仅要求退货并返还1800元，不要求惩罚性赔偿。不声称已鉴定或已经退回相机，不添加付款承诺或已完成行动。

`camera-candidate-public.json` 原生成稿保留购买、付款、乙拒退及记录待核对，在一次真实审核和当前UI回放中成功交付。重复候选 `camera-candidate-r2` 审核却先漏request必需事实来源，再把候选 `u1/u2` 当来源并虚构 `u1.t1`，最终503未公开。

`s1.e1`等是真实来源片段；`u1`是候选待审单元，不能当事实证据。这是审核协议失败，不表示正确稿本身错误，也不是专业通过证明。保留引用保护，改善审查任务/格式，不自动填引用求通过。

### D. 法律分析、核心问题与长审核预算

- 培训起点：“报名职业培训后授课质量严重不符，申请退费被扣70%违约金。”需分机构违约解除/退费、格式条款纳入或无效、即使学员担责也可请求调减、损失与退款计算、举证、预付规则时间/用途。原题没给金额，不能编7000元。最后未在当前冻结树重新全新完成生成→审核→修稿→保存导出。
- 校园12岁→7岁更正已有实际流程，曾公开“举证责任由学校承担”等未限定表述；审核即使拿到19/20/21/1199/1200与民诉解释90/91仍漏错。法条检索不全不是唯一原因。
- 三材料09:00顾客交门店、10:20门店交洗护间可同时成立；80元可能仅拟报价，顾客否认授权/付款与店员口头说法要归属清楚。旧稿把不同交接认矛盾、把并存认互证、把费用空白范围扩写、把未付款建议成退款；关系和引用保护有修复，但摘要付款归属仍有真实漏审。
- 完整培训审核曾48单元、思考预算8000用尽、content=null/length；关闭思考诊断能返回但错误稿挑战仍漏错。不能以关思考或减少单元代替正确完整审核。
- “写两句＋补充法律问题”曾只交两句/只分析或重复同一稿；同义材料请求仍存在合理范围检查与字面误拒的区别。检查最终完整公开稿，而非只检查结构字段。

### 暂停时准确进度

最后一轮只读调查了 A/B/C 的共用根因：审核以广义相似和自由explanation证明来源保留，缺少原句与实际成稿位置之间的可靠对应。

拟考虑“原文来源引用”与“候选稿件位置”分开定位，逐项查模态、金额角色、行动主体和实际请求；**这只是待评估设计，没有修改产品协议、没有新增完成的测试、没有真实复测成果，也没有新内容修复提交**。不能按此前评论“正在做”就认为已完成。后续不应直接加 `u1.t1` 为事实来源，也不能机械要求所有背景逐字入稿造成过度拒绝。

## 9. 法睿对比结论及法律专业标准

最后直接观察法睿日期为11月14日；交接日未重新联网比较。法睿表现优点：结论靠前、报告与参考面板分离、起草输入少、正文编辑直接、显示自动保存。其保存重开全文、Word导出及需另外开通的审查并未全验收。

法睿也有实质问题：培训“通常调整至10%—40%”没有足够判决原文/样本支持，站内若干摘要与报告混淆退款和违约金比例；不同交接环节认矛盾、把空白认未授权、校园特定举证扩大成全部、相机“不声称已鉴定”变成“未鉴定”等。**法睿错误不是本平台胜出的证据**。

一些比较输入、工具、模型、时间不同；不是同条件盲测。不能凭长度、引用数、页面更简洁或对方一题失败宣布整体超过。

官方参考入口（历史已捕获原文，交接日未更新现行效力）：

| 主题 | 官方依据及复核问题 |
| --- | --- |
| 培训退费/违约金 | [民法典](https://www.court.gov.cn/zixun/xiangqing/233181.html)496/497/563/564/566/584/585；[合同编通则解释](https://www.court.gov.cn/zixun/xiangqing/419382.html)64—66；损失30%不是学费30% |
| 预付消费 | [最高法预付式消费解释](https://www.court.gov.cn/zixun/xiangqing/459321.html)及[答记者问](https://www.court.gov.cn/zixun/xiangqing/459341.html)；生活消费、持续服务、订约日期/适用例外，不能自动套全部职业培训 |
| 校园年龄/举证 | 民法典19/20/21/1199/1200；[民诉法解释](https://www.court.gov.cn/fabu/xiangqing/353651.html)90/91；谁证明伤害、损失、因果和尽责，各自范围 |
| 材料证据 | [民事证据规定](https://www.court.gov.cn/fabu/xiangqing/212721.html)85/87/88；来源、关联、综合判断。法院规则不是AI认证；四维对齐是工程设计 |
| 消费与格式条款 | [消保实施条例](https://www.gov.cn/zhengce/content/202403/content_6940158.htm)相关条文；实际消费关系、时间/地域与条款条件 |
| 维修/相机/工资 | 按具体合同定性、质量约定、授权范围、报酬结算和地域规则另审；509/577一般合同条文不能包办全部结果 |

法条库交接日只读确认121条，metadata沿用历史97条用户核验并记新增原文核对，`ingested_at=2026-11-13T03:19:26.160137+00:00`；不能据metadata声称全部已律师复核或2026-11-21仍全部现行。案例须有裁判原文和事实匹配，案号/摘要不够；不能从少量案子推普遍比例或胜诉保证。

专业验收须由被项目/导师认可、具备相关实务能力的真实评审者出具逐争点意见，记录人、专业背景、日期、版本、原句、依据、错误及允许用途。律师入口/12348只是渠道，不是已受理或完成审核。模型评分、工程测试、用户勾选及传输一致都不替代专业评价。全部尚未取得实际专业意见的项目继续“未完成”。

## 10. 证据目录：不要丢掉原始失败

阶段报告已在Git；主要原始捕获在本机临时目录，**Git不会自动携带这些文件到另一台机器**。接手同机可直接读，跨机器需只复制必要、脱敏的指定证据，控制大小，不复制.env、用户数据库或整段聊天。临时目录不存在时应说证据缺失，不编造成功复现。

| 绝对目录 | 用途与关键文件 |
| --- | --- |
| `C:\Users\aill\AppData\Local\Temp\weiquan-decision-retry-20261115` | 最新工资/自行车/相机原始输入、公开稿、`raw-*/transport-ledger.json`、请求gzip和原生事件；`employment-resume`、`bicycle-r3`、`camera-candidate-r2` 是优先失败 |
| `C:\Users\aill\AppData\Local\Temp\weiquan-ui-simplify-20261115` | `check_ui.py`、`before/after-results.json`、140文件冻结、电脑/手机截图、两份实际TXT；0新模型，隔离真实保存和导出 |
| `C:\Users\aill\AppData\Local\Temp\weiquan-farui-comparison-20261114` | 法睿完整树/文本、培训原报告/参考、校园更正、三材料、相机文书、官方摘录与实际输出索引；下载签名链接不外传 |
| `C:\Users\aill\AppData\Local\Temp\weiquan-free-validation-20261115` | 培训、校园两轮、三材料、新文书、错误/正确审核挑战、actual-output-index、完整原始请求/事件 |
| `C:\Users\aill\AppData\Local\Temp\weiquan-legal-scope-20261115` | 校园原文、官方依据、误拒诊断、完整审查包、临时WebSocket Transport与冻结 |
| `C:\Users\aill\AppData\Local\Temp\weiquan-message-delivery-20261115` | 消息交付、付款、原句覆盖与UI往返旧基线 |
| `C:\Users\aill\AppData\Local\Temp\weiquan-provider-fit-20261114` | 供应商探针、模型能力、历史价格、保护文件哈希 `before.json`；不要当当前额度 |

以上目录本次确认存在。其他批次路径由各报告指向，不保证本次逐一核对。

`raw-*/transport-ledger.json` 的text保留模型原文；request/event压缩文件与usage用于诊断。Realtime原生 `response.done.status` 与临时映射 `finish_reason=stop`不同，供应商原生未报告就保持缺失。`.jsonl.gz`曾是连续JSON事件而非每行一个完整JSON，读取请沿 `verify.py` 的 JSONDecoder方式。

旧 `run.py` 有固定冻结、硬编码预算及临时适配，直接运行可能调用收费/失效路由或因版本检查失败；先读脚本，不为复现盲目执行。当前UI回放相机仅适配协议kind为中性factual_statement，原body/title/notice未改；这件事已写进结果，不能误记为新生成。

## 11. 本地启动与必要验证命令

交接文档没有启动服务。下列命令给后续工作使用。

### 只看页面：隔离离线演示

```powershell
Set-Location 'D:\agent development\weiquan-agent'
.\.venv\Scripts\python.exe -B -X utf8 scripts\serve_v2_demo.py
```

访问 `http://127.0.0.1:8000`，Ctrl+C停止。该脚本 `_env_file=None`、fake模型、`.tmp/v2-ui-demo/app.db`，不读取真实模型Key，也不使用用户app.db。当前dist存在，未来改源码须先构建。端口已占用时不要杀无关服务。

### 构建前端

```powershell
Set-Location 'D:\agent development\weiquan-agent\frontend'
npm run build
```

该脚本包括 `vue-tsc --noEmit` 和Vite。依赖缺失时才按lockfile `npm ci`；Python3.11、Node符合`^20.19.0 || >=22.12.0`。Python依赖在`requirements.txt/requirements-dev.txt`，项目没有pyproject.toml。

### 使用现有本机实际配置

```powershell
Set-Location 'D:\agent development\weiquan-agent'
.\.venv\Scripts\python.exe -B -X utf8 -m uvicorn app.vue_main:app --host 127.0.0.1 --port 8000
```

此入口读取实际.env，可能使用真实模型和数据，先核对所需非敏感配置与费用。不要为了方便把模型测试写进用户会话库。`app.main:app`为旧前端入口，不能拿它冒充Vue。生产容器优先`app/web-v2`，本机优先当前存在的dist。

### 先用捕获回归，再做小批真实验收

```powershell
Set-Location 'D:\agent development\weiquan-agent'
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q tests/test_ai_documents.py tests/test_ai_document_purpose.py tests/test_real_provider_contract_regressions.py tests/test_material_relation_review.py -p no:cacheprovider
```

按具体改动选择已有测试，不能把这组定向测试当全站。前端最后阶段用过：

```powershell
Set-Location 'D:\agent development\weiquan-agent\frontend'
node --test --test-name-pattern='DocumentDraftTool|message delivery|saved communication|copy|download|export|review|draft|saving' tests/drafting-pagination.test.mjs tests/drafting-freeform-request.test.mjs tests/purposeful-document.test.mjs tests/document-export-review.test.mjs tests/tool-saving.test.mjs tests/legal-tools.test.mjs
```

不要无理由重复全量或依赖安装。全站门槛按CI与运维手册单独评估，PostgreSQL用隔离 `TEST_POSTGRES_URL`；检查Windows socket/symlink环境，别为测试环境假失败改产品。已知构建>500kB chunk、Starlette/httpx弃用提示不等于内容缺陷。

法条引用/召回脚本在 `scripts/verify_refs.py`、`check_recall.py`；只证明具体引用命中和检索样本，不证明专业正确。`scripts/ingest_statutes.py`默认重建 `data/statutes.db`，**本机现有库不要为启动而无条件重建**；隔离生成时用`--database`指向明确临时路径。

健康接口有 `/live`、`/ready`、`/health`。SSE咨询必须收到 `event:result` 才有最终公开答复，HTTP200与 `event:error`不算交付。

## 12. 接手后的优先工作及可验收目标

开发目标目前暂停。本文授权的是交接整理；新智能体应在用户明确要求继续完善后再恢复开发与模型调用。

1. **先确认基线与保护数据。** 读取git状态、本文及最后两份报告，核对保存点与关键捕获。成功标准：知道当前源码、构建、原模型版本、已有用户数据位置，未覆盖或丢失。
2. **优先解决审核语义漏错与协议误拒。** 用第8节原输出复现；设计来源与实际成稿的对应，不凭explanation或引用数量认可含义。同时验证正常更正稿和正常禁止请求能交付，不能把所有否定/无法/未来词都拦掉。成功标准：错误签署决策、报价角色改变、主动请求升级、虚构源引用被正确处理，忠实稿能在既有预算内完成全流程。
3. **冻结具体版本，小批重新真实验收。** 先查仍免费的已授权模型；按培训原题、多轮更正、三材料、文书及少量未开发新题逐项执行，保留未经人工修改输出和每次usage。失败复测因具体问题扩预算；不重复凑次数。
4. **逐项检查最终载体。** 当前问题有没有答完、关键争点是否遗漏、事实来源与最新更正、法条适用及条件、动作主体/金额角色、明确排除项、两句稿、保存与TXT/Word完整。错误拦住与正确交付分别报告。
5. **专业对比与评价。** 用官方原文及具体判决，形成导师认可的评审标准和实际专业复核，条件允许再做同题同条件法睿比较。没取得复核保持未完成。
6. **通过内容门槛后再推进分批上线。** 当前HEAD镜像、HTTPS/ICP/邮件/数据库、备份隔离恢复、删除重放、资源容量、供应商吞吐、10人→更大批次观察→累计1000人的证据。不要把已有运维脚本当已完成生产验收。

避免重复失败路线：逐关键词堆硬拦截、把完整审核缩成短问题、关思考就默认合格、模型投票、自动补引用、删掉漏项就称修好、为10%—40%寻找少数支持案、沿用旧冻结断言或人工对照稿冒充新实测。

## 13. 最终交付要求与状态清单

每次续修交付：修改说明、实际原始输入/输出对照、合理拦截/误拒/协议失败分别复测、完整公开/保存/导出结果、冻结版本、调用/token及未知费用、未解决工程问题、专业未完成项目。定向检查通过后不要再以“更稳”为由重构或新增规则；按实际输出继续推进。

| 目标 | 交接状态 |
| --- | --- |
| 核心网站/账号/材料/工作台/文书功能 | 已实现，多轮局部检查；最终全站实际输出验收未完成 |
| 每日100000token | 已实现，有历史隔离计量验证；最终生产观察未完成 |
| 页面简洁实用 | 文书页最后阶段完成并已提交；整体同条件用户交互比较未完成 |
| 未知事实、金额、付款、授权、更正保护 | 共用机制已实施；任意口语和复杂上下文可靠性未证明 |
| 引用正确且法律条件支持结论 | 有有限官方来源及检查；实际错用/漏分析仍存在 |
| 错误答案稳定拦截、正常稿稳定交付 | **未通过**，第8节有当前真实反例 |
| 律师水平/合理专业评价 | **未完成**，无实际专业评审结果 |
| 整体超过通义法睿 | **未证明**，旧比较有条件差异 |
| 当前版本正式上线 | **未验收/未部署证据**，交接日未查服务器 |
| 累计1000名用户分批试用 | **未完成**，需求与开放配置存在，未有完整真实人数/反馈证据 |
| 零错误保证 | **不能作此承诺**，不能将机制/测试通过等同保证 |

## 14. 可复制给新智能体的接手指令

> 先阅读 `D:\agent development\weiquan-agent\docs\2026-11-21-agent-handoff.md`。代码仓库在 `D:\agent development\weiquan-agent`，不是聊天cwd `D:\human-robot`。产品基线为65865e1，保留38dc571备份与所有用户数据。交接时开发paused；在用户明确要求继续后，优先用已捕获工资、自行车和相机失败定位审核语义漏错与来源协议误拒，不新增堆叠审核或取消保护。先捕获回归，最小修复，冻结，再在核实免费的模型额度内做小批正常网站全流程真实验收。正文忠实完整、法律适用、用户诉求、沟通稿、保存和导出分别核对；HTTP成功、引用齐全、模型supported、用户勾选和测试数量均不能计专业法律通过。专业评价和超过法睿仍未完成，按报告交付真实证据和限制。前端保持简洁实用，必要子代理用用户偏好的gpt-6.1-sol high。本机.env含敏感凭据，禁止打印或提交；测试使用隔离数据库，不使用computer-use，不自动付费/推送/部署。

本次整理查验范围：Git与worktree、源码关键链路、当前法条库只读计数/metadata、保护哈希、最新前端冻结、核心临时证据目录、常用端口和阶段报告。没有重跑模型/程序测试、没有访问生产或法睿、没有作新的法律专业判断。
