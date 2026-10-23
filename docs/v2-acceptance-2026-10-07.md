# 2026-10-07 非部署交付验收记录

**历史快照，不再作为当前验收结论。** 本文件记录2026-10-07当时的实测，先于用户发现的甲醛误路由、疑问事实和输入法问题；当前状态以 [2026-10-08重新验收](v2-acceptance-2026-10-08.md) 为准。下文保留原始记录，服务器部署仍不在本会话范围。

## 分工与验收边界

- 前端实现只交给Google Antigravity；主代理负责后端、数据库、测试、验收与文档。用户后续允许主代理自己的子代理协助非前端任务，主代理负责最终集成核验。
- 在现有`feat/v2-vue-frontend`工作区继续，不reset/stash、不擅自提交/推送、不部署。
- 基线`.tmp/v2-rework-2-clean/`：白底墨蓝、首页输入优先且居中、桌面历史/对话/资料三栏、手机紧凑输入与抽屉；不做另一套设计。
- 截图必须来自真实Vue构建+HTTP接口，不拿预览fixture或弹窗遮挡图作为通过证据。

## 已完成且有实测的非前端工作

| 项目 | 实测结果/证据 |
|---|---|
| 后端全量（含真实Postgres） | **1137 passed，0 skipped，2弃用警告**，90.03s；`.tmp/v2-backend-final-1137.log` |
| 真实数据库迁移/并发/配额/保留/重新生成 | 独立PostgreSQL16.15，包含0006带数据升0007、重复升级、metadata一致性 |
| 法条引用校验 | `scripts/verify_refs.py`通过；当前seed共97条 |
| 检索召回 | `Recall@5=0.989 (91/92)`，既有门槛通过；不写成100% |
| Python依赖一致性 | `pip check`通过 |
| Python依赖安全 | `pip-audit`最终未发现已知漏洞；`.tmp/v2-pip-audit-final.json` |
| 真实DeepSeek合成冒烟 | 2026-10-02三场景成功且无降级；押金/加班/甲醛分别7/10/2条引用一致；`.tmp/v2-smoke/run-t12ovx57/summary.json`。本日未再付费重跑 |

### 本次修复明细

1. SQLite审计同时间随机UUID导致乱序：保留`created_at`主序，使用`rowid`稳定同时间顺序。回归覆盖反向UUID、重开数据库、分组和owner隔离。
2. PostgreSQL真实运行发现缺少`list_audit_records`，原17失败。补齐owner隔离审计读取；新增`event_sequence BIGINT identity`及迁移`20261007_0007`。既有记录保留并获得序号；不能追溯恢复老记录同时间的真实插入顺序，不作相反承诺。
3. 事实金额`:g`默认6位有效数会舍入：改为Decimal原精度展示；极端值有有界格式，拒绝错误类型/非有限数/溢出。每轮更正保留独立快照。
4. 老历史缺`case_facts`时，紧急/一般指导曾继承session旧事实：修复展示投影隔离，不删除后台用于继续咨询的旧事实。新增正式→紧急→历史重载及owner、已删除/过期记录回归。
5. Playwright字符串求值被生产CSP拦截：改自动重试CSS断言，不放宽CSP或输入框尺寸要求。
6. 依赖安全审计发现3个包15条已知公告：pypdf6.15.0→6.19.0、urllib3 2.7.0→2.8.0、multidict6.7.1→6.9.1。在原主版本内提高最小修复版本并增加requirements安全下限回归；重新完整后端与审计通过。没有升级应用框架。

## 前端与完整链路：独立实测

- 最终资料排版补丁后，主代理重新执行**133项Node测试，0失败/0跳过**，typecheck+Vite构建通过；日志`.tmp/v2-frontend-final-tests.log`、`.tmp/v2-frontend-final-build.log`。
- **1181 passed、0 skipped、4依赖弃用警告，203.97秒**：最终源码的真实独立PostgreSQL+所有44项浏览器测试，日志`.tmp/v2-full-final-1181.log`。包含新增连续紧急追问、历史重载和手机抽屉底部可达性断言。
- Vue实际HTTP/SSE覆盖1440×900、390×844、324×700：首页、9种场景填入但不自动发送/覆盖草稿、两轮咨询、方案、证据键盘勾选、沟通复制、法条展开、资料与历史恢复、删除确认/Escape/焦点恢复。
- 账户与材料：注册/验证/登录/重置/退出清草稿，试用无历史/禁上传，材料确认/绑定/移除，整批超过3份或任一无效时0上传请求。邮件和材料提取是隔离测试实现，不冒充生产外部服务。
- 失败与恢复：首页运行配置失败仅一条alert、可重连且草稿保留；未知发送结果须核对历史后解锁、失败核对不解锁；降级可同轮重生成，不增加用户消息。
- 字数使用服务端runtime上限和Unicode code point：100字上限下101个辅助平面汉字完整保留且禁发，100字可发。
- 每轮“生成说明”实际展开测试通过：fake明确未调用真模型；真实provider仅有成功用量才能称本轮有模型参与，不能据此声称整份答复来自模型。

### 视觉审查与已修回归

主代理逐张看过实际构建截图，而不只读DOM或代理结论。保持旧版白底墨蓝、正文优先，不做渐变海报、大面积装饰卡片或虚假数据。

