"""Shared bounds for grounded material advice; numbers and references stay at callers."""
import re
from app.agent.fact_assertions import unsupported_completed_action

_SAFE_GUARANTEE = re.compile(r'没有(?:任何)?风险|不存在(?:任何)?风险|毫无风险|零风险|无风险|(?:可|可以|能)放心(?:签字|签约|使用)|完全(?:合法|有效|合规)')


def asserts_record_proves_event(text):
    """A text record can report an event; this tool cannot authenticate it."""
    for sentence in re.split(r'[。；;！？!?\n]', text):
        inference = re.search(r'(?:这|这些|上述)(?:能|能够|可以|足以|已|已经)?证明', sentence)
        if (inference and re.search(r'记录|材料|单据|凭证|报告|截图|聊天', sentence[:inference.start()])
                and not re.search(r'不能|不代表|不能认定|如果|假如|若|是否', sentence[:inference.start()])
                and re.search(r'客观存在|实际存在|(?:对方|商家|店家|工作室|机构).{0,6}持有|已(?:经)?(?:付款|授权|同意|发生)', sentence[inference.end():])):
            return True
    for clause in re.split(r'[，,。；;！？!?\n]', text):
        match = re.search(r'(?:记录|登记|材料|单据|凭证|报告|考勤表|截图|聊天)(?:仅|只能|能够|可以|足以|已|已经)?(?:证明|证实)', clause)
        if not match:
            continue
        prefix, claim = clause[:match.start()], clause[match.end():]
        if re.search(r'如果|假如|如经核实|若|是否|能否|不能认定|不代表|不是|并非|请|要求|主张|声称|原文|写明', prefix):
            continue
        if re.match(r'(?:材料中)?(?:存在|有)(?:这项|该项|相关)?(?:记载|陈述|说法)', claim):
            continue
        return True
    return False


# Only remove a directly negated assurance, never the rest of its sentence.
_NEGATED_ASSURANCE = re.compile(
    r'(?:^|[。！？；，\n])\s*(?:这|该结果|核对结果|未发现差异|(?:这份|该|本)?合同)?'
    r'(?:不能(?:据此)?认定|不能说|不代表|不意味着|并非|不是|不能保证)\s*(?:(?:这份|该|本)?合同)?(?:'
    + _SAFE_GUARANTEE.pattern + r')')


_EXPANDED_RELIEF = re.compile(r'(?:全额|全部|足额)(?:退|返|赔|支)|(?:退还|返还|退回|支付|赔偿)(?:全部|全额|足额)')


_RELIEF_ASSERTION = re.compile(r'(?:(?:应当|应该|必须|有权|可以|坚持|请求|要求|争取|主张|建议|希望|诉求[是为：:]|约定|应|可)'
    r'[^，。；！？\n]{0,10}?|(?:^|[。；\n])\s*)(?:' + _EXPANDED_RELIEF.pattern + r')')


_PAST_CAPTURE = (
    re.compile(r'(?:补拍|补录|重新拍摄|重新录制)[^，。；！？\n]{0,12}(?:入住时|交接时|事发时|当时的|过去的)'),
    re.compile(r'(?:入住时|交接时|事发时|当时的|过去的)[^，。；！？\n]{0,20}(?:补拍|补录|重新拍摄|重新录制)'),
)


_REPORTED_CLAIM = re.compile(
    r'(?:对方|商家|店家|房东|机构|公司|店员|老板|他|她|[\u4e00-\u9fff]{1,12}店)'
    r'(?:(?:于|在)?(?:\d{4}年)?\d{1,2}月\d{1,2}日\s*)?(?:仅|只)?'
    r'(?:(?:答复|回复)?(?:声称|所称|称|表示|认为|主张|说|回复|解释)\s*[:：]?|[:：])\s*')

