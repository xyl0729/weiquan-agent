<script setup lang="ts">
import PiiMaskActions from '@/components/PiiMaskActions.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { createConsultation } from '@/composables/useConsultation';
import { useConsultationViewRevealGuard } from '@/composables/useProgressiveReveal';
import type { SessionSummary, Quota } from '@/api/types';
import BrandMark from '@/components/common/BrandMark.vue';
import Modal from './Modal.vue';
import AuthDialog from './AuthDialog.vue';
import PrivacyDialog from './PrivacyDialog.vue';
import AttachmentReview from './AttachmentReview.vue';
import ResponseDocument from './ResponseDocument.vue';
import HistoryList from './HistoryList.vue';
import CaseDetails from './CaseDetails.vue';
import { createCaseManager } from '@/composables/useCaseManagement';
import { createCaseActions } from '@/composables/useCaseActions';
import ExportSummaryModal from './ExportSummaryModal.vue';
import { createLetterDraft } from '@/composables/useLetterDraft';
import { buildCaseSourceText } from '@/composables/useDocumentExportReview';
import { resolveSemanticContext } from './semanticContext';
import ScenarioGrid, { type ScenarioItem } from '@/components/business/ScenarioGrid.vue';
import UserMessage from '@/components/business/UserMessage.vue';
import LiveFeedback from './LiveFeedback.vue';
import LiveProgress from './LiveProgress.vue';
import { requiresSubmissionRecovery, quotaLabel, safeMessage, sendBlockReason } from './presentation';
import { attachmentFileError, createAttachmentPoller } from './attachments';
import { consumeResetFragment } from './auth';
import { openRecoveredSession } from './history';
import { eligibleForRegeneration, regenerateLatest } from './regeneration';
import { createQuotaResetScheduler } from './quotaReset';
import { createUrlStateSync, type UrlAppState } from './urlState';
import {
  createCompositionTracker,
  shouldSubmitComposer,
} from './composerKeyboard';
import {
  resolveActivePendingQuestions,
  resolveQuestionAnswerHint,
  resolveActivePendingQuestion,
  resolveComposerPlaceholder,
  detectQuestionQuickType,
  composeQuickAnswers,
  applyQuickAnswerToDraft,
} from './followupQuestion';
import { resolveVerdictLabel } from '@/utils/labels';
import { defineAsyncPanel } from '@/utils/asyncComponent';
import type { RecoverableDocumentVersion, ToolsWorkspaceHandle } from '@/utils/toolHelpers';
import { ArrowLeft, ArrowUp, FileText, ChevronLeft, ChevronRight, Plus, BookOpen, FileCheck, FileEdit, MessageSquare, Briefcase, ShieldCheck, LayoutGrid, Handshake, Monitor, Sun, Moon } from 'lucide-vue-next';
import { createThemeController, type ThemeMode } from './theme';
import { isMaterialsGroup, isCommunicationGroup, isDocumentsGroup, isLawsGroup, isPracticalSkill, type ToolType } from '@/utils/workspace-groups';
import { sharedMaterialStore } from '@/utils/shared-material';
import { getWorkbench, updateWorkbench } from '@/api/workbench';
import { mergePlanIntoWorkbench } from '@/utils/workbenchSync';
import type { CalculatorDraftHandoff } from '@/components/tools/CalculatorTool.vue';
import { createCustomModelManager } from '@/composables/useCustomModel';
import { usePanelWidths } from '@/composables/usePanelWidths';
import { createPlatformModelsManager } from '@/composables/usePlatformModels';
import { resolveEffectiveToolProviderId } from './toolProviderSelection';
import ModelPicker from '@/components/business/ModelPicker.vue';
import './live.css';

const ToolsWorkspace = defineAsyncPanel(() => import('@/components/tools/ToolsWorkspace.vue'));
const LetterDraftModal = defineAsyncPanel(() => import('./LetterDraftModal.vue'));
const FactsReviewModal = defineAsyncPanel(() => import('./FactsReviewModal.vue'));
const ModelDialog = defineAsyncPanel(() => import('./ModelDialog.vue'));
const ActionsRecordModal = defineAsyncPanel(() => import('./ActionsRecordModal.vue'));
const CaseWorkbenchModal = defineAsyncPanel(() => import('./CaseWorkbenchModal.vue'));
const CaseOverviewModal = defineAsyncPanel(() => import('./CaseOverviewModal.vue'));

const session = createConsultation();
const {
  identity,
  initialized,
  anonymousTrialEnabled,
  canSelectModel,
  account,
  privacy,
  quota,
  sessions,
  sessionId,
  turns,
  attachments,
  draft,
  busy,
  working,
  stage,
  preview,
  freshTurnId,
  historyError,
  sessionExpired,
  canUseHistory,
  latestPlan,
  latestResponse,
} = session;

const error = ref('');
const notice = ref('');
const privacyError = ref('');
const authBusy = ref(false);
const localBusy = ref(false);
const authOpen = ref(false);
const resetSecret = ref('');
const policyMode = ref<'read' | 'trial' | 'accept' | null>(null);
const drawer = ref<'history' | 'details' | null>(null);
const currentView = ref<'consultation' | 'tools'>('consultation');
useConsultationViewRevealGuard(
  () => currentView.value,
  () => session.markTurnRevealed(),
);
const activeTool = ref<ToolType>('laws');
const toolsGeneration = ref(0);
const piiMaskScope = computed(() => [
  identity.value, account.value?.user?.id, sessionId.value, currentView.value, toolsGeneration.value,
]);
const toolsWorkspaceRef = ref<ToolsWorkspaceHandle | null>(null);
const pendingRecoverVersion = ref<RecoverableDocumentVersion | null>(null);
const pendingDraftPrefill = ref<CalculatorDraftHandoff | null>(null);
const syncingTurnId = ref<string | null>(null);
const syncedTurnNotices = ref<Record<string, string>>({});
const syncedTurnErrors = ref<Record<string, string>>({});
const attachmentDraftTexts = ref<Record<string, string>>({});
const attachmentPreviewFiles = ref<Record<string, File>>({});
const confirmation = ref<{
  kind: 'delete' | 'new' | 'logout' | 'leave-tool';
  session?: SessionSummary;
  targetView?: 'consultation' | 'tools';
  targetTool?: ToolType;
  pendingAction?: () => void | Promise<void>;
} | null>(null);
const reviewModalOpen = ref(false);
const composer = ref<HTMLTextAreaElement>();
const fileInput = ref<HTMLInputElement>();
const pendingMessage = ref('');
const pendingSentAt = ref('');
const recoveryNeeded = ref(false);
const historyChecked = ref(false);
const regenerating = ref(false);
const isComposerFocused = ref(false);
const compositionTracker = createCompositionTracker();
const isComposing = ref(false);
const theme = createThemeController();
const THEME_OPTIONS: ReadonlyArray<{ mode: ThemeMode; label: string; ariaLabel: string }> = [
  { mode: 'system', label: '系统', ariaLabel: '跟随系统外观' },
  { mode: 'light', label: '浅色', ariaLabel: '切换为浅色外观' },
  { mode: 'dark', label: '深色', ariaLabel: '切换为深色外观' },
];

function syncComposerHeight() {
  const el = composer.value;
  if (!el) return;
  const form = el.closest('.compact-composer') as HTMLElement | null;
  if (!form || !form.style) return;
  if (!isComposerFocused.value && !draft.value.trim()) {
    form.style.setProperty('--composer-height', '34px');
    return;
  }
  const prev = form.style.getPropertyValue('--composer-height');
  form.style.setProperty('--composer-height', 'auto');
  const measured = Math.min(130, Math.max(64, el.scrollHeight || 64));
  const nextVal = `${measured}px`;
  if (nextVal !== prev) {
    form.style.setProperty('--composer-height', nextVal);
  } else {
    form.style.setProperty('--composer-height', prev || '64px');
  }
}

const customModel = createCustomModelManager();
const customModelSnapshot = computed(() => customModel.snapshot.value);
const platformModels = createPlatformModelsManager();
const effectiveToolProviderId = computed(() =>
  resolveEffectiveToolProviderId(
    customModel.isCustomActive.value,
    platformModels.selectedProviderId.value
  )
);
const modelDialogOpen = ref(false);
const detailsCollapsed = ref(false);
const caseManager = createCaseManager(session);
const factsModalOpen = ref(false);
const caseActions = createCaseActions(session);
const actionsModalOpen = ref(false);
const exportModalOpen = ref(false);
const letterDraft = createLetterDraft(session);
const letterModalOpen = ref(false);
const workbenchModalOpen = ref(false);
const workbenchRequestedTab = ref<'battle-pack' | 'evidence' | 'versions' | null>(null);
const overviewModalOpen = ref(false);

function openWorkbenchModal(tab: 'battle-pack' | 'evidence' | 'versions' | null = null): void {
  if (locked.value) return;
  workbenchRequestedTab.value = tab;
  workbenchModalOpen.value = true;
}

const activeFollowupQuestions = computed(() =>
  resolveActivePendingQuestions({
    turns: turns.value,
    busy: busy.value,
  })
);

const activeFollowupQuestion = computed(() =>
  resolveActivePendingQuestion({
    turns: turns.value,
    busy: busy.value,
  })
);

const followupPlaceholder = computed(() =>
  resolveComposerPlaceholder(activeFollowupQuestions.value)
);

const quickAnswers = ref<Record<number, string>>({});
const quickAmountValues = ref<Record<number, string>>({});
const previousComposed = ref('');

function clearQuickAnswers() {
  quickAnswers.value = {};
  quickAmountValues.value = {};
  previousComposed.value = '';
}

function updateQuickDraft() {
  const newComposed = composeQuickAnswers(activeFollowupQuestions.value, quickAnswers.value);
  draft.value = applyQuickAnswerToDraft(draft.value, newComposed, previousComposed.value);
  previousComposed.value = newComposed;
}

function onSelectQuickBoolean(index: number, value: string) {
  if (locked.value) return;
  if (quickAnswers.value[index] === value) {
    delete quickAnswers.value[index];
  } else {
    quickAnswers.value[index] = value;
  }
  updateQuickDraft();
}

function onQuickAmountInput(index: number, rawValue: string) {
  if (locked.value) return;
  quickAmountValues.value[index] = rawValue;
  const trimmed = rawValue.trim();
  if (trimmed) {
    quickAnswers.value[index] = `${trimmed}元`;
  } else {
    delete quickAnswers.value[index];
  }
  updateQuickDraft();
}

watch(sessionId, () => {
  clearQuickAnswers();
});



function openOverviewModal() {
  if (locked.value || !initialized.value) return;
  if (!canUseHistory.value) {
    openAuth();
    return;
  }
  overviewModalOpen.value = true;
}

function onOpenSessionFromOverview(sessionId: string) {
  overviewModalOpen.value = false;
  void openSession(sessionId);
}

function onSelectPlatformModel(id: string) {
  if (locked.value || !canSelectModel.value) return;
  const ok = platformModels.selectProvider(id);
  if (ok) {
    if (customModel.isCustomActive.value) {
      customModel.providerType.value = 'platform';
      customModel.activeCustomProfile.value = null;
    }
    const target = platformModels.providers.value.find(p => p.id === id);
    notice.value = `已切换咨询模型为 ${target?.display_name || id}。`;
  }
}

function openModelDialog() {
  if (locked.value || !canSelectModel.value) return;
  customModel.initForm();
  void customModel.loadConfig();
  modelDialogOpen.value = true;
}

function onSaveModelSettings() {
  const res = customModel.saveSettings();
  if (res.success) {
    modelDialogOpen.value = false;
    notice.value = customModel.isCustomActive.value
      ? `已启用自有API模式（${customModel.shortLabel.value}），本次会话生效。`
      : `已切换为平台服务（${platformModels.shortLabel.value}）。`;
  } else if (res.error) {
    customModel.testError.value = res.error;
  }
}

