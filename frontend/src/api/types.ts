/*
 * 与后端 app/api/schemas.py 对应的接口类型。
 * 字段名保持 snake_case，与 JSON 一致，不做转换。后端改字段时同步修改这里。
 */

export * from './workbench-types';

export type ConsultStatus = "need_more_facts" | "ready" | "escalate";

export type TurnKind =
  | "fact_collection"
  | "initial_plan"
  | "plan_update"
  | "followup_answer"
  | "new_case"
  | "unverified_guidance"
  | "emergency_guidance";

export type CoverageMode = "formal" | "unverified_guidance" | "emergency_guidance";

export type RiskFlag =
  | "immediate_danger"
  | "minor_harm"
  | "urgent_medical"
  | "suspected_crime"
  | "fraud_loss"
  | "evidence_loss";

export interface Coverage {
  mode: CoverageMode;
  topic_id: string;
  topic_label: string;
  confidence: number | null;
  playbook_id: string | null;
  notice: string;
  risk_flags: RiskFlag[];
}

export interface CommunicationGuide {
  recipient: string;
  channels: string[];
  when_to_send: string;
  objective: string;
  message: string;
  after_sending: string[];
  escalation: string[];
  required_before_send: string[];
}

export interface Guidance {
  direct_answer: string | null;
  evidence_now: string[];
  actions: string[];
  communication_guide: CommunicationGuide;
  limitations: string[];
  next_question: string | null;
}

export interface Verdict {
  code: string;
  label: string;
  status: ConsultStatus;
  rule_ids: string[];
  key_point: string;
}

export type TimeLimitStatus = "active" | "due_today" | "expired" | "unknown";

export interface TimeLimit {
  label: string;
  status: TimeLimitStatus;
  /** ISO 日期 YYYY-MM-DD */
  start_date: string | null;
  deadline: string | null;
  remaining_days: number | null;
  /** 形如 "劳动争议调解仲裁法.第二十七条"，可与 Citation.ref 对应 */
  legal_ref: string;
  reminder: string;
}

export interface Jurisdiction {
  code: string | null;
  name: string | null;
  status: "supported" | "unknown" | "local_data_missing";
  small_claim_threshold_yuan: number | null;
  notices: string[];
}

export interface Plan {
  summary: string;
  evidence_now: string[];
  actions: string[];
  communication_text: string;
  communication_guide: CommunicationGuide | null;
  limitations: string[];
  time_limit: TimeLimit | null;
  jurisdiction: Jurisdiction;
  rendered_text: string | null;
  evidence_request_text: string | null;
}

export interface NewCase {
  scenario_id: string | null;
  label: string | null;
}

export interface Reply {
  text: string;
  suggested_actions: string[];
  citation_refs: string[];
  new_case: NewCase | null;
}

export type BasisScope = "case_specific" | "general";

export interface Citation {
  /** 形如 "住房租赁条例.第十条" */
  ref: string;
  law_name: string;
  article_no: string;
  content: string;
  effective_date: string;
  source_url: string;
  basis_scope: BasisScope;
  applicability_notice: string | null;
}

export type AttachmentMediaType = string;

export interface TurnAttachment {
  id: string;
  status: "bound";
  original_name: string;
  media_type: AttachmentMediaType;
  size_bytes: number;
  page_count: number;
  extraction_method: string;
  warnings: string[];
  confirmed_text: string;
}

/** 用量信息只用于内部统计，界面上不得展示（见安全契约：禁止出现 Provider、Token 用量等内部标签）。 */
export interface Usage {
  provider: string;
  model: string;
  request_id: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number | null;
}

export interface TrialQuota {
  remaining_total: number;
}

export interface RegisteredQuota {
  daily_token_limit: number;
  used_tokens: number;
  reserved_tokens: number;
  remaining_tokens: number;
  day_resets_at: string;
}

export type Quota = TrialQuota | RegisteredQuota;

