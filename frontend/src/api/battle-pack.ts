import { safeFetch, responseError, ApiError } from './http.js';

export type BattlePackScenarioInput =
  | 'auto'
  | 'rental_deposit'
  | 'ecommerce_counterfeit'
  | 'labor_wage_dismissal'
  | 'general';

export type EffectiveScenario =
  | 'rental_deposit'
  | 'ecommerce_counterfeit'
  | 'labor_wage_dismissal'
  | 'general';

export type EvidenceImportance = 'required' | 'recommended';
export type EvidenceMatchStatus = 'present' | 'partial' | 'missing';
export type EvidenceAuditGrade = 'ready' | 'needs_gap_fill' | 'insufficient';
export type PlatformId =
  | 'platform_12315'
  | 'court_online'
  | 'labor_inspection'
  | 'platform_12345';

export interface BattlePackScenarioOption {
  id: EffectiveScenario;
  label: string;
  short_label: string;
  description: string;
}

export interface BattlePackConfirmedFact {
  key: string;
  label: string;
  value: unknown;
  display_value: string;
  source_turn_id: string | null;
}

export interface BattlePackBoundAttachment {
  id: string;
  original_name: string;
  media_type: string;
  page_count: number | null;
  turn_id: string;
  confirmed_excerpt: string;
}

export interface BattlePackReminderItem {
  id: string;
  title: string;
  date: string;
  done: boolean;
}

export interface BattlePackRedactionSummary {
  redacted: boolean;
  phone_matches: number;
  national_id_matches: number;
  email_matches: number;
  bank_card_matches: number;
}

export interface EvidenceAuditItem {
  id: string;
  title: string;
  importance: EvidenceImportance;
  weight: number;
  proof_purpose: string;
  how_to_obtain: string;
  keywords: string[];
  status: EvidenceMatchStatus;
  matched_evidence: string[];
  gap_advice: string;
}

export interface EvidenceAuditReport {
  score: number;
  grade: EvidenceAuditGrade;
  grade_label: string;
  summary: string;
  required_total: number;
  required_present: number;
  missing_required_count: number;
  items: EvidenceAuditItem[];
  top_gaps: string[];
}

export interface ChronologyTimelineItem {
  id: string;
  happened_on: string | null;
  date_label: string;
  title: string;
  confirmed: boolean;
  notes: string;
  linked_evidence_labels: string[];
}

export interface EvidenceCatalogClaimLink {
  claim_id: string;
  claim_title: string;
  relation: 'supports' | 'opposes' | 'related';
  relation_label: string;
  locator: string;
}

export interface EvidenceCatalogItem {
  index: number;
  index_label: string;
  source: 'workbench' | 'bound_attachment';
  item_id: string;
  attachment_id: string | null;
  name: string;
  status: string;
  status_label: string;
  purpose: string;
  linked_claims: EvidenceCatalogClaimLink[];
  notes: string;
}

export interface ChronologyIndex {
  timeline: ChronologyTimelineItem[];
  evidence_catalog: EvidenceCatalogItem[];
}

export interface BattlePackCitation {
  ref: string;
  summary: string;
}

export interface BattlePackCitationMetadata {
  source_url: string | null;
  effective_date: string | null;
}

export function formatBattlePackCitationMetadata(metadata?: BattlePackCitationMetadata): string {
  return `官方来源：${metadata?.source_url || '待核实'} · 版本生效日期：${metadata?.effective_date || '待核实'}`;
}

export interface FilingChecklistField {
  field_id: string;
  label: string;
  value: string;
  required: boolean;
  char_limit: number;
  char_count: number;
  over_limit: boolean;
  fill_tip: string;
}

export interface PlatformFilingChecklist {
  platform_id: PlatformId;
  platform_name: string;
  official_entry: string;
  recommended: boolean;
  applicable_note: string;
  pre_submit_checks: string[];
  citations: BattlePackCitation[];
  fields: FilingChecklistField[];
}

export interface SavedDocumentSnapshot {
  version_id: string;
  title: string;
  output_format: 'document' | 'communication' | null;
  created_at: string;
  source_turn_id: string;
  body: string;
  is_ai_draft: boolean;
  missing_fields: string[];
}

export interface CommunicationSummary {
  title: string;
  key_points: string[];
  draft_snippet: string;
}

export interface RebuttalScripts {
  mild: string;
  firm: string;
  ultimatum: string;
}

export interface RebuttalCard {
  id: string;
  category: string;
  category_label: string;
  objection_quote: string;
  legal_flaw: string;
  trap_warning: string;
  scripts: RebuttalScripts;
  citations: string[];
}

