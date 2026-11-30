<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  compareDocuments,
  normalizeTextAndCount,
  type DocumentComparisonRequest,
  type DocumentComparisonResponse,
  type DocumentSideInput,
} from '@/api/document-comparison';
import { getSession } from '@/api/http.js';
import type { AttachmentReview } from '@/api/account-types';
import type { CustomProviderRequest, ProviderItem } from '@/api/types';
import Modal from '@/live/Modal.vue';
import ReuseMaterialButton from './ReuseMaterialButton.vue';
import {
  sharedMaterialStore,
  type SharedMaterialSnapshot,
  type SharedMaterialSource,
} from '@/utils/shared-material';
import DocumentComparisonResults from './DocumentComparisonResults.vue';
import { createToolWorkbenchSave } from '@/composables/useToolWorkbenchSave';
import { formatComparisonReportAsText } from '@/api/document-comparison';
import { formatToolError as sharedFormatToolError } from '@/utils/toolHelpers';
import {
  GitCompare,
  RotateCcw,
  Loader2,
  FileText,
  Paperclip,
  ArrowLeft,
  AlertCircle,
  Info,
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
    initialBefore?: { name?: string; text?: string; attachment_id?: string };
    initialAfter?: { name?: string; text?: string; attachment_id?: string };
  }>(),
  {
    userId: null,
    sessionId: null,
    activeModelLabel: '平台默认 (DeepSeek)',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: null,
    activeProvider: null,
    initialBefore: undefined,
    initialAfter: undefined,
  }
);

const emit = defineEmits<{
  'dirty-change': [isDirty: boolean];
  'login-request': [];
  'back-to-skills': [];
}>();

type SourceMode = 'text' | 'attachment';

// Left side (前版)
const beforeName = ref(props.initialBefore?.name || '前版文书');
const beforeMode = ref<SourceMode>(
  props.initialBefore?.attachment_id ? 'attachment' : 'text'
);
const beforeText = ref(props.initialBefore?.text || '');
const beforeAttachmentId = ref<string | null>(
  props.initialBefore?.attachment_id || null
);

// Right side (后版)
const afterName = ref(props.initialAfter?.name || '后版文书');
const afterMode = ref<SourceMode>(
  props.initialAfter?.attachment_id ? 'attachment' : 'text'
);
const afterText = ref(props.initialAfter?.text || '');
const afterAttachmentId = ref<string | null>(
  props.initialAfter?.attachment_id || null
);

// State
const busy = ref(false);
const error = ref('');
const notice = ref('');
const result = ref<DocumentComparisonResponse | null>(null);
const clearModalOpen = ref(false);

// Session attachments
const sessionAttachments = ref<AttachmentReview[]>([]);
const loadingAttachments = ref(false);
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
let requestSeq = 0;
let sourceGen = 0;
let attachmentLoadGen = 0;
let isUnmounted = false;

const isAuthenticated = computed(() => {
  return props.identity === 'account' || props.identity === 'local';
});

const confirmedCaseAttachments = computed(() => {
  return sessionAttachments.value.filter(
    (a) => a.status === 'confirmed' || a.status === 'bound'
  );
});

const beforeStats = computed(() => {
  return normalizeTextAndCount(beforeText.value);
});

const afterStats = computed(() => {
  return normalizeTextAndCount(afterText.value);
});

// Dirty protection covers hidden mode inputs as well
const currentFingerprint = computed(() => {
  return JSON.stringify({
    beforeName: beforeName.value,
    beforeMode: beforeMode.value,
    beforeText: beforeText.value,
    beforeAttachmentId: beforeAttachmentId.value,
    afterName: afterName.value,
    afterMode: afterMode.value,
    afterText: afterText.value,
    afterAttachmentId: afterAttachmentId.value,
    hasResult: Boolean(result.value),
  });
});

const isSavedClean = computed(() => {
  return workbenchSave.isSavedAndClean(currentFingerprint.value);
});

