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
  TimelineEvent,
  ClaimItem,
  ClaimLink,
  ClaimRelation,
  HandoffResponse,
  ReminderCalendarResponse,
} from '@/api/workbench-types';
import { ApiError } from '@/api/http.js';
import { isValidHappenedOnDate } from '@/api/workbench';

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
  const activeTab = ref<'evidence' | 'timeline' | 'claims' | 'reminders' | 'versions' | 'handoff'>('evidence');

  // Local editing buffers
  const localEvidence = ref<EvidenceItem[]>([]);
  const localReminders = ref<ReminderItem[]>([]);
  const localTimeline = ref<TimelineEvent[]>([]);
  const localClaims = ref<ClaimItem[]>([]);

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

  // Sorted timeline computed: earlier dates first, null dates at the end
  const sortedTimeline = computed<TimelineEvent[]>(() => {
    return [...localTimeline.value].sort((a, b) => {
      const da = a.happened_on;
      const db = b.happened_on;
      if (da && db) {
        return da.localeCompare(db);
      }
      if (da && !db) return -1;
      if (!da && db) return 1;
      return 0;
    });
  });

  // Dirty detection: compares local editing buffers against remote baseline
  const isEvidenceDirty = computed(() => {
    if (!workbenchData.value) return localEvidence.value.length > 0;
    const remote = workbenchData.value.evidence || [];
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
    const remote = workbenchData.value.reminders || [];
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

  const isTimelineDirty = computed(() => {
    if (!workbenchData.value) return localTimeline.value.length > 0;
    const remote = workbenchData.value.timeline || [];
    const local = localTimeline.value;
    if (remote.length !== local.length) return true;
    return local.some((item, idx) => {
      const r = remote[idx];
      if (!r) return true;
      if (
        item.id !== r.id ||
        item.title.trim() !== r.title.trim() ||
        item.happened_on !== r.happened_on ||
        item.notes.trim() !== r.notes.trim() ||
        Boolean(item.confirmed) !== Boolean(r.confirmed)
      ) {
        return true;
      }
      if (item.evidence_ids.length !== r.evidence_ids.length) return true;
      return item.evidence_ids.some((eid, eIdx) => eid !== r.evidence_ids[eIdx]);
    });
  });

  const isClaimsDirty = computed(() => {
    if (!workbenchData.value) return localClaims.value.length > 0;
    const remote = workbenchData.value.claims || [];
    const local = localClaims.value;
    if (remote.length !== local.length) return true;
    return local.some((item, idx) => {
      const r = remote[idx];
      if (!r) return true;
      if (
        item.id !== r.id ||
        item.title.trim() !== r.title.trim() ||
        item.gaps.trim() !== r.gaps.trim()
      ) {
        return true;
      }
      if (item.links.length !== r.links.length) return true;
      return item.links.some((link, lIdx) => {
        const rl = r.links[lIdx];
        if (!rl) return true;
        return (
          link.evidence_id !== rl.evidence_id ||
          link.relation !== rl.relation ||
          link.locator.trim() !== rl.locator.trim()
        );
      });
    });
  });

  const isDirty = computed(() => isEvidenceDirty.value || isRemindersDirty.value || isTimelineDirty.value || isClaimsDirty.value);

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

      workbenchData.value = {
        ...res,
        timeline: res.timeline || [],
        claims: res.claims || [],
      };
      localEvidence.value = (res.evidence || []).map((e) => ({ ...e }));
      localReminders.value = (res.reminders || []).map((r) => ({ ...r }));
      localTimeline.value = (res.timeline || []).map((t) => ({
        ...t,
        evidence_ids: [...t.evidence_ids],
      }));
      localClaims.value = (res.claims || []).map((c) => ({
        ...c,
        links: c.links.map((l) => ({ ...l })),
      }));
      isConflict.value = false;

      const v0 = res.versions?.[0];
      const v1 = res.versions?.[1];
      if (res.versions && res.versions.length >= 2 && v0 && v1) {
        selectedVersionAId.value = v1.id;
        selectedVersionBId.value = v0.id;
      } else if (res.versions && res.versions.length === 1 && v0) {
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
      workbenchData.value = {
        ...res,
        timeline: res.timeline || [],
        claims: res.claims || [],
      };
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

  // Save evidence, reminders, timeline and claims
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
    const validEvidenceIds = new Set<string>();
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
      validEvidenceIds.add(item.id);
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

    if (localTimeline.value.length > 100) {
      saveError.value = '时间线事件最多支持100项。';
      return null;
    }
    const seenTimelineIds = new Set<string>();
    for (const [idx, item] of localTimeline.value.entries()) {
      if (!item.title.trim()) {
        saveError.value = `第 ${idx + 1} 项时间线事件标题不能为空。`;
        return null;
      }
      if (item.title.trim().length > 160) {
        saveError.value = `第 ${idx + 1} 项时间线事件标题超过160字上限。`;
        return null;
      }
      if (!isValidHappenedOnDate(item.happened_on)) {
        saveError.value = `第 ${idx + 1} 项时间线事件日期格式不正确（必须为1900至9998年间的有效日期或留空）。`;
        return null;
      }
      if (item.notes.length > 1000) {
        saveError.value = `第 ${idx + 1} 项时间线事件备注超过1000字上限。`;
        return null;
      }
      if (item.evidence_ids.length > 50) {
        saveError.value = `第 ${idx + 1} 项时间线事件关联证据最多支持50项。`;
        return null;
      }
      const seenEids = new Set<string>();
      for (const eid of item.evidence_ids) {
        if (seenEids.has(eid)) {
          saveError.value = `第 ${idx + 1} 项时间线事件存在重复关联证据。`;
          return null;
        }
        seenEids.add(eid);
        if (!validEvidenceIds.has(eid)) {
          saveError.value = `第 ${idx + 1} 项时间线事件引用了不存在的证据项。`;
          return null;
        }
      }
      if (seenTimelineIds.has(item.id)) {
        saveError.value = `时间线事件编号冲突。`;
        return null;
      }
      seenTimelineIds.add(item.id);
    }

    if (localClaims.value.length > 30) {
      saveError.value = '主张项最多支持30项。';
      return null;
    }
    const seenClaimIds = new Set<string>();
    for (const [idx, item] of localClaims.value.entries()) {
      if (!item.title.trim()) {
        saveError.value = `第 ${idx + 1} 项主张标题不能为空。`;
        return null;
      }
      if (item.title.trim().length > 160) {
        saveError.value = `第 ${idx + 1} 项主张标题超过160字上限。`;
        return null;
      }
      if (item.gaps.length > 1000) {
        saveError.value = `第 ${idx + 1} 项主张缺口说明超过1000字上限。`;
        return null;
      }
      if (item.links.length > 50) {
        saveError.value = `第 ${idx + 1} 项主张关联证据最多支持50项。`;
        return null;
      }
      const seenEids = new Set<string>();
      for (const link of item.links) {
        if (seenEids.has(link.evidence_id)) {
          saveError.value = `第 ${idx + 1} 项主张中不得重复关联同一证据。`;
          return null;
        }
        seenEids.add(link.evidence_id);
        if (!validEvidenceIds.has(link.evidence_id)) {
          saveError.value = `第 ${idx + 1} 项主张引用了不存在的证据项。`;
          return null;
        }
        if (link.locator.length > 160 || link.locator.includes('\n') || link.locator.includes('\r')) {
          saveError.value = `第 ${idx + 1} 项主张证据定位必须为单行且不超过160字。`;
          return null;
        }
        if (link.relation !== 'supports' && link.relation !== 'opposes' && link.relation !== 'related') {
          saveError.value = `第 ${idx + 1} 项主张证据关系类型不正确。`;
          return null;
        }
      }
      if (seenClaimIds.has(item.id)) {
        saveError.value = `主张项编号冲突。`;
        return null;
      }
      seenClaimIds.add(item.id);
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
    const submittedTimeline = localTimeline.value.map((t) => ({ ...t, evidence_ids: [...t.evidence_ids] }));
    const submittedTimelineIds = new Set(submittedTimeline.map((t) => t.id));
    const submittedClaims = localClaims.value.map((c) => ({ ...c, links: c.links.map((l) => ({ ...l })) }));
    const submittedClaimIds = new Set(submittedClaims.map((c) => c.id));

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
      timeline: localTimeline.value.map((t) => ({
        id: t.id,
        title: t.title.trim(),
        happened_on: t.happened_on,
        notes: t.notes.trim(),
        evidence_ids: [...t.evidence_ids],
        confirmed: Boolean(t.confirmed),
      })),
      claims: localClaims.value.map((c) => ({
        id: c.id,
        title: c.title.trim(),
        gaps: c.gaps.trim(),
        links: c.links.map((l) => ({
          evidence_id: l.evidence_id,
          relation: l.relation,
          locator: l.locator.trim(),
        })),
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

      const resEvidence = res.evidence || [];
      const resReminders = res.reminders || [];
      const resTimeline = res.timeline || [];
      const resClaims = res.claims || [];

      workbenchData.value = {
        ...res,
        evidence: resEvidence,
        reminders: resReminders,
        timeline: resTimeline,
        claims: resClaims,
      };

      // Merge evidence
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
          const serverItem = resEvidence.find((e) => e.id === localItem.id);
          newLocalEvidence.push(serverItem ? { ...serverItem } : { ...localItem });
        } else {
          newLocalEvidence.push({ ...localItem });
        }
        keptEvidenceIds.add(localItem.id);
      }

      for (const serverItem of resEvidence) {
        if (!submittedEvidenceIds.has(serverItem.id) && !keptEvidenceIds.has(serverItem.id)) {
          newLocalEvidence.push({ ...serverItem });
        }
      }
      localEvidence.value = newLocalEvidence;

      // Merge reminders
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
          const serverItem = resReminders.find((r) => r.id === localItem.id);
          newLocalReminders.push(serverItem ? { ...serverItem } : { ...localItem });
        } else {
          newLocalReminders.push({ ...localItem });
        }
        keptReminderIds.add(localItem.id);
      }

      for (const serverItem of resReminders) {
        if (!submittedReminderIds.has(serverItem.id) && !keptReminderIds.has(serverItem.id)) {
          newLocalReminders.push({ ...serverItem });
        }
      }
      localReminders.value = newLocalReminders;

      // Merge timeline
      const newLocalTimeline: TimelineEvent[] = [];
      const keptTimelineIds = new Set<string>();

      for (const localItem of localTimeline.value) {
        const submittedItem = submittedTimeline.find((t) => t.id === localItem.id);
        const isUnchangedDuringSave =
          submittedItem &&
          submittedItem.title === localItem.title &&
          submittedItem.happened_on === localItem.happened_on &&
          submittedItem.notes === localItem.notes &&
          submittedItem.confirmed === localItem.confirmed &&
          submittedItem.evidence_ids.length === localItem.evidence_ids.length &&
          submittedItem.evidence_ids.every((id, idx) => id === localItem.evidence_ids[idx]);

        if (isUnchangedDuringSave) {
          const serverItem = resTimeline.find((t) => t.id === localItem.id);
          newLocalTimeline.push(
            serverItem
              ? { ...serverItem, evidence_ids: [...serverItem.evidence_ids] }
              : { ...localItem, evidence_ids: [...localItem.evidence_ids] }
          );
        } else {
          newLocalTimeline.push({ ...localItem, evidence_ids: [...localItem.evidence_ids] });
        }
        keptTimelineIds.add(localItem.id);
      }

      for (const serverItem of resTimeline) {
        if (!submittedTimelineIds.has(serverItem.id) && !keptTimelineIds.has(serverItem.id)) {
          newLocalTimeline.push({ ...serverItem, evidence_ids: [...serverItem.evidence_ids] });
        }
      }
      localTimeline.value = newLocalTimeline;

      // Merge claims
      const newLocalClaims: ClaimItem[] = [];
      const keptClaimIds = new Set<string>();

      for (const localItem of localClaims.value) {
        const submittedItem = submittedClaims.find((c) => c.id === localItem.id);
        const isUnchangedDuringSave =
          submittedItem &&
          submittedItem.title === localItem.title &&
          submittedItem.gaps === localItem.gaps &&
          submittedItem.links.length === localItem.links.length &&
          submittedItem.links.every((l, idx) => {
            const current = localItem.links[idx];
            return (
              current !== undefined &&
              l.evidence_id === current.evidence_id &&
              l.relation === current.relation &&
              l.locator === current.locator
            );
          });

        if (isUnchangedDuringSave) {
          const serverItem = resClaims.find((c) => c.id === localItem.id);
          newLocalClaims.push(
            serverItem
              ? { ...serverItem, links: serverItem.links.map((l) => ({ ...l })) }
              : { ...localItem, links: localItem.links.map((l) => ({ ...l })) }
          );
        } else {
          newLocalClaims.push({ ...localItem, links: localItem.links.map((l) => ({ ...l })) });
        }
        keptClaimIds.add(localItem.id);
      }

      for (const serverItem of resClaims) {
        if (!submittedClaimIds.has(serverItem.id) && !keptClaimIds.has(serverItem.id)) {
          newLocalClaims.push({ ...serverItem, links: serverItem.links.map((l) => ({ ...l })) });
        }
      }
      localClaims.value = newLocalClaims;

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

    let cleanedTimeline = 0;
    for (const t of localTimeline.value) {
      if (t.evidence_ids.includes(id)) {
        t.evidence_ids = t.evidence_ids.filter((eid) => eid !== id);
        cleanedTimeline++;
      }
    }

    let cleanedClaims = 0;
    for (const c of localClaims.value) {
      const origCount = c.links.length;
      c.links = c.links.filter((l) => l.evidence_id !== id);
      if (c.links.length < origCount) {
        cleanedClaims++;
      }
    }

    if (cleanedTimeline > 0 || cleanedClaims > 0) {
      notice.value = '已移除证据项，并同步清除了时间线与主张中的对应关联引用。';
    }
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

  // Timeline mutations
  function addTimeline(item?: Partial<TimelineEvent>): boolean {
    if (localTimeline.value.length >= 100) {
      saveError.value = '时间线事件最多支持100项。';
      return false;
    }
    const newItem: TimelineEvent = {
      id: generateUuid(uuidGen),
      title: item?.title || '',
      happened_on: item?.happened_on !== undefined ? item.happened_on : null,
      notes: item?.notes || '',
      evidence_ids: item?.evidence_ids ? [...item.evidence_ids] : [],
      confirmed: Boolean(item?.confirmed),
    };
    localTimeline.value.push(newItem);
    return true;
  }

  function updateTimeline(id: string, updates: Partial<TimelineEvent>): void {
    const index = localTimeline.value.findIndex((t) => t.id === id);
    const existing = localTimeline.value[index];
    if (index !== -1 && existing) {
      localTimeline.value[index] = {
        id: existing.id,
        title: updates.title !== undefined ? updates.title : existing.title,
        happened_on: updates.happened_on !== undefined ? updates.happened_on : existing.happened_on,
        notes: updates.notes !== undefined ? updates.notes : existing.notes,
        evidence_ids: updates.evidence_ids !== undefined ? [...updates.evidence_ids] : [...existing.evidence_ids],
        confirmed: updates.confirmed !== undefined ? Boolean(updates.confirmed) : existing.confirmed,
      };
    }
  }

  function removeTimeline(id: string): void {
    localTimeline.value = localTimeline.value.filter((t) => t.id !== id);
  }

  function toggleTimelineConfirmed(id: string): void {
    const item = localTimeline.value.find((t) => t.id === id);
    if (item) {
      item.confirmed = !item.confirmed;
    }
  }

  function toggleTimelineEvidence(timelineId: string, evidenceId: string): void {
    const item = localTimeline.value.find((t) => t.id === timelineId);
    if (item) {
      if (item.evidence_ids.includes(evidenceId)) {
        item.evidence_ids = item.evidence_ids.filter((eid) => eid !== evidenceId);
      } else {
        if (item.evidence_ids.length >= 50) {
          saveError.value = '时间线单项事件关联证据已达上限（最多50项）。';
          return;
        }
        item.evidence_ids.push(evidenceId);
      }
    }
  }

  // Claim mutations
  function addClaim(item?: Partial<ClaimItem>): boolean {
    if (localClaims.value.length >= 30) {
      saveError.value = '主张项最多支持30项。';
      return false;
    }
    const newItem: ClaimItem = {
      id: generateUuid(uuidGen),
      title: item?.title || '',
      gaps: item?.gaps || '',
      links: item?.links ? item.links.map((l) => ({ ...l })) : [],
    };
    localClaims.value.push(newItem);
    return true;
  }

  function updateClaim(id: string, updates: Partial<ClaimItem>): void {
    const index = localClaims.value.findIndex((c) => c.id === id);
    const existing = localClaims.value[index];
    if (index !== -1 && existing) {
      localClaims.value[index] = {
        id: existing.id,
        title: updates.title !== undefined ? updates.title : existing.title,
        gaps: updates.gaps !== undefined ? updates.gaps : existing.gaps,
        links: updates.links !== undefined ? updates.links.map((l) => ({ ...l })) : existing.links.map((l) => ({ ...l })),
      };
    }
  }

  function removeClaim(id: string): void {
    localClaims.value = localClaims.value.filter((c) => c.id !== id);
  }

  function addClaimLink(claimId: string, link: { evidence_id: string; relation?: ClaimRelation; locator?: string }): boolean {
    const claim = localClaims.value.find((c) => c.id === claimId);
    if (!claim) return false;
    if (claim.links.length >= 50) {
      saveError.value = '单项主张关联证据最多支持50项。';
      return false;
    }
    if (claim.links.some((l) => l.evidence_id === link.evidence_id)) {
      saveError.value = '该主张中已关联过该证据项。';
      return false;
    }
    claim.links.push({
      evidence_id: link.evidence_id,
      relation: link.relation || 'supports',
      locator: link.locator || '',
    });
    return true;
  }

  function updateClaimLink(claimId: string, evidenceId: string, updates: Partial<ClaimLink>): void {
    const claim = localClaims.value.find((c) => c.id === claimId);
    if (!claim) return;
    const link = claim.links.find((l) => l.evidence_id === evidenceId);
    if (link) {
      if (updates.relation !== undefined) link.relation = updates.relation;
      if (updates.locator !== undefined) link.locator = updates.locator;
    }
  }

  function removeClaimLink(claimId: string, evidenceId: string): void {
    const claim = localClaims.value.find((c) => c.id === claimId);
    if (!claim) return;
    claim.links = claim.links.filter((l) => l.evidence_id !== evidenceId);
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
    handoffData.value = null;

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
      localEvidence.value = (workbenchData.value.evidence || []).map((e) => ({ ...e }));
      localReminders.value = (workbenchData.value.reminders || []).map((r) => ({ ...r }));
      localTimeline.value = (workbenchData.value.timeline || []).map((t) => ({
        ...t,
        evidence_ids: [...t.evidence_ids],
      }));
      localClaims.value = (workbenchData.value.claims || []).map((c) => ({
        ...c,
        links: c.links.map((l) => ({ ...l })),
      }));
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
    localTimeline.value = [];
    localClaims.value = [];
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
  };
}
