import type { ConsultationState } from '@/composables/useConsultation';
export async function openRecoveredSession(session: Pick<ConsultationState, 'draft' | 'openSession'>, id: string) {
  const draft = session.draft.value;
  try { await session.openSession(id); } finally { session.draft.value = draft; }
}