const isDirty = computed(() => {
  const hasBeforeText = beforeText.value.length > 0;
  const hasAfterText = afterText.value.length > 0;
  const hasCustomBeforeName =
    beforeName.value.trim() !== '前版文书' && beforeName.value.trim().length > 0;
  const hasCustomAfterName =
    afterName.value.trim() !== '后版文书' && afterName.value.trim().length > 0;
  const hasBeforeAttachment = Boolean(beforeAttachmentId.value);
  const hasAfterAttachment = Boolean(afterAttachmentId.value);
  const hasResult = result.value !== null;

  const hasContent = (
    hasBeforeText ||
    hasAfterText ||
    hasCustomBeforeName ||
    hasCustomAfterName ||
    hasBeforeAttachment ||
    hasAfterAttachment ||
    hasResult
  );
  if (!hasContent) return false;
  if (workbenchSave.isSavedAndClean(currentFingerprint.value)) {
    return false;
  }
  return true;
});

watch(
  isDirty,
  (val) => {
    emit('dirty-change', val);
  },
  { flush: 'sync' }
);

const canSubmit = computed(() => {
  if (busy.value) return false;

  // Validate before
  if (!beforeName.value.trim() || beforeName.value.trim().length > 120) {
    return false;
  }
  if (beforeMode.value === 'text') {
    if (!beforeText.value || !beforeText.value.trim()) return false;
    const { charCount, lineCount } = beforeStats.value;
    if (charCount > 12000 || lineCount > 500) {
      return false;
    }
  } else {
    if (!beforeAttachmentId.value) return false;
  }

  // Validate after
  if (!afterName.value.trim() || afterName.value.trim().length > 120) {
    return false;
  }
  if (afterMode.value === 'text') {
    if (!afterText.value || !afterText.value.trim()) return false;
    const { charCount, lineCount } = afterStats.value;
    if (charCount > 12000 || lineCount > 500) {
      return false;
    }
  } else {
    if (!afterAttachmentId.value) return false;
  }

  return true;
});

function invalidateCurrentResult() {
  sourceGen++;
  requestSeq++;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  busy.value = false;
  result.value = null;
  error.value = '';
  notice.value = '';
}

function backToEdit() {
  requestSeq++;
  sourceGen++;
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
  beforeName.value = '前版文书';
  beforeText.value = '';
  beforeMode.value = 'text';
  beforeAttachmentId.value = null;

  afterName.value = '后版文书';
  afterText.value = '';
  afterMode.value = 'text';
  afterAttachmentId.value = null;

  clearModalOpen.value = false;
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
  return Boolean(
    beforeText.value.trim() ||
    afterText.value.trim() ||
    beforeAttachmentId.value ||
    afterAttachmentId.value ||
    result.value !== null
  );
});

