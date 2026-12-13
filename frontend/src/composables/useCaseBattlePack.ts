import { computed, getCurrentScope, onScopeDispose, ref, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import {
  fetchCaseBattlePack,
  fetchCaseEntitlement,
  type CaseEntitlement,
  type BattlePackResponse,
  type BattlePackScenarioInput,
  type FetchBattlePackOptions,
  type PlatformFilingChecklist,
  type PlatformId,
} from '@/api/battle-pack';
import { copyTextToClipboard } from '@/api/tools';
import { isAiDraft, labelAiText } from '@/utils/aiLabeling';
import {
  buildBattlePackDocxSpec,
  buildStructuredTableDocxBlob,
  generateSafeDocxFilename,
} from '@/utils/documentDocx';
import { downloadBlob } from '@/utils/download';

export type BattlePackCopyKind =
  | 'filing_field'
  | 'saved_document'
  | 'communication_draft'
  | 'rebuttal';

export interface BattlePackCopyOptions {
  fieldId?: string;
  isAiDraft?: boolean;
}

export interface CaseBattlePackOptions {
  fetchBattlePack?: (
    sessionId: string,
    options?: FetchBattlePackOptions
  ) => Promise<BattlePackResponse>;
  copyAdapter?: (text: string) => Promise<boolean>;
  downloadAdapter?: (blob: Blob, filename: string) => void;
  generation?: (() => unknown) | { value: unknown } | number;
  copyFeedbackMs?: number;
}

/**
 * Resolves final clipboard text with S0-3 AI labeling compliance:
 * - Pure deterministic rebuttal scripts are NEVER labeled as AI.
 * - Saved document snapshots are labeled if and only if `isAiDraft` (or marker) is true.
 * - Official filing checklist fields and deterministic communication summaries are labeled
 *   ONLY if the text itself carries an AI draft marker (`isAiDraft(rawText)`), so deterministic
 *   12315/court/labor templates are never polluted with false AI disclosures.
 */
export function resolveBattlePackCopyText(
  kind: BattlePackCopyKind,
  rawText: string,
  _pack?: Pick<BattlePackResponse, 'has_ai_content'> | null,
  options: BattlePackCopyOptions = {}
): string {
  if (!rawText) return '';
  if (kind === 'rebuttal') {
    return rawText;
  }
  if (kind === 'saved_document') {
    return options.isAiDraft || isAiDraft(rawText) ? labelAiText(rawText) : rawText;
  }
  // filing_field & communication_draft: server-assembled deterministic templates unless AI-marked
  return isAiDraft(rawText) ? labelAiText(rawText) : rawText;
}

export function pickDefaultPlatformId(
  checklists: readonly PlatformFilingChecklist[],
  preferred?: PlatformId | null
): PlatformId | null {
  if (!checklists.length) return null;
  if (preferred && checklists.some((item) => item.platform_id === preferred)) {
    return preferred;
  }
  const recommended = checklists.find((item) => item.recommended);
  return recommended?.platform_id ?? checklists[0]?.platform_id ?? null;
}

export function createCaseBattlePack(
  session: ConsultationState,
  options: CaseBattlePackOptions = {}
) {
  const fetcher = options.fetchBattlePack ?? fetchCaseBattlePack;
  const copyAdapter = options.copyAdapter ?? copyTextToClipboard;
  const downloadAdapter = options.downloadAdapter ?? downloadBlob;
  const copyFeedbackMs = options.copyFeedbackMs ?? 2000;

  const getGeneration = (): unknown => {
    const gen = options.generation;
    if (typeof gen === 'function') return gen();
    if (gen && typeof gen === 'object' && 'value' in gen) return gen.value;
    return gen ?? 0;
  };

  const pack = ref<BattlePackResponse | null>(null);
  const loading = ref(false);
  const error = ref('');
  const entitlement = ref<CaseEntitlement | null>(null);
  const packRequiresPass = ref(false);
  const selectedScenario = ref<BattlePackScenarioInput>('auto');
  const redact = ref(true);
  const activePlatformId = ref<PlatformId | null>(null);

  const copiedKey = ref<string | null>(null);
  const copyError = ref('');
  const exportNotice = ref('');
  const exportError = ref('');

  let requestSeq = 0;
  let activeController: AbortController | null = null;
  let entitlementController: AbortController | null = null;
  let copyTimer: ReturnType<typeof setTimeout> | null = null;

  const activeChecklist = computed<PlatformFilingChecklist | null>(() => {
    const list = pack.value?.filing_checklists ?? [];
    if (!list.length) return null;
    return (
      list.find((item) => item.platform_id === activePlatformId.value) ??
      list.find((item) => item.recommended) ??
      list[0] ??
      null
    );
  });

  function clearCopyFeedback(): void {
    if (copyTimer !== null) {
      clearTimeout(copyTimer);
      copyTimer = null;
    }
    copiedKey.value = null;
    copyError.value = '';
  }

  function clearExportFeedback(): void {
    exportNotice.value = '';
    exportError.value = '';
  }

  function abortInFlight(): void {
    requestSeq++;
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
  }

  async function loadEntitlement(): Promise<void> {
    entitlementController?.abort();
    const sid = session.sessionId.value;
    if (!sid || (session.identity.value !== 'account' && session.identity.value !== 'local')) return;

    const controller = new AbortController();
    entitlementController = controller;
    try {
      const status = await fetchCaseEntitlement(sid, { signal: controller.signal });
      if (!controller.signal.aborted) entitlement.value = status;
    } catch {
      if (!controller.signal.aborted) entitlement.value = null;
    } finally {
      if (entitlementController === controller) entitlementController = null;
    }
  }

  function resetAll(): void {
    abortInFlight();
    entitlementController?.abort();
    entitlementController = null;
    entitlement.value = null;
    packRequiresPass.value = false;
    clearCopyFeedback();
    clearExportFeedback();
    pack.value = null;
    loading.value = false;
    error.value = '';
    selectedScenario.value = 'auto';
    redact.value = true;
    activePlatformId.value = null;
  }

  async function loadBattlePack(overrides?: {
    scenario?: BattlePackScenarioInput;
    redact?: boolean;
  }): Promise<BattlePackResponse | null> {
    const targetSid = session.sessionId.value;
    const isAuthed =
      session.identity.value === 'account' || session.identity.value === 'local';

    if (!targetSid || !isAuthed) {
      abortInFlight();
      loading.value = false;
      pack.value = null;
      return null;
    }

    const nextScenario = overrides?.scenario ?? selectedScenario.value;
    const nextRedact = overrides?.redact ?? redact.value;
    selectedScenario.value = nextScenario;
    redact.value = nextRedact;

    // Fail-closed: clear any snapshot whose session, redaction state, or scenario no longer matches
    // the requested parameters so a failed request (e.g. 503) can never leave stale/unredacted data.
    if (
      pack.value &&
      (pack.value.session_id !== targetSid ||
        pack.value.redacted !== nextRedact ||
        pack.value.redaction_summary.redacted !== nextRedact ||
        pack.value.requested_scenario !== nextScenario)
    ) {
      pack.value = null;
      activePlatformId.value = null;
    }

    abortInFlight();
    clearCopyFeedback();
    clearExportFeedback();

    const thisSeq = requestSeq;
    const originalSessionId = targetSid;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalGeneration = getGeneration();

    const controller = new AbortController();
    activeController = controller;

    loading.value = true;
    error.value = '';
    packRequiresPass.value = false;

    const isStale = (): boolean =>
      thisSeq !== requestSeq ||
      controller.signal.aborted ||
      session.sessionId.value !== originalSessionId ||
      session.identity.value !== originalIdentity ||
      session.account.value?.user?.id !== originalUserId ||
      getGeneration() !== originalGeneration;

    try {
      const response = await fetcher(targetSid, {
        scenario: nextScenario,
        redact: nextRedact,
        signal: controller.signal,
      });

      if (isStale()) {
        return null;
      }

      if (response.session_id !== originalSessionId) {
        pack.value = null;
        activePlatformId.value = null;
        error.value = '返回的案件作战包与当前案件不一致，已拒绝展示。';
        return null;
      }

      if (
        response.requested_scenario !== nextScenario ||
        (nextScenario !== 'auto' && response.effective_scenario !== nextScenario)
      ) {
        pack.value = null;
        activePlatformId.value = null;
        error.value = '返回的作战包场景与当前选择不一致，已拒绝展示。';
        return null;
      }

      if (
        response.redacted !== nextRedact ||
        response.redaction_summary.redacted !== nextRedact
      ) {
        pack.value = null;
        activePlatformId.value = null;
        error.value = '返回的作战包脱敏状态与当前设置不一致，已拒绝展示。';
        return null;
      }

      pack.value = response;
      activePlatformId.value = pickDefaultPlatformId(
        response.filing_checklists,
        activePlatformId.value
      );
      return response;
    } catch (err: unknown) {
      const errObj = err as { name?: string; userMessage?: string; message?: string; status?: number; code?: string } | null;
      if (errObj?.name === 'AbortError' || controller.signal.aborted) {
        return null;
      }
      if (!isStale() && errObj?.status === 402 && errObj.code === 'case_entitlement_required') {
        packRequiresPass.value = true;
        pack.value = null;
        activePlatformId.value = null;
      } else if (!isStale()) {
        error.value =
          errObj?.userMessage || errObj?.message || '生成维权作战包失败，请稍后重试。';
      }
      return null;
    } finally {
      if (thisSeq === requestSeq) {
        loading.value = false;
        activeController = null;
      }
    }
  }

  async function setScenario(scenario: BattlePackScenarioInput): Promise<BattlePackResponse | null> {
    if (selectedScenario.value === scenario && pack.value && !error.value) {
      return pack.value;
    }
    // Clear active platform so the new scenario highlights its recommended channel
    activePlatformId.value = null;
    return loadBattlePack({ scenario });
  }

  async function setRedact(nextRedact: boolean): Promise<BattlePackResponse | null> {
    if (redact.value === nextRedact && pack.value && !error.value) {
      return pack.value;
    }
    return loadBattlePack({ redact: nextRedact });
  }

  function selectPlatform(platformId: PlatformId): void {
    activePlatformId.value = platformId;
  }

  async function copyItem(
    key: string,
    kind: BattlePackCopyKind,
    rawText: string,
    copyOptions: BattlePackCopyOptions = {}
  ): Promise<boolean> {
    clearCopyFeedback();
    const currentPack = pack.value;
    const textToCopy = resolveBattlePackCopyText(kind, rawText, currentPack, copyOptions);
    if (!textToCopy.trim()) {
      copyError.value = '当前栏目暂无可复制内容。';
      return false;
    }

    const capturedSeq = requestSeq;
    const capturedSid = session.sessionId.value;
    const ok = await copyAdapter(textToCopy);
    if (capturedSeq !== requestSeq || session.sessionId.value !== capturedSid) {
      return false;
    }

    if (ok) {
      copiedKey.value = key;
      copyTimer = setTimeout(() => {
        if (copiedKey.value === key) {
          copiedKey.value = null;
        }
        copyTimer = null;
      }, copyFeedbackMs);
      return true;
    }

    copyError.value = '复制失败，请手动选中栏位内容进行复制。';
    return false;
  }

  function exportDocx(): string | null {
    clearExportFeedback();
    const currentPack = pack.value;
    if (!currentPack) {
      exportError.value = '请先等待本案维权作战包生成完成后再导出。';
      return null;
    }
    if (
      currentPack.session_id !== session.sessionId.value ||
      currentPack.redacted !== redact.value ||
      currentPack.redaction_summary.redacted !== redact.value ||
      currentPack.requested_scenario !== selectedScenario.value ||
      (selectedScenario.value !== 'auto' &&
        currentPack.effective_scenario !== selectedScenario.value)
    ) {
      pack.value = null;
      activePlatformId.value = null;
      exportError.value = '当前作战包快照与案件或脱敏设置不一致，已阻止导出，请刷新体检后再试。';
      return null;
    }
    try {
      const spec = buildBattlePackDocxSpec(currentPack);
      const blob = buildStructuredTableDocxBlob(spec);
      const filename = generateSafeDocxFilename('case-battle-pack');
      downloadAdapter(blob, filename);
      exportNotice.value = currentPack.redacted
        ? `已导出脱敏维权作战包 Word（${filename}）。`
        : `已导出维权作战包 Word（${filename}）。`;
      return filename;
    } catch (err: unknown) {
      const errObj = err as { message?: string } | null;
      exportError.value = errObj?.message || '导出维权作战包 Word 失败，请稍后重试。';
      return null;
    }
  }

  function dispose(): void {
    resetAll();
  }

  // Strict synchronous isolation when session, identity, or user changes
  watch(
    [
      () => session.sessionId.value,
      () => session.identity.value,
      () => session.account.value?.user?.id,
    ],
    () => {
      resetAll();
    },
    { flush: 'sync' }
  );

  if (options.generation !== undefined) {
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
      dispose();
    });
  }

  return {
    pack,
    loading,
    error,
    entitlement,
    packRequiresPass,
    loadEntitlement,
    selectedScenario,
    redact,
    activePlatformId,
    activeChecklist,
    copiedKey,
    copyError,
    exportNotice,
    exportError,
    loadBattlePack,
    setScenario,
    setRedact,
    selectPlatform,
    copyItem,
    exportDocx,
    resetAll,
    dispose,
  };
}
