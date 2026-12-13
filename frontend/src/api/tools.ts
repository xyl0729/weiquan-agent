import { safeFetch, responseError, ApiError } from './http.js';
import { readAiToolCaseSnapshot, type AiToolCaseSnapshot } from './tool-case';
import { DOCUMENT_EXPORT_REVIEW_NOTICE } from '@/composables/useDocumentExportReview';
import { downloadBlob } from '@/utils/download';
import type {
  CustomProviderRequest,
  PlatformProviderId,
  Usage,
  Quota,
} from './types';

export interface LawCorpusLaw {
  law_name: string;
  law_short: string;
  count: number;
}

export interface LawItem {
  ref: string;
  law_name: string;
  article_no: string;
  content: string;
  chapter: string | null;
  effective_date: string;
  source_url: string;
}

export interface LawSearchResponse {
  query: string;
  selected_law: string | null;
  offset: number;
  limit: number;
  total: number;
  total_statutes: number;
  ingested_at: string | null;
  warning: string;
  corpus_notice: string;
  laws: LawCorpusLaw[];
  items: LawItem[];
}

export interface LawSearchOptions {
  q?: string;
  law?: string | null;
  offset?: number;
  limit?: number;
}

export interface MaterialParagraph {
  index: number;
  text: string;
}

export interface MaterialHit {
  kind: 'date' | 'amount' | 'clause';
  label: string;
  excerpt: string;
  paragraph_index: number;
}

export interface MaterialCheck {
  code: string;
  label: string;
  message: string;
  paragraph_index: number | null;
  excerpt: string | null;
}

export interface MaterialSource {
  source_id: string;
  attachment_id: string | null;
  name: string;
  origin: 'pasted_text' | 'confirmed_attachment';
  paragraphs: MaterialParagraph[];
  hits: MaterialHit[];
  checks: MaterialCheck[];
}

export interface EvidenceOutlineItem {
  number: number;
  source_id: string;
  name: string;
  description: string;
}

export interface MaterialReviewResponse {
  mode: 'local_review';
  notice: string;
  source_count: number;
  sources: MaterialSource[];
  evidence_outline: EvidenceOutlineItem[];
}

export interface MaterialReviewRequest {
  text?: string | null;
  attachment_ids?: string[];
}

export type DocumentKind =
  | 'refund_request'
  | 'payment_notice'
  | 'factual_statement'
  | 'complaint_letter';

export type DocumentTone = 'plain' | 'firm' | 'polite';

export type DocumentUse = 'negotiation' | 'complaint' | 'statement';

export interface DocumentPreviewRequest {
  kind: DocumentKind;
  facts: string;
  sender?: string;
  recipient?: string;
  subject?: string;
  request?: string;
  amount?: string;
  deadline?: string;
  date?: string;
}

export interface DocumentPreviewResponse {
  kind: DocumentKind;
  title: string;
  body: string;
  missing_fields: string[];
  notice: string;
  output_format?: 'document' | 'communication';
}

export interface DocumentGenerateRequest extends DocumentPreviewRequest {
  session_id?: string;
  tone?: DocumentTone;
  provider_id?: PlatformProviderId | string | null;
  custom_provider?: CustomProviderRequest | null;
  document_use?: DocumentUse;
  counterparty?: string;
}

export interface DocumentGenerateResponse extends DocumentPreviewResponse, AiToolCaseSnapshot {
  generation_mode: 'ai';
  provider_id: string;
  model: string;
  usage: Usage;
  quota?: Quota | null;
}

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

export function validateQuota(value: unknown): Quota | null {
  if (value === null || value === undefined) return null;
  if (!isObject(value)) throw invalidResponseError();
  const q = value as Record<string, unknown>;
  if ('remaining_total' in q) {
    if (
      typeof q.remaining_total !== 'number' ||
      !Number.isInteger(q.remaining_total) ||
      q.remaining_total < 0 ||
      q.remaining_total > 5
    ) {
      throw invalidResponseError();
    }
    return { remaining_total: q.remaining_total };
  }
  if (!['daily_token_limit', 'used_tokens', 'reserved_tokens', 'remaining_tokens'].every(
    key => typeof q[key] === 'number' && Number.isSafeInteger(q[key]) && q[key] >= 0
  ) || typeof q.day_resets_at !== 'string') throw invalidResponseError();
  const quota = {
    daily_token_limit: q.daily_token_limit as number,
    used_tokens: q.used_tokens as number,
    reserved_tokens: q.reserved_tokens as number,
    remaining_tokens: q.remaining_tokens as number,
    day_resets_at: q.day_resets_at,
  };
  if (quota.daily_token_limit < 1 || quota.remaining_tokens !== Math.max(0,
    quota.daily_token_limit - quota.used_tokens - quota.reserved_tokens)) throw invalidResponseError();
  return quota;
}

