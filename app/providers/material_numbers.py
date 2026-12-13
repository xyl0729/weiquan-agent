"""Conservative, typed numeric anchors for material prose (never edits quotes)."""
import re
import unicodedata
from decimal import Decimal

_CHINESE = '零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億'
_ANCHORS = re.compile(r'[+\-−]?\d+(?:[.,:/-]\d+)*|[' + _CHINESE + r']+(?:块钱|块|元|年|月|日|天|倍|%)|[零〇一二三四五六七八九两壹贰叁肆伍陆柒捌玖][' + _CHINESE + r']*[十百千万亿拾佰仟萬億][' + _CHINESE + r']*')

_LABEL_UNIT = r'(?:个月|工作日|人民币|美元|欧元|港元|日元|英镑|澳元|加元|新加坡元|USD|EUR|HKD|JPY|CNY|RMB|万元|千元|亿元|元|块钱|块|天|日|月|年|小时|分钟|倍|%|万|千|亿|[¥￥$€£])'
_LABEL = re.compile(r'(^|[\n:;：；！？!?])\s*[1-9](?:[、)]|\.(?!\d))[ \t]*(?=[^\d\s])(?!' + _LABEL_UNIT + ')', re.M)
_LINE_LABEL = re.compile(r'(^|\n)[ \t]*(?:[1-9][、)]|\([1-9]\))[ \t]*(?=[^\d\s])(?!' + _LABEL_UNIT + ')')
_PAIRED_LABEL = re.compile(r'(^|[\n;；])[ \t]*\([1-9]\)[ \t]*(?=[^\s])(?!' + _LABEL_UNIT + ')')
_DATE = re.compile(r'(?<!\d)(\d{4})(?:年|[-/.])(\d{1,2})(?:月|[-/.])(\d{1,2})(?:日|号)?(?!\d)')
_MONTH_DAY = re.compile(r'(?<!\d)(\d{1,2})月(\d{1,2})(?:日|号)')
_NUMBER = r'[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_YUAN_SUFFIX = re.compile(r'(' + _NUMBER + r')\s*yuan(?![A-Za-z])', re.I)
_QUANTITY = re.compile(r'(' + _NUMBER + r')\s*(个月|工作日|人民币|美元|欧元|港元|日元|英镑|澳元|加元|新加坡元|USD|EUR|HKD|JPY|CNY|RMB|元|块钱|块|天|日|月|年|小时|分钟|倍|%|万元|千元|亿元|万|千|亿)')
_END = r'(?!\d|[.,]\d|[/年月日天%倍万千亿])'
_MONEY_PREFIX = re.compile(r'([¥￥$€£]|人民币|USD|EUR|HKD|JPY|CNY|RMB)\s*(' + _NUMBER + r')' + _END)
_MONEY_CONTEXT = re.compile(r'(?:付了|支付了?|转账|押金|房租|工资|退款|金额)\s*(' + _NUMBER + r')' + _END)
_FEE_CONTEXT = re.compile(r'代烧费\s*(' + _NUMBER + r')' + _END + r'(?=\s*(?:[，,。;；、”"]|$))')
_UNITS = {'块钱': '元', '块': '元', '人民币': '元', '日': '天', '个月': '月',
          'USD': '美元', 'EUR': '欧元', 'HKD': '港元', 'JPY': '日元', 'CNY': '元', 'RMB': '元',
          '¥': '元', '￥': '元', '$': '美元符号', '€': '欧元', '£': '英镑'}


def material_locators(sources, references=None):
    """Include the outbound alias only for the material actually in scope."""
    return [
        (label, paragraph.index)
        for index, source in enumerate(sources, 1)
        for paragraph in source.paragraphs
        if references is None or (source.source_id, paragraph.index) in references
        for label in (source.source_id, source.name, f'材料{index}')
    ]


def numeric_anchors(text: str, *, locators=()) -> set[str]:
    # Only server-verified source names/IDs and paragraph numbers are metadata.
    # Do not consume a longer identifier or an adjacent financial quantity.
    for label, paragraph in sorted(set(locators), key=lambda item: len(item[0]), reverse=True):
        if any(pattern.search(label) for pattern in (_QUANTITY, _MONEY_PREFIX, _MONEY_CONTEXT, _DATE, _MONTH_DAY)):
            continue
        text = re.sub(r'(?<![A-Za-z0-9_-])' + re.escape(label)
                      + r'(?![A-Za-z0-9_-]|' + _LABEL_UNIT + r')'
                      + rf'(?:第{paragraph}段(?![0-9]))?', '所引材料', text)
    text = _LABEL.sub(r'\1', unicodedata.normalize('NFKC', text))
    text = _PAIRED_LABEL.sub(r'\1', text)
    text = _LINE_LABEL.sub(r'\1', text)
    text = re.sub(r'(?<!提)前一[日天]', '前日', text)
    # Calendar identity is reviewed against sources, not a duration of one day.
    # Keep "合同一日内" as a duration; never change the displayed/reviewed text.
    text = re.sub(r'(?<!合)同一[日天]', '同日', text)
    anchors = set()

    def date(match):
        # Keep the entire date together; never authorize recombined components.
        anchors.add('date:' + '-'.join(str(int(v)) for v in match.groups()))
        if len(match.groups()) == 3:
            anchors.add('date:' + '-'.join(str(int(v)) for v in match.groups()[1:]))
        return ' ' * len(match.group())

    text = _DATE.sub(date, text)
    text = _MONTH_DAY.sub(date, text)

    def quantity(match):
        value = Decimal(match[1].replace(',', '').replace('−', '-'))
        unit = _UNITS.get(match[2], match[2])
        # No scaling or arithmetic: 万元 stays distinct from 元.
        anchors.add(f'{unit}:{value.normalize():f}')
        if unit == '元':
            anchors.add(f'literal:{value.normalize():f}')
        return ' ' * len(match.group())

    text = _QUANTITY.sub(quantity, text)

    def money(match):
        value = Decimal(match[1].replace(',', '').replace('−', '-'))
        anchors.update((f'元:{value.normalize():f}', f'literal:{value.normalize():f}'))
        return ' ' * len(match.group())

    def prefixed_money(match):
        value = Decimal(match[2].replace(',', '').replace('−', '-'))
        unit = _UNITS[match[1]]
        anchors.add(f'{unit}:{value.normalize():f}')
        if unit == '元':
            anchors.add(f'literal:{value.normalize():f}')
        return ' ' * len(match.group())

    text = _MONEY_PREFIX.sub(prefixed_money, text)
    text = _YUAN_SUFFIX.sub(money, text)
    text = _MONEY_CONTEXT.sub(money, text)
    text = _FEE_CONTEXT.sub(money, text)
    # Unrecognized/Chinese expressions stay literal, rather than guessing values.
    anchors.update('literal:' + v.lstrip('+') for v in _ANCHORS.findall(text))
    return anchors
