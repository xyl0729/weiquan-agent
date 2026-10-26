<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  reviewMaterials,
  generateSafeDownloadFilename,
  downloadTextFile,
  formatEvidenceOutlineAsText,
  copyTextToClipboard,
  type MaterialReviewResponse,
} from '@/api/tools';
import {
  reviewContract,
  formatContractReviewAsText,
  type ContractReviewResponse,
  type ContractReviewSource,
} from '@/api/workbench';
import { uploadAttachment, confirmAttachment, deleteAttachment, getAttachment } from '@/api/http.js';
import type { AttachmentReview } from '@/api/account-types';
import AttachmentReviewComponent from '@/live/AttachmentReview.vue';
import Modal from '@/live/Modal.vue';
import MaterialImportDialog from './MaterialImportDialog.vue';
import { useMaterialWorkbenchImport } from '@/composables/materialWorkbenchImport';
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
  FileSearch,
  Copy,
  Check,
  FolderPlus,
} from 'lucide-vue-next';

const props = defineProps<{
  generation: number;
  identity: string;
  userId?: string | null;
  sessionId?: string | null;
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
const contractReviewBusy = ref(false);
const error = ref('');
const notice = ref('');
const reviewResult = ref<MaterialReviewResponse | null>(null);
const contractReviewResult = ref<ContractReviewResponse | null>(null);
const fileInput = ref<HTMLInputElement>();
const showParagraphs = ref<Record<string, boolean>>({});
const clearModalOpen = ref(false);
const copiedSuggestionIndex = ref<string | null>(null);
const importHelper = useMaterialWorkbenchImport();
const {
  isOpen: isImportOpen,
  busy: isImportBusy,
  error: importError,
  conflict: importConflict,
  targetCaseTitle: importCaseTitle,
  evidenceCandidates: importEvCandidates,
  dateCandidates: importDateCandidates,
  truncationNotices: importTruncNotices,
  isImported: isReviewImported,
  ownershipReady: isImportOwnershipReady,
  reloadBaseline: reloadImportBaseline,
  close: closeImportDialog,
} = importHelper;

let activeAbortController: AbortController | null = null;
let reviewGen = 0;
let contractGen = 0;
let uploadGen = 0;
let sourceGen = 0;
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
    reviewResult.value !== null ||
    contractReviewResult.value !== null
  );
});

const hasUnconfirmedUploads = computed(() => {
  return materialAttachments.value.some(
    a => a.status === 'processing' || a.status === 'review_required'
  );
});

