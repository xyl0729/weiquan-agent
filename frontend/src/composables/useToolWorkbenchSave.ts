import { ref, computed } from 'vue';
import { getWorkbench, createWorkbenchVersion } from '@/api/workbench';
import type { DocumentVersionItem, DocumentVersionMetadata } from '@/api/workbench-types';

export const SAVE_SUCCESS_NOTICE =
  '已保存至当前咨询工作台「已保存文书与分析」（版本已固化）；可在当前咨询中说“根据已保存的稿件继续修改”。内容仍需核对。';

export interface ToolWorkbenchSaveOptions {
  sessionId: () => string | null | undefined;
  identity: () => string;
  userId: () => string | null | undefined;
  generation: () => number;
  onLoginRequest?: () => void;
}

export interface SaveToolVersionParams {
  title: string;
  body: string;
  metadata?: DocumentVersionMetadata | null;
  fingerprint?: string;
  isUserTitle?: boolean;
}

export interface SavedContextMarker {
  fingerprint: string;
  sessionId: string;
  identity: string;
  userId: string | null | undefined;
  generation: number;
}

export function createToolWorkbenchSave(options: ToolWorkbenchSaveOptions) {
  const saveBusy = ref(false);
  const saveError = ref('');
  const saveNotice = ref('');
  const lastSavedContext = ref<SavedContextMarker | null>(null);

  let epoch = 0;
  let activeController: AbortController | null = null;

  function matchesCurrentContext(marker: SavedContextMarker | null): boolean {
    if (!marker) return false;
    const currentSid = options.sessionId();
    const currentIdent = options.identity();
    const currentUserId = options.userId();
    const currentGen = options.generation();

    return (
      Boolean(currentSid) &&
      currentSid === marker.sessionId &&
      currentIdent === marker.identity &&
      currentUserId === marker.userId &&
      currentGen === marker.generation
    );
  }

  const lastSavedFingerprint = computed<string | null>(() => {
    if (matchesCurrentContext(lastSavedContext.value)) {
      return lastSavedContext.value!.fingerprint;
    }
    return null;
  });

  function isSavedAndClean(currentFingerprint?: string | null): boolean {
    if (!lastSavedContext.value) return false;
    if (!currentFingerprint) return false;
    if (lastSavedContext.value.fingerprint !== currentFingerprint) return false;
    return matchesCurrentContext(lastSavedContext.value);
  }

  function markSaved(fingerprint: string) {
    const currentSid = options.sessionId();
    const currentIdent = options.identity();
    const currentUserId = options.userId();
    const currentGen = options.generation();

    if (!currentSid) {
      lastSavedContext.value = null;
      return;
    }

    lastSavedContext.value = {
      fingerprint,
      sessionId: currentSid,
      identity: currentIdent,
      userId: currentUserId,
      generation: currentGen,
    };
  }

  function resetSaveState() {
    epoch++;
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
    saveBusy.value = false;
    saveError.value = '';
    saveNotice.value = '';
    lastSavedContext.value = null;
  }

  async function saveToolVersion(params: SaveToolVersionParams): Promise<boolean> {
    if (saveBusy.value) {
      return false;
    }

    saveError.value = '';
    saveNotice.value = '';

    const sid = options.sessionId();
    if (!sid) {
      saveError.value = '当前未关联咨询。切换前请先复制或下载当前内容，避免草稿丢失；请先在左侧选择或开启新咨询后再保存。';
      return false;
    }

    const ident = options.identity();
    if (ident !== 'account' && ident !== 'local') {
      saveError.value = '请先登录账号后再保存至咨询工作台。';
      options.onLoginRequest?.();
      return false;
    }

    const rawTitle = params.title.trim();
    if (!rawTitle) {
      saveError.value = '文书或分析标题不能为空。';
      return false;
    }

    if (params.isUserTitle && rawTitle.length > 80) {
      saveError.value = '文书标题不能超过 80 个字符，请精简后保存。';
      return false;
    }

    const trimmedTitle = params.isUserTitle ? rawTitle : rawTitle.slice(0, 80);

    const trimmedBody = params.body.trim();
    if (!trimmedBody) {
      saveError.value = '文书或分析正文不能为空。';
      return false;
    }

    if (trimmedBody.length > 12000) {
      saveError.value = `报告内容（共 ${trimmedBody.length} 字）超出工作台文书版本 12,000 字上限，无法完整保存至咨询。建议使用上方“下载”导出完整报告。`;
      return false;
    }

    const fingerprint = params.fingerprint ?? trimmedBody;
    if (isSavedAndClean(fingerprint)) {
      saveNotice.value = SAVE_SUCCESS_NOTICE;
      return true;
    }

    if (activeController) {
      activeController.abort();
      activeController = null;
    }

    const thisEpoch = ++epoch;
    const snapshotSid = sid;
    const snapshotIdentity = ident;
    const snapshotUserId = options.userId();
    const snapshotGen = options.generation();
    const controller = new AbortController();
    activeController = controller;

    saveBusy.value = true;

    try {
      const wb = await getWorkbench(snapshotSid, controller.signal);

      if (
        thisEpoch !== epoch ||
        controller.signal.aborted ||
        options.sessionId() !== snapshotSid ||
        options.identity() !== snapshotIdentity ||
        options.userId() !== snapshotUserId ||
        options.generation() !== snapshotGen
      ) {
        return false;
      }

      await createWorkbenchVersion(
        snapshotSid,
        {
          expected_latest_turn_id: wb.latest_turn_id,
          expected_revision: wb.revision,
          title: trimmedTitle,
          body: trimmedBody,
          ...(params.metadata ? { metadata: params.metadata } : {}),
        },
        controller.signal
      );

      if (
        thisEpoch !== epoch ||
        controller.signal.aborted ||
        options.sessionId() !== snapshotSid ||
        options.identity() !== snapshotIdentity ||
        options.userId() !== snapshotUserId ||
        options.generation() !== snapshotGen
      ) {
        return false;
      }

      saveNotice.value = SAVE_SUCCESS_NOTICE;
      lastSavedContext.value = {
        fingerprint,
        sessionId: snapshotSid,
        identity: snapshotIdentity,
        userId: snapshotUserId,
        generation: snapshotGen,
      };
      return true;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return false;
      }
      if (
        thisEpoch === epoch &&
        options.sessionId() === snapshotSid &&
        options.identity() === snapshotIdentity &&
        options.userId() === snapshotUserId &&
        options.generation() === snapshotGen
      ) {
        if (err?.status === 409 || err?.code === 'workbench_conflict') {
          saveError.value = '咨询工作台已被修改或案情已更新，保存冲突。内容已保留，请刷新核对后重试。';
        } else if (
          err?.code === 'version_limit_exceeded' ||
          err?.code === 'version_limit'
        ) {
          saveError.value = '当前咨询文书与分析版本已达上限（最多20份），无法再创建新版本。建议先下载导出。';
        } else if (err?.code === 'workbench_size_limit') {
          saveError.value =
            err?.userMessage ||
            '案件工作台文字总量已达到上限（400,000字），请先下载保管已有版本并缩短本次内容；原记录未改变。';
        } else if (err?.status === 422) {
          saveError.value =
            err?.userMessage ||
            err?.message ||
            '提交的内容未通过格式或架构核对，请检查后重试。';
        } else {
          saveError.value =
            err?.userMessage ||
            err?.message ||
            '保存到咨询工作台失败，请稍后重试。';
        }
      }
      return false;
    } finally {
      if (thisEpoch === epoch) {
        saveBusy.value = false;
        activeController = null;
      }
    }
  }

  async function saveWorkbenchVersion(
    params: SaveToolVersionParams
  ): Promise<{ ok: boolean; error?: string; notice?: string }> {
    const ok = await saveToolVersion(params);
    return {
      ok,
      error: saveError.value,
      notice: saveNotice.value,
    };
  }

  return {
    saveBusy,
    saveError,
    saveNotice,
    busy: saveBusy,
    error: saveError,
    notice: saveNotice,
    lastSavedFingerprint,
    lastSavedContext,
    isSavedAndClean,
    markSaved,
    resetSaveState,
    saveToolVersion,
    saveWorkbenchVersion,
  };
}
