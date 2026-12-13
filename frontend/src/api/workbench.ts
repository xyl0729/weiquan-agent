import { safeFetch, responseError, ApiError } from './http.js';
import type {
  WorkbenchResponse,
  UpdateWorkbenchRequest,
  CreateVersionRequest,
  DocumentVersionItem,
  DocumentVersionMetadata,
  DocumentSeedResponse,
  HandoffResponse,
  ReminderCalendarResponse,
  ContractReviewResponse,
  ContractReviewRequest,
  EvidenceItem,
  ReminderItem,
  TimelineEvent,
  ClaimItem,
  ClaimLink,
  ClaimRelation,
} from './workbench-types';

export type * from './workbench-types';

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const SAFE_FILENAME_PATTERN = /^[a-zA-Z0-9_\-\.]{1,255}$/;

function isObject(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val);
}

function invalidResponseError(message = '服务返回的数据未通过完整性检查，已停止展示。'): ApiError {
  return new ApiError({
    code: 'invalid_response',
    status: 500,
    message: message || 'Response shape is invalid',
    userMessage: message,
    retryable: true,
  });
}

function invalidRequestError(message: string): ApiError {
  return new ApiError({
    code: 'invalid_request',
    status: 0,
    message: message || 'Request shape is invalid',
    userMessage: message,
    retryable: false,
  });
}

function assertUuid(value: unknown, label = '标识符'): asserts value is string {
  if (typeof value !== 'string' || !UUID_PATTERN.test(value)) {
    throw invalidRequestError(`无效的${label}。`);
  }
}

export function isValidHappenedOnDate(val: unknown): val is string | null {
  if (val === null) return true;
  if (typeof val !== 'string' || !DATE_PATTERN.test(val)) return false;
  const parts = val.split('-');
  const y = Number(parts[0]);
  const m = Number(parts[1]);
  const d = Number(parts[2]);
  if (y < 1900 || y > 9998) return false;
  if (m < 1 || m > 12) return false;
  if (d < 1 || d > 31) return false;
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

export function validateEvidenceItem(val: unknown): EvidenceItem {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.id !== 'string' || !UUID_PATTERN.test(val.id)) throw invalidResponseError();
  if (typeof val.name !== 'string' || !val.name.trim() || val.name.length > 160) throw invalidResponseError();
  if (typeof val.purpose !== 'string' || val.purpose.length > 500) throw invalidResponseError();
  if (val.status !== 'missing' && val.status !== 'collected') throw invalidResponseError();
  if (val.attachment_id !== null && (typeof val.attachment_id !== 'string' || !UUID_PATTERN.test(val.attachment_id))) {
    throw invalidResponseError();
  }
  if (typeof val.notes !== 'string' || val.notes.length > 1000) throw invalidResponseError();
  return {
    id: val.id,
    name: val.name,
    purpose: val.purpose,
    status: val.status,
    attachment_id: val.attachment_id,
    notes: val.notes,
  };
}

export function validateReminderItem(val: unknown): ReminderItem {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.id !== 'string' || !UUID_PATTERN.test(val.id)) throw invalidResponseError();
  if (typeof val.title !== 'string' || !val.title.trim() || val.title.length > 160) throw invalidResponseError();
  if (typeof val.date !== 'string' || !DATE_PATTERN.test(val.date)) throw invalidResponseError();
  if (typeof val.done !== 'boolean') throw invalidResponseError();
  return {
    id: val.id,
    title: val.title,
    date: val.date,
    done: val.done,
  };
}

export function validateTimelineEvent(val: unknown, validEvidenceIds?: Set<string>): TimelineEvent {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.id !== 'string' || !UUID_PATTERN.test(val.id)) throw invalidResponseError();
  if (typeof val.title !== 'string' || !val.title.trim() || val.title.length > 160) throw invalidResponseError();
  if (!isValidHappenedOnDate(val.happened_on)) throw invalidResponseError();
  if (typeof val.notes !== 'string' || val.notes.length > 1000) throw invalidResponseError();
  if (typeof val.confirmed !== 'boolean') throw invalidResponseError();

  if (!Array.isArray(val.evidence_ids) || val.evidence_ids.length > 50) throw invalidResponseError();
  const seenEvidenceIds = new Set<string>();
  for (const eid of val.evidence_ids) {
    if (typeof eid !== 'string' || !UUID_PATTERN.test(eid)) throw invalidResponseError();
    if (seenEvidenceIds.has(eid)) throw invalidResponseError();
    if (validEvidenceIds && !validEvidenceIds.has(eid)) throw invalidResponseError();
    seenEvidenceIds.add(eid);
  }

  return {
    id: val.id,
    title: val.title,
    happened_on: val.happened_on,
    notes: val.notes,
    evidence_ids: [...val.evidence_ids],
    confirmed: val.confirmed,
  };
}

