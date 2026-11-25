<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { DOCUMENT_EXPORT_REVIEW_NOTICE } from '@/composables/useDocumentExportReview';
import {
  formatComparisonReportAsText,
  type DocumentComparisonResponse,
  type ComparisonHunk,
} from '@/api/document-comparison';
import {
  generateSafeDownloadFilename,
  downloadTextFile,
  copyTextToClipboard,
} from '@/api/tools';
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  RotateCcw,
  CheckCircle2,
  AlertTriangle,
  Info,
  GitCompare,
  FolderPlus,
} from 'lucide-vue-next';

const props = defineProps<{
  result: DocumentComparisonResponse;
  beforeName: string;
  afterName: string;
  saveBusy?: boolean;
  isSaved?: boolean;
}>();

const emit = defineEmits<{
  'back-to-edit': [];
  'request-reset': [];
  'save-to-case': [];
}>();

const diffOnly = ref(true);
const activeHunkId = ref<string | null>(null);

const copySuccessNotice = ref(false);
const copyErrorNotice = ref('');

let copyTimer: ReturnType<typeof setTimeout> | null = null;
let copySeq = 0;
let isUnmounted = false;

function clearTimers() {
  copySeq++;
  if (copyTimer) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
  copySuccessNotice.value = false;
  copyErrorNotice.value = '';
}

watch(
  () => props.result,
  () => {
    clearTimers();
    activeHunkId.value = null;
  },
  { flush: 'sync' }
);

onBeforeUnmount(() => {
  isUnmounted = true;
  clearTimers();
});

const changedHunks = computed(() => {
  return props.result.hunks.filter((h) => h.kind !== 'unchanged');
});

const visibleHunks = computed(() => {
  if (diffOnly.value) {
    return changedHunks.value;
  }
  return props.result.hunks;
});

function jumpToHunkIndex(index: number) {
  if (changedHunks.value.length === 0) return;
  const targetHunk = changedHunks.value[index];
  if (!targetHunk) return;

  activeHunkId.value = targetHunk.id;

  void nextTick(() => {
    if (typeof document === 'undefined') return;
    const el = document.querySelector(`[data-hunk-id="${targetHunk.id}"]`);
    if (el) {
      el.scrollIntoView({
        behavior: 'smooth',
        block: 'nearest',
      });
    }
  });
}

function jumpToPrevChange() {
  if (changedHunks.value.length === 0) return;
  const currentIdx = changedHunks.value.findIndex(
    (h) => h.id === activeHunkId.value
  );
  const prevIdx =
    currentIdx <= 0 ? changedHunks.value.length - 1 : currentIdx - 1;
  jumpToHunkIndex(prevIdx);
}

function jumpToNextChange() {
  if (changedHunks.value.length === 0) return;
  const currentIdx = changedHunks.value.findIndex(
    (h) => h.id === activeHunkId.value
  );
  const nextIdx =
    currentIdx === -1 || currentIdx >= changedHunks.value.length - 1
      ? 0
      : currentIdx + 1;
  jumpToHunkIndex(nextIdx);
}

function onDownloadReport() {
  const filename = generateSafeDownloadFilename('comparison-report');
  const content = formatComparisonReportAsText(props.result);
  downloadTextFile(filename, content);
}

async function onCopyReport() {
  clearTimers();
  const currentSeq = copySeq;
  const initialResult = props.result;
  const content = formatComparisonReportAsText(props.result);

  let ok = false;
  try {
    ok = await copyTextToClipboard(`${content}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`);
  } catch {
    ok = false;
  }

  if (isUnmounted || currentSeq !== copySeq || props.result !== initialResult) {
    return;
  }

  if (ok) {
    copySuccessNotice.value = true;
    copyErrorNotice.value = '';
    copyTimer = setTimeout(() => {
      if (isUnmounted || currentSeq !== copySeq) return;
      copySuccessNotice.value = false;
      copyTimer = null;
    }, 2000);
  } else {
    copySuccessNotice.value = false;
    copyErrorNotice.value = '复制对比报告失败，请手动选中文本进行复制。';
  }
}

function getHunkBadgeText(kind: ComparisonHunk['kind']): string {
  switch (kind) {
    case 'added':
      return '+ 新增';
    case 'removed':
      return '- 删除';
    case 'modified':
      return '~ 修改';
    case 'unchanged':
      return '未变';
  }
}
</script>

