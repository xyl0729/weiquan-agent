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
 * 确定性对方案摘要进行去重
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
