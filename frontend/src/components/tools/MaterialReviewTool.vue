<script setup lang="ts">
import PiiMaskActions from '@/components/PiiMaskActions.vue';
import { activeToolSessionId } from '@/api/tool-case';
import { labelAiText } from '@/utils/aiLabeling';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  reviewMaterials,
  generateSafeDownloadFilename,
  downloadTextFile,
  formatEvidenceOutlineAsText,
  copyTextToClipboard,
  type MaterialReviewResponse,
  type MaterialReviewRequest,
  type MaterialSource,
} from '@/api/tools';
import {
  reviewContract,
  formatContractReviewAsText,
  type ContractReviewResponse,
  type ContractReviewSource,
  type ContractReviewRequest,
  type ContractType,
} from '@/api/workbench';
import {
  analyzeMaterials,
  analyzeContract,
  formatMaterialAnalysisAsText,
  formatContractAnalysisAsText,
  type MaterialAnalysisResponse,
  type ContractAnalysisResponse,
  type MaterialAnalysisRequest,
  type ContractAnalysisRequest,
} from '@/api/material-analysis';
import { uploadAttachment, confirmAttachment, deleteAttachment, getAttachment } from '@/api/http.js';
import type { AttachmentReview } from '@/api/account-types';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
import AttachmentReviewComponent from '@/live/AttachmentReview.vue';
import Modal from '@/live/Modal.vue';
import MaterialImportDialog from './MaterialImportDialog.vue';
import ReuseMaterialButton from './ReuseMaterialButton.vue';
import {
  sharedMaterialStore,
  formatSourcesForReview,
  type SharedMaterialSnapshot,
  type SharedMaterialSource,
} from '@/utils/shared-material';
import MaterialAnalysisResult from './MaterialAnalysisResult.vue';
import { useMaterialWorkbenchImport } from '@/composables/materialWorkbenchImport';
import { createToolWorkbenchSave } from '@/composables/useToolWorkbenchSave';
import { attachmentFileError } from '@/live/attachments';
import { formatToolError as sharedFormatToolError } from '@/utils/toolHelpers';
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
  SlidersHorizontal,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    generation: number;
    identity: string;
    userId?: string | null;
    sessionId?: string | null;
    activeModelLabel?: string;
    isCustomModel?: boolean;
    customModelSnapshot?: CustomProviderRequest | null;
    selectedProviderId?: string | null;
    activeProvider?: ProviderItem | null;
  }>(),
  {
    userId: null,
    sessionId: null,
    activeModelLabel: '平台默认 (DeepSeek)',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: null,
    activeProvider: null,
  }
);

const emit = defineEmits<{
  'dirty-change': [isDirty: boolean];
  'login-request': [];
  'quota-update': [quota: Quota];
  'quota-refresh': [];
}>();

const PROVIDER_INVALID_OUTPUT_MESSAGE =
  'AI审阅结果未通过材料与引用校验，本次未生成报告。输入已保留，请重试；也可手动切换快速规则提取。';

function isProviderInvalidOutput(err: any): boolean {
  return (
    err?.code === 'provider_invalid_output' ||
    err?.error_code === 'provider_invalid_output' ||
    err?.userMessage === '模型服务返回格式无法解析，请检查配置或更换模型。'
  );
}

type InputMode = 'paste' | 'upload';
const mode = ref<InputMode>('paste');

const isOnlineModel = computed(() => {
  if (
    props.isCustomModel &&
    props.customModelSnapshot?.base_url &&
    props.customModelSnapshot?.model &&
    props.customModelSnapshot?.api_key &&
    props.customModelSnapshot?.data_processing_accepted
  ) {
    return true;
  }
  const pid = props.selectedProviderId || props.activeProvider?.id;
  if (
    pid === 'qwen' ||
    pid === 'deepseek' ||
    pid === 'zhipu' ||
    pid === 'qwen_flash' ||
    pid === 'qwen_glm' ||
    pid === 'qwen_kimi'
  ) {
    return true;
  }
  return false;
});

const reviewMethod = ref<'ai' | 'rule'>(isOnlineModel.value ? 'ai' : 'rule');
const focusText = ref('');
const contractType = ref<ContractType>('general');

const CONTRACT_TYPE_OPTIONS: ReadonlyArray<{ value: ContractType; label: string }> = [
  { value: 'general', label: '通用合同' },
  { value: 'rental', label: '租房合同' },
  { value: 'labor', label: '劳动合同' },
  { value: 'renovation', label: '装修合同' },
  { value: 'lending', label: '民间借贷' },
  { value: 'prepaid', label: '预付消费' },
];

const pastedText = ref('');
const materialAttachments = ref<AttachmentReview[]>([]);
const attachmentDraftTexts = ref<Record<string, string>>({});
const attachmentPreviewFiles = ref<Record<string, File>>({});
const pollingErrors = ref<Record<string, string>>({});
const uploadBusy = ref(false);
const reviewBusy = ref(false);
const contractReviewBusy = ref(false);
const error = ref('');
const notice = ref('');
const reviewResult = ref<MaterialReviewResponse | MaterialAnalysisResponse | null>(null);
const contractReviewResult = ref<ContractReviewResponse | ContractAnalysisResponse | null>(null);
const fileInput = ref<HTMLInputElement>();
const showParagraphs = ref<Record<string, boolean>>({});
const clearModalOpen = ref(false);
const copiedSuggestionIndex = ref<string | null>(null);
const importHelper = useMaterialWorkbenchImport();
const materialWorkbenchSave = createToolWorkbenchSave({
  identity: () => props.identity,
  userId: () => props.userId,
  sessionId: () => props.sessionId,
  generation: () => props.generation,
  onLoginRequest: () => emit('login-request'),
});
const contractWorkbenchSave = createToolWorkbenchSave({
  identity: () => props.identity,
  userId: () => props.userId,
  sessionId: () => props.sessionId,
  generation: () => props.generation,
  onLoginRequest: () => emit('login-request'),
});
const workbenchSave = materialWorkbenchSave;

function formatToolError(err: unknown, fallbackMessage: string): string {
  return sharedFormatToolError(err, fallbackMessage, {
    invalidOutputMessage: PROVIDER_INVALID_OUTPUT_MESSAGE,
  });
}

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

function isAiReviewResult(res: unknown): res is MaterialAnalysisResponse {
  return typeof res === 'object' && res !== null && (res as any).analysis_mode === 'ai';
}

function isAiContractResult(res: unknown): res is ContractAnalysisResponse {
  return typeof res === 'object' && res !== null && (res as any).analysis_mode === 'ai';
}

const isAuthenticated = computed(() => {
  return props.identity === 'account' || props.identity === 'local';
});

