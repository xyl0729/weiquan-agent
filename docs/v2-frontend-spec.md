# 维权咨询助手 v2 前端规范（阶段 3a：设计稿）

本文件是交给前端实现方的完整任务说明。实现方看不到之前的讨论，所有约束以本文件为准。

## 1. 产品与目标

- 产品：维权咨询助手。普通人（租客、网购消费者、劳动者）描述纠纷，系统先追问关键事实，再给出基于**已核验法条 + 本地规则**的维权方案：初步判断、要保全的证据、处理步骤、时效、可直接发送的协商话术、法条原文。
- 用途：大学《人机交互与设计心理学》课程期末展示。评分关注：可解释性、可控性、用户信任、错误反馈、隐私、视觉层级。
- 风格：**专业、可信、克制**。参考 Ant Design 5 / Arco 的令牌体系，IBM Carbon 的信息密集布局，通义法睿等法律 AI 的版式。不是营销页，不要大渐变、玻璃拟态、插画或花哨动效。
- 本阶段（3a）只做**设计稿**：用假数据渲染 3 个关键页面，给产品负责人确认视觉。不接真实接口，不改后端，不碰 `app/web/`。

## 2. 技术栈与目录（已搭好，勿改版本）

- Vue 3.5 + Vite 8 + TypeScript 6 + vue-tsc，`<script setup lang="ts">`。图标只用 `lucide-vue-next`（SVG）。不引入任何其他依赖（组件库、CSS 框架、路由、状态库、字体包都不要）。
- 已有文件（可以读，除标注外不要改）：
  - `frontend/package.json`、`vite.config.ts`、`tsconfig.json`、`index.html`、`src/env.d.ts`
  - `src/main.ts`：挂载 `src/preview/PreviewApp.vue`（**需要你创建**）
  - `src/styles/tokens.css`：设计令牌（可以微调色值，但组件只能引用变量，不得硬编码色值）
  - `src/styles/base.css`：全局重置
  - `src/api/types.ts`：接口类型，与后端一致，**不要改**
  - `src/preview/fixtures/*.json` + `index.ts`：假数据，**不要改**
- 你要新建的目录：`src/components/`（通用与业务组件）、`src/views/`（页面）、`src/preview/`（预览外壳）。
- 命令（在 `frontend/` 下）：`npm run dev`（http://localhost:5173/static/）、`npm run typecheck`、`npm run build`（产物到 `frontend/dist`）。

## 3. 硬性约束（安全 / 合规，违反即不通过）

1. 生产环境 CSP 是 `script-src 'self'; style-src 'self'`：
   - 不写内联 `<script>`；不用 `v-html`、`innerHTML`、`eval`、`new Function`。
   - **不用 `:style` 绑定和 `style="..."` 属性**，动态样式一律用 class 切换或 `data-*` 属性 + CSS 选择器。
   - SFC 里的 `<style scoped>` 可以用（构建后会抽成 CSS 文件）。
2. 不用 `localStorage`；本阶段也不用 `sessionStorage`。
3. 不加载任何外部资源（字体、CDN、图片）。只用系统字体栈（已在令牌里）。
4. **不用 emoji**，任何图标都用 lucide SVG 或自绘 SVG 组件。
5. 界面上不得出现内部字段：`usage`、provider、model、token、request_id、audit_id、rule_ids、verdict.code、playbook_id、confidence 数值，以及“Provider”“请求 ID”“Token 用量”“正式规则覆盖”“未核验领域指导”“覆盖边界”这些字样。
6. 法条原文、话术正文等后端给的文字一律按纯文本插值（`{{ }}`），换行用 CSS `white-space: pre-line` 呈现，不自行拼接 HTML。
7. 外链（`citation.source_url`）用 `target="_blank" rel="noopener noreferrer"`。

## 4. 设计规范

### 4.1 令牌

见 `src/styles/tokens.css`：墨蓝主色 `--ink-700 #1d3d63`；朱砂 `--cinnabar-600` 只用于品牌印章小标和极少量强调；三种咨询状态色（需补充事实 = 琥珀，方案已就绪 = 绿，建议找专业人士 = 红）；8px 栅格；字号 12/13/14/16/18/20/24/32；圆角 6/10/14；3 级阴影；动效 150/250ms；焦点环 `--focus-ring`。

### 4.2 版式原则

