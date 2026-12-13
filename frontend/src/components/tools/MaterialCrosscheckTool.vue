<script setup lang="ts">
import PiiMaskActions from '@/components/PiiMaskActions.vue';
import { activeToolSessionId } from '@/api/tool-case';
import { labelAiText } from '@/utils/aiLabeling';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  crosscheckMaterials,
  formatCrosscheckAsText,
  countParagraphs,
  ISSUE_KIND_LABELS,
  type CrosscheckRequest,
  type CrosscheckResponse,
  type CrosscheckIssueKind,
} from '@/api/crosscheck';
import {
  generateSafeDownloadFilename,
  downloadTextFile,
  copyTextToClipboard,
} from '@/api/tools';
import { getSession } from '@/api/http.js';
import { DOCUMENT_EXPORT_REVIEW_NOTICE } from '@/composables/useDocumentExportReview';
import type { AttachmentReview } from '@/api/account-types';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
import Modal from '@/live/Modal.vue';
import ReuseMaterialButton from './ReuseMaterialButton.vue';
import {
  sharedMaterialStore,
  type SharedMaterialSnapshot,
  type SharedMaterialSource,
} from '@/utils/shared-material';
import {
  FileStack,
  AlertCircle,
  CheckCircle2,
  Download,
  Copy,
  RotateCcw,
  Loader2,
  Plus,
  Trash2,
  FileCheck,
  FileText,
  ArrowLeft,
  Info,
  Check,
  FolderPlus,
} from 'lucide-vue-next';
import { createToolWorkbenchSave } from '@/composables/useToolWorkbenchSave';
import { formatToolError as sharedFormatToolError } from '@/utils/toolHelpers';

interface CardInput {
  id: string;
  name: string;
  text: string;
}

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
    hideBackButton?: boolean;
  }>(),
  {
    userId: null,
    sessionId: null,
    activeModelLabel: '平台默认 (DeepSeek)',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: null,
    activeProvider: null,
    hideBackButton: false,
  }
);

const emit = defineEmits<{
  'dirty-change': [isDirty: boolean];
  'login-request': [];
  'quota-update': [quota: Quota];
  'quota-refresh': [];
  'back-to-skills': [];
}>();

type InputMode = 'cards' | 'attachments';
const mode = ref<InputMode>('cards');

const cards = ref<CardInput[]>([
  { id: 'card-1', name: '材料1', text: '' },
  { id: 'card-2', name: '材料2', text: '' },
]);

const focusText = ref('');
const busy = ref(false);
const error = ref('');
const notice = ref('');
const result = ref<CrosscheckResponse | null>(null);
const clearModalOpen = ref(false);
const copySuccessNotice = ref(false);
const copiedSuggestionKey = ref<string | null>(null);

// Session attachment state
const sessionAttachments = ref<AttachmentReview[]>([]);
const loadingAttachments = ref(false);
const selectedAttachmentIds = ref<string[]>([]);
const workbenchSave = createToolWorkbenchSave({
  identity: () => props.identity,
  userId: () => props.userId,
  sessionId: () => props.sessionId,
  generation: () => props.generation,
});

function formatToolError(err: unknown, fallbackMessage: string): string {
  return sharedFormatToolError(err, fallbackMessage);
}

let activeAbortController: AbortController | null = null;
let crosscheckGen = 0;
let sourceGen = 0;
let attachmentLoadGen = 0;
let applyEpoch = 0;
let copySeq = 0;
let isUnmounted = false;
let copyReportTimer: ReturnType<typeof setTimeout> | null = null;
let copySuggestionTimer: ReturnType<typeof setTimeout> | null = null;

const isAuthenticated = computed(() => {
  return props.identity === 'account' || props.identity === 'local';
});

const isFakeModel = computed(() => {
  return props.selectedProviderId === 'fake';
});

