import type { ConsultResponse, CustomProviderRequest } from '@/api/types';
import type { ConsultationState } from '@/composables/useConsultation';
import { UiError } from './presentation';

export function eligibleForRegeneration(response: ConsultResponse | null): boolean {
  if (!response?.degraded) return false;
  if (response.regeneration_available === false) return false;
  if (response.regeneration_available === true) return true;
  return Boolean(response.plan || response.guidance || response.reply);
}

/** All HTTP, serialization and same-turn replacement belong to the shared state. */
export async function regenerateLatest(
  session: Pick<ConsultationState, 'identity' | 'busy' | 'working' | 'account' | 'regenerateLatest'>,
  options?: { custom_provider?: CustomProviderRequest | null; provider_id?: string | null },
) {
  if (session.busy.value || session.working.value) throw new UiError('正在处理，请稍后再操作。');
  if (!['account', 'local'].includes(session.identity.value)) throw new UiError('请登录后使用同轮重新生成。');
  if (session.account.value?.privacy_acceptance_required) throw new UiError('请先阅读并同意当前隐私政策。');
  return session.regenerateLatest(options);
}
