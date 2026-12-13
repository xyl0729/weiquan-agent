# 前端文书起草诉求自由输入接线修复与验证审计（2026-10-27）

本轮针对前端文书起草工具在事情经过（`facts`）中已写明诉求、独立诉求框（`request`）留空时遭遇的前端提前阻断问题进行修复与验证。

## 问题定位与修复

1. **问题定位**：
   - 后端已支持用户在 `facts`（事情经过）中直接陈述核心诉求（例如“我付了3200元买柜子，商家一直不发货，我要求退款。”），独立 `request` 输入框留空时，后端可通过原文校验抽取具体请求并在缺失时返回缺项提示；
   - 但 `frontend/src/components/tools/DocumentDraftTool.vue:369` 的 `generateAiDraft` 依然对非 `factual_statement` 类型的文书执行强制 `if (selectedKind.value !== 'factual_statement' && !form.request.trim())` 校验，直接弹窗阻断并提前 `return`，导致接口未被调用（已由 root 独立浏览器用例 `tests/e2e/test_v2_assistant_freeform.py` 复现，日志 `.tmp/assistant-draft-browser-red.log`）。

2. **前端代码修改**：
   - **`frontend/src/components/tools/DocumentDraftTool.vue`**：
     - 移除 `generateAiDraft` 中对非 `factual_statement` 文书类型的独立 `request` 非空拦截，不自行在前端重复实现语义解析，允许空诉求输入正常提交 `facts` 供后端模型与原文校验处理；
     - 保留并完善长度限制校验（`facts` ≤ 4,000 字、`request` ≤ 2,000 字）、身份登录检查（`isAuthenticated`）、离线/演示模型检查、请求取消控制器（`AbortController`）与跨会话/过期生成代数（`draftGen`）隔离保护；
     - 更新界面提示：将 `#draft-request` 标签统一置为选填（“具体诉求或希望解决的方式（选填）”），补充副提示“可在事情经过中直接写明诉求，未明确的由起草结果提示补充”；更新各文书类型模板占位符（`templateInfo.requestPlaceholder`）以及事情经过占位符，明确说明诉求可直接于事情经过中书写。

## 测试与回归验证

1. **全套前端集成测试**：
   - 参照主代理独立实跑日志 `.tmp/assistant-audit-frontend-integration.log`：`node --test tests/*.test.mjs` 共 408 项测试全部通过（408 pass, 0 fail）。

2. **新增定向回归测试**：
   - 新建 `frontend/tests/drafting-freeform-request.test.mjs`，覆盖 5 个精简关键场景：
     - `refund_request`（退款申请）：`request` 为空而 `facts` 包含诉求时，正常调用 `/api/tools/documents/generate`，载荷中不包含独立 `request`，草稿正文正确渲染且无阻断报错；
     - `payment_notice`（催款通知）：`request` 为空而 `facts` 非空时，正常调用生成接口；
     - `complaint_letter`（投诉申请）：`request` 为空而 `facts` 非空时，正常调用生成接口；
     - 超长阻断回归：当 `request` 超过 2,000 字时，前端在调用接口前安全拦截并提示“具体诉求最多 2,000 字，请适当精简。”，不发起网络请求；
     - 显式诉求回传回归：当用户填写独立 `request` 时，正常组装并提交至接口。
   - 运行结果：5 项定向测试全部通过（`5 pass, 0 fail, duration: ~1.08s`）。

3. **静态类型与生产构建**：
   - `npm run typecheck` (`vue-tsc --noEmit`)：零错误退出（Exit Code 0）。
   - `npm run build` (`vue-tsc --noEmit && vite build`)：零错误成功构建生产产物（Exit Code 0，用时 634ms）。

## 约束说明

- 未修改后端代码、数据库表结构或接口路由。
- 未变更、未读取任何 `.env` 或线上密钥，未调用收费外部 API。
- 未运行 pytest 浏览器测试（由 root 集中执行），未控制用户桌面。
- 未执行 git commit、未切换分支、未部署。