const materialFingerprint = computed(() => {
  const res = reviewResult.value;
  if (!res) return null;
  if (isAiReviewResult(res)) {
    return JSON.stringify({
      kind: 'material',
      mode: mode.value,
      focus: focusText.value.trim(),
      sourceText: mode.value === 'paste' ? pastedText.value.trim() : null,
      attachments: mode.value === 'upload' ? materialAttachments.value.map((a) => `${a.id}:${a.status}`) : null,
      isAi: true,
      model: res.model,
      providerId: res.provider_id,
      notice: res.notice || null,
      lawNotice: res.law_notice,
      summary: res.summary,
      findings: res.findings,
      nextSteps: res.next_steps || null,
      evidenceOutline: res.evidence_outline || null,
      sources: res.sources || null,
    });
  }
  return JSON.stringify({
    kind: 'material',
    mode: mode.value,
    focus: focusText.value.trim(),
    sourceText: mode.value === 'paste' ? pastedText.value.trim() : null,
    attachments: mode.value === 'upload' ? materialAttachments.value.map((a) => `${a.id}:${a.status}`) : null,
    isAi: false,
    model: null,
    providerId: null,
    notice: res.notice || null,
    lawNotice: null,
    summary: null,
    findings: null,
    evidenceOutline: res.evidence_outline || null,
    sources: res.sources || null,
  });
});

const contractFingerprint = computed(() => {
  const res = contractReviewResult.value;
  if (!res) return null;
  if (isAiContractResult(res)) {
    return JSON.stringify({
      kind: 'contract',
      mode: mode.value,
      focus: focusText.value.trim(),
      sourceText: mode.value === 'paste' ? pastedText.value.trim() : null,
      attachments: mode.value === 'upload' ? materialAttachments.value.map((a) => `${a.id}:${a.status}`) : null,
      isAi: true,
      model: res.model,
      providerId: res.provider_id,
      notice: res.notice || null,
      lawNotice: res.law_notice,
      summary: res.summary,
      nextSteps: res.next_steps || null,
      sources: res.sources || null,
    });
  }
  return JSON.stringify({
    kind: 'contract',
    mode: mode.value,
    focus: focusText.value.trim(),
    sourceText: mode.value === 'paste' ? pastedText.value.trim() : null,
    attachments: mode.value === 'upload' ? materialAttachments.value.map((a) => `${a.id}:${a.status}`) : null,
    isAi: false,
    model: null,
    providerId: null,
    notice: res.notice || null,
    lawNotice: null,
    summary: null,
    sources: res.sources || null,
  });
});

const isMaterialSavedClean = computed(() => {
  if (!reviewResult.value || !materialFingerprint.value) return false;
  return materialWorkbenchSave.isSavedAndClean(materialFingerprint.value);
});

const isContractSavedClean = computed(() => {
  if (!contractReviewResult.value || !contractFingerprint.value) return false;
  return contractWorkbenchSave.isSavedAndClean(contractFingerprint.value);
});

const currentFingerprint = computed(() => {
  return materialFingerprint.value || contractFingerprint.value || JSON.stringify({
    mode: mode.value,
    pastedText: pastedText.value,
    focusText: focusText.value,
    reviewMethod: reviewMethod.value,
    attachments: materialAttachments.value.map((a) => `${a.id}:${a.status}`),
    hasReview: Boolean(reviewResult.value),
    hasContract: Boolean(contractReviewResult.value),
  });
});

const isSavedClean = computed(() => {
  const hasMaterial = reviewResult.value !== null;
  const hasContract = contractReviewResult.value !== null;
  if (!hasMaterial && !hasContract) return false;
  const matOk = !hasMaterial || isMaterialSavedClean.value;
  const conOk = !hasContract || isContractSavedClean.value;
  return matOk && conOk;
});

const isDirty = computed(() => {
  const hasContent =
    pastedText.value.trim().length > 0 ||
    materialAttachments.value.length > 0 ||
    focusText.value.trim().length > 0 ||
    reviewResult.value !== null ||
    contractReviewResult.value !== null;
  if (!hasContent) return false;

  const hasMaterial = reviewResult.value !== null;
  const hasContract = contractReviewResult.value !== null;

  if (hasMaterial || hasContract) {
    const matOk = !hasMaterial || isMaterialSavedClean.value;
    const conOk = !hasContract || isContractSavedClean.value;
    if (matOk && conOk) {
      return false;
    }
    return true;
  }

  return true;
});

const hasUnconfirmedUploads = computed(() => {
  return materialAttachments.value.some(
    (a) => a.status === 'processing' || a.status === 'review_required'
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
      materialAttachments.value.every((a) => a.status === 'confirmed' || a.status === 'bound')
    );
  }
});

