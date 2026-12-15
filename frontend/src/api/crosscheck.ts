import { safeFetch, ApiError, responseError } from './http.js';
import { readAiToolCaseSnapshot, type AiToolCaseSnapshot } from './tool-case';
import { validateQuota } from './tools';
import type { CustomProviderRequest, PlatformProviderId, Quota } from './types';

export type CrosscheckIssueKind = 'conflict' | 'gap' | 'support';

export const ISSUE_KIND_LABELS: Record<CrosscheckIssueKind, string> = {
  conflict: '待核对差异',
  gap: '材料缺口',
  support: '相互印证线索',
};

export interface CrosscheckSourceInput {
  name: string;
  text: string;
}

export interface CrosscheckReference {
  source_id: string;
  name: string;
  paragraph: number;
  quote: string;
}

export interface CrosscheckIssue {
  kind: CrosscheckIssueKind;
  title: string;
  explanation: string;
  question: string;
  suggestion: string;
  references: CrosscheckReference[];
}

export interface CrosscheckUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number | null;
}

export interface CrosscheckResponse extends AiToolCaseSnapshot {
  analysis_mode: 'ai';
  source_count: number;
  summary: string;
  issues: CrosscheckIssue[];
  next_steps: string[];
  partial: boolean;
  omitted_count: number;
  notice: string;
  provider_id: string;
  model: string;
  usage: CrosscheckUsage;
  quota: Quota | null;
}

export interface CrosscheckRequest {
  session_id?: string;
  sources?: CrosscheckSourceInput[];
  attachment_ids?: string[];
  focus?: string | null;
  provider_id?: PlatformProviderId | string | null;
  custom_provider?: CustomProviderRequest | null;
}

export function countParagraphs(text: string): number {
  if (!text) return 0;
  return text.split(/\r?\n+/).map((p) => p.trim()).filter(Boolean).length;
}

export function validateCrosscheckRequest(payload: CrosscheckRequest): Record<string, unknown> {
  const hasSources = Array.isArray(payload.sources) && payload.sources.length > 0;
  const hasAttachments = Array.isArray(payload.attachment_ids) && payload.attachment_ids.length > 0;

  if (hasSources && hasAttachments) {
    throw new ApiError({
      code: 'invalid_request',
      message: '多材料交叉核对只支持单独提交录入文本或选择已确认附件，二者不可同时使用。',
      userMessage: '多材料交叉核对只支持单独提交录入文本或选择已确认附件，二者不可同时使用。',
    });
  }

  if (!hasSources && !hasAttachments) {
    throw new ApiError({
      code: 'invalid_request',
      message: '请提供2至3份待核对材料文本，或选择2至3份已确认材料附件。',
      userMessage: '请提供2至3份待核对材料文本，或选择2至3份已确认材料附件。',
    });
  }

  const hasProviderId = Boolean(payload.provider_id);
  const hasCustomProvider = Boolean(payload.custom_provider);

  if (hasProviderId && hasCustomProvider) {
    throw new ApiError({
      code: 'invalid_request',
      message: '平台模型与自有API不能同时提供。',
      userMessage: '平台模型与自有API不能同时提供。',
    });
  }

  if (payload.provider_id === 'fake') {
    throw new ApiError({
      code: 'offline_model_not_supported',
      message: '离线测试模型（fake）不支持多材料交叉核对，请在设置中选择在线模型（如通义千问、DeepSeek或自有API）。',
      userMessage: '离线测试模型（fake）不支持多材料交叉核对，请在设置中选择在线模型（如通义千问、DeepSeek或自有API）。',
    });
  }

  const out: Record<string, unknown> = {};
  if (payload.session_id) out.session_id = payload.session_id;

  if (hasSources) {
    const sources = payload.sources!;
    if (sources.length < 2 || sources.length > 3) {
      throw new ApiError({
        code: 'invalid_request',
        message: '交叉核对需要提供2至3份待核对材料。',
        userMessage: '交叉核对需要提供2至3份待核对材料。',
      });
    }

    let totalChars = 0;
    let totalParas = 0;
    const validatedSources: CrosscheckSourceInput[] = [];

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
        message: `待核对材料合计字数不能超过12000字（当前共 ${totalChars} 字）。`,
        userMessage: `待核对材料合计字数不能超过12000字（当前共 ${totalChars} 字）。`,
      });
    }

    if (totalParas > 500) {
      throw new ApiError({
        code: 'invalid_request',
        message: `待核对材料合计非空段落不能超过500段（当前共 ${totalParas} 段）。`,
        userMessage: `待核对材料合计非空段落不能超过500段（当前共 ${totalParas} 段）。`,
      });
    }

    out.sources = validatedSources;
  }

  if (hasAttachments) {
    const ids = payload.attachment_ids!;
    if (ids.length < 2 || ids.length > 3) {
      throw new ApiError({
        code: 'invalid_request',
        message: '交叉核对需要选择2至3份已确认材料附件。',
        userMessage: '交叉核对需要选择2至3份已确认材料附件。',
      });
    }

    for (const id of ids) {
      if (typeof id !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)) {
        throw new ApiError({
          code: 'invalid_request',
          message: '选中的附件标识格式无效。',
          userMessage: '选中的附件标识格式无效。',
        });
      }
    }

    out.attachment_ids = ids;
  }

  if (typeof payload.focus === 'string' && payload.focus.trim()) {
    const focus = payload.focus.trim();
    if (focus.length > 500) {
      throw new ApiError({
        code: 'invalid_request',
        message: '核对关注点最多500字。',
        userMessage: '核对关注点最多500字。',
      });
    }
    out.focus = focus;
  }

  if (hasCustomProvider) {
    out.custom_provider = payload.custom_provider;
  } else if (payload.provider_id) {
    out.provider_id = payload.provider_id;
  }

  return out;
}

