import { safeFetch, responseError, ApiError } from './http.js';

export interface CalculatorJurisdictionItem {
  code: string;
  province_code: string | null;
  name: string;
  aliases: string[];
  as_of: string | null;
  average_annual_wage_yuan: number | null;
  average_monthly_wage_yuan: number | null;
  small_claim_threshold_yuan: number | null;
  agreed_small_claim_max_yuan: number | null;
  source_note: string;
}

export interface CalculatorJurisdictionsResponse {
  version: string;
  default_code: string;
  count: number;
  items: CalculatorJurisdictionItem[];
  notice: string;
}

export interface CalculatorStatuteRef {
  ref: string;
  law_name: string;
  article_no: string;
  summary: string;
}

export interface CalculatorLineItem {
  key: string;
  label: string;
  amount_yuan: number | null;
  amount_max_yuan?: number | null;
  formula: string;
  steps: string[];
  legal_refs: string[];
  note: string;
}

export interface CalculatorResultBase<TSummary = Record<string, unknown>> {
  calculator: 'labor' | 'consumer' | 'litigation_fee' | 'interest_deadline';
  mode?: string;
  title: string;
  summary: TSummary;
  items: CalculatorLineItem[];
  total_yuan: number | null;
  legal_basis: CalculatorStatuteRef[];
  notes: string[];
  disclaimer: string;
}

export type LaborTerminationType = 'none' | 'n' | 'n_plus_1' | '2n';

export interface LaborCalculatorRequest {
  monthly_wage: number;
  work_years?: number;
  work_months?: number | null;
  termination_type?: LaborTerminationType;
  notice_month_wage?: number | null;
  jurisdiction?: string | null;
  local_avg_monthly_wage?: number | null;
  apply_three_times_cap?: boolean;
  unwritten_contract_months?: number;
  overtime_base_wage?: number | null;
  weekday_overtime_hours?: number;
  weekend_overtime_hours?: number;
  holiday_overtime_hours?: number;
  unused_annual_leave_days?: number;
}

export interface LaborCalculatorSummary {
  total_yuan: number;
  severance_yuan: number;
  notice_pay_yuan: number;
  double_wage_diff_yuan: number;
  overtime_yuan: number;
  annual_leave_extra_yuan: number;
  statutory_n_months: number;
  effective_n_months: number;
  effective_wage_base_yuan: number;
  three_times_cap_applied: boolean;
  three_times_cap_threshold_yuan: number | null;
  jurisdiction_code: string | null;
  jurisdiction_name: string | null;
}

export type LaborCalculatorResponse = CalculatorResultBase<LaborCalculatorSummary>;

export type ConsumerCalculatorMode = 'consumer_fraud' | 'food_safety' | 'prepaid_refund';
export type PrepaidFaultParty = 'merchant' | 'consumer' | 'both';

export interface ConsumerCalculatorRequest {
  mode: ConsumerCalculatorMode;
  purchase_amount?: number | null;
  actual_loss?: number;
  include_refund?: boolean;
  paid_amount?: number | null;
  gift_amount?: number;
  total_sessions?: number | null;
  used_sessions?: number | null;
  original_unit_price?: number | null;
  used_original_value?: number | null;
  used_discounted_value?: number | null;
  fault_party?: PrepaidFaultParty;
}

export type ConsumerCalculatorResponse = CalculatorResultBase<Record<string, unknown>>;

export type LitigationCaseType =
  | 'property'
  | 'labor'
  | 'divorce'
  | 'personality_rights'
  | 'other_non_property';

export type LitigationProcedure =
  | 'ordinary'
  | 'summary'
  | 'small_claim'
  | 'mediation_or_withdrawal';

export interface LitigationFeeCalculatorRequest {
  case_type: LitigationCaseType;
  claim_amount: number;
  procedure: LitigationProcedure;
  jurisdiction?: string | null;
}

export interface SmallClaimThresholdInfo {
  jurisdiction_code: string;
  jurisdiction_name: string;
  as_of: string | null;
  mandatory_threshold_yuan: number;
  agreed_threshold_max_yuan: number;
  eligibility: string;
  message: string;
  source_note: string;
}

export interface LitigationFeeSummary {
  case_type: LitigationCaseType;
  procedure: LitigationProcedure;
  claim_amount_yuan: number;
  full_fee_yuan: number;
  full_fee_max_yuan: number;
  half_fee_yuan: number;
  half_fee_max_yuan: number;
  payable_fee_yuan: number;
  payable_fee_max_yuan: number;
  is_half_reduction: boolean;
  small_claim: SmallClaimThresholdInfo | null;
}

