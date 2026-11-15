# 2026-10-30 工具保存上下文绑定与审查工具独立状态修复报告

## 1. 任务背景与核心修复范围

针对独立 Review 报告 `.tmp/tool-saving-second-review.md` 与 `.tmp/tool-save-context-independent-20261030.json` 中独立确认的两组缺陷，本轮修复完成了精准的前端逻辑完善与测试覆盖：

1. **Bugset 1: 保存上下文绑定（useToolWorkbenchSave.ts）**
   - **原缺陷**：`isSavedAndClean` 与保存成功标记仅对比内容指纹（fingerprint），未绑定上下文（`sessionId`、`identity`、`userId`、`generation`）。在内容不变但切换会话/身份/用户/组件重新挂载时，出现虚假 clean，阻断了向新上下文的真实保存。
   - **修复**：在 `useToolWorkbenchSave.ts` 中引入结构化 `SavedContextMarker`（绑定 `fingerprint`, `sessionId`, `identity`, `userId`, `generation`）。`isSavedAndClean` 与 `saveWorkbenchVersion` 防重检查严格校验上下文一致性，4 项负向上下文变更均返回 `isSavedAndClean === false` 并触发真实的 GET/POST 请求。`resetSaveState()` 正确清除上下文标记。

2. **Bugset 2: 审查工具双报告独立保存状态（MaterialReviewTool.vue）**
   - **原缺陷**：材料审阅与合同审查共用同一个输入级指纹与单一保存 helper，保存其中一份报告后会将双报告均标记为“已保存”并禁用另一份保存按钮；指纹未绑定真实报告内容/模型/提示词；保存时使用了当前 UI 下拉框模型而非实际生成模型。
   - **修复**：
     - 为材料审阅分析（`material`）与合同审查（`contract`）实例化独立的 `materialWorkbenchSave` 与 `contractWorkbenchSave` 助手。
     - 分别建立 `materialFingerprint` 与 `contractFingerprint` 计算属性，指纹深度绑定实际产出字段（`isAi`、`model`、`provider_id`、`notice`、`law_notice`、`summary`、`findings`、`next_steps`、`evidence_outline`、`sources`）。
     - 维护独立的 `isMaterialSavedClean` 与 `isContractSavedClean`，工具级 `isDirty` 保持为 true 直至**所有当前已生成的报告均已保存**；任一报告重新生成或内容变更仅使对应报告变为未保存状态。
     - 独立绑定各报告保存按钮的禁用与文本展示，`onSaveToCase` 中精准保留报告实际生成的 `model (provider_id)`，不被当前 UI 下拉框所篡改。

所有修改严格限定在前端：
- `frontend/src/composables/useToolWorkbenchSave.ts`
- `frontend/src/components/tools/MaterialReviewTool.vue`
- `frontend/tests/tool-save-context.test.mjs`（新建专用测试用例）

---

## 2. 自动化测试与红绿验证

### 2.1 新建专项测试：`frontend/tests/tool-save-context.test.mjs`

涵盖 7 项核心场景用例：
1. `sessionId` 变更但指纹相同：旧标记失效，向新会话发送真实 POST。
2. `identity` 变更（登出）：旧标记失效，保存请求正确触发认证拦截与登录请求。
3. `userId` 变更（切换账号）：旧标记失效，向新用户执行真实保存。
4. `generation` 变更（组件刷新/重挂载）：旧标记失效，执行新的真实保存。
5. `resetSaveState`：显式重置后已保存标记被完全清空。
6. `MaterialReviewTool` 双报告独立指纹与保存生命周期：生成两份报告 -> 保存材料报告（材料 clean，合同仍未保存，工具仍 dirty） -> 保存合同报告（两份均 clean，工具变为 clean） -> 重新生成材料报告（材料变为未保存，合同保持 clean，工具重新 dirty） -> 变更 `next_steps` 触发真实 POST。
7. 生成模型溯源保真：即使当前 UI 下拉框切换为其他模型，保存材料/合同报告时正文与标题均正确记录生成时的真实模型名与服务商 ID。

**测试执行输出**：
```
✔ useToolWorkbenchSave: context binding - sessionId change with identical fingerprint is not clean and triggers real POST to new session (849.1921ms)
✔ useToolWorkbenchSave: context binding - identity change invalidates clean state and triggers auth rejection (0.6954ms)
✔ useToolWorkbenchSave: context binding - userId change with identical fingerprint invalidates clean state and executes new POST (0.7747ms)
✔ useToolWorkbenchSave: context binding - generation change with identical fingerprint invalidates clean state and executes new POST (1.2044ms)
✔ useToolWorkbenchSave: context binding - resetSaveState clears saved marker (0.2733ms)
✔ MaterialReviewTool: independent fingerprints and saved states for material vs contract reports (11.5454ms)
✔ MaterialReviewTool: preserves generation model name on AI report save instead of current activeModelLabel (0.8592ms)
ℹ tests 7
ℹ suites 0
ℹ pass 7
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 1200.3835
```

