# 法规候选隔离入库与发布适配实施计划

> 执行采用 subagent-driven-development；实现先红测试、再实现、最后独立审查。原始需求为 `docs/codex-ingestion-handoff-2026-10-25.md`，用户已在前序交接中授权本地入库/接线，生产发布仍交Zcode。

## 设计与范围

本批先完成可独立交付的候选库及安全发布适配器。候选、审核、正式发布不共享一张无状态条文表。保留原97条已核验语料，不修改seed、原召回集、playbooks及线上配置，不把机器审核变成人审。6069条目前全部pending，且独立审查找到8条分编标题污染、两个报告哈希不符及6部原始效力响应证据缺失，所以不直接扩正式咨询主题。

采用独立版本化SQLite候选库，按批次保留原始JSON、文档版本、条文与校验问题。正式发布适配器输出旧检索接口兼容的独立快照；只在精确内容绑定的外部人工审核记录、完整校验、现行/全国/已生效等条件满足时纳入新增条文。没有审核记录时明确输出旧97条，不把“导入6069候选”写成“上线6069可用法条”。暂不新增HTTP接口或前端，不连接生产、不采集外网、不调用模型。

Ruling: 用户交回已有方案，按其隔离与审核约束继续实施，无需重复询问整体方案。人工记录问题已异步询问；缺记录不阻止候选入库、校验及发布适配的独立开发，但阻止候选激活。

Ruling: 使用 `.tmp/ingestion-worktree` 隔离工作分支 `feat/statute-catalog-20261025`；改动前检查点 `checkpoint/v2-before-statute-ingestion-20261025` → `4171b13`。原始包从主工作区只读读取；不修写原数据或重新签署其checksums。

## Task 1：候选校验与隔离库

文件：新增 `app/retrieval/candidates.py`、`app/retrieval/candidate_store.py`、`tests/test_statute_candidates.py`。必要时拆出小模块，保持单一职责。

- [x] 先写红测试：真实格式最小包、缺/错哈希、路径穿越与symlink越界、非法JSON/字段、条文引用错误、同批重复ID、日期、分编标题混入；核对失败确为缺功能。
- [x] 实现 `audit_batch(batch_dir: Path) -> dict`，返回batch_id、documents、articles、issues、integrity_ok、input_digest。问题必须含code/severity/path与可定位ID或行。对所有checksums条目、所有文档原文件哈希检查；受控路径只能在batch中，不执行输入代码。结构损坏抛ValueError；可读但完整性失配/文本质量问题保留问题，不能报全通过。
- [x] 实现 `import_batches(batch_dirs: list[Path], catalog_path: Path) -> dict`：新建隔离schema，保存批次、文档、条文和问题。全部输入先审再事务写入。同批同输入幂等；同批ID不同输入拒绝，不能静默覆盖。不同批次允许保留同一官方版本的采集快照，复合键绑定batch_id。不可把源数据中的human状态当作自动授权。
- [x] 实现 `read_candidates(catalog_path: Path, query: str = '', limit: int = 20) -> list[dict]`，只读参数化离线查询，包含batch/version/review/integrity与条文定位，不作为正式咨询搜索。
- [x] 隔离导入允许保存带问题的候选，但报告明确quarantined，`integrity_ok=false`的批次永远不得直接激活；不得忽略report哈希错而输出PASS。所有记录保留原review_status，不生成审核。
- [x] 目标测试通过，独立review后提交。不得修改现有应用、种子或候选原包。

## Task 2：人工审核门禁与兼容快照

文件：新增 `app/retrieval/statute_release.py`、`scripts/manage_statute_candidates.py`、`tests/test_statute_release.py`。

- [x] 先红测试：无审批只含旧seed；pending/哈希错/未来/失效/地域不符/质量旗标/内容指纹不符均不可激活；精确审核匹配的正常合成候选可进入独立快照；旧引用与强制检索可用；输入原库和既有输出不被覆盖。
- [x] 接口 `build_release(catalog_path: Path, seed_path: Path, output_path: Path, *, as_of: date, approvals_path: Path | None = None) -> dict`。审核文件是外部明确提供的人工审核记录，逐条绑定batch_id/article_id/source_sha256/content_sha256、reviewer、reviewed_at及审核证据文件摘要；本次不替真实6069条生成这类记录。代码校验不等于能证明审核人身份，文档说明此组织门禁。
- [x] 用旧schema的 `statutes`/FTS/metadata 对外适配，候选多版本仍留独立库；显式选择一个已审核的现行全国版本。旧seed同ref同原文归并并保留原文本，不同正文/多版本歧义拒绝；不静默改旧97条。非空候选审批遇阻应报清楚，不悄悄跳过。
- [x] 输出必须是新路径，拒绝覆盖任何现有文件及输入路径，失败不留下可误用的发布文件。原库无写入、无配置切换。保持原查询与检索模块不变，验证兼容即可。
- [x] CLI提供 audit/import/list/build 子命令，JSON报告、明确状态与非零失败码，不自动访问网络、改原数据或切换线上服务。

## Task 3：实际数据验收与交回

- [x] 从主目录三包只读运行audit/import到独立 `.tmp` 库，核对83/6069及实际问题；保留待核验状态，不篡改收到的数据包。
- [x] 无人工记录构建97条兼容快照，独立运行 `verify_refs.py --database ...` 与 `check_recall.py --database ...`，原Recall不得下降，不降低阈值。
- [x] 主代理自己的审查子代理复审，运行相关目标测试及完整后端/PostgreSQL回归，记录实际证据；前端没有改动，不伪报重跑结果。
- [x] 原seed/benchmark/playbooks及三包哈希保持不变；扫描凭据、提交本地检查点，交接实际缺口和人工核验/重新采集要求。仅在主工作区仍干净且HEAD未变化时本地快进整合。

## 后续明确未完成范围

未获人审的新6069条不能启用为正式法律依据；不能新增有确定性结论/时效的正式主题。收到人审及修复后的来源证据后，再分领域推进grounding、路由、事实要素、规则与新增独立基准。13部RAW文本、缺失日期、部门规章与生产深度验收仍是交接中的独立缺口，不用本批候选库掩盖。

## 实际执行记录

Task1提交31467af、e3b20a5；Task2提交3847bdb、e4c661b。自己的独立审查代理复审通过，无剩余阻断项；主代理重跑100个目标通过，1个文件symlink权限用例明确跳过，目录junction覆盖通过。完整后端/临时PostgreSQL1663通过（含43个候选库用例），Node275通过，类型/构建通过。真实库83/6069全部隔离，重复导入不改变库；独立97条快照引用及Recall@5=0.989通过。浏览器结果和最终本地整合信息以statute-ingestion-acceptance-2026-10-25.md最终记录为准；未启用新领域、无人审晋升、无生产变更。
