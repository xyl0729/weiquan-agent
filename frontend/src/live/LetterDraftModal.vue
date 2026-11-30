<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import type { LetterResponse, SavedLetter } from '@/api/types';
import Modal from './Modal.vue';
import DocumentExportReview from '@/components/common/DocumentExportReview.vue';
import { useDocumentExportReview } from '@/composables/useDocumentExportReview';
import {
  AlertCircle,
  AlertTriangle,
  Clock,
  Copy,
  Download,
  Eye,
  FileText,
  RotateCcw,
  Save,
} from 'lucide-vue-next';

const props = defineProps<{
  letterData: LetterResponse | null;
  loading: boolean;
  error: string;
  saving: boolean;
  saveError: string;
  saveNotice: string;
  busy: boolean;
  localTitle: string;
  localBody: string;
  isDirty: boolean;
  isHistorical: boolean;
  selectedPlanTurnId: string | null;
}>();

const emit = defineEmits<{
  close: [];
  'update:localTitle': [value: string];
  'update:localBody': [value: string];
  save: [];
  selectDraft: [planTurnId: string | null];
  retry: [];
  copyBody: [];
  downloadTxt: [];
  discard: [];
}>();

const previewMode = ref(false);
const confirmActionType = ref<'close' | 'switch' | null>(null);
const pendingSwitchTurnId = ref<string | null>(null);
const sourceTextExpanded = ref(false);

const continueEditBtn = ref<HTMLButtonElement | null>(null);
const discardBtn = ref<HTMLButtonElement | null>(null);
const confirmOverlayRef = ref<HTMLElement | null>(null);

const savedDrafts = computed<SavedLetter[]>(() => props.letterData?.saved_drafts ?? []);
const hasDraft = computed(() => Boolean(props.letterData?.draft));
const exportReview = useDocumentExportReview(() => [
  props.localTitle, props.localBody, props.letterData?.plan_turn_id,
  props.letterData?.required_before_send, props.selectedPlanTurnId,
], () => ({ title: props.localTitle, body: props.localBody, requiredBeforeSend: props.letterData?.required_before_send }));

function requestExport(action: 'copyBody' | 'downloadTxt') {
  if (!exportReview.requireConfirmation()) return;
  if (action === 'copyBody') emit('copyBody');
  else emit('downloadTxt');
}

const isSeed = computed(() => {
  const draft = props.letterData?.draft;
  return Boolean(draft && draft.revision === 0 && draft.updated_at === null);
});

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

const previewText = computed(() => {
  const lines: string[] = [];
  lines.push('【协商草稿，发送前请核对】');
  if (props.isHistorical) {
    lines.push('【历史草稿，尚未按新案情核对】');
  }
  if (props.isDirty) {
    lines.push('【注：当前包含未保存的本地修改】');
  }
  lines.push('');
  lines.push(`文书标题：${props.localTitle}`);
  lines.push('');
  lines.push('文书正文：');
  lines.push(props.localBody);

  if (props.letterData?.required_before_send?.length) {
    lines.push('');
    lines.push('发送前核对事项：');
    for (const item of props.letterData.required_before_send) {
      lines.push(`- ${item}`);
    }
  }

  return lines.join('\n');
});

function onTitleInput(event: Event) {
  const target = event.target as HTMLInputElement;
  emit('update:localTitle', target.value);
}

function onBodyInput(event: Event) {
  const target = event.target as HTMLTextAreaElement;
  emit('update:localBody', target.value);
}

let previousConfirmFocus: HTMLElement | null = null;
let inertHeader: { el: HTMLElement; original: boolean } | null = null;
let unmounted = false;

function isImeComposing(event: KeyboardEvent): boolean {
  return Boolean(event.isComposing || event.keyCode === 229 || event.which === 229);
}

function setOuterHeaderInert(locked: boolean) {
  if (locked) {
    if (inertHeader || typeof document === 'undefined') return;
    const modalPanel = confirmOverlayRef.value?.closest?.('.live-modal') as HTMLElement | null | undefined;
    const header =
      (modalPanel?.querySelector?.<HTMLElement>('.live-modal-header') ??
        document.querySelector?.<HTMLElement>('[data-live-modal] .live-modal-header')) ||
      null;
    if (header) {
      inertHeader = { el: header, original: Boolean(header.inert) };
      header.inert = true;
    }
    return;
  }
  if (inertHeader) {
    inertHeader.el.inert = inertHeader.original;
    inertHeader = null;
  }
}

