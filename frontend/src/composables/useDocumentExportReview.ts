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

export function documentReviewItems(content: ExportReviewContent) {
  const text = `${content.title}\n${content.body}`;
  const lines = [...new Set(text.split('\n').map(line => line.trim()).filter(Boolean))];
  return {
    missing: [...new Set([...(content.missingFields ?? []), ...(text.match(/【[^】\n]*(?:待填|待补|待确认)[^】\n]*】/g) ?? [])])],
    facts: [...new Set([...(content.requiredBeforeSend ?? []), ...lines.filter(line => /待核实|待确认|待核对|未核实|未确定|尚需核|有争议|无法确认|(?:还没|还未|尚未|未|没有)(?:确认|约定)|(?:未|没)定/.test(line))])],
    amounts: lines.filter(line => /[元圆￥¥%％]|人民币|金额|价款|百分之|[一二三四五六七八九十\d]折/.test(line)),
    // Excerpts only: denial or attribution must stay intact, not be classified as assent.
    commitments: lines.filter(line => /认责|承认.{0,8}责任|承担.{0,8}责任|放弃|和解|撤诉|起诉|诉讼|承诺|保证.{0,10}(?:支付|付款|赔偿|履行)|同意.{0,10}(?:支付|付款|赔偿|承担|结清|签署|更换|维修)|(?:我|本人)(?:已|已经|将|会|愿意|同意|确认)(?:向.{0,20})?(?:支付|付款|赔偿|授权|签署)/.test(line)),
  };
}

export function needsExportCheck(mode: ExportReviewMode, key: ExportReviewKey, hasEntries: boolean) {
  if (mode === 'communication') return hasEntries && (key === 'amounts' || key === 'commitments');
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
