<script setup lang="ts">
import { computed } from 'vue';
import type { ActionStatus, SessionActionsResponse } from '@/api/types';
import type { LocalActionEdit } from '@/composables/useCaseActions';
import Modal from './Modal.vue';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  HelpCircle,
  RotateCcw,
  Save,
} from 'lucide-vue-next';

const props = defineProps<{
  actionsData: SessionActionsResponse | null;
  loading: boolean;
  error: string;
  notice: string;
  busy: boolean;
  savingOrder: number | null;
  localEdits: Record<number, LocalActionEdit>;
}>();

const emit = defineEmits<{
  close: [];
  edit: [order: number, updates: { status?: ActionStatus; notes?: string }];
  save: [order: number];
  refresh: [];
  retry: [];
}>();

const hasPlan = computed(() => {
  return Boolean(props.actionsData?.plan_turn_id) && (props.actionsData?.actions.length ?? 0) > 0;
});

const statusOptions: { value: ActionStatus; label: string }[] = [
  { value: 'pending', label: '待处理' },
  { value: 'in_progress', label: '进行中' },
  { value: 'done', label: '已完成' },
];

function getEditStatus(order: number, fallback: ActionStatus): ActionStatus {
  return props.localEdits[order]?.status ?? fallback;
}

function getEditNotes(order: number, fallback: string): string {
  return props.localEdits[order]?.notes ?? fallback;
}

function isRowModified(order: number): boolean {
  return Boolean(props.localEdits[order]?.modified);
}

function formatTime(isoStr: string | null): string {
  if (!isoStr) return '';
  const d = new Date(isoStr);
  if (isNaN(d.getTime())) return '';
  const month = d.getMonth() + 1;
  const day = d.getDate();
  const hours = String(d.getHours()).padStart(2, '0');
  const minutes = String(d.getMinutes()).padStart(2, '0');
  return `${month}月${day}日 ${hours}:${minutes}`;
}

function onStatusChange(order: number, event: Event) {
  const select = event.target as HTMLSelectElement;
  emit('edit', order, { status: select.value as ActionStatus });
}

function onNotesInput(order: number, event: Event) {
  const textarea = event.target as HTMLTextAreaElement;
  emit('edit', order, { notes: textarea.value });
}

function onRetry() {
  emit('refresh');
}
</script>

