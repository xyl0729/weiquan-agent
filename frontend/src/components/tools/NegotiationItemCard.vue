<script setup lang="ts">
import { computed } from 'vue';
import type { NegotiationItem } from '@/api/practical-skills';
import {
  Check,
  AlertCircle,
  Copy,
  HelpCircle,
} from 'lucide-vue-next';

const props = defineProps<{
  item: NegotiationItem;
  index: number;
  draft: string;
  copiedKey?: string | null;
  failedKey?: string | null;
}>();

const emit = defineEmits<{
  'update:draft': [val: string];
  'copy-draft': [text: string];
  'copy-item': [];
}>();

const isModified = computed(() => {
  return props.draft !== props.item.message_draft;
});

const isBlank = computed(() => {
  return !props.draft || !props.draft.trim();
});

const isDraftCopied = computed(() => {
  return props.copiedKey === `draft-${props.index}`;
});

const isDraftFailed = computed(() => {
  return props.failedKey === `draft-${props.index}`;
});

function onInput(event: Event) {
  const target = event.target as HTMLTextAreaElement;
  emit('update:draft', target.value);
}

function handleCopyDraft() {
  if (isBlank.value) return;
  emit('copy-draft', props.draft);
}
</script>

<template>
  <article class="item-card negotiation-card">
    <!-- Card Header -->
    <div class="item-card-header">
      <div class="neg-title-wrap">
        <span class="item-index-badge neg-badge">议题 {{ index + 1 }}</span>
        <h5 class="neg-topic">{{ item.topic }}</h5>
      </div>
      <button
        type="button"
        class="item-copy-btn"
        :class="{
          'is-copied': copiedKey === `neg-${index}`,
          'is-failed': failedKey === `neg-${index}`,
        }"
        :aria-label="
          copiedKey === `neg-${index}`
            ? '已复制该议题'
            : failedKey === `neg-${index}`
            ? '复制该议题失败'
            : '复制该议题全部内容'
        "
        :title="
          copiedKey === `neg-${index}`
            ? '已复制'
            : failedKey === `neg-${index}`
            ? '复制失败'
            : '复制该议题全部内容'
        "
        @click="emit('copy-item')"
      >
        <Check v-if="copiedKey === `neg-${index}`" :size="13" aria-hidden="true" />
        <AlertCircle v-else-if="failedKey === `neg-${index}`" :size="13" aria-hidden="true" />
        <Copy v-else :size="13" aria-hidden="true" />
      </button>
    </div>

    <div class="item-body">
      <!-- Recorded facts -->
      <div class="item-field">
        <span class="field-label">材料记载情况（单方陈述）：</span>
        <p class="field-value">{{ item.recorded_facts }}</p>
      </div>

      <!-- Questions to confirm -->
      <div class="item-field">
        <span class="field-label">待确认问题（需向对方或当事人核实）：</span>
        <ul class="to-confirm-list">
          <li
            v-for="(q, qIdx) in item.to_confirm"
            :key="`tc-${qIdx}`"
            class="to-confirm-item"
          >
            <HelpCircle :size="13" class="tc-icon" aria-hidden="true" />
            <span>{{ q }}</span>
          </li>
        </ul>
      </div>

      <!-- References quote box -->
      <div
        v-if="item.references && item.references.length > 0"
        class="item-references-box"
      >
        <div class="references-title">原文依据：</div>
        <ul class="references-list">
          <li
            v-for="(refItem, rIdx) in item.references"
            :key="`neg-ref-${rIdx}`"
            class="ref-item"
          >
            <span class="ref-source-tag">[{{ refItem.name }}] 第{{ refItem.paragraph }}段</span>
            <span class="ref-quote">“{{ refItem.quote }}”</span>
          </li>
        </ul>
      </div>

      <!-- Editable Message Draft -->
      <div class="item-field editable-draft-field">
        <div class="draft-header-row">
          <div class="draft-header-left">
            <span class="field-label">可编辑沟通消息草稿：</span>
            <span
              v-if="isModified"
              class="draft-status-badge modified"
              aria-label="已修改"
            >
              已修改
            </span>
            <span
              v-else
              class="draft-status-badge original"
              aria-label="原始草稿"
            >
              原始草稿
            </span>
          </div>
          <span
            class="draft-char-count"
            :class="{ 'is-overflow': draft.length > 1200 }"
          >
            {{ draft.length }} / 1200 字
          </span>
        </div>

        <textarea
          :value="draft"
          class="draft-textarea"
          rows="4"
          maxlength="1200"
          aria-label="可编辑沟通消息"
          placeholder="请输入或就地修改与对方沟通的消息草稿…"
          @input="onInput"
        />

        <div class="draft-actions-bar">
          <span class="draft-hint-text">
            就地修改仅保存在当前报告中，不会自动发送消息或调用模型。
          </span>
          <button
            type="button"
            class="live-button live-button-sm copy-draft-btn"
            :class="{
              'is-copied': isDraftCopied,
              'is-failed': isDraftFailed,
            }"
            :disabled="isBlank"
            :aria-label="
              isDraftCopied
                ? '已复制沟通消息'
                : isDraftFailed
                ? '复制沟通消息失败'
                : '复制沟通消息'
            "
            @click="handleCopyDraft"
          >
            <Check v-if="isDraftCopied" :size="13" aria-hidden="true" />
            <AlertCircle v-else-if="isDraftFailed" :size="13" aria-hidden="true" />
            <Copy v-else :size="13" aria-hidden="true" />
            <span>{{ isDraftCopied ? '已复制消息' : '复制沟通消息' }}</span>
          </button>
        </div>
      </div>

      <!-- Next Step -->
      <div class="item-field">
        <span class="field-label">未谈拢或缺材料时后续动作：</span>
        <p class="field-value highlight-tip">{{ item.next_step }}</p>
      </div>
    </div>
  </article>
