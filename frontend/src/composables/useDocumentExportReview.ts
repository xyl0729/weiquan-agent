import { computed, reactive, ref, watch } from 'vue';

export type ExportReviewKey = 'missing' | 'facts' | 'amounts' | 'commitments';
export type ExportReviewChecks = Record<ExportReviewKey, boolean>;
export type ExportReviewMode = 'communication' | 'document';
export interface ExportReviewContent {
  title: string;
  body: string;
  missingFields?: string[];
  requiredBeforeSend?: string[];
}

const MISSING_PLACEHOLDER_RE = /【[^】\n]*(?:待填|待补|待确认|待核实|请填|填写|此处填)[^】\n]*】|【(?:姓名|日期|时间|金额|账号|账户|电话|手机号|联系方式|地址|住址|公司名称|单位名称|对方名称|名称|签名|落款|订单号|合同编号|身份证号|银行卡号|车牌号|房号|楼栋号|门牌号|xxx|XXX|\.\.\.|…)】|\[[^\]\n]*(?:待填|待补|待确认|请填|填写|姓名|日期|时间|金额|电话|地址|单位|公司|落款|签名)[^\]\n]*\]|_{3,}/g;
const FACTS_UNCERTAIN_RE = /待核实|待确认|待核对|未核实|未确定|尚需核|有争议|无法确认|(?:还没|还未|尚未|未|没有)(?:确认|约定)|(?:未|没)定/;
const AMOUNTS_RE = /(?:(?:\d+(?:[,，]\d{3})*(?:\.\d+)?|[零一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]+)\s*[元圆])|(?:\d+(?:[,，]\d{3})*(?:\.\d+)?\s*(?:[万千]|块(?:钱)?|美元|USD))|(?:[一二两三四五六七八九十百壹贰叁肆伍陆柒捌玖拾佰]+\s*[万千])|(?:(?:[二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]+|[一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟][十百千万亿零二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]+)\s*块)|(?:[一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]+块钱)|(?:(?:[￥¥$]|USD)\s*\d+(?:[,，]\d{3})*(?:\.\d+)?)|(?:[￥¥]\s*[零一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]+)|(?:\d+(?:\.\d+)?\s*[%％])|(?:百分之[零一二两三四五六七八九十百\d])|(?:(?:[一二三四五六七八九十]+|\d+(?:\.\d+)?)\s*折)|人民币|金额|价款/;
const COMMITMENTS_RE = /认责|承认.{0,8}责任|承担.{0,8}责任|免除.{0,8}责任|免责|放弃|和解|谅解|不再追究|撤诉|撤回|起诉|诉讼|承诺|保证.{0,10}(?:支付|付款|赔偿|履行|退款|退费|不再)|同意.{0,10}(?:支付|付款|赔偿|承担|结清|签署|更换|维修|退款|退费|扣除|扣款|解除|延期|展期|折抵|抵扣|减免|分期|调解)|(?:我|本人)(?:已|已经|将|会|愿意|同意|确认)(?:向.{0,20})?(?:支付|付款|赔偿|授权|签署|退款|退费|扣除|解除|延期|撤回|谅解)/;

export function buildCaseSourceText(
  turns: ReadonlyArray<{ user_message?: string | null }> = [],
  caseFacts?: ReadonlyArray<{ label: string; value: string }> | null,
): string {
  const parts: string[] = [];
  const messages = turns
    .map(item => item.user_message?.trim() ?? '')
    .filter(Boolean);
  if (messages.length === 1) {
    parts.push(messages[0]!);
  } else if (messages.length > 1) {
    parts.push(messages.map((msg, i) => `第${i + 1}轮陈述：${msg}`).join('\n'));
  }
  const facts = (caseFacts ?? [])
    .filter(fact => fact.label?.trim() && fact.value?.trim())
    .map(fact => `${fact.label}：${fact.value}`)
    .join('\n');
  if (facts) {
    parts.push(`咨询中整理的事实要点（并非原始证据，仍须核实）：\n${facts}`);
  }
  return parts.join('\n\n');
}

export function documentReviewItems(content: ExportReviewContent) {
  const text = `${content.title}\n${content.body}`;
  const lines = [...new Set(text.split('\n').map(line => line.trim()).filter(Boolean))];
  return {
    missing: [...new Set([...(content.missingFields ?? []), ...(text.match(MISSING_PLACEHOLDER_RE) ?? [])])],
    facts: [...new Set([...(content.requiredBeforeSend ?? []), ...lines.filter(line => FACTS_UNCERTAIN_RE.test(line))])],
    amounts: lines.filter(line => AMOUNTS_RE.test(line)),
    // Excerpts only: denial or attribution must stay intact, not be classified as assent.
    commitments: lines.filter(line => COMMITMENTS_RE.test(line)),
  };
}

export function needsExportCheck(mode: ExportReviewMode, key: ExportReviewKey, hasEntries: boolean) {
  if (mode === 'communication') return hasEntries && (key === 'missing' || key === 'amounts' || key === 'commitments');
  return key === 'facts' || hasEntries;
}

export const DOCUMENT_EXPORT_REVIEW_NOTICE = '使用前核对提示：本文件为草稿，复制、保存或导出不代表事实已核实或律师审查通过。使用前须补齐待填信息，确认事实来源、金额及本人意愿；涉及认责、放弃权利、和解或诉讼策略，请联系律师复核，可拨打12348咨询当地公共法律服务。';

export function useDocumentExportReview(snapshot: () => unknown[], content: () => ExportReviewContent, mode: ExportReviewMode | (() => ExportReviewMode) = 'document') {
  const checks = reactive<ExportReviewChecks>({ missing: false, facts: false, amounts: false, commitments: false });
  const message = ref('');
  const requested = ref(0);
  const items = computed(() => documentReviewItems(content()));
  const requiredKeys = computed(() => {
    const currentMode = typeof mode === 'function' ? mode() : mode;
    return (Object.keys(checks) as ExportReviewKey[]).filter(key =>
      needsExportCheck(currentMode, key, items.value[key].length > 0));
  });
  const confirmed = computed(() => requiredKeys.value.every(key => checks[key]));

  watch(snapshot, () => {
    for (const key of Object.keys(checks) as ExportReviewKey[]) checks[key] = false;
    message.value = '';
    requested.value = 0;
  }, { flush: 'sync', deep: true });

  function requireConfirmation() {
    if (confirmed.value) return true;
    requested.value += 1;
    message.value = '请核对以下与当前草稿有关的内容，再次点击复制或导出。勾选不代表专业审查通过。';
    return false;
  }

  function setCheck(key: ExportReviewKey, value: boolean) {
    checks[key] = value;
    message.value = '';
  }

  return { checks, confirmed, requested, message, requireConfirmation, setCheck };
}
