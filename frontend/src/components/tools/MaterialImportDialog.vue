<script setup lang="ts">
import { computed } from 'vue';
import Modal from '@/live/Modal.vue';
import type { EvidenceCandidate, DateCandidate } from '@/composables/materialWorkbenchImport';
import {
  FileCheck,
  Calendar,
  AlertCircle,
  AlertTriangle,
  RotateCcw,
  Check,
  Loader2,
  FileText,
  Paperclip,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    modelValue: boolean;
    sessionId: string | null;
    targetCaseTitle: string;
    evidenceCandidates: EvidenceCandidate[];
    dateCandidates: DateCandidate[];
    truncationNotices?: string[];
    busy?: boolean;
    errorMessage?: string;
    conflictMessage?: string;
    ownershipReady?: boolean;
  }>(),
  {
    truncationNotices: () => [],
    busy: false,
    errorMessage: '',
    conflictMessage: '',
    ownershipReady: true,
  }
);

const emit = defineEmits<{
  'update:modelValue': [val: boolean];
  'confirm': [];
  'reload-baseline': [];
  'close': [];
}>();

const selectedEvidenceCount = computed(() => {
  return (props.evidenceCandidates || []).filter((e) => e.selected).length;
});

const selectedDateCount = computed(() => {
  return (props.dateCandidates || []).filter((d) => d.selected).length;
});

const canSubmit = computed(() => {
  if (props.busy || !props.ownershipReady) return false;
  return selectedEvidenceCount.value > 0 || selectedDateCount.value > 0;
});

function handleClose() {
  if (props.busy) return;
  emit('close');
  emit('update:modelValue', false);
}
</script>

