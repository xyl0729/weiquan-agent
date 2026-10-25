# 2026-10-25 法规候选入库与发布适配验收

## 交付边界

本次接收 `codex-ingestion-handoff-2026-10-25.md` 后，先核验并隔离入库，再实现内容绑定的人工审核发布门禁。没有收到本批真实人工审核记录；不把机器检查、旧97条核验清单或采集器写入的状态当成本批人审。

当前正式检索仍使用原有97条。83部、6069条是候选数量，不是本次新增可供正式咨询引用的数量。候选库与正式法条库分离；没有修改seed、旧召回集、playbooks、模型配置及前端。没有连接生产服务器、发布服务、调用真实模型。

代码基线为4171b13；改动前检查点`checkpoint/v2-before-statute-ingestion-20261025`保留该版本。本次实现位于`feat/statute-catalog-20261025`，核心代码完成到e4c661b，最终文档提交可从Git日志定位。主工作区只在仍干净且基线未变化时做本地快进整合，没有push或部署。

## 收到的数据与独立核验

| 批次 | 文档 | 条文 | 候选库状态 | 机器问题记录 |
|---|---:|---:|---|---:|
| 2026-10-25-batch-01 | 32 | 3131 | quarantined | 141 |
| 2026-10-25-batch-02 | 28 | 1445 | quarantined | 416 |
| 2026-10-25-batch-03 | 23 | 1493 | quarantined | 1107 |

问题记录包含原数据自带quality_flags，不能将1664条记录解释为1664条错误法条，也不能将无记录理解为已完成专业法律审核。

- batch-01的民法典第204、239、322、385、457、462、594、978条尾部混入下一分编标题，原quality_flags未提示。这8条须重新切分并与原Word逐字复核。
- batch-01和batch-02的review-report.md与各自checksums.sha256不一致，其余列明文件哈希及文档原文件指纹核验通过。本次保留原包，不以重新生成checksums掩盖收到时的差异。
- 6部缺少可供核对该版本效力/日期的原始detail或chosen响应：batch-01广告法、价格法；batch-02社会保险法、人民调解法、法律援助法、邮政法。
- 另7部保存的原始版本记录与采集文档的标题或施行日期不完全一致，需要补足依据：batch-01两处标题，batch-02三处日期，batch-03两处日期。原始响应缺日期和无法证明日期不是同一概念，不自动认定采集日期错误。
- batch-02清单声明source_files=47，实际sources文件75个，统计口径不一致。
- 97条既有seed正文与候选相应正文按空白归一化后吻合；这只证明既有97条对照关系，不证明其余条文正确。
- 本次没有执行人工逐字核验。原包所有6069条仍为pending_human_review。

7处元数据不完全吻合的定位（行号为各包documents.jsonl）：

| 批次 | 行 | 文档 | 待补证项 |
|---|---:|---|---|
| 01 | 29 | 城镇房屋租赁合同司法解释 | 标题 |
| 01 | 32 | 建设工程施工合同司法解释（一） | 标题 |
| 02 | 18 | 劳动保障监察条例 | 施行日期依据 |
| 02 | 19 | 职工带薪年休假条例 | 施行日期依据 |
| 02 | 25 | 诉讼费用交纳办法 | 施行日期依据 |
| 03 | 14 | 医疗纠纷预防和处理条例 | 施行日期依据 |
| 03 | 22 | 机动车交通事故责任强制保险条例 | 施行日期依据 |

本机证据位于主工作区`.tmp/statute-catalog-independent-audit.json`及`.tmp/statute-candidates-20261025/audit-import-report.json`。候选库为同目录`catalog.db`，只供离线核查。原始Word/PDF和部分raw响应未纳入Git，换机器时必须另行交付并校验，不能仅凭JSONL重建来源证据。

## 数据修复与后续接线

请Zcode在新批次目录生成修正版，保存旧版本与修复说明；不要原地覆盖原包，不复用同一batch_id导入不同内容。

1. 修复分编标题切分、补回原始效力响应或可复核的官方依据、统一manifest统计口径；对最终包再生成完整校验清单。
2. 逐条记录人工核对结果，审核内容包括正文、条号、法律名称、版本、施行日期、现行效力、适用地域及原始文件。审核证据必须与确切来源和正文指纹绑定。
3. 采集器`pick_current`仍存在无现行项时回退其他状态、未按as_of排除未来版本的问题；重跑有追加而非幂等语义。不要直接对现有包重跑。13部RAW旧.doc及部门规章缺口仍未解决。
4. 收到审核后先按领域分批激活、建立独立干扰检索评测，再补案情要素、受控引用、主题路由及相应规则。新增旅游、医疗、保险、道交等领域尚未完成正式接线；不能仅凭检索快照宣称已支持这些领域。
5. 本地回归完成后另行生成上线候选，由Zcode按既有部署与回滚流程发布。本文不构成生产验收报告。

## 离线工具用法

从项目根目录运行以下命令；Python解释器路径按接收环境调整。示例日期是本次验收日期，不表示未来构建可以沿用旧日期。

