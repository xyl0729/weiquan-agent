# 2026-10-08 对话可靠性修复与重新验收

更新：2026-10-10；沿用原文件名作为稳定交接入口。

状态：本轮对话可靠性修复与本地非部署范围验收完成。最终pytest为1358通过（1304后端／集成、54浏览器），0失败／错误／跳过，4项弃用警告；前端Node为152通过，类型检查与构建通过。旧1181项通过早于用户发现的逻辑错误，不能代替本次证据；本地通过不等于真实模型或生产上线验收。

## 接续范围

- 已读取会话250、295的全部用户／助手正文，查看250中的六张用户截图，并核对原始JSONL中的最后写入、测试和委派操作。原始工具记录已解析定位，不声称逐字审阅所有重复工具输出。
- 保留现有分支、工作区、历史、附件和演示数据；不reset/stash、不提交／推送／创建分支／部署，不读取真实环境秘密。
- 前端由Google Antigravity实现，主代理负责后端、测试、集成和独立浏览器验收；不推翻白底墨蓝页面，不削弱隐私、恢复、附件与SSE约束。

## 实施修复

1. **分类边界**：模拟分类和共享路由统一主题信号；用户原句“租房子甲醛味道太重了”进入一般租赁指导，不再询问押金。领域词、简单咨询套话和明确否认不能仅凭高置信候选强行进入正式流程；保留真正同义表达的正例，不一律拒绝零关键词。
2. **确认事实**：共享提取／续问入口区分陈述、疑问、假设和不确定信息。“押金总额是2000元?”不确认金额，“押金2000元，能退吗？”保留明确陈述。金额按局部标签／待填槽位归属，不把打车费用、扣款和押金总额互相覆盖。
3. **事实撤回与规则默认值**：假设追问不能撤回已有证据；明确表示记不清可以撤回可选事实。规则内部默认值与确认事实分离，不能把未提及或撤回的照片重新存成已确认的无照片。
4. **换题隔离**：按真实主题边界截取模型上下文、成文摘要和事实，包含没有coverage标签的后续追问；旧历史保留，但不能污染新咨询。收集阶段遇到其他正式纠纷也使用分案提示。
5. **输入法与键盘**：真实Vue浏览器先复现compositionend先于Enter导致的两个误发送；Antigravity增加200ms确认键保护和失焦／卸载清理。主代理独立复验两种IME事件顺序与两个输入位置，7项真实Vue键盘回归纳入最终54项浏览器测试。Enter发送、Shift+Enter换行、Ctrl／Meta兼容和长按保护不变。
6. **前端当前主题**：Antigravity已增加活动主题边界和追问继承，顶部与资料栏不再从旧方案回填主题；连续紧急追问保留安全优先。手机试用资料抽屉显示本轮临时事实，仍禁上传和历史保存。主代理已审查实际补丁，152项Node测试、类型检查／构建与真实页面复验通过。

## 阶段证据