<template>
  <Modal
    v-if="modelValue"
    :title="'加入当前案件工作台'"
    :busy="busy"
    :compact="true"
    @close="handleClose"
  >
    <div class="material-import-dialog-body">
      <!-- Target Case Indicator Banner -->
      <header class="target-case-card" role="region" aria-label="目标案件信息">
        <div class="target-case-label-row">
          <span class="target-case-tag">目标案件</span>
        </div>
        <h3 class="target-case-title">{{ targetCaseTitle || '当前咨询案件' }}</h3>
        <p class="target-case-desc">
          将审阅发现的客观证据条目与待核对时间线线索导入至该案件工作台。线索不会自动作为既定事实。
        </p>
      </header>

      <!-- Truncation / Notice Alerts -->
      <div
        v-if="truncationNotices && truncationNotices.length > 0"
        class="import-notices-group"
        role="status"
      >
        <div
          v-for="(notice, nIdx) in truncationNotices"
          :key="nIdx"
          class="import-notice-pill"
        >
          <AlertCircle :size="14" aria-hidden="true" />
          <span>{{ notice }}</span>
        </div>
      </div>

      <!-- Conflict Notice (409) -->
      <div v-if="conflictMessage" class="conflict-alert-box" role="alert">
        <AlertTriangle :size="16" class="alert-icon" aria-hidden="true" />
        <div class="conflict-body">
          <strong>基线版本冲突：</strong>
          <span>{{ conflictMessage }}</span>
        </div>
        <button
          type="button"
          class="live-button live-button-sm reload-baseline-btn"
          :disabled="busy"
          @click="emit('reload-baseline')"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>重新读取基线</span>
        </button>
      </div>

      <!-- General Error Alert -->
      <div v-else-if="errorMessage" class="error-alert-box" role="alert">
        <AlertCircle :size="16" class="alert-icon" aria-hidden="true" />
        <span class="error-text">{{ errorMessage }}</span>
      </div>

      <div class="import-sections-container">
        <!-- Section 1: Evidence Candidates -->
        <section class="import-section" aria-label="证据材料候选">
          <div class="section-title-row">
            <div class="section-title-left">
              <FileCheck :size="16" class="section-icon" aria-hidden="true" />
              <h4 class="section-heading">证据材料候选（最多3项）</h4>
            </div>
            <span class="selected-counter">已勾选 {{ selectedEvidenceCount }} / {{ evidenceCandidates.length }}</span>
          </div>

          <div v-if="evidenceCandidates.length === 0" class="empty-candidate-hint">
            本次材料审阅未提取到拟定证据条目。
          </div>

          <div v-else class="candidates-list">
            <div
              v-for="ev in evidenceCandidates"
              :key="ev.id"
              class="candidate-item-card"
              :class="{ 'is-checked': ev.selected }"
            >
              <div class="candidate-checkbox-row">
                <label class="candidate-checkbox-label">
                  <input
                    v-model="ev.selected"
                    type="checkbox"
                    class="candidate-checkbox"
                    :disabled="busy"
                  />
                  <span class="candidate-title-text">勾选导入此证据</span>
                </label>
                <div class="candidate-origin-badge">
                  <Paperclip v-if="ev.origin === 'confirmed_attachment'" :size="12" aria-hidden="true" />
                  <FileText v-else :size="12" aria-hidden="true" />
                  <span>{{ ev.origin === 'confirmed_attachment' ? '材料附件' : '粘贴文本' }}</span>
                </div>
              </div>

              <!-- Attachment Bound / Note Notice -->
              <div class="candidate-bound-pill">
                <span>{{ ev.boundNotice }}</span>
              </div>

              <!-- Editable Name -->
              <div class="import-field-group">
                <label :for="'ev-name-' + ev.id" class="field-sublabel">证据名称</label>
                <input
                  :id="'ev-name-' + ev.id"
                  v-model="ev.name"
                  type="text"
                  class="base-input import-input"
                  maxlength="160"
                  placeholder="证据名称（如：付款凭证截图）"
                  :disabled="busy"
                />
              </div>

              <!-- Editable Purpose -->
              <div class="import-field-group">
                <label :for="'ev-purpose-' + ev.id" class="field-sublabel">拟证明目的</label>
                <textarea
                  :id="'ev-purpose-' + ev.id"
                  v-model="ev.purpose"
                  class="base-input import-input import-textarea"
                  rows="2"
                  maxlength="500"
                  placeholder="需与原件核对"
                  :disabled="busy"
                ></textarea>
              </div>

              <!-- Editable Notes -->
              <div class="import-field-group">
                <label :for="'ev-notes-' + ev.id" class="field-sublabel">证据备注（段落编号非PDF页码）</label>
                <input
                  :id="'ev-notes-' + ev.id"
                  v-model="ev.notes"
                  type="text"
                  class="base-input import-input"
                  maxlength="1000"
                  placeholder="来源材料说明与段落提示"
                  :disabled="busy"
                />
              </div>

              <!-- Paragraphs Excerpt Drawer -->
              <div v-if="ev.paragraphs && ev.paragraphs.length > 0" class="original-paragraphs-box">
                <div class="box-header-label">来源原文段落：</div>
                <div
                  v-for="para in ev.paragraphs"
                  :key="para.index"
                  class="para-line"
                >
                  <span class="para-tag">第{{ para.index }}段</span>
                  <p class="para-content">{{ para.text }}</p>
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- Section 2: Date Clue Candidates -->
        <section class="import-section" aria-label="时间线日期线索候选">
          <div class="section-title-row">
            <div class="section-title-left">
              <Calendar :size="16" class="section-icon" aria-hidden="true" />
              <h4 class="section-heading">日期线索候选（最多30项去重）</h4>
            </div>
            <span class="selected-counter">已勾选 {{ selectedDateCount }} / {{ dateCandidates.length }}</span>
          </div>

          <div class="clue-nature-banner" role="note">
            <AlertCircle :size="13" aria-hidden="true" />
            <span>仅作为待核对线索保存，不自动改写案情</span>
          </div>

          <div v-if="dateCandidates.length === 0" class="empty-candidate-hint">
            未发现符合1900至9998年间的有效日期线索。
          </div>

          <div v-else class="candidates-list">
            <div
              v-for="dt in dateCandidates"
              :key="dt.id"
              class="candidate-item-card"
              :class="{ 'is-checked': dt.selected }"
            >
              <div class="candidate-checkbox-row">
                <label class="candidate-checkbox-label">
                  <input
                    v-model="dt.selected"
                    type="checkbox"
                    class="candidate-checkbox"
                    :disabled="busy"
                  />
                  <span class="candidate-title-text">导入为时间线线索</span>
                </label>
                <span class="date-badge">{{ dt.happened_on }}</span>
              </div>

              <!-- Source Paragraph Quote -->
              <div class="date-quote-row">
                <span class="quote-tag">第{{ dt.paragraph_index }}段摘录：</span>
                <span class="quote-text">“{{ dt.excerpt }}”</span>
              </div>

              <!-- Editable Happened On -->
              <div class="import-field-group">
                <label :for="'dt-date-' + dt.id" class="field-sublabel">事件日期（YYYY-MM-DD）</label>
                <input
                  :id="'dt-date-' + dt.id"
                  v-model="dt.happened_on"
                  type="text"
                  class="base-input import-input"
                  maxlength="10"
                  placeholder="2026-03-01"
                  :disabled="busy"
                />
              </div>

              <!-- Editable Title -->
              <div class="import-field-group">
                <label :for="'dt-title-' + dt.id" class="field-sublabel">事件标题</label>
                <input
                  :id="'dt-title-' + dt.id"
                  v-model="dt.title"
                  type="text"
                  class="base-input import-input"
                  maxlength="160"
                  placeholder="如：合同签订日期线索"
                  :disabled="busy"
                />
              </div>

              <!-- Editable Notes -->
              <div class="import-field-group">
                <label :for="'dt-notes-' + dt.id" class="field-sublabel">备注说明（段落编号非PDF页码）</label>
                <input
                  :id="'dt-notes-' + dt.id"
                  v-model="dt.notes"
                  type="text"
                  class="base-input import-input"
                  maxlength="1000"
                  placeholder="线索核对备注"
                  :disabled="busy"
                />
              </div>
            </div>
          </div>
        </section>
      </div>

      <!-- Footer Actions -->
      <footer class="import-dialog-footer">
        <button
          type="button"
          class="live-button"
          :disabled="busy"
          @click="handleClose"
        >
          取消
        </button>

        <button
          type="button"
          class="live-button live-primary confirm-import-btn"
          :disabled="!canSubmit || busy"
          @click="emit('confirm')"
        >
          <Loader2 v-if="busy" :size="14" class="btn-spinner" aria-hidden="true" />
          <Check v-else :size="14" aria-hidden="true" />
          <span>{{ busy ? '正在导入工作台…' : '确认导入所选项' }}</span>
        </button>
      </footer>
    </div>
  </Modal>
