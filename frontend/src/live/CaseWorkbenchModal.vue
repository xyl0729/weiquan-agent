<script setup lang="ts">
import { isAiConsultation, isAiDraft, labelAiText } from '@/utils/aiLabeling';
import { computed, ref, onMounted, onBeforeUnmount, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import { createCaseWorkbench, type DiffLine } from '@/composables/useCaseWorkbench';
import { createWorkbenchTableExport } from '@/composables/useWorkbenchTableExport';
import DocumentExportReview from '@/components/common/DocumentExportReview.vue';
import {
  buildCaseSourceText,
  DOCUMENT_EXPORT_REVIEW_NOTICE,
  useDocumentExportReview,
} from '@/composables/useDocumentExportReview';
import { copyTextToClipboard } from '@/api/tools';
import { formatVersionUsageConditions } from '@/api/workbench';
import { downloadBlob } from '@/utils/download';
import {
  buildStructuredTableDocxBlob,
  buildWorkbenchHandoffDocxSpec,
  generateSafeDocxFilename,
} from '@/utils/documentDocx';
import type { DocumentVersionItem, ClaimRelation } from '@/api/workbench-types';
import type { TurnAttachment } from '@/api/types';
import Modal from './Modal.vue';
import CaseBattlePackPane from './CaseBattlePackPane.vue';
import {
  Briefcase,
  ShieldCheck,
  FileCheck,
  Calendar,
  History,
  FileText,
  Clock,
  Scale,
  Plus,
  Trash2,
  Download,
  Save,
  RotateCcw,
  AlertCircle,
  CheckCircle2,
  Loader2,
  GitCompare,
  Paperclip,
  CheckSquare,
  Square,
  Eye,
  Copy,
  Check,
  Info,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    session: ConsultationState;
    canUseWorkbench: boolean;
    workbenchDisabled?: boolean;
    generation?: number;
    initialTab?: 'battle-pack' | 'evidence' | 'timeline' | 'claims' | 'reminders' | 'versions' | 'handoff';
    requestedTab?: 'battle-pack' | 'evidence' | 'timeline' | 'claims' | 'reminders' | 'versions' | 'handoff' | null;
  }>(),
  {
    workbenchDisabled: false,
    generation: 0,
    initialTab: 'evidence',
    requestedTab: null,
  }
);

const emit = defineEmits<{
  close: [];
  'login-request': [];
  'recover-version': [version: DocumentVersionItem];
}>();

const workbench = createCaseWorkbench(props.session, undefined, {
  generation: () => props.generation,
});
const {
  workbenchData,
  loading,
  error,
  notice,
  saving,
  saveError,
  saveNotice,
  isConflict,
  activeTab,
  localEvidence,
  localReminders,
  localTimeline,
  localClaims,
  sortedTimeline,
  isEvidenceDirty,
  isRemindersDirty,
  isTimelineDirty,
  isClaimsDirty,
  isDirty,
  versions,
  selectedVersionAId,
  selectedVersionBId,
  selectedVersionA,
  selectedVersionB,
  versionDiff,
  handoffData,
  handoffLoading,
  handoffError,
  handoffRedact,
  loadWorkbench,
  refreshBaselineRetainingEdits,
  saveWorkbench,
  addEvidence,
  updateEvidence,
  removeEvidence,
  toggleEvidenceStatus,
  addReminder,
  updateReminder,
  removeReminder,
  toggleReminderDone,
  addTimeline,
  updateTimeline,
  removeTimeline,
  toggleTimelineConfirmed,
  toggleTimelineEvidence,
  addClaim,
  updateClaim,
  removeClaim,
  addClaimLink,
  updateClaimLink,
  removeClaimLink,
  downloadCalendar,
  loadHandoff,
  downloadHandoff,
  discardEdits,
  resetAll,
} = workbench;

activeTab.value = props.requestedTab ?? props.initialTab;

const tableExport = createWorkbenchTableExport(props.session, {
  workbenchData,
  isDirty,
  handoffRedact,
});
const {
  exporting: tableExporting,
  exportError: tableExportError,
  exportNotice: tableExportNotice,
  canExport: canExportTables,
  exportTablesZip: handleExportTablesZip,
  dispose: disposeTableExport,
} = tableExport;

const unsavedCloseConfirmOpen = ref(false);
const recoverConfirmOpen = ref(false);
const pendingRecoverVersion = ref<DocumentVersionItem | null>(null);

const availableAttachments = computed<TurnAttachment[]>(() => {
  const seenIds = new Set<string>();
  const list: TurnAttachment[] = [];
  for (const turn of props.session.turns.value || []) {
    const atts = turn?.response?.attachments;
    if (Array.isArray(atts)) {
      for (const att of atts) {
        if (att && att.id && !seenIds.has(att.id)) {
          seenIds.add(att.id);
          list.push(att);
        }
      }
    }
  }
  return list;
});

const isSessionReady = computed(() => {
  return Boolean(props.session.sessionId.value);
});

const isUserAuthenticated = computed(() => {
  return props.session.identity.value === 'account' || props.session.identity.value === 'local';
});

function clearRecoverConfirm() {
  recoverConfirmOpen.value = false;
  pendingRecoverVersion.value = null;
}

function handleAddLinkToClaim(claimId: string) {
  const claim = localClaims.value.find((c) => c.id === claimId);
  if (!claim) return;
  const usedIds = new Set(claim.links.map((l) => l.evidence_id));
  const available = localEvidence.value.find((e) => !usedIds.has(e.id));
  if (available) {
    addClaimLink(claimId, {
      evidence_id: available.id,
      relation: 'supports',
      locator: '',
    });
  }
}

function handleLinkEvidenceChange(claimId: string, oldEid: string, newEid: string) {
  if (oldEid === newEid) return;
  const claim = localClaims.value.find((c) => c.id === claimId);
  if (!claim) return;
  const link = claim.links.find((l) => l.evidence_id === oldEid);
  if (!link) return;
  if (claim.links.some((l) => l.evidence_id === newEid)) return;
  link.evidence_id = newEid;
}

onMounted(async () => {
  if (isSessionReady.value && isUserAuthenticated.value && props.session.sessionId.value) {
    await loadWorkbench(props.session.sessionId.value);
  }
});

watch(
  () => props.session.sessionId.value,
  async (newSid, oldSid) => {
    clearRecoverConfirm();
    if (newSid === oldSid) return;
    if (newSid && isUserAuthenticated.value) {
      await loadWorkbench(newSid);
    } else {
      resetAll();
    }
  }
);

watch(
  [
    () => props.session.identity.value,
    () => props.session.account.value?.user?.id,
    () => props.session.turns.value.at(-1)?.turn_id ?? props.session.turns.value.at(-1)?.response?.turn_id ?? null,
  ],
  () => {
    clearRecoverConfirm();
  }
);

onBeforeUnmount(() => {
  if (copyVersionTimer !== null) {
    clearTimeout(copyVersionTimer);
    copyVersionTimer = null;
  }
  resetAll();
  disposeTableExport();
  clearRecoverConfirm();
});

function handleRequestClose() {
  if (isDirty.value) {
    unsavedCloseConfirmOpen.value = true;
  } else {
    disposeTableExport();
    emit('close');
  }
}

function confirmCloseWithoutSaving() {
  discardEdits();
  unsavedCloseConfirmOpen.value = false;
  disposeTableExport();
  emit('close');
}

function handleTabChange(tab: 'battle-pack' | 'evidence' | 'timeline' | 'claims' | 'reminders' | 'versions' | 'handoff') {
  activeTab.value = tab;
  if (tab === 'handoff' && !handoffData.value && isSessionReady.value) {
    void loadHandoff(handoffRedact.value);
  }
}

async function handleSave() {
  try {
    await saveWorkbench();
  } catch {
    // saveError handled inside composable
  }
}

async function handleRefreshBaseline() {
  await refreshBaselineRetainingEdits();
}

function requestRecoverVersion(v: DocumentVersionItem) {
  pendingRecoverVersion.value = v;
  recoverConfirmOpen.value = true;
}

async function confirmRecoverVersion(action?: 'save' | 'discard') {
  const v = pendingRecoverVersion.value;
  if (!v) return;

  if (isDirty.value) {
    if (action === 'save') {
      try {
        await saveWorkbench();
      } catch {
        return;
      }
      if (isDirty.value) return;
    } else if (action === 'discard') {
      discardEdits();
    } else {
      return;
    }
  }

  const currentVersions = versions.value || [];
  const exists = currentVersions.some((item) => item.id === v.id);
  if (!isSessionReady.value || !isUserAuthenticated.value || !exists) {
    clearRecoverConfirm();
    return;
  }
  emit('recover-version', v);
  clearRecoverConfirm();
  emit('close');
}

