import { computed, getCurrentScope, onScopeDispose, ref, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import * as network from '@/api/client';
import type {
  WorkbenchResponse,
  UpdateWorkbenchRequest,
  CreateVersionRequest,
  DocumentVersionItem,
  EvidenceItem,
  ReminderItem,
  HandoffResponse,
  ReminderCalendarResponse,
} from '@/api/workbench-types';
import { ApiError } from '@/api/http.js';

export interface CaseWorkbenchClient {
  getWorkbench(sessionId: string, signal?: AbortSignal): Promise<WorkbenchResponse>;
  updateWorkbench(sessionId: string, payload: UpdateWorkbenchRequest, signal?: AbortSignal): Promise<WorkbenchResponse>;
  createWorkbenchVersion(sessionId: string, payload: CreateVersionRequest, signal?: AbortSignal): Promise<DocumentVersionItem | WorkbenchResponse>;
  getHandoff(sessionId: string, redact?: boolean, signal?: AbortSignal): Promise<HandoffResponse>;
  getRemindersCalendar(sessionId: string, signal?: AbortSignal): Promise<ReminderCalendarResponse>;
}

export interface CaseWorkbenchOptions {
  downloadAdapter?: (blob: Blob, filename: string) => void;
  uuidGenerator?: () => string;
  generation?: any;
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function generateUuid(customGenerator?: () => string): string {
  if (customGenerator) {
    const custom = customGenerator();
    if (UUID_PATTERN.test(custom)) return custom;
  }
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function defaultDownloadAdapter(blob: Blob, filename: string): void {
  if (typeof window === 'undefined' || !window.URL || !window.document) return;
  const url = window.URL.createObjectURL(blob);
  const a = window.document.createElement('a');
  a.href = url;
  a.download = filename;
  window.document.body.appendChild(a);
  a.click();
  window.document.body.removeChild(a);
  window.URL.revokeObjectURL(url);
}

export interface DiffLine {
  type: 'same' | 'added' | 'removed';
  text: string;
  lineNumA?: number;
  lineNumB?: number;
}

export function computeLineDiff(textA: string, textB: string): DiffLine[] {
  const linesA = textA.split('\n');
  const linesB = textB.split('\n');

  const diff: DiffLine[] = [];
  let i = 0;
  let j = 0;

  while (i < linesA.length || j < linesB.length) {
    if (i < linesA.length && j < linesB.length && linesA[i] === linesB[j]) {
      diff.push({ type: 'same', text: linesA[i] ?? '', lineNumA: i + 1, lineNumB: j + 1 });
      i++;
      j++;
    } else {
      let matchJ = -1;
      let matchI = -1;

      for (let lookJ = j; lookJ < Math.min(linesB.length, j + 5); lookJ++) {
        if (i < linesA.length && linesA[i] === linesB[lookJ]) {
          matchJ = lookJ;
          break;
        }
      }

      for (let lookI = i; lookI < Math.min(linesA.length, i + 5); lookI++) {
        if (j < linesB.length && linesA[lookI] === linesB[j]) {
          matchI = lookI;
          break;
        }
      }

      if (matchJ !== -1 && (matchI === -1 || (matchJ - j) <= (matchI - i))) {
        while (j < matchJ) {
          diff.push({ type: 'added', text: linesB[j] ?? '', lineNumB: j + 1 });
          j++;
        }
      } else if (matchI !== -1) {
        while (i < matchI) {
          diff.push({ type: 'removed', text: linesA[i] ?? '', lineNumA: i + 1 });
          i++;
        }
      } else {
        if (i < linesA.length) {
          diff.push({ type: 'removed', text: linesA[i] ?? '', lineNumA: i + 1 });
          i++;
        }
        if (j < linesB.length) {
          diff.push({ type: 'added', text: linesB[j] ?? '', lineNumB: j + 1 });
          j++;
        }
      }
    }
  }

  return diff;
}

export function createCaseWorkbench(
  session: ConsultationState,
  customClient?: Partial<CaseWorkbenchClient>,
  options?: CaseWorkbenchOptions
) {
  const client: CaseWorkbenchClient = {
    getWorkbench: customClient?.getWorkbench || network.getWorkbench,
    updateWorkbench: customClient?.updateWorkbench || network.updateWorkbench,
    createWorkbenchVersion: customClient?.createWorkbenchVersion || network.createWorkbenchVersion,
    getHandoff: customClient?.getHandoff || network.getHandoff,
    getRemindersCalendar: customClient?.getRemindersCalendar || network.getRemindersCalendar,
  };

  const downloadAdapter = options?.downloadAdapter || defaultDownloadAdapter;
  const uuidGen = options?.uuidGenerator;
  const getGeneration = () => {
    if (typeof options?.generation === 'function') return options.generation();
    if (options?.generation && typeof options.generation.value !== 'undefined') return options.generation.value;
    return options?.generation ?? 0;
  };

  const getLatestTurnId = () => {
    return session.turns.value.at(-1)?.turn_id ?? session.turns.value.at(-1)?.response?.turn_id ?? null;
  };

  // Primary workbench data from backend
  const workbenchData = ref<WorkbenchResponse | null>(null);

  // Loading & error state
  const loading = ref(false);
  const error = ref('');
  const notice = ref('');

  // Save busy state
  const saving = ref(false);
  const saveError = ref('');
  const saveNotice = ref('');

  // Conflict state flag
  const isConflict = ref(false);

  // Active sub-tool tab
  const activeTab = ref<'evidence' | 'reminders' | 'versions' | 'handoff'>('evidence');

  // Local editing buffers
  const localEvidence = ref<EvidenceItem[]>([]);
  const localReminders = ref<ReminderItem[]>([]);

  // Version compare state
  const selectedVersionAId = ref<string | null>(null);
  const selectedVersionBId = ref<string | null>(null);

  // Handoff state
  const handoffData = ref<HandoffResponse | null>(null);
  const handoffLoading = ref(false);
  const handoffError = ref('');
  const handoffRedact = ref(true);

  // Race condition monotonic counters & abort controllers
  let currentLoadId = 0;
  let currentRefreshId = 0;
  let currentSaveId = 0;
  let currentHandoffId = 0;
  let currentCalendarId = 0;

  let activeLoadController: AbortController | null = null;
  let activeRefreshController: AbortController | null = null;
  let activeSaveController: AbortController | null = null;
  let activeHandoffController: AbortController | null = null;
  let activeCalendarController: AbortController | null = null;

  // Dirty detection: compares local editing buffers against remote baseline
  const isEvidenceDirty = computed(() => {
    if (!workbenchData.value) return localEvidence.value.length > 0;
    const remote = workbenchData.value.evidence;
    const local = localEvidence.value;
    if (remote.length !== local.length) return true;
    return local.some((item, idx) => {
      const r = remote[idx];
      if (!r) return true;
      return (
        item.id !== r.id ||
        item.name.trim() !== r.name.trim() ||
        item.purpose.trim() !== r.purpose.trim() ||
        item.status !== r.status ||
        item.attachment_id !== r.attachment_id ||
        item.notes.trim() !== r.notes.trim()
      );
    });
  });

  const isRemindersDirty = computed(() => {
    if (!workbenchData.value) return localReminders.value.length > 0;
    const remote = workbenchData.value.reminders;
    const local = localReminders.value;
    if (remote.length !== local.length) return true;
    return local.some((item, idx) => {
      const r = remote[idx];
      if (!r) return true;
      return (
        item.id !== r.id ||
        item.title.trim() !== r.title.trim() ||
        item.date.trim() !== r.date.trim() ||
        Boolean(item.done) !== Boolean(r.done)
      );
    });
  });

  const isDirty = computed(() => isEvidenceDirty.value || isRemindersDirty.value);

  // Versions list
  const versions = computed<DocumentVersionItem[]>(() => {
    return workbenchData.value?.versions || [];
  });

  // Selected versions for comparison
  const selectedVersionA = computed(() => {
    return versions.value.find((v) => v.id === selectedVersionAId.value) || null;
  });

  const selectedVersionB = computed(() => {
    return versions.value.find((v) => v.id === selectedVersionBId.value) || null;
  });

  // Plain-text side-by-side or line diff
  const versionDiff = computed(() => {
    if (!selectedVersionA.value || !selectedVersionB.value) return [];
    return computeLineDiff(selectedVersionA.value.body, selectedVersionB.value.body);
  });

  // Fetch workbench
  async function loadWorkbench(sessionId?: string): Promise<WorkbenchResponse | null> {
    const targetSid = sessionId || session.sessionId.value;
    if (!targetSid) return null;

    if (activeLoadController) {
      activeLoadController.abort();
      activeLoadController = null;
    }
    if (activeRefreshController) {
      activeRefreshController.abort();
      activeRefreshController = null;
    }
    currentRefreshId++;

    const thisLoadId = ++currentLoadId;
    const originalSessionId = targetSid;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalGeneration = getGeneration();

    const controller = new AbortController();
    activeLoadController = controller;

    loading.value = true;
    error.value = '';

    try {
      const res = await client.getWorkbench(targetSid, controller.signal);

      if (
        thisLoadId !== currentLoadId ||
        controller.signal.aborted ||
        session.sessionId.value !== originalSessionId ||
        session.identity.value !== originalIdentity ||
        session.account.value?.user?.id !== originalUserId ||
        getGeneration() !== originalGeneration
      ) {
        return null;
      }

      workbenchData.value = res;
      localEvidence.value = res.evidence.map((e) => ({ ...e }));
      localReminders.value = res.reminders.map((r) => ({ ...r }));
      isConflict.value = false;

      const v0 = res.versions[0];
      const v1 = res.versions[1];
      if (res.versions.length >= 2 && v0 && v1) {
        selectedVersionAId.value = v1.id;
        selectedVersionBId.value = v0.id;
      } else if (res.versions.length === 1 && v0) {
        selectedVersionAId.value = v0.id;
        selectedVersionBId.value = v0.id;
      }

      return res;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return null;
      }
      if (
        thisLoadId === currentLoadId &&
        session.sessionId.value === originalSessionId &&
        session.identity.value === originalIdentity &&
        session.account.value?.user?.id === originalUserId &&
        getGeneration() === originalGeneration
      ) {
        error.value = err?.userMessage || err?.message || '获取办理工作台数据失败。';
      }
      return null;
    } finally {
      if (thisLoadId === currentLoadId) {
        loading.value = false;
        activeLoadController = null;
      }
    }
  }

  // Refresh baseline retaining local edits
  async function refreshBaselineRetainingEdits(): Promise<boolean> {
    const targetSid = session.sessionId.value;
    if (!targetSid) return false;

    if (activeRefreshController) {
      activeRefreshController.abort();
      activeRefreshController = null;
    }

    const thisRefreshId = ++currentRefreshId;
    const originalSessionId = targetSid;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalGeneration = getGeneration();

    const controller = new AbortController();
    activeRefreshController = controller;

    try {
      const res = await client.getWorkbench(targetSid, controller.signal);
      if (
        thisRefreshId !== currentRefreshId ||
        controller.signal.aborted ||
        session.sessionId.value !== originalSessionId ||
        session.identity.value !== originalIdentity ||
        session.account.value?.user?.id !== originalUserId ||
        getGeneration() !== originalGeneration
      ) {
        return false;
      }
      workbenchData.value = res;
      isConflict.value = false;
      saveError.value = '';
      return true;
    } catch {
      return false;
    } finally {
      if (thisRefreshId === currentRefreshId) {
        activeRefreshController = null;
      }
    }
  }

  // Save evidence and reminders
  async function saveWorkbench(): Promise<WorkbenchResponse | null> {
    const targetSid = session.sessionId.value;
    if (!targetSid) {
      saveError.value = '请先选择具体案件咨询后再保存工作台。';
      return null;
    }
    if (!workbenchData.value) {
      saveError.value = '工作台数据未加载，请先刷新。';
      return null;
    }

    const latestTurnId = getLatestTurnId();
    if (!latestTurnId) {
      saveError.value = '当前案件尚无有效咨询轮次。';
      return null;
    }

    // Client-side validations
    if (localEvidence.value.length > 50) {
      saveError.value = '证据台账最多支持50项。';
      return null;
    }
    for (const [idx, item] of localEvidence.value.entries()) {
      if (!item.name.trim()) {
        saveError.value = `第 ${idx + 1} 项证据名称不能为空。`;
        return null;
      }
      if (item.name.trim().length > 160) {
        saveError.value = `第 ${idx + 1} 项证据名称超过160字上限。`;
        return null;
      }
      if (item.purpose.length > 500) {
        saveError.value = `第 ${idx + 1} 项拟证明目的超过500字上限。`;
        return null;
      }
      if (item.notes.length > 1000) {
        saveError.value = `第 ${idx + 1} 项备注说明超过1000字上限。`;
        return null;
      }
    }

    if (localReminders.value.length > 50) {
      saveError.value = '办理提醒最多支持50项。';
      return null;
    }
    for (const [idx, item] of localReminders.value.entries()) {
      if (!item.title.trim()) {
        saveError.value = `第 ${idx + 1} 项提醒事项不能为空。`;
        return null;
      }
      if (item.title.trim().length > 160) {
        saveError.value = `第 ${idx + 1} 项提醒事项超过160字上限。`;
        return null;
      }
      if (!/^\d{4}-\d{2}-\d{2}$/.test(item.date.trim())) {
        saveError.value = `第 ${idx + 1} 项提醒日期格式不正确（必须为 YYYY-MM-DD）。`;
        return null;
      }
    }

    if (activeSaveController) {
      activeSaveController.abort();
      activeSaveController = null;
    }

    const thisSaveId = ++currentSaveId;
    const originalSessionId = targetSid;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalGeneration = getGeneration();

    const controller = new AbortController();
    activeSaveController = controller;

    saving.value = true;
    saveError.value = '';
    saveNotice.value = '';

    const submittedEvidence = localEvidence.value.map((e) => ({ ...e }));
    const submittedEvidenceIds = new Set(submittedEvidence.map((e) => e.id));
    const submittedReminders = localReminders.value.map((r) => ({ ...r }));
    const submittedReminderIds = new Set(submittedReminders.map((r) => r.id));

    const payload: UpdateWorkbenchRequest = {
      expected_latest_turn_id: latestTurnId,
      expected_revision: workbenchData.value.revision,
      evidence: localEvidence.value.map((e) => ({
        id: e.id,
        name: e.name.trim(),
        purpose: e.purpose.trim(),
        status: e.status,
        attachment_id: e.attachment_id,
        notes: e.notes.trim(),
      })),
      reminders: localReminders.value.map((r) => ({
        id: r.id,
        title: r.title.trim(),
        date: r.date.trim(),
        done: Boolean(r.done),
      })),
    };

    try {
      const res = await client.updateWorkbench(targetSid, payload, controller.signal);

      if (
        thisSaveId !== currentSaveId ||
        controller.signal.aborted ||
        session.sessionId.value !== originalSessionId ||
        session.identity.value !== originalIdentity ||
        session.account.value?.user?.id !== originalUserId ||
        getGeneration() !== originalGeneration
      ) {
        return null;
      }

      workbenchData.value = res;

      const newLocalEvidence: EvidenceItem[] = [];
      const keptEvidenceIds = new Set<string>();

      for (const localItem of localEvidence.value) {
        const submittedItem = submittedEvidence.find((e) => e.id === localItem.id);
        if (
          submittedItem &&
          submittedItem.name === localItem.name &&
          submittedItem.purpose === localItem.purpose &&
          submittedItem.status === localItem.status &&
          submittedItem.attachment_id === localItem.attachment_id &&
          submittedItem.notes === localItem.notes
        ) {
          const serverItem = res.evidence.find((e) => e.id === localItem.id);
          newLocalEvidence.push(serverItem ? { ...serverItem } : { ...localItem });
        } else {
          newLocalEvidence.push({ ...localItem });
        }
        keptEvidenceIds.add(localItem.id);
      }

      for (const serverItem of res.evidence) {
        if (!submittedEvidenceIds.has(serverItem.id) && !keptEvidenceIds.has(serverItem.id)) {
          newLocalEvidence.push({ ...serverItem });
        }
      }
      localEvidence.value = newLocalEvidence;

      const newLocalReminders: ReminderItem[] = [];
      const keptReminderIds = new Set<string>();

      for (const localItem of localReminders.value) {
        const submittedItem = submittedReminders.find((r) => r.id === localItem.id);
        if (
          submittedItem &&
          submittedItem.title === localItem.title &&
          submittedItem.date === localItem.date &&
          Boolean(submittedItem.done) === Boolean(localItem.done)
        ) {
          const serverItem = res.reminders.find((r) => r.id === localItem.id);
          newLocalReminders.push(serverItem ? { ...serverItem } : { ...localItem });
        } else {
          newLocalReminders.push({ ...localItem });
        }
        keptReminderIds.add(localItem.id);
      }

      for (const serverItem of res.reminders) {
        if (!submittedReminderIds.has(serverItem.id) && !keptReminderIds.has(serverItem.id)) {
          newLocalReminders.push({ ...serverItem });
        }
      }
      localReminders.value = newLocalReminders;

      // On save success clear cached handoff AND abort/advance active handoff request
      handoffData.value = null;
      if (activeHandoffController) {
        activeHandoffController.abort();
        activeHandoffController = null;
      }
      currentHandoffId++;
      handoffLoading.value = false;
      handoffError.value = '';

      if (activeRefreshController) {
        activeRefreshController.abort();
        activeRefreshController = null;
      }
      currentRefreshId++;

      isConflict.value = false;
      saveNotice.value = '工作台修改已成功保存。';
      return res;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return null;
      }
      if (
        thisSaveId === currentSaveId &&
        session.sessionId.value === originalSessionId &&
        session.identity.value === originalIdentity &&
        session.account.value?.user?.id !== originalUserId &&
        getGeneration() === originalGeneration
      ) {
        if (err?.status === 409) {
          isConflict.value = true;
          saveError.value = '案件状态在别处已更新，版本保存冲突。请先核对或刷新。';
        } else {
          saveError.value = err?.userMessage || err?.message || '保存工作台失败。';
        }
      } else if (err?.status === 409) {
        isConflict.value = true;
        saveError.value = '案件状态在别处已更新，版本保存冲突。请先核对或刷新。';
      } else {
        saveError.value = err?.userMessage || err?.message || '保存工作台失败。';
      }
      return null;
    } finally {
      if (thisSaveId === currentSaveId) {
        saving.value = false;
      }
    }
  }

  // Evidence mutations
  function addEvidence(item?: Partial<EvidenceItem>): boolean {
    if (localEvidence.value.length >= 50) {
      saveError.value = '证据台账最多支持50项。';
      return false;
    }
    const newItem: EvidenceItem = {
      id: generateUuid(uuidGen),
      name: item?.name || '',
      purpose: item?.purpose || '',
      status: item?.status || 'missing',
      attachment_id: item?.attachment_id || null,
      notes: item?.notes || '',
    };
    localEvidence.value.push(newItem);
    return true;
  }

  function updateEvidence(id: string, updates: Partial<EvidenceItem>): void {
    const index = localEvidence.value.findIndex((e) => e.id === id);
    const existing = localEvidence.value[index];
    if (index !== -1 && existing) {
      localEvidence.value[index] = {
        id: existing.id,
        name: updates.name !== undefined ? updates.name : existing.name,
        purpose: updates.purpose !== undefined ? updates.purpose : existing.purpose,
        status: updates.status !== undefined ? updates.status : existing.status,
        attachment_id: updates.attachment_id !== undefined ? updates.attachment_id : existing.attachment_id,
        notes: updates.notes !== undefined ? updates.notes : existing.notes,
      };
    }
  }

  function removeEvidence(id: string): void {
    localEvidence.value = localEvidence.value.filter((e) => e.id !== id);
  }

  function toggleEvidenceStatus(id: string): void {
    const item = localEvidence.value.find((e) => e.id === id);
    if (item) {
      item.status = item.status === 'missing' ? 'collected' : 'missing';
    }
  }

  // Reminder mutations
  function addReminder(item?: Partial<ReminderItem>): boolean {
    if (localReminders.value.length >= 50) {
      saveError.value = '办理提醒最多支持50项。';
      return false;
    }
    const now = new Date();
    const year = now.getFullYear();
    const month = String(now.getMonth() + 1).padStart(2, '0');
    const day = String(now.getDate()).padStart(2, '0');
    const localToday = `${year}-${month}-${day}`;

    const newItem: ReminderItem = {
      id: generateUuid(uuidGen),
      title: item?.title || '',
      date: item?.date || localToday,
      done: item?.done || false,
    };
    localReminders.value.push(newItem);
    return true;
  }

  function updateReminder(id: string, updates: Partial<ReminderItem>): void {
    const index = localReminders.value.findIndex((r) => r.id === id);
    const existing = localReminders.value[index];
    if (index !== -1 && existing) {
      localReminders.value[index] = {
        id: existing.id,
        title: updates.title !== undefined ? updates.title : existing.title,
        date: updates.date !== undefined ? updates.date : existing.date,
        done: updates.done !== undefined ? updates.done : existing.done,
      };
    }
  }

  function removeReminder(id: string): void {
    localReminders.value = localReminders.value.filter((r) => r.id !== id);
  }

  function toggleReminderDone(id: string): void {
    const item = localReminders.value.find((r) => r.id === id);
    if (item) {
      item.done = !item.done;
    }
  }

  // Download reminder calendar (.ics)
  async function downloadCalendar(): Promise<boolean> {
    if (!session.sessionId.value) return false;

    if (activeCalendarController) {
      activeCalendarController.abort();
      activeCalendarController = null;
    }

    const thisCalendarId = ++currentCalendarId;
    const originalSessionId = session.sessionId.value;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalLatestTurnId = getLatestTurnId();
    const originalGeneration = getGeneration();
    const originalRevision = workbenchData.value?.revision ?? null;

    const controller = new AbortController();
    activeCalendarController = controller;

    try {
      const res = await client.getRemindersCalendar(originalSessionId, controller.signal);
      if (
        thisCalendarId !== currentCalendarId ||
        controller.signal.aborted ||
        session.sessionId.value !== originalSessionId ||
        session.identity.value !== originalIdentity ||
        session.account.value?.user?.id !== originalUserId ||
        getLatestTurnId() !== originalLatestTurnId ||
        getGeneration() !== originalGeneration
      ) {
        return false;
      }
      const blob = new Blob([res.content], { type: res.media_type || 'text/calendar;charset=utf-8' });
      downloadAdapter(blob, res.filename || 'reminders.ics');
      saveNotice.value = '已生成并下载全天日历提醒文件。';
      return true;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return false;
      }
      if (
        thisCalendarId === currentCalendarId &&
        session.sessionId.value === originalSessionId &&
        session.identity.value === originalIdentity &&
        session.account.value?.user?.id === originalUserId &&
        getLatestTurnId() === originalLatestTurnId &&
        getGeneration() === originalGeneration
      ) {
        saveError.value = err?.userMessage || err?.message || '下载日历提醒失败。';
      }
      return false;
    } finally {
      if (thisCalendarId === currentCalendarId) {
        activeCalendarController = null;
      }
    }
  }

  // Load handoff preview (never auto-downloads)
  async function loadHandoff(redact = true): Promise<HandoffResponse | null> {
    if (!session.sessionId.value) return null;

    if (activeHandoffController) {
      activeHandoffController.abort();
      activeHandoffController = null;
    }

    const thisHandoffId = ++currentHandoffId;
    const originalSessionId = session.sessionId.value;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalLatestTurnId = getLatestTurnId();
    const originalGeneration = getGeneration();
    const originalRevision = workbenchData.value?.revision ?? null;

    const controller = new AbortController();
    activeHandoffController = controller;

    handoffLoading.value = true;
    handoffError.value = '';
    handoffRedact.value = redact;
    handoffData.value = null; // Clear previous handoff immediately so failed reload doesn't leave stale unredacted

    try {
      const res = await client.getHandoff(originalSessionId, redact, controller.signal);
      if (
        thisHandoffId !== currentHandoffId ||
        controller.signal.aborted ||
        session.sessionId.value !== originalSessionId ||
        session.identity.value !== originalIdentity ||
        session.account.value?.user?.id !== originalUserId ||
        getLatestTurnId() !== originalLatestTurnId ||
        getGeneration() !== originalGeneration ||
        (workbenchData.value?.revision ?? null) !== originalRevision
      ) {
        return null;
      }
      handoffData.value = res;
      return res;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) return null;
      if (
        thisHandoffId === currentHandoffId &&
        session.sessionId.value === originalSessionId &&
        session.identity.value === originalIdentity &&
        session.account.value?.user?.id === originalUserId &&
        getLatestTurnId() === originalLatestTurnId &&
        getGeneration() === originalGeneration
      ) {
        handoffError.value = err?.userMessage || err?.message || '生成交接材料包预览失败。';
        handoffData.value = null;
      }
      return null;
    } finally {
      if (thisHandoffId === currentHandoffId) {
        handoffLoading.value = false;
        activeHandoffController = null;
      }
    }
  }

  // Explicit download of handoff
  function downloadHandoff(): boolean {
    if (!handoffData.value) return false;
    if (!session.sessionId.value || !session.identity.value) return false;
    const blob = new Blob([handoffData.value.content], { type: handoffData.value.media_type || 'text/markdown;charset=utf-8' });
    downloadAdapter(blob, handoffData.value.filename || 'case-handoff.md');
    notice.value = '交接材料包已下载。';
    return true;
  }

  // Reset buffers
  function discardEdits(): void {
    if (workbenchData.value) {
      localEvidence.value = workbenchData.value.evidence.map((e) => ({ ...e }));
      localReminders.value = workbenchData.value.reminders.map((r) => ({ ...r }));
      saveError.value = '';
      isConflict.value = false;
    }
  }

  function resetAll(): void {
    currentLoadId++;
    currentRefreshId++;
    currentSaveId++;
    currentHandoffId++;
    currentCalendarId++;
    if (activeLoadController) {
      activeLoadController.abort();
      activeLoadController = null;
    }
    if (activeRefreshController) {
      activeRefreshController.abort();
      activeRefreshController = null;
    }
    if (activeSaveController) {
      activeSaveController.abort();
      activeSaveController = null;
    }
    if (activeHandoffController) {
      activeHandoffController.abort();
      activeHandoffController = null;
    }
    if (activeCalendarController) {
      activeCalendarController.abort();
      activeCalendarController = null;
    }
    workbenchData.value = null;
    loading.value = false;
    error.value = '';
    notice.value = '';
    saving.value = false;
    saveError.value = '';
    saveNotice.value = '';
    isConflict.value = false;
    localEvidence.value = [];
    localReminders.value = [];
    handoffData.value = null;
    handoffLoading.value = false;
    handoffError.value = '';
    selectedVersionAId.value = null;
    selectedVersionBId.value = null;
  }

  // Session / Identity / User isolation with sync flush so account/session switches clear state immediately
  watch(
    [() => session.sessionId.value, () => session.identity.value, () => session.account.value?.user?.id],
    () => {
      resetAll();
    },
    { flush: 'sync' }
  );

  // New consultation turn invalidates cached handoff
  watch(
    () => [
      session.turns.value.length,
      session.turns.value.at(-1)?.turn_id ?? session.turns.value.at(-1)?.response?.turn_id ?? null,
    ],
    () => {
      handoffData.value = null;
      if (activeHandoffController) {
        activeHandoffController.abort();
        activeHandoffController = null;
      }
      if (activeCalendarController) {
        activeCalendarController.abort();
        activeCalendarController = null;
      }
      currentHandoffId++;
      handoffLoading.value = false;
      handoffError.value = '';
    },
    { flush: 'sync' }
  );

  if (options?.generation) {
    watch(
      () => getGeneration(),
      () => {
        resetAll();
      },
      { flush: 'sync' }
    );
  }

  if (getCurrentScope()) {
    onScopeDispose(() => {
      resetAll();
    });
  }

  return {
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
  };
}