const displayModelLabel = computed(() => {
  if (props.isCustomModel && props.customModelSnapshot) {
    return `自有API (${props.customModelSnapshot.model})`;
  }
  if (isFakeModel.value) {
    return '离线测试 (fake - 不支持AI交叉核对)';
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
  return props.activeModelLabel || '在线模型';
});

function getReportModelLabel(res: CrosscheckResponse | null | undefined): string {
  if (!res) return displayModelLabel.value;
  if (res.model) {
    const trimmedModel = res.model.trim();
    const trimmedProvider = res.provider_id ? res.provider_id.trim() : '';
    if (trimmedProvider && !trimmedModel.includes(`(${trimmedProvider})`)) {
      return `${trimmedModel} (${trimmedProvider})`;
    }
    return trimmedModel;
  }
  return displayModelLabel.value;
}

const confirmedCaseAttachments = computed(() => {
  return sessionAttachments.value.filter(
    (a) => a.status === 'confirmed' || a.status === 'bound'
  );
});

const totalChars = computed(() => {
  return cards.value.reduce((acc, c) => acc + c.text.length, 0);
});

const totalParas = computed(() => {
  return cards.value.reduce((acc, c) => acc + countParagraphs(c.text), 0);
});

const currentFingerprint = computed(() => {
  return JSON.stringify({
    mode: mode.value,
    cards: cards.value.map((c) => ({ name: c.name, text: c.text })),
    selectedAttachmentIds: selectedAttachmentIds.value,
    focus: focusText.value,
    result: result.value
      ? {
          analysis_mode: result.value.analysis_mode,
          source_count: result.value.source_count,
          summary: result.value.summary,
          issues: result.value.issues,
          next_steps: result.value.next_steps,
          partial: result.value.partial,
          omitted_count: result.value.omitted_count,
          notice: result.value.notice,
          provider_id: result.value.provider_id,
          model: result.value.model,
        }
      : null,
  });
});

const isSavedClean = computed(() => {
  return workbenchSave.isSavedAndClean(currentFingerprint.value);
});

const isDirty = computed(() => {
  const hasText = cards.value.some((c) => c.text.trim().length > 0);
  const hasCustomName = cards.value.some(
    (c, idx) => c.name.trim() !== `材料${idx + 1}` && c.name.trim().length > 0
  );
  const hasAttachments = selectedAttachmentIds.value.length > 0;
  const hasFocus = focusText.value.trim().length > 0;
  const hasResult = result.value !== null;

  const hasContent = hasText || hasCustomName || hasAttachments || hasFocus || hasResult;
  if (!hasContent) return false;
  if (workbenchSave.isSavedAndClean(currentFingerprint.value)) {
    return false;
  }
  return true;
});

const canSubmit = computed(() => {
  if (busy.value) return false;
  if (isFakeModel.value) return false;
  if (focusText.value.trim().length > 500) return false;

  if (mode.value === 'cards') {
    if (cards.value.length < 2 || cards.value.length > 3) return false;
    for (const c of cards.value) {
      if (!c.name.trim() || c.name.trim().length > 120) return false;
      if (!c.text.trim()) return false;
    }
    return totalChars.value > 0 && totalChars.value <= 12000 && totalParas.value <= 500;
  } else {
    return selectedAttachmentIds.value.length >= 2 && selectedAttachmentIds.value.length <= 3;
  }
});

function clearCopyTimers() {
  copySeq++;
  if (copyReportTimer) {
    clearTimeout(copyReportTimer);
    copyReportTimer = null;
  }
  if (copySuggestionTimer) {
    clearTimeout(copySuggestionTimer);
    copySuggestionTimer = null;
  }
  copySuccessNotice.value = false;
  copiedSuggestionKey.value = null;
}

function addCard() {
  if (cards.value.length >= 3) return;
  const nextNum = cards.value.length + 1;
  cards.value.push({
    id: `card-${Date.now()}`,
    name: `材料${nextNum}`,
    text: '',
  });
  invalidateCurrentResult();
}

function removeCard(index: number) {
  if (cards.value.length <= 2) return;
  cards.value.splice(index, 1);
  invalidateCurrentResult();
}

function toggleAttachmentSelection(id: string) {
  const idx = selectedAttachmentIds.value.indexOf(id);
  if (idx !== -1) {
    selectedAttachmentIds.value.splice(idx, 1);
  } else {
    if (selectedAttachmentIds.value.length < 3) {
      selectedAttachmentIds.value.push(id);
    }
  }
  invalidateCurrentResult();
}

async function loadSessionAttachments() {
  const thisGen = ++attachmentLoadGen;
  const targetSid = props.sessionId;
  const targetIdentity = props.identity;
  const targetUserId = props.userId;
  const targetCompGen = props.generation;

  if (!targetSid || !isAuthenticated.value) {
    sessionAttachments.value = [];
    selectedAttachmentIds.value = [];
    loadingAttachments.value = false;
    return;
  }

  loadingAttachments.value = true;
  try {
    const detail = await getSession(targetSid);
    if (
      isUnmounted ||
      thisGen !== attachmentLoadGen ||
      props.sessionId !== targetSid ||
      props.identity !== targetIdentity ||
      props.userId !== targetUserId ||
      props.generation !== targetCompGen
    ) {
      return;
    }
    const atts: AttachmentReview[] = [];
    if (Array.isArray(detail?.turns)) {
      for (const t of detail.turns) {
        if (Array.isArray(t.response?.attachments)) {
          for (const a of t.response.attachments) {
            if (!atts.some((existing) => existing.id === a.id)) {
              atts.push({
                id: a.id,
                status: (a.status as any) || 'bound',
                original_name: a.original_name,
                media_type: a.media_type,
                size_bytes: a.size_bytes,
                page_count: a.page_count,
                extraction_method: a.extraction_method,
                blocks: [],
                warnings: a.warnings || [],
                confirmed_text: a.confirmed_text,
                error_code: null,
              });
            }
          }
        }
      }
    }
    sessionAttachments.value = atts;
  } catch {
    if (
      !isUnmounted &&
      thisGen === attachmentLoadGen &&
      props.sessionId === targetSid &&
      props.identity === targetIdentity &&
      props.userId === targetUserId &&
      props.generation === targetCompGen
    ) {
      sessionAttachments.value = [];
    }
  } finally {
    if (!isUnmounted && thisGen === attachmentLoadGen) {
      loadingAttachments.value = false;
    }
  }
}

function invalidateCurrentResult() {
  sourceGen++;
  crosscheckGen++;
  clearCopyTimers();
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  busy.value = false;
  result.value = null;
  error.value = '';
  notice.value = '';
}

function reset() {
  invalidateCurrentResult();
  cards.value = [
    { id: 'card-1', name: '材料1', text: '' },
    { id: 'card-2', name: '材料2', text: '' },
  ];
  selectedAttachmentIds.value = [];
  focusText.value = '';
  clearModalOpen.value = false;
  clearCopyTimers();
}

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
  const hasCardsText = cards.value.some((c) => Boolean(c.text && c.text.trim()));
  const hasCustomCardName = cards.value.some(
    (c, idx) => c.name.trim() !== `材料${idx + 1}` && c.name.trim().length > 0
  );
  const hasAttachments = selectedAttachmentIds.value.length > 0;
  const hasFocus = Boolean(focusText.value && focusText.value.trim());
  const hasResult = result.value !== null;

  return hasCardsText || hasCustomCardName || hasAttachments || hasFocus || hasResult;
});

