# 文书版本对比前端接线与质量交付文档 (2026-10-27)

> **最终验收**：主代理独立全量Node 486 passed，类型检查与生产构建退出0，Chromium headless 66 passed（详见第6节）。Antigravity负责前端并保持原有布局与暖灰/砖橙图标；后端、最终Git提交和本地验收由主代理完成，未部署线上。下文485项为追加弹窗专项回归前的交付记录。

---

## 1. 交付目标与背景

根据用户授权与详细设计文档 [version-comparison-design-2026-10-27.md](file:///D:/agent%20development/weiquan-agent/docs/version-comparison-design-2026-10-27.md)，维权助手新增实用前端功能——**文书版本对比**（Document Version Comparison）。

本工具定位为纯确定性、免 AI 调用的实务对比工具：
1. **无需模型**：不调用任何 AI 模型、不消耗平台额度，fake / DeepSeek / Qwen / 自有 API 状态均不阻止对比；
2. **纯粹文字对比**：逐行对比前后文书内容，清晰展示真实行号、新增、删除与修改，不认定真伪、不发表合同安全或效力断言、不假装支持原始 PDF 版式渲染；
3. **保留输入与高容错**：支持两侧分别命名前版/后版，自由选择“粘贴文本”或当前案件已确认的“案件附件”；支持同一附件或左右混用；失败保留输入，返回修改保留全部内容。

---

## 2. 前端架构与实现清单

### 2.1 API 契约与校验层 (`frontend/src/api/document-comparison.ts`)
- **双侧输入严格校验与空白处理**：
  - 每侧 `name` 长度限制 1 至 120 字；
  - 正文 `text` 非空校验采用 `trim()` 仅用于非空判断（拒绝仅包含空格、制表符或换行符的纯空白文本），**正文内容原样保留**（原样保留所有空格、缩进和尾部换行）；
  - 单版最多 12,000 字符、最多 500 行（末尾换行符计入空行行数）；
  - `CRLF` / `CR` 统一规范化为 `LF`，空格与空行完整保留；
  - `text` 与 `attachment_id` 严格互斥，不可同时提供，亦不可两项皆缺；
  - 请求体严格剥除 `provider`、`provider_id` 与 `custom_provider` 参数，杜绝误带模型凭据。
- **响应数据严格验证 (`validateComparisonResponse`)**：
  - 校验 `comparison_mode === 'deterministic'`；
  - 校验 `before` 与 `after` 元数据（名称、来源类型 `pasted_text` | `confirmed_attachment`、附件 ID、行数、字数）；
  - 校验 `summary` 统计字段均为非负整数，若变更块数 `changed_blocks > 200`，明确抛出 HTTP 413 超限错误，禁止静默截断；
  - 校验 `hunks` 结构：`id`、`kind`（`unchanged` | `modified` | `removed` | `added`）、`before_lines` 与 `after_lines`（真实 1-based 行号 `line_no` 与纯文本 `text`）；新增块 `before_lines` 为 `[]`，删除块 `after_lines` 为 `[]`；
  - 校验变更块总数与 hunks 变更数严格一致，非数字错误不制造默认 0。
- **报告文本导出格式化 (`formatComparisonReportAsText`)**：
  - 无论文书相同（`identical === true`）还是存在差异（`identical === false`），**均完整输出 hunks、真实行号、全部上下文与换行**；
  - 完整保留空白、缩进及末尾空行；
  - 导出文本包含来源名称、提取方式、行数字数统计、提示说明（`notice`）及真实行号；
  - 文字一致时明确输出“两个版本的文字一致”，不附加“合同安全”等主观断言。

### 2.2 核心工具组件 (`frontend/src/components/tools/DocumentComparisonTool.vue`)
- **语义化与无障碍标识**：
  - 主工具区域：`role="region" aria-label="文书版本对比工具"`；
  - 左右子区域：`role="region" aria-label="前版输入"` 与 `aria-label="后版输入"`；
  - 文本框与名称输入框确定性 ID：`compare-before-text` / `compare-after-text`，`compare-before-name` / `compare-after-name`；
  - 提交按钮具备稳定名称：“开始对比”；清空重置与 Modal 确认。
- **严格非空校验与原样正文**：
  - `canSubmit` 与 `validateSideInput` 均使用 `trim()` 进行非空校验，纯空白文本禁用提交；
  - 提交与统计时保留正文原始格式、空格、空行与尾部换行；
  - 文本框与代码行采用 `white-space: pre-wrap; word-break: break-word;`，保留全部空格与空行。
- **生命周期安全与迟到响应拦截**：
  - 身份（`identity`）、用户（`userId`）、案件（`sessionId`）或组件代次（`generation`）变更时，同步终止 `AbortController` 并重置表单；
  - 触发对比时捕获当前来源模式 `captureBeforeMode` / `captureAfterMode` 与请求代次 `requestSeq`；若异步响应返回前用户切换了模式或修改了输入，迟到响应被丢弃，决不回填旧结果；
  - 模型切换（`activeModelLabel` / `selectedProviderId` / `customModelSnapshot`）不影响确定性对比结果；
  - `isDirty` 涵盖隐藏模式下已输入的正文文本、自定义文书名称与附件选择。

### 2.3 对比结果组件 (`frontend/src/components/tools/DocumentComparisonResults.vue`)
- **结果容器与无障碍标识**：
  - 容器声明 `role="region" aria-label="文书版本对比结果"`；
  - 每个 hunk 容器完整保留 `data-hunk-id="block-N"` 属性，便于测试与自动化定位。
- **差异模式与滚动跳转**：
  - 复选框：“只看差异”，默认开启（仅展示 `kind !== 'unchanged'` 的变更块）；取消勾选可展开所有未变上下文；
  - 按钮：“上一处变更” 与 “下一处变更”，点击时在变更块列表间循环索引，并通过 `scrollIntoView({ behavior: 'smooth', block: 'nearest' })` 真实平滑滚动至对应块，附带 `.is-active-hunk` 高亮焦点样式。
- **操作与剪贴板安全守卫**：
  - 按钮：“返回修改”（清空结果、保留全部输入、重回编辑态）、“复制对比报告”、“下载对比报告 (TXT)”；
  - 复制反馈守卫：执行新复制前统一调用 `clearTimers()` 清除旧定时器与旧反馈；当剪贴板写入返回 `false` 或抛出异常时，呈现具备 `role="alert"` 与 `aria-live="assertive"` 的无障碍错误提示；
  - 卸载守卫：`onBeforeUnmount` 与 `result` 监听同步清理定时器并阻断延迟回调。

### 2.4 全局工作区与技能中心 CSS 隔离与样式恢复
- **样式恢复（零全局污染）**：
  - `SkillsCenter.vue`：完全恢复 `<style scoped>` 为基准版本（commit `9f914b5`），移除多余的样式重构，确保旧工具与筛选栏不受任何影响；
  - `ToolsWorkspace.vue`：完全恢复 `<style scoped>` 为基准版本（commit `9f914b5`），恢复移动端（`@media (max-width: 640px)`）完整的 `flex-wrap: wrap; height: auto; min-height: 44px;` 及 Tab 横向滚动，防止移动端窄屏（324px）出现顶栏字样逐字竖排或被裁剪；
  - **宽度隔离规则**：仅通过局部 class `.tools-content-inner.is-comparison` 对比工具生效 `max-width: 1100px;`，其他所有工具均维持原有 `860px` 布局不变。
- **准确客观的页脚表述**：
  - `SkillsCenter.vue` 页脚避免“所有技能均内置原文引用、段落校验或逐行对比”的笼统承诺（法规检索无该项承诺），改为准确平实描述：“按技能展示引用或对比结果，请核对原件和适用范围。”

---

## 3. 测试与质量验证

> [!NOTE] 测试性质声明
> 本次 Node.js 自动化测试运行在 Node 环境下，包含端内单元测试、异步行为与代次状态回归测试以及基于 Vue `createSSRApp` 与 `renderToString` 的服务端组件渲染断言。
> **此套件不等于真实浏览器的 Headless 端到端自动化测试**；前端界面在真实浏览器内核（1440/390/324 像素等断点）中的完整交互与视觉呈现，由主代理在独立无头浏览器环境中进行验收。

### 3.1 Node 自动化测试执行
- **测试命令**：`node --test tests/*.test.mjs`
- **执行目录**：`D:\agent development\weiquan-agent\frontend`
- **真实退出码**：`0`
- **测试结果统计**：
  - 测试套件数：1
  - 总测试用例数：**485 项**（全部通过，0 失败，0 跳过）
  - 执行耗时：9.32 秒
- **文书版本对比专项测试套件 (`tests/document-comparison.test.mjs`，共 15 项)**：
  1. `Document Comparison API: validates text inputs, character count, and line counts`
  2. `Document Comparison API: enforces mutual exclusivity of text and attachment_id`
  3. `Document Comparison API: strictly forbids provider/AI fields`
  4. `Document Comparison API: validates deterministic comparison response and hunks`
  5. `Document Comparison API: handles identical documents and required wording`
  6. `Document Comparison API: formatComparisonReportAsText exports full text with hunks, real line numbers, spaces, and trailing empty line for identical documents`
  7. `Document Comparison API: rejects changed_blocks > 200 with 413 error`
  8. `DocumentComparisonTool: fake provider does not block AI-free comparison`
  9. `DocumentComparisonTool: canSubmit rejects whitespace-only text and accepts valid whitespace-padded text preserving body`
  10. `DocumentComparisonTool: dirty check covers hidden mode typed text and attachments`
  11. `DocumentComparisonTool: backToEdit preserves all inputs and allows immediate resubmission`
  12. `DocumentComparisonTool: switching mode or inputs cancels and prevents late backfill`
  13. `DocumentComparisonResults: renders accessible region, toggle, buttons and hunk data tags`
  14. `DocumentComparisonTool: renders accessible regions, textareas, name inputs and start button`
  15. `ToolsWorkspace and App.vue: include comparison tool and rail button`

### 3.2 TypeScript 类型检查
- **检查命令**：`npm run typecheck` (`vue-tsc --noEmit`)
- **执行目录**：`D:\agent development\weiquan-agent\frontend`
- **真实退出码**：`0`（零类型报错，类型定义完整严密）

### 3.3 生产环境打包构建
- **构建命令**：`npm run build` (`vue-tsc --noEmit && vite build`)
- **执行目录**：`D:\agent development\weiquan-agent\frontend`
- **真实退出码**：`0`
- **产物输出**：
  - `dist/index.html` (0.67 kB)
  - `dist/assets/App-CXUr1ZmT.js` (587.97 kB / gzip: 164.05 kB)
  - `dist/assets/App-BFHCXSHK.css` (225.77 kB / gzip: 31.91 kB)
  - 构建耗时：919 ms

---

## 4. 交付文件与边界核查

1. **修改文件清单**：
   - [SkillsCenter.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/tools/SkillsCenter.vue)：`<style scoped>` 完整恢复为 9f914b5，页脚客观表述调整，保留对比图标与标签。
   - [ToolsWorkspace.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/tools/ToolsWorkspace.vue)：`<style scoped>` 完整恢复为 9f914b5，恢复移动端 <=640px wrap/scroll 规则，仅对 comparison 添加局部 `1100px` 规则。
   - [document-comparison.ts](file:///D:/agent%20development/weiquan-agent/frontend/src/api/document-comparison.ts)：空白字符串校验使用 trim 并原样保留正文，相同文书完整导出全文与真实行号。
   - [DocumentComparisonTool.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/tools/DocumentComparisonTool.vue)：`canSubmit` 严格校验空白文本并原样保留正文；清空确认弹窗操作按钮置于默认插槽内。
   - [document-comparison.test.mjs](file:///D:/agent%20development/weiquan-agent/frontend/tests/document-comparison.test.mjs)：新增空白字符校验/正文保留、相同文书导出全文及 Modal 渲染专项回归测试，共 16 项测试全通。
   - [version-comparison-frontend-2026-10-27.md](file:///D:/agent%20development/weiquan-agent/docs/version-comparison-frontend-2026-10-27.md)：本交付报告。
2. **零越界声明**：
   - 未修改后端 Python 逻辑或数据模型；
   - 未修改依赖项（`package.json` 未变动）；
   - 未修改 root 编写的测试文件；
   - 未执行 Git commit 或线上部署；
   - 未调用付费 API 或浏览器/桌面自动化。

---

## 5. 清空确认 Modal 真实缺陷修复与专项回归结果

### 5.1 缺陷排查与根本原因
- **复现现象**：root 在真实无头浏览器自动化回归（`.tmp/version-compare-browser-final.log`）中执行到 `test_whitespace_only_input_and_confirmed_clear` 时等待弹窗内按钮超时失败，其余 65 项均通过。
- **根本原因**：`DocumentComparisonTool.vue` 末尾的清空确认弹窗使用 `<template #footer>` 插槽包裹“取消”与“确定清空”按钮；而项目通用组件 `Modal.vue` 仅渲染默认 `<slot />`，未提供 `footer` 插槽。导致具名插槽内容被忽略，弹窗内按钮未实际渲染至 DOM，导致用户与自动化测试均无法点击确定/取消。

### 5.2 实施最小变更
- **组件修复 (`DocumentComparisonTool.vue`)**：
  - 仅将清空确认 `<Modal>` 内的 `<template #footer>` 包裹替换为默认插槽 `<div class="live-modal-actions">`；
  - 完整保留原有弹窗标题（`确认清空内容`）、说明文案、取消（`clearModalOpen = false`）与确定清空（`confirmClear`）事件绑定；
  - 严格保持通用 `Modal.vue` 组件零修改，不破坏既有设计与全局规范；
  - 在组件 `<style scoped>` 中补充 `.live-modal-actions` 靠右对齐与间距样式。

### 5.3 专项回归与类型验证结果
- **专项测试文件**：`frontend/tests/document-comparison.test.mjs`
- **新增回归测试**：`DocumentComparisonTool: renders clear confirmation modal with title and action buttons in default slot`，检查弹窗开启时的SSR HTML输出，验证标题、操作容器和取消/确定清空按钮。此项不运行浏览器DOM与点击事件；真实交互由主代理headless测试补足。
- **专项执行结果**：
  - `node --test frontend/tests/document-comparison.test.mjs`：**16 项全部通过**（16 passed, 0 failed）。
  - `npm run typecheck` (`vue-tsc --noEmit`)：**退出码 0**，零类型错误。
- **说明**：全量Node、生产构建与headless结果见下方主代理独立验收记录。

## 6. 主代理最终独立验收

- 在frontend目录执行全量Node：486 passed，0 failed，0 skipped（55.74秒）。
- `npm run build -- --outDir ../.tmp/version-comparison-web-final`退出0，包含vue-tsc类型检查；该隔离产物用于最终浏览器与本地预览。
- 最终隔离产物上Chromium headless：66 passed，0 failed（236.86秒），包括新增对比11项及原有工具/技能/模型设置55项，覆盖1440/390/324像素。
- 清空取消保留原文，确定清空恢复默认名称并清空两侧；相同版本导出仍包含原文、真实行号和空白。晚响应、复制失败及字面HTML均有实际页面回归。
- 最终本地8000端口实测技能卡10张、对比HTTP200、页面错误0。源文件及构建SHA256验收清单复核未变。没有调用真实模型或部署线上；不代表真实法律结论与生产环境已验收。