export interface DocumentsAndRebuttals {
  latest_version: SavedDocumentSnapshot | null;
  communication_summary: CommunicationSummary;
  rebuttals: RebuttalCard[];
  disclaimer: string;
}

export interface BattlePackResponse {
  session_id: string;
  case_title: string;
  latest_turn_id: string;
  workbench_revision: number;
  snapshot_fingerprint: string;
  generated_at: string;
  requested_scenario: BattlePackScenarioInput;
  detected_scenario: EffectiveScenario;
  detected_scenario_label: string;
  effective_scenario: EffectiveScenario;
  effective_scenario_label: string;
  available_scenarios: BattlePackScenarioOption[];
  jurisdiction_label: string;
  small_claim_threshold_yuan: number | null;
  has_ai_content: boolean;
  ai_disclosure: string | null;
  redacted: boolean;
  redaction_summary: BattlePackRedactionSummary;
  confirmed_facts: BattlePackConfirmedFact[];
  bound_attachments: BattlePackBoundAttachment[];
  reminders: BattlePackReminderItem[];
  document_versions_count: number;
  evidence_audit: EvidenceAuditReport;
  chronology_index: ChronologyIndex;
  filing_checklists: PlatformFilingChecklist[];
  documents_and_rebuttals: DocumentsAndRebuttals;
  citation_metadata: Record<string, BattlePackCitationMetadata>;
  disclaimer: string;
}

interface CaseEntitlementFlags {
  enforcement_enabled: boolean;
  has_pro_pass: boolean;
}

export type PaymentChannel = 'wechat' | 'alipay';

export interface CasePassOffer extends CaseEntitlementFlags {
  price_fen: number;
  currency: string;
  sku_code: string;
  enabled_payment_channels: PaymentChannel[];
  entitlement: Record<string, unknown> | null;
  order: Record<string, unknown> | null;
  checkout_order_id?: string | null;
}

// Older entitlement responses only expose the gate flags.
export type CaseEntitlement = CaseEntitlementFlags | CasePassOffer;

interface CasePassOrder {
  order_id: string;
  sku_code: string;
  status: 'pending' | 'paid' | 'closed' | 'failed' | 'expired' | 'refunded';
  amount_fen: number;
  currency: string;
  created_at: string;
  updated_at: string;
  paid_at: string | null;
  refunded_at: string | null;
  channel: PaymentChannel;
}

export interface CasePassOrderCheckout extends CasePassOrder {
  code_url: string;
  expires_in_seconds: number;
}

export interface CasePassOrderStatus extends Omit<CasePassOrder, 'channel'> {
  // Orders from the original ledger may have no checkout channel.
  channel: PaymentChannel | null;
  has_pro_pass: boolean;
  payment_reconciliation?: 'closing' | 'review' | null;
}

export interface FetchBattlePackOptions {
  scenario?: BattlePackScenarioInput;
  redact?: boolean;
  signal?: AbortSignal;
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

const VALID_SCENARIO_INPUTS = new Set<BattlePackScenarioInput>([
  'auto',
  'rental_deposit',
  'ecommerce_counterfeit',
  'labor_wage_dismissal',
  'general',
]);

const VALID_EFFECTIVE_SCENARIOS = new Set<EffectiveScenario>([
  'rental_deposit',
  'ecommerce_counterfeit',
  'labor_wage_dismissal',
  'general',
]);

const VALID_IMPORTANCE = new Set<EvidenceImportance>(['required', 'recommended']);
const VALID_MATCH_STATUS = new Set<EvidenceMatchStatus>(['present', 'partial', 'missing']);
const VALID_AUDIT_GRADE = new Set<EvidenceAuditGrade>(['ready', 'needs_gap_fill', 'insufficient']);
const VALID_PLATFORM_IDS = new Set<PlatformId>([
  'platform_12315',
  'court_online',
  'labor_inspection',
  'platform_12345',
]);
const VALID_CLAIM_RELATIONS = new Set<'supports' | 'opposes' | 'related'>([
  'supports',
  'opposes',
  'related',
]);
const VALID_CATALOG_SOURCES = new Set<'workbench' | 'bound_attachment'>([
  'workbench',
  'bound_attachment',
]);

function isRecord(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val);
}

function invalidResponseError(message = '维权作战包返回数据未通过完整性校验，已停止展示。'): ApiError {
  return new ApiError({
    code: 'invalid_response',
    status: 500,
    message,
    userMessage: message,
    retryable: true,
  });
}