function focusConfirmOverlay() {
  (continueEditBtn.value ?? confirmOverlayRef.value)?.focus?.();
}

function captureConfirmTriggerFocus() {
  if (typeof document === 'undefined') {
    previousConfirmFocus = null;
    return;
  }
  const active = document.activeElement;
  previousConfirmFocus = active instanceof HTMLElement ? active : null;
}

function restoreFocusAfterConfirm(fallbackToBody: boolean) {
  const targetFocus = previousConfirmFocus;
  previousConfirmFocus = null;
  void nextTick(() => {
    if (unmounted || typeof document === 'undefined') return;
    if (
      targetFocus &&
      targetFocus.isConnected &&
      !targetFocus.closest?.('[inert]') &&
      targetFocus !== document.body
    ) {
      targetFocus.focus();
      return;
    }
    if (fallbackToBody) {
      const bodyEl = document.getElementById('letter-body');
      if (bodyEl) {
        bodyEl.focus();
        return;
      }
    }
    const modalPanel = document.querySelector<HTMLElement>('[data-live-modal] .live-modal');
    modalPanel?.focus();
  });
}

function openDiscardConfirm(action: 'close' | 'switch', targetTurnId: string | null = null) {
  if (confirmActionType.value) {
    focusConfirmOverlay();
    return;
  }
  captureConfirmTriggerFocus();
  confirmActionType.value = action;
  pendingSwitchTurnId.value = targetTurnId;
}

function handleModalClose() {
  if (confirmActionType.value) {
    focusConfirmOverlay();
    return;
  }
  if (props.isDirty) {
    openDiscardConfirm('close', null);
    return;
  }
  emit('close');
}

function onDraftSelectChange(event: Event) {
  const select = event.target as HTMLSelectElement;
  const raw = select.value;
  const targetValue = raw === '__current__' || raw === '' ? null : raw;

  if (props.isDirty) {
    // Revert the visual select temporarily until confirmed
    select.value = props.selectedPlanTurnId ?? (props.letterData?.active_plan_turn_id ? '__current__' : '');
    openDiscardConfirm('switch', targetValue);
    return;
  }

  if (targetValue !== null) {
    emit('selectDraft', targetValue);
  } else if (props.letterData?.active_plan_turn_id) {
    emit('selectDraft', null);
  }
}

function cancelDiscard() {
  setOuterHeaderInert(false);
  confirmActionType.value = null;
  pendingSwitchTurnId.value = null;
  restoreFocusAfterConfirm(true);
}

function confirmDiscard() {
  const action = confirmActionType.value;
  const targetDraftId = pendingSwitchTurnId.value;

  setOuterHeaderInert(false);
  emit('discard');
  confirmActionType.value = null;
  pendingSwitchTurnId.value = null;

  if (action === 'close') {
    previousConfirmFocus = null;
    emit('close');
  } else if (action === 'switch') {
    emit('selectDraft', targetDraftId);
    restoreFocusAfterConfirm(false);
  } else {
    previousConfirmFocus = null;
  }
}

function trapConfirmTab(event: KeyboardEvent) {
  event.preventDefault();
  event.stopPropagation();
  event.stopImmediatePropagation?.();
  const focusables = [continueEditBtn.value, discardBtn.value].filter(Boolean) as HTMLElement[];
  if (focusables.length === 0) {
    confirmOverlayRef.value?.focus?.();
    return;
  }
  const active = typeof document !== 'undefined' ? (document.activeElement as HTMLElement | null) : null;
  const currentIndex = active ? focusables.indexOf(active) : -1;
  if (currentIndex >= 0) {
    const nextIndex = event.shiftKey
      ? (currentIndex - 1 + focusables.length) % focusables.length
      : (currentIndex + 1) % focusables.length;
    focusables[nextIndex]?.focus?.();
    return;
  }
  const target = event.shiftKey ? focusables[focusables.length - 1] : focusables[0];
  target?.focus?.();
}

