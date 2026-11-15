# 2026-10-30 工具保存前端 Review 修复报告

## 1. 概述与背景

针对 Task 437（工具产物保存至咨询记录工作台）在 root 独立只读 Reviewer 复现的 7 项缺陷与建议，本报告记录了完整的前端修复方案、测试用例覆盖与构建验证。所有修改严格限制在前端范围内，保持现有 dirtyall 改动与已有工作特性完整，未修改后端、数据库、凭证、未占用或影响 8000 端口，且未改动根目录端到端测试 `tests/e2e/test_v2_tool_case_saving.py`。

---

## 2. 7 项 Review 问题与修复详情

### (1) 标题超长处理（useToolWorkbenchSave.ts）
- **问题**：原逻辑 `title.trim().slice(0, 80)` 会在用户输入 81 个字符标题时静默截断为 80 字符，用户无感知。
- **修复**：
  - 在 `SaveToolVersionParams` 中增加可选标记 `isUserTitle?: boolean`。
  - 用户手动命名的标题（`isUserTitle: true`）若去除首尾空格后长度超过 80 字符，明确拒绝保存并返回友好提示：`"文书标题不能超过 80 个字符，请精简后保存。"`。
  - 系统根据内容生成的默认标题（非用户输入）继续允许安全截断至 80 字符，避免因自动生成标题过长阻断保存。

### (2) 重复点击防重与按钮禁用状态联动
- **问题**：原保存 helper 仅有 `inFlight` 保护；保存成功后若内容未修改（指纹相同）再次点击保存，会向后端发起请求创建重复版本。
- **修复**：
  - 在 `useToolWorkbenchSave.ts` 中维护 `lastSavedFingerprint`。调用 `saveVersionToCase` 时若 `isSavedAndClean(fingerprint)` 为真，立即返回成功并更新提示为 `"当前版本已保存到本咨询工作台"`，不产生网络请求与多余版本。
  - 在全部 5 个工具中实现双向联动：
    1. `PracticalSkillTool.vue` / `PracticalSkillResults.vue`：向子组件透传 `:is-saved="isSavedClean"`，保存按钮置灰并显示 `"已保存到本咨询"`；用户修改任意草案时通过 `@draft-change` 触发草案状态更新，立即重新激活保存按钮。
    2. `DocumentDraftTool.vue`：`:disabled="workbenchSave.saveBusy.value || isSavedClean"`，保存后按钮置灰，文书修改后重新激活。
    3. `MaterialReviewTool.vue` / `MaterialAnalysisResult.vue`：向单材料与合同结果组件透传 `:is-saved="isSavedClean"`，以及分析结果规则保存按钮联动。
    4. `MaterialCrosscheckTool.vue`：核对结果保存按钮 `:disabled="workbenchSave.busy.value || isSavedClean"`。
    5. `DocumentComparisonTool.vue` / `DocumentComparisonResults.vue`：比对结果保存按钮 `:disabled="saving || isSaved"`。

### (3) HTTP 422 错误码精准映射
- **问题**：原逻辑将所有 422 响应无差别判定为 20 个版本上限（`version_limit_exceeded`）。但后端对工作台累计大小超限 400,000 字符会返回 `workbench_size_limit`，对参数校验失败会返回普通 schema 校验错误。
- **修复**：
  - 在 `useToolWorkbenchSave.ts` 中解析 `res.body?.detail?.error_code` 与 `res.body?.detail?.message`：
    - `version_limit_exceeded` 或 `version_limit`：映射提示 `"当前咨询工作台已达到 20 个版本上限，无法继续保存新版本。建议整理历史版本或在新咨询中继续。"`。
    - `workbench_size_limit`：映射提示 `"当前咨询工作台总字符量已接近上限（400,000 字符），无法继续添加大体积内容。"`。
    - 其它 422 或普通校验错误：优先提取服务端具体的 `detail.message` 或 `detail` 字符串，不强行掩盖。
  - 在 `frontend/src/api/http.js` 的 `safeMessages` 白名单中补充 `version_limit` 与 `workbench_size_limit`，防止被全局错误拦截器替换为通用网络错误。

### (4) PracticalSkillTool 结果页错误/提示可见性与协商草案编辑持久化
- **问题**：
  - 保存错误/提示提示条原置于 `<section v-if="!result">` 内部，当生成结果渲染后用户无法在结果页看到保存错误或成功通知。
  - 协商草案的人工编辑内容未与保存逻辑对接，保存至工作台时可能仍保存原始 AI 草案。