function onCompositionStart() {
  compositionTracker.onCompositionStart();
  isComposing.value = true;
}

function onCompositionEnd() {
  compositionTracker.onCompositionEnd();
  isComposing.value = false;
}

function resetComposition() {
  compositionTracker.reset();
  isComposing.value = false;
}

function onFollowupBlur() {
  isComposerFocused.value = false;
  resetComposition();
}

const locked = computed(() => busy.value || working.value || authBusy.value || localBusy.value);
const currentUserId = computed(() => account.value?.user?.id ?? null);
const maxLength = session.maxMessageLength;
const draftLength = computed(() => Array.from(draft.value).length);
const quotaText = computed(() =>
  quotaLabel(identity.value, quota.value, {
    anonymousTrialEnabled: initialized.value ? anonymousTrialEnabled.value : true,
  })
);
const quotaDayResetsAt = computed(() => {
  const current = quota.value;
  if (identity.value !== 'account' || !current || 'remaining_total' in current) return null;
  return current.day_resets_at ?? null;
});
const quotaResetScheduler = createQuotaResetScheduler({
  refresh: () => session.refreshQuota(),
  getDayResetsAt: () => quotaDayResetsAt.value,
  isAccountActive: () => identity.value === 'account',
});
watch([identity, quotaDayResetsAt], ([kind, resetsAt]) => {
  quotaResetScheduler.sync(kind === 'account' ? resetsAt : null);
});
watch(sessionExpired, expired => {
  if (!expired) return;
  poller.stop();
  sharedMaterialStore.clear();
  factsModalOpen.value = false;
  caseManager.resetFacts();
  actionsModalOpen.value = false;
  exportModalOpen.value = false;
  caseActions.resetAll();
  letterModalOpen.value = false;
  letterDraft.resetAll();
  workbenchModalOpen.value = false;
  overviewModalOpen.value = false;
  reviewModalOpen.value = false;
  modelDialogOpen.value = false;
  drawer.value = null;
  confirmation.value = null;
  notice.value = '';
  error.value = '登录状态已过期，请重新登录。当前未发送的草稿已保留。';
});
const hasConversation = computed(() => Boolean(turns.value.length || busy.value));
const panels = usePanelWidths({ hasConversation: () => hasConversation.value });
const hasUnconfirmedAttachments = computed(() => attachments.value.some(item => item.status !== 'confirmed'));
const currentContext = computed(() => resolveSemanticContext(turns.value, latestResponse.value));

// Real dynamic case title
const caseTitle = computed(() => {
  const current = sessions.value.find(sessionItem => sessionItem.session_id === sessionId.value);
  if (current?.title && current.title.trim()) return current.title;
  if (latestResponse.value?.turn_kind === 'emergency_guidance') return '紧急避险指引';
  if (latestPlan.value?.verdict) {
    const vLabel = resolveVerdictLabel(latestPlan.value.verdict);
    if (vLabel) return vLabel;
  }
  const firstTurn = turns.value[0];
  if (firstTurn?.user_message) {
    const raw = firstTurn.user_message.trim().replace(/\s+/g, ' ');
    return raw.length > 20 ? raw.slice(0, 20) + '…' : raw;
  }
  const topic = latestResponse.value?.coverage?.topic_label;
  if (topic && topic !== '你描述的这件事件' && topic !== '你描述的这件事情') return topic;
  return '咨询详情';
});

// Dynamic topic label
const displayTopicLabel = computed(() => {
  if (currentContext.value.activeTopicLabel) {
    return currentContext.value.activeTopicLabel;
  }
  if (currentContext.value.isSuperseded) {
    return '';
  }
  const raw = latestResponse.value?.coverage?.topic_label
    || latestPlan.value?.coverage?.topic_label;
  if (!raw || raw === '你描述的这件事件' || raw === '你描述的这件事情') return '';
  return raw;
});

// Dynamic case stage badge
const caseStageText = computed(() => {
  if (busy.value) return '生成中';
  if (currentContext.value.kind === 'emergency') return '优先确保安全';
  if (currentContext.value.kind === 'unverified' || currentContext.value.kind === 'fact_collection') {
    return '需补充事实';
  }
  const targetResponse = latestResponse.value || latestPlan.value;
  if (!targetResponse) return '方案已生成';
  if (targetResponse.turn_kind === 'emergency_guidance') return '优先确保安全';
  if (targetResponse.turn_kind === 'unverified_guidance' || targetResponse.turn_kind === 'fact_collection') {
    return '需补充事实';
  }
  if (targetResponse.status === 'ready') return '方案已生成';
  if (targetResponse.status === 'need_more_facts') return '需补充事实';
  if (targetResponse.status === 'escalate') return '建议找专业人士';
  return '方案已生成';
});

const caseStageVariant = computed(() => {
  if (busy.value) return 'need';
  if (currentContext.value.kind === 'emergency') return 'escalate';
  if (currentContext.value.kind === 'unverified' || currentContext.value.kind === 'fact_collection') {
    return 'need';
  }
  const targetResponse = latestResponse.value || latestPlan.value;
  if (!targetResponse) return 'ready';
  if (targetResponse.turn_kind === 'emergency_guidance') return 'escalate';
  if (targetResponse.turn_kind === 'unverified_guidance' || targetResponse.turn_kind === 'fact_collection') {
    return 'need';
  }
  if (targetResponse.status === 'ready') return 'ready';
  if (targetResponse.status === 'need_more_facts') return 'need';
  if (targetResponse.status === 'escalate') return 'escalate';
  return 'ready';
});

const blockReason = computed(() => {
  if (draftLength.value > maxLength.value) return `本轮咨询最多 ${maxLength.value} 字，请精简后再发送。`;
  if (recoveryNeeded.value) return '请先核对历史记录，确认没有重复提交后再继续。';
  if (account.value && account.value.user.status !== 'active') return '请先验证邮箱后再咨询。';
  return sendBlockReason({
    initialized: initialized.value,
    identity: identity.value,
    locked: locked.value,
    draft: (draft.value.length > 3000 && draftLength.value <= maxLength.value)
      ? draft.value.slice(0, 100)
      : draft.value,
    attachments: attachments.value,
    quota: quota.value,
    privacyRequired: Boolean(account.value?.privacy_acceptance_required),
    isCustomProvider: canSelectModel.value && customModel.isCustomActive.value,
    anonymousTrialEnabled: anonymousTrialEnabled.value,
  });
});

const poller = createAttachmentPoller({
  ...session,
  busy: computed(() => busy.value || authBusy.value || localBusy.value),
});
const { notice: pollingNotice } = poller;
const dismissedPollingNotice = ref('');
const activePollingNotice = computed(() => {
  if (!pollingNotice.value) return '';
  return pollingNotice.value === dismissedPollingNotice.value ? '' : pollingNotice.value;
});

function dismissPollingNotice() {
  dismissedPollingNotice.value = pollingNotice.value;
}

watch(
  () => attachments.value.filter(item => item.status === 'processing').map(item => item.id).join(','),
  value => {
    if (value) poller.start();
    else poller.stop();
  }
);

watch(
  () => account.value?.privacy_acceptance_required,
  required => {
    if (required) policyMode.value = 'accept';
  }
);

const urlStateSync = createUrlStateSync();
let isApplyingPopstate = false;
let urlSyncReady = false;

function currentUrlAppState(): UrlAppState {
  return {
    view: currentView.value,
    tool: currentView.value === 'tools' ? activeTool.value : null,
    caseId: sessionId.value,
  };
}

watch(
  [currentView, activeTool, sessionId],
  () => {
    if (!urlSyncReady || isApplyingPopstate) return;
    urlStateSync.sync(currentUrlAppState(), sessionExpired.value ? 'replace' : 'push');
  }
);

async function handlePopState(target: UrlAppState) {
  if (locked.value) {
    urlStateSync.sync(currentUrlAppState(), 'replace');
    return;
  }
  const changingToolOrLeavingTools =
    currentView.value === 'tools' &&
    (target.view !== 'tools' || (target.tool && target.tool !== activeTool.value));
  if (changingToolOrLeavingTools && toolsWorkspaceRef.value?.isDirty()) {
    urlStateSync.sync(currentUrlAppState(), 'replace');
    confirmation.value = {
      kind: 'leave-tool',
      targetView: target.view,
      targetTool: target.tool ?? undefined,
      pendingAction:
        target.view === 'consultation' && target.caseId && target.caseId !== sessionId.value
          ? () => openSession(target.caseId!)
          : target.view === 'consultation' && !target.caseId && sessionId.value
            ? () => {
                performNewCase();
              }
            : undefined,
    };
    return;
  }
  const changingCase = target.caseId !== sessionId.value;
  if (changingCase && !recoveryNeeded.value && (draft.value.trim() || attachments.value.length)) {
    urlStateSync.sync(currentUrlAppState(), 'replace');
    error.value = '当前有未发送的内容或材料，已保留当前页面。请先发送或清空后再切换。';
    return;
  }
  isApplyingPopstate = true;
  try {
    drawer.value = null;
    if (target.view === 'tools') {
      currentView.value = 'tools';
      if (target.tool) activeTool.value = target.tool;
    } else {
      currentView.value = 'consultation';
    }
    if (changingCase) {
      session.markTurnRevealed();
      if (target.caseId && canUseHistory.value) {
        clearQuickAnswers();
        factsModalOpen.value = false;
        caseManager.resetFacts();
        actionsModalOpen.value = false;
        exportModalOpen.value = false;
        caseActions.resetAll();
        letterModalOpen.value = false;
        letterDraft.resetAll();
        overviewModalOpen.value = false;
        sharedMaterialStore.clear();
        await perform(() => session.openSession(target.caseId!));
      } else if (!target.caseId && sessionId.value) {
        performNewCase();
      }
    }
  } finally {
    isApplyingPopstate = false;
    urlStateSync.sync(currentUrlAppState(), 'replace');
  }
}

watch(
  [() => identity.value, () => account.value?.user?.id, () => sessionId.value],
  () => {
    sharedMaterialStore.clear();
    toolsGeneration.value++;
    toolsWorkspaceRef.value?.resetAllTools();
    attachmentDraftTexts.value = {};
    attachmentPreviewFiles.value = {};
    syncingTurnId.value = null;
    syncedTurnNotices.value = {};
    syncedTurnErrors.value = {};
    if (confirmation.value?.kind === 'leave-tool') {
      confirmation.value = null;
    }
    recoveryNeeded.value = false;
    historyChecked.value = false;
  }
);

watch([draft, isComposerFocused], () => {
  void nextTick(syncComposerHeight);
});

let isUnmounted = false;

onBeforeUnmount(() => {
  isUnmounted = true;
  document.removeEventListener('visibilitychange', refreshExpiredQuota);
  urlStateSync.stop();
  quotaResetScheduler.stop();
  panels.destroy();
  poller.stop();
  if (typeof session.dispose === 'function') {
    session.dispose();
  }
  caseManager.dispose();
  theme.dispose();
  resetSecret.value = '';
  compositionTracker.destroy();
  customModel.clearSecrets();
});

watch(canSelectModel, allowed => {
  if (allowed) {
    void customModel.loadConfig();
    void platformModels.loadProviders();
  } else {
    modelDialogOpen.value = false;
  }
});

onMounted(async () => {
  document.addEventListener('visibilitychange', refreshExpiredQuota);
  resetSecret.value = consumeResetFragment(window.location, window.history);
  const initialUrl = urlStateSync.readCurrent();
  if (initialUrl.view === 'tools') {
    currentView.value = 'tools';
    activeTool.value = initialUrl.tool ?? 'laws';
  }
  await initialize();
  if (canSelectModel.value) {
    void customModel.loadConfig();
    void platformModels.loadProviders();
  }
  if (initialUrl.caseId && canUseHistory.value && !sessionId.value) {
    isApplyingPopstate = true;
    try {
      await perform(() => session.openSession(initialUrl.caseId!));
    } finally {
      isApplyingPopstate = false;
    }
  }
  urlSyncReady = true;
  urlStateSync.sync(currentUrlAppState(), 'replace');
  urlStateSync.start((target) => {
    void handlePopState(target);
  });
  if (resetSecret.value && initialized.value && identity.value !== 'local') authOpen.value = true;
});

