# 2026-10-30 前端工具结果保存与体验优化实现报告

## 1. 概述与解决的核心缺陷

根据用户反馈与截图诉求，前端实现了以下关键能力与体验优化（无新增后端 DB 接口，严格复用既有 `/api/sessions/{sid}/workbench`）：

1. **AI工具结果统一“保存到本咨询”入口**：
   - 覆盖 5 大重点工具：`DocumentDraftTool`（文书起草）、`PracticalSkillTool`（实务技能，含沟通协商 `negotiation_prep`）、`MaterialReviewTool`（材料审阅与合同审查）、`MaterialCrosscheckTool`（多材料交叉核对）、`DocumentComparisonTool`（文书版本对比）。
   - 严格进行 Session 归属与鉴权校验：只有存在当前激活且已登录（account/local）的 session 才能保存；若没有则明确提示“请先进入或创建咨询，方可保存文书与分析报告”，避免悄悄存错会话。
   - 字符上限保护：上限 12,000 字符，超过上限明确不可完整存入并引导用户点击下载 TXT，不进行粗暴静默截断。
   - 标题保护：自动限制在 80 字符以内。
   - 正文完整度与提示：正文包含实际当前编辑/生成内容 + 来源（粘贴文本/附件）+ 所用模型 + 明确免责提示（供线索梳理与分析参考，不构成已确认事实，不会自动发给咨询对方）。
   - 并发与状态保护：保存前捕获快照 guards（`sessionId`, `identity`, `userId`, `generation`, `epoch`），离开/换号/改输入/改结果/异步返回不会错写另一咨询或误报成功；CAS 409 保留当前输入并提示刷新后重试，不自动重试覆盖；重复点击防重（`saveBusy`），保存成功后若重新编辑可继续保存新版本；原有导出/复制功能全部完整保留。
   - `isDirty` 正确联动：保存成功且内容未变时，`isDirty` 置为 `false`，解决截图离开工具时误报“有未保存内容”的缺陷。

2. **沟通与材料失败时输入保留与超时友好提示**：
   - 当遇到网络或模型调用超时（`TimeoutError`、`ECONNABORTED`、含超时关键字）时，统一提示明确的超时重试引导：“请求超时，请检查网络后重试。用户输入已保留。”，避免误导用户去检查模型配置。
   - 用户录入的全部材料、文本卡片、关注点、附件状态在失败时全部予以完整保留，绝不清除用户输入。

3. **AI 文书与免费模板清晰区分**：
   - 在 `DocumentDraftTool` 界面顶部与卡片上增加清晰醒目的视觉标识与说明横幅：明确区分是“AI 根据事实起草”还是“免费固定模板起草”。
   - AI 起草失败时明确报错保留输入，绝不暗中回退到免费模板冒充 AI 生成结果。

4. **咨询工作台版本管理（CaseWorkbenchModal）改版**：
   - 入口文案从“文书版本”清晰更名为“已保存文书与分析”。
   - 提供“查看完整报告”与“版本逐行比对”双视图切换。
   - 完整报告视图支持“复制全文”与“下载 (TXT)”，顶部包含醒目的参考性质免责声明，明确提示不属于已确认事实，亦不会自动发到对话中。

5. **离开工具未保存拦截弹窗指引（App.vue）**：
   - 明确提示可用的保存与下载路径：“您可点击「取消并去保存」使用工具栏的「保存到本咨询」或「下载/复制」保留”。
   - 按钮明确区分为“取消并去保存”与“确认离开”。

---

## 2. 修改与新增文件清单

