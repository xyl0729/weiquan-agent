import { safeFetch, responseError, ApiError } from './http.js';
import { readAiToolCaseSnapshot, type AiToolCaseSnapshot } from './tool-case';
import type {
  CustomProviderRequest,
  PlatformProviderId,
  Quota,
} from './types';
import {
  validateMaterialReviewResponse,
  validateQuota,
  type MaterialReviewResponse,
  type MaterialSource,
  type EvidenceOutlineItem,
} from './tools';
import {
  validateContractReviewResponse,
  type ContractReviewResponse,
} from './workbench';

export type MaterialAnalysisKind = 'fact' | 'dispute' | 'missing' | 'clause';

export interface Statute {
  ref: string;
  law_name: string;
  article_no: string;
  content: string;
  source_url: string;
  effective_date: string;
}

export interface UsageInfo {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  provider?: string;
  model?: string;
  request_id?: string | null;
  estimated_cost_usd?: number | null;
}

export interface MaterialAnalysisFinding {
  source_id: string;
  paragraph: number;
  quote: string;
  kind: MaterialAnalysisKind;
  title: string;
  explanation: string;
  question: string;
  suggestion: string;
  statutes: Statute[];
}

export interface MaterialAnalysisResponse extends MaterialReviewResponse, AiToolCaseSnapshot {
  analysis_mode: 'ai';
  summary: string;
  findings: MaterialAnalysisFinding[];
  next_steps: string[];
  law_notice: string;
  provider_id: string;
  model: string;
  usage: UsageInfo;
  quota: Quota | null;
}

export interface ContractAnalysisFinding {
  paragraph: number;
  quote: string;
  issue: string;
  question: string;
  suggestion: string;
  kind: MaterialAnalysisKind;
  explanation: string;
  statutes: Statute[];
}

export interface ContractAnalysisSource {
  source_id: string;
  name: string;
  findings: ContractAnalysisFinding[];
}

export interface ContractAnalysisResponse extends ContractReviewResponse, AiToolCaseSnapshot {
  sources: ContractAnalysisSource[];
  analysis_mode: 'ai';
  summary: string;
  next_steps: string[];
  law_notice: string;
  provider_id: string;
  model: string;
  usage: UsageInfo;
  quota: Quota | null;
}

export interface MaterialAnalysisRequest {
  session_id?: string;
  text?: string | null;
  attachment_ids?: string[];
  focus?: string | null;
  provider_id?: PlatformProviderId | string | null;
  custom_provider?: CustomProviderRequest | null;
}

export interface ContractAnalysisRequest {
  session_id?: string;
  text?: string | null;
  attachment_ids?: string[];
  focus?: string | null;
  provider_id?: PlatformProviderId | string | null;
  custom_provider?: CustomProviderRequest | null;
}

const CONTROL_CHARS_REGEX = /[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function isObject(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val);
}

function invalidResponseError(message = '服务返回的数据未通过完整性检查，已停止展示。'): ApiError {
  return new ApiError({
    code: 'invalid_response',
    status: 500,
    message: message || 'Response shape is invalid',
    userMessage: message,
    retryable: true,
  });
}

function invalidRequestError(message: string): ApiError {
  return new ApiError({
    code: 'invalid_request',
    status: 0,
    message: message || 'Request shape is invalid',
    userMessage: message,
    retryable: false,
  });
}

function validateStatute(val: unknown): Statute {
  if (!isObject(val)) throw invalidResponseError();
  const s = val as Record<string, unknown>;
  if (
    typeof s.ref !== 'string' ||
    !s.ref.trim() ||
    s.ref.length > 100 ||
    typeof s.law_name !== 'string' ||
    !s.law_name.trim() ||
    s.law_name.length > 160 ||
    typeof s.article_no !== 'string' ||
    !s.article_no.trim() ||
    s.article_no.length > 60 ||
    typeof s.content !== 'string' ||
    !s.content.trim() ||
    s.content.length > 2000 ||
    typeof s.effective_date !== 'string' ||
    !s.effective_date.trim() ||
    s.effective_date.length > 50 ||
    typeof s.source_url !== 'string' ||
    s.source_url.length > 1000
  ) {
    throw invalidResponseError();
  }
  const trimmedUrl = s.source_url.trim();
  if (trimmedUrl && !/^https:\/\//i.test(trimmedUrl)) {
    throw invalidResponseError('法规来源链接必须使用安全 HTTPS 协议。');
  }
  return {
    ref: s.ref,
    law_name: s.law_name,
    article_no: s.article_no,
    content: s.content,
    effective_date: s.effective_date,
    source_url: trimmedUrl,
  };
}

