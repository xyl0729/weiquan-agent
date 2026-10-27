import { safeFetch, ApiError, responseError } from './http.js';

export type ComparisonOrigin = 'pasted_text' | 'confirmed_attachment';
export type HunkKind = 'unchanged' | 'modified' | 'removed' | 'added';

export interface ComparisonLine {
  line_no: number;
  text: string;
}

export interface ComparisonHunk {
  id: string;
  kind: HunkKind;
  before_lines: ComparisonLine[];
  after_lines: ComparisonLine[];
}

export interface ComparisonSideInfo {
  name: string;
  origin: ComparisonOrigin;
  attachment_id: string | null;
  line_count: number;
  char_count: number;
}

export interface ComparisonSummary {
  changed_blocks: number;
  added_lines: number;
  removed_lines: number;
  modified_before_lines: number;
  modified_after_lines: number;
  unchanged_lines: number;
}

export interface DocumentComparisonResponse {
  comparison_mode: 'deterministic';
  before: ComparisonSideInfo;
  after: ComparisonSideInfo;
  identical: boolean;
  summary: ComparisonSummary;
  hunks: ComparisonHunk[];
  notice: string;
}

export type DocumentSideInput =
  | { name: string; text: string; attachment_id?: never }
  | { name: string; attachment_id: string; text?: never };

export interface DocumentComparisonRequest {
  before: DocumentSideInput;
  after: DocumentSideInput;
}

/**
 * Normalizes text line endings to LF, preserving spaces and empty lines.
 * Computes char count and line count where trailing newline creates an empty line that counts.
 */
export function normalizeTextAndCount(raw: string): {
  normalized: string;
  lineCount: number;
  charCount: number;
} {
  const normalized = raw.replace(/\r\n|\r/g, '\n');
  const lineCount = normalized.split('\n').length;
  const charCount = normalized.length;
  return { normalized, lineCount, charCount };
}

export function validateSideInput(
  side: unknown,
  sideLabel: 'before' | 'after'
): DocumentSideInput {
  const labelText = sideLabel === 'before' ? '前版' : '后版';
  if (!side || typeof side !== 'object') {
    throw new ApiError({
      code: 'invalid_request',
      message: `${sideLabel} must be an object`,
      userMessage: `${labelText}文书配置格式不正确。`,
    });
  }

  const obj = side as Record<string, unknown>;
  const name = typeof obj.name === 'string' ? obj.name.trim() : '';
  if (!name || name.length > 120) {
    throw new ApiError({
      code: 'invalid_request',
      message: `${sideLabel}.name must be between 1 and 120 characters`,
      userMessage: `${labelText}文书名称长度须在 1 至 120 字之间。`,
    });
  }

  const hasText = obj.text !== undefined && obj.text !== null;
  const hasAttachment =
    obj.attachment_id !== undefined && obj.attachment_id !== null;

  if (hasText && hasAttachment) {
    throw new ApiError({
      code: 'invalid_request',
      message: `${sideLabel}: text and attachment_id are mutually exclusive`,
      userMessage: `${labelText}不能同时提供文本与附件。`,
    });
  }

  if (!hasText && !hasAttachment) {
    throw new ApiError({
      code: 'invalid_request',
      message: `${sideLabel}: either text or attachment_id must be provided`,
      userMessage: `${labelText}须提供文本正文或选择附件。`,
    });
  }

  if (hasText) {
    if (typeof obj.text !== 'string') {
      throw new ApiError({
        code: 'invalid_request',
        message: `${sideLabel}.text must be a string`,
        userMessage: `${labelText}正文必须为字符串。`,
      });
    }
    if (!obj.text.trim()) {
      throw new ApiError({
        code: 'invalid_request',
        message: `${sideLabel}.text cannot be empty`,
        userMessage: `${labelText}文书正文不能为空。`,
      });
    }
    const { normalized, lineCount, charCount } = normalizeTextAndCount(obj.text);
    if (charCount > 12000) {
      throw new ApiError({
        code: 'invalid_request',
        message: `${sideLabel}.text exceeds 12000 characters`,
        userMessage: `${labelText}正文字符数超过 12,000 字上限。`,
      });
    }
    if (lineCount > 500) {
      throw new ApiError({
        code: 'invalid_request',
        message: `${sideLabel}.text exceeds 500 lines`,
        userMessage: `${labelText}正文行数超过 500 行上限。`,
      });
    }
    return { name, text: normalized };
  } else {
    if (typeof obj.attachment_id !== 'string' || !obj.attachment_id.trim()) {
      throw new ApiError({
        code: 'invalid_request',
        message: `${sideLabel}.attachment_id must be a non-empty string`,
        userMessage: `${labelText}附件 ID 不能为空。`,
      });
    }
    return { name, attachment_id: obj.attachment_id.trim() };
  }
}