- 正文 14px，方案正文 15–16px，行高 1.6–1.75；阅读区最大宽 760px。
- 层级靠字重、字号和留白，不靠彩色大色块。卡片用白底 + 1px `--color-border` + `--shadow-1`，重点卡片可加 3px 左侧状态色条。
- 法条原文用 `--font-serif`（宋体类），与界面文字区分，暗示“原文”。
- 数字（金额、日期、剩余天数）用等宽数字（已全局开启 tabular-nums）。
- 状态一律“图标 + 文字”，不能只靠颜色区分。

### 4.3 无障碍

- 对比度 WCAG AA；可点击目标在手机端 ≥ 44×44px。
- 所有纯图标按钮有 `aria-label`；可折叠区域用 `<details>/<summary>` 或 `aria-expanded`；清单用语义化 `<ol>/<ul>`。
- 键盘可达，焦点可见（`:focus-visible`）；`prefers-reduced-motion` 下关闭动效（令牌已处理时长）。

### 4.4 图标映射（lucide）

| 用途 | 图标 |
|---|---|
| 品牌 | 自绘 SVG：墨蓝圆角方块 + 白色“维”字形线条或天平抽象，右下朱砂小印 |
| 新咨询 | `SquarePen` |
| 历史记录 | `History` / `PanelLeft` |
| 发送 | `ArrowUp` 或 `Send` |
| 上传材料 | `Paperclip` |
| 需补充事实 | `CircleHelp` |
| 方案已就绪 | `CircleCheck` |
| 建议找专业人士 / 紧急 | `TriangleAlert` / `Siren` |
| 证据 | `FileCheck2` / `FolderLock` |
| 步骤 | `ListOrdered` |
| 时效 | `CalendarClock` / `Hourglass` |
| 法条 | `Scale` / `BookOpen` |
| 话术 | `MessageSquareText`，复制 `Copy` / `Check` |
| 外链 | `ExternalLink` |
| 降级 | `CloudOff`，重新生成 `RefreshCw` |
| 隐私 | `ShieldCheck` / `Lock` |
| 场景卡片 | 押金 `KeyRound`/`House`、网购退货 `PackageX`、加班费 `BriefcaseBusiness`、预付卡 `CreditCard`、培训退费 `GraduationCap`、自动续费 `Repeat`、假冒商品 `BadgeAlert`、装修违约 `Hammer`、小额诉讼 `Gavel` |

## 5. 本阶段交付：3 个关键页面

预览外壳 `src/preview/PreviewApp.vue`：页面顶部一条很细的“设计稿预览”切换条（可放在右下角浮层，不影响主画面截图），能切换以下画面；同时支持 URL 参数直达，便于截图：`?screen=home`、`?screen=case`、`?screen=case&variant=degraded`、`?screen=case&variant=overtime`、`?screen=case&variant=guidance`、`?screen=case&variant=emergency`、`?screen=case&variant=progress`。用 `URLSearchParams` 读取即可，不要引入路由。

### 5.1 首页 `HomeView`（桌面 1440 与手机 390）

- 顶栏 `AppHeader`（高 60px）：左侧历史按钮 + 品牌标志 + “维权咨询助手”；右侧额度胶囊（“试用剩余 3 次”）、服务状态点（“服务正常”）、账号按钮（“登录 / 注册”）。
- 左侧 `HistoryDrawer`：桌面常驻 264px（可收起），手机为抽屉。顶部“新咨询”主按钮；列表项显示标题、状态小标（图标 + 文字）、更新时间；底部小字“在线记录最多保留 30 天”。假数据自己在组件里写 3–4 条即可（例如“房东扣押金不退”“网购退货被拒”“公司拖欠加班费”）。
- 主区居中：
  - 主标题“先把事情说清楚”，副标题一句说明（例如“描述你遇到的纠纷，我会先核对关键事实，再按已核验的法条给出处理方案”）。
  - 大输入框 `Composer`：多行文本、占位提示、字数计数（x/3000）、附件按钮、发送按钮；输入框下方一行隐私提示 + “隐私政策”链接。
  - 场景卡片网格（桌面 3 列、手机 1–2 列）：每张卡片 = 图标 + 场景名 + 一句示例，点击把示例填入输入框。至少 6 张（押金、网购退货、加班费、预付卡、培训退费、自动续费）。
  - 信任说明条（3 项并排，手机竖排）：“法条来自国家法律法规数据库”“结论由规则判断，AI 只负责说清楚”“记录保留 30 天，可随时删除”。
  - 试用提示条：“匿名试用 5 次，登录后每天 10 次”，带登录 / 注册按钮。

