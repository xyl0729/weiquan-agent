/**
 * Derives a legally accurate action verb from a statutory time limit label
 * instead of hardcoding "申请仲裁" across non-labor disputes.
 */
export function resolveDeadlineVerb(label?: string | null): string {
  const text = (label || '').trim();
  if (!text) return '采取法律行动';
  if (text.includes('仲裁')) return '申请仲裁';
  if (text.includes('起诉') || text.includes('诉讼')) return '提起诉讼';
  if (text.includes('复议')) return '申请复议';
  if (text.includes('投诉') || text.includes('举报')) return '提交投诉';
  if (text.includes('撤销')) return '行使撤销权';
  if (text.includes('异议')) return '提出异议';
  if (text.includes('申请')) return '提出申请';
  return '采取法律行动';
}
