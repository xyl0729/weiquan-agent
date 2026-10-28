# 前端咨询流程质量改进记录 (2026-10-28)

## 1. 改进背景与目标
针对截图咨询体验中，用户在事实追问轮次不知道可以直接简短回复金额或情况、降级提示文案生硬等问题，进行小范围前端咨询组件改进，不改动后端，不引入新依赖，不大改现有视觉风格（维持暖灰图标白底与 6 入口 11 技能）。

## 2. 目标 1：跟进输入框待答事实展示与上下文占位符
### 2.1 实现机制与纯辅助函数
- **纯辅助函数**：在 [`frontend/src/live/followupQuestion.ts`](file:///frontend/src/live/followupQuestion.ts) 中实现 `resolveActivePendingQuestion` 与 `resolveComposerPlaceholder`。
- **严格约束**：
  1. **Latest-only 隔离**：只能取当前会话最后一轮（`turns.at(-1)`），严禁从历史已答轮次或旧方案恢复问题。
  2. **精确单项匹配**：仅当 `turn_kind === 'fact_collection'`、`status === 'need_more_facts'` 且 `questions` 恰好为 1 项时才提取。若包含多项或 0 项问题，立即返回 `null`。
  3. **自动消失机制**：最新 turn 进入 `ready`、出现正式方案、紧急建议（`emergency_guidance`）、新话题（`new_case`）、切换案件（`sessionId` 变更）、切换身份（登出/试用/访客）或用户已发送处于处理中（`busy`）时，待答问题展示立即消失。
  4. **草稿与输入保护**：用户已输入的草稿（`draft`）绝不修改、不自动填充，不触发自动发送或网络请求。
  5. **格式自由**：普通用户可直接输入短语如“2000”、“没有”，也可输入任意完整段落，不设固定输入掩码或强制格式。
  6. **历史记录保真**：历史记录中各轮次的原始问题完全保留，不改写。

### 2.2 核心元素与选择器
- 待答问题容器：`#live-pending-question-dock` / `.live-pending-question-dock` / `[data-testid="live-pending-question"]`
- 待答提示文本：`.live-pending-question-tip`（内容提示：“可直接回复“2000”、“没有”等，无需重复格式”）
- 待答问题文本：`.live-pending-question-text`
- 输入框上下文占位符：`#live-message`
  - 存在待答问题时：`:placeholder="直接回答即可（如“2000”、“没有”），也可继续输入完整描述…"`
  - 默认/无待答时：`placeholder="继续补充事实，或输入你想了解的法律问题…"`

## 3. 目标 2：降级提示组件文案与安全透明度改进
### 3.1 实现机制
- 在 [`frontend/src/live/ResponseDocument.vue`](file:///frontend/src/live/ResponseDocument.vue) 中更新降级提示横幅：
  - 核心说明：统一为简洁易懂的中文说明：`AI本轮未生成成功，已展示规则整理的参考方案，事实记录仍可继续补充或重试。`
  - 错误码不隐瞒：当后端返回 `provider_error_code` 时，展示安全友好的中文原因及原始代号（如 `模型服务触发请求限流 · provider_rate_limited`、`模型服务返回内容未通过校验 · provider_invalid_output`），且在容器设置 `:data-provider-error-code`。
  - 真实状态保留：保留 `response.degraded` 判断与 `role="status"`，严禁将规则整理结果标记为 AI 成功。
  - 重试入口与防护：完整保留 `canRegenerate` 重试按钮（`.live-degraded-btn`，文案“重新生成本轮回复”）及其 `:disabled="busy"` 防重放保护，不放宽任何前端校验规则。

### 3.2 核心元素与选择器
- 降级提示横幅：`.live-degraded[role="status"]`
- 错误码属性：`[data-provider-error-code]`
- 降级说明文本：`.live-degraded-text`
- 重新生成按钮：`button.live-degraded-btn`

## 4. 样式与视觉规范
- 待答提示框采用暖灰边框（`border-left: 3px solid var(--ink-500)`）、纯白底色（`var(--color-surface)`）、微阴影与小圆角，完全融入现有紧凑 Composer 界面，不大改视觉。
- 移动端自适应支持（`max-width: 600px` 下纵向对齐，不溢出）。

## 5. 验证结果
- **专项测试**：`node --test tests/consultation-quality-frontend.test.mjs`（6/6 通过，验证单问题提取、多问题过滤、历史隔离、各种消失条件、草稿保护、降级提示文案及选择器）
- **全量前端测试**：`node --test tests/*.test.mjs`（525/525 全部通过，零回归）
- **类型检查**：`npm run typecheck`（`vue-tsc --noEmit` 0 错误）
- **生产构建**：`npm run build`（Vite 打包成功）