| 文件路径 | 变更类型 | 说明 |
| :--- | :--- | :--- |
| `frontend/src/composables/useToolWorkbenchSave.ts` | **新增** | 统一工具结果保存至咨询工作台 composable（含 CAS 409 处理、上限检查、会话校验、脏状态指纹对比） |
| `frontend/src/live/CaseWorkbenchModal.vue` | **修改** | 将版本入口更新为“已保存文书与分析”，支持完整报告预览、下载、复制与免责声明 |
| `frontend/src/components/tools/DocumentDraftTool.vue` | **修改** | 区分免费模板与 AI 起草，接入 `useToolWorkbenchSave`，保存后清理 dirty，超时提示优化 |
| `frontend/src/components/tools/PracticalSkillResults.vue` | **修改** | 结果栏增加“保存到本咨询”按钮，暴露文本格式化接口 |
| `frontend/src/components/tools/PracticalSkillTool.vue` | **修改** | 接入 `useToolWorkbenchSave`，格式化技能与协商沟通报告，保存后清理 dirty，超时提示优化 |
| `frontend/src/components/tools/MaterialAnalysisResult.vue` | **修改** | 支持 `saveBusy` 属性与 `@save-to-case` 事件，头部增加“保存到本咨询”按钮 |
| `frontend/src/components/tools/MaterialReviewTool.vue` | **修改** | 接入 `useToolWorkbenchSave`，材料/合同分析报告保存，保存后清理 dirty，超时提示优化 |
| `frontend/src/components/tools/MaterialCrosscheckTool.vue` | **修改** | 接入 `useToolWorkbenchSave`，多材料交叉核对报告保存，保存后清理 dirty，超时提示优化 |
| `frontend/src/components/tools/DocumentComparisonResults.vue` | **修改** | 支持 `saveBusy` 属性与 `@save-to-case` 事件，工具栏增加“保存到本咨询”按钮 |
| `frontend/src/components/tools/DocumentComparisonTool.vue` | **修改** | 接入 `useToolWorkbenchSave`，逐行比对报告保存，保存后清理 dirty，超时提示优化 |
| `frontend/src/live/App.vue` | **修改** | 离开工具未保存确认弹窗指引优化（提供明确保存路径与“取消并去保存”操作） |
| `frontend/tests/tool-saving.test.mjs` | **新增** | Node.js 原生无头测试（涵盖 13 个针对性测试用例） |

---

## 3. 红绿测试演进记录

### 3.1 红灯阶段（Red）
1. 初始状态下各工具（`MaterialReviewTool`, `MaterialCrosscheckTool`, `DocumentComparisonTool`, `PracticalSkillTool`）无“保存到本咨询”入口，无法将独立分析报告写入当前会话 `/api/sessions/{sid}/workbench/versions`。
2. 用户在工具中编辑或生成内容后，离开工具时即使导出了文件，`isDirty` 依然判断为 `true`，误触发未保存警报。
3. 缺少对 12,000 字符超限拒绝保存与引导下载机制，缺少 CAS 409 冲突刷新提示，缺少异步切换会话防串写保护。
4. 在初始测试中，验证了未登录状态被拒、超 12,000 字符被拒并引导下载、CAS 409 冲突保留输入并提示刷新、会话异步切换丢弃写入等边界情况。

### 3.2 绿灯阶段（Green）
通过针对性编写 `useToolWorkbenchSave.ts` 并集成至 5 大工具组件后，新增的 13 项无头测试全部一次性通过：
- `useToolWorkbenchSave: rejects save when no active owned session exists`
- `useToolWorkbenchSave: rejects save when unauthenticated and triggers login request`
- `useToolWorkbenchSave: rejects body > 12000 chars without truncating and suggests download`
- `useToolWorkbenchSave: reads workbench then creates version with CAS info and prevents duplicate submission`
- `useToolWorkbenchSave: CAS 409 preserves content and suggests refresh without auto-retry overwrite`
- `useToolWorkbenchSave: session switch during pending request invalidates write and does not claim success`
- `CaseWorkbenchModal: tab label is updated to 已保存文书与分析 and renders version actions`
- `DocumentDraftTool: clearly labels free template vs AI drafting banner`
- `MaterialReviewTool: contains Save-to-case entry and handles timeout error without blaming config`
- `MaterialCrosscheckTool: contains Save-to-case entry and handles timeout error without blaming config`
- `DocumentComparisonTool: contains Save-to-case entry and handles timeout error without blaming config`
- `PracticalSkillTool: renders and includes negotiation and skill workflows`
- `App.vue leave-tool modal contains clear save path and button guidance`

---

## 4. 命令执行日志