const displayModelLabel = computed(() => {
  if (props.isCustomModel && props.customModelSnapshot) {
    return `自有API (${props.customModelSnapshot.model})`;
  }
  if (props.selectedProviderId === 'fake') {
    return '离线测试 (fake - 不支持AI)';
  }
  if (props.selectedProviderId === 'qwen') {
    return '通义千问 (Qwen)';
  }
  if (props.selectedProviderId === 'deepseek') {
    return 'DeepSeek';
  }
  if (props.selectedProviderId === 'zhipu') {
    return props.activeProvider?.display_name || '智谱 (glm-4.7-flash)';
  }
  if (props.selectedProviderId === 'qwen_flash') {
    return props.activeProvider?.display_name || 'qwen3.8-flash (千问平台)';
  }
  if (props.selectedProviderId === 'qwen_glm') {
    return props.activeProvider?.display_name || 'glm-5.3 (千问平台)';
  }
  if (props.selectedProviderId === 'qwen_kimi') {
    return props.activeProvider?.display_name || 'kimi-k3 (千问平台)';
  }
  return props.activeModelLabel || '未选择在线模型';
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
  attachmentDraftTexts.value = {};
  attachmentPreviewFiles.value = {};
  pollingErrors.value = {};
  clearModalOpen.value = false;
  copiedSuggestionIndex.value = null;
  focusText.value = '';
  contractType.value = 'general';
  reviewMethod.value = isOnlineModel.value ? 'ai' : 'rule';
  materialWorkbenchSave.resetSaveState();
  contractWorkbenchSave.resetSaveState();
  invalidateCurrentReview(false);
}

watch(
  [
    () => props.generation,
    () => props.identity,
    () => props.userId,
    () => props.sessionId,
  ],
  () => {
    reset();
  },
  { flush: 'sync' }
);

watch(
  [
    () => props.selectedProviderId,
    () => props.isCustomModel,
    () => props.customModelSnapshot?.base_url,
    () => props.customModelSnapshot?.model,
    () => props.customModelSnapshot?.api_key,
    () => props.customModelSnapshot?.data_processing_accepted,
    () => props.customModelSnapshot?.reasoning_enabled,
    () => props.activeProvider?.id,
    () => props.activeModelLabel,
  ],
  () => {
    invalidateCurrentReview(false);
  },
  { flush: 'sync' }
);

watch(
  [pastedText, mode, reviewMethod, focusText],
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
  sharedMaterialStore.clear();
  reset();
}

const hasExistingContent = computed(() => {
  return (
    pastedText.value.trim().length > 0 ||
    materialAttachments.value.length > 0 ||
    focusText.value.trim().length > 0 ||
    reviewResult.value !== null ||
    contractReviewResult.value !== null
  );
});

function applyReusedMaterial(snapshot: SharedMaterialSnapshot) {
  if (reviewBusy.value || contractReviewBusy.value || uploadBusy.value) return;
  if (!snapshot || !snapshot.sources || snapshot.sources.length === 0) return;
  if (snapshot.sources.length > 3) {
    error.value = '来源数量超出上限（最多3份），无法导入。';
    return;
  }

  const attIds = snapshot.sources.map((s) => s.attachmentId).filter(Boolean);
  if (new Set(attIds).size !== attIds.length) {
    error.value = '附件列表不能包含重复附件。';
    return;
  }

  // 1. If all sources have attachmentId and match existing materialAttachments
  const allHaveAttachmentId = snapshot.sources.every((s) => Boolean(s.attachmentId));
  if (allHaveAttachmentId && materialAttachments.value.length > 0) {
    const confirmed = materialAttachments.value.filter(
      (a) => a.status === 'confirmed' || a.status === 'bound'
    );
    const confirmedMap = new Map(confirmed.map((a) => [a.id, a]));
    const allValid = snapshot.sources.every((s) => confirmedMap.has(s.attachmentId!));
    if (allValid) {
      invalidateCurrentReview(false);
      focusText.value = '';
      mode.value = 'upload';
      materialAttachments.value = snapshot.sources.map((s) => confirmedMap.get(s.attachmentId!)!);
      notice.value = '已沿用确认附件。';
      error.value = '';
      return;
    }
  }

  // 2. If all sources have text (card text or confirmed_text)
  const allHaveText = snapshot.sources.every((s) => Boolean(s.text && s.text.trim()));
  if (allHaveText) {
    const formatted = formatSourcesForReview(snapshot.sources);
    if (!formatted.ok) {
      error.value = formatted.error || '上次材料超过12000字，无法导入。';
      return;
    }
    invalidateCurrentReview(false);
    focusText.value = '';
    mode.value = 'paste';
    pastedText.value = formatted.text;
    notice.value = '已沿用上次材料。';
    error.value = '';
    return;
  }

  // 验证失败不抹旧输入
  error.value = '材料包含非文本附件，无法完整导入为单文本审阅，请在材料分析中分别使用附件或精简后录入。';
}

function getRawSources(): SharedMaterialSource[] {
  if (mode.value === 'paste') {
    const text = pastedText.value.trim();
    return text ? [{ name: '审阅材料', text: pastedText.value }] : [];
  } else {
    return materialAttachments.value
      .filter((a) => a.status === 'confirmed' || a.status === 'bound')
      .map((a) => ({
        name: a.original_name || '附件',
        attachmentId: a.id,
        text: a.confirmed_text || undefined,
      }));
  }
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
      attachmentPreviewFiles.value = { ...attachmentPreviewFiles.value, [att.id]: file };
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

function clearPollingError(id: string) {
  if (id in pollingErrors.value) {
    const next = { ...pollingErrors.value };
    delete next[id];
    pollingErrors.value = next;
  }
}

function updateAttachmentDraftText(id: string, text: string) {
  attachmentDraftTexts.value = { ...attachmentDraftTexts.value, [id]: text };
}

async function pollAttachment(
  id: string,
  boundUploadGen: number,
  boundCompGen: number,
  boundIdentity: string,
  boundUserId: string | null | undefined,
  attempts = 0
) {
  if (attempts >= 20) {
    if (
      boundUploadGen === uploadGen &&
      boundCompGen === props.generation &&
      boundIdentity === props.identity &&
      boundUserId === props.userId
    ) {
      pollingErrors.value = {
        ...pollingErrors.value,
        [id]: '材料识别耗时较长，自动刷新已暂停。请点击「手动刷新状态」查看最新进度。',
      };
    }
    return;
  }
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
      clearPollingError(id);
      const index = materialAttachments.value.findIndex((a) => a.id === id);
      if (index !== -1) {
        materialAttachments.value[index] = updated;
        invalidateCurrentReview(false);
        if (updated.status === 'processing') {
          pollAttachment(id, boundUploadGen, boundCompGen, boundIdentity, boundUserId, attempts + 1);
        }
      }
    } catch (cause: unknown) {
      if (
        boundUploadGen === uploadGen &&
        boundCompGen === props.generation &&
        boundIdentity === props.identity &&
        boundUserId === props.userId
      ) {
        pollingErrors.value = {
          ...pollingErrors.value,
          [id]: formatToolError(cause, '读取材料识别状态失败，自动刷新已暂停，请点击「手动刷新状态」重试。'),
        };
      }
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
    const index = materialAttachments.value.findIndex((a) => a.id === id);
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
  materialAttachments.value = materialAttachments.value.filter((a) => a.id !== id);
  clearPollingError(id);
  if (id in attachmentDraftTexts.value) {
    const nextDrafts = { ...attachmentDraftTexts.value };
    delete nextDrafts[id];
    attachmentDraftTexts.value = nextDrafts;
  }
  if (id in attachmentPreviewFiles.value) {
    const nextFiles = { ...attachmentPreviewFiles.value };
    delete nextFiles[id];
    attachmentPreviewFiles.value = nextFiles;
  }
}

async function onRefreshAttachment(id: string) {
  clearPollingError(id);
  const thisGlobalGen = globalActionGen;
  const thisActionGen = (attachmentActionGens.get(id) || 0) + 1;
  attachmentActionGens.set(id, thisActionGen);
  const thisUploadGen = uploadGen;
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
    const index = materialAttachments.value.findIndex((a) => a.id === id);
    if (index !== -1) {
      materialAttachments.value[index] = updated;
      invalidateCurrentReview(false);
      if (updated.status === 'processing') {
        pollAttachment(id, thisUploadGen, thisCompGen, thisIdentity, thisUserId, 0);
      }
    }
  } catch (cause: any) {
    if (
      thisGlobalGen === globalActionGen &&
      attachmentActionGens.get(id) === thisActionGen &&
      thisCompGen === props.generation &&
      thisIdentity === props.identity &&
      thisUserId === props.userId
    ) {
      const msg = cause?.userMessage || cause?.message || '刷新材料状态失败。';
      pollingErrors.value = { ...pollingErrors.value, [id]: msg };
      error.value = msg;
    }
  }
}

async function startReview() {
  if (!canSubmit.value) return;

  const previousReview = reviewResult.value;
  const previousContract = contractReviewResult.value;
  // Clear previous reviewResult immediately before starting request
  invalidateCurrentReview(false);

  // If in AI mode and offline/fake model, block execution and guide user
  if (reviewMethod.value === 'ai') {
    if (!isOnlineModel.value) {
      error.value =
        '当前未选择在线AI模型或处于离线测试模型（fake），无法执行AI深度审阅。请切换为在线模型（DeepSeek / 通义千问 / 自有API）或「快速规则提取」。';
      return;
    }
  }

  const thisGen = ++reviewGen;
  const thisSourceGen = sourceGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;
  const currentSid = props.sessionId;
  const currentProviderId = props.selectedProviderId;
  const currentCustom = props.isCustomModel;
  const currentReasoning = props.customModelSnapshot?.reasoning_enabled;

  const controller = new AbortController();
  activeAbortController = controller;

  reviewBusy.value = true;
  error.value = '';
  notice.value = '';

  try {
    if (reviewMethod.value === 'ai') {
      const payload: MaterialAnalysisRequest = {
        session_id: activeToolSessionId(props.identity, props.sessionId),
      };
      if (mode.value === 'paste') {
        payload.text = pastedText.value.trim();
      } else {
        payload.attachment_ids = materialAttachments.value.map((a) => a.id);
      }
      if (focusText.value.trim()) {
        payload.focus = focusText.value.trim();
      }
      if (props.isCustomModel && props.customModelSnapshot) {
        payload.custom_provider = props.customModelSnapshot;
      } else if (props.selectedProviderId) {
        payload.provider_id = props.selectedProviderId;
      }

      const res = await analyzeMaterials(payload, controller.signal);

      if (
        thisGen === reviewGen &&
        thisSourceGen === sourceGen &&
        compGen === props.generation &&
        props.identity === currentIdentity &&
        props.userId === currentUserId &&
        props.sessionId === currentSid &&
        props.selectedProviderId === currentProviderId &&
        props.isCustomModel === currentCustom &&
        props.customModelSnapshot?.reasoning_enabled === currentReasoning
      ) {
        importHelper.isImported.value = false;
        reviewResult.value = res;
        notice.value = 'AI材料深度审阅完成。';
        if (res.quota) {
          emit('quota-update', res.quota);
        }
      }
    } else {
      let payload: MaterialReviewRequest;
      if (mode.value === 'paste') {
        payload = { text: pastedText.value.trim() };
      } else {
        payload = { attachment_ids: materialAttachments.value.map((a) => a.id) };
      }

      const res = await reviewMaterials(payload, controller.signal);

      if (
        thisGen === reviewGen &&
        thisSourceGen === sourceGen &&
        compGen === props.generation &&
        props.identity === currentIdentity &&
        props.userId === currentUserId &&
        props.sessionId === currentSid &&
        props.selectedProviderId === currentProviderId &&
        props.isCustomModel === currentCustom &&
        props.customModelSnapshot?.reasoning_enabled === currentReasoning
      ) {
        importHelper.isImported.value = false;
        reviewResult.value = res;
        notice.value = res.notice || '材料线索审阅完成。';
      }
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
      props.sessionId === currentSid &&
      props.selectedProviderId === currentProviderId &&
      props.isCustomModel === currentCustom
    ) {
      emit('quota-refresh');
      if (err?.code === 'content_review_required' || err?.code === 'content_review_unavailable') {
        reviewResult.value = previousReview;
        contractReviewResult.value = previousContract;
      }
      error.value = formatToolError(err, '材料审阅失败，请稍后重试。');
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

  const previousReview = reviewResult.value;
  const previousContract = contractReviewResult.value;

  importHelper.close();

  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  contractReviewResult.value = null;

  // If in AI mode and offline/fake model, block execution and guide user
  if (reviewMethod.value === 'ai') {
    if (!isOnlineModel.value) {
      error.value =
        '当前未选择在线AI模型或处于离线测试模型（fake），无法执行AI合同审查。请切换为在线模型（DeepSeek / 通义千问 / 自有API）或「快速规则提取」。';
      return;
    }
  }

  const thisGen = ++contractGen;
  const thisSourceGen = sourceGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;
  const currentSid = props.sessionId;
  const currentProviderId = props.selectedProviderId;
  const currentCustom = props.isCustomModel;
  const currentReasoning = props.customModelSnapshot?.reasoning_enabled;

  const controller = new AbortController();
  activeAbortController = controller;

  contractReviewBusy.value = true;
  error.value = '';
  notice.value = '';

  try {
    if (reviewMethod.value === 'ai') {
      const payload: ContractAnalysisRequest = {
        session_id: activeToolSessionId(props.identity, props.sessionId),
      };
      if (mode.value === 'paste') {
        payload.text = pastedText.value.trim();
      } else {
        payload.attachment_ids = materialAttachments.value.map((a) => a.id);
      }
      if (focusText.value.trim()) {
        payload.focus = focusText.value.trim();
      }
      if (props.isCustomModel && props.customModelSnapshot) {
        payload.custom_provider = props.customModelSnapshot;
      } else if (props.selectedProviderId) {
        payload.provider_id = props.selectedProviderId;
      }

      const res = await analyzeContract(payload, controller.signal);

      if (
        thisGen === contractGen &&
        thisSourceGen === sourceGen &&
        compGen === props.generation &&
        props.identity === currentIdentity &&
        props.userId === currentUserId &&
        props.sessionId === currentSid &&
        props.selectedProviderId === currentProviderId &&
        props.isCustomModel === currentCustom &&
        props.customModelSnapshot?.reasoning_enabled === currentReasoning
      ) {
        contractReviewResult.value = res;
        notice.value = 'AI合同风险审查完成。';
        if (res.quota) {
          emit('quota-update', res.quota);
        }
      }
    } else {
      let payload: ContractReviewRequest;
      if (mode.value === 'paste') {
        payload = { text: pastedText.value.trim(), contract_type: contractType.value };
      } else {
        payload = { attachment_ids: materialAttachments.value.map((a) => a.id), contract_type: contractType.value };
      }

      const res = await reviewContract(payload, controller.signal);

      if (
        thisGen === contractGen &&
        thisSourceGen === sourceGen &&
        compGen === props.generation &&
        props.identity === currentIdentity &&
        props.userId === currentUserId &&
        props.sessionId === currentSid &&
        props.selectedProviderId === currentProviderId &&
        props.isCustomModel === currentCustom &&
        props.customModelSnapshot?.reasoning_enabled === currentReasoning
      ) {
        contractReviewResult.value = res;
        notice.value = res.notice || '合同条款风险审查完成。';
      }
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
      props.sessionId === currentSid &&
      props.selectedProviderId === currentProviderId &&
      props.isCustomModel === currentCustom
    ) {
      emit('quota-refresh');
      if (err?.code === 'content_review_required' || err?.code === 'content_review_unavailable') {
        reviewResult.value = previousReview;
        contractReviewResult.value = previousContract;
      }
      error.value = formatToolError(err, '合同风险审查失败，请稍后重试。');
    }
  } finally {
    if (thisGen === contractGen) {
      contractReviewBusy.value = false;
      activeAbortController = null;
    }
  }
}

function onDownloadOutline() {
  if (!reviewResult.value) return;
  if (isAiReviewResult(reviewResult.value)) {
    const filename = generateSafeDownloadFilename('ai-material-analysis');
    const content = formatMaterialAnalysisAsText(reviewResult.value);
    downloadTextFile(filename, labelAiText(content));
    notice.value = `AI审阅报告已下载为 ${filename}。`;
  } else if (reviewResult.value.evidence_outline) {
    const filename = generateSafeDownloadFilename('evidence-outline');
    const content = formatEvidenceOutlineAsText(
      reviewResult.value.evidence_outline,
      reviewResult.value.sources
    );
    downloadTextFile(filename, content);
    notice.value = `证据目录已下载为 ${filename}。`;
  }
}

function onDownloadContractReview() {
  if (!contractReviewResult.value) return;
  if (isAiContractResult(contractReviewResult.value)) {
    const filename = generateSafeDownloadFilename('ai-contract-analysis');
    const content = formatContractAnalysisAsText(contractReviewResult.value);
    downloadTextFile(filename, labelAiText(content));
    notice.value = `AI合同审查意见已下载为 ${filename}。`;
  } else {
    const filename = generateSafeDownloadFilename('contract-review');
    const content = formatContractReviewAsText(contractReviewResult.value);
    downloadTextFile(filename, content);
    notice.value = `合同审查建议已下载为 ${filename}。`;
  }
}

async function onCopySuggestion(suggestion: string, key: string) {
  const ok = await copyTextToClipboard(suggestion);
  if (ok) {
    copiedSuggestionIndex.value = key;
    const timer = setTimeout(() => {
      activeTimers.delete(timer);
      if (copiedSuggestionIndex.value === key) {
        copiedSuggestionIndex.value = null;
      }
    }, 2000);
    activeTimers.add(timer);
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

async function onSaveToCase(kind: 'material' | 'contract') {
  const saver = kind === 'material' ? materialWorkbenchSave : contractWorkbenchSave;
  if (saver.busy.value) return;
  error.value = '';
  notice.value = '';

  let title = '';
  const lines: string[] = [];

  if (kind === 'material') {
    const res = reviewResult.value;
    if (!res) return;
    if (isAiReviewResult(res)) {
      title = `AI材料审阅分析报告 (${res.source_count}份材料)`;
      lines.push(`【${title}】`);
      lines.push(`【材料来源】${mode.value === 'paste' ? '粘贴文本' : '上传附件'}`);
      lines.push(`【审阅方式】${res.model} (${res.provider_id})`);
      if (focusText.value.trim()) {
        lines.push(`【关注点】${focusText.value.trim()}`);
      }
      lines.push('【免责提示】本报告由AI/规则工具生成，供案件线索梳理与分析参考，不构成已确认事实，不会自动作为事实发送。');
      lines.push('');
      lines.push(formatMaterialAnalysisAsText(res));
    } else {
      title = `材料证据梳理目录 (${res.source_count}份材料)`;
      lines.push(`【${title}】`);
      lines.push(`【材料来源】${mode.value === 'paste' ? '粘贴文本' : '上传附件'}`);
      const methodText = reviewMethod.value === 'ai' ? displayModelLabel.value : '快速规则提取';
      lines.push(`【审阅方式】${methodText}`);
      if (focusText.value.trim()) {
        lines.push(`【关注点】${focusText.value.trim()}`);
      }
      lines.push('【免责提示】本报告由AI/规则工具生成，供案件线索梳理与分析参考，不构成已确认事实，不会自动作为事实发送。');
      lines.push('');
      if (res.evidence_outline) {
        lines.push(formatEvidenceOutlineAsText(res.evidence_outline, res.sources));
      }
    }
  } else {
    const res = contractReviewResult.value;
    if (!res) return;
    if (isAiContractResult(res)) {
      title = 'AI合同风险审查意见';
      lines.push(`【${title}】`);
      lines.push(`【材料来源】${mode.value === 'paste' ? '粘贴文本' : '上传附件'}`);
      lines.push(`【审阅方式】${res.model} (${res.provider_id})`);
      if (focusText.value.trim()) {
        lines.push(`【关注点】${focusText.value.trim()}`);
      }
      lines.push('【免责提示】本审查意见由AI/规则工具生成，供合同条款风险排查参考，不构成法定司法裁判或完整法律意见书，不会自动作为事实发送。');
      lines.push('');
      lines.push(formatContractAnalysisAsText(res));
    } else {
      title = '合同条款审查意见';
      lines.push(`【${title}】`);
      lines.push(`【材料来源】${mode.value === 'paste' ? '粘贴文本' : '上传附件'}`);
      const methodText = reviewMethod.value === 'ai' ? displayModelLabel.value : '快速规则提取';
      lines.push(`【审阅方式】${methodText}`);
      if (focusText.value.trim()) {
        lines.push(`【关注点】${focusText.value.trim()}`);
      }
      lines.push('【免责提示】本审查意见由AI/规则工具生成，供合同条款风险排查参考，不构成法定司法裁判或完整法律意见书，不会自动作为事实发送。');
      lines.push('');
      lines.push(formatContractReviewAsText(res));
    }
  }

  const body = lines.join('\n');
  const fingerprint = kind === 'material' ? materialFingerprint.value : contractFingerprint.value;

  const res = await saver.saveWorkbenchVersion({
    title,
    body,
    fingerprint: fingerprint ?? undefined,
  });

  if (res.ok) {
    notice.value = saver.notice.value;
  } else if (res.error) {
    error.value = res.error;
  }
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
  getRawSources,
  hasExistingContent,
  applyReusedMaterial,
  reviewMethod,
  focusText,
  pastedText,
  reviewResult,
  contractReviewResult,
  isReviewImported,
  error,
  notice,
  canSubmit,
  startReview,
  startContractReview,
  PROVIDER_INVALID_OUTPUT_MESSAGE,
  workbenchSave,
  materialWorkbenchSave,
  contractWorkbenchSave,
  isMaterialSavedClean,
  isContractSavedClean,
  isSavedClean,
  materialFingerprint,
  contractFingerprint,
  onSaveToCase,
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

      <!-- Review Method Selector: AI深度审阅 (默认) vs 快速规则提取 -->
      <div class="review-method-bar" role="radiogroup" aria-label="审阅方式选择">
        <span class="method-bar-label">审阅方式：</span>
        <button
          type="button"
          role="radio"
          class="method-btn"
          :class="{ 'is-active': reviewMethod === 'ai' }"
          :aria-checked="reviewMethod === 'ai'"
          :disabled="reviewBusy || contractReviewBusy"
          @click="reviewMethod = 'ai'"
        >
          <FileSearch :size="13" class="method-btn-icon" aria-hidden="true" />
          <span>AI深度审阅</span>
        </button>
        <button
          type="button"
          role="radio"
          class="method-btn"
          :class="{ 'is-active': reviewMethod === 'rule' }"
          :aria-checked="reviewMethod === 'rule'"
          :disabled="reviewBusy || contractReviewBusy"
          @click="reviewMethod = 'rule'"
        >
          <SlidersHorizontal :size="13" class="method-btn-icon" aria-hidden="true" />
          <span>快速规则提取</span>
        </button>

        <div v-if="reviewMethod === 'ai'" class="method-model-badge">
          <span class="model-badge-label">模型：</span>
          <strong class="model-badge-name">{{ displayModelLabel }}</strong>
        </div>
      </div>

      <!-- Offline / Fake guidance hint -->
      <div v-if="!isOnlineModel && reviewMethod === 'rule'" class="mode-guide-hint" role="note">
        <AlertCircle :size="13" class="guide-icon" aria-hidden="true" />
        <span>当前未配置在线AI模型或处于离线测试模式，已初始切换为「快速规则提取」。如需AI深度审阅，请在上方选择在线模型。</span>
      </div>
      <div v-if="!isOnlineModel && reviewMethod === 'ai'" class="mode-guide-warning" role="alert">
        <AlertCircle :size="13" class="guide-icon" aria-hidden="true" />
        <span>当前模型不支持AI深度审阅。请在上方切换为在线模型（DeepSeek / 通义千问 / 自有API），或手动切换为「快速规则提取」。</span>
      </div>

      <!-- Mode 1: Paste Text -->
      <section v-if="mode === 'paste'" class="paste-section" aria-label="直接粘贴材料文本">
        <div class="form-field">
          <div class="field-header-row">
            <label for="material-paste-input" class="field-label">材料全文内容</label>
            <div class="field-header-actions">
              <ReuseMaterialButton
                :identity="identity"
                :user-id="userId"
                :session-id="sessionId"
                :generation="generation"
                :has-existing-content="hasExistingContent"
                :busy="reviewBusy || contractReviewBusy || uploadBusy"
                @reuse="applyReusedMaterial"
              />
              <span class="char-count" :class="{ 'is-limit': pastedText.length > 12000 }">
                {{ pastedText.length }} / 12,000 字
              </span>
            </div>
          </div>
          <textarea
            id="material-paste-input"
            v-model="pastedText"
            rows="8"
            class="base-textarea paste-textarea"
            maxlength="12000"
            placeholder="在此粘贴合同条款、转账凭证附言、聊天记录或通知函件全文（最多 12,000 字）…"
            :disabled="reviewBusy || contractReviewBusy"
          ></textarea>
          <PiiMaskActions
            v-model="pastedText"
            :scope="[props.generation, props.identity, props.userId, props.sessionId, reviewMethod]"
            :disabled="reviewBusy || contractReviewBusy"
          />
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
          <ReuseMaterialButton
            :identity="identity"
            :user-id="userId"
            :session-id="sessionId"
            :generation="generation"
            :has-existing-content="hasExistingContent"
            :busy="reviewBusy || contractReviewBusy || uploadBusy"
            @reuse="applyReusedMaterial"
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

          <div
            v-for="attachment in materialAttachments"
            :key="attachment.id"
            class="material-attachment-item"
          >
            <div
              v-if="pollingErrors[attachment.id]"
              class="polling-error-banner"
              role="alert"
            >
              <AlertCircle :size="14" aria-hidden="true" />
              <span class="polling-error-text">{{ pollingErrors[attachment.id] }}</span>
              <button
                type="button"
                class="live-button live-button-sm polling-refresh-btn"
                :disabled="reviewBusy || contractReviewBusy || uploadBusy"
                @click="onRefreshAttachment(attachment.id)"
              >
                手动刷新状态
              </button>
            </div>
            <AttachmentReviewComponent
              :attachment="attachment"
              :busy="reviewBusy || contractReviewBusy || uploadBusy"
              :draft-text="attachmentDraftTexts[attachment.id] ?? null"
              :preview-file="attachmentPreviewFiles[attachment.id] ?? null"
              @update:draft-text="updateAttachmentDraftText"
              @confirm="onConfirmAttachment"
              @remove="onRemoveAttachment"
              @refresh="onRefreshAttachment"
            />
          </div>
        </div>
      </section>

      <!-- Optional Focus Area (Max 500 characters) -->
      <div class="form-field focus-field">
        <div class="field-header-row">
          <label for="material-focus-input" class="field-label">关注点（可选，最多500字）</label>
          <span class="char-count" :class="{ 'is-limit': focusText.length > 500 }">
            {{ focusText.length }} / 500 字
          </span>
        </div>
        <textarea
          id="material-focus-input"
          v-model="focusText"
          rows="2"
          class="base-textarea focus-textarea"
          maxlength="500"
          placeholder="（可选）输入您特别关注的问题或审查侧重点，例如：是否包含押金退还违约责任、争议解决条款是否有效等…"
          :disabled="reviewBusy || contractReviewBusy"
        ></textarea>
      </div>

      <!-- Actions Row -->
      <div class="material-actions-bar">
        <div v-if="reviewMethod === 'rule'" class="contract-type-picker">
          <label for="material-contract-type" class="contract-type-label">合同类型：</label>
          <select
            id="material-contract-type"
            v-model="contractType"
            class="contract-type-select"
            :disabled="reviewBusy || contractReviewBusy"
          >
            <option v-for="opt in CONTRACT_TYPE_OPTIONS" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </option>
          </select>
        </div>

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

      <!-- Review Results Display 1: Material Review -->
      <template v-if="reviewResult">
        <!-- AI Review Result Component -->
        <MaterialAnalysisResult
          v-if="isAiReviewResult(reviewResult)"
          type="material"
          :material-result="reviewResult"
          :has-active-case="hasActiveCase"
          :is-imported="isReviewImported"
          :is-import-busy="isImportBusy"
          :save-busy="materialWorkbenchSave.busy.value"
          :is-saved="isMaterialSavedClean"
          @open-import="openImportModal"
          @download-txt="onDownloadOutline"
          @copy-suggestion="onCopySuggestion"
          @save-to-case="onSaveToCase('material')"
        />

        <!-- Rule Review Result (Legacy/Rule fallback) -->
        <section v-else class="review-results-section" role="region" aria-label="审阅结果与证据目录">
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
                class="live-button live-button-sm save-to-case-btn"
                :disabled="materialWorkbenchSave.busy.value || isMaterialSavedClean"
                @click="onSaveToCase('material')"
              >
                <Check v-if="isMaterialSavedClean" :size="13" aria-hidden="true" />
                <FolderPlus v-else :size="13" aria-hidden="true" />
                <span>{{ materialWorkbenchSave.busy.value ? '保存中…' : (isMaterialSavedClean ? '已保存到本咨询' : '保存到本咨询') }}</span>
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
                    <th scope="col" class="col-num-head">序号</th>
                    <th scope="col" class="col-name-head">证据名称</th>
                    <th scope="col">拟证明事项（线索提示）</th>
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
      </template>

      <!-- Review Results Display 2: Contract Risk Review -->
      <template v-if="contractReviewResult">
        <!-- AI Contract Result Component -->
        <MaterialAnalysisResult
          v-if="isAiContractResult(contractReviewResult)"
          type="contract"
          :contract-result="contractReviewResult"
          :save-busy="contractWorkbenchSave.busy.value"
          :is-saved="isContractSavedClean"
          @download-txt="onDownloadContractReview"
          @copy-suggestion="onCopySuggestion"
          @save-to-case="onSaveToCase('contract')"
        />

        <!-- Rule Contract Result (Legacy/Rule fallback) -->
        <section v-else class="contract-review-results-section" role="region" aria-label="合同风险审查结果">
          <div class="results-header-bar">
            <div class="contract-results-title-group">
              <h3 class="results-title">
                合同风险审查（共 {{ contractReviewResult.sources.reduce((acc: number, s: ContractReviewSource) => acc + (s.findings?.length || 0), 0) }} 处风险/疑问）
              </h3>
              <span v-if="contractReviewResult.contract_type_label" class="contract-type-badge">
                {{ contractReviewResult.contract_type_label }}
              </span>
            </div>
            <button
              type="button"
              class="live-button live-button-sm save-to-case-btn"
              :disabled="contractWorkbenchSave.busy.value || isContractSavedClean"
              @click="onSaveToCase('contract')"
            >
              <Check v-if="isContractSavedClean" :size="13" aria-hidden="true" />
              <FolderPlus v-else :size="13" aria-hidden="true" />
              <span>{{ contractWorkbenchSave.busy.value ? '保存中…' : (isContractSavedClean ? '已保存到本咨询' : '保存到本咨询') }}</span>
            </button>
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

                  <!-- Contract Check 2.0: Suggested Replacement Clause -->
                  <div v-if="f.suggested_replacement" class="finding-replacement-box">
                    <div class="suggestion-header">
                      <span class="replacement-label">建议替换条款（可直接复制写入合同）：</span>
                      <button
                        type="button"
                        class="live-button live-button-xs copy-replacement-btn"
                        @click="onCopySuggestion(f.suggested_replacement, `rep-${src.source_id}-${fIdx}`)"
                      >
                        <component :is="copiedSuggestionIndex === `rep-${src.source_id}-${fIdx}` ? Check : Copy" :size="12" aria-hidden="true" />
                        <span>{{ copiedSuggestionIndex === `rep-${src.source_id}-${fIdx}` ? '已复制条款' : '复制替换条款' }}</span>
                      </button>
                    </div>
                    <p class="replacement-content">{{ f.suggested_replacement }}</p>
                    <p v-if="f.citation" class="finding-citation-tag">参考依据：{{ f.citation }}</p>
                  </div>
                  <p v-else-if="f.citation" class="finding-citation-tag">参考依据：{{ f.citation }}</p>
                </div>
              </div>
            </div>
          </div>

          <!-- Contract Check 2.0: Missing Mandatory Clauses -->
          <div
            v-if="contractReviewResult.missing_clauses && contractReviewResult.missing_clauses.length > 0"
            class="missing-clauses-section"
            role="region"
            aria-label="缺失关键保护条款提示"
          >
            <h4 class="missing-clauses-title">
              疑似缺失的关键保护条款（{{ contractReviewResult.missing_clauses.length }} 项）
            </h4>
            <div class="missing-clauses-list">
              <article
                v-for="(mc, mIdx) in contractReviewResult.missing_clauses"
                :key="mc.id || mIdx"
                class="missing-clause-card"
              >
                <div class="missing-clause-head">
                  <strong class="missing-clause-name">{{ mc.title }}</strong>
                  <span class="missing-clause-importance">{{ mc.importance }}</span>
                </div>
                <p v-if="mc.reason" class="missing-clause-reason">{{ mc.reason }}</p>
                <div v-if="mc.suggested_clause" class="missing-clause-suggest">
                  <div class="suggestion-header">
                    <span class="replacement-label">建议补充条款：</span>
                    <button
                      type="button"
                      class="live-button live-button-xs copy-missing-clause-btn"
                      @click="onCopySuggestion(mc.suggested_clause, `mc-${mc.id || mIdx}`)"
                    >
                      <component :is="copiedSuggestionIndex === `mc-${mc.id || mIdx}` ? Check : Copy" :size="12" aria-hidden="true" />
                      <span>{{ copiedSuggestionIndex === `mc-${mc.id || mIdx}` ? '已复制条款' : '复制补充条款' }}</span>
                    </button>
                  </div>
                  <p class="replacement-content">{{ mc.suggested_clause }}</p>
                </div>
                <p v-if="mc.citation" class="finding-citation-tag">参考依据：{{ mc.citation }}</p>
              </article>
            </div>
          </div>
        </section>
      </template>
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
  overflow-wrap: break-word;
  word-break: break-word;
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
  padding: 9px 12px;
  background-color: var(--color-surface-sunken);
  border: none;
  border-left: 2px solid var(--ink-500);
  border-radius: var(--radius-xs);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.disclaimer-icon {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
  margin-top: 2px;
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
  padding: 44px 24px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.auth-card-icon {
  color: var(--color-text-tertiary);
  margin-bottom: 12px;
}

.auth-card-title {
  margin: 0 0 8px 0;
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--color-text);
}

.auth-card-desc {
  margin: 0 0 20px 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  max-width: 380px;
  line-height: var(--leading-normal);
}

.mode-tabs-bar {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--color-divider);
  padding-bottom: 8px;
}

.mode-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background-color: transparent;
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--color-text-tertiary);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.mode-tab-btn:hover:not(:disabled) {
  color: var(--color-text);
  background-color: var(--color-surface-hover);
}

.mode-tab-btn.is-active {
  background-color: var(--color-surface-sunken);
  color: var(--ink-950);
  font-weight: 600;
}

.mode-tab-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.review-method-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 0;
  background-color: transparent;
  border: none;
}

.method-bar-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--color-text-secondary);
}

.method-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  font-size: 12px;
  font-weight: 500;
  border: 1px solid var(--color-border);
  background-color: var(--color-surface);
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.method-btn:hover:not(:disabled) {
  border-color: var(--color-border-strong);
  color: var(--color-text);
  background-color: var(--color-surface-hover);
}

.method-btn.is-active {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: 500;
}

.method-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.method-btn-icon {
  flex-shrink: 0;
}

.method-model-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
  font-size: 12px;
  color: var(--color-text-tertiary);
  padding: 2px 8px;
  background-color: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-xs);
}

