import { safeFetch, ApiError, responseError } from './http.js';
import { readAiToolCaseSnapshot, type AiToolCaseSnapshot } from './tool-case';
import { validateQuota } from './tools.js';

export function countParagraphs(text: string): number {
  if (!text) return 0;
  return text.split(/\r?\n+/).map((p) => p.trim()).filter(Boolean).length;
}
import type { CustomProviderRequest, PlatformProviderId, Quota } from './types';

export type PracticalSkillId =
  | 'timeline'
  | 'issues'
  | 'evidence-gaps'
  | 'reply-analysis'
  | 'negotiation';

export const PRACTICAL_SKILL_IDS: PracticalSkillId[] = [
  'timeline',
  'issues',
  'evidence-gaps',
  'reply-analysis',
  'negotiation',
];

export const PRACTICAL_SKILL_NAMES: Record<PracticalSkillId, string> = {
  timeline: '事件时间线',
  issues: '争议焦点提炼',
  'evidence-gaps': '证据缺口检查',
  'reply-analysis': '对方答复分析',
  negotiation: '协商沟通准备',
};

export type TimelineCertainty = '材料记载' | '单方陈述' | '待核对';

export interface PracticalSkillReference {
  source_id: string;
  name: string;
  paragraph: number;
  quote: string;
}

export interface TimelineItem {
  date_text: string;
  event: string;
  certainty: TimelineCertainty;
  references: PracticalSkillReference[];
}

export interface IssueItem {
  question: string;
  recorded_positions: string[];
  to_verify: string;
  suggestion: string;
  references: PracticalSkillReference[];
}

export interface EvidenceGapItem {
  claim: string;
  known_clues: string;
  needed_materials: string[];
  purpose: string;
  collection_tip: string;
  references: PracticalSkillReference[];
}

export interface ReplyAnalysisItem {
  statement: string;
  interpretation: string;
  check_question: string;
  response_direction: string;
  references: PracticalSkillReference[];
}

export interface NegotiationItem {
  topic: string;
  recorded_facts: string;
  to_confirm: string[];
  message_draft: string;
  next_step: string;
  references: PracticalSkillReference[];
}

export type PracticalSkillItem =
  | TimelineItem
  | IssueItem
  | EvidenceGapItem
  | ReplyAnalysisItem
  | NegotiationItem;

export interface PracticalSkillUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number | null;
}

export interface PracticalSkillResponse<T = PracticalSkillItem> extends AiToolCaseSnapshot {
  analysis_mode: 'ai';
  skill_id: PracticalSkillId;
  source_count: number;
  summary: string;
  items: T[];
  next_steps: string[];
  notice: string;
  provider_id: string;
  model: string;
  usage: PracticalSkillUsage;
  quota: Quota | null;
}

export interface PracticalSkillSourceInput {
  name: string;
  text: string;
}

export interface PracticalSkillRequest {
  session_id?: string;
  skill_id: PracticalSkillId;
  sources?: PracticalSkillSourceInput[];
  attachment_ids?: string[];
  focus?: string | null;
  opponent_source_index?: number | null;
  opponent_attachment_id?: string | null;
  provider_id?: PlatformProviderId | string | null;
  custom_provider?: CustomProviderRequest | null;
}

