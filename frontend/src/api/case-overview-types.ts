export type CaseOverviewScope = 'active' | 'archived' | 'all';
export type CaseOverviewFilter = 'all' | 'overdue' | 'today' | 'upcoming' | 'missing_evidence';

export interface CaseOverviewReminderItem {
  id: string;
  title: string;
  date: string;
  done: boolean;
}

export interface CaseOverviewMissingEvidenceItem {
  id: string;
  name: string;
}

export interface CaseOverviewItem {
  session_id: string;
  title: string;
  archived: boolean;
  updated_at: string | null;
  reminders: CaseOverviewReminderItem[];
  missing_evidence: CaseOverviewMissingEvidenceItem[];
}

export interface CaseOverviewSummary {
  cases: number;
  overdue: number;
  today: number;
  upcoming: number;
  missing_evidence: number;
}

export interface CaseOverviewResponse {
  today: string;
  notice: string;
  total: number;
  offset: number;
  limit: number;
  summary: CaseOverviewSummary;
  items: CaseOverviewItem[];
}

export interface CaseOverviewQuery {
  today: string;
  scope?: CaseOverviewScope;
  filter?: CaseOverviewFilter;
  q?: string;
  offset?: number;
  limit?: number;
}
