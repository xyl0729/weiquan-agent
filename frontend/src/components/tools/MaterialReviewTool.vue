<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  reviewMaterials,
  generateSafeDownloadFilename,
  downloadTextFile,
  formatEvidenceOutlineAsText,
  type MaterialReviewResponse,
} from '@/api/tools';
import { uploadAttachment, confirmAttachment, deleteAttachment, getAttachment } from '@/api/http.js';
import type { AttachmentReview } from '@/api/account-types';
import AttachmentReviewComponent from '@/live/AttachmentReview.vue';
import Modal from '@/live/Modal.vue';
import { attachmentFileError } from '@/live/attachments';
import {
  FileCheck,
  Upload,
  AlertCircle,
  FileText,
  Download,
  RotateCcw,
  Loader2,
  CheckCircle2,
  FileQuestion,
  ChevronDown,
  ChevronUp,
} from 'lucide-vue-next';

const props = defineProps<{
  generation: number;
  identity: string;
  userId?: string | null;
}>();

const emit = defineEmits<{
  'dirty-change': [isDirty: boolean];
  'login-request': [];
}>();

type InputMode = 'paste' | 'upload';
const mode = ref<InputMode>('paste');

const pastedText = ref('');
const materialAttachments = ref<AttachmentReview[]>([]);
const uploadBusy = ref(false);
const reviewBusy = ref(false);
const error = ref('');
const notice = ref('');
const reviewResult = ref<MaterialReviewResponse | null>(null);
const fileInput = ref<HTMLInputElement>();
const showParagraphs = ref<Record<string, boolean>>({});
const clearModalOpen = ref(false);

let activeAbortController: AbortController | null = null;
let reviewGen = 0;
let uploadGen = 0;
let globalActionGen = 0;
const attachmentActionGens = new Map<string, number>();
const activeTimers = new Set<any>();

const isAuthenticated = computed(() => {
  return props.identity === 'account' || props.identity === 'local';
});

const isDirty = computed(() => {
  return (
    pastedText.value.trim().length > 0 ||
    materialAttachments.value.length > 0 ||
    reviewResult.value !== null
  );
});

const hasUnconfirmedUploads = computed(() => {
  return materialAttachments.value.some(
    a => a.status === 'processing' || a.status === 'review_required'
  );
});

const canSubmit = computed(() => {
  if (reviewBusy.value || uploadBusy.value) return false;
  if (mode.value === 'paste') {
    const len = pastedText.value.trim().length;
    return len > 0 && len <= 12000;
  } else {
    return (
      materialAttachments.value.length > 0 &&
      materialAttachments.value.length <= 3 &&
      !hasUnconfirmedUploads.value &&
      materialAttachments.value.every(a => a.status === 'confirmed' || a.status === 'bound')
    );
  }
});

function toggleParagraphs(sourceId: string) {
  showParagraphs.value[sourceId] = !showParagraphs.value[sourceId];
}

function clearAllTimers() {
  for (const timer of activeTimers) {
    clearTimeout(timer);
  }
  activeTimers.clear();
}

function reset() {
  uploadGen++;
  reviewGen++;
  globalActionGen++;
  attachmentActionGens.clear();

  uploadBusy.value = false;
  reviewBusy.value = false;

  clearAllTimers();

  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  pastedText.value = '';
  materialAttachments.value = [];
  reviewResult.value = null;
  error.value = '';
  notice.value = '';
  showParagraphs.value = {};
  clearModalOpen.value = false;
}

watch(
  [() => props.generation, () => props.identity, () => props.userId],
  () => {
    reset();
  }
);

onBeforeUnmount(() => {
  reset();
});

function requestClear() {
  if (isDirty.value) {
    clearModalOpen.value = true;
  } else {
    reset();
  }
}

function confirmClear() {
  clearModalOpen.value = false;
  reset();
}

