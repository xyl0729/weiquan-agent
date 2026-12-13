# 多材料交叉核对报告保存内容与指纹缺陷修复 (2026-10-30)

## 问题背景与缺陷根因

在工具工作台保存功能验收过程中，发现 `MaterialCrosscheckTool.vue`（多材料交叉核对工具）存在两处影响数据正确性与持久化的保存缺陷：

### 1. 指纹粗糙导致同输入重新生成内容被误判为已保存（版本B丢失）
- **现象**：用户在多材料交叉核对工具中录入材料并生成分析报告A后，点击「保存到本咨询」，成功将报告A写入咨询工作台。此时若用户在输入不变（相同卡片文本/附件）的情况下再次触发交叉核对，后端生成了新结果B（如发现新的差异项或不同模型给出的分析结果），界面保存按钮仍显示「已保存到本咨询」且处于禁用状态；若强行调用保存，`useToolWorkbenchSave` 也会命中 `isSavedAndClean` 去重短路跳过 POST，导致新报告B无法被保存，数据静默丢失。
- **根因**：原 `currentFingerprint` 仅包含输入卡片、附件与布尔值 `hasResult: Boolean(result.value)`：
  ```ts
  const currentFingerprint = computed(() => {
    return JSON.stringify({
      mode: mode.value,
      cards: cards.value.map((c) => ({ name: c.name, text: c.text })),
      selectedAttachmentIds: selectedAttachmentIds.value,
      focus: focusText.value,
      hasResult: Boolean(result.value),
    });
  });
  ```
  在相同输入下，结果A与结果B均为非空对象，`hasResult` 均为 `true`，指纹完全一致，导致系统误认为内容已完全保存。

### 2. 保存正文使用当前UI模型标签，篡改历史生成结果的真实模型与来源
- **现象**：用户使用模型X（如通义千问 `qwen-plus`）生成了核对报告，但当前侧边栏或UI模型下拉切换为模型Y（如 `DeepSeek`），点击「保存到本咨询」时，文书正文中保存的却是：
  ```
  【使用模型】DeepSeek
  ```
  直接将历史生成结果的模型标签篡改为当前选择的模型，丢失真实调用来源与审计可信度。
- **根因**：在 `onSaveToConsultation()` 中，保存正文直接取用了响应式的 `displayModelLabel.value`（当前界面下拉选择项），而非 `result.value.model` 与 `result.value.provider_id`。

---

## 红绿测试验证（Red-Green TDD）

新增独立测试文件 `frontend/tests/crosscheck-save-content.test.mjs`，覆盖真实行为断言：
1. **测试1（同输入重生成不同结果的保存行为）**：
   - 录入相同合同卡片文本，生成结果A并保存；验证发起 1 次 POST。
   - 保持输入不变，替换为新结果B；断言 `isSavedClean.value === false` 且 `isDirty.value === true`。
   - 再次调用 `onSaveToConsultation()`；断言发起真实的第 2 次 POST，且正文包含结果B的特征内容。
   - 同一输出重复保存时跳过 POST（保证防重去重依然生效）。
2. **测试2（实际模型与来源保留）**：
   - 当前 UI 下拉选择为 `平台默认 (DeepSeek)`。
   - 传入实际由 `qwen-max (qwen)` 生成的核对结果。
   - 保存后断言正文必须包含 `qwen-max`，且绝对不能标为 `【使用模型】DeepSeek`。
3. **测试3（输入变更使已保存状态失效）**：
   - 保存后修改核对关注点 `focusText`，断言 `isSavedClean.value === false` 且 `isDirty.value === true`。