export function validateComparisonRequest(
  payload: unknown
): DocumentComparisonRequest {
  if (!payload || typeof payload !== 'object') {
    throw new ApiError({
      code: 'invalid_request',
      message: 'Request payload must be an object',
      userMessage: '比对请求参数格式不正确。',
    });
  }

  const raw = payload as Record<string, unknown>;

  if ('provider' in raw || 'provider_id' in raw || 'custom_provider' in raw) {
    throw new ApiError({
      code: 'invalid_request',
      message: 'Document comparison is deterministic and does not accept provider fields',
      userMessage: '文书版本对比为确定性免AI工具，不可包含模型提供方参数。',
    });
  }

  const before = validateSideInput(raw.before, 'before');
  const after = validateSideInput(raw.after, 'after');

  return { before, after };
}

function validateSideInfo(
  data: unknown,
  sideLabel: 'before' | 'after'
): ComparisonSideInfo {
  const labelText = sideLabel === 'before' ? '前版' : '后版';
  if (!data || typeof data !== 'object') {
    throw new ApiError({
      code: 'invalid_response',
      message: `${sideLabel} side info must be an object`,
      userMessage: `${labelText}元数据格式不正确。`,
    });
  }
  const obj = data as Record<string, unknown>;

  if (typeof obj.name !== 'string' || !obj.name.trim()) {
    throw new ApiError({
      code: 'invalid_response',
      message: `${sideLabel}.name must be a non-empty string`,
      userMessage: `${labelText}名称异常。`,
    });
  }

  if (
    obj.origin !== 'pasted_text' &&
    obj.origin !== 'confirmed_attachment'
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: `${sideLabel}.origin must be 'pasted_text' or 'confirmed_attachment'`,
      userMessage: `${labelText}来源类型异常。`,
    });
  }

  const attachment_id =
    typeof obj.attachment_id === 'string'
      ? obj.attachment_id
      : obj.attachment_id === null
      ? null
      : undefined;

  if (attachment_id === undefined) {
    throw new ApiError({
      code: 'invalid_response',
      message: `${sideLabel}.attachment_id must be string or null`,
      userMessage: `${labelText}附件标识异常。`,
    });
  }

  if (!Number.isInteger(obj.line_count) || (obj.line_count as number) < 0) {
    throw new ApiError({
      code: 'invalid_response',
      message: `${sideLabel}.line_count must be a non-negative integer`,
      userMessage: `${labelText}行数统计异常。`,
    });
  }

  if (!Number.isInteger(obj.char_count) || (obj.char_count as number) < 0) {
    throw new ApiError({
      code: 'invalid_response',
      message: `${sideLabel}.char_count must be a non-negative integer`,
      userMessage: `${labelText}字符统计异常。`,
    });
  }

  return {
    name: obj.name.trim(),
    origin: obj.origin,
    attachment_id,
    line_count: obj.line_count as number,
    char_count: obj.char_count as number,
  };
}

function validateSummary(data: unknown): ComparisonSummary {
  if (!data || typeof data !== 'object') {
    throw new ApiError({
      code: 'invalid_response',
      message: 'summary must be an object',
      userMessage: '比对统计摘要缺失。',
    });
  }
  const obj = data as Record<string, unknown>;

  const keys: Array<keyof ComparisonSummary> = [
    'changed_blocks',
    'added_lines',
    'removed_lines',
    'modified_before_lines',
    'modified_after_lines',
    'unchanged_lines',
  ];

  for (const k of keys) {
    if (!Number.isInteger(obj[k]) || (obj[k] as number) < 0) {
      throw new ApiError({
        code: 'invalid_response',
        message: `summary.${k} must be a non-negative integer`,
        userMessage: `比对统计字段 ${k} 异常。`,
      });
    }
  }

  const changed_blocks = obj.changed_blocks as number;
  if (changed_blocks > 200) {
    throw new ApiError({
      code: 'comparison_too_large',
      message: 'Comparison changed_blocks exceeds 200 limit',
      userMessage: '文书差异变更块超过 200 处，超出单次比对上限，请缩小文书范围。',
      status: 413,
    });
  }

  return {
    changed_blocks,
    added_lines: obj.added_lines as number,
    removed_lines: obj.removed_lines as number,
    modified_before_lines: obj.modified_before_lines as number,
    modified_after_lines: obj.modified_after_lines as number,
    unchanged_lines: obj.unchanged_lines as number,
  };
}