async function handleFileUpload(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files || []);
  input.value = '';

  if (!files.length) return;
  if (materialAttachments.value.length + files.length > 3) {
    error.value = '单次审阅最多上传 3 份材料文件。';
    return;
  }

  const invalid = files.map(attachmentFileError).find(Boolean);
  if (invalid) {
    error.value = invalid;
    return;
  }

  error.value = '';
  uploadBusy.value = true;

  const thisUploadGen = ++uploadGen;
  const thisCompGen = props.generation;
  const thisIdentity = props.identity;
  const thisUserId = props.userId;

  try {
    for (const file of files) {
      if (
        thisUploadGen !== uploadGen ||
        thisCompGen !== props.generation ||
        thisIdentity !== props.identity ||
        thisUserId !== props.userId
      ) {
        break;
      }

      const att = await uploadAttachment(file);

      if (
        thisUploadGen !== uploadGen ||
        thisCompGen !== props.generation ||
        thisIdentity !== props.identity ||
        thisUserId !== props.userId
      ) {
        break;
      }

      materialAttachments.value.push(att);
      if (att.status === 'processing') {
        pollAttachment(att.id, thisUploadGen, thisCompGen, thisIdentity, thisUserId);
      }
    }
  } catch (cause: any) {
    if (
      thisUploadGen === uploadGen &&
      thisCompGen === props.generation &&
      thisIdentity === props.identity &&
      thisUserId === props.userId
    ) {
      error.value = cause?.userMessage || cause?.message || '材料上传失败，请检查文件格式。';
    }
  } finally {
    if (thisUploadGen === uploadGen) {
      uploadBusy.value = false;
    }
  }
}

async function pollAttachment(
  id: string,
  boundUploadGen: number,
  boundCompGen: number,
  boundIdentity: string,
  boundUserId: string | null | undefined,
  attempts = 0
) {
  if (attempts >= 20) return;
  const timer = setTimeout(async () => {
    activeTimers.delete(timer);
    if (
      boundUploadGen !== uploadGen ||
      boundCompGen !== props.generation ||
      boundIdentity !== props.identity ||
      boundUserId !== props.userId
    ) {
      return;
    }
    try {
      const updated = await getAttachment(id);
      if (
        boundUploadGen !== uploadGen ||
        boundCompGen !== props.generation ||
        boundIdentity !== props.identity ||
        boundUserId !== props.userId
      ) {
        return;
      }
      const index = materialAttachments.value.findIndex(a => a.id === id);
      if (index !== -1) {
        materialAttachments.value[index] = updated;
        if (updated.status === 'processing') {
          pollAttachment(id, boundUploadGen, boundCompGen, boundIdentity, boundUserId, attempts + 1);
        }
      }
    } catch {
      // polling failure ignored
    }
  }, 1800);
  activeTimers.add(timer);
}

async function onConfirmAttachment(id: string, text: string) {
  error.value = '';
  const thisGlobalGen = globalActionGen;
  const thisActionGen = (attachmentActionGens.get(id) || 0) + 1;
  attachmentActionGens.set(id, thisActionGen);
  const thisCompGen = props.generation;
  const thisIdentity = props.identity;
  const thisUserId = props.userId;

  try {
    const updated = await confirmAttachment(id, text);
    if (
      thisGlobalGen !== globalActionGen ||
      attachmentActionGens.get(id) !== thisActionGen ||
      thisCompGen !== props.generation ||
      thisIdentity !== props.identity ||
      thisUserId !== props.userId
    ) {
      return;
    }
    const index = materialAttachments.value.findIndex(a => a.id === id);
    if (index !== -1) {
      materialAttachments.value[index] = updated;
    }
  } catch (cause: any) {
    if (
      thisGlobalGen === globalActionGen &&
      attachmentActionGens.get(id) === thisActionGen &&
      thisCompGen === props.generation &&
      thisIdentity === props.identity &&
      thisUserId === props.userId
    ) {
      error.value = cause?.userMessage || cause?.message || '确认材料文字失败，请重试。';
    }
  }
}

async function onRemoveAttachment(id: string) {
  const thisGlobalGen = globalActionGen;
  const thisActionGen = (attachmentActionGens.get(id) || 0) + 1;
  attachmentActionGens.set(id, thisActionGen);
  const thisCompGen = props.generation;
  const thisIdentity = props.identity;
  const thisUserId = props.userId;

  try {
    await deleteAttachment(id);
  } catch {
    // ignore server deletion error
  }
  if (
    thisGlobalGen !== globalActionGen ||
    attachmentActionGens.get(id) !== thisActionGen ||
    thisCompGen !== props.generation ||
    thisIdentity !== props.identity ||
    thisUserId !== props.userId
  ) {
    return;
  }
  materialAttachments.value = materialAttachments.value.filter(a => a.id !== id);
}

