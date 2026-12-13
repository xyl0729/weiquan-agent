import { computed, ref, watch } from 'vue';
import { isAiConsultation, labelAiText } from '@/utils/aiLabeling';
import { DOCUMENT_EXPORT_REVIEW_NOTICE } from '@/composables/useDocumentExportReview';
import type { ConsultationState } from '@/composables/useConsultation';
import * as network from '@/api/client';
import { downloadBlob } from '@/utils/download';
import type {
  LetterResponse,
  SaveLetterRequest,
  SavedLetter,
} from '@/api/types';

export interface LetterDraftClient {
  getSessionLetter(sessionId: string, planTurnId?: string | null): Promise<LetterResponse>;
  saveSessionLetter(sessionId: string, payload: SaveLetterRequest): Promise<LetterResponse>;
}

export interface LetterDraftOptions {
  downloadAdapter?: (blob: Blob, filename: string) => void;
  clipboardAdapter?: (text: string) => Promise<boolean>;
  uuidGenerator?: () => string;
}

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function generateSafeTxtFilename(customGenerator?: () => string): string {
  if (customGenerator) {
    const custom = customGenerator();
    if (UUID_PATTERN.test(custom)) {
      return `letter-${custom}.txt`;
    }
  }
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `letter-${crypto.randomUUID()}.txt`;
  }
  const s = 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
  return `letter-${s}.txt`;
}

export function defaultDownloadAdapter(blob: Blob, filename: string): void {
  downloadBlob(blob, filename);
}

export async function defaultClipboardAdapter(text: string): Promise<boolean> {
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    await navigator.clipboard.writeText(text);
    return true;
  }
  return false;
}

