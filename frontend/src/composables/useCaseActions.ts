import { computed, reactive, ref, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import * as network from '@/api/client';
import type {
  ActionItem,
  ActionStatus,
  SessionActionsResponse,
  SessionExportResponse,
  UpdateActionRequest,
} from '@/api/types';

export interface CaseActionsClient {
  getSessionActions(sessionId: string): Promise<SessionActionsResponse>;
  updateSessionAction(sessionId: string, payload: UpdateActionRequest): Promise<SessionActionsResponse>;
  getSessionExport(sessionId: string): Promise<SessionExportResponse>;
}

export interface CaseActionsOptions {
  downloadAdapter?: (blob: Blob, safeFilename: string) => void;
}

export interface LocalActionEdit {
  status: ActionStatus;
  notes: string;
  modified: boolean;
}

export function sanitizeExportFilename(filename: string, fallbackSessionId: string): string {
  const trimmed = (filename || '').trim();
  // Safe ASCII pattern: letters, numbers, dash, underscore, dot. Must end with .md, no path separators
  if (/^[a-zA-Z0-9_-]+\\.md$/.test(trimmed) && !trimmed.includes('/') && !trimmed.includes('\\')) {
    return trimmed;
  }
  return `weiquan-case-${fallbackSessionId}.md`;
}

export function defaultDownloadAdapter(blob: Blob, filename: string): void {
  if (typeof window === 'undefined' || !window.URL || !window.document) {
    return;
  }
  const url = window.URL.createObjectURL(blob);
  const a = window.document.createElement('a');
  a.href = url;
  a.download = filename;
  window.document.body.appendChild(a);
  a.click();
  window.document.body.removeChild(a);
  window.URL.revokeObjectURL(url);
}

export function createCaseActions(
  session: ConsultationState,
  client: CaseActionsClient = network as any,
  options: CaseActionsOptions = {}
) {
  // Actions state
  const actionsData = ref<SessionActionsResponse | null>(null);
  const actionsLoading = ref(false);
  const actionsError = ref('');
  const actionsSavingOrder = ref<number | null>(null);
  const actionsSaveNotice = ref('');

  // Local unsaved edits per order
  const localEdits = reactive<Record<number, LocalActionEdit>>({});

  // Export state
  const exportData = ref<SessionExportResponse | null>(null);
  const exportLoading = ref(false);
  const exportError = ref('');

  // Request isolation counters
  let currentActionLoadId = 0;
  let currentActionSaveId = 0;
  let currentExportLoadId = 0;

  const hasApplicablePlan = computed(() => {
    return Boolean(actionsData.value?.plan_turn_id) && (actionsData.value?.actions.length ?? 0) > 0;
  });

  const unavailableReason = computed(() => {
    return actionsData.value?.unavailable_reason ?? null;
  });

  const actionsList = computed<ActionItem[]>(() => {
    return actionsData.value?.actions ?? [];
  });

  function getLatestTurnId(): string | null {
    return session.latestResponse?.value?.turn_id ?? session.turns.value?.at(-1)?.response?.turn_id ?? null;
  }

  function getPlanTurnId(): string | null {
    if (session.latestPlan?.value?.turn_id) {
      return session.latestPlan.value.turn_id;
    }
    const turns = session.turns.value || [];
    for (let i = turns.length - 1; i >= 0; i--) {
      const resp = turns[i]?.response;
      if (resp && (resp.plan || resp.verdict)) {
        return resp.turn_id ?? null;
      }
    }
    return null;
  }

  function isActionContextValid(ctx: {
    identity: string;
    userId: string | null;
    sessionId: string;
    latestTurnId: string | null;
    planTurnId: string | null;
    id: number;
  }) {
    return (
      ctx.id === currentActionLoadId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId &&
      getLatestTurnId() === ctx.latestTurnId &&
      getPlanTurnId() === ctx.planTurnId
    );
  }

  function isActionSaveContextValid(ctx: {
    identity: string;
    userId: string | null;
    sessionId: string;
    latestTurnId: string | null;
    planTurnId: string | null;
    id: number;
  }) {
    return (
      ctx.id === currentActionSaveId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId &&
      getLatestTurnId() === ctx.latestTurnId &&
      getPlanTurnId() === ctx.planTurnId
    );
  }

  function isExportContextValid(ctx: {
    identity: string;
    userId: string | null;
    sessionId: string;
    latestTurnId: string | null;
    planTurnId: string | null;
    id: number;
  }) {
    return (
      ctx.id === currentExportLoadId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId &&
      getLatestTurnId() === ctx.latestTurnId &&
      getPlanTurnId() === ctx.planTurnId
    );
  }

  async function loadActions(sessionId: string) {
    const ctx = {
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId,
      latestTurnId: getLatestTurnId(),
      planTurnId: getPlanTurnId(),
      id: ++currentActionLoadId,
    };
    actionsLoading.value = true;
    actionsError.value = '';
    actionsSaveNotice.value = '';

    try {
      const res = await client.getSessionActions(sessionId);
      if (!isActionContextValid(ctx)) return res;

      actionsData.value = res;

      // Reconcile local edits: retain user modifications if already modified
      if (res.actions) {
        for (const item of res.actions) {
          const existing = localEdits[item.order];
          if (!existing || !existing.modified) {
            localEdits[item.order] = {
              status: item.status,
              notes: item.notes,
              modified: false,
            };
          }
        }
      }
      return res;
    } catch (err: any) {
      if (isActionContextValid(ctx)) {
        actionsError.value = err?.userMessage || err?.message || '加载行动记录失败，请稍后重试。';
      }
      throw err;
    } finally {
      if (isActionContextValid(ctx)) {
        actionsLoading.value = false;
      }
    }
  }

  function editAction(order: number, updates: { status?: ActionStatus; notes?: string }) {
    const item = actionsData.value?.actions.find((a) => a.order === order);
    const existing = localEdits[order] || {
      status: item?.status ?? 'pending',
      notes: item?.notes ?? '',
      modified: false,
    };

    localEdits[order] = {
      status: updates.status !== undefined ? updates.status : existing.status,
      notes: updates.notes !== undefined ? updates.notes : existing.notes,
      modified: true,
    };
  }

  async function saveAction(order: number) {
    const sid = session.sessionId.value;
    if (!sid) throw new Error('当前无可用咨询');
    if (!actionsData.value || !actionsData.value.plan_turn_id) {
      throw new Error('当前咨询暂无适用方案，无法保存办理记录');
    }
    const actionItem = actionsData.value.actions.find((a) => a.order === order);
    if (!actionItem) throw new Error(`未找到第 ${order} 步行动建议`);

    const currentEdit = localEdits[order];
    const targetStatus = currentEdit?.status ?? actionItem.status;
    const targetNotes = currentEdit?.notes ?? actionItem.notes;

    const ctx = {
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId: sid,
      latestTurnId: getLatestTurnId(),
      planTurnId: getPlanTurnId(),
      id: ++currentActionSaveId,
    };

    actionsSavingOrder.value = order;
    actionsError.value = '';
    actionsSaveNotice.value = '';

    try {
      const res = await client.updateSessionAction(sid, {
        expected_latest_turn_id: actionsData.value.latest_turn_id,
        plan_turn_id: actionsData.value.plan_turn_id,
        order,
        expected_revision: actionItem.revision,
        status: targetStatus,
        notes: targetNotes,
      });

      if (!isActionSaveContextValid(ctx)) return res;

      // Update actionsData with returned response
      actionsData.value = res;

      // Mark clean only if user hasn't edited further while save was in-flight
      const current = localEdits[order];
      if (current && current.status === targetStatus && current.notes === targetNotes) {
        current.modified = false;
      }

      // Re-fetch in background to refresh server state; if it fails, keep save as success
      try {
        const refreshed = await client.getSessionActions(sid);
        if (isActionSaveContextValid(ctx)) {
          actionsData.value = refreshed;
        }
      } catch {
        if (isActionSaveContextValid(ctx)) {
          actionsSaveNotice.value = '办理记录已成功保存，但刷新最新列表失败，可稍后重试。';
        }
      }

      return res;
    } catch (err: any) {
      if (isActionSaveContextValid(ctx)) {
        // Retain unsaved edit on 409 or any error!
        let errMsg = err?.userMessage || err?.message || '保存行动记录失败，请刷新核对后重试。';
        if (err?.status === 409 || /追问/.test(errMsg)) {
          errMsg = '办理记录已发生变更，请刷新核对后重试。';
        }
        actionsError.value = errMsg;
      }
      throw err;
    } finally {
      if (isActionSaveContextValid(ctx)) {
        actionsSavingOrder.value = null;
      }
    }
  }

  async function loadExport(sessionId: string) {
    const ctx = {
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId,
      latestTurnId: getLatestTurnId(),
      planTurnId: getPlanTurnId(),
      id: ++currentExportLoadId,
    };
    exportLoading.value = true;
    exportError.value = '';

    try {
      const res = await client.getSessionExport(sessionId);
      if (!isExportContextValid(ctx)) return res;
      exportData.value = res;
      return res;
    } catch (err: any) {
      if (isExportContextValid(ctx)) {
        exportError.value = err?.userMessage || err?.message || '获取案件摘要导出内容失败，请稍后重试。';
      }
      throw err;
    } finally {
      if (isExportContextValid(ctx)) {
        exportLoading.value = false;
      }
    }
  }

  function downloadCurrentExport(): void {
    if (!exportData.value || !exportData.value.content) {
      throw new Error('暂无可下载的案件摘要内容');
    }
    const sid = session.sessionId.value || exportData.value.session_id || 'case';
    const safeFilename = sanitizeExportFilename(exportData.value.filename, sid);
    const blob = new Blob([exportData.value.content], { type: 'text/markdown;charset=utf-8' });
    const adapter = options.downloadAdapter || defaultDownloadAdapter;
    adapter(blob, safeFilename);
  }

  function resetActions() {
    currentActionLoadId++;
    currentActionSaveId++;
    actionsData.value = null;
    actionsLoading.value = false;
    actionsError.value = '';
    actionsSavingOrder.value = null;
    actionsSaveNotice.value = '';
    for (const k of Object.keys(localEdits)) {
      delete localEdits[Number(k)];
    }
  }

  function resetExport() {
    currentExportLoadId++;
    exportData.value = null;
    exportLoading.value = false;
    exportError.value = '';
  }

  function resetAll() {
    resetActions();
    resetExport();
  }

  // Switch session / identity / account / latestResponse / plan clears sensitive staging and invalidates pending requests synchronously
  watch(
    () => [
      session.identity.value,
      session.account.value?.user?.id ?? null,
      session.sessionId.value,
      session.turns.value?.length ?? 0,
      session.turns.value?.map((t: any) => t.response?.turn_id).join(',') ?? '',
      getLatestTurnId(),
      getPlanTurnId(),
    ],
    () => {
      resetAll();
    },
    { flush: 'sync', deep: true }
  );

  return {
    actionsData,
    actionsLoading,
    actionsError,
    actionsSavingOrder,
    actionsSaveNotice,
    localEdits,
    hasApplicablePlan,
    unavailableReason,
    actionsList,
    exportData,
    exportLoading,
    exportError,
    loadActions,
    editAction,
    saveAction,
    loadExport,
    downloadCurrentExport,
    resetActions,
    resetExport,
    resetAll,
  };
}

export type CaseActionsState = ReturnType<typeof createCaseActions>;
