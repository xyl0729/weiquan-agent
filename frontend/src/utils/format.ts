/**
 * 法律引用格式化
 * 将 "劳动争议调解仲裁法.第二十七条" 格式化为 "《劳动争议调解仲裁法》第二十七条"
 */
export function formatLegalRef(ref: string | null | undefined): string {
  if (!ref) return "";
  const dotIndex = ref.indexOf(".");
  if (dotIndex === -1) {
    return ref.startsWith("《") ? ref : `《${ref}》`;
  }
  const lawName = ref.slice(0, dotIndex);
  const articleNo = ref.slice(dotIndex + 1);
  return `《${lawName}》${articleNo}`;
}

/**
 * 确定性方案摘要进行去重
 * 当 summary 与 verdict.label / verdict.key_point 完全重复，或属于确定性的规则降级模板
 * （例如 "依据当前已确认事实，规则结果为“...” + key_point）且已被标题/要点完整表达时，
 * 省略重复部分；若包含真实新增模型意见，则保留新增部分。
 */
export function deduplicatePlanSummary(
  summary: string | null | undefined,
  verdict?: { label?: string | null; key_point?: string | null } | null
): string {
  if (!summary) return "";
  const s = summary.trim();
  if (!s) return "";

  if (!verdict) return s;

  const label = (verdict.label || "").trim();
  const keyPoint = (verdict.key_point || "").trim();

  // 1. 完全相同
  if (s === label || s === keyPoint) {
    return "";
  }

  // Only strip the exact rule-generated prefix for the displayed title.
  // Ordinary prose can share a prefix while expressing a different condition.
  const prefixes = label ? [
    `依据当前已确认事实，规则结果为“${label}”。`,
    `依据当前已确认事实，规则结果为"${label}"。`,
  ] : [];
  const prefix = prefixes.find(value => s.startsWith(value));
  if (!prefix) return s;
  let remaining = s.slice(prefix.length).trim();
  if (remaining === keyPoint) return '';
  // A full sentence boundary is essential; never remove a partial proposition.
  if (keyPoint && /[。！？.!?]$/.test(keyPoint) && remaining.startsWith(keyPoint)) {
    remaining = remaining.slice(keyPoint.length).trim();
  }
  return remaining;
}

export interface SafeInlineToken {
  type: 'text' | 'bold' | 'br';
  text?: string;
}

export type SafeBlock =
  | {
      type: 'paragraph';
      isHeading?: boolean;
      inlines: SafeInlineToken[];
    }
  | {
      type: 'ordered-list';
      items: {
        number: string;
        inlines: SafeInlineToken[];
      }[];
    }
  | {
      type: 'unordered-list';
      items: {
        inlines: SafeInlineToken[];
      }[];
    };

/**
 * 安全解析行内 Markdown 标记（支持 **粗体**、__粗体__、换行）。
 * 恶意标签（如 <img onerror...> 或 <script>）原样输出为普通文本 token，
 * 依靠 Vue 模板的文本插值转义，绝对不进行 HTML 解析或注入。
 */
export function parseInlineTokens(text: string): SafeInlineToken[] {
  if (!text) return [];

  const lines = text.split('\n');
  const tokens: SafeInlineToken[] = [];

  for (let l = 0; l < lines.length; l++) {
    if (l > 0) {
      tokens.push({ type: 'br' });
    }
    const line = lines[l] ?? '';
    if (!line) continue;

    // Match **bold** or __bold__ non-greedily
    const boldRegex = /(\*\*|__)(.+?)\1/g;
    let lastIndex = 0;
    let match: RegExpExecArray | null;

    while ((match = boldRegex.exec(line)) !== null) {
      if (match.index > lastIndex) {
        tokens.push({
          type: 'text',
          text: line.slice(lastIndex, match.index),
        });
      }
      tokens.push({
        type: 'bold',
        text: match[2] ?? '',
      });
      lastIndex = match.index + match[0].length;
    }

    if (lastIndex < line.length) {
      tokens.push({
        type: 'text',
        text: line.slice(lastIndex),
      });
    }
  }

  return tokens;
}