function invalidRequestError(message: string): ApiError {
  return new ApiError({
    code: 'invalid_request',
    status: 0,
    message,
    userMessage: message,
    retryable: false,
  });
}

function expectString(val: unknown, allowEmpty = true): string {
  if (typeof val !== 'string' || (!allowEmpty && !val.trim())) {
    throw invalidResponseError();
  }
  return val;
}

function expectNullableString(val: unknown): string | null {
  if (val === null || val === undefined) return null;
  if (typeof val !== 'string') throw invalidResponseError();
  return val;
}

function expectNonNegativeInt(val: unknown): number {
  if (typeof val !== 'number' || !Number.isInteger(val) || val < 0) {
    throw invalidResponseError();
  }
  return val;
}

function expectBoolean(val: unknown): boolean {
  if (typeof val !== 'boolean') {
    throw invalidResponseError();
  }
  return val;
}

function expectStringArray(val: unknown): string[] {
  if (!Array.isArray(val)) throw invalidResponseError();
  return val.map((item) => expectString(item));
}

function validateScenarioOption(val: unknown): BattlePackScenarioOption {
  if (!isRecord(val)) throw invalidResponseError();
  if (typeof val.id !== 'string' || !VALID_EFFECTIVE_SCENARIOS.has(val.id as EffectiveScenario)) {
    throw invalidResponseError();
  }
  return {
    id: val.id as EffectiveScenario,
    label: expectString(val.label, false),
    short_label: expectString(val.short_label, false),
    description: expectString(val.description),
  };
}

function validateConfirmedFact(val: unknown): BattlePackConfirmedFact {
  if (!isRecord(val)) throw invalidResponseError();
  return {
    key: expectString(val.key, false),
    label: expectString(val.label, false),
    value: val.value,
    display_value: expectString(val.display_value),
    source_turn_id: expectNullableString(val.source_turn_id),
  };
}

function validateBoundAttachment(val: unknown): BattlePackBoundAttachment {
  if (!isRecord(val)) throw invalidResponseError();
  if (
    val.page_count !== null &&
    val.page_count !== undefined &&
    (typeof val.page_count !== 'number' || !Number.isInteger(val.page_count) || val.page_count < 0)
  ) {
    throw invalidResponseError();
  }
  return {
    id: expectString(val.id, false),
    original_name: expectString(val.original_name, false),
    media_type: expectString(val.media_type),
    page_count: val.page_count ?? null,
    turn_id: expectString(val.turn_id),
    confirmed_excerpt: typeof val.confirmed_excerpt === 'string' ? val.confirmed_excerpt : '',
  };
}

function validateReminderItem(val: unknown): BattlePackReminderItem {
  if (!isRecord(val)) throw invalidResponseError();
  return {
    id: expectString(val.id, false),
    title: expectString(val.title),
    date: expectString(val.date),
    done: expectBoolean(val.done),
  };
}

function validateRedactionSummary(val: unknown): BattlePackRedactionSummary {
  if (!isRecord(val)) throw invalidResponseError();
  return {
    redacted: expectBoolean(val.redacted),
    phone_matches: expectNonNegativeInt(val.phone_matches),
    national_id_matches: expectNonNegativeInt(val.national_id_matches),
    email_matches: expectNonNegativeInt(val.email_matches),
    bank_card_matches: expectNonNegativeInt(val.bank_card_matches),
  };
}

function validateEvidenceAuditItem(val: unknown): EvidenceAuditItem {
  if (!isRecord(val)) throw invalidResponseError();
  if (typeof val.importance !== 'string' || !VALID_IMPORTANCE.has(val.importance as EvidenceImportance)) {
    throw invalidResponseError();
  }
  if (typeof val.status !== 'string' || !VALID_MATCH_STATUS.has(val.status as EvidenceMatchStatus)) {
    throw invalidResponseError();
  }
  const weight = expectNonNegativeInt(val.weight);
  if (weight < 1 || weight > 100) throw invalidResponseError();
  return {
    id: expectString(val.id, false),
    title: expectString(val.title, false),
    importance: val.importance as EvidenceImportance,
    weight,
    proof_purpose: expectString(val.proof_purpose),
    how_to_obtain: expectString(val.how_to_obtain),
    keywords: expectStringArray(val.keywords),
    status: val.status as EvidenceMatchStatus,
    matched_evidence: expectStringArray(val.matched_evidence),
    gap_advice: expectString(val.gap_advice),
  };
}