const canSubmit = computed(() => {
  if (reviewBusy.value || contractReviewBusy.value || uploadBusy.value) return false;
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

function invalidateCurrentReview(resetImported = false) {
  sourceGen++;
  reviewGen++;
  contractGen++;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  reviewBusy.value = false;
  contractReviewBusy.value = false;
  reviewResult.value = null;
  contractReviewResult.value = null;
  error.value = '';
  notice.value = '';
  showParagraphs.value = {};
  importHelper.resetState();
  if (resetImported) {
    importHelper.isImported.value = false;
  }
}

function reset() {
  uploadGen++;
  globalActionGen++;
  attachmentActionGens.clear();

  uploadBusy.value = false;
  clearAllTimers();

  pastedText.value = '';
  materialAttachments.value = [];
  clearModalOpen.value = false;
  copiedSuggestionIndex.value = null;
  invalidateCurrentReview(false);
}

watch(
  [() => props.generation, () => props.identity, () => props.userId, () => props.sessionId],
  () => {
    reset();
  },
  { flush: 'sync' }
);

watch(
  pastedText,
  () => {
    invalidateCurrentReview(false);
  },
  { flush: 'sync' }
);

watch(
  mode,
  () => {
    invalidateCurrentReview(false);
  },
  { flush: 'sync' }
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
    error.value = '单次审查最多上传 3 份材料文件。';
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
      invalidateCurrentReview(false);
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
        invalidateCurrentReview(false);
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
      invalidateCurrentReview(false);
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
  invalidateCurrentReview(false);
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
      invalidateCurrentReview(false);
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

  invalidateCurrentReview(false);

  const thisGen = ++reviewGen;
  const thisSourceGen = sourceGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;
  const currentSid = props.sessionId;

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
      thisSourceGen === sourceGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid
    ) {
      importHelper.isImported.value = false;
      reviewResult.value = res;
      notice.value = res.notice || '材料线索审阅完成。';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      thisGen === reviewGen &&
      thisSourceGen === sourceGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid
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

async function startContractReview() {
  if (!canSubmit.value) return;

  importHelper.close();

  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  const thisGen = ++contractGen;
  const thisSourceGen = sourceGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;
  const currentSid = props.sessionId;

  const controller = new AbortController();
  activeAbortController = controller;

  contractReviewBusy.value = true;
  error.value = '';
  notice.value = '';

  try {
    let payload;
    if (mode.value === 'paste') {
      payload = { text: pastedText.value.trim() };
    } else {
      payload = { attachment_ids: materialAttachments.value.map(a => a.id) };
    }

    const res = await reviewContract(payload, controller.signal);

    if (
      thisGen === contractGen &&
      thisSourceGen === sourceGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid
    ) {
      contractReviewResult.value = res;
      notice.value = res.notice || '合同条款风险审查完成。';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      thisGen === contractGen &&
      thisSourceGen === sourceGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid
    ) {
      error.value = err?.userMessage || err?.message || '合同风险审查失败，请稍后重试。';
    }
  } finally {
    if (thisGen === contractGen) {
      contractReviewBusy.value = false;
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

function onDownloadContractReview() {
  if (!contractReviewResult.value) return;
  const filename = generateSafeDownloadFilename('contract-review');
  const content = formatContractReviewAsText(contractReviewResult.value);
  downloadTextFile(filename, content);
  notice.value = `合同审查建议已下载为 ${filename}。`;
}

async function onCopySuggestion(suggestion: string, key: string) {
  const ok = await copyTextToClipboard(suggestion);
  if (ok) {
    copiedSuggestionIndex.value = key;
    setTimeout(() => {
      if (copiedSuggestionIndex.value === key) {
        copiedSuggestionIndex.value = null;
      }
    }, 2000);
  }
}

const hasActiveCase = computed(() => {
  return Boolean(props.sessionId && props.sessionId.trim() && isAuthenticated.value);
});

function openImportModal() {
  if (!reviewResult.value || !props.sessionId || isReviewImported.value) return;
  importHelper.openImportDialog(props.sessionId, reviewResult.value, {
    generation: props.generation,
    identity: props.identity,
    userId: props.userId,
  });
}

async function onConfirmImport() {
  const thisSourceGen = sourceGen;
  const thisCompGen = props.generation;
  const thisSid = props.sessionId;
  const thisIdentity = props.identity;
  const thisUserId = props.userId;

  const success = await importHelper.confirmImport();
  if (
    success &&
    thisSourceGen === sourceGen &&
    thisCompGen === props.generation &&
    thisSid === props.sessionId &&
    thisIdentity === props.identity &&
    thisUserId === props.userId
  ) {
    notice.value = '已成功将所选证据材料与时间线线索导入至当前案件工作台。';
  }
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
        <h2 class="tool-main-title">材料审阅与合同审查</h2>
      </div>
      <p class="tool-main-desc">
        梳理证据材料中的时间线、金额往来与关键约定，或对合同文本进行风险分析并提供修改建议。
      </p>
    </header>

    <!-- Disclaimer Banner -->
    <div class="material-disclaimer-banner" role="note">
      <AlertCircle :size="16" class="disclaimer-icon" aria-hidden="true" />
      <div class="disclaimer-body">
        <strong>审阅与效力说明：</strong>
        本工具仅提供客观文本线索梳理、证据目录整理及风险提示，未覆盖全部地方规章与特定行业规则，不构成法定司法裁判或完整法律意见书。材料文本不与原始 PDF 页码绑定。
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
          :disabled="reviewBusy || contractReviewBusy"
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
          :disabled="reviewBusy || contractReviewBusy"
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
            :disabled="reviewBusy || contractReviewBusy"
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
            :disabled="uploadBusy || reviewBusy || contractReviewBusy || materialAttachments.length >= 3"
            aria-label="选择审阅材料文件"
            @change="handleFileUpload"
          />
          <button
            type="button"
            class="live-button upload-trigger-btn"
            :disabled="uploadBusy || reviewBusy || contractReviewBusy || materialAttachments.length >= 3"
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
            <span>请逐份核对文字后点击「确认并使用这些文字」，方可进行审阅与审查。</span>
          </div>

          <AttachmentReviewComponent
            v-for="attachment in materialAttachments"
            :key="attachment.id"
            :attachment="attachment"
            :busy="reviewBusy || contractReviewBusy || uploadBusy"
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
          :disabled="!canSubmit || reviewBusy || contractReviewBusy"
          @click="startReview"
        >
          <Loader2 v-if="reviewBusy" :size="14" class="btn-spinner" aria-hidden="true" />
          <FileCheck v-else :size="14" aria-hidden="true" />
          <span>{{ reviewBusy ? '正在提炼线索…' : '开始材料审阅' }}</span>
        </button>

        <button
          type="button"
          class="live-button submit-contract-review-btn"
          :disabled="!canSubmit || reviewBusy || contractReviewBusy"
          @click="startContractReview"
        >
          <Loader2 v-if="contractReviewBusy" :size="14" class="btn-spinner" aria-hidden="true" />
          <FileSearch v-else :size="14" aria-hidden="true" />
          <span>{{ contractReviewBusy ? '正在审查合同…' : '合同风险审查' }}</span>
        </button>

        <button
          v-if="isDirty"
          type="button"
          class="live-button reset-btn"
          :disabled="reviewBusy || contractReviewBusy"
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

      <!-- Review Results Display 1: Evidence Outline -->
      <section v-if="reviewResult" class="review-results-section" role="region" aria-label="审阅结果与证据目录">
        <div class="results-header-bar">
          <h3 class="results-title">
            材料审阅结果（共分析 {{ reviewResult.source_count }} 份材料）
          </h3>
          <div class="results-actions-group">
            <span v-if="!hasActiveCase" class="no-case-guide-tip">
              暂无当前案件，请先发起咨询
            </span>
            <button
              type="button"
              class="live-button live-button-sm import-to-case-btn"
              :class="{ 'is-imported': isReviewImported }"
              :disabled="!hasActiveCase || isReviewImported || isImportBusy"
              :title="!hasActiveCase ? '请先进入或发起智能咨询案件后再导入' : ''"
              @click="openImportModal"
            >
              <FolderPlus v-if="!isReviewImported" :size="13" aria-hidden="true" />
              <Check v-else :size="13" aria-hidden="true" />
              <span>{{ isReviewImported ? '已导入当前案件' : '加入当前案件' }}</span>
            </button>
            <button
              type="button"
              class="live-button live-button-sm download-outline-btn"
              @click="onDownloadOutline"
            >
              <Download :size="13" aria-hidden="true" />
              <span>下载证据目录 (TXT)</span>
            </button>
          </div>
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
                  <span class="hit-excerpt">“{{ hit.excerpt }}”</span>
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

      <!-- Review Results Display 2: Contract Risk Review -->
      <section v-if="contractReviewResult" class="contract-review-results-section" role="region" aria-label="合同风险审查结果">
        <div class="results-header-bar">
          <div class="contract-results-title-group">
            <h3 class="results-title">
              合同风险审查（共 {{ contractReviewResult.sources.reduce((acc: number, s: ContractReviewSource) => acc + (s.findings?.length || 0), 0) }} 处风险/疑问）
            </h3>
          </div>
          <button
            type="button"
            class="live-button live-button-sm download-outline-btn"
            @click="onDownloadContractReview"
          >
            <Download :size="13" aria-hidden="true" />
            <span>下载审查意见 (TXT)</span>
          </button>
        </div>

        <!-- Explicit local-rule coverage notice no claim complete legal judgment -->
        <div class="contract-rule-disclaimer-banner" role="note">
          <AlertCircle :size="16" class="disclaimer-icon" aria-hidden="true" />
          <div class="disclaimer-body">
            <strong>审查范围与限制：</strong>
            {{ contractReviewResult.notice }}
          </div>
        </div>

        <!-- Sources Findings List -->
        <div class="contract-sources-list">
          <div
            v-for="src in contractReviewResult.sources"
            :key="src.source_id"
            class="contract-source-card"
          >
            <div class="source-card-header">
              <div class="source-title-row">
                <span class="source-origin-badge">审查对象</span>
                <h4 class="source-name">{{ src.name }}</h4>
                <span class="findings-count-pill">{{ src.findings.length }} 处关注项</span>
              </div>
            </div>

            <div v-if="!src.findings || src.findings.length === 0" class="no-findings-hint">
              未匹配本地规则；不代表合同没有风险，请结合实际履约情况综合评估。
            </div>

            <div v-else class="findings-cards-list">
              <div
                v-for="(f, fIdx) in src.findings"
                :key="fIdx"
                class="finding-item-card"
              >
                <div class="finding-header">
                  <span class="finding-tag">关注点 {{ fIdx + 1 }}</span>
                  <span v-if="f.paragraph" class="finding-para">对应段落：第 {{ f.paragraph }} 段</span>
                </div>

                <!-- Exact Quote -->
                <div v-if="f.quote" class="finding-quote-box">
                  <span class="quote-label">原文引述：</span>
                  <blockquote class="quote-content">“{{ f.quote }}”</blockquote>
                </div>

                <!-- Issue / Risk Analysis -->
                <div class="finding-issue-box">
                  <span class="issue-label">风险分析：</span>
                  <p class="issue-content">{{ f.issue }}</p>
                </div>

                <!-- Key Questions -->
                <div v-if="f.question" class="finding-questions-box">
                  <span class="questions-label">待核实事实与疑问：</span>
                  <p class="issue-content">{{ f.question }}</p>
                </div>

                <!-- Concrete Suggestion -->
                <div v-if="f.suggestion" class="finding-suggestion-box">
                  <div class="suggestion-header">
                    <span class="suggestion-label">修改或应对建议：</span>
                    <button
                      type="button"
                      class="live-button live-button-xs copy-suggestion-btn"
                      @click="onCopySuggestion(f.suggestion, `${src.source_id}-${fIdx}`)"
                    >
                      <component :is="copiedSuggestionIndex === `${src.source_id}-${fIdx}` ? Check : Copy" :size="12" aria-hidden="true" />
                      <span>{{ copiedSuggestionIndex === `${src.source_id}-${fIdx}` ? '已复制' : '复制建议' }}</span>
                    </button>
                  </div>
                  <p class="suggestion-content">{{ f.suggestion }}</p>
                </div>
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
      :busy="reviewBusy || contractReviewBusy || uploadBusy"
      @close="clearModalOpen = false"
    >
      <p>将清空当前已填写的材料内容及所有审阅与审查结果，此操作不可撤销。</p>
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

    <!-- Import To Workbench Dialog -->
    <MaterialImportDialog
      v-model="isImportOpen"
      :session-id="props.sessionId || null"
      :target-case-title="importCaseTitle"
      :evidence-candidates="importEvCandidates"
      :date-candidates="importDateCandidates"
      :truncation-notices="importTruncNotices"
      :busy="isImportBusy"
      :error-message="importError"
      :conflict-message="importConflict ? importError : ''"
      :ownership-ready="isImportOwnershipReady"
      @confirm="onConfirmImport"
      @reload-baseline="reloadImportBaseline"
      @close="closeImportDialog"
    />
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
  line-height: var(--leading-normal, 1.5);
}

.material-disclaimer-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  background-color: var(--amber-50, #fffbeb);
  border: 1px solid var(--amber-200, #fde68a);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--amber-900, #78350f);
  line-height: var(--leading-normal, 1.5);
}

.disclaimer-icon {
  color: var(--amber-600, #d97706);
  flex-shrink: 0;
  margin-top: 1px;
}

.disclaimer-body {
  flex: 1;
}

.auth-required-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 36px 20px;
  background-color: var(--color-surface, #ffffff);
  border: 1px dashed var(--color-border, #e2e8f0);
  border-radius: var(--radius-md, 8px);
  gap: 12px;
}

.auth-card-icon {
  color: var(--ink-400, #8fa3bf);
}

.auth-card-title {
  margin: 0;
  font-size: var(--text-base, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.auth-card-desc {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  max-width: 420px;
}

.mode-tabs-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  border-bottom: 1px solid var(--color-border, #e2e8f0);
  padding-bottom: 8px;
}

.mode-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-sm, 6px);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
}

.mode-tab-btn:hover:not(:disabled) {
  background-color: var(--color-surface-hover, #f8fafc);
  color: var(--color-text);
}

.mode-tab-btn.is-active {
  background-color: var(--ink-50, #f2f6fa);
  color: var(--ink-800, #132742);
  border-color: var(--ink-200, #c5d5e6);
  font-weight: 500;
}

.paste-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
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
  font-weight: 600;
  color: var(--ink-700, #2c4460);
}

.char-count {
  font-size: 11px;
  color: var(--color-text-tertiary, #94a3b8);
}

.char-count.is-limit {
  color: var(--amber-600, #d97706);
  font-weight: 600;
}

.base-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  font-size: var(--text-sm, 13px);
  line-height: var(--leading-normal, 1.5);
  color: var(--color-text);
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #cbd5e1);
  border-radius: var(--radius-sm, 6px);
  resize: vertical;
  transition: border-color var(--duration-fast) var(--ease-standard);
}

.base-textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: 0 0 0 2px var(--color-primary-light, rgba(37, 99, 235, 0.15));
}

.upload-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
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

.upload-trigger-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.upload-tip {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.material-attachments-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.confirm-notice-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  background-color: var(--amber-50, #fffbeb);
  border: 1px solid var(--amber-200, #fde68a);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--amber-900, #78350f);
}

.material-actions-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 4px;
}

.submit-review-btn,
.submit-contract-review-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--color-text-secondary);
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

.feedback-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-sm, 13px);
  line-height: var(--leading-normal, 1.5);
}

.error-banner {
  background-color: var(--rose-50, #fff1f2);
  border: 1px solid var(--rose-200, #fecdd3);
  color: var(--rose-800, #9f1239);
}

.notice-banner {
  background-color: var(--emerald-50, #ecfdf5);
  border: 1px solid var(--emerald-200, #a7f3d0);
  color: var(--emerald-800, #065f46);
}

.review-results-section,
.contract-review-results-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-top: 6px;
}

.results-header-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--color-border, #e2e8f0);
}

.results-title {
  margin: 0;
  font-size: var(--text-base, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.results-actions-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.no-case-guide-tip {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-tertiary, #94a3b8);
}

.import-to-case-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background-color: var(--emerald-50, #ecfdf5);
  border-color: var(--emerald-300, #6ee7b7);
  color: var(--emerald-800, #065f46);
}

.import-to-case-btn:hover:not(:disabled) {
  background-color: var(--emerald-100, #d1fae5);
}

.import-to-case-btn.is-imported {
  background-color: var(--slate-100, #f1f5f9);
  border-color: var(--slate-300, #cbd5e1);
  color: var(--slate-600, #475569);
  cursor: default;
}

.download-outline-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.evidence-outline-card {
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: var(--radius-md, 8px);
  padding: 14px 16px;
}

.outline-card-title {
  margin: 0 0 10px;
  font-size: var(--text-sm, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.outline-table-wrap {
  width: 100%;
  overflow-x: auto;
}

.outline-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-xs, 12px);
  line-height: var(--leading-normal, 1.5);
}

.outline-table th,
.outline-table td {
  padding: 8px 10px;
  border: 1px solid var(--color-border, #e2e8f0);
  text-align: left;
}

.outline-table th {
  background-color: var(--color-surface-hover, #f8fafc);
  font-weight: 600;
  color: var(--color-text-secondary);
}

.col-num {
  text-align: center;
  color: var(--color-text-tertiary, #94a3b8);
}

.col-name {
  font-weight: 500;
  color: var(--color-text);
}

.col-desc {
  color: var(--color-text-secondary);
}

.sources-details-list,
.contract-sources-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.source-detail-card,
.contract-source-card {
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: var(--radius-md, 8px);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.source-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.source-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.source-origin-badge {
  font-size: 11px;
  padding: 2px 6px;
  background-color: var(--ink-50, #f2f6fa);
  color: var(--ink-700, #2c4460);
  border-radius: var(--radius-sm, 4px);
}

.findings-count-pill {
  font-size: 11px;
  padding: 2px 6px;
  background-color: var(--rose-50, #fff1f2);
  color: var(--rose-700, #be123c);
  border-radius: var(--radius-sm, 4px);
  font-weight: 500;
}

.source-name {
  margin: 0;
  font-size: var(--text-sm, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.toggle-paragraphs-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-xs, 12px);
  color: var(--color-primary);
  background: transparent;
  border: none;
  cursor: pointer;
  padding: 0;
}

.hits-block,
.checks-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.hits-label,
.checks-label {
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text-secondary);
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
  font-size: 11px;
  padding: 3px 8px;
  border-radius: var(--radius-sm, 4px);
  background-color: var(--color-surface-hover, #f8fafc);
  border: 1px solid var(--color-border, #e2e8f0);
  color: var(--color-text);
}

.hit-date {
  background-color: var(--blue-50, #eff6ff);
  border-color: var(--blue-200, #bfdbfe);
  color: var(--blue-900, #1e3a8a);
}

.hit-amount {
  background-color: var(--emerald-50, #ecfdf5);
  border-color: var(--emerald-200, #a7f3d0);
  color: var(--emerald-900, #064e3b);
}

.hit-clause {
  background-color: var(--purple-50, #faf5ff);
  border-color: var(--purple-200, #e9d5ff);
  color: var(--purple-900, #581c87);
}

.hit-kind-label {
  font-weight: 600;
}

.hit-excerpt {
  font-style: italic;
}

.hit-para {
  color: var(--color-text-tertiary, #94a3b8);
}

.checks-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.check-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--amber-900, #78350f);
  background-color: var(--amber-50, #fffbeb);
  padding: 6px 10px;
  border-radius: var(--radius-sm, 4px);
  border-left: 3px solid var(--amber-500, #f59e0b);
}

.check-icon {
  color: var(--amber-600, #d97706);
  flex-shrink: 0;
  margin-top: 1px;
}

.check-body {
  flex: 1;
}

.check-para {
  color: var(--color-text-tertiary, #94a3b8);
}

.paragraphs-drawer {
  background-color: var(--color-bg, #f8fafc);
  border: 1px dashed var(--color-border, #cbd5e1);
  border-radius: var(--radius-sm, 6px);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.paragraph-row {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  font-size: var(--text-xs, 12px);
  line-height: var(--leading-normal, 1.5);
}

.p-index {
  color: var(--color-primary);
  font-weight: 600;
  flex-shrink: 0;
  width: 52px;
}

.p-text {
  margin: 0;
  color: var(--color-text);
  word-break: break-word;
}

.contract-rule-disclaimer-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 12px;
  background-color: var(--blue-50, #eff6ff);
  border: 1px solid var(--blue-200, #bfdbfe);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--blue-900, #1e3a8a);
  line-height: var(--leading-normal, 1.5);
}

.findings-cards-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.finding-item-card {
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: var(--radius-sm, 6px);
  padding: 10px 12px;
  background-color: var(--color-surface, #ffffff);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.finding-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: var(--text-xs, 12px);
}

.finding-tag {
  font-weight: 600;
  color: var(--rose-700, #be123c);
  background-color: var(--rose-50, #fff1f2);
  padding: 1px 6px;
  border-radius: 4px;
}

.finding-para {
  color: var(--color-text-tertiary, #94a3b8);
}

.finding-quote-box {
  background-color: var(--color-bg, #f8fafc);
  padding: 6px 8px;
  border-radius: 4px;
  border-left: 2px solid var(--color-primary);
  font-size: var(--text-xs, 12px);
}

.quote-label {
  font-weight: 600;
  color: var(--color-text-secondary);
}

.quote-content {
  margin: 2px 0 0;
  font-style: italic;
  color: var(--color-text);
  word-break: break-word;
}

.finding-issue-box,
.finding-questions-box {
  font-size: var(--text-xs, 12px);
}

.issue-label,
.questions-label {
  font-weight: 600;
  color: var(--color-text-secondary);
}

.issue-content {
  margin: 2px 0 0;
  color: var(--color-text);
  line-height: var(--leading-normal, 1.5);
}

.finding-suggestion-box {
  background-color: var(--emerald-50, #ecfdf5);
  border: 1px solid var(--emerald-200, #a7f3d0);
  border-radius: 4px;
  padding: 8px 10px;
  font-size: var(--text-xs, 12px);
}

.suggestion-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.suggestion-label {
  font-weight: 600;
  color: var(--emerald-900, #064e3b);
}

.copy-suggestion-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.suggestion-content {
  margin: 0;
  color: var(--emerald-950, #022c22);
  line-height: var(--leading-normal, 1.5);
  white-space: pre-wrap;
}

.no-findings-hint {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-tertiary, #94a3b8);
  padding: 8px 0;
}

.live-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}
</style>
