import { computed, ref, shallowRef } from 'vue';
import type {
  EvidenceItem,
  TimelineEvent,
  WorkbenchResponse,
  UpdateWorkbenchRequest,
} from '@/api/workbench-types';
import type { MaterialReviewResponse, MaterialSource } from '@/api/tools';
import { getWorkbench, updateWorkbench } from '@/api/workbench';
import { getSession, getAttachment } from '@/api/http.js';

export interface EvidenceCandidate {
  id: string;
  source_id: string;
  name: string;
  purpose: string;
  notes: string;
  status: 'collected' | 'missing';
  attachment_id: string | null;
  origin: 'pasted_text' | 'confirmed_attachment';
  isBoundToCurrent: boolean;
  boundNotice: string;
  selected: boolean;
  paragraphs: { index: number; text: string }[];
}

export interface DateCandidate {
  id: string;
  source_id: string;
  source_name: string;
  paragraph_index: number;
  paragraph_text: string;
  excerpt: string;
  happened_on: string;
  title: string;
  notes: string;
  confirmed: false;
  selected: boolean;
  evidence_source_id: string;
}

export interface ImportCandidateSummary {
  evidenceCandidates: EvidenceCandidate[];
  dateCandidates: DateCandidate[];
  isEvidenceTruncated: boolean;
  isDateTruncated: boolean;
  totalRawDates: number;
  dedupedDatesCount: number;
}

export interface AttachmentOwnershipResult {
  ok: boolean;
  attachment_id: string | null;
  isBoundToCurrent: boolean;
  notice: string;
  error?: string;
}

const DATE_REGEX = /(\d{4})[-/.\u5e74](\d{1,2})[-/.\u6708](\d{1,2})[\u65e5\u53f7]?/;
const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function generateUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

/**
 * Validates and extracts a canonical YYYY-MM-DD date string within 1900..9998.
 * Rejects out-of-range years or non-existent calendar days (e.g. 2026-02-30).
 */
export function extractValidDate(text: unknown): string | null {
  if (typeof text !== 'string' || !text.trim()) return null;
  const match = text.match(DATE_REGEX);
  if (!match || !match[1] || !match[2] || !match[3]) return null;

  const year = parseInt(match[1], 10);
  const month = parseInt(match[2], 10);
  const day = parseInt(match[3], 10);

  if (year < 1900 || year > 9998) return null;
  if (month < 1 || month > 12) return null;
  if (day < 1 || day > 31) return null;

  const dt = new Date(Date.UTC(year, month - 1, day));
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() !== month - 1 ||
    dt.getUTCDate() !== day
  ) {
    return null;
  }

  const mm = String(month).padStart(2, '0');
  const dd = String(day).padStart(2, '0');
  return `${year}-${mm}-${dd}`;
}

/**
 * Builds candidate lists from MaterialReviewResponse.
 * - Evidence candidates capped at 3 sources.
 * - Date candidates deduplicated by source_id + paragraph_index + canonical date.
 * - Deduplicated date candidates capped at 30.
 * - All candidates default to selected: false.
 * - Date candidates have confirmed: false.
 */
