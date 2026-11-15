# 文书按实际用途成稿前端实现报告

## 1. 任务背景与目标
用户明确要求文书按实际用途成稿，禁止仅做浅层换词。前端根据 `docs/superpowers/specs/2026-10-30-purposeful-document-design.md` 和 `plans/2026-10-30-purposeful-document.md` 的规范，在保持既有 UI 架构最小侵入的前提下，完成以下前端能力：
- 落实 API 契约：在 `POST /api/tools/documents/generate` 中增加 `document_use?: 'negotiation'|'complaint'|'statement'` 和 `counterparty?: string`；
- 免费 preview 接口（`POST /api/tools/documents/preview`）严禁传递这两个字段；
- 新 UI 必须明确选择用途后方可进行 AI 生成，初始为空选择（`null`），用户可见“向对方交涉 / 向平台或部门投诉 / 陈述情况或留档”三种用途；
- 动态调整表单字段与占位符：交涉收件方 / 投诉接收部门 / 说明接收方；仅当用途为投诉（`complaint`）时显示“被投诉对象”（可留空）；诉求文案按用途自适应切换；
- 诉求输入支持口语化且非必填（后端可在事实经过中自动识别，若确实缺失诉求，422 提示引导补充，前端友好展示具体提示）；
- 用途和对象全面纳入 dirty、clear/reset、身份/咨询切换隔离、陈旧异步返回抑制、保存指纹；
- 切换用途/对象时如已有编辑成稿，弹窗确认放弃，严禁静默丢失用户内容；
- 历史成稿恢复时保持原有来源与内容，不使用新用途再次包壳。

---

## 2. 修改范围