export type LitigationFeeCalculatorResponse = CalculatorResultBase<LitigationFeeSummary>;

export type StatutoryDeadlineType =
  | 'none'
  | 'civil_general_3y'
  | 'labor_arbitration_1y'
  | 'online_return_7d'
  | 'durable_goods_defect_6m'
  | 'small_claim_trial_2m';

export interface InterestDeadlineCalculatorRequest {
  principal_yuan?: number | null;
  annual_rate_pct?: number;
  start_date?: string | null;
  end_date?: string | null;
  overdue_days?: number | null;
  agreed_penalty_yuan?: number | null;
  actual_loss_yuan?: number | null;
  deadline_type?: StatutoryDeadlineType;
  event_date?: string | null;
  as_of_date?: string | null;
}

export interface StatutoryDeadlineSummary {
  deadline_type: StatutoryDeadlineType;
  label: string;
  event_date: string;
  as_of_date: string;
  deadline_date: string;
  remaining_days: number;
  status: 'expired' | 'due_today' | 'urgent' | 'active';
  status_label: string;
}

export interface InterestDeadlineSummary {
  principal_yuan?: number;
  annual_rate_pct?: number;
  overdue_days?: number;
  interest_yuan?: number;
  principal_plus_interest_yuan?: number;
  agreed_penalty_yuan?: number;
  actual_loss_base_yuan?: number | null;
  penalty_30pct_threshold_yuan?: number | null;
  penalty_excessive_risk?: boolean;
  penalty_below_loss?: boolean;
  deadline?: StatutoryDeadlineSummary;
}

export type InterestDeadlineCalculatorResponse = CalculatorResultBase<InterestDeadlineSummary>;

export type AnyCalculatorResponse =
  | LaborCalculatorResponse
  | ConsumerCalculatorResponse
  | LitigationFeeCalculatorResponse
  | InterestDeadlineCalculatorResponse;

function isObject(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val);
}

function invalidResponseError(message = '试算结果数据格式异常，已停止展示。'): ApiError {
  return new ApiError({
    code: 'invalid_response',
    status: 500,
    message: 'Invalid calculator response',
    userMessage: message,
    retryable: true,
  });
}

export function validateJurisdictionsResponse(val: unknown): CalculatorJurisdictionsResponse {
  if (!isObject(val) || !Array.isArray(val.items)) {
    throw invalidResponseError('地区标准列表格式异常，请稍后重试。');
  }
  const items: CalculatorJurisdictionItem[] = [];
  for (const raw of val.items) {
    if (!isObject(raw) || typeof raw.code !== 'string' || typeof raw.name !== 'string') {
      throw invalidResponseError('地区标准条目格式异常。');
    }
    items.push({
      code: raw.code,
      province_code: typeof raw.province_code === 'string' ? raw.province_code : null,
      name: raw.name,
      aliases: Array.isArray(raw.aliases) ? raw.aliases.filter((a): a is string => typeof a === 'string') : [],
      as_of: typeof raw.as_of === 'string' ? raw.as_of : null,
      average_annual_wage_yuan: typeof raw.average_annual_wage_yuan === 'number' ? raw.average_annual_wage_yuan : null,
      average_monthly_wage_yuan: typeof raw.average_monthly_wage_yuan === 'number' ? raw.average_monthly_wage_yuan : null,
      small_claim_threshold_yuan: typeof raw.small_claim_threshold_yuan === 'number' ? raw.small_claim_threshold_yuan : null,
      agreed_small_claim_max_yuan: typeof raw.agreed_small_claim_max_yuan === 'number' ? raw.agreed_small_claim_max_yuan : null,
      source_note: typeof raw.source_note === 'string' ? raw.source_note : '',
    });
  }
  return {
    version: typeof val.version === 'string' ? val.version : '',
    default_code: typeof val.default_code === 'string' ? val.default_code : 'CN',
    count: typeof val.count === 'number' ? val.count : items.length,
    items,
    notice: typeof val.notice === 'string' ? val.notice : '',
  };
}

export function validateCalculatorResponse<T extends AnyCalculatorResponse>(val: unknown): T {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.calculator !== 'string' || typeof val.title !== 'string') throw invalidResponseError();
  if (!isObject(val.summary)) throw invalidResponseError();
  if (!Array.isArray(val.items)) throw invalidResponseError();
  if (!Array.isArray(val.legal_basis)) throw invalidResponseError();
  if (typeof val.disclaimer !== 'string') throw invalidResponseError();

  for (const item of val.items) {
    if (!isObject(item) || typeof item.key !== 'string' || typeof item.label !== 'string') {
      throw invalidResponseError();
    }
    if (!Array.isArray(item.steps)) throw invalidResponseError();
  }

  return val as unknown as T;
}