function validateUsage(val: unknown): UsageInfo {
  if (!isObject(val)) throw invalidResponseError();
  const u = val as Record<string, unknown>;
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
    throw invalidResponseError('Token使用量数据不一致或超出安全整数范围。');
  }

  const sum = u.input_tokens + u.output_tokens;
  if (!Number.isSafeInteger(sum) || u.total_tokens < sum) {
    throw invalidResponseError('Token使用量数据不一致或超出安全整数范围。');
  }

  let estimated_cost_usd: number | null | undefined = undefined;
  if (u.estimated_cost_usd !== undefined && u.estimated_cost_usd !== null) {
    if (
      typeof u.estimated_cost_usd !== 'number' ||
      !Number.isFinite(u.estimated_cost_usd) ||
      u.estimated_cost_usd < 0
    ) {
      throw invalidResponseError('费用数据格式无效或非有限正数。');
    }
    estimated_cost_usd = u.estimated_cost_usd;
  } else if (u.estimated_cost_usd === null) {
    estimated_cost_usd = null;
  }

  return {
    input_tokens: u.input_tokens,
    output_tokens: u.output_tokens,
    total_tokens: u.total_tokens,
    provider: typeof u.provider === 'string' && u.provider.length <= 100 ? u.provider : undefined,
    model: typeof u.model === 'string' && u.model.length <= 100 ? u.model : undefined,
    request_id:
      typeof u.request_id === 'string' && u.request_id.length <= 128
        ? u.request_id
        : u.request_id === null
          ? null
          : undefined,
    estimated_cost_usd,
  };
}

export function validateMaterialAnalysisResponse(value: unknown): MaterialAnalysisResponse {
  const base = validateMaterialReviewResponse(value);
  const raw = value as Record<string, unknown>;

  if (raw.analysis_mode !== 'ai') {
    throw invalidResponseError('AI材料审阅返回的模式标识无效，已停止展示。');
  }
  if (typeof raw.summary !== 'string' || !raw.summary.trim() || raw.summary.length > 1000) {
    throw invalidResponseError();
  }
  if (typeof raw.law_notice !== 'string' || raw.law_notice.length > 1000) throw invalidResponseError();
  if (typeof raw.provider_id !== 'string' || !raw.provider_id.trim() || raw.provider_id.length > 100) {
    throw invalidResponseError();
  }
  if (typeof raw.model !== 'string' || !raw.model.trim() || raw.model.length > 100) {
    throw invalidResponseError();
  }

  const usage = validateUsage(raw.usage);
  const quota = validateQuota(raw.quota);

  if (
    !Array.isArray(raw.next_steps) ||
    raw.next_steps.length > 6 ||
    raw.next_steps.some((s) => typeof s !== 'string' || !s.trim() || s.length > 300)
  ) {
    throw invalidResponseError();
  }

  if (!Array.isArray(raw.findings) || raw.findings.length > 8) throw invalidResponseError();

  // Map sources and paragraphs for strict cross-reference validation and quote match
  const sourceMap = new Map<string, Map<number, string>>();
  for (const src of base.sources) {
    const paraMap = new Map<number, string>();
    for (const p of src.paragraphs) {
      paraMap.set(p.index, p.text);
    }
    sourceMap.set(src.source_id, paraMap);
  }

  const validKinds: MaterialAnalysisKind[] = ['fact', 'dispute', 'missing', 'clause'];
  const findings: MaterialAnalysisFinding[] = [];

  for (const f of raw.findings) {
    if (!isObject(f)) throw invalidResponseError();
    const item = f as Record<string, unknown>;

    if (
      typeof item.source_id !== 'string' ||
      !item.source_id.trim() ||
      item.source_id.length > 80
    ) {
      throw invalidResponseError();
    }
    const sourceParas = sourceMap.get(item.source_id);
    if (!sourceParas) {
      throw invalidResponseError('审查发现引用的材料来源不存在，已停止展示。');
    }

    if (
      typeof item.paragraph !== 'number' ||
      !Number.isSafeInteger(item.paragraph) ||
      item.paragraph < 1
    ) {
      throw invalidResponseError();
    }
    if (!sourceParas.has(item.paragraph)) {
      throw invalidResponseError('审查发现引用的段落序号在对应材料中不存在，已停止展示。');
    }

    const expectedQuote = sourceParas.get(item.paragraph)!;
    if (typeof item.quote !== 'string' || item.quote !== expectedQuote) {
      throw invalidResponseError('审查发现引用的材料原文不匹配，已停止展示。');
    }

    if (!validKinds.includes(item.kind as MaterialAnalysisKind)) throw invalidResponseError();
    if (typeof item.title !== 'string' || !item.title.trim() || item.title.length > 100) {
      throw invalidResponseError();
    }
    if (
      typeof item.explanation !== 'string' ||
      !item.explanation.trim() ||
      item.explanation.length > 500
    ) {
      throw invalidResponseError();
    }
    if (typeof item.question !== 'string' || item.question.length > 300) {
      throw invalidResponseError();
    }
    if (typeof item.suggestion !== 'string' || item.suggestion.length > 600) {
      throw invalidResponseError();
    }

    if (!Array.isArray(item.statutes) || item.statutes.length > 3) {
      throw invalidResponseError();
    }
    const statutes = item.statutes.map(validateStatute);

    findings.push({
      source_id: item.source_id,
      paragraph: item.paragraph,
      quote: item.quote,
      kind: item.kind as MaterialAnalysisKind,
      title: item.title,
      explanation: item.explanation,
      question: item.question,
      suggestion: item.suggestion,
      statutes,
    });
  }

  return {
    ...base,
    ...readAiToolCaseSnapshot(raw),
    analysis_mode: 'ai',
    summary: raw.summary,
    findings,
    next_steps: raw.next_steps,
    law_notice: raw.law_notice,
    provider_id: raw.provider_id,
    model: raw.model,
    usage,
    quota,
  };
}