const versionViewMode = ref<'view' | 'diff'>('view');
const viewingVersionId = ref<string | null>(null);
const copyVersionSuccess = ref(false);
const copyVersionError = ref('');
let copyVersionTimer: ReturnType<typeof setTimeout> | null = null;

const viewingVersion = computed<DocumentVersionItem | null>(() => {
  if (viewingVersionId.value) {
    return versions.value.find((v) => v.id === viewingVersionId.value) || null;
  }
  return versions.value[0] || null;
});

const caseSourceText = computed(() => {
  const facts = props.session.latestResponse?.value?.case_facts
    ?? props.session.latestPlan?.value?.case_facts
    ?? null;
  return buildCaseSourceText(props.session.turns?.value ?? [], facts);
});

const savedMessageReview = useDocumentExportReview(
  () => [
    viewingVersion.value?.id,
    viewingVersion.value?.title,
    viewingVersion.value?.body,
    viewingVersion.value?.metadata?.missing_fields,
    caseSourceText.value,
  ],
  () => ({
    title: viewingVersion.value?.title ?? '',
    body: viewingVersion.value?.body ?? '',
    missingFields: viewingVersion.value?.metadata?.missing_fields ?? undefined,
  }),
  'communication',
);

watch(() => viewingVersion.value?.id, () => {
  copyVersionError.value = '';
  copyVersionSuccess.value = false;
});

function openVersionView(v: DocumentVersionItem) {
  viewingVersionId.value = v.id;
  versionViewMode.value = 'view';
  copyVersionError.value = '';
}

async function copyVersionText(version: DocumentVersionItem) {
  if (version.metadata?.output_format === 'communication' && !savedMessageReview.requireConfirmation()) return;
  copyVersionError.value = '';
  const text = version.body;
  const conditions = formatVersionUsageConditions(version.metadata);
  const fullText = version.metadata?.output_format === 'communication' ? text
    : text.endsWith(DOCUMENT_EXPORT_REVIEW_NOTICE) && !conditions ? text
    : [text, conditions, DOCUMENT_EXPORT_REVIEW_NOTICE].filter(Boolean).join('\n\n');
  const ok = await copyTextToClipboard(isAiDraft(text, version.metadata?.notice) ? labelAiText(fullText, text) : fullText);
  if (ok) {
    copyVersionSuccess.value = true;
    if (copyVersionTimer !== null) clearTimeout(copyVersionTimer);
    copyVersionTimer = setTimeout(() => {
      copyVersionSuccess.value = false;
      copyVersionTimer = null;
    }, 2000);
  } else {
    copyVersionSuccess.value = false;
    copyVersionError.value = '复制失败，请手动选中下方正文内容进行复制。';
  }
}

function downloadVersionText(v: DocumentVersionItem) {
  if (v.metadata?.output_format === 'communication' && !savedMessageReview.requireConfirmation()) return;
  const conditions = formatVersionUsageConditions(v.metadata);
  const fullText = v.body.endsWith(DOCUMENT_EXPORT_REVIEW_NOTICE) && !conditions ? v.body
    : [v.body, conditions, DOCUMENT_EXPORT_REVIEW_NOTICE].filter(Boolean).join('\n\n');
  const exported = isAiDraft(v.body, v.metadata?.notice) ? labelAiText(fullText, v.body) : fullText;
  const blob = new Blob([exported], { type: 'text/plain;charset=utf-8' });
  const filename = `${v.title.replace(/[\\/:*?"<>|]/g, '_').slice(0, 30) || 'version'}.txt`;
  downloadBlob(blob, filename);
}

const docxExportNotice = ref('');
const docxExportError = ref('');

function downloadHandoffDocx() {
  docxExportError.value = '';
  docxExportNotice.value = '';
  try {
    const currentSession = (props.session.sessions?.value || []).find(
      (s) => s.session_id === props.session.sessionId.value
    );
    const caseTitle = currentSession?.title?.trim() || '维权案件';
    const latestPlan = props.session.latestPlan?.value;
    const latestResp = props.session.latestResponse?.value;
    const rawFacts = latestResp?.case_facts ?? [];
    const evidenceMap = new Map(localEvidence.value.map((e) => [e.id, e.name || '未命名证据']));
    const relationLabel: Record<string, string> = {
      supports: '支持',
      opposes: '反向/风险',
      related: '相关',
    };

    const spec = buildWorkbenchHandoffDocxSpec({
      caseTitle,
      redacted: handoffRedact.value,
      redactionNotice: handoffData.value?.notice,
      summary: latestPlan?.plan?.summary || latestResp?.plan?.summary || latestResp?.guidance?.direct_answer || '',
      facts: rawFacts
        .filter((f) => f && f.label && f.value)
        .map((f) => ({ label: f.label, value: f.value })),
      evidence: localEvidence.value.map((e) => ({
        name: e.name,
        status: e.status,
        purpose: e.purpose,
        notes: e.notes,
      })),
      timeline: sortedTimeline.value.map((t) => ({
        happened_on: t.happened_on,
        title: t.title,
        confirmed: t.confirmed,
        notes: t.notes,
      })),
      claims: localClaims.value.map((c) => ({
        title: c.title,
        linksSummary: c.links
          .map((l) => {
            const evName = evidenceMap.get(l.evidence_id) || '已关联证据';
            const rel = relationLabel[l.relation] || '关联';
            return l.locator ? `[${rel}] ${evName}（${l.locator}）` : `[${rel}] ${evName}`;
          })
          .join('；'),
        gaps: c.gaps,
      })),
      reminders: localReminders.value.map((r) => ({
        date: r.date,
        title: r.title,
        done: r.done,
      })),
    });

    const summarySource = latestPlan?.plan?.summary ? latestPlan : latestResp;
    spec.aiGenerated = isAiConsultation(summarySource) || (rawFacts.length > 0 && isAiConsultation(latestResp));
    const blob = buildStructuredTableDocxBlob(spec);
    const filename = generateSafeDocxFilename('case-handoff');
    downloadBlob(blob, filename);
    docxExportNotice.value = handoffRedact.value
      ? `已导出脱敏 Word 交接包（${filename}）。`
      : `已导出 Word 交接包（${filename}）。`;
  } catch (err: any) {
    docxExportError.value = err?.message || '导出 Word 交接包失败，请稍后重试。';
  }
}
</script>