export function validatePracticalSkillRequest(
  payload: PracticalSkillRequest
): Record<string, unknown> {
  if (!payload || typeof payload !== 'object') {
    throw new ApiError({
      code: 'invalid_request',
      message: 'Request payload must be an object',
      userMessage: '请求数据格式异常。',
    });
  }

  if (!PRACTICAL_SKILL_IDS.includes(payload.skill_id)) {
    throw new ApiError({
      code: 'invalid_request',
      message: `Invalid skill_id: ${payload.skill_id}`,
      userMessage: '未知的实务技能类型。',
    });
  }

  const hasSources = Array.isArray(payload.sources) && payload.sources.length > 0;
  const hasAttachments =
    Array.isArray(payload.attachment_ids) && payload.attachment_ids.length > 0;

  if (hasSources && hasAttachments) {
    throw new ApiError({
      code: 'invalid_request',
      message: '请选择1–3份文本或已确认附件，两种来源不能混用。',
      userMessage: '请选择1–3份文本或已确认附件，两种来源不能混用。',
    });
  }

  if (!hasSources && !hasAttachments) {
    throw new ApiError({
      code: 'invalid_request',
      message: '请选择1–3份文本或已确认附件，两种来源不能混用。',
      userMessage: '请选择1–3份文本或已确认附件，两种来源不能混用。',
    });
  }

  const hasProviderId = Boolean(payload.provider_id);
  const hasCustomProvider = Boolean(payload.custom_provider);

  if (hasProviderId && hasCustomProvider) {
    throw new ApiError({
      code: 'invalid_request',
      message: '平台模型与自有API只能选择一种。',
      userMessage: '平台模型与自有API只能选择一种。',
    });
  }

  if (payload.provider_id === 'fake') {
    throw new ApiError({
      code: 'offline_model_not_supported',
      message:
        '当前模型不支持AI实务技能，请选择在线模型（如通义千问、DeepSeek或自有API）。',
      userMessage:
        '当前模型不支持AI实务技能，请选择在线模型（如通义千问、DeepSeek或自有API）。',
    });
  }

  const out: Record<string, unknown> = {
    skill_id: payload.skill_id,
  };

  if (hasSources) {
    const sources = payload.sources!;
    if (sources.length < 1 || sources.length > 3) {
      throw new ApiError({
        code: 'invalid_request',
        message: '请选择1–3份文本或已确认附件。',
        userMessage: '请选择1–3份文本或已确认附件。',
      });
    }

    let totalChars = 0;
    let totalParas = 0;
    const validatedSources: PracticalSkillSourceInput[] = [];

    for (let i = 0; i < sources.length; i++) {
      const s = sources[i];
      if (!s || typeof s !== 'object') {
        throw new ApiError({
          code: 'invalid_request',
          message: `第 ${i + 1} 份材料内容格式异常。`,
          userMessage: `第 ${i + 1} 份材料内容格式异常。`,
        });
      }

      const name = typeof s.name === 'string' ? s.name.trim() : '';
      if (!name) {
        throw new ApiError({
          code: 'invalid_request',
          message: `请为第 ${i + 1} 份材料填写名称。`,
          userMessage: `请为第 ${i + 1} 份材料填写名称。`,
        });
      }
      if (name.length > 120) {
        throw new ApiError({
          code: 'invalid_request',
          message: `材料名称最多120字（第 ${i + 1} 份材料超出）。`,
          userMessage: `材料名称最多120字（第 ${i + 1} 份材料超出）。`,
        });
      }

      const text = typeof s.text === 'string' ? s.text.trim() : '';
      if (!text) {
        throw new ApiError({
          code: 'invalid_request',
          message: `第 ${i + 1} 份材料正文不能为空。`,
          userMessage: `第 ${i + 1} 份材料正文不能为空。`,
        });
      }

      totalChars += text.length;
      totalParas += countParagraphs(text);

      validatedSources.push({ name, text });
    }

    if (totalChars > 12000) {
      throw new ApiError({
        code: 'invalid_request',
        message: `待分析材料合计字数不能超过12000字（当前共 ${totalChars} 字）。`,
        userMessage: `待分析材料合计字数不能超过12000字（当前共 ${totalChars} 字）。`,
      });
    }

    if (totalParas > 500) {
      throw new ApiError({
        code: 'invalid_request',
        message: `待分析材料合计非空段落不能超过500段（当前共 ${totalParas} 段）。`,
        userMessage: `待分析材料合计非空段落不能超过500段（当前共 ${totalParas} 段）。`,
      });
    }

    out.sources = validatedSources;
  }

  if (hasAttachments) {
    const ids = payload.attachment_ids!;
    if (ids.length < 1 || ids.length > 3) {
      throw new ApiError({
        code: 'invalid_request',
        message: '请选择1–3份文本或已确认附件。',
        userMessage: '请选择1–3份文本或已确认附件。',
      });
    }

    const uuidRegex =
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    for (const id of ids) {
      if (typeof id !== 'string' || !uuidRegex.test(id)) {
        throw new ApiError({
          code: 'invalid_request',
          message: '选中的附件标识格式无效。',
          userMessage: '选中的附件标识格式无效。',
        });
      }
    }

    if (new Set(ids).size !== ids.length) {
      throw new ApiError({
        code: 'invalid_request',
        message: '不能重复选择附件。',
        userMessage: '不能重复选择附件。',
      });
    }

    out.attachment_ids = ids;
  }

  if (typeof payload.focus === 'string' && payload.focus.trim()) {
    const focus = payload.focus.trim();
    if (focus.length > 500) {
      throw new ApiError({
        code: 'invalid_request',
        message: '关注点最多500字。',
        userMessage: '关注点最多500字。',
      });
    }
    out.focus = focus;
  }

  // Opponent source validation
  if (payload.skill_id === 'reply-analysis') {
    if (hasSources) {
      if (
        payload.opponent_source_index === undefined ||
        payload.opponent_source_index === null ||
        typeof payload.opponent_source_index !== 'number' ||
        !Number.isSafeInteger(payload.opponent_source_index) ||
        payload.opponent_source_index < 1 ||
        payload.opponent_source_index > payload.sources!.length ||
        payload.opponent_attachment_id !== undefined && payload.opponent_attachment_id !== null
      ) {
        throw new ApiError({
          code: 'invalid_request',
          message: '请指定哪份文字是对方回复。',
          userMessage: '请指定哪份文字是对方回复。',
        });
      }
      out.opponent_source_index = payload.opponent_source_index;
    } else {
      if (
        !payload.opponent_attachment_id ||
        typeof payload.opponent_attachment_id !== 'string' ||
        !payload.attachment_ids!.includes(payload.opponent_attachment_id) ||
        payload.opponent_source_index !== undefined && payload.opponent_source_index !== null
      ) {
        throw new ApiError({
          code: 'invalid_request',
          message: '请在所选附件中指定对方回复。',
          userMessage: '请在所选附件中指定对方回复。',
        });
      }
      out.opponent_attachment_id = payload.opponent_attachment_id;
    }
  } else {
    if (
      payload.opponent_source_index !== undefined &&
      payload.opponent_source_index !== null ||
      payload.opponent_attachment_id !== undefined &&
      payload.opponent_attachment_id !== null
    ) {
      throw new ApiError({
        code: 'invalid_request',
        message: '当前技能无需指定对方回复。',
        userMessage: '当前技能无需指定对方回复。',
      });
    }
  }

  if (hasCustomProvider) {
    out.custom_provider = payload.custom_provider;
  } else if (payload.provider_id) {
    out.provider_id = payload.provider_id;
  }

  if (payload.session_id) out.session_id = payload.session_id;
  return out;
}