function stripUndefined<T extends Record<string, unknown>>(obj: T): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== undefined) {
      out[k] = v;
    }
  }
  return out;
}

async function requestCalculatorJson<T>(
  path: string,
  options: RequestInit,
  validator: (val: unknown) => T,
  signal?: AbortSignal
): Promise<T> {
  const response = await safeFetch(path, { ...options, signal: signal || options.signal });
  if (!response.ok) {
    throw await responseError(response);
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw invalidResponseError();
  }
  return validator(data);
}

export async function getCalculatorJurisdictions(
  signal?: AbortSignal
): Promise<CalculatorJurisdictionsResponse> {
  return requestCalculatorJson(
    '/api/tools/calculators/jurisdictions',
    { method: 'GET' },
    validateJurisdictionsResponse,
    signal
  );
}

export async function calculateLabor(
  payload: LaborCalculatorRequest,
  signal?: AbortSignal
): Promise<LaborCalculatorResponse> {
  return requestCalculatorJson(
    '/api/tools/calculators/labor',
    {
      method: 'POST',
      body: JSON.stringify(stripUndefined(payload as unknown as Record<string, unknown>)),
    },
    (val) => validateCalculatorResponse<LaborCalculatorResponse>(val),
    signal
  );
}

export async function calculateConsumer(
  payload: ConsumerCalculatorRequest,
  signal?: AbortSignal
): Promise<ConsumerCalculatorResponse> {
  return requestCalculatorJson(
    '/api/tools/calculators/consumer',
    {
      method: 'POST',
      body: JSON.stringify(stripUndefined(payload as unknown as Record<string, unknown>)),
    },
    (val) => validateCalculatorResponse<ConsumerCalculatorResponse>(val),
    signal
  );
}

export async function calculateLitigationFee(
  payload: LitigationFeeCalculatorRequest,
  signal?: AbortSignal
): Promise<LitigationFeeCalculatorResponse> {
  return requestCalculatorJson(
    '/api/tools/calculators/litigation-fee',
    {
      method: 'POST',
      body: JSON.stringify(stripUndefined(payload as unknown as Record<string, unknown>)),
    },
    (val) => validateCalculatorResponse<LitigationFeeCalculatorResponse>(val),
    signal
  );
}

export async function calculateInterestDeadline(
  payload: InterestDeadlineCalculatorRequest,
  signal?: AbortSignal
): Promise<InterestDeadlineCalculatorResponse> {
  return requestCalculatorJson(
    '/api/tools/calculators/interest-deadline',
    {
      method: 'POST',
      body: JSON.stringify(stripUndefined(payload as unknown as Record<string, unknown>)),
    },
    (val) => validateCalculatorResponse<InterestDeadlineCalculatorResponse>(val),
    signal
  );
}

export function formatYuan(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} 元`;
}

/**
 * Formats any calculator response into a clean, transparent plain-text summary
 * suitable for clipboard copy or handoff to DocumentDraftTool.
 */
export function formatCalculatorResultAsText(result: AnyCalculatorResponse): string {
  const lines: string[] = [];
  lines.push(`【${result.title}】`);
  if (typeof result.total_yuan === 'number') {
    lines.push(`试算参考总额：${formatYuan(result.total_yuan)}`);
  }
  lines.push('');

  for (const [idx, item] of result.items.entries()) {
    const amountLabel =
      typeof item.amount_yuan === 'number'
        ? typeof item.amount_max_yuan === 'number' && item.amount_max_yuan !== item.amount_yuan
          ? `${formatYuan(item.amount_yuan)} ～ ${formatYuan(item.amount_max_yuan)}`
          : formatYuan(item.amount_yuan)
        : '';
    lines.push(`${idx + 1}. ${item.label}${amountLabel ? `：${amountLabel}` : ''}`);
    if (item.formula) {
      lines.push(`   公式：${item.formula}`);
    }
    for (const step of item.steps) {
      lines.push(`   - ${step}`);
    }
    if (item.note) {
      lines.push(`   提示：${item.note}`);
    }
  }

  if (result.legal_basis.length > 0) {
    lines.push('');
    lines.push('【依据法条】');
    for (const law of result.legal_basis) {
      lines.push(`- 《${law.law_name}》${law.article_no}：${law.summary}`);
    }
  }

  if (result.notes.length > 0) {
    lines.push('');
    lines.push('【核对提示】');
    for (const n of result.notes) {
      lines.push(`- ${n}`);
    }
  }

  if (result.disclaimer) {
    lines.push('');
    lines.push(`免责声明：${result.disclaimer}`);
  }

  return lines.join('\n');
}
