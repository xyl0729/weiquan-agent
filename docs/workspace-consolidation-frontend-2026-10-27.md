# 工作区整合与材料沿用前端实现报告 (2026-10-27)

本文档记录基于设计方案 `docs/workspace-consolidation-design-2026-10-27.md` 与评审记录 `.tmp/workspace-root-review-notes.md` 所完成的前端生产实现细节、共享契约、安全隔离逻辑、测试结果与限制说明。

---

## 1. 涉及与修改文件清单

### 模块与测试文件
1. `frontend/src/utils/workspace-groups.ts`：工作区分组纯函数模块，统一定义5大工作区分组（`materials`、`negotiation`、`documents`、`laws`、`skills`）及各子工具、11项技能卡的归属映射。
2. `frontend/src/utils/shared-material.ts`：纯内存响应式共享材料存储库与契约格式化工具，基于 Vue 3 `shallowRef` 与 `revision` 响应式版本计数器构建，提供深拷贝防护、长度校验（含名称分隔符计长）、非截断拒绝保护以及非文本附件混合整份拒绝逻辑。
3. `frontend/src/components/tools/ReuseMaterialButton.vue`：通用的“沿用上次材料”按钮与覆盖确认对话框（`role="dialog"`），实现 `busy` 状态禁用防护、基于 `getRevision()` 的响应式刷新、点击与二次确认的作用域作用域新鲜度重验。
4. `frontend/tests/workspace-consolidation.test.mjs`：工作区整合与材料沿用专项测试套件（14项测试用例，覆盖严格契约、边界校验、响应式更新、隔离清空、不持久化、分组映射、6按钮导航、取消不丢缓存、busy禁用、混合来源整份拒绝等）。

### 修改的前端组件与页面
1. `frontend/src/live/App.vue`：
   - 最左侧常驻导航栏精简为精确6个 `aria-label` 按钮：`智能咨询`、`材料分析`、`沟通助手`、`文书起草`、`法规查询`、`技能中心`（技能次级）；移除常驻 `文书版本对比`。
   - `requestNew` 修复：移除执行确认前的提前 `sharedMaterialStore.clear()`，用户取消时完整保留当前草稿、附件与共享材料缓存；仅在真正执行新建案件时（`performNewCase`）清空缓存并递增 `toolsGeneration`，覆盖直接新建、二次弹窗确认新建以及 `leave-tool` 确认离开后 pending 新建三条调用路径，且在 `sessionId === null` 时同样显式递增代次与清空。
   - 工具离开弹窗确认后，在重置旧工具前深拷贝捕获当前原始材料快照。
   - 监听身份（`identity`）、当前用户（`currentUserId`）、会话（`sessionId`）、注销登录（`confirmAction('logout')`）等均同步清空材料缓存。
2. `frontend/src/components/tools/ToolsWorkspace.vue`：
   - 去除桌面端顶层重复的主入口切换 Tab，仅在移动端保留带 `.live-mobile-only` 的紧凑切换条。
   - 依据当前主分组展示对应的二级子标签（材料分析5子项、沟通助手2子项、文书起草2子项）。
   - 暴露 `getActiveToolRawSources()` 供父层在切换离开时提取原始输入。
3. `frontend/src/components/tools/PracticalSkillTool.vue`：
   - 接入 `ReuseMaterialButton`，传递 `:busy="busy"` 状态，并在分析结果展示时仍允许沿用替换；
   - `hasExistingContent` 扩展保护隐藏模式输入、已选附件、`focusText` 关注点、已生成分析报告 `result`、以及 `opponentCardId`/`opponentAttachmentId` 对方角色；
   - `applyReusedMaterial`：执行编程式或按钮沿用时，必须立即调用 `invalidateCurrentResult()` 中止在途分析请求并清空旧报告，清空关注点 `focusText` 与对方角色；
   - 附件处理：支持 `status === 'confirmed'` 或 `status === 'bound'`，导出包含 `id`、`original_name` 与 `confirmed_text`；目标工具初始未加载附件时先异步加载并添加作用域守卫（防止异步期间会话切换）；要求所有已选附件必须在当前案件确认附件中完整匹配，严禁部分匹配静默丢弃；若全部来源具备文本（含附件确认原文），可完整复制为卡片模式（`cards`）录入，不带角色且不调用模型。
4. `frontend/src/components/tools/MaterialReviewTool.vue`：
   - 接入 `ReuseMaterialButton`，传递 `:busy="reviewBusy || contractReviewBusy || uploadBusy"` 状态；
   - `hasExistingContent` 综合保护粘贴文本、上传附件、关注点、审阅结果及合同审查结果；
   - 沿用时使旧审阅结果与关注点失效；支持 `confirmed` 与 `bound` 附件；导出包含 `confirmed_text`；
   - 严禁混合文本与附件时静默丢弃附件，无法完整导入为单文本审阅时整份拒绝并说明。
