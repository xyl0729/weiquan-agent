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
} from '@/api/tools';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
import Modal from '@/live/Modal.vue';
import {
  FileEdit,
  RotateCcw,
  Copy,
  Download,
  AlertCircle,
  CheckCircle2,
  Loader2,
  FileQuestion,
  ArrowLeft,
  Info,
  Sparkles,
  FileText,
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
  }>(),
  {
    userId: null,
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
}>();

const selectedKind = ref<DocumentKind>('refund_request');
const selectedTone = ref<DocumentTone>('plain');

const form = reactive({
  facts: '',
  sender: '',
  recipient: '',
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
const generationMode = ref<'template' | 'ai'>('template');
const aiMetadata = ref<{ provider_id: string; model: string; total_tokens: number } | null>(null);

const editedTitle = ref('');
const editedBody = ref('');
const copySuccess = ref(false);

const unsavedModalOpen = ref(false);
const pendingDiscardAction = ref<(() => void) | null>(null);

let activeAbortController: AbortController | null = null;
let draftGen = 0;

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

const isDirty = computed(() => {
  const hasFormContent = Boolean(
    form.facts.trim() ||
    form.sender.trim() ||
    form.recipient.trim() ||
    form.subject.trim() ||
    form.request.trim() ||
    form.amount.trim() ||
    form.deadline.trim() ||
    form.date.trim()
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
        requestPlaceholder: '请求对方于指定期限内全额原路退还款项…',
      };
    case 'payment_notice':
      return {
        title: '催款通知',
        desc: '适用于劳务报酬结算、借贷催缴、欠款逾期催告等场景。',
        subjectPlaceholder: '关于尽快结清劳务报酬/欠付款项的催促通知',
        requestPlaceholder: '请对方核对确认并立即足额结清上述款项…',
      };
    case 'factual_statement':
      return {
        title: '情况说明',
        desc: '适用于向消协、监管部门、平台调解客观陈述事实与诉求。',
        subjectPlaceholder: '关于某消费/合同纠纷事件的客观情况说明',
        requestPlaceholder: '请求相关机构介入调处或促请对方依法履行责任…',
      };
    case 'complaint_letter':
      return {
        title: '投诉申请',
        desc: '适用于向行政主管部门、消协、行业监管平台提交正式投诉与查处申请。',
        subjectPlaceholder: '关于请求依法查处某某公司违规行为的投诉申请',
        requestPlaceholder: '请求主管部门依法调查并责令对方退赔、纠正违规行为并通报处理…',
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
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  draftGen++;
  if (previewResult.value && hasPreviewEdits.value) {
    pendingDiscardAction.value = () => {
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
  }
}

function handleBackToForm() {
  if (previewResult.value && hasPreviewEdits.value) {
    pendingDiscardAction.value = () => {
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
}

function requestReset() {
  if (previewResult.value && hasPreviewEdits.value) {
    pendingDiscardAction.value = () => {
      reset();
    };
    unsavedModalOpen.value = true;
    return;
  }
  reset();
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
  if (!form.facts.trim()) {
    error.value = '事实经过为必填项。';
    return;
  }
  if (form.facts.trim().length > 4000) {
    error.value = '事实经过最多 4,000 字，请适当精简。';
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
      aiMetadata.value = {
        provider_id: res.provider_id,
        model: res.model,
        total_tokens: res.usage?.total_tokens ?? 0,
      };
      editedTitle.value = res.title;
      editedBody.value = res.body;
      notice.value = res.notice || 'AI智能起草已完成，请核对。';

      // 成功当前请求才更新，平台错误保持之前值，BYOK不误扣平台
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
      if (err?.status === 401) {
        emit('login-request');
      }
      error.value = err?.userMessage || err?.message || 'AI文书起草失败，请稍后重试。';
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
  const fullText = formatDocumentAsText(editedTitle.value, editedBody.value);
  const ok = await copyTextToClipboard(fullText);
  if (ok) {
    copySuccess.value = true;
    notice.value = '文书草稿已复制到剪贴板。';
    setTimeout(() => {
      copySuccess.value = false;
    }, 2500);
  } else {
    error.value = '复制失败，请手动选中文本复制。';
  }
}

function onDownload() {
  const filename = generateSafeDownloadFilename('legal-document');
  const fullText = formatDocumentAsText(editedTitle.value, editedBody.value);
  downloadTextFile(filename, fullText);
  notice.value = `文书草稿已成功下载为 ${filename}。`;
}

function reset() {
  draftGen++;
  loading.value = false;
  loadingAction.value = null;
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  form.facts = '';
  form.sender = '';
  form.recipient = '';
  form.subject = '';
  form.request = '';
  form.amount = '';
  form.deadline = '';
  form.date = '';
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
}

// Watch identity, userId, or generation: clears sensitive user data
watch(
  [
    () => props.generation,
    () => props.identity,
    () => props.userId,
  ],
  () => {
    reset();
  }
);

// Compute stable model configuration tuple to track genuine model/profile changes without watching object identity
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
  // Cancel pending request and invalidate generation, but PRESERVE form and edits!
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  draftGen++;
  loading.value = false;
  loadingAction.value = null;
});

onBeforeUnmount(() => {
  reset();
});

defineExpose({
  isDirty,
  reset,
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
      <span class="hint-text">本工具不保存文书数据，生成后请及时下载保存。</span>
      <details class="draft-disclaimer-details">
        <summary class="disclaimer-summary">说明与声明</summary>
        <div class="disclaimer-body">
          <p>文书数据不保存在服务器或浏览器缓存中，仅保存在当前页面内存。关闭或刷新将清空，请在生成后及时下载保存。本文书草稿仅供个人维权参考，不具有律师函或司法裁判文书效力。</p>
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
              <span class="char-count" :class="{ 'is-limit': form.facts.length > 4000 }">
                {{ form.facts.length }} / 4,000 字
              </span>
            </div>
            <textarea
              id="draft-facts"
              v-model="form.facts"
              rows="5"
              class="base-textarea"
              maxlength="4000"
              placeholder="例如：本人于2026年3月1日与对方签订租房合同并交纳押金3000元。合同于9月30日正常到期，房屋已验收合格无损坏，但对方至今以各种借口拒绝退还押金…"
              :disabled="loading"
            ></textarea>
          </div>

          <!-- Folded Optional Elements Details -->
          <details class="extra-elements-details">
            <summary class="extra-elements-summary">补充文书要素（可选）</summary>
            <div class="extra-elements-body">
              <!-- Dual Parties: Sender & Recipient -->
              <div class="form-row-2">
                <div class="form-field">
                  <label for="draft-sender" class="field-label">申请人 / 发件人姓名或名称</label>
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
                  <label for="draft-recipient" class="field-label">相对人 / 收件人姓名或主体名称</label>
                  <input
                    id="draft-recipient"
                    v-model="form.recipient"
                    type="text"
                    maxlength="120"
                    class="base-input"
                    placeholder="如：某某租赁有限公司 / 李四"
                    :disabled="loading"
                  />
                </div>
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
                  <label for="draft-amount" class="field-label">涉及金额（若适用）</label>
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

              <!-- Request Details -->
              <div class="form-field full-field">
                <div class="field-header-row">
                  <label for="draft-request" class="field-label">具体诉求或希望解决的方式</label>
                  <span class="char-count">{{ form.request.length }} / 2,000 字</span>
                </div>
                <textarea
                  id="draft-request"
                  v-model="form.request"
                  rows="2"
                  class="base-textarea"
                  maxlength="2000"
                  :placeholder="templateInfo.requestPlaceholder"
                  :disabled="loading"
                ></textarea>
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
          </div>
          <span class="ai-status-disclaimer">· AI起草内容仅供参考，请核对法律事实后再行使用</span>
        </div>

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
            <span>提示：文书内容仅存储在当前页面内存中，刷新将重置。请在核对无误后下载或复制保存。</span>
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
        <div class="modal-actions-row">
          <button
            type="button"
            class="live-button"
            @click="cancelDiscard"
          >
            继续编辑
          </button>
          <button
            type="button"
            class="live-button live-button-danger"
            @click="confirmDiscard"
          >
            放弃修改并继续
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
  min-width: 220px;
}

.draft-disclaimer-details {
  font-size: 11px;
}

.disclaimer-summary {
  cursor: pointer;
  color: var(--color-primary);
  font-weight: 500;
}

.disclaimer-summary:hover {
  text-decoration: underline;
}

.disclaimer-body {
  margin-top: 6px;
  padding: 6px 8px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
}

.disclaimer-body p {
  margin: 0;
}

.auth-required-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 48px 24px;
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
  text-align: center;
}

.auth-card-icon {
  color: var(--color-text-tertiary);
  margin-bottom: 14px;
}

.auth-card-title {
  margin: 0 0 8px 0;
  font-size: var(--text-base, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.auth-card-desc {
  margin: 0 0 16px 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  max-width: 360px;
  line-height: 1.5;
}

/* Template Selector Bar */
.template-selector-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 4px;
}

.template-pill-btn {
  display: inline-flex;
  align-items: center;
  padding: 6px 14px;
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 20px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.template-pill-btn:hover:not(:disabled) {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.template-pill-btn.is-selected {
  background-color: var(--color-primary, #1e3a5f);
  border-color: var(--color-primary, #1e3a5f);
  color: #ffffff;
}

.template-pill-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.draft-elements-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

@media (max-width: 640px) {
  .form-row-2 {
    grid-template-columns: 1fr;
  }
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

.required-label::after {
  content: ' *';
  color: var(--color-status-escalate, #dc2626);
}

.char-count {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.char-count.is-limit {
  color: var(--color-status-escalate, #dc2626);
  font-weight: 600;
}

.base-input {
  width: 100%;
  height: 36px;
  padding: 6px 12px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  font-size: var(--text-sm, 13px);
  box-sizing: border-box;
}

.base-input:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: 0 0 0 2px var(--color-primary-soft, rgba(30, 58, 95, 0.15));
}

.base-textarea {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  font-size: var(--text-sm, 13px);
  line-height: 1.5;
  box-sizing: border-box;
  font-family: inherit;
  resize: vertical;
}

.base-textarea:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: 0 0 0 2px var(--color-primary-soft, rgba(30, 58, 95, 0.15));
}

.extra-elements-details {
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  padding: 8px 12px;
  background-color: var(--color-surface-sunken, #f8fafc);
}

.extra-elements-summary {
  cursor: pointer;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-primary);
  user-select: none;
}

.extra-elements-summary:hover {
  text-decoration: underline;
}

.extra-elements-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--color-border, #e2e6ed);
}

/* Tone Selector Section */
.tone-selector-section {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 0;
  flex-wrap: wrap;
}

.tone-label {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
}

.tone-options-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.tone-pill-btn {
  padding: 4px 10px;
  font-size: 11px;
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.tone-pill-btn:hover {
  background: #ffffff;
  color: var(--color-text);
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
  gap: 10px;
  margin-top: 6px;
  flex-wrap: wrap;
}

.draft-template-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  font-size: 13px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  color: var(--color-text);
}

.draft-template-btn:hover:not(:disabled) {
  border-color: var(--ink-300, #93b3d5);
  background: var(--color-surface-hover, #f1f4f9);
}

.draft-ai-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 16px;
  font-size: 13px;
  font-weight: 600;
  background: var(--color-primary, #1e3a5f);
  color: #ffffff;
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
  color: var(--color-text-tertiary);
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

.btn-spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
}

.feedback-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: var(--text-sm, 13px);
}

/* Preview View Styling */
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
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  font-size: 12px;
  color: var(--color-text-secondary);
  flex-wrap: wrap;
  gap: 6px;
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
  padding: 2px 8px;
  background: var(--ink-50, #f2f6fa);
  border: 1px solid var(--ink-300, #93b3d5);
  border-radius: 4px;
  color: var(--ink-700, #1e3a5f);
  font-weight: 600;
  font-size: 11px;
}

.ai-status-model {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.ai-status-disclaimer {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.missing-fields-banner {
  padding: 10px 14px;
  background-color: #fffbeb;
  border: 1px solid #fef3c7;
  border-left: 3px solid #f59e0b;
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  color: #92400e;
}

.missing-banner-header {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 500;
  margin-bottom: 6px;
}

.missing-tags-list {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.missing-field-tag {
  background-color: #ffffff;
  border: 1px solid #fcd34d;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 11px;
}

.preview-editor-box {
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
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
  min-width: 240px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.title-editor-input {
  font-weight: 600;
  font-size: var(--text-base, 14px);
}

.editor-actions-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.copy-btn.is-success {
  color: #065f46;
  border-color: #6ee7b7;
  background-color: #ecfdf5;
}

.editor-body-wrap {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.body-editor-textarea {
  font-family: inherit;
  line-height: var(--leading-relaxed, 1.65);
}

.editor-footer-hint {
  font-size: 11px;
  color: var(--color-text-tertiary);
  line-height: 1.5;
}

.discard-modal-body {
  padding: 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.discard-modal-body p {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text);
  line-height: 1.5;
}

.modal-actions-row {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

@media (max-width: 480px) {
  .form-actions-bar {
    flex-direction: column;
    align-items: stretch;
  }
  .draft-template-btn, .draft-ai-btn {
    width: 100%;
    justify-content: center;
  }
  .reset-btn {
    margin-left: 0;
    width: 100%;
    justify-content: center;
  }
  .editor-header-bar {
    flex-direction: column;
    align-items: stretch;
  }
  .editor-actions-wrap {
    justify-content: flex-start;
  }
}
</style>