<template>
  <Modal
    title="案件办理工作台"
    :busy="loading || saving"
    @close="handleRequestClose"
  >
    <div class="workbench-dialog-wrap">
      <!-- Prerequisite Check View -->
      <div v-if="!isUserAuthenticated || !isSessionReady" class="workbench-prerequisite-card">
        <AlertCircle :size="32" class="prerequisite-icon" aria-hidden="true" />
        <h3 class="prerequisite-title">
          {{ !isUserAuthenticated ? '需要登录账号' : '请先选择具体案件' }}
        </h3>
        <p class="prerequisite-desc">
          {{
            !isUserAuthenticated
              ? '案件工作台提供证据台账、事件时间线、主张与证据、办理提醒、不可变文书快照与交接包管理，需要登录后妥善保存。'
              : '当前尚未选择或开启具体案件咨询，请先在左侧选择咨询记录或开始新咨询。'
          }}
        </p>
        <div class="prerequisite-actions">
          <button
            v-if="!isUserAuthenticated"
            type="button"
            class="live-button live-primary"
            @click="emit('login-request')"
          >
            登录 / 注册
          </button>
          <button
            type="button"
            class="live-button"
            @click="emit('close')"
          >
            返回咨询
          </button>
        </div>
      </div>

      <template v-else>
        <!-- Top Tab Bar -->
        <header class="workbench-tabs-header">
          <nav class="workbench-tabs-nav" role="tablist" aria-label="工作台子功能">
            <button
              type="button"
              role="tab"
              class="wb-tab-btn wb-tab-battle-pack"
              :class="{ 'is-active': activeTab === 'battle-pack' }"
              :aria-selected="activeTab === 'battle-pack'"
              @click="handleTabChange('battle-pack')"
            >
              <ShieldCheck :size="14" aria-hidden="true" />
              <span>维权作战包</span>
            </button>

            <button
              type="button"
              role="tab"
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'evidence' }"
              :aria-selected="activeTab === 'evidence'"
              @click="handleTabChange('evidence')"
            >
              <FileCheck :size="14" aria-hidden="true" />
              <span>证据台账</span>
              <span class="tab-count-pill" :class="{ 'is-dirty': isEvidenceDirty }">
                {{ localEvidence.length >= 40 ? `${localEvidence.length}/50` : localEvidence.length }}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'timeline' }"
              :aria-selected="activeTab === 'timeline'"
              @click="handleTabChange('timeline')"
            >
              <Clock :size="14" aria-hidden="true" />
              <span>事件时间线</span>
              <span class="tab-count-pill" :class="{ 'is-dirty': isTimelineDirty }">
                {{ localTimeline.length >= 80 ? `${localTimeline.length}/100` : localTimeline.length }}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'claims' }"
              :aria-selected="activeTab === 'claims'"
              @click="handleTabChange('claims')"
            >
              <Scale :size="14" aria-hidden="true" />
              <span>主张与证据</span>
              <span class="tab-count-pill" :class="{ 'is-dirty': isClaimsDirty }">
                {{ localClaims.length >= 24 ? `${localClaims.length}/30` : localClaims.length }}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'reminders' }"
              :aria-selected="activeTab === 'reminders'"
              @click="handleTabChange('reminders')"
            >
              <Calendar :size="14" aria-hidden="true" />
              <span>办理提醒</span>
              <span class="tab-count-pill" :class="{ 'is-dirty': isRemindersDirty }">
                {{ localReminders.length >= 40 ? `${localReminders.length}/50` : localReminders.length }}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'versions' }"
              :aria-selected="activeTab === 'versions'"
              @click="handleTabChange('versions')"
            >
              <History :size="14" aria-hidden="true" />
              <span>已保存文书与分析</span>
              <span class="tab-count-pill">
                {{ versions.length >= 16 ? `${versions.length}/20` : versions.length }}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'handoff' }"
              :aria-selected="activeTab === 'handoff'"
              @click="handleTabChange('handoff')"
            >
              <FileText :size="14" aria-hidden="true" />
              <span>交接材料包</span>
            </button>
          </nav>
        </header>

        <!-- Dynamic Feedback Banners -->
        <div v-if="error" class="workbench-feedback error-banner" role="alert">
          <AlertCircle :size="14" aria-hidden="true" />
          <span>{{ error }}</span>
        </div>

        <div v-if="notice" class="workbench-feedback notice-banner" role="status">
          <CheckCircle2 :size="14" aria-hidden="true" />
          <span>{{ notice }}</span>
        </div>

        <div v-if="saveError" class="workbench-feedback error-banner" role="alert">
          <AlertCircle :size="14" aria-hidden="true" />
          <span>{{ saveError }}</span>
          <button
            v-if="isConflict"
            type="button"
            class="live-button live-button-xs wb-refresh-baseline-btn"
            @click="handleRefreshBaseline"
          >
            <RotateCcw :size="12" aria-hidden="true" />
            <span>刷新基准并保留当前修改</span>
          </button>
        </div>

        <div v-if="saveNotice" class="workbench-feedback notice-banner" role="status">
          <CheckCircle2 :size="14" aria-hidden="true" />
          <span>{{ saveNotice }}</span>
        </div>

        <!-- Tab 0: Case Battle Pack -->
        <CaseBattlePackPane
          v-if="activeTab === 'battle-pack'"
          :session="session"
          :generation="props.generation"
          :workbench-revision="workbenchData?.revision ?? null"
          @switch-tab="handleTabChange"
        />

        <!-- Tab 1: Evidence Ledger -->
        <section v-if="activeTab === 'evidence'" class="tab-pane evidence-pane" role="tabpanel" aria-label="证据台账">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              整理维权证据线索与证明目的，最多50项。可关联案件中已上传的附件。
            </p>
            <div class="pane-action-btns">
              <button
                type="button"
                class="live-button live-button-sm add-item-btn"
                :disabled="localEvidence.length >= 50"
                @click="addEvidence()"
              >
                <Plus :size="13" aria-hidden="true" />
                <span>添加证据项</span>
              </button>
            </div>
          </div>

          <!-- Evidence Items List -->
          <div v-if="localEvidence.length === 0" class="empty-list-box">
            <FileCheck :size="28" class="empty-icon" aria-hidden="true" />
            <p>暂无整理的证据项。梳理合同、转账单、聊天记录等凭据，便于协商或提交仲裁。</p>
            <button
              type="button"
              class="live-button live-primary live-button-sm empty-add-cta"
              @click="addEvidence()"
            >
              <Plus :size="13" aria-hidden="true" />
              <span>立即录入第一条证据</span>
            </button>
          </div>

          <div v-else class="evidence-items-list">
            <div
              v-for="(item, idx) in localEvidence"
              :key="item.id"
              class="evidence-item-card"
            >
              <div class="item-card-header">
                <div class="item-header-left">
                  <span class="item-order-badge">#{{ idx + 1 }}</span>
                  <button
                    type="button"
                    class="status-toggle-pill"
                    :class="item.status === 'collected' ? 'is-collected' : 'is-missing'"
                    @click="toggleEvidenceStatus(item.id)"
                  >
                    <span class="status-dot"></span>
                    <span>{{ item.status === 'collected' ? '已备' : '缺失' }}</span>
                  </button>
                </div>
                <button
                  type="button"
                  class="live-icon-button delete-item-btn"
                  aria-label="删除此证据项"
                  title="删除此证据项"
                  @click="removeEvidence(item.id)"
                >
                  <Trash2 :size="14" aria-hidden="true" />
                </button>
              </div>

              <div class="item-card-body">
                <div class="form-row-2">
                  <div class="form-field">
                    <label :for="`ev-name-${item.id}`" class="field-label required">证据名称</label>
                    <input
                      :id="`ev-name-${item.id}`"
                      v-model="item.name"
                      type="text"
                      maxlength="160"
                      class="base-input"
                      placeholder="如：租房合同文本、微信转账回单"
                    />
                  </div>

                  <div class="form-field">
                    <label :for="`ev-att-${item.id}`" class="field-label">关联已上传附件</label>
                    <select
                      :id="`ev-att-${item.id}`"
                      v-model="item.attachment_id"
                      class="base-select"
                    >
                      <option :value="null">无关联附件</option>
                      <option
                        v-for="att in availableAttachments"
                        :key="att.id"
                        :value="att.id"
                      >
                        {{ att.original_name }}
                      </option>
                    </select>
                  </div>
                </div>

                <div class="form-field">
                  <label :for="`ev-purpose-${item.id}`" class="field-label">拟证明目的</label>
                  <input
                    :id="`ev-purpose-${item.id}`"
                    v-model="item.purpose"
                    type="text"
                    maxlength="500"
                    class="base-input"
                    placeholder="如：证明双方存在租赁关系及已交纳押金3000元"
                  />
                </div>

                <div class="form-field">
                  <label :for="`ev-notes-${item.id}`" class="field-label">备忘与补充说明</label>
                  <textarea
                    :id="`ev-notes-${item.id}`"
                    v-model="item.notes"
                    rows="2"
                    maxlength="1000"
                    class="base-textarea"
                    placeholder="记录原件存放位置、补开证明步骤或查证要点…"
                  ></textarea>
                </div>
              </div>
            </div>
          </div>

          <!-- Bottom Save Bar -->
          <footer class="pane-footer-bar">
            <span class="dirty-status-hint">
              {{ isEvidenceDirty ? '当前证据台账有未保存修改' : '所有修改已与服务器保持一致' }}
            </span>
            <div class="footer-btn-group">
              <button
                v-if="isEvidenceDirty"
                type="button"
                class="live-button live-button-sm discard-btn"
                :disabled="saving"
                @click="discardEdits"
              >
                <span>放弃修改</span>
              </button>
              <button
                type="button"
                class="live-button live-button-sm live-primary save-btn"
                :disabled="saving || !isEvidenceDirty"
                @click="handleSave"
              >
                <Loader2 v-if="saving" :size="13" class="btn-spinner" aria-hidden="true" />
                <Save v-else :size="13" aria-hidden="true" />
                <span>{{ saving ? '正在保存…' : '保存证据台账' }}</span>
              </button>
            </div>
          </footer>
        </section>

        <!-- Tab 2: Timeline -->
        <section v-if="activeTab === 'timeline'" class="tab-pane timeline-pane" role="tabpanel" aria-label="事件时间线">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              手动梳理案件发生经过与证据对应，按日期自动排序（未知日期置后）。默认待核对，不计算法定期限。
            </p>
            <div class="pane-action-btns">
              <button
                type="button"
                class="live-button live-button-sm add-item-btn"
                :disabled="localTimeline.length >= 100"
                @click="addTimeline()"
              >
                <Plus :size="13" aria-hidden="true" />
                <span>添加事件项</span>
              </button>
            </div>
          </div>

          <div v-if="localTimeline.length === 0" class="empty-list-box">
            <Clock :size="28" class="empty-icon" aria-hidden="true" />
            <p>暂无时间线记录。记录合同签订、付款、交房、违约通知等关键经过。</p>
            <button
              type="button"
              class="live-button live-primary live-button-sm empty-add-cta"
              @click="addTimeline()"
            >
              <Plus :size="13" aria-hidden="true" />
              <span>立即记录第一条事件</span>
            </button>
          </div>

          <div v-else class="timeline-items-list">
            <div
              v-for="(item, idx) in sortedTimeline"
              :key="item.id"
              class="timeline-item-card"
            >
              <div class="item-card-header">
                <div class="item-header-left">
                  <span class="item-order-badge">#{{ idx + 1 }}</span>
                  <button
                    type="button"
                    class="status-toggle-pill"
                    :class="item.confirmed ? 'is-collected' : 'is-missing'"
                    :aria-label="item.confirmed ? '本人已核对，点击设为待核对' : '待核对，点击设为本人已核对'"
                    @click="toggleTimelineConfirmed(item.id)"
                  >
                    <span class="status-dot"></span>
                    <span>{{ item.confirmed ? '本人已核对' : '待核对' }}</span>
                  </button>
                  <span v-if="!item.happened_on" class="date-unknown-tag">日期未知</span>
                </div>
                <button
                  type="button"
                  class="live-icon-button delete-item-btn"
                  aria-label="删除此时间线事件"
                  title="删除此时间线事件"
                  @click="removeTimeline(item.id)"
                >
                  <Trash2 :size="14" aria-hidden="true" />
                </button>
              </div>

              <div class="item-card-body">
                <div class="form-row-2">
                  <div class="form-field">
                    <label :for="`tl-title-${item.id}`" class="field-label required">事件标题</label>
                    <input
                      :id="`tl-title-${item.id}`"
                      v-model="item.title"
                      type="text"
                      maxlength="160"
                      class="base-input"
                      placeholder="如：双方签订租房合同、微信通知房东交接"
                    />
                  </div>

                  <div class="form-field">
                    <label :for="`tl-date-${item.id}`" class="field-label">发生日期（可留空）</label>
                    <input
                      :id="`tl-date-${item.id}`"
                      type="date"
                      class="base-input"
                      :value="item.happened_on || ''"
                      @input="(e) => updateTimeline(item.id, { happened_on: (e.target as HTMLInputElement).value || null })"
                    />
                  </div>
                </div>

                <div class="form-field">
                  <label :for="`tl-notes-${item.id}`" class="field-label">经过与事实说明</label>
                  <textarea
                    :id="`tl-notes-${item.id}`"
                    v-model="item.notes"
                    rows="2"
                    maxlength="1000"
                    class="base-textarea"
                    placeholder="说明事件细节、现场沟通情况、知情人或背景信息…"
                  ></textarea>
                </div>

                <div class="form-field">
                  <label class="field-label">关联台账证据（最多50项）</label>
                  <div v-if="localEvidence.length === 0" class="no-evidence-hint">
                    暂无可关联证据，请先在“证据台账”中添加。
                  </div>
                  <div v-else class="evidence-select-chips">
                    <button
                      v-for="ev in localEvidence"
                      :key="ev.id"
                      type="button"
                      class="evidence-chip"
                      :class="{ 'is-selected': item.evidence_ids.includes(ev.id) }"
                      @click="toggleTimelineEvidence(item.id, ev.id)"
                    >
                      <CheckSquare v-if="item.evidence_ids.includes(ev.id)" :size="12" aria-hidden="true" />
                      <Square v-else :size="12" aria-hidden="true" />
                      <span>{{ ev.name || '未命名证据' }}</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <footer class="pane-footer-bar">
            <span class="dirty-status-hint">
              {{ isTimelineDirty ? '当前事件时间线有未保存修改' : '所有事件记录已与服务器保持一致' }}
            </span>
            <div class="footer-btn-group">
              <button
                v-if="isTimelineDirty"
                type="button"
                class="live-button live-button-sm discard-btn"
                :disabled="saving"
                @click="discardEdits"
              >
                <span>放弃修改</span>
              </button>
              <button
                type="button"
                class="live-button live-button-sm live-primary save-btn"
                :disabled="saving || !isTimelineDirty"
                @click="handleSave"
              >
                <Loader2 v-if="saving" :size="13" class="btn-spinner" aria-hidden="true" />
                <Save v-else :size="13" aria-hidden="true" />
                <span>{{ saving ? '正在保存…' : '保存事件时间线' }}</span>
              </button>
            </div>
          </footer>
        </section>

        <!-- Tab 3: Claims and Evidence -->
        <section v-if="activeTab === 'claims'" class="tab-pane claims-pane" role="tabpanel" aria-label="主张与证据">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              梳理维权或诉讼主张，标注待补缺口，关联台账证据并指明支持、反驳或相关关系及具体页码段落。
            </p>
            <div class="pane-action-btns">
              <button
                type="button"
                class="live-button live-button-sm add-item-btn"
                :disabled="localClaims.length >= 30"
                @click="addClaim()"
              >
                <Plus :size="13" aria-hidden="true" />
                <span>添加主张项</span>
              </button>
            </div>
          </div>

          <div v-if="localClaims.length === 0" class="empty-list-box">
            <Scale :size="28" class="empty-icon" aria-hidden="true" />
            <p>暂无主张记录。整理核心诉求、待补缺口及关联证据关系。</p>
            <button
              type="button"
              class="live-button live-primary live-button-sm empty-add-cta"
              @click="addClaim()"
            >
              <Plus :size="13" aria-hidden="true" />
              <span>立即创建第一条主张</span>
            </button>
          </div>

          <div v-else class="claims-items-list">
            <div
              v-for="(claim, idx) in localClaims"
              :key="claim.id"
              class="claim-item-card"
            >
              <div class="item-card-header">
                <div class="item-header-left">
                  <span class="item-order-badge">#{{ idx + 1 }}</span>
                  <span class="claim-links-summary">
                    关联证据 {{ claim.links.length }}/50
                  </span>
                </div>
                <button
                  type="button"
                  class="live-icon-button delete-item-btn"
                  aria-label="删除此主张项"
                  title="删除此主张项"
                  @click="removeClaim(claim.id)"
                >
                  <Trash2 :size="14" aria-hidden="true" />
                </button>
              </div>

              <div class="item-card-body">
                <div class="form-field">
                  <label :for="`claim-title-${claim.id}`" class="field-label required">主张标题</label>
                  <input
                    :id="`claim-title-${claim.id}`"
                    v-model="claim.title"
                    type="text"
                    maxlength="160"
                    class="base-input"
                    placeholder="如：房东应全额退还押金3000元并赔偿违约金"
                  />
                </div>

                <div class="form-field">
                  <label :for="`claim-gaps-${claim.id}`" class="field-label">待补缺口与薄弱点</label>
                  <textarea
                    :id="`claim-gaps-${claim.id}`"
                    v-model="claim.gaps"
                    rows="2"
                    maxlength="1000"
                    class="base-textarea"
                    placeholder="记录当前主张尚缺的证明环节、事实争议或对方可能提出的抗辩…"
                  ></textarea>
                </div>

                <!-- Evidence Links section -->
                <div class="claim-links-section">
                  <div class="links-section-header">
                    <span class="field-label">证据关联及定位</span>
                    <button
                      type="button"
                      class="live-text-button add-link-btn"
                      :disabled="claim.links.length >= 50 || localEvidence.length === 0 || claim.links.length >= localEvidence.length"
                      @click="handleAddLinkToClaim(claim.id)"
                    >
                      <Plus :size="12" aria-hidden="true" />
                      <span>关联证据</span>
                    </button>
                  </div>

                  <div v-if="localEvidence.length === 0" class="no-evidence-hint">
                    暂无可关联证据，请先在“证据台账”中录入。
                  </div>

                  <div v-else-if="claim.links.length === 0" class="no-links-hint">
                    暂无关联证据。点击“关联证据”绑定台账并标注支持/反驳关系与页码。
                  </div>

                  <div v-else class="claim-links-list">
                    <div
                      v-for="link in claim.links"
                      :key="link.evidence_id"
                      class="claim-link-row"
                    >
                      <div class="link-ev-col">
                        <select
                          :value="link.evidence_id"
                          class="base-select link-ev-select"
                          aria-label="选择关联台账证据"
                          @change="(e) => handleLinkEvidenceChange(claim.id, link.evidence_id, (e.target as HTMLSelectElement).value)"
                        >
                          <option
                            v-for="ev in localEvidence"
                            :key="ev.id"
                            :value="ev.id"
                            :disabled="ev.id !== link.evidence_id && claim.links.some((l) => l.evidence_id === ev.id)"
                          >
                            {{ ev.name || '未命名证据' }}
                          </option>
                        </select>
                      </div>

                      <div class="link-relation-col">
                        <select
                          v-model="link.relation"
                          class="base-select relation-select"
                          aria-label="关联证明关系"
                        >
                          <option value="supports">支持</option>
                          <option value="opposes">反驳</option>
                          <option value="related">仅相关</option>
                        </select>
                      </div>

                      <div class="link-locator-col">
                        <input
                          v-model="link.locator"
                          type="text"
                          maxlength="160"
                          class="base-input link-locator-input"
                          placeholder="页码或段落定位（如：第2页第3段）"
                          aria-label="页码或段落定位"
                        />
                      </div>

                      <button
                        type="button"
                        class="live-icon-button delete-link-btn"
                        aria-label="移除此证据关联"
                        title="移除此证据关联"
                        @click="removeClaimLink(claim.id, link.evidence_id)"
                      >
                        <Trash2 :size="12" aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <footer class="pane-footer-bar">
            <span class="dirty-status-hint">
              {{ isClaimsDirty ? '当前主张与证据有未保存修改' : '所有主张记录已与服务器保持一致' }}
            </span>
            <div class="footer-btn-group">
              <button
                v-if="isClaimsDirty"
                type="button"
                class="live-button live-button-sm discard-btn"
                :disabled="saving"
                @click="discardEdits"
              >
                <span>放弃修改</span>
              </button>
              <button
                type="button"
                class="live-button live-button-sm live-primary save-btn"
                :disabled="saving || !isClaimsDirty"
                @click="handleSave"
              >
                <Loader2 v-if="saving" :size="13" class="btn-spinner" aria-hidden="true" />
                <Save v-else :size="13" aria-hidden="true" />
                <span>{{ saving ? '正在保存…' : '保存主张与证据' }}</span>
              </button>
            </div>
          </footer>
        </section>

        <!-- Tab 4: Reminders -->
        <section v-if="activeTab === 'reminders'" class="tab-pane reminders-pane" role="tabpanel" aria-label="办理提醒">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              由你填写办理事项和日期，不代表系统认定的法定期限。可导出全天日历，网页关闭后不会主动提醒。
            </p>
            <div class="pane-action-btns">
              <button
                type="button"
                class="live-button live-button-sm download-ics-btn"
                :disabled="localReminders.length === 0"
                @click="downloadCalendar"
              >
                <Download :size="13" aria-hidden="true" />
                <span>导出全天日历 (ICS)</span>
              </button>
              <button
                type="button"
                class="live-button live-button-sm add-item-btn"
                :disabled="localReminders.length >= 50"
                @click="addReminder()"
              >
                <Plus :size="13" aria-hidden="true" />
                <span>添加提醒项</span>
              </button>
            </div>
          </div>

          <div v-if="localReminders.length === 0" class="empty-list-box">
            <Calendar :size="28" class="empty-icon" aria-hidden="true" />
            <p>暂无办理提醒。记录关键催告或办理节点，并支持导出日历。</p>
            <button
              type="button"
              class="live-button live-primary live-button-sm empty-add-cta"
              @click="addReminder()"
            >
              <Plus :size="13" aria-hidden="true" />
              <span>立即设置第一条提醒</span>
            </button>
          </div>

          <div v-else class="reminders-items-list">
            <div
              v-for="(item, idx) in localReminders"
              :key="item.id"
              class="reminder-item-card"
              :class="{ 'is-done': item.done }"
            >
              <button
                type="button"
                class="reminder-checkbox-btn"
                :aria-label="item.done ? '标记为未完成' : '标记为已完成'"
                @click="toggleReminderDone(item.id)"
              >
                <CheckSquare v-if="item.done" :size="16" class="check-icon-done" aria-hidden="true" />
                <Square v-else :size="16" class="check-icon-undone" aria-hidden="true" />
              </button>

              <div class="reminder-fields-wrap">
                <input
                  v-model="item.title"
                  type="text"
                  maxlength="160"
                  class="base-input reminder-title-input"
                  aria-label="提醒内容"
                  placeholder="如：要求房东退还押金催告截止日"
                />
                <input
                  v-model="item.date"
                  type="date"
                  aria-label="提醒日期"
                  class="base-input reminder-date-input"
                />
              </div>

              <button
                type="button"
                class="live-icon-button delete-item-btn"
                aria-label="删除此提醒"
                title="删除此提醒"
                @click="removeReminder(item.id)"
              >
                <Trash2 :size="14" aria-hidden="true" />
              </button>
            </div>
          </div>

          <footer class="pane-footer-bar">
            <span class="dirty-status-hint">
              {{ isRemindersDirty ? '当前办理提醒有未保存修改' : '所有提醒已与服务器保持一致' }}
            </span>
            <div class="footer-btn-group">
              <button
                v-if="isRemindersDirty"
                type="button"
                class="live-button live-button-sm discard-btn"
                :disabled="saving"
                @click="discardEdits"
              >
                <span>放弃修改</span>
              </button>
              <button
                type="button"
                class="live-button live-button-sm live-primary save-btn"
                :disabled="saving || !isRemindersDirty"
                @click="handleSave"
              >
                <Loader2 v-if="saving" :size="13" class="btn-spinner" aria-hidden="true" />
                <Save v-else :size="13" aria-hidden="true" />
                <span>{{ saving ? '正在保存…' : '保存办理提醒' }}</span>
              </button>
            </div>
          </footer>
        </section>

        <!-- Tab 5: Document Versions -->
        <section v-if="activeTab === 'versions'" class="tab-pane versions-pane" role="tabpanel" aria-label="已保存文书与分析">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              查看文书起草与各实务分析工具保存的不可变历史版本（最多20份），可打开查看完整报告并下载/复制，或选择任意两份版本进行逐行比对。
            </p>
          </div>

          <div v-if="versions.length === 0" class="empty-list-box">
            <History :size="28" class="empty-icon" aria-hidden="true" />
            <p>当前案件暂未保存任何文书或工具分析报告。在文书起草或各实务分析工具中点击“保存到本咨询”即可将当前结果固化为不可变版本。</p>
          </div>

          <div v-else class="versions-content-layout">
            <!-- Left: Versions List -->
            <div class="versions-summary-card">
              <h4 class="sub-heading">历史版本与报告（共 {{ versions.length }} 份）</h4>
              <div class="versions-scroll-list">
                <div
                  v-for="(v, vIdx) in versions"
                  :key="v.id"
                  class="version-row-card"
                  :class="{ 'is-viewing': viewingVersion?.id === v.id }"
                >
                  <div class="version-meta">
                    <span class="version-title-text">{{ v.title }}</span>
                    <span class="version-time-text">#{{ vIdx + 1 }} · {{ v.created_at }}</span>
                  </div>
                  <div class="version-action-links">
                    <button
                      type="button"
                      class="live-button live-button-xs view-version-btn"
                      :class="{ 'is-active': viewingVersion?.id === v.id && versionViewMode === 'view' }"
                      @click="openVersionView(v)"
                    >
                      <Eye :size="12" aria-hidden="true" />
                      <span>查看报告</span>
                    </button>
                    <button
                      type="button"
                      class="live-text-button action-link"
                      @click="selectedVersionAId = v.id; versionViewMode = 'diff'"
                    >
                      设为基准(A)
                    </button>
                    <button
                      type="button"
                      class="live-text-button action-link"
                      @click="selectedVersionBId = v.id; versionViewMode = 'diff'"
                    >
                      设为对比(B)
                    </button>
                    <button
                      type="button"
                      class="live-button live-button-xs recover-version-btn"
                      title="载入此版本到文书起草工具继续编辑"
                      @click="requestRecoverVersion(v)"
                    >
                      <span>恢复编辑</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>

            <!-- Right: Content View or Diff View -->
            <div class="version-compare-card">
              <!-- Top Mode Toggle Bar -->
              <div class="version-panel-mode-bar">
                <div class="mode-toggle-group">
                  <button
                    type="button"
                    class="live-button live-button-xs"
                    :class="{ 'live-primary': versionViewMode === 'view' }"
                    @click="versionViewMode = 'view'"
                  >
                    <FileText :size="12" aria-hidden="true" />
                    <span>查看完整报告</span>
                  </button>
                  <button
                    type="button"
                    class="live-button live-button-xs"
                    :class="{ 'live-primary': versionViewMode === 'diff' }"
                    @click="versionViewMode = 'diff'"
                  >
                    <GitCompare :size="12" aria-hidden="true" />
                    <span>版本逐行比对</span>
                  </button>
                </div>
              </div>

              <!-- View Mode: Full Report Details -->
              <div v-if="versionViewMode === 'view'" class="version-report-view">
                <div v-if="!viewingVersion" class="empty-diff-hint">
                  请在左侧列表中选择一份版本查看详情。
                </div>
                <div v-else class="version-detail-box">
                  <div class="report-header-row">
                    <div class="report-header-meta">
                      <h4 class="report-version-title">{{ viewingVersion.title }}</h4>
                      <span class="report-version-time">保存时间：{{ viewingVersion.created_at }}</span>
                    </div>
                    <div class="report-actions-row">
                      <button
                        type="button"
                        class="live-button live-button-xs copy-report-btn"
                        :class="{ 'is-success': copyVersionSuccess }"
                        @click="copyVersionText(viewingVersion)"
                      >
                        <Check v-if="copyVersionSuccess" :size="12" aria-hidden="true" />
                        <Copy v-else :size="12" aria-hidden="true" />
                        <span>{{ copyVersionSuccess ? '已复制' : '复制全文' }}</span>
                      </button>
                      <button
                        type="button"
                        class="live-button live-button-xs download-report-btn"
                        @click="downloadVersionText(viewingVersion)"
                      >
                        <Download :size="12" aria-hidden="true" />
                        <span>下载 (TXT)</span>
                      </button>
                    </div>
                  </div>

                  <div v-if="copyVersionError" class="version-copy-error" role="alert">
                    <AlertCircle :size="13" aria-hidden="true" />
                    <span>{{ copyVersionError }}</span>
                  </div>

                  <DocumentExportReview
                    v-if="viewingVersion.metadata?.output_format === 'communication'"
                    mode="communication"
                    :title="viewingVersion.title"
                    :body="viewingVersion.body"
                    :source-text="caseSourceText"
                    :missing-fields="viewingVersion.metadata.missing_fields ?? undefined"
                    :checks="savedMessageReview.checks"
                    :requested="savedMessageReview.requested.value"
                    :message="savedMessageReview.message.value"
                    @change="savedMessageReview.setCheck"
                  />

                  <!-- Disclaimer note: Not confirmed facts, won't auto-send messages -->
                  <div class="version-nonfact-notice" role="note">
                    <Info :size="13" aria-hidden="true" />
                    <span>【说明】本版本为工具生成的文书或实务分析快照，仅供维权参考，不作为已确认案件事实，亦不会向咨询自动发送消息。</span>
                  </div>
                  <div class="version-nonfact-notice" role="note">
                    <Info :size="13" aria-hidden="true" />
                    <span>{{ DOCUMENT_EXPORT_REVIEW_NOTICE }}</span>
                  </div>
                  <div v-if="formatVersionUsageConditions(viewingVersion.metadata)" class="version-nonfact-notice" role="note">
                    <Info :size="13" aria-hidden="true" />
                    <span>{{ formatVersionUsageConditions(viewingVersion.metadata) }}</span>
                  </div>

                  <!-- Body text container -->
                  <pre class="version-body-text">{{ viewingVersion.body }}</pre>
                </div>
              </div>

              <!-- Diff Mode -->
              <template v-else>
                <div class="compare-header-row">
                  <div class="compare-selector-group">
                    <span class="compare-label">基准版本 A:</span>
                    <select v-model="selectedVersionAId" class="base-select version-select" aria-label="基准文书版本">
                      <option v-for="v in versions" :key="v.id" :value="v.id">
                        {{ v.title }}
                      </option>
                    </select>
                  </div>

                  <div class="compare-selector-group">
                    <span class="compare-label">对比版本 B:</span>
                    <select v-model="selectedVersionBId" class="base-select version-select" aria-label="对比文书版本">
                      <option v-for="v in versions" :key="v.id" :value="v.id">
                        {{ v.title }}
                      </option>
                    </select>
                  </div>
                </div>

                <!-- Diff Result Viewer -->
                <div class="diff-viewer-wrap">
                  <div v-if="!selectedVersionA || !selectedVersionB" class="empty-diff-hint">
                    请选择两份文书版本进行逐行比对。
                  </div>
                  <div v-else-if="selectedVersionA.id === selectedVersionB.id" class="empty-diff-hint">
                    两份选中为同一版本，内容完全相同。
                  </div>
                  <div v-else class="diff-lines-container">
                    <div
                      v-for="(diff, dIdx) in versionDiff"
                      :key="dIdx"
                      class="diff-line-row"
                      :class="`diff-${diff.type}`"
                    >
                      <span class="diff-num-col">{{ diff.lineNumA || '' }}</span>
                      <span class="diff-num-col">{{ diff.lineNumB || '' }}</span>
                      <span class="diff-sign-col">
                        {{ diff.type === 'added' ? '+' : (diff.type === 'removed' ? '-' : ' ') }}
                      </span>
                      <pre class="diff-text-col">{{ diff.text }}</pre>
                    </div>
                  </div>
                </div>
              </template>
            </div>
          </div>
        </section>

        <!-- Tab 6: Case Handoff Material Package -->
        <section v-if="activeTab === 'handoff'" class="tab-pane handoff-pane" role="tabpanel" aria-label="交接材料包">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              汇总案情、台账、提醒和全部已保存文书版本，并标注版本来源轮次，便于向律师或法援机构交接。
            </p>
            <div class="handoff-controls-row">
              <label class="redact-checkbox-label">
                <input
                  v-model="handoffRedact"
                  type="checkbox"
                  @change="loadHandoff(handoffRedact)"
                />
                <span>部分隐匿手机号、身份证号与邮箱（姓名、地址等仍须核对）</span>
              </label>

              <button
                type="button"
                class="live-button live-button-sm live-primary download-handoff-btn"
                :disabled="!handoffData || handoffLoading"
                @click="downloadHandoff"
              >
                <Download :size="13" aria-hidden="true" />
                <span>下载交接材料包 (Markdown)</span>
              </button>

              <button
                type="button"
                class="live-button live-button-sm download-handoff-docx-btn"
                :disabled="loading || handoffLoading"
                @click="downloadHandoffDocx"
              >
                <Download :size="13" aria-hidden="true" />
                <span>导出 Word 交接包 (.docx)</span>
              </button>

              <button
                type="button"
                class="live-button live-button-sm download-tables-zip-btn"
                :disabled="isDirty || tableExporting || !canExportTables"
                :title="isDirty ? '工作台有未保存修改，请先去对应标签页保存后再下载表格 ZIP' : '下载已保存记录表格压缩包 (ZIP)'"
                @click="handleExportTablesZip"
              >
                <Loader2 v-if="tableExporting" :size="13" class="btn-spinner" aria-hidden="true" />
                <Download v-else :size="13" aria-hidden="true" />
                <span>{{ tableExporting ? '正在导出表格…' : '下载表格 ZIP' }}</span>
              </button>
            </div>
            <p v-if="isDirty" class="pane-dirty-warning" role="status">
              工作台有未保存修改，表格仅导出已保存记录，请先去对应标签页保存。
            </p>
          </div>

          <div v-if="docxExportError" class="workbench-feedback error-banner" role="alert">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>{{ docxExportError }}</span>
          </div>

          <div v-else-if="docxExportNotice" class="workbench-feedback notice-banner" role="status">
            <CheckCircle2 :size="14" aria-hidden="true" />
            <span>{{ docxExportNotice }}</span>
          </div>

          <div v-if="tableExportError" class="workbench-feedback error-banner" role="alert">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>{{ tableExportError }}</span>
          </div>

          <div v-else-if="tableExportNotice" class="workbench-feedback notice-banner" role="status">
            <CheckCircle2 :size="14" aria-hidden="true" />
            <span>{{ tableExportNotice }}</span>
          </div>

          <div v-if="handoffLoading" class="empty-list-box">
            <Loader2 :size="24" class="btn-spinner" aria-hidden="true" />
            <p>正在整理生成当前案件交接材料包…</p>
          </div>

          <div v-else-if="handoffError" class="workbench-feedback error-banner" role="alert">
            <AlertCircle :size="14" aria-hidden="true" />
            <span>{{ handoffError }}</span>
          </div>

          <div v-else-if="handoffData" class="handoff-preview-container">
            <p class="pane-notice-text" role="note">{{ handoffData.notice }}</p>
            <textarea
              readonly
              rows="16"
              class="base-textarea handoff-textarea"
              :value="handoffData.content"
              aria-label="交接材料包内容预览"
            ></textarea>
          </div>
        </section>
      </template>
    </div>

    <!-- Confirm Dialog: Close with unsaved changes -->
    <Modal
      v-if="unsavedCloseConfirmOpen"
      title="工作台有未保存修改"
      @close="unsavedCloseConfirmOpen = false"
    >
      <div class="confirm-modal-body">
        <p>当前工作台有尚未保存的内容，关闭工作台将丢失这些修改。确定放弃并退出吗？</p>
        <div class="live-dialog-actions">
          <button
            type="button"
            class="live-button"
            data-initial-focus
            @click="unsavedCloseConfirmOpen = false"
          >
            继续编辑
          </button>
          <button
            type="button"
            class="live-button live-primary"
            @click="confirmCloseWithoutSaving"
          >
            放弃修改并退出
          </button>
        </div>
      </div>
    </Modal>

    <!-- Confirm Dialog: Recover version to Document Draft Tool -->
    <Modal
      v-if="recoverConfirmOpen"
      title="载入历史文书版本？"
      @close="clearRecoverConfirm"
    >
      <div class="confirm-modal-body">
        <p>
          即将把历史文书版本「<strong>{{ pendingRecoverVersion?.title }}</strong>」载入文书起草工具继续编辑。
        </p>
        <div v-if="isDirty" class="recover-dirty-warning" role="alert">
          <p class="dirty-warn-text">
            当前工作台有未保存的修改。载入版本将关闭工作台，未保存的内容将会丢失。请选择在载入前保存修改、放弃修改或取消操作。
          </p>
        </div>
        <div class="live-dialog-actions">
          <button
            type="button"
            class="live-button"
            data-initial-focus
            @click="clearRecoverConfirm"
          >
            取消
          </button>
          <template v-if="isDirty">
            <button
              type="button"
              class="live-button"
              :disabled="saving"
              @click="confirmRecoverVersion('discard')"
            >
              放弃修改并载入
            </button>
            <button
              type="button"
              class="live-button live-primary"
              :disabled="saving"
              @click="confirmRecoverVersion('save')"
            >
              <Loader2 v-if="saving" :size="13" class="btn-spinner" aria-hidden="true" />
              <span>保存修改并载入</span>
            </button>
          </template>
          <button
            v-else
            type="button"
            class="live-button live-primary"
            @click="confirmRecoverVersion()"
          >
            载入到起草工具
          </button>
        </div>
      </div>
    </Modal>
  </Modal>