export function validateContractAnalysisResponse(value: unknown): ContractAnalysisResponse {
  if (!isObject(value)) throw invalidResponseError();
  const raw = value as Record<string, unknown>;

  if (raw.analysis_mode !== 'ai') {
    throw invalidResponseError('AI合同审查返回的模式标识无效，已停止展示。');
  }
  if (typeof raw.notice !== 'string' || raw.notice.length > 500) throw invalidResponseError();
  if (typeof raw.summary !== 'string' || !raw.summary.trim() || raw.summary.length > 1000) {
    throw invalidResponseError();
  }
  if (typeof raw.law_notice !== 'string' || raw.law_notice.length > 1000) throw invalidResponseError();
  if (typeof raw.provider_id !== 'string' || !raw.provider_id.trim() || raw.provider_id.length > 100) {
    throw invalidResponseError();
  }
  if (typeof raw.model !== 'string' || !raw.model.trim() || raw.model.length > 100) {
    throw invalidResponseError();
  }

  const usage = validateUsage(raw.usage);
  const quota = validateQuota(raw.quota);

  if (
    !Array.isArray(raw.next_steps) ||
    raw.next_steps.length > 6 ||
    raw.next_steps.some((s) => typeof s !== 'string' || !s.trim() || s.length > 300)
  ) {
    throw invalidResponseError();
  }

  if (!Array.isArray(raw.sources) || raw.sources.length < 1 || raw.sources.length > 3) {
    throw invalidResponseError();
  }

  const validKinds: MaterialAnalysisKind[] = ['fact', 'dispute', 'missing', 'clause'];
  const sources: ContractAnalysisSource[] = [];
  const seenSourceIds = new Set<string>();
  let totalFindings = 0;

  for (const src of raw.sources) {
    if (!isObject(src)) throw invalidResponseError();
    const s = src as Record<string, unknown>;
    if (typeof s.source_id !== 'string' || !s.source_id.trim() || s.source_id.length > 80) {
      throw invalidResponseError();
    }
    if (seenSourceIds.has(s.source_id)) {
      continue;
    }
    seenSourceIds.add(s.source_id);

    if (typeof s.name !== 'string' || !s.name.trim() || s.name.length > 160) {
      throw invalidResponseError();
    }
    if (!Array.isArray(s.findings) || s.findings.length > 8) throw invalidResponseError();

    const findings: ContractAnalysisFinding[] = [];
    for (const f of s.findings) {
      if (!isObject(f)) throw invalidResponseError();
      const item = f as Record<string, unknown>;

      if (
        typeof item.paragraph !== 'number' ||
        !Number.isSafeInteger(item.paragraph) ||
        item.paragraph < 1
      ) {
        throw invalidResponseError();
      }

      if (typeof item.quote !== 'string' || item.quote.length > 12000) throw invalidResponseError();
      if (typeof item.issue !== 'string' || !item.issue.trim() || item.issue.length > 100) {
        throw invalidResponseError();
      }
      if (typeof item.question !== 'string' || item.question.length > 300) {
        throw invalidResponseError();
      }
      if (typeof item.suggestion !== 'string' || item.suggestion.length > 600) {
        throw invalidResponseError();
      }
      if (!validKinds.includes(item.kind as MaterialAnalysisKind)) throw invalidResponseError();
      if (
        typeof item.explanation !== 'string' ||
        !item.explanation.trim() ||
        item.explanation.length > 500
      ) {
        throw invalidResponseError();
      }

      if (!Array.isArray(item.statutes) || item.statutes.length > 3) {
        throw invalidResponseError();
      }
      const statutes = item.statutes.map(validateStatute);

      findings.push({
        paragraph: item.paragraph,
        quote: item.quote,
        issue: item.issue,
        question: item.question,
        suggestion: item.suggestion,
        kind: item.kind as MaterialAnalysisKind,
        explanation: item.explanation,
        statutes,
      });
    }

    totalFindings += findings.length;
    sources.push({
      source_id: s.source_id,
      name: s.name,
      findings,
    });
  }

  if (sources.length < 1 || sources.length > 3 || totalFindings > 8) {
    throw invalidResponseError();
  }

  return {
    ...readAiToolCaseSnapshot(raw),
    notice: raw.notice,
    sources,
    analysis_mode: 'ai',
    summary: raw.summary,
    next_steps: raw.next_steps,
    law_notice: raw.law_notice,
    provider_id: raw.provider_id,
    model: raw.model,
    usage,
    quota,
  };
}