export function validateClaimLink(val: unknown, validEvidenceIds?: Set<string>): ClaimLink {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.evidence_id !== 'string' || !UUID_PATTERN.test(val.evidence_id)) throw invalidResponseError();
  if (validEvidenceIds && !validEvidenceIds.has(val.evidence_id)) throw invalidResponseError();

  const rel = val.relation;
  if (rel !== 'supports' && rel !== 'opposes' && rel !== 'related') throw invalidResponseError();

  if (
    typeof val.locator !== 'string' ||
    val.locator.length > 160 ||
    val.locator.includes('\r') ||
    val.locator.includes('\n')
  ) {
    throw invalidResponseError();
  }

  return {
    evidence_id: val.evidence_id,
    relation: rel as ClaimRelation,
    locator: val.locator,
  };
}

export function validateClaimItem(val: unknown, validEvidenceIds?: Set<string>): ClaimItem {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.id !== 'string' || !UUID_PATTERN.test(val.id)) throw invalidResponseError();
  if (typeof val.title !== 'string' || !val.title.trim() || val.title.length > 160) throw invalidResponseError();
  if (typeof val.gaps !== 'string' || val.gaps.length > 1000) throw invalidResponseError();

  if (!Array.isArray(val.links) || val.links.length > 50) throw invalidResponseError();
  const seenEvidenceIds = new Set<string>();
  const links: ClaimLink[] = [];
  for (const l of val.links) {
    const validatedLink = validateClaimLink(l, validEvidenceIds);
    if (seenEvidenceIds.has(validatedLink.evidence_id)) throw invalidResponseError();
    seenEvidenceIds.add(validatedLink.evidence_id);
    links.push(validatedLink);
  }

  return {
    id: val.id,
    title: val.title,
    gaps: val.gaps,
    links,
  };
}

export function validateDocumentVersionMetadata(val: unknown): DocumentVersionMetadata | null | undefined {
  if (val === undefined || val === null) return val;
  if (!isObject(val) || Object.keys(val).some(key => !['output_format', 'notice', 'missing_fields'].includes(key))) throw invalidResponseError();
  if (val.output_format !== undefined && val.output_format !== null && !['document', 'communication'].includes(val.output_format as string)) throw invalidResponseError();
  if (val.notice !== undefined && (typeof val.notice !== 'string' || val.notice.length > 8000)) throw invalidResponseError();
  if (val.missing_fields !== undefined && (!Array.isArray(val.missing_fields) || val.missing_fields.length > 50
    || val.missing_fields.some(item => typeof item !== 'string' || !item.trim() || item.length > 160))) throw invalidResponseError();
  return val as DocumentVersionMetadata;
}

export function formatVersionUsageConditions(metadata?: DocumentVersionMetadata | null): string {
  return [metadata?.notice ? `使用说明：${metadata.notice}` : '',
    metadata?.missing_fields?.length ? `待补信息：${metadata.missing_fields.join('；')}` : ''].filter(Boolean).join('\n');
}

export function validateDocumentVersionItem(val: unknown): DocumentVersionItem {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.id !== 'string' || !UUID_PATTERN.test(val.id)) throw invalidResponseError();
  if (typeof val.title !== 'string' || !val.title.trim() || val.title.length > 80) throw invalidResponseError();
  if (typeof val.body !== 'string' || val.body.length > 12000) throw invalidResponseError();
  if (val.source_turn_id !== null && (typeof val.source_turn_id !== 'string' || !UUID_PATTERN.test(val.source_turn_id))) {
    throw invalidResponseError();
  }
  if (typeof val.created_at !== 'string' || !val.created_at.trim()) throw invalidResponseError();
  const metadata = validateDocumentVersionMetadata(val.metadata);
  return {
    id: val.id,
    title: val.title,
    body: val.body,
    ...(metadata ? { metadata } : {}),
    source_turn_id: val.source_turn_id,
    created_at: val.created_at,
  };
}