</template>

<style scoped>
.recover-dirty-warning {
  margin: 10px 0;
  padding: 8px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm, 4px);
}

.dirty-warn-text {
  font-size: 13px;
  color: var(--color-warning-text);
  margin: 0;
  line-height: 1.5;
}
.workbench-dialog-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
  max-width: 900px;
  box-sizing: border-box;
}

.workbench-prerequisite-card {
  padding: 36px 20px;
  text-align: center;
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}

.prerequisite-icon {
  color: var(--color-primary);
}

.prerequisite-title {
  margin: 0;
  font-size: var(--text-base, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.prerequisite-desc {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  max-width: 400px;
  line-height: 1.5;
}

.prerequisite-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}

/* Tabs Header */
.workbench-tabs-header {
  border-bottom: 1px solid var(--color-border);
  padding-bottom: 8px;
}

.workbench-tabs-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.wb-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 40px;
  padding: 6px 14px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  cursor: pointer;
  white-space: nowrap;
  transition: all var(--duration-fast, 150ms) ease;
}

.wb-tab-btn:hover:not(.is-active) {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.wb-tab-btn.is-active {
  background-color: var(--ink-50);
  border-color: var(--ink-300);
  color: var(--ink-700);
  font-weight: 600;
}

.wb-tab-battle-pack.is-active {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
}

.tab-count-pill {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 10px;
  background-color: var(--color-border);
  color: var(--color-text-secondary);
}

.tab-count-pill.is-dirty {
  background-color: var(--color-warning-border);
  color: var(--color-warning-text);
  font-weight: 600;
}

/* Feedback Banners */
.workbench-feedback {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
}

.error-banner {
  background-color: var(--color-status-escalate-soft);
  border: 1px solid var(--color-status-escalate-border);
  color: var(--color-status-escalate);
}

.notice-banner {
  background-color: var(--ink-50);
  border: 1px solid var(--ink-200);
  color: var(--ink-700);
}

.wb-refresh-baseline-btn {
  margin-left: auto;
  gap: 4px;
}

/* Pane common styles */
.tab-pane {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.pane-intro-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 12px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 6px;
}

.pane-notice-text {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  flex: 1;
  min-width: 240px;
}

.pane-action-btns {
  display: flex;
  align-items: center;
  gap: 8px;
}

.empty-list-box {
  padding: 36px 20px;
  text-align: center;
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: 8px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs, 12px);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.empty-icon {
  color: var(--color-text-tertiary);
}

/* Evidence items */
.evidence-items-list,
.timeline-items-list,
.claims-items-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 440px;
  overflow-y: auto;
}

