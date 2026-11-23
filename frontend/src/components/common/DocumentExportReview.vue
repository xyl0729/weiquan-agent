<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { documentReviewItems, needsExportCheck, type ExportReviewChecks, type ExportReviewKey, type ExportReviewMode } from '@/composables/useDocumentExportReview';

const props = withDefaults(defineProps<{
  title: string;
  body: string;
  sourceText?: string;
  missingFields?: string[];
  requiredBeforeSend?: string[];
  mode?: ExportReviewMode;
  requested?: number;
  checks: ExportReviewChecks;
  message?: string;
}>(), { sourceText: '', missingFields: () => [], requiredBeforeSend: () => [], mode: 'document', requested: 0, message: '' });

const emit = defineEmits<{ change: [key: ExportReviewKey, checked: boolean] }>();
const items = computed(() => documentReviewItems(props));
const amountExcerpts = computed(() => items.value.amounts);
const isDocument = computed(() => props.mode === 'document');
const reminders = computed(() => [...new Set([...items.value.missing, ...items.value.facts])]);
const groups = computed(() => [
  { key: 'missing' as const, label: '待补信息', entries: items.value.missing, hint: '起草时的缺失提示及当前占位，请确认是否已补齐。', check: '我已核对待补信息，了解尚未补齐的部分' },
  { key: 'facts' as const, label: '事实与诉求', entries: items.value.facts, hint: '对照原始材料，确认正文事实和诉求与本人意思一致。', check: '我已对照事实来源与当前诉求，了解仍待核实的部分' },
  { key: 'amounts' as const, label: '金额与比例', entries: amountExcerpts.value, hint: '以下为原句摘录，请区分报价、已付和请求金额，并核对计算依据。', check: '我已核对上述金额、比例及计算依据' },
  { key: 'commitments' as const, label: '涉及权利或承诺的表述', entries: items.value.commitments, hint: '原句可能包含否认或转述，不表示您已作出承诺。', check: '上述表述符合本人意愿，我了解使用前可能需要律师复核' },
].filter(group => group.entries.length || (isDocument.value && group.key === 'facts')));
const panel = ref<HTMLElement | null>(null);
const details = ref<HTMLDetailsElement | null>(null);
watch(() => props.requested, async value => {
  if (!value) return;
  await nextTick();
  if (details.value) details.value.open = true;
  panel.value?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  panel.value?.focus({ preventScroll: true });
});

function change(key: ExportReviewKey, event: Event) {
  emit('change', key, (event.target as HTMLInputElement).checked);
}
</script>

<template>
  <section ref="panel" class="document-export-review" :class="{ 'review-requested': requested }" aria-label="使用提示" tabindex="-1">
    <p class="review-note">{{ isDocument ? '文书草稿' : '沟通参考' }} · 未经过法律专业人员复核</p>
    <ul v-if="!isDocument && reminders.length" class="review-reminders">
      <li v-for="item in reminders" :key="item">待确认：{{ item }}</li>
    </ul>
    <details v-if="isDocument || groups.length || sourceText" ref="details" :open="requested > 0">
      <summary>{{ isDocument || groups.some(group => needsExportCheck(mode, group.key, group.entries.length > 0)) ? '复制或导出前核对' : '查看相关提示' }}<span v-if="groups.length"> · {{ groups.length }}项</span></summary>
      <div class="review-content">
        <p v-if="message" role="alert">{{ message }}</p>
        <div v-for="group in groups" :key="group.key" class="review-item">
          <strong>{{ group.label }}</strong>
          <p>{{ group.hint }}</p>
          <ul v-if="group.entries.length"><li v-for="item in group.entries" :key="item">{{ item }}</li></ul>
          <label v-if="needsExportCheck(mode, group.key, group.entries.length > 0)"><input type="checkbox" :checked="checks[group.key]" @change="change(group.key, $event)" />{{ group.check }}</label>
        </div>
        <details v-if="sourceText" class="review-source" :open="requested > 0"><summary>查看核对材料（真实性待核实）</summary><pre>{{ sourceText }}</pre></details>
        <p v-if="isDocument" class="review-note">仅记录您对当前版本的核对，不代表内容正确或专业审查通过。保存草稿不受影响。</p>
      </div>
    </details>
    <p v-if="items.commitments.length" class="lawyer-review-entry">正文涉及权利或承诺相关表述，实际用于认责、和解或诉讼前，请联系律师复核。<a href="tel:12348">拨打12348咨询当地服务</a></p>
  </section>
</template>

<style scoped>
.document-export-review { margin: var(--space-3) 0; padding: var(--space-2) 0; color: var(--color-text-secondary); font-size: var(--text-sm); line-height: var(--leading-normal); overflow-wrap: anywhere; }
.document-export-review:focus { outline: 2px solid var(--color-primary); outline-offset: 4px; border-radius: var(--radius-sm); }
.review-note { color: var(--color-text-secondary); font-size: var(--text-xs); }
p { margin: var(--space-1) 0; }
summary { cursor: pointer; padding: var(--space-1) 0; }
.review-content { margin-top: var(--space-2); padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-md); background: var(--color-surface-sunken); }
.review-item + .review-item, .review-source { margin-top: var(--space-3); }
strong { color: var(--color-text); }
label { display: flex; align-items: flex-start; gap: var(--space-2); margin-top: var(--space-2); color: var(--color-text); }
input { flex-shrink: 0; margin-top: 3px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; max-height: 200px; overflow: auto; }
ul { padding-left: var(--space-4); margin: var(--space-1) 0; }
.lawyer-review-entry { margin-top: var(--space-2); font-size: var(--text-xs); }
a { color: var(--color-primary); }
</style>
