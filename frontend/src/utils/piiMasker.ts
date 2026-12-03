const replacements = {
  idCard: '[已打码身份证号]',
  bankCard: '[已打码银行卡号]',
  phone: '[已打码手机号]',
  email: '[已打码邮箱]',
};
type PiiKind = keyof typeof replacements;
type MaskCounts = Record<PiiKind | 'total', number>;

const identityNumber = /(?<![A-Za-z0-9])[0-9]{17}[0-9Xx](?![A-Za-z0-9])/g;
const emailAddress = /(?<![A-Za-z0-9.!#$%&'*+/=?^_`{|}~@-])[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}(?![A-Za-z0-9_@-]|\.[A-Za-z0-9])/g;
const dateTime = /(?<![0-9])(?:19|20)[0-9]{2}[-/.][01]?[0-9][-/.][0-3]?[0-9](?:[ T][0-2]?[0-9](?::[0-5][0-9]){1,2})?(?![0-9])/g;
const spaces = String.raw` \t\u00a0\u3000`;
const dashes = String.raw`\-‐‑–－−`;
const separator = `[${spaces}${dashes}]`;
const wordEnd = '(?![A-Za-z0-9])';
const phoneDigits = `1[3-9][0-9]${separator}?[0-9]{4}${separator}?[0-9]{4}`;
const groupedCard = `[0-9]{4}(?:${separator}[0-9]{4}){3}(?:[${dashes}][0-9]{1,3}|[${spaces}](?!${phoneDigits}${wordEnd})[0-9]{1,3})?`;
const wordStart = '(?<![A-Za-z0-9])';
const numericCandidate = new RegExp(
  `(?:(?:[+＋]86${separator}?|${wordStart})(${phoneDigits})|${wordStart}(${groupedCard}|[0-9]{16,19}))${wordEnd}`, 'g',
);
const numericMask = '\uE000';
const joinedNumberBefore = new RegExp(`[0-9Xx${numericMask}][${dashes}]$`);
const joinedNumberAfter = new RegExp(`^[${dashes}][0-9${numericMask}]`);
const idLabel = /(?:身份证|证件)(?:号码|号)?$/;
const cardLabel = /(?:银行卡|储蓄卡|借记卡|信用卡|收款卡|付款卡)(?:号码|卡号|号)?$/;
const labelTail = /[\s:：#=【】（）()「」『』\[\]]*(?:(?:为|是|如下(?:所示)?|见下(?:文|方|列)?)[\s:：#=【】（）()「」『』\[\]]*)?/;
const labelEnd = new RegExp(`${labelTail.source}$`);
const orderLabel = /(?:订单|订购|运单|快递|物流|\b(?:order|tracking|shipment))/;
const numberLabel = /(?:\s*(?:编号|单号|号码|号|ID|No\.?))?/;
const businessPrefix = new RegExp(
  `(?:(?:${orderLabel.source}|交易|支付|流水|合同|凭证|发票|票据|商品|案件|工单|证据|单据|\\b(?:invoice|reference))${numberLabel.source}` +
  `|编号|单号|金额|价款|总价|付款|支付|退款|押金|赔偿|比例|日期|时间|人民币|¥|￥|RMB|CNY|万元|元|美元|[%％]|[0-9${numericMask}][.．])$`, 'i',
);
const businessSuffix = new RegExp(
  String.raw`^(?:\s*(?:万?元|美元|人民币|[%％]|年|月|日|点|小时|分钟|秒)|[.．][0-9${numericMask}])`,
);
const orderItem = `(?=[A-Za-z0-9${dashes}]*[0-9])[A-Za-z0-9]+(?:[${dashes}][A-Za-z0-9]+)*${wordEnd}`;
const orderList = new RegExp(
  String.raw`${orderLabel.source}${numberLabel.source}${labelTail.source}${orderItem}(?:(?:\s*[、,，/和及与]\s*|\s+)${orderItem})*`, 'gi',
);
const idWeights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2];

function validId(value: string): boolean {
  const year = Number(value.slice(6, 10));
  const month = Number(value.slice(10, 12));
  const day = Number(value.slice(12, 14));
  if (value[0] === '0' || year < 1800 || year > 2099) return false;
  const birthday = new Date(Date.UTC(year, month - 1, day));
  if (birthday.getUTCMonth() !== month - 1 || birthday.getUTCDate() !== day) return false;
  const checksum = idWeights.reduce((sum, weight, index) => sum + weight * Number(value[index]), 0);
  return value.charAt(17).toUpperCase() === '10X98765432'[checksum % 11];
}

function validBankCard(value: string): boolean {
  if (!/^[1-9][0-9]{15,18}$/.test(value) || new Set(value).size === 1) return false;
  let sum = 0;
  for (let index = value.length - 1; index >= 0; index--) {
    const digit = Number(value[index]);
    const weighted = (value.length - 1 - index) % 2 ? digit * 2 : digit;
    sum += weighted > 9 ? weighted - 9 : weighted;
  }
  return sum % 10 === 0;
}

function maskPass(text: string, counts: MaskCounts): string {
  const normalized = text
    .replace(/[０-９Ｘｘ]/g, char => String.fromCharCode(char.charCodeAt(0) - 65248))
    .replace(/\[已打码(?:身份证号|银行卡号|手机号|邮箱)\]/g, value =>
      (value === replacements.email ? '\uE001' : numericMask).repeat(value.length));
  const edits: Array<{ start: number; end: number; kind: PiiKind }> = [];
  // A business list carries its label across separators until ordinary text or a new label begins.
  const orderLists = Array.from(normalized.matchAll(orderList), match => [match.index, match.index + match[0].length] as const);
  const prefixAt = (start: number) => normalized.slice(Math.max(0, start - 40), start).replace(labelEnd, '');
  const isBusinessValue = (prefix: string, start: number, end: number) =>
    businessPrefix.test(prefix) || businessSuffix.test(normalized.slice(end)) ||
    orderLists.some(([low, high]) => low <= start && end <= high);

  // Keep offsets in the original text while excluding spans from numeric matching.
  const numericText = normalized
    .replace(emailAddress, (value: string, start: number) => {
      edits.push({ start, end: start + value.length, kind: 'email' });
      return ':'.repeat(value.length);
    })
    .replace(dateTime, value => ':'.repeat(value.length))
    .replace(identityNumber, (value: string, start: number) => {
      if (!validId(value)) return value;
      const end = start + value.length;
      const prefix = prefixAt(start);
      if (idLabel.test(prefix) || cardLabel.test(prefix) || !isBusinessValue(prefix, start, end)) {
        edits.push({ start, end, kind: 'idCard' });
      }
      return ':'.repeat(value.length);
    });

  for (const match of numericText.matchAll(numericCandidate)) {
    const start = match.index;
    const end = start + match[0].length;
    if (joinedNumberBefore.test(normalized.slice(start - 2, start)) || joinedNumberAfter.test(normalized.slice(end))) continue;
    const prefix = prefixAt(start);
    const explicitCard = cardLabel.test(prefix);
    if (idLabel.test(prefix) || (!explicitCard && isBusinessValue(prefix, start, end))) continue;

    if (match[1] && !explicitCard) {
      edits.push({ start, end, kind: 'phone' });
    } else if (match[2] && validBankCard(match[2].replace(/[^0-9]/g, ''))) {
      edits.push({ start, end, kind: 'bankCard' });
    }
  }

  if (!edits.length) return text;
  const parts: string[] = [];
  let cursor = 0;
  for (const { start, end, kind } of edits.sort((a, b) => a.start - b.start)) {
    parts.push(text.slice(cursor, start), replacements[kind]);
    cursor = end;
    counts[kind]++;
    counts.total++;
  }
  parts.push(text.slice(cursor));
  return parts.join('');
}

export function maskPii(text: string) {
  const counts: MaskCounts = { idCard: 0, bankCard: 0, phone: 0, email: 0, total: 0 };
  let maskedText = text;
  let previous: string;
  // Replacing a value can expose an adjacent email boundary. Each edit removes a number or an @.
  do {
    previous = maskedText;
    maskedText = maskPass(previous, counts);
  } while (maskedText !== previous);
  return { maskedText, changed: counts.total > 0, counts };
}

export function formatPiiMaskSummary(counts: MaskCounts): string {
  if (!counts.total) return '未检测到常见手机号、身份证号、银行卡号或邮箱';
  const labels: Array<[PiiKind, string]> = [
    ['phone', '手机号'], ['idCard', '身份证'], ['bankCard', '银行卡'], ['email', '邮箱'],
  ];
  return `已本地打码：${labels.filter(([kind]) => counts[kind] > 0)
    .map(([kind, label]) => `${label} ${counts[kind]}`).join('、')}`;
}