export function buildCandidatesFromReview(
  review: MaterialReviewResponse
): ImportCandidateSummary {
  const sources = review.sources || [];
  const outline = review.evidence_outline || [];

  const isEvidenceTruncated = sources.length > 3;
  const eligibleSources = sources.slice(0, 3);

  const evidenceCandidates: EvidenceCandidate[] = eligibleSources.map((src) => {
    const matchedOutline = outline.find((o) => o.source_id === src.source_id);
    const rawName = matchedOutline?.name || src.name || '证据材料';
    const name = rawName.slice(0, 160);
    const rawPurpose = matchedOutline?.description || '';
    const purpose = rawPurpose.slice(0, 500);

    const isPasted = src.origin === 'pasted_text';
    const boundNotice = isPasted
      ? '粘贴文本仅存为个人笔记，段落编号非PDF页码'
      : src.attachment_id
        ? '待核对案件原件归属'
        : '未关联原件';

    return {
      id: generateUuid(),
      source_id: src.source_id,
      name,
      purpose,
      notes: isPasted ? '来源材料文本（段落编号非PDF页码）' : `来源：${src.name}（段落编号非PDF页码）`,
      status: 'collected',
      attachment_id: isPasted ? null : src.attachment_id,
      origin: src.origin,
      isBoundToCurrent: false,
      boundNotice,
      selected: false,
      paragraphs: src.paragraphs || [],
    };
  });

  const seenDateKeys = new Set<string>();
  const allDedupedDates: DateCandidate[] = [];
  let totalRawDates = 0;

  for (const src of eligibleSources) {
    const paraMap = new Map<number, string>();
    for (const p of src.paragraphs || []) {
      paraMap.set(p.index, p.text);
    }

    const hits = src.hits || [];
    for (const hit of hits) {
      if (hit.kind !== 'date') continue;
      totalRawDates++;

      const validDate = extractValidDate(hit.excerpt);
      if (!validDate) continue;

      const dedupeKey = `${src.source_id}:${hit.paragraph_index}:${validDate}`;
      if (seenDateKeys.has(dedupeKey)) continue;
      seenDateKeys.add(dedupeKey);

      const paraText = paraMap.get(hit.paragraph_index) || hit.excerpt;
      const rawTitle = `来源材料日期线索（第${hit.paragraph_index}段）`;
      const title = rawTitle.slice(0, 160);
      const rawNotes = `来源：${src.name} 第${hit.paragraph_index}段：“${hit.excerpt}”。待核对日期线索，段落编号非PDF页码。`;
      const notes = rawNotes.slice(0, 1000);

      allDedupedDates.push({
        id: generateUuid(),
        source_id: src.source_id,
        source_name: src.name,
        paragraph_index: hit.paragraph_index,
        paragraph_text: paraText,
        excerpt: hit.excerpt,
        happened_on: validDate,
        title,
        notes,
        confirmed: false,
        selected: false,
        evidence_source_id: src.source_id,
      });
    }
  }

  const isDateTruncated = allDedupedDates.length > 30;
  const dateCandidates = allDedupedDates.slice(0, 30);

  return {
    evidenceCandidates,
    dateCandidates,
    isEvidenceTruncated,
    isDateTruncated,
    totalRawDates,
    dedupedDatesCount: allDedupedDates.length,
  };
}

/**
 * Cross-checks attachment ownership against the current session's turn attachments.
 * - Bound & in current case -> ok: true, attachment_id = att.id
 * - Bound & NOT in current case -> ok: false, error: '...' (REFUSE IMPORT)
 * - Confirmed unsent -> ok: true, attachment_id = null (personal note only)
 * - Pasted text -> ok: true, attachment_id = null
 * - Unknown / other status -> ok: false, error: '...'
 */
export function verifyAttachmentOwnership(
  sessionData: any,
  attachmentReview: any,
  origin: 'pasted_text' | 'confirmed_attachment'
): AttachmentOwnershipResult {
  if (origin === 'pasted_text') {
    return {
      ok: true,
      attachment_id: null,
      isBoundToCurrent: false,
      notice: '粘贴文本仅存为个人笔记，段落编号非PDF页码',
    };
  }

  if (!attachmentReview) {
    return {
      ok: false,
      attachment_id: null,
      isBoundToCurrent: false,
      notice: '',
      error: '材料附件不存在或未确认，拒绝导入。',
    };
  }

  if (attachmentReview.status === 'bound') {
    const currentSessionAttachmentIds = new Set<string>();
    for (const turn of sessionData?.turns || []) {
      const atts = turn?.response?.attachments || turn?.attachments || [];
      for (const a of atts) {
        if (a && typeof a.id === 'string') {
          currentSessionAttachmentIds.add(a.id);
        }
      }
    }

    if (!currentSessionAttachmentIds.has(attachmentReview.id)) {
      return {
        ok: false,
        attachment_id: null,
        isBoundToCurrent: false,
        notice: '',
        error: `材料附件（${attachmentReview.name || '附件'}）已绑定至其他案件，不属于当前案件，拒绝导入。`,
      };
    }

    return {
      ok: true,
      attachment_id: attachmentReview.id,
      isBoundToCurrent: true,
      notice: '已关联当前案件原件',
    };
  }

  if (attachmentReview.status === 'confirmed') {
    return {
      ok: true,
      attachment_id: null,
      isBoundToCurrent: false,
      notice: '材料未在咨询中发送，仅存为个人文字笔记，不关联原件',
    };
  }

  return {
    ok: false,
    attachment_id: null,
    isBoundToCurrent: false,
    notice: '',
    error: `材料附件状态异常（${attachmentReview.status || '未知'}），拒绝导入。`,
  };
}

