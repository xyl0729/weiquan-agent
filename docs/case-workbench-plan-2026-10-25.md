# 案件办理工作台与扩充法规接入

用户已于本轮批准上轮列出的六项功能、全部合格新增条文接入咨询，以及验收后继续补充实用能力。本地实现与验收，不部署服务器。

## 设计与顺序

采用案件内工作台，而不是增加六个并列主导航。独立文书仍可单独使用。保持白底墨蓝、现有可拖动宽度；前端交给 Antigravity，主代理实现后端并独立验收。

1. 咨询转文书：读取当前主题逐项确认的事实，其他字段留空；前端展示预填内容供用户核对，不自动发起生成，不覆盖已有输入。
2. 证据台账：名称、证明目的、缺失/已备状态、用户备注；可关联当前案件已绑定附件。台账属于个人整理，不改变模型事实。最多50项。
3. 办理提醒：用户自定标题、日期、完成状态，最多50项；明确不是法定期限，提供安全转义的日历文件下载，不承诺后台推送。
4. 文书版本：当前案件最多20份显式保存的不可变快照；标题和正文、来源轮次、保存时间；比较、恢复到编辑区，不改写历史或发送文书。
5. 交接材料包：案情、现行方案与来源、台账、提醒、已保存文书版本（注明来源轮次），明确用户记录与分析边界。导出前预览，可选手机号/身份证号/邮箱脱敏；不导出原件、未发送材料、原始OCR或凭据。脱敏仅处理识别模式，用户仍须复核姓名住址。
6. 合同审查：在已有材料工具上增加独立审查结果，逐条保留原文段落和需核对问题、建议修改文本；本地规则不宣称法律效力或完整专业审查。
7. 新增法规：核心精确引用和旧领域召回保留；扩充库参与一般咨询、追问和法条原文问答，引用需通过数据库核验；没有专用程序规则的领域继续给有依据的信息指导，不假装已有完整办案playbook。
8. 上述验收后评估额外功能，优先可复用的案件待办总览，避免无边界堆入口。

## 数据与接口约定

新增 owner/session 唯一的 case_workbench 表，CAS revision，JSON数据校验，随会话删除级联，沿用会话保留期限。SQLite schema7、PostgreSQL迁移0011。所有写入在锁内核对案件最新轮次和工作台修订号；不改咨询、配额、保留期限。缺少/失效/非本人案件返回404。

- GET /api/sessions/{sid}/workbench -> {session_id,latest_turn_id,revision,evidence:[],reminders:[],versions:[],updated_at}
- PUT 同路径，提交 {expected_latest_turn_id,expected_revision,evidence,reminders}，保留服务端 versions。
- POST /api/sessions/{sid}/workbench/versions，提交 {expected_latest_turn_id,expected_revision,title,body}，追加UUID、source_turn_id、created_at；超过20项返回422。
- GET /api/sessions/{sid}/document-seed -> {session_id,latest_turn_id,facts,notice}。facts只含当前主题review_state=confirmed的字段及可读值，无确认时为空。
- GET /api/sessions/{sid}/handoff?redact=true -> {filename,media_type,content,notice}，默认脱敏，不自动下载。
- GET /api/sessions/{sid}/reminders/calendar -> {filename,media_type,content}，全天提醒，不包含原始案情正文。
- POST /api/tools/contracts/review，沿用 MaterialReviewRequest 的文字或已确认附件来源边界，返回 {notice,sources:[{source_id,name,findings:[{paragraph,quote,issue,question,suggestion}]}]}。

证据项 {id:UUID,name<=160,purpose<=500,status:missing|collected,attachment_id:UUID|null,notes<=1000}；提醒项 {id:UUID,title<=160,date:YYYY-MM-DD,done:boolean}；版本{ id,title<=80,body<=12000,source_turn_id,created_at }。

## 验收清单

- [x] API行为：保存重开、并发409、案情变化409、身份隔离、删除级联、过期不可读、输入限制/凭据排除、附件归属。
- [x] 文书：只预填确认事实、版本不可变、容量限制、恢复需确认、不自动调用模型、导出脱敏与安全转义。
- [x] 合同：逐条原文可定位、无风险不强造、提示适用范围、不输出违法/无效/胜诉断言。
- [x] 法规：旧Recall@5不退步，新增领域独立正负样本、同号不同法规、精确法条、引用数据库核验、覆盖边界。
- [x] 前端：桌面/390/324宽度，输入法、切身份/案件、迟到响应、失败保留输入、未保存确认、真实下载。
- [x] 后端SQLite与隔离PostgreSQL、Node/typecheck/build、相关浏览器回归、密钥扫描、保护数据哈希。
- [x] 主工作区整合并保留本地用户记录，更新Zcode交接文档与已验证范围。