export function validateWorkbenchResponse(val: unknown): WorkbenchResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.session_id !== 'string' || !UUID_PATTERN.test(val.session_id)) throw invalidResponseError();
  if (typeof val.latest_turn_id !== 'string' || !UUID_PATTERN.test(val.latest_turn_id)) throw invalidResponseError();
  if (typeof val.revision !== 'number' || !Number.isInteger(val.revision) || val.revision < 0) throw invalidResponseError();

  if (!Array.isArray(val.evidence) || val.evidence.length > 50) throw invalidResponseError();
  const evidence = val.evidence.map(validateEvidenceItem);
  const validEvidenceIds = new Set(evidence.map((e) => e.id));

  if (!Array.isArray(val.reminders) || val.reminders.length > 50) throw invalidResponseError();
  const reminders = val.reminders.map(validateReminderItem);

  if (!Array.isArray(val.versions) || val.versions.length > 20) throw invalidResponseError();
  const versions = val.versions.map(validateDocumentVersionItem);

  let timeline: TimelineEvent[] = [];
  if (val.timeline !== undefined) {
    if (!Array.isArray(val.timeline) || val.timeline.length > 100) throw invalidResponseError();
    const seenTimelineIds = new Set<string>();
    timeline = val.timeline.map((item) => {
      const event = validateTimelineEvent(item, validEvidenceIds);
      if (seenTimelineIds.has(event.id)) throw invalidResponseError();
      seenTimelineIds.add(event.id);
      return event;
    });
  }

  let claims: ClaimItem[] = [];
  if (val.claims !== undefined) {
    if (!Array.isArray(val.claims) || val.claims.length > 30) throw invalidResponseError();
    const seenClaimIds = new Set<string>();
    claims = val.claims.map((item) => {
      const claim = validateClaimItem(item, validEvidenceIds);
      if (seenClaimIds.has(claim.id)) throw invalidResponseError();
      seenClaimIds.add(claim.id);
      return claim;
    });
  }

  if (val.updated_at !== null && typeof val.updated_at !== 'string') throw invalidResponseError();

  return {
    session_id: val.session_id,
    latest_turn_id: val.latest_turn_id,
    revision: val.revision,
    evidence,
    reminders,
    versions,
    timeline,
    claims,
    updated_at: val.updated_at,
  };
}

export function validateDocumentSeedResponse(val: unknown): DocumentSeedResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.session_id !== 'string' || !UUID_PATTERN.test(val.session_id)) throw invalidResponseError();
  if (typeof val.latest_turn_id !== 'string' || !UUID_PATTERN.test(val.latest_turn_id)) throw invalidResponseError();
  if (typeof val.notice !== 'string') throw invalidResponseError();
  if (typeof val.facts !== 'string') throw invalidResponseError();

  return {
    session_id: val.session_id,
    latest_turn_id: val.latest_turn_id,
    facts: val.facts,
    notice: val.notice,
  };
}

export function validateHandoffResponse(val: unknown): HandoffResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (
    typeof val.filename !== 'string' ||
    !SAFE_FILENAME_PATTERN.test(val.filename) ||
    val.filename.includes('/') ||
    val.filename.includes('\\')
  ) {
    throw invalidResponseError();
  }
  if (typeof val.media_type !== 'string') throw invalidResponseError();
  if (typeof val.content !== 'string') throw invalidResponseError();
  if (typeof val.notice !== 'string') throw invalidResponseError();
  return {
    filename: val.filename,
    media_type: val.media_type,
    content: val.content,
    notice: val.notice,
  };
}

export function validateReminderCalendarResponse(val: unknown): ReminderCalendarResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (
    typeof val.filename !== 'string' ||
    !SAFE_FILENAME_PATTERN.test(val.filename) ||
    val.filename.includes('/') ||
    val.filename.includes('\\')
  ) {
    throw invalidResponseError();
  }
  if (typeof val.media_type !== 'string') throw invalidResponseError();
  if (typeof val.content !== 'string') throw invalidResponseError();
  return {
    filename: val.filename,
    media_type: val.media_type,
    content: val.content,
  };
}