.evidence-item-card,
.timeline-item-card,
.claim-item-card {
  padding: 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.item-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.item-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.item-order-badge {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-tertiary);
}

.status-toggle-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 12px;
  font-size: 11px;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all var(--duration-fast, 150ms) ease;
}

.status-toggle-pill.is-collected {
  background-color: var(--color-status-ready-soft);
  border-color: var(--color-status-ready-border);
  color: var(--color-status-ready);
}

.status-toggle-pill.is-missing {
  background-color: var(--color-status-need-soft);
  border-color: var(--color-status-need-border);
  color: var(--color-status-need);
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background-color: currentColor;
}

.date-unknown-tag {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  background-color: var(--color-surface-sunken);
  color: var(--color-text-tertiary);
}

.claim-links-summary {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.delete-item-btn {
  color: var(--color-text-tertiary);
}

.delete-item-btn:hover {
  color: var(--color-status-escalate);
}

.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

@media (max-width: 640px) {
  .form-row-2 {
    grid-template-columns: 1fr;
  }
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field-label {
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-secondary);
}

.field-label.required::after {
  content: ' *';
  color: var(--color-status-escalate);
}

.base-input {
  height: 32px;
  padding: 4px 8px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface);
  color: var(--color-text);
  box-sizing: border-box;
}

