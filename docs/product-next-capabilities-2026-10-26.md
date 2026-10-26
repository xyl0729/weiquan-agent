# 后续功能优先级（代码核查后的建议，尚未实现）

本轮实现账户表单改进和验证成功恢复；以下是下一批候选，不应在发布说明中写作已完成。

1. **Word文书导出**：当前`frontend/src/api/tools.ts`的`downloadTextFile/formatDocumentAsText`与文书工具输出TXT，交接包输出MD。建议把用户确认的当前文书转换成可编辑DOCX，保留标题、段落、落款和待补项；导出不重新调用模型、不自动提交。
2. **案件事件时间线**：`app/tools/materials.py`已提取日期线索，但`app/cases/workbench_schemas.py`仅保存evidence/reminders/versions。增加用户确认的事件日期、经过、来源材料/对话、待核对状态，支持排序和编辑。不能把模型提取的日期自动当事实，也不能冒充法定期限计算。
3. **主张与证据关联**：现有EvidenceItem仅有purpose自由文本和attachment_id。增加具体主张、支持/反驳材料、材料页码/段落定位、缺口标记，沿用本人案件边界与版本冲突保护。不自动判定证据真实性或胜诉率。

优先先做Word导出，直接改善现有文书使用；随后把时间线与主张关联收敛到已有案件工作台，避免增加一排新导航。