export function validateCrosscheckResponse(data: unknown): CrosscheckResponse {
  if (!data || typeof data !== 'object') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Crosscheck response must be an object',
      userMessage: '交叉核对服务返回异常，未生成分析报告。',
    });
  }

  const raw = data as Record<string, unknown>;

  if (raw.analysis_mode !== 'ai') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Expected analysis_mode "ai"',
      userMessage: '交叉核对服务返回模式异常。',
    });
  }

  if (
    typeof raw.source_count !== 'number' ||
    !Number.isSafeInteger(raw.source_count) ||
    raw.source_count < 2 ||
    raw.source_count > 3
  ) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Invalid source_count: ${raw.source_count}, expected integer 2..3`,
      userMessage: '交叉核对服务返回的材料计数异常。',
    });
  }
  const source_count = raw.source_count;

  if (typeof raw.summary !== 'string' || !raw.summary.trim()) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Crosscheck summary must be a non-empty string',
      userMessage: '交叉核对报告未包含有效的综合概述。',
    });
  }
  const summary = raw.summary;

  if (!Array.isArray(raw.issues) || raw.issues.length > 8) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Expected issues to be an array with at most 8 items',
      userMessage: '交叉核对结果格式无法解析或核验项超出上限。',
    });
  }

  const validKinds: CrosscheckIssueKind[] = ['conflict', 'gap', 'support'];
  const issues: CrosscheckIssue[] = [];

  for (let i = 0; i < raw.issues.length; i++) {
    const item = raw.issues[i];
    if (!item || typeof item !== 'object') {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Invalid issue object at index ${i}`,
        userMessage: '交叉核对核验项数据异常。',
      });
    }

    const rawIssue = item as Record<string, unknown>;
    const kind = rawIssue.kind as CrosscheckIssueKind;
    if (!validKinds.includes(kind)) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Invalid issue kind: ${kind}`,
        userMessage: '交叉核对返回了未知的核验类型。',
      });
    }

    if (typeof rawIssue.title !== 'string' || !rawIssue.title.trim()) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Issue at index ${i} missing title`,
        userMessage: '核验项标题为空。',
      });
    }
    const title = rawIssue.title.trim();

    if (typeof rawIssue.explanation !== 'string' || !rawIssue.explanation.trim()) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Issue at index ${i} missing explanation`,
        userMessage: '核验项情况说明为空。',
      });
    }
    const explanation = rawIssue.explanation.trim();

    if (rawIssue.question !== undefined && typeof rawIssue.question !== 'string') {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Issue at index ${i} question must be a string`,
        userMessage: '核验项疑问格式异常。',
      });
    }
    const question = typeof rawIssue.question === 'string' ? rawIssue.question.trim() : '';

    if (rawIssue.suggestion !== undefined && typeof rawIssue.suggestion !== 'string') {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Issue at index ${i} suggestion must be a string`,
        userMessage: '核验项建议格式异常。',
      });
    }
    const suggestion = typeof rawIssue.suggestion === 'string' ? rawIssue.suggestion.trim() : '';

    if (!Array.isArray(rawIssue.references) || rawIssue.references.length < 1 || rawIssue.references.length > 12) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: `Issue at index ${i} references must be an array of 1..12 items`,
        userMessage: '核验项缺少定位引用或引用数超出范围。',
      });
    }

    const references: CrosscheckReference[] = [];
    const seenRefs = new Set<string>();

    for (let j = 0; j < rawIssue.references.length; j++) {
      const ref = rawIssue.references[j];
      if (!ref || typeof ref !== 'object') {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue ${i} reference ${j} is invalid`,
          userMessage: '核验项引文数据格式损坏。',
        });
      }
      const r = ref as Record<string, unknown>;

      if (typeof r.source_id !== 'string' || !r.source_id.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue ${i} reference ${j} missing source_id`,
          userMessage: '核验项引文缺少材料标识。',
        });
      }
      const source_id = r.source_id.trim();

      if (typeof r.name !== 'string' || !r.name.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue ${i} reference ${j} missing name`,
          userMessage: '核验项引文缺少材料名称。',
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
          message: `Issue ${i} reference ${j} invalid paragraph: ${r.paragraph}`,
          userMessage: '核验项引文段落号无效。',
        });
      }
      const paragraph = r.paragraph;

      if (typeof r.quote !== 'string' || !r.quote.trim()) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue ${i} reference ${j} missing quote string`,
          userMessage: '核验项引文原文内容为空。',
        });
      }
      const quote = r.quote.trim();

      const refKey = `${source_id}#${paragraph}`;
      if (seenRefs.has(refKey)) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue ${i} contains duplicate reference ${refKey}`,
          userMessage: '核验项包含重复段落引用。',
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

    if (kind === 'conflict' || kind === 'support') {
      const uniqueSources = new Set(references.map((r) => r.source_id));
      if (uniqueSources.size < 2) {
        throw new ApiError({
          code: 'provider_invalid_output',
          message: `Issue ${i} kind "${kind}" requires references from at least 2 different sources`,
          userMessage: '核验差异或印证项必须引用至少两份不同材料。',
        });
      }
    }

    issues.push({
      kind,
      title,
      explanation,
      question,
      suggestion,
      references,
    });
  }

  if (!Array.isArray(raw.next_steps) || raw.next_steps.length > 6) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Expected next_steps to be an array with at most 6 items',
      userMessage: '后续步骤列表格式异常。',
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
    next_steps.push(step.trim());
  }

  if (typeof raw.partial !== 'boolean') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'partial must be a boolean',
      userMessage: '报告完整度标识异常。',
    });
  }
  const partial = raw.partial;

  if (
    typeof raw.omitted_count !== 'number' ||
    !Number.isSafeInteger(raw.omitted_count) ||
    raw.omitted_count < 0
  ) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'omitted_count must be a non-negative integer',
      userMessage: '报告省略项计数异常。',
    });
  }
  const omitted_count = raw.omitted_count;

  if (partial !== (omitted_count > 0)) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: `Inconsistent partial (${partial}) and omitted_count (${omitted_count})`,
      userMessage: '报告完整度与省略计数不一致。',
    });
  }

  const notice = typeof raw.notice === 'string' ? raw.notice : '';
  const provider_id = typeof raw.provider_id === 'string' ? raw.provider_id : '';
  const model = typeof raw.model === 'string' ? raw.model : '';

  if (!raw.usage || typeof raw.usage !== 'object') {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Crosscheck usage must be an object',
      userMessage: 'Token消耗统计异常。',
    });
  }
  const rawUsage = raw.usage as Record<string, unknown>;

  const input_tokens =
    typeof rawUsage.input_tokens === 'number' &&
    Number.isSafeInteger(rawUsage.input_tokens) &&
    rawUsage.input_tokens >= 0
      ? rawUsage.input_tokens
      : null;
  const output_tokens =
    typeof rawUsage.output_tokens === 'number' &&
    Number.isSafeInteger(rawUsage.output_tokens) &&
    rawUsage.output_tokens >= 0
      ? rawUsage.output_tokens
      : null;
  const total_tokens =
    typeof rawUsage.total_tokens === 'number' &&
    Number.isSafeInteger(rawUsage.total_tokens) &&
    rawUsage.total_tokens >= 0
      ? rawUsage.total_tokens
      : null;

  if (input_tokens === null || output_tokens === null || total_tokens === null) {
    throw new ApiError({
      code: 'provider_invalid_output',
      message: 'Usage token counts must be finite non-negative integers',
      userMessage: 'Token消耗统计格式异常。',
    });
  }

  let estimated_cost_usd: number | null = null;
  if (rawUsage.estimated_cost_usd !== null && rawUsage.estimated_cost_usd !== undefined) {
    if (
      typeof rawUsage.estimated_cost_usd !== 'number' ||
      !Number.isFinite(rawUsage.estimated_cost_usd) ||
      rawUsage.estimated_cost_usd < 0
    ) {
      throw new ApiError({
        code: 'provider_invalid_output',
        message: 'Invalid estimated_cost_usd',
        userMessage: '费用统计异常。',
      });
    }
    estimated_cost_usd = rawUsage.estimated_cost_usd;
  }

  const usage: CrosscheckUsage = {
    input_tokens,
    output_tokens,
    total_tokens,
    estimated_cost_usd,
  };

  const quota = raw.quota ? validateQuota(raw.quota) : null;

  return {
    ...readAiToolCaseSnapshot(raw),
    analysis_mode: 'ai',
    source_count,
    summary,
    issues,
    next_steps,
    partial,
    omitted_count,
    notice,
    provider_id,
    model,
    usage,
    quota,
  };
}

export async function crosscheckMaterials(
  payload: CrosscheckRequest,
  signal?: AbortSignal
): Promise<CrosscheckResponse> {
  const body = validateCrosscheckRequest(payload);

  const res = await safeFetch('/api/tools/materials/crosscheck', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok) {
    throw await responseError(res);
  }

  const data = await res.json();
  return validateCrosscheckResponse(data);
}

export function formatCrosscheckAsText(res: CrosscheckResponse): string {
  const lines: string[] = [];

  lines.push('【多材料交叉核对报告】');
  lines.push(`分析模式：AI智能深度交叉核对（分析材料数：${res.source_count}）`);
  if (res.model) {
    lines.push(`生成模型：${res.model} (${res.provider_id || '在线服务'})`);
  }
  lines.push('');

  lines.push('【性质与边界声明】');
  lines.push('1. 本报告引文为材料中的段落原文引述，并非PDF排版页码。');
  lines.push('2. 交叉核对结果仅供当事人及办案人员梳理比对线索使用，不构成对证据真实性、合法性或法律胜诉责任的终局认定。');
  lines.push('');

  if (res.partial) {
    lines.push(`【重要提示】部分核对结果已省略，分析报告不完整（已忽略 ${res.omitted_count} 处次要差异或超长文本）。`);
    lines.push('');
  }

  if (res.notice) {
    lines.push(`【特别说明】${res.notice}`);
    lines.push('');
  }

  lines.push('【综合核对概述】');
  lines.push(res.summary || '（无综合概述）');
  lines.push('');

  lines.push(`【比对核验项（共 ${res.issues.length} 项）】`);
  if (res.issues.length === 0) {
    lines.push('未发现明显差异或缺口；本核对仅供线索梳理，不代表材料无风险或具备法律效力。');
  } else {
    res.issues.forEach((issue, idx) => {
      const kindLabel = ISSUE_KIND_LABELS[issue.kind] || issue.kind;
      lines.push(`--- [${idx + 1}] [${kindLabel}] ${issue.title} ---`);
      if (issue.explanation) {
        lines.push(`情况说明：${issue.explanation}`);
      }
      if (issue.references.length > 0) {
        lines.push('对应材料与原文引用：');
        issue.references.forEach((ref) => {
          lines.push(`  • 《${ref.name}》（第${ref.paragraph}段）：`);
          lines.push(`    “${ref.quote}”`);
        });
      }
      if (issue.question) {
        lines.push(`待核实疑问：${issue.question}`);
      }
      if (issue.suggestion) {
        lines.push(`核对建议：${issue.suggestion}`);
      }
      lines.push('');
    });
  }

  if (res.next_steps.length > 0) {
    lines.push('【后续核对步骤与维权建议】');
    res.next_steps.forEach((step, idx) => {
      lines.push(`${idx + 1}. ${step}`);
    });
    lines.push('');
  }

  if (res.usage && res.usage.total_tokens) {
    lines.push(`Token消耗：输入 ${res.usage.input_tokens} / 输出 ${res.usage.output_tokens} / 合计 ${res.usage.total_tokens}`);
  }

  return lines.join('\n');
}
