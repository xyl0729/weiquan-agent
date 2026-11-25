<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import type { FactField, SessionFactsResponse } from '@/api/types';
import Modal from './Modal.vue';
import { AlertCircle, CheckCircle2, Clock, ExternalLink, HelpCircle, RotateCcw } from 'lucide-vue-next';
import { formatFactValue } from '@/utils/labels';

const props = defineProps<{
  facts: SessionFactsResponse | null;
  loading: boolean;
  error: string;
  busy: boolean;
}>();

const emit = defineEmits<{
  close: [];
  submit: [updates: Record<string, string | number | boolean | null>];
  jump: [turnId: string];
  refresh: [];
}>();

interface FieldEdit {
  value: any;
  modified: boolean;
  withdrawn: boolean;
}

// Local draft of modified values: key -> { value, modified, withdrawn }
const editedValues = reactive<Record<string, FieldEdit>>({});
const showPreview = ref(false);

// Initialize editedValues when facts change
watch(
  () => props.facts,
  (newFacts) => {
    for (const key of Object.keys(editedValues)) {
      delete editedValues[key];
    }
    if (newFacts?.fields) {
      for (const field of newFacts.fields) {
        editedValues[field.key] = {
          value: field.value,
          modified: false,
          withdrawn: false,
        };
      }
    }
    showPreview.value = false;
  },
  { immediate: true }
);

function onFieldValueChange(key: string, val: any) {
  const current = editedValues[key];
  if (!current) {
    editedValues[key] = { value: val, modified: true, withdrawn: false };
  } else {
    current.value = val;
    current.modified = true;
    current.withdrawn = false;
  }
}

function onConfirmCurrent(field: FactField) {
  const current = editedValues[field.key];
  if (!current) {
    editedValues[field.key] = { value: field.value, modified: true, withdrawn: false };
  } else {
    current.value = field.value;
    current.modified = true;
    current.withdrawn = false;
  }
}

function onWithdrawField(field: FactField) {
  const current = editedValues[field.key];
  if (!current) {
    editedValues[field.key] = { value: null, modified: true, withdrawn: true };
  } else {
    current.value = null;
    current.modified = true;
    current.withdrawn = true;
  }
}

function onResetField(field: FactField) {
  const current = editedValues[field.key];
  if (current) {
    current.value = field.value;
    current.modified = false;
    current.withdrawn = false;
  }
}

// Field-level validation: strictly validate number, integer, date, enum, boolean
const fieldErrors = computed<Record<string, string>>(() => {
  if (!props.facts?.fields) return {};
  const errors: Record<string, string> = {};

  for (const field of props.facts.fields) {
    const edit = editedValues[field.key];
    if (!edit || !edit.modified || edit.withdrawn) continue;

    const val = edit.value;
    if (val === null || val === undefined || val === '') {
      if (field.required) {
        errors[field.key] = '此项为必填事实，不能留空；如无此事实请点击撤回。';
      }
      continue;
    }

    if (field.type === 'number') {
      const num = typeof val === 'number' ? val : Number(String(val).trim());
      if (Number.isNaN(num) || !Number.isFinite(num)) {
        errors[field.key] = '请输入有效的数值，不能为 NaN 或无穷大。';
      }
    } else if (field.type === 'integer') {
      const num = typeof val === 'number' ? val : Number(String(val).trim());
      if (Number.isNaN(num) || !Number.isInteger(num) || !Number.isFinite(num)) {
        errors[field.key] = '请输入有效的整数。';
      }
    } else if (field.type === 'date') {
      const str = String(val).trim();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(str) || Number.isNaN(new Date(str).getTime())) {
        errors[field.key] = '请输入有效的日期（格式：YYYY-MM-DD）。';
      }
    } else if (field.type === 'enum') {
      const str = String(val).trim();
      const validOptions = (field.options || []).map((o) => o.value);
      if (validOptions.length > 0 && !validOptions.includes(str)) {
        errors[field.key] = '请选择有效的选项。';
      }
    }
  }

  return errors;
});

