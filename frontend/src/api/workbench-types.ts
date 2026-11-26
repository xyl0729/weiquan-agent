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

export type ClaimRelation = 'supports' | 'opposes' | 'related';

export interface TimelineEvent {
  id: string;
  title: string;
  happened_on: string | null;
  notes: string;
  evidence_ids: string[];
  confirmed: boolean;
}

export interface ClaimLink {
  evidence_id: string;
  relation: ClaimRelation;
  locator: string;
}

export interface ClaimItem {
  id: string;
  title: string;
  gaps: string;
  links: ClaimLink[];
}

export interface DocumentVersionMetadata {
  output_format?: 'document' | 'communication' | null;
  notice?: string;
  missing_fields?: string[];
}

export interface DocumentVersionItem {
  id: string;
  title: string;
  body: string;
  metadata?: DocumentVersionMetadata | null;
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
  timeline: TimelineEvent[];
  claims: ClaimItem[];
  updated_at: string | null;
}

export interface UpdateWorkbenchRequest {
  expected_latest_turn_id: string;
  expected_revision: number;
  evidence: EvidenceItem[];
  reminders: ReminderItem[];
  timeline: TimelineEvent[];
  claims: ClaimItem[];
}

export interface CreateVersionRequest {
  expected_latest_turn_id: string;
  expected_revision: number;
  title: string;
  body: string;
  metadata?: DocumentVersionMetadata | null;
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

export type ContractType =
  | 'general'
  | 'rental'
  | 'labor'
  | 'renovation'
  | 'lending'
  | 'prepaid';

export interface MissingClauseItem {
  id: string;
  title: string;
  importance: string;
  reason: string;
  suggested_clause: string;
  citation?: string;
}

export interface ContractFinding {
  paragraph: number | null;
  quote: string;
  issue: string;
  question: string;
  suggestion: string;
  rule_id?: string;
  severity?: string;
  suggested_replacement?: string;
  citation?: string;
}

export type ContractReviewSource = ContractSource;

export interface ContractSource {
  source_id: string;
  name: string;
  findings: ContractFinding[];
}

export interface ContractReviewResponse {
  notice: string;
  contract_type?: ContractType | string;
  contract_type_label?: string;
  missing_clauses?: MissingClauseItem[];
  sources: ContractSource[];
}

export interface ContractReviewRequest {
  text?: string | null;
  attachment_ids?: string[];
  contract_type?: ContractType;
}