function applyReusedMaterial(snapshot: SharedMaterialSnapshot) {
  if (busy.value) return;
  if (!snapshot || !snapshot.sources || snapshot.sources.length === 0) return;
  if (snapshot.sources.length > 2) {
    error.value = '文书版本对比仅支持1至2份材料，无法自动导入多份材料，请先选择要对比的两份材料。';
    return;
  }

  const allHaveText = snapshot.sources.every((s) => Boolean(s.text && s.text.trim()));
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

    // 成功导入前先清空两边旧状态并invalidate，再填1或2份；单份时after为空、不能提交。
    invalidateCurrentResult();

    beforeMode.value = 'text';
    beforeName.value = '前版文书';
    beforeText.value = '';
    beforeAttachmentId.value = null;

    afterMode.value = 'text';
    afterName.value = '后版文书';
    afterText.value = '';
    afterAttachmentId.value = null;

    const s0 = snapshot.sources[0];
    if (snapshot.sources.length === 2) {
      const s1 = snapshot.sources[1];
      if (s0 && s1) {
        beforeMode.value = 'text';
        beforeName.value = s0.name || '前版文书';
        beforeText.value = s0.text || '';
        afterMode.value = 'text';
        afterName.value = s1.name || '后版文书';
        afterText.value = s1.text || '';
        notice.value = '已沿用上次两份材料分别填入前版与后版。';
        error.value = '';
        return;
      }
    }
    if (snapshot.sources.length === 1 && s0) {
      beforeMode.value = 'text';
      beforeName.value = s0.name || '前版文书';
      beforeText.value = s0.text || '';
      notice.value = '已沿用上次材料填入前版文书，请录入后版文书进行对比。';
      error.value = '';
      return;
    }
  }

  const allHaveAttachmentId = snapshot.sources.every((s) => Boolean(s.attachmentId));
  if (allHaveAttachmentId) {
    const confirmedAtts = sessionAttachments.value.filter(
      (a) => a.status === 'confirmed' || a.status === 'bound'
    );
    const confirmedMap = new Map(confirmedAtts.map((a) => [a.id, a]));
    const allValid = snapshot.sources.every((s) => confirmedMap.has(s.attachmentId!));
    if (allValid) {
      const src0 = snapshot.sources[0];
      if (src0 && src0.attachmentId) {
        invalidateCurrentResult();

        beforeMode.value = 'attachment';
        beforeName.value =
          src0.name ||
          confirmedMap.get(src0.attachmentId)?.original_name ||
          '前版文书';
        beforeText.value = '';
        beforeAttachmentId.value = src0.attachmentId;

        afterMode.value = 'text';
        afterName.value = '后版文书';
        afterText.value = '';
        afterAttachmentId.value = null;

        if (snapshot.sources.length === 2) {
          const src1 = snapshot.sources[1];
          if (src1 && src1.attachmentId) {
            afterMode.value = 'attachment';
            afterName.value =
              src1.name ||
              confirmedMap.get(src1.attachmentId)?.original_name ||
              '后版文书';
            afterAttachmentId.value = src1.attachmentId;
            notice.value = '已沿用上次两份附件分别填入前版与后版。';
          }
        } else {
          notice.value = '已沿用上次附件填入前版文书，请录入或选择后版文书进行对比。';
        }
        error.value = '';
        return;
      }
    }
  }

  // 验证失败时不得抹旧输入
  error.value = '无法完整映射全部材料，请在原文中精简后再试。';
}

function getRawSources(): SharedMaterialSource[] {
  const sources: SharedMaterialSource[] = [];
  if (beforeMode.value === 'text' && beforeText.value.trim()) {
    sources.push({ name: beforeName.value || '前版文书', text: beforeText.value });
  } else if (beforeMode.value === 'attachment' && beforeAttachmentId.value) {
    const att = sessionAttachments.value.find((a) => a.id === beforeAttachmentId.value);
    sources.push({
      name: beforeName.value || att?.original_name || '前版附件',
      attachmentId: beforeAttachmentId.value,
      text: att?.confirmed_text || undefined,
    });
  }
  if (afterMode.value === 'text' && afterText.value.trim()) {
    sources.push({ name: afterName.value || '后版文书', text: afterText.value });
  } else if (afterMode.value === 'attachment' && afterAttachmentId.value) {
    const att = sessionAttachments.value.find((a) => a.id === afterAttachmentId.value);
    sources.push({
      name: afterName.value || att?.original_name || '后版附件',
      attachmentId: afterAttachmentId.value,
      text: att?.confirmed_text || undefined,
    });
  }
  return sources;
}