function validateEvidenceAudit(val: unknown): EvidenceAuditReport {
  if (!isRecord(val)) throw invalidResponseError();
  const score = expectNonNegativeInt(val.score);
  if (score > 100) throw invalidResponseError();
  if (typeof val.grade !== 'string' || !VALID_AUDIT_GRADE.has(val.grade as EvidenceAuditGrade)) {
    throw invalidResponseError();
  }
  if (!Array.isArray(val.items)) throw invalidResponseError();
  return {
    score,
    grade: val.grade as EvidenceAuditGrade,
    grade_label: expectString(val.grade_label, false),
    summary: expectString(val.summary),
    required_total: expectNonNegativeInt(val.required_total),
    required_present: expectNonNegativeInt(val.required_present),
    missing_required_count: expectNonNegativeInt(val.missing_required_count),
    items: val.items.map(validateEvidenceAuditItem),
    top_gaps: expectStringArray(val.top_gaps),
  };
}

function validateTimelineItem(val: unknown): ChronologyTimelineItem {
  if (!isRecord(val)) throw invalidResponseError();
  return {
    id: expectString(val.id, false),
    happened_on: expectNullableString(val.happened_on),
    date_label: expectString(val.date_label, false),
    title: expectString(val.title),
    confirmed: expectBoolean(val.confirmed),
    notes: expectString(val.notes),
    linked_evidence_labels: expectStringArray(val.linked_evidence_labels),
  };
}

function validateCatalogClaimLink(val: unknown): EvidenceCatalogClaimLink {
  if (!isRecord(val)) throw invalidResponseError();
  if (
    typeof val.relation !== 'string' ||
    !VALID_CLAIM_RELATIONS.has(val.relation as 'supports' | 'opposes' | 'related')
  ) {
    throw invalidResponseError();
  }
  return {
    claim_id: expectString(val.claim_id, false),
    claim_title: expectString(val.claim_title),
    relation: val.relation as 'supports' | 'opposes' | 'related',
    relation_label: expectString(val.relation_label, false),
    locator: expectString(val.locator),
  };
}

function validateCatalogItem(val: unknown): EvidenceCatalogItem {
  if (!isRecord(val)) throw invalidResponseError();
  const index = expectNonNegativeInt(val.index);
  if (index < 1) throw invalidResponseError();
  if (
    typeof val.source !== 'string' ||
    !VALID_CATALOG_SOURCES.has(val.source as 'workbench' | 'bound_attachment')
  ) {
    throw invalidResponseError();
  }
  if (!Array.isArray(val.linked_claims)) throw invalidResponseError();
  return {
    index,
    index_label: expectString(val.index_label, false),
    source: val.source as 'workbench' | 'bound_attachment',
    item_id: expectString(val.item_id, false),
    attachment_id: expectNullableString(val.attachment_id),
    name: expectString(val.name),
    status: expectString(val.status),
    status_label: expectString(val.status_label, false),
    purpose: expectString(val.purpose),
    linked_claims: val.linked_claims.map(validateCatalogClaimLink),
    notes: expectString(val.notes),
  };
}

function validateChronologyIndex(val: unknown): ChronologyIndex {
  if (!isRecord(val)) throw invalidResponseError();
  if (!Array.isArray(val.timeline) || !Array.isArray(val.evidence_catalog)) {
    throw invalidResponseError();
  }
  return {
    timeline: val.timeline.map(validateTimelineItem),
    evidence_catalog: val.evidence_catalog.map(validateCatalogItem),
  };
}

function validateCitation(val: unknown): BattlePackCitation {
  if (!isRecord(val)) throw invalidResponseError();
  return {
    ref: expectString(val.ref, false),
    summary: expectString(val.summary),
  };
}

function validateCitationMetadata(val: unknown): Record<string, BattlePackCitationMetadata> {
  if (val === undefined) return {};
  if (!isRecord(val)) throw invalidResponseError();
  return Object.fromEntries(
    Object.entries(val).map(([ref, metadata]) => {
      if (!isRecord(metadata)) throw invalidResponseError();
      return [ref, {
        source_url: expectNullableString(metadata.source_url),
        effective_date: expectNullableString(metadata.effective_date),
      }];
    }),
  );
}

function validateFilingField(val: unknown): FilingChecklistField {
  if (!isRecord(val)) throw invalidResponseError();
  const charLimit = expectNonNegativeInt(val.char_limit);
  if (charLimit < 1) throw invalidResponseError();
  return {
    field_id: expectString(val.field_id, false),
    label: expectString(val.label, false),
    value: expectString(val.value),
    required: expectBoolean(val.required),
    char_limit: charLimit,
    char_count: expectNonNegativeInt(val.char_count),
    over_limit: expectBoolean(val.over_limit),
    fill_tip: expectString(val.fill_tip),
  };
}