function validateAnalysisRequest(
  payload: MaterialAnalysisRequest | ContractAnalysisRequest
): Record<string, unknown> {
  const hasText = typeof payload.text === 'string' && payload.text.trim().length > 0;
  const hasAttachments = Array.isArray(payload.attachment_ids) && payload.attachment_ids.length > 0;

  if (hasText && hasAttachments) {
    throw invalidRequestError('粘贴文本与上传附件只能二选一，不可同时提交。');
  }
  if (!hasText && !hasAttachments) {
    throw invalidRequestError('请提供材料或合同文本，或选择已确认附件。');
  }

  const hasProviderId = Boolean(payload.provider_id);
  const hasCustomProvider = Boolean(payload.custom_provider);

  if (hasProviderId && hasCustomProvider) {
    throw invalidRequestError('provider_id 与 custom_provider 不能同时提供。');
  }

  const body: Record<string, unknown> = {};
  if (payload.session_id) body.session_id = payload.session_id;

  if (hasText) {
    const text = payload.text!.trim();
    if (text.length > 12000) {
      throw invalidRequestError('文本超出12,000字上限，请精简或分段处理。');
    }
    body.text = text;
  } else if (hasAttachments) {
    if (payload.attachment_ids!.length > 3) {
      throw invalidRequestError('单次最多支持3份附件。');
    }
    const uniqueIds = Array.from(new Set(payload.attachment_ids!));
    if (uniqueIds.length !== payload.attachment_ids!.length) {
      throw invalidRequestError('附件列表不能包含重复附件。');
    }
    for (const id of uniqueIds) {
      if (!UUID_PATTERN.test(id)) {
        throw invalidRequestError('附件标识符格式无效。');
      }
    }
    body.attachment_ids = uniqueIds;
  }

  if (payload.focus !== undefined && payload.focus !== null) {
    const trimmedFocus = payload.focus.trim();
    if (trimmedFocus.length > 500) {
      throw invalidRequestError('关注点说明最多500字。');
    }
    if (CONTROL_CHARS_REGEX.test(trimmedFocus)) {
      throw invalidRequestError('关注点说明包含非法控制字符。');
    }
    if (trimmedFocus.length > 0) {
      body.focus = trimmedFocus;
    }
  }

  if (hasCustomProvider) {
    const cp = payload.custom_provider!;
    if (!cp.base_url || !cp.model || !cp.api_key || !cp.data_processing_accepted) {
      throw invalidRequestError('自有模型配置不完整或未同意数据处理条款。');
    }
    body.custom_provider = cp;
  } else if (hasProviderId) {
    body.provider_id = payload.provider_id;
  }

  return body;
}