const hasErrors = computed(() => Object.keys(fieldErrors.value).length > 0);

// Compute the diff updates to send to backend: strictly typed, only modified fields
const pendingUpdates = computed<Record<string, string | number | boolean | null>>(() => {
  if (!props.facts?.fields || hasErrors.value) return {};
  const updates: Record<string, string | number | boolean | null> = {};

  for (const field of props.facts.fields) {
    const edit = editedValues[field.key];
    if (!edit || !edit.modified) continue;

    if (edit.withdrawn) {
      updates[field.key] = null;
      continue;
    }

    const val = edit.value;
    if (val === null || val === undefined || val === '') {
      updates[field.key] = null;
      continue;
    }

    if (field.type === 'boolean') {
      updates[field.key] = Boolean(val);
    } else if (field.type === 'number') {
      const num = typeof val === 'number' ? val : Number(String(val).trim());
      updates[field.key] = num;
    } else if (field.type === 'integer') {
      const num = typeof val === 'number' ? val : Number(String(val).trim());
      updates[field.key] = Math.trunc(num);
    } else {
      updates[field.key] = String(val).trim();
    }
  }

  return updates;
});

const hasChanges = computed(() => Object.keys(pendingUpdates.value).length > 0);

function reviewStateLabel(state: FactField['review_state']) {
  if (state === 'confirmed') return '已确认';
  if (state === 'missing') return '待补充';
  return '待核对';
}

function reviewStateClass(state: FactField['review_state']) {
  if (state === 'confirmed') return 'state-confirmed';
  if (state === 'missing') return 'state-missing';
  return 'state-unconfirmed';
}

function formatPreviewField(field: FactField | undefined, val: any): string {
  if (val === null || val === undefined || val === '') return '';
  if (typeof val === 'boolean' || field?.type === 'boolean') {
    return val ? '是' : '否';
  }
  if (field?.type === 'enum' && field.options) {
    const opt = field.options.find((o) => o.value === val);
    if (opt?.label) return opt.label;
  }
  return formatFactValue(val);
}

function onSubmit() {
  if (!hasChanges.value || hasErrors.value) return;
  emit('submit', pendingUpdates.value);
}
</script>