function onConfirmKeyDown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (isImeComposing(event)) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation?.();
    cancelDiscard();
    return;
  }
  if (event.key === 'Tab') {
    trapConfirmTab(event);
  }
}

function onWindowKeyDownWhenConfirm(event: KeyboardEvent) {
  if (!confirmActionType.value) return;
  if (event.key === 'Escape') {
    if (isImeComposing(event)) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation?.();
    cancelDiscard();
    return;
  }
  if (event.key === 'Tab') {
    trapConfirmTab(event);
  }
}

function onWindowFocusInWhenConfirm(event: FocusEvent) {
  if (!confirmActionType.value) return;
  const overlay = confirmOverlayRef.value;
  const target = event.target;
  if (overlay && target && typeof overlay.contains === 'function' && overlay.contains(target as Node)) {
    return;
  }
  if (target === continueEditBtn.value || target === discardBtn.value || target === overlay) {
    return;
  }
  focusConfirmOverlay();
}

onMounted(() => {
  window.addEventListener('keydown', onWindowKeyDownWhenConfirm, true);
  window.addEventListener('focusin', onWindowFocusInWhenConfirm, true);
});

onBeforeUnmount(() => {
  unmounted = true;
  window.removeEventListener('keydown', onWindowKeyDownWhenConfirm, true);
  window.removeEventListener('focusin', onWindowFocusInWhenConfirm, true);
  setOuterHeaderInert(false);
  previousConfirmFocus = null;
});

watch(confirmActionType, async (val) => {
  if (val) {
    await nextTick();
    if (!unmounted && confirmActionType.value) {
      setOuterHeaderInert(true);
      focusConfirmOverlay();
    }
  } else {
    setOuterHeaderInert(false);
  }
});

// Reset preview mode when switching draft
watch(
  () => props.selectedPlanTurnId,
  () => {
    previewMode.value = false;
  }
);
</script>