function refreshExpiredQuota() {
  if (document.visibilityState === 'visible') {
    quotaResetScheduler.onVisibilityVisible();
  }
}

let lastPerformError: unknown = null;

async function perform(task: () => Promise<unknown>, fallback?: string): Promise<boolean> {
  if (isUnmounted) return false;
  error.value = '';
  notice.value = '';
  try {
    await task();
    if (isUnmounted) return false;
    lastPerformError = null;
    return true;
  } catch (cause) {
    if (isUnmounted) return false;
    lastPerformError = cause;
    error.value = sessionExpired.value
      ? '登录状态已过期，请重新登录。当前未发送的草稿已保留。'
      : safeMessage(cause, fallback);
    return false;
  }
}

async function initialize() {
  if (locked.value) return;
  const ok = await perform(session.initialize, '无法确认服务与账户状态，请检查连接后重试。');
  if (ok && resetSecret.value && identity.value !== 'local') authOpen.value = true;
  if (identity.value === 'local') resetSecret.value = '';
}

function openAuth() {
  if (locked.value || !initialized.value) return;
  drawer.value = null;
  authOpen.value = true;
}

async function authenticated() {
  authOpen.value = false;
  resetSecret.value = '';
  error.value = '';
  customModel.clearSecrets();
  if (account.value?.privacy_acceptance_required) policyMode.value = 'accept';
  await nextTick();
  composer.value?.focus();
}

async function acceptPolicy(token: string | null) {
  if (locked.value) return;
  privacyError.value = '';
  try {
    if (policyMode.value === 'trial') await session.beginTrial(true, token);
    else await session.acceptPolicy();
    policyMode.value = null;
    await nextTick();
    composer.value?.focus();
  } catch (cause) {
    privacyError.value = safeMessage(cause, '政策确认未完成，请稍后重试。');
  }
}

function openPolicy(mode: 'read' | 'trial' | 'accept') {
  if (locked.value) return;
  if (mode === 'trial' && !anonymousTrialEnabled.value) {
    openAuth();
    return;
  }
  drawer.value = null;
  privacyError.value = '';
  policyMode.value = mode;
}

async function refreshHistory() {
  if (locked.value) return;
  localBusy.value = true;
  try {
    await session.refreshHistory();
  } finally {
    localBusy.value = false;
  }
}

async function onSearchHistory(query: string) {
  caseManager.searchQuery.value = query;
  await caseManager.search();
}

async function onFilterHistory(filter: 'active' | 'archived' | 'all') {
  await caseManager.setArchivedFilter(filter);
}

async function onRenameSession(target: SessionSummary, newTitle: string | null) {
  if (locked.value) return;
  localBusy.value = true;
  try {
    const updated = await caseManager.renameSession(target.session_id, newTitle);
    notice.value = `已更新咨询标题为「${updated.title}」。`;
  } catch (cause) {
    error.value = safeMessage(cause, '修改标题失败，请稍后重试。');
  } finally {
    localBusy.value = false;
  }
}

async function onTogglePinSession(target: SessionSummary) {
  if (locked.value) return;
  localBusy.value = true;
  try {
    const updated = await caseManager.togglePinSession(target.session_id);
    notice.value = updated.pinned ? '已置顶该咨询。' : '已取消置顶。';
  } catch (cause) {
    error.value = safeMessage(cause, '操作失败，请重试。');
  } finally {
    localBusy.value = false;
  }
}

async function onToggleArchiveSession(target: SessionSummary) {
  if (locked.value) return;
  localBusy.value = true;
  try {
    const updated = await caseManager.toggleArchiveSession(target.session_id);
    notice.value = updated.archived ? '已归档该咨询。' : '已从归档中恢复。';
  } catch (cause) {
    error.value = safeMessage(cause, '操作失败，请重试。');
  } finally {
    localBusy.value = false;
  }
}

async function openFactsReview() {
  if (locked.value || !sessionId.value) return;
  const originalSessionId = sessionId.value;
  const originalIdentity = identity.value;
  const originalUserId = account.value?.user.id;
  try {
    await caseManager.loadFacts(originalSessionId);
  } catch {
    // handled in caseManager
  }
  if (sessionId.value === originalSessionId && identity.value === originalIdentity
      && account.value?.user.id === originalUserId) factsModalOpen.value = true;
}

async function openActionsModal() {
  if (locked.value || !sessionId.value) return;
  const originalSessionId = sessionId.value;
  const originalIdentity = identity.value;
  const originalUserId = account.value?.user?.id;
  const originalTurnId = turns.value.at(-1)?.response?.turn_id ?? null;
  const originalPlanTurnId = latestPlan.value?.turn_id ?? null;
  try {
    await caseActions.loadActions(originalSessionId);
  } catch {
    // handled in caseActions
  }
  if (
    sessionId.value === originalSessionId &&
    identity.value === originalIdentity &&
    account.value?.user?.id === originalUserId &&
    (turns.value.at(-1)?.response?.turn_id ?? null) === originalTurnId &&
    (latestPlan.value?.turn_id ?? null) === originalPlanTurnId
  ) {
    actionsModalOpen.value = true;
  }
}

async function openExportModal() {
  if (locked.value || !sessionId.value) return;
  const originalSessionId = sessionId.value;
  const originalIdentity = identity.value;
  const originalUserId = account.value?.user?.id;
  const originalTurnId = turns.value.at(-1)?.response?.turn_id ?? null;
  const originalPlanTurnId = latestPlan.value?.turn_id ?? null;
  try {
    await caseActions.loadExport(originalSessionId);
  } catch {
    // handled in caseActions
  }
  if (
    sessionId.value === originalSessionId &&
    identity.value === originalIdentity &&
    account.value?.user?.id === originalUserId &&
    (turns.value.at(-1)?.response?.turn_id ?? null) === originalTurnId &&
    (latestPlan.value?.turn_id ?? null) === originalPlanTurnId
  ) {
    exportModalOpen.value = true;
  }
}

async function onRefreshActions() {
  if (locked.value || !sessionId.value) return;
  try {
    await caseActions.loadActions(sessionId.value);
  } catch {
    // handled in caseActions
  }
}

async function onRetryExport() {
  if (locked.value || !sessionId.value) return;
  try {
    await caseActions.loadExport(sessionId.value);
  } catch {
    // handled in caseActions
  }
}

async function onSaveAction(order: number) {
  if (locked.value) return;
  localBusy.value = true;
  try {
    await caseActions.saveAction(order);
    if (caseActions.actionsSaveNotice.value) {
      notice.value = caseActions.actionsSaveNotice.value;
    } else {
      notice.value = `第 ${order} 步办理记录已保存。`;
    }
  } catch (cause: any) {
    error.value = caseActions.actionsError.value || safeMessage(cause, '保存行动记录失败，请刷新核对后重试。');
  } finally {
    localBusy.value = false;
  }
}

function onDownloadExport() {
  try {
    caseActions.downloadCurrentExport();
    notice.value = '案件摘要已生成并下载。';
  } catch (cause: any) {
    error.value = safeMessage(cause, '下载案件摘要失败。');
  }
}

async function openLetterModal() {
  if (locked.value || !sessionId.value) return;
  const originalSessionId = sessionId.value;
  const originalIdentity = identity.value;
  const originalUserId = account.value?.user?.id;
  const originalTurnId = turns.value.at(-1)?.response?.turn_id ?? null;
  const originalPlanTurnId = latestPlan.value?.turn_id ?? null;
  try {
    await letterDraft.loadLetter(originalSessionId);
  } catch {
    // handled in letterDraft
  }
  if (
    sessionId.value === originalSessionId &&
    identity.value === originalIdentity &&
    account.value?.user?.id === originalUserId &&
    (turns.value.at(-1)?.response?.turn_id ?? null) === originalTurnId &&
    (latestPlan.value?.turn_id ?? null) === originalPlanTurnId
  ) {
    letterModalOpen.value = true;
  }
}

async function onRetryLetter() {
  if (locked.value || !sessionId.value) return;
  try {
    await letterDraft.retryLoad();
  } catch {
    // handled in letterDraft
  }
}

async function onSelectLetterDraft(planTurnId: string | null) {
  if (locked.value || !sessionId.value) return;
  try {
    await letterDraft.selectDraft(planTurnId);
  } catch {
    // handled in letterDraft
  }
}

async function onSaveLetter() {
  if (locked.value || !sessionId.value) return;
  localBusy.value = true;
  try {
    await letterDraft.saveLetter();
    if (letterDraft.saveNotice.value) {
      notice.value = letterDraft.saveNotice.value;
    }
  } catch {
    // handled in letterDraft
  } finally {
    localBusy.value = false;
  }
}

async function onCopyLetterBody() {
  try {
    const ok = await letterDraft.copyBody();
    if (ok) {
      notice.value = letterDraft.isDirty.value
        ? '文书正文已复制到剪贴板（含未保存修改）。'
        : '文书正文已复制到剪贴板。';
    }
  } catch (cause: any) {
    error.value = safeMessage(cause, '复制正文失败。');
  }
}

function onDownloadLetterTxt() {
  try {
    letterDraft.downloadTxt();
    notice.value = letterDraft.isHistorical.value
      ? '历史文书草稿已生成并下载（包含历史案情未核对标记）。'
      : (letterDraft.isDirty.value ? '文书草稿已下载（包含未保存修改说明）。' : '文书草稿已下载。');
  } catch (cause: any) {
    error.value = safeMessage(cause, '下载文书草稿失败。');
  }
}

function onCloseLetterModal() {
  letterModalOpen.value = false;
}

function onOpenWorkbenchFromTools(): void {
  if (locked.value) return;
  if (canUseHistory.value && Boolean(sessionId.value)) {
    workbenchRequestedTab.value = null;
    workbenchModalOpen.value = true;
  }
}

function onRecoverVersionFromWorkbench(version: RecoverableDocumentVersion) {
  if (locked.value) return;
  if (currentView.value === 'tools' && activeTool.value !== 'documents' && toolsWorkspaceRef.value?.isDirty()) {
    workbenchModalOpen.value = false;
    notice.value = '当前工具有未保存内容，请先保存或下载，再切换到文书起草恢复编辑。';
    return;
  }
  workbenchModalOpen.value = false;
  pendingRecoverVersion.value = version;
  currentView.value = 'tools';
  activeTool.value = 'documents';
}

function onHandoffCalculatorToDraft(payload: CalculatorDraftHandoff) {
  if (locked.value) return;
  pendingDraftPrefill.value = payload;
  currentView.value = 'tools';
  activeTool.value = 'documents';
}

async function onSyncPlanToWorkbench(turn: { turn_id: string; response: { plan?: { evidence_now?: string[]; time_limit?: any } | null } }) {
  const sid = sessionId.value;
  if (!sid || !canUseHistory.value || syncingTurnId.value) return;
  const plan = turn.response?.plan;
  if (!plan) return;

  const targetTurnId = turn.turn_id;
  const latestTurnId = turns.value.at(-1)?.turn_id ?? turns.value.at(-1)?.response?.turn_id ?? targetTurnId;
  syncingTurnId.value = targetTurnId;
  syncedTurnErrors.value = { ...syncedTurnErrors.value, [targetTurnId]: '' };
  syncedTurnNotices.value = { ...syncedTurnNotices.value, [targetTurnId]: '' };

  try {
    const currentWb = await getWorkbench(sid);
    if (sessionId.value !== sid) return;

    const merged = mergePlanIntoWorkbench({
      workbench: currentWb,
      evidenceNow: plan.evidence_now ?? [],
      timeLimit: plan.time_limit ?? null,
      latestTurnId: currentWb.latest_turn_id || latestTurnId,
    });

    if (merged.hasChanges) {
      await updateWorkbench(sid, merged.payload);
      if (sessionId.value !== sid) return;
    }

    syncedTurnNotices.value = {
      ...syncedTurnNotices.value,
      [targetTurnId]: merged.summaryMessage,
    };
  } catch (cause: any) {
    if (sessionId.value !== sid) return;
    syncedTurnErrors.value = {
      ...syncedTurnErrors.value,
      [targetTurnId]: safeMessage(cause, '同步至办理工作台失败，请稍后重试。'),
    };
  } finally {
    if (syncingTurnId.value === targetTurnId) {
      syncingTurnId.value = null;
    }
  }
}