function validateReferences(
  rawRefs: unknown,
  itemIndex: number,
  expectedOpponentSourceId?: string,
  maxReferences = 4
): PracticalSkillReference[] {
  if (!Array.isArray(rawRefs) || rawRefs.length < 1 || rawRefs.length > maxReferences) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Item at index ${itemIndex} references must be an array of 1..${maxReferences} items`,
      userMessage: `条目缺少定位引用或引用数超出范围（1–${maxReferences}项）。`,
    });
  }

  const references: PracticalSkillReference[] = [];
  const seenRefs = new Set<string>();

  for (let j = 0; j < rawRefs.length; j++) {
    const ref = rawRefs[j];
    if (!ref || typeof ref !== 'object') {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Item ${itemIndex} reference ${j} is invalid`,
        userMessage: '条目引文数据格式损坏。',
      });
    }
    const r = ref as Record<string, unknown>;

    if (typeof r.source_id !== 'string' || !r.source_id.trim()) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Item ${itemIndex} reference ${j} missing source_id`,
        userMessage: '条目引文缺少材料标识。',
      });
    }
    const source_id = r.source_id.trim();

    if (typeof r.name !== 'string' || !r.name.trim()) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Item ${itemIndex} reference ${j} missing name`,
        userMessage: '条目引文缺少材料名称。',
      });
    }
    const name = r.name.trim();

    if (
      typeof r.paragraph !== 'number' ||
      !Number.isSafeInteger(r.paragraph) ||
      r.paragraph < 1
    ) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Item ${itemIndex} reference ${j} invalid paragraph: ${r.paragraph}`,
        userMessage: '条目引文段落号无效。',
      });
    }
    const paragraph = r.paragraph;

    if (typeof r.quote !== 'string' || !r.quote.trim()) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Item ${itemIndex} reference ${j} missing quote string`,
        userMessage: '条目引文原文内容为空。',
      });
    }
    const quote = r.quote.trim();

    const refKey = `${source_id}#${paragraph}`;
    if (seenRefs.has(refKey)) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Item ${itemIndex} contains duplicate reference ${refKey}`,
        userMessage: '条目包含重复段落引用。',
      });
    }
    seenRefs.add(refKey);

    references.push({
      source_id,
      name,
      paragraph,
      quote,
    });
  }

  if (
    expectedOpponentSourceId &&
    !references.some((r) => r.source_id === expectedOpponentSourceId)
  ) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Item ${itemIndex} must reference the designated opponent reply (${expectedOpponentSourceId})`,
      userMessage: '对方答复分析条目必须引用指定的对方回复材料。',
    });
  }

  return references;
}