.base-input:focus,
.base-select:focus,
.base-textarea:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: var(--focus-halo);
}

.base-select {
  height: 32px;
  padding: 4px 8px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface);
  color: var(--color-text);
  box-sizing: border-box;
}

.base-textarea {
  padding: 6px 8px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface);
  color: var(--color-text);
  font-family: inherit;
  resize: vertical;
  box-sizing: border-box;
}

/* Timeline Evidence Chips */
.no-evidence-hint,
.no-links-hint {
  font-size: 11px;
  color: var(--color-text-tertiary);
  font-style: italic;
  padding: 4px 0;
}

.evidence-select-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  max-height: 120px;
  overflow-y: auto;
  padding: 4px 0;
}

.evidence-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: var(--radius-full);
  font-size: 11px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.evidence-chip:hover {
  border-color: var(--ink-300);
  color: var(--color-text);
}

.evidence-chip.is-selected {
  background-color: var(--ink-50);
  border-color: var(--color-text-tertiary);
  color: var(--ink-700);
  font-weight: 500;
}

/* Claims links */
.claim-links-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 4px;
  border-top: 1px dashed var(--color-border);
}

.links-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.add-link-btn {
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.claim-links-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.claim-link-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 100px 28px;
  gap: 6px;
  align-items: center;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  padding: 6px 8px;
}