async function applyReusedMaterial(snapshot: SharedMaterialSnapshot) {
  if (busy.value) return;
  if (!snapshot || !snapshot.sources || snapshot.sources.length === 0) return;
  if (snapshot.sources.length > 3) {
    error.value = '来源数量超出上限（最多3份），无法导入。';
    return;
  }

  const allHaveAttachmentId = snapshot.sources.every((s) => Boolean(s.attachmentId));
  const allHaveText = snapshot.sources.every((s) => Boolean(s.text && s.text.trim()));

  const targetSid = props.sessionId;
  const targetIdentity = props.identity;
  const targetUserId = props.userId;
  const targetCompGen = props.generation;

  // 仅在需要附件映射且尚未加载时才异步加载附件；纯文本不await网络，防止用户输入被晚到结果覆盖
  if (allHaveAttachmentId && sessionAttachments.value.length === 0 && targetSid && isAuthenticated.value) {
    const thisApplyEpoch = ++applyEpoch;
    const thisSourceGen = sourceGen;
    await loadSessionAttachments();
    if (
      isUnmounted ||
      thisApplyEpoch !== applyEpoch ||
      thisSourceGen !== sourceGen ||
      props.sessionId !== targetSid ||
      props.identity !== targetIdentity ||
      props.userId !== targetUserId ||
      props.generation !== targetCompGen
    ) {
      return;
    }
  }

  // 1. Try mapping as attachments (must have at least 2 attachments and all IDs valid)
  if (allHaveAttachmentId) {
    if (snapshot.sources.length < 2) {
      error.value = '多材料交叉核对需要至少2份材料，无法单份沿用。';
      return;
    }
    const confirmedAtts = sessionAttachments.value.filter(
      (a) => a.status === 'confirmed' || a.status === 'bound'
    );
    const confirmedMap = new Map(confirmedAtts.map((a) => [a.id, a]));
    const allValid = snapshot.sources.every((s) => confirmedMap.has(s.attachmentId!));
    if (allValid) {
      invalidateCurrentResult();
      focusText.value = '';

      mode.value = 'attachments';
      selectedAttachmentIds.value = snapshot.sources.map((s) => s.attachmentId!);
      notice.value = '已沿用当前案件确认附件。';
      error.value = '';
      return;
    }
  }

  // 2. Try mapping as text cards
  if (allHaveText) {
    let totalLen = 0;
    for (const s of snapshot.sources) {
      if (s.name) totalLen += s.name.length;
      if (s.text) totalLen += s.text.length;
    }
    if (snapshot.sources.length > 1) {
      totalLen += snapshot.sources.length * 2 + (snapshot.sources.length - 1) * 2;
    }
    if (totalLen > 12000) {
      error.value = `上次材料总字数（${totalLen}字）超过上限（12000字），无法自动填充。`;
      return;
    }

    invalidateCurrentResult();
    focusText.value = '';

    mode.value = 'cards';
    const newCards = snapshot.sources.map((s, idx) => ({
      id: `card-${idx + 1}-${Date.now()}`,
      name: s.name || `材料${idx + 1}`,
      text: s.text || '',
    }));
    while (newCards.length < 2) {
      newCards.push({
        id: `card-${newCards.length + 1}-${Date.now()}`,
        name: `材料${newCards.length + 1}`,
        text: '',
      });
    }
    cards.value = newCards;
    notice.value = '已沿用上次材料。';
    error.value = '';
    return;
  }

  // 3. 验证失败不抹旧输入
  error.value = '无法完整映射全部材料，请改用当前案件确认附件或精简后手动录入。';
}

function getRawSources(): SharedMaterialSource[] {
  if (mode.value === 'cards') {
    return cards.value
      .filter((c) => Boolean(c.text && c.text.trim()))
      .map((c) => ({ name: c.name || '材料', text: c.text }));
  } else {
    const confirmed = sessionAttachments.value.filter(
      (a) => a.status === 'confirmed' || a.status === 'bound'
    );
    const result: SharedMaterialSource[] = [];
    for (const id of selectedAttachmentIds.value) {
      const att = confirmed.find((a) => a.id === id);
      if (att) {
        result.push({
          name: att.original_name || '附件',
          attachmentId: att.id,
          text: att.confirmed_text || undefined,
        });
      }
    }
    return result;
  }
}

async function startCrosscheck() {
  if (!canSubmit.value) return;

  if (isFakeModel.value) {
    error.value = '离线测试模型（fake）不支持多材料交叉核对，请在设置中选择在线模型。';
    return;
  }

  error.value = '';
  notice.value = '';
  busy.value = true;
  clearCopyTimers();

  const controller = new AbortController();
  activeAbortController = controller;

  const thisGen = ++crosscheckGen;
  const thisSourceGen = sourceGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;
  const currentSid = props.sessionId;
  const currentProviderId = props.selectedProviderId;
  const currentCustom = props.isCustomModel;
  const currentReasoning = props.customModelSnapshot?.reasoning_enabled;
  const currentCustomSnapshot: CustomProviderRequest | null = props.customModelSnapshot
    ? {
        base_url: props.customModelSnapshot.base_url,
        model: props.customModelSnapshot.model,
        api_key: props.customModelSnapshot.api_key,
        data_processing_accepted: props.customModelSnapshot.data_processing_accepted,
        reasoning_enabled: props.customModelSnapshot.reasoning_enabled,
      }
    : null;

  const payload: CrosscheckRequest = {
    session_id: activeToolSessionId(props.identity, props.sessionId),
  };

  if (mode.value === 'cards') {
    payload.sources = cards.value.map((c) => ({
      name: c.name.trim(),
      text: c.text.trim(),
    }));
  } else {
    payload.attachment_ids = [...selectedAttachmentIds.value];
  }

  if (focusText.value.trim()) {
    payload.focus = focusText.value.trim();
  }

  if (props.isCustomModel && currentCustomSnapshot) {
    payload.custom_provider = { ...currentCustomSnapshot };
  } else if (props.selectedProviderId) {
    payload.provider_id = props.selectedProviderId;
  }

  try {
    const res = await crosscheckMaterials(payload, controller.signal);

    if (
      !isUnmounted &&
      thisGen === crosscheckGen &&
      thisSourceGen === sourceGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid &&
      props.selectedProviderId === currentProviderId &&
      props.isCustomModel === currentCustom &&
      props.customModelSnapshot?.base_url === currentCustomSnapshot?.base_url &&
      props.customModelSnapshot?.model === currentCustomSnapshot?.model &&
      props.customModelSnapshot?.api_key === currentCustomSnapshot?.api_key &&
      props.customModelSnapshot?.data_processing_accepted === currentCustomSnapshot?.data_processing_accepted &&
      props.customModelSnapshot?.reasoning_enabled === currentReasoning
    ) {
      result.value = res;
      notice.value = res.notice || '多材料交叉核对完成。';
      if (res.quota) {
        emit('quota-update', res.quota);
      }
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      !isUnmounted &&
      thisGen === crosscheckGen &&
      thisSourceGen === sourceGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid &&
      props.selectedProviderId === currentProviderId &&
      props.isCustomModel === currentCustom &&
      props.customModelSnapshot?.base_url === currentCustomSnapshot?.base_url &&
      props.customModelSnapshot?.model === currentCustomSnapshot?.model &&
      props.customModelSnapshot?.api_key === currentCustomSnapshot?.api_key &&
      props.customModelSnapshot?.data_processing_accepted === currentCustomSnapshot?.data_processing_accepted &&
      props.customModelSnapshot?.reasoning_enabled === currentReasoning
    ) {
      emit('quota-refresh');
      if (err?.code !== 'content_review_required' && err?.code !== 'content_review_unavailable') result.value = null;
      error.value = formatToolError(err, '交叉核对执行失败，请稍后重试。');
    }
  } finally {
    if (!isUnmounted && thisGen === crosscheckGen) {
      busy.value = false;
      activeAbortController = null;
    }
  }
}