</template>

<style scoped>
.material-import-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
  color: var(--color-text);
  overflow-x: hidden;
}

.target-case-card {
  padding: 12px 14px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  box-sizing: border-box;
}

.target-case-label-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  flex-wrap: wrap;
}

.target-case-tag {
  font-size: 11px;
  font-weight: 700;
  color: var(--color-info-text);
  background-color: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  padding: 1px 6px;
  border-radius: 4px;
}

.target-case-title {
  margin: 0 0 4px;
  font-size: 14px;
  font-weight: 700;
  color: var(--color-text);
  white-space: normal;
  word-break: break-word;
  overflow-wrap: break-word;
  line-height: 1.4;
}

.target-case-desc {
  margin: 0;
  font-size: 12px;
  color: var(--color-text-secondary);
  line-height: 1.4;
}

.import-notices-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.import-notice-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background-color: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  border-radius: 6px;
  font-size: 12px;
  color: var(--color-info-text);
}

.conflict-alert-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: 6px;
  color: var(--color-warning-text);
  font-size: 12px;
  flex-wrap: wrap;
}

.conflict-body {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
}

.reload-baseline-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}

.error-alert-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background-color: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: 6px;
  color: var(--color-danger-text);
  font-size: 12px;
}

.import-sections-container {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-height: 520px;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 4px;
}

.import-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.section-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--color-border);
}

.section-title-left {
  display: flex;
  align-items: center;
  gap: 6px;
}

.section-icon {
  color: var(--color-info-text);
}

.section-heading {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  color: var(--color-text);
}

.selected-counter {
  font-size: 12px;
  color: var(--color-text-tertiary);
}

.clue-nature-banner {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  background-color: var(--color-surface-sunken);
  border-radius: 4px;
  font-size: 11px;
  color: var(--color-text-secondary);
}

.empty-candidate-hint {
  font-size: 12px;
  color: var(--color-text-tertiary);
  padding: 8px 0;
}

.candidates-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.candidate-item-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border-strong);
  border-radius: 6px;
  box-sizing: border-box;
  transition: border-color 0.15s, background-color 0.15s;
}

.candidate-item-card.is-checked {
  border-color: var(--color-primary);
  background-color: var(--color-surface-subtle);
}

.candidate-checkbox-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.candidate-checkbox-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-info-text);
}

.candidate-checkbox {
  width: 16px;
  height: 16px;
  cursor: pointer;
}

.candidate-origin-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-sunken);
  padding: 2px 6px;
  border-radius: 4px;
}

.date-badge {
  font-size: 11px;
  font-family: monospace;
  font-weight: 700;
  color: var(--color-info-text);
  background-color: var(--color-info-soft);
  padding: 2px 6px;
  border-radius: 4px;
}

.candidate-bound-pill {
  font-size: 11px;
  color: var(--color-text-tertiary);
  line-height: 1.3;
}

.date-quote-row {
  font-size: 12px;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-muted);
  padding: 4px 8px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xs, 4px);
  word-break: break-word;
}

.quote-tag {
  color: var(--color-text-tertiary);
}

.import-field-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.field-sublabel {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.import-input {
  width: 100%;
  box-sizing: border-box;
  font-size: 12px;
  padding: 5px 8px;
  border: 1px solid var(--color-border-strong);
  border-radius: 4px;
}

.import-textarea {
  resize: vertical;
  min-height: 48px;
  line-height: 1.4;
  font-family: inherit;
  box-sizing: border-box;
  max-width: 100%;
}

.original-paragraphs-box {
  margin-top: 4px;
  padding: 6px 8px;
  background-color: var(--color-surface-muted);
  border: 1px dashed var(--color-border-strong);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.box-header-label {
  font-size: 11px;
  font-weight: 700;
  color: var(--color-text-secondary);
}

.para-line {
  font-size: 11px;
  color: var(--color-text-secondary);
  display: flex;
  gap: 6px;
  align-items: flex-start;
  word-break: break-word;
}

.para-tag {
  color: var(--color-info-text);
  font-weight: 600;
  white-space: nowrap;
}

.para-content {
  margin: 0;
  line-height: 1.4;
}

.import-dialog-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--color-border);
}

.confirm-import-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.btn-spinner {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 480px) {
  .material-import-dialog-body {
    gap: 10px;
  }
  .import-sections-container {
    max-height: 400px;
  }
  .candidate-checkbox-row {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
  }
  .import-dialog-footer {
    flex-wrap: wrap;
    justify-content: flex-end;
  }
}
</style>