<template>
  <Modal
    title="核对案件事实"
    :busy="busy || loading"
    @close="emit('close')"
  >
    <div class="facts-modal-wrap">
      <!-- Legal Notice & Disclaimer Banner -->
      <div class="facts-disclaimer-banner" role="note">
        <AlertCircle :size="15" class="banner-icon" aria-hidden="true" />
        <p class="banner-text">
          以下事实根据对话及证明材料提取。<strong>材料标注仅作案情记录参考，不构成司法真实性认证</strong>。请逐项核对并确认。
        </p>
      </div>

      <!-- Loading State -->
      <div v-if="loading" class="facts-loading" aria-live="polite">
        <Clock :size="16" class="spin-icon" aria-hidden="true" />
        <span>正在加载当前案件事实…</span>
      </div>

      <!-- Error State -->
      <p v-else-if="error" class="live-error" role="alert">
        {{ error }}
      </p>

      <!-- Empty Scenario / No Formal Scenario Case -->
      <div v-else-if="!facts || !facts.fields || facts.fields.length === 0" class="facts-empty-box">
        <HelpCircle :size="24" class="empty-icon" aria-hidden="true" />
        <h4 class="empty-title">暂未提取出结构化事实项</h4>
        <p class="empty-desc">
          当前咨询尚未确定具体法律纠纷场景。请在对话中进一步补充纠纷经过，由维权助手自动提取核对字段。
        </p>
      </div>

      <!-- Fields List -->
      <div v-else class="facts-content">
        <!-- Change Preview Step -->
        <div v-if="showPreview" class="facts-preview-panel">
          <h4 class="preview-title">改动预览确认</h4>
          <p class="preview-desc">
            本次确认将在本地追加事实核对记录，<strong>不调用模型、不扣除模型额度</strong>，旧答复保持原样。
          </p>
          <ul class="preview-list" role="list">
            <li
              v-for="(val, k) in pendingUpdates"
              :key="k"
              class="preview-item"
            >
              <span class="preview-label">
                {{ facts.fields.find(f => f.key === k)?.label || k }}:
              </span>
              <span v-if="val === null" class="preview-withdrawn">撤回 / 清除该事实</span>
              <span v-else class="preview-value">{{ formatPreviewField(facts.fields.find(f => f.key === k), val) }}</span>
            </li>
          </ul>
        </div>

        <!-- Normal Fields Form -->
        <div v-else class="facts-fields-list">
          <div
            v-for="field in facts.fields"
            :key="field.key"
            class="fact-field-card"
            :class="{ 'is-edited': editedValues[field.key]?.modified, 'has-error': Boolean(fieldErrors[field.key]) }"
          >
            <div class="field-card-header">
              <div class="field-label-group">
                <span :id="`fact-label-${field.key}`" class="field-label">{{ field.label }}</span>
                <span v-if="field.required" class="field-required-badge">必填</span>
                <span class="field-state-badge" :class="reviewStateClass(field.review_state)">
                  {{ reviewStateLabel(field.review_state) }}
                </span>
                <span v-if="editedValues[field.key]?.modified" class="field-modified-badge">
                  {{ editedValues[field.key]?.withdrawn ? '已撤回' : '已改动' }}
                </span>
              </div>
              <div class="field-header-actions">
                <button
                  v-if="field.review_state !== 'confirmed' && !editedValues[field.key]?.modified && field.value !== null"
                  type="button"
                  class="live-button live-button-xs field-action-btn"
                  :disabled="busy"
                  @click="onConfirmCurrent(field)"
                >
                  <CheckCircle2 :size="12" aria-hidden="true" />
                  <span>确认当前值</span>
                </button>
                <button
                  v-if="editedValues[field.key]?.modified"
                  type="button"
                  class="live-text-button live-button-xs field-action-btn"
                  :disabled="busy"
                  title="恢复原状"
                  @click="onResetField(field)"
                >
                  <RotateCcw :size="12" aria-hidden="true" />
                  <span>复原</span>
                </button>
                <button
                  v-if="field.value !== null || editedValues[field.key]?.value !== null"
                  type="button"
                  class="live-text-button live-button-xs field-action-btn field-withdraw-btn"
                  :disabled="busy"
                  @click="onWithdrawField(field)"
                >
                  撤回
                </button>
              </div>
            </div>

            <!-- Field Input -->
            <div class="field-input-wrap">
              <!-- Boolean Field -->
              <div v-if="field.type === 'boolean'" class="field-radio-group" role="group" :aria-labelledby="`fact-label-${field.key}`">
                <label class="radio-label">
                  <input
                    type="radio"
                    :name="`fact-${field.key}`"
                    :value="true"
                    :checked="editedValues[field.key]?.value === true"
                    :disabled="busy || editedValues[field.key]?.withdrawn"
                    @change="onFieldValueChange(field.key, true)"
                  />
                  <span>是</span>
                </label>
                <label class="radio-label">
                  <input
                    type="radio"
                    :name="`fact-${field.key}`"
                    :value="false"
                    :checked="editedValues[field.key]?.value === false"
                    :disabled="busy || editedValues[field.key]?.withdrawn"
                    @change="onFieldValueChange(field.key, false)"
                  />
                  <span>否</span>
                </label>
              </div>

              <!-- Enum Field -->
              <select
                v-else-if="field.type === 'enum'"
                :aria-labelledby="`fact-label-${field.key}`"
                class="field-select-input"
                :value="editedValues[field.key]?.value ?? ''"
                :disabled="busy || editedValues[field.key]?.withdrawn"
                @change="onFieldValueChange(field.key, ($event.target as HTMLSelectElement).value)"
              >
                <option value="">未选择</option>
                <option
                  v-for="opt in field.options"
                  :key="opt.value"
                  :value="opt.value"
                >
                  {{ opt.label }}
                </option>
              </select>

              <!-- Date Field -->
              <input
                v-else-if="field.type === 'date'"
                :aria-labelledby="`fact-label-${field.key}`"
                type="date"
                class="field-text-input"
                :value="editedValues[field.key]?.value ?? ''"
                :disabled="busy || editedValues[field.key]?.withdrawn"
                @input="onFieldValueChange(field.key, ($event.target as HTMLInputElement).value)"
              />

              <!-- Number / Integer Field -->
              <input
                v-else-if="field.type === 'number' || field.type === 'integer'"
                :aria-labelledby="`fact-label-${field.key}`"
                type="number"
                :step="field.type === 'integer' ? '1' : 'any'"
                class="field-text-input"
                :value="editedValues[field.key]?.value ?? ''"
                :disabled="busy || editedValues[field.key]?.withdrawn"
                placeholder="请输入数值"
                @input="onFieldValueChange(field.key, ($event.target as HTMLInputElement).value)"
              />

              <!-- String / Default Field -->
              <input
                v-else
                :aria-labelledby="`fact-label-${field.key}`"
                type="text"
                class="field-text-input"
                :value="editedValues[field.key]?.value ?? ''"
                :disabled="busy || editedValues[field.key]?.withdrawn"
                placeholder="请输入事实内容"
                @input="onFieldValueChange(field.key, ($event.target as HTMLInputElement).value)"
              />

              <!-- Field Error Message -->
              <span v-if="fieldErrors[field.key]" class="field-error-text" role="alert">
                {{ fieldErrors[field.key] }}
              </span>
            </div>

            <!-- Source Excerpt & Turn Jump Link -->
            <div v-if="field.source_excerpt || field.source_turn_id" class="field-source-box">
              <span class="source-label">陈述依据：</span>
              <span v-if="field.source_excerpt" class="source-quote">“{{ field.source_excerpt }}”</span>
              <button
                v-if="field.source_turn_id"
                type="button"
                class="source-jump-btn"
                :disabled="busy"
                @click="emit('jump', field.source_turn_id)"
              >
                <ExternalLink :size="11" aria-hidden="true" />
                <span>定位到对话</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- Dialog Bottom Actions -->
      <div class="live-dialog-actions facts-footer-actions">
        <template v-if="showPreview">
          <button
            type="button"
            class="live-button"
            :disabled="busy"
            @click="showPreview = false"
          >
            返回修改
          </button>
          <button
            type="button"
            class="live-button live-primary"
            :disabled="busy || !hasChanges || hasErrors"
            @click="onSubmit"
          >
            {{ busy ? '正在保存…' : '确认并保存案情' }}
          </button>
        </template>
        <template v-else>
          <button
            type="button"
            class="live-button"
            :disabled="busy"
            @click="emit('close')"
          >
            取消
          </button>
          <button
            v-if="facts?.fields && facts.fields.length > 0"
            type="button"
            class="live-button live-primary"
            :disabled="busy || !hasChanges || hasErrors"
            @click="showPreview = true"
          >
            改动预览
          </button>
        </template>
      </div>
    </div>
  </Modal>