function validateLines(lines: unknown, kind: string, side: 'before' | 'after'): ComparisonLine[] {
  if (!Array.isArray(lines)) {
    throw new ApiError({
      code: 'invalid_response',
      message: `Hunk ${side}_lines must be an array`,
      userMessage: '比对行列表格式不正确。',
    });
  }

  return lines.map((item, idx) => {
    if (!item || typeof item !== 'object') {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk line ${idx} must be an object`,
        userMessage: '比对行项格式不正确。',
      });
    }
    const lineObj = item as Record<string, unknown>;
    if (!Number.isInteger(lineObj.line_no) || (lineObj.line_no as number) < 1) {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk line ${idx} line_no must be a 1-based integer`,
        userMessage: '比对行号异常（须为大于等于1的整数）。',
      });
    }
    if (typeof lineObj.text !== 'string') {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk line ${idx} text must be a string`,
        userMessage: '比对行文本异常。',
      });
    }
    return {
      line_no: lineObj.line_no as number,
      text: lineObj.text,
    };
  });
}

function validateHunks(hunksData: unknown): ComparisonHunk[] {
  if (!Array.isArray(hunksData)) {
    throw new ApiError({
      code: 'invalid_response',
      message: 'hunks must be an array',
      userMessage: '比对块列表格式不正确。',
    });
  }

  const validKinds: HunkKind[] = ['unchanged', 'modified', 'removed', 'added'];

  return hunksData.map((h, idx) => {
    if (!h || typeof h !== 'object') {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk at index ${idx} must be an object`,
        userMessage: `比对块 #${idx + 1} 格式异常。`,
      });
    }
    const obj = h as Record<string, unknown>;

    const id = typeof obj.id === 'string' && obj.id.trim() ? obj.id.trim() : `block-${idx + 1}`;
    const kind = obj.kind as HunkKind;

    if (!validKinds.includes(kind)) {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk ${id} has invalid kind: ${String(obj.kind)}`,
        userMessage: `比对块 ${id} 类型异常。`,
      });
    }

    const before_lines = validateLines(obj.before_lines, kind, 'before');
    const after_lines = validateLines(obj.after_lines, kind, 'after');

    if (kind === 'added' && before_lines.length > 0) {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk ${id} of kind 'added' must have empty before_lines`,
        userMessage: `新增块 ${id} 前版内容须为空。`,
      });
    }

    if (kind === 'removed' && after_lines.length > 0) {
      throw new ApiError({
        code: 'invalid_response',
        message: `Hunk ${id} of kind 'removed' must have empty after_lines`,
        userMessage: `删除块 ${id} 后版内容须为空。`,
      });
    }

    return {
      id,
      kind,
      before_lines,
      after_lines,
    };
  });
}

export function validateComparisonResponse(
  data: unknown
): DocumentComparisonResponse {
  if (!data || typeof data !== 'object') {
    throw new ApiError({
      code: 'invalid_response',
      message: 'Comparison response must be an object',
      userMessage: '文书比对响应格式不正确。',
    });
  }

  const raw = data as Record<string, unknown>;

  if (raw.comparison_mode !== 'deterministic') {
    throw new ApiError({
      code: 'invalid_response',
      message: `Expected comparison_mode 'deterministic', got '${String(raw.comparison_mode)}'`,
      userMessage: '比对模式不正确（须为确定性比对）。',
    });
  }

  const before = validateSideInfo(raw.before, 'before');
  const after = validateSideInfo(raw.after, 'after');

  if (typeof raw.identical !== 'boolean') {
    throw new ApiError({
      code: 'invalid_response',
      message: 'identical field must be a boolean',
      userMessage: '比对一致性标志异常。',
    });
  }

  const summary = validateSummary(raw.summary);
  const hunks = validateHunks(raw.hunks);

  const changedCount = hunks.filter((h) => h.kind !== 'unchanged').length;
  if (changedCount !== summary.changed_blocks) {
    throw new ApiError({
      code: 'invalid_response',
      message: `changed_blocks count (${summary.changed_blocks}) does not match hunks changed count (${changedCount})`,
      userMessage: '比对变更块数量与详情不一致。',
    });
  }

  const notice = typeof raw.notice === 'string' ? raw.notice.trim() : '';

  return {
    comparison_mode: 'deterministic',
    before,
    after,
    identical: raw.identical,
    summary,
    hunks,
    notice,
  };
}

