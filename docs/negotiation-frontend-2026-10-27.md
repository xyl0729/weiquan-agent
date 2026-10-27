# 协商沟通准备：前端实现与交接文档（2026-10-27）

基线 `87b54b0`。本文档记录第5项AI实务技能“协商沟通准备”（`negotiation`）的前端完整实现、契约对接、状态管理、防旧防护及回归验证。

---

## 1. 技能定位与目录演进

- **技能ID**：`negotiation`
- **技能名称**：协商沟通准备
- **所属分类**：文书沟通
- **执行动作**：`action: 'negotiation'`
- **AI 依赖**：`requires_ai: true`
- **目录规模**：
  - 技能总数由 10 项扩展为 11 项（含确定性版本对比 `comparison`）。
  - “文书沟通”分类技能由 2 项（文书起草、对方答复分析）增至 3 项（新增协商沟通准备）。
  - “材料分析”分类保持 5 项，“争议处理”保持 2 项，“法律查询”保持 1 项。

---

## 2. 接口与输入契约

复用既有实务技能统一后端路由 `POST /api/skills/analyze`，无需创建旁路接口：

```typescript
export interface PracticalSkillRequest {
  skill_id: PracticalSkillId; // 'negotiation'
  sources?: PracticalSkillSourceInput[]; // 1–3 份，名称<=120字，总字数<=12000字，总段落<=500
  attachment_ids?: string[]; // 1–3 个 UUID
  focus?: string | null; // 可选，最多500字
  opponent_source_index?: number | null; // negotiation 严禁传入
  opponent_attachment_id?: string | null; // negotiation 严禁传入
  provider_id?: PlatformProviderId | string | null; // 通义千问 / DeepSeek / 平台默认
  custom_provider?: CustomProviderRequest | null; // 与 provider_id 严格互斥
}
```

### 规则约束
1. **来源互斥**：`sources` 与 `attachment_ids` 严格二选一（1–3 份），不可混用。
2. **无需指定对方回复**：与 `reply-analysis` 不同，协商沟通准备支持单方材料（如自身情况说明或协议），不要求用户输入或选择“对方回复来源”；若请求中携带对方来源字段，请求验证将直接抛出异常拒绝。
3. **模型拦截**：离线测试模型 `fake` 严禁发起调用，在客户端界面拦截并明确提示选择在线模型。

---

## 3. 响应结构与校验契约

响应模式固定为 `analysis_mode: 'ai'`，`skill_id: 'negotiation'`，条目数量 0–6 项（材料极少或信息不足时允许 `items: []`，并于 `summary` 中说明缺项，禁止捏造报告）。

### 单项条目 `NegotiationItem`
- `topic`：string，1–300字，本轮沟通议题。
- `recorded_facts`：string，1–600字，材料记载事实，严格保持单方陈述属性。
- `to_confirm`：string[]，1–4 项，每项 1–500 字，需向对方或当事人核对的事项。
- `message_draft`：string，1–1200字，可编辑沟通消息草稿。
- `next_step`：string，1–600字，未谈拢或缺少材料时的后续核动作。
- `references`：`PracticalSkillReference[]`，1–4 项，必须包含合法 `source_id`、`name`、`paragraph >= 1` 与非空原文 `quote`，严禁同一条目内重复引用。

---

## 4. 前端组件与交互设计

为避免通用文件无限膨胀，采用专用小组件进行职责解耦：

### 4.1 专用组件 `NegotiationItemCard.vue`
- **结构呈现**：
  - 卡片头部展示议题序号与议题名称（`topic`），附议题一键复制按钮。
  - 材料记载情况（`recorded_facts`）标明单方陈述属性。
  - 待确认问题清单（`to_confirm`）以问号图例逐条列出。
  - 原文依据区块列出段落定位与原文引用，纯文本安全绑定，禁止 `v-html`。
  - 后续动作（`next_step`）使用暖色背景突出未谈拢时的应对动作。
