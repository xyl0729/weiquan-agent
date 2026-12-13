import { safeFetch, responseError, ApiError } from './http.js';

export const MAX_TABLES_ZIP_SIZE = 5 * 1024 * 1024; // 5MB

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export interface WorkbenchTableExportParams {
  expected_latest_turn_id: string;
  expected_revision: number;
  redact?: boolean;
}

export interface WorkbenchTableExportResult {
  blob: Blob;
  filename: string;
  media_type: string;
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

export function assertUuid(value: unknown, label = '标识符'): asserts value is string {
  if (typeof value !== 'string' || !UUID_PATTERN.test(value)) {
    throw invalidRequestError(`无效的${label}。`);
  }
}

export function isValidZipSignature(bytes: Uint8Array): boolean {
  if (bytes.length < 4) return false;
  return (
    bytes[0] === 0x50 &&
    bytes[1] === 0x4b &&
    bytes[2] === 0x03 &&
    bytes[3] === 0x04
  );
}

export function resolveSafeZipFilename(_contentDisposition: string | null | undefined, sessionId: string): string {
  return `weiquan-tables-${sessionId}.zip`;
}

export async function getWorkbenchTablesZip(
  sessionId: string,
  params: WorkbenchTableExportParams,
  signal?: AbortSignal
): Promise<WorkbenchTableExportResult> {
  assertUuid(sessionId, '会话编号');
  if (!params || typeof params !== 'object') {
    throw invalidRequestError('无效的导出请求参数。');
  }
  assertUuid(params.expected_latest_turn_id, '预期轮次编号');
  if (
    typeof params.expected_revision !== 'number' ||
    !Number.isInteger(params.expected_revision) ||
    params.expected_revision < 0
  ) {
    throw invalidRequestError('缺少或非法的 expected_revision 版本号。');
  }
  const redact = params.redact !== undefined ? params.redact : true;
  if (typeof redact !== 'boolean') {
    throw invalidRequestError('redact 参数必须为布尔值。');
  }

  const query = new URLSearchParams({
    expected_latest_turn_id: params.expected_latest_turn_id,
    expected_revision: String(params.expected_revision),
    redact: String(redact),
  });

  const url = `/api/sessions/${encodeURIComponent(sessionId)}/workbench/tables.zip?${query.toString()}`;

  const response = await safeFetch(url, {
    method: 'GET',
    headers: {
      Accept: 'application/zip',
    },
    signal,
  });

  if (!response.ok) {
    const err = await responseError(response);
    if (response.status === 409) {
      err.userMessage = err.userMessage || '工作台记录已被修改或案情已更新，请刷新核对后再下载。';
    } else if (response.status === 404) {
      err.userMessage = err.userMessage || '当前案件不存在或已失效。';
    } else if (response.status === 401) {
      err.userMessage = err.userMessage || '登录已过期或未授权，请重新登录。';
    }
    throw err;
  }

  const rawContentType = response.headers.get('content-type') || '';
  const rawMime = rawContentType.split(';')[0] || '';
  const mime = rawMime.trim().toLowerCase();
  if (mime !== 'application/zip' && mime !== 'application/x-zip-compressed') {
    throw invalidResponseError('响应类型不正确，非ZIP格式。');
  }

  const contentLength = response.headers.get('content-length');
  if (contentLength) {
    const len = Number(contentLength);
    if (!Number.isNaN(len) && len > MAX_TABLES_ZIP_SIZE) {
      throw invalidResponseError('导出文件超过大小限制（5MB）。');
    }
  }

  let buffer: ArrayBuffer;
  try {
    buffer = await response.arrayBuffer();
  } catch {
    throw invalidResponseError('读取导出文件失败。');
  }

  if (buffer.byteLength > MAX_TABLES_ZIP_SIZE) {
    throw invalidResponseError('导出文件超过大小限制（5MB）。');
  }

  if (buffer.byteLength < 4) {
    throw invalidResponseError('导出文件已损坏或不完整。');
  }

  const bytes = new Uint8Array(buffer);
  if (!isValidZipSignature(bytes)) {
    throw invalidResponseError('导出文件签名无效，非合法ZIP格式。');
  }

  const safeFilename = resolveSafeZipFilename(
    response.headers.get('content-disposition'),
    sessionId
  );

  const blob = new Blob([buffer], { type: 'application/zip' });
  return {
    blob,
    filename: safeFilename,
    media_type: 'application/zip',
  };
}

export const fetchWorkbenchTablesZip = getWorkbenchTablesZip;