<template>
  <div
    class="document-comparison-results"
    role="region"
    aria-label="文书版本对比结果"
  >
    <!-- Top Action Toolbar -->
    <header class="results-toolbar">
      <div class="toolbar-left">
        <button
          type="button"
          class="live-button live-button-sm back-to-edit-btn"
          aria-label="返回修改"
          @click="emit('back-to-edit')"
        >
          <ArrowLeft :size="15" aria-hidden="true" />
          <span>返回修改</span>
        </button>

        <div class="result-brand-tag">
          <GitCompare :size="14" aria-hidden="true" />
          <span>对比完成</span>
        </div>
      </div>

      <div class="toolbar-center">
        <button
          type="button"
          class="live-button live-button-sm nav-change-btn"
          :disabled="changedHunks.length === 0"
          aria-label="上一处变更"
          @click="jumpToPrevChange"
        >
          <ChevronLeft :size="15" aria-hidden="true" />
          <span>上一处变更</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm nav-change-btn"
          :disabled="changedHunks.length === 0"
          aria-label="下一处变更"
          @click="jumpToNextChange"
        >
          <span>下一处变更</span>
          <ChevronRight :size="15" aria-hidden="true" />
        </button>
      </div>

      <div class="toolbar-right">
        <button
          type="button"
          class="live-button live-button-sm save-to-case-btn"
          :disabled="saveBusy || isSaved"
          aria-label="保存到本咨询"
          @click="emit('save-to-case')"
        >
          <Check v-if="isSaved" :size="14" aria-hidden="true" />
          <FolderPlus v-else :size="14" aria-hidden="true" />
          <span>{{ saveBusy ? '保存中…' : (isSaved ? '已保存到本咨询' : '保存到本咨询') }}</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm"
          aria-label="复制对比报告"
          @click="onCopyReport"
        >
          <Copy :size="14" aria-hidden="true" />
          <span>复制对比报告</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm"
          aria-label="下载对比报告 (TXT)"
          @click="onDownloadReport"
        >
          <Download :size="14" aria-hidden="true" />
          <span>下载对比报告 (TXT)</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm reset-btn"
          aria-label="重新比对"
          @click="emit('request-reset')"
        >
          <RotateCcw :size="14" aria-hidden="true" />
          <span>重新比对</span>
        </button>
      </div>
    </header>

    <!-- Feedback Notice Banners -->
    <div
      v-if="copySuccessNotice"
      class="feedback-banner success-feedback"
      role="status"
    >
      <CheckCircle2 :size="15" aria-hidden="true" />
      <span>已成功复制对比报告到剪贴板。</span>
    </div>

    <div
      v-if="copyErrorNotice"
      class="feedback-banner error-feedback"
      role="alert"
      aria-live="assertive"
    >
      <AlertTriangle :size="15" aria-hidden="true" />
      <span>{{ copyErrorNotice }}</span>
    </div>

    <!-- Identical Notice: Displays exact required phrase without saying contract safe -->
    <div
      v-if="result.identical"
      class="identical-banner"
      role="status"
    >
      <CheckCircle2 :size="18" class="identical-icon" aria-hidden="true" />
      <span class="identical-text">两个版本的文字一致</span>
    </div>

    <!-- Summary & Filter Controls Bar -->
    <div class="results-meta-bar">
      <div class="meta-side-summary">
        <span class="side-chip before-chip">
          <strong>前版：</strong>{{ result.before.name }} ({{
            result.before.origin === 'confirmed_attachment' ? '案件附件' : '输入文本'
          }} · {{ result.before.line_count }} 行 · {{ result.before.char_count }} 字)
        </span>
        <span class="side-chip after-chip">
          <strong>后版：</strong>{{ result.after.name }} ({{
            result.after.origin === 'confirmed_attachment' ? '案件附件' : '输入文本'
          }} · {{ result.after.line_count }} 行 · {{ result.after.char_count }} 字)
        </span>
      </div>

      <div class="meta-stats-row">
        <div class="stats-pills">
          <span class="stat-pill">
            变更块：<strong>{{ result.summary.changed_blocks }}</strong>
          </span>
          <span class="stat-pill stat-added">
            新增：<strong>+{{ result.summary.added_lines }}</strong> 行
          </span>
          <span class="stat-pill stat-removed">
            删除：<strong>-{{ result.summary.removed_lines }}</strong> 行
          </span>
          <span class="stat-pill stat-modified">
            修改：<strong>{{ result.summary.modified_before_lines }} / {{ result.summary.modified_after_lines }}</strong> 行
          </span>
          <span class="stat-pill stat-unchanged">
            未变：<strong>{{ result.summary.unchanged_lines }}</strong> 行
          </span>
        </div>

        <div class="filter-diff-toggle">
          <label class="diff-toggle-label" for="compare-diff-only-toggle">
            <input
              id="compare-diff-only-toggle"
              v-model="diffOnly"
              type="checkbox"
              class="diff-toggle-checkbox"
            />
            <span class="toggle-text">只看差异</span>
          </label>
        </div>
      </div>
    </div>

    <!-- Notice if provided -->
    <div v-if="result.notice" class="results-notice-box" role="note">
      <Info :size="14" class="notice-icon" aria-hidden="true" />
      <span>{{ result.notice }}</span>
    </div>

    <!-- Hunks Listing -->
    <div class="hunks-view-container">
      <div v-if="visibleHunks.length === 0" class="empty-diff-view" role="status">
        <p v-if="diffOnly && result.identical">
          两个版本的文字一致，未检测到任何修改、新增或删除行。
        </p>
        <p v-else-if="diffOnly">
          当前勾选了“只看差异”，未发现变更块；取消勾选可查看全部未变上下文。
        </p>
        <p v-else>无对比数据。</p>
      </div>

      <article
        v-for="hunk in visibleHunks"
        :key="hunk.id"
        class="hunk-card"
        :class="[`hunk-kind-${hunk.kind}`, { 'is-active-hunk': activeHunkId === hunk.id }]"
        :data-hunk-id="hunk.id"
      >
        <header class="hunk-header">
          <div class="hunk-header-left">
            <span class="hunk-kind-tag" :class="`tag-${hunk.kind}`">
              {{ getHunkBadgeText(hunk.kind) }}
            </span>
            <span class="hunk-id-label">块 #{{ hunk.id }}</span>
          </div>

          <div class="hunk-header-right">
            <span v-if="hunk.kind === 'added'" class="hunk-line-hint">
              后版 {{ hunk.after_lines.length }} 行
            </span>
            <span v-else-if="hunk.kind === 'removed'" class="hunk-line-hint">
              前版 {{ hunk.before_lines.length }} 行
            </span>
            <span v-else-if="hunk.kind === 'modified'" class="hunk-line-hint">
              前版 {{ hunk.before_lines.length }} 行 → 后版 {{ hunk.after_lines.length }} 行
            </span>
            <span v-else class="hunk-line-hint">
              {{ hunk.before_lines.length }} 行未变
            </span>
          </div>
        </header>

        <!-- Side-by-side or stacked diff lines with real line numbers, preserving empty lines and whitespace -->
        <div class="hunk-body-grid">
          <!-- Before side -->
          <div class="hunk-side-column side-before">
            <div class="side-column-heading">
              <span>前版：{{ result.before.name }}</span>
            </div>
            <div v-if="hunk.before_lines.length === 0" class="empty-line-placeholder">
              <span class="placeholder-text">(无前版内容)</span>
            </div>
            <div
              v-for="line in hunk.before_lines"
              :key="'b-' + line.line_no"
              class="diff-line-row diff-before-line"
            >
              <span class="line-number" aria-hidden="true">{{ line.line_no }}</span>
              <span class="line-content">{{ line.text }}</span>
            </div>
          </div>

          <!-- After side -->
          <div class="hunk-side-column side-after">
            <div class="side-column-heading">
              <span>后版：{{ result.after.name }}</span>
            </div>
            <div v-if="hunk.after_lines.length === 0" class="empty-line-placeholder">
              <span class="placeholder-text">(无后版内容)</span>
            </div>
            <div
              v-for="line in hunk.after_lines"
              :key="'a-' + line.line_no"
              class="diff-line-row diff-after-line"
            >
              <span class="line-number" aria-hidden="true">{{ line.line_no }}</span>
              <span class="line-content">{{ line.text }}</span>
            </div>
          </div>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.document-comparison-results {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  box-sizing: border-box;
}