.model-badge-label {
  color: var(--color-text-tertiary);
}

.model-badge-name {
  color: var(--color-text);
  font-weight: 500;
}

.mode-guide-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--color-text-tertiary);
  padding: 6px 10px;
  background-color: var(--color-surface-sunken);
  border-radius: var(--radius-xs);
}

.mode-guide-warning {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--color-status-need);
  background-color: var(--color-status-need-soft);
  border: 1px solid var(--color-status-need-border);
  padding: 6px 10px;
  border-radius: var(--radius-xs);
}

.guide-icon {
  flex-shrink: 0;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.field-label {
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
}

.char-count {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.char-count.is-limit {
  color: var(--color-danger);
  font-weight: 600;
}

.base-textarea {
  width: 100%;
  padding: 10px 12px;
  font-size: var(--text-sm, 13px);
  line-height: var(--leading-normal, 1.5);
  color: var(--color-text);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
  box-sizing: border-box;
  font-family: inherit;
  resize: vertical;
}

.base-textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.base-textarea:disabled {
  background-color: var(--color-surface-sunken);
  opacity: 0.6;
  cursor: not-allowed;
}

.upload-controls-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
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
  gap: 12px;
}

.material-attachment-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.polling-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 12px;
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  color: var(--color-warning-text);
}

