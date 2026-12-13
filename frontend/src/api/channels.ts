import { safeFetch, responseError, ApiError } from './http.js';

export type DisputeType =
  | 'labor_termination'
  | 'overtime_pay'
  | 'deposit_deduction'
  | 'rental_habitability'
  | 'return_refused'
  | 'counterfeit_goods'
  | 'food_safety_claim'
  | 'prepaid_card'
  | 'training_refund'
  | 'auto_renewal'
  | 'renovation_default'
  | 'property_neighbor'
  | 'private_lending'
  | 'general';

export const DISPUTE_TYPE_OPTIONS: ReadonlyArray<{ value: DisputeType; label: string; group: string }> = [
  { value: 'labor_termination', label: '劳动违法解除 / 裁员赔偿', group: '劳动用工' },
  { value: 'overtime_pay', label: '拖欠工资 / 加班费 / 未签合同', group: '劳动用工' },
  { value: 'deposit_deduction', label: '租房扣押金 / 退租结算纠纷', group: '住房租赁' },
  { value: 'rental_habitability', label: '房屋漏水 / 甲醛 / 居住条件不符', group: '住房租赁' },
  { value: 'return_refused', label: '网购七日无理由退货被拒', group: '消费维权' },
  { value: 'counterfeit_goods', label: '消费欺诈 / 虚假宣传 / 售假', group: '消费维权' },
  { value: 'food_safety_claim', label: '食品安全 / 过期变质索赔', group: '消费维权' },
  { value: 'prepaid_card', label: '预付卡 / 健身美容充值退费跑路', group: '消费维权' },
  { value: 'training_refund', label: '教育培训退费纠纷', group: '消费维权' },
  { value: 'auto_renewal', label: 'App 自动续费 / 隐蔽扣款', group: '消费维权' },
  { value: 'renovation_default', label: '家庭装修延期 / 质量违约', group: '合同与邻里' },
  { value: 'property_neighbor', label: '物业服务 / 漏水噪音邻里纠纷', group: '合同与邻里' },
  { value: 'private_lending', label: '民间借贷逾期催收', group: '合同与邻里' },
  { value: 'general', label: '其他民事 / 消费一般纠纷', group: '通用' },
];

export interface ChannelRouteRequest {
  dispute_type: DisputeType | string;
  amount_yuan?: number | null;
  jurisdiction?: string | null;
  claimant_name?: string;
  respondent_name?: string;
  facts_summary?: string;
  claims_summary?: string;
}

export interface EscalationStep {
  step: number;
  name: string;
  channel: string;
  hotline_or_portal: string;
  when_to_use: string;
  materials_needed: string[];
  time_limit_hint: string;
}

export interface ComplaintFormField {
  label: string;
  value: string;
  hint: string;
}

export interface ComplaintFormPlatform {
  platform: string;
  fields: ComplaintFormField[];
}

export interface PleadingTemplateRowItem {
  label: string;
  value: string;
  hint?: string;
}

export interface PleadingTemplateSectionItem {
  heading: string;
  title?: string;
  rows: PleadingTemplateRowItem[];
}

export interface PleadingTemplatePayload {
  doc_type: 'labor_arbitration' | 'civil_elements_complaint' | string;
  title: string;
  subtitle: string;
  sections: PleadingTemplateSectionItem[];
  disclaimer: string;
}

export interface ChannelCitation {
  ref: string;
  summary: string;
}

export interface ChannelRouteResponse {
  dispute_type: string;
  dispute_label: string;
  jurisdiction_label: string;
  small_claim_threshold_yuan: number | null;
  escalation_ladder: EscalationStep[];
  entity_lookup_guide: string[];
  complaint_form_fields: ComplaintFormPlatform[];
  pleading_template: PleadingTemplatePayload;
  citations: ChannelCitation[];
}

export interface ObjectionCategory {
  id: string;
  label: string;
}

export type ObjectionTier = 'mild' | 'firm' | 'ultimatum';

export interface ObjectionScripts {
  mild: string;
  firm: string;
  ultimatum: string;
}

