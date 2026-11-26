import type { TimeLimit } from '@/api/types';
import type {
  EvidenceItem,
  ReminderItem,
  UpdateWorkbenchRequest,
  WorkbenchResponse,
} from '@/api/workbench-types';
import { generateUuid } from '@/composables/useCaseWorkbench';

export interface ConsultationWorkbenchSyncResult {
  payload: UpdateWorkbenchRequest;
  addedEvidenceCount: number;
  addedReminderCount: number;
  skippedEvidenceCount: number;
  skippedReminderCount: number;
  hasChanges: boolean;
  summaryMessage: string;
}

const MAX_EVIDENCE_ITEMS = 50;
const MAX_REMINDER_ITEMS = 50;
const MAX_TITLE_LENGTH = 160;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

function normalizeKey(text: string): string {
  return text.trim().replace(/\s+/g, ' ').toLowerCase();
}

function truncateTitle(text: string): { title: string; overflowNotes: string } {
  const clean = text.trim().replace(/[\r\n]+/g, ' ');
  if (clean.length <= MAX_TITLE_LENGTH) {
    return { title: clean, overflowNotes: '' };
  }
  return {
    title: `${clean.slice(0, MAX_TITLE_LENGTH - 1)}…`,
    overflowNotes: clean.slice(0, 1000),
  };
}

/**
 * Pure helper: merges consultation plan evidence checklist (`evidence_now`) and
 * statutory deadline (`time_limit`) into an existing WorkbenchResponse with
 * title-based deduplication and strict backend length/count compliance.
 */
export function mergePlanIntoWorkbench(params: {
  workbench: WorkbenchResponse;
  evidenceNow: readonly string[];
  timeLimit?: TimeLimit | null;
  latestTurnId?: string | null;
  uuidGenerator?: () => string;
}): ConsultationWorkbenchSyncResult {
  const { workbench, evidenceNow, timeLimit, uuidGenerator } = params;
  const expectedLatestTurnId = params.latestTurnId || workbench.latest_turn_id;

  const mergedEvidence: EvidenceItem[] = workbench.evidence.map((e) => ({ ...e }));
  const existingEvidenceKeys = new Set<string>(
    mergedEvidence.map((e) => normalizeKey(e.name))
  );

  let addedEvidenceCount = 0;
  let skippedEvidenceCount = 0;

  for (const rawItem of evidenceNow || []) {
    if (typeof rawItem !== 'string') continue;
    const trimmed = rawItem.trim();
    if (!trimmed) continue;

    const { title, overflowNotes } = truncateTitle(trimmed);
    const key = normalizeKey(title);
    if (existingEvidenceKeys.has(key)) {
      skippedEvidenceCount += 1;
      continue;
    }
    if (mergedEvidence.length >= MAX_EVIDENCE_ITEMS) {
      skippedEvidenceCount += 1;
      continue;
    }

    existingEvidenceKeys.add(key);
    mergedEvidence.push({
      id: generateUuid(uuidGenerator),
      name: title,
      purpose: '咨询方案建议准备的关键证据',
      status: 'missing',
      attachment_id: null,
      notes: overflowNotes,
    });
    addedEvidenceCount += 1;
  }

  const mergedReminders: ReminderItem[] = workbench.reminders.map((r) => ({ ...r }));
  let addedReminderCount = 0;
  let skippedReminderCount = 0;

  if (
    timeLimit &&
    typeof timeLimit.deadline === 'string' &&
    DATE_PATTERN.test(timeLimit.deadline.trim())
  ) {
    const deadlineDate = timeLimit.deadline.trim();
    const baseLabel = (timeLimit.label || '维权法定期限').trim();
    const { title: reminderTitle } = truncateTitle(`${baseLabel}（参考截止日）`);
    const normalizedReminderTitle = normalizeKey(reminderTitle);
    const normalizedBaseLabel = normalizeKey(baseLabel);

    const isDuplicate = mergedReminders.some((r) => {
      if (r.date !== deadlineDate) return false;
      const existingNorm = normalizeKey(r.title);
      return (
        existingNorm === normalizedReminderTitle ||
        (normalizedBaseLabel.length > 0 && existingNorm.includes(normalizedBaseLabel))
      );
    });

    if (isDuplicate || mergedReminders.length >= MAX_REMINDER_ITEMS) {
      skippedReminderCount += 1;
    } else {
      mergedReminders.push({
        id: generateUuid(uuidGenerator),
        title: reminderTitle,
        date: deadlineDate,
        done: false,
      });
      addedReminderCount += 1;
    }
  }

  const hasChanges = addedEvidenceCount > 0 || addedReminderCount > 0;

  let summaryMessage: string;
  if (!hasChanges) {
    summaryMessage = '方案中的证据项与期限提醒均已在工作台内，无需重复同步。';
  } else {
    const parts: string[] = [];
    if (addedEvidenceCount > 0) parts.push(`${addedEvidenceCount} 项证据`);
    if (addedReminderCount > 0) parts.push(`${addedReminderCount} 项期限提醒`);
    summaryMessage = `已同步 ${parts.join('与 ')}至工作台`;
  }

  const payload: UpdateWorkbenchRequest = {
    expected_latest_turn_id: expectedLatestTurnId,
    expected_revision: workbench.revision,
    evidence: mergedEvidence,
    reminders: mergedReminders,
    timeline: workbench.timeline.map((t) => ({
      ...t,
      evidence_ids: [...t.evidence_ids],
    })),
    claims: workbench.claims.map((c) => ({
      ...c,
      links: c.links.map((l) => ({ ...l })),
    })),
  };

  return {
    payload,
    addedEvidenceCount,
    addedReminderCount,
    skippedEvidenceCount,
    skippedReminderCount,
    hasChanges,
    summaryMessage,
  };
}