- 原矩阵及原句：111项中33失败／78通过；原始针对性修复后234通过，日志分别为`.tmp/v2-logic-resume-red-20261008.log`、`.tmp/v2-logic-repair-green.log`。
- 主题／撤回边界先6失败；默认值另有失败断言。修复后277项通过，`.tmp/v2-context-repair-regression.log`；无coverage追问后的再次换题先失败后100项通过，`.tmp/v2-topic-chain-green.log`。
- 金额角色及领域套话先9失败／20通过，修复后250项通过，`.tmp/v2-money-role-green.log`；共享模型事实边界另有23项通过，`.tmp/v2-fact-boundary-tests.log`。
- 扩大后端回归1250通过、2项因子进程PATH缺Bash跳过、25项集成测试未运行，`.tmp/v2-backend-complete-regression.log`。这不是最终全量结论；联合PostgreSQL运行器会为子进程配置Git Bash。
- 输入法真实页面红例5通过／2失败，`.tmp/v2-keyboard-browser-red.log`；当时阶段Node146通过与构建通过，`.tmp/v2-frontend-final-tests.log`、`.tmp/v2-frontend-final-build.log`，不是最终152项计数。
- 同义正式换题及指代旧主题反例通过289项针对性回归，`.tmp/v2-semantic-switch-regression.log`。
- 2026-10-09恢复后重新运行同一后端组合，289项通过，`.tmp/v2-resume-backend-regression-20261009.log`；依赖一致性、编译、法条引用均通过，召回仍为91／92，未将历史审计冒充今天的新安全扫描。
- 首次完整PostgreSQL／pytest运行1355通过、3失败，`.tmp/v2-final-all-postgres-e2e.log`；两项为资料抽屉旧标题精确匹配，已改为唯一二级标题检查，不放松布局／权限断言；另一项为手机试用事实被隐藏。随后结合截图补主题／紧急标签断言，6项真实失败见`.tmp/v2-ui-context-drawer-red.log`。前端实际落地后，9项针对性浏览器回归通过，`.tmp/v2-ui-context-drawer-green-20261009.log`。
- 2026-10-10首次全量运行1304通过、54项浏览器setup错误，`.tmp/v2-all-postgres-e2e-final-20261010.log`：Playwright Chromium缓存缺失且无系统Chrome回退，不是业务断言失败。执行`python -m playwright install chromium`恢复匹配浏览器，日志`.tmp/v2-restore-test-chromium-20261010.log`；未放宽断言，随后重跑整个套件得到下列最终结果。

## 2026-10-10最终证据

| 检查 | 实际结果 | 证据 |
|---|---|---|
| 完整pytest | 1358通过，0失败／错误／跳过，249.37秒；其中1304后端／集成、54浏览器 | `.tmp/v2-all-postgres-e2e-verified-20261010.log`、`.tmp/v2-verified-pytest-20261010.xml` |
| 数据库与脚本 | 隔离PostgreSQL16.15、SQLite和Bash相关检查纳入上述全量；临时PostgreSQL正常停止 | 同上，运行器退出码0 |
| 前端Node | 152通过，0失败／跳过 | `.tmp/v2-final-node-20261010.log` |
| 类型与构建 | `vue-tsc --noEmit && vite build`退出码0 | `.tmp/v2-final-build-20261010.log` |
| 依赖／编译／法条 | `pip check`无依赖冲突、compileall通过、引用校验通过、Recall@5=0.989（91/92） | `.tmp/v2-final-integrity-utf8-20261010.log` |
| 本地预览 | `/live`、`/ready`、Vue首页及入口静态资源均200；内置浏览器首页加载、控制台无记录 | `.tmp/v2-preview-health-20261010.json`、`.tmp/v2-demo-final-20261010.log` |

JUnit独立计数与pytest终端结果一致。4项警告是Starlette/httpx TestClient、websockets legacy、Uvicorn WebSocketServerProtocol及测试客户端逐请求cookies的弃用提示；没有隐藏为无警告，也不为此改动无关依赖。

### 可复现命令

在仓库根目录及已有受控测试依赖中执行；不读取真实环境文件，不配置生产数据库。Node测试从frontend目录运行：

```powershell
cd 'D:\agent development\weiquan-agent'
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe scripts\verify_local_postgres.py --disable-socket --allow-hosts=127.0.0.1,localhost,::1 --junitxml=.tmp/v2-verified-pytest-20261010.xml
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m compileall -q app tests migrations scripts
.\.venv\Scripts\python.exe scripts\verify_refs.py
.\.venv\Scripts\python.exe scripts\check_recall.py
Push-Location frontend
node --test --test-concurrency=1 tests/*.test.mjs
npm run build
Pop-Location
git diff --check
```

`PYTHONUTF8`只设置在测试终端进程，避免中文子进程日志受GBK编码影响；不修改系统环境。全量浏览器使用Playwright1.62.0匹配的Chrome for Testing151.0.7922.34（revision1234）。缺浏览器时单独运行`.\.venv\Scripts\python.exe -m playwright install chromium`，不能将浏览器setup失败改成跳过。

### 页面检查与保留数据的预览