### 5.2 方案页 `CaseView`（桌面 1440）

三栏：左历史（同首页）、中间对话流、右侧“案件资料”栏 340px。

- 顶部案件条：案件编号（小号灰字）、标题“房东扣押金不退”、状态徽标、领域标签（`coverage.topic_label`）。
- 对话流 `depositThread`（3 轮）：
  - 用户消息 `UserMessage`：右对齐，浅墨蓝底气泡。
  - 第 1 轮 `fact_collection`：助手答复正文（`reply.text`）+ `QuestionPrompt`（`questions[0]`，醒目的追问卡片，带“需要补充”标记和快速回答输入提示）+ 建议动作（`reply.suggested_actions`）。
  - 第 2 轮 `initial_plan`（重点，决定设计质量）：一个完整的**方案卡片组**，顺序：
    1. `VerdictCard`：状态徽标（方案已就绪）、`verdict.label`（作为大标题）、`verdict.key_point`、`plan.summary`（多段）。
    2. `TimeLimitCard`：`plan.time_limit` 为 null 时显示“暂无可计算的法定期限”的弱提示（押金案就是这样）；有值时见 5.2 变体。
    3. `EvidenceChecklist`：“现在保全这些证据”，可勾选（纯本地状态），显示“已准备 2/5”进度。
    4. `ActionSteps`：“建议按这个顺序处理”，竖向步骤条，序号圆点 + 连接线。
    5. `LetterCard`：“沟通与发送指南”，上半部分为发送对象、建议渠道、发送时机、沟通目标（定义列表 2 列），中间是“可直接发送的正文”（`communication_guide.message`，浅灰底、衬线或等宽不限、pre-line）+ “复制正文”按钮（点击后图标变 Check、文字变“已复制”，2 秒恢复；预览里用 `navigator.clipboard.writeText`，失败时提示“复制失败，请手动选择文字”），下半部分“发送后保留”“未解决时升级”两个小清单；`required_before_send` 非空时在正文上方显示黄色提示。
    6. `CitationList`：“本案法律依据”，每条可展开，折叠态显示“法名 + 条号”，展开显示衬线体原文、生效日期、“查看权威来源”外链。`basis_scope === "general"` 的条目分组到“该类纠纷的一般法律依据”并显示 `applicability_notice`。
    7. `LimitationsNote`：“需要留意”，弱化灰色小字清单（`plan.limitations`）。
  - 第 3 轮 `followup_answer`：普通助手答复（`reply.text` + `suggested_actions`，`citation_refs` 渲染成可点击的法条小标签，点击滚动 / 展开到对应 `CitationList` 条目）。
  - 底部固定 `Composer`（紧凑版，字数 x/4000）。
- 右栏 `CaseSummaryPanel`“案件资料”：案件摘要（领域、当前结论、状态）、关键事实（从 `plan.communication_guide.message` 或假数据里写 4 项：押金总额 2000 元、拟扣金额 2000 元、合同是否约定该扣减：否、辖区：全国性规则）、时效（有则显示倒计时）、材料（空态：“还没有上传材料”）。
- 答复卡片头部统一为：品牌小标 + “维权助手” + 本轮类型标签（补充事实 / 初步方案 / 方案更新 / 追问回答 / 一般指导 / 紧急提示）。

**变体（同一页面，替换中间一轮或追加一轮）：**