.claim-link-row > * {
  min-width: 0;
}

.link-ev-col {
  grid-column: 1;
  grid-row: 1;
  min-width: 0;
}

.link-relation-col {
  grid-column: 2;
  grid-row: 1;
  min-width: 0;
}

.link-locator-col {
  grid-column: 1 / -1;
  grid-row: 2;
  min-width: 0;
}

.link-ev-select {
  width: 100%;
  min-width: 0;
}

.relation-select {
  width: 100%;
  min-width: 0;
}

.link-locator-input {
  width: 100%;
  min-width: 0;
}

.claim-link-row .delete-link-btn {
  grid-column: 3;
  grid-row: 1;
  color: var(--color-text-tertiary);
  justify-self: center;
  min-width: 28px;
  min-height: 28px;
  width: 28px;
  height: 28px;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.claim-link-row .delete-link-btn:hover {
  color: var(--color-status-escalate);
}

@media (max-width: 640px) {
  .claim-link-row {
    grid-template-columns: 1fr;
  }

  .link-ev-col,
  .link-relation-col,
  .link-locator-col,
  .claim-link-row .delete-link-btn {
    grid-column: auto;
    grid-row: auto;
  }
}

/* Reminders List */
.reminders-items-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 440px;
  overflow-y: auto;
}