/**
 * Pre-checks workbench quota limits before sending PUT:
 * - Evidence count <= 50
 * - Timeline count <= 100
 */
export function validateImportQuotas(
  baseline: WorkbenchResponse,
  selectedEvidenceCount: number,
  selectedTimelineCount: number
): string | null {
  const currentEvCount = baseline.evidence?.length || 0;
  const currentTlCount = baseline.timeline?.length || 0;

  if (currentEvCount + selectedEvidenceCount > 50) {
    return `证据台账最多支持50项，导入后将达到 ${currentEvCount + selectedEvidenceCount} 项（现有 ${currentEvCount} 项，拟新增 ${selectedEvidenceCount} 项），超出限制。请减少勾选证据。`;
  }

  if (currentTlCount + selectedTimelineCount > 100) {
    return `时间线最多支持100项，导入后将达到 ${currentTlCount + selectedTimelineCount} 项（现有 ${currentTlCount} 项，拟新增 ${selectedTimelineCount} 项），超出限制。请减少勾选时间线线索。`;
  }

  return null;
}

/**
 * Prepares the update payload for updateWorkbench:
 * - Preserves all existing reminders, claims, timeline, evidence
 * - NEVER sends versions through PUT
 * - Keeps confirmed=false for date clues
 */
export function prepareImportPayload(
  baseline: WorkbenchResponse,
  selectedEvidence: Partial<EvidenceItem>[],
  selectedTimeline: Partial<TimelineEvent>[]
): UpdateWorkbenchRequest {
  const existingEvidence = baseline.evidence || [];
  const existingReminders = baseline.reminders || [];
  const existingTimeline = baseline.timeline || [];
  const existingClaims = baseline.claims || [];

  const newEvidence: EvidenceItem[] = selectedEvidence.map((e) => ({
    id: e.id && UUID_REGEX.test(e.id) ? e.id : generateUuid(),
    name: (e.name || '').trim().slice(0, 160),
    purpose: (e.purpose || '').trim().slice(0, 500),
    status: e.status === 'collected' ? 'collected' : 'missing',
    attachment_id: e.attachment_id || null,
    notes: (e.notes || '').trim().slice(0, 1000),
  }));

  const newTimeline: TimelineEvent[] = selectedTimeline.map((t) => ({
    id: t.id && UUID_REGEX.test(t.id) ? t.id : generateUuid(),
    title: (t.title || '').trim().slice(0, 160),
    happened_on: t.happened_on || null,
    notes: (t.notes || '').trim().slice(0, 1000),
    evidence_ids: Array.isArray(t.evidence_ids) ? [...t.evidence_ids] : [],
    confirmed: false, // Must remain false as a date clue
  }));

  return {
    expected_latest_turn_id: baseline.latest_turn_id,
    expected_revision: baseline.revision,
    evidence: [...existingEvidence, ...newEvidence],
    reminders: [...existingReminders],
    timeline: [...existingTimeline, ...newTimeline],
    claims: [...existingClaims],
  };
}

