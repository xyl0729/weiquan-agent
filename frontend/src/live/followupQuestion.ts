import type { SessionTurn, ConsultResponse } from '@/api/types';

export interface PendingQuestionOptions {
  turns?: SessionTurn[] | null;
  busy?: boolean;
}

/**
 * Resolves the single pending question for fact collection in the follow-up composer.
 * Requirements:
 * 1. Only extracts from the current conversation's very last turn (turns.at(-1)).
 * 2. The last turn must be still pending / unanswered (not in-flight busy).
 * 3. The turn_kind must strictly be 'fact_collection'.
 * 4. The status must strictly be 'need_more_facts' (must not be 'ready' or have a ready verdict/plan).
 * 5. questions must have EXACTLY 1 item (questions.length === 1).
 * 6. Must disappear when latest turn is ready, initial_plan, plan_update, emergency_guidance, new_case,
 *    or when switching case/identity/session.
 * 7. Must NEVER recover from older answered turns or old formal plans in history.
 */
export function resolveActivePendingQuestion(options: PendingQuestionOptions): string | null {
  if (options.busy) {
    return null;
  }
  const turns = options.turns;
  if (!Array.isArray(turns) || turns.length === 0) {
    return null;
  }

  const lastTurn = turns[turns.length - 1];
  if (!lastTurn) {
    return null;
  }

  const resp: ConsultResponse | undefined = lastTurn.response;
  if (!resp) {
    return null;
  }

  // Strictly require fact_collection turn_kind
  if (resp.turn_kind !== 'fact_collection') {
    return null;
  }

  // Must still be needing facts, not ready or escalated
  if (resp.status !== 'need_more_facts') {
    return null;
  }

  // If there is already a full plan or ready verdict, it is ready -> must disappear
  if (resp.plan || resp.verdict?.status === 'ready') {
    return null;
  }

  // Must have exactly one question
  if (!Array.isArray(resp.questions) || resp.questions.length !== 1) {
    return null;
  }

  const question = resp.questions[0];
  if (typeof question !== 'string') {
    return null;
  }

  const trimmed = question.trim();
  return trimmed.length > 0 ? trimmed : null;
}

/**
 * Resolves the contextual placeholder for the consultation composer textarea.
 */
export function resolveComposerPlaceholder(activeQuestion: string | null): string {
  if (activeQuestion) {
    return '直接回答即可（如“2000”、“没有”），也可继续输入完整描述…';
  }
  return '继续补充事实，或输入你想了解的法律问题…';
}