async function requestAnalysisJson<T>(
  path: string,
  options: RequestInit,
  validator: (val: unknown) => T,
  signal?: AbortSignal
): Promise<T> {
  const mergedOptions: RequestInit = {
    ...options,
    signal: signal || options.signal,
  };
  const response = await safeFetch(path, mergedOptions);
  if (!response.ok) {
    const err = await responseError(response);
    if (err.code === 'material_confirmation_required') {
      err.userMessage = '所选附件尚未核对确认，请先核对文字内容后再审阅。';
    } else if (err.code === 'material_review_limit') {
      err.userMessage = '材料字数或段落数超出限制（最多12,000字），请精简后重试。';
    } else if (err.code === 'law_library_unavailable') {
      err.userMessage = '本地法规库暂不可用，请稍后重试。';
    }
    throw err;
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw invalidResponseError();
  }
  try {
    return validator(payload);
  } catch (cause) {
    if (cause instanceof ApiError) {
      throw cause;
    }
    throw invalidResponseError();
  }
}

export async function analyzeMaterials(
  payload: MaterialAnalysisRequest,
  signal?: AbortSignal
): Promise<MaterialAnalysisResponse> {
  const body = validateAnalysisRequest(payload);
  return requestAnalysisJson(
    '/api/tools/materials/analyze',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
    validateMaterialAnalysisResponse,
    signal
  );
}

export async function analyzeContract(
  payload: ContractAnalysisRequest,
  signal?: AbortSignal
): Promise<ContractAnalysisResponse> {
  const body = validateAnalysisRequest(payload);
  return requestAnalysisJson(
    '/api/tools/contracts/analyze',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
    validateContractAnalysisResponse,
    signal
  );
}

export function formatMaterialAnalysisAsText(result: MaterialAnalysisResponse): string {
  const lines: string[] = [];
  lines.push('【AI深度审阅分析报告】');
  lines.push(`导出时间：${new Date().toLocaleString('zh-CN')}`);
  lines.push(`审阅模型：${result.model} (${result.provider_id})`);
  lines.push(
    `消耗Token：输入 ${result.usage.input_tokens} / 输出 ${result.usage.output_tokens} / 总计 ${result.usage.total_tokens}`
  );
  if (result.notice) {
    lines.push(`提示：${result.notice}`);
  }
  lines.push('');
  lines.push('--------------------------------------------------');
  lines.push('【材料综合摘要】');
  lines.push(result.summary);
  lines.push('');
  lines.push('--------------------------------------------------');
  lines.push('【拟定证据目录】');
  lines.push('序号 | 证据名称 | 证明目的（AI拟定证明事项）');
  lines.push('--------------------------------------------------');
  for (const item of result.evidence_outline) {
    lines.push(`${item.number} | ${item.name} | ${item.description}`);
  }
  lines.push('--------------------------------------------------');
  lines.push('');

  if (result.findings.length > 0) {
    lines.push('【审查发现与重点线索】');
    const kindMap: Record<MaterialAnalysisKind, string> = {
      fact: '材料记载',
      dispute: '争议焦点',
      missing: '待补材料',
      clause: '关键约定',
    };
    result.findings.forEach((f, idx) => {
      const src = result.sources.find((s) => s.source_id === f.source_id);
      const srcName = src ? src.name : f.source_id;
      lines.push(
        `\n[重点项 ${idx + 1}] 【${kindMap[f.kind] || f.kind}】${f.title} (来源: ${srcName}, 第${f.paragraph}段)`
      );
      if (f.quote) lines.push(`  原文引述：“${f.quote}”`);
      if (f.explanation) lines.push(`  详细解析：${f.explanation}`);
      if (f.question) lines.push(`  待核实问题：${f.question}`);
      if (f.suggestion) lines.push(`  应对与取证建议：${f.suggestion}`);
      if (f.statutes && f.statutes.length > 0) {
        lines.push('  相关参考法规：');
        for (const st of f.statutes) {
          lines.push(
            `    - 《${st.law_name}》${st.article_no}：${st.content}${st.source_url ? ` (来源：${st.source_url})` : ''}`
          );
        }
      }
    });
    lines.push('');
    lines.push('--------------------------------------------------');
  }

  if (result.next_steps && result.next_steps.length > 0) {
    lines.push('【下一步建议】');
    result.next_steps.forEach((step, idx) => {
      lines.push(`  ${idx + 1}. ${step}`);
    });
    lines.push('');
    lines.push('--------------------------------------------------');
  }

  if (result.law_notice) {
    lines.push(`法律提示：${result.law_notice}`);
  }
  lines.push(
    '声明：本审阅分析由AI辅助工具生成，仅供维权梳理参考，不构成法定司法裁判或完整法律意见书。请结合原始凭证核对。'
  );
  return lines.join('\n');
}