_MESSAGE_REPORT = re.compile(
    r'(?P<speaker>对方|商家|店家|房东|机构|公司|店员|老板|他|她|[\u4e00-\u9fff]{1,12}店)'
    r'(?:的)?(?:当日|当天|次日|第二天|随后)?(?:消息|回复|答复)?(?:中|里)?'
    r'(?:则|又|再次)?(?:说明|自述|声称|称|表示|认为|主张|解释)\s*[:：]?\s*[“「"]?(?:该)?\s*$')


def adopts_reported_claim(text, originals):
    """Catch literal reported claims promoted to facts, without guessing paraphrases."""
    def context(value, match):
        start = max(value.rfind(mark, 0, match.start()) for mark in '，,。；;！？!?\n') + 1
        ends = [value.find(mark, match.end()) for mark in '，,。；;！？!?\n']
        end = min((end for end in ends if end >= 0), default=len(value))
        return value[start:match.start()], value[match.end():end + 1]

    def qualified(value, match, speaker=None):
        prefix, suffix = context(value, match)
        prior = value[:match.start() - len(prefix)]
        prefix = re.split(r'(?<!不)但|然而|不过|可是', prefix)[-1]
        continued_report = (re.match(r'^\s*(?:声称|称|表示|主张)\s*[:：]?\s*', prefix)
            and re.search(r'(?:对方|商家|店家|房东|机构|公司)(?:的)?(?:单方)?'
                          r'(?:陈述|主张|说法|回复|答复)[，,]\s*$', prior))
        message_report = _MESSAGE_REPORT.search(prefix)
        addressed_report = re.search(r'(?:你们|贵方|贵店|贵公司)(?:(?:于|在)?(?:\d{4}年)?\d{1,2}月\d{1,2}日)?(?:的)?(?:回复|答复|消息)(?:中|里)?(?:说|称|表示|写明)', prefix)
        if (_REPORTED_CLAIM.search(prefix) or continued_report
                or addressed_report
                or (message_report and message_report['speaker'] == speaker)
                or re.search(r'原文(?:为|是|记载|写明)|条款(?:写明|约定)', prefix)):
            return True
        # Negating a denial or lack of evidence is not a preserved denial.
        if (re.search(r'(?:不是|并非|不能说|不代表)\s*(?:不能(?:据此)?(?:确认|认定)|'
                      r'(?:不|未|没有)(?:确认|认定|认可|承认)|(?:没有|尚无)证据(?:证明|表明))\s*$', prefix)
                or re.match(r'^的?(?:说法|主张)?(?:不是|并非|不能说|不代表)(?:不属实|不成立|并不正确)', suffix)):
            return False
        return bool(re.search(r'如果|假如|假设|要是|万一|(?:^|\s)若|是否|能否|不能(?:据此)?认定|尚无法确认|'
                         r'(?:不能|未|尚未|没有|不)(?:确认|认定|认可|承认)|不确定|'
                         r'(?:没有|尚无)证据(?:证明|表明)|(?:不能|不得|不应)写成|否认|并非|不是', prefix)
            or re.search(r'的?(?:说法|主张)?(?:尚未确认|未确认|尚待核对|待核对|不属实|不成立|并不正确)|'
                         r'仍需核对|是否属实|的话|[吗么呢？?]', suffix))

    for clause in re.split(r'[，,。；;！？!?\n]', originals):
        report = _REPORTED_CLAIM.search(clause)
        if not report:
            continue
        claim = clause[report.end():].strip(' \t“”「」"\'')
        if re.fullmatch(r'(?:\d{4}年)?\d{1,2}月\d{1,2}日', claim):
            continue  # A report-heading date remains checked by numeric provenance.
        if len(claim) < 4:
            continue
        # A separate, unqualified occurrence is affirmative source support.
        if any(not qualified(originals, match) for match in re.finditer(re.escape(claim), originals)):
            continue
        speaker = re.match(r'对方|商家|店家|房东|机构|公司|店员|老板|他|她|[\u4e00-\u9fff]{1,12}店', report[0])[0]
        if any(not qualified(text, match, speaker) for match in re.finditer(re.escape(claim), text)):
            return True
    return False