### 2.2 回归测试：`frontend/tests/tool-saving.test.mjs`

验证既有 19 项用例无任何回归：
```
✔ useToolWorkbenchSave: rejects save when no active owned session exists (1170.8482ms)
✔ useToolWorkbenchSave: rejects save when unauthenticated and triggers login request (0.2086ms)
✔ useToolWorkbenchSave: rejects body > 12000 chars without truncating and suggests download (0.2024ms)
✔ useToolWorkbenchSave: reads workbench then creates version with CAS info and prevents duplicate submission (3.1206ms)
✔ useToolWorkbenchSave: CAS 409 preserves content and suggests refresh without auto-retry overwrite (0.7272ms)
✔ useToolWorkbenchSave: session switch during pending request invalidates write and does not claim success (0.3305ms)
✔ CaseWorkbenchModal: tab label is updated to 已保存文书与分析 and renders version actions (9.9237ms)
✔ DocumentDraftTool: clearly labels free template vs AI drafting banner (1.9426ms)
✔ MaterialReviewTool: contains Save-to-case entry and handles timeout error without blaming config (3.1471ms)
✔ MaterialCrosscheckTool: contains Save-to-case entry and handles timeout error without blaming config (2.0348ms)
✔ DocumentComparisonTool: contains Save-to-case entry and handles timeout error without blaming config (2.0282ms)
✔ PracticalSkillTool: renders and includes negotiation and skill workflows (1.9145ms)
✔ App.vue leave-tool modal contains clear save path and button guidance (1.1612ms)
✔ useToolWorkbenchSave: rejects user long title > 80 chars without silently truncating (0.8336ms)
✔ useToolWorkbenchSave: helper guard blocks repeated calls with same fingerprint post-success (1.0231ms)
✔ useToolWorkbenchSave: distinguishes version_limit, workbench_size_limit, and schema errors on 422 (1.2943ms)
✔ PracticalSkillTool: error/notice visible on results and edited negotiation draft is persisted (1.0763ms)
✔ DocumentDraftTool: applyRecover preserves historical provenance without claiming template or AI (0.495ms)
✔ http.js: provider_invalid_output neutral message is used and provider_configuration remains separate (0.4608ms)
ℹ tests 19
ℹ suites 0
ℹ pass 19
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 1522.1631
```

---

## 3. TypeScript 类型检查与构建验证

### 3.1 类型检查 (`npm run typecheck`)

执行 `vue-tsc --noEmit`，零报错零警告：
```
Exit Code: 0
```

### 3.2 生产打包构建 (`npm run build`)

执行 `vue-tsc --noEmit && vite build`：
```
vite v8.3.5 building client environment for production...
transforming...
✓ 1957 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                         0.67 kB │ gzip:   0.44 kB
dist/assets/index-YUltLDtW.css          4.43 kB │ gzip:   1.77 kB
dist/assets/UserMessage-v93tXUxY.css   21.63 kB │ gzip:   3.77 kB
dist/assets/PreviewApp-BELB1lFW.css    33.92 kB │ gzip:   5.39 kB
dist/assets/App-Cw8Tmv1P.css          234.39 kB │ gzip:  33.04 kB
dist/assets/documentDocx-DFLJ6qmH.js    8.42 kB │ gzip:   2.70 kB
dist/assets/UserMessage-DL9KKlUY.js    30.34 kB │ gzip:  10.97 kB
dist/assets/index-BrbA1cRd.js          81.78 kB │ gzip:  32.14 kB
dist/assets/PreviewApp-DlMZyls_.js    117.07 kB │ gzip:  28.92 kB
dist/assets/App-2Qgqb057.js           637.22 kB │ gzip: 178.36 kB

✓ built in 661ms
Exit Code: 0
```
`frontend/dist` 产物已刷新就绪，供 Root 端到端浏览器测试直接使用。

---

## 4. 边界与安全性确认

- [x] **纯前端实现**：未对后端任何 Python 文件或接口定义进行变更。
- [x] **零破坏性影响**：未停止或重启 8000 端口服务，未操作真实用户数据库或泄露敏感配置。
- [x] **端到端测试保真**：未修改 `tests/e2e/test_v2_tool_case_saving.py`。
- [x] **完备保留历史改动**：Task 439、Task 438 及先前的 CAS、脏状态防丢与快照机制完全保留。
- [x] **无未经授权的操作**：未执行 git commit / push / deploy。