export function validateLawSearchResponse(value: unknown): LawSearchResponse {
  if (!isObject(value)) throw invalidResponseError();
  const res = value as Record<string, unknown>;
  if (typeof res.query !== 'string') throw invalidResponseError();
  if (res.selected_law !== null && typeof res.selected_law !== 'string') throw invalidResponseError();
  if (typeof res.offset !== 'number' || !Number.isInteger(res.offset) || res.offset < 0) throw invalidResponseError();
  if (typeof res.limit !== 'number' || !Number.isInteger(res.limit) || res.limit < 1) throw invalidResponseError();
  if (typeof res.total !== 'number' || !Number.isInteger(res.total) || res.total < 0) throw invalidResponseError();
  if (typeof res.total_statutes !== 'number' || !Number.isInteger(res.total_statutes) || res.total_statutes < 0) throw invalidResponseError();
  if (res.ingested_at !== null && typeof res.ingested_at !== 'string') throw invalidResponseError();
  if (typeof res.warning !== 'string') throw invalidResponseError();
  if (typeof res.corpus_notice !== 'string') throw invalidResponseError();
  if (!Array.isArray(res.laws)) throw invalidResponseError();
  for (const law of res.laws) {
    if (!isObject(law)) throw invalidResponseError();
    const l = law as Record<string, unknown>;
    if (typeof l.law_name !== 'string' || typeof l.law_short !== 'string') throw invalidResponseError();
    if (typeof l.count !== 'number' || !Number.isInteger(l.count) || l.count < 0) throw invalidResponseError();
  }
  if (!Array.isArray(res.items)) throw invalidResponseError();
  for (const item of res.items) {
    if (!isObject(item)) throw invalidResponseError();
    const it = item as Record<string, unknown>;
    if (typeof it.ref !== 'string' || typeof it.law_name !== 'string' || typeof it.article_no !== 'string') throw invalidResponseError();
    if (typeof it.content !== 'string') throw invalidResponseError();
    if (it.chapter !== null && typeof it.chapter !== 'string') throw invalidResponseError();
    if (typeof it.effective_date !== 'string') throw invalidResponseError();
    if (typeof it.source_url !== 'string') throw invalidResponseError();
  }
  return res as unknown as LawSearchResponse;
}

