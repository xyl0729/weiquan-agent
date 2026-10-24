# 办理进度与案件摘要导出计划

用户明确要求继续完成UI并判断、增加实用功能。现有方案有行动建议，但没有持久化办理状态/结果，也没有案件摘要导出。本批补这两项，保持原界面和可拖宽度，模型独立，不请求真实供应商、不发消息、不自动提交投诉、不部署。

## 数据与接口

采用独立行动记录表，避免与标题/置顶/归档的修订号互相冲突。仅浏览器临时状态会丢失，复用目录JSON又会使旧严格格式不能读取；因此使用显式迁移：SQLite schema5 / PostgreSQL `20261024_0009`，新增 `case_action_progress`，关联session和方案turn，删除级联。原metadata格式保持不变。代码/数据回退必须配套备份，不仅退Git。

- `GET /api/sessions/{id}/actions`：`session_id, latest_turn_id, scenario_id, plan_turn_id|null, unavailable_reason|null, actions[]`。每项`order,text,status(pending|in_progress|done),notes,revision,updated_at|null,completed_at|null`。待办默认revision0，真实持久化后>=1。只取当前适用方案的建议；事实更新未重算、换题、紧急或一般指导不复用旧方案记录。新方案按turn ID分开，旧完成状态不自动套用。
- `PATCH /api/sessions/{id}/actions`：`expected_latest_turn_id,plan_turn_id,order,expected_revision,status?,notes?`，至少改变一项。order从已存方案白名单验证，notes最多1000字，严格字符串、拒绝控制符和凭据模式。要求认证/CSRF/所有权/未过期；并发修订或咨询变化409。SQLite IMMEDIATE / PostgreSQL会话行锁下重新比较最新turn及记录revision，原子保存。不修改事实、旧答复、留存期限、咨询轮次和模型额度。
- `GET /api/sessions/{id}/export`：同样按所有权只读，返回JSON `{session_id,latest_turn_id,plan_turn_id|null,filename,media_type:'text/markdown',content,generated_at}`，客户端预览后明确下载。白名单包含案件标题、生成时间、当前状态/事实及确认状态、当前适用方案/证据建议/行动与办理记录、权威法条原文链接、该方案记录附带材料目录、能力说明。无当前适用方案时明确尚未重算/未覆盖，排除旧法律结论。只导出目录，不打包原件、未发送材料、OCR全文、配置、密钥、审计或服务日志；不自动联网或补新结论。用户文本转义Markdown/HTML，预览只作纯文本。

## 前端与验收

- [x] 保存UI验收提交及迁移前一致性备份；原dirty环境文件/脚本不动。
- [x] API、SQLite/PostgreSQL红→绿测试覆盖所有权/CSRF、过期/删除、升级、竞争修改、修改事实/换案后旧行动隔离、新方案不继承完成标记、导出无旧结论/密钥/未发材料、无模型调用。
- [x] 后端实现与数据迁移；正式行动建议文字只读，用户只改状态和办理结果；明确不代表系统替用户执行了行动。
- [x] Antigravity实现“行动记录”“导出摘要”入口及移动端弹窗，不向窄侧栏堆常驻按钮。状态/办理结果显式保存，失败保留未提交编辑；GET成功与失败区分，按账户/案件/方案/请求隔离，防迟到结果覆盖新草稿；刷新后读服务端记录。
- [x] 导出前纯文本预览，再下载Markdown文件；原未发送咨询草稿和材料不变。事实改动后导出不能伪称旧方案仍适用。
- [x] Node、类型/构建、真实HTTP离线浏览器（桌面/390/324）独立验收保存、重开、切换、新方案/澄清、文件下载内容与操作隔离。最新后端全量含真实隔离PostgreSQL通过，最终受测源码/构建哈希已冻结，见本批验收记录。

本批不实现系统通知、法律时效自动推算、材料原件打包或外部提交；不能据此宣称已完成目标服务器上线验收。
