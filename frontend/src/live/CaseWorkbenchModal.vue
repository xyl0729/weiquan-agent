<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import { createCaseWorkbench, type DiffLine } from '@/composables/useCaseWorkbench';
import type { DocumentVersionItem } from '@/api/workbench-types';
import type { TurnAttachment } from '@/api/types';
import Modal from './Modal.vue';
import {
  Briefcase,
  FileCheck,
  Calendar,
  History,
  FileText,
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
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    session: ConsultationState;
    canUseWorkbench: boolean;
    workbenchDisabled?: boolean;
  }>(),
  {
    workbenchDisabled: false,
  }
);

const emit = defineEmits<{
  close: [];
  'login-request': [];
  'recover-version': [version: DocumentVersionItem];
}>();

const workbench = createCaseWorkbench(props.session);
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
  isEvidenceDirty,
  isRemindersDirty,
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
  downloadCalendar,
  loadHandoff,
  downloadHandoff,
  discardEdits,
  resetAll,
} = workbench;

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
  resetAll();
  clearRecoverConfirm();
});

function handleRequestClose() {
  if (isDirty.value) {
    unsavedCloseConfirmOpen.value = true;
  } else {
    emit('close');
  }
}

function confirmCloseWithoutSaving() {
  discardEdits();
  unsavedCloseConfirmOpen.value = false;
  emit('close');
}