1. 恢复首页居中/留白、独立滚动`#thread`、试用入口、资料按钮名称，以及ResponseDocument busy/answered/事件接线。
2. 修复不可见error/notice接线，保留所有恢复与隐私边界；手机两行标题不再只剩一个字。
3. 紧急页将安全措施前置，按真实risk flag选择120/110，无对应flag不猜号码；证据/沟通等次要材料默认收起。
4. 案件资料面板恢复20px左右留白、标签值两列、细分隔、可滚动长内容。手机仅保留Modal标题。主代理新增CSS/几何断言及试用禁上传断言，**先4项失败，再4项通过**；日志`.tmp/v2-details-layout-red.log`和`v2-details-layout-green.log`。
5. 图片`.tmp/v2-final-ui/`包含首页、正式方案上中下段、时效/指导/紧急/进度/降级、资料/删除/模型说明；账户与附件在`.tmp/v2-live-verified/`。图片均来自合成案例真实Vue+HTTP，不用设计fixture冒充。

### 最后发现并修复的上下文边界

非前端子代理静态复审发现：旧历史缺`case_facts`时，紧急指导后的`followup_answer`没有coverage，曾按正式案件恢复金额。主代理进一步补浏览器第三轮回归，确认当前资料侧栏也会回填旧主题/判定/地区。两端已按不重叠文件修复：历史投影沿明确指导上下文延续，正式响应终止该上下文；前端按实际turn历史决定当前指导/正式状态，不凭status或空事实猜测。保留明确事实快照、当前null期限和历史方案跳转。后端新增4项回归、主代理30项定向通过（`.tmp/v2-legacy-guidance-main-green.log`）；前端新增9项并经主代理重跑。`.tmp/v2-emergency-followup-red.log`保留2项浏览器失败证据，最终1181全量已通过含第三轮紧急追问及重载验证。

## 依赖审计与运行

- `source-map-js`定向锁到1.2.2；主代理`npm ci`并使用官方registry单次审计**0已知漏洞**，`.tmp/v2-npm-audit-lock-fixed.json`。镜像audit endpoint404不是通过证据。
- `lucide-vue-next@1.0.0`有弃用提示但没有本次审计已知漏洞，未为消除提示迁移整套图标依赖。
- 本地保留数据fake演示已启动：`http://127.0.0.1:8000/`；`/live`、`/ready`、`/`均HTTP200，内置浏览器读到新版首页且console无error。最终补丁已校验进程身份后仅重启本次自有演示服务，保留原演示数据库，三项HTTP再次200。
- 不提交/推送/部署，不删除演示库；所有测试都使用隔离合成数据。新源码尚未提交，交接不能只取旧HEAD。

## 可重复的独立Postgres验收（不是部署）

使用EDB官方PostgreSQL16 Windows x64便携运行时，本次版本16.15，放到`.tmp/pg-verification/pgsql`。不安装Windows服务，不修改系统PATH：

```powershell
.venv\Scripts\python.exe scripts/verify_local_postgres.py
# 后端全量，不含浏览器：
.venv\Scripts\python.exe scripts/verify_local_postgres.py --ignore=tests/e2e
# 前端构建后，全量（仅允许loopback，含浏览器）：
.venv\Scripts\python.exe scripts/verify_local_postgres.py --disable-socket --allow-hosts=127.0.0.1,localhost,::1
```

每次新建唯一cluster/测试库，只监听127.0.0.1:15432，随机密码，初始化密码文件删除；finally停止自己的测试实例。端口必须空闲。不重用演示库/生产库。脱敏日志`.tmp/v2-postgres-verification.log`下次会覆盖，发布证据应另存。cluster只含合成测试数据，`.tmp`不得发布。首次管道等待问题已改为pg_ctl输出文件，避免Windows子进程继承管道导致等待。

## 留给部署/设备环境的必要验收

本机无Docker，**未**执行Docker镜像实际构建/扫描、Linux挂载权限、目标服务器数据库备份恢复、域名/HTTPS/SSE代理；外部邮件/CAPTCHA/OSS以及真实手机软键盘也未完整实测。这些必须由部署方按`docs/v2-deployment-handoff.md`在获授权环境验证，不算本地测试通过，也不是本会话已上线。

## 交付定位与源版本

- 本地预览：http://127.0.0.1:8000/ （fake；关机/进程退出后按`v2-local-demo.md`重启）。
- 用户可直接查看的图片：`.tmp/v2-delivery-previews/desktop-overview.png`与`mobile-overview.png`。后者只是3张原始手机截图的并排拼图，不是另一套设计。
- 最终源码清单与SHA256：`.tmp/v2-final-source-manifest.json`，包含未跟踪源码，不含运行数据/秘密；构建输出指纹另存`.tmp/v2-final-build-manifest.json`。这是本地快照核对，不是已提交发布版本。
- 已核对交接文档链接与代码块、`git diff --check`、`compileall`、`pip check`及法条引用/召回；没有执行commit/push/服务器部署。
- 4项警告来自Starlette/httpx测试客户端、websockets旧API及每请求cookie用法弃用；不是测试跳过，不为消除警告强行升级应用框架。

本轮没有已知未修的本地验收阻断。用户仍可对审美作最终反馈；不能将“测试范围通过”扩展为任何输入都绝无错误，也不能替代下述目标环境验收。
