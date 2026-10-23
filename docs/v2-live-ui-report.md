# Vue v2 真实界面接入报告

日期：2026-09-29。范围：真实 Vue 应用接入，不是设计预览。

## 交付状态

真实界面代码与默认入口已接好；类型检查、全部前端测试及生产构建通过。**真实浏览器交互、截图、真实邮箱与生产验证码尚未验收**，不能把单元测试/SSR 通过等同于完整产品验收。

本次没有提交、推送、部署、切换后端服务，没有读取 `.env`，没有添加依赖。保留他人未提交改动；没有修改既有 components/views/styles/api/composables/fixtures/package/vite、后端或既有测试。`frontend/dist` 仅由明确要求的 build 命令生成。

## 文件写集

### 入口与测试
- `frontend/src/main.ts`：默认懒加载 `live/App.vue`；只有 `?preview=1` 才懒加载 `PreviewApp`，`screen` 参数不再独立进入预览。入口加载失败显示安全提示。
- `frontend/tests/live.test.mjs`：21 项新增自动测试；另导出两个需要主会话提供浏览器 page 的真实浏览器用例（不计入已执行测试）。
- `docs/v2-live-ui-report.md`：本报告。

### 新建 live 文件（19 个）
| 文件（均位于 `frontend/src/live/`） | 职责 |
| --- | --- |
| `App.vue` | runtime 初始化、身份/额度、真实咨询、历史、附件、错误恢复、对话框及主布局 |
| `AuthDialog.vue`、`auth.ts` | 登录、注册、邮箱验证/重发、忘记/重置密码；密码及重置凭据仅短期内存使用 |
| `PrivacyDialog.vue` | 完整纯文本政策、版本、未预勾选同意；试用和新版政策实际提交 |
| `CaptchaField.vue`、`captcha.ts` | 已批准的阿里云 SDK 流程、disabled 零 SDK 请求、启用时失败关闭 |
| `AttachmentReview.vue`、`attachments.ts` | 上传后的逐页原文/警告、全文编辑确认、只读历史材料、删除及有限轮询 |
| `HistoryList.vue`、`history.ts` | 实际历史记录及失败后查看历史、保留草稿 |
| `ResponseDocument.vue` | 方案、追问、建议、话术、法条、限制和已绑定附件的纯文本展示 |
| `CaseDetails.vue` | 基于 `latestPlan` 的右栏摘要，不从演示事实推断金额/就业状态 |
| `HomeScenarios.vue` | 9 个轻量场景入口，仅填草稿，不写演示金额、不自动发送 |
| `LiveProgress.vue` | 展示 state 中的真实 StageEvent，不模拟进度 |
| `Modal.vue`、`modalStack.ts` | 移动抽屉与可访问对话框、Tab/Escape、背景 inert、嵌套及焦点恢复 |
| `presentation.ts` | 安全错误、真实 quota 标签、发送门槛与来源链接检查 |
| `regeneration.ts` | UI 资格/隐私检查，委托主会话共享 `session.regenerateLatest()` |
| `live.css` | 复用既有令牌的白底墨蓝方案书；中性正文、移动多行输入+独立工具条 |

## 真实接线说明

- 使用 `createConsultation()` 作为唯一咨询/身份/附件/历史状态来源；没有复制 fixtures 或创建假历史。
- runtime/隐私/账户初始化失败时保持不可发送状态，不降级授予 local 权限。
- 账户操作使用现有 client；登录后的 CSRF 刷新沿用原实现；邮箱验证后重新初始化真实身份，并先清空旧账户正文和历史，防止重载失败泄露旧记录。
- 密码规则为注册/重置 8–128 位，验证码 6 位；重发有 60 秒按钮冷却。服务端返回 accepted 时只说明“请求已受理”，不假称邮件已送达。
- 重置链接从 fragment 取出后立即从地址栏移除；凭据不进入文本、错误提示或持久化存储。
- 试用必须主动同意版本化政策后调用 `beginTrial`；显示返回 quota，不硬编码次数。local 不显示试用额度；试用附件/历史不可用。
- 注册同意、试用同意、账户新版政策同意均实际提交，不预勾选；政策版本变化会撤销当前勾选。
- 咨询只调用 `session.send()`，POST SSE 及 CSRF/安全校验均沿用 client。没有模拟进度或自动 POST 重试。发送、附件、历史与身份冲突操作受锁保护。
- 传输失败保留草稿；查看历史不会丢弃该草稿。再次发送前需主动确认“我已核对，继续编辑”，该操作本身不会发送。
- 历史查看/新建/删除均真实接线；删除显式确认，取消不调用删除；新建不删除旧记录。退出失败不会假报成功，现有 state 仍清空本页敏感内容。
- PDF/PNG/JPEG 最多 3 份；processing 有限轮询（每份最多 20 次，约 1.8 秒间隔），有手动刷新与卸载取消。review_required 展示逐页 blocks/警告并允许编辑全文，确认前禁止发送。bound 材料只读、不重新绑定。
- 最新方案来自 `latestPlan`，追问不会覆盖右栏判断；历史已回答追问为中性样式。话术/法条/用户文字均由 Vue 文本插值输出，不使用 HTML 注入。
- 重新生成已接入主会话新加入的共享 state 操作，调用独立同轮端点并替换原轮次；没有再次调用 consult 冒充重生成，没有追加用户消息。历史记录若无后端冻结快照，可由后端安全拒绝，UI 不假报成功。