### 红阶段证据 (Red Phase)
在修复前运行测试，精准复现缺陷：
```
✖ MaterialCrosscheckTool: re-generating result B with same inputs is not clean and saves new version
  AssertionError [ERR_ASSERTION]: Re-generating result B with different output must invalidate clean state even if inputs are identical
  true !== false

✖ MaterialCrosscheckTool: saved report preserves actual result.model and provenance rather than activeModelLabel
  AssertionError [ERR_ASSERTION]: Saved body must not mislabel generation model as current UI activeModelLabel (DeepSeek)
  actual: '【多材料交叉核对报告】\n【比对材料数】2 份\n【核对模式】文本卡片录入\n【使用模型】DeepSeek...'
  expected: doesNotMatch(/【使用模型】.*DeepSeek/)
```

---

## 最小修复方案

修改目标文件：`frontend/src/components/tools/MaterialCrosscheckTool.vue`

1. **指纹纳入完整结果与模型信息**：
   将 `hasResult: Boolean(result.value)` 替换为结果的稳定确定性字段组合（排除 `Date.now()` 等随机/时间值）：
   ```ts
   const currentFingerprint = computed(() => {
     return JSON.stringify({
       mode: mode.value,
       cards: cards.value.map((c) => ({ name: c.name, text: c.text })),
       selectedAttachmentIds: selectedAttachmentIds.value,
       focus: focusText.value,
       result: result.value
         ? {
             analysis_mode: result.value.analysis_mode,
             source_count: result.value.source_count,
             summary: result.value.summary,
             issues: result.value.issues,
             next_steps: result.value.next_steps,
             partial: result.value.partial,
             omitted_count: result.value.omitted_count,
             notice: result.value.notice,
             provider_id: result.value.provider_id,
             model: result.value.model,
           }
         : null,
     });
   });
   ```
2. **模型标签提取优先采用实际结果与来源**：
   增加模型来源解析辅助函数：
   ```ts
   function getReportModelLabel(res: CrosscheckResponse | null | undefined): string {
     if (!res) return displayModelLabel.value;
     if (res.model) {
       const trimmedModel = res.model.trim();
       const trimmedProvider = res.provider_id ? res.provider_id.trim() : '';
       if (trimmedProvider && !trimmedModel.includes(`(${trimmedProvider})`)) {
         return `${trimmedModel} (${trimmedProvider})`;
       }
       return trimmedModel;
     }
     return displayModelLabel.value;
   }
   ```
   并在 `onSaveToConsultation()` 及结果卡片底部元数据中统一使用 `getReportModelLabel(result.value)`。
3. **保留既有布局与暴露属性**：
   - 完整保留 `.results-actions { display: flex; gap: 8px; flex-wrap: wrap; }`，避免在窄屏移动端溢出。
   - 在 `defineExpose` 中规范暴露 `isSavedClean`、`currentFingerprint`、`workbenchSave`、`onSaveToConsultation`，便于测试和外部工序消费。

---

## 绿阶段验证结果 (Green Phase)

1. **新增测试验证**：
   ```
   node --test frontend/tests/crosscheck-save-content.test.mjs
   ✔ MaterialCrosscheckTool: re-generating result B with same inputs is not clean and saves new version (736.4818ms)
   ✔ MaterialCrosscheckTool: saved report preserves actual result.model and provenance rather than activeModelLabel (1.1644ms)
   ✔ MaterialCrosscheckTool: input edits invalidate clean state and keep tool dirty (1.0239ms)
   ℹ tests 3, pass 3, fail 0
   ```
2. **既有相关测试回归**：
   - `node --test frontend/tests/skills-crosscheck.test.mjs`：25/25 通过。
   - `node --test frontend/tests/tool-saving.test.mjs`：19/19 通过。
3. **类型安全检查**：
   - 运行 `npm run typecheck` (`vue-tsc --noEmit`)，无任何 TypeScript / Vue 类型错误，退出码 0。
4. **协作与隔离原则**：
   - 未触碰 `useToolWorkbenchSave.ts`、`MaterialReviewTool.vue`、`tool-save-context.test.mjs`（尊重 440 工作区）。
   - 保留全部工作树未暂存变更，未执行 git commit/reset/push。
   - 未执行 `npm run build`，交由根代理统一编译与无头验收。
