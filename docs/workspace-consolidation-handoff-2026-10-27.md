# 工作区整合交接（2026-10-27）

## 用户确认的范围

保留技能中心及原11项能力，主要入口按咨询、材料分析、沟通助手、文书起草、法规查询组织，技能中心为次级入口。版本对比移入文书区域；事件时间线、证据缺口与争议焦点归材料分析；协商准备与对方答复分析归沟通助手。不同分析依然按需触发，不自动执行全部技能。

减少重复录入采用显式“沿用上次材料”：当前页面内存中保留同身份、用户、案件与生命周期的原始文字或可验证附件，点击后才填入；已有内容须确认替换。不带模型结论、关注点、对方角色或密钥，不自动生成或发送。文书只填事情经过，超过4000字拒绝而不截断。确认/取消、身份/案件/新咨询/显式清空及迟到响应都需维持隔离。

前端由Antigravity实现，根代理独立验证。本轮不添加后端接口、数据库迁移、模型或依赖，不更改现有法律分析规则。部署仍需从源码重新构建前端。Git恢复点`checkpoint/before-workspace-consolidation-20261027`（b8f4bae），设计提交2544fc2。尚未推送或部署服务器。

## 验收证据

相关后端目录/技能/额度/引用/模型接线合同测试：62 passed、1 warning（34.06秒），`.tmp/workspace-api-contracts.log`。后端源码未改，不以本轮合同测试宣称已重新运行全部后端或线上PostgreSQL。

根代理先在旧冻结构建运行新导航真实headless测试，因缺少“材料分析”分组入口失败，证据`.tmp/workspace-navigation-red.log`；随后新增25项材料沿用、确认取消、账号/案件/刷新隔离、小屏及11技能导航场景。

首个候选构建通过类型检查和构建，但页面专项测试为16 passed、4 failed（97.02秒）。四项失败分别为组内切换后沿用按钮未刷新、取消新咨询丢失共享副本、AI请求期间未禁用材料替换、已绑定案件附件无法完整沿用。证据`.tmp/workspace-browser-candidate.log`及可读副本`.tmp/workspace-browser-candidate-readable.log`。已交回Antigravity修复；不可把此候选版本当作验收通过版本。

首候选的既有功能回归为128 passed、3 warnings（493.16秒），证据`.tmp/workspace-existing-browser-candidate.log`。第二候选专项25项为22 passed、3 failed（106.08秒）：剩余为三份材料传入双版本工具静默丢弃、单份替换留下旧后版、超共享上限未捕获最新内容却保留更早副本。原四项失败已在第二候选通过，但仍不能作为最终版本。证据`.tmp/workspace-browser-candidate2.log`。

## 最终验收（2026-10-28，本地）

- 根代理独立执行最终源码的类型检查与冻结构建，退出码0；`.tmp/workspace-build-final.log`。
- 全部前端Node测试519 passed、0 failed、0 skipped；`.tmp/workspace-node-final.log`。
- 12个文件的真实无头浏览器回归153 passed、3 warnings（633.88秒），包含本轮25项专项及既有128项；`.tmp/workspace-browser-final.log`。AI接口采用隔离fake服务/受控响应，不是付费模型质量或线上验证。
- 测试前后源码、前端测试与冻结构建哈希一致；`.tmp/workspace-consolidation-verification-manifest.json`，汇总`.tmp/workspace-final-checks.json`。
- 提交扫描把新测试中的虚构密钥样例误报为密钥，已将该固定测试字符串换为普通占位文字，重新运行全部519项Node测试通过，staged密钥扫描0发现。浏览器验收时哈希另存`.tmp/workspace-consolidation-browser-manifest.json`；逐文件比较确认后续仅该测试占位文字变化，生产源码及冻结构建完全未变。最终清单已据此更新。
- 本地8000预览返回HTTP200，六个入口、11张技能卡与显式沿用实际验证通过，无页面异常，无真实模型调用。截图`.tmp/workspace-consolidation-local-preview/skills-center.png`及`communication-reused.png`；324/390/1440宽度专项截图`.tmp/workspace-grouped-browser/`。
- 已修复两轮页面验收暴露的问题；多材料混合导入不能完整映射时整份拒绝，比较仅接受1–2份，单份替换清空旧后版，捕获最新材料失败不会继续提供更早副本。异步附件沿用检查作用域与输入代次，纯文本不等网络。
- 原始文字/确认附件只保留当前内存；刷新后丢失是设计行为。文书仅代填事实经过，用户已手写的其他字段保留，仍须与新事实核对。任何沿用均不会自动调用模型。

## 本地预览、恢复与部署

本地预览地址`http://127.0.0.1:8000/?preview=grouped-workspaces-20261028`。启动脚本`.tmp/serve_workspace_consolidation_final_20261027.py`，冻结前端`.tmp/workspace-consolidation-web-final`。继续使用现有本地Qwen配置与原数据库/附件目录，不记录或提交凭据。预览不等同线上更新。

启动前使用SQLite backup API备份本地数据库至`.tmp/skills-crosscheck-backup-20261027/app-before-workspace-consolidation-preview-20261028.db`，`PRAGMA quick_check=ok`；未覆盖旧备份、未删除咨询或附件。

交给Zcode部署时从本提交源码重新构建前端，按原流程发布并验证六入口、技能卡跳转、材料沿用及DeepSeek/Qwen选择。此次无后端接口、模型配置、依赖或数据库迁移。现有服务器凭据继续由服务器环境管理；不要上传本地`.tmp`、凭据或数据文件。不以本地fake回归代替线上登录、生产数据库和真实模型验收。回退可使用前述checkpoint对照恢复前端代码，并按原发布流程重新构建；不重置或覆盖服务器数据库。