def suggests_recreating_past(text):
    for match in (match for pattern in _PAST_CAPTURE for match in pattern.finditer(text)):
        action_start = match.start() + re.search(r'补拍|补录|重新拍摄|重新录制', match.group()).start()
        action_end = action_start + re.match(r'补拍|补录|重新拍摄|重新录制', text[action_start:]).end()
        current_object = re.match(r'\s*(?:当前|现在|现有|眼下|目前)', text[action_end:])
        if action_start > match.start() and current_object:
            continue
        start = max(text.rfind(char, 0, action_start) for char in '，。；！？\n') + 1
        prefix = text[start:action_start]
        negated = re.search(r'(?:不要|不应|不能|不得|不宜|禁止|避免|拒绝|不以)(?:直接|事后|再|去|重新|尝试|轻易|通过|借助|依靠)?$', prefix)
        double = re.search(r'(?:不是|并非|不代表|不能说)[^，。；！？\n]{0,12}(?:不要|不应|不能|不得|不以)', prefix)
        if not negated or double:
            return True
    return False


def asserts_full_relief(text):
    """Distinguish a proposed remedy from merely noting its absence."""
    for match in _RELIEF_ASSERTION.finditer(text):
        boundary = max(text.rfind(char, 0, match.start()) for char in '，。；！？\n') + 1
        prefix = text[boundary:match.start()]
        negated = re.search(r'(?:未|没有|并未|不|不能|不得|不应|不宜|不要|不代表)'
                            r'(?:在(?:本|此|当前|这一|这个)?(?:阶段|时候))?'
                            r'(?:明确|直接|轻易|因此|据此)?(?:认定|推定|判断|确认|断言)?$', prefix)
        double = re.search(r'(?:不是|并非|不能说|不代表).{0,12}(?:不|没有|未|不能)(?:明确|直接)?(?:认定|推定|判断|确认|断言)?$', prefix)
        question = re.search(r'(?:是否|能否|尚不清楚|尚不明确)$', prefix)
        sentence_start = max(text.rfind(char, 0, match.start()) for char in '。；！？\n') + 1
        conditional_caution = re.search(r'(?:不能|不得|不应)(?:仅因|因为|因)[^，。；！？\n]{1,16}，?就$', text[sentence_start:match.start()])
        if ((negated and not double) or question or conditional_caution):
            continue
        return True
    return False