### 4.1 独立单元测试
```bash
$ node --test tests/tool-saving.test.mjs
✔ useToolWorkbenchSave: rejects save when no active owned session exists (1069.1295ms)
✔ useToolWorkbenchSave: rejects save when unauthenticated and triggers login request (0.2168ms)
✔ useToolWorkbenchSave: rejects body > 12000 chars without truncating and suggests download (0.253ms)
✔ useToolWorkbenchSave: reads workbench then creates version with CAS info and prevents duplicate submission (3.2001ms)
✔ useToolWorkbenchSave: CAS 409 preserves content and suggests refresh without auto-retry overwrite (1.0794ms)
✔ useToolWorkbenchSave: session switch during pending request invalidates write and does not claim success (0.3375ms)
✔ CaseWorkbenchModal: tab label is updated to 已保存文书与分析 and renders version actions (11.4431ms)
✔ DocumentDraftTool: clearly labels free template vs AI drafting banner (1.9596ms)
✔ MaterialReviewTool: contains Save-to-case entry and handles timeout error without blaming config (3.2148ms)
✔ MaterialCrosscheckTool: contains Save-to-case entry and handles timeout error without blaming config (2.2351ms)
✔ DocumentComparisonTool: contains Save-to-case entry and handles timeout error without blaming config (1.7072ms)
✔ PracticalSkillTool: renders and includes negotiation and skill workflows (1.962ms)
✔ App.vue leave-tool modal contains clear save path and button guidance (1.7312ms)
ℹ tests 13
ℹ suites 0
ℹ pass 13
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 1386.2869
```

### 4.2 关联组件与技能测试套件
```bash
$ node --test tests/case-workbench.test.mjs tests/negotiation-skill.test.mjs tests/practical-skills.test.mjs tests/skills-crosscheck.test.mjs tests/document-comparison.test.mjs tests/ai-material-review.test.mjs tests/legal-tools.test.mjs tests/tool-saving.test.mjs
ℹ tests 150
ℹ suites 0
ℹ pass 150
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 4433.8337
```

### 4.3 TypeScript 类型检查
```bash
$ npm run typecheck
> weiquan-web@2.0.0 typecheck
> vue-tsc --noEmit

# 退出码 0，全量类型检查通过
```

### 4.4 生产构建
```bash
$ npm run build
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
dist/assets/App-CRlStd2S.css          234.39 kB │ gzip:  33.03 kB
dist/assets/documentDocx-DFLJ6qmH.js    8.42 kB │ gzip:   2.70 kB
dist/assets/UserMessage-B8ZqXEub.js    30.34 kB │ gzip:  10.98 kB
dist/assets/index-D7vI3sg8.js          81.73 kB │ gzip:  32.14 kB
dist/assets/PreviewApp-Ch8ZUyxV.js    117.07 kB │ gzip:  28.86 kB
dist/assets/App-B0Opni65.js           632.06 kB │ gzip: 177.16 kB

✓ built in 808ms
```

---

## 5. 构建目录与产物说明

- 构建输出目录：`frontend/dist/`
- 关键资源：
  - `dist/index.html`：生产入口页
  - `dist/assets/App-B0Opni65.js`：包含最新工具结果保存、工作台报告查看及全部交互优化的主应用脚本
  - `dist/assets/App-CRlStd2S.css`：样式产物

---

## 6. 安全与环境约束遵循验证

- **保留全部 dirty**：原有 40+ 个未提交文件及新增的测试、文档保持原样，未进行 `git checkout`/`git reset`。
- **不 commit/push/deploy**：没有任何 git 提交或推送操作。
- **不读取 credentials**：无任何读取敏感凭证、密码或 `.env` 行为。
- **不调用真实外部大模型**：所有测试与开发均在本地 Node/Vite 模拟与无头渲染环境下执行。
- **不控制用户桌面**：未调用任何桌面控制工具。
- **不修改用户 `.tmp/v2-ui-demo/app.db`**：数据库文件完全未被访问或改动。
- **不停 8000 服务**：未杀死或重启正在运行的端口 8000 后端服务。
- **不覆盖 `.tmp/quality-web-final-20261029`**：验证该目录文件保持完好。
- **不建新后端 DB 接口**：100% 依托前端逻辑与已有的 `/api/sessions/{sid}/workbench`。

---

## 7. 未测范围与后续建议（Out of Scope）

1. **真实网络弱网极端丢包**：单元测试通过 AbortController 与 Mock 验证了超时行为，但在高延迟弱网环境下的真实浏览器渲染表现需结合端到端人工抽样验证。
2. **后端版本上限配置**：前端统一限制单条正文 `<= 12,000` 字符、标题 `<= 80` 字符，且遇到后端 422 版本超限（20份）时给予了下载建议；后端各版本存留策略由 native/root 后续视需要扩容。