<template>
  <Modal
    title="协商文书"
    :busy="busy || loading || saving"
    @close="handleModalClose"
  >
    <div class="letter-modal-wrap">
      <!-- Legal Notice & Disclaimer Banner -->
      <div class="letter-disclaimer-banner" role="note">
        <AlertCircle :size="15" class="banner-icon" aria-hidden="true" />
        <p class="banner-text">
          协商文书仅供个人参考核对，不会自动向对方发送或提交。发送前请务必确认案情事实。
        </p>
      </div>

      <!-- Historical Warning Banner -->
      <div v-if="isHistorical" class="letter-historical-banner" role="alert">
        <AlertTriangle :size="15" class="banner-warning-icon" aria-hidden="true" />
        <p class="banner-warning-text">
          <strong>历史草稿：</strong>此文书为历史案情草稿，尚未按最新案情核对，仅支持查阅与下载，不支持修改保存。
        </p>
      </div>

      <!-- Loading State -->
      <div v-if="loading" class="letter-loading" aria-live="polite">
        <Clock :size="16" class="spin-icon" aria-hidden="true" />
        <span>正在加载协商文书…</span>
      </div>

      <!-- Fetch Error State with Retry Button (Never misreported as no plan) -->
      <div v-else-if="error" class="letter-error-box" role="alert" :inert="Boolean(confirmActionType)">
        <p class="live-error">{{ error }}</p>
        <button
          type="button"
          class="live-button live-button-sm retry-btn"
          :disabled="busy"
          @click="emit('retry')"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>重试加载</span>
        </button>
      </div>

      <!-- Empty State (No draft and no saved drafts) -->
      <div
        v-else-if="!hasDraft && savedDrafts.length === 0"
        class="letter-empty-state"
        role="region"
        aria-label="无文书方案"
        :inert="Boolean(confirmActionType)"
      >
        <FileText :size="32" class="empty-icon" aria-hidden="true" />
        <p class="empty-title">暂无协商文书</p>
        <p class="empty-desc">
          {{ letterData?.unavailable_reason || '当前咨询尚未生成适用协商方案，暂无法起草协商文书。' }}
        </p>
        <div class="empty-actions">
          <button
            type="button"
            class="live-button"
            :disabled="busy"
            @click="emit('close')"
          >
            返回对话继续沟通
          </button>
        </div>
      </div>

      <!-- Loaded Content State -->
      <div v-else class="letter-content-area" :inert="Boolean(confirmActionType)">
        <!-- Draft Switcher Bar (when saved drafts exist or historical drafts can be viewed) -->
        <div v-if="savedDrafts.length > 0 || hasDraft" class="draft-picker-bar">
          <label for="draft-select" class="picker-label">文书版本：</label>
          <select
            id="draft-select"
            class="draft-select"
            aria-label="选择文书草稿"
            :value="selectedPlanTurnId ?? (letterData?.active_plan_turn_id ? '__current__' : '')"
            :disabled="busy || loading || saving"
            @change="onDraftSelectChange"
          >
            <option
              v-if="!letterData?.active_plan_turn_id"
              value=""
              disabled
              :selected="selectedPlanTurnId === null"
            >
              请选择历史文书草稿
            </option>
            <option v-if="Boolean(letterData?.active_plan_turn_id)" value="__current__">
              当前适用草稿 {{ letterData?.draft?.revision ? `(修订 ${letterData.draft.revision})` : '(初始草稿)' }}
            </option>
            <option
              v-for="draft in savedDrafts"
              :key="draft.plan_turn_id"
              :value="draft.plan_turn_id"
            >
              {{ draft.title }} (修订 {{ draft.revision }} · {{ formatTime(draft.updated_at) }}){{ draft.is_current ? ' [当前]' : ' [历史]' }}
            </option>
          </select>

          <span v-if="isDirty" class="dirty-badge" role="status">
            未保存修改
          </span>
        </div>

        <!-- In-form Save Notice / Error (Always displayed above form, never hiding editable inputs!) -->
        <div v-if="saveError" class="letter-save-error" role="alert">
          <AlertCircle :size="15" class="banner-icon" aria-hidden="true" />
          <span class="save-error-text">{{ saveError }}</span>
          <button
            type="button"
            class="live-button live-button-sm retry-btn"
            :disabled="busy || loading || saving"
            @click="emit('retry')"
          >
            <RotateCcw :size="13" aria-hidden="true" />
            <span>刷新草稿</span>
          </button>
        </div>
        <div v-else-if="saveNotice" class="letter-save-notice" role="status">
          <span>{{ saveNotice }}</span>
        </div>

        <!-- Mode A: Pure Plain-Text Preview Mode -->
        <div v-if="previewMode" class="letter-preview-box">
          <div class="preview-header">
            <span class="preview-mode-tag">文书纯文本预览</span>
            <span v-if="isDirty" class="preview-dirty-tag">含未保存修改</span>
          </div>
          <textarea
            readonly
            class="letter-preview-textarea"
            aria-label="文书纯文本预览"
            :value="previewText"
          />
        </div>

        <!-- Mode B: Form Edit / View Mode -->
        <div v-else-if="hasDraft" class="letter-form">
          <!-- Title Input -->
          <div class="form-group">
            <div class="label-row">
              <label for="letter-title" class="form-label">文书标题</label>
              <span class="char-count">{{ localTitle.length }} / 80</span>
            </div>
            <input
              id="letter-title"
              type="text"
              class="form-input"
              aria-label="文书标题"
              maxlength="80"
              placeholder="请输入文书标题（如：协商沟通函、关于退还押金的催告函）"
              :value="localTitle"
              :readonly="isHistorical || saving"
              @input="onTitleInput"
            />
          </div>

          <!-- Body Textarea -->
          <div class="form-group">
            <div class="label-row">
              <label for="letter-body" class="form-label">文书正文</label>
              <span class="char-count">{{ localBody.length }} / 12000</span>
            </div>
            <textarea
              id="letter-body"
              class="form-textarea"
              aria-label="文书正文"
              maxlength="12000"
              rows="12"
              placeholder="请输入文书正文内容…"
              :value="localBody"
              :readonly="isHistorical || saving"
              @input="onBodyInput"
            />
          </div>

          <!-- Checklist: required_before_send -->
          <div
            v-if="letterData?.required_before_send?.length"
            class="checklist-card"
            role="region"
            aria-label="发送前核对事项"
          >
            <h4 class="card-subtitle">发送前核对事项</h4>
            <ul class="checklist-items">
              <li
                v-for="(item, idx) in letterData.required_before_send"
                :key="idx"
                class="checklist-item"
              >
                {{ item }}
              </li>
            </ul>
          </div>

          <!-- Collapsible Reference: source_text -->
          <div
            v-if="letterData?.source_text"
            class="source-text-card"
            role="region"
            aria-label="方案原文引用"
          >
            <div
              class="source-text-header"
              tabindex="0"
              role="button"
              :aria-expanded="sourceTextExpanded"
              @click="sourceTextExpanded = !sourceTextExpanded"
              @keydown.enter.space="sourceTextExpanded = !sourceTextExpanded"
            >
              <span class="card-subtitle">方案原文引用（供参考）</span>
              <span class="toggle-text">{{ sourceTextExpanded ? '收起' : '展开' }}</span>
            </div>
            <pre v-if="sourceTextExpanded" class="source-text-content">{{ letterData.source_text }}</pre>
          </div>
        </div>

        <!-- Mode C: Placeholder when no draft is loaded -->
        <div v-else class="no-draft-placeholder" role="region" aria-label="未选择历史草稿">
          <p class="placeholder-tip">当前咨询方案已更新，请在上方选择需要查阅的历史文书草稿版本。</p>
        </div>
        <DocumentExportReview
          v-if="hasDraft"
          :title="localTitle"
          :body="localBody"
          :required-before-send="letterData?.required_before_send"
          :checks="exportReview.checks"
          :requested="exportReview.requested.value"
          :message="exportReview.message.value"
          @change="exportReview.setCheck"
        />
      </div>

      <!-- In-Modal Discard Confirmation Overlay (NEVER uses window.confirm) -->
      <div
        v-if="confirmActionType"
        ref="confirmOverlayRef"
        class="discard-confirm-overlay"
        role="alertdialog"
        aria-modal="true"
        aria-label="未保存修改提示"
        tabindex="-1"
        @keydown="onConfirmKeyDown"
      >
        <div class="discard-confirm-card">
          <div class="confirm-header">
            <AlertTriangle :size="20" class="confirm-icon" aria-hidden="true" />
            <h3 class="confirm-title">当前文书有未保存修改</h3>
          </div>
          <p class="confirm-body">
            放弃修改后将恢复至服务器已保存的内容，无法撤销。是否继续？
          </p>
          <div class="confirm-actions">
            <button
              ref="continueEditBtn"
              type="button"
              class="live-button"
              data-initial-focus
              @click="cancelDiscard"
            >
              继续编辑
            </button>
            <button
              ref="discardBtn"
              type="button"
              class="live-button live-danger"
              @click="confirmDiscard"
            >
              放弃修改
            </button>
          </div>
        </div>
      </div>

      <!-- Bottom Modal Actions -->
      <div class="live-dialog-actions letter-modal-footer" :inert="Boolean(confirmActionType)">
        <div class="footer-left">
          <button
            type="button"
            class="live-button"
            :disabled="busy || saving"
            @click="handleModalClose"
          >
            关闭
          </button>
        </div>

        <div class="footer-right">
          <!-- Toggle Preview Button -->
          <button
            v-if="!previewMode && hasDraft"
            type="button"
            class="live-button preview-btn"
            :disabled="busy || loading || saving"
            aria-label="预览文书"
            @click="previewMode = true"
          >
            <Eye :size="14" aria-hidden="true" />
            <span>预览文书</span>
          </button>
          <button
            v-else-if="previewMode"
            type="button"
            class="live-button edit-btn"
            :disabled="busy || loading || saving"
            aria-label="返回编辑"
            @click="previewMode = false"
          >
            <span>返回编辑</span>
          </button>

          <!-- Copy Body Button -->
          <button
            v-if="hasDraft"
            type="button"
            class="live-button copy-btn"
            :disabled="busy || loading || saving || !localBody.trim()"
            aria-label="复制正文"
            @click="requestExport('copyBody')"
          >
            <Copy :size="14" aria-hidden="true" />
            <span>复制正文</span>
          </button>

          <!-- Download TXT Button -->
          <button
            v-if="hasDraft"
            type="button"
            class="live-button download-btn"
            :disabled="busy || loading || saving || !localBody.trim()"
            aria-label="下载TXT"
            @click="requestExport('downloadTxt')"
          >
            <Download :size="14" aria-hidden="true" />
            <span>下载TXT</span>
          </button>

          <!-- Save Draft Button (Disabled for historical drafts) -->
          <button
            v-if="!isHistorical && hasDraft"
            type="button"
            class="live-button live-primary save-btn"
            :disabled="busy || loading || saving || (!isDirty && !isSeed) || !localTitle.trim() || !localBody.trim()"
            aria-label="保存草稿"
            @click="emit('save')"
          >
            <Save v-if="!saving" :size="14" aria-hidden="true" />
            <Clock v-else :size="14" class="spin-icon" aria-hidden="true" />
            <span>{{ saving ? '正在保存…' : '保存草稿' }}</span>
          </button>
        </div>
      </div>
    </div>
  </Modal>
