import { ApiError } from '@/api/client';
import type { Quota } from '@/api/types';

export class UiError extends Error {}
export function isSafeValidationRejection(error: unknown): boolean {
  if (error instanceof UiError) return true;
  if (error instanceof ApiError) return Boolean(error.isValidationRejection);
  return false;
}
export function requiresSubmissionRecovery(error: unknown): boolean {
  // These explicit server outcomes occur before publication. Network failures,
  // interruptions and post-response state changes still have unknown outcomes.
  if (error instanceof ApiError && (
    (error.code === 'content_review_required' && error.status === 422) ||
    (error.status === 503 && [
      'content_review_unavailable', 'provider_invalid_output', 'provider_rejected', 'provider_network',
      'provider_timeout', 'provider_busy', 'provider_rate_limited', 'provider_unavailable',
    ].includes(error.code)) ||
    (['trial_unavailable', 'trial_model_selection_forbidden'].includes(error.code) && error.status === 403) ||
    (error.status === 429 && [
      'daily_token_quota_exceeded', 'platform_token_quota_exceeded', 'trial_quota_exceeded', 'trial_daily_capacity_exceeded',
    ].includes(error.code))
  )) return false;
  return !isSafeValidationRejection(error);
}
export function safeMessage(error: unknown, fallback = '操作未完成，请稍后重试。'): string {
  if (error instanceof ApiError) return error.userMessage;
  if (error instanceof UiError) return error.message;
  return fallback;
}
export function quotaLabel(
  identity: string,
  quota: Quota | null,
  options?: { anonymousTrialEnabled?: boolean }
): string {
  if (identity === 'local') return '本地完整测试';
  if (identity === 'guest') {
    return options?.anonymousTrialEnabled === false ? '仅限受邀/已注册账户登录' : '登录或开始试用';
  }
  if (!quota) return '额度暂不可用';
  if ('remaining_total' in quota) return `试用剩余 ${quota.remaining_total} 次`;
  return `今日剩余 ${quota.remaining_tokens.toLocaleString('zh-CN')} / ${quota.daily_token_limit.toLocaleString('zh-CN')} token · 已用 ${quota.used_tokens.toLocaleString('zh-CN')}${quota.reserved_tokens ? ` · 预留/待结算 ${quota.reserved_tokens.toLocaleString('zh-CN')}` : ''} · 北京时间零点重置`;
}
export function sendBlockReason(input: {
  initialized: boolean; identity: string; locked: boolean; draft: string;
  attachments: Array<{ status: string }>; quota: Quota | null; privacyRequired: boolean;
  isCustomProvider?: boolean; anonymousTrialEnabled?: boolean;
}): string {
  if (!input.initialized) return '正在确认服务与身份，请稍候。';
  if (input.locked) return '正在处理，请等待完成。';
  if (input.identity === 'guest') {
    return input.anonymousTrialEnabled === false
      ? '当前仅限受邀/已注册账户登录使用，请先登录。'
      : '请先登录，或阅读隐私政策后开始试用。';
  }
  if (input.privacyRequired) return '请先阅读并同意当前隐私政策。';
  if (input.isCustomProvider && input.identity !== 'account' && input.identity !== 'local') {
    return '自有API仅对登录用户开放。';
  }
  if (input.attachments.some(item => item.status !== 'confirmed')) return '请先核对并确认全部附件文字，或移除未确认材料。';
  if (!input.isCustomProvider && input.quota && input.identity !== 'local') {
    const quota = input.quota;
    if ('remaining_total' in quota ? quota.remaining_total <= 0 : quota.remaining_tokens <= 0) return '当前咨询额度已用完。';
  }
  if (!input.draft.trim()) return '请填写事情经过和你的诉求。';
  if (input.draft.length > (input.identity === 'trial' ? 3000 : 20000)) return '内容超过字数限制，请精简后发送。';
  return '';
}
export function legalSource(value: string | undefined): string | undefined {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch {
    return undefined;
  }
}
export function shortDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat('zh-CN', { month: 'short', day: 'numeric' }).format(date);
}