.results-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 12px 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
}

.toolbar-left,
.toolbar-center,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.result-brand-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 9999px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  font-weight: 500;
}

.feedback-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-sm, 13px);
}

.success-feedback {
  background: var(--color-success-soft);
  border: 1px solid var(--color-success);
  color: var(--color-success-text);
}

.error-feedback {
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger);
  color: var(--color-danger-text);
}

.identical-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 18px;
  background: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-left: 4px solid var(--color-success);
  border-radius: var(--radius-sm, 6px);
  color: var(--color-text);
}

.identical-icon {
  color: var(--color-success);
  flex-shrink: 0;
}

.identical-text {
  font-size: var(--text-base, 15px);
  font-weight: 600;
}

.results-meta-bar {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
}

.meta-side-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.side-chip {
  padding: 4px 8px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 4px);
}

.meta-stats-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}

.stats-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.stat-pill {
  padding: 3px 8px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.stat-added {
  color: var(--color-success-text);
  border-color: var(--color-success-border);
  background: var(--color-success-soft);
}

.stat-removed {
  color: var(--color-danger-text);
  border-color: var(--color-danger-border);
  background: var(--color-danger-soft);
}

.stat-modified {
  color: var(--color-warning-text);
  border-color: var(--color-warning-border);
  background: var(--color-warning-soft);
}

.stat-unchanged {
  color: var(--color-text-secondary);
}

.diff-toggle-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm, 13px);
  color: var(--color-text);
  font-weight: 500;
  cursor: pointer;
  user-select: none;
}