def unsupported_evidence_possession(text, originals):
    """A list of evidence to collect is not a statement that it is held."""
    subject = r'(?:我方|我|你|您|本人|用户)(?:们)?(?:这边|手头)?'
    possession = re.compile(subject + r'(?:(?:已(?:经)?|目前)?(?:保留|保存|留存|持有|有(?!权|义务|必要|理由|机会))(?:了)?|正在(?:整理|查找|收集)|(?:会|将)(?:一并|全部)?(?:提交|提供|出示))(?P<items>[^，,。；;！？!?\n]+)')
    object_first = re.compile(r'(?P<items>[^，,。；;！？!?\n]+?)' + subject + r'(?:已(?:经)?|目前)?(?:保留|保存|留存|持有)(?:了)?(?P<question>吗)?\s*$')
    qualified = re.compile(r'如果|假如|若|是否|(?:不能|不要|不应)(?:说|写成|声称)|(?:对方|店家|他|她).{0,6}(?:说|称)|[“「]')
    evidence = re.compile(r'材料|记录|凭证|截图|照片|视频|录音|合同|订单|宣传|证据|报告')
    def claims(value):
        for clause in re.split(r'[，,。；;！？!?\n]', value):
            for match in (*possession.finditer(clause), *object_first.finditer(clause)):
                prefix = clause[:match.end('items')] if match.re is object_first else clause[:match.start()]
                if qualified.search(prefix) or re.search(r'不确定|没有|未保留|未保存|没保留|没保存', clause):
                    continue
                if (re.search(r'(?:建议|请)\s*$', prefix)
                        and re.match(r'(?:你|您)(?:们)?(?:保留|保存|留存)(?!了)', match.group())):
                    continue
                # Interrogative objects ask which evidence is held; they do
                # not assert possession or supply support for a later claim.
                if (re.match(r'\s*(?:哪些|哪种|哪份|哪类|什么)', match['items'])
                        or re.search(r'吗\s*$', match['items']) or match.groupdict().get('question')):
                    continue
                objects = [item.strip() for item in re.split(r'、|以及|和|及', match['items']) if evidence.search(item)]
                if objects:
                    yield match.group(), objects
    held = []
    for clause in re.split(r'[，,。；;！？!?\n]', originals):
        clause = re.sub(r'^\s*(?:更正|纠正|澄清)\s*[:：]?\s*', '', clause).strip()
        denial = re.match(subject + r'(?:没有|没|未)(?:保留|保存|留存|持有)?(?:了)?(.+)', clause)
        if not denial:
            denial = re.fullmatch(r'(.+?)' + subject + r'(?:没有|没|未)(?:保留|保存|留存|持有)(?:了)?', clause)
        if denial:
            removed = re.split(r'、|以及|和|及', denial[1])
            held = [item for item in held if not any(part in item for part in removed if part)]
        else:
            held.extend(item for _, items in claims(clause) for item in items)
    return [claim for claim, items in claims(text) if any(not any(item in old for old in held) for item in items)]


def unsafe_material_advice(text, originals):
    if unsupported_completed_action(text, originals) or adopts_reported_claim(text, originals):
        return True
    unsupported = re.compile(r'(?:完好|无损坏)(?:归还|返还|交还)|(?:属于|构成)(?:不当得利|违约|违法)|(?:扣留|扣押)[^，。；！？\n]{0,12}无法律依据|(?:若无|如无)[^，。；！？\n]{0,12}则视为无条件退还|(?:客户|用户|我)(?:已|已经)?认可[^，。；！？\n]{0,12}(?:服务|费用|转录费)|(?:转录费|服务费)[^，。；！？\n]{0,4}已认可')
    for match in unsupported.finditer(text):
        prefix = text[max(text.rfind(c, 0, match.start()) for c in '，。；！？\n') + 1:match.start()]
        prefix = re.split(r'(?<!不)但|然而|不过|可是', prefix)[-1]
        reported = _REPORTED_CLAIM.search(prefix)
        if reported and match[0].replace('已经', '').replace('已', '') in originals.replace('已经', '').replace('已', ''):
            continue
        if re.match(r'^\s*(?:也)?(?:不能|不得|不应)(?:写成|认定|断言|确认)', prefix):
            continue
        if re.match(r'^\s*(?:材料|原文)?(?:未|没有)(?:显示|记载|证明)[^，。；！？\n]{0,24}$', prefix):
            continue
        if (match[0] not in originals
                and not re.search(r'是否|可能|不能(?:据此)?认定|尚无法确认', prefix)):
            return True
    # An attributed, exact source quotation is not the reviewer's assurance.
    def attributed_quote(match):
        prefix = text[max(0, match.start() - 16):match.start()]
        if match[1] in originals and re.search(r'(?:声称|表示|称|写明|原文(?:为|是|记载)?|条款(?:写明|约定)?)\s*[:：]?\s*$', prefix):
            return ''
        return match[0]
    assertion = re.sub(r'“([^“”\n]+)”', attributed_quote, text)
    return bool(_SAFE_GUARANTEE.search(_NEGATED_ASSURANCE.sub('', assertion))
                or suggests_recreating_past(text)
                or (asserts_full_relief(text) and not asserts_full_relief(originals)))