.polling-error-text {
  flex: 1 1 auto;
  min-width: 0;
}

.polling-refresh-btn {
  flex-shrink: 0;
}

.confirm-notice-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--color-warning-strong);
}

.material-actions-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 4px;
}

.submit-review-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.submit-contract-review-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background-color: var(--color-surface);
  color: var(--color-text);
  border: 1px solid var(--color-border-strong);
}

.submit-contract-review-btn:hover:not(:disabled) {
  background-color: var(--color-surface-hover);
  border-color: var(--ink-600);
}

.submit-contract-review-btn:disabled {
  background-color: var(--color-surface-sunken);
  border-color: var(--color-border);
  color: var(--color-text-disabled);
  cursor: not-allowed;
}

.reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
  color: var(--color-text-secondary);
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
  background-color: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  color: var(--color-danger-text);
}

.notice-banner {
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
}

.review-results-section,
.contract-review-results-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 8px;
  border-top: 1px solid var(--color-border);
}

.results-header-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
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

.import-to-case-btn,
.download-outline-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.evidence-outline-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  padding: 14px;
}

.outline-card-title {
  margin: 0 0 10px 0;
  font-size: var(--text-sm, 13px);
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
  font-size: var(--text-sm, 13px);
  text-align: left;
}

.outline-table th,
.outline-table td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--color-border);
}