</template>

<style scoped>
.facts-modal-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: 70vh;
}

.facts-disclaimer-banner {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: 8px 12px;
  background-color: var(--ink-50);
  border: 1px solid var(--ink-200);
  border-radius: var(--radius-sm);
  color: var(--ink-800);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.banner-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--ink-700);
}

.banner-text {
  margin: 0;
}

.facts-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 32px 16px;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.spin-icon {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.facts-empty-box {
  text-align: center;
  padding: 32px 16px;
  color: var(--color-text-secondary);
}

.empty-icon {
  margin-bottom: var(--space-2);
  color: var(--gray-400);
}

.empty-title {
  margin: 0 0 6px;
  font-size: var(--text-sm);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
}

.empty-desc {
  margin: 0 auto;
  font-size: var(--text-xs);
  max-width: 380px;
  line-height: var(--leading-normal);
}

.facts-content {
  overflow-y: auto;
  max-height: 50vh;
  padding-right: 4px;
}

.facts-fields-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.fact-field-card {
  padding: 12px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  transition: border-color var(--duration-fast);
}

.fact-field-card.is-edited {
  border-color: var(--ink-500);
  background-color: var(--color-surface-subtle);
}

.fact-field-card.has-error {
  border-color: var(--color-danger);
  background-color: var(--color-surface-subtle);
}

.field-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.field-label-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.field-label {
  font-size: var(--text-sm);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
}

.field-required-badge {
  font-size: 10px;
  color: var(--cinnabar-600);
  background-color: var(--cinnabar-50);
  border: 1px solid rgba(181, 65, 47, 0.2);
  padding: 1px 4px;
  border-radius: var(--radius-xs);
}

.field-state-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: var(--radius-full);
}

