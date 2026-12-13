# 独立法律工具：设计、接口与实施计划

用户已授权继续优化并新开发功能，前端指定 Antigravity；按此授权直接实施。本批采用三个可独立验收的本地工具，不增加模型调用、不增加数据库迁移。起点 fa9525d，恢复分支 checkpoint/v2-before-legal-tools-20261024。

## 取舍

直接复制大型法律平台需要持续维护案例库、法规更新与合同审查规则。本批选择完成本地法规查询、材料线索审阅、要素式文书起草三个完整流程；后续再扩展专业检索源与审查规则。单纯增加快捷提问入口不能满足用户的新功能要求。

## 固定接口

所有接口同源、no-store。个人材料和文书 POST 使用 require_write_principal，生产模式要求登录和 CSRF。法规 GET 公开。后端禁止调用模型、修改案情/咨询/额度、绑定材料或自动生成法律结论。

### GET /api/tools/laws

参数 q 默认空字符串（最多120字）、law 可选法律全名（最多120字）、offset 默认0且为0至2147483647、limit 默认10且1至20。空查询浏览，非空按原文/法律名/条号包含匹配，支持空白分隔关键词同时匹配；law 为精确全名过滤。排序法律全名、条文数字、id。参数化 SQL，用户百分号和下划线按字面匹配。

返回 `{query,selected_law,offset,limit,total,total_statutes,ingested_at,warning,corpus_notice,laws,items}`。laws 项 `{law_name,law_short,count}`；items 项 `{ref,law_name,article_no,content,chapter,effective_date,source_url}`。chapter、ingested_at 可为 null，其余为字符串/整数。仅查询现有本地语料，展示收录范围/更新提示，不能标称全国完整实时法规库。原始出处必须可查看，仅 HTTPS 来源可点击。数据库不可用返回503 `law_library_unavailable`，不暴露路径。

### POST /api/tools/materials/review

输入 `{text?:string|null,attachment_ids?:UUID[]}`，二者互斥，text 去空白后非空且最多12000字；或1至3个不重复附件。附件必须本人所有且状态 confirmed/bound，组合文本最多12000字，总非空段落最多500。不接收其他字段。材料为已确认文本，不声称与 PDF 页码对应。

返回 `{mode:"local_review",notice,source_count,sources,evidence_outline}`。
sources 项 `{source_id,attachment_id,name,origin,paragraphs,hits,checks}`；origin 为 pasted_text/confirmed_attachment，attachment_id 可 null；paragraphs 项 `{index,text}`（index 从1起，按非空文本行定位）。hits 项 `{kind,label,excerpt,paragraph_index}`（kind date/amount/clause）；checks 项 `{code,label,message,paragraph_index,excerpt}`，末两项可 null。所有 excerpt 必须是对应原文段落的子串。日期仅有效日历日期，金额不推断角色/损失，条款仅提示需人工核对，禁止判定违法/无效。没有日期金额时也只能说未检出，不断言缺失或法律后果。evidence_outline 项 `{number,source_id,name,description}`，description 固定提醒填写证明事项，不编造证明内容。

错误：未确认409 `material_confirmation_required`；超量422 `material_review_limit`；其他所有权/到期遵循既有附件错误。只读服务，不改变材料和案件状态。

### POST /api/tools/documents/preview

输入 kind 必填：refund_request/payment_notice/factual_statement。facts 必填非空最多4000字；其余为严格字符串、默认空：sender/recipient 各120字，subject 200，request 2000，amount 80，deadline 100，date 40。短字段禁止换行；全部禁止控制字符和疑似 API 凭据；拒绝额外字段。

返回 `{kind,title,body,missing_fields,notice}`。模板分别为退款申请、催款通知、情况说明，个人文字草稿，不自称律师函/司法文书。未填项用 `【待填写：字段名】` 明示，missing_fields 是中文字段名数组。只使用用户提交文字，不编造金额、日期、主体、法律依据或承诺结果。前端可编辑预览标题正文、复制、下载 TXT；不自动发送、不保存服务器或浏览器存储，明确提示下载保存。不得替换现有案件协商草稿。

## 前端独立工作区

保留当前配色、咨询流程、左右拖动与移动端。增加三个明确入口，不需要先建立案件。工具切换不得清空未发送咨询文本及附件；个人工具访问受现有身份控制。切换身份清空个人输入输出，取消或忽略旧请求，防止旧身份响应重新显示。工作区表单切换/关闭有未保存内容时使用现有确认方式。纯本地输入不写 localStorage/sessionStorage。

用户后续明确要求把功能切换放在左侧，采用最左侧窄图标栏，旁边保留咨询记录。图标需有可访问名称、选中状态及悬停说明；保持现有浅色设计，移动端避免把文字挤成竖排。完成可用界面后，打开本地预览供用户先看，再报告完整验收结果。

材料可直接粘贴；独立上传复用现有附件上传/核对确认接口，不与咨询输入区附件混用。审核后可查看逐段原文与线索，导出证据目录 TXT。附件确认前不请求审阅。材料页面显著说明这是线索整理，不是合同合法性结论。

## 实施与验收

- [x] 保存恢复分支，提交此计划；前端委派 Antigravity，仅改 frontend/src 与必要 frontend/tests，不改后端、现有 E2E、凭据或 Git。
- [x] 新建 tests/test_legal_tools.py，先确认三个接口404失败，再覆盖法规过滤分页/字面搜索、原文定位、金额日期边界、本人附件确认状态、输入上限、身份CSRF、模型不调用及案件不修改。
- [x] 新增 app/tools/{schemas,laws,materials,documents}.py，各文件只负责对应转换；app/api/tools.py 连接授权和服务；app/main.py 注册路由。执行目标测试至通过。
- [x] 前端新增独立工作区和严格 API 校验，保留原咨询组件；运行 Node、类型检查及构建。
- [x] 根代理编写独立浏览器测试，验证三个真实接口工作流、预览编辑下载、咨询草稿保留、身份切换/过期响应、1440/390/324布局。先检查实际截图，再固定代码运行完整现有 E2E。
- [x] 运行完整后端及本地 PostgreSQL 验证；记录实际计数、限制和证据。扫描新增提交不含凭据，提交功能和验收文档；只刷新任务自有本地预览，不部署。