.reminder-item-card {
  padding: 8px 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.reminder-item-card.is-done {
  background-color: var(--color-surface-sunken);
  opacity: 0.8;
}

.reminder-checkbox-btn {
  background: transparent;
  border: none;
  padding: 0;
  cursor: pointer;
  display: flex;
  align-items: center;
  color: var(--color-text-secondary);
}

.check-icon-done {
  color: var(--color-status-ready);
}

.check-icon-undone {
  color: var(--color-text-tertiary);
}

.reminder-fields-wrap {
  display: flex;
  flex: 1;
  gap: 8px;
  align-items: center;
}

.reminder-title-input {
  flex: 1;
}

.reminder-date-input {
  width: 130px;
  flex-shrink: 0;
}

/* Versions pane layout */
.versions-content-layout {
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: 12px;
}

@media (max-width: 768px) {
  .versions-content-layout {
    grid-template-columns: 1fr;
  }
}

.versions-summary-card,
.version-compare-card {
  padding: 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.sub-heading {
  margin: 0;
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
}

.versions-scroll-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 380px;
  overflow-y: auto;
}

.version-row-card {
  padding: 8px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.version-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.version-title-text {
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--color-text);
}

.version-time-text {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.version-action-links {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.action-link {
  font-size: 11px;
  padding: 0;
  color: var(--color-primary);
  cursor: pointer;
}

.recover-version-btn {
  font-size: 11px;
  padding: 1px 6px;
  margin-left: auto;
}

.compare-header-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.compare-selector-group {
  display: flex;
  align-items: center;
  gap: 6px;
}

.compare-label {
  font-size: 11px;
  color: var(--color-text-secondary);
  white-space: nowrap;
}

.version-select {
  max-width: 160px;
}

.diff-viewer-wrap {
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-surface);
  max-height: 320px;
  overflow-y: auto;
  font-family: var(--font-mono, monospace);
  font-size: 11px;
}

.empty-diff-hint {
  padding: 24px;
  text-align: center;
  color: var(--color-text-tertiary);
}

.diff-lines-container {
  display: flex;
  flex-direction: column;
}

.diff-line-row {
  display: flex;
  align-items: baseline;
  line-height: 1.5;
  border-bottom: 1px solid var(--color-border);
}

.diff-same {
  background-color: transparent;
  color: var(--color-text);
}

.diff-added {
  background-color: var(--color-success-soft);
  color: var(--color-success-text);
}

.diff-removed {
  background-color: var(--color-danger-soft);
  color: var(--color-danger-text);
}

.diff-num-col {
  width: 32px;
  flex-shrink: 0;
  text-align: right;
  padding-right: 6px;
  color: var(--color-text-tertiary);
  user-select: none;
}

.diff-sign-col {
  width: 14px;
  flex-shrink: 0;
  text-align: center;
  font-weight: 600;
  user-select: none;
}

.diff-text-col {
  margin: 0;
  padding: 0 4px;
  white-space: pre-wrap;
  word-break: break-all;
  flex: 1;
  font-family: inherit;
}

/* Handoff pane */
.handoff-controls-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.redact-checkbox-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
  cursor: pointer;
}

.handoff-preview-container {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.pane-dirty-warning {
  margin: 6px 0 0 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-warning-text);
}

.handoff-textarea {
  font-family: var(--font-mono, monospace);
  font-size: 12px;
  line-height: 1.5;
}

/* Pane Footer Bar */
.pane-footer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 8px;
  border-top: 1px solid var(--color-border);
}

.dirty-status-hint {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.footer-btn-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.btn-spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.confirm-modal-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

@media (max-width: 640px) {
  .workbench-tabs-nav {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
    overflow-x: visible;
  }
  .wb-tab-btn {
    min-width: 0;
    padding: 6px 8px;
    font-size: 11px;
    white-space: normal;
    justify-content: center;
    text-align: center;
    box-sizing: border-box;
  }
  .wb-tab-btn span {
    min-width: 0;
    word-break: break-word;
  }
  .wb-tab-btn svg {
    flex-shrink: 0;
  }
  .tab-count-pill {
    flex-shrink: 0;
  }
  .pane-intro-bar {
    flex-direction: column;
    align-items: stretch;
    box-sizing: border-box;
    width: 100%;
  }
  .pane-notice-text {
    min-width: 0;
    width: 100%;
    word-break: break-word;
    box-sizing: border-box;
  }
  .pane-action-btns {
    width: 100%;
    flex-wrap: wrap;
    gap: 6px;
  }
  .pane-action-btns .live-button {
    flex: 1;
    min-width: 0;
    justify-content: center;
  }
  .handoff-controls-row {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    width: 100%;
  }
  .redact-checkbox-label {
    min-width: 0;
    width: 100%;
    align-items: flex-start;
    box-sizing: border-box;
  }
  .redact-checkbox-label span {
    min-width: 0;
    word-break: break-word;
    white-space: normal;
  }
  .download-handoff-btn,
  .download-tables-zip-btn {
    width: 100%;
    justify-content: center;
    white-space: normal;
  }
  .handoff-preview-container {
    min-width: 0;
    width: 100%;
  }
  .handoff-textarea {
    min-width: 0;
    width: 100%;
    max-width: 100%;
  }
  .pane-footer-bar {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
  }
  .dirty-status-hint {
    min-width: 0;
    word-break: break-word;
  }
  .footer-btn-group {
    width: 100%;
    flex-wrap: wrap;
    gap: 6px;
  }
  .footer-btn-group .live-button {
    flex: 1;
    min-width: 0;
    justify-content: center;
  }
  .reminder-fields-wrap {
    flex-direction: column;
    align-items: stretch;
  }
  .reminder-date-input {
    width: 100%;
  }
}

/* Version Report View */
.version-panel-mode-bar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--color-border);
}

.mode-toggle-group {
  display: flex;
  gap: 6px;
}

.version-report-view {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 480px;
  overflow-y: auto;
}

.version-detail-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.report-header-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.report-header-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.report-version-title {
  margin: 0;
  font-size: var(--text-sm, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.report-version-time {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.report-actions-row {
  display: flex;
  gap: 6px;
}

.version-nonfact-notice {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background-color: var(--ink-50);
  border: 1px solid var(--ink-200);
  border-radius: 4px;
  font-size: 11px;
  color: var(--ink-700);
}

.version-copy-error {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background-color: var(--cinnabar-50);
  border: 1px solid var(--color-status-escalate-border);
  border-radius: 4px;
  font-size: 12px;
  color: var(--color-danger);
}

.version-body-text {
  margin: 0;
  padding: 10px 12px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-family: inherit;
  font-size: var(--text-xs, 12px);
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 380px;
  overflow-y: auto;
  color: var(--color-text);
}

.version-row-card.is-viewing {
  border-color: var(--color-primary);
  background-color: var(--ink-50);
}

</style>