.state-confirmed {
  background-color: var(--color-success-soft);
  color: var(--color-success);
}

.state-unconfirmed {
  background-color: var(--ink-50);
  color: var(--ink-700);
  border: 1px solid var(--ink-200);
}

.state-missing {
  background-color: var(--gray-100);
  color: var(--gray-600);
}

.field-modified-badge {
  font-size: 10px;
  background-color: var(--color-warning-soft);
  color: var(--color-warning);
  padding: 1px 5px;
  border-radius: var(--radius-xs);
}

.field-header-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.field-action-btn {
  font-size: 11px;
  padding: 2px 6px;
  min-height: 24px;
}

.field-withdraw-btn {
  color: var(--gray-600);
}

.field-withdraw-btn:hover {
  color: var(--cinnabar-600);
}

.field-input-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field-text-input,
.field-select-input {
  width: 100%;
  box-sizing: border-box;
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  font-size: var(--text-sm);
  color: var(--color-text);
  background-color: var(--color-surface);
}

.field-text-input:focus,
.field-select-input:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: 0 0 0 2px rgba(29, 61, 99, 0.15);
}

.field-error-text {
  font-size: var(--text-xs);
  color: var(--cinnabar-600);
  line-height: var(--leading-normal);
}

.field-radio-group {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 4px 0;
}

.radio-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm);
  color: var(--color-text);
  cursor: pointer;
}

.field-source-box {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  padding-top: 4px;
  border-top: 1px dashed var(--color-divider);
  flex-wrap: wrap;
}

.source-label {
  color: var(--gray-500);
  flex-shrink: 0;
}

.source-quote {
  color: var(--ink-800);
  font-style: italic;
}

.source-jump-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  background: transparent;
  border: none;
  color: var(--color-link);
  font-size: 11px;
  cursor: pointer;
  padding: 0;
}

.source-jump-btn:hover {
  text-decoration: underline;
  color: var(--ink-800);
}

.facts-preview-panel {
  padding: 12px;
  background-color: var(--gray-50);
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border);
}

.preview-title {
  margin: 0 0 4px;
  font-size: var(--text-sm);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
}

.preview-desc {
  margin: 0 0 12px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.preview-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.preview-item {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: var(--text-sm);
}

.preview-label {
  color: var(--gray-600);
  min-width: 80px;
}

.preview-value {
  color: var(--ink-900);
  font-weight: var(--weight-semibold);
}

.preview-withdrawn {
  color: var(--cinnabar-600);
  font-style: italic;
}

.facts-footer-actions {
  margin-top: var(--space-2);
}
</style>