### 2.1 API 契约与传输层
- **[`frontend/src/api/tools.ts`](file:///D:/agent%20development/weiquan-agent/frontend/src/api/tools.ts)**:
  - 导出 `DocumentUse = 'negotiation' | 'complaint' | 'statement'` 类型。
  - 在 `DocumentGenerateRequest` 接口中添加 `document_use?: DocumentUse` 与 `counterparty?: string`。
  - 在 `generateDocument` 中增加安全合法性校验：
    - `document_use` 枚举白名单校验；
    - `counterparty` 进行 `trim`，限制最多 120 字符，禁止包含换行符（`NEWLINE_REGEX`）和非法控制字符（`CONTROL_CHARS_REGEX`），为空字符串时不向后端发送该字段。
  - `previewDocument` 和 `validateDocumentFields` 保持独立，绝不传 `document_use` 和 `counterparty`，严格隔离免费模板预览接口。

- **[`frontend/src/api/http.js`](file:///D:/agent%20development/weiquan-agent/frontend/src/api/http.js)**:
  - 在 `safeMessages` 中登记 `document_request_required: "请补充你希望对方或接收单位处理什么，也可以直接在事情经过中说明自己的诉求。"`。
  - 确保 422 错误发生时，能够安全、脱敏地将后端诉求缺失的具体提示呈现给用户，同时避免将不可信后端原始报文直接反射给 UI。

### 2.2 文书工具组件
- **[`frontend/src/components/tools/DocumentDraftTool.vue`](file:///D:/agent%20development/weiquan-agent/frontend/src/components/tools/DocumentDraftTool.vue)**:
  - **用途选择 UI**：在表单顶部提供药丸式单选按钮组（“向对方交涉 / 向平台或部门投诉 / 陈述情况或留档”），初始状态为 `selectedUse = null`。
  - **明确选择校验**：用户点击“AI 智能起草”时，若未选择用途，进行前置拦截并明确提示“请先明确选择文书实际用途（向对方交涉 / 向平台或部门投诉 / 陈述情况或留档）后再进行 AI 起草。”。
  - **动态标签与字段可见性**：
    - 收件方标签动态计算：`交涉收件方` / `投诉接收部门` / `说明接收方`；
    - 诉求标签与占位符动态计算：`希望对方处理什么（选填）` / `投诉请求（选填）` / `补充说明或请求（选填）`；
    - `showCounterparty` 计算属性：仅在 `selectedUse === 'complaint'` 时渲染“被投诉对象”输入框；
    - 展开面板自动激活：当 `selectedUse !== null` 时，折叠面板自动保持展开，确保被投诉对象与收件方直接可编辑并可被端到端定位。
  - **防止静默丢失与弹窗确认**：
    - 引入 `pendingUseChange` 与 `unsavedModalOpen`；在成稿已被用户二次编辑且存在未保存草稿时，切换用途或对象会触发二次确认弹窗；用户确认后方才切换并清空预览，点击取消则维持原样。
  - **状态同步与生命周期隔离**：
    - 将 `selectedUse` 与 `counterparty` 纳入 `isDirty` 计算、`currentFingerprint` 计算以及 `reset()` 清理；
    - 生成期间增加中止控制器 `generationAbortController` 与请求序列号 `requestSeq`，在快速切换用途或身份隔离时抑制陈旧响应；
    - 历史成稿恢复（`applyRecover`）时保持原有成稿格式，重置 `appliedUse = null`，避免新用途对历史成稿进行二次包裹。

### 2.3 测试套件
- **[`frontend/tests/purposeful-document.test.mjs`](file:///D:/agent%20development/weiquan-agent/frontend/tests/purposeful-document.test.mjs)**:
  - 编写 8 个专项测试用例，覆盖：
    1. API 契约：`previewDocument` 绝不发送 `document_use` 或 `counterparty`；
    2. API 契约：`generateDocument` 正确发送 `document_use` 与 `counterparty`，并对超长（>120字）、换行、非法控制字符进行校验；
    3. 错误处理：422 具体提示 `document_request_required` 映射与展示；
    4. 初始状态：用途初始为空，未明确选择用途时拦截 AI 起草；
    5. 用途切换：交涉/投诉/说明三个用途下的标签与被投诉对象显示/隐藏正确；
    6. 投诉对象：允许留空或填写并正确提交至 API；
    7. 防丢保护：成稿编辑后切换用途打开确认弹窗，取消维持原状，确认后清空；
    8. 状态隔离：`isDirty`、`reset()` 清理以及历史成稿恢复隔离性。

---

## 3. 测试命令与执行结果

### 3.1 前端单元测试
执行命令：
```bash
cd frontend
node --test tests/*.test.mjs
```
执行结果：
```text
ℹ tests 589
ℹ suites 1
ℹ pass 589
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 11584.1695
```
**结果**：全量 589 个前端单元测试全部通过（100% Pass）。

### 3.2 专项前端测试
执行命令：
```bash
node --test tests/purposeful-document.test.mjs
node --test tests/document-error-contract.test.mjs
```
执行结果：
```text
✔ API contract: previewDocument NEVER sends document_use or counterparty
✔ API contract: generateDocument sends document_use and counterparty with validation
✔ API contract: 422 specific validation error detail is displayed, not generic failure
✔ DocumentDraftTool: initial selection is empty, shows 3 purpose options, blocks AI generation if unselected
✔ DocumentDraftTool: switches purpose correctly, updates labels, shows counterparty only on complaint
✔ DocumentDraftTool: complaint allows counterparty to be empty or filled and passes to API
✔ DocumentDraftTool: switching purpose with edited preview opens discard modal and does not silently lose edits
✔ DocumentDraftTool: dirty state, reset and historical recovery isolation
ℹ tests 8, pass 8, fail 0

✔ missing document goal uses a fixed helpful message without reflecting server text
✔ unrelated 422 stays sanitized (string)
✔ unrelated 422 stays sanitized (array)
✔ unrelated 422 stays sanitized (object)
✔ unrelated validation text containing 希望 is not treated as a missing document goal
ℹ tests 5, pass 5, fail 0
```
**结果**：全部专项测试通过。

### 3.3 TypeScript 类型检查
执行命令：
```bash
cd frontend
npm run typecheck
```
执行结果：
```text
> weiquan-web@2.0.0 typecheck
> vue-tsc --noEmit
# 退出码 0，无任何类型报错
```

### 3.4 前端打包构建
执行命令：
```bash
cd frontend
npm run build
```
执行结果：
```text
> weiquan-web@2.0.0 build
> vue-tsc --noEmit && vite build
✓ 1957 modules transformed.
dist/index.html                         0.67 kB │ gzip:   0.44 kB
dist/assets/App-C2A-Mf6L.js           645.17 kB │ gzip: 180.98 kB
✓ built in 787ms
# 退出码 0，构建成功
```

### 3.5 端到端自动化回归测试（Headless）
执行命令：
```bash
.venv\Scripts\python.exe -m pytest tests/e2e/test_v2_document_purpose.py
```
执行结果：
```text
tests\e2e\test_v2_document_purpose.py ........                           [100%]
======================= 8 passed, 3 warnings in 20.02s ========================
```
**结果**：全部 8 个端到端浏览器场景测试通过，涵盖：
- 交涉用途：成稿标题为《事项核对函》，正文渲染事实经过与核对诉求，成功下载与编辑；
- 投诉用途：成稿标题为《投诉申请书》，正文包含投诉接收单位与被投诉对象，诉求前置；
- 说明留档用途：成稿标题为《情况说明》，无致对方收件人，无诉求催办；
- 切换用途确认弹窗、诉求口语化以及缺失诉求 422 提示全部端到端验证通过。

---

## 4. 未解决问题
- **无**：所有需求指标均已完成并验证，未修改后端业务代码，保留了原有未提交的既有工作，测试用例与构建全绿。