export interface CustomProviderConfigPreset {
  id: string;
  display_name: string;
  base_url: string;
  model: string;
  reasoning_enabled: boolean;
}

export interface CustomProviderConfigResponse {
  enabled: boolean;
  allowed_hosts: string[];
  default_model: string;
  default_base_url: string;
  protocol: "chat_completions";
  presets: CustomProviderConfigPreset[];
}

export interface CustomProviderRequest {
  base_url: string;
  model: string;
  api_key: string;
  data_processing_accepted: true;
  reasoning_enabled?: boolean;
}

export interface CustomProviderTestResponse {
  connected: true;
  provider: "custom";
  model: string;
}

export type PlatformProviderId = "deepseek" | "qwen" | "qwen_flash" | "qwen_glm" | "qwen_kimi" | "zhipu" | "fake";

export interface ProviderItem {
  id: string;
  display_name: string;
  model: string;
  available: boolean;
  unavailable_reason: string | null;
  offline: boolean;
  is_default: boolean;
}

export interface ProviderListResponse {
  providers: ProviderItem[];
}

export type ProviderErrorCode =
  | "provider_rate_limited"
  | "provider_rejected"
  | "provider_timeout"
  | "provider_unavailable"
  | "provider_busy"
  | "provider_invalid_output"
  | "provider_configuration"
  | "provider_network";

export interface ConsultResponse {
  session_id: string;
  turn_id: string;
  audit_id: string;
  followup_round: number;
  can_ask_more: boolean;
  status: ConsultStatus;
  turn_kind: TurnKind | null;
  coverage: Coverage | null;
  guidance: Guidance | null;
  verdict: Verdict | null;
  plan: Plan | null;
  reply: Reply | null;
  questions: string[];
  limitations: string[];
  citations: Citation[];
  attachments: TurnAttachment[];
  /** 模型成文失败、改用规则整理时为 true；界面显示降级提示和“重新生成”。 */
  degraded: boolean;
  regeneration_available?: boolean | null;
  provider_error_code?: ProviderErrorCode | null;
  case_facts?: Array<{ key: string; label: string; value: string }>;
  usage: Usage;
  quota: Quota | null;
}

export interface ConsultRequest {
  session_id?: string;
  message: string;
  jurisdiction?: string;
  attachment_ids?: string[];
  custom_provider?: CustomProviderRequest | null;
  provider_id?: PlatformProviderId | string | null;
}

export type HistoryStatus = ConsultStatus;

export interface SessionSummary {
  session_id: string;
  title: string;
  scenario_id: string | null;
  status: HistoryStatus;
  pinned: boolean;
  archived: boolean;
  metadata_revision: number;
  created_at: string;
  updated_at: string;
  expires_at: string;
}

export interface SessionTurn {
  turn_id: string;
  user_message: string;
  response: ConsultResponse;
  created_at: string;
}

export interface SessionDetail {
  session: SessionSummary;
  turns: SessionTurn[];
}

export interface SafeError {
  detail: { code: string; message: string };
}

/* ---- 案件管理与事实核对（v2）---- */
export type FactFieldType = "string" | "number" | "integer" | "boolean" | "date" | "enum";
export type FactReviewState = "unconfirmed" | "confirmed" | "missing";

export interface FactFieldOption {
  value: string;
  label: string;
}

export interface FactField {
  key: string;
  label: string;
  type: FactFieldType;
  value: string | number | boolean | null;
  options: FactFieldOption[];
  required: boolean;
  review_state: FactReviewState;
  source_turn_id: string | null;
  source_excerpt: string | null;
  attachment_ids: string[];
}

export interface SessionFactsResponse {
  session_id: string;
  scenario_id: string | null;
  latest_turn_id: string;
  fields: FactField[];
}

export interface UpdateFactsRequest {
  expected_latest_turn_id: string;
  expected_scenario_id: string | null;
  updates: Record<string, string | number | boolean | null>;
}

