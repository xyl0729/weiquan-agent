import type { SessionTurn, ConsultResponse } from '@/api/types';

export interface PendingQuestionOptions {
  turns?: SessionTurn[] | null;
  busy?: boolean;
}

/**
 * Resolves active pending questions for fact collection in the follow-up composer.
 * Requirements:
 * 1. Only extracts from the current conversation's very last turn (turns.at(-1)).
 * 2. The last turn must be still pending / unanswered (not in-flight busy).
 * 3. The turn_kind must strictly be 'fact_collection'.
 * 4. The status must strictly be 'need_more_facts' (must not be 'ready' or have a ready verdict/plan).
 * 5. questions must have 1 to 3 items (1 <= questions.length <= 3).
 * 6. Must disappear when latest turn is ready, initial_plan, plan_update, emergency_guidance, new_case,
 *    or when switching case/identity/session.
 * 7. Must NEVER recover from older answered turns or old formal plans in history.
 */
export function resolveActivePendingQuestions(options: PendingQuestionOptions): string[] {
  if (options.busy) {
    return [];
  }
  const turns = options.turns;
  if (!Array.isArray(turns) || turns.length === 0) {
    return [];
  }

  const lastTurn = turns[turns.length - 1];
  if (!lastTurn) {
    return [];
  }

  const resp: ConsultResponse | undefined = lastTurn.response;
  if (!resp) {
    return [];
  }

  // Strictly require fact_collection turn_kind
  if (resp.turn_kind !== 'fact_collection') {
    return [];
  }

  // Must still be needing facts, not ready or escalated
  if (resp.status !== 'need_more_facts') {
    return [];
  }

  // If there is already a full plan or ready verdict, it is ready -> must disappear
  if (resp.plan || resp.verdict?.status === 'ready') {
    return [];
  }

  // Must have 1 to 3 questions
  if (!Array.isArray(resp.questions) || resp.questions.length === 0 || resp.questions.length > 3) {
    return [];
  }

  const validQuestions = resp.questions
    .filter((q): q is string => typeof q === 'string')
    .map((q) => q.trim())
    .filter((q) => q.length > 0);

  if (validQuestions.length === 0 || validQuestions.length > 3) {
    return [];
  }

  return validQuestions;
}

/**
 * Backward compatibility: Resolves the active pending question (single question or first of 1-3).
 */
export function resolveActivePendingQuestion(options: PendingQuestionOptions): string | null {
  const questions = resolveActivePendingQuestions(options);
  const first = questions[0];
  return typeof first === 'string' && first.length > 0 ? first : null;
}

/**
 * Resolves the contextual placeholder for the consultation composer textarea.
 */
export function resolveComposerPlaceholder(
  activeQuestionOrQuestions?: string | string[] | null
): string {
  if (Array.isArray(activeQuestionOrQuestions)) {
    if (activeQuestionOrQuestions.length === 0) {
      return '继续补充事实，或输入你想了解的法律问题…';
    }
    if (activeQuestionOrQuestions.length === 1) {
      return '直接回答即可（如“2000”、“没有”），也可继续输入完整描述…';
    }
    return activeQuestionOrQuestions.some((question) => detectQuestionQuickType(question) !== 'none')
      ? '可使用上方快捷回答填入内容，或写明对应问题（如“押金总额：2000元”），核对后发送…'
      : '请写明对应问题及你的回答，也可输入完整描述…';
  }
  if (activeQuestionOrQuestions) {
    return '直接回答即可（如“2000”、“没有”），也可继续输入完整描述…';
  }
  return '继续补充事实，或输入你想了解的法律问题…';
}

export function resolveQuestionAnswerHint(questions: string[]): string {
  return questions.some((question) => detectQuestionQuickType(question) !== 'none')
    ? '选项会填入下方输入框，核对后点击发送；也可自行输入'
    : '请直接在下方输入你的回答';
}

/**
 * Detects the quick answer input type for a given pending question.
 * - 'amount': question asks for monetary amount (多少元/金额/多少钱)
 * - 'boolean': question asks yes/no/uncertain (是否/有没有/是不是)
 * - 'none': general question
 */
export function detectQuestionQuickType(question: string): 'boolean' | 'amount' | 'none' {
  if (/(?:多少元|金额|多少钱)/.test(question)) {
    return 'amount';
  }
  if (/(?:是否|有没有|是不是|有无|能否|可否)/.test(question)) {
    return 'boolean';
  }
  return 'none';
}

/**
 * Extracts a concise field title from a question string for composing formatted answers.
 * e.g., "押金总额是多少元？" -> "押金总额"
 *       "合同是否约定可扣？" -> "合同是否约定可扣"
 */
export function extractQuestionKey(question: string): string {
  let clean = question
    .trim()
    .replace(/^[0-9一二三四五六七八九十]+[\.、\s]*/, '') // strip leading index
    .replace(/[？?。！!\s]+$/g, '') // strip trailing punctuation
    .replace(/^(请问|请确认|请说明|请提供|麻烦说明|麻烦提供)[:：\s]*/g, ''); // strip polite prefix

  const trailingAmount = /(?:的具体金额|的金额|金额|费用)?(?:是多少元|是多少钱|是多少|多大|多少)?$/;
  const stripped = clean.replace(trailingAmount, '');
  if (stripped.length >= 2) {
    clean = stripped;
  }
  return clean || question.trim();
}

/**
 * Composes answered items into a unified string formatted as:
 * "押金总额：2000元；合同是否约定可扣：否"
 */
export function composeQuickAnswers(
  questions: string[],
  answers: Record<number, string>
): string {
  const parts: string[] = [];
  for (let i = 0; i < questions.length; i++) {
    const rawAns = answers[i];
    if (!rawAns) continue;
    const ans = rawAns.trim();
    if (!ans) continue;
    const q = questions[i];
    if (typeof q !== 'string' || !q) continue;
    const key = extractQuestionKey(q);
    parts.push(`${key}：${ans}`);
  }
  return parts.join('；');
}

/**
 * Merges composed quick answers into the composer draft.
 * Preserves user modifications if the user has already typed additional text.
 */
export function applyQuickAnswerToDraft(
  currentDraft: string,
  newComposed: string,
  previousComposed: string
): string {
  const draft = currentDraft.trim();
  const prev = previousComposed.trim();
  const next = newComposed.trim();

  // If draft is empty or equals the previous composed answer, directly set next
  if (!draft || draft === prev) {
    return next;
  }

  // If draft starts with previous composed answer, replace that portion
  if (prev && draft.startsWith(prev)) {
    const remainder = draft.slice(prev.length).replace(/^[；;，,\s]+/, '');
    if (!next) return remainder;
    return remainder ? `${next}；${remainder}` : next;
  }

  // If draft contains user custom text without previous composed prefix
  if (!next) return draft;
  return `${next}；${draft}`;
}