export function validatePracticalSkillResponse<T = PracticalSkillItem>(
  data: unknown,
  options?: {
    expectedSkillId?: PracticalSkillId;
    expectedOpponentSourceId?: string;
  }
): PracticalSkillResponse<T> {
  if (!data || typeof data !== 'object') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Practical skill response must be an object',
      userMessage: '实务技能服务返回异常，未生成分析报告。',
    });
  }

  const raw = data as Record<string, unknown>;

  if (raw.analysis_mode !== 'ai') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Expected analysis_mode "ai"',
      userMessage: '实务技能服务返回模式异常。',
    });
  }

  const skill_id = raw.skill_id as PracticalSkillId;
  if (!PRACTICAL_SKILL_IDS.includes(skill_id)) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Unknown skill_id: ${raw.skill_id}`,
      userMessage: '实务技能服务返回了未知的任务类型。',
    });
  }

  if (options?.expectedSkillId && skill_id !== options.expectedSkillId) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Task mismatch: expected ${options.expectedSkillId}, got ${skill_id}`,
      userMessage: '实务技能服务返回的任务类型与请求不符。',
    });
  }

  if (
    typeof raw.source_count !== 'number' ||
    !Number.isSafeInteger(raw.source_count) ||
    raw.source_count < 1 ||
    raw.source_count > 3
  ) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Invalid source_count: ${raw.source_count}`,
      userMessage: '实务技能服务返回的材料计数异常。',
    });
  }
  const source_count = raw.source_count;

  if (typeof raw.summary !== 'string' || !raw.summary.trim()) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Summary must be a non-empty string',
      userMessage: '技能分析报告未包含有效的综合概述。',
    });
  }
  const summary = raw.summary.trim();
  if (summary.length > 1000) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Summary exceeds 1000 characters limit',
      userMessage: '技能分析报告综合概述超出字数限制。',
    });
  }

  if (!Array.isArray(raw.items)) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'items must be an array',
      userMessage: '技能分析结果条目格式异常。',
    });
  }

  // Validate items according to skill_id
  const items: PracticalSkillItem[] = [];

  if (skill_id === 'timeline') {
    if (raw.items.length > 12) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'timeline items exceed 12 items limit',
        userMessage: '事件时间线条目超出上限（最多12条）。',
      });
    }

    const validCertainty: TimelineCertainty[] = ['材料记载', '单方陈述', '待核对'];

    for (let i = 0; i < raw.items.length; i++) {
      const it = raw.items[i];
      if (!it || typeof it !== 'object') {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Invalid timeline item at ${i}`,
          userMessage: '时间线条目数据格式损坏。',
        });
      }
      const rawItem = it as Record<string, unknown>;

      if (typeof rawItem.date_text !== 'string' || !rawItem.date_text.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Timeline item ${i} missing date_text`,
          userMessage: '时间线条目缺少时间记载。',
        });
      }
      const date_text = rawItem.date_text.trim();
      if (date_text.length > 100) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Timeline item ${i} date_text exceeds 100 characters`,
          userMessage: '时间线条目时间记载超出字数限制。',
        });
      }

      if (typeof rawItem.event !== 'string' || !rawItem.event.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Timeline item ${i} missing event`,
          userMessage: '时间线条目缺少事件经过。',
        });
      }
      const event = rawItem.event.trim();
      if (event.length > 600) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Timeline item ${i} event exceeds 600 characters`,
          userMessage: '时间线条目事件描述超出字数限制。',
        });
      }

      const certainty = rawItem.certainty as TimelineCertainty;
      if (!validCertainty.includes(certainty)) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Timeline item ${i} invalid certainty: ${certainty}`,
          userMessage: '时间线条目确定性分类无效。',
        });
      }

      const references = validateReferences(rawItem.references, i);
      items.push({
        date_text,
        event,
        certainty,
        references,
      });
    }
  } else if (skill_id === 'issues') {
    if (raw.items.length > 8) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'issues items exceed 8 items limit',
        userMessage: '争议焦点条目超出上限（最多8条）。',
      });
    }

    for (let i = 0; i < raw.items.length; i++) {
      const it = raw.items[i];
      if (!it || typeof it !== 'object') {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Invalid issue item at ${i}`,
          userMessage: '争议焦点条目数据格式损坏。',
        });
      }
      const rawItem = it as Record<string, unknown>;

      if (typeof rawItem.question !== 'string' || !rawItem.question.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} missing question`,
          userMessage: '争议焦点条目缺少焦点问题。',
        });
      }
      const question = rawItem.question.trim();
      if (question.length > 300) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} question exceeds 300 characters`,
          userMessage: '争议焦点问题超出字数限制。',
        });
      }

      if (
        !Array.isArray(rawItem.recorded_positions) ||
        rawItem.recorded_positions.length < 1 ||
        rawItem.recorded_positions.length > 3
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} recorded_positions must be 1..3 items`,
          userMessage: '争议焦点材料记载立场需为1–3条。',
        });
      }
      const recorded_positions: string[] = [];
      for (const pos of rawItem.recorded_positions) {
        if (typeof pos !== 'string' || !pos.trim() || pos.trim().length > 500) {
          throw new ApiError({
            code: 'provider_invalid_output',
            message: `Issue item ${i} position invalid or exceeds 500 characters`,
            userMessage: '争议焦点记载立场内容无效或超出字数限制。',
          });
        }
        recorded_positions.push(pos.trim());
      }

      if (typeof rawItem.to_verify !== 'string' || !rawItem.to_verify.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} missing to_verify`,
          userMessage: '争议焦点缺少待核实事实说明。',
        });
      }
      const to_verify = rawItem.to_verify.trim();
      if (to_verify.length > 500) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} to_verify exceeds 500 characters`,
          userMessage: '待核实事实说明超出字数限制。',
        });
      }

      if (typeof rawItem.suggestion !== 'string' || !rawItem.suggestion.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} missing suggestion`,
          userMessage: '争议焦点缺少核对与应对建议。',
        });
      }
      const suggestion = rawItem.suggestion.trim();
      if (suggestion.length > 600) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue item ${i} suggestion exceeds 600 characters`,
          userMessage: '争议焦点应对建议超出字数限制。',
        });
      }

      const references = validateReferences(rawItem.references, i);
      items.push({
        question,
        recorded_positions,
        to_verify,
        suggestion,
        references,
      });
    }
  } else if (skill_id === 'evidence-gaps') {
    if (raw.items.length > 8) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'evidence-gaps items exceed 8 items limit',
        userMessage: '证据缺口条目超出上限（最多8条）。',
      });
    }

    for (let i = 0; i < raw.items.length; i++) {
      const it = raw.items[i];
      if (!it || typeof it !== 'object') {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Invalid evidence gap item at ${i}`,
          userMessage: '证据缺口条目数据格式损坏。',
        });
      }
      const rawItem = it as Record<string, unknown>;

      if (typeof rawItem.claim !== 'string' || !rawItem.claim.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} missing claim`,
          userMessage: '证据缺口条目缺少维权主张。',
        });
      }
      const claim = rawItem.claim.trim();
      if (claim.length > 300) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} claim exceeds 300 characters`,
          userMessage: '维权主张描述超出字数限制。',
        });
      }

      if (typeof rawItem.known_clues !== 'string' || !rawItem.known_clues.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} missing known_clues`,
          userMessage: '证据缺口条目缺少已有线索。',
        });
      }
      const known_clues = rawItem.known_clues.trim();
      if (known_clues.length > 500) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} known_clues exceeds 500 characters`,
          userMessage: '已有线索描述超出字数限制。',
        });
      }

      if (
        !Array.isArray(rawItem.needed_materials) ||
        rawItem.needed_materials.length < 1 ||
        rawItem.needed_materials.length > 4
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} needed_materials must be 1..4 items`,
          userMessage: '缺少材料清单需为1–4项。',
        });
      }
      const needed_materials: string[] = [];
      for (const m of rawItem.needed_materials) {
        if (typeof m !== 'string' || !m.trim() || m.trim().length > 500) {
          throw new ApiError({
            code: 'provider_invalid_output',
            message: `Evidence gap item ${i} needed_materials item invalid or exceeds 500 characters`,
            userMessage: '缺少材料项内容无效或超出字数限制。',
          });
        }
        needed_materials.push(m.trim());
      }

      if (typeof rawItem.purpose !== 'string' || !rawItem.purpose.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} missing purpose`,
          userMessage: '证据缺口缺少拟证明目的。',
        });
      }
      const purpose = rawItem.purpose.trim();
      if (purpose.length > 500) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} purpose exceeds 500 characters`,
          userMessage: '拟证明目的超出字数限制。',
        });
      }

      if (
        typeof rawItem.collection_tip !== 'string' ||
        !rawItem.collection_tip.trim()
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} missing collection_tip`,
          userMessage: '证据缺口缺少获取建议。',
        });
      }
      const collection_tip = rawItem.collection_tip.trim();
      if (collection_tip.length > 600) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Evidence gap item ${i} collection_tip exceeds 600 characters`,
          userMessage: '获取建议描述超出字数限制。',
        });
      }

      const references = validateReferences(rawItem.references, i);
      items.push({
        claim,
        known_clues,
        needed_materials,
        purpose,
        collection_tip,
        references,
      });
    }
  } else if (skill_id === 'reply-analysis') {
    if (raw.items.length > 8) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'reply-analysis items exceed 8 items limit',
        userMessage: '对方答复分析条目超出上限（最多8条）。',
      });
    }

    for (let i = 0; i < raw.items.length; i++) {
      const it = raw.items[i];
      if (!it || typeof it !== 'object') {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Invalid reply analysis item at ${i}`,
          userMessage: '对方答复分析条目数据格式损坏。',
        });
      }
      const rawItem = it as Record<string, unknown>;

      if (typeof rawItem.statement !== 'string' || !rawItem.statement.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} missing statement`,
          userMessage: '答复分析条目缺少对方陈述。',
        });
      }
      const statement = rawItem.statement.trim();
      if (statement.length > 500) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} statement exceeds 500 characters`,
          userMessage: '对方陈述超出字数限制。',
        });
      }

      if (
        typeof rawItem.interpretation !== 'string' ||
        !rawItem.interpretation.trim()
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} missing interpretation`,
          userMessage: '答复分析条目缺少主张解读。',
        });
      }
      const interpretation = rawItem.interpretation.trim();
      if (interpretation.length > 500) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} interpretation exceeds 500 characters`,
          userMessage: '主张解读超出字数限制。',
        });
      }

      if (
        typeof rawItem.check_question !== 'string' ||
        !rawItem.check_question.trim()
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} missing check_question`,
          userMessage: '答复分析条目缺少待核对疑点。',
        });
      }
      const check_question = rawItem.check_question.trim();
      if (check_question.length > 300) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} check_question exceeds 300 characters`,
          userMessage: '待核对疑点超出字数限制。',
        });
      }

      if (
        typeof rawItem.response_direction !== 'string' ||
        !rawItem.response_direction.trim()
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} missing response_direction`,
          userMessage: '答复分析条目缺少回应方向建议。',
        });
      }
      const response_direction = rawItem.response_direction.trim();
      if (response_direction.length > 600) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Reply analysis item ${i} response_direction exceeds 600 characters`,
          userMessage: '回应方向建议超出字数限制。',
        });
      }

      const references = validateReferences(
        rawItem.references,
        i,
        options?.expectedOpponentSourceId,
        12
      );
      items.push({
        statement,
        interpretation,
        check_question,
        response_direction,
        references,
      });
    }
  } else if (skill_id === 'negotiation') {
    if (raw.items.length > 6) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'negotiation items exceed 6 items limit',
        userMessage: '协商沟通准备条目超出上限（最多6条）。',
      });
    }

    for (let i = 0; i < raw.items.length; i++) {
      const it = raw.items[i];
      if (!it || typeof it !== 'object') {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Invalid negotiation item at ${i}`,
          userMessage: '协商沟通准备条目数据格式损坏。',
        });
      }
      const rawItem = it as Record<string, unknown>;

      if (typeof rawItem.topic !== 'string' || !rawItem.topic.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} missing topic`,
          userMessage: '协商沟通准备条目缺少沟通议题。',
        });
      }
      const topic = rawItem.topic.trim();
      if (topic.length > 300) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} topic exceeds 300 characters`,
          userMessage: '协商沟通准备议题超出字数限制。',
        });
      }

      if (
        typeof rawItem.recorded_facts !== 'string' ||
        !rawItem.recorded_facts.trim()
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} missing recorded_facts`,
          userMessage: '协商沟通准备条目缺少材料记载情况。',
        });
      }
      const recorded_facts = rawItem.recorded_facts.trim();
      if (recorded_facts.length > 600) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} recorded_facts exceeds 600 characters`,
          userMessage: '协商沟通准备材料记载超出字数限制。',
        });
      }

      if (
        !Array.isArray(rawItem.to_confirm) ||
        rawItem.to_confirm.length < 1 ||
        rawItem.to_confirm.length > 4
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} to_confirm must be 1..4 items`,
          userMessage: '待确认问题需为1–4项。',
        });
      }
      const to_confirm: string[] = [];
      for (const q of rawItem.to_confirm) {
        if (typeof q !== 'string' || !q.trim() || q.trim().length > 500) {
          throw new ApiError({
            code: 'provider_invalid_output',
            message: `Negotiation item ${i} to_confirm item invalid or exceeds 500 characters`,
            userMessage: '待确认问题项内容无效或超出字数限制。',
          });
        }
        to_confirm.push(q.trim());
      }

      if (
        typeof rawItem.message_draft !== 'string' ||
        !rawItem.message_draft.trim()
      ) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} missing message_draft`,
          userMessage: '协商沟通准备条目缺少沟通消息草稿。',
        });
      }
      const message_draft = rawItem.message_draft.trim();
      if (message_draft.length > 1200) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} message_draft exceeds 1200 characters`,
          userMessage: '协商沟通消息草稿超出1200字限制。',
        });
      }

      if (typeof rawItem.next_step !== 'string' || !rawItem.next_step.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} missing next_step`,
          userMessage: '协商沟通准备条目缺少后续动作。',
        });
      }
      const next_step = rawItem.next_step.trim();
      if (next_step.length > 600) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Negotiation item ${i} next_step exceeds 600 characters`,
          userMessage: '协商沟通准备后续动作超出字数限制。',
        });
      }

      const references = validateReferences(rawItem.references, i, undefined, 12);
      items.push({
        topic,
        recorded_facts,
        to_confirm,
        message_draft,
        next_step,
        references,
      });
    }
  }

  if (!Array.isArray(raw.next_steps) || raw.next_steps.length > 6) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Expected next_steps to be an array with at most 6 items',
      userMessage: '后续步骤列表格式异常或超出上限（最多6项）。',
    });
  }
  const next_steps: string[] = [];
  for (const step of raw.next_steps) {
    if (typeof step !== 'string' || !step.trim()) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'Invalid next_step item',
        userMessage: '后续步骤内容异常。',
      });
    }
    const trimmed = step.trim();
    if (trimmed.length > 500) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'next_step item exceeds 500 characters',
        userMessage: '后续步骤内容超出字数限制。',
      });
    }
    next_steps.push(trimmed);
  }

  const notice = typeof raw.notice === 'string' ? raw.notice.trim() : '';

  if (typeof raw.provider_id !== 'string' || !raw.provider_id.trim()) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'provider_id missing in response',
      userMessage: '技能分析结果模型服务标识缺失。',
    });
  }
  const provider_id = raw.provider_id.trim();

  if (typeof raw.model !== 'string' || !raw.model.trim()) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'model missing in response',
      userMessage: '技能分析结果具体模型名称缺失。',
    });
  }
  const model = raw.model.trim();

  // Validate usage
  if (!raw.usage || typeof raw.usage !== 'object') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'usage object missing in response',
      userMessage: '技能分析结果用量信息缺失。',
    });
  }
  const u = raw.usage as Record<string, unknown>;

  if (
    typeof u.input_tokens !== 'number' ||
    !Number.isSafeInteger(u.input_tokens) ||
    u.input_tokens < 0 ||
    typeof u.output_tokens !== 'number' ||
    !Number.isSafeInteger(u.output_tokens) ||
    u.output_tokens < 0 ||
    typeof u.total_tokens !== 'number' ||
    !Number.isSafeInteger(u.total_tokens) ||
    u.total_tokens < 0
  ) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Invalid token usage values in response',
      userMessage: '技能分析结果 Token 统计异常。',
    });
  }

  const usage: PracticalSkillUsage = {
    input_tokens: u.input_tokens,
    output_tokens: u.output_tokens,
    total_tokens: u.total_tokens,
    estimated_cost_usd:
      typeof u.estimated_cost_usd === 'number' && u.estimated_cost_usd >= 0
        ? u.estimated_cost_usd
        : null,
  };

  const quota = raw.quota ? validateQuota(raw.quota) : null;

  return {
    ...readAiToolCaseSnapshot(raw),
    analysis_mode: 'ai',
    skill_id,
    source_count,
    summary,
    items: items as unknown as T[],
    next_steps,
    notice,
    provider_id,
    model,
    usage,
    quota,
  };
}