已亲自查看本次全量生成的1440×900、390×844和324×700页面，保留白底墨蓝与紧凑输入；长文可滚动，所检查视图无横向溢出。重点证据：

- `.tmp/v2-final-ui/home-{1440,390,324}.png`与`plan-top-{1440,390,324}.png`：首页和方案三尺寸。
- `.tmp/v2-logic-ui/topic-switch-response-{1440,390,324}.png`、`topic-switch-facts-390.png`、`topic-switch-restored-324.png`：当前主题及恢复后保持一般房屋租赁，当前资料不回填旧押金2000／扣款500。
- `.tmp/v2-logic-ui/question-not-fact-{1440,324}.png`：疑问金额不进入确认事实。
- `.tmp/v2-final-ui/emergency-followup-facts-1440.png`、`emergency-324.png`、`guidance-1440.png`、`facts-bottom-324.png`：紧急追问标签、一般指导及窄屏资料。
- `.tmp/v2-live-verified/attachment-review.png`、`account-verification-390.png`：附件核对与账号验证页面；手机试用的临时事实可读、不可上传及刷新清空另有浏览器断言。

这些是已查看视图的证据，不替用户表示审美认可，也不代表所有页面／设备均经人工检查。

本地入口为**http://127.0.0.1:8000/**，使用`scripts/serve_v2_demo.py`，明确忽略环境文件并固定`local + fake`，不调用真实模型。重启前通过SQLite backup API创建一致性备份`.tmp/v2-ui-demo/app-before-final-20261010.db`，原演示库与附件保留；只结束已核实属于该项目的旧预览进程。重启后只查看首页，未发送新咨询或打开用户历史。该备份属于本地私有运行数据，不进源码清单或发布包。进程退出／电脑重启后需按[本地演示说明](v2-local-demo.md)启动，不是已安装的常驻服务。

### 源码与构建指纹

最终受控源码清单`.tmp/v2-final-source-manifest.json`覆盖当前已跟踪和未跟踪的508份源码、测试、文档资产；构建清单`.tmp/v2-final-build-manifest.json`记录`frontend/dist`的10份产物。已用独立Python实现逐文件重算SHA256，全部一致；文档收尾后刷新清单并再次核对。以清单中的捕获时间、文件数和SHA256核对实际字节，不以旧HEAD代表当前工作区，不把整份`.tmp`或演示数据库交付给服务器。

源码白名单排除`.env.example`（本次未读取／未哈希，待用户安全审核）、`.tmp/.gitkeep`、`_verify_live.py`以及运行缓存、依赖目录、构建目录、真实数据库、日志和用户附件；仓库内合成测试附件与产品截图是源码资产，不是用户上传数据。清单不是Git提交、镜像签名或部署授权。

## 最终门禁

- [x] 前端Node全测、类型检查与Vite构建。
- [x] 真实Vue键盘／问句金额／多轮换题／历史恢复。
- [x] 完整pytest，含隔离PostgreSQL、SQLite及全部浏览器流程。
- [x] 查看1440×900、390×844、324×700真实页面截图。
- [x] 引用、召回、依赖一致性、编译与差异检查。
- [x] 更新受控源码／构建指纹，重启保留数据的本地fake预览。

## 不冒充已验证的范围

确定性过滤是防护层而非完整自然语言理解器；复杂反问、省略、歧义、中文数词和跨段引用仍可能需要澄清，不能承诺任意输入百分之百正确。气味不等于已检测超标，也不作医疗诊断。

浏览器验证使用真实Vue与隔离HTTP/SSE，但IME是DOM合成顺序测试，不等于已验证Windows物理输入法或手机软键盘。真实DeepSeek三场景记录来自2026-10-02，本次未重复付费调用，不作为新补丁的真实模型验收。

没有连接服务器或部署。Docker实际镜像构建／扫描、Linux权限、生产备份恢复、域名／HTTPS／SSE代理及生产邮件／CAPTCHA／OSS仍需获授权的目标环境验收。交给下一位模型前阅读[部署交接](v2-deployment-handoff.md)；旧Git HEAD不含当前全部未提交成果。