function validatePlatformChecklist(val: unknown): PlatformFilingChecklist {
  if (!isRecord(val)) throw invalidResponseError();
  if (typeof val.platform_id !== 'string' || !VALID_PLATFORM_IDS.has(val.platform_id as PlatformId)) {
    throw invalidResponseError();
  }
  if (!Array.isArray(val.citations) || !Array.isArray(val.fields)) {
    throw invalidResponseError();
  }
  return {
    platform_id: val.platform_id as PlatformId,
    platform_name: expectString(val.platform_name, false),
    official_entry: expectString(val.official_entry),
    recommended: expectBoolean(val.recommended),
    applicable_note: expectString(val.applicable_note),
    pre_submit_checks: expectStringArray(val.pre_submit_checks),
    citations: val.citations.map(validateCitation),
    fields: val.fields.map(validateFilingField),
  };
}

function validateSavedDocumentSnapshot(val: unknown): SavedDocumentSnapshot {
  if (!isRecord(val)) throw invalidResponseError();
  const fmt = val.output_format;
  if (fmt !== null && fmt !== undefined && fmt !== 'document' && fmt !== 'communication') {
    throw invalidResponseError();
  }
  return {
    version_id: expectString(val.version_id, false),
    title: expectString(val.title),
    output_format: fmt ?? null,
    created_at: expectString(val.created_at),
    source_turn_id: expectString(val.source_turn_id),
    body: expectString(val.body),
    is_ai_draft: expectBoolean(val.is_ai_draft),
    missing_fields: expectStringArray(val.missing_fields),
  };
}

function validateCommunicationSummary(val: unknown): CommunicationSummary {
  if (!isRecord(val)) throw invalidResponseError();
  return {
    title: expectString(val.title, false),
    key_points: expectStringArray(val.key_points),
    draft_snippet: expectString(val.draft_snippet),
  };
}

function validateRebuttalCard(val: unknown): RebuttalCard {
  if (!isRecord(val)) throw invalidResponseError();
  if (!isRecord(val.scripts)) throw invalidResponseError();
  return {
    id: expectString(val.id, false),
    category: expectString(val.category, false),
    category_label: expectString(val.category_label, false),
    objection_quote: expectString(val.objection_quote, false),
    legal_flaw: expectString(val.legal_flaw),
    trap_warning: expectString(val.trap_warning),
    scripts: {
      mild: expectString(val.scripts.mild),
      firm: expectString(val.scripts.firm),
      ultimatum: expectString(val.scripts.ultimatum),
    },
    citations: expectStringArray(val.citations),
  };
}

function validateDocumentsAndRebuttals(val: unknown): DocumentsAndRebuttals {
  if (!isRecord(val)) throw invalidResponseError();
  if (!Array.isArray(val.rebuttals)) throw invalidResponseError();
  return {
    latest_version:
      val.latest_version === null || val.latest_version === undefined
        ? null
        : validateSavedDocumentSnapshot(val.latest_version),
    communication_summary: validateCommunicationSummary(val.communication_summary),
    rebuttals: val.rebuttals.map(validateRebuttalCard),
    disclaimer: expectString(val.disclaimer),
  };
}