.diff-toggle-checkbox {
  cursor: pointer;
}

.results-notice-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--color-surface-muted);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.notice-icon {
  flex-shrink: 0;
  color: var(--color-text-tertiary);
}

.hunks-view-container {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.empty-diff-view {
  padding: 32px 16px;
  text-align: center;
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-md, 8px);
  color: var(--color-text-secondary);
  font-size: var(--text-sm, 14px);
}

.hunk-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  overflow: hidden;
  transition: border-color var(--duration-fast, 150ms) ease, box-shadow var(--duration-fast, 150ms) ease;
}

.hunk-card.is-active-hunk {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 2px rgba(196, 99, 63, 0.2);
}

.hunk-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: var(--color-surface-muted);
  border-bottom: 1px solid var(--color-border);
  font-size: var(--text-xs, 12px);
}

.hunk-header-left,
.hunk-header-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.hunk-kind-tag {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 4px;
  font-weight: 600;
  font-size: 11px;
}

.tag-added {
  background: var(--color-success-soft);
  color: var(--color-success-text);
  border: 1px solid var(--color-success-border);
}

.tag-removed {
  background: var(--color-danger-soft);
  color: var(--color-danger-text);
  border: 1px solid var(--color-danger-border);
}

.tag-modified {
  background: var(--color-warning-soft);
  color: var(--color-warning-text);
  border: 1px solid var(--color-warning-border);
}

.tag-unchanged {
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  border: 1px solid var(--color-border);
}

.hunk-id-label {
  color: var(--color-text-secondary);
  font-family: monospace;
}

.hunk-line-hint {
  color: var(--color-text-secondary);
}

.hunk-body-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  min-width: 0;
  divide-x: 1px solid var(--color-border);
}

.hunk-side-column {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border-right: 1px solid var(--color-border);
}

.hunk-side-column:last-child {
  border-right: none;
}

.side-column-heading {
  padding: 6px 12px;
  background: var(--color-surface-subtle);
  border-bottom: 1px solid var(--color-border);
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-secondary);
}

.empty-line-placeholder {
  padding: 12px;
  color: var(--color-text-tertiary);
  font-size: 12px;
  font-style: italic;
}

.diff-line-row {
  display: flex;
  align-items: flex-start;
  padding: 2px 8px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
  font-size: 12px;
  line-height: 1.5;
  min-height: 22px;
}

.diff-before-line {
  background: var(--color-surface);
}

.hunk-kind-removed .diff-before-line {
  background: var(--color-danger-soft);
}

.hunk-kind-modified .diff-before-line {
  background: var(--color-surface-subtle);
}

.diff-after-line {
  background: var(--color-surface);
}

.hunk-kind-added .diff-after-line {
  background: var(--color-success-soft);
}

.hunk-kind-modified .diff-after-line {
  background: var(--color-success-soft);
}

.line-number {
  width: 40px;
  flex-shrink: 0;
  text-align: right;
  padding-right: 10px;
  color: var(--color-text-tertiary);
  user-select: none;
}

.line-content {
  flex: 1;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--color-text);
}

@media (max-width: 768px) {
  .hunk-body-grid {
    grid-template-columns: 1fr;
  }
  .hunk-side-column {
    border-right: none;
    border-bottom: 1px solid var(--color-border);
  }
  .hunk-side-column:last-child {
    border-bottom: none;
  }
}
</style>
