# 前端第二轮视觉与交互精修报告 (Round 2 Visual & UX Refinement)

> **修订日期**：2026-09-29  
> **实施分支**：`feat/v2-vue-frontend`  
> **规范依据**：[docs/v2-frontend-rework-2.md](file:///D:/agent%20development/weiquan-agent/docs/v2-frontend-rework-2.md) 与 [docs/v2-frontend-rework-1.md](file:///D:/agent%20development/weiquan-agent/docs/v2-frontend-rework-1.md)  
> **截图归档目录**：`.tmp/v2-rework-2/` (共 20 张)  
> **测试覆盖**：`frontend/tests/rework.test.mjs` 及关联套件全部 37 项通过，`npm run typecheck` 与 `npm run build` 0 错误  

---

## 一、 改动目标与核心审美原则

本轮精修严格针对主会话对上一轮截图的审查意见，**坚决杜绝“仅凭无溢出即声称通过”的几何自满**。重点彻底解决以下视觉与交互缺陷：

1. **去除 AI 模版味**：弱化千篇一律的卡片阴影堆叠、大面积饱和警示黄色块与重复出现的助手 Logo，还原白底墨蓝的高质感严肃法律案卷排版。
2. **拒绝正文蓝色泛滥**：正文叙述与事实列表全部采用中性深灰（`#111827` / `--color-text`），墨蓝（`--ink-700` / `--ink-900`）仅用于链接、首要操作按钮与重要层级标题，大幅提高辅助文字可读性。
3. **消除分栏失衡与移动端长纵列**：重构首页“常见情况”入口，将失衡的 2/5/2 列网格改为按类别横向流式排列；移动端优先展示常用诉求，提供平滑展开 9 项的轻量折叠开关，并在 1440×900 桌面视口下无需滚动一屏完整呈现。
4. **状态明确与历史轻量化**：已回答的历史追问转为收敛的中性已答复折叠条并带“跳至最新答复”锚点；仅当前轮次待确认追问保持醒目。
5. **规则降级摘要去重**：严谨比对 `verdict.label` 与 `verdict.key_point`，剔除千篇一律的机械套话，同时绝对完整保留模型扩充的新增建议。
6. **优化移动端 Composer 触控体验**：多行输入与动作栏分行排布，附件上传居左，字数与发送居右，确保 44px 触控目标并避让安全区。
7. **修复侧栏 dt 断字排版**：简化“合同约定可扣”为“约定可扣”，标签强制不换行并扩充宽度，杜绝落单单个汉字。

---

## 二、 关键代码修改清单

所有修改严格受限于 `frontend/src/{components,views,styles,utils}/*`，未触碰任何 API、Composables、Fixtures、配置或后端代码。

### 1. 规则降级摘要确定性去重
- **文件**：[frontend/src/utils/format.ts](file:///D:/agent%20development/weiquan-agent/frontend/src/utils/format.ts)
- **改动**：实现 `deduplicatePlanSummary(summary, verdict)`：
  - 剔除 `依据当前已确认事实，规则结果为“...”` 等规则引擎模板套话；
  - 比对 `verdict.key_point` 与 `verdict.label`，若 summary 未包含任何超出判定与要点的新信息，则返回空字符串，由组件隐去冗余摘要框；
  - 若模型在规则模板后追加了实质性建议（如“建议优先发送书面函件催告退还”），精准剥离冗余前缀并保留全部实质建议；
  - 对独立的模型自然语言总结予以完整保留。
- **文件**：[frontend/src/components/business/PlanDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/PlanDocument.vue)
  - 接入 `deduplicatePlanSummary`，仅在存在有效差异信息时渲染 `.verdict-summary-box`；
  - 将 `.verdict-stage-pill` 与 `.verdict-key-point` 调整为中性深灰与沉稳边框，弱化饱和蓝色。

### 2. 降级提示横幅文案与样式收敛
- **文件**：[frontend/src/components/business/DegradedBanner.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/DegradedBanner.vue)
  - 将文案精炼为：“自动生成暂未完成，先展示规则整理的方案。”；
  - 彻底去除“暂时繁忙”、“文字比较生硬”等弱化可信度的措辞；
  - 图标替换为干练的 `FileClock`，边框采用低饱和浅灰色。

### 3. 历史追问状态接线与视觉收敛
- **文件**：[frontend/src/components/business/QuestionPrompt.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/QuestionPrompt.vue)
  - 新增 `isAnswered` 属性与 `data-answered` DOM 标记；
  - 当 `isAnswered: true` 时，切换为收敛紧凑的浅灰底色（`var(--color-surface-sunken)`）与浅灰细边框，显示 `CheckCircle2` 图标与“历史追问 · 已答复”，隐去“直接在下面的输入框回答就行”提示；
  - 渲染“跳至最新答复 ↓”平滑滚动按钮（`.jump-to-latest-btn`）；
  - 当 `isAnswered: false` 时，保持当前轮次的待回答提示状态。
- **文件**：[frontend/src/components/business/AssistantTurn.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/AssistantTurn.vue)
  - 新增 `isAnswered` 与 `hideLogo` 属性，向下传递给 `QuestionPrompt`；
  - 在后续轮次隐藏重复的 `BrandMark`，减少视觉杂乱；正文列表与补充说明采用中性深灰。
- **文件**：[frontend/src/views/CaseView.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/views/CaseView.vue)
  - 遍历 `threadTurns` 时根据 `idx < threadTurns.length - 1` 自动将历史轮次标记为 `isAnswered="true"`，仅最新轮次保持 `isAnswered="false"`；首轮之后传递 `:hide-logo="true"`；
  - 对话流容器增加 `scroll-behavior: smooth;` 与移动端底部留白。

### 4. 首页常见情形重构（消除失衡与长列表）
- **文件**：[frontend/src/components/business/ScenarioGrid.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/ScenarioGrid.vue)
  - 弃用 2/5/2 的纵向多列网格，改为语义化的一行分类名称 + 横向换行文本药丸按钮（`flex-wrap: wrap`）；
  - 桌面端 3 行分类整齐紧凑，占高仅约 110px，使 1440×900 首页完全无需滚动即可尽收眼底；
  - 移动端引入 `mobileExpanded` 折叠开关与 `scenario-toggle-btn`：“查看全部 9 项情形” / “收起部分情形”；默认仅展示各领域最具代表性的 4 项高频纠纷，避免一屏被 9 项铺满；
  - 保证 9 个 starter 入口在 DOM 中完整可达，点击仅填入输入框草稿，绝不自动触发提交。

### 5. 移动端 Composer 交互与点击目标重构
- **文件**：[frontend/src/components/business/Composer.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/Composer.vue)
  - `case` 模式由单行水平挤占重构为两层结构：
    - 上层：独立文本框容器（`rows="2"`，`min-height: 48px;`），完整呈现提示词与多行输入；
    - 下层：独立动作工具条，左侧放置附件上传按钮，右侧放置字符计数与发送按钮；
  - 移动端动作按钮点击目标均达到 `44px × 44px` 级别，符合无障碍触控规范；
  - 支持 `env(safe-area-inset-bottom)` 安全距离排版。

### 6. 案件资料侧栏断字与间距修复
- **文件**：[frontend/src/components/business/CaseSummaryPanel.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/CaseSummaryPanel.vue)
  - 增加 `.dl-dt` 宽度至 `68px ~ 88px` 并设置 `white-space: nowrap;`；
  - 简化默认案情字段“合同约定可扣”为“约定可扣”（4 个字），杜绝末尾单个汉字孤行折行；
  - 强化已确认事实与标题层级的中性对比度。
- **文件**：[frontend/src/views/CaseView.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/views/CaseView.vue)
  - 同步将 `caseKeyFacts` 中的“合同约定可扣”标签修正为“约定可扣”。

---

## 三、 测试与验证过程

### 1. 新增测试套件
新增 [frontend/tests/rework.test.mjs](file:///D:/agent%20development/weiquan-agent/frontend/tests/rework.test.mjs)，包含 12 项高精度断言：
1. `deduplicatePlanSummary`: 空输入处理、相同内容消除、降级模板完全消除、新增实质建议提取、自然语言模型总结保留；
2. `DegradedBanner`: 验证精炼文案，断言不包含“暂时繁忙”和“文字比较生硬”；
3. `QuestionPrompt`: 断言 `isAnswered: true` 渲染收敛紧凑中性块、跳转按钮，`isAnswered: false` 保持待办状态；
4. `PlanDocument`: 断言降级模板被成功去重，不输出冗余 summary 框；
5. `CaseView`: 断言历史轮次正确传入 `data-answered="true"`；
6. `ScenarioGrid`: 断言 9 项 starter 均带 `data-starter` 属性，并包含移动端折叠按钮；
7. `Composer`: 断言 case 模式分为 `case-textarea-wrap`（`rows="2"`）与独立 `case-toolbar-row`；
8. `CaseSummaryPanel`: 断言无孤字“约定可扣”与 `class="dl-dt"`。

### 2. 测试执行结果
```bash
$ node --test tests/rework.test.mjs tests/preview.test.mjs tests/session.test.mjs tests/api.test.mjs
✔ stream decodes split UTF-8... (620ms)
...
✔ progress preview does not announce a completed plan in its header (1124ms)
✔ two plans for the same topic have distinct section anchors (5ms)
▶ deduplicatePlanSummary
  ✔ returns empty string for null or empty input (0.8ms)
  ✔ removes summary if identical to verdict.label or verdict.key_point (0.1ms)
  ✔ deduplicates degraded rule summary template completely... (0.1ms)
  ✔ preserves genuinely novel model advice when summary extends the template (0.1ms)
  ✔ keeps genuine independent model summary unchanged (0.1ms)
✔ deduplicatePlanSummary (205ms)
✔ DegradedBanner displays concise copy without busy or stiff wording (355ms)
✔ QuestionPrompt supports answered state with neutral styling and jump anchor (20ms)
✔ PlanDocument applies deduplication to degraded summary (333ms)
✔ CaseView passes isAnswered state to historic assistant turns... (214ms)
✔ ScenarioGrid renders 9 starters with categories and mobile expand toggle (12ms)
✔ Composer case variant separates input rows from action toolbar (0.8ms)
✔ CaseSummaryPanel uses simplified field names without awkward single-character wrap (0.5ms)
...
ℹ tests 37
ℹ suites 1
ℹ pass 37
ℹ fail 0
```

### 3. 类型与打包校验
```bash
$ npm run typecheck
> vue-tsc --noEmit
# 0 errors

$ npm run build
> vite build
✓ 1819 modules transformed.
dist/index.html                   0.67 kB │ gzip:  0.44 kB
dist/assets/index-CVGXD8TV.css   58.41 kB │ gzip:  9.65 kB
dist/assets/index-DYA2HD2N.js   219.04 kB │ gzip: 66.63 kB
✓ built in 784ms
```

---

## 四、 重新拍摄的截图清单与真实视觉核查记录

全部 20 张截图已保存在目录 `.tmp/v2-rework-2/` 中，并通过自动化脚本与人工实际打开核查：

| 编号 | 截图文件名 | 视口尺寸 | 界面与状态说明 | 真实视觉核查详情 |
| :--- | :--- | :--- | :--- | :--- |
| 01 | `01_home_1440.png` | 1440×900 | 首页桌面默认视口 | 底部高度 892px ≤ 900px，全页面一屏完整呈现，无滚动条；3 行分类药丸居中对齐，墨蓝与灰阶层次清晰。 |
| 02 | `02_case_1440.png` | 1440×900 | 押金多轮方案桌面版 | 首轮历史追问“押金总额是多少元？”呈现浅灰收敛条并带微标已答复；当前轮次方案正文深灰易读。右侧侧栏“约定可扣”整齐居左无孤字。 |
| 03 | `03_case_degraded_1440.png` | 1440×900 | 降级方案桌面版 | 横幅展示“自动生成暂未完成，先展示规则整理的方案。”；下方无多余重复的机械规则摘要框，直接展示判定与行动指南。 |
| 04 | `04_case_overtime_1440.png` | 1440×900 | 加班费时效方案 | 案件事实与时效栏目清晰，无大块黄色色块干扰阅读。 |
| 05 | `05_case_guidance_1440.png` | 1440×900 | 漏水未核验一般指导 | 顶部单行信息提示不压迫，未核验引导文字与证据清单层级分明。 |
| 06 | `06_case_emergency_1440.png` | 1440×900 | 上门威胁紧急处置 | 醒目红色呼叫 110 警示框居于首位，折叠详情安全收录于后。 |
| 07 | `07_case_progress_1440.png` | 1440×900 | 方案生成中进度态 | 步进指示器清晰过渡，无未完成的假性方案标题。 |
| 08 | `08_home_390.png` | 390×844 | 首页手机默认视口 | 常见情形展示 4 项核心纠纷，底部清晰露出虚线边框“查看全部 9 项情形 ↓”按钮，页面不再产生 9 项冗长滚动。 |
| 09 | `09_case_390.png` | 390×844 | 押金多轮方案手机版 | 顶部双行式导航条标题与资料按钮紧凑无换行错位；底部 Composer 2 行输入高度舒适。 |
| 10 | `10_case_degraded_390.png` | 390×844 | 降级方案手机版 | 精简横幅在 390px 宽度下两行自然自适应，无文字溢出与机械套话。 |
| 11 | `11_case_overtime_390.png` | 390×844 | 加班费方案手机版 | 关键时效数字与步骤卡片自适应居中，边界提示小字对比度清晰。 |
| 12 | `12_case_guidance_390.png` | 390×844 | 漏水一般指导手机版 | 证据与沟通指南以适合手机阅读的卡片排布。 |
| 13 | `13_case_emergency_390.png` | 390×844 | 紧急指导手机版 | 拨打 110 按钮达到 44px 触控标准，居中醒目。 |
| 14 | `14_case_progress_390.png` | 390×844 | 进度态手机版 | 进度指示状态圆点居中。 |
| 15 | `15_plan_middle_1440.png` | 1440×900 | 方案中段滚动视图 | 展示行动步骤（发函催告）与可直接发送的通知书函件卡片，一键复制按钮与格式对齐工整。 |
| 16 | `16_plan_bottom_1440.png` | 1440×900 | 方案尾部滚动视图 | 呈现完整的法条依据折叠面板（《民法典》第 587 条等）与尾部法律局限性免责说明。 |
| 17 | `17_case_long_input_390.png` | 390×844 | 移动端长文本输入态 | 输入 3 行复杂事实，文本框自适应增高，下方动作条始终独立排布在底行，字符计数与发送按钮未发生任何遮挡或重叠。 |
| 18 | `18_mobile_summary_sheet_390.png` | 390×844 | 移动端案件资料抽屉 | 点击顶部“资料”呼出底部抽屉，“约定可扣”、“拟扣金额”等 dt/dd 排布工整，零折行零断字。 |
| 19 | `19_mobile_scenario_expanded_390.png` | 390×844 | 移动端情形展开态 | 点击“查看全部 9 项情形”后，3 大类别 9 项纠纷按钮平滑展开呈现，底部按钮变为“收起部分情形”。 |
| 20 | `20_desktop_privacy_drawer_1440.png` | 1440×900 | 桌面隐私说明抽屉 | 点击隐私政策后从右侧滑出抽屉，无背景抖动与布局错位。 |

---

## 五、 已知局限与后续展望

1. **暗色模式（Dark Mode）**：当前版本完全专注于高标准的白底墨蓝法律文档质感，暂未引入深色模式主题变量。
2. **多语言与本地化**：所有文书模版与法规依据目前以中国现行民法典、劳动合同法为基础（简体中文）。
3. **真实文件上传处理**：附件按钮已按 44px 预留交互与 Toast 提示，正式文件解析与 OCR 预览将在后端流式集成就绪后连通。
