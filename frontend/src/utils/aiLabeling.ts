export const AI_DISCLOSURE = '本内容由 AI 辅助生成，请核对后使用。';
export const AI_PRODUCER = '维权咨询助手';

const CONTENT_ID = /^内容标识 ID：(AIGC-[a-f0-9]{16})\s*$/m;
const DISCLOSURE = /^(?:本内容由 AI 辅助生成，请核对后使用。|【说明】本分析报告由AI辅助生成[，。].*|【提示】本草稿由AI根据输入事实起草[，。].*|【免责提示】本报告由AI核对生成[，。].*|声明：本(?:审阅分析由AI辅助工具|审查意见由AI辅助分析)生成[，。].*)$/m;

function contentId(text: string): string {
  // FNV-1a 64, over UTF-8, gives a stable identifier for repeat exports.
  let hash = 14695981039346656037n;
  for (const byte of new TextEncoder().encode(text.replace(/\r\n?/g, '\n'))) {
    hash = BigInt.asUintN(64, (hash ^ BigInt(byte)) * 1099511628211n);
  }
  return `AIGC-${hash.toString(16).padStart(16, '0')}`;
}

export function aiMetadata(text: string, basis = text) {
  return {
    id: text.match(CONTENT_ID)?.[1] ?? contentId(basis),
    label: AI_DISCLOSURE,
    producer: AI_PRODUCER,
    generated: true,
  };
}

export function labelAiText(text: string, basis = text): string {
  const hasDisclosure = DISCLOSURE.test(text);
  const hasId = CONTENT_ID.test(text);
  if (!text.trim() || (hasDisclosure && hasId)) return text;
  const { id, label } = aiMetadata(text, basis);
  return [text, hasDisclosure ? '' : label, hasId ? '' : `内容标识 ID：${id}`].filter(Boolean).join('\n\n');
}

export function isAiDraft(body: string, notice = ''): boolean {
  return DISCLOSURE.test(body) || /^【起草方式】AI智能起草/m.test(`${body}\n${notice}`);
}

export function isAiConsultation(response?: { degraded?: boolean; usage?: { provider: string } } | null): boolean {
  const provider = response?.usage?.provider;
  return Boolean(provider && !['fake', 'local'].includes(provider) && !response?.degraded);
}