async function onFactsSubmit(updates: Record<string, string | number | boolean | null>) {
  if (locked.value) return;
  localBusy.value = true;
  let saveSuccess = false;
  // 输入框里有未发送的草稿或材料时不自动发送，避免覆盖草稿、误发材料。
  const keepComposer = Boolean(draft.value.trim() || attachments.value.length);
  try {
    await caseManager.saveFactUpdates(updates);
    factsModalOpen.value = false;
    saveSuccess = true;
    if (caseManager.factsError.value) {
      notice.value = '案件事实已保存，但刷新事实列表失败，可稍后点击「核对事实」重试。';
    } else if (keepComposer) {
      notice.value = '案件事实已更新；输入框里的草稿和材料已保留，发送后将按新案情分析。';
    } else {
      notice.value = '案件事实已更新并记录；正在重新分析…';
    }
  } catch (cause: any) {
    error.value = safeMessage(cause, '保存案件事实失败，请核对后重试。');
  } finally {
    localBusy.value = false;
  }

  if (saveSuccess && !keepComposer) {
    await nextTick();
    if (!busy.value && !locked.value) {
      void send('请按我刚确认的案情重新分析');
    }
  }
}

async function jumpToTurn(id?: string) {
  drawer.value = null;
  await nextTick();
  const target = id ? document.getElementById(`live-turn-${id}`) : document.getElementById('live-composer');
  target?.scrollIntoView({
    block: 'start',
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
  });
  target?.focus({ preventScroll: true });
}

function switchView(target: 'consultation' | 'tools') {
  if (locked.value) return;
  if (currentView.value === target) return;
  if (currentView.value === 'tools' && target === 'consultation') {
    if (toolsWorkspaceRef.value?.isDirty()) {
      confirmation.value = {
        kind: 'leave-tool',
        targetView: 'consultation',
      };
      return;
    }
  }
  currentView.value = target;
  drawer.value = null;
}

function switchTool(targetTool: ToolType) {
  if (locked.value) return;
  if (currentView.value === 'tools' && activeTool.value === targetTool) return;
  if (
    currentView.value === 'tools' &&
    toolsWorkspaceRef.value?.isDirty()
  ) {
    confirmation.value = {
      kind: 'leave-tool',
      targetTool,
      targetView: 'tools',
    };
    return;
  }
  currentView.value = 'tools';
  activeTool.value = targetTool;
  drawer.value = null;
}

function onSelectTool(targetTool: ToolType) {
  switchTool(targetTool);
}

function onQuotaUpdate(newQuota: Quota) {
  if (newQuota && typeof newQuota === 'object') {
    quota.value = newQuota;
  }
}

function onBackToConsultation() {
  switchView('consultation');
}

function openMobileTools() {
  if (currentView.value === 'tools') {
    switchView('consultation');
  } else {
    switchTool(activeTool.value);
  }
}

async function openSession(id: string) {
  if (locked.value) return;
  if (currentView.value === 'tools') {
    if (toolsWorkspaceRef.value?.isDirty()) {
      confirmation.value = {
        kind: 'leave-tool',
        targetView: 'consultation',
        pendingAction: () => openSession(id),
      };
      drawer.value = null;
      return;
    }
    currentView.value = 'consultation';
  }
  if (!recoveryNeeded.value && (draft.value.trim() || attachments.value.length)) {
    error.value = '当前有未发送的内容或材料。请先发送，或点击「新咨询」确认清空后再切换记录。';
    drawer.value = null;
    return;
  }
  clearQuickAnswers();
  factsModalOpen.value = false;
  caseManager.resetFacts();
  actionsModalOpen.value = false;
  exportModalOpen.value = false;
  caseActions.resetAll();
  letterModalOpen.value = false;
  letterDraft.resetAll();
  overviewModalOpen.value = false;
  drawer.value = null;
  sharedMaterialStore.clear();
  if (await perform(() => recoveryNeeded.value ? openRecoveredSession(session, id) : session.openSession(id))) {
    if (recoveryNeeded.value) {
      notice.value = '已加载历史记录，未收到回复时的草稿仍保留。请核实内容是否已处理，避免重复发送。';
      recoveryNeeded.value = false;
    }
    historyChecked.value = false;
    await jumpToTurn(turns.value.at(-1)?.turn_id);
  }
}

async function checkHistory() {
  if (locked.value) return;
  historyChecked.value = false;
  if (sessionId.value) {
    await openSession(sessionId.value);
  } else {
    const currentIdentity = identity.value;
    await refreshHistory();
    drawer.value = 'history';
    if (
      !historyError.value &&
      identity.value === currentIdentity &&
      !sessionId.value &&
      recoveryNeeded.value
    ) {
      historyChecked.value = true;
    }
  }
}

function resumeEditingUnsubmitted() {
  if (
    locked.value ||
    !recoveryNeeded.value ||
    !canUseHistory.value ||
    Boolean(sessionId.value) ||
    !historyChecked.value
  ) {
    return;
  }
  recoveryNeeded.value = false;
  historyChecked.value = false;
  notice.value = '已确认未提交并解除发送锁定，草稿与材料已保留，可继续编辑。';
}

function performNewCase() {
  clearQuickAnswers();
  factsModalOpen.value = false;
  caseManager.resetFacts();
  actionsModalOpen.value = false;
  exportModalOpen.value = false;
  caseActions.resetAll();
  letterModalOpen.value = false;
  letterDraft.resetAll();
  workbenchModalOpen.value = false;
  overviewModalOpen.value = false;
  session.newCase();
  toolsGeneration.value++;
  sharedMaterialStore.clear();
  toolsWorkspaceRef.value?.resetAllTools();
  error.value = '';
  notice.value = '';
  dismissedPollingNotice.value = '';
  recoveryNeeded.value = false;
  historyChecked.value = false;
  reviewModalOpen.value = false;
  drawer.value = null;
  void nextTick(() => composer.value?.focus());
}

function requestNew() {
  if (locked.value) return;
  if (currentView.value === 'tools') {
    if (toolsWorkspaceRef.value?.isDirty()) {
      confirmation.value = {
        kind: 'leave-tool',
        targetView: 'consultation',
        pendingAction: () => requestNew(),
      };
      return;
    }
    currentView.value = 'consultation';
  }
  if (draft.value.trim() || attachments.value.length) {
    confirmation.value = { kind: 'new' };
  } else {
    performNewCase();
  }
}

async function confirmAction() {
  if (locked.value || !confirmation.value) return;
  const action = confirmation.value;
  let ok = false;
  if (action.kind === 'delete' && action.session) {
    ok = await perform(() => session.deleteSession(action.session!.session_id));
  }
  if (action.kind === 'new') {
    performNewCase();
    ok = true;
  }
  if (action.kind === 'leave-tool') {
    const rawSources = toolsWorkspaceRef.value?.getActiveToolRawSources() ?? [];
    if (rawSources.length > 0) {
      const ok = sharedMaterialStore.captureIfValid({
        identity: identity.value,
        userId: currentUserId.value,
        sessionId: sessionId.value,
        generation: toolsGeneration.value,
        sources: rawSources,
      });
      if (!ok) {
        sharedMaterialStore.clear();
        notice.value = '当前工具材料超出上限（12000字）或格式无效，未保留为上次材料，已清除旧材料缓存。';
      }
    }
    const isPracticalToPractical =
      action.targetView === 'tools' &&
      isPracticalSkill(activeTool.value) &&
      isPracticalSkill(action.targetTool);
    if (!isPracticalToPractical) {
      toolsWorkspaceRef.value?.resetActiveTool();
    }
    if (action.targetView === 'consultation') {
      currentView.value = 'consultation';
    } else if (action.targetTool) {
      currentView.value = 'tools';
      activeTool.value = action.targetTool;
    }
    const pending = action.pendingAction;
    confirmation.value = null;
    drawer.value = null;
    if (pending) {
      await pending();
    }
    await nextTick();
    composer.value?.focus();
    return;
  }
  if (action.kind === 'logout') {
    toolsGeneration.value++;
    clearQuickAnswers();
    sharedMaterialStore.clear();
    poller.stop();
    customModel.clearSecrets();
    factsModalOpen.value = false;
    caseManager.resetFacts();
    actionsModalOpen.value = false;
    exportModalOpen.value = false;
    caseActions.resetAll();
    letterModalOpen.value = false;
    letterDraft.resetAll();
    workbenchModalOpen.value = false;
    overviewModalOpen.value = false;
    modelDialogOpen.value = false;
    reviewModalOpen.value = false;
    ok = await perform(session.logout, '退出请求未确认；本页已清空，请刷新页面核实账户状态。');
    confirmation.value = null;
    drawer.value = null;
  }
  if (ok) {
    confirmation.value = null;
    drawer.value = null;
    await nextTick();
    composer.value?.focus();
  }
}

async function send(messageOverride?: string | Event) {
  if (typeof messageOverride === 'string') {
    draft.value = messageOverride;
  }
  if (blockReason.value) return;
  clearQuickAnswers();
  pendingMessage.value = draft.value.trim();
  pendingSentAt.value = new Date().toISOString();
  recoveryNeeded.value = false;
  historyChecked.value = false;
  const snapshot = canSelectModel.value ? customModel.getSnapshot() : null;
  const providerId = canSelectModel.value && !snapshot ? platformModels.selectedProviderId.value : null;
  const ok = await perform(
    () => session.send(draft.value, { custom_provider: snapshot, provider_id: providerId }),
    '未收到完整答复。草稿已保留，请先查看历史记录，避免重复发送。'
  );
  if (isUnmounted) return;
  pendingMessage.value = '';
  pendingSentAt.value = '';
  if (ok) {
    attachmentDraftTexts.value = {};
    attachmentPreviewFiles.value = {};
    await jumpToTurn(turns.value.at(-1)?.turn_id);
    if (session.draft.value && session.attachments.value.length) {
      notice.value = '本次服务受限或未完成材料绑定，已保留未绑定材料与草稿，可手动再次发送。';
    }
  } else {
    const isUserAbort =
      lastPerformError instanceof DOMException && lastPerformError.name === 'AbortError'
        || (typeof lastPerformError === 'object' && lastPerformError !== null && (lastPerformError as { name?: string }).name === 'AbortError');
    if (isUserAbort) {
      error.value = '';
      notice.value = '已停止等待本次响应。服务端可能仍在处理，草稿已保留，请先核对历史记录，避免重复发送。';
      recoveryNeeded.value = true;
      historyChecked.value = false;
    } else if (!sessionExpired.value && requiresSubmissionRecovery(lastPerformError)) {
      recoveryNeeded.value = true;
      historyChecked.value = false;
    }
  }
}

function cancelSend() {
  session.cancelSend();
}

function shortcut(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    resetComposition();
    return;
  }
  if (shouldSubmitComposer(event, compositionTracker)) {
    // 兼容快捷键发送：普通 Enter 与 (event.ctrlKey || event.metaKey)
    event.preventDefault();
    void send();
  } else if (
    event.repeat &&
    event.key === 'Enter' &&
    !event.shiftKey &&
    !event.altKey &&
    !isComposing.value &&
    !event.isComposing &&
    event.keyCode !== 229
  ) {
    event.preventDefault();
  }
}