/**
 * 安全解析模型回复文本为结构化区块（段落、列表、独立标题行）。
 * 禁止 v-html / innerHTML，所有文本节点均通过 Vue 纯文本插值渲染。
 */
export function parseSafeMarkdown(raw: string | null | undefined): SafeBlock[] {
  if (!raw) return [];
  const text = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim();
  if (!text) return [];

  const rawLines = text.split('\n');
  const blocks: SafeBlock[] = [];
  let currentBlock: SafeBlock | null = null;

  for (let i = 0; i < rawLines.length; i++) {
    const line = rawLines[i] ?? '';
    const trimmed = line.trim();

    // 空行：作为段落/区块分界
    if (!trimmed) {
      if (currentBlock) {
        blocks.push(currentBlock);
        currentBlock = null;
      }
      continue;
    }

    // 有序列表判断：例如 "1. " 或 "1、"，避免将小数或日期（如 1.5、2026.10.28）误认为有序列表
    const orderedMatch = trimmed.match(/^(\d{1,9})(?:\.\s+|、\s*)(.*)$/);
    if (orderedMatch) {
      const num = orderedMatch[1] ?? '1';
      const itemContent = orderedMatch[2] ?? '';
      if (currentBlock && currentBlock.type === 'ordered-list') {
        currentBlock.items.push({
          number: num,
          inlines: parseInlineTokens(itemContent),
        });
      } else {
        if (currentBlock) blocks.push(currentBlock);
        currentBlock = {
          type: 'ordered-list',
          items: [
            {
              number: num,
              inlines: parseInlineTokens(itemContent),
            },
          ],
        };
      }
      continue;
    }

    // 无序列表判断：例如 "- " 或 "* " 或 "• "
    const bulletMatch = trimmed.match(/^[-*•]\s+(.*)$/);
    if (bulletMatch) {
      const itemContent = bulletMatch[1] ?? '';
      if (currentBlock && currentBlock.type === 'unordered-list') {
        currentBlock.items.push({
          inlines: parseInlineTokens(itemContent),
        });
      } else {
        if (currentBlock) blocks.push(currentBlock);
        currentBlock = {
          type: 'unordered-list',
          items: [
            {
              inlines: parseInlineTokens(itemContent),
            },
          ],
        };
      }
      continue;
    }

    // Markdown 标题语法：例如 "### 标题"
    const headingMatch = trimmed.match(/^#{1,6}\s+(.*)$/);
    if (headingMatch) {
      if (currentBlock) blocks.push(currentBlock);
      blocks.push({
        type: 'paragraph',
        isHeading: true,
        inlines: parseInlineTokens(headingMatch[1] ?? ''),
      });
      currentBlock = null;
      continue;
    }

    // 独立一整行的粗体标题：例如 "**关于宠物买卖与健康纠纷**"
    const isIsolatedBold = /^\*\*[^*]+?\*\*$/.test(trimmed) || /^__[^\_]+?__$/.test(trimmed);
    if (isIsolatedBold) {
      if (currentBlock) blocks.push(currentBlock);
      blocks.push({
        type: 'paragraph',
        isHeading: true,
        inlines: parseInlineTokens(trimmed),
      });
      currentBlock = null;
      continue;
    }

    // 列表多行续写处理（缩进延续到上一列表项）
    if (currentBlock && (currentBlock.type === 'ordered-list' || currentBlock.type === 'unordered-list') && (line.startsWith('  ') || line.startsWith('\t'))) {
      const lastItem = currentBlock.items[currentBlock.items.length - 1];
      if (lastItem) {
        lastItem.inlines.push({ type: 'br' }, ...parseInlineTokens(trimmed));
        continue;
      }
    }

    // 普通段落中的换行与续写
    if (currentBlock && currentBlock.type === 'paragraph' && !currentBlock.isHeading) {
      currentBlock.inlines.push({ type: 'br' }, ...parseInlineTokens(trimmed));
    } else {
      if (currentBlock) blocks.push(currentBlock);
      currentBlock = {
        type: 'paragraph',
        inlines: parseInlineTokens(trimmed),
      };
    }
  }

  if (currentBlock) {
    blocks.push(currentBlock);
  }

  return blocks;
}