async function onSaveToConsultation() {
  if (workbenchSave.busy.value || !result.value) return;
  error.value = '';
  notice.value = '';

  const title = `多材料交叉核对报告 (${result.value.source_count}份材料)`;
  const lines: string[] = [];
  lines.push('【多材料交叉核对报告】');
  lines.push(`【比对材料数】${result.value.source_count} 份`);
  lines.push(`【核对模式】${mode.value === 'cards' ? '文本卡片录入' : '案件确认材料'}`);
  lines.push(`【使用模型】${getReportModelLabel(result.value)}`);
  if (focusText.value.trim()) {
    lines.push(`【核对关注点】${focusText.value.trim()}`);
  }
  if (result.value.partial) {
    lines.push(`【部分结果提示】已自动省略 ${result.value.omitted_count} 项次要核验点，分析报告不完整。`);
  }
  lines.push('【免责提示】本报告由AI核对生成，仅供线索梳理参考，不构成已确认事实，不会自动作为事实发送。');
  lines.push('');
  lines.push(formatCrosscheckAsText(result.value));

  const body = lines.join('\n');
  const res = await workbenchSave.saveWorkbenchVersion({
    title,
    body,
    fingerprint: currentFingerprint.value,
  });

  if (res.ok) {
    notice.value = workbenchSave.notice.value;
  } else if (res.error) {
    error.value = res.error;
  }
}

function onDownloadReport() {
  if (!result.value) return;
  const filename = generateSafeDownloadFilename('materials-crosscheck');
  const content = formatCrosscheckAsText(result.value);
  downloadTextFile(filename, labelAiText(content));
  notice.value = `核对报告已下载为 ${filename}。`;
}

async function onCopyReport() {
  if (!result.value) return;
  const initialResult = result.value;
  const currentSeq = ++copySeq;
  const content = formatCrosscheckAsText(initialResult);

  if (copyReportTimer) {
    clearTimeout(copyReportTimer);
    copyReportTimer = null;
  }

  let ok = false;
  try {
    ok = await copyTextToClipboard(labelAiText(`${content}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`, content));
  } catch {
    ok = false;
  }

  if (
    isUnmounted ||
    currentSeq !== copySeq ||
    result.value !== initialResult
  ) {
    return;
  }

  if (ok) {
    copySuccessNotice.value = true;
    notice.value = '多材料交叉核对报告已复制到剪贴板。';
    error.value = '';
    copyReportTimer = setTimeout(() => {
      if (isUnmounted || currentSeq !== copySeq) return;
      copySuccessNotice.value = false;
      copyReportTimer = null;
    }, 2000);
  } else {
    copySuccessNotice.value = false;
    error.value = '复制报告失败，请手动选中文本进行复制。';
  }
}

async function onCopySuggestion(text: string, key: string) {
  if (!result.value) return;
  const initialResult = result.value;
  const currentSeq = ++copySeq;

  if (copySuggestionTimer) {
    clearTimeout(copySuggestionTimer);
    copySuggestionTimer = null;
  }

  let ok = false;
  try {
    ok = await copyTextToClipboard(labelAiText(text));
  } catch {
    ok = false;
  }

  if (
    isUnmounted ||
    currentSeq !== copySeq ||
    result.value !== initialResult
  ) {
    return;
  }

  if (ok) {
    copiedSuggestionKey.value = key;
    error.value = '';
    copySuggestionTimer = setTimeout(() => {
      if (isUnmounted || currentSeq !== copySeq) return;
      if (copiedSuggestionKey.value === key) {
        copiedSuggestionKey.value = null;
      }
      copySuggestionTimer = null;
    }, 2000);
  } else {
    copiedSuggestionKey.value = null;
    error.value = '复制核对建议失败，请手动复制。';
  }
}

function getIssueBadgeClass(kind: CrosscheckIssueKind) {
  switch (kind) {
    case 'conflict':
      return 'badge-conflict';
    case 'gap':
      return 'badge-gap';
    case 'support':
      return 'badge-support';
    default:
      return '';
  }
}

// Watchers for identity/generation/session switches
watch(
  [() => props.generation, () => props.identity, () => props.userId, () => props.sessionId],
  () => {
    reset();
    if (mode.value === 'attachments') {
      loadSessionAttachments();
    }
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
    () => props.activeModelLabel,
  ],
  () => {
    invalidateCurrentResult();
  },
  { flush: 'sync' }
);

watch(mode, (newMode) => {
  if (newMode === 'attachments') {
    loadSessionAttachments();
  }
  invalidateCurrentResult();
});