<template>
  <Modal
    title="行动办理记录"
    :busy="busy || loading"
    @close="emit('close')"
  >
    <div class="actions-modal-wrap">
      <!-- Legal Notice & Disclaimer Banner -->
      <div class="actions-disclaimer-banner" role="note">
        <AlertCircle :size="15" class="banner-icon" aria-hidden="true" />
        <p class="banner-text">
          保存个人办理记录，不会替你执行操作或调用模型。
        </p>
      </div>

      <!-- Loading State -->
      <div v-if="loading" class="actions-loading" aria-live="polite">
        <Clock :size="16" class="spin-icon" aria-hidden="true" />
        <span>正在加载当前行动建议与办理记录…</span>
      </div>

      <!-- Initial Load Error State with Retry -->
      <div v-else-if="error && (!actionsData || !hasPlan)" class="actions-error-box" role="alert">
        <p class="live-error">{{ error }}</p>
        <button
          type="button"
          class="live-button live-button-sm retry-btn"
          :disabled="busy"
          @click="onRetry"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>重试加载</span>
        </button>
      </div>

      <!-- Normal Content State (when not loading and not in initial error) -->
      <template v-else>
        <!-- Save Error with Refresh -->
        <div v-if="error" class="actions-error-box" role="alert">
          <p class="live-error">{{ error }}</p>
          <button
            type="button"
            class="live-button live-button-sm retry-btn"
            :disabled="busy"
            @click="onRetry"
          >
            <RotateCcw :size="13" aria-hidden="true" />
            <span>刷新</span>
          </button>
        </div>

        <!-- Save Notice -->
        <div v-if="notice" class="actions-notice-banner" role="status">
          {{ notice }}
        </div>

        <!-- No Applicable Plan / Guidance / Changed Facts -->
        <div v-if="!hasPlan" class="actions-empty-box">
          <HelpCircle :size="24" class="empty-icon" aria-hidden="true" />
          <h4 class="empty-title">当前暂无可编辑的行动方案</h4>
          <p class="empty-desc">
            {{ actionsData?.unavailable_reason || '当前事实更新待重新计算，或当前咨询处于一般指导/紧急避险阶段，暂无适用的正式行动步骤。' }}
          </p>
          <div class="actions-empty-btn-wrap">
            <button
              type="button"
              class="live-button live-primary"
              @click="emit('close')"
            >
              返回对话继续沟通
            </button>
          </div>
        </div>

        <!-- Applicable Plan Actions List -->
        <div v-else class="actions-list" role="list">
          <div
            v-for="item in actionsData?.actions"
            :key="item.order"
            class="action-card"
            role="listitem"
          >
            <div class="action-card-header">
              <span class="action-step-badge">第{{ item.order }}步</span>
              <span class="action-text">{{ item.text }}</span>
            </div>

            <div class="action-fields">
              <!-- Status Select -->
              <div class="action-field-group">
                <label :for="`status-select-${item.order}`" class="action-field-label">
                  第{{ item.order }}步进度
                </label>
                <select
                  :id="`status-select-${item.order}`"
                  class="action-select"
                  :aria-label="`第${item.order}步进度`"
                  :value="getEditStatus(item.order, item.status)"
                  :disabled="busy || savingOrder === item.order"
                  @change="onStatusChange(item.order, $event)"
                >
                  <option
                    v-for="opt in statusOptions"
                    :key="opt.value"
                    :value="opt.value"
                  >
                    {{ opt.label }}
                  </option>
                </select>
              </div>

              <!-- Result / Notes Textarea -->
              <div class="action-field-group">
                <label :for="`notes-input-${item.order}`" class="action-field-label">
                  第{{ item.order }}步办理结果
                </label>
                <textarea
                  :id="`notes-input-${item.order}`"
                  class="action-textarea"
                  :aria-label="`第${item.order}步办理结果`"
                  rows="2"
                  placeholder="记录该步骤办理情况（如已发催告函、对方回复等），保存后可导出摘要…"
                  :value="getEditNotes(item.order, item.notes)"
                  :disabled="busy || savingOrder === item.order"
                  @input="onNotesInput(item.order, $event)"
                />
              </div>

              <!-- Card Bottom Meta & Save Action -->
              <div class="action-card-footer">
                <div class="action-meta-info">
                  <span v-if="item.updated_at" class="meta-time">
                    更新于 {{ formatTime(item.updated_at) }}
                  </span>
                  <span v-if="isRowModified(item.order)" class="meta-unsaved">
                    · 有未保存修改
                  </span>
                </div>

                <button
                  type="button"
                  class="live-button live-button-sm action-save-btn"
                  :class="{ 'live-primary': isRowModified(item.order) }"
                  :disabled="busy || savingOrder === item.order || !isRowModified(item.order)"
                  :aria-label="`保存第${item.order}步记录`"
                  @click="emit('save', item.order)"
                >
                  <Save v-if="savingOrder !== item.order" :size="13" aria-hidden="true" />
                  <Clock v-else :size="13" class="spin-icon" aria-hidden="true" />
                  <span>{{ savingOrder === item.order ? '正在保存…' : '保存记录' }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </template>

      <!-- Bottom Actions -->
      <div class="live-dialog-actions actions-modal-footer">
        <button
          type="button"
          class="live-button"
          :disabled="busy"
          @click="emit('close')"
        >
          关闭
        </button>
      </div>
    </div>
  </Modal>
</template>

<style scoped>
.actions-modal-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: calc(100dvh - 120px);
}

.actions-disclaimer-banner {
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
  flex-shrink: 0;
}

.banner-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--ink-700);
}

.banner-text {
  margin: 0;
}

.actions-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 36px 16px;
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

.actions-error-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 24px 16px;
}

.retry-btn {
  font-size: var(--text-xs);
}

.actions-notice-banner {
  padding: 8px 12px;
  background-color: var(--color-surface-hover);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  color: var(--color-text);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.actions-empty-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 32px 16px;
  gap: 8px;
  background-color: var(--gray-50);
  border-radius: var(--radius-md);
  border: 1px dashed var(--color-border);
}

.empty-icon {
  color: var(--gray-400);
}

.empty-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  color: var(--color-text);
}

.empty-desc {
  margin: 0;
  max-width: 380px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.actions-empty-btn-wrap {
  margin-top: 8px;
}

.actions-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 2px;
}

.action-card {
  padding: 12px;
  background-color: var(--gray-50);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.action-card-header {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.action-step-badge {
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--ink-800);
  background-color: var(--ink-100);
  padding: 2px 6px;
  border-radius: 3px;
  white-space: nowrap;
  flex-shrink: 0;
}

.action-text {
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
  color: var(--color-text);
  font-weight: var(--weight-medium);
}

.action-fields {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.action-field-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.action-field-label {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.action-select {
  height: 32px;
  padding: 4px 8px;
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-xs);
}

.action-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 6px 8px;
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-xs);
  line-height: 1.5;
  resize: vertical;
}

.action-card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 4px;
}

.action-meta-info {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.meta-unsaved {
  color: var(--color-warning-text);
  font-weight: var(--weight-medium);
}

.action-save-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
}

.actions-modal-footer {
  margin-top: auto;
  flex-shrink: 0;
  padding-top: var(--space-1);
}
</style>
