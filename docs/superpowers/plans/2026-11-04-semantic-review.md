# Semantic review implementation

Spec: ../specs/2026-11-04-semantic-review-design.md

保留现有脏工作区和所有既有安全检查，不提交/部署/控制桌面；测试用授权千问免费额度，最多12次请求。

- [x] Core: new app/providers/content_review.py enumerates immutable sources and final units, constructs independent review prompt/schema, validates full coverage, exact quotes, scoped citations and unresolved needs. Test in existing tests/test_real_provider_contract_regressions.py. No generic regex classifier purporting full semantics.
- [x] Integration: provider generation methods review validated final output before returning; usage merged including rejected/timed-out review. Factory/catalog/custom construction enables by default; pipeline may not fallback after required review failure. Error code content_review_required for negative assessment, content_review_unavailable for invalid/unavailable review. HTTP/SSE return structured fixed-category issues; existing output remains until success. Root owns provider/core boundary and backend integration.
- [x] Frontend: safe fixed error messages and structured review issues rendering using existing error surfaces; preserve inputs/old drafts. gpt-6.1-sol/high owns frontend. Do not display arbitrary new legal conclusions from reviewer.
- [ ] Validation: meaningful offline adversarial + positive tests, one end-to-end local review rejection and successful outcome, bounded real Qwen review/production calls. Record actual scope, latency/tokens and remaining limitations.

Interfaces: ReviewPacket(task, sources, units, context), build_review_packet(task, original_packet, final_candidate), parse_review(content, packet) returns assessment; source/unit identifiers server-owned. Source entries carry roles and exact text, unit entries carry required source scopes. Provider raises safe review errors with bounded structured review_issues rather than generated revised text. Default constructor content_review_enabled=False is for isolated adapter tests; normal create_provider/ProviderResolver/build_custom_provider explicitly True. No request-level opt-out.

Validation completed for implemented gate: backend1245 + final affected351, frontend138, typecheck/build. Real12calls55747tokens: document/training passed, adversarial paraphrase blocked, material category uncertain blocked. Full real material positive acceptance remains open; see docs/2026-11-04-semantic-review-acceptance.md.

## 继续执行：全链路质量证据（2026-11-04 用户更新要求）

目标改为降低错误、关联依据、明确使用条件；不再把“所有法律输出绝不出错”当作可证明的验收标准。保留现有修改、数据与授权免费模型限制。

- [x] 根因与审计：区分格式校验、确定性内容规则和模型语义审核，列出事实来源、更新、检索、成文、回退、导出的实际边界。
- [x] 引用关联：在 content_review.py 中为材料 statute_refs、咨询 used_statute_ids 和正式方案实际展示的引用建立独立待审单元，要求原始事实来源及对应法条原文；grounding.py/pipeline.py 传递正式方案引用清单，排除未展示的候选法条。已有17项失败测试在 tests/test_real_provider_contract_regressions.py 复现。
- [x] 导出使用条件：前端由 gpt-6.1-sol/high 在既有导出流程列当前事实、待填信息、金额和承诺核对项，编辑后失效；提供用户自行联系法律专业人员的入口，草稿保存不冒充审核。不得自动发送用户资料。
- [x] 培训比较：核对用户原始4张网站截图、4页法睿报告及官方法条，区分原始网站/先前本地修复/本轮实际输出；不复用未核实案例或10%-40%区间。
- [ ] 独立验收：修复完成后冻结未用于开发的跨话题口语、更正和矛盾材料小样本；免费模型最多12次供应商请求，保存实际正文/引用/沟通稿及失败，核对保存/导出。若发现问题并用于修复则从保留验收样本中剔除，另取新例。
- [x] 交付修改说明、原始输出对比、逐样本错误/遗漏结果与限制；官方依据访问方式、专业人员未复核、模型额度依据均如实记录，不声明通过专业验收。

本轮实测12次52561tokens，3个200中发现1个语义过推，2个503；未把独立验收标完成。新提示及物流关系判断、维修更正成功交付尚需新的独立实测；详见 docs/2026-11-04-quality-chain-acceptance.md。