export function createLetterDraft(
  session: ConsultationState,
  client: LetterDraftClient = network as any,
  options: LetterDraftOptions = {}
) {
  // State
  const letterData = ref<LetterResponse | null>(null);
  const letterLoading = ref(false);
  const letterError = ref('');
  const letterSaving = ref(false);
  const saveError = ref('');
  const saveNotice = ref('');
  const selectedPlanTurnId = ref<string | null>(null);

  // Local editing buffers
  const localTitle = ref('');
  const localBody = ref('');
  const serverTitle = ref('');
  const serverBody = ref('');
  const previewMode = ref(false);

  // Request isolation counters
  let currentLoadId = 0;
  let currentSaveId = 0;

  // Computed properties
  const isDirty = computed(() => {
    if (!letterData.value?.draft) return false;
    return localTitle.value !== serverTitle.value || localBody.value !== serverBody.value;
  });

  const isHistorical = computed(() => {
    return Boolean(letterData.value?.draft && !letterData.value?.is_current);
  });

  const isSeed = computed(() => {
    const draft = letterData.value?.draft;
    return Boolean(draft && draft.revision === 0 && draft.updated_at === null);
  });

  const hasDraft = computed(() => Boolean(letterData.value?.draft));

  const hasPlan = computed(() => Boolean(letterData.value?.plan_turn_id));

  const unavailableReason = computed(() => letterData.value?.unavailable_reason ?? null);

  const savedDrafts = computed<SavedLetter[]>(() => letterData.value?.saved_drafts ?? []);

  const sourceText = computed(() => letterData.value?.source_text ?? null);

  const requiredBeforeSend = computed<string[]>(() => letterData.value?.required_before_send ?? []);
  const aiGenerated = computed(() => isAiConsultation(
    session.turns.value.find(turn => turn.response.turn_id === letterData.value?.plan_turn_id)?.response,
  ));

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

  function isLoadContextValid(ctx: {
    id: number;
    identity: string;
    userId: string | null;
    sessionId: string;
    latestTurnId: string | null;
    planTurnId: string | null;
  }): boolean {
    return (
      ctx.id === currentLoadId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId &&
      getLatestTurnId() === ctx.latestTurnId &&
      getPlanTurnId() === ctx.planTurnId
    );
  }

  function isSaveContextValid(ctx: {
    id: number;
    identity: string;
    userId: string | null;
    sessionId: string;
    latestTurnId: string | null;
    planTurnId: string | null;
    targetPlanTurnId: string | null;
  }): boolean {
    return (
      ctx.id === currentSaveId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId &&
      getLatestTurnId() === ctx.latestTurnId &&
      getPlanTurnId() === ctx.planTurnId &&
      (selectedPlanTurnId.value === ctx.targetPlanTurnId ||
        (ctx.targetPlanTurnId === getPlanTurnId() && selectedPlanTurnId.value === null))
    );
  }

  async function loadLetter(sessionId: string, planTurnId: string | null = null) {
    const ctx = {
      id: ++currentLoadId,
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId,
      latestTurnId: getLatestTurnId(),
      planTurnId: getPlanTurnId(),
    };

    if (planTurnId !== selectedPlanTurnId.value) {
      currentSaveId++;
      letterSaving.value = false;
    }

    selectedPlanTurnId.value = planTurnId;
    letterLoading.value = true;
    letterError.value = '';
    saveError.value = '';
    saveNotice.value = '';

    // Capture dirty state and buffers before the async fetch begins
    const wasDirtyBefore = isDirty.value;
    const preLoadLocalTitle = localTitle.value;
    const preLoadLocalBody = localBody.value;

    try {
      const res = await client.getSessionLetter(sessionId, planTurnId);
      if (!isLoadContextValid(ctx)) return res;

      const isRefreshingSameDraft =
        letterData.value !== null &&
        letterData.value.plan_turn_id === res.plan_turn_id &&
        selectedPlanTurnId.value === planTurnId;

      const userTypedDuringLoad =
        localTitle.value !== preLoadLocalTitle || localBody.value !== preLoadLocalBody;
      const shouldPreserveLocal = isRefreshingSameDraft && (wasDirtyBefore || userTypedDuringLoad);

      letterData.value = res;

      if (res.draft) {
        serverTitle.value = res.draft.title;
        serverBody.value = res.draft.body;

        // If refreshing the same draft with dirty edits or new typing during load, preserve local
        if (!shouldPreserveLocal) {
          localTitle.value = res.draft.title;
          localBody.value = res.draft.body;
        }
      } else {
        serverTitle.value = '';
        serverBody.value = '';
        localTitle.value = '';
        localBody.value = '';
      }
      return res;
    } catch (err: any) {
      if (isLoadContextValid(ctx)) {
        letterError.value =
          err?.userMessage || err?.message || '加载协商文书失败，请稍后重试。';
      }
      throw err;
    } finally {
      if (isLoadContextValid(ctx)) {
        letterLoading.value = false;
      }
    }
  }

  async function retryLoad() {
    const sid = session.sessionId.value;
    if (!sid) return;
    await loadLetter(sid, selectedPlanTurnId.value);
  }

  async function selectDraft(planTurnId: string | null) {
    const sid = session.sessionId.value;
    if (!sid) return;
    if (planTurnId === selectedPlanTurnId.value) return;
    currentSaveId++;
    letterSaving.value = false;
    await loadLetter(sid, planTurnId);
  }

  async function saveLetter() {
    const sid = session.sessionId.value;
    if (!sid) throw new Error('当前无可用的咨询');
    if (!letterData.value || !letterData.value.plan_turn_id) {
      throw new Error('当前咨询暂无适用方案，无法保存文书');
    }
    if (!letterData.value.is_current) {
      throw new Error('历史文书草稿不可保存');
    }
    if (!letterData.value.draft) {
      throw new Error('暂无可保存的文书草稿');
    }

    const sendingTitle = localTitle.value.trim();
    const sendingBody = localBody.value;

    if (!sendingTitle) {
      throw new Error('文书标题不能为空');
    }
    if (sendingTitle.length > 80) {
      throw new Error('文书标题不能超过80字');
    }
    if (!sendingBody.trim()) {
      throw new Error('文书正文不能为空');
    }
    if (sendingBody.length > 12000) {
      throw new Error('文书正文不能超过12000字');
    }

    const targetPlanTurnId = letterData.value.plan_turn_id;
    const ctx = {
      id: ++currentSaveId,
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId: sid,
      latestTurnId: getLatestTurnId(),
      planTurnId: getPlanTurnId(),
      targetPlanTurnId,
    };

    letterSaving.value = true;
    saveError.value = '';
    saveNotice.value = '';

    try {
      const res = await client.saveSessionLetter(sid, {
        expected_latest_turn_id: letterData.value.latest_turn_id,
        plan_turn_id: letterData.value.plan_turn_id,
        expected_revision: letterData.value.draft.revision,
        title: sendingTitle,
        body: sendingBody,
      });

      if (!isSaveContextValid(ctx)) return res;

      // Update letterData with returned PATCH response without making a secondary GET!
      letterData.value = res;

      if (res.draft) {
        // Only mark clean if user hasn't typed anything new during save
        if (localTitle.value.trim() === sendingTitle) {
          localTitle.value = res.draft.title;
          serverTitle.value = res.draft.title;
        } else {
          serverTitle.value = res.draft.title;
        }

        if (localBody.value === sendingBody) {
          localBody.value = res.draft.body;
          serverBody.value = res.draft.body;
        } else {
          serverBody.value = res.draft.body;
        }
      }

      saveNotice.value = '文书草稿已保存。';
      return res;
    } catch (err: any) {
      if (isSaveContextValid(ctx)) {
        let errMsg =
          err?.userMessage || err?.message || '保存文书草稿失败，请刷新核对后重试。';
        if (err?.status === 409 || /已更新|冲突|修改/.test(errMsg)) {
          errMsg = '文书已被修改或案情已更新，请刷新核对后重试。';
        }
        saveError.value = errMsg;
      }
      throw err;
    } finally {
      if (ctx.id === currentSaveId) {
        letterSaving.value = false;
      }
    }
  }

  function discardEdits() {
    localTitle.value = serverTitle.value;
    localBody.value = serverBody.value;
    saveError.value = '';
  }

  async function copyBody(): Promise<boolean> {
    const parts = [localBody.value];
    if (isHistorical.value) parts.push('【历史草稿，尚未按新案情核对】');
    if (isDirty.value) parts.push('【注：当前包含未保存的本地修改】');
    if (letterData.value?.required_before_send?.length) {
      parts.push('发送前核对事项：\n' + letterData.value.required_before_send.map(item => `- ${item}`).join('\n'));
    }
    parts.push(DOCUMENT_EXPORT_REVIEW_NOTICE);
    const textToCopy = parts.join('\n\n');
    const adapter = options.clipboardAdapter || defaultClipboardAdapter;
    return await adapter(aiGenerated.value ? labelAiText(textToCopy, localBody.value) : textToCopy);
  }

  function downloadTxt(): void {
    const lines: string[] = [];
    lines.push('【协商草稿，发送前请核对】');
    if (isHistorical.value) {
      lines.push('【历史草稿，尚未按新案情核对】');
    }
    if (isDirty.value) {
      lines.push('【注：当前包含未保存的本地修改】');
    }
    lines.push('');
    lines.push(`文书标题：${localTitle.value}`);
    lines.push('');
    lines.push('文书正文：');
    lines.push(localBody.value);

    if (letterData.value?.required_before_send?.length) {
      lines.push('');
      lines.push('发送前核对事项：');
      for (const item of letterData.value.required_before_send) {
        lines.push(`- ${item}`);
      }
    }

    lines.push('');
    lines.push(DOCUMENT_EXPORT_REVIEW_NOTICE);
    const fullContent = lines.join('\n');
    const safeFilename = generateSafeTxtFilename(options.uuidGenerator);
    const blob = new Blob([aiGenerated.value ? labelAiText(fullContent, localBody.value) : fullContent], { type: 'text/plain;charset=utf-8' });
    const adapter = options.downloadAdapter || defaultDownloadAdapter;
    adapter(blob, safeFilename);
  }

  function resetAll() {
    currentLoadId++;
    currentSaveId++;
    letterData.value = null;
    letterLoading.value = false;
    letterError.value = '';
    letterSaving.value = false;
    saveError.value = '';
    saveNotice.value = '';
    selectedPlanTurnId.value = null;
    localTitle.value = '';
    localBody.value = '';
    serverTitle.value = '';
    serverBody.value = '';
    previewMode.value = false;
  }

  // Switch session / identity / account / latestResponse / plan clears state synchronously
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
    letterData,
    letterLoading,
    letterError,
    letterSaving,
    saveError,
    saveNotice,
    selectedPlanTurnId,
    localTitle,
    localBody,
    serverTitle,
    serverBody,
    previewMode,
    isDirty,
    isHistorical,
    isSeed,
    hasDraft,
    hasPlan,
    unavailableReason,
    savedDrafts,
    sourceText,
    requiredBeforeSend,
    loadLetter,
    retryLoad,
    selectDraft,
    saveLetter,
    discardEdits,
    copyBody,
    downloadTxt,
    resetAll,
  };
}

export type LetterDraftState = ReturnType<typeof createLetterDraft>;