## CAPTCHA 安全边界

仅使用原 `app/web/js/captcha.js` 已批准的来源：
`https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js`

- `enabled: false` 不加载 SDK。
- `enabled: true` 必须拿到 SDK success 回调的真实结果才可提交；结果单次消费，不编造值。
- 配置请求失败、SDK 加载失败、SDK 不回调就绪均阻止注册/领取试用并提供说明与重试入口。
- SDK 脚本加载及就绪等待各有 12 秒上限；卸载/过期回调不会恢复旧凭据。
- 没有新增第三方来源、字体、存储或绕过生产开关。
- **尚未通过真实生产验证码挑战；尤其 SDK popup 与页面 CSP、键盘焦点需由主会话实际浏览器复核。**

## 实际执行的验证

从 `frontend/` 执行（各步骤非零即停止）：

```text
npm run typecheck                 PASS
node --test tests/*.test.mjs      PASS：61 tests，0 failed，0 skipped
npm run build                     PASS：vue-tsc + Vite，输出 frontend/dist
```

新增 `live.test.mjs` 的 21 项测试包含入口隔离、禁止 fixtures/storage/HTML 注入、实际 quota、未确认附件门槛、安全错误、政策全文转义/未预勾选、附件编辑与只读状态、追问中性/法律纯文本、注册验证、忘记重置、验证码单次结果与失败/超时关闭、有限轮询、共享同轮重生成、初始化空态、嵌套模态、历史恢复保留草稿、无类型答复不误标方案及换账户隔离。

测试先行：先建立缺失实现的失败测试；后续共享重生成、模态栈、历史恢复、验证码就绪超时、答复误标、账户历史隔离也分别记录失败后再修复。

另执行生产产物静态依赖审计：入口和 live App 的静态 JS 依赖闭包不含 PreviewApp；HTML 不预加载 PreviewApp；该闭包不含已知预览操作文案或演示押金草稿。预览作为独立动态 chunk 保留。这是**静态产物检查**，不是浏览器 Network 实测。

## 提供但尚未执行的浏览器用例

`frontend/tests/live.test.mjs` 导出：

1. `runLocalLiveBrowserFlow(page, baseUrl)`
   - 调用者提供已连接的 Playwright-compatible page 和本地完整测试服务 URL。
   - 检查默认首屏未加载预览/验证码 SDK、选择场景不发请求。
   - 发送明确标记的合成测试咨询，等待真实 SSE 结果。
   - 检查新建保留历史、重新打开记录。
   - 切换 1440×900 / 390×844，检查移动抽屉 inert、Escape、焦点返回及横向溢出。
   - 检查取消删除不发 DELETE，确认后仅删除本用例新建的测试记录。
2. `runLiveAttachmentBrowserFlow(page, baseUrl, materialPath)`
   - 调用者提供不含真人隐私的测试材料。
   - 实际上传、等待 review_required、验证未确认禁止发送、编辑确认、真实移除。

这些入口不会由普通 `node --test` 自动运行，没有创建浏览器、新增依赖或注入 fixtures。

## 剩余缺口 / 主会话接续

1. **浏览器验证受阻**：尝试连接获准浏览器时，工具被权限审核拒绝（审核速率限制）。未改用其他自动化渠道绕过；本次没有浏览器截图、实际点击验收或像素级视觉通过证据。需主会话在获准浏览器执行上述入口及桌面/手机截图评审。
2. **真实邮箱、生产 CAPTCHA、账户 quota 生命周期**：本次验证了 UI/state 接线与测试桩行为，未实际收取验证/重置邮件或完成生产人机挑战。需使用受控测试账户、测试邮箱复核完整闭环；不得输出验证码、凭据或后台 body。
3. **后端服务与重生成语义验收**：按分工交由主会话切换服务入口、确认同源 CSP、执行真实咨询/重生成/配额/历史附件端到端测试。本次没有修改或重启后端，没有将 dist 覆盖到旧 app/web。
4. **端到端与视觉未验收，不等于功能不存在**：以上交互都有真实 API/state 接线，没有 toast 假成功；但未经真实浏览器与受控后端验证的部分仍应保持待验收状态。