export function validateBattlePackResponse(val: unknown): BattlePackResponse {
  if (!isRecord(val)) throw invalidResponseError();
  const sessionId = expectString(val.session_id, false);
  if (!UUID_PATTERN.test(sessionId)) throw invalidResponseError();

  const snapshotFingerprint = expectString(val.snapshot_fingerprint, false);
  if (snapshotFingerprint.length < 16 || snapshotFingerprint.length > 64) {
    throw invalidResponseError();
  }

  if (
    typeof val.requested_scenario !== 'string' ||
    !VALID_SCENARIO_INPUTS.has(val.requested_scenario as BattlePackScenarioInput)
  ) {
    throw invalidResponseError();
  }
  if (
    typeof val.detected_scenario !== 'string' ||
    !VALID_EFFECTIVE_SCENARIOS.has(val.detected_scenario as EffectiveScenario)
  ) {
    throw invalidResponseError();
  }
  if (
    typeof val.effective_scenario !== 'string' ||
    !VALID_EFFECTIVE_SCENARIOS.has(val.effective_scenario as EffectiveScenario)
  ) {
    throw invalidResponseError();
  }

  if (
    val.small_claim_threshold_yuan !== null &&
    val.small_claim_threshold_yuan !== undefined &&
    (typeof val.small_claim_threshold_yuan !== 'number' || !Number.isFinite(val.small_claim_threshold_yuan))
  ) {
    throw invalidResponseError();
  }

  if (
    !Array.isArray(val.available_scenarios) ||
    !Array.isArray(val.confirmed_facts) ||
    !Array.isArray(val.bound_attachments) ||
    !Array.isArray(val.reminders) ||
    !Array.isArray(val.filing_checklists)
  ) {
    throw invalidResponseError();
  }

  return {
    session_id: sessionId,
    case_title: expectString(val.case_title),
    latest_turn_id: expectString(val.latest_turn_id, false),
    workbench_revision: expectNonNegativeInt(val.workbench_revision),
    snapshot_fingerprint: snapshotFingerprint,
    generated_at: expectString(val.generated_at, false),
    requested_scenario: val.requested_scenario as BattlePackScenarioInput,
    detected_scenario: val.detected_scenario as EffectiveScenario,
    detected_scenario_label: expectString(val.detected_scenario_label, false),
    effective_scenario: val.effective_scenario as EffectiveScenario,
    effective_scenario_label: expectString(val.effective_scenario_label, false),
    available_scenarios: val.available_scenarios.map(validateScenarioOption),
    jurisdiction_label: expectString(val.jurisdiction_label),
    small_claim_threshold_yuan: val.small_claim_threshold_yuan ?? null,
    has_ai_content: expectBoolean(val.has_ai_content),
    ai_disclosure: expectNullableString(val.ai_disclosure),
    redacted: expectBoolean(val.redacted),
    redaction_summary: validateRedactionSummary(val.redaction_summary),
    confirmed_facts: val.confirmed_facts.map(validateConfirmedFact),
    bound_attachments: val.bound_attachments.map(validateBoundAttachment),
    reminders: val.reminders.map(validateReminderItem),
    document_versions_count: expectNonNegativeInt(val.document_versions_count),
    evidence_audit: validateEvidenceAudit(val.evidence_audit),
    chronology_index: validateChronologyIndex(val.chronology_index),
    filing_checklists: val.filing_checklists.map(validatePlatformChecklist),
    documents_and_rebuttals: validateDocumentsAndRebuttals(val.documents_and_rebuttals),
    citation_metadata: validateCitationMetadata(val.citation_metadata),
    disclaimer: expectString(val.disclaimer),
  };
}

export async function fetchCaseEntitlement(
  sessionId: string,
  { signal }: { signal?: AbortSignal } = {}
): Promise<CaseEntitlement> {
  const payload = await requestBilling(
    entitlementPath(sessionId), { method: 'GET', signal },
  );
  if (typeof payload.enforcement_enabled !== 'boolean' || typeof payload.has_pro_pass !== 'boolean') {
    throw invalidBillingResponse();
  }
  const { enforcement_enabled, has_pro_pass, price_fen, currency, sku_code, enabled_payment_channels,
    entitlement, order, checkout_order_id } = payload;
  if ((entitlement !== undefined && entitlement !== null && !isRecord(entitlement)) ||
      (order !== undefined && order !== null && !isRecord(order)) ||
      (checkout_order_id != null && (typeof checkout_order_id !== 'string' || !UUID_PATTERN.test(checkout_order_id)))) {
    throw invalidBillingResponse();
  }
  const flags = { enforcement_enabled, has_pro_pass };
  if (!Object.keys(payload).some(key =>
    !['enforcement_enabled', 'has_pro_pass', 'entitlement', 'order'].includes(key))) {
    return flags;
  }
  if (!isPositiveInteger(price_fen) || !isNonBlank(currency) || !isNonBlank(sku_code) ||
      !Array.isArray(enabled_payment_channels) || !enabled_payment_channels.every(isPaymentChannel) ||
      entitlement === undefined || order === undefined) {
    throw invalidBillingResponse();
  }
  return { ...flags, price_fen, currency, sku_code, enabled_payment_channels: [...new Set(enabled_payment_channels)],
    entitlement, order, ...(checkout_order_id !== undefined ? { checkout_order_id } : {}) };
}

const BILLING_MESSAGES: Record<string, string> = {
  session_not_found: '当前案件不存在或已过期，请刷新案件列表。',
  billing_order_not_found: '未找到本案的支付订单，请核对后重试。',
  case_entitlement_already_active: '本案专业通行证已生效。',
  billing_order_conflict: '订单状态或下单参数冲突，请刷新订单状态。',
  payment_channel_unavailable: '该支付渠道暂未启用，请切换渠道或稍后重试。',
  payment_gateway_unavailable: '支付网关暂不可用，请稍后重试。',
  service_draining: '支付服务暂缓接收新订单，请稍后重试。',
  request_validation: '支付请求参数校验未通过，请刷新后重试。',
  invalid_request: '支付请求参数校验未通过，请刷新后重试。',
};
const BILLING_STATUS_MESSAGES: Record<number, string> = {
  401: '登录状态已失效，请重新登录后继续。',
  403: '当前账户无法操作本案支付，请刷新页面后重试。',
  404: '当前案件或订单不存在，请刷新后重试。',
  409: '订单状态发生变化，请刷新后重试。',
  422: '支付请求参数校验未通过，请刷新后重试。',
  503: '支付服务暂不可用，请稍后重试。',
};

