<script setup lang="ts">
import type { SessionExportResponse } from '@/api/types';
import Modal from './Modal.vue';
import { AlertCircle, Clock, Download, FileText, RotateCcw } from 'lucide-vue-next';

defineProps<{
  exportData: SessionExportResponse | null;
  loading: boolean;
  error: string;
  busy: boolean;
}>();

const emit = defineEmits<{
  close: [];
  retry: [];
  download: [];
}>();
</script>

<template>
  <Modal
    title="导出案件摘要"
    :busy="busy || loading"
    @close="emit('close')"
  >
    <div class="export-modal-wrap">
      <!-- Legal Notice & Content Scope Banner -->
      <div class="export-disclaimer-banner" role="note">
        <AlertCircle :size="15" class="banner-icon" aria-hidden="true" />
        <p class="banner-text">
          仅摘要与材料目录，不含原件和未发送材料。
        </p>
      </div>

      <!-- Loading State -->
      <div v-if="loading" class="export-loading" aria-live="polite">
        <Clock :size="16" class="spin-icon" aria-hidden="true" />
        <span>正在整理案件摘要…</span>
      </div>

      <!-- Error State with Retry -->
      <div v-else-if="error" class="export-error-box" role="alert">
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

      <!-- Pure Text Preview Area (plain text, no rich formatting) -->
      <div v-else-if="exportData" class="export-content">
        <div class="export-meta-row">
          <div class="meta-item">
            <FileText :size="13" class="meta-icon" aria-hidden="true" />
            <span class="meta-label">文件名称：</span>
            <span class="meta-val filename-val">{{ exportData.filename }}</span>
          </div>
          <div v-if="exportData.generated_at" class="meta-item">
            <span class="meta-label">生成时间：</span>
            <span class="meta-val">{{ exportData.generated_at }}</span>
          </div>
        </div>

        <div class="preview-box">
          <textarea
            readonly
            class="export-preview-textarea"
            aria-label="案件摘要纯文本预览"
            :value="exportData.content"
          />
        </div>
      </div>

      <!-- Bottom Actions -->
      <div class="live-dialog-actions export-modal-footer">
        <button
          type="button"
          class="live-button"
          :disabled="busy"
          @click="emit('close')"
        >
          关闭
        </button>
        <button
          type="button"
          class="live-button live-primary download-btn"
          :disabled="busy || loading || !exportData?.content"
          @click="emit('download')"
        >
          <Download :size="14" aria-hidden="true" />
          <span>下载Markdown</span>
        </button>
      </div>
    </div>
  </Modal>
</template>

<style scoped>
.export-modal-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: calc(100dvh - 120px);
  min-height: 0;
}

.export-disclaimer-banner {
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

.export-loading {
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

.export-error-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 24px 16px;
}

.retry-btn {
  font-size: var(--text-xs);
}

.export-content {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  flex: 1 1 auto;
  min-height: 0;
}

.export-meta-row {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  padding: 2px 0;
  flex-shrink: 0;
  width: 100%;
}

.meta-item {
  display: flex;
  align-items: baseline;
  gap: 4px;
  min-width: 0;
  width: 100%;
}

.meta-icon {
  flex-shrink: 0;
  color: var(--gray-500);
  margin-top: 1px;
}

.meta-label {
  white-space: nowrap;
  flex-shrink: 0;
  line-height: var(--leading-normal);
  color: var(--color-text-secondary);
}

.meta-val {
  min-width: 0;
  flex: 1 1 auto;
  word-break: break-all;
  overflow-wrap: anywhere;
  line-height: var(--leading-normal);
}

.filename-val {
  font-family: var(--font-mono, monospace);
  color: var(--ink-900);
}

.preview-box {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.export-preview-textarea {
  width: 100%;
  box-sizing: border-box;
  height: 180px;
  min-height: 100px;
  max-height: 240px;
  flex: 1 1 auto;
  padding: 10px 12px;
  font-family: var(--font-mono, monospace);
  font-size: var(--text-xs);
  line-height: 1.6;
  color: var(--ink-900);
  background-color: var(--gray-50);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  resize: none;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-all;
}

.export-preview-textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: 0 0 0 2px rgba(29, 61, 99, 0.15);
}

.download-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.export-modal-footer {
  margin-top: auto;
  flex-shrink: 0;
  padding-top: var(--space-1);
}
</style>
