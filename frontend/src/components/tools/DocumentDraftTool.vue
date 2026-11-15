<script setup lang="ts">
import { computed, reactive, ref, watch, onBeforeUnmount } from 'vue';
import {
  previewDocument,
  generateDocument,
  generateSafeDownloadFilename,
  downloadTextFile,
  formatDocumentAsText,
  copyTextToClipboard,
  type DocumentKind,
  type DocumentTone,
  type DocumentPreviewResponse,
  type DocumentGenerateResponse,
  type DocumentUse,
} from '@/api/tools';
import {
  getDocumentSeed,
  getWorkbench,
  createWorkbenchVersion,
  formatVersionUsageConditions,
  type DocumentSeedResponse,
  type DocumentVersionMetadata,
} from '@/api/workbench';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
import Modal from '@/live/Modal.vue';
import DocumentExportReview from '@/components/common/DocumentExportReview.vue';
import { useDocumentExportReview, DOCUMENT_EXPORT_REVIEW_NOTICE } from '@/composables/useDocumentExportReview';
import { createToolWorkbenchSave } from '@/composables/useToolWorkbenchSave';
import ReuseMaterialButton from './ReuseMaterialButton.vue';
import {
  sharedMaterialStore,
  prepareDocumentFacts,
  type SharedMaterialSnapshot,
  type SharedMaterialSource,
} from '@/utils/shared-material';
import {
  FileEdit,
  RotateCcw,
  Copy,
  Download,
  AlertCircle,
  Check,
  CheckCircle2,
  Loader2,
  FileQuestion,
  ArrowLeft,
  Info,
  Sparkles,
  FileText,
  FileDown,
  BookmarkPlus,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    generation: number;
    identity: string;
    userId?: string | null;
    activeModelLabel?: string;
    isCustomModel?: boolean;
    customModelSnapshot?: CustomProviderRequest | null;
    selectedProviderId?: string | null;
    activeProvider?: ProviderItem | null;
    sessionId?: string | null;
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

const selectedKind = ref<DocumentKind>('refund_request');
const selectedTone = ref<DocumentTone>('plain');
const selectedUse = ref<DocumentUse | null>(null);
const appliedUse = ref<DocumentUse | null>(null);

const form = reactive({
  facts: '',
  sender: '',
  recipient: '',
  counterparty: '',
  subject: '',
  request: '',
  amount: '',
  deadline: '',
  date: '',
});

const loading = ref(false);
const loadingAction = ref<'template' | 'ai' | null>(null);
const error = ref('');
const notice = ref('');
const previewResult = ref<DocumentPreviewResponse | DocumentGenerateResponse | null>(null);
const generationMode = ref<'template' | 'ai' | 'historical'>('template');
const aiMetadata = ref<{ provider_id: string; model: string; total_tokens: number } | null>(null);

const editedTitle = ref('');
const editedBody = ref('');
const copySuccess = ref(false);
const exportMode = computed(() => previewResult.value?.output_format === 'communication' ? 'communication' : 'document');
const exportUsageConditions = computed(() => formatVersionUsageConditions({
  notice: previewResult.value?.notice, missing_fields: previewResult.value?.missing_fields,
}));
const exportReview = useDocumentExportReview(() => [
  editedTitle.value, editedBody.value, { ...form }, previewResult.value, generationMode.value,
  props.generation, props.identity, props.userId, props.sessionId,
], () => ({ title: editedTitle.value, body: editedBody.value, missingFields: previewResult.value?.missing_fields }), () => exportMode.value);
const exportSourceText = computed(() => {
  if (generationMode.value === 'historical') return '';
  return [form.facts, form.request ? `填写的诉求：${form.request}` : '', form.amount ? `填写的金额：${form.amount}` : '', form.deadline ? `填写的期限：${form.deadline}` : ''].filter(Boolean).join('\n');
});

const unsavedModalOpen = ref(false);
const pendingDiscardAction = ref<(() => void) | null>(null);

// Seed prefill state
const seedModalOpen = ref(false);
const seedLoading = ref(false);
const seedData = ref<DocumentSeedResponse | null>(null);
const seedError = ref('');

// Version save state
const saveVersionBusy = ref(false);

// Version recover confirmation state
const recoverModalOpen = ref(false);
const exportWordBusy = ref(false);
const pendingRecoverVersion = ref<{ title: string; body: string; kind?: string; metadata?: DocumentVersionMetadata | null } | null>(null);

let activeAbortController: AbortController | null = null;
let draftGen = 0;

let activeSeedController: AbortController | null = null;
let seedEpoch = 0;

let activeSaveVersionController: AbortController | null = null;
let saveVersionEpoch = 0;

let isMounted = true;
let wordExportEpoch = 0;

const isAuthenticated = computed(() => {
  return props.identity === 'account' || props.identity === 'local';
});

const hasPreviewEdits = computed(() => {
  if (!previewResult.value) return false;
  return (
    editedTitle.value !== previewResult.value.title ||
    editedBody.value !== previewResult.value.body
  );
});

const recipientLabel = computed(() => {
  switch (selectedUse.value) {
    case 'negotiation':
      return '交涉收件方';
    case 'complaint':
      return '投诉接收部门';
    case 'statement':
      return '说明接收方';
    default:
      return '相对人 / 收件人姓名或主体名称';
  }
});

const recipientPlaceholder = computed(() => {
  switch (selectedUse.value) {
    case 'negotiation':
      return '如：某某公司 / 房东 / 对方负责人';
    case 'complaint':
      return '如：12315 / 消费者协会 / 市场监督管理局 / 行业平台';
    case 'statement':
      return '如：调解机构 / 司法局 / 留档备查（选填）';
    default:
      return '如：某某租赁有限公司 / 李四';
  }
});

const senderLabel = computed(() => {
  switch (selectedUse.value) {
    case 'complaint':
      return '投诉人姓名或主体名称';
    case 'statement':
      return '说明人姓名或主体名称';
    default:
      return '申请人 / 发件人姓名或名称';
  }
});

const requestLabel = computed(() => {
  switch (selectedUse.value) {
    case 'negotiation':
      return '希望对方处理什么（选填）';
    case 'complaint':
      return '投诉请求（选填）';
    case 'statement':
      return '补充说明或请求（选填）';
    default:
      return '具体诉求或希望解决的方式（选填）';
  }
});

const requestPlaceholder = computed(() => {
  switch (selectedUse.value) {
    case 'negotiation':
      return '选填。例如：退还未消费部分或赔偿损失；若已在事情经过中写明诉求可留空，未明确的由成稿提示补充…';
    case 'complaint':
      return '选填。例如：依法调查核实，责令退款并纠正违规行为；若已在事情经过中写明诉求可留空…';
    case 'statement':
      return '选填。例如：陈述客观事实经过，请求协助调解或明确争议事实…';
    default:
      return templateInfo.value.requestPlaceholder;
  }
});

const showCounterparty = computed(() => {
  return selectedUse.value === 'complaint';
});

const appliedUseLabel = computed(() => {
  switch (appliedUse.value) {
    case 'negotiation':
      return '向对方交涉';
    case 'complaint':
      return '向平台或部门投诉';
    case 'statement':
      return '陈述情况或留档';
    default:
      return '';
  }
});

const isDirty = computed(() => {
  if (isSavedClean.value) {
    return false;
  }
  const hasFormContent = Boolean(
    form.facts.trim() ||
    form.sender.trim() ||
    form.recipient.trim() ||
    form.counterparty.trim() ||
    form.subject.trim() ||
    form.request.trim() ||
    form.amount.trim() ||
    form.deadline.trim() ||
    form.date.trim() ||
    selectedUse.value !== null
  );
  return hasFormContent || previewResult.value !== null || hasPreviewEdits.value;
});

const templateInfo = computed(() => {
  switch (selectedKind.value) {
    case 'refund_request':
      return {
        title: '退款申请',
        desc: '适用于消费者退款、租房押金退还、服务未履约要求退费等场景。',
        subjectPlaceholder: '关于要求退还商品货款/服务费用的申请函',
        requestPlaceholder: '选填。例如：退还未消费部分；若已在事情经过中写明诉求可留空，未明确的由结果提示补充…',
      };
    case 'payment_notice':
      return {
        title: '催款通知',
        desc: '适用于劳务报酬结算、借贷催缴、欠款逾期催告等场景。',
        subjectPlaceholder: '关于尽快结清劳务报酬/欠付款项的催促通知',
        requestPlaceholder: '选填。例如：核对确认并协商结清上述劳务报酬/款项；若已在事情经过中写明诉求可留空…',
      };
    case 'factual_statement':
      return {
        title: '情况说明',
        desc: '适用于向消协、监管部门、平台调解客观陈述事实与诉求。',
        subjectPlaceholder: '关于某消费/合同纠纷事件的客观情况说明',
        requestPlaceholder: '选填。例如：陈述客观事实经过，请求协助调解或明确争议事实…',
      };
    case 'complaint_letter':
      return {
        title: '投诉申请',
        desc: '适用于向行政主管部门、消协、行业监管平台提交正式投诉与查处申请。',
        subjectPlaceholder: '关于请求依法查处某某公司违规行为的投诉申请',
        requestPlaceholder: '选填。例如：请求相关部门依法调查核实，督促化解纠纷；若已在事情经过中写明诉求可留空…',
      };
  }
});

function selectKind(kind: DocumentKind) {
  if (loading.value) {
    if (activeAbortController) {
      activeAbortController.abort();
      activeAbortController = null;
    }
    draftGen++;
    loading.value = false;
    loadingAction.value = null;
  }
  if (kind === selectedKind.value) return;
  wordExportEpoch++;
  exportWordBusy.value = false;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  draftGen++;
  if (previewResult.value && !isSavedClean.value) {
    pendingDiscardAction.value = () => {
      wordExportEpoch++;
      exportWordBusy.value = false;
      selectedKind.value = kind;
      previewResult.value = null;
      editedTitle.value = '';
      editedBody.value = '';
      generationMode.value = 'template';
      aiMetadata.value = null;
    };
    unsavedModalOpen.value = true;
    return;
  }
  selectedKind.value = kind;
  if (previewResult.value) {
    previewResult.value = null;
    editedTitle.value = '';
    editedBody.value = '';
    generationMode.value = 'template';
    aiMetadata.value = null;
    appliedUse.value = null;
  }
}

function selectUse(use: DocumentUse) {
  if (loading.value) {
    if (activeAbortController) {
      activeAbortController.abort();
      activeAbortController = null;
    }
    draftGen++;
    loading.value = false;
    loadingAction.value = null;
  }
  if (use === selectedUse.value) return;
  wordExportEpoch++;
  exportWordBusy.value = false;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  draftGen++;
  if (previewResult.value && !isSavedClean.value) {
    pendingDiscardAction.value = () => {
      wordExportEpoch++;
      exportWordBusy.value = false;
      selectedUse.value = use;
      previewResult.value = null;
      editedTitle.value = '';
      editedBody.value = '';
      generationMode.value = 'template';
      aiMetadata.value = null;
      appliedUse.value = null;
    };
    unsavedModalOpen.value = true;
    return;
  }
  selectedUse.value = use;
  if (previewResult.value) {
    previewResult.value = null;
    editedTitle.value = '';
    editedBody.value = '';
    generationMode.value = 'template';
    aiMetadata.value = null;
    appliedUse.value = null;
  }
}

function handleBackToForm() {
  wordExportEpoch++;
  exportWordBusy.value = false;
  if (previewResult.value && !isSavedClean.value) {
    pendingDiscardAction.value = () => {
      wordExportEpoch++;
      exportWordBusy.value = false;
      previewResult.value = null;
      editedTitle.value = '';
      editedBody.value = '';
      generationMode.value = 'template';
      aiMetadata.value = null;
    };
    unsavedModalOpen.value = true;
    return;
  }
  previewResult.value = null;
  editedTitle.value = '';
  editedBody.value = '';
  generationMode.value = 'template';
  aiMetadata.value = null;
  appliedUse.value = null;
}

function explicitUserReset() {
  sharedMaterialStore.clear();
  reset();
}

function requestReset() {
  if (previewResult.value && !isSavedClean.value) {
    pendingDiscardAction.value = () => {
      explicitUserReset();
    };
    unsavedModalOpen.value = true;
    return;
  }
  explicitUserReset();
}

function cancelDiscard() {
  unsavedModalOpen.value = false;
  pendingDiscardAction.value = null;
}

function confirmDiscard() {
  unsavedModalOpen.value = false;
  const action = pendingDiscardAction.value;
  pendingDiscardAction.value = null;
  if (action) {
    action();
  }
}

async function generatePreview() {
  if (!form.facts.trim()) {
    error.value = '事实经过为必填项。';
    return;
  }
  if (form.facts.trim().length > 4000) {
    error.value = '事实经过最多 4,000 字，请适当精简。';
    return;
  }

  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  const thisGen = ++draftGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;

  const controller = new AbortController();
  activeAbortController = controller;

  loading.value = true;
  loadingAction.value = 'template';
  error.value = '';
  notice.value = '';

  try {
    const res = await previewDocument(
      {
        kind: selectedKind.value,
        facts: form.facts.trim(),
        sender: form.sender.trim() || undefined,
        recipient: form.recipient.trim() || undefined,
        subject: form.subject.trim() || undefined,
        request: form.request.trim() || undefined,
        amount: form.amount.trim() || undefined,
        deadline: form.deadline.trim() || undefined,
        date: form.date.trim() || undefined,
      },
      controller.signal
    );

    if (
      thisGen === draftGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId
    ) {
      previewResult.value = res;
      generationMode.value = 'template';
      aiMetadata.value = null;
      editedTitle.value = res.title;
      editedBody.value = res.body;
      notice.value = res.notice || '文书草稿预览已生成。';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      thisGen === draftGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId
    ) {
      if (err?.status === 401) {
        emit('login-request');
      }
      error.value = err?.userMessage || err?.message || '生成文书草稿失败，请稍后重试。';
    }
  } finally {
    if (thisGen === draftGen) {
      loading.value = false;
      loadingAction.value = null;
      activeAbortController = null;
    }
  }
}

async function generateAiDraft() {
  if (!isAuthenticated.value) {
    emit('login-request');
    return;
  }
  if (!selectedUse.value) {
    error.value = '请先选择文书实际用途（向对方交涉/向平台或部门投诉/陈述情况或留档）后再进行AI起草。';
    return;
  }
  if (!form.facts.trim()) {
    error.value = '事实经过为必填项。';
    return;
  }
  if (form.facts.trim().length > 4000) {
    error.value = '事实经过最多 4,000 字，请适当精简。';
    return;
  }

  if (form.request.trim().length > 2000) {
    error.value = '具体诉求最多 2,000 字，请适当精简。';
    return;
  }

  if (selectedUse.value === 'complaint' && form.counterparty.trim().length > 120) {
    error.value = '被投诉对象最多 120 字，请适当精简。';
    return;
  }

  // Check offline / fake model
  if (!props.isCustomModel && (props.activeProvider?.id === 'fake' || props.activeProvider?.offline)) {
    error.value = '当前处于离线演示模式，暂不可使用AI起草；您仍可使用“免费模板起草”生成文书草稿。';
    return;
  }

  // Snapshot model settings at exact click time
  const isCustom = Boolean(props.isCustomModel);
  const customSnapshot = isCustom && props.customModelSnapshot ? { ...props.customModelSnapshot } : null;
  const platformProviderId = isCustom ? undefined : (props.selectedProviderId || undefined);

  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  const thisGen = ++draftGen;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;

  const controller = new AbortController();
  activeAbortController = controller;

  loading.value = true;
  loadingAction.value = 'ai';
  error.value = '';
  notice.value = '';

  try {
    const res = await generateDocument(
      {
        kind: selectedKind.value,
        document_use: selectedUse.value,
        counterparty: selectedUse.value === 'complaint' && form.counterparty.trim() ? form.counterparty.trim() : undefined,
        facts: form.facts.trim(),
        sender: form.sender.trim() || undefined,
        recipient: form.recipient.trim() || undefined,
        subject: form.subject.trim() || undefined,
        request: form.request.trim() || undefined,
        amount: form.amount.trim() || undefined,
        deadline: form.deadline.trim() || undefined,
        date: form.date.trim() || undefined,
        tone: selectedTone.value,
        provider_id: platformProviderId,
        custom_provider: customSnapshot,
      },
      controller.signal
    );

    if (
      thisGen === draftGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId
    ) {
      previewResult.value = res;
      generationMode.value = 'ai';
      appliedUse.value = selectedUse.value;
      aiMetadata.value = {
        provider_id: res.provider_id,
        model: res.model,
        total_tokens: res.usage?.total_tokens ?? 0,
      };
      editedTitle.value = res.title;
      editedBody.value = res.body;
      notice.value = res.notice || 'AI智能起草已完成，请核对。';

      if (!isCustom && res.quota) {
        emit('quota-update', res.quota);
      }
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      thisGen === draftGen &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId
    ) {
      emit('quota-refresh');
      if (err?.status === 401) {
        emit('login-request');
      }
      if (err?.code === 'content_review_required' || err?.code === 'content_review_unavailable') {
        error.value = err.userMessage;
      } else if (err?.code === 'provider_timeout' || err?.status === 504) {
        error.value = 'AI文书起草请求超时，请点击重试（输入内容已完整保留，非配置问题）。';
      } else if (err?.code === 'provider_invalid_output' || err?.userMessage?.includes('无法解析')) {
        error.value = 'AI文书生成未通过格式校验，本次未生成草稿。输入已完整保留，请点击重试。';
      } else {
        error.value = err?.userMessage || err?.message || 'AI文书起草失败，请稍后重试。';
      }
    }
  } finally {
    if (thisGen === draftGen) {
      loading.value = false;
      loadingAction.value = null;
      activeAbortController = null;
    }
  }
}

async function onCopy() {
  if (!exportReview.requireConfirmation()) { error.value = exportReview.message.value; return; }
  error.value = '';
  const fullText = exportMode.value === 'communication' ? editedBody.value
    : `${formatDocumentAsText(editedTitle.value, editedBody.value)}\n\n${exportUsageConditions.value}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`;
  const ok = await copyTextToClipboard(fullText);
  if (ok) {
    copySuccess.value = true;
    notice.value = exportMode.value === 'communication' ? '消息已复制，请核对后发送。' : '文书草稿已复制到剪贴板。';
    setTimeout(() => {
      copySuccess.value = false;
    }, 2500);
  } else {
    error.value = '复制失败，请手动选中文本复制。';
  }
}

function onDownload() {
  if (!exportReview.requireConfirmation()) { error.value = exportReview.message.value; return; }
  error.value = '';
  const filename = generateSafeDownloadFilename('legal-document');
  const fullText = `${formatDocumentAsText(editedTitle.value, editedBody.value)}\n\n${exportUsageConditions.value}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`;
  downloadTextFile(filename, fullText);
  notice.value = `文书草稿已成功下载为 ${filename}。`;
}

async function onDownloadDocx() {
  if (!exportReview.requireConfirmation()) { error.value = exportReview.message.value; return; }
  if (exportWordBusy.value) {
    return;
  }

  const snapshotTitle = editedTitle.value;
  const snapshotBody = editedBody.value;
  const snapshotUsageConditions = exportUsageConditions.value;
  const snapshotGen = props.generation;
  const snapshotIdentity = props.identity;
  const snapshotUserId = props.userId;
  const snapshotSid = props.sessionId;
  const snapshotDraftGen = draftGen;

  if (!snapshotBody.trim()) {
    error.value = '文书正文不可为空，请先填写或起草正文内容后再导出。';
    return;
  }

  const thisEpoch = ++wordExportEpoch;
  exportWordBusy.value = true;
  error.value = '';

  const isExportActive = () => {
    return (
      isMounted &&
      thisEpoch === wordExportEpoch &&
      draftGen === snapshotDraftGen &&
      props.generation === snapshotGen &&
      props.identity === snapshotIdentity &&
      props.userId === snapshotUserId &&
      props.sessionId === snapshotSid &&
      editedTitle.value === snapshotTitle &&
      editedBody.value === snapshotBody &&
      exportUsageConditions.value === snapshotUsageConditions &&
      exportReview.confirmed.value
    );
  };

  try {
    const { downloadDocumentDocx } = await import('@/utils/documentDocx');

    if (!isExportActive()) {
      return;
    }

    const filename = downloadDocumentDocx(snapshotTitle, `${snapshotBody}\n\n${snapshotUsageConditions}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`);
    notice.value = `文书草稿已成功下载为 ${filename}。`;
  } catch (err: any) {
    if (isExportActive()) {
      error.value = err?.userMessage || err?.message || '导出 Word 文档失败，请稍后重试。';
    }
  } finally {
    if (thisEpoch === wordExportEpoch) {
      exportWordBusy.value = false;
    }
  }
}

// Prefill from case facts seed
async function openSeedModal() {
  if (!props.sessionId) {
    error.value = '当前未选中正在办理的案件，无法引入案件事实。';
    return;
  }

  if (activeSeedController) {
    activeSeedController.abort();
    activeSeedController = null;
  }

  const thisEpoch = ++seedEpoch;
  const snapshotSid = props.sessionId;
  const snapshotIdentity = props.identity;
  const snapshotUserId = props.userId;
  const snapshotGen = props.generation;

  const controller = new AbortController();
  activeSeedController = controller;

  seedData.value = null;
  seedError.value = '';
  seedLoading.value = true;
  seedModalOpen.value = true;

  try {
    const res = await getDocumentSeed(snapshotSid, controller.signal);
    if (
      thisEpoch !== seedEpoch ||
      controller.signal.aborted ||
      props.sessionId !== snapshotSid ||
      props.identity !== snapshotIdentity ||
      props.userId !== snapshotUserId ||
      props.generation !== snapshotGen
    ) {
      return;
    }
    seedData.value = res;
    if (!res.facts || !res.facts.trim()) {
      seedError.value = res.notice || '当前案件尚未确认案件事实。';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      thisEpoch === seedEpoch &&
      props.sessionId === snapshotSid &&
      props.identity === snapshotIdentity &&
      props.userId === snapshotUserId &&
      props.generation === snapshotGen
    ) {
      seedError.value = err?.userMessage || err?.message || '获取案件事实失败。';
    }
  } finally {
    if (thisEpoch === seedEpoch) {
      seedLoading.value = false;
      activeSeedController = null;
    }
  }
}

function applySeed() {
  if (!seedData.value || !seedData.value.facts) return;
  if (!props.sessionId || !props.identity) return;
  form.facts = seedData.value.facts;
  seedModalOpen.value = false;
  notice.value = '已预填案件事实，请核对并按需修改后点击起草。';
}

// Unified workbench save composable
const workbenchSave = createToolWorkbenchSave({
  sessionId: () => props.sessionId,
  identity: () => props.identity,
  userId: () => props.userId,
  generation: () => props.generation,
  onLoginRequest: () => emit('login-request'),
});

const currentFingerprint = computed(() => {
  if (!previewResult.value) return '';
  return `${editedTitle.value.trim()}:::${editedBody.value.trim()}:::${generationMode.value}:::${appliedUse.value || ''}:::${exportMode.value}:::${exportUsageConditions.value}`;
});

const isSavedClean = computed(() => {
  return workbenchSave.isSavedAndClean(currentFingerprint.value);
});

// Save version to case workbench
async function onSaveVersionToCase() {
  const title = editedTitle.value.trim() || '文书草稿';
  const trimmedBody = editedBody.value.trim();
  let fullBody = '';
  const metadata: DocumentVersionMetadata = {
    output_format: exportMode.value,
    notice: previewResult.value?.notice || '',
    missing_fields: [...(previewResult.value?.missing_fields || [])],
  };

  if (exportMode.value === 'communication') {
    fullBody = trimmedBody;
    if (generationMode.value !== 'historical') {
      metadata.notice = `【起草方式】${generationMode.value === 'ai' ? `AI智能起草（模型: ${aiMetadata.value?.model || props.activeModelLabel || '在线模型'}）` : '免费固定模板起草'}\n${metadata.notice}`;
    }
  } else if (generationMode.value === 'historical') {
    // Preserve historical provenance; do NOT wrap saved metadata repeatedly or mislabel as new AI/template
    if (/^【起草方式】/m.test(trimmedBody)) {
      fullBody = trimmedBody;
    } else {
      const histNotice = '【起草方式】历史文书版本载入与编辑\n【提示】本草稿来自历史已保存版本，保留原有历史记录，未重新通过AI或模板起草。';
      fullBody = `${histNotice}\n---\n\n${trimmedBody}`;
    }
  } else {
    const noticeText = previewResult.value?.notice ? `【说明】${previewResult.value.notice}\n` : '';
    const modeNotice = generationMode.value === 'ai'
      ? `【起草方式】AI智能起草（模型: ${aiMetadata.value?.model || props.activeModelLabel || '在线模型'}）\n【提示】本草稿由AI根据输入事实起草，仅供参考，不作为已确认案件事实。`
      : `【起草方式】免费固定模板起草\n【提示】依据通用法律文书模板生成，请核对案件事实与诉求。`;
    fullBody = `${modeNotice}\n${noticeText}---\n\n${trimmedBody}`;
  }

  const ok = await workbenchSave.saveToolVersion({
    title,
    body: fullBody,
    metadata,
    fingerprint: currentFingerprint.value,
    isUserTitle: true,
  });
  if (ok) {
    notice.value = workbenchSave.saveNotice.value;
  } else if (workbenchSave.saveError.value) {
    error.value = workbenchSave.saveError.value;
  }
}

function recoverVersion(version: { title: string; body: string; kind?: string; metadata?: DocumentVersionMetadata | null }) {
  if (isDirty.value) {
    pendingRecoverVersion.value = version;
    recoverModalOpen.value = true;
  } else {
    applyRecover(version);
  }
}

function applyRecover(version: { title: string; body: string; kind?: string; metadata?: DocumentVersionMetadata | null }) {
  wordExportEpoch++;
  exportWordBusy.value = false;
  const recoveredKind: DocumentKind =
    version.kind && ['refund_request', 'payment_notice', 'factual_statement', 'complaint_letter'].includes(version.kind)
      ? (version.kind as DocumentKind)
      : selectedKind.value;
  selectedKind.value = recoveredKind;
  previewResult.value = {
    kind: recoveredKind,
    title: version.title,
    body: version.body,
    output_format: version.metadata?.output_format || 'document',
    missing_fields: [...(version.metadata?.missing_fields || [])],
    notice: version.metadata?.notice || `已载入历史文书版本「${version.title}」。`,
  };
  editedTitle.value = version.title;
  editedBody.value = version.body;
  generationMode.value = 'historical';
  aiMetadata.value = null;
  appliedUse.value = null;
  notice.value = `已载入历史文书版本「${version.title}」。`;
  recoverModalOpen.value = false;
  pendingRecoverVersion.value = null;
}

function cancelRecover() {
  recoverModalOpen.value = false;
  pendingRecoverVersion.value = null;
}

function confirmRecover() {
  if (pendingRecoverVersion.value) {
    applyRecover(pendingRecoverVersion.value);
  }
}

const hasExistingContent = computed(() => {
  return isDirty.value || Boolean(form.facts.trim()) || previewResult.value !== null || hasPreviewEdits.value;
});

function applyReusedMaterial(snapshot: SharedMaterialSnapshot) {
  if (loading.value) return;
  const res = prepareDocumentFacts(snapshot);
  if (!res.ok) {
    error.value = res.error || '上次材料总字数超过事实经过上限（4000字），无法直接导入，请在原文中精简后再试。';
    return;
  }
  previewResult.value = null;
  editedBody.value = '';
  form.facts = res.facts;
  notice.value = '已沿用上次材料事实经过。';
  error.value = '';
}

function getRawSources(): SharedMaterialSource[] {
  const text = form.facts.trim();
  return text ? [{ name: '案件事实', text: form.facts }] : [];
}

function reset() {
  wordExportEpoch++;
  exportWordBusy.value = false;
  draftGen++;
  seedEpoch++;
  saveVersionEpoch++;
  loading.value = false;
  loadingAction.value = null;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  if (activeSeedController) {
    activeSeedController.abort();
    activeSeedController = null;
  }
  if (activeSaveVersionController) {
    activeSaveVersionController.abort();
    activeSaveVersionController = null;
  }
  form.facts = '';
  form.sender = '';
  form.recipient = '';
  form.counterparty = '';
  form.subject = '';
  form.request = '';
  form.amount = '';
  form.deadline = '';
  form.date = '';
  selectedUse.value = null;
  appliedUse.value = null;
  previewResult.value = null;
  generationMode.value = 'template';
  aiMetadata.value = null;
  editedTitle.value = '';
  editedBody.value = '';
  error.value = '';
  notice.value = '';
  copySuccess.value = false;
  unsavedModalOpen.value = false;
  pendingDiscardAction.value = null;
  seedModalOpen.value = false;
  seedData.value = null;
  seedError.value = '';
  saveVersionBusy.value = false;
  workbenchSave.resetSaveState();
  recoverModalOpen.value = false;
  pendingRecoverVersion.value = null;
}

// Watch identity, userId, or generation: clears sensitive user data
watch(
  [
    () => props.generation,
    () => props.identity,
    () => props.userId,
    () => props.sessionId,
  ],
  () => {
    reset();
  }
);

// Compute stable model configuration tuple
const effectiveModelKey = computed(() => {
  if (!props.isCustomModel) {
    return `platform:${props.selectedProviderId || 'default'}`;
  }
  const snap = props.customModelSnapshot;
  if (!snap) return 'custom:empty';
  return `custom:${snap.base_url || ''}|${snap.model || ''}|${snap.api_key || ''}|${Boolean(snap.reasoning_enabled)}`;
});

watch(effectiveModelKey, (newVal, oldVal) => {
  if (newVal === oldVal) return;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  draftGen++;
  loading.value = false;
  loadingAction.value = null;
});

onBeforeUnmount(() => {
  isMounted = false;
  wordExportEpoch++;
  reset();
});

defineExpose({
  isDirty,
  reset,
  getRawSources,
  hasExistingContent,
  applyReusedMaterial,
  recoverVersion,
  selectedUse,
  selectUse,
  recipientLabel,
  requestLabel,
  showCounterparty,
  form,
  previewResult,
  generationMode,
  editedTitle,
  editedBody,
  exportReview,
  onCopy,
  onDownload,
  onDownloadDocx,
  generateAiDraft,
  handleBackToForm,
  unsavedModalOpen,
  confirmDiscard,
  cancelDiscard,
  hasPreviewEdits,
  error,
  notice,
});
</script>

<template>
  <div class="document-draft-tool" role="region" aria-label="文书起草工作区">
    <header class="tool-intro-header">
      <div class="tool-title-row">
        <FileEdit :size="20" class="tool-title-icon" aria-hidden="true" />
        <h2 class="tool-main-title">文书起草</h2>
      </div>
      <p class="tool-main-desc">
        填写事实要点，可选选用本地免费模板或当前配置的AI模型辅助起草个人维权文书草稿。
      </p>
    </header>

    <!-- Compact Notice Hint with Folded Details -->
    <div class="draft-short-hint" role="note">
      <Info :size="14" class="hint-icon" aria-hidden="true" />
      <span class="hint-text">本工具不擅自保存文书数据，生成后请及时下载保存或保存到本咨询。</span>
      <details class="draft-disclaimer-details">
        <summary class="disclaimer-summary">说明与声明</summary>
        <div class="disclaimer-body">
          <p>未保存的编辑仅保留在当前页面，刷新会丢失；可下载或保存到本咨询，最多20份。本草稿不具有律师函或司法裁判文书效力。</p>
        </div>
      </details>
    </div>

    <!-- Login Required Prompt -->
    <div v-if="!isAuthenticated" class="auth-required-card" role="region" aria-label="需要登录">
      <FileQuestion :size="36" class="auth-card-icon" aria-hidden="true" />
      <h3 class="auth-card-title">需要登录账户</h3>
      <p class="auth-card-desc">
        文书起草涉及您的个人纠纷信息与要素草稿，需登录账户后安全使用。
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
      <!-- Mode View A: Form Element Filling -->
      <div v-if="!previewResult" class="draft-form-view">
        <!-- Purpose Selector Bar (向对方交涉 / 向平台或部门投诉 / 陈述情况或留档) -->
        <div class="purpose-selector-bar" role="radiogroup" aria-label="选择文书实际用途">
          <div class="purpose-bar-header">
            <span class="purpose-bar-title required-label">文书实际用途（AI起草）</span>
            <span class="purpose-bar-tip">按实际用途成稿，决定文书结构与称谓对象</span>
          </div>
          <div class="purpose-pill-group">
            <button
              type="button"
              role="radio"
              class="purpose-pill-btn"
              :class="{ 'is-selected': selectedUse === 'negotiation' }"
              :aria-checked="selectedUse === 'negotiation'"
              :disabled="loading"
              @click="selectUse('negotiation')"
            >
              <span class="pill-name">向对方交涉</span>
            </button>

            <button
              type="button"
              role="radio"
              class="purpose-pill-btn"
              :class="{ 'is-selected': selectedUse === 'complaint' }"
              :aria-checked="selectedUse === 'complaint'"
              :disabled="loading"
              @click="selectUse('complaint')"
            >
              <span class="pill-name">向平台或部门投诉</span>
            </button>

            <button
              type="button"
              role="radio"
              class="purpose-pill-btn"
              :class="{ 'is-selected': selectedUse === 'statement' }"
              :aria-checked="selectedUse === 'statement'"
              :disabled="loading"
              @click="selectUse('statement')"
            >
              <span class="pill-name">陈述情况或留档</span>
            </button>
          </div>
        </div>

        <!-- Compact Template Selector Pills -->
        <div class="template-selector-bar" role="radiogroup" aria-label="选择文书种类模板">
          <button
            type="button"
            role="radio"
            class="template-pill-btn"
            :class="{ 'is-selected': selectedKind === 'refund_request' }"
            :aria-checked="selectedKind === 'refund_request'"
            :disabled="loading"
            @click="selectKind('refund_request')"
          >
            <span class="pill-name">退款申请</span>
          </button>

          <button
            type="button"
            role="radio"
            class="template-pill-btn"
            :class="{ 'is-selected': selectedKind === 'payment_notice' }"
            :aria-checked="selectedKind === 'payment_notice'"
            :disabled="loading"
            @click="selectKind('payment_notice')"
          >
            <span class="pill-name">催款通知</span>
          </button>

          <button
            type="button"
            role="radio"
            class="template-pill-btn"
            :class="{ 'is-selected': selectedKind === 'factual_statement' }"
            :aria-checked="selectedKind === 'factual_statement'"
            :disabled="loading"
            @click="selectKind('factual_statement')"
          >
            <span class="pill-name">情况说明</span>
          </button>

          <button
            type="button"
            role="radio"
            class="template-pill-btn"
            :class="{ 'is-selected': selectedKind === 'complaint_letter' }"
            :aria-checked="selectedKind === 'complaint_letter'"
            :disabled="loading"
            @click="selectKind('complaint_letter')"
          >
            <span class="pill-name">投诉申请</span>
          </button>
        </div>

        <!-- Elements Form: Facts first, extra elements folded -->
        <form class="draft-elements-form" @submit.prevent="generatePreview">
          <!-- 1. Facts (Required) - Directly Visible in First Screen -->
          <div class="form-field full-field">
            <div class="field-header-row">
              <label for="draft-facts" class="field-label required-label">
                事实经过（必填，客观陈述主要经过与关键争议）
              </label>
              <div class="field-header-actions">
                <ReuseMaterialButton
                  :identity="identity"
                  :user-id="userId"
                  :session-id="sessionId"
                  :generation="generation"
                  :has-existing-content="hasExistingContent"
                  :busy="loading"
                  @reuse="applyReusedMaterial"
                />
                <!-- Explicit Seed Button -->
                <button
                  v-if="sessionId"
                  type="button"
                  class="live-text-button seed-btn"
                  :disabled="loading"
                  title="查看并核对当前案件中已整理的事实，点击确认后填入表单（不会直接生成）"
                  @click="openSeedModal"
                >
                  <FileDown :size="13" aria-hidden="true" />
                  <span>从当前案件预填事实</span>
                </button>
                <span class="char-count" :class="{ 'is-limit': form.facts.length > 4000 }">
                  {{ form.facts.length }} / 4,000 字
                </span>
              </div>
            </div>
            <textarea
              id="draft-facts"
              v-model="form.facts"
              rows="5"
              class="base-textarea"
              maxlength="4000"
              placeholder="例如：本人于2026年3月1日与对方签订租房合同并交纳押金3000元。合同于9月30日正常到期，房屋已验收合格无损坏，但对方至今以各种借口拒绝退还押金，现要求全额退款…（可在事情经过中直接写明诉求，未明确的由生成结果提示补充）"
              :disabled="loading"
            ></textarea>
          </div>

          <!-- 2. Request Details (Visible: optional for all kinds, can write directly in facts) -->
          <div class="form-field full-field">
            <div class="field-header-row">
              <div class="field-label-row">
                <label
                  for="draft-request"
                  class="field-label"
                >
                  {{ requestLabel }}
                </label>
                <span class="field-sub-hint">可在事情经过中直接写明诉求，未明确的由起草结果提示补充</span>
              </div>
              <span class="char-count">{{ form.request.length }} / 2,000 字</span>
            </div>
            <textarea
              id="draft-request"
              v-model="form.request"
              rows="2"
              class="base-textarea"
              maxlength="2000"
              :placeholder="requestPlaceholder"
              :disabled="loading"
            ></textarea>
          </div>

          <!-- Folded Optional Elements Details -->
          <details class="extra-elements-details" :open="selectedUse !== null">
            <summary class="extra-elements-summary">补充文书要素（可选）</summary>
            <div class="extra-elements-body">
              <!-- Dual Parties: Sender & Recipient -->
              <div class="form-row-2">
                <div class="form-field">
                  <label for="draft-sender" class="field-label">{{ senderLabel }}</label>
                  <input
                    id="draft-sender"
                    v-model="form.sender"
                    type="text"
                    maxlength="120"
                    class="base-input"
                    placeholder="如：张三（个人）"
                    :disabled="loading"
                  />
                </div>

                <div class="form-field">
                  <label for="draft-recipient" class="field-label">{{ recipientLabel }}</label>
                  <input
                    id="draft-recipient"
                    v-model="form.recipient"
                    type="text"
                    maxlength="120"
                    class="base-input"
                    :placeholder="recipientPlaceholder"
                    :disabled="loading"
                  />
                </div>
              </div>

              <!-- Counterparty (shown for complaint: 被投诉对象) -->
              <div v-if="showCounterparty" class="form-field full-field counterparty-field">
                <div class="field-label-row">
                  <label for="draft-counterparty" class="field-label">被投诉对象</label>
                  <span class="field-sub-hint">侵权或涉事商家/单位（选填，成稿将提示补充；请勿写成投诉接收部门）</span>
                </div>
                <input
                  id="draft-counterparty"
                  v-model="form.counterparty"
                  type="text"
                  maxlength="120"
                  class="base-input"
                  placeholder="如：某某租赁有限公司 / 涉事经营者"
                  :disabled="loading"
                />
              </div>

              <!-- Subject & Amount -->
              <div class="form-row-2">
                <div class="form-field">
                  <label for="draft-subject" class="field-label">文书主旨事由</label>
                  <input
                    id="draft-subject"
                    v-model="form.subject"
                    type="text"
                    maxlength="200"
                    class="base-input"
                    :placeholder="templateInfo.subjectPlaceholder"
                    :disabled="loading"
                  />
                </div>

                <div class="form-field">
                  <div class="field-label-row">
                    <label for="draft-amount" class="field-label">明确主张的金额（选填）</label>
                    <span class="field-sub-hint">已付金额不等于应退款额；不确定可留空</span>
                  </div>
                  <input
                    id="draft-amount"
                    v-model="form.amount"
                    type="text"
                    maxlength="80"
                    class="base-input"
                    placeholder="如：¥3,500.00 或 人民币叁仟伍佰元整"
                    :disabled="loading"
                  />
                </div>
              </div>

              <!-- Deadline & Date -->
              <div class="form-row-2">
                <div class="form-field">
                  <label for="draft-deadline" class="field-label">履行期限 / 回复截止日期</label>
                  <input
                    id="draft-deadline"
                    v-model="form.deadline"
                    type="text"
                    maxlength="100"
                    class="base-input"
                    placeholder="如：收到本通知之日起3日内 / 2026年10月31日前"
                    :disabled="loading"
                  />
                </div>

                <div class="form-field">
                  <label for="draft-date" class="field-label">签署或出具日期</label>
                  <input
                    id="draft-date"
                    v-model="form.date"
                    type="text"
                    maxlength="40"
                    class="base-input"
                    placeholder="如：2026年10月24日"
                    :disabled="loading"
                  />
                </div>
              </div>
            </div>
          </details>

          <!-- Tone Options Selector (plain / firm / polite) -->
          <div class="tone-selector-section">
            <span class="tone-label">语气风格：</span>
            <div class="tone-options-group" role="radiogroup" aria-label="文书语气风格">
              <button
                type="button"
                role="radio"
                class="tone-pill-btn"
                :class="{ 'is-selected': selectedTone === 'plain' }"
                :aria-checked="selectedTone === 'plain'"
                :disabled="loading"
                @click="selectedTone = 'plain'"
              >
                <span>客观严谨（默认）</span>
              </button>
              <button
                type="button"
                role="radio"
                class="tone-pill-btn"
                :class="{ 'is-selected': selectedTone === 'firm' }"
                :aria-checked="selectedTone === 'firm'"
                :disabled="loading"
                @click="selectedTone = 'firm'"
              >
                <span>坚定有力</span>
              </button>
              <button
                type="button"
                role="radio"
                class="tone-pill-btn"
                :class="{ 'is-selected': selectedTone === 'polite' }"
                :aria-checked="selectedTone === 'polite'"
                :disabled="loading"
                @click="selectedTone = 'polite'"
              >
                <span>诚恳协商</span>
              </button>
            </div>
          </div>

          <!-- Model Tag & Action Buttons Bar -->
          <div class="form-actions-bar">
            <!-- Free Template Button -->
            <button
              type="submit"
              class="live-button draft-template-btn"
              :disabled="loading || !form.facts.trim()"
            >
              <Loader2 v-if="loading && loadingAction === 'template'" :size="14" class="btn-spinner" aria-hidden="true" />
              <FileText v-else :size="14" aria-hidden="true" />
              <span>{{ loading && loadingAction === 'template' ? '正在整理…' : '免费模板起草' }}</span>
            </button>

            <!-- Explicit AI Generation Button -->
            <button
              type="button"
              class="live-button live-primary draft-ai-btn"
              :disabled="loading || !form.facts.trim()"
              @click="generateAiDraft"
            >
              <Loader2 v-if="loading && loadingAction === 'ai'" :size="14" class="btn-spinner" aria-hidden="true" />
              <Sparkles v-else :size="14" aria-hidden="true" />
              <span>{{ loading && loadingAction === 'ai' ? 'AI起草中…' : 'AI 智能起草' }}</span>
            </button>

            <!-- Model Indicator -->
            <div class="active-model-indicator" :title="'当前生效模型（点击AI起草时使用）'">
              <span class="indicator-dot" :class="{ 'is-custom': isCustomModel }"></span>
              <span class="indicator-text">{{ activeModelLabel || '平台默认 (DeepSeek)' }}</span>
            </div>

            <!-- Clear Form Button -->
            <button
              v-if="isDirty"
              type="button"
              class="live-button reset-btn"
              :disabled="loading"
              @click="requestReset"
            >
              <RotateCcw :size="13" aria-hidden="true" />
              <span>清空输入</span>
            </button>
          </div>
        </form>
      </div>

      <!-- Mode View B: Editable Preview & Export -->
      <div v-else class="draft-preview-view">
        <!-- AI Mode Banner / Template Mode Banner -->
        <div v-if="generationMode === 'ai'" class="ai-mode-status-bar" role="status">
          <div class="ai-status-left">
            <span class="ai-status-badge">
              <Sparkles :size="12" aria-hidden="true" />
              <span>AI 智能起草</span>
            </span>
            <span class="ai-status-model">模型：{{ aiMetadata?.model || activeModelLabel }}</span>
            <span v-if="appliedUseLabel" class="ai-status-purpose">用途：{{ appliedUseLabel }}</span>
          </div>
          <span class="ai-status-disclaimer">· AI根据事实起草，仅供参考，不作为已确认法律事实</span>
        </div>
        <div v-else-if="generationMode === 'historical'" class="template-mode-status-bar" role="status">
          <div class="template-status-left">
            <span class="template-status-badge">
              <FileText :size="12" aria-hidden="true" />
              <span>历史文书版本</span>
            </span>
            <span class="template-status-info">已载入历史文书版本（保留原有起草记录与说明，未重新调用AI或模板）</span>
          </div>
          <span class="template-status-disclaimer">· 历史内容仅供参考，请核对案件事实与诉求</span>
        </div>
        <div v-else class="template-mode-status-bar" role="status">
          <div class="template-status-left">
            <span class="template-status-badge">
              <FileText :size="12" aria-hidden="true" />
              <span>免费固定模板</span>
            </span>
            <span class="template-status-info">依据通用法律文书模板生成（非AI智能起草）</span>
          </div>
          <span class="template-status-disclaimer">· 模板内容仅供参考，请核对案件事实与诉求</span>
        </div>

        <div class="draft-short-hint" role="note">
          <Info :size="14" class="hint-icon" aria-hidden="true" />
          <span class="hint-text">{{ previewResult.notice }} 请对照原始输入核对事实、请求、日期和金额，核对后再发送或使用。</span>
        </div>

        <!-- Collapsed Raw Facts Source Comparison (AI mode only, outside final body) -->
        <details v-if="generationMode === 'ai' && form.facts.trim()" class="source-comparison-details">
          <summary class="source-comparison-summary">核对原始事实陈述（点击展开）</summary>
          <div class="source-comparison-body">
            <div class="source-comparison-hint">提示：以下为输入的事实要点原稿，请对照原始输入核对事实、请求、日期和金额。</div>
            <div class="source-facts-content">{{ form.facts }}</div>
          </div>
        </details>

        <!-- Missing Fields Tag Alert -->
        <div
          v-if="previewResult.missing_fields.length > 0"
          class="missing-fields-banner"
          role="note"
        >
          <div class="missing-banner-header">
            <AlertCircle :size="15" aria-hidden="true" />
            <span>待完善要素提示：文书中以下要素未填写，已在草稿中用【待填写】标出：</span>
          </div>
          <div class="missing-tags-list">
            <span
              v-for="field in previewResult.missing_fields"
              :key="field"
              class="missing-field-tag"
            >
              {{ field }}
            </span>
          </div>
        </div>

        <!-- Editable Preview Box -->
        <DocumentExportReview
          :mode="exportMode"
          :title="editedTitle"
          :body="editedBody"
          :source-text="exportSourceText"
          :missing-fields="previewResult.missing_fields"
          :checks="exportReview.checks"
          :requested="exportReview.requested.value"
          :message="exportReview.message.value"
          @change="exportReview.setCheck"
        />
        <div class="preview-editor-box">
          <div class="editor-header-bar">
            <div class="editor-title-wrap">
              <label for="doc-edit-title" class="field-label">文书标题（可直接修改）</label>
              <input
                id="doc-edit-title"
                v-model="editedTitle"
                type="text"
                maxlength="120"
                class="base-input title-editor-input"
              />
            </div>

            <div class="editor-actions-wrap">
              <button
                type="button"
                class="live-button live-button-sm back-edit-btn"
                @click="handleBackToForm"
              >
                <ArrowLeft :size="13" aria-hidden="true" />
                <span>返回修改要素</span>
              </button>

              <!-- Save Version to Current Case -->
              <button
                type="button"
                class="live-button live-button-sm save-version-btn"
                :disabled="workbenchSave.saveBusy.value || isSavedClean"
                title="保存到本咨询已保存文书与分析，最多20份"
                @click="onSaveVersionToCase"
              >
                <Loader2 v-if="workbenchSave.saveBusy.value" :size="13" class="btn-spinner" aria-hidden="true" />
                <Check v-else-if="isSavedClean" :size="13" aria-hidden="true" />
                <BookmarkPlus v-else :size="13" aria-hidden="true" />
                <span>{{ workbenchSave.saveBusy.value ? '正在保存…' : (isSavedClean ? '已保存到本咨询' : '保存到本咨询') }}</span>
              </button>

              <button
                type="button"
                class="live-button live-button-sm copy-btn"
                :class="{ 'is-success': copySuccess }"
                @click="onCopy"
              >
                <Copy :size="13" aria-hidden="true" />
                <span>{{ copySuccess ? '已复制' : '复制全文' }}</span>
              </button>

              <button
                type="button"
                class="live-button live-button-sm download-btn"
                @click="onDownload"
              >
                <Download :size="13" aria-hidden="true" />
                <span>下载 TXT</span>
              </button>

              <button
                type="button"
                class="live-button live-button-sm download-btn"
                :disabled="exportWordBusy"
                title="导出为 Word (.docx) 格式文档"
                @click="onDownloadDocx"
              >
                <Loader2 v-if="exportWordBusy" :size="13" class="btn-spinner" aria-hidden="true" />
                <Download v-else :size="13" aria-hidden="true" />
                <span>{{ exportWordBusy ? '导出中…' : '下载 Word' }}</span>
              </button>
            </div>
          </div>

          <div class="editor-body-wrap">
            <label for="doc-edit-body" class="field-label">文书正文（可直接在此修改）</label>
            <textarea
              id="doc-edit-body"
              v-model="editedBody"
              rows="15"
              class="base-textarea body-editor-textarea"
            ></textarea>
          </div>

          <div class="editor-footer-hint">
            <span>提示：文书可下载或点击「保存到本咨询」存档至工作台。请在核对无误后使用。</span>
          </div>
        </div>
      </div>

      <!-- Action Notices & Errors -->
      <div v-if="notice" class="live-notice feedback-banner" role="status">
        <CheckCircle2 :size="15" aria-hidden="true" />
        <span>{{ notice }}</span>
      </div>

      <div v-if="error" class="live-error feedback-banner" role="alert">
        <AlertCircle :size="15" aria-hidden="true" />
        <span>{{ error }}</span>
      </div>
    </template>

    <!-- Seed Prefill Modal -->
    <Modal
      v-if="seedModalOpen"
      title="核对并引入案件事实"
      role="dialog"
      aria-label="案件事实预填核对"
      :busy="seedLoading"
      @close="seedModalOpen = false"
    >
      <div class="seed-modal-content">
        <p class="seed-modal-desc">
          系统从当前案件对话及已确认事实中整理出以下客观事实要点。预填仅填充到表单供您核对修改，<strong>不会自动生成或覆盖未确认的内容</strong>。
        </p>

        <div v-if="seedLoading" class="seed-loading-box">
          <Loader2 :size="20" class="btn-spinner" aria-hidden="true" />
          <span>正在读取案件事实…</span>
        </div>

        <div v-else-if="seedError" class="feedback-banner error-banner">
          <AlertCircle :size="15" aria-hidden="true" />
          <span>{{ seedError }}</span>
        </div>

        <div v-else-if="seedData" class="seed-preview-card">
          <div v-if="seedData.notice" class="seed-card-notice">
            <Info :size="14" aria-hidden="true" />
            <span>{{ seedData.notice }}</span>
          </div>

          <div class="seed-field-group">
            <label class="seed-field-label">提取的事实描述：</label>
            <div class="seed-field-text">{{ seedData.facts }}</div>
          </div>

          <div v-if="form.facts.trim()" class="seed-dirty-warning">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>注意：表单中已有您输入的事实内容，确认预填将替换现有事实描述。</span>
          </div>
        </div>

        <div class="live-dialog-actions">
          <button
            type="button"
            class="live-button"
            @click="seedModalOpen = false"
          >
            取消
          </button>
          <button
            type="button"
            class="live-button live-primary"
            :disabled="seedLoading || !seedData?.facts"
            @click="applySeed"
          >
            确认预填到表单
          </button>
        </div>
      </div>
    </Modal>

    <!-- Version Recover Confirmation Modal -->
    <Modal
      v-if="recoverModalOpen"
      title="载入历史文书版本？"
      role="dialog"
      aria-label="载入版本确认"
      @close="cancelRecover"
    >
      <div class="discard-modal-body">
        <p>您当前起草中的文书存在未保存的修改。载入历史版本「{{ pendingRecoverVersion?.title }}」将覆盖当前编辑内容，确定继续吗？</p>
        <div class="live-dialog-actions">
          <button
            type="button"
            class="live-button"
            @click="cancelRecover"
          >
            保留当前编辑
          </button>
          <button
            type="button"
            class="live-button live-primary"
            @click="confirmRecover"
          >
            确定载入
          </button>
        </div>
      </div>
    </Modal>

    <!-- Discard Edits Confirmation Modal -->
    <Modal
      v-if="unsavedModalOpen"
      title="存在未保存的文书修改"
      role="dialog"
      aria-label="放弃修改确认"
      @close="cancelDiscard"
    >
      <div class="discard-modal-body">
        <p>您对当前文书草稿进行了在线修改，返回或切换将丢失这些修改。确定放弃未保存的修改吗？</p>
        <div class="live-dialog-actions">
          <button
            type="button"
            class="live-button"
            @click="cancelDiscard"
          >
            继续编辑
          </button>
          <button
            type="button"
            class="live-button live-primary"
            @click="confirmDiscard"
          >
            确定放弃
          </button>
        </div>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.document-draft-tool {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.tool-intro-header {
  margin-bottom: 2px;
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

.draft-short-hint {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background-color: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  flex-wrap: wrap;
}

.hint-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.hint-text {
  flex: 1;
}

.draft-disclaimer-details {
  margin-left: auto;
}

.disclaimer-summary {
  cursor: pointer;
  color: var(--color-primary);
  font-weight: 500;
  user-select: none;
}

.disclaimer-body {
  margin-top: 6px;
  padding: 8px 10px;
  background: #ffffff;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  font-size: 11px;
  line-height: 1.5;
  color: var(--color-text-tertiary);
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

.purpose-selector-bar {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
}

.purpose-bar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.purpose-bar-title {
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
}

.purpose-bar-tip {
  font-size: 11px;
  color: var(--color-text-tertiary, #64748b);
}

.purpose-pill-group {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.purpose-pill-btn {
  padding: 6px 14px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.purpose-pill-btn:hover:not(:disabled) {
  background: var(--color-surface-hover, #f1f4f9);
  color: var(--color-text);
}

.purpose-pill-btn.is-selected {
  background: var(--ink-50, #f2f6fa);
  border-color: var(--ink-300, #93b3d5);
  color: var(--ink-700, #1e3a5f);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.05);
}

.ai-status-purpose {
  font-size: 11px;
  font-weight: 500;
  color: var(--ink-700, #1e3a5f);
  background: var(--ink-50, #f2f6fa);
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid var(--ink-200, #c5d5e6);
}

.template-selector-bar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.template-pill-btn {
  padding: 6px 14px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.template-pill-btn:hover:not(:disabled) {
  background: var(--color-surface-hover, #f1f4f9);
  color: var(--color-text);
}

.template-pill-btn.is-selected {
  background: var(--ink-50, #f2f6fa);
  border-color: var(--ink-300, #93b3d5);
  color: var(--ink-700, #1e3a5f);
  font-weight: 600;
}

.draft-elements-form {
  padding: 16px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 14px;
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
  gap: 8px;
}

.field-header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.seed-btn {
  font-size: 11px;
  color: var(--color-primary);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--ink-50, #f2f6fa);
  border: 1px solid var(--ink-200, #c5d5e6);
}

.seed-btn:hover {
  background: var(--ink-100, #e2ecf5);
}

.field-label {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
}

.field-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
}

.field-sub-hint {
  font-size: 11px;
  color: var(--color-text-tertiary, #64748b);
}

.required-label::after {
  content: ' *';
  color: #dc2626;
}

.char-count {
  font-size: var(--text-xs, 11px);
  color: var(--color-text-tertiary);
}

.char-count.is-limit {
  color: #dc2626;
  font-weight: 600;
}

.base-input,
.base-textarea {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  font-size: var(--text-sm, 13px);
  font-family: inherit;
  box-sizing: border-box;
}

.base-textarea {
  line-height: var(--leading-relaxed, 1.6);
  resize: vertical;
}

.base-input:focus,
.base-textarea:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: 0 0 0 2px var(--color-primary-soft, rgba(30, 58, 95, 0.15));
}

.extra-elements-details {
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  padding: 8px 12px;
  background: var(--color-surface-sunken, #f8fafc);
}

.extra-elements-summary {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-primary);
  cursor: pointer;
  user-select: none;
}

.extra-elements-body {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.tone-selector-section {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: var(--text-xs, 12px);
}

.tone-label {
  color: var(--color-text-secondary);
  font-weight: 500;
}

.tone-options-group {
  display: flex;
  gap: 6px;
}

.tone-pill-btn {
  padding: 4px 10px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  font-size: 11px;
  color: var(--color-text-secondary);
  cursor: pointer;
}

.tone-pill-btn.is-selected {
  background: var(--ink-50, #f2f6fa);
  border-color: var(--ink-300, #93b3d5);
  color: var(--ink-700, #1e3a5f);
  font-weight: 600;
}

.form-actions-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 6px;
}

.draft-template-btn {
  min-width: 120px;
}

.draft-ai-btn {
  min-width: 120px;
}

.active-model-indicator {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  font-size: 11px;
  color: var(--color-text-secondary);
}

.indicator-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #10b981;
}

.indicator-dot.is-custom {
  background: #6366f1;
}

.reset-btn {
  margin-left: auto;
}

.btn-spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

/* Preview view styles */
.draft-preview-view {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ai-mode-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: var(--ink-50, #f2f6fa);
  border: 1px solid var(--ink-200, #c5d5e6);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
}

.ai-status-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ai-status-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 600;
  color: var(--color-primary);
}

.ai-status-model {
  color: var(--color-text-secondary);
}

.ai-status-disclaimer {
  color: var(--color-text-tertiary);
  font-size: 11px;
}

.source-comparison-details {
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  padding: 8px 12px;
  background: var(--color-surface-sunken, #f8fafc);
}

.source-comparison-summary {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-primary, #1e3a5f);
  cursor: pointer;
  user-select: none;
}

.source-comparison-body {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.source-comparison-hint {
  font-size: 11px;
  color: var(--color-text-tertiary, #64748b);
}

.source-facts-content {
  font-size: var(--text-xs, 12px);
  color: var(--color-text, #1e293b);
  line-height: 1.5;
  white-space: pre-wrap;
  max-height: 180px;
  overflow-y: auto;
  padding: 8px 10px;
  background: #ffffff;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
}

.missing-fields-banner {
  padding: 8px 12px;
  background: #fefce8;
  border: 1px solid #fef08a;
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: #854d0e;
}

.missing-banner-header {
  display: flex;
  align-items: center;
  gap: 6px;
}

.missing-tags-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.missing-field-tag {
  padding: 2px 6px;
  background: #fef08a;
  border-radius: 3px;
  font-weight: 500;
}

.preview-editor-box {
  padding: 16px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.editor-header-bar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.editor-title-wrap {
  flex: 1;
  min-width: 200px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.title-editor-input {
  font-weight: 600;
}

.editor-actions-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.save-version-btn {
  background: var(--ink-50, #f2f6fa);
  color: var(--ink-700, #1e3a5f);
  border: 1px solid var(--ink-200, #c5d5e6);
}

.save-version-btn:hover:not(:disabled) {
  background: var(--ink-100, #e2ecf5);
}

.body-editor-textarea {
  font-family: 'Consolas', 'Menlo', 'Monaco', monospace;
  font-size: var(--text-xs, 12px);
  line-height: 1.6;
}

.editor-footer-hint {
  font-size: 11px;
  color: var(--color-text-tertiary);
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

/* Seed modal */
.seed-modal-content {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.seed-modal-desc {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.seed-loading-box {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 24px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs, 12px);
}

.seed-preview-card {
  padding: 12px;
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.seed-card-notice {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--ink-600, #244673);
}

.seed-field-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.seed-field-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.seed-field-text {
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
  line-height: 1.5;
  white-space: pre-wrap;
  max-height: 200px;
  overflow-y: auto;
  padding: 6px 8px;
  background: #ffffff;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
}

.seed-dirty-warning {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: #b45309;
}

@media (max-width: 640px) {
  .form-row-2 {
    grid-template-columns: 1fr;
  }
  .form-actions-bar {
    flex-direction: column;
    align-items: stretch;
  }
  .draft-template-btn,
  .draft-ai-btn,
  .reset-btn {
    width: 100%;
    justify-content: center;
  }
  .reset-btn {
    margin-left: 0;
  }
}

.template-mode-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  background-color: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  flex-wrap: wrap;
}

.template-status-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.template-status-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 12px;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.template-status-info {
  color: var(--color-text-secondary);
  font-size: 11px;
}

.template-status-disclaimer {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

</style>
