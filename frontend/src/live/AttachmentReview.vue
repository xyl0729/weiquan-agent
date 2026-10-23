<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue';
import type { AttachmentReview } from '@/api/account-types';
import type { TurnAttachment } from '@/api/types';
// Historical bound attachments are a read-only projection, never uploaded or rebound.
const props = withDefaults(defineProps<{ attachment: AttachmentReview | TurnAttachment; busy?: boolean }>(), { busy: false });
const emit = defineEmits<{ confirm: [id: string, text: string]; remove: [id: string]; refresh: [id: string] }>();
function warningText(value: string): string {
  const known: Record<string, string> = {
    review_amount: '请对照原件重点核对金额，避免识别错误。',
    low_confidence: '部分文字识别不确定，请逐页核对后再确认。',
  };
  return known[value] ?? (/^[a-z][a-z0-9_]*$/.test(value) ? '材料需要人工核对，请对照原件检查识别文字。' : value);
}
const id = useId(); const text = ref('');
const pages = computed(() => {
  const blocks = 'blocks' in props.attachment ? props.attachment.blocks : [];
  const result = new Map<number, string[]>();
  for (const block of [...blocks].sort((a, b) => a.page_number - b.page_number || a.block_index - b.block_index)) {
    const page = result.get(block.page_number) ?? []; page.push(block.text); result.set(block.page_number, page);
  }
  return [...result].map(([number, lines]) => ({ number, text: lines.join('\n') }));
});
watch(() => [props.attachment.id, props.attachment.status], () => {
  text.value = (props.attachment as { draft_text?: string | null }).draft_text ?? props.attachment.confirmed_text ?? pages.value.map(page => page.text).join('\n\n');
}, { immediate: true });
watch(text, (val) => {
  (props.attachment as { draft_text?: string | null }).draft_text = val;
});
const statusLabel = computed(() => ({ processing: '正在识别', review_required: '待核对', confirmed: '已确认，可发送', bound: '本轮已使用', failed: '识别未完成' }[props.attachment.status]));
</script>
<template>
  <section class="live-attachment" :aria-label="`材料：${attachment.original_name}`">
    <header class="live-attachment-heading"><h3>{{ attachment.original_name }}</h3><span class="live-muted">{{ statusLabel }}</span></header>
    <ul v-if="attachment.warnings.length" class="live-warnings"><li v-for="(warning, index) in attachment.warnings" :key="index">{{ warningText(warning) }}</li></ul>
    <p v-if="attachment.status === 'processing'" role="status">正在提取文字，完成后需要你核对确认。</p>
    <p v-if="attachment.status === 'failed'" class="live-error">材料未能完成识别。请检查文件是否清晰、未加密，移除后重新上传。</p>
    <template v-if="attachment.status === 'review_required'">
      <details class="live-extraction" open><summary>逐页查看识别原文</summary><section v-for="page in pages" :key="page.number"><h4>第 {{ page.number }} 页</h4><p class="live-plain">{{ page.text }}</p></section><p v-if="!pages.length">没有识别到文字，请根据原件补充全文，或移除材料。</p></details>
      <label :for="`${id}-text`">核对并编辑全文</label>
      <p :id="`${id}-hint`" class="live-muted">重点核对姓名、金额、日期和条款。只有确认后的文字会用于本轮咨询。</p>
      <textarea :id="`${id}-text`" v-model="text" rows="8" :disabled="busy" :aria-describedby="`${id}-hint`" />
      <button type="button" class="live-button live-primary" :disabled="busy || !text.trim()" @click="emit('confirm', attachment.id, text.trim())">确认并使用这些文字</button>
    </template>
    <details v-if="['confirmed', 'bound'].includes(attachment.status)"><summary>查看已确认文字（只读）</summary><p class="live-plain">{{ attachment.confirmed_text }}</p></details>
    <div v-if="attachment.status !== 'bound'" class="live-attachment-actions">
      <button v-if="attachment.status === 'processing'" type="button" class="live-text-button" :disabled="busy" @click="emit('refresh', attachment.id)">刷新状态</button>
      <button type="button" class="live-text-button" :disabled="busy" @click="emit('remove', attachment.id)">移除材料</button>
    </div>
  </section>
</template>
