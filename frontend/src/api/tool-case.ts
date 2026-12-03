import { ApiError } from './http.js';

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function activeToolSessionId(identity: string, sessionId?: string | null): string | undefined {
  return (identity === 'account' || identity === 'local') && sessionId && uuid.test(sessionId)
    ? sessionId
    : undefined;
}

export interface AiToolCaseSnapshot {
  session_id?: string | null;
  material_snapshot_fingerprint?: string | null;
}

export function readAiToolCaseSnapshot(value: Record<string, unknown>): AiToolCaseSnapshot {
  const fields: AiToolCaseSnapshot = {};
  for (const key of ['session_id', 'material_snapshot_fingerprint'] as const) {
    const field = value[key];
    if (field === undefined) continue;
    if (typeof field !== 'string' && field !== null) {
      throw new ApiError({
        code: 'invalid_response',
        status: 500,
        message: 'Invalid AI tool case metadata',
        userMessage: 'AI 工具返回的案件信息格式无效，已停止展示。',
        retryable: true,
      });
    }
    fields[key] = field;
  }
  return fields;
}