async function onRefreshAttachment(id: string) {
  const thisGlobalGen = globalActionGen;
  const thisActionGen = (attachmentActionGens.get(id) || 0) + 1;
  attachmentActionGens.set(id, thisActionGen);
  const thisCompGen = props.generation;
  const thisIdentity = props.identity;
  const thisUserId = props.userId;

  try {
    const updated = await getAttachment(id);
    if (
      thisGlobalGen !== globalActionGen ||
      attachmentActionGens.get(id) !== thisActionGen ||
      thisCompGen !== props.generation ||
      thisIdentity !== props.identity ||
      thisUserId !== props.userId
    ) {
      return;
    }
    const index = materialAttachments.value.findIndex(a => a.id === id);
    if (index !== -1) {
      materialAttachments.value[index] = updated;
    }
  } catch (cause: any) {
    if (
      thisGlobalGen === globalActionGen &&
      attachmentActionGens.get(id) === thisActionGen &&
      thisCompGen === props.generation &&
      thisIdentity === props.identity &&
      thisUserId === props.userId
    ) {
      error.value = cause?.userMessage || cause?.message || '刷新材料状态失败。';
    }
  }
}

async function startReview() {
  if (!canSubmit.value) return;

  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  const thisGen = ++reviewGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;

  const controller = new AbortController();
  activeAbortController = controller;

  reviewBusy.value = true;
  error.value = '';
  notice.value = '';

  try {
    let payload;
    if (mode.value === 'paste') {
      payload = { text: pastedText.value.trim() };
    } else {
      payload = { attachment_ids: materialAttachments.value.map(a => a.id) };
    }

    const res = await reviewMaterials(payload, controller.signal);

    if (
      thisGen === reviewGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId
    ) {
      reviewResult.value = res;
      notice.value = res.notice || '材料线索审阅完成。';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      thisGen === reviewGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId
    ) {
      error.value = err?.userMessage || err?.message || '材料审阅失败，请稍后重试。';
    }
  } finally {
    if (thisGen === reviewGen) {
      reviewBusy.value = false;
      activeAbortController = null;
    }
  }
}

function onDownloadOutline() {
  if (!reviewResult.value || !reviewResult.value.evidence_outline) return;
  const filename = generateSafeDownloadFilename('evidence-outline');
  const content = formatEvidenceOutlineAsText(
    reviewResult.value.evidence_outline,
    reviewResult.value.sources
  );
  downloadTextFile(filename, content);
  notice.value = `证据目录已下载为 ${filename}。`;
}

defineExpose({
  isDirty,
  reset,
});
</script>

