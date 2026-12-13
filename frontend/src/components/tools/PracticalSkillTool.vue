<script setup lang="ts">
import PiiMaskActions from '@/components/PiiMaskActions.vue';
import { activeToolSessionId } from '@/api/tool-case';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  analyzePracticalSkill,
  PRACTICAL_SKILL_NAMES,
  type PracticalSkillId,
  type PracticalSkillResponse,
  type PracticalSkillRequest,
} from '@/api/practical-skills';
import { countParagraphs } from '@/api/practical-skills';
import { getSession } from '@/api/http.js';
import type { AttachmentReview } from '@/api/account-types';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
import Modal from '@/live/Modal.vue';
import { createToolWorkbenchSave } from '@/composables/useToolWorkbenchSave';
import { formatSkillAsText } from '@/api/practical-skills';
import PracticalSkillResults from './PracticalSkillResults.vue';
import ReuseMaterialButton from './ReuseMaterialButton.vue';
import {
  sharedMaterialStore,
  type SharedMaterialSnapshot,
  type SharedMaterialSource,
} from '@/utils/shared-material';
import {
  LayoutGrid,
  AlertCircle,
  RotateCcw,
  Loader2,
  Plus,
  Trash2,
  FileCheck,
  FileText,
  ArrowLeft,
  Info,
  CalendarClock,
  Target,
  FileQuestion,
  MessageSquareReply,
  Handshake,
} from 'lucide-vue-next';

interface CardInput {
  id: string;
  name: string;
  text: string;
}

const PRACTICAL_SKILL_META: Record<
  PracticalSkillId,
  {
    title: string;
    description: string;
    badge: string;
    actionLabel: string;
    placeholderFocus: string;
  }
> = {
  timeline: {
    title: '事件时间线',
    description:
      '把零散材料中的事件经过、聊天记录与合同履约梳理成有原文出处的时间线，标出单方陈述与待核对事项。',
    badge: '时间线梳理',
    actionLabel: '开始整理时间线',
    placeholderFocus:
      '例如：重点整理双方何时初次沟通、何时转账、何时发生争议…（可选，最多500字）',
  },
  issues: {
    title: '争议焦点提炼',
    description:
      '梳理各方说法差异、合同履行分歧与核心争议问题，提供待核实事实与核对建议。',
    badge: '焦点提炼',
    actionLabel: '开始提炼争议焦点',
    placeholderFocus:
      '例如：重点审查双方在质保期、扣款理由与退款金额上的争议…（可选，最多500字）',
  },
  'evidence-gaps': {
    title: '证据缺口检查',
    description:
      '对照维权诉求检查已有线索、缺少的关键证据材料、拟证明目的与取证建议。',
    badge: '证据缺口',
    actionLabel: '开始检查证据缺口',
    placeholderFocus:
      '例如：针对退还押金和违约赔偿两项诉求，检查还缺少哪些书面凭据…（可选，最多500字）',
  },
  'reply-analysis': {
    title: '对方答复分析',
    description:
      '逐项拆解对方提出的答复理由与抗辩主张，理清事实与单方陈述，梳理核对疑点与回应方向。',
    badge: '答复拆解',
    actionLabel: '开始分析对方答复',
    placeholderFocus:
      '例如：重点关注对方提出的“未按期通知”和“客户自愿放弃”抗辩理由…（可选，最多500字）',
  },
  negotiation: {
    title: '协商沟通准备',
    description:
      '结合材料提炼待确认问题与下一步动作，生成可就地编辑的沟通消息草稿。只有单方材料也可整理核对疑点。',
    badge: '协商准备',
    actionLabel: '开始准备协商',
    placeholderFocus:
      '例如：梳理与对方的沟通议题，重点核对转账与承诺履行情况…（可选，最多500字）',
  },
};

