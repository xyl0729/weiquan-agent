# 案件待办总览实施计划

Goal: 将现有案件内用户保存的提醒和待补证据汇总为可搜索、筛选、分页的待办视图，不增加自动法律判断或模型费用。

Architecture: 沿用工作台数据，不新增表或迁移。数据库一次批量读取本账号有效案件的提醒与证据投影，避免读取文书正文或逐案请求；服务复用历史案件标题/归档规则。前端由 Antigravity 实现，主代理独立审查和验收。

用户已授权自行补充实用功能；此前工作台计划第8项指定优先案件待办总览。本轮复用已确认方向，直接执行本地开发，不部署。

## 约定

GET `/api/sessions/workbench/overview?today=2026-10-26&scope=active&filter=all&q=&offset=0&limit=20`

- today 必填 ISO 本地日期；scope=active|archived|all；filter=all|overdue|today|upcoming|missing_evidence；q 标题子串最多100字符；offset>=0；limit 1..50。
- 返回 `{today,notice,total,offset,limit,summary:{cases,overdue,today,upcoming,missing_evidence},items:[{session_id,title,archived,updated_at,reminders:[{id,title,date,done:false}],missing_evidence:[{id,name}]}]}`。
- summary 基于归档范围和搜索结果，在事项筛选之前计算；cases 仅统计有未完成提醒或待补证据的案件。total 为事项筛选后的案件数。按最早未完成提醒日期、案件更新时间倒序、ID排序；无提醒排在后面。每案提醒按日期/ID排序。
- 只读已保存台账，不包含已完成提醒、原始文件、文书、证据备注、自动识别期限；不是法律期限或后台通知。缺失证据是用户标记，不代表已经法律核验。
- 点击案件调用现有 openSession，保留未发送内容/工具脏状态保护。身份改变/关闭/分页/刷新时取消并忽略迟到请求。失败不能保留旧身份数据。
- 简洁白底墨蓝，复用一个紧凑入口，桌面/移动均可达，不新增一排大卡片。

## 任务

- [x] 先写失败测试：空态、筛选/统计/分页、归档搜索、账号隔离、过期删除、无副作用、请求边界。
- [x] 后端：SQLite/PostgreSQL仅投影数组的批量查询、独立汇总服务、认证只读API。
- [x] Antigravity：独立小组件/API客户端与现有入口接线，避免改写 App 和工作台大文件。
- [x] 根代理：真实 PostgreSQL、Node/typecheck/build、相关无头浏览器与桌面/移动验收，代码审查。
- [x] 保留用户记录后本地整合、启动预览，补Zcode交接，不操作服务器。