.outline-table th {
  background-color: var(--color-surface-sunken);
  font-weight: 600;
  color: var(--color-text-secondary);
}

.col-num {
  text-align: center;
  color: var(--color-text-tertiary);
  font-weight: 500;
}

.col-name {
  font-weight: 600;
  color: var(--color-text);
}

.col-desc {
  color: var(--color-text-secondary);
  line-height: var(--leading-normal, 1.5);
}

.sources-details-list,
.contract-sources-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.source-detail-card,
.contract-source-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  padding: 14px;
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
  flex-wrap: wrap;
}

.source-origin-badge {
  font-size: var(--text-xs, 11px);
  font-weight: 600;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-sunken);
  padding: 2px 6px;
  border-radius: 4px;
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
  background: none;
  border: none;
  cursor: pointer;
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
  padding: 3px 8px;
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  line-height: var(--leading-normal, 1.4);
}

.hit-date {
  background-color: var(--color-success-soft);
  color: var(--color-success-text);
  border: 1px solid var(--color-success-border);
}

.hit-amount {
  background-color: var(--color-warning-soft);
  color: var(--color-warning-text);
  border: 1px solid var(--color-warning-border);
}

.hit-clause {
  background-color: var(--color-info-soft);
  color: var(--color-info-text);
  border: 1px solid var(--color-info-border);
}