export function validateContractReviewResponse(val: unknown): ContractReviewResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.notice !== 'string') throw invalidResponseError();
  if (!Array.isArray(val.sources)) throw invalidResponseError();

  const sources = [];
  for (const src of val.sources) {
    if (!isObject(src)) throw invalidResponseError();
    if (typeof src.source_id !== 'string' || !src.source_id.trim()) throw invalidResponseError();
    if (typeof src.name !== 'string') throw invalidResponseError();
    if (!Array.isArray(src.findings)) throw invalidResponseError();

    const findings = [];
    for (const f of src.findings) {
      if (!isObject(f)) throw invalidResponseError();
      if (f.paragraph !== null && (typeof f.paragraph !== 'number' || !Number.isInteger(f.paragraph) || f.paragraph < 1)) {
        throw invalidResponseError();
      }
      if (typeof f.quote !== 'string') throw invalidResponseError();
      if (typeof f.issue !== 'string') throw invalidResponseError();
      if (typeof f.question !== 'string') throw invalidResponseError();
      if (typeof f.suggestion !== 'string') throw invalidResponseError();
      findings.push({
        paragraph: f.paragraph,
        quote: f.quote,
        issue: f.issue,
        question: f.question,
        suggestion: f.suggestion,
        ...(typeof f.rule_id === 'string' ? { rule_id: f.rule_id } : {}),
        ...(typeof f.severity === 'string' ? { severity: f.severity } : {}),
        ...(typeof f.suggested_replacement === 'string' ? { suggested_replacement: f.suggested_replacement } : {}),
        ...(typeof f.citation === 'string' ? { citation: f.citation } : {}),
      });
    }

    sources.push({
      source_id: src.source_id,
      name: src.name,
      findings,
    });
  }

  const missing_clauses = Array.isArray(val.missing_clauses)
    ? val.missing_clauses
        .filter(isObject)
        .map((m) => ({
          id: typeof m.id === 'string' ? m.id : '',
          title: typeof m.title === 'string' ? m.title : '',
          importance: typeof m.importance === 'string' ? m.importance : '建议补充',
          reason: typeof m.reason === 'string' ? m.reason : '',
          suggested_clause: typeof m.suggested_clause === 'string' ? m.suggested_clause : '',
          ...(typeof m.citation === 'string' ? { citation: m.citation } : {}),
        }))
        .filter((m) => Boolean(m.title))
    : undefined;

  return {
    notice: val.notice,
    ...(typeof val.contract_type === 'string' ? { contract_type: val.contract_type } : {}),
    ...(typeof val.contract_type_label === 'string' ? { contract_type_label: val.contract_type_label } : {}),
    ...(missing_clauses !== undefined ? { missing_clauses } : {}),
    sources,
  };
}

async function requestWorkbenchJson<T>(
  path: string,
  options: RequestInit,
  validator: (val: unknown) => T,
  signal?: AbortSignal
): Promise<T> {
  const mergedOptions: RequestInit = {
    ...options,
    signal: signal || options.signal,
  };
  const response = await safeFetch(path, mergedOptions);
  if (!response.ok) {
    const err = await responseError(response);
    if (response.status === 409) {
      err.userMessage = err.userMessage || '工作台记录已被修改或案情已更新，请刷新核对后再保存。';
    } else if (response.status === 422 && err.code === 'version_limit_exceeded') {
      err.userMessage = '当前案件文书版本已达上限（最多20份），无法再创建新版本。';
    } else if (response.status === 404) {
      err.userMessage = '当前案件不存在或已失效。';
    }
    throw err;
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw invalidResponseError();
  }
  try {
    return validator(payload);
  } catch (cause) {
    if (cause instanceof ApiError) {
      throw cause;
    }
    throw invalidResponseError();
  }
}

