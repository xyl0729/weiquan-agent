# 案情核对与历史管理实现计划（2026-10-23）

用户已同意上一轮建议，并明确暂缓Qwen稳定性。本批完成案情确认/更正、历史搜索/重命名/置顶/归档；后续资料中心、行动记录、案件包等沿用本批案件基础，不混入模型改造。保持白底墨蓝，原环境修改和临时脚本不动；不部署、不请求真实模型。

## 设计与验收
- [x] 保存检查点 checkpoint/v2-before-case-management-20261023 = c0bb895。
- [x] SQLite兼容升级、PostgreSQL可回退迁移，为session添加case_metadata对象；只存标题/置顶/归档/修订号，随session删除/过期一并删除，不改变原留存时长。
- [x] 历史目录GET /api/sessions?q=&archived=active|archived|all（默认active）；返回title上限80、pinned/archived/metadata_revision。PATCH /api/sessions/{id}通过expected_revision做CAS，支持title（null恢复自动标题）/pinned/archived，返回SessionSummary。列表置顶优先，同组最近咨询优先；搜索匹配标题和历史用户陈述，大小写不敏感，仅当前owner。
- [x] GET /api/sessions/{id}/facts返回当前scenario、latest_turn_id、可编辑槽位（key,label,type,value,options,required,review_state,source_turn_id,source_excerpt,attachment_ids）。类型和白名单以已选playbook为准；缺失事实不补猜，用户确认不称司法核实。
- [x] POST /api/sessions/{id}/facts {expected_latest_turn_id,expected_scenario_id,updates}逐项确认或更正。服务端严格类型/有限数值/上下界/枚举/日期，拒绝未知槽位及空更新。写入不调用模型、不扣模型额度；通过现有persist_session_turn原子CAS产生本地fact_collection确认轮并更新session事实，旧答复不可变；并发咨询/重复提交409。不改变地区、引用和法律结论，后续手动发送才重分析。
- [x] 前端交Antigravity：原列表紧凑增加搜索/归档筛选/行菜单；案情面板增加可核对表单与来源；确认前预览改动，明确旧答复未重算。刷新/换案/退出隔离、草稿与待发材料保留；失败不假保存，不自动调用模型。
- [x] 红→绿API/存储测试覆盖权限/CSRF/所有权/过期/迁移/CAS/搜索隔离/确认清除/未来咨询/历史不可变；Node、类型/构建、三视口浏览器独立验收。
- [x] 分模块提交、更新报告和恢复点，保留原dirty文件；本批之外仍列待办，不声称全部上线完成。

替代方案对照：仅把更正拼入草稿实现快但不能可靠保存；直接改facts字段会使并发咨询覆盖更正且没有历史；选择本地确认轮+现有原子提交，复用已有并发边界并保留追溯。


最终验收：后端`78e8eb3`，前端`8a382bb`；1500后端、77浏览器、193 Node全部通过，详见[本批验收记录](v2-case-management-acceptance-2026-10-23.md)。