export interface UseMaterialWorkbenchImportOptions {
  getSessionFn?: (sid: string) => Promise<any>;
  getAttachmentFn?: (attId: string) => Promise<any>;
  getWorkbenchFn?: (sid: string, signal?: AbortSignal) => Promise<WorkbenchResponse>;
  updateWorkbenchFn?: (sid: string, payload: UpdateWorkbenchRequest, signal?: AbortSignal) => Promise<WorkbenchResponse>;
}

export function useMaterialWorkbenchImport(options: UseMaterialWorkbenchImportOptions = {}) {
  const getSessionApi = options.getSessionFn || getSession;
  const getAttachmentApi = options.getAttachmentFn || getAttachment;
  const getWorkbenchApi = options.getWorkbenchFn || getWorkbench;
  const updateWorkbenchApi = options.updateWorkbenchFn || updateWorkbench;

  const isOpen = ref(false);
  const busy = ref(false);
  const error = ref('');
  const conflict = ref(false);
  const targetCaseTitle = ref('');
  const baseline = shallowRef<WorkbenchResponse | null>(null);

  const evidenceCandidates = ref<EvidenceCandidate[]>([]);
  const dateCandidates = ref<DateCandidate[]>([]);
  const truncationNotices = ref<string[]>([]);
  const isImported = ref(false);
  const ownershipReady = ref(false);
  const ownershipFatal = ref(false);

  let currentNonce = 0;
  let activeAbortController: AbortController | null = null;
  let activeSessionId: string | null = null;
  let activeGeneration: number = 0;
  let activeIdentity: string = '';
  let activeUserId: string | null = null;

  function cancelInFlight() {
    currentNonce++;
    if (activeAbortController) {
      activeAbortController.abort();
      activeAbortController = null;
    }
  }

  function resetState() {
    cancelInFlight();
    isOpen.value = false;
    busy.value = false;
    error.value = '';
    conflict.value = false;
    targetCaseTitle.value = '';
    baseline.value = null;
    evidenceCandidates.value = [];
    dateCandidates.value = [];
    truncationNotices.value = [];
    ownershipReady.value = false;
    ownershipFatal.value = false;
    activeSessionId = null;
    activeGeneration = 0;
    activeIdentity = '';
    activeUserId = null;
  }

  async function openImportDialog(
    sessionId: string | null | undefined,
    reviewResult: MaterialReviewResponse,
    context: { generation: number; identity: string; userId?: string | null }
  ) {
    if (!sessionId || !sessionId.trim()) {
      error.value = '未指定当前案件，请先发起或进入咨询案件。';
      return;
    }

    if (isImported.value) {
      return;
    }

    resetState();
    isOpen.value = true;
    busy.value = true;

    const myNonce = ++currentNonce;
    activeSessionId = sessionId;
    activeGeneration = context.generation;
    activeIdentity = context.identity;
    activeUserId = context.userId ?? null;

    const controller = new AbortController();
    activeAbortController = controller;

    // Build initial candidates from review result
    const summary = buildCandidatesFromReview(reviewResult);
    evidenceCandidates.value = summary.evidenceCandidates;
    dateCandidates.value = summary.dateCandidates;

    const notices: string[] = [];
    if (summary.isEvidenceTruncated) {
      notices.push('来源证据材料超出3份，已截断展示前3份。');
    }
    if (summary.isDateTruncated) {
      notices.push('提取日期线索超出30条，已截断展示前30条有效去重线索。');
    }
    truncationNotices.value = notices;

    try {
      // Fetch session (non-cancelable, protected by nonce guard) & workbench baseline
      const [sessionData, wbBaseline] = await Promise.all([
        getSessionApi(sessionId),
        getWorkbenchApi(sessionId, controller.signal),
      ]);

      if (
        myNonce !== currentNonce ||
        controller.signal.aborted ||
        activeSessionId !== sessionId ||
        activeGeneration !== context.generation ||
        activeIdentity !== context.identity ||
        activeUserId !== (context.userId ?? null)
      ) {
        return;
      }

      // Verify attachment ownership BEFORE setting baseline
      for (const cand of evidenceCandidates.value) {
        if (cand.origin === 'confirmed_attachment' && cand.attachment_id) {
          const attReview = await getAttachmentApi(cand.attachment_id);
          if (myNonce !== currentNonce || controller.signal.aborted) return;

          const ownership = verifyAttachmentOwnership(
            sessionData,
            attReview,
            'confirmed_attachment'
          );

          if (!ownership.ok) {
            ownershipFatal.value = true;
            ownershipReady.value = false;
            baseline.value = null;
            throw new Error(ownership.error || '材料附件归属校验失败，拒绝导入。');
          }

          cand.attachment_id = ownership.attachment_id;
          cand.isBoundToCurrent = ownership.isBoundToCurrent;
          cand.boundNotice = ownership.notice;
        } else {
          const ownership = verifyAttachmentOwnership(
            sessionData,
            null,
            cand.origin
          );
          if (!ownership.ok) {
            ownershipFatal.value = true;
            ownershipReady.value = false;
            baseline.value = null;
            throw new Error(ownership.error || '材料附件归属校验失败，拒绝导入。');
          }
          cand.attachment_id = ownership.attachment_id;
          cand.isBoundToCurrent = ownership.isBoundToCurrent;
          cand.boundNotice = ownership.notice;
        }
      }

      // Only set baseline when all ownership cross-checks succeed!
      baseline.value = wbBaseline;
      targetCaseTitle.value = sessionData?.session?.title || '当前咨询案件';
      ownershipReady.value = true;
      ownershipFatal.value = false;
    } catch (cause: any) {
      if (
        myNonce !== currentNonce ||
        controller.signal.aborted ||
        activeSessionId !== sessionId ||
        activeGeneration !== context.generation ||
        activeIdentity !== context.identity ||
        activeUserId !== (context.userId ?? null)
      ) {
        return;
      }
      ownershipFatal.value = true;
      ownershipReady.value = false;
      baseline.value = null;
      error.value = cause?.userMessage || cause?.message || '读取案件工作台信息失败，请重试。';
    } finally {
      if (myNonce === currentNonce) {
        busy.value = false;
        activeAbortController = null;
      }
    }
  }

  async function reloadBaseline() {
    if (ownershipFatal.value || !ownershipReady.value) {
      error.value = error.value || '材料归属校验未通过，无法重新读取基线。';
      return;
    }

    if (!activeSessionId) return;

    if (activeAbortController) {
      activeAbortController.abort();
      activeAbortController = null;
    }

    const myNonce = ++currentNonce;
    const controller = new AbortController();
    activeAbortController = controller;

    busy.value = true;
    error.value = '';
    conflict.value = false;

    try {
      const refreshed = await getWorkbenchApi(activeSessionId, controller.signal);
      if (myNonce !== currentNonce || controller.signal.aborted) return;
      if (ownershipFatal.value || !ownershipReady.value) return;
      baseline.value = refreshed;
    } catch (cause: any) {
      if (myNonce !== currentNonce || controller.signal.aborted) return;
      error.value = cause?.userMessage || cause?.message || '重新获取工作台基线失败。';
    } finally {
      if (myNonce === currentNonce) {
        busy.value = false;
        activeAbortController = null;
      }
    }
  }

  async function confirmImport(): Promise<boolean> {
    if (!isOpen.value) return false;
    if (busy.value) return false; // Multiple clicks do not abort or resend PUT!
    if (isImported.value) {
      error.value = '本材料审阅结果已导入当前案件，不可重复导入。';
      return false;
    }
    if (!ownershipReady.value || ownershipFatal.value) {
      error.value = error.value || '材料附件归属未通过核验，拒绝导入。';
      return false;
    }
    if (!baseline.value || !activeSessionId) {
      error.value = '尚未获取案件工作台基线，无法保存。';
      return false;
    }

    const selectedEv = evidenceCandidates.value.filter((e) => e.selected);
    const selectedTl = dateCandidates.value.filter((d) => d.selected);

    if (selectedEv.length === 0 && selectedTl.length === 0) {
      error.value = '请至少勾选一项证据材料或时间线线索后再进行导入。';
      return false;
    }

    // Validate evidence fields:
    for (const ev of selectedEv) {
      const trimmedName = (ev.name || '').trim();
      if (!trimmedName) {
        error.value = '勾选的证据材料名称不能为空。';
        return false;
      }
      if (trimmedName.length > 160) {
        error.value = `证据材料名称不能超过160字（当前 ${trimmedName.length} 字）。`;
        return false;
      }
      if ((ev.purpose || '').trim().length > 500) {
        error.value = '证据证明目的不能超过500字。';
        return false;
      }
      if ((ev.notes || '').trim().length > 1000) {
        error.value = '证据备注说明不能超过1000字。';
        return false;
      }
    }

    // Validate timeline fields:
    for (const dt of selectedTl) {
      const trimmedTitle = (dt.title || '').trim();
      if (!trimmedTitle) {
        error.value = '勾选的时间线线索标题不能为空。';
        return false;
      }
      if (trimmedTitle.length > 160) {
        error.value = `时间线线索标题不能超过160字（当前 ${trimmedTitle.length} 字）。`;
        return false;
      }
      if ((dt.notes || '').trim().length > 1000) {
        error.value = '时间线线索备注不能超过1000字。';
        return false;
      }
      const validDate = extractValidDate(dt.happened_on);
      if (!validDate) {
        error.value = `时间线线索日期“${dt.happened_on || ''}”不合法，必须为1900至9998年间的真实YYYY-MM-DD日期。`;
        return false;
      }
      dt.happened_on = validDate;
    }

    // Pre-check quotas
    const quotaError = validateImportQuotas(
      baseline.value,
      selectedEv.length,
      selectedTl.length
    );
    if (quotaError) {
      error.value = quotaError;
      return false;
    }

    // Link date candidate to imported evidence id if available
    const evSourceIdToNewId = new Map<string, string>();
    for (const e of selectedEv) {
      evSourceIdToNewId.set(e.source_id, e.id);
    }

    const timelinePayloads = selectedTl.map((t) => {
      const linkedEid = evSourceIdToNewId.get(t.evidence_source_id);
      return {
        id: t.id,
        title: t.title.trim(),
        happened_on: t.happened_on,
        notes: (t.notes || '').trim(),
        evidence_ids: linkedEid ? [linkedEid] : [],
        confirmed: false,
      };
    });

    const payload = prepareImportPayload(
      baseline.value,
      selectedEv,
      timelinePayloads
    );

    const myNonce = ++currentNonce;
    const controller = new AbortController();
    activeAbortController = controller;

    busy.value = true;
    error.value = '';
    conflict.value = false;

    try {
      const updated = await updateWorkbenchApi(
        activeSessionId,
        payload,
        controller.signal
      );

      if (myNonce !== currentNonce || controller.signal.aborted) return false;

      baseline.value = updated;
      isImported.value = true;
      isOpen.value = false;
      return true;
    } catch (cause: any) {
      if (myNonce !== currentNonce || controller.signal.aborted) return false;

      if (cause?.status === 409) {
        conflict.value = true;
        error.value = cause?.userMessage || '工作台记录已被修改或案情已更新，请点击“重新读取基线”后再次确认保存。';
      } else {
        error.value = cause?.userMessage || cause?.message || '导入到当前案件工作台失败，请重试。';
      }
      return false;
    } finally {
      if (myNonce === currentNonce) {
        busy.value = false;
        activeAbortController = null;
      }
    }
  }

  function close() {
    cancelInFlight();
    isOpen.value = false;
    busy.value = false;
    error.value = '';
    conflict.value = false;
  }

  return {
    isOpen,
    busy,
    error,
    conflict,
    targetCaseTitle,
    baseline,
    evidenceCandidates,
    dateCandidates,
    truncationNotices,
    isImported,
    ownershipReady,
    ownershipFatal,
    openImportDialog,
    reloadBaseline,
    confirmImport,
    close,
    cancelInFlight,
    resetState,
  };
}