5. `frontend/src/components/tools/MaterialCrosscheckTool.vue`：
   - 接入 `ReuseMaterialButton`，传递 `:busy="busy || loadingAttachments"` 状态；
   - `hasExistingContent` 综合保护卡片正文、自定义卡片名称、已选附件、关注点及核对结果；
   - 沿用时使旧核对结果与关注点失效；支持 `confirmed` 与 `bound` 附件；要求核对材料 >= 2 份，严禁部分匹配丢弃材料。
6. `frontend/src/components/tools/DocumentDraftTool.vue`：
   - 在“事实经过（必填）”标题操作栏接入 `ReuseMaterialButton`，传递 `:busy="loading"`；
   - 严格仅代填 `form.facts`（事实经过），绝不代填发函人、收函人、诉求（`form.request`）、金额等字段；
   - `reset()` 修复：工具正常离开/卸载时执行的常规 `reset()` 绝不抹掉刚捕获的共享缓存；仅在用户显式点击重置按钮（`explicitUserReset()`）时清空 `sharedMaterialStore`；
   - `hasExistingContent` 保护全部表单字段、预览结果及预览编辑；超 4000 字整份拒绝，禁止静默截断。
7. `frontend/src/components/tools/DocumentComparisonTool.vue`：
   - 接入 `ReuseMaterialButton`，传递 `:busy="busy"` 状态；
   - `hasExistingContent` 保护前后版文本、附件及对比结果；
   - 沿用时使旧对比结果失效；导出附件时包含 `confirmed_text`。

---

## 2. 共享材料契约与精确行为

### 2.1 契约结构与边界校验
- **结构定义**：
  ```ts
  interface SharedMaterialSource {
    name: string;
    text?: string;
    attachmentId?: string;
  }
  interface SharedMaterialSnapshot {
    identity: string;
    userId: string | null;
    sessionId: string | null;
    generation: number;
    sources: SharedMaterialSource[];
    capturedAt: number;
  }
  ```
- **内容限制**：
  - 仅包含用户提供的原始材料名称（`name`）、原始正文（`text`）或当前案件已确认/绑定附件ID（`attachmentId`）。
  - **绝不包含**：模型生成结果、关注点/争议点、诉求金额/诉求主张、对方角色/信息、API密钥。
- **容量与非静默截断**：
  - 最大源材料数：`sources <= 3`。超过 3 个源直接拒绝保存并提示错误，不截断。
  - 总文本长度：各源文本长度及名称合计 `<= 12000` 字符；名称前缀 `${name}：\n` 及段间分隔符 `\n\n` 均计入总长限制；超过直接整份拒绝，不静默截断。
  - 文书起草导入：事实经过（`facts`）字段最大长度限制 `<= 4000` 字符。超过 4000 字符**明确阻断并提示超限原因**，禁止强制切割拼接为 4000。
  - 混合来源整份拒绝：若材料同时包含文本和非文本附件，在单文本审阅或文书起草等单流工具中，**整体拒绝导入并明确提示**，禁止通过 `filter` 静默丢弃非文本附件。
  - 深拷贝保护：`sharedMaterialStore.get()` 与 `set()` / `captureIfValid()` 均执行结构深拷贝，防止调用方修改对象污染存储。

### 2.2 响应式 Store 与生命周期
- **响应式内存 Store**：
  `createMaterialStore()` 使用 Vue 3 `shallowRef` 保存内部快照，并维护一个 `revision` 响应式版本号。当执行 `captureIfValid`、`set`、`clear` 时版本号递增。`ReuseMaterialButton` 的 `computed` 计算属性依赖 `getRevision()`，即便组件 Props 保持不变，在工具组内切换同实例或执行清空时亦能自动即时响应刷新。
- **离开捕获与防空白覆盖**：
  - 用户从当前工具离开时，父层在重置旧工具前捕获当前原始输入快照。
  - 若源工具当前输入为空白或尚未完整有效，不覆盖上次已保存的有效共享材料缓存。
  - 取消离开不丢失：用户在离开确认或新建确认弹窗中点击取消，保留当前页面与输入，不执行任何重置与清空。
- **内存生命周期与隔离策略**：
  - 纯内存保存：禁止使用 `localStorage`、`sessionStorage`、`IndexedDB`、Cookies。
  - 严格作用域绑定：材料缓存严格绑定 `identity`、`userId`、`sessionId` 以及 `generation`。
  - 清空条件：切换身份、切换用户账号、切换咨询/案件、新建咨询成功（包括直接分支、弹窗确认分支、`leave-tool` pending 新建分支）、注销登录、工具 generation 递增、用户在工具中显式清空。

