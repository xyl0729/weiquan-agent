/** Same-origin API plus POST SSE. Never replay a consultation automatically. */
export * from './http.js';
export * from './workbench';
export * from './case-overview';
export type * from './account-types';
import { ApiError, safeFetch, responseError, validateConsultResponse } from './http.js';
import { PROGRESS_STEPS } from './types';
import type { ConsultRequest, ConsultResponse, StageEvent } from './types';

export interface StreamOptions {
  trial?: boolean;
  signal?: AbortSignal;
  onStage?: (stage: StageEvent) => void;
}
function protocolError(): ApiError {
  return new ApiError({ code: 'invalid_response', message: 'Invalid consultation stream', userMessage: '答复传输不完整，请先查看历史记录，避免重复提交。', retryable: false });
}
function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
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
        if (!data.length || !['stage', 'result', 'error'].includes(event)) continue;
        let item: unknown;
        try { item = JSON.parse(data.join('\n')); } catch { throw protocolError(); }
        if (event === 'stage') {
          if (!object(item) || typeof item.index !== 'number' || !Number.isInteger(item.index)) continue;
          const step = PROGRESS_STEPS[item.index];
          if (!step || item.step !== step.id || item.index <= reached) continue;
          reached = item.index;
          options.onStage?.({ step: step.id, index: reached, label: step.label });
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