function invalidBillingResponse() {
  return invalidResponseError('支付服务返回的数据无效，请稍后重试。');
}

function isNonBlank(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isPositiveInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
}

function isPaymentChannel(value: unknown): value is PaymentChannel {
  return value === 'wechat' || value === 'alipay';
}

export function isMaterialSnapshotFingerprint(value: unknown): value is string {
  return typeof value === 'string' && /^[0-9a-f]{16,64}$/.test(value);
}

function entitlementPath(sessionId: string): string {
  if (typeof sessionId !== 'string' || !UUID_PATTERN.test(sessionId)) {
    throw invalidRequestError('无效的案件会话编号，请重新选择案件。');
  }
  return `/api/sessions/${sessionId.toLowerCase()}/entitlement`;
}

async function requestBilling(path: string, options: RequestInit) {
  options.signal?.throwIfAborted();
  const response = await safeFetch(path, options);
  if (!response.ok) {
    const error = await responseError(response);
    options.signal?.throwIfAborted();
    const message = Object.hasOwn(BILLING_MESSAGES, error.code) ? BILLING_MESSAGES[error.code] : undefined;
    if (message || !['csrf_invalid', 'same_origin_required', 'registration_required'].includes(error.code)) {
      error.userMessage = message ?? BILLING_STATUS_MESSAGES[response.status] ?? error.userMessage;
    }
    throw error;
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    options.signal?.throwIfAborted();
    throw invalidBillingResponse();
  }
  options.signal?.throwIfAborted();
  if (!isRecord(payload)) throw invalidBillingResponse();
  return payload;
}

export function formatFenToYuan(fen: number): string {
  const fraction = fen % 100;
  return `${(fen - fraction) / 100}.${String(fraction).padStart(2, '0')}`;
}

export function validatePaymentCodeUrl(channel: PaymentChannel, codeUrl: string): string {
  // Version 10-L can hold 271 ASCII bytes in Byte mode.
  if (typeof codeUrl !== 'string' || !codeUrl || codeUrl.length > 271 ||
      /[\s\p{Cc}\p{Cf}\\]/u.test(codeUrl) ||
      new TextEncoder().encode(codeUrl).length > (/[^\x00-\x7F]/.test(codeUrl) ? 270 : 271)) {
    throw invalidBillingResponse();
  }
  if (channel === 'wechat' && /^weixin:\/\/wxpay\/.+/.test(codeUrl)) return codeUrl;
  if (channel === 'alipay' && /^https:\/\/[^/]/i.test(codeUrl)) {
    try {
      const url = new URL(codeUrl);
      if (url.protocol === 'https:' && url.hostname && !url.username && !url.password) return codeUrl;
    } catch {
      // An unparsable payment URL cannot be shown or copied.
    }
  }
  throw invalidBillingResponse();
}

function parseCasePassOrder(payload: Record<string, unknown>): Omit<CasePassOrder, 'channel'> {
  const { order_id, sku_code, status, amount_fen, currency, created_at, updated_at, paid_at, refunded_at } = payload;
  if (typeof order_id !== 'string' || !UUID_PATTERN.test(order_id) ||
      !isNonBlank(sku_code) || !isPositiveInteger(amount_fen) || !isNonBlank(currency) ||
      !isNonBlank(created_at) || !isNonBlank(updated_at) ||
      (paid_at !== null && !isNonBlank(paid_at)) || (refunded_at !== null && !isNonBlank(refunded_at)) ||
      (status !== 'pending' && status !== 'paid' && status !== 'closed' &&
        status !== 'failed' && status !== 'expired' && status !== 'refunded')) {
    throw invalidBillingResponse();
  }
  return { order_id, sku_code, status, amount_fen, currency, created_at, updated_at, paid_at, refunded_at };
}