export function validateMaterialReviewResponse(value: unknown): MaterialReviewResponse {
  if (!isObject(value)) throw invalidResponseError();
  const res = value as Record<string, unknown>;
  if (res.mode !== 'local_review') throw invalidResponseError();
  if (typeof res.notice !== 'string') throw invalidResponseError();
  if (typeof res.source_count !== 'number' || !Number.isInteger(res.source_count) || res.source_count < 0) throw invalidResponseError();
  if (!Array.isArray(res.sources)) throw invalidResponseError();

  if (res.source_count !== res.sources.length) {
    throw invalidResponseError('材料来源统计数量与实际列表不一致，已停止展示。');
  }

  const validSourceIds = new Set<string>();

  for (const src of res.sources) {
    if (!isObject(src)) throw invalidResponseError();
    const s = src as Record<string, unknown>;
    if (typeof s.source_id !== 'string' || !s.source_id.trim()) throw invalidResponseError();
    if (validSourceIds.has(s.source_id)) {
      throw invalidResponseError('材料来源编号重复，已停止展示。');
    }
    validSourceIds.add(s.source_id);

    if (s.attachment_id !== null && typeof s.attachment_id !== 'string') throw invalidResponseError();
    if (typeof s.name !== 'string') throw invalidResponseError();
    if (s.origin !== 'pasted_text' && s.origin !== 'confirmed_attachment') throw invalidResponseError();
    if (!Array.isArray(s.paragraphs)) throw invalidResponseError();

    const paragraphMap = new Map<number, string>();
    for (const p of s.paragraphs) {
      if (!isObject(p)) throw invalidResponseError();
      const para = p as Record<string, unknown>;
      if (typeof para.index !== 'number' || !Number.isInteger(para.index) || para.index < 1) throw invalidResponseError();
      if (typeof para.text !== 'string') throw invalidResponseError();
      if (paragraphMap.has(para.index)) {
        throw invalidResponseError('材料段落序号重复，已停止展示。');
      }
      paragraphMap.set(para.index, para.text);
    }

    if (!Array.isArray(s.hits)) throw invalidResponseError();
    for (const hit of s.hits) {
      if (!isObject(hit)) throw invalidResponseError();
      const h = hit as Record<string, unknown>;
      if (h.kind !== 'date' && h.kind !== 'amount' && h.kind !== 'clause') throw invalidResponseError();
      if (typeof h.label !== 'string' || typeof h.excerpt !== 'string') throw invalidResponseError();
      if (typeof h.paragraph_index !== 'number' || !Number.isInteger(h.paragraph_index) || h.paragraph_index < 1) throw invalidResponseError();
      const origText = paragraphMap.get(h.paragraph_index);
      if (origText === undefined) {
        throw invalidResponseError('材料关键线索引用的段落不存在，已停止展示。');
      }
      if (!origText.includes(h.excerpt)) {
        throw invalidResponseError('材料关键线索摘录内容非原文段落子串，已停止展示。');
      }
    }

    if (!Array.isArray(s.checks)) throw invalidResponseError();
    for (const check of s.checks) {
      if (!isObject(check)) throw invalidResponseError();
      const c = check as Record<string, unknown>;
      if (typeof c.code !== 'string' || typeof c.label !== 'string' || typeof c.message !== 'string') throw invalidResponseError();
      if (c.paragraph_index !== null && (typeof c.paragraph_index !== 'number' || !Number.isInteger(c.paragraph_index) || c.paragraph_index < 1)) throw invalidResponseError();
      if (c.excerpt !== null && typeof c.excerpt !== 'string') throw invalidResponseError();
      if (c.paragraph_index === null && c.excerpt !== null) {
        throw invalidResponseError('材料审查提示未指定段落时不得包含摘录，已停止展示。');
      }
      if (typeof c.paragraph_index === 'number') {
        const origText = paragraphMap.get(c.paragraph_index);
        if (origText === undefined) {
          throw invalidResponseError('材料审查提示引用的段落不存在，已停止展示。');
        }
        if (typeof c.excerpt === 'string' && !origText.includes(c.excerpt)) {
          throw invalidResponseError('材料审查提示摘录内容非原文段落子串，已停止展示。');
        }
      }
    }
  }

  if (!Array.isArray(res.evidence_outline)) throw invalidResponseError();
  for (const item of res.evidence_outline) {
    if (!isObject(item)) throw invalidResponseError();
    const outline = item as Record<string, unknown>;
    if (typeof outline.number !== 'number' || !Number.isInteger(outline.number) || outline.number < 1) throw invalidResponseError();
    if (typeof outline.source_id !== 'string' || typeof outline.name !== 'string' || typeof outline.description !== 'string') throw invalidResponseError();
    if (!validSourceIds.has(outline.source_id)) {
      throw invalidResponseError('证据目录条目引用的材料来源不存在，已停止展示。');
    }
  }
  return res as unknown as MaterialReviewResponse;
}

export function validateDocumentPreviewResponse(
  value: unknown,
  expectedKind?: DocumentKind
): DocumentPreviewResponse {
  if (!isObject(value)) throw invalidResponseError();
  const res = value as Record<string, unknown>;
  const validKinds: DocumentKind[] = ['refund_request', 'payment_notice', 'factual_statement', 'complaint_letter'];
  if (!validKinds.includes(res.kind as DocumentKind)) {
    throw invalidResponseError();
  }
  if (expectedKind && res.kind !== expectedKind) {
    throw invalidResponseError(`返回的文书类型与请求类型不一致，已停止展示。`);
  }
  if (typeof res.title !== 'string') throw invalidResponseError();
  if (typeof res.body !== 'string') throw invalidResponseError();
  if (!Array.isArray(res.missing_fields) || res.missing_fields.some(f => typeof f !== 'string')) throw invalidResponseError();
  if (typeof res.notice !== 'string') throw invalidResponseError();
  return res as unknown as DocumentPreviewResponse;
}