export async function getWorkbench(
  sessionId: string,
  signal?: AbortSignal
): Promise<WorkbenchResponse> {
  assertUuid(sessionId, '会话编号');
  return requestWorkbenchJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/workbench`,
    { method: 'GET' },
    validateWorkbenchResponse,
    signal
  );
}

export async function updateWorkbench(
  sessionId: string,
  payload: UpdateWorkbenchRequest,
  signal?: AbortSignal
): Promise<WorkbenchResponse> {
  assertUuid(sessionId, '会话编号');
  if (!isObject(payload)) throw invalidRequestError('无效的工作台更新请求。');
  assertUuid(payload.expected_latest_turn_id, '预期轮次编号');
  if (typeof payload.expected_revision !== 'number' || !Number.isInteger(payload.expected_revision) || payload.expected_revision < 0) {
    throw invalidRequestError('缺少或非法的 expected_revision 版本号。');
  }

  if (!Array.isArray(payload.evidence)) throw invalidRequestError('evidence 必须为列表。');
  if (payload.evidence.length > 50) throw invalidRequestError('证据项最多50条。');
  const validEvidenceIds = new Set<string>();
  for (const e of payload.evidence) {
    validateEvidenceItem(e);
    validEvidenceIds.add(e.id);
  }

  if (!Array.isArray(payload.reminders)) throw invalidRequestError('reminders 必须为列表。');
  if (payload.reminders.length > 50) throw invalidRequestError('提醒项最多50条。');
  for (const r of payload.reminders) {
    validateReminderItem(r);
  }

  if (!Array.isArray(payload.timeline)) throw invalidRequestError('timeline 必须为列表。');
  if (payload.timeline.length > 100) throw invalidRequestError('时间线最多100条。');
  const seenTimelineIds = new Set<string>();
  for (const t of payload.timeline) {
    validateTimelineEvent(t, validEvidenceIds);
    if (seenTimelineIds.has(t.id)) {
      throw invalidRequestError('时间线存在重复事件编号。');
    }
    seenTimelineIds.add(t.id);
  }

  if (!Array.isArray(payload.claims)) throw invalidRequestError('claims 必须为列表。');
  if (payload.claims.length > 30) throw invalidRequestError('主张项最多30条。');
  const seenClaimIds = new Set<string>();
  for (const c of payload.claims) {
    validateClaimItem(c, validEvidenceIds);
    if (seenClaimIds.has(c.id)) {
      throw invalidRequestError('主张项存在重复编号。');
    }
    seenClaimIds.add(c.id);
  }

  return requestWorkbenchJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/workbench`,
    {
      method: 'PUT',
      body: JSON.stringify({
        expected_latest_turn_id: payload.expected_latest_turn_id,
        expected_revision: payload.expected_revision,
        evidence: payload.evidence,
        reminders: payload.reminders,
        timeline: payload.timeline,
        claims: payload.claims,
      }),
    },
    validateWorkbenchResponse,
    signal
  );
}

export async function createWorkbenchVersion(
  sessionId: string,
  payload: CreateVersionRequest,
  signal?: AbortSignal
): Promise<DocumentVersionItem> {
  assertUuid(sessionId, '会话编号');
  if (!isObject(payload)) throw invalidRequestError('无效的版本创建请求。');
  assertUuid(payload.expected_latest_turn_id, '预期轮次编号');
  if (typeof payload.expected_revision !== 'number' || !Number.isInteger(payload.expected_revision) || payload.expected_revision < 0) {
    throw invalidRequestError('缺少或非法的 expected_revision 版本号。');
  }
  if (typeof payload.title !== 'string' || !payload.title.trim() || payload.title.length > 80) {
    throw invalidRequestError('版本标题必须为1至80字。');
  }
  if (typeof payload.body !== 'string' || !payload.body.trim() || payload.body.length > 12000) {
    throw invalidRequestError('版本正文必须为1至12000字。');
  }
  let metadata: DocumentVersionMetadata | null | undefined;
  try { metadata = validateDocumentVersionMetadata(payload.metadata); }
  catch { throw invalidRequestError('版本使用提示或输出格式无效。'); }

  return requestWorkbenchJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/workbench/versions`,
    {
      method: 'POST',
      body: JSON.stringify({
        expected_latest_turn_id: payload.expected_latest_turn_id,
        expected_revision: payload.expected_revision,
        title: payload.title.trim(),
        body: payload.body.replace(/\r\n/g, '\n').replace(/\r/g, '\n'),
        ...(metadata ? { metadata } : {}),
      }),
    },
    (res: unknown) => {
      if (isObject(res) && 'id' in res && 'title' in res && 'body' in res) {
        return validateDocumentVersionItem(res);
      }
      if (isObject(res) && isObject(res.version)) {
        return validateDocumentVersionItem(res.version);
      }
      if (isObject(res) && Array.isArray(res.versions) && res.versions.length > 0) {
        return validateDocumentVersionItem(res.versions[res.versions.length - 1]);
      }
      throw invalidResponseError('创建文书版本返回格式不正确。');
    },
    signal
  );
}

export async function getDocumentSeed(
  sessionId: string,
  signal?: AbortSignal
): Promise<DocumentSeedResponse> {
  assertUuid(sessionId, '会话编号');
  return requestWorkbenchJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/document-seed`,
    { method: 'GET' },
    validateDocumentSeedResponse,
    signal
  );
}

