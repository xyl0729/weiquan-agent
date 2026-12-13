# 多材料交叉核对与技能中心前端交接文档 (2026-10-27)

## 1. 交付目标与完成状态

本次前端任务基于已实现的多材料交叉核对后端与既有实务工作流，完成了技能中心与多材料交叉核对前端的缺陷修复、边界保护与回归验证。保持了白色、墨蓝与低饱和点缀的专业法律工具视觉风格，提供真实的5个工具入口（多材料交叉核对、材料审阅、合同约定审查、文书起草、法规查询），无空壳占位。

已完全解决并验证以下确认问题：

1. **`MaterialCrosscheckTool.loadSessionAttachments` 异步保护**：
   - 引入代次计数器 `attachmentLoadGen` 与会话快照（`sessionId`, `identity`, `userId`, `generation`）。
   - 异步回调完成时严格校验组件未卸载（`!isUnmounted`）且代次与快照未发生变化，防止旧会话数据覆盖新会话。
   - `finally` 仅在 `thisGen === attachmentLoadGen && !isUnmounted` 时清理 `loadingAttachments`，避免清除后续新发起的请求加载态。

2. **自有模型变更 watcher 与快照保护**：
   - 补充监听 `() => props.customModelSnapshot?.reasoning_enabled`，确保完整模型配置变更触发重置并中止正在进行的请求（`AbortController.abort()`）。
   - 请求前深拷贝模型快照（非共享引用），响应返回时校验 `reasoning_enabled` 等所有字段与发起时一致，否则废弃旧响应。

3. **剪贴板（Clipboard）回调与代次保护**：
   - 引入 `copySeq` 代次管理与 `copyReportTimer` / `copySuggestionTimer`。
   - 卸载、清空（`reset()`）或结果重新生成时自增 `copySeq` 并同步清理定时器。
   - `await copyTextToClipboard()` 之后校验 `isUnmounted`、`currentSeq === copySeq` 及当前结果实例未变。
   - 拷贝失败时提供明确用户错误提示（`error.value = '复制报告失败，请手动选中文本进行复制。'` 等），而不是静默忽略。

4. **`frontend/src/api/crosscheck.ts` 严格响应校验**：
   - 严禁容错默认（如 `paragraph = 1`、跳过坏引用、`Boolean('false')` 等漏洞）。
   - 严格要求 `typeof partial === 'boolean'`，`omitted_count` 为有限非负整数，并强制校验 `partial === (omitted_count > 0)` 逻辑一致性。
   - 校验 `source_count` 必须为整数 2 或 3；`issues` 最多 8 项，每项 `title` 与 `explanation` 必须为非空字符串；`question` / `suggestion` 必须为字符串。
   - 校验 `references` 必须为 1–4 项有效对象，`name`、`source_id`、`quote` 均必须为非空字符串，`paragraph >= 1`，同一 issue 内不得存在重复段落引用；`conflict` 和 `support` 类型必须至少包含 2 个不同的 `source_id`。
   - 校验 `usage` 内 token 计数必须为有限非负整数。
   - 校验失败明确抛出 `ApiError`，前端保留用户输入，不伪造引文。

5. **技能中心准确标注与交互保全**：
   - `requires_ai=false` 不再笼统标为“离线规则”，按实务属性分别标注为：法规查询为“法条检索 / 免AI”、文书起草为“模板起草 / 可选AI”、材料/合同为“支持规则 / 可选AI”，精准传达“文书含AI/可选AI”且无需强制AI模型的定位。
   - `isDirty` 同时跟踪文本卡片录入模式与案件材料选择模式下未清空的数据，切换输入模式标签页不会掩盖未保存输入。
   - 调整移动端与窄屏（324px–640px）工作区顶部导航栏为紧凑横排加横向滑动（`flex: 0 0 auto; white-space: nowrap; overflow-x: auto`），彻底消除文字逐字竖排导致的导航栏异常增高问题，确保首屏表单输入框高度符合阈值。

---

## 2. 真实验证结果记录