export async function compareDocuments(
  payload: DocumentComparisonRequest,
  signal?: AbortSignal
): Promise<DocumentComparisonResponse> {
  const body = validateComparisonRequest(payload);

  const res = await safeFetch('/api/tools/documents/compare', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok) {
    if (res.status === 413) {
      let errData: any;
      try {
        errData = await res.json();
      } catch {
        errData = null;
      }
      throw new ApiError({
        code: 'comparison_too_large',
        message: errData?.message || 'Comparison changed_blocks exceeds 200 limit',
        userMessage:
          errData?.userMessage ||
          '文书差异变更块超过 200 处，超出单次比对上限，请缩小文书范围。',
        status: 413,
      });
    }

    const err = await responseError(res);
    throw err;
  }

  let data: unknown;
  try {
    data = await res.json();
  } catch {
    throw new ApiError({
      code: 'invalid_response',
      message: 'Failed to parse JSON response from /api/tools/documents/compare',
      userMessage: '文书比对响应解析失败。',
    });
  }

  return validateComparisonResponse(data);
}

export function formatComparisonReportAsText(
  res: DocumentComparisonResponse
): string {
  const lines: string[] = [];
  lines.push('【文书版本对比报告】');
  lines.push(`导出时间：${new Date().toLocaleString('zh-CN')}`);
  if (res.notice) {
    lines.push(`提示：${res.notice}`);
  }
  lines.push('');
  lines.push('--- 版本来源信息 ---');
  lines.push(`前版名称：${res.before.name}`);
  lines.push(
    `前版来源：${res.before.origin === 'confirmed_attachment' ? '案件确认附件' : '粘贴文本'}`
  );
  if (res.before.attachment_id) {
    lines.push(`前版附件ID：${res.before.attachment_id}`);
  }
  lines.push(`前版统计：${res.before.line_count} 行，${res.before.char_count} 字`);
  lines.push('');
  lines.push(`后版名称：${res.after.name}`);
  lines.push(
    `后版来源：${res.after.origin === 'confirmed_attachment' ? '案件确认附件' : '粘贴文本'}`
  );
  if (res.after.attachment_id) {
    lines.push(`后版附件ID：${res.after.attachment_id}`);
  }
  lines.push(`后版统计：${res.after.line_count} 行，${res.after.char_count} 字`);
  lines.push('');
  lines.push('--- 对比摘要 ---');
  if (res.identical) {
    lines.push('两个版本的文字一致');
    lines.push(`行数统计：共 ${res.summary.unchanged_lines} 行，未发生增删改`);
  } else {
    lines.push(`比对结论：存在差异（共 ${res.summary.changed_blocks} 处变更块）`);
    lines.push(
      `行数统计：新增 ${res.summary.added_lines} 行，删除 ${res.summary.removed_lines} 行，修改前 ${res.summary.modified_before_lines} 行 / 修改后 ${res.summary.modified_after_lines} 行，未变 ${res.summary.unchanged_lines} 行`
    );
  }
  lines.push('');
  lines.push('--- 对比详情 ---');
  for (const hunk of res.hunks) {
    if (hunk.kind === 'unchanged') {
      lines.push(`[未变块 #${hunk.id}]`);
      for (let i = 0; i < hunk.before_lines.length; i++) {
        const bLine = hunk.before_lines[i];
        if (!bLine) continue;
        const aLine = hunk.after_lines[i];
        lines.push(
          `  前 ${bLine.line_no} | 后 ${aLine ? aLine.line_no : bLine.line_no}: ${bLine.text}`
        );
      }
    } else if (hunk.kind === 'added') {
      lines.push(`[+ 新增块 #${hunk.id}]`);
      for (const line of hunk.after_lines) {
        lines.push(`  + 后版 行 ${line.line_no}: ${line.text}`);
      }
    } else if (hunk.kind === 'removed') {
      lines.push(`[- 删除块 #${hunk.id}]`);
      for (const line of hunk.before_lines) {
        lines.push(`  - 前版 行 ${line.line_no}: ${line.text}`);
      }
    } else if (hunk.kind === 'modified') {
      lines.push(`[~ 修改块 #${hunk.id}]`);
      lines.push('  -- 前版原文:');
      for (const line of hunk.before_lines) {
        lines.push(`     前版 行 ${line.line_no}: ${line.text}`);
      }
      lines.push('  ++ 后版修改:');
      for (const line of hunk.after_lines) {
        lines.push(`     后版 行 ${line.line_no}: ${line.text}`);
      }
    }
    lines.push('');
  }
  return lines.join('\n');
}