</template>

<style scoped>
.letter-modal-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  position: relative;
  min-width: 0;
  min-height: 0;
  max-height: calc(100dvh - 140px);
}

.letter-disclaimer-banner {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 8px 12px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 6px);
  color: var(--ink-700);
  font-size: var(--text-xs, 12px);
  line-height: var(--leading-normal, 1.5);
  flex-shrink: 0;
}

.banner-icon {
  flex-shrink: 0;
  color: var(--color-primary);
}

.banner-text {
  margin: 0;
}

.letter-historical-banner {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 8px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm, 6px);
  color: var(--color-warning-text);
  font-size: var(--text-xs, 12px);
  line-height: var(--leading-normal, 1.5);
  flex-shrink: 0;
}

.banner-warning-icon {
  flex-shrink: 0;
  color: var(--color-warning);
}

.banner-warning-text {
  margin: 0;
}

.letter-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: 32px 16px;
  color: var(--gray-600);
  font-size: var(--text-sm, 14px);
}

.spin-icon {
  animation: spin 1.2s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.letter-error-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  padding: 24px 16px;
  background-color: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: var(--radius-md, 8px);
  text-align: center;
}

.retry-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.letter-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 36px 16px;
  background-color: var(--color-surface-muted);
  border: 1px dashed var(--color-divider);
  border-radius: var(--radius-md, 8px);
}