export interface ObjectionItem {
  id: string;
  category: string;
  category_label: string;
  objection_quote: string;
  legal_flaw: string;
  trap_warning: string;
  scripts: ObjectionScripts;
  citations: string[];
}

export interface ObjectionsResponse {
  categories: ObjectionCategory[];
  items: ObjectionItem[];
}

function isObject(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val);
}

function invalidResponseError(message = '渠道或话术数据格式异常，已停止展示。'): ApiError {
  return new ApiError({
    code: 'invalid_response',
    status: 500,
    message: 'Invalid channel/objections response',
    userMessage: message,
    retryable: true,
  });
}

export function validateChannelRouteResponse(val: unknown): ChannelRouteResponse {
  if (!isObject(val)) throw invalidResponseError();
  if (typeof val.dispute_type !== 'string' || typeof val.dispute_label !== 'string') {
    throw invalidResponseError();
  }
  if (!Array.isArray(val.escalation_ladder)) throw invalidResponseError();
  if (!Array.isArray(val.entity_lookup_guide)) throw invalidResponseError();
  if (!Array.isArray(val.complaint_form_fields)) throw invalidResponseError();
  if (!isObject(val.pleading_template) || !Array.isArray(val.pleading_template.sections)) {
    throw invalidResponseError();
  }

  const escalation_ladder: EscalationStep[] = val.escalation_ladder
    .filter(isObject)
    .map((item, idx) => ({
      step: typeof item.step === 'number' ? item.step : idx + 1,
      name: typeof item.name === 'string' ? item.name : '',
      channel: typeof item.channel === 'string' ? item.channel : '',
      hotline_or_portal: typeof item.hotline_or_portal === 'string' ? item.hotline_or_portal : '',
      when_to_use: typeof item.when_to_use === 'string' ? item.when_to_use : '',
      materials_needed: Array.isArray(item.materials_needed)
        ? item.materials_needed.filter((m): m is string => typeof m === 'string')
        : [],
      time_limit_hint: typeof item.time_limit_hint === 'string' ? item.time_limit_hint : '',
    }));

  const entity_lookup_guide = val.entity_lookup_guide.filter((s): s is string => typeof s === 'string');

  const complaint_form_fields: ComplaintFormPlatform[] = val.complaint_form_fields
    .filter(isObject)
    .map((plat) => ({
      platform: typeof plat.platform === 'string' ? plat.platform : '投诉举报表单',
      fields: Array.isArray(plat.fields)
        ? plat.fields.filter(isObject).map((f) => ({
            label: typeof f.label === 'string' ? f.label : '',
            value: typeof f.value === 'string' ? f.value : '',
            hint: typeof f.hint === 'string' ? f.hint : '',
          }))
        : [],
    }));

  const rawTpl = val.pleading_template;
  const rawSections: unknown[] = Array.isArray(rawTpl.sections) ? rawTpl.sections : [];
  const pleading_template: PleadingTemplatePayload = {
    doc_type: typeof rawTpl.doc_type === 'string' ? rawTpl.doc_type : 'civil_elements_complaint',
    title: typeof rawTpl.title === 'string' ? rawTpl.title : '要素式民事起诉状',
    subtitle: typeof rawTpl.subtitle === 'string' ? rawTpl.subtitle : '',
    sections: rawSections.filter(isObject).map((sec) => ({
      heading:
        typeof sec.heading === 'string'
          ? sec.heading
          : typeof sec.title === 'string'
            ? sec.title
            : '',
      title: typeof sec.title === 'string' ? sec.title : undefined,
      rows: Array.isArray(sec.rows)
        ? sec.rows.filter(isObject).map((r) => ({
            label: typeof r.label === 'string' ? r.label : '',
            value: typeof r.value === 'string' ? r.value : '',
            hint: typeof r.hint === 'string' ? r.hint : undefined,
          }))
        : [],
    })),
    disclaimer: typeof rawTpl.disclaimer === 'string' ? rawTpl.disclaimer : '',
  };

  const citations: ChannelCitation[] = Array.isArray(val.citations)
    ? val.citations.filter(isObject).map((c) => ({
        ref: typeof c.ref === 'string' ? c.ref : '',
        summary: typeof c.summary === 'string' ? c.summary : '',
      }))
    : [];

  return {
    dispute_type: val.dispute_type,
    dispute_label: val.dispute_label,
    jurisdiction_label: typeof val.jurisdiction_label === 'string' ? val.jurisdiction_label : '',
    small_claim_threshold_yuan:
      typeof val.small_claim_threshold_yuan === 'number' ? val.small_claim_threshold_yuan : null,
    escalation_ladder,
    entity_lookup_guide,
    complaint_form_fields,
    pleading_template,
    citations,
  };
}

