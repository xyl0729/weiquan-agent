import { safeFetch, responseError, ApiError } from './http.js';
import type {
  CaseOverviewQuery,
  CaseOverviewResponse,
  CaseOverviewItem,
  CaseOverviewReminderItem,
  CaseOverviewMissingEvidenceItem,
} from './case-overview-types';

export type * from './case-overview-types';

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Returns today's date formatted as YYYY-MM-DD using local time (not UTC).
 */
export function getLocalTodayDate(date: Date = new Date()): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function isValidIsoDate(str: unknown): str is string {
  if (typeof str !== 'string' || !DATE_PATTERN.test(str)) return false;
  const parts = str.split('-').map(Number);
  const y = parts[0];
  const m = parts[1];
  const d = parts[2];
  if (y === undefined || m === undefined || d === undefined) return false;
  if (m < 1 || m > 12 || d < 1 || d > 31) return false;
  const date = new Date(Date.UTC(y, m - 1, d));
  return (
    date.getUTCFullYear() === y &&
    date.getUTCMonth() === m - 1 &&
    date.getUTCDate() === d
  );
}

function isObject(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val);
}

function isNonNegativeInt(val: unknown): val is number {
  return typeof val === 'number' && Number.isInteger(val) && val >= 0;
}

function invalidResponseError(message = '服务返回的待办数据未通过完整性检查，已停止展示。'): ApiError {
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

export function validateCaseOverviewResponse(val: unknown): CaseOverviewResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (!isValidIsoDate(val.today)) throw invalidResponseError();
  if (typeof val.notice !== 'string') throw invalidResponseError();
  if (!isNonNegativeInt(val.total)) throw invalidResponseError();
  if (!isNonNegativeInt(val.offset)) throw invalidResponseError();
  if (typeof val.limit !== 'number' || !Number.isInteger(val.limit) || val.limit < 1 || val.limit > 50) {
    throw invalidResponseError();
  }

  if (!isObject(val.summary)) throw invalidResponseError();
  if (
    !isNonNegativeInt(val.summary.cases) ||
    !isNonNegativeInt(val.summary.overdue) ||
    !isNonNegativeInt(val.summary.today) ||
    !isNonNegativeInt(val.summary.upcoming) ||
    !isNonNegativeInt(val.summary.missing_evidence)
  ) {
    throw invalidResponseError();
  }

  if (!Array.isArray(val.items)) throw invalidResponseError();

  const items: CaseOverviewItem[] = [];
  for (const item of val.items) {
    if (!isObject(item)) throw invalidResponseError();
    if (typeof item.session_id !== 'string' || !UUID_PATTERN.test(item.session_id)) throw invalidResponseError();
    if (typeof item.title !== 'string' || item.title.length > 80) throw invalidResponseError();
    if (typeof item.archived !== 'boolean') throw invalidResponseError();
    if (item.updated_at !== null && typeof item.updated_at !== 'string') throw invalidResponseError();

    if (!Array.isArray(item.reminders)) throw invalidResponseError();
    if (item.reminders.length > 50) throw invalidResponseError();
    const reminders: CaseOverviewReminderItem[] = [];
    for (const r of item.reminders) {
      if (!isObject(r)) throw invalidResponseError();
      if (typeof r.id !== 'string' || !UUID_PATTERN.test(r.id)) throw invalidResponseError();
      if (typeof r.title !== 'string') throw invalidResponseError();
      if (!isValidIsoDate(r.date)) throw invalidResponseError();
      if (r.done !== false) throw invalidResponseError();
      reminders.push({
        id: r.id,
        title: r.title,
        date: r.date,
        done: r.done,
      });
    }

    if (!Array.isArray(item.missing_evidence)) throw invalidResponseError();
    if (item.missing_evidence.length > 50) throw invalidResponseError();
    const missing_evidence: CaseOverviewMissingEvidenceItem[] = [];
    for (const m of item.missing_evidence) {
      if (!isObject(m)) throw invalidResponseError();
      if (typeof m.id !== 'string' || !UUID_PATTERN.test(m.id)) throw invalidResponseError();
      if (typeof m.name !== 'string') throw invalidResponseError();
      missing_evidence.push({
        id: m.id,
        name: m.name,
      });
    }

    items.push({
      session_id: item.session_id,
      title: item.title,
      archived: item.archived,
      updated_at: item.updated_at,
      reminders,
      missing_evidence,
    });
  }

  return {
    today: val.today,
    notice: val.notice,
    total: val.total,
    offset: val.offset,
    limit: val.limit,
    summary: {
      cases: val.summary.cases,
      overdue: val.summary.overdue,
      today: val.summary.today,
      upcoming: val.summary.upcoming,
      missing_evidence: val.summary.missing_evidence,
    },
    items,
  };
}

export async function getCaseOverview(
  query: CaseOverviewQuery,
  signal?: AbortSignal
): Promise<CaseOverviewResponse> {
  if (!query || !isValidIsoDate(query.today)) {
    throw invalidRequestError('缺少或无效的本地日期参数。');
  }

  const params = new URLSearchParams();
  params.set('today', query.today);

  if (query.scope !== undefined) {
    if (!['active', 'archived', 'all'].includes(query.scope)) {
      throw invalidRequestError('无效的归档范围参数。');
    }
    params.set('scope', query.scope);
  }

  if (query.filter !== undefined) {
    if (!['all', 'overdue', 'today', 'upcoming', 'missing_evidence'].includes(query.filter)) {
      throw invalidRequestError('无效的事项筛选参数。');
    }
    params.set('filter', query.filter);
  }

  if (query.q !== undefined && query.q !== null && query.q !== '') {
    params.set('q', query.q.slice(0, 100));
  }

  if (query.offset !== undefined) {
    if (!Number.isInteger(query.offset) || query.offset < 0) {
      throw invalidRequestError('无效的分页偏移参数。');
    }
    params.set('offset', String(query.offset));
  }

  if (query.limit !== undefined) {
    if (!Number.isInteger(query.limit) || query.limit < 1 || query.limit > 50) {
      throw invalidRequestError('无效的分页数量参数。');
    }
    params.set('limit', String(query.limit));
  }

  const url = `/api/sessions/workbench/overview?${params.toString()}`;
  const response = await safeFetch(url, {
    method: 'GET',
    signal,
  });

  if (!response.ok) {
    const err = await responseError(response);
    if (response.status === 401) {
      err.userMessage = '请先登录账户后再查看案件待办总览。';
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
    return validateCaseOverviewResponse(payload);
  } catch (cause) {
    if (cause instanceof ApiError) {
      throw cause;
    }
    throw invalidResponseError();
  }
}