.empty-icon {
  color: var(--gray-400);
  margin-bottom: var(--space-2);
}

.empty-title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-base, 15px);
  font-weight: var(--weight-semibold, 600);
  color: var(--ink-900);
}

.empty-desc {
  margin: 0 0 var(--space-4);
  font-size: var(--text-sm, 13px);
  color: var(--gray-600);
  max-width: 380px;
  line-height: var(--leading-normal, 1.5);
}

.letter-content-area {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
  min-height: 0;
  flex: 1 1 auto;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.draft-picker-bar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  padding: 6px 10px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 6px);
  flex-shrink: 0;
}

.picker-label {
  font-size: var(--text-xs, 12px);
  font-weight: var(--weight-medium, 500);
  color: var(--ink-700);
}

.draft-select {
  flex: 1;
  min-width: 180px;
  padding: 4px 8px;
  font-size: var(--text-xs, 12px);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 4px);
  background-color: var(--color-surface);
  color: var(--ink-900);
}

.dirty-badge {
  font-size: 11px;
  padding: 2px 6px;
  background-color: var(--color-danger-soft);
  color: var(--color-danger-text);
  border-radius: 4px;
  font-weight: var(--weight-medium, 500);
}

.letter-save-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: 8px 12px;
  background-color: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: var(--radius-sm, 6px);
  color: var(--color-danger-text);
  font-size: var(--text-xs, 12px);
  flex-shrink: 0;
}

.save-error-text {
  flex: 1;
  min-width: 0;
}

.letter-save-notice {
  padding: 8px 12px;
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  border-radius: var(--radius-sm, 6px);
  color: var(--color-success-text);
  font-size: var(--text-xs, 12px);
  flex-shrink: 0;
}

.letter-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
  min-height: 0;
}

