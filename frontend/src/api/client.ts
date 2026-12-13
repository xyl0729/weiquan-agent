/** Same-origin API plus POST SSE. Never replay a consultation automatically. */
export * from './http.js';
export * from './workbench';
export * from './battle-pack';
export * from './case-overview';
export type * from './account-types';
import { ApiError, safeFetch, responseError, validateConsultResponse } from './http.js';
import { PROGRESS_STEPS } from './types';
import type { ConsultPreviewEvent, ConsultRequest, ConsultResponse, CoverageMode, PreviewStatute, StageEvent } from './types';

export interface StreamOptions {
  trial?: boolean;
  signal?: AbortSignal;
  onStage?: (stage: StageEvent) => void;
  onPreview?: (preview: ConsultPreviewEvent) => void;
}
function protocolError(): ApiError {
  return new ApiError({ code: 'invalid_response', message: 'Invalid consultation stream', userMessage: '答复传输不完整，请先查看历史记录，避免重复提交。', retryable: false });
}
function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

const VALID_COVERAGE_MODES: ReadonlySet<string> = new Set(['formal', 'unverified_guidance', 'emergency_guidance']);
const VALID_BASIS_SCOPES: ReadonlySet<string> = new Set(['case_specific', 'general']);
const DEFAULT_PREVIEW_NOTICE = '以下为本地法规库已核法条与规则整理的准备方向，完整答复仍在核对生成中。';
const PREVIEW_MAX_STATUTES = 4;
const PREVIEW_MAX_EVIDENCE = 5;

function boundedText(value: unknown, maxChars: number): string {
  if (typeof value !== 'string') return '';
  const compact = value.replace(/\s+/g, ' ').trim();
  if (!compact) return '';
  const chars = Array.from(compact);
  return chars.length <= maxChars ? compact : `${chars.slice(0, maxChars - 1).join('').trimEnd()}…`;
}

/** Strictly parse and sanitize a deterministic SSE `event: preview` payload. */
export function parseConsultPreviewEvent(raw: unknown): ConsultPreviewEvent | null {
  if (!object(raw) || raw.kind !== 'deterministic_preview') return null;
  if (typeof raw.coverage_mode !== 'string' || !VALID_COVERAGE_MODES.has(raw.coverage_mode)) return null;
  if (raw.coverage_mode === 'emergency_guidance') return null;

  const statutes: PreviewStatute[] = [];
  const seenRefs = new Set<string>();
  if (Array.isArray(raw.statutes)) {
    for (const entry of raw.statutes) {
      if (!object(entry)) continue;
      const ref = boundedText(entry.ref, 120);
      const lawName = boundedText(entry.law_name, 120);
      const articleNo = boundedText(entry.article_no, 60);
      const summary = boundedText(entry.summary, 120);
      const scope = typeof entry.basis_scope === 'string' && VALID_BASIS_SCOPES.has(entry.basis_scope)
        ? (entry.basis_scope as 'case_specific' | 'general')
        : null;
      if (!ref || !lawName || !articleNo || !summary || !scope || seenRefs.has(ref)) continue;
      seenRefs.add(ref);
      statutes.push({
        ref,
        law_name: lawName,
        article_no: articleNo,
        summary,
        basis_scope: scope,
      });
      if (statutes.length >= PREVIEW_MAX_STATUTES) break;
    }
  }

  const evidenceDirections: string[] = [];
  const seenEvidence = new Set<string>();
  if (Array.isArray(raw.evidence_directions)) {
    for (const entry of raw.evidence_directions) {
      const item = boundedText(entry, 120);
      if (!item || seenEvidence.has(item)) continue;
      seenEvidence.add(item);
      evidenceDirections.push(item);
      if (evidenceDirections.length >= PREVIEW_MAX_EVIDENCE) break;
    }
  }

  if (!statutes.length && !evidenceDirections.length) return null;

  const topicLabel = boundedText(raw.topic_label, 60) || null;
  const notice = boundedText(raw.notice, 120) || DEFAULT_PREVIEW_NOTICE;

  return {
    kind: 'deterministic_preview',
    topic_label: topicLabel,
    coverage_mode: raw.coverage_mode as CoverageMode,
    statutes,
    evidence_directions: evidenceDirections,
    notice,
  };
}