.hit-kind-label {
  font-weight: 600;
}

.hit-excerpt {
  font-style: italic;
}

.hit-para {
  opacity: 0.75;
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
  color: var(--color-warning-text);
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: 4px;
  padding: 6px 8px;
}

.check-icon {
  color: var(--color-warning);
  flex-shrink: 0;
  margin-top: 1px;
}

.check-body {
  line-height: 1.45;
}

.check-para {
  opacity: 0.8;
}

.paragraphs-drawer {
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 280px;
  overflow-y: auto;
}

.paragraph-row {
  display: flex;
  gap: 8px;
  font-size: var(--text-xs, 12px);
  line-height: var(--leading-normal, 1.5);
}

.p-index {
  color: var(--color-text-tertiary);
  font-weight: 600;
  flex-shrink: 0;
  width: 44px;
}

.p-text {
  margin: 0;
  color: var(--color-text);
  flex: 1;
}

.contract-rule-disclaimer-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--color-warning-strong);
  line-height: var(--leading-normal, 1.5);
}

.findings-count-pill {
  font-size: var(--text-xs, 11px);
  color: var(--color-text-secondary);
  background-color: var(--color-surface-sunken);
  padding: 2px 6px;
  border-radius: 9999px;
}

.no-findings-hint {
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  font-style: italic;
  padding: 8px 0;
}