- **修复**：
  - 将 `errorMessage`、`statusMessage`、`saveNotice` 移出表单折叠区，放置在工具顶部（状态栏下方），无论是表单态还是结果报告态均常驻可见。
  - 在 `PracticalSkillResults.vue` 中绑定 `@draft-change` 事件，当用户编辑任意草案时向父组件上报编辑字典。
  - `PracticalSkillTool.vue` 的 `currentFingerprint` 计算和 `onSaveToConsultation` 调用直接结合 `editedDraftsState`；调用 `practicalSkillResultsRef.value.getFormattedReportText(editedDraftsState.value)` 获取包含 `【已人工修改】` 标记的最终文书，确保持久化的是修改后的文本。同时完整保留模型信息与服务端合规提示声明（`不认定证据真伪`）。

### (5) DocumentDraftTool 历史恢复状态与元数据防重
- **问题**：`applyRecover` 将 `generationMode` 设置为 `'template'`，导致从工作台恢复的历史 AI 文书被当成全新免费模板，且再次保存时会重复追加 `【起草方式】` 等元数据前缀或误标当前模型。
- **修复**：
  - 在 `generationMode` 类型中增加 `'historical'` 模式。
  - `applyRecover` 时：
    - `generationMode.value = 'historical'`；
    - `aiMetadata.value = null`，不再将历史文书归结为当前活跃的模型或新生成的 AI 产物；
    - 渲染历史恢复专属提示条：`"已恢复历史版本文书，可在当前基础上继续编辑并另存为新版本。"`。
  - 在 `onSaveVersionToCase` 中保存文书时：
    - 若文本开头已包含 `^【起草方式】` 等历史元数据结构，不重复包裹元数据，保留历史溯源信息；
    - 将 `isUserTitle: true` 传递给保存 helper，防止超长文书标题被静默截断。

### (6) provider_invalid_output 错误提示中立化（http.js:858）
- **问题**：原代码将 `provider_invalid_output` 误当成配置错误或 JSON 损坏，但实际在模型语义输出拦截或引用截断时也会触发。
- **修复**：
  - 将 `frontend/src/api/http.js` 第 858 行的提示替换为中立清晰的指引：
    `"生成结果未通过格式或内容核对，输入已保留，请重试。"`
  - 保留 `provider_configuration` 的独立分支与原有配置检查指引，互不干扰。

### (7) 全部报告类型元数据与完整正文保留检查
- **确认**：
  - 实用技能工具（`PracticalSkillTool`）：完整保存方案正文、各步骤说明、人工编辑后的协商草案（带 `【已人工修改】`）、参考依据引用，以及免责与合规声明。
  - 文书起草工具（`DocumentDraftTool`）：区分免费模板、AI 起草与历史恢复版本，保留起草方式、时间与模型元数据，不重复叠加。
  - 材料审查工具（`MaterialReviewTool`）：保存审查结论、各证据项分析明细与风险点，保留服务器返回的分析模型与声明。
  - 交叉比对工具（`MaterialCrosscheckTool`）：保存矛盾点对比表、可信度评估及审查建议。
  - 文书比对工具（`DocumentComparisonTool`）：保存两份文书差异分析、条款变更提示与风险提示。

---

## 3. 测试覆盖与验证

### 3.1 Node 单元与组件集成测试 (`frontend/tests/tool-saving.test.mjs`)
覆盖了针对 7 项 review 问题的 19 项测试：
1. `useToolWorkbenchSave: rejects save when no active owned session exists`
2. `useToolWorkbenchSave: rejects save when unauthenticated and triggers login request`
3. `useToolWorkbenchSave: rejects body > 12000 chars without truncating and suggests download`
4. `useToolWorkbenchSave: reads workbench then creates version with CAS info and prevents duplicate submission`
5. `useToolWorkbenchSave: CAS 409 preserves content and suggests refresh without auto-retry overwrite`
6. `useToolWorkbenchSave: session switch during pending request invalidates write and does not claim success`
7. `CaseWorkbenchModal: tab label is updated to 已保存文书与分析 and renders version actions`
8. `DocumentDraftTool: clearly labels free template vs AI drafting banner`
9. `MaterialReviewTool: contains Save-to-case entry and handles timeout error without blaming config`
10. `MaterialCrosscheckTool: contains Save-to-case entry and handles timeout error without blaming config`
11. `DocumentComparisonTool: contains Save-to-case entry and handles timeout error without blaming config`
12. `PracticalSkillTool: renders and includes negotiation and skill workflows`
13. `App.vue leave-tool modal contains clear save path and button guidance`
14. `useToolWorkbenchSave: rejects user long title > 80 chars without silently truncating` (Review 1)
15. `useToolWorkbenchSave: helper guard blocks repeated calls with same fingerprint post-success` (Review 2)
16. `useToolWorkbenchSave: distinguishes version_limit, workbench_size_limit, and schema errors on 422` (Review 3)
17. `PracticalSkillTool: error/notice visible on results and edited negotiation draft is persisted` (Review 4)
18. `DocumentDraftTool: applyRecover preserves historical provenance without claiming template or AI` (Review 5)
19. `http.js: provider_invalid_output neutral message is used and provider_configuration remains separate` (Review 6)

