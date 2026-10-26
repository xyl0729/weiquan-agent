import { ref, computed, watch, type Ref, type ComputedRef } from 'vue';
import type { ConsultationState } from './useConsultation';
import type { WorkbenchResponse } from '@/api/workbench-types';
import {
  getWorkbenchTablesZip as defaultGetWorkbenchTablesZip,
  type WorkbenchTableExportParams,
  type WorkbenchTableExportResult,
} from '@/api/workbench-export';

export function defaultDownloadAdapter(blob: Blob, filename: string): void {
  if (typeof window === 'undefined' || !window.URL || !window.document) return;
  const url = window.URL.createObjectURL(blob);
  const a = window.document.createElement('a');
  a.href = url;
  a.download = filename;
  try {
    window.document.body.appendChild(a);
    a.click();
  } finally {
    if (a.parentNode) {
      a.parentNode.removeChild(a);
    }
    window.URL.revokeObjectURL(url);
  }
}

export interface WorkbenchTableExportContext {
  workbenchData: Ref<WorkbenchResponse | null> | ComputedRef<WorkbenchResponse | null>;
  isDirty: Ref<boolean> | ComputedRef<boolean>;
  redact?: Ref<boolean>;
  handoffRedact?: Ref<boolean>;
}

export interface WorkbenchTableExportOptions {
  downloadAdapter?: (blob: Blob, filename: string) => void;
  client?: {
    getWorkbenchTablesZip: (
      sessionId: string,
      params: WorkbenchTableExportParams,
      signal?: AbortSignal
    ) => Promise<WorkbenchTableExportResult>;
  };
}

export function createWorkbenchTableExport(
  session: ConsultationState,
  workbenchContext: WorkbenchTableExportContext,
  options?: WorkbenchTableExportOptions
) {
  const downloadAdapter = options?.downloadAdapter || defaultDownloadAdapter;
  const client = options?.client || { getWorkbenchTablesZip: defaultGetWorkbenchTablesZip };

  const { workbenchData, isDirty } = workbenchContext;
  const redactRef = workbenchContext.redact ?? workbenchContext.handoffRedact;

  const exporting = ref(false);
  const exportError = ref<string | null>(null);
  const exportNotice = ref<string | null>(null);

  let epoch = 0;
  let activeController: AbortController | null = null;
  let isDisposed = false;

  function getActualLatestTurnId(): string | null {
    const turns = session.turns?.value;
    if (!Array.isArray(turns) || turns.length === 0) return null;
    const lastTurn = turns[turns.length - 1];
    return (lastTurn as any)?.turn_id ?? (lastTurn as any)?.response?.turn_id ?? null;
  }

  function getCurrentRedact(): boolean {
    return redactRef ? Boolean(redactRef.value) : true;
  }

  const canExport = computed(() => {
    if (isDisposed) return false;
    if (exporting.value) return false;
    if (isDirty.value) return false;
    if (!session.sessionId?.value) return false;
    const identity = session.identity?.value;
    if (identity !== 'account' && identity !== 'local') return false;

    const wb = workbenchData.value;
    if (!wb || wb.latest_turn_id == null || typeof wb.revision !== 'number') return false;

    const actualTurn = getActualLatestTurnId();
    if (actualTurn && wb.latest_turn_id && actualTurn !== wb.latest_turn_id) {
      return false;
    }
    return true;
  });

  function cancelAndReset(clearFeedback = false) {
    epoch++;
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
    exporting.value = false;
    if (clearFeedback) {
      exportError.value = null;
      exportNotice.value = null;
    }
  }

  // Reactive watchers to cancel late responses on context changes
  if (typeof watch === 'function') {
    watch(
      [
        () => session.sessionId?.value,
        () => session.identity?.value,
        () => session.account?.value?.user?.id,
        () => getActualLatestTurnId(),
        () => workbenchData.value?.latest_turn_id,
        () => workbenchData.value?.revision,
        () => (redactRef ? redactRef.value : true),
        () => isDirty.value,
      ],
      () => {
        cancelAndReset(true);
      },
      { flush: 'sync' }
    );
  }

  async function exportTablesZip(): Promise<boolean> {
    if (isDisposed) return false;

    // Double click guard
    if (exporting.value) {
      return false;
    }

    // Dirty guard
    if (isDirty.value) {
      exportError.value = '工作台存在未保存修改，请先去对应标签页保存后再下载表格。';
      exportNotice.value = null;
      return false;
    }

    const currentSid = session.sessionId?.value;
    if (!currentSid) {
      exportError.value = '会话未就绪，无法导出。';
      exportNotice.value = null;
      return false;
    }

    const wb = workbenchData.value;
    if (!wb || wb.latest_turn_id == null || typeof wb.revision !== 'number') {
      exportError.value = '工作台数据未就绪，请先刷新。';
      exportNotice.value = null;
      return false;
    }

    const actualTurn = getActualLatestTurnId();
    if (actualTurn && wb.latest_turn_id && actualTurn !== wb.latest_turn_id) {
      exportError.value = '案件已有新进展，工作台基线已过期，请先刷新核对后再下载。';
      exportNotice.value = null;
      return false;
    }

    // Capture context snapshot
    const thisEpoch = ++epoch;
    const capturedSessionId = currentSid;
    const capturedIdentity = session.identity?.value;
    const capturedUserId = session.account?.value?.user?.id ?? null;
    const capturedActualTurnId = actualTurn;
    const capturedBaselineTurnId = wb.latest_turn_id;
    const capturedRevision = wb.revision;
    const capturedRedact = getCurrentRedact();

    if (activeController) {
      activeController.abort();
    }
    const controller = new AbortController();
    activeController = controller;

    exporting.value = true;
    exportError.value = null;
    exportNotice.value = null;

    function isContextValid(): boolean {
      if (isDisposed) return false;
      if (thisEpoch !== epoch) return false;
      if (isDirty.value) return false;
      if (session.sessionId?.value !== capturedSessionId) return false;
      if (session.identity?.value !== capturedIdentity) return false;
      if ((session.account?.value?.user?.id ?? null) !== capturedUserId) return false;
      if (getActualLatestTurnId() !== capturedActualTurnId) return false;
      if (workbenchData.value?.latest_turn_id !== capturedBaselineTurnId) return false;
      if (workbenchData.value?.revision !== capturedRevision) return false;
      if (getCurrentRedact() !== capturedRedact) return false;
      return true;
    }

    try {
      const result = await client.getWorkbenchTablesZip(
        capturedSessionId,
        {
          expected_latest_turn_id: capturedBaselineTurnId,
          expected_revision: capturedRevision,
          redact: capturedRedact,
        },
        controller.signal
      );

      if (!isContextValid()) {
        return false;
      }

      downloadAdapter(result.blob, result.filename);
      exportNotice.value = '已下载表格压缩包。';
      return true;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return false;
      }
      if (!isContextValid()) {
        return false;
      }
      exportError.value = err?.userMessage || err?.message || '下载表格失败，请稍后重试。';
      return false;
    } finally {
      if (activeController === controller) {
        activeController = null;
      }
      if (thisEpoch === epoch) {
        exporting.value = false;
      }
    }
  }

  function dispose() {
    isDisposed = true;
    cancelAndReset(true);
  }

  return {
    exporting,
    exportError,
    exportNotice,
    canExport,
    exportTablesZip,
    dispose,
  };
}

export const useWorkbenchTableExport = createWorkbenchTableExport;