async function upload(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = [...(input.files ?? [])];
  input.value = '';
  if (locked.value || !files.length) return;
  if (attachments.value.length + files.length > 3) {
    error.value = '每轮最多上传 3 份材料，请减少选择数量。';
    return;
  }
  const invalid = files.map(attachmentFileError).find(Boolean);
  if (invalid) {
    error.value = invalid;
    return;
  }
  dismissedPollingNotice.value = '';
  localBusy.value = true;
  try {
    for (const file of files) {
      let uploadedId: string | null = null;
      if (!await perform(async () => {
        const uploaded = await session.upload(file);
        uploadedId = uploaded.id;
      }, '上传未完成，请检查文件后重试。')) break;
      if (uploadedId) {
        attachmentPreviewFiles.value = { ...attachmentPreviewFiles.value, [uploadedId]: file };
      }
    }
    if (hasConversation.value) {
      reviewModalOpen.value = true;
    }
  } finally {
    localBusy.value = false;
  }
}

function updateAttachmentDraftText(id: string, text: string) {
  attachmentDraftTexts.value = { ...attachmentDraftTexts.value, [id]: text };
}

async function confirmAttachment(id: string, text: string) {
  if (!locked.value && await perform(() => session.confirmAttachment(id, text))) {
    const nextDrafts = { ...attachmentDraftTexts.value };
    delete nextDrafts[id];
    attachmentDraftTexts.value = nextDrafts;
  }
}

async function removeAttachment(id: string) {
  if (!locked.value && await perform(() => session.removeAttachment(id))) {
    const nextDrafts = { ...attachmentDraftTexts.value };
    delete nextDrafts[id];
    attachmentDraftTexts.value = nextDrafts;
    const nextFiles = { ...attachmentPreviewFiles.value };
    delete nextFiles[id];
    attachmentPreviewFiles.value = nextFiles;
  }
}

async function refreshAttachment(id: string) {
  dismissedPollingNotice.value = '';
  if (!locked.value && await perform(() => session.refreshAttachment(id))) poller.reset();
}

function chooseScenario(item: ScenarioItem | string) {
  if (locked.value) return;
  const text = typeof item === 'string' ? item : item.example;
  if (draft.value.trim()) {
    notice.value = '已有草稿，未覆盖。你可以直接修改咨询内容。';
    return;
  }
  draft.value = text;
  void nextTick(() => composer.value?.focus());
}

async function regenerate() {
  if (locked.value || account.value?.privacy_acceptance_required) return;
  regenerating.value = true;
  recoveryNeeded.value = false;
  historyChecked.value = false;
  const snapshot = customModel.getSnapshot();
  const providerId = snapshot ? null : platformModels.selectedProviderId.value;
  const ok = await perform(() => regenerateLatest(session, { custom_provider: snapshot, provider_id: providerId }), '重新生成未完成，请先查看历史记录。');
  regenerating.value = false;
  if (ok) {
    await jumpToTurn(turns.value.at(-1)?.turn_id);
    if (latestResponse.value?.degraded) {
      notice.value = '自动生成仍未完成，已保留本轮规则方案。';
    }
  } else {
    recoveryNeeded.value = requiresSubmissionRecovery(lastPerformError);
    historyChecked.value = false;
  }
}
function turnSourceText(index: number): string {
  return buildCaseSourceText(turns.value.slice(0, index + 1));
}
</script>