export async function analyzePracticalSkill(
  payload: PracticalSkillRequest,
  signal?: AbortSignal,
  expectedOpponentSourceId?: string
): Promise<PracticalSkillResponse> {
  const validatedPayload = validatePracticalSkillRequest(payload);

  const res = await safeFetch('/api/skills/analyze', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(validatedPayload),
    signal,
  });

  if (!res.ok) {
    throw await responseError(res);
  }

  const data = await res.json();
  return validatePracticalSkillResponse(data, {
    expectedSkillId: payload.skill_id,
    expectedOpponentSourceId,
  });
}

export function formatSkillAsText(
  response: PracticalSkillResponse,
  editedDrafts?: Record<number, string>
): string {
  const title = PRACTICAL_SKILL_NAMES[response.skill_id] || '实务技能报告';
  const lines: string[] = [];

  lines.push(`【${title}分析报告】`);
  lines.push('───────────────────────────────────────');
  lines.push(`材料份数：${response.source_count} 份`);
  lines.push(`分析模型：${response.model} (${response.provider_id})`);
  lines.push('');
  lines.push('【综合概述】');
  lines.push(response.summary);
  lines.push('');

  lines.push(`【详细条目（共 ${response.items.length} 项）】`);
  if (response.items.length === 0) {
    lines.push('（所选材料中未提炼出特定事项条目，请参考综合概述与后续建议。）');
    lines.push('');
  } else {
    response.items.forEach((item, idx) => {
      lines.push(`条目 ${idx + 1}：`);
      if (response.skill_id === 'timeline') {
        const t = item as unknown as TimelineItem;
        lines.push(`  时间记载：${t.date_text} [${t.certainty}]`);
        lines.push(`  事件经过：${t.event}`);
      } else if (response.skill_id === 'issues') {
        const iss = item as unknown as IssueItem;
        lines.push(`  焦点问题：${iss.question}`);
        lines.push('  材料立场：');
        iss.recorded_positions.forEach((p) => lines.push(`    * ${p}`));
        lines.push(`  待核实事实：${iss.to_verify}`);
        lines.push(`  核对建议：${iss.suggestion}`);
      } else if (response.skill_id === 'evidence-gaps') {
        const g = item as unknown as EvidenceGapItem;
        lines.push(`  维权主张：${g.claim}`);
        lines.push(`  已有线索：${g.known_clues}`);
        lines.push('  缺少材料：');
        g.needed_materials.forEach((m) => lines.push(`    * ${m}`));
        lines.push(`  拟证明目的：${g.purpose}`);
        lines.push(`  获取建议：${g.collection_tip}`);
      } else if (response.skill_id === 'reply-analysis') {
        const r = item as unknown as ReplyAnalysisItem;
        lines.push(`  对方观点：${r.statement}`);
        lines.push(`  主张解读：${r.interpretation}`);
        lines.push(`  核对疑点：${r.check_question}`);
        lines.push(`  回应方向：${r.response_direction}`);
      } else if (response.skill_id === 'negotiation') {
        const n = item as unknown as NegotiationItem;
        const draft =
          editedDrafts && typeof editedDrafts[idx] === 'string'
            ? editedDrafts[idx]
            : n.message_draft;
        const isEdited =
          editedDrafts &&
          typeof editedDrafts[idx] === 'string' &&
          editedDrafts[idx] !== n.message_draft;

        lines.push(`  沟通议题：${n.topic}`);
        lines.push(`  材料记载：${n.recorded_facts}`);
        lines.push('  待确认问题：');
        n.to_confirm.forEach((q) => lines.push(`    * ${q}`));
        lines.push(
          `  可编辑沟通消息${isEdited ? '（已人工修改，未由AI重新核验）' : ''}：`
        );
        lines.push(`    ${draft}`);
        lines.push(`  后续动作：${n.next_step}`);
      }

      const refs = (item as any).references as PracticalSkillReference[];
      if (Array.isArray(refs) && refs.length > 0) {
        lines.push('  原文依据：');
        refs.forEach((ref) => {
          lines.push(`    - [${ref.name}] 第${ref.paragraph}段: "${ref.quote}"`);
        });
      }
      lines.push('');
    });
  }

  if (response.next_steps && response.next_steps.length > 0) {
    lines.push('【后续建议步骤】');
    response.next_steps.forEach((step, idx) => {
      lines.push(`${idx + 1}. ${step}`);
    });
    lines.push('');
  }

  if (response.notice) {
    lines.push('【声明提示】');
    lines.push(response.notice);
    lines.push('');
  }

  lines.push('───────────────────────────────────────');
  lines.push(
    `用量统计：输入 ${response.usage.input_tokens} / 输出 ${response.usage.output_tokens} / 总计 ${response.usage.total_tokens} tokens`
  );

  return lines.join('\n');
}