async function onSaveToCase() {
  if (workbenchSave.busy.value || !result.value) return;
  error.value = '';
  notice.value = '';

  const rawTitle = `文书比对报告: ${beforeName.value || '前版'} vs ${afterName.value || '后版'}`;
  const title = rawTitle.slice(0, 80);
  const lines: string[] = [];
  lines.push('【文书版本比对报告】');
  lines.push(`【比对对象】${beforeName.value} vs ${afterName.value}`);
  lines.push(`【前版来源】${beforeMode.value === 'text' ? '输入文本' : '案件附件'}`);
  lines.push(`【后版来源】${afterMode.value === 'text' ? '输入文本' : '案件附件'}`);
  lines.push('【免责提示】本报告由文档逐行比对生成，仅供版本差异梳理参考，不构成已确认事实，不会自动作为事实发送。');
  lines.push('');
  lines.push(formatComparisonReportAsText(result.value));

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

async function loadSessionAttachments() {
  const thisGen = ++attachmentLoadGen;
  const targetSid = props.sessionId;
  const targetIdentity = props.identity;
  const targetUserId = props.userId;
  const targetCompGen = props.generation;

  if (!targetSid || !isAuthenticated.value) {
    sessionAttachments.value = [];
    beforeAttachmentId.value = null;
    afterAttachmentId.value = null;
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

async function startComparison() {
  if (!canSubmit.value) return;

  error.value = '';
  notice.value = '';
  busy.value = true;

  const controller = new AbortController();
  activeAbortController = controller;

  const thisSeq = ++requestSeq;
  const thisSourceGen = sourceGen;
  const captureBeforeMode = beforeMode.value;
  const captureAfterMode = afterMode.value;
  const compGen = props.generation;
  const currentIdentity = props.identity;
  const currentUserId = props.userId;
  const currentSid = props.sessionId;

  let beforePayload: DocumentSideInput;
  if (beforeMode.value === 'text') {
    beforePayload = {
      name: beforeName.value.trim(),
      text: beforeStats.value.normalized,
    };
  } else {
    beforePayload = {
      name: beforeName.value.trim(),
      attachment_id: beforeAttachmentId.value!,
    };
  }

  let afterPayload: DocumentSideInput;
  if (afterMode.value === 'text') {
    afterPayload = {
      name: afterName.value.trim(),
      text: afterStats.value.normalized,
    };
  } else {
    afterPayload = {
      name: afterName.value.trim(),
      attachment_id: afterAttachmentId.value!,
    };
  }

  const payload: DocumentComparisonRequest = {
    before: beforePayload,
    after: afterPayload,
  };

  try {
    const res = await compareDocuments(payload, controller.signal);

    if (
      !isUnmounted &&
      thisSeq === requestSeq &&
      thisSourceGen === sourceGen &&
      captureBeforeMode === beforeMode.value &&
      captureAfterMode === afterMode.value &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid
    ) {
      result.value = res;
      notice.value = res.notice || '文书版本对比完成。';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (
      !isUnmounted &&
      thisSeq === requestSeq &&
      thisSourceGen === sourceGen &&
      captureBeforeMode === beforeMode.value &&
      captureAfterMode === afterMode.value &&
      compGen === props.generation &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid
    ) {
      // Inputs are intentionally preserved on error
      result.value = null;
      error.value = formatToolError(err, '文书比对执行失败，请稍后重试。');
    }
  } finally {
    if (!isUnmounted && thisSeq === requestSeq) {
      busy.value = false;
      activeAbortController = null;
    }
  }
}

// Watch identity, case session, generation changes to reset
watch(
  [
    () => props.generation,
    () => props.identity,
    () => props.userId,
    () => props.sessionId,
  ],
  () => {
    reset();
    if (
      beforeMode.value === 'attachment' ||
      afterMode.value === 'attachment'
    ) {
      loadSessionAttachments();
    }
  },
  { flush: 'sync' }
);

// Input changes invalidate old result and cancel inflight
watch(
  [
    beforeText,
    afterText,
    beforeName,
    afterName,
    beforeAttachmentId,
    afterAttachmentId,
  ],
  () => {
    if (result.value !== null || busy.value) {
      invalidateCurrentResult();
    }
  },
  { flush: 'sync' }
);

// Mode changes invalidate old result and load attachments if entering attachment mode
watch(
  beforeMode,
  (newMode) => {
    invalidateCurrentResult();
    if (newMode === 'attachment') {
      loadSessionAttachments();
    }
  },
  { flush: 'sync' }
);

watch(
  afterMode,
  (newMode) => {
    invalidateCurrentResult();
    if (newMode === 'attachment') {
      loadSessionAttachments();
    }
  },
  { flush: 'sync' }
);

onMounted(() => {
  if (
    beforeMode.value === 'attachment' ||
    afterMode.value === 'attachment'
  ) {
    loadSessionAttachments();
  }
});

onBeforeUnmount(() => {
  isUnmounted = true;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
});

defineExpose({
  isDirty: () => isDirty.value,
  reset,
  getRawSources,
  hasExistingContent,
  applyReusedMaterial,
  backToEdit,
  startComparison,
  beforeName,
  beforeMode,
  beforeText,
  beforeAttachmentId,
  afterName,
  afterMode,
  afterText,
  afterAttachmentId,
  busy,
  error,
  notice,
  result,
  canSubmit,
  loadSessionAttachments,
  workbenchSave,
  onSaveToCase,
});
</script>

<template>
  <div
    class="document-comparison-tool"
    role="region"
    aria-label="文书版本对比工具"
  >
    <!-- Results View -->
    <DocumentComparisonResults
      v-if="result"
      :result="result"
      :before-name="beforeName"
      :after-name="afterName"
      :save-busy="workbenchSave.busy.value"
      :is-saved="isSavedClean"
      @back-to-edit="backToEdit"
      @request-reset="requestClear"
      @save-to-case="onSaveToCase"
    />

    <!-- Input Form View -->
    <div v-else class="compare-form-container">
      <!-- Header -->
      <header class="compare-header">
        <div class="header-top-row">
          <div class="header-left">
            <button
              type="button"
              class="live-button live-button-sm back-skills-btn"
              aria-label="返回技能目录"
              @click="emit('back-to-skills')"
            >
              <ArrowLeft :size="15" aria-hidden="true" />
              <span>技能目录</span>
            </button>

            <div class="tool-badge">
              <GitCompare :size="14" class="badge-icon" aria-hidden="true" />
              <span>文书版本对比</span>
            </div>
            <span class="tool-rule-chip">本地比对 / 免AI</span>
          </div>
        </div>

        <h2 class="tool-main-title">文书版本对比</h2>
        <p class="tool-subtitle">
          将合同、协议、通知或草稿的前后文本逐行比对，清晰呈现新增、删除与修改，提供真实行号与变更跳转。确定性比对，无需调用AI模型，不消耗额度。
        </p>
      </header>

      <!-- Comparison Inputs Grid: Desktop side-by-side, mobile stacked -->
      <div class="compare-inputs-grid">
        <!-- Before Panel -->
        <section
          class="compare-side-panel before-panel"
          role="region"
          aria-label="前版输入"
        >
          <div class="panel-header">
            <div class="panel-header-left">
              <h3 class="panel-title">前版文书 (基准版本)</h3>
            </div>
            <div class="mode-segmented-toggle" role="group" aria-label="前版来源模式">
              <button
                type="button"
                class="mode-toggle-btn"
                :class="{ 'is-active': beforeMode === 'text' }"
                @click="beforeMode = 'text'"
              >
                <FileText :size="13" aria-hidden="true" />
                <span>粘贴文本</span>
              </button>
              <button
                type="button"
                class="mode-toggle-btn"
                :class="{ 'is-active': beforeMode === 'attachment' }"
                @click="beforeMode = 'attachment'"
              >
                <Paperclip :size="13" aria-hidden="true" />
                <span>案件附件</span>
              </button>
            </div>
          </div>

          <!-- Document Name Input -->
          <div class="field-group">
            <label for="compare-before-name" class="field-label">前版文书名称：</label>
            <input
              id="compare-before-name"
              v-model="beforeName"
              type="text"
              maxlength="120"
              class="live-input name-input"
              placeholder="例如：租赁合同初稿"
              aria-label="前版文书名称"
            />
          </div>

          <!-- Mode: Textarea -->
          <div v-if="beforeMode === 'text'" class="field-group text-group">
            <div class="field-label-row">
              <label for="compare-before-text" class="field-label">前版正文文本：</label>
              <span class="char-count-hint" :class="{ 'is-limit-warning': beforeStats.charCount > 12000 || beforeStats.lineCount > 500 }">
                {{ beforeStats.charCount }} 字 / {{ beforeStats.lineCount }} 行 (上限 12,000字 / 500行)
              </span>
            </div>
            <textarea
              id="compare-before-text"
              v-model="beforeText"
              rows="14"
              class="live-textarea compare-textarea"
              placeholder="在此粘贴前版文书正文内容，空格与空行将完整保留…"
              aria-label="前版正文文本"
            ></textarea>
          </div>

          <!-- Mode: Attachment Selection -->
          <div v-else class="field-group attachment-group">
            <div class="field-label-row">
              <span class="field-label">选择当前案件确认附件：</span>
            </div>

            <div v-if="!isAuthenticated" class="attachment-login-prompt">
              <p>从案件附件选择文书需先登录账户并进入案件。</p>
              <button
                type="button"
                class="live-button live-button-sm login-prompt-btn"
                @click="emit('login-request')"
              >
                立即登录
              </button>
            </div>

            <div v-else-if="!sessionId" class="attachment-login-prompt">
              <p>当前未进入案件咨询会话。请在左侧选择或新建咨询案件以导入附件。</p>
            </div>

            <div v-else-if="loadingAttachments" class="attachment-loading">
              <Loader2 :size="16" class="spin" aria-hidden="true" />
              <span>正在读取案件附件…</span>
            </div>

            <div v-else-if="confirmedCaseAttachments.length === 0" class="attachment-empty">
              <Info :size="15" aria-hidden="true" />
              <p>
                当前案件暂无已核对确认的附件（原始文件不能直接进行PDF版式比对，须在案件中完成文字核对确认后方可比对）。
              </p>
            </div>

            <div v-else class="attachment-options-list" role="radiogroup" aria-label="前版附件选择">
              <label
                v-for="att in confirmedCaseAttachments"
                :key="'before-att-' + att.id"
                class="attachment-option-card"
                :class="{ 'is-selected': beforeAttachmentId === att.id }"
              >
                <input
                  v-model="beforeAttachmentId"
                  type="radio"
                  name="before-attachment-choice"
                  :value="att.id"
                  class="attachment-radio"
                />
                <div class="option-info">
                  <span class="att-filename">{{ att.original_name }}</span>
                  <span class="att-meta-chip">
                    已确认文字 · {{ att.page_count ? att.page_count + '页' : '文书' }}
                  </span>
                </div>
              </label>
            </div>
          </div>
        </section>

        <!-- After Panel -->
        <section
          class="compare-side-panel after-panel"
          role="region"
          aria-label="后版输入"
        >
          <div class="panel-header">
            <div class="panel-header-left">
              <h3 class="panel-title">后版文书 (修改版本)</h3>
            </div>
            <div class="mode-segmented-toggle" role="group" aria-label="后版来源模式">
              <button
                type="button"
                class="mode-toggle-btn"
                :class="{ 'is-active': afterMode === 'text' }"
                @click="afterMode = 'text'"
              >
                <FileText :size="13" aria-hidden="true" />
                <span>粘贴文本</span>
              </button>
              <button
                type="button"
                class="mode-toggle-btn"
                :class="{ 'is-active': afterMode === 'attachment' }"
                @click="afterMode = 'attachment'"
              >
                <Paperclip :size="13" aria-hidden="true" />
                <span>案件附件</span>
              </button>
            </div>
          </div>

          <!-- Document Name Input -->
          <div class="field-group">
            <label for="compare-after-name" class="field-label">后版文书名称：</label>
            <input
              id="compare-after-name"
              v-model="afterName"
              type="text"
              maxlength="120"
              class="live-input name-input"
              placeholder="例如：租赁合同修改稿"
              aria-label="后版文书名称"
            />
          </div>

          <!-- Mode: Textarea -->
          <div v-if="afterMode === 'text'" class="field-group text-group">
            <div class="field-label-row">
              <label for="compare-after-text" class="field-label">后版正文文本：</label>
              <span class="char-count-hint" :class="{ 'is-limit-warning': afterStats.charCount > 12000 || afterStats.lineCount > 500 }">
                {{ afterStats.charCount }} 字 / {{ afterStats.lineCount }} 行 (上限 12,000字 / 500行)
              </span>
            </div>
            <textarea
              id="compare-after-text"
              v-model="afterText"
              rows="14"
              class="live-textarea compare-textarea"
              placeholder="在此粘贴后版修改文书正文内容，空格与空行将完整保留…"
              aria-label="后版正文文本"
            ></textarea>
          </div>

          <!-- Mode: Attachment Selection -->
          <div v-else class="field-group attachment-group">
            <div class="field-label-row">
              <span class="field-label">选择当前案件确认附件：</span>
            </div>

            <div v-if="!isAuthenticated" class="attachment-login-prompt">
              <p>从案件附件选择文书需先登录账户并进入案件。</p>
              <button
                type="button"
                class="live-button live-button-sm login-prompt-btn"
                @click="emit('login-request')"
              >
                立即登录
              </button>
            </div>

            <div v-else-if="!sessionId" class="attachment-login-prompt">
              <p>当前未进入案件咨询会话。请在左侧选择或新建咨询案件以导入附件。</p>
            </div>

            <div v-else-if="loadingAttachments" class="attachment-loading">
              <Loader2 :size="16" class="spin" aria-hidden="true" />
              <span>正在读取案件附件…</span>
            </div>

            <div v-else-if="confirmedCaseAttachments.length === 0" class="attachment-empty">
              <Info :size="15" aria-hidden="true" />
              <p>
                当前案件暂无已核对确认的附件（原始文件不能直接进行PDF版式比对，须在案件中完成文字核对确认后方可比对）。
              </p>
            </div>

            <div v-else class="attachment-options-list" role="radiogroup" aria-label="后版附件选择">
              <label
                v-for="att in confirmedCaseAttachments"
                :key="'after-att-' + att.id"
                class="attachment-option-card"
                :class="{ 'is-selected': afterAttachmentId === att.id }"
              >
                <input
                  v-model="afterAttachmentId"
                  type="radio"
                  name="after-attachment-choice"
                  :value="att.id"
                  class="attachment-radio"
                />
                <div class="option-info">
                  <span class="att-filename">{{ att.original_name }}</span>
                  <span class="att-meta-chip">
                    已确认文字 · {{ att.page_count ? att.page_count + '页' : '文书' }}
                  </span>
                </div>
              </label>
            </div>
          </div>
        </section>
      </div>

      <!-- Action Footer -->
      <footer class="compare-action-footer">
        <div class="footer-left">
          <ReuseMaterialButton
            :identity="identity"
            :user-id="userId"
            :session-id="sessionId"
            :generation="generation"
            :has-existing-content="hasExistingContent"
            :busy="busy"
            @reuse="applyReusedMaterial"
          />
          <button
            type="button"
            class="live-button live-button-sm reset-all-btn"
            aria-label="清空重置"
            @click="requestClear"
          >
            <RotateCcw :size="14" aria-hidden="true" />
            <span>清空内容</span>
          </button>

          <span class="rule-hint-text">
            确定性比对 · 免AI额度 · 两侧各上限 12,000 字 / 500 行 · 变更块上限 200
          </span>
        </div>

        <div class="footer-right">
          <div v-if="error" class="error-msg-pill" role="alert">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>{{ error }}</span>
          </div>

          <button
            type="button"
            class="live-button live-primary start-compare-btn"
            :disabled="!canSubmit || busy"
            aria-label="开始对比"
            @click="startComparison"
          >
            <Loader2 v-if="busy" class="spin" :size="16" aria-hidden="true" />
            <GitCompare v-else :size="16" aria-hidden="true" />
            <span>{{ busy ? '正在比对…' : '开始对比' }}</span>
          </button>
        </div>
      </footer>
    </div>

    <!-- Confirm Clear Modal -->
    <Modal
      v-if="clearModalOpen"
      title="确认清空内容"
      @close="clearModalOpen = false"
    >
      <p>确定要清空当前输入的前后版本文书名称、正文文本与附件选择吗？</p>
      <div class="live-modal-actions">
        <button
          type="button"
          class="live-button"
          @click="clearModalOpen = false"
        >
          取消
        </button>
        <button
          type="button"
          class="live-button live-primary"
          @click="confirmClear"
        >
          确定清空
        </button>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.document-comparison-tool {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  box-sizing: border-box;
}

.compare-form-container {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
}

.compare-header {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.header-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.back-skills-btn {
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

.tool-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  background: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-xs);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  font-weight: 500;
}

.badge-icon {
  color: var(--color-text-secondary);
}

.tool-rule-chip {
  display: inline-block;
  padding: 2px 8px;
  background: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-xs);
  font-size: 11px;
  color: var(--color-text-tertiary);
  font-weight: 500;
}

.tool-main-title {
  margin: 0;
  font-size: var(--text-xl, 20px);
  font-weight: 600;
  color: var(--color-text);
}

.tool-subtitle {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.compare-inputs-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  min-width: 0;
}

.compare-side-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  min-width: 0;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--color-border);
}

.panel-title {
  margin: 0;
  font-size: var(--text-base, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.mode-segmented-toggle {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  background: var(--color-surface-sunken);
  border-radius: 6px;
  gap: 2px;
}

.mode-toggle-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border: none;
  background: transparent;
  border-radius: 4px;
  font-size: 12px;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.mode-toggle-btn.is-active {
  background: var(--color-surface);
  color: var(--color-text);
  font-weight: 500;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.05);
}

.field-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px;
}

.field-label {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
}

.char-count-hint {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.is-limit-warning {
  color: var(--color-danger);
  font-weight: 600;
}

.name-input {
  width: 100%;
  height: 36px;
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm);
  box-sizing: border-box;
  transition: border-color var(--duration-fast);
}
.name-input:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}
.name-input:focus-visible {
  outline: 2px solid transparent;
  border-color: var(--color-primary);
  box-shadow: var(--focus-ring);
}