### 2.3 覆盖确认与安全保护
- **无现有内容**：目标工具所有输入均为空时，点击后直接应用并提示成功，不弹出多余确认框。
- **已有目标内容**：目标工具已有用户输入的文本、附件、关注点、对方角色或已有分析/对比/草稿结果时，`hasExistingContent` 判定为真，弹出覆盖确认对话框（`role="dialog"`）：
  - 点击“取消”：保留目标工具现有全部内容与结果，不进行任何修改；
  - 点击“确认替换”：清空目标工具现有输入、关注点、角色与结果，替换为沿用的材料。
- **二次新鲜度与 busy 检查**：
  - 点击按钮及点击确认替换时，均再次校验 `busy` 状态与当前缓存的作用域与有效性（防止弹窗期间会话被切换或在途请求覆盖）。

---

## 3. 可访问性与导航结构

### 3.1 最左侧常驻导航栏（6 大入口）
`App.vue` 的 `live-icon-rail` 固定包含且仅包含以下 6 个按钮，且 `aria-label` 完全精确：
1. `aria-label="智能咨询"`（`currentView === 'consultation'`）
2. `aria-label="材料分析"`（`currentView === 'tools' && activeTool === 'materials'`）
3. `aria-label="沟通助手"`（`currentView === 'tools' && activeTool === 'negotiation'`）
4. `aria-label="文书起草"`（`currentView === 'tools' && activeTool === 'documents'`）
5. `aria-label="法规查询"`（`currentView === 'tools' && activeTool === 'laws'`）
6. `aria-label="技能中心"`（`currentView === 'tools' && activeTool === 'skills'`）

### 3.2 桌面防重复主入口与技能中心
- 桌面端顶栏不重复渲染主分类入口，仅在左侧 Rail 作为全局主入口。
- 移动端导航切换条添加 `.live-mobile-only` 样式类，确保仅在小屏可见。
- 全部 11 张技能卡在技能中心完整保留，点击均正确跳转至对应工作区主分组并正确高亮左侧导航。

---

## 4. 真实验证与测试结果

### 4.1 Node 自动化测试运行状态
运行命令：在 `frontend` 目录下运行 Node.js 测试套件：
- **专项测试**：`frontend/tests/workspace-consolidation.test.mjs`
  - 结果：**14 / 14 passed (100%)**
  - 覆盖内容：契约纯净性、字符/源上限与分隔符计长、文书 facts 严格导入与 4000 超限拒绝、混合文本与附件非静默丢弃、响应式 store 与 revision 驱动 computed 刷新、深拷贝隔离、生命周期隔离、6 入口 Rail、桌面防重复、新建咨询取消保留/成功清空、busy 禁用保护、文书离开 reset 保留缓存与显式 reset 清空缓存、全模式 `hasExistingContent` 保护等。
- **相关工具专项回归**：
  - `frontend/tests/document-comparison.test.mjs`：**16 / 16 passed**
  - `frontend/tests/practical-skills.test.mjs`：**23 / 23 passed**
  - `frontend/tests/skills-crosscheck.test.mjs`：**25 / 25 passed**
  - `frontend/tests/negotiation-skill.test.mjs`：**14 / 14 passed**
  - `frontend/tests/legal-tools.test.mjs`：**26 / 26 passed**
  - **当前已验证相关测试总计**：**118 / 118 passed**

### 4.2 TypeScript 类型检查与生产构建
- **类型检查**：`npm run typecheck`（`vue-tsc --noEmit`）执行无报错，**0 类型错误**。
- **生产构建**：`npm run build`（`vue-tsc --noEmit && vite build`）执行成功（产物完整生成至 `dist/`）。

---

## 5. 实际边界与限制说明
1. **确认附件归属与状态**：
   沿用材料中的附件仅支持当前案件下状态为 `confirmed` 或 `bound` 的有效附件。若目标工具初始尚未加载附件列表，将进行异步加载并附加会话作用域守卫；若快照中的附件 ID 无法在当前案件中完整匹配，将明确整份拒绝并提示，绝不进行部分匹配丢弃未匹配材料。
2. **确认原文复制为卡片**：
   当附件来源包含已确认原文（`confirmed_text`）时，若无法以附件模式沿用，允许完整复制确认原文为多张文本卡片进入分析，过程中不调用模型、不推测未确认内容。