export async function createCasePassOrder(
  sessionId: string,
  { channel, idempotencyKey, materialSnapshotFingerprint, signal }: {
    channel: PaymentChannel;
    idempotencyKey: string;
    materialSnapshotFingerprint?: string;
    signal?: AbortSignal;
  },
): Promise<CasePassOrderCheckout> {
  const path = entitlementPath(sessionId);
  if (!isPaymentChannel(channel) || typeof idempotencyKey !== 'string' ||
      !/^[!-~]{1,128}$/.test(idempotencyKey) ||
      (materialSnapshotFingerprint !== undefined && !isMaterialSnapshotFingerprint(materialSnapshotFingerprint))) {
    throw invalidRequestError('支付渠道或订单参数无效，请重新选择后重试。');
  }
  const payload = await requestBilling(`${path}/orders`, {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    body: JSON.stringify({ channel, material_snapshot_fingerprint: materialSnapshotFingerprint }),
    signal,
  });
  const order = parseCasePassOrder(payload);
  if (payload.channel !== channel || typeof payload.code_url !== 'string' ||
      !isPositiveInteger(payload.expires_in_seconds)) throw invalidBillingResponse();
  return { ...order, channel, code_url: validatePaymentCodeUrl(channel, payload.code_url),
    expires_in_seconds: payload.expires_in_seconds };
}

export async function fetchCasePassOrder(
  sessionId: string, orderId: string, { signal }: { signal?: AbortSignal } = {},
): Promise<CasePassOrderStatus> {
  const path = entitlementPath(sessionId);
  if (typeof orderId !== 'string' || !UUID_PATTERN.test(orderId)) {
    throw invalidRequestError('订单编号无效，无法查询支付状态。');
  }
  const payload = await requestBilling(`${path}/orders/${orderId.toLowerCase()}`, { method: 'GET', signal });
  const order = parseCasePassOrder(payload);
  const { channel, has_pro_pass, payment_reconciliation } = payload;
  if (order.order_id !== orderId || typeof has_pro_pass !== 'boolean' ||
      (channel !== null && !isPaymentChannel(channel)) ||
      (payment_reconciliation != null && payment_reconciliation !== 'closing' &&
        payment_reconciliation !== 'review')) throw invalidBillingResponse();
  return { ...order, channel, has_pro_pass,
    ...(payment_reconciliation !== undefined ? { payment_reconciliation } : {}) };
}

export async function fetchCaseBattlePack(
  sessionId: string,
  options: FetchBattlePackOptions = {}
): Promise<BattlePackResponse> {
  if (typeof sessionId !== 'string' || !UUID_PATTERN.test(sessionId)) {
    throw invalidRequestError('无效的案件会话编号，无法生成维权作战包。');
  }
  const scenario: BattlePackScenarioInput = options.scenario ?? 'auto';
  if (!VALID_SCENARIO_INPUTS.has(scenario)) {
    throw invalidRequestError('无效的维权场景选项，请重新选择后再试。');
  }
  const redact = options.redact ?? true;
  if (typeof redact !== 'boolean') {
    throw invalidRequestError('脱敏参数格式无效。');
  }

  const params = new URLSearchParams({
    scenario,
    redact: redact ? 'true' : 'false',
  });
  const response = await safeFetch(
    `/api/sessions/${encodeURIComponent(sessionId)}/battle-pack?${params.toString()}`,
    {
      method: 'GET',
      signal: options.signal,
    }
  );
  if (!response.ok) {
    const err = await responseError(response);
    if (response.status === 404) {
      err.userMessage = '当前案件不存在或已失效，请刷新案件列表后重试。';
    } else if (response.status === 401 || response.status === 403) {
      err.userMessage = err.userMessage || '请先登录后再查看本案维权作战包。';
    } else if (response.status === 422) {
      err.userMessage = err.userMessage || '作战包请求参数校验未通过，请刷新后重试。';
    }
    throw err;
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw invalidResponseError('维权作战包响应解析失败，请稍后重试。');
  }

  try {
    const validated = validateBattlePackResponse(payload);
    if (validated.session_id !== sessionId) {
      throw invalidResponseError('返回的案件作战包与当前案件不一致，已拒绝展示。');
    }
    if (
      validated.requested_scenario !== scenario ||
      (scenario !== 'auto' && validated.effective_scenario !== scenario)
    ) {
      throw invalidResponseError('返回的作战包场景与当前选择不一致，已拒绝展示。');
    }
    if (
      validated.redacted !== redact ||
      validated.redaction_summary.redacted !== redact
    ) {
      throw invalidResponseError('返回的作战包脱敏状态与当前设置不一致，已拒绝展示。');
    }
    return validated;
  } catch (cause) {
    if (cause instanceof ApiError) {
      throw cause;
    }
    throw invalidResponseError();
  }
}