onMounted(() => {
  if (mode.value === 'attachments') {
    loadSessionAttachments();
  }
});

onBeforeUnmount(() => {
  isUnmounted = true;
  reset();
});

defineExpose({
  isDirty: () => isDirty.value,
  isSavedClean,
  currentFingerprint,
  reset,
  getRawSources,
  hasExistingContent,
  applyReusedMaterial,
  loadSessionAttachments,
  startCrosscheck,
  onCopyReport,
  onCopySuggestion,
  cards,
  focusText,
  mode,
  selectedAttachmentIds,
  sessionAttachments,
  loadingAttachments,
  result,
  busy,
  error,
  notice,
  copySuccessNotice,
  copiedSuggestionKey,
  canSubmit,
  isFakeModel,
  workbenchSave,
  onSaveToConsultation,
});
</script>

<template>
  <div class="material-crosscheck-tool" role="region" aria-label="多材料交叉核对工具">
    <!-- Header & Navigation -->
    <header class="tool-header">
      <div class="tool-top-row">
        <button
          v-if="!hideBackButton"
          type="button"
          class="live-button live-button-sm back-skills-btn"
          aria-label="返回技能中心"
          @click="emit('back-to-skills')"
        >
          <ArrowLeft :size="14" aria-hidden="true" />
          <span>返回技能中心</span>
        </button>

        <div class="model-status-pill">
          <span class="model-status-label">当前核对模型：</span>
          <span class="model-status-value" :class="{ 'is-fake': isFakeModel }">
            {{ displayModelLabel }}
          </span>
        </div>
      </div>

      <div class="tool-title-group">
        <div class="title-with-badge">
          <FileStack :size="20" class="tool-title-icon" aria-hidden="true" />
          <h2 class="tool-title">多材料交叉核对</h2>
        </div>
        <p class="tool-desc">
          对合同、协议、转账凭证、聊天记录等2至3份材料进行AI比对，梳理差异、材料缺口与相互印证线索，精确回填原文段落。
        </p>
      </div>

      <!-- Compliance Disclaimer -->
      <div class="tool-disclaimer-banner" role="note">
        <Info :size="15" class="disclaimer-icon" aria-hidden="true" />
        <div class="disclaimer-text">
          <strong>重要声明：</strong>
          核对结果仅供证据线索梳理参考，引文为材料段落原文而非PDF页码；不能认定证据真伪、当事人违法或终局法律责任。
        </div>
      </div>
    </header>

    <!-- Offline Fake Warning -->
    <div v-if="isFakeModel" class="feedback-banner error-banner" role="alert">
      <AlertCircle :size="16" aria-hidden="true" />
      <span>离线测试模型（fake）不支持多材料交叉核对。请在侧边栏「设置」中切换在线模型（如通义千问、DeepSeek或自有API）。</span>
    </div>

    <!-- Mode Selector Tabs -->
    <nav class="mode-tabs-nav" role="tablist" aria-label="输入方式">
      <button
        type="button"
        role="tab"
        class="mode-tab-btn"
        :class="{ 'is-active': mode === 'cards' }"
        :aria-selected="mode === 'cards'"
        @click="mode = 'cards'"
      >
        <FileText :size="14" aria-hidden="true" />
        <span>文本卡片录入 (2–3份)</span>
      </button>

      <button
        type="button"
        role="tab"
        class="mode-tab-btn"
        :class="{ 'is-active': mode === 'attachments' }"
        :aria-selected="mode === 'attachments'"
        @click="mode = 'attachments'"
      >
        <FileCheck :size="14" aria-hidden="true" />
        <span>选择案件已确认材料</span>
      </button>
    </nav>

    <!-- Input Section: Mode A - Text Cards -->
    <section v-if="mode === 'cards'" class="input-section cards-section" aria-label="文本卡片输入">
      <div class="cards-header-bar">
        <span class="cards-count-label">已添加 {{ cards.length }} 份材料（支持2–3份）</span>
        <ReuseMaterialButton
          :identity="identity"
          :user-id="userId"
          :session-id="sessionId"
          :generation="generation"
          :has-existing-content="hasExistingContent"
          :busy="busy || loadingAttachments"
          @reuse="applyReusedMaterial"
        />
        <div class="cards-stat-tags">
          <span class="stat-tag" :class="{ 'is-limit': totalChars > 12000 }">
            合计字数：{{ totalChars }} / 12000
          </span>
          <span class="stat-tag" :class="{ 'is-limit': totalParas > 500 }">
            非空段落：{{ totalParas }} / 500
          </span>
        </div>
      </div>

      <div class="cards-list">
        <div
          v-for="(card, idx) in cards"
          :key="card.id"
          class="material-card-item"
        >
          <div class="card-item-header">
            <div class="card-name-input-group">
              <span class="card-index-badge">#{{ idx + 1 }}</span>
              <input
                v-model="card.name"
                type="text"
                class="card-name-input"
                maxlength="120"
                placeholder="材料名称，如《租房协议》或《微信记录》"
                :aria-label="`第 ${idx + 1} 份材料名称`"
                :disabled="busy"
                @input="invalidateCurrentResult"
              />
            </div>

            <button
              v-if="cards.length > 2"
              type="button"
              class="card-remove-btn"
              :aria-label="`移除第 ${idx + 1} 份材料`"
              :disabled="busy"
              @click="removeCard(idx)"
            >
              <Trash2 :size="14" aria-hidden="true" />
              <span>删除</span>
            </button>
          </div>

          <textarea
            v-model="card.text"
            rows="5"
            class="base-textarea card-text-area"
            placeholder="粘贴或输入该材料的原始文本…"
            :aria-label="`第 ${idx + 1} 份材料正文`"
            :disabled="busy"
            @input="invalidateCurrentResult"
          ></textarea>
          <PiiMaskActions
            :model-value="card.text"
            :scope="[props.generation, props.identity, props.userId, props.sessionId]"
            :disabled="busy"
            @update:model-value="card.text = $event; invalidateCurrentResult()"
          />

          <div class="card-item-footer">
            <span class="card-stats">
              {{ card.text.length }} 字 · {{ countParagraphs(card.text) }} 段
            </span>
          </div>
        </div>
      </div>

      <div v-if="cards.length < 3" class="add-card-wrapper">
        <button
          type="button"
          class="live-button live-button-sm add-card-btn"
          :disabled="busy"
          @click="addCard"
        >
          <Plus :size="14" aria-hidden="true" />
          <span>添加第3份材料</span>
        </button>
      </div>
    </section>

    <!-- Input Section: Mode B - Select Case Attachments -->
    <section v-else class="input-section attachments-section" aria-label="案件材料选择">
      <div v-if="!sessionId || !isAuthenticated" class="empty-case-box">
        <Info :size="18" class="empty-icon" aria-hidden="true" />
        <p class="empty-title">当前暂无活动案件</p>
        <p class="empty-desc">
          选择案件材料需绑定当前咨询。您可在左侧发起咨询并上传材料，或直接切换到上方「文本卡片录入」核对。
        </p>
      </div>

      <div v-else-if="loadingAttachments" class="loading-box">
        <Loader2 :size="20" class="spinner" aria-hidden="true" />
        <span>正在读取当前案件材料…</span>
      </div>

      <div v-else-if="confirmedCaseAttachments.length < 2" class="empty-case-box">
        <Info :size="18" class="empty-icon" aria-hidden="true" />
        <p class="empty-title">当前案件中已确认材料不足（共 {{ confirmedCaseAttachments.length }} 份）</p>
        <p class="empty-desc">
          交叉核对需要至少2份已确认文字的材料。请在咨询中确认材料文字，或切换到「文本卡片录入」直接粘贴核对。
        </p>
      </div>

      <div v-else class="attachments-selector-box">
        <p class="selector-hint">
          请勾选 2 至 3 份当前案件中已确认的材料进行交叉核对（已选择 {{ selectedAttachmentIds.length }} 份）：
        </p>

        <div class="attachments-checklist">
          <label
            v-for="att in confirmedCaseAttachments"
            :key="att.id"
            class="attachment-check-card"
            :class="{ 'is-selected': selectedAttachmentIds.includes(att.id) }"
          >
            <input
              type="checkbox"
              class="attachment-checkbox"
              :checked="selectedAttachmentIds.includes(att.id)"
              :disabled="busy || (!selectedAttachmentIds.includes(att.id) && selectedAttachmentIds.length >= 3)"
              @change="toggleAttachmentSelection(att.id)"
            />
            <div class="attachment-info-col">
              <span class="attachment-filename">{{ att.original_name }}</span>
              <span v-if="att.confirmed_text" class="attachment-snippet">
                {{ att.confirmed_text.slice(0, 80) }}…
              </span>
            </div>
            <span class="attachment-status-badge">已确认</span>
          </label>
        </div>
      </div>
    </section>

    <!-- Optional Focus Area -->
    <div class="form-field focus-field">
      <div class="field-header-row">
        <label for="crosscheck-focus" class="field-label">核对关注点（可选，最多500字）</label>
        <span class="char-count" :class="{ 'is-limit': focusText.length > 500 }">
          {{ focusText.length }} / 500 字
        </span>
      </div>
      <textarea
        id="crosscheck-focus"
        v-model="focusText"
        rows="2"
        class="base-textarea focus-textarea"
        maxlength="500"
        placeholder="（可选）输入您关心的核对重点，例如：两份合同中的租金违约金约定是否一致、付款收据与合同日期是否吻合等…"
        :disabled="busy"
        @input="invalidateCurrentResult"
      ></textarea>
    </div>

    <!-- Action Bar -->
    <div class="action-buttons-bar">
      <button
        type="button"
        class="live-button live-primary submit-crosscheck-btn"
        :disabled="!canSubmit || busy"
        @click="startCrosscheck"
      >
        <Loader2 v-if="busy" :size="14" class="btn-spinner" aria-hidden="true" />
        <FileStack v-else :size="14" aria-hidden="true" />
        <span>{{ busy ? '正在深度交叉核对…' : '开始交叉核对' }}</span>
      </button>

      <button
        v-if="isDirty"
        type="button"
        class="live-button reset-btn"
        :disabled="busy"
        @click="requestClear"
      >
        <RotateCcw :size="13" aria-hidden="true" />
        <span>清空内容</span>
      </button>
    </div>

    <!-- Feedback Banners -->
    <div v-if="error" class="feedback-banner error-banner" role="alert">
      <AlertCircle :size="15" aria-hidden="true" />
      <span>{{ error }}</span>
    </div>

    <div v-if="notice" class="feedback-banner notice-banner" role="status">
      <CheckCircle2 :size="15" aria-hidden="true" />
      <span>{{ notice }}</span>
    </div>

    <!-- Results Section -->
    <section v-if="result" class="crosscheck-results-section" role="region" aria-label="交叉核对报告">
      <div class="results-header-bar">
        <div class="results-title-group">
          <h3 class="results-title">
            多材料交叉核对报告（共比对 {{ result.source_count }} 份材料）
          </h3>
          <span class="issues-count-tag">
            共发现 {{ result.issues.length }} 处核验线索
          </span>
        </div>

        <div class="results-actions">
          <button
            type="button"
            class="live-button live-button-sm save-to-case-btn"
            :disabled="workbenchSave.busy.value || isSavedClean"
            @click="onSaveToConsultation"
          >
            <Check v-if="isSavedClean" :size="13" aria-hidden="true" />
            <FolderPlus v-else :size="13" aria-hidden="true" />
            <span>{{ workbenchSave.busy.value ? '保存中…' : (isSavedClean ? '已保存到本咨询' : '保存到本咨询') }}</span>
          </button>

          <button
            type="button"
            class="live-button live-button-sm copy-btn"
            @click="onCopyReport"
          >
            <Check v-if="copySuccessNotice" :size="13" aria-hidden="true" />
            <Copy v-else :size="13" aria-hidden="true" />
            <span>{{ copySuccessNotice ? '已复制报告' : '复制完整报告' }}</span>
          </button>

          <button
            type="button"
            class="live-button live-button-sm download-btn"
            @click="onDownloadReport"
          >
            <Download :size="13" aria-hidden="true" />
            <span>下载报告 (TXT)</span>
          </button>
        </div>
      </div>

      <!-- Partial Report Warning -->
      <div v-if="result.partial" class="partial-report-banner" role="alert">
        <AlertCircle :size="16" class="partial-icon" aria-hidden="true" />
        <div class="partial-text">
          <strong>部分结果已省略：</strong>
          受文本长度或模型上下文限制，本报告已自动省略 {{ result.omitted_count }} 项次要核验点，分析报告不完整。请缩小核对范围或分批核对。
        </div>
      </div>

      <!-- Summary Card -->
      <div class="summary-card">
        <h4 class="summary-heading">综合核对概述</h4>
        <p class="summary-body">{{ result.summary }}</p>
      </div>

      <!-- Issues List -->
      <div class="issues-container">
        <div v-if="result.issues.length === 0" class="no-issues-box">
          <CheckCircle2 :size="16" class="no-issues-icon" aria-hidden="true" />
          <span>未发现明显差异或缺口；本核对仅供线索梳理，不代表材料无风险或具备法律效力。</span>
        </div>

        <div v-else class="issues-cards-list">
          <article
            v-for="(issue, iIdx) in result.issues"
            :key="iIdx"
            class="issue-card"
          >
            <div class="issue-header">
              <div class="issue-header-left">
                <span class="issue-kind-badge" :class="getIssueBadgeClass(issue.kind)">
                  {{ ISSUE_KIND_LABELS[issue.kind] || issue.kind }}
                </span>
                <h4 class="issue-title">{{ issue.title }}</h4>
              </div>
            </div>

            <!-- Explanation -->
            <p v-if="issue.explanation" class="issue-explanation">
              {{ issue.explanation }}
            </p>

            <!-- References Comparison Box -->
            <div v-if="issue.references && issue.references.length > 0" class="references-comparison-box">
              <div class="ref-box-title">各方材料段落原文引用：</div>
              <div class="references-grid">
                <div
                  v-for="(ref, rIdx) in issue.references"
                  :key="rIdx"
                  class="reference-item-card"
                >
                  <div class="ref-meta">
                    <span class="ref-source-name">《{{ ref.name }}》</span>
                    <span class="ref-para">第 {{ ref.paragraph }} 段</span>
                  </div>
                  <blockquote class="ref-quote">
                    “{{ ref.quote }}”
                  </blockquote>
                </div>
              </div>
            </div>

            <!-- Question -->
            <div v-if="issue.question" class="issue-qa-row question-row">
              <span class="qa-label">待核实疑问：</span>
              <span class="qa-text">{{ issue.question }}</span>
            </div>

            <!-- Suggestion -->
            <div v-if="issue.suggestion" class="issue-qa-row suggestion-row">
              <span class="qa-label">核对建议：</span>
              <div class="suggestion-content-col">
                <span class="qa-text">{{ issue.suggestion }}</span>
                <button
                  type="button"
                  class="copy-suggestion-link"
                  @click="onCopySuggestion(issue.suggestion, `issue-${iIdx}`)"
                >
                  <Check v-if="copiedSuggestionKey === `issue-${iIdx}`" :size="12" aria-hidden="true" />
                  <Copy v-else :size="12" aria-hidden="true" />
                  <span>{{ copiedSuggestionKey === `issue-${iIdx}` ? '已复制建议' : '复制建议' }}</span>
                </button>
              </div>
            </div>
          </article>
        </div>
      </div>

      <!-- Next Steps -->
      <div v-if="result.next_steps && result.next_steps.length > 0" class="next-steps-card">
        <h4 class="next-steps-heading">后续核对步骤与维权建议</h4>
        <ol class="next-steps-list">
          <li v-for="(step, sIdx) in result.next_steps" :key="sIdx" class="next-step-item">
            {{ step }}
          </li>
        </ol>
      </div>

      <!-- Metadata & Usage Footer -->
      <footer class="results-meta-footer">
        <span>核对模型：{{ getReportModelLabel(result) }}</span>
        <span v-if="result.usage && result.usage.total_tokens">
          Token 消耗：输入 {{ result.usage.input_tokens }} / 输出 {{ result.usage.output_tokens }} / 合计 {{ result.usage.total_tokens }}
        </span>
      </footer>
    </section>

    <!-- Clear Confirmation Modal -->
    <Modal
      v-if="clearModalOpen"
      title="清空当前交叉核对内容？"
      role="alertdialog"
      aria-describedby="clear-dialog-desc"
      @close="clearModalOpen = false"
    >
      <div id="clear-dialog-desc" class="modal-dialog-body">
        <p>清空后，当前录入的材料文本、选中的附件及核对报告将被清除。此操作无法撤销。</p>
      </div>
      <div class="modal-dialog-actions">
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
.material-crosscheck-tool {
  display: flex;
  flex-direction: column;
  gap: 18px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.tool-header {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.tool-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.back-skills-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border-color: transparent;
  background: transparent;
  color: var(--color-text-secondary);
  padding: 3px 6px;
}
.back-skills-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  border-color: transparent;
  color: var(--color-text);
}