.findings-cards-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.finding-item-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
}

.finding-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.finding-tag {
  font-size: var(--text-xs, 11px);
  font-weight: 600;
  color: var(--color-info-text);
  background-color: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  padding: 2px 6px;
  border-radius: 4px;
}

.finding-para {
  font-size: var(--text-xs, 11px);
  color: var(--color-text-secondary);
}

.finding-quote-box,
.finding-issue-box,
.finding-questions-box,
.finding-suggestion-box {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: var(--text-xs, 12px);
}

.quote-label,
.issue-label,
.questions-label,
.suggestion-label {
  font-weight: 600;
  color: var(--color-text-secondary);
}

.quote-content {
  margin: 0;
  padding: 6px 10px;
  background-color: var(--color-surface);
  border-left: 2px solid var(--color-border-strong);
  color: var(--color-text);
  font-style: italic;
  line-height: var(--leading-normal, 1.45);
}

.issue-content {
  margin: 0;
  color: var(--color-danger-text);
  font-weight: 500;
  line-height: var(--leading-normal, 1.45);
}

.suggestion-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.suggestion-content {
  margin: 0;
  color: var(--color-success-text);
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  border-radius: 4px;
  padding: 6px 8px;
  line-height: var(--leading-normal, 1.45);
}

.copy-suggestion-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.live-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}

.field-header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.col-num-head {
  width: 50px;
}

.col-name-head {
  width: 140px;
}

.contract-type-picker {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.contract-type-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  white-space: nowrap;
}

.contract-type-select {
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-xs);
  font-family: inherit;
}

.contract-type-select:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.contract-type-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  color: var(--color-primary);
  font-size: 11px;
  font-weight: var(--weight-semibold);
}

.finding-replacement-box {
  margin-top: 8px;
  padding: 10px 12px;
  background: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.replacement-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-success-text);
}

.replacement-content {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text);
  line-height: 1.6;
  white-space: pre-wrap;
}

.finding-citation-tag {
  margin: 6px 0 0;
  font-size: 11px;
  color: var(--color-text-tertiary);
  font-family: var(--font-serif);
}

.missing-clauses-section {
  margin-top: 16px;
  padding: 14px 16px;
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-md);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.missing-clauses-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-warning-strong);
}

.missing-clauses-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.missing-clause-card {
  padding: 12px 14px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.missing-clause-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.missing-clause-name {
  font-size: var(--text-sm);
  color: var(--color-text-strong);
}

.missing-clause-importance {
  padding: 2px 7px;
  border-radius: var(--radius-xs);
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  color: var(--color-warning-text);
  font-size: 11px;
  font-weight: var(--weight-semibold);
}

.missing-clause-reason {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.55;
}

.missing-clause-suggest {
  padding: 8px 10px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-xs);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

@media (max-width: 480px) {
  .results-header-bar {
    flex-direction: column;
    align-items: flex-start;
  }
  .results-actions-group {
    width: 100%;
  }
  .import-to-case-btn,
  .download-outline-btn {
    flex: 1;
    justify-content: center;
  }
  .material-actions-bar {
    flex-direction: column;
    align-items: stretch;
  }
  .contract-type-picker {
    width: 100%;
    justify-content: space-between;
  }
  .contract-type-select {
    flex: 1;
  }
  .reset-btn {
    margin-left: 0;
    justify-content: center;
  }
}
</style>