export function formatContractAnalysisAsText(result: ContractAnalysisResponse): string {
  const lines: string[] = [];
  lines.push('【AI合同风险审查意见】');
  lines.push(`导出时间：${new Date().toLocaleString('zh-CN')}`);
  lines.push(`审阅模型：${result.model} (${result.provider_id})`);
  lines.push(
    `消耗Token：输入 ${result.usage.input_tokens} / 输出 ${result.usage.output_tokens} / 总计 ${result.usage.total_tokens}`
  );
  if (result.notice) {
    lines.push(`提示：${result.notice}`);
  }
  lines.push('');
  lines.push('--------------------------------------------------');
  lines.push('【合同综合摘要】');
  lines.push(result.summary);
  lines.push('');
  lines.push('--------------------------------------------------');

  const kindMap: Record<MaterialAnalysisKind, string> = {
    fact: '材料记载',
    dispute: '争议焦点',
    missing: '待补材料',
    clause: '关键约定',
  };

  for (const src of result.sources) {
    lines.push(`[审查对象] ${src.name}`);
    if (!src.findings || src.findings.length === 0) {
      lines.push(
        '  未形成可定位的合同条款问题与风险；此结果不代表合同无争议或无风险，请结合具体履行情况核实。'
      );
    } else {
      src.findings.forEach((f, idx) => {
        lines.push(
          `\n  [关注点 ${idx + 1}] 【${kindMap[f.kind] || f.kind}】${f.issue}${f.paragraph ? `（第${f.paragraph}段）` : ''}`
        );
        if (f.quote) lines.push(`    原文条款引述：“${f.quote}”`);
        if (f.explanation) lines.push(`    深入分析：${f.explanation}`);
        if (f.question) lines.push(`    待核查问题：${f.question}`);
        if (f.suggestion) lines.push(`    修改与应对建议：${f.suggestion}`);
        if (f.statutes && f.statutes.length > 0) {
          lines.push('    参考法规：');
          for (const st of f.statutes) {
            lines.push(
              `      - 《${st.law_name}》${st.article_no}：${st.content}${st.source_url ? ` (来源：${st.source_url})` : ''}`
            );
          }
        }
      });
    }
    lines.push('--------------------------------------------------');
  }

  if (result.next_steps && result.next_steps.length > 0) {
    lines.push('【下一步建议】');
    result.next_steps.forEach((step, idx) => {
      lines.push(`  ${idx + 1}. ${step}`);
    });
    lines.push('');
    lines.push('--------------------------------------------------');
  }

  if (result.law_notice) {
    lines.push(`法律提示：${result.law_notice}`);
  }
  lines.push(
    '声明：本审查意见由AI辅助分析生成，仅供参考，不构成法定司法裁判或完整法律意见书。'
  );
  return lines.join('\n');
}