```powershell
python scripts/manage_statute_candidates.py audit data/legal_candidates/2026-10-25-batch-01
python scripts/manage_statute_candidates.py import data/legal_candidates/2026-10-25-batch-01 data/legal_candidates/2026-10-25-batch-02 data/legal_candidates/2026-10-25-batch-03 --catalog .tmp/candidates-new/catalog.db
python scripts/manage_statute_candidates.py list --catalog .tmp/candidates-new/catalog.db --query 装修 --limit 5
python scripts/manage_statute_candidates.py build --catalog .tmp/candidates-new/catalog.db --output .tmp/releases-new/statutes.db --as-of 2026-10-25
python scripts/verify_refs.py --database .tmp/releases-new/statutes.db
python scripts/check_recall.py --database .tmp/releases-new/statutes.db
```

audit与import遇到可读但有问题的数据，JSON状态为quarantined，退出码为1；import会保留问题候选，因此不能把“库文件存在”当成已通过审核。结构/路径损坏直接拒绝。同一batch_id相同输入可幂等导入，输入变化则拒绝。list仅用于候选核查，不接入正式法律答复。build只接受全新输出路径，失败不替换输入或已有快照，不自动修改应用配置。

外部人工记录使用JSON：根字段为`schema_version: 1`与`approvals`数组；每项严格包含`batch_id`、`article_id`、`source_sha256`、`content_sha256`、`reviewer`、`reviewed_at`和`evidence`。content_sha256是未经归一化的条文正文UTF-8指纹；reviewed_at须带时区且不晚于as_of。evidence包含相对审核记录目录的`path`及文件`sha256`，禁止越界路径、敏感文件和外链。传入`--approvals 人工记录.json`才尝试选择候选；任何一项失败会拒绝整个构建，不能部分激活。

**代码不能证明审核人身份或实际审核行为。** 审核记录的产生、审核人资格与证据真实性由实际人工审核流程负责。本次只在测试夹具中构造合成记录，没有为真实数据生成审批。原包即使自行填写approved，也不能绕过外部审核门禁；目前三个有问题批次还必须先修复为新的完整包，外部记录也不能越过隔离状态。

## 验收记录

主代理实际运行的验收结果：

| 检查 | 结果 | 本机证据（主工作区.tmp） |
|---|---|---|
| 完整后端+临时PostgreSQL，含候选库测试，不含发布新增测试与浏览器 | 1663 passed，2个既有弃用警告 | statute-full-backend.log / .xml |
| 候选库+发布适配目标测试 | 100 passed、1 skipped（其中43个候选库测试与上行重复） | statute-root-targets.log |
| Node | 275 passed | statute-node.log |
| 前端类型检查、生产构建 | 均退出0 | statute-typecheck.log / statute-build.log |
| 后台无界面浏览器（local+fake） | 119 passed，3个既有弃用警告 | statute-browser.log / .xml |
| 真实候选库无审批发布 | 97条，approved_count=0、added_count=0，SQLite完整性ok | statute-root-build.log / statute-protected-after.json |
| 引用与原召回 | 引用通过；Recall@5=0.989，91/92完全命中 | statute-root-refs.log / statute-root-recall.log |
| 原始文件保护与幂等 | 259个受保护文件指纹未变；三批重复导入unchanged且库字节不变 | statute-protected-before.json / statute-protected-after.json |

目标测试覆盖哈希与路径、敏感文件读取前拒绝、体积上限、结构与引用、幂等、同批冲突、异常回滚及既有库不变；发布覆盖逐项审批门禁、多版本冲突、旧引用兼容、并发创建目标文件以及失败不覆盖。Windows不允许创建文件符号链接，导致1项悬空文件符号链接用例跳过；真实目录junction越界用例已运行通过，不把跳过项写为通过。

97条快照SHA256：`3b5eca337968c49f59b42d70c900222df76f016163b68e7c729305b484e6b841`。快照中的构建时间会使以后重新构建的文件指纹变化，不能只靠此哈希判断语料是否相同，应同时比对条文及元数据。原正式库未替换。

本次前端及既有服务流程源码未变，Node/类型/构建和后台浏览器在主工作区相同前端与既有服务版本运行。浏览器使用独立测试数据与fake模型，不操作用户桌面，不证明真实模型或生产环境可用。新增候选/发布库由上列后端及专用目标测试验证。

自己的审查代理完成两轮实现复审及整个分支审查，没有剩余阻断问题。修正了读取边界、异常回滚、混合条号报错及审核记录文件链接边界后，主代理重新运行100项目标测试。Git提交范围的gitleaks检查通过；未将任何真实API密钥写入代码或文档。

审查时曾有一个系统临时目录清理被工具策略拒绝，工具未说明具体原因，已停止重试：`C:\Users\aill\AppData\Local\Temp\codeg-acp\35712-c832f9d6\review-candidate-m4svmwn9`。该目录仅含合成审查样本，与法规原包和正式库无关。