测试运行结果：
```
✔ useToolWorkbenchSave: rejects save when no active owned session exists (1066.1688ms)
✔ useToolWorkbenchSave: rejects save when unauthenticated and triggers login request (0.1715ms)
✔ useToolWorkbenchSave: rejects body > 12000 chars without truncating and suggests download (0.1637ms)
✔ useToolWorkbenchSave: reads workbench then creates version with CAS info and prevents duplicate submission (3.1411ms)
✔ useToolWorkbenchSave: CAS 409 preserves content and suggests refresh without auto-retry overwrite (0.7931ms)
✔ useToolWorkbenchSave: session switch during pending request invalidates write and does not claim success (0.3451ms)
✔ CaseWorkbenchModal: tab label is updated to 已保存文书与分析 and renders version actions (9.426ms)
✔ DocumentDraftTool: clearly labels free template vs AI drafting banner (1.9233ms)
✔ MaterialReviewTool: contains Save-to-case entry and handles timeout error without blaming config (2.6849ms)
✔ MaterialCrosscheckTool: contains Save-to-case entry and handles timeout error without blaming config (1.966ms)
✔ DocumentComparisonTool: contains Save-to-case entry and handles timeout error without blaming config (1.4146ms)
✔ PracticalSkillTool: renders and includes negotiation and skill workflows (1.672ms)
✔ App.vue leave-tool modal contains clear save path and button guidance (0.6355ms)
✔ useToolWorkbenchSave: rejects user long title > 80 chars without silently truncating (0.5737ms)
✔ useToolWorkbenchSave: helper guard blocks repeated calls with same fingerprint post-success (0.6963ms)
✔ useToolWorkbenchSave: distinguishes version_limit, workbench_size_limit, and schema errors on 422 (0.8309ms)
✔ PracticalSkillTool: error/notice visible on results and edited negotiation draft is persisted (0.7241ms)
✔ DocumentDraftTool: applyRecover preserves historical provenance without claiming template or AI (1.2866ms)
✔ http.js: provider_invalid_output neutral message is used and provider_configuration remains separate (0.3762ms)
ℹ tests 19
ℹ suites 0
ℹ pass 19
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 1120.5216
```

### 3.2 TypeScript 类型检查
运行 `npm run typecheck` (`vue-tsc --noEmit`)：
```
> weiquan-web@2.0.0 typecheck
> vue-tsc --noEmit

Exit Code: 0
```

### 3.3 生产打包构建
运行 `npm run build` (`vue-tsc --noEmit && vite build`)：
```
> weiquan-web@2.0.0 build
> vue-tsc --noEmit && vite build

vite v8.3.5 building client environment for production...
transforming...
✓ 1957 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                         0.67 kB │ gzip:   0.44 kB
dist/assets/index-YUltLDtW.css          4.43 kB │ gzip:   1.77 kB
dist/assets/UserMessage-v93tXUxY.css   21.63 kB │ gzip:   3.77 kB
dist/assets/PreviewApp-BELB1lFW.css    33.92 kB │ gzip:   5.39 kB
dist/assets/App-DqR6ANrz.css          234.39 kB │ gzip:  33.04 kB
dist/assets/documentDocx-DFLJ6qmH.js    8.42 kB │ gzip:   2.70 kB
dist/assets/UserMessage-BtgngHS-.js    30.34 kB │ gzip:  10.97 kB
dist/assets/index-B89toZQ7.js          81.78 kB │ gzip:  32.14 kB
dist/assets/PreviewApp-Bm-3O79k.js    117.07 kB │ gzip:  28.92 kB
dist/assets/App-DKNhhPUB.js           635.58 kB │ gzip: 178.01 kB

✓ built in 677ms
Exit Code: 0
```
`frontend/dist` 产物已刷新并就绪，供 Root Browser 测试使用。

---

## 4. 隔离与安全性检查清单

- [x] 前端纯净修复：未修改后端 Python 文件或数据库。
- [x] 未触碰运行中的服务端口（无 8000 端口占用或冲突）。
- [x] 未修改根测试用例 `tests/e2e/test_v2_tool_case_saving.py`。
- [x] 保留了全部已有 dirty 状态与 AG438 协商引用限制修改。
- [x] 无 git commit / git push / deploy 操作。