export async function getHandoff(
  sessionId: string,
  redact = true,
  signal?: AbortSignal
): Promise<HandoffResponse> {
  assertUuid(sessionId, '会话编号');
  const query = redact ? '?redact=true' : '?redact=false';
  return requestWorkbenchJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/handoff${query}`,
    { method: 'GET' },
    validateHandoffResponse,
    signal
  );
}

export async function getRemindersCalendar(
  sessionId: string,
  signal?: AbortSignal
): Promise<ReminderCalendarResponse> {
  assertUuid(sessionId, '会话编号');
  return requestWorkbenchJson(
    `/api/sessions/${encodeURIComponent(sessionId)}/reminders/calendar`,
    { method: 'GET' },
    validateReminderCalendarResponse,
    signal
  );
}

export async function reviewContract(
  payload: ContractReviewRequest,
  signal?: AbortSignal
): Promise<ContractReviewResponse> {
  const hasText = typeof payload.text === 'string' && payload.text.trim().length > 0;
  const hasAttachments = Array.isArray(payload.attachment_ids) && payload.attachment_ids.length > 0;

  if (hasText && hasAttachments) {
    throw invalidRequestError('粘贴文本与上传附件只能二选一，不可同时提交。');
  }
  if (!hasText && !hasAttachments) {
    throw invalidRequestError('请提供审查合同文本或选择已确认附件。');
  }

  const body: Record<string, unknown> = {};
  if (hasText) {
    if (payload.text!.length > 12000) {
      throw invalidRequestError('合同文本超出12,000字上限，请精简或分段审查。');
    }
    body.text = payload.text;
  } else if (hasAttachments) {
    if (payload.attachment_ids!.length > 3) {
      throw invalidRequestError('单次最多审查3份已确认附件。');
    }
    for (const id of payload.attachment_ids!) {
      assertUuid(id, '附件标识符');
    }
    body.attachment_ids = payload.attachment_ids;
  }

  if (payload.contract_type && payload.contract_type !== 'general') {
    body.contract_type = payload.contract_type;
  }

  return requestWorkbenchJson(
    '/api/tools/contracts/review',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
    validateContractReviewResponse,
    signal
  );
}

export function formatContractReviewAsText(review: ContractReviewResponse): string {
  const lines: string[] = [];
  lines.push('【合同风险审查意见】');
  if (review.contract_type_label) {
    lines.push(`合同类型：${review.contract_type_label}`);
  }
  lines.push(`导出时间：${new Date().toLocaleString('zh-CN')}`);
  if (review.notice) {
    lines.push(`提示：${review.notice}`);
  }
  lines.push('');
  lines.push('--------------------------------------------------');
  for (const src of review.sources) {
    lines.push(`[审查对象] ${src.name}`);
    if (!src.findings || src.findings.length === 0) {
      lines.push('  未匹配本地规则；不代表合同没有风险。');
    } else {
      src.findings.forEach((f, idx) => {
        lines.push(`  关注点 ${idx + 1}${f.paragraph ? `（第${f.paragraph}段）` : ''}`);
        if (f.quote) lines.push(`    原文引述：“${f.quote}”`);
        if (f.issue) lines.push(`    风险分析：${f.issue}`);
        if (f.question) lines.push(`    待核实问题：${f.question}`);
        if (f.suggestion) lines.push(`    修改与应对建议：${f.suggestion}`);
        if (f.suggested_replacement) lines.push(`    建议替换条款：${f.suggested_replacement}`);
        if (f.citation) lines.push(`    参考依据：${f.citation}`);
      });
    }
    lines.push('--------------------------------------------------');
  }
  if (Array.isArray(review.missing_clauses) && review.missing_clauses.length > 0) {
    lines.push('');
    lines.push('【疑似缺失的关键保护条款】');
    review.missing_clauses.forEach((m, idx) => {
      lines.push(`  ${idx + 1}. ${m.title}（${m.importance}）`);
      if (m.reason) lines.push(`     缺失风险：${m.reason}`);
      if (m.suggested_clause) lines.push(`     建议补充条款：${m.suggested_clause}`);
      if (m.citation) lines.push(`     参考依据：${m.citation}`);
    });
  }
  lines.push('');
  lines.push('声明：本审查意见由维权工作台辅助分析生成，仅供参考，不构成法定司法裁判或完整法律意见书。');
  return lines.join('\n');
}