- `variant=degraded`：用 `fixtures.degradedPlan` 替换第 2 轮。方案卡片组上方显示 `DegradedBanner`：`CloudOff` 图标 +“AI 暂时繁忙，以下内容由规则直接整理”+ 说明“结论和法条不受影响，文字可能较生硬”+“重新生成”按钮（本阶段点击只弹 toast）。
- `variant=overtime`：线程改为 `fixtures.overtimePlan`（单轮），重点展示 `TimeLimitCard` 有值：标签“劳动争议仲裁申请时效”、截止日 2027-03-15、剩余 167 天（大号数字）、起算日、进度条（已过去 / 剩余，用 class 分段或 `<meter>`/`<progress>` 实现，**不能用 :style 宽度**；可以用 10 格或 20 格离散刻度 + data 属性）、`legal_ref` 显示为法条小标签、`reminder` 小字。`status` 为 `due_today`/`expired` 时要有对应的警示样式（写好 CSS 即可）。
- `variant=guidance`：`fixtures.unverifiedGuidance`，`coverage.mode = unverified_guidance`：卡片顶部信息条“这类纠纷还没有进入已核验的正式方案，以下为一般性处理思路”（info 色），内容用 `guidance.direct_answer / evidence_now / actions / communication_guide / limitations` 复用同一套组件。
- `variant=emergency`：`fixtures.emergencyGuidance`：卡片顶部红色警示区“先确保人身安全”，优先显示 `guidance.actions`，并给出“拨打 110”这样的显眼行动项（`tel:110` 链接）；其余内容弱化。
- `variant=progress`：最后一轮是进行中的 `ProgressSteps`：5 步（取 `PROGRESS_STEPS`），已完成 = 勾、进行中 = 旋转/脉冲、未开始 = 灰；预览里用定时器每 1.2 秒推进一步，循环播放。下方一行“通常需要 10–40 秒，可以离开此页，结果会保存在历史记录”。

### 5.3 手机端（390 宽）

- 首页与方案页都要在 390px 下好用：历史变左抽屉（遮罩 + Esc 关闭 + 焦点移入）；右栏“案件资料”变为顶部案件条上的按钮，点击打开**底部抽屉**（sheet，最高 85vh，可拖动把手样式即可，不必真能拖动）。
- 方案卡片全宽、内边距 16px；定义列表变单列；Composer 固定在底部，适配 `env(safe-area-inset-bottom)`。
- 断点：≤ 768 手机布局；769–1199 隐藏右栏（改用抽屉）；≥ 1200 三栏。

## 6. 组件清单（建议文件名）

通用：`BaseButton`（primary / secondary / ghost / danger，sm / md，loading、disabled、仅图标）、`BaseBadge`（状态色 + 图标）、`BaseCard`、`SectionHeader`（图标 + 标题 + 右侧操作）、`BaseDrawer`、`BaseSheet`、`ToastRegion`、`BrandMark`。
业务：`AppHeader`、`HistoryDrawer`、`Composer`、`ScenarioGrid`、`TrustStrip`、`TrialBanner`、`UserMessage`、`AssistantTurn`（按 `turn_kind` / `coverage.mode` 分发）、`VerdictCard`、`TimeLimitCard`、`EvidenceChecklist`、`ActionSteps`、`LetterCard`、`CitationList`、`QuestionPrompt`、`LimitationsNote`、`DegradedBanner`、`ProgressSteps`、`CaseSummaryPanel`。
页面：`views/HomeView.vue`、`views/CaseView.vue`。组件 props 用 `types.ts` 里的类型，组件内不要直接 import 假数据（只有 `PreviewApp` 和 views 的预览入口可以），以便 3b 阶段直接接真实数据。

## 7. 后续保留的 DOM 标识（本阶段请顺手加上，3b 的端到端测试依赖它们）

`#new-message`、`#new-send`、`#new-character-count`、`#new-attachment-trigger`、`#privacy-policy-open`、`.starter[data-starter]`（场景卡片）、`#history-toggle`、`#history-panel`、`#history-list`、`.history-item`、`#new-session`、`#quota-summary`、`#service-state`、`#account-button`、`#case-title`、`#case-stage`、`#thread`、`.message.user-message`、`.message.assistant-message[data-status][data-turn-kind]`、`#case-message`、`#case-send`、`#case-character-count`、`#case-summary`、`#summary-content`、`#toast-region`。

## 8. 验收标准（完成后自查并在回报中逐条说明）

1. `npm run typecheck` 与 `npm run build` 均无错误、无警告。
2. `grep -rE "v-html|innerHTML|localStorage|sessionStorage|eval\(|new Function|:style=|style=\"" frontend/src frontend/index.html` 无结果。
3. `frontend/dist/index.html` 没有内联 `<script>` 或 `<style>`，也没有外部域名资源。
4. 源码中无 emoji 字符；无第 3 节第 5 条列出的内部字样。
5. 7 个预览 URL 在 1440×900 与 390×844 下都能正常显示，无横向滚动条、无文字溢出、无重叠。
6. 只改动 / 新增 `frontend/` 下的文件（不改 `app/`、`tests/`、`docs/` 以外本文件、`package.json` 依赖）。不提交 git，不推送，不部署，不读取 `.env`。