export async function consultStream(payload: ConsultRequest, options: StreamOptions = {}): Promise<ConsultResponse> {
  if (options.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  if (!payload.message.trim() || (options.trial && payload.attachment_ids?.length)) {
    throw new ApiError({ code: 'invalid_request', message: 'Invalid consultation request', userMessage: options.trial ? '试用模式暂不支持附件，请登录后上传。' : '请先填写咨询内容。' });
  }
  const controller = new AbortController();
  const abort = () => controller.abort();
  options.signal?.addEventListener('abort', abort, { once: true });
  // Await headers with the legacy bound, then honor the server's configured
  // pipeline budget. Heartbeats never reset this absolute request deadline.
  const started = performance.now();
  let timeout = setTimeout(abort, 75_000);
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  try {
    const body: ConsultRequest = { ...payload };
    if (body.custom_provider && body.provider_id) {
      throw new ApiError({ code: 'invalid_request', message: '平台模型和自有API不能同时选择。', userMessage: '平台模型和自有API不能同时选择。' });
    }
    if (options.trial) {
      delete body.attachment_ids;
      delete body.custom_provider;
      delete body.provider_id;
    }
    const response = await safeFetch(options.trial ? '/api/trial/consult/stream' : '/api/consult/stream', {
      method: 'POST',
      headers: { Accept: 'text/event-stream' },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!response.ok) throw await responseError(response);
    if (!response.headers.get('Content-Type')?.toLowerCase().includes('text/event-stream') || !response.body) throw protocolError();
    const budget = Number(response.headers.get('X-Consult-Timeout-Ms'));
    if (Number.isInteger(budget) && budget >= 75_000 && budget <= 255_000) {
      clearTimeout(timeout);
      timeout = setTimeout(abort, Math.max(0, budget - (performance.now() - started)));
    }
    reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8', { fatal: true });
    let buffer = '';
    let reached = -1;
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, '\n');
      if (buffer.length > 2_000_000) throw protocolError();
      let end: number;
      while ((end = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, end); buffer = buffer.slice(end + 2);
        let event = ''; const data: string[] = [];
        for (const line of frame.split('\n')) {
          if (line.startsWith(':')) continue;
          const colon = line.indexOf(':');
          const field = colon < 0 ? line : line.slice(0, colon);
          let content = colon < 0 ? '' : line.slice(colon + 1);
          if (content.startsWith(' ')) content = content.slice(1);
          if (field === 'event') event = content;
          if (field === 'data') data.push(content);
        }
        if (!data.length || !['stage', 'preview', 'result', 'error'].includes(event)) continue;
        let item: unknown;
        try {
          item = JSON.parse(data.join('\n'));
        } catch {
          if (event === 'preview') continue;
          throw protocolError();
        }
        if (event === 'stage') {
          if (!object(item) || typeof item.index !== 'number' || !Number.isInteger(item.index)) continue;
          const step = PROGRESS_STEPS[item.index];
          if (!step || item.step !== step.id || item.index <= reached) continue;
          reached = item.index;
          if (!controller.signal.aborted && !options.signal?.aborted) {
            options.onStage?.({ step: step.id, index: reached, label: step.label });
          }
        } else if (event === 'preview') {
          if (controller.signal.aborted || options.signal?.aborted) continue;
          const parsedPreview = parseConsultPreviewEvent(item);
          if (parsedPreview) {
            options.onPreview?.(parsedPreview);
          }
        } else if (event === 'error') {
          const status = object(item) && typeof item.status === 'number' && item.status >= 400 && item.status <= 599 ? item.status : 500;
          throw await responseError(new Response(JSON.stringify(item), { status, headers: { 'Content-Type': 'application/json' } }));
        } else {
          return validateConsultResponse(item);
        }
      }
      if (done) throw protocolError();
    }
  } catch (error) {
    if (options.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    if (controller.signal.aborted) {
      throw new ApiError({ code: 'consult_timeout', message: 'Consultation stream timed out', userMessage: '等待时间较长，服务端可能仍处理。请先查看历史记录，不要重复发送。', retryable: false });
    }
    if (error instanceof ApiError) throw error;
    throw protocolError();
  } finally {
    clearTimeout(timeout);
    options.signal?.removeEventListener('abort', abort);
    if (reader) { await reader.cancel().catch(() => {}); reader.releaseLock(); }
  }
}