const props = withDefaults(
  defineProps<{
    skillId: PracticalSkillId;
    generation: number;
    identity: string;
    userId?: string | null;
    sessionId?: string | null;
    activeModelLabel?: string;
    isCustomModel?: boolean;
    customModelSnapshot?: CustomProviderRequest | null;
    selectedProviderId?: string | null;
    activeProvider?: ProviderItem | null;
    initialCards?: Array<{ id: string; name: string; text: string }>;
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
    initialCards: undefined,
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

const cards = ref<CardInput[]>(
  props.initialCards && props.initialCards.length > 0
    ? props.initialCards.map((c) => ({ ...c }))
    : [{ id: 'card-1', name: '材料1', text: '' }]
);

const practicalSkillResultsRef = ref<InstanceType<typeof PracticalSkillResults> | null>(null);
const editedDraftsState = ref<Record<number, string>>({});
function onDraftChange(drafts: Record<number, string>) {
  editedDraftsState.value = { ...drafts };
}
const opponentCardId = ref<string | null>(null);
const opponentAttachmentId = ref<string | null>(null);

const focusText = ref('');
const busy = ref(false);
const error = ref('');
const notice = ref('');
const result = ref<PracticalSkillResponse | null>(null);
const clearModalOpen = ref(false);

// Session attachment state
const sessionAttachments = ref<AttachmentReview[]>([]);
const loadingAttachments = ref(false);
const selectedAttachmentIds = ref<string[]>([]);

let activeAbortController: AbortController | null = null;
let skillGen = 0;
let sourceGen = 0;
let attachmentLoadGen = 0;
let applyEpoch = 0;
let isUnmounted = false;

const workbenchSave = createToolWorkbenchSave({
  sessionId: () => props.sessionId,
  identity: () => props.identity,
  userId: () => props.userId,
  generation: () => props.generation,
  onLoginRequest: () => emit('login-request'),
});

const currentFingerprint = computed(() => {
  if (!result.value) return '';
  const reportBody =
    practicalSkillResultsRef.value?.getFormattedReportText() ||
    formatSkillAsText(result.value, editedDraftsState.value);
  const disclaimer = '\n\n【说明】本分析报告由AI辅助生成，仅供维权参考，不作为已确认案件事实。';
  return `${props.skillId}:::${result.value.model}:::${reportBody}${disclaimer}`;
});

const isSavedClean = computed(() => {
  return workbenchSave.isSavedAndClean(currentFingerprint.value);
});

async function onSaveToConsultation() {
  if (!result.value) return;
  const skillName = PRACTICAL_SKILL_NAMES[props.skillId] || '实务分析';
  const focusPart = focusText.value.trim() ? ` - ${focusText.value.trim().slice(0, 20)}` : '';
  const title = `[${skillName}]${focusPart}`.slice(0, 80);
  const reportBody =
    practicalSkillResultsRef.value?.getFormattedReportText() ||
    formatSkillAsText(result.value, editedDraftsState.value);
  const disclaimer = '\n\n【说明】本分析报告由AI辅助生成，仅供维权参考，不作为已确认案件事实。';
  const fullBody = `${reportBody}${disclaimer}`;
  const ok = await workbenchSave.saveToolVersion({
    title,
    body: fullBody,
    fingerprint: currentFingerprint.value,
  });
  if (ok) {
    notice.value = workbenchSave.saveNotice.value;
  } else if (workbenchSave.saveError.value) {
    error.value = workbenchSave.saveError.value;
  }
}


const meta = computed(() => {
  return (
    PRACTICAL_SKILL_META[props.skillId] || {
      title: '实务技能',
      description: '独立法律任务分析。',
      badge: '实务任务',
      actionLabel: '开始分析',
      placeholderFocus: '请输入关注点（可选，最多500字）',
    }
  );
});

function getSkillIcon(id: PracticalSkillId) {
  switch (id) {
    case 'timeline':
      return CalendarClock;
    case 'issues':
      return Target;
    case 'evidence-gaps':
      return FileQuestion;
    case 'reply-analysis':
      return MessageSquareReply;
    case 'negotiation':
      return Handshake;
    default:
      return LayoutGrid;
  }
}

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
    return '离线测试 (fake - 不支持AI实务技能)';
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

const isDirty = computed(() => {
  if (isSavedClean.value) {
    return false;
  }
  const hasText = cards.value.some((c) => c.text.trim().length > 0);
  const hasCustomName = cards.value.some(
    (c, idx) => c.name.trim() !== `材料${idx + 1}` && c.name.trim().length > 0
  );
  const hasAttachments = selectedAttachmentIds.value.length > 0;
  const hasFocus = focusText.value.trim().length > 0;
  const hasResult = result.value !== null;
  const hasOpponent =
    opponentCardId.value !== null || opponentAttachmentId.value !== null;

  return (
    hasText ||
    hasCustomName ||
    hasAttachments ||
    hasFocus ||
    hasResult ||
    hasOpponent
  );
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
  if (isFakeModel.value) return false;
  if (focusText.value.trim().length > 500) return false;

  if (mode.value === 'cards') {
    if (cards.value.length < 1 || cards.value.length > 3) return false;
    for (const c of cards.value) {
      if (!c.name.trim() || c.name.trim().length > 120) return false;
      if (!c.text.trim()) return false;
    }
    if (
      totalChars.value <= 0 ||
      totalChars.value > 12000 ||
      totalParas.value > 500
    ) {
      return false;
    }
    if (props.skillId === 'reply-analysis') {
      if (
        !opponentCardId.value ||
        !cards.value.some((c) => c.id === opponentCardId.value)
      ) {
        return false;
      }
    }
    return true;
  } else {
    if (
      selectedAttachmentIds.value.length < 1 ||
      selectedAttachmentIds.value.length > 3
    ) {
      return false;
    }
    if (props.skillId === 'reply-analysis') {
      if (
        !opponentAttachmentId.value ||
        !selectedAttachmentIds.value.includes(opponentAttachmentId.value)
      ) {
        return false;
      }
    }
    return true;
  }
});

function addCard() {
  if (cards.value.length >= 3) return;
  const nextNum = cards.value.length + 1;
  cards.value.push({
    id: `card-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    name: `材料${nextNum}`,
    text: '',
  });
  // Adding cards invalidates opponent source selection
  opponentCardId.value = null;
  invalidateCurrentResult();
}

function removeCard(index: number) {
  if (cards.value.length <= 1) return;
  cards.value.splice(index, 1);
  // Removing cards invalidates opponent source selection
  opponentCardId.value = null;
  invalidateCurrentResult();
}

function selectOpponentCard(cardId: string) {
  opponentCardId.value = cardId;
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
  // Any change in attachment selection invalidates opponent selection
  opponentAttachmentId.value = null;
  invalidateCurrentResult();
}

function selectOpponentAttachment(id: string) {
  opponentAttachmentId.value = id;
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
    opponentAttachmentId.value = null;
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
  editedDraftsState.value = {};
  sourceGen++;
  skillGen++;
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
  editedDraftsState.value = {};
  skillGen++;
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
  workbenchSave.resetSaveState();
  invalidateCurrentResult();
  cards.value = [{ id: `card-${Date.now()}`, name: '材料1', text: '' }];
  selectedAttachmentIds.value = [];
  opponentCardId.value = null;
  opponentAttachmentId.value = null;
  focusText.value = '';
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
  const hasCardsText = cards.value.some((c) => Boolean(c.text && c.text.trim()));
  const hasCustomCardName = cards.value.some(
    (c, idx) => c.name.trim() !== `材料${idx + 1}` && c.name.trim().length > 0
  );
  const hasAttachments = selectedAttachmentIds.value.length > 0;
  const hasFocus = Boolean(focusText.value && focusText.value.trim());
  const hasResult = result.value !== null;
  const hasOpponent =
    opponentCardId.value !== null || opponentAttachmentId.value !== null;

  return (
    hasCardsText ||
    hasCustomCardName ||
    hasAttachments ||
    hasFocus ||
    hasResult ||
    hasOpponent
  );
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

  // 1. Try mapping as attachments (every source must have an attachmentId that matches confirmed/bound)
  if (allHaveAttachmentId) {
    const confirmedAtts = sessionAttachments.value.filter(
      (a) => a.status === 'confirmed' || a.status === 'bound'
    );
    const confirmedMap = new Map(confirmedAtts.map((a) => [a.id, a]));
    const allValid = snapshot.sources.every((s) => confirmedMap.has(s.attachmentId!));
    if (allValid) {
      invalidateCurrentResult();
      focusText.value = '';
      opponentCardId.value = null;
      opponentAttachmentId.value = null;

      mode.value = 'attachments';
      selectedAttachmentIds.value = snapshot.sources.map((s) => s.attachmentId!);
      notice.value = '已沿用当前案件确认附件。';
      error.value = '';
      return;
    }
  }

  // 2. Try mapping as text cards (every source must have non-empty text, e.g. card text or confirmed_text)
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
    opponentCardId.value = null;
    opponentAttachmentId.value = null;

    mode.value = 'cards';
    cards.value = snapshot.sources.map((s, idx) => ({
      id: `card-${idx + 1}-${Date.now()}`,
      name: s.name || `材料${idx + 1}`,
      text: s.text || '',
    }));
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

async function startAnalysis() {
  if (!canSubmit.value) return;

  if (isFakeModel.value) {
    error.value =
      '当前模型不支持AI实务技能，请在设置中选择在线模型（如通义千问、DeepSeek或自有API）。';
    return;
  }

  error.value = '';
  notice.value = '';
  busy.value = true;

  const controller = new AbortController();
  activeAbortController = controller;

  const thisGen = ++skillGen;
  const thisSourceGen = sourceGen;
  const captureMode = mode.value;
  const compGen = props.generation;
  const currentSkillId = props.skillId;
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

  const payload: PracticalSkillRequest = {
    skill_id: props.skillId,
    session_id: activeToolSessionId(props.identity, props.sessionId),
  };

  let expectedOpponentSourceId: string | undefined;

  if (mode.value === 'cards') {
    payload.sources = cards.value.map((c) => ({
      name: c.name.trim(),
      text: c.text.trim(),
    }));
    if (props.skillId === 'reply-analysis') {
      const oppIdx = cards.value.findIndex((c) => c.id === opponentCardId.value);
      if (oppIdx === -1) {
        error.value = '请指定哪份材料是对方回复。';
        busy.value = false;
        return;
      }
      payload.opponent_source_index = oppIdx + 1;
      expectedOpponentSourceId = `text-${oppIdx + 1}`;
    }
  } else {
    payload.attachment_ids = [...selectedAttachmentIds.value];
    if (props.skillId === 'reply-analysis') {
      if (
        !opponentAttachmentId.value ||
        !selectedAttachmentIds.value.includes(opponentAttachmentId.value)
      ) {
        error.value = '请在所选附件中指定对方回复。';
        busy.value = false;
        return;
      }
      payload.opponent_attachment_id = opponentAttachmentId.value;
      expectedOpponentSourceId = opponentAttachmentId.value;
    }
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
    const res = await analyzePracticalSkill(
      payload,
      controller.signal,
      expectedOpponentSourceId
    );

    if (
      !isUnmounted &&
      thisGen === skillGen &&
      thisSourceGen === sourceGen &&
      captureMode === mode.value &&
      compGen === props.generation &&
      props.skillId === currentSkillId &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid &&
      props.selectedProviderId === currentProviderId &&
      props.isCustomModel === currentCustom &&
      props.customModelSnapshot?.base_url === currentCustomSnapshot?.base_url &&
      props.customModelSnapshot?.model === currentCustomSnapshot?.model &&
      props.customModelSnapshot?.api_key === currentCustomSnapshot?.api_key &&
      props.customModelSnapshot?.data_processing_accepted ===
        currentCustomSnapshot?.data_processing_accepted &&
      props.customModelSnapshot?.reasoning_enabled === currentReasoning
    ) {
      result.value = res;
      notice.value = res.notice || `${meta.value.title}分析完成。`;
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
      thisGen === skillGen &&
      thisSourceGen === sourceGen &&
      captureMode === mode.value &&
      compGen === props.generation &&
      props.skillId === currentSkillId &&
      props.identity === currentIdentity &&
      props.userId === currentUserId &&
      props.sessionId === currentSid &&
      props.selectedProviderId === currentProviderId &&
      props.isCustomModel === currentCustom &&
      props.customModelSnapshot?.base_url === currentCustomSnapshot?.base_url &&
      props.customModelSnapshot?.model === currentCustomSnapshot?.model &&
      props.customModelSnapshot?.api_key === currentCustomSnapshot?.api_key &&
      props.customModelSnapshot?.data_processing_accepted ===
        currentCustomSnapshot?.data_processing_accepted &&
      props.customModelSnapshot?.reasoning_enabled === currentReasoning
    ) {
      emit('quota-refresh');
      if (err?.code !== 'content_review_required' && err?.code !== 'content_review_unavailable') result.value = null;
      if (err?.code === 'content_review_required' || err?.code === 'content_review_unavailable') {
        error.value = err.userMessage;
      } else if (err?.code === 'provider_timeout' || err?.status === 504) {
        error.value = '模型服务响应超时，请重试（输入内容已完整保留，非配置问题）。';
      } else if (err?.code === 'provider_invalid_output' || err?.userMessage?.includes('无法解析')) {
        error.value = 'AI分析未通过结构校验，本次未生成报告。输入已完整保留，请重试（非本地配置问题）。';
      } else {
        error.value = err?.userMessage || err?.message || '技能分析执行失败，请稍后重试。';
      }
    }
  } finally {
    if (!isUnmounted && thisGen === skillGen) {
      busy.value = false;
      activeAbortController = null;
    }
  }
}

// Watchers for identity/generation/session switches
watch(
  [
    () => props.generation,
    () => props.identity,
    () => props.userId,
    () => props.sessionId,
  ],
  () => {
    reset();
    if (mode.value === 'attachments') {
      loadSessionAttachments();
    }
  },
  { flush: 'sync' }
);

// Watcher for skill switches: retain user input (cards/attachments/focus), clean old result
watch(
  () => props.skillId,
  (newSkill, oldSkill) => {
    if (newSkill === oldSkill) return;
    workbenchSave.resetSaveState();
    invalidateCurrentResult();
    opponentCardId.value = null;
    opponentAttachmentId.value = null;
  },
  { flush: 'sync' }
);

// Watchers for model changes: retain inputs, clear report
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

watch(
  mode,
  (newMode) => {
    invalidateCurrentResult();
    if (newMode === 'attachments') {
      loadSessionAttachments();
    }
  },
  { flush: 'sync' }
);

onMounted(() => {
  if (mode.value === 'attachments') {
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
  startAnalysis,
  mode,
  cards,
  selectedAttachmentIds,
  opponentCardId,
  opponentAttachmentId,
  focusText,
  busy,
  error,
  notice,
  result,
  canSubmit,
  addCard,
  removeCard,
  selectOpponentCard,
  toggleAttachmentSelection,
  selectOpponentAttachment,
});
</script>

<template>
  <div class="practical-skill-tool" role="region" :aria-label="meta.title">
    <!-- Header / Subtitle -->
    <header class="tool-header">
      <div class="tool-header-left">
        <button
          v-if="!hideBackButton"
          type="button"
          class="live-button live-button-sm back-skills-btn"
          aria-label="返回技能中心"
          @click="emit('back-to-skills')"
        >
          <ArrowLeft :size="14" aria-hidden="true" />
          <span>技能中心</span>
        </button>

        <div class="tool-title-group">
          <div class="tool-badge">
            <component :is="getSkillIcon(skillId)" :size="15" class="tool-badge-icon" aria-hidden="true" />
            <span>{{ meta.badge }}</span>
          </div>
          <h2 class="tool-title">{{ meta.title }}</h2>
        </div>
      </div>

      <div class="tool-header-right">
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
          v-if="isDirty"
          type="button"
          class="live-button live-button-sm tool-clear-btn"
          aria-label="清空当前输入"
          @click="requestClear"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>清空</span>
        </button>
      </div>
    </header>

    <p class="tool-desc">{{ meta.description }}</p>

    <!-- Model Status Bar -->
    <div class="model-status-bar" :class="{ 'is-fake': isFakeModel }">
      <div class="model-status-left">
        <span class="model-status-label">当前分析模型：</span>
        <span class="model-status-value">{{ displayModelLabel }}</span>
      </div>
      <div v-if="isFakeModel" class="model-status-warning">
        <AlertCircle :size="14" aria-hidden="true" />
        <span>fake离线测试不支持AI实务技能，请在设置中切换为在线模型</span>
      </div>
    </div>

    <!-- Error / Notice Messages (Visible in both Form and Results view) -->
    <div v-if="error" class="error-alert-box" role="alert">
      <AlertCircle :size="16" class="alert-icon" aria-hidden="true" />
      <span>{{ error }}</span>
    </div>

    <div v-if="notice" class="notice-alert-box" role="status">
      <Info :size="16" class="alert-icon" aria-hidden="true" />
      <span>{{ notice }}</span>
    </div>

    <!-- Main Form Section -->
    <section v-if="!result" class="tool-form-section">
      <!-- Input Mode Switcher -->
      <div class="mode-tabs-bar" role="tablist" aria-label="材料输入方式">
        <button
          type="button"
          role="tab"
          class="mode-tab-btn"
          :class="{ 'is-active': mode === 'cards' }"
          :aria-selected="mode === 'cards'"
          @click="mode = 'cards'"
        >
          <FileText :size="14" aria-hidden="true" />
          <span>直接录入文本 (1–3份)</span>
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
          <span>选择案件附件 (1–3份)</span>
        </button>
      </div>

      <!-- Mode A: Cards Input -->
      <div v-if="mode === 'cards'" class="cards-input-container">
        <div class="cards-list">
          <article
            v-for="(card, index) in cards"
            :key="card.id"
            class="material-card"
            :class="{ 'is-opponent': skillId === 'reply-analysis' && opponentCardId === card.id }"
          >
            <div class="card-header">
              <div class="card-name-wrap">
                <label :for="`mat-name-${card.id}`" class="card-label">材料 {{ index + 1 }} 名称：</label>
                <input
                  :id="`mat-name-${card.id}`"
                  v-model="card.name"
                  type="text"
                  class="card-name-input"
                  maxlength="120"
                  placeholder="例如：租赁合同、聊天记录、答复邮件"
                  @input="invalidateCurrentResult"
                />
              </div>

              <div class="card-actions-wrap">
                <!-- Opponent Reply Radio (Reply Analysis Only) -->
                <button
                  v-if="skillId === 'reply-analysis'"
                  type="button"
                  class="opponent-toggle-btn"
                  :class="{ 'is-selected': opponentCardId === card.id }"
                  :aria-pressed="opponentCardId === card.id"
                  @click="selectOpponentCard(card.id)"
                >
                  <MessageSquareReply :size="13" aria-hidden="true" />
                  <span>{{ opponentCardId === card.id ? '已指定为对方回复' : '设为对方回复' }}</span>
                </button>

                <button
                  v-if="cards.length > 1"
                  type="button"
                  class="remove-card-btn"
                  aria-label="删除该材料"
                  @click="removeCard(index)"
                >
                  <Trash2 :size="14" aria-hidden="true" />
                </button>
              </div>
            </div>

            <div class="card-body">
              <label :for="`mat-text-${card.id}`" class="card-text-label">
                材料 {{ index + 1 }} 正文内容：
              </label>
              <textarea
                :id="`mat-text-${card.id}`"
                v-model="card.text"
                class="card-textarea"
                rows="6"
                :aria-label="`材料 ${index + 1} 正文内容`"
                placeholder="粘贴待分析材料正文内容（支持纯文本或口语陈述，多段落空行隔开）…"
                @input="invalidateCurrentResult"
              />
              <PiiMaskActions
                :model-value="card.text"
                :scope="[props.generation, props.identity, props.userId, props.sessionId, props.skillId]"
                :disabled="busy"
                @update:model-value="card.text = $event; invalidateCurrentResult()"
              />
            </div>

            <div class="card-footer">
              <span class="card-stat">
                字数：{{ card.text.length }} 字 | 段落：{{ countParagraphs(card.text) }} 段
              </span>
            </div>
          </article>
        </div>

        <!-- Add Card Button & Stats -->
        <div class="cards-bottom-bar">
          <button
            v-if="cards.length < 3"
            type="button"
            class="live-button live-button-sm add-card-btn"
            @click="addCard"
          >
            <Plus :size="14" aria-hidden="true" />
            <span>添加另一份材料 ({{ cards.length }}/3)</span>
          </button>
          <div v-else class="cards-max-hint">已达到3份材料上限</div>

          <div class="cards-total-stat" :class="{ 'is-overflow': totalChars > 12000 || totalParas > 500 }">
            <span>合计：{{ totalChars }} / 12000 字</span>
            <span class="stat-sep">•</span>
            <span>{{ totalParas }} / 500 段</span>
          </div>
        </div>

        <div v-if="skillId === 'reply-analysis' && !opponentCardId" class="opponent-alert-hint">
          <AlertCircle :size="14" aria-hidden="true" />
          <span>【对方答复分析】必须明确指定其中一份材料为对方回复。请点击上方对应材料的“设为对方回复”。</span>
        </div>
      </div>

      <!-- Mode B: Case Attachments Picker -->
      <div v-else class="attachments-picker-container">
        <div v-if="!isAuthenticated" class="auth-required-box">
          <Info :size="20" class="auth-icon" aria-hidden="true" />
          <p class="auth-text">使用案件附件需要登录账户并进入具体案件。</p>
          <button
            type="button"
            class="live-button live-button-sm login-btn"
            @click="emit('login-request')"
          >
            登录账户
          </button>
        </div>

        <div v-else-if="!sessionId" class="no-session-box">
          <Info :size="20" class="auth-icon" aria-hidden="true" />
          <p class="auth-text">请先在咨询会话中绑定或进入具体案件，以载入案件确认材料。</p>
        </div>

        <div v-else-if="loadingAttachments" class="loading-attachments-box">
          <Loader2 :size="20" class="spinner-icon" aria-hidden="true" />
          <span>正在加载案件已确认材料…</span>
        </div>

        <div v-else-if="confirmedCaseAttachments.length === 0" class="no-attachments-box">
          <p class="no-attachments-text">当前案件尚未包含已确认的材料附件。</p>
          <button
            type="button"
            class="live-button live-button-sm switch-cards-btn"
            @click="mode = 'cards'"
          >
            切换到文本录入
          </button>
        </div>

        <div v-else class="attachments-list">
          <div class="attachments-hint">
            <span>请勾选 1–3 份材料进行分析（已选 {{ selectedAttachmentIds.length }}/3 份）：</span>
          </div>

          <article
            v-for="att in confirmedCaseAttachments"
            :key="att.id"
            class="attachment-select-card"
            :class="{
              'is-selected': selectedAttachmentIds.includes(att.id),
              'is-opponent': skillId === 'reply-analysis' && opponentAttachmentId === att.id
            }"
          >
            <label class="attachment-checkbox-label">
              <input
                type="checkbox"
                class="attachment-checkbox"
                :checked="selectedAttachmentIds.includes(att.id)"
                :disabled="!selectedAttachmentIds.includes(att.id) && selectedAttachmentIds.length >= 3"
                @change="toggleAttachmentSelection(att.id)"
              />
              <span class="attachment-name">{{ att.original_name }}</span>
            </label>

            <!-- Opponent Radio in Attachments Mode -->
            <button
              v-if="skillId === 'reply-analysis' && selectedAttachmentIds.includes(att.id)"
              type="button"
              class="opponent-toggle-btn"
              :class="{ 'is-selected': opponentAttachmentId === att.id }"
              :aria-pressed="opponentAttachmentId === att.id"
              @click="selectOpponentAttachment(att.id)"
            >
              <MessageSquareReply :size="13" aria-hidden="true" />
              <span>{{ opponentAttachmentId === att.id ? '已指定为对方回复' : '设为对方回复' }}</span>
            </button>
          </article>

          <div v-if="skillId === 'reply-analysis' && selectedAttachmentIds.length > 0 && !opponentAttachmentId" class="opponent-alert-hint">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>请在已勾选的附件中点击“设为对方回复”明确指定对方来源。</span>
          </div>
        </div>
      </div>

      <!-- Focus / Review Scope Input -->
      <div class="focus-input-section">
        <label for="practical-skill-focus" class="focus-label">
          <span>关注点与分析侧重点（可选）：</span>
          <span class="focus-char-count" :class="{ 'is-overflow': focusText.length > 500 }">
            {{ focusText.length }} / 500 字
          </span>
        </label>
        <textarea
          id="practical-skill-focus"
          v-model="focusText"
          class="focus-textarea"
          rows="2"
          maxlength="500"
          aria-label="关注点与分析侧重点（可选）"
          :placeholder="meta.placeholderFocus"
          @input="invalidateCurrentResult"
        />
      </div>

      <!-- Action Bar -->
      <div class="submit-action-bar">
        <div class="submit-hints">
          <span v-if="isFakeModel" class="error-hint">当前为离线模型，无法发起调用</span>
          <span v-else-if="skillId === 'reply-analysis' && !opponentCardId && !opponentAttachmentId" class="warning-hint">
            请先指定哪份材料是对方回复
          </span>
          <span v-else-if="!canSubmit" class="warning-hint">请完整填写材料名称与正文（1–3份，12000字内）</span>
          <span v-else-if="skillId === 'negotiation'" class="info-hint">提示：单方材料亦可整理核对问题，不要求固定模板</span>
        </div>

        <button
          type="button"
          class="live-button live-primary start-btn"
          :disabled="!canSubmit || busy"
          @click="startAnalysis"
        >
          <Loader2 v-if="busy" :size="16" class="spinner-icon" aria-hidden="true" />
          <component :is="getSkillIcon(skillId)" v-else :size="16" aria-hidden="true" />
          <span>{{ busy ? '正在分析材料…' : meta.actionLabel }}</span>
        </button>
      </div>

    </section>

    <!-- Results Section -->
    <PracticalSkillResults
      v-else
      ref="practicalSkillResultsRef"
      :skill-id="skillId"
      :result="result"
      :saving="workbenchSave.saveBusy.value"
      :is-saved="isSavedClean"
      @save-to-case="onSaveToConsultation"
      @draft-change="onDraftChange"
      @request-reset="requestClear"
      @back-to-edit="backToEdit"
    />

    <!-- Clear Confirmation Modal -->
    <Modal
      v-if="clearModalOpen"
      title="清空当前输入"
      @close="clearModalOpen = false"
    >
      <div class="clear-modal-body">
        <p>确认要清空当前录入的材料与分析结果吗？未保存的内容将被清除。</p>
        <div class="clear-modal-actions">
          <button
            type="button"
            class="live-button live-button-sm cancel-btn"
            @click="clearModalOpen = false"
          >
            取消
          </button>
          <button
            type="button"
            class="live-button live-button-sm live-danger confirm-clear-btn"
            @click="confirmClear"
          >
            确认清空
          </button>
        </div>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.practical-skill-tool {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  box-sizing: border-box;
}

.tool-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.tool-header-left {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.back-skills-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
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

.tool-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tool-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  background: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-xs);
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-secondary);
}

.tool-badge-icon {
  color: var(--ink-700);
}

.tool-title {
  margin: 0;
  font-size: var(--text-lg, 18px);
  font-weight: 600;
  color: var(--color-text);
}

.tool-desc {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.model-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 8px 12px;
  font-size: var(--text-xs, 12px);
  gap: 8px;
  flex-wrap: wrap;
}

.model-status-bar.is-fake {
  border-color: var(--color-danger-border);
  background: var(--color-danger-soft);
}

.model-status-label {
  color: var(--color-text-secondary);
}

.model-status-value {
  font-weight: 600;
  color: var(--color-text);
}

.model-status-warning {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--color-danger);
  font-weight: 500;
}

.tool-form-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.mode-tabs-bar {
  display: flex;
  background: var(--color-surface-sunken);
  padding: 3px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border);
  gap: 4px;
}

.mode-tab-btn {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 6px 12px;
  border: none;
  background: transparent;
  border-radius: var(--radius-xs);
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.mode-tab-btn.is-active {
  background: var(--color-surface);
  color: var(--ink-950);
  font-weight: 600;
  box-shadow: none;
}

.cards-input-container {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.cards-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.material-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: border-color 0.15s ease;
}

.material-card.is-opponent {
  border-color: var(--color-warning);
  background: var(--color-surface-subtle);
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.card-name-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
}

.card-label {
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
  white-space: nowrap;
}

.card-name-input {
  flex: 1;
  max-width: 280px;
  padding: 4px 8px;
  font-size: var(--text-xs, 12px);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  outline: none;
}

.card-name-input:focus {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.card-name-input:focus-visible {
  outline: 2px solid transparent;
  border-color: var(--color-primary);
  box-shadow: var(--focus-ring);
}

.card-actions-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
}

.opponent-toggle-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  font-size: 11px;
  border-radius: 4px;
  border: 1px solid var(--color-border-strong);
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all 0.15s ease;
}

.opponent-toggle-btn:hover {
  background: var(--color-surface-hover);
}

.opponent-toggle-btn.is-selected {
  border-color: var(--color-status-need-border);
  background: var(--color-status-need-soft);
  color: var(--color-status-need);
  font-weight: 600;
}

.remove-card-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 4px;
  color: var(--color-text-tertiary);
  cursor: pointer;
  transition: all 0.15s ease;
}

.remove-card-btn:hover {
  color: var(--color-danger);
  background: var(--color-danger-soft);
}

.card-text-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
  display: block;
  margin-bottom: 4px;
}

.card-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  line-height: 1.5;
  outline: none;
  resize: vertical;
}

.card-textarea:focus {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.card-textarea:focus-visible {
  outline: 2px solid transparent;
  border-color: var(--color-primary);
  box-shadow: var(--focus-ring);
}

.card-footer {
  display: flex;
  justify-content: flex-end;
}

.card-stat {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.cards-bottom-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.add-card-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.cards-max-hint {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.cards-total-stat {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  display: flex;
  align-items: center;
  gap: 4px;
}

.cards-total-stat.is-overflow {
  color: var(--color-danger);
  font-weight: 600;
}

.stat-sep {
  color: var(--color-text-tertiary);
}

.opponent-alert-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: 6px;
  font-size: 11px;
  color: var(--color-warning-text);
  line-height: 1.4;
}

.attachments-picker-container {
  display: flex;
  flex-direction: column;
  gap: 10px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 14px 16px;
}

.auth-required-box,
.no-session-box,
.loading-attachments-box,
.no-attachments-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px 16px;
  text-align: center;
  gap: 8px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs, 12px);
}

.attachments-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.attachments-hint {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  margin-bottom: 4px;
}

.attachment-select-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: var(--color-surface-sunken);
  transition: all 0.15s ease;
}

.attachment-select-card.is-selected {
  border-color: var(--ink-500);
  background: var(--color-surface-sunken);
}

.attachment-select-card.is-opponent {
  border-color: var(--color-status-need-border);
  background: var(--color-status-need-soft);
}

.attachment-checkbox-label {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  flex: 1;
}

.attachment-name {
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
}

.focus-input-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.focus-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
}

.focus-char-count {
  font-size: 11px;
  font-weight: normal;
  color: var(--color-text-secondary);
}

.focus-char-count.is-overflow {
  color: var(--color-danger);
  font-weight: 600;
}

.focus-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  line-height: 1.5;
  outline: none;
  resize: vertical;
}

.focus-textarea:focus {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.focus-textarea:focus-visible {
  outline: 2px solid transparent;
  border-color: var(--color-primary);
  box-shadow: var(--focus-ring);
}

.submit-action-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 8px;
}

.submit-hints {
  font-size: var(--text-xs, 12px);
}

.warning-hint {
  color: var(--color-warning-text);
}

.error-hint {
  color: var(--color-danger);
}

.start-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 18px;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
}

.spinner-icon {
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

.error-alert-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: 6px;
  color: var(--color-danger-text);
  font-size: var(--text-xs, 12px);
  line-height: 1.5;
}

.notice-alert-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  color: var(--color-text);
  font-size: var(--text-xs);
  line-height: 1.5;
}

.alert-icon {
  flex-shrink: 0;
}

.clear-modal-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.clear-modal-body p {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text);
  line-height: 1.5;
}

.clear-modal-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}
</style>