function handleTabChange(tab: 'evidence' | 'reminders' | 'versions' | 'handoff') {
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

  // Revalidate before emit: verify session, auth and version belongs to current workbench versions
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
</script>

<template>
  <Modal
    title="案件办理工作台"
    role="dialog"
    aria-label="案件办理工作台"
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
              ? '案件工作台提供证据台账、办理提醒、不可变文书快照与交接包管理，需要登录后妥善保存。'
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
              class="wb-tab-btn"
              :class="{ 'is-active': activeTab === 'evidence' }"
              :aria-selected="activeTab === 'evidence'"
              @click="handleTabChange('evidence')"
            >
              <FileCheck :size="14" aria-hidden="true" />
              <span>证据台账</span>
              <span class="tab-count-pill" :class="{ 'is-dirty': isEvidenceDirty }">
                {{ localEvidence.length }}/50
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
                {{ localReminders.length }}/50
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
              <span>文书版本</span>
              <span class="tab-count-pill">{{ versions.length }}/20</span>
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
            <p>暂无整理的证据项。点击上方“添加证据项”梳理合同、转账单、聊天记录等凭据。</p>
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

        <!-- Tab 2: Reminders -->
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
            <p>暂无办理提醒，点击“添加提醒项”设置事项和日期。</p>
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

        <!-- Tab 3: Document Versions -->
        <section v-if="activeTab === 'versions'" class="tab-pane versions-pane" role="tabpanel" aria-label="文书版本与对比">
          <div class="pane-intro-bar">
            <p class="pane-notice-text">
              查看文书起草工具存入的不可变历史版本（最多20份），并可选择任意两份版本进行逐行比对。
            </p>
          </div>

          <div v-if="versions.length === 0" class="empty-list-box">
            <History :size="28" class="empty-icon" aria-hidden="true" />
            <p>当前案件暂未保存任何文书快照。在文书起草工具中点击“保存版本至案件”可将当前草稿固化为不可变版本。</p>
          </div>

          <div v-else class="versions-content-layout">
            <!-- Left: Versions List -->
            <div class="versions-summary-card">
              <h4 class="sub-heading">历史版本列表（共 {{ versions.length }} 份）</h4>
              <div class="versions-scroll-list">
                <div
                  v-for="(v, vIdx) in versions"
                  :key="v.id"
                  class="version-row-card"
                >
                  <div class="version-meta">
                    <span class="version-title-text">{{ v.title }}</span>
                    <span class="version-time-text">#{{ vIdx + 1 }} · {{ v.created_at }}</span>
                  </div>
                  <div class="version-action-links">
                    <button
                      type="button"
                      class="live-text-button action-link"
                      @click="selectedVersionAId = v.id"
                    >
                      设为基准(A)
                    </button>
                    <button
                      type="button"
                      class="live-text-button action-link"
                      @click="selectedVersionBId = v.id"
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

            <!-- Right: Diff View -->
            <div class="version-compare-card">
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
                  两份选中的是同一版本，内容完全相同。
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
            </div>
          </div>
        </section>

        <!-- Tab 4: Case Handoff Material Package -->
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
                <span>部分隐藏手机号、身份证号与邮箱（姓名、地址等仍须核对）</span>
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
            </div>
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
        <p>当前证据台账或办理提醒有尚未保存的内容，关闭工作台将丢失这些修改。确定放弃并退出吗？</p>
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
            当前证据台账或办理提醒有未保存的修改。载入版本将关闭工作台，未保存的内容将会丢失。请选择在载入前保存修改、放弃修改或取消操作。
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
  background-color: var(--color-warning-surface, #fffbeb);
  border: 1px solid var(--color-warning-border, #fef3c7);
  border-radius: var(--radius-sm, 4px);
}

.dirty-warn-text {
  font-size: 13px;
  color: var(--color-warning-text, #92400e);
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
  background: var(--color-surface, #ffffff);
  border: 1px dashed var(--color-border, #e2e6ed);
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
  border-bottom: 1px solid var(--color-border, #e2e6ed);
  padding-bottom: 8px;
}

.workbench-tabs-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
}

.wb-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  cursor: pointer;
  white-space: nowrap;
  transition: all var(--duration-fast, 150ms) ease;
}

.wb-tab-btn:hover:not(.is-active) {
  background-color: var(--color-surface-hover, #f1f4f9);
  color: var(--color-text);
}

.wb-tab-btn.is-active {
  background-color: var(--ink-50, #f2f6fa);
  border-color: var(--ink-300, #93b3d5);
  color: var(--ink-700, #1e3a5f);
  font-weight: 600;
}

.tab-count-pill {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 10px;
  background-color: var(--color-border, #e2e6ed);
  color: var(--color-text-secondary);
}

.tab-count-pill.is-dirty {
  background-color: #fef08a;
  color: #854d0e;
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
  background-color: var(--color-status-escalate-soft, #fef2f2);
  border: 1px solid var(--color-status-escalate-border, #fca5a5);
  color: var(--color-status-escalate, #dc2626);
}

.notice-banner {
  background-color: var(--ink-50, #f2f6fa);
  border: 1px solid var(--ink-200, #c5d5e6);
  color: var(--ink-700, #1e3a5f);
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
  background-color: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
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
  background: var(--color-surface, #ffffff);
  border: 1px dashed var(--color-border, #e2e6ed);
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
.evidence-items-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 440px;
  overflow-y: auto;
}

.evidence-item-card {
  padding: 12px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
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
  background-color: var(--color-status-ready-soft, #f0fdf4);
  border-color: var(--color-status-ready-border, #bbf7d0);
  color: var(--color-status-ready, #15803d);
}

.status-toggle-pill.is-missing {
  background-color: var(--color-status-need-soft, #fffbeb);
  border-color: var(--color-status-need-border, #fde68a);
  color: var(--color-status-need, #b45309);
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background-color: currentColor;
}

.delete-item-btn {
  color: var(--color-text-tertiary);
}

.delete-item-btn:hover {
  color: var(--color-status-escalate, #dc2626);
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
  color: var(--color-status-escalate, #dc2626);
}

.base-input {
  height: 32px;
  padding: 4px 8px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  box-sizing: border-box;
}

.base-input:focus,
.base-select:focus,
.base-textarea:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: 0 0 0 2px var(--color-primary-soft, rgba(30, 58, 95, 0.15));
}

.base-select {
  height: 32px;
  padding: 4px 8px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  box-sizing: border-box;
}

.base-textarea {
  padding: 6px 8px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  font-size: var(--text-xs, 12px);
  background: var(--color-surface, #ffffff);
  color: var(--color-text);
  font-family: inherit;
  resize: vertical;
  box-sizing: border-box;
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
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 6px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.reminder-item-card.is-done {
  background-color: var(--color-surface-sunken, #f8fafc);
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
  color: var(--color-status-ready, #15803d);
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
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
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
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e6ed);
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
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 4px;
  background: #ffffff;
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
  border-bottom: 1px solid #f1f5f9;
}

.diff-same {
  background-color: transparent;
  color: var(--color-text);
}

.diff-added {
  background-color: #ecfdf5;
  color: #065f46;
}

.diff-removed {
  background-color: #fef2f2;
  color: #991b1b;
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
  border-top: 1px solid var(--color-border, #e2e6ed);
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
  .download-handoff-btn {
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
</style>