</template>

<style scoped>
.negotiation-card {
  border-left: 3px solid var(--color-primary, #2563eb);
}

.neg-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
}

.neg-badge {
  background: #eff6ff;
  color: var(--color-primary, #2563eb);
}

.neg-topic {
  margin: 0;
  font-size: var(--text-sm, 14px);
  font-weight: 600;
  color: var(--color-text, #0f172a);
}

.to-confirm-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.to-confirm-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text, #334155);
  line-height: 1.5;
  background: var(--color-surface-sunken, #f8fafc);
  padding: 6px 10px;
  border-radius: 4px;
  border: 1px solid var(--color-border, #e2e8f0);
}

.tc-icon {
  color: #ea580c;
  flex-shrink: 0;
  margin-top: 2px;
}

.editable-draft-field {
  background: #fffdfa;
  border: 1px solid #fed7aa;
  border-radius: 6px;
  padding: 10px 12px;
}

.draft-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.draft-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.draft-status-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  font-weight: 500;
}

.draft-status-badge.modified {
  background: #ffedd5;
  color: #c2410c;
  border: 1px solid #fdba74;
}

.draft-status-badge.original {
  background: #f1f5f9;
  color: #64748b;
  border: 1px solid #e2e8f0;
}

.draft-char-count {
  font-size: 11px;
  color: #94a3b8;
}

.draft-char-count.is-overflow {
  color: #ef4444;
  font-weight: 600;
}

.draft-textarea {
  width: 100%;
  box-sizing: border-box;
  font-size: var(--text-xs, 13px);
  color: var(--color-text, #0f172a);
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 8px 10px;
  line-height: 1.5;
  resize: vertical;
  outline: none;
  transition: border-color 0.15s ease;
}

.draft-textarea:focus {
  border-color: var(--color-primary, #2563eb);
}

.draft-actions-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
  flex-wrap: wrap;
}

.draft-hint-text {
  font-size: 11px;
  color: #64748b;
  line-height: 1.4;
  flex: 1;
  min-width: 200px;
}

.copy-draft-btn {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.copy-draft-btn.is-copied {
  background: #dcfce7 !important;
  color: #15803d !important;
  border-color: #86efac !important;
}

.copy-draft-btn.is-failed {
  background: #fee2e2 !important;
  color: #b91c1c !important;
  border-color: #fca5a5 !important;
}

.copy-draft-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.item-card {
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.item-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--color-surface-sunken, #f1f5f9);
}

.item-index-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 4px;
}

.item-copy-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 4px;
  border: 1px solid var(--color-border, #e2e8f0);
  background: var(--color-surface-sunken, #f8fafc);
  color: var(--color-text-secondary, #64748b);
  cursor: pointer;
  transition: all 0.15s ease;
  flex-shrink: 0;
}

.item-copy-btn:hover {
  background: #e2e8f0;
  color: var(--color-text, #0f172a);
}

.item-copy-btn.is-copied {
  background: #dcfce7;
  color: #15803d;
  border-color: #86efac;
}

.item-copy-btn.is-failed {
  background: #fee2e2;
  color: #b91c1c;
  border-color: #fca5a5;
}

.item-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.item-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary, #64748b);
}

.field-value {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text, #0f172a);
  line-height: 1.5;
}

.highlight-tip {
  color: #b45309;
  background: #fffbeb;
  padding: 6px 10px;
  border-radius: 4px;
  border: 1px solid #fef3c7;
}

.item-references-box {
  background: #f8fafc;
  border-left: 3px solid #94a3b8;
  padding: 8px 12px;
  border-radius: 0 4px 4px 0;
}

.references-title {
  font-size: 11px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 4px;
}

.references-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ref-item {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  font-size: 11px;
}

.ref-source-tag {
  color: var(--color-primary, #2563eb);
  font-weight: 500;
}

.ref-quote {
  color: #475569;
  font-style: italic;
}
</style>
