# 文书版本对比：设计与实施

基线 `9f914b5`，恢复点 `checkpoint/before-version-compare-20261027`。用户授权继续添加实用功能；本轮选择文书版本对比，保留协商准备作为后续方向。使用现有布局与原图标配色，前端由Antigravity实现。

## 目标和边界

将合同、协议、通知或草稿的前后文本逐行比对，清晰展示新增、删除、修改和未变内容，提供真实行号、只看差异、前后变更跳转和TXT导出。无需调用模型、消耗额度或修改案件。差异不是风险或法律效力判断，不冒充PDF版式对比。

## 接口契约

`POST /api/tools/documents/compare`，输入 `before` 和 `after`，各为 `{name, text}` 或 `{name, attachment_id}`，不得混用。名称1–120字；正文非空、最多12000字符、500行，两个版本独立约束。附件须属于本人且confirmed/bound；输入顺序就是前版/后版，不自动推断。两边可同一附件，正常显示无变化。

换行统一CRLF/CR至LF，其余空白和标点保留。末尾空行计入行号；拒绝控制字符和疑似凭据。仅以行序列运行有界SequenceMatcher（autojunk=False），不做无界逐字符匹配。改变块超过200时明确提示缩小范围，不能静默截断。

响应：`comparison_mode:'deterministic'`，`before/after:{name,origin,line_count,char_count,attachment_id}`，`identical`，`summary:{changed_blocks,added_lines,removed_lines,modified_before_lines,modified_after_lines,unchanged_lines}`，`hunks:[{id,kind,before_lines:[{line_no,text}],after_lines:[{line_no,text}]}]`，`notice`。kind为unchanged/modified/removed/added；id为block-1等，按源顺序稳定生成；空侧数组为空，不生成虚构行号。所有未变块也返回，便于本地筛选上下文和完整导出。最大总行数1000，单边最多500。

沿用write principal、CSRF、附件归属和no-store；不接受provider字段，不调用模型，不创建数据库表、不保存文本、不扣任何平台AI额度。

## 界面

左侧增加紧凑“对比”入口，技能目录增至10项（id=document-comparison, action=comparison, category=材料分析, requires_ai=false），工具导航显示对比页。两版分别命名、粘贴或选当前案件确认附件；不假装支持原始PDF图形。窄屏上下对照，全部原文可读，不采用v-html。

输入、身份、案件或组件代次改变要取消旧请求并清空旧结果。单纯更换AI模型不影响确定性结果。隐藏模式输入也参与dirty保护；失败保留输入。复制/下载明确实际结果，清理旧反馈和定时器；返回修改保留全部内容。模板和AI模型密钥均不进入请求。

## 实施与验收清单

- [x] 单元先红后绿：相同、增删改、金额/日期变动、重复条款、空格/空行/尾行、换行差异、重建双方原文、边界与控制字符。
- [x] 实现纯比对服务、受保护API及目录，验证附件所有权/状态、无模型调用/额度/案件写入、隐私/CSRF与no-store。
- [x] Antigravity前端和Node行为测试；主代理独立构建及1440/390/324像素headless验收，晚响应和隐藏输入保护。
- [x] 只读代码审查、相关回归、交接文档，更新本地隔离预览，线上不部署；本文件与实现一并Git提交。