.no-draft-placeholder {
  padding: 24px 16px;
  text-align: center;
  background-color: var(--color-surface-muted);
  border: 1px dashed var(--color-divider);
  border-radius: var(--radius-sm, 6px);
  color: var(--gray-600);
  font-size: var(--text-xs, 12px);
}

.placeholder-tip {
  margin: 0;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.label-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}

.form-label {
  font-size: var(--text-xs, 12px);
  font-weight: var(--weight-bold, 600);
  color: var(--ink-900);
}

.char-count {
  font-size: 11px;
  color: var(--gray-500);
}

.form-input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  font-size: var(--text-sm, 14px);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 6px);
  background-color: var(--color-surface);
  color: var(--ink-900);
}

.form-input:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.form-input[readonly] {
  background-color: var(--color-surface-muted);
  color: var(--ink-700);
  cursor: default;
}

.form-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 10px;
  font-size: var(--text-sm, 14px);
  line-height: var(--leading-normal, 1.6);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 6px);
  background-color: var(--color-surface);
  color: var(--ink-900);
  resize: vertical;
  min-height: 120px;
  font-family: inherit;
}

.form-textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.form-textarea[readonly] {
  background-color: var(--color-surface-muted);
  color: var(--ink-700);
  cursor: default;
}

.checklist-card {
  padding: 10px 12px;
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  border-radius: var(--radius-sm, 6px);
}

.card-subtitle {
  margin: 0 0 6px 0;
  font-size: var(--text-xs, 12px);
  font-weight: var(--weight-semibold, 600);
  color: var(--color-success-text);
}

.checklist-items {
  margin: 0;
  padding-left: 18px;
  font-size: var(--text-xs, 12px);
  color: var(--color-success-strong);
  line-height: var(--leading-normal, 1.5);
}

.checklist-item {
  margin-bottom: 2px;
}

.source-text-card {
  padding: 8px 12px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 6px);
}

.source-text-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
  user-select: none;
}

.source-text-header:focus {
  outline: 2px solid var(--color-primary);
}

.toggle-text {
  font-size: 11px;
  color: var(--color-link);
}

.source-text-content {
  margin: 8px 0 0 0;
  padding: 8px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-divider);
  border-radius: 4px;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--ink-800);
  max-height: 180px;
  overflow-y: auto;
  font-family: inherit;
}

.letter-preview-box {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-height: 0;
  flex: 1 1 auto;
}

.preview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.preview-mode-tag {
  font-size: var(--text-xs, 12px);
  font-weight: var(--weight-semibold, 600);
  color: var(--ink-900);
}

.preview-dirty-tag {
  font-size: 11px;
  padding: 2px 6px;
  background-color: var(--color-danger-soft);
  color: var(--color-danger-text);
  border-radius: 4px;
}

.letter-preview-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 12px;
  font-size: var(--text-sm, 14px);
  line-height: var(--leading-normal, 1.6);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-sm, 6px);
  background-color: var(--color-surface-muted);
  color: var(--ink-900);
  resize: vertical;
  min-height: 200px;
  font-family: inherit;
}

.discard-confirm-overlay {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background-color: var(--color-overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 10;
  border-radius: var(--radius-md, 8px);
}

.discard-confirm-card {
  background-color: var(--color-surface);
  border-radius: var(--radius-md, 8px);
  padding: 20px;
  max-width: 340px;
  box-shadow: var(--shadow-lg);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.confirm-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.confirm-icon {
  color: var(--color-warning);
  flex-shrink: 0;
}

.confirm-title {
  margin: 0;
  font-size: var(--text-sm, 14px);
  font-weight: var(--weight-bold, 600);
  color: var(--ink-900);
}

.confirm-body {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--gray-600);
  line-height: 1.5;
}

.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.live-danger {
  background-color: var(--color-danger) !important;
  color: var(--color-on-danger) !important;
  border-color: var(--color-danger) !important;
}

.live-danger:hover {
  background-color: var(--color-danger-hover) !important;
  border-color: var(--color-danger-text) !important;
}

.letter-modal-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
  flex-shrink: 0;
  background: var(--color-surface);
}

.footer-left {
  display: flex;
  align-items: center;
  gap: 6px;
}

.footer-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.preview-btn,
.copy-btn,
.download-btn,
.save-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
</style>