<template>
  <div class="material-review-tool" role="region" aria-label="材料审阅工作区">
    <header class="tool-intro-header">
      <div class="tool-title-row">
        <FileCheck :size="20" class="tool-title-icon" aria-hidden="true" />
        <h2 class="tool-main-title">材料审阅</h2>
      </div>
      <p class="tool-main-desc">
        快速梳理证据材料中的时间线、金额往来及约定条款，辅助整理规范证据目录。
      </p>
    </header>

    <!-- Disclaimer Banner -->
    <div class="material-disclaimer-banner" role="note">
      <AlertCircle :size="16" class="disclaimer-icon" aria-hidden="true" />
      <div class="disclaimer-body">
        <strong>线索整理说明：</strong>
        本工具仅提供客观文本线索梳理与证据目录整理，不产生法定效力，亦不构成对合同合法性或违约责任的判定。材料文本不与原始 PDF 页码绑定。
      </div>
    </div>

    <!-- Login Required Prompt for Unauthenticated Users -->
    <div v-if="!isAuthenticated" class="auth-required-card" role="region" aria-label="需要登录">
      <FileQuestion :size="36" class="auth-card-icon" aria-hidden="true" />
      <h3 class="auth-card-title">需要登录账户</h3>
      <p class="auth-card-desc">
        材料审阅涉及您的个人维权材料与证据线索，需登录账户后安全使用。
      </p>
      <button
        type="button"
        class="live-button live-primary"
        @click="emit('login-request')"
      >
        登录 / 注册账户
      </button>
    </div>

    <template v-else>
      <!-- Mode Tabs (Mutually Exclusive) -->
      <div class="mode-tabs-bar" role="tablist" aria-label="材料输入方式">
        <button
          type="button"
          role="tab"
          class="mode-tab-btn"
          :class="{ 'is-active': mode === 'paste' }"
          :aria-selected="mode === 'paste'"
          :disabled="reviewBusy"
          @click="mode = 'paste'"
        >
          <FileText :size="14" aria-hidden="true" />
          <span>直接粘贴文本</span>
        </button>
        <button
          type="button"
          role="tab"
          class="mode-tab-btn"
          :class="{ 'is-active': mode === 'upload' }"
          :aria-selected="mode === 'upload'"
          :disabled="reviewBusy"
          @click="mode = 'upload'"
        >
          <Upload :size="14" aria-hidden="true" />
          <span>上传文件材料</span>
        </button>
      </div>

      <!-- Mode 1: Paste Text -->
      <section v-if="mode === 'paste'" class="paste-section" aria-label="直接粘贴材料文本">
        <div class="form-field">
          <div class="field-header-row">
            <label for="material-paste-input" class="field-label">材料全文内容</label>
            <span class="char-count" :class="{ 'is-limit': pastedText.length > 12000 }">
              {{ pastedText.length }} / 12,000 字
            </span>
          </div>
          <textarea
            id="material-paste-input"
            v-model="pastedText"
            rows="9"
            class="base-textarea paste-textarea"
            maxlength="12000"
            placeholder="在此粘贴合同条款、转账凭证附言、聊天记录或通知函件全文（最多 12,000 字）…"
            :disabled="reviewBusy"
          ></textarea>
        </div>
      </section>

      <!-- Mode 2: Upload Files -->
      <section v-else class="upload-section" aria-label="上传材料文件">
        <div class="upload-controls-bar">
          <input
            id="material-file-input"
            ref="fileInput"
            type="file"
            class="hidden-file-input"
            accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
            multiple
            :disabled="uploadBusy || reviewBusy || materialAttachments.length >= 3"
            aria-label="选择审阅材料文件"
            @change="handleFileUpload"
          />
          <button
            type="button"
            class="live-button upload-trigger-btn"
            :disabled="uploadBusy || reviewBusy || materialAttachments.length >= 3"
            @click="fileInput?.click()"
          >
            <Upload :size="14" aria-hidden="true" />
            <span>添加材料文件 (PDF/图片)</span>
          </button>
          <span class="upload-tip">最多 3 份文件，单份支持 PDF、PNG、JPG</span>
        </div>

        <!-- Attachment List with AttachmentReview Component -->
        <div v-if="materialAttachments.length > 0" class="material-attachments-list">
          <div v-if="hasUnconfirmedUploads" class="confirm-notice-pill">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>请逐份核对文字后点击「确认并使用这些文字」，方可进行审阅。</span>
          </div>

          <AttachmentReviewComponent
            v-for="attachment in materialAttachments"
            :key="attachment.id"
            :attachment="attachment"
            :busy="reviewBusy || uploadBusy"
            @confirm="onConfirmAttachment"
            @remove="onRemoveAttachment"
            @refresh="onRefreshAttachment"
          />
        </div>
      </section>

      <!-- Actions Row -->
      <div class="material-actions-bar">
        <button
          type="button"
          class="live-button live-primary submit-review-btn"
          :disabled="!canSubmit || reviewBusy"
          @click="startReview"
        >
          <Loader2 v-if="reviewBusy" :size="14" class="btn-spinner" aria-hidden="true" />
          <span>{{ reviewBusy ? '正在提炼线索…' : '开始材料审阅' }}</span>
        </button>

        <button
          v-if="isDirty"
          type="button"
          class="live-button reset-btn"
          :disabled="reviewBusy"
          @click="requestClear"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>清空内容</span>
        </button>
      </div>

      <!-- Feedback Alerts -->
      <div v-if="error" class="feedback-banner error-banner" role="alert">
        <AlertCircle :size="15" aria-hidden="true" />
        <span>{{ error }}</span>
      </div>

      <div v-if="notice" class="feedback-banner notice-banner" role="status">
        <CheckCircle2 :size="15" aria-hidden="true" />
        <span>{{ notice }}</span>
      </div>

      <!-- Review Results Display -->
      <section v-if="reviewResult" class="review-results-section" role="region" aria-label="审阅结果与证据目录">
        <div class="results-header-bar">
          <h3 class="results-title">
            审阅结果（共分析 {{ reviewResult.source_count }} 份材料）
          </h3>
          <button
            type="button"
            class="live-button live-button-sm download-outline-btn"
            @click="onDownloadOutline"
          >
            <Download :size="13" aria-hidden="true" />
            <span>下载证据目录 (TXT)</span>
          </button>
        </div>

        <!-- Evidence Outline Summary Table -->
        <div class="evidence-outline-card">
          <h4 class="outline-card-title">拟定证据目录</h4>
          <div class="outline-table-wrap">
            <table class="outline-table">
              <thead>
                <tr>
                  <th scope="col" style="width: 50px;">序号</th>
                  <th scope="col" style="width: 140px;">证据名称</th>
                  <th scope="col">证明事项（线索提示）</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in reviewResult.evidence_outline" :key="item.number">
                  <td class="col-num">{{ item.number }}</td>
                  <td class="col-name">{{ item.name }}</td>
                  <td class="col-desc">{{ item.description }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <!-- Extracted Details by Source -->
        <div class="sources-details-list">
          <div
            v-for="src in reviewResult.sources"
            :key="src.source_id"
            class="source-detail-card"
          >
            <div class="source-card-header">
              <div class="source-title-row">
                <span class="source-origin-badge">
                  {{ src.origin === 'pasted_text' ? '粘贴文本' : '已确认附件' }}
                </span>
                <h4 class="source-name">{{ src.name }}</h4>
              </div>

              <button
                type="button"
                class="live-text-button toggle-paragraphs-btn"
                @click="toggleParagraphs(src.source_id)"
              >
                <span>{{ showParagraphs[src.source_id] ? '隐藏原文段落' : '查看原文段落' }}</span>
                <ChevronUp v-if="showParagraphs[src.source_id]" :size="13" aria-hidden="true" />
                <ChevronDown v-else :size="13" aria-hidden="true" />
              </button>
            </div>

            <!-- Key Hits (Dates, Amounts, Clauses) -->
            <div v-if="src.hits.length > 0" class="hits-block">
              <span class="hits-label">提取关键线索：</span>
              <div class="hits-tags-wrap">
                <span
                  v-for="(hit, hIdx) in src.hits"
                  :key="hIdx"
                  class="hit-tag"
                  :class="`hit-${hit.kind}`"
                >
                  <strong class="hit-kind-label">[{{ hit.label }}]</strong>
                  <span class="hit-excerpt">"{{ hit.excerpt }}"</span>
                  <span class="hit-para">（第{{ hit.paragraph_index }}段）</span>
                </span>
              </div>
            </div>

            <!-- Checks & Warnings -->
            <div v-if="src.checks.length > 0" class="checks-block">
              <span class="checks-label">条款与线索提示：</span>
              <ul class="checks-list">
                <li
                  v-for="(check, cIdx) in src.checks"
                  :key="cIdx"
                  class="check-item"
                >
                  <AlertCircle :size="13" class="check-icon" aria-hidden="true" />
                  <span class="check-body">
                    <strong>[{{ check.label }}]</strong> {{ check.message }}
                    <span v-if="check.paragraph_index" class="check-para">（对应第{{ check.paragraph_index }}段）</span>
                  </span>
                </li>
              </ul>
            </div>

            <!-- Original Paragraphs Drawer -->
            <div
              v-if="showParagraphs[src.source_id]"
              class="paragraphs-drawer"
              role="region"
              aria-label="原文段落"
            >
              <div
                v-for="p in src.paragraphs"
                :key="p.index"
                class="paragraph-row"
              >
                <span class="p-index">第{{ p.index }}段</span>
                <p class="p-text">{{ p.text }}</p>
              </div>
            </div>
          </div>
        </div>
      </section>
    </template>

    <!-- Clear Materials Confirmation Modal -->
    <Modal
      v-if="clearModalOpen"
      title="清空材料内容？"
      :busy="reviewBusy || uploadBusy"
      @close="clearModalOpen = false"
    >
      <p>将清空当前已填写的材料内容及审阅结果，此操作不可撤销。</p>
      <div class="live-dialog-actions">
        <button
          type="button"
          class="live-button"
          data-initial-focus
          @click="clearModalOpen = false"
        >
          继续编辑
        </button>
        <button
          type="button"
          class="live-button live-primary"
          @click="confirmClear"
        >
          确认清空
        </button>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.material-review-tool {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.tool-intro-header {
  margin-bottom: 4px;
}

.tool-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.tool-title-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.tool-main-title {
  margin: 0;
  font-size: var(--text-lg, 18px);
  font-weight: 600;
  color: var(--color-text);
  line-height: var(--leading-tight, 1.35);
}

.tool-main-desc {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal, 1.6);
}

.material-disclaimer-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 14px;
  background-color: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.disclaimer-icon {
  color: var(--color-primary);
  flex-shrink: 0;
  margin-top: 2px;
}

.disclaimer-body {
  word-break: break-word;
}

.auth-required-card {
  text-align: center;
  padding: 40px 20px;
  background: var(--color-surface, #ffffff);
  border: 1px dashed var(--color-border, #e2e6ed);
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}

.auth-card-icon {
  color: var(--color-primary);
}

.auth-card-title {
  margin: 0;
  font-size: var(--text-base, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.auth-card-desc {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  max-width: 320px;
}

.mode-tabs-bar {
  display: flex;
  gap: 8px;
}

.mode-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: var(--text-sm, 13px);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.mode-tab-btn:hover:not(:disabled) {
  background-color: var(--color-surface-hover, #f1f4f9);
  color: var(--color-text);
}

.mode-tab-btn.is-active {
  background-color: var(--ink-50, #f2f6fa);
  border-color: var(--ink-300, #93b3d5);
  color: var(--ink-700, #1e3a5f);
  font-weight: 600;
}

.paste-section,
.upload-section {
  padding: 16px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.field-label {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
}

.char-count {
  font-size: var(--text-xs, 11px);
  color: var(--color-text-tertiary);
}

.char-count.is-limit {
  color: var(--color-status-escalate, #dc2626);
  font-weight: 600;
}

.base-textarea {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  font-size: var(--text-sm, 13px);
  line-height: var(--leading-relaxed, 1.6);
  font-family: inherit;
  resize: vertical;
  box-sizing: border-box;
}

.base-textarea:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: 0 0 0 2px var(--color-primary-soft, rgba(30, 58, 95, 0.15));
}

.upload-controls-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.hidden-file-input {
  display: none;
}

.upload-tip {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-tertiary);
}

.material-attachments-list {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.confirm-notice-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background: var(--color-status-need-soft, #fef9c3);
  border: 1px solid var(--color-status-need-border, #fde047);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  color: #854d0e;
}

.material-actions-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}

.submit-review-btn {
  min-width: 110px;
}

.btn-spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.feedback-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: var(--text-sm, 13px);
}

.error-banner {
  background-color: var(--color-status-escalate-soft, #fef2f2);
  border: 1px solid var(--color-status-escalate-border, #fca5a5);
  color: var(--color-status-escalate, #dc2626);
}

.notice-banner {
  background-color: var(--ink-50, #f2f6fa);
  border: 1px solid var(--ink-200, #c5d5e6);
  color: var(--ink-700, #1e3a5f);
}

.review-results-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-top: 8px;
}

.results-header-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.results-title {
  margin: 0;
  font-size: var(--text-base, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.evidence-outline-card {
  padding: 14px 16px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
}

.outline-card-title {
  margin: 0 0 10px 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
}

.outline-table-wrap {
  overflow-x: auto;
}

.outline-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-xs, 12px);
}

.outline-table th,
.outline-table td {
  padding: 8px 10px;
  text-align: left;
  border-bottom: 1px solid var(--color-border, #e2e6ed);
}

.outline-table th {
  background: var(--color-surface-sunken, #f8fafc);
  color: var(--color-text-secondary);
  font-weight: 600;
}

.col-num {
  color: var(--color-text-tertiary);
  font-weight: 500;
}

.col-name {
  font-weight: 600;
  color: var(--color-text);
}

.col-desc {
  color: var(--color-text-secondary);
}

.sources-details-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.source-detail-card {
  padding: 14px 16px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.source-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.source-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.source-origin-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  color: var(--color-text-tertiary);
}

.source-name {
  margin: 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
}

.hits-block,
.checks-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.hits-label,
.checks-label {
  font-size: var(--text-xs, 11px);
  font-weight: 600;
  color: var(--color-text-tertiary);
}

.hits-tags-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.hit-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
}

.hit-date {
  border-color: #cbd5e1;
}

.hit-amount {
  border-color: #c7d2fe;
  background: #f5f7ff;
}

.hit-kind-label {
  color: var(--color-primary);
}

.hit-excerpt {
  color: var(--color-text);
}

.hit-para {
  color: var(--color-text-tertiary);
  font-size: 11px;
}

.checks-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.check-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
}

.check-icon {
  color: #f59e0b;
  flex-shrink: 0;
  margin-top: 2px;
}

.check-para {
  color: var(--color-text-tertiary);
  margin-left: 4px;
}

.paragraphs-drawer {
  margin-top: 6px;
  padding: 10px 12px;
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 300px;
  overflow-y: auto;
}

.paragraph-row {
  display: flex;
  gap: 8px;
  font-size: var(--text-xs, 12px);
  line-height: 1.5;
}

.p-index {
  color: var(--color-text-tertiary);
  font-weight: 500;
  flex-shrink: 0;
  width: 48px;
}

.p-text {
  margin: 0;
  color: var(--color-text);
}
</style>