export interface UpdateSessionMetadataRequest {
  expected_revision: number;
  title?: string | null;
  pinned?: boolean;
  archived?: boolean;
}

export interface ListSessionsOptions {
  q?: string;
  archived?: "active" | "archived" | "all";
}

/* ---- 行动记录与案件摘要导出 ---- */
export type ActionStatus = 'pending' | 'in_progress' | 'done';

export interface ActionItem {
  order: number;
  text: string;
  status: ActionStatus;
  notes: string;
  revision: number;
  updated_at: string | null;
  completed_at: string | null;
}

export interface SessionActionsResponse {
  session_id: string;
  latest_turn_id: string;
  scenario_id: string | null;
  plan_turn_id: string | null;
  unavailable_reason: string | null;
  actions: ActionItem[];
}

export interface UpdateActionRequest {
  expected_latest_turn_id: string;
  plan_turn_id: string;
  order: number;
  expected_revision: number;
  status?: ActionStatus;
  notes?: string;
}

export interface SessionExportResponse {
  session_id: string;
  latest_turn_id: string;
  plan_turn_id: string | null;
  filename: string;
  media_type: 'text/markdown';
  content: string;
  generated_at: string;
}

/* ---- 协商文书草稿（v2）---- */
export interface LetterDraft {
  title: string;
  body: string;
  revision: number;
  updated_at: string | null;
}

export interface SavedLetter {
  plan_turn_id: string;
  title: string;
  revision: number;
  updated_at: string;
  is_current: boolean;
}

export interface LetterResponse {
  session_id: string;
  latest_turn_id: string;
  active_plan_turn_id: string | null;
  plan_turn_id: string | null;
  is_current: boolean;
  unavailable_reason: string | null;
  source_text: string | null;
  required_before_send: string[];
  draft: LetterDraft | null;
  saved_drafts: SavedLetter[];
}

export interface SaveLetterRequest {
  expected_latest_turn_id: string;
  plan_turn_id: string;
  expected_revision: number;
  title: string;
  body: string;
}

/* ---- 咨询进度流（POST /api/consult/stream、/api/trial/consult/stream） ----
 * 响应为 text/event-stream，每帧 "event: <名称>\ndata: <JSON>\n\n"；以 ":" 开头的行是保活注释，忽略。
 * 事件顺序：若干 stage（步骤只增不减，追问轮会跳过 retrieval 等步骤）→ 一个 result 或一个 error。
 * 进入流之前的校验失败（422、401、403 等）仍以普通 JSON 错误返回，status 不是 200。
 */
export type ProgressStepId = "understand" | "facts" | "retrieval" | "rules" | "compose";

export const PROGRESS_STEPS: ReadonlyArray<{ id: ProgressStepId; label: string }> = [
  { id: "understand", label: "理解你的描述" },
  { id: "facts", label: "核对案件事实" },
  { id: "retrieval", label: "检索相关法条" },
  { id: "rules", label: "对照规则判断" },
  { id: "compose", label: "生成答复" },
];

export interface StageEvent {
  step: ProgressStepId;
  index: number;
  label: string;
}

export interface PreviewStatute {
  ref: string;
  law_name: string;
  article_no: string;
  summary: string;
  basis_scope: BasisScope;
}

export interface ConsultPreviewEvent {
  kind: "deterministic_preview";
  topic_label: string | null;
  coverage_mode: CoverageMode;
  statutes: PreviewStatute[];
  evidence_directions: string[];
  notice: string;
}

export interface StreamErrorEvent {
  status: number;
  detail: { code: string; message: string };
}

export type ConsultStreamEvent =
  | { event: "stage"; data: StageEvent }
  | { event: "preview"; data: ConsultPreviewEvent }
  | { event: "result"; data: ConsultResponse }
  | { event: "error"; data: StreamErrorEvent };