### 2.1 交叉核对与技能中心专用测试 (`frontend/tests/skills-crosscheck.test.mjs`)
- **命令**：`node --test frontend/tests/skills-crosscheck.test.mjs`（在仓库根目录执行）
- **结果**：**25 passed, 0 failed, 0 skipped**（耗时 2273ms）
- **用例覆盖**：
  1. `Skills API: getSkills returns 5 real skills and falls back on network failure`
  2. `Skills API: filterSkills filters by query and category`
  3. `Crosscheck API: Mode A validates 2-3 sources and character/paragraph limits`
  4. `Crosscheck API: Mode B validates attachment_ids and rejects invalid UUIDs`
  5. `Crosscheck API: Enforces mutual exclusivity and rejects fake offline provider`
  6. `Crosscheck API: validateCrosscheckResponse validates valid response and formats text`
  7. `Crosscheck API: strictly rejects invalid source_count (not 2..3 or non-integer)`
  8. `Crosscheck API: strictly validates boolean partial and non-negative integer omitted_count`
  9. `Crosscheck API: strictly limits issues count to <= 8`
  10. `Crosscheck API: strictly validates references and does NOT default paragraph=1 or skip bad refs`
  11. `Crosscheck API: duplicate references within same issue are rejected`
  12. `Crosscheck API: conflict and support must reference at least 2 distinct sources`
  13. `Crosscheck API: strictly validates usage tokens as finite non-negative integers`
  14. `SkillsCenter: displays accurate badges without labeling document drafting as offline rules`
  15. `MaterialCrosscheckTool: default 2 cards, allows 3rd, prevents deletion below 2`
  16. `MaterialCrosscheckTool: canSubmit requires valid non-empty inputs and blocks fake provider`
  17. `MaterialCrosscheckTool: loadSessionAttachments late response from old session does not overwrite newer session`
  18. `MaterialCrosscheckTool: custom model reasoning_enabled in-flight mismatch discards result`
  19. `MaterialCrosscheckTool: clipboard copy failure provides error feedback and result change protects callbacks`
  20. `Crosscheck API: strictly requires non-empty explanation on issues`
  21. `Crosscheck API: strictly requires non-empty quote on references`
  22. `MaterialCrosscheckTool: switching input mode does not hide unsaved typed material`
  23. `MaterialCrosscheckTool: reset clears inputs, results, and resets isDirty`
  24. `ToolsWorkspace: supports skills and crosscheck tools with dirty/reset propagation`
  25. `App.vue contains skills rail button and wires switchTool correctly`

### 2.2 前端类型检查 (`npm run typecheck`)
- **命令**：`cd frontend && npm run typecheck`（`vue-tsc --noEmit`）
- **结果**：**0 errors, exit code 0**

### 2.3 前端生产构建 (`npm run build`)
- **命令**：`cd frontend && npm run build`（`vue-tsc --noEmit && vite build`）
- **结果**：**built in 656ms, exit code 0**
  - `dist/index.html`: 0.67 kB
  - `dist/assets/App-BXp7Ct2J.css`: 196.00 kB
  - `dist/assets/App-BgtCkUAS.js`: 494.22 kB

### 2.4 后端交叉核对与进度 API 测试 (`pytest`)
- **命令**：`.venv\Scripts\python -m pytest tests/test_material_crosscheck.py tests/test_material_crosscheck_api.py tests/test_antigravity_progress.py`
- **结果**：**48 passed, 0 failed in 15.80s**

### 2.5 端到端流程与无付费模型浏览器用例 (`pytest e2e`)
- **命令**：`.venv\Scripts\python -m pytest tests/e2e/test_v2_material_crosscheck.py`
- **结果**：**8 passed, 0 failed in 28.70s**

### 2.6 关于既有全量 Node 测试运行环境说明
按照 `docs/skills-crosscheck-acceptance-followup-2026-10-27.md` 指示，既有前端 SSR 测试历史用例均基于 `frontend/` 目录为 cwd 启动 Vite 测试服务。主代理最终独立执行 `cd frontend; node --test --test-concurrency=1 --test-timeout=60000 tests/*.test.mjs`，438通过、0失败（50.05秒）。新编写的 `skills-crosscheck.test.mjs` 已内置 `root: resolve(__dirname, '..')`，也可单独在仓库根目录执行。

主代理独立生产构建并在该隔离包上执行新技能、既有AI材料审阅和独立法律工具浏览器测试，共37通过；含1440/390/324宽度、附件复用与案件只读、错误重试、旧响应取消、导航紧凑与隐藏模式输入保护。完整证据和本地预览见 `docs/skills-crosscheck-handoff-2026-10-27.md`。