- **消息草稿编辑**：
  - 配备可就地编辑的 `textarea`，字数上限 1200 字，实时显示当前字数与溢出告警。
  - 状态标签响应式切换：未改动时展示“原始草稿”，修改后即时展示“已修改”标记。
  - 按钮“复制沟通消息”仅提取当前文本框内容，草稿为空白或全空格时强制禁用（`disabled`）。
  - 界面明确标注提示：“就地修改仅保存在当前报告中，不会自动发送消息或调用模型”。

### 4.2 结果面板 `PracticalSkillResults.vue`
- 集中维护局部修改字典 `editedDrafts: ref<Record<number, string>>({})`。
- **报告导出与复制一致性**：
  - `onCopyReport` 与 `onDownloadReport` 统一调用 `formatSkillAsText(result, editedDrafts)`。
  - 导出格式中，若某议题消息发生编辑，相应字段输出为 `可编辑沟通消息（已人工修改，未由AI重新核验）：`，并输出编辑后文案，严禁仍导出模型旧文案，亦不谎称人工修改重新经模型核验。
  - 未编辑的议题保持原始文案输出，旧四项技能（时间线、焦点、证据缺口、答复分析）调用格式化函数时 `editedDrafts` 为可选参，不受任何干扰。
- **严格时序与剪贴板守卫**：
  - 单次只能激活一个有效复制序列，递增 `copySeq`，并发/交叉复制时立即清理旧计时器。
  - 剪贴板写入若遭拒绝或抛出异常，绝不误显成功，而是如实展示“复制失败”的无障碍错误通知。
  - 组件卸载（`onBeforeUnmount`）与技能/结果切换（`watch`）立即取消计时器并清空 `editedDrafts`，杜绝旧异步回调覆盖。

### 4.3 工具工作区与中心导航
- **`PracticalSkillTool.vue`**：
  - 配置 `PRACTICAL_SKILL_META.negotiation`，提供“协商准备”徽标与占位关注点示例。
  - 新增自然输入提示：“提示：单方材料亦可整理核对问题，不要求固定模板”。
  - “返回修改材料”（`backToEdit`）清空当前结果面板，完整保留已输入的 1–3 份材料卡片与关注点文本，支持即时再分析。
  - 身份、会话、技能切换执行重置；模型切换仅重置分析结果，保留用户输入。
- **`SkillsCenter.vue`**：
  - 分类切换增至 3 项文书沟通，卡片配备 `Handshake` 图标与“需 AI 支持”黄色徽章。
- **`ToolsWorkspace.vue`**：
  - 顶部动态选项卡仅在当前技能为 `negotiation` 时呈现“协商准备”标签与图标，不新增重复的侧边/横向冗余按钮。

---

## 5. 验证与回归记录

| 验证项 | 执行命令 | 实际退出码 | 结果说明 |
| :--- | :--- | :--- | :--- |
| **TypeScript 类型检查** | `npm run typecheck` | `0` | 无任何类型缺失或非法字符，`PracticalSkillId` 严格收口。 |
| **生产打包构建** | `npm run build` | `0` | Vite 打包正常，包含 `NegotiationItemCard` 与扩展模块。 |
| **目录与交叉核对旧回归** | `node --test tests/skills-crosscheck.test.mjs` | `0` | 25/25 通过；目录 10→11，文书沟通 2→3 断言完全对齐。 |
| **既有实务技能全量回归** | `node --test tests/practical-skills.test.mjs` | `0` | 23/23 通过；时间线、焦点、证据缺口、答复分析原有行为不受影响。 |
| **协商技能专项行为回归** | `node --test tests/negotiation-skill.test.mjs` | `0` | 14/14 通过；涵盖输入/响应边界校验、就地修改状态、空白禁复制、导出/复制同步、剪贴板失败及卸载清理。 |
| **前端全量 Node 测试** | `node --test tests/*.test.mjs` | `0` | 500/500 通过（0 fail, 0 cancel, 0 skip），耗时 ~9.7s。 |

---

## 6. 安全与边界备忘