3. **文书起草输入边界**：
   文书起草仅将原始材料事实导入至 `form.facts`；本操作不写入或从来源材料继承诉求主张（`form.request`）、诉求金额（`form.amount`）、发函人、收函人、期限等字段。用户此前手动填写的其他字段保留，须与新事实一并核对。材料长度超过 4000 字（含名称与分隔符）时整份拒绝导入，不强制截断。
4. **纯前端内存模型**：
   用户刷新浏览器页面将清空材料缓存（符合安全设计要求：禁止跨刷新持久化）。
5. **模型结果隔离**：
   各工具的分析报告、对比差异报告、关注点与对方角色等属于派生结果，不进入共享材料存储。在沿用新材料时，目标工具自动废弃旧报告并中止在途分析请求。

---

## 6. 最终修复与优化说明 (2026-10-28)

本节记录针对端到端验证中发现的 3 处关键遗漏及桌面端交互细节的最终修复：

### 6.1 DocumentComparisonTool 超过2份来源整份拒绝
- **问题**：原实现仅使用 `sources.length >= 2` 简单取 `s0` 与 `s1`，当用户从提供3份材料的工具（如协商沟通准备）离开并尝试在文书对比工具中沿用时，第3份原文被静默丢弃。
- **修复**：
  - 在任何状态变更或 `invalidate` 之前前置校验 `snapshot.sources.length > 2`。
  - 超过2份来源时整份拒绝，并提示明确错误文案：`文书版本对比仅支持1至2份材料，无法自动导入多份材料，请先选择要对比的两份材料。`（包含数字 `2`、`两`、`选择`）。
  - 严禁通过 `slice(0, 2)` 截断丢弃；且在校验未通过时绝不执行任何清空或失效操作，完整保留用户原有录入。

### 6.2 DocumentComparisonTool 单来源导入清理对侧旧输入与禁用提交
- **问题**：原单来源导入仅填充 `before`，若对侧（`after`）留有此前用户输入的旧后版正文或附件，旧内容未被清除，导致“开始对比”按钮误亮起并可能比对无关的旧后版。
- **修复**：
  - 校验通过后，在填充新来源前先统一调用 `invalidateCurrentResult()`，并重置两边的正文（`beforeText = ''`, `afterText = ''`）、附件ID（`null`）、模式（`'text'`）和默认名称。
  - 填充单份来源至 `before`，保证 `after` 保持为空；此时 `canSubmit` 严格返回 `false`，“开始对比”按钮禁用。

### 6.3 App.vue 离开工具超限材料失效与旧缓存清理
- **问题**：在 `confirmAction('leave-tool')` 中，当离开的工具内录入了超限内容（例如双版本各 7000 字，合计 14000 字超过 12000 上限）时，`captureIfValid` 返回 `false`。原实现忽略了该返回值，导致更早存储的合法旧材料继续滞留在 `sharedMaterialStore` 中，在进入其他工具时被误认为“最新材料”。
- **修复**：
  - 当 `rawSources.length > 0` 时，若 `captureIfValid` 校验或捕获失败（返回 `false`），主动调用 `sharedMaterialStore.clear()` 清空过时旧缓存。
  - 给出明确可见的 notice 提示：`当前工具材料超出上限（12000字）或格式无效，未保留为上次材料，已清除旧材料缓存。`
  - 当用户从完全空白的工具离开时（`rawSources.length === 0`），不触发清空，继续保留上一份合法缓存供用户在其他工具中沿用。

### 6.4 ToolsWorkspace 桌面端无子标签导航栏视觉优化
- **问题**：桌面端处于 `skills`（技能中心）或 `laws`（法规查询）时无二级子标签，但 `<nav class="tools-tabs-nav">` 依然具有边框与内边距，在右上角渲染出一个多余的空小圆框。
- **修复**：
  - 增加 `hasDesktopSubtabs` 计算属性，仅当当前工具属于 `materials`、`negotiation`、`documents` 组时为真。
  - 在桌面端通过媒体查询 `@media (min-width: 641px)` 对 `.tools-tabs-nav.has-no-desktop-tabs` 应用 `display: none`，消除无内容圆框。
  - 移动端（`max-width: 640px`）完整保留全局 5 大分组的紧凑切换条。

### 6.5 Practical/Crosscheck 沿用材料异步加载与网络避免优化
- **优化**：
  - `applyReusedMaterial` 在处理纯文本快照时，不再无条件 `await loadSessionAttachments()`，实现同步即时应用，避免因异步网络往返导致用户打字被晚到结果覆盖。
  - 仅在需要附件映射且附件列表未加载时才触发异步网络请求，并引入 `applyEpoch` 与 `sourceGen` 校验守卫，若在等待过程中组件销毁或用户已输入修改，自动作废晚到结果。
