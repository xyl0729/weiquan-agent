# Material Review Tool Evidence Outline Fingerprint Fix

## 背景与问题

在 `frontend/src/components/tools/MaterialReviewTool.vue` 中，`materialFingerprint` 计算属性负责为当前审阅结果生成用于比对保存状态的指纹。
在 AI 分支中，此前错误地将 `evidenceOutline` 固定硬编码为 `null`（约第 229 行）：
```ts
evidenceOutline: null,
```
然而 `formatMaterialAnalysisAsText` 实际包含由 AI 返回的证据目录信息（`evidence_outline`）。当用户对 AI 证据梳理条目（例如描述 description、证据名称 name）进行局部修改或更新时，由于指纹排除了 `evidenceOutline`，导致 `materialFingerprint` 未发生变化，组件判定为仍处于已保存的 clean 状态，无法及时解除 saved 状态并阻止了再次向工作台 POST 保存更新后的正文。

在独立审查员编写的红测 `frontend/tests/tool-save-context.test.mjs` 中，测试针对修改证据目录的 description / name 后的行为进行断言，在修复前 7 项中 6 pass 1 fail：
```
✖ MaterialReviewTool: independent fingerprints and saved states for material vs contract reports
  AssertionError [ERR_ASSERTION]: Changed evidence outline description must invalidate saved state
  true !== false
```

## 修复内容

遵循最小改动原则，仅修改 [MaterialReviewTool.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/tools/MaterialReviewTool.vue) 中的第 229 行：

```diff
       findings: res.findings,
       nextSteps: res.next_steps || null,
-      evidenceOutline: null,
+      evidenceOutline: res.evidence_outline || null,
       sources: res.sources || null,
```

保留了所有既有 dirty 改动，无重构，不新增多余功能。

## 验证结果

1. **红测验证**：
   在 `frontend` 目录下执行 `node --test tests/tool-save-context.test.mjs`：
   ```
   ✔ useToolWorkbenchSave: context binding - sessionId change with identical fingerprint is not clean and triggers real POST to new session
   ✔ useToolWorkbenchSave: context binding - identity change invalidates clean state and triggers auth rejection
   ✔ useToolWorkbenchSave: context binding - userId change with identical fingerprint invalidates clean state and executes new POST
   ✔ useToolWorkbenchSave: context binding - generation change with identical fingerprint invalidates clean state and executes new POST
   ✔ useToolWorkbenchSave: context binding - resetSaveState clears saved marker
   ✔ MaterialReviewTool: independent fingerprints and saved states for material vs contract reports
   ✔ MaterialReviewTool: preserves generation model name on AI report save instead of current activeModelLabel
   ℹ tests 7
   ℹ suites 0
   ℹ pass 7
   ℹ fail 0
   ```
   原 1 个失败项完全转为通过，7 项测试全部通过（7 pass 0 fail）。

2. **类型检查**：
   在 `frontend` 目录下执行 `npm run typecheck` (`vue-tsc --noEmit`)：
   - 0 errors / clean exit.
