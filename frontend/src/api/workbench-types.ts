import type { AttachmentReview } from './account-types';

export type EvidenceStatus = 'missing' | 'collected';

export interface EvidenceItem {
  id: string;
  name: string;
  purpose: string;
  status: EvidenceStatus;
  attachment_id: string | null;
  notes: string;
}

export interface ReminderItem {
  id: string;
  title: string;
  date: string;
  done: boolean;
}

export interface DocumentVersionItem {
  id: string;
  title: string;
  body: string;
  source_turn_id: string | null;
  created_at: string;
}

export interface WorkbenchResponse {
  session_id: string;
  latest_turn_id: string;
  revision: number;
  evidence: EvidenceItem[];
  reminders: ReminderItem[];
  versions: DocumentVersionItem[];
  updated_at: string | null;
}

export interface UpdateWorkbenchRequest {
  expected_latest_turn_id: string;
  expected_revision: number;
  evidence: EvidenceItem[];
  reminders: ReminderItem[];
}

export interface CreateVersionRequest {
  expected_latest_turn_id: string;
  expected_revision: number;
  title: string;
  body: string;
}

export interface DocumentSeedFactItem {
  key: string;
  label?: string;
  value: string | number | boolean | null;
}

export interface DocumentSeedResponse {
  session_id: string;
  latest_turn_id: string;
  facts: string;
  notice: string;
}

export interface HandoffResponse {
  filename: string;
  media_type: string;
  content: string;
  notice: string;
}

export interface ReminderCalendarResponse {
  filename: string;
  media_type: string;
  content: string;
}

export interface ContractFinding {
  paragraph: number | null;
  quote: string;
  issue: string;
  question: string;
  suggestion: string;
}

export type ContractReviewSource = ContractSource;

export interface ContractSource {
  source_id: string;
  name: string;
  findings: ContractFinding[];
}

export interface ContractReviewResponse {
  notice: string;
  sources: ContractSource[];
}

export interface ContractReviewRequest {
  text?: string | null;
  attachment_ids?: string[];
}