<template>
  <div class="live-app">
    <a href="#live-main" class="live-skip">跳至主要内容</a>

    <!-- Top Header Bar -->
    <header class="live-header">
      <a href="#" class="live-brand" @click.prevent="requestNew">
        <BrandMark size="md" />
        <span>维权助手<small>把事情说清，把下一步理清</small></span>
      </a>

      <div class="live-header-center"></div>

      <nav aria-label="主要操作">
        <button
          v-if="canUseHistory"
          type="button"
          class="live-text-button live-mobile-only"
          :disabled="!initialized || locked"
          aria-label="查看历史咨询记录"
          @click="drawer = 'history'"
        >
          记录
        </button>
        <button
          v-if="currentView !== 'tools'"
          type="button"
          class="live-text-button live-mobile-only"
          :disabled="!initialized || locked"
          aria-label="打开独立法律工具"
          @click="openMobileTools"
        >
          工具
        </button>
        <button
          type="button"
          class="live-text-button"
          :disabled="!initialized || locked"
          @click="requestNew"
        >
          新咨询
        </button>
        <button
          v-if="identity === 'account'"
          type="button"
          class="live-text-button"
          :disabled="locked"
          @click="confirmation = { kind: 'logout' }"
        >
          退出账户
        </button>
        <button
          v-else-if="identity !== 'local'"
          type="button"
          class="live-button live-primary live-header-auth-btn"
          :disabled="!initialized || locked"
          @click="openAuth"
        >
          登录 / 注册
        </button>
        <span v-else class="live-local-label">本地测试</span>
      </nav>
    </header>

    <!-- Main Layout: Icon rail + Sidebar + Main Area + Details -->
    <div class="live-layout" :class="{ 'has-conversation': hasConversation && currentView === 'consultation', 'details-collapsed': detailsCollapsed }">
      <!-- Leftmost Fixed Narrow Icon Rail (Farui / Codex Style) -->
      <nav class="sidebar-feature-nav live-icon-rail" aria-label="功能导航">
        <button
          type="button"
          class="rail-item"
          :class="{ 'is-active': currentView === 'consultation' }"
          aria-label="智能咨询"
          title="智能咨询"
          @click="switchView('consultation')"
        >
          <MessageSquare :size="18" aria-hidden="true" />
          <span class="rail-item-name">咨询</span>
        </button>
        <button
          type="button"
          class="rail-item"
          :class="{ 'is-active': currentView === 'tools' && isMaterialsGroup(activeTool) }"
          aria-label="材料分析"
          title="材料分析"
          @click="switchTool('materials')"
        >
          <FileCheck :size="18" aria-hidden="true" />
          <span class="rail-item-name">材料</span>
        </button>
        <button
          type="button"
          class="rail-item"
          :class="{ 'is-active': currentView === 'tools' && isCommunicationGroup(activeTool) }"
          aria-label="沟通助手"
          title="沟通助手"
          @click="switchTool('negotiation')"
        >
          <Handshake :size="18" aria-hidden="true" />
          <span class="rail-item-name">沟通</span>
        </button>
        <button
          type="button"
          class="rail-item"
          :class="{ 'is-active': currentView === 'tools' && isDocumentsGroup(activeTool) }"
          aria-label="文书起草"
          title="文书起草"
          @click="switchTool('documents')"
        >
          <FileEdit :size="18" aria-hidden="true" />
          <span class="rail-item-name">文书</span>
        </button>
        <button
          type="button"
          class="rail-item"
          :class="{ 'is-active': currentView === 'tools' && isLawsGroup(activeTool) }"
          aria-label="法规查询"
          title="法规查询"
          @click="switchTool('laws')"
        >
          <BookOpen :size="18" aria-hidden="true" />
          <span class="rail-item-name">法规</span>
        </button>
        <button
          type="button"
          class="rail-item secondary-rail-item"
          :class="{ 'is-active': currentView === 'tools' && activeTool === 'skills' }"
          aria-label="技能中心"
          title="技能中心"
          @click="switchTool('skills')"
        >
          <LayoutGrid :size="18" aria-hidden="true" />
          <span class="rail-item-name">技能</span>
        </button>
      </nav>

      <!-- Column 1: History Sidebar (Desktop) -->
      <aside class="live-sidebar">
        <button
          type="button"
          class="live-button live-primary live-wide"
          :disabled="!initialized || locked"
          @click="requestNew"
        >
          <Plus :size="15" aria-hidden="true" />
          <span>新建咨询</span>
        </button>

        <HistoryList
          :sessions="sessions"
          :show-expiry="identity === 'account'"
          :selected="sessionId"
          :busy="locked || !initialized"
          :enabled="canUseHistory"
          :failed="Boolean(historyError)"
          :search-query="caseManager.searchQuery.value"
          :archived-filter="caseManager.archivedFilter.value"
          @open="openSession"
          @remove="confirmation = { kind: 'delete', session: $event }"
          @refresh="refreshHistory"
          @login="openAuth"
          @search="onSearchHistory"
          @filter-change="onFilterHistory"
          @rename="onRenameSession"
          @toggle-pin="onTogglePinSession"
          @toggle-archive="onToggleArchiveSession"
          @open-overview="openOverviewModal"
        />

        <div class="live-account-panel">
          <p class="live-account-title">
            <span>{{ identity === 'local' ? '本地测试环境' : account?.user.email || '未登录' }}</span>
            <span v-if="account?.user.status && account.user.status !== 'active'" class="live-badge">未验证</span>
          </p>
          <div v-if="canSelectModel" class="live-sidebar-model-wrap">
            <div class="live-sidebar-model-info">
              <span class="live-sidebar-model-label">当前模型：</span>
              <span class="live-sidebar-model-name">{{ customModel.isCustomActive.value ? customModel.shortLabel.value : platformModels.shortLabel.value }}</span>
              <button
                type="button"
                class="live-inline-action-link live-model-config-link"
                :disabled="locked"
                aria-label="打开模型与咨询引擎设置"
                @click="openModelDialog"
              >
                设置
              </button>
            </div>
          </div>
          <p class="live-quota">{{ quotaText }}</p>
          <div class="live-footer-bottom-row">
            <button
              v-if="privacy"
              type="button"
              class="live-text-button live-privacy-link"
              @click="openPolicy('read')"
            >
              隐私保护声明
            </button>
            <div class="live-theme-toggle" role="group" aria-label="界面外观主题">
              <button
                v-for="opt in THEME_OPTIONS"
                :key="opt.mode"
                type="button"
                class="live-theme-btn"
                :class="{ 'is-active': theme.mode.value === opt.mode }"
                :aria-pressed="theme.mode.value === opt.mode"
                :aria-label="opt.ariaLabel"
                :title="opt.ariaLabel"
                @click="theme.setMode(opt.mode)"
              >
                <Monitor v-if="opt.mode === 'system'" :size="12" aria-hidden="true" />
                <Sun v-else-if="opt.mode === 'light'" :size="12" aria-hidden="true" />
                <Moon v-else :size="12" aria-hidden="true" />
                <span>{{ opt.label }}</span>
              </button>
            </div>
          </div>
        </div>
      </aside>

      <!-- Splitter: History / Main -->
      <div
        class="live-splitter left-splitter"
        :class="{ 'is-dragging': panels.isDragging.value === 'left' }"
        role="separator"
        aria-orientation="vertical"
        aria-label="调整咨询记录宽度"
        tabindex="0"
        :aria-valuemin="panels.MIN_LEFT_WIDTH"
        :aria-valuemax="panels.maxLeftWidth.value"
        :aria-valuenow="Math.round(panels.effectiveLeftWidth.value)"
        @pointerdown="panels.onPointerDown('left', $event)"
        @pointermove="panels.onPointerMove($event)"
        @pointerup="panels.onPointerUp($event)"
        @pointercancel="panels.onPointerCancel($event)"
        @lostpointercapture="panels.onLostPointerCapture($event)"
        @keydown="panels.onKeyDown('left', $event)"
        @dblclick="panels.resetDefault('left')"
      />

      <!-- Column 2: Main Area (Home or Active Consultation) -->
      <main id="live-main" class="live-main" :class="{ 'is-home': !hasConversation && currentView === 'consultation', 'is-tools': currentView === 'tools' }" tabindex="-1">
        <!-- Live Feedback -->
        <LiveFeedback
          :error="error"
          :notice="notice"
          :polling-notice="activePollingNotice"
          @clear-error="error = ''"
          @clear-notice="notice = ''"
          @clear-polling-notice="dismissPollingNotice"
        />

        <!-- Tools Workspace View -->
        <ToolsWorkspace
          v-if="currentView === 'tools'"
          ref="toolsWorkspaceRef"
          :active-tool="activeTool"
          :generation="toolsGeneration"
          :identity="identity"
          :user-id="account?.user?.id ?? null"
          :current-session-id="sessionId"
          :current-session-title="caseTitle"
          :active-model-label="customModel.isCustomActive.value ? customModel.shortLabel.value : platformModels.shortLabel.value"
          :is-custom-model="customModel.isCustomActive.value"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="effectiveToolProviderId"
          :active-provider="platformModels.activeProvider.value"
          :pending-recover-version="pendingRecoverVersion"
          :pending-draft-prefill="pendingDraftPrefill"
          @select-tool="onSelectTool"
          @back-to-consultation="onBackToConsultation"
          @login-request="openAuth"
          @quota-update="onQuotaUpdate"
          @quota-refresh="session.refreshQuota"
          @open-workbench="onOpenWorkbenchFromTools"
          @recovered-version-consumed="pendingRecoverVersion = null"
          @handoff-to-draft="onHandoffCalculatorToDraft"
          @draft-prefill-consumed="pendingDraftPrefill = null"
        />

        <template v-else>
        <!-- Shared Recovery / Reconnect Actions -->
        <div v-if="!initialized" class="live-recovery">
          <p>服务连接未就绪，可保留草稿并重新连接。</p>
          <button
            type="button"
            class="live-button live-button-sm"
            :disabled="locked"
            @click="initialize"
          >
            重新连接
          </button>
        </div>
        <div v-else-if="recoveryNeeded" class="live-recovery" role="status">
          <p v-if="canUseHistory">未收到完整答复。草稿已保留，请先查看历史记录，避免重复发送。</p>
          <p v-else>未收到完整答复。试用咨询不保存历史记录，草稿已保留，可稍候重试或另开咨询。</p>
          <div class="live-recovery-btn-group">
            <button
              v-if="canUseHistory"
              type="button"
              class="live-button live-button-sm"
              :disabled="locked"
              @click="checkHistory"
            >
              核对历史记录
            </button>
            <button
              v-else
              type="button"
              class="live-button live-button-sm"
              :disabled="locked"
              @click="requestNew"
            >
              另开咨询
            </button>
            <button
              v-if="canUseHistory && !sessionId && historyChecked"
              type="button"
              class="live-button live-button-sm"
              :disabled="locked"
              @click="resumeEditingUnsubmitted"
            >
              已核对未提交，继续编辑
            </button>
          </div>
        </div>

        <!-- View A: Homepage (No turns yet) -->
        <div v-if="!hasConversation" class="live-home-workspace live-home-wrap">
          <!-- Hero Heading -->
          <section class="live-home">
            <p class="live-home-eyebrow">现行法规依据 · 结构化行动方案</p>
            <h1>先把事情说清楚</h1>
            <p class="live-home-intro">
              直接说遇到了什么，不用写完整，也不用懂法律；缺少的信息可以在后面补充。
            </p>
          </section>

          <!-- Composer Section (Input Priority: DOM order before starters) -->
          <section class="live-home-composer-wrap">
            <form id="live-composer" class="live-composer" tabindex="-1" @submit.prevent="send">
              <label for="live-message" class="live-visually-hidden">说说你的情况</label>
              <textarea
                id="live-message"
                ref="composer"
                v-model="draft"
                rows="3"
                :disabled="locked"
                placeholder="简要描述你遇到的纠纷（例如：房东扣押金不退、买到假货、拖欠加班费…）"
                aria-describedby="live-compose-hint"
                @compositionstart="onCompositionStart"
                @compositionend="onCompositionEnd"
                @keydown="shortcut"
                @blur="resetComposition"
              />

              <PiiMaskActions v-model="draft" :scope="piiMaskScope" :disabled="locked" />
              <div class="live-composer-toolbar">
                <div class="live-composer-toolbar-left">
                  <ModelPicker
                    v-if="canSelectModel"
                    :platform-manager="platformModels"
                    :custom-active="customModel.isCustomActive.value"
                    :custom-label="customModel.shortLabel.value"
                    :custom-title="customModel.fullTitle.value"
                    :disabled="locked"
                    placement="top"
                    compact
                    @select-platform="onSelectPlatformModel"
                    @open-settings="openModelDialog"
                  />
                  <input
                    id="live-file-input"
                    ref="fileInput"
                    type="file"
                    class="live-file-input"
                    accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                    multiple
                    :disabled="locked || !canUseHistory || attachments.length >= 3"
                    tabindex="-1"
                    aria-label="选择咨询材料"
                    @change="upload"
                  />
                  <button
                    type="button"
                    class="live-text-button live-upload-btn"
                    :disabled="locked || !canUseHistory || attachments.length >= 3"
                    @click="fileInput?.click()"
                  >
                    上传材料<span class="live-upload-format"> · PDF / 图片</span>
                  </button>
                </div>

                <div class="live-send-actions">
                  <span class="live-count">{{ draftLength }} / {{ maxLength }}</span>
                  <button type="submit" class="live-button live-primary live-send-btn" :disabled="Boolean(blockReason)">
                    <span>{{ busy ? '处理中…' : '发送' }}</span>
                    <ArrowUp v-if="!busy" :size="14" aria-hidden="true" />
                  </button>
                </div>
              </div>

              <p id="live-compose-hint" class="live-composer-hint">
                <span v-if="initialized && identity === 'guest'">
                  <template v-if="anonymousTrialEnabled">
                    发送前可
                    <button
                      type="button"
                      class="live-inline-action-link"
                      :disabled="locked || !initialized"
                      @click="openAuth"
                    >
                      登录账户
                    </button>
                    或
                    <button
                      type="button"
                      class="live-inline-action-link"
                      :disabled="locked || !initialized"
                      @click="openPolicy('trial')"
                    >
                      开启免费试用
                    </button>
                    · 请隐去身份证号、银行卡号等无关敏感信息。
                  </template>
                  <template v-else>
                    当前仅限受邀/已注册账户登录使用，发送前请
                    <button
                      type="button"
                      class="live-inline-action-link"
                      :disabled="locked || !initialized"
                      @click="openAuth"
                    >
                      登录账户
                    </button>
                    · 请隐去身份证号、银行卡号等无关敏感信息。
                  </template>
                </span>
                <template v-else>
                  {{ blockReason || 'Enter 发送；Shift + Enter 换行。请隐去身份证号、银行卡号等无关敏感信息。' }}
                </template>
              </p>
            </form>

            <!-- Identity Strip: placed cleanly beneath the composer so Hero retains top focus -->
            <div v-if="initialized && identity === 'guest'" class="live-identity-strip">
              <template v-if="anonymousTrialEnabled">
                <p>未登录用户可免费试用，发送前需先确认隐私保护声明。</p>
                <div class="live-identity-actions">
                  <button
                    type="button"
                    class="live-button live-button-sm"
                    :disabled="locked || !initialized"
                    @click="openPolicy('trial')"
                  >
                    阅读政策并开始试用
                  </button>
                </div>
              </template>
              <template v-else>
                <p>当前仅限受邀/已注册账户登录使用，暂未开放匿名试用。</p>
                <div class="live-identity-actions">
                  <button
                    type="button"
                    class="live-button live-button-sm live-primary"
                    :disabled="locked || !initialized"
                    @click="openAuth"
                  >
                    登录账户
                  </button>
                </div>
              </template>
            </div>
            <div v-else-if="identity === 'trial'" class="live-identity-strip">
              <p>{{ quotaText }} · 试用咨询不保存历史记录</p>
              <button
                v-if="privacy"
                type="button"
                class="live-text-button live-privacy-link"
                @click="openPolicy('read')"
              >
                隐私保护声明
              </button>
            </div>
            <div v-else-if="identity === 'account'" class="live-identity-strip live-mobile-only">
              <p>{{ account?.user.email }} · {{ quotaText }}</p>
              <button
                v-if="privacy"
                type="button"
                class="live-text-button live-privacy-link"
                @click="openPolicy('read')"
              >
                隐私保护声明
              </button>
            </div>

            <!-- Unconfirmed Attachments Review Section -->
            <section v-if="attachments.length" class="live-materials">
              <h2>发送前核对材料</h2>
              <p class="live-muted">每份材料都需要确认；未确认的材料不会发送。</p>
              <AttachmentReview
                v-for="attachment in attachments"
                :key="attachment.id"
                :attachment="attachment"
                :busy="locked"
                :draft-text="attachmentDraftTexts[attachment.id] ?? null"
                :preview-file="attachmentPreviewFiles[attachment.id] ?? null"
                @update:draft-text="updateAttachmentDraftText"
                @confirm="confirmAttachment"
                @remove="removeAttachment(attachment.id)"
                @refresh="refreshAttachment(attachment.id)"
              />
            </section>
          </section>

          <!-- Starters / Scenario Grid -->
          <ScenarioGrid @select="chooseScenario" />
        </div>

        <!-- Consultation View State -->
        <div v-else class="live-case-workspace live-active-consultation">
          <!-- Mid-edge toggle arrow for desktop Case Details sidebar -->
          <button
            type="button"
            class="details-edge-toggle-btn"
            :class="{ 'is-collapsed': detailsCollapsed }"
            :aria-label="detailsCollapsed ? '展开案件资料' : '收起案件资料'"
            :title="detailsCollapsed ? '展开案件资料' : '收起案件资料'"
            :aria-expanded="!detailsCollapsed"
            @click="detailsCollapsed = !detailsCollapsed"
          >
            <ChevronLeft v-if="detailsCollapsed" :size="15" aria-hidden="true" />
            <ChevronRight v-else :size="15" aria-hidden="true" />
          </button>

          <!-- Dynamic Case Header (Always visible in consultation view) -->
          <div class="case-header-bar">
            <div class="desktop-header-row">
              <div class="case-header-left">
                <button
                  type="button"
                  class="back-home-btn"
                  aria-label="返回首页"
                  :disabled="locked"
                  @click="requestNew"
                >
                  <ArrowLeft :size="16" aria-hidden="true" />
                </button>
                <div class="case-title-wrap">
                  <h1 class="case-title">{{ caseTitle }}</h1>
                  <span v-if="displayTopicLabel" class="case-topic-tag">{{ displayTopicLabel }}</span>
                </div>
                <span
                  class="case-stage-badge"
                  :class="[`badge-${caseStageVariant}`, `stage-${caseStageVariant}`]"
                >
                  {{ caseStageText }}
                </span>
              </div>
              <div class="case-header-right">
                <button
                  v-if="canUseHistory && sessionId"
                  type="button"
                  class="live-button live-button-sm live-primary case-battle-pack-header-btn"
                  :disabled="locked"
                  aria-label="打开维权作战包"
                  title="一键打开本案维权作战包（证据体检、官方平台逐栏复制清单、Word 导出）"
                  @click="openWorkbenchModal('battle-pack')"
                >
                  <ShieldCheck :size="14" aria-hidden="true" />
                  <span>作战包</span>
                </button>
                <button
                  type="button"
                  class="live-button live-button-sm case-workbench-header-btn"
                  :disabled="locked"
                  aria-label="打开办理工作台"
                  title="打开办理工作台（证据台账、办理提醒、文书版本、交接材料包）"
                  @click="openWorkbenchModal('evidence')"
                >
                  <Briefcase :size="14" aria-hidden="true" />
                  <span>工作台</span>
                </button>
                <button
                  type="button"
                  class="live-text-button live-mobile-only drawer-toggle-btn"
                  aria-label="查看案件资料"
                  @click="drawer = 'details'"
                >
                  <FileText :size="16" aria-hidden="true" />
                  <span>案件资料</span>
                </button>
              </div>
            </div>
          </div>

          <!-- Independent Scrollable Conversation Stream -->
          <div id="thread" class="live-case-thread live-dialogue" role="region" aria-label="对话记录">
            <div class="thread-inner">
              <div
                v-for="(turn, index) in turns"
                :key="turn.turn_id"
                :id="`live-turn-${turn.turn_id}`"
                class="live-turn turn-group"
                tabindex="-1"
              >
                <UserMessage
                  :message="turn.user_message"
                  :created-at="turn.created_at"
                />
                <ResponseDocument
                  :response="turn.response"
                  :source-text="turnSourceText(index)"
                  :answered="index < turns.length - 1"
                  :can-regenerate="index === turns.length - 1 && canUseHistory && eligibleForRegeneration(turn.response)"
                  :busy="locked"
                  :questions-in-dock="index === turns.length - 1 && activeFollowupQuestions.length > 0"
                  :can-sync-workbench="Boolean(sessionId && canUseHistory)"
                  :syncing-workbench="syncingTurnId === turn.turn_id"
                  :sync-status-message="syncedTurnNotices[turn.turn_id] || ''"
                  :sync-error-message="syncedTurnErrors[turn.turn_id] || ''"
                  :animate-reveal="turn.turn_id === freshTurnId"
                  @regenerate="regenerate"
                  @new-case="requestNew"
                  @jump-latest="jumpToTurn(turns.at(-1)?.turn_id)"
                  @sync-workbench="onSyncPlanToWorkbench(turn)"
                  @reveal-complete="session.markTurnRevealed(turn.turn_id)"
                />
              </div>

              <!-- Live Progress for Active Turn -->
              <div v-if="busy" class="live-turn turn-group live-active-turn" aria-live="polite">
                <UserMessage
                  v-if="pendingMessage"
                  :message="pendingMessage"
                  :created-at="pendingSentAt"
                />
                <LiveProgress :stage="stage" :preview="preview" :can-cancel="busy" @cancel="cancelSend" />
              </div>
            </div>
          </div>

          <!-- Pinned Bottom Compact Composer Dock -->
          <div id="live-composer-dock" class="live-case-composer-dock docked-composer-area">
            <div class="composer-dock-inner">
              <!-- Compact Materials Pill / Bar in Dock -->
              <section v-if="attachments.length" class="docked-materials-bar docked-materials" aria-label="待发送材料">
                <div class="docked-materials-summary">
                  <FileText :size="15" class="docked-materials-icon" aria-hidden="true" />
                  <span class="docked-materials-count">材料 ({{ attachments.length }}/3)</span>
                  <span
                    class="live-status-pill"
                    :class="hasUnconfirmedAttachments ? 'is-pending' : 'is-confirmed'"
                  >
                    {{ hasUnconfirmedAttachments ? '待核对' : '已确认' }}
                  </span>
                </div>
                <div class="docked-materials-actions">
                  <button
                    type="button"
                    class="live-button live-button-sm live-review-trigger-btn"
                    :disabled="locked"
                    aria-haspopup="dialog"
                    @click="reviewModalOpen = true"
                  >
                    {{ hasUnconfirmedAttachments ? '核对材料' : '查看材料' }}
                  </button>
                </div>
              </section>

              <!-- Target 1: Active pending questions banner in composer dock -->
              <div
                v-if="activeFollowupQuestions.length > 0"
                id="live-pending-question-dock"
                class="live-pending-question-dock"
                data-testid="live-pending-question"
                role="region"
                aria-label="当前待答问题"
              >
                <div class="live-pending-question-header">
                  <span class="live-pending-question-badge">待补充信息</span>
                  <span class="live-pending-question-tip">{{ resolveQuestionAnswerHint(activeFollowupQuestions) }}</span>
                </div>
                <ol class="live-pending-question-list">
                  <li
                    v-for="(question, index) in activeFollowupQuestions"
                    :key="index"
                    class="live-pending-question-item"
                  >
                    <div class="live-pending-question-main">
                      <span class="live-pending-question-num">{{ index + 1 }}.</span>
                      <span class="live-pending-question-text">{{ question }}</span>
                    </div>
                    <div
                      v-if="detectQuestionQuickType(question) !== 'none'"
                      class="live-pending-question-actions"
                    >
                      <template v-if="detectQuestionQuickType(question) === 'boolean'">
                        <button
                          type="button"
                          class="live-quick-btn"
                          :class="{ 'is-active': quickAnswers[index] === '是' }"
                          :disabled="locked"
                          @click="onSelectQuickBoolean(index, '是')"
                        >
                          是
                        </button>
                        <button
                          type="button"
                          class="live-quick-btn"
                          :class="{ 'is-active': quickAnswers[index] === '否' }"
                          :disabled="locked"
                          @click="onSelectQuickBoolean(index, '否')"
                        >
                          否
                        </button>
                        <button
                          type="button"
                          class="live-quick-btn"
                          :class="{ 'is-active': quickAnswers[index] === '不确定' }"
                          :disabled="locked"
                          @click="onSelectQuickBoolean(index, '不确定')"
                        >
                          不确定
                        </button>
                      </template>
                      <template v-else-if="detectQuestionQuickType(question) === 'amount'">
                        <div class="live-quick-amount-wrap">
                          <input
                            type="number"
                            class="live-quick-amount-input"
                            :value="quickAmountValues[index] || ''"
                            placeholder="金额"
                            min="0"
                            step="any"
                            aria-label="快捷金额输入"
                            :disabled="locked"
                            @input="onQuickAmountInput(index, ($event.target as HTMLInputElement).value)"
                          />
                          <span class="live-quick-amount-suffix">元</span>
                        </div>
                      </template>
                    </div>
                  </li>
                </ol>
              </div>

              <form
                id="live-composer"
                class="live-composer compact-composer"
                :class="{ 'is-expanded': isComposerFocused || Boolean(draft.trim()) }"
                tabindex="-1"
                @submit.prevent="send"
              >
                <label for="live-message" class="live-visually-hidden">继续补充或追问</label>
                <textarea
                  id="live-message"
                  ref="composer"
                  v-model="draft"
                  rows="1"
                  :disabled="locked"
                  :placeholder="followupPlaceholder"
                  aria-describedby="live-compose-hint"
                  @focus="isComposerFocused = true; syncComposerHeight()"
                  @blur="onFollowupBlur"
                  @input="syncComposerHeight"
                  @compositionstart="onCompositionStart"
                  @compositionend="onCompositionEnd"
                  @keydown="shortcut"
                />

                <PiiMaskActions v-model="draft" :scope="piiMaskScope" :disabled="locked" />
                <div class="live-composer-toolbar">
                  <div class="live-composer-toolbar-left">
                    <ModelPicker
                      v-if="canSelectModel"
                      :platform-manager="platformModels"
                      :custom-active="customModel.isCustomActive.value"
                      :custom-label="customModel.shortLabel.value"
                      :custom-title="customModel.fullTitle.value"
                      :disabled="locked"
                      placement="top"
                      compact
                      @select-platform="onSelectPlatformModel"
                      @open-settings="openModelDialog"
                    />
                    <input
                      id="live-file-input"
                      ref="fileInput"
                      type="file"
                      class="live-file-input"
                      accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                      multiple
                      :disabled="locked || !canUseHistory || attachments.length >= 3"
                      tabindex="-1"
                      aria-label="选择咨询材料"
                      @change="upload"
                    />
                    <button
                      type="button"
                      class="live-text-button live-upload-btn"
                      :disabled="locked || !canUseHistory || attachments.length >= 3"
                      @click="fileInput?.click()"
                    >
                      上传材料<span class="live-upload-format"> · PDF / 图片</span>
                    </button>
                  </div>

                  <div class="live-send-actions">
                    <span class="live-count">{{ draftLength }} / {{ maxLength }}</span>
                    <button
                      id="case-send"
                      type="submit"
                      class="live-button live-primary live-send-btn"
                      :disabled="Boolean(blockReason)"
                    >
                      <span>{{ busy ? '处理中…' : '发送' }}</span>
                      <ArrowUp v-if="!busy" :size="13" aria-hidden="true" />
                    </button>
                  </div>
                </div>

                <p id="live-compose-hint" class="live-composer-hint">
                  {{ blockReason || 'Enter 发送；Shift + Enter 换行。' }}
                </p>
              </form>
            </div>
          </div>
        </div>
        </template>
      </main>

      <!-- Splitter: Main / Case Details (Desktop >= 1200px) -->
      <div
        v-if="hasConversation && currentView === 'consultation'"
        class="live-splitter right-splitter desktop-details-col"
        :class="{ 'is-dragging': panels.isDragging.value === 'right' }"
        role="separator"
        aria-orientation="vertical"
        aria-label="调整案件资料宽度"
        tabindex="0"
        :aria-valuemin="panels.MIN_RIGHT_WIDTH"
        :aria-valuemax="panels.maxRightWidth.value"
        :aria-valuenow="Math.round(panels.effectiveRightWidth.value)"
        @pointerdown="panels.onPointerDown('right', $event)"
        @pointermove="panels.onPointerMove($event)"
        @pointerup="panels.onPointerUp($event)"
        @pointercancel="panels.onPointerCancel($event)"
        @lostpointercapture="panels.onLostPointerCapture($event)"
        @keydown="panels.onKeyDown('right', $event)"
        @dblclick="panels.resetDefault('right')"
      />

      <!-- Column 3: Case Details Sidebar (Desktop >= 1200px) -->
      <aside v-if="hasConversation && currentView === 'consultation'" class="live-details-sidebar desktop-details-col" aria-label="案件资料">
        <CaseDetails
          :current-context="currentContext"
          :latest-response="latestResponse"
          :latest-plan="latestPlan"
          :pending-count="attachments.length"
          :upload-disabled="locked || !canUseHistory || attachments.length >= 3"
          :upload-hint="!canUseHistory ? '试用模式不支持上传附件，请登录后使用。' : (attachments.length >= 3 ? '最多上传 3 份材料' : undefined)"
          :can-review-facts="canUseHistory && Boolean(sessionId)"
          :review-disabled="locked"
          :can-use-actions="canUseHistory && Boolean(sessionId)"
          :actions-disabled="locked"
          :can-use-letter="canUseHistory && Boolean(sessionId)"
          :letter-disabled="locked"
          :can-use-workbench="canUseHistory && Boolean(sessionId)"
          :workbench-disabled="locked"
          @jump="jumpToTurn"
          @open-workbench="openWorkbenchModal('evidence')"
          @open-battle-pack="openWorkbenchModal('battle-pack')"
          @upload-material="fileInput?.click()"
          @review-facts="openFactsReview"
          @open-actions="openActionsModal"
          @open-export="openExportModal"
          @open-letter="openLetterModal"
          @collapse="detailsCollapsed = true"
        />
      </aside>
    </div>

    <!-- Modals & Drawers -->
    <!-- Drawer: History (Mobile) -->
    <Modal
      v-if="drawer === 'history'"
      title="历史咨询记录"
      :busy="locked || !initialized"
      :drawer="true"
      @close="drawer = null"
    >
      <div class="live-mobile-history-wrap">
        <HistoryList
          :sessions="sessions"
          :show-expiry="identity === 'account'"
          :selected="sessionId"
          :busy="locked || !initialized"
          :enabled="canUseHistory"
          :failed="Boolean(historyError)"
          :search-query="caseManager.searchQuery.value"
          :archived-filter="caseManager.archivedFilter.value"
          @open="openSession"
          @remove="confirmation = { kind: 'delete', session: $event }"
          @refresh="refreshHistory"
          @login="openAuth"
          @search="onSearchHistory"
          @filter-change="onFilterHistory"
          @rename="onRenameSession"
          @toggle-pin="onTogglePinSession"
          @toggle-archive="onToggleArchiveSession"
          @open-overview="drawer = null; openOverviewModal()"
        />
        <div class="live-mobile-history-footer">
          <button
            v-if="privacy"
            type="button"
            class="live-text-button live-privacy-link"
            @click="openPolicy('read')"
          >
            隐私保护声明
          </button>
          <div class="live-theme-toggle" role="group" aria-label="界面外观主题">
            <button
              v-for="opt in THEME_OPTIONS"
              :key="opt.mode"
              type="button"
              class="live-theme-btn"
              :class="{ 'is-active': theme.mode.value === opt.mode }"
              :aria-pressed="theme.mode.value === opt.mode"
              :aria-label="opt.ariaLabel"
              :title="opt.ariaLabel"
              @click="theme.setMode(opt.mode)"
            >
              <Monitor v-if="opt.mode === 'system'" :size="12" aria-hidden="true" />
              <Sun v-else-if="opt.mode === 'light'" :size="12" aria-hidden="true" />
              <Moon v-else :size="12" aria-hidden="true" />
              <span>{{ opt.label }}</span>
            </button>
          </div>
        </div>
      </div>
    </Modal>

    <!-- Drawer: Case Details (Mobile) -->
    <Modal
      v-if="drawer === 'details'"
      title="案件资料与材料"
      :busy="locked"
      :drawer="true"
      @close="drawer = null"
    >
      <div v-if="!canUseHistory" class="live-guest-details-box">
        <h3>试用模式暂不归档材料</h3>
        <p>登录账号后即可上传证据文件、由助手提炼争议焦点并保存历史方案。</p>
        <button
          type="button"
          class="live-button live-primary"
          :disabled="locked || !initialized"
          @click="openAuth"
        >
          登录 / 注册
        </button>
      </div>
      <CaseDetails
        :current-context="currentContext"
        :latest-response="latestResponse"
        :latest-plan="latestPlan"
        :pending-count="attachments.length"
        :upload-disabled="locked || !canUseHistory || attachments.length >= 3"
        :upload-hint="!canUseHistory ? '试用模式不支持上传附件，请登录后使用。' : (attachments.length >= 3 ? '最多上传 3 份材料' : undefined)"
        :hide-title="true"
        :can-review-facts="canUseHistory && Boolean(sessionId)"
        :review-disabled="locked"
        :can-use-actions="canUseHistory && Boolean(sessionId)"
        :actions-disabled="locked"
        :can-use-letter="canUseHistory && Boolean(sessionId)"
        :letter-disabled="locked"
        :can-use-workbench="canUseHistory && Boolean(sessionId)"
        :workbench-disabled="locked"
        @jump="jumpToTurn"
        @upload-material="drawer = null; fileInput?.click()"
        @review-facts="drawer = null; openFactsReview()"
        @open-actions="drawer = null; openActionsModal()"
        @open-export="drawer = null; openExportModal()"
        @open-letter="drawer = null; openLetterModal()"
        @open-workbench="drawer = null; openWorkbenchModal('evidence')"
        @open-battle-pack="drawer = null; openWorkbenchModal('battle-pack')"
      />
    </Modal>

    <!-- Confirmation Dialogs -->
    <Modal
      v-if="confirmation"
      :title="confirmation.kind === 'delete' ? '删除这条咨询？' : confirmation.kind === 'logout' ? '退出当前账户？' : confirmation.kind === 'leave-tool' ? '离开当前工具？' : '开始新的咨询？'"
      :busy="locked"
      @close="confirmation = null"
    >
      <p v-if="confirmation.kind === 'delete'">
        将删除「{{ confirmation.session?.title }}」及其咨询内容，此操作不可撤销。
      </p>
      <p v-else-if="confirmation.kind === 'logout'">
        本页的咨询、附件与历史列表会清空。已保存的记录可在下次登录后查看。
      </p>
      <p v-else-if="confirmation.kind === 'leave-tool'">
        <template v-if="confirmation.targetView === 'tools' && isPracticalSkill(activeTool) && isPracticalSkill(confirmation.targetTool)">
          材料和关注点会保留，当前未保存的分析结果将清除，请先保存或下载。
        </template>
        <template v-else>
          当前工具中有未保存的输入内容或审阅结果，离开后这些内容将被清空。您可点击「取消并去保存」使用工具栏的「保存到本咨询」或「下载/复制」保留。确定要离开吗？
        </template>
      </p>
      <p v-else>
        未发送的草稿与材料将从当前咨询移除。已有咨询记录不会删除。
      </p>
      <p v-if="error" class="live-error" role="alert">{{ error }}</p>
      <div class="live-dialog-actions">
        <button
          type="button"
          class="live-button"
          :disabled="locked"
          data-initial-focus
          @click="confirmation = null"
        >
          {{ confirmation.kind === 'leave-tool' ? '取消并去保存' : '取消' }}
        </button>
        <button
          type="button"
          class="live-button"
          :class="confirmation.kind === 'delete' ? 'live-danger' : 'live-primary'"
          :disabled="locked"
          @click="confirmAction"
        >
          {{ locked ? '处理中…' : confirmation.kind === 'delete' ? '确认删除' : confirmation.kind === 'logout' ? '确认退出' : confirmation.kind === 'leave-tool' ? '确认离开' : '确认新建' }}
        </button>
      </div>
    </Modal>

    <!-- Attachment Review Modal (Scrollable Modal for Docked Consultation) -->
    <Modal
      v-if="reviewModalOpen && attachments.length"
      title="发送前核对材料"
      :busy="locked"
      @close="reviewModalOpen = false"
    >
      <div class="live-modal-review-wrap">
        <p class="live-muted">每份材料都需要核对并确认文字内容；未确认的材料不会发送。</p>
        <div class="live-modal-review-scroll">
          <AttachmentReview
            v-for="attachment in attachments"
            :key="attachment.id"
            :attachment="attachment"
            :busy="locked"
            :draft-text="attachmentDraftTexts[attachment.id] ?? null"
            :preview-file="attachmentPreviewFiles[attachment.id] ?? null"
            @update:draft-text="updateAttachmentDraftText"
            @confirm="confirmAttachment"
            @remove="removeAttachment(attachment.id)"
            @refresh="refreshAttachment(attachment.id)"
          />
        </div>
        <div class="live-dialog-actions">
          <button
            type="button"
            class="live-button live-primary"
            :disabled="locked"
            data-initial-focus
            @click="reviewModalOpen = false"
          >
            完成核对
          </button>
        </div>
      </div>
    </Modal>

    <!-- Model Settings Modal -->
    <ModelDialog
      v-if="modelDialogOpen && canSelectModel"
      :identity="identity"
      :busy="locked"
      :provider-type="customModel.providerType.value"
      :form-provider-type="customModel.formProviderType.value"
      :form-preset-id="customModel.formPresetId.value"
      :form-base-url="customModel.formBaseUrl.value"
      :form-model="customModel.formModel.value"
      :form-api-key="customModel.formApiKey.value"
      :form-reasoning-enabled="customModel.formReasoningEnabled.value"
      :form-data-processing-accepted="customModel.formDataProcessingAccepted.value"
      :available-presets="customModel.availablePresets.value"
      :server-config="customModel.serverConfig.value"
      :testing="customModel.testing.value"
      :test-error="customModel.testError.value"
      :test-success="customModel.testSuccess.value"
      @close="modelDialogOpen = false"
      @save="onSaveModelSettings"
      @test="customModel.testConnection"
      @clear-secrets="customModel.clearSecrets()"
      @open-auth="openAuth"
      @apply-preset="customModel.applyPreset"
      @update:form-provider-type="customModel.formProviderType.value = $event"
      @update:form-base-url="customModel.formBaseUrl.value = $event"
      @update:form-model="customModel.formModel.value = $event"
      @update:form-api-key="customModel.formApiKey.value = $event"
      @update:form-reasoning-enabled="customModel.formReasoningEnabled.value = $event"
      @update:form-data-processing-accepted="customModel.formDataProcessingAccepted.value = $event"
    />

    <!-- Auth & Privacy Modals -->
    <AuthDialog
      v-if="authOpen"
      :session="session"
      :policy="privacy"
      :reset-secret="resetSecret"
      @close="authOpen = false; resetSecret = ''"
      @authenticated="authenticated"
      @busy="authBusy = $event"
    />
    <PrivacyDialog
      v-if="policyMode"
      :policy="privacy"
      :mode="policyMode"
      :busy="locked"
      :error="privacyError"
      @close="policyMode = null"
      @accept="acceptPolicy"
    />
    <!-- Facts Review Modal -->
    <FactsReviewModal
      v-if="factsModalOpen"
      :facts="caseManager.facts.value"
      :loading="caseManager.factsLoading.value"
      :error="caseManager.factsError.value"
      :busy="locked"
      @close="factsModalOpen = false; caseManager.resetFacts()"
      @submit="onFactsSubmit"
      @jump="jumpToTurn"
      @refresh="openFactsReview"
    />
    <!-- Actions Record Modal -->
    <ActionsRecordModal
      v-if="actionsModalOpen"
      :actions-data="caseActions.actionsData.value"
      :loading="caseActions.actionsLoading.value"
      :error="caseActions.actionsError.value"
      :notice="caseActions.actionsSaveNotice.value"
      :busy="locked"
      :saving-order="caseActions.actionsSavingOrder.value"
      :local-edits="caseActions.localEdits"
      @close="actionsModalOpen = false"
      @edit="caseActions.editAction"
      @save="onSaveAction"
      @refresh="onRefreshActions"
      @retry="onRefreshActions"
    />
    <!-- Export Summary Modal -->
    <ExportSummaryModal
      v-if="exportModalOpen"
      :export-data="caseActions.exportData.value"
      :loading="caseActions.exportLoading.value"
      :error="caseActions.exportError.value"
      :busy="locked"
      @close="exportModalOpen = false; caseActions.resetExport()"
      @retry="onRetryExport"
      @download="onDownloadExport"
    />
    <!-- Letter Draft Modal -->
    <LetterDraftModal
      v-if="letterModalOpen"
      :letter-data="letterDraft.letterData.value"
      :loading="letterDraft.letterLoading.value"
      :error="letterDraft.letterError.value"
      :saving="letterDraft.letterSaving.value"
      :save-error="letterDraft.saveError.value"
      :save-notice="letterDraft.saveNotice.value"
      :busy="locked"
      :local-title="letterDraft.localTitle.value"
      :local-body="letterDraft.localBody.value"
      :is-dirty="letterDraft.isDirty.value"
      :is-historical="letterDraft.isHistorical.value"
      :selected-plan-turn-id="letterDraft.selectedPlanTurnId.value"
      @close="onCloseLetterModal"
      @update:local-title="letterDraft.localTitle.value = $event"
      @update:local-body="letterDraft.localBody.value = $event"
      @save="onSaveLetter"
      @select-draft="onSelectLetterDraft"
      @retry="onRetryLetter"
      @copy-body="onCopyLetterBody"
      @download-txt="onDownloadLetterTxt"
      @discard="letterDraft.discardEdits"
    />

    <!-- Case Workbench Modal -->
    <CaseWorkbenchModal
      v-if="workbenchModalOpen"
      :session="session"
      :can-use-workbench="canUseHistory && Boolean(sessionId)"
      :workbench-disabled="locked"
      :generation="toolsGeneration"
      :initial-tab="currentView === 'tools' ? 'versions' : 'evidence'"
      :requested-tab="workbenchRequestedTab"
      @close="workbenchModalOpen = false; workbenchRequestedTab = null"
      @login-request="workbenchModalOpen = false; workbenchRequestedTab = null; openAuth()"
      @recover-version="onRecoverVersionFromWorkbench"
    />

    <!-- Case Overview Modal -->
    <CaseOverviewModal
      v-if="overviewModalOpen"
      :session="session"
      :can-use="canUseHistory"
      :busy="locked || !initialized"
      @close="overviewModalOpen = false"
      @open-session="onOpenSessionFromOverview"
      @login-request="overviewModalOpen = false; openAuth()"
    />
  </div>
</template>