.model-status-pill {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  display: flex;
  align-items: center;
  gap: 4px;
}

.model-status-value {
  font-weight: 500;
  color: var(--color-text);
}

.model-status-value.is-fake {
  color: var(--color-danger);
}

.tool-title-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.title-with-badge {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tool-title-icon {
  color: var(--color-primary);
}

.tool-title {
  margin: 0;
  font-size: var(--text-lg, 18px);
  font-weight: 600;
  color: var(--color-text);
}

.tool-desc {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal, 1.5);
}

.tool-disclaimer-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 14px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.disclaimer-icon {
  color: var(--color-primary);
  margin-top: 1px;
  flex-shrink: 0;
}

.mode-tabs-nav {
  display: flex;
  gap: 6px;
  background: var(--color-surface-sunken);
  padding: 3px;
  border-radius: 8px;
  border: 1px solid var(--color-border);
}

.mode-tab-btn {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 8px 14px;
  border: none;
  background: transparent;
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all 0.15s ease;
}

.mode-tab-btn.is-active {
  background: var(--color-surface);
  color: var(--color-primary);
  font-weight: 600;
  box-shadow: var(--shadow-control);
}

.input-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.cards-header-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.cards-stat-tags {
  display: flex;
  gap: 10px;
}

.stat-tag.is-limit {
  color: var(--color-danger);
  font-weight: 600;
}