export function validateObjectionsResponse(val: unknown): ObjectionsResponse {
  if (!isObject(val) || !Array.isArray(val.items)) {
    throw invalidResponseError('反制话术数据格式异常，已停止展示。');
  }

  const categories: ObjectionCategory[] = Array.isArray(val.categories)
    ? val.categories
        .filter(isObject)
        .filter((c) => typeof c.id === 'string' && typeof c.label === 'string')
        .map((c) => ({ id: c.id as string, label: c.label as string }))
    : [{ id: 'all', label: '全部场景' }];

  const items: ObjectionItem[] = val.items
    .filter(isObject)
    .map((item) => {
      const scripts = isObject(item.scripts) ? item.scripts : {};
      return {
        id: typeof item.id === 'string' ? item.id : '',
        category: typeof item.category === 'string' ? item.category : 'general',
        category_label: typeof item.category_label === 'string' ? item.category_label : '',
        objection_quote: typeof item.objection_quote === 'string' ? item.objection_quote : '',
        legal_flaw: typeof item.legal_flaw === 'string' ? item.legal_flaw : '',
        trap_warning: typeof item.trap_warning === 'string' ? item.trap_warning : '',
        scripts: {
          mild: typeof scripts.mild === 'string' ? scripts.mild : '',
          firm: typeof scripts.firm === 'string' ? scripts.firm : '',
          ultimatum: typeof scripts.ultimatum === 'string' ? scripts.ultimatum : '',
        },
        citations: Array.isArray(item.citations)
          ? item.citations.filter((c): c is string => typeof c === 'string')
          : [],
      };
    })
    .filter((item) => Boolean(item.id && item.objection_quote));

  return { categories, items };
}

export async function routeOfficialChannels(
  payload: ChannelRouteRequest,
  signal?: AbortSignal
): Promise<ChannelRouteResponse> {
  const response = await safeFetch('/api/tools/channels/route', {
    method: 'POST',
    body: JSON.stringify({
      dispute_type: payload.dispute_type,
      amount_yuan: payload.amount_yuan ?? null,
      jurisdiction: payload.jurisdiction || null,
      claimant_name: (payload.claimant_name || '').trim(),
      respondent_name: (payload.respondent_name || '').trim(),
      facts_summary: (payload.facts_summary || '').trim(),
      claims_summary: (payload.claims_summary || '').trim(),
    }),
    signal,
  });
  if (!response.ok) {
    throw await responseError(response);
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw invalidResponseError();
  }
  return validateChannelRouteResponse(data);
}

export async function fetchObjections(
  options: { category?: string; q?: string } = {},
  signal?: AbortSignal
): Promise<ObjectionsResponse> {
  const params = new URLSearchParams();
  if (options.category && options.category !== 'all') {
    params.set('category', options.category);
  }
  if (options.q && options.q.trim()) {
    params.set('q', options.q.trim());
  }
  const qs = params.toString();
  const url = qs ? `/api/tools/objections?${qs}` : '/api/tools/objections';
  const response = await safeFetch(url, { method: 'GET', signal });
  if (!response.ok) {
    throw await responseError(response);
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw invalidResponseError();
  }
  return validateObjectionsResponse(data);
}

export function formatPlatformFieldsAsText(platform: ComplaintFormPlatform): string {
  const lines = [`【${platform.platform} 填报参考清单】`];
  for (const field of platform.fields) {
    lines.push(`${field.label}：${field.value || '【待填写】'}`);
    if (field.hint) {
      lines.push(`  填写提示：${field.hint}`);
    }
  }
  return lines.join('\n');
}
