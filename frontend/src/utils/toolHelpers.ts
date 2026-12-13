import type { SharedMaterialSource } from '@/utils/shared-material';
import type { DocumentVersionMetadata } from '@/api/workbench';

export interface RecoverableDocumentVersion {
  title: string;
  body: string;
  kind?: string;
  metadata?: DocumentVersionMetadata | null;
}

export interface ToolHandle {
  isDirty: (() => boolean) | boolean;
  reset: () => void;
  getRawSources?: () => SharedMaterialSource[];
}

export interface DocumentToolHandle extends ToolHandle {
  recoverVersion: (version: RecoverableDocumentVersion) => void;
}

export interface ToolsWorkspaceHandle {
  isDirty: () => boolean;
  resetActiveTool: () => void;
  resetAllTools: () => void;
  recoverDocumentVersion: (version: RecoverableDocumentVersion) => void;
  getActiveToolRawSources: () => SharedMaterialSource[];
}

export function isToolHandleDirty(handle: ToolHandle | null | undefined): boolean {
  if (!handle) return false;
  return typeof handle.isDirty === 'function' ? Boolean(handle.isDirty()) : Boolean(handle.isDirty);
}

export function isProviderInvalidOutputError(err: unknown): boolean {
  const e = err as Record<string, unknown> | null | undefined;
  return (
    e?.code === 'provider_invalid_output' ||
    e?.error_code === 'provider_invalid_output' ||
    e?.userMessage === '模型服务返回格式无法解析，请检查配置或更换模型。'
  );
}

export function formatToolError(
  err: unknown,
  fallbackMessage: string,
  options?: { invalidOutputMessage?: string }
): string {
  const e = err as Record<string, unknown> | null | undefined;
  const userMessage = typeof e?.userMessage === 'string' ? e.userMessage : '';
  const message = typeof e?.message === 'string' ? e.message : '';
  const msg = userMessage || message;

  if (e?.code === 'content_review_required' || e?.code === 'content_review_unavailable') {
    return msg || fallbackMessage;
  }

  if (
    e?.name === 'TimeoutError' ||
    /timeout|timed out|超时/i.test(msg) ||
    e?.code === 'ECONNABORTED'
  ) {
    return '请求超时，请检查网络后重试。用户输入已保留。';
  }

  if (options?.invalidOutputMessage && isProviderInvalidOutputError(err)) {
    return options.invalidOutputMessage;
  }

  return msg || fallbackMessage;
}