.compare-textarea {
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  box-sizing: border-box;
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  resize: vertical;
  transition: border-color var(--duration-fast);
}
.compare-textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}
.compare-textarea:focus-visible {
  outline: 2px solid transparent;
  border-color: var(--color-primary);
  box-shadow: var(--focus-ring);
}

.attachment-login-prompt,
.attachment-empty,
.attachment-loading {
  padding: 24px 16px;
  text-align: center;
  background: var(--color-surface-subtle);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-sm, 6px);
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.login-prompt-btn {
  margin-top: 4px;
}

.attachment-options-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 320px;
  overflow-y: auto;
}

.attachment-option-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
  background: var(--color-surface);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.attachment-option-card:hover {
  border-color: var(--color-border-strong);
  background: var(--color-surface-subtle);
}

.attachment-option-card.is-selected {
  border-color: var(--color-primary);
  background: var(--color-surface-subtle);
}

.attachment-radio {
  cursor: pointer;
}

.option-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.att-filename {
  font-size: var(--text-sm, 13px);
  font-weight: 500;
  color: var(--color-text);
}

.att-meta-chip {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.compare-action-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 14px 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
}

.footer-left,
.footer-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.rule-hint-text {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.error-msg-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  color: var(--color-danger-text);
}

@media (max-width: 768px) {
  .compare-inputs-grid {
    grid-template-columns: 1fr;
  }
}

.live-modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 18px;
}
</style>