export function validateDocumentGenerateResponse(
  value: unknown,
  expectedKind?: DocumentKind
): DocumentGenerateResponse {
  const base = validateDocumentPreviewResponse(value, expectedKind);
  const res = value as Record<string, unknown>;
  if (res.generation_mode !== 'ai') {
    throw invalidResponseError('AI文书起草返回的模式无效，已停止展示。');
  }
  if (res.output_format !== undefined && res.output_format !== 'document' && res.output_format !== 'communication') throw invalidResponseError();
  if (typeof res.provider_id !== 'string') throw invalidResponseError();
  if (typeof res.model !== 'string') throw invalidResponseError();
  if (!isObject(res.usage)) throw invalidResponseError();
  const u = res.usage as Record<string, unknown>;
  if (
    typeof u.input_tokens !== 'number' ||
    typeof u.output_tokens !== 'number' ||
    typeof u.total_tokens !== 'number'
  ) {
    throw invalidResponseError();
  }
  const validatedQuota = validateQuota(res.quota);
  return {
    ...base,
    ...readAiToolCaseSnapshot(res),
    generation_mode: 'ai',
    provider_id: res.provider_id,
    model: res.model,
    usage: res.usage as unknown as Usage,
    quota: validatedQuota,
  };
}

async function requestToolsJson<T>(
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
    if (err.code === 'material_confirmation_required') {
      err.userMessage = '所选附件尚未核对确认，请先核对文字内容后再审阅。';
    } else if (err.code === 'material_review_limit') {
      err.userMessage = '材料字数或段落数超出限制（最多12,000字或500段），请精简后重试。';
    } else if (err.code === 'law_library_unavailable') {
      err.userMessage = '本地法规库暂不可用，请稍后重试。';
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

export async function searchLaws(
  options: LawSearchOptions = {},
  signal?: AbortSignal
): Promise<LawSearchResponse> {
  const params = new URLSearchParams();
  if (options.q && options.q.trim()) {
    if (options.q.trim().length > 120) {
      throw invalidRequestError('检索关键词最多120字。');
    }
    params.set('q', options.q.trim());
  }
  if (options.law && options.law.trim()) {
    if (options.law.trim().length > 120) {
      throw invalidRequestError('法规名称最多120字。');
    }
    params.set('law', options.law.trim());
  }
  if (options.offset !== undefined && options.offset !== null) {
    if (!Number.isInteger(options.offset) || options.offset < 0) {
      throw invalidRequestError('分页 offset 必须为非负整数。');
    }
    params.set('offset', String(options.offset));
  }
  if (options.limit !== undefined && options.limit !== null) {
    if (!Number.isInteger(options.limit) || options.limit < 1 || options.limit > 50) {
      throw invalidRequestError('分页 limit 必须为1至50之间的整数。');
    }
    params.set('limit', String(options.limit));
  }
  const queryString = params.toString();
  const url = queryString ? `/api/tools/laws?${queryString}` : '/api/tools/laws';
  return requestToolsJson(url, { method: 'GET' }, validateLawSearchResponse, signal);
}

export async function reviewMaterials(
  payload: MaterialReviewRequest,
  signal?: AbortSignal
): Promise<MaterialReviewResponse> {
  const hasText = typeof payload.text === 'string' && payload.text.trim().length > 0;
  const hasAttachments = Array.isArray(payload.attachment_ids) && payload.attachment_ids.length > 0;

  if (hasText && hasAttachments) {
    throw invalidRequestError('粘贴文本与上传附件只能二选一，不可同时提交。');
  }
  if (!hasText && !hasAttachments) {
    throw invalidRequestError('请提供审阅材料文本或选择已确认附件。');
  }

  const body: Record<string, unknown> = {};
  if (hasText) {
    const text = payload.text!.trim();
    if (text.length > 12000) {
      throw invalidRequestError('材料文本超出12,000字上限，请精简或分段处理。');
    }
    body.text = text;
  } else if (hasAttachments) {
    if (payload.attachment_ids!.length > 3) {
      throw invalidRequestError('单次审阅最多支持3个附件。');
    }
    const uniqueIds = Array.from(new Set(payload.attachment_ids!));
    if (uniqueIds.length !== payload.attachment_ids!.length) {
      throw invalidRequestError('附件列表不能包含重复附件。');
    }
    body.attachment_ids = uniqueIds;
  }

  return requestToolsJson(
    '/api/tools/materials/review',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
    validateMaterialReviewResponse,
    signal
  );
}

const CONTROL_CHARS_REGEX = /[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/;
const NEWLINE_REGEX = /[\r\n]/;

const SHORT_FIELDS: Array<[keyof DocumentPreviewRequest, number, string]> = [
  ['sender', 120, '申请人/发件人'],
  ['recipient', 120, '被申请人/收件人'],
  ['subject', 200, '主旨事由'],
  ['amount', 80, '涉及金额'],
  ['deadline', 100, '履行期限'],
  ['date', 40, '文书日期'],
];

function validateDocumentFields(payload: DocumentPreviewRequest): Record<string, string> {
  const validKinds: DocumentKind[] = ['refund_request', 'payment_notice', 'factual_statement', 'complaint_letter'];
  if (!validKinds.includes(payload.kind)) {
    throw invalidRequestError('不支持的文书类型。');
  }
  if (!payload.facts || !payload.facts.trim()) {
    throw invalidRequestError('事实经过为必填项。');
  }
  if (payload.facts.trim().length > 4000) {
    throw invalidRequestError('事实经过最多4,000字。');
  }
  if (CONTROL_CHARS_REGEX.test(payload.facts)) {
    throw invalidRequestError('事实经过包含非法控制字符。');
  }

  const body: Record<string, string> = {
    kind: payload.kind,
    facts: payload.facts.trim(),
  };

  for (const [key, maxLen, label] of SHORT_FIELDS) {
    const val = payload[key];
    if (val !== undefined && val !== null && typeof val === 'string') {
      const trimmed = val.trim();
      if (trimmed.length > maxLen) {
        throw invalidRequestError(`${label}最多${maxLen}字。`);
      }
      if (NEWLINE_REGEX.test(trimmed)) {
        throw invalidRequestError(`${label}禁止换行。`);
      }
      if (CONTROL_CHARS_REGEX.test(trimmed)) {
        throw invalidRequestError(`${label}包含非法控制字符。`);
      }
      body[key] = trimmed;
    }
  }

  if (payload.request !== undefined && payload.request !== null && typeof payload.request === 'string') {
    const trimmedReq = payload.request.trim();
    if (trimmedReq.length > 2000) {
      throw invalidRequestError('具体诉求最多2,000字。');
    }
    if (CONTROL_CHARS_REGEX.test(trimmedReq)) {
      throw invalidRequestError('具体诉求包含非法控制字符。');
    }
    body.request = trimmedReq;
  }

  return body;
}

export async function previewDocument(
  payload: DocumentPreviewRequest,
  signal?: AbortSignal
): Promise<DocumentPreviewResponse> {
  const body = validateDocumentFields(payload);

  return requestToolsJson(
    '/api/tools/documents/preview',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
    (val) => validateDocumentPreviewResponse(val, payload.kind),
    signal
  );
}

export async function generateDocument(
  payload: DocumentGenerateRequest,
  signal?: AbortSignal
): Promise<DocumentGenerateResponse> {
  const baseBody = validateDocumentFields(payload);

  if (payload.tone !== undefined && payload.tone !== null) {
    if (!['plain', 'firm', 'polite'].includes(payload.tone)) {
      throw invalidRequestError('不支持的语气选项。');
    }
  }

  const hasProviderId = Boolean(payload.provider_id);
  const hasCustomProvider = Boolean(payload.custom_provider);

  if (hasProviderId && hasCustomProvider) {
    throw invalidRequestError('provider_id 与 custom_provider 不能同时提供。');
  }

  const body: Record<string, unknown> = {
    ...baseBody,
    tone: payload.tone || 'plain',
  };
  if (payload.session_id) body.session_id = payload.session_id;

  if (payload.document_use !== undefined && payload.document_use !== null) {
    if (!['negotiation', 'complaint', 'statement'].includes(payload.document_use)) {
      throw invalidRequestError('不支持的文书用途。');
    }
    body.document_use = payload.document_use;
  }

  if (payload.counterparty !== undefined && payload.counterparty !== null && typeof payload.counterparty === 'string') {
    const trimmed = payload.counterparty.trim();
    if (trimmed.length > 120) {
      throw invalidRequestError('被投诉对象最多120字。');
    }
    if (NEWLINE_REGEX.test(trimmed)) {
      throw invalidRequestError('被投诉对象禁止换行。');
    }
    if (CONTROL_CHARS_REGEX.test(trimmed)) {
      throw invalidRequestError('被投诉对象包含非法控制字符。');
    }
    if (trimmed.length > 0) {
      body.counterparty = trimmed;
    }
  }

  if (hasCustomProvider) {
    const cp = payload.custom_provider!;
    if (!cp.base_url || !cp.model || !cp.api_key || !cp.data_processing_accepted) {
      throw invalidRequestError('自有模型配置不完整或未同意数据处理条款。');
    }
    body.custom_provider = cp;
  } else if (hasProviderId) {
    body.provider_id = payload.provider_id;
  }

  return requestToolsJson(
    '/api/tools/documents/generate',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
    (val) => validateDocumentGenerateResponse(val, payload.kind),
    signal
  );
}

export function generateSafeDownloadFilename(prefix: string): string {
  const cleanPrefix = prefix.toLowerCase().replace(/[^a-z0-9_-]/g, '') || 'document';
  const timestamp = Date.now();
  const randomSuffix = Math.random().toString(36).substring(2, 8);
  return `${cleanPrefix}-${timestamp}-${randomSuffix}.txt`;
}

export function downloadTextFile(filename: string, content: string): void {
  const fullText = content.endsWith(DOCUMENT_EXPORT_REVIEW_NOTICE) ? content : `${content}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`;
  const blob = new Blob([fullText], { type: 'text/plain;charset=utf-8' });
  downloadBlob(blob, filename);
}

export function formatEvidenceOutlineAsText(
  outline: EvidenceOutlineItem[],
  sources: MaterialSource[]
): string {
  const lines: string[] = [];
  lines.push('【材料证据目录】');
  lines.push(`导出时间：${new Date().toLocaleString('zh-CN')}`);
  lines.push('提示：本目录由本地材料审阅工具自动整理生成，仅作为证据线索梳理参考，不构成法定证据效力或法律结论。请核对原件后完善证明事项。');
  lines.push('');
  lines.push('--------------------------------------------------');
  lines.push('序号 | 证据名称 | 拟证明事项');
  lines.push('--------------------------------------------------');

  for (const item of outline) {
    lines.push(`${item.number} | ${item.name} | ${item.description}`);
  }
  lines.push('--------------------------------------------------');
  lines.push('');

  if (sources.length > 0) {
    lines.push('【材料来源明细与提取线索】');
    for (const src of sources) {
      lines.push(`\n[来源 ${src.name}] (${src.origin === 'pasted_text' ? '直接粘贴文本' : '已确认附件'})`);
      if (src.hits.length > 0) {
        lines.push('  关键线索：');
        for (const h of src.hits) {
          lines.push(`    - [${h.label}] 第${h.paragraph_index}段: "${h.excerpt}"`);
        }
      }
      if (src.checks.length > 0) {
        lines.push('  审查提示：');
        for (const c of src.checks) {
          const para = c.paragraph_index ? ` (第${c.paragraph_index}段)` : '';
          lines.push(`    - [${c.label}]${para}: ${c.message}`);
        }
      }
    }
  }

  return lines.join('\n');
}

export function formatDocumentAsText(title: string, body: string): string {
  const lines: string[] = [];
  lines.push(`【${title.trim() || '维权文书'}】`);
  lines.push('');
  lines.push(body);
  lines.push('');
  lines.push('--------------------------------------------------');
  lines.push('声明：本文书草稿由要素式文书起草工具辅助生成，内容仅供参考，不具有律师函或司法裁判文书效力。请根据实际情况核对修改并妥善保存。仅在点击保存版本至案件时存入该案件；下载/复制不会自动发送。');
  return lines.join('\n');
}

export function formatLawItemAsText(item: LawItem): string {
  const parts: string[] = [];
  const title = `${item.law_name} ${item.article_no}`.trim();
  if (item.chapter) {
    parts.push(`【${title}】（${item.chapter}）`);
  } else {
    parts.push(`【${title}】`);
  }
  parts.push(item.content);
  if (item.source_url) {
    parts.push(`官方来源：${item.source_url}`);
  }
  return parts.join('\n');
}

export async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fallback
    }
  }
  if (typeof document !== 'undefined') {
    const active = document.activeElement as HTMLElement | null | undefined;
    const previousFocus =
      active && typeof active.focus === 'function' ? active : null;
    let textarea: HTMLTextAreaElement | null = null;
    let appended = false;
    try {
      textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.className = 'clipboard-copy-buffer';
      textarea.setAttribute?.('aria-hidden', 'true');
      textarea.tabIndex = -1;
      document.body.appendChild(textarea);
      appended = true;
      textarea.focus();
      textarea.select();
      return Boolean(document.execCommand('copy'));
    } catch {
      return false;
    } finally {
      if (textarea && appended) {
        try {
          document.body?.removeChild?.(textarea);
        } catch {
          // ignore cleanup errors
        }
      }
      if (
        previousFocus &&
        previousFocus !== textarea &&
        previousFocus.isConnected &&
        !previousFocus.closest?.('[inert]')
      ) {
        try {
          previousFocus.focus();
        } catch {
          // ignore focus restoration errors
        }
      }
    }
  }
  return false;
}
