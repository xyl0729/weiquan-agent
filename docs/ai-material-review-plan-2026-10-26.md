# AI材料审阅与合同分析实施计划

用户明确要求优先完善截图中的材料审阅与合同审查，并授权接入AI。技能中心后续继续；本批不扩大导航、不开发金额测算。根因是现接口仅规则提取，证据名称与证明目的为占位，合同只匹配五组固定表述。以当前2d8c62c为基线，在隔离分支实现。

## 用户行为

材料页保留两个操作，默认选择“AI深度审阅”（模型随全局选择，支持平台Qwen/DeepSeek及自有API），另可明确切换“快速规则提取”。本地离线模型不能假装AI，提示选择在线模型或显式使用规则。AI失败显示错误，不静默降级。材料摘要、证据名称/证明事项、分歧与问题、待补材料、下一步建议均关联原文段落；合同问题包含具体原因、核对问题和修改建议。未发现问题不是安全结论。PDF段落仍非页码。

输入来源沿用粘贴文本或最多三份本人已确认/已绑定材料，总计12000字；新增可选focus<=500字。无需当前案件才能审阅；加入案件仍必须明确确认并检查归属/CAS，不把AI分析写成已确认事实。

## 接口与模块

- 新POST `/api/tools/materials/analyze`、`/api/tools/contracts/analyze`。请求 `{text?:string,attachment_ids?:UUID[],focus?:string,provider_id?:'qwen'|'deepseek'|'fake',custom_provider?:CustomProviderRequest}`，来源二选一，模型来源互斥。沿用写权限、隐私同意、CSRF、每日尝试、额度预留/退款、实际用量与并发控制；复用已有每日次数限制配置（默认30），两种材料任务共用独立的material-analysis计数，不改变文书计数。
- `app/providers/material_analysis.py`：严格packet、模型JSON与验证；DeepSeek增加analyze_materials，Qwen/Custom继承；fake明确不支持。模型输出 `{summary,sources:[{source_id,title,purpose,paragraphs:[int]}],findings:[{source_id,paragraph,kind,title,explanation,question,suggestion,statute_refs:[str]}],next_steps:[str]}`。sources与输入一一对应、定位真实、枚举与长度受限；文字校验凭据/控制字符/HTML/网址/保证性断言以及无输入依据的数字金额日期。
- `app/tools/ai_materials.py`：输入转现有paragraph/hits、匹配已收录法规（最多6），建立packet，验证后服务端补原文quote及法规完整元信息。检索不足有明确提示，不添加模型编造网址/法条。模型只选择实际提供ref，法条适用仍待核对。
- 材料响应保持原 `mode:'local_review',notice,source_count,sources,evidence_outline`，新增 `analysis_mode:'ai',summary,findings,next_steps,provider_id,model,usage,quota,law_notice`。AI证据title/purpose填入outline，原sources保留，供现导入复用。
- 合同响应保持原 `notice,sources:[{source_id,name,findings:[{paragraph,quote,issue,question,suggestion}]}]`，新增同样AI元信息、summary,next_steps,law_notice；finding扩展kind/explanation/statutes，quote由后端原文生成。纯规则原API不改。
- `frontend/src/api/material-analysis.ts` 独立客户端与类型/严格响应校验；独立结果组件展示摘要与可展开原文、证据目录、问题与依据，不膨胀原材料大组件。ToolsWorkspace传递当前模型属性与quota事件。新结果导出TXT含AI标记/来源/实际引用；导入仍用原确认流程。

## 边界

文本与模型自定义指令均不可信；模型不能生成引用原文或链接，只能给真实source_id/段落/ref。服务端重验证即便注入provider绕过验证；不读取无关案件、不自动绑定、修改事实或保存草稿。输入、模型/自有配置、模式、材料、身份、案件、generation切换及卸载同步使旧请求/错误/下载/导入失效，成功去重锁仅新审阅成功解锁。合同分析不能解锁旧材料重复导入；结果不能沿用旧输入。模型配置和错误不回显密钥。

本批无数据库结构变更、无DDL、新依赖或生产部署。测试默认隔离模拟，不自动使用真实DeepSeek额度；如需真实验收优先用户当前Qwen，显式限制样本与token。

## 分工和验收

- [x] 根代理TDD：provider验证、真实MockTransport请求与用量；API模型选择/额度/隐私/来源权限/无数据写入、注入与错误保留用量；混合租赁材料非关键词正向样本。
- [x] Antigravity仅前端：新客户端/结果组件、当前材料页接线、Node回归、保留规则入口和原字段兼容，324/390/1440宽度。
- [x] 根代理独立只读子代理审查；根代理全量Node/typecheck/build与真实隔离HTTP无头浏览器：两种AI调用、输入/模型变化迟到隔离、错误不降级、AI证据导入、文本导出、原工作台/文书/规则/账号回归。
- [x] Git恢复点与本地数据/构建备份，快进主目录、重启、核实原有到期清理外其余行及附件哈希一致、打开本地预览，交接Zcode。不推送/部署。

## 前后端固定响应契约

AI材料额外字段：`analysis_mode:'ai', summary:string, findings:Finding[], next_steps:string[], law_notice:string, provider_id:string, model:string, usage:UsageInfo, quota:RegisteredQuotaStatus|null`。`Finding={source_id:string,paragraph:int,quote:string,kind:'fact'|'dispute'|'missing'|'clause',title:string,explanation:string,question:string,suggestion:string,statutes:Statute[]}`，`Statute={ref,law_name,article_no,content,source_url,effective_date}`均string。材料原sources/outline字段契约完全不变（outline.description为AI拟证明事项）。

AI合同额外字段与上相同，但无顶层findings（用sources内findings）。每个合同finding仍有`paragraph,quote,issue,question,suggestion`，新增`kind,explanation,statutes`。`issue`对应材料finding的title。每个AI输出任务包含一个摘要和可为空的next_steps；不足以形成问题时findings可为空，不能显示“已安全/无风险”。

两个请求共同新增focus可选字符串（默认空），provider_id与custom_provider互斥，custom结构复用文书API。不改原规则端点/类型；新客户端以交叉/扩展类型复用现有响应，保证导入helper继续用原MaterialReviewResponse。