1. **零案件副作用**：消息草稿编辑及复制完全在用户浏览器本地响应式状态中运转，绝不发起向后端的补丁更新或消息发送请求。
2. **纯文本绑定保障**：所有议题、记载、待确认问题、原文引用及消息草稿均通过 Vue 插值表达式（`{{ }}`）与 `textarea.value` 绑定，严格杜绝 `v-html`。
3. **免等后端契约**：前端严格对齐 `POST /api/skills/analyze` 的 JSON 格式与字段规范，待后端 root 完成 prompt 与解析后即可端到端直连。

---

## 7. 交付问题复盘与专项修正记录（2026-10-27 交付修正）

针对 413 交付中暴露的两个前端问题进行了最小化精确修复：

### 7.1 问题 1 修正：编辑草稿时立即清理复制状态与递增序列
- **问题根因**：`onUpdateDraft` 此前仅更新 `editedDrafts`，未重置复制反馈与复制序列 `copySeq`。导致草稿复制成功后若用户立即修改文本，按钮仍旧残留“已复制沟通消息”文案；且若在剪贴板异步写入 pending 期间编辑文本，异步回调返回后仍会误标为复制成功。
- **实施修正**：在 `onUpdateDraft(idx, text)` 第一行同步调用已有的 `clearTimers()`。该调用立即递增 `copySeq`，清除所有复制定时器并将 `copiedItemKey`、`itemCopyErrorKey` 与 `copySuccessNotice` 清空。组件现有的 `currentSeq !== copySeq` 守卫可自动丢弃过期的 pending 剪贴板回调，防止陈旧结果误标成功。未重写任何复制底层函数。

### 7.2 问题 2 修正：严格恢复基线 87b54b0 模板与样式的旧四项范围
- **问题根因**：前次提交改动了时间线、争议焦点、证据缺口、对方答复分析等旧四项的模板、复制文本与 CSS 样式，尤其旧条目 `@click` 绑定的模板字符串中 `\n` 被误改写为 `\\n`，导致实际复制输出字面反斜杠加字母 n，同时破坏了“不改动旧布局”的交付边界。
- **实施修正**：
  - 对照 Git 基准 `87b54b0:frontend/src/components/tools/PracticalSkillResults.vue`，100% 恢复完整旧 `<template>` 和完整旧 `<style scoped>`。旧四项（`timeline`、`dispute-focus`、`evidence-gap`、`reply-analysis`）的 DOM 结构、CSS 类名、复制文本拼接格式（包含换行符 `\n`）全部与基线保持严格一致，未替换或污染全站样式。
  - 仅在旧 `items-section` 末尾（`Next Steps Section` 之前）以 `v-else-if="skillId === 'negotiation'"` 分支形式挂载 `<NegotiationItemCard>`。
  - 在样式层面仅对 `.timeline-list, .issues-list, .gaps-list, .replies-list` 选择器追加 `.negotiation-list` 布局定义。
  - 保留新协商技能必须的 script 逻辑：`NegotiationItem` 类型导入、`NegotiationItemCard` 组件、`editedDrafts` 响应式字典、`onUpdateDraft`、`onCopyNegotiationItem` 以及 `formatSkillAsText` 传递编辑草稿能力与 `defineExpose` 暴露项。

### 7.3 专项验证与环境说明
> **测试环境说明**：以下 Node 端测试依托 Vite SSR 模块加载器与 Vue Server-Renderer（`renderToString`），属于 SSR 组件与契约逻辑测试，**并非真实 DOM 浏览器环境**。真实 headless 浏览器端回归（含真实剪贴板拦截与两条复制时序测试）由 root 编写的 Playwright 测试套件 `tests/e2e/test_v2_negotiation.py` 独立承接。

| 验证项 | 执行命令（cwd: `frontend`） | 退出码 | 结果说明 |
| :--- | :--- | :--- | :--- |
| **TypeScript 类型检查** | `npm run typecheck` | `0` | 类型检查 0 错误，Vue 模板与 script 严格类型通过。 |
| **协商技能专项 SSR 契约测试** | `node --test tests/negotiation-skill.test.mjs` | `0` | 14/14 通过，覆盖请求/响应边界校验、草稿编辑状态管理、报告导出/复制同步、空白草稿防复制、卸载清理等逻辑。 |