.cards-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.material-card-item {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.card-item-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.card-name-input-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
}

.card-index-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: var(--radius-xs);
  background: var(--color-surface-sunken);
  color: var(--ink-800);
}

.card-name-input {
  flex: 1;
  padding: 4px 8px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text);
}

.card-remove-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border: none;
  background: transparent;
  color: var(--color-text-tertiary);
  font-size: 11px;
  cursor: pointer;
  border-radius: 4px;
}

.card-remove-btn:hover {
  color: var(--color-danger);
  background: var(--color-danger-soft);
}

.card-text-area {
  width: 100%;
  font-size: var(--text-sm, 13px);
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  resize: vertical;
  box-sizing: border-box;
}

.card-item-footer {
  display: flex;
  justify-content: flex-end;
  font-size: 11px;
  color: var(--color-text-secondary);
}

.add-card-wrapper {
  display: flex;
  justify-content: center;
  margin-top: 4px;
}

.add-card-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.empty-case-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 32px 16px;
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: 8px;
  gap: 6px;
}

.empty-icon {
  color: var(--color-text-tertiary);
  margin-bottom: 4px;
}

.empty-title {
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
  margin: 0;
}

.empty-desc {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  margin: 0;
  max-width: 480px;
}

.loading-box {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 28px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.attachments-selector-box {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.selector-hint {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.attachments-checklist {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.attachment-check-card {
  display: flex;
  align-items: center;
  gap: 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 10px 14px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.attachment-check-card:hover {
  border-color: var(--color-border-strong);
}

.attachment-check-card.is-selected {
  border-color: var(--color-primary);
  background: var(--color-surface-muted);
}

.attachment-info-col {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.attachment-filename {
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
}

.attachment-snippet {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.attachment-status-badge {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--color-success-soft);
  color: var(--color-success-text);
}

.focus-field {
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
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
}

.char-count {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.char-count.is-limit {
  color: var(--color-danger);
  font-weight: 600;
}

.focus-textarea {
  width: 100%;
  font-size: var(--text-sm, 13px);
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  resize: vertical;
  box-sizing: border-box;
}

.action-buttons-bar {
  display: flex;
  align-items: center;
  gap: 10px;
}

.submit-crosscheck-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.feedback-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
}

.error-banner {
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  color: var(--color-danger-text);
}

.notice-banner {
  background: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
}

.crosscheck-results-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
}

.results-header-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.results-title-group {
  display: flex;
  align-items: center;
  gap: 10px;
}

.results-title {
  margin: 0;
  font-size: var(--text-md, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.issues-count-tag {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: var(--radius-xs);
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  font-weight: 500;
}

.results-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.partial-report-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 14px;
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-warning-text);
}

.partial-icon {
  margin-top: 1px;
  flex-shrink: 0;
}

.summary-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.summary-heading {
  margin: 0;
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.summary-body {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text);
  line-height: var(--leading-normal, 1.5);
}

.issues-container {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.no-issues-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.no-issues-icon {
  color: var(--color-status-ready);
}

.issues-cards-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.issue-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.issue-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.issue-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.issue-kind-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 4px;
}

.badge-conflict {
  background: var(--color-status-need-soft);
  color: var(--color-status-need);
}

.badge-gap {
  background: var(--color-surface-sunken);
  color: var(--ink-800);
}

.badge-support {
  background: var(--color-status-ready-soft);
  color: var(--color-status-ready);
}

.issue-title {
  margin: 0;
  font-size: var(--text-sm, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.issue-explanation {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal, 1.5);
}

.references-comparison-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 10px 12px;
}

.ref-box-title {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.references-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 10px;
}

.reference-item-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  padding: 8px 10px;
}

.ref-meta {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
}

.ref-source-name {
  font-weight: 600;
  color: var(--color-primary);
}

.ref-para {
  color: var(--color-text-secondary);
}

.ref-quote {
  margin: 0;
  font-size: 11px;
  color: var(--color-text-secondary);
  line-height: 1.4;
  font-style: italic;
  border-left: 2px solid var(--color-border);
  padding-left: 6px;
}

.issue-qa-row {
  display: flex;
  font-size: var(--text-xs, 12px);
  line-height: 1.45;
  gap: 6px;
}

.question-row {
  color: var(--color-warning-text);
}

.suggestion-row {
  color: var(--color-info-text);
}

.qa-label {
  font-weight: 600;
  flex-shrink: 0;
}

.qa-text {
  flex: 1;
}

.suggestion-content-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1;
}

.copy-suggestion-link {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border: 1px solid var(--color-info-border);
  background: var(--color-info-soft);
  color: var(--color-info-text);
  font-size: 11px;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.copy-suggestion-link:hover {
  background: var(--color-info-soft);
}

.next-steps-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.next-steps-heading {
  margin: 0;
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text-secondary);
}

.next-steps-list {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
}

.results-meta-footer {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  font-size: 11px;
  color: var(--color-text-secondary);
  padding: 8px 0;
}

.modal-dialog-body {
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal, 1.5);
  margin-bottom: 16px;
}

.modal-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
