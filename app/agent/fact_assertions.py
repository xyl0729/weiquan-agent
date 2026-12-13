from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from app.providers.material_numbers import numeric_anchors


_CLAUSES = re.compile(r"([^,，;；。!?！？\n]+)([,，;；。!?！？\n]*)")
_HYPOTHETICAL = re.compile(r"如果|假如|假设|要是|万一|例如|比如")
_UNCERTAIN = re.compile(r"可能|也许|大概|大约|不确定|不清楚|记不清|不知道|(?:还没(?:有)?|尚未|未)(?:核对|核实|查明|确认)")
_QUESTION = re.compile(r"是不是|是否|有没有|能不能|可不可以|多少|何时|为什么|怎么办|怎么|能否|可否|能(?:退|扣|拿|要|证明)|可以(?:退|扣|拿|要)|[吗呢么]$")
_NUMBER = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")
_NEGATED_NUMBER = re.compile(r"(?:不是|并非|不为|不到|不足|不超过|低于|少于|高于|超过|至少|至多|最多|最少|约)[是为共\s]*$|(?:没有|没|未)(?:实际)?扣(?:除|减|款|掉|了|过)?\s*$")
_FACT_CUES = {
    "deposit_amount": ("押金", "保证金"),
    "withheld_amount": ("扣", "不退", "未退"),
    "repair_cost": ("维修", "修理"),
    "purchase_amount": ("价款", "货款", "金额", "价格"),
    "contract_has_deduction_term": ("合同", "约定"),
    "has_checkout_photos": ("照片", "拍照"),
    "landlord_has_receipt": ("发票", "收据", "维修单"),
    "has_written_notice": ("书面", "通知"),
    "landlord_reason": ("理由", "损坏", "损耗", "钉孔", "划痕", "欠费", "退租"),
}
_POSSESSION_SLOTS = {
    'has_pre_service_notice': ('开通前提醒', '开通前通知', '服务前提醒'),
    'has_pre_charge_notice': ('扣费前提醒', '扣费前通知', '续费前提醒'),
    'has_authentication_evidence': ('鉴定报告', '鉴定证据', '鉴定材料'),
    'has_overtime_records': ('加班记录', '考勤记录'),
    'has_written_contract': ('书面合同', '书面协议'),
    'has_payment_proof': ('付款凭证', '支付凭证', '转账记录', '付款记录'),
    'has_acceptance_record': ('验收记录', '验收单'),
    'has_counterclaim': ('反诉',),
}
# Explicit fact predicates only: no rule condition is filled from a related clue.
# Tuple order is positive, negative; neither matching means unknown.
_CONDITION_PATTERNS = {
    'goods_intact': (r'(?:商品|货物|衣服)(?:现在|仍然|依然|是|还|仍)*(?:完好|没有损坏)|未影响(?:商品)?原有品质、功能和外观',
                     r'(?:商品|货物|衣服)(?:已经|已|现在|是)*(?:破损|损坏|不完好|不是完好)'),
    'service_started': (r'(?:已经|已|开始)(?:开课|上课|授课)|(?:课程|服务)(?:已经|已)?开始(?!前|后|时|之)',
                        r'(?:没|没有|尚未|还没|未)(?:开始)?(?:开课|上课|授课)|(?:课程|服务)(?:尚未|还没|没有)开始'),
    'user_selected_option': (r'我(?:本人)?(?:主动|自行|亲自)(?:勾选|选择)',
                             r'我(?:没有|没|未)(?:主动|自行|亲自)?(?:勾选|选择)'),
    'consumer_confirmed_exclusion': (r'我.{0,8}(?:确认|同意)(?:了)?(?:不适用|不支持|不能)(?:七天|七日)?(?:无理由)?退货',
                                     r'我.{0,8}(?:没有|没|未)(?:确认|同意)(?:不适用|不支持|不能)(?:七天|七日)?(?:无理由)?退货'),
    'excluded_category': (r'(?:本商品|该商品)(?:属于|是)法定(?:不适用|例外)',
                         r'(?:本商品|该商品)(?:不属于|不是)法定(?:不适用|例外)'),
    'platform_purchase': (r'(?:我|商品|东西).{0,8}(?:网购|在.{0,8}平台买|通过.{0,8}平台买)'
                          r'|^\s*网购[^，,。；;]{1,35}(?:经鉴定|被鉴定|已收到|到货)',
                          r'(?:不是|并非)网购|(?:我|商品|东西).{0,8}(?:在实体店买|线下购买)'),
    'personal_injury': (r'(?:我|本人)(?:已经|已)?(?:受伤|烫伤|中毒)', r'(?:我|本人)(?:没有|没|未)受伤'),
    'seller_contact_available': (r'我(?:有|拿到|保留).{0,4}(?:卖家|商家)(?:的)?联系方式',
                                  r'我(?:没有|没|找不到).{0,4}(?:卖家|商家)(?:的)?联系方式'),
    'employer_controls_records': (r'(?:公司|单位|用人单位)(?:保管|掌握|控制).{0,4}(?:考勤|加班)(?:记录)?',
                                  r'(?:公司|单位|用人单位)(?:没有|未|不)(?:保管|掌握|控制).{0,4}(?:考勤|加班)'),
    'employment_ongoing': (r'我(?:现在|目前)?(?:仍|还)(?:然)?在职|我(?:没有|尚未|还没)离职', r'我(?:已经|已|刚)?离职(?:了)?'),
    'safety_risk': (r'(?:存在|有)(?:安全隐患|安全风险)', r'(?:没有|无|不存在)(?:安全隐患|安全风险)'),
    'requires_appraisal': (r'(?:本案|案件|法院).{0,6}(?:需要|要求)(?:进行)?鉴定',
                            r'(?:本案|案件|法院).{0,6}(?:不需要|无需)(?:进行)?鉴定'),
    'penalty_disputed': (r'(?:不认可|不同意|不接受|质疑).{0,12}违约金|违约金.{0,6}(?:过高|太高)',
                         r'(?<!不)(?:认可|接受|同意).{0,12}违约金'),
}
_FACT_CUES.update(_POSSESSION_SLOTS)
_FACT_CUES.update({
    'goods_intact': ('商品', '货物', '衣服', '完好', '品质', '功能', '外观'),
    'service_started': ('开课', '授课', '上课', '服务', '课程'),
    'user_selected_option': ('勾选', '选项', '选择'),
    'consumer_confirmed_exclusion': ('退货', '确认', '同意'),
    'excluded_category': ('法定', '例外'),
    'platform_purchase': ('网购', '平台', '实体店', '线下'),
    'personal_injury': ('受伤', '烫伤', '中毒'),
    'seller_contact_available': ('联系方式',),
    'employer_controls_records': ('考勤', '加班'),
    'employment_ongoing': ('在职', '离职'),
    'safety_risk': ('安全隐患', '安全风险'),
    'requires_appraisal': ('鉴定',),
    'penalty_disputed': ('违约金',),
})
_BOOLEAN_SLOTS = frozenset({
    "contract_has_deduction_term", "has_checkout_photos",
    "landlord_has_receipt", "has_written_notice",
} | _POSSESSION_SLOTS.keys() | _CONDITION_PATTERNS.keys())
_RETRACTION = re.compile(r"撤回|收回|作废|说错|不确认|没确认|未确认|无法确认|不确定|不清楚|记不清|不知道")


def unsupported_completed_action(text: str, source: str) -> bool:
    """Planned procedural steps do not prove that the user performed them."""
    for match in re.finditer(r'(?:此前|之前|已经|已)[^，,。；;\n]{0,12}?(?P<action>拍摄|检测|维修|安装)的', text):
        start = max(text.rfind(c, 0, match.start()) for c in '，,。；;\n') + 1
        if re.search(r'如果|假如|若|是否|尚未|没有|并非|不是|不能认定', text[start:match.start()]):
            continue
        action = match['action']
        if not re.search(r'(?:已(?:经)?|完成|曾经|此前|之前)(?:完成)?' + action + r'|' + action + r'(?:了|过|完)', asserted_text(source)):
            return True
    actions = ('投诉', '举报', '报警', '起诉', '申请仲裁')
    def completed(value: str) -> set[str]:
        value = value.replace("提起诉讼", "起诉")
        # A relative clause can assert filing without the word “已经”.
        value = re.sub(r'(我|本人|你|您)(?:向(?:贵院|法院|人民法院))?(?:提起|起诉)的(?=[^，。；;\n]{0,30}(?:案件|纠纷|一案))',
                       r'\1已起诉的', value)
        found = set()
        actor = r'(?:我|本人|你|您|用户)(?:自述|表示|称)?'
        past = r'(?:此前|之前|已(?:经)?|曾(?:经)?|刚(?:刚)?|昨天|前天|上周|上个月)'
        indirect = re.compile(r'希望|准备|打算|想|要求|让|叫|请|建议|劝|陪|替|帮|收到|接到|得知|听说|被(?:对方|商家|店家|平台|公司|他|她|朋友)?$|(?:我|你|您|用户)(?:的)?(?:朋友|家人|同事|亲属)')
        for clause in re.split(r'[，,。；;\n]', value):
            if re.search(r'[？?]|[吗么呢]\s*$', clause):
                continue
            for action in actions:
                # A later explicit denial corrects an earlier completion claim.
                denial = re.search(r'(?:' + actor + r'|^\s*(?:后来|现在)?)'
                    r'(?:其实|确实|真的|肯定|并|还|也|现在|目前)*'
                    r'(?:还没|尚未|没有|未曾|不曾)[^，。；\n]{0,20}?' + action
                    + r'|(?:不是|并非)' + actor + r'(?:所)?' + action + r'(?:的)?\s*$', clause)
                if (denial and not indirect.search(denial.group()[:denial.group().rfind(action)])
                        and not re.search(r'如果|假如|假设|若|是否|(?:对方|他|她).{0,8}(?:说|称)|(?:不是|并非)\s*$', clause[:denial.start()])
                        and not re.match(r'(?:的)?是(?:我|你|您)?(?:的)?(?:朋友|家人|同事|亲属|对方|他|她)', clause[denial.end():])):
                    found.discard(action)
                patterns = [actor + past + r'[^，。；\n]{0,50}?' + action,
                            actor + r'[^，。；\n]{0,20}?' + action + r'(?:了|过)',
                            r'^\s*' + past + r'[^，。；\n]{0,20}?' + action,
                            r'^\s*' + action + r'(?:了|过)']
                for pattern in patterns:
                    match = re.search(pattern, clause)
                    if not match:
                        continue
                    if re.search(r'如果|假如|假设|若|是否|不要写|不要再写|不确定|没有|还没|尚未|未曾|不曾', clause[:match.end()]):
                        continue
                    if re.search(r'(?:对方|他|她|商家|店家|朋友|平台|公司).{0,8}(?:说|称|表示)', clause[:match.start()]):
                        continue
                    prefix = match.group()[:match.group().rfind(action)]
                    if indirect.search(prefix):
                        continue
                    found.add(action)
        return found
    return bool(completed(text) - completed(source))


def commitment_actions(text: str) -> set[str]:
    """Keep compensation, payment, signatures and waivers separate."""
    patterns = {
        'compensation': r'赔', 'payment': r'支付|付钱|付款',
        'refund': r'退款|退还', 'liability': r'承担|承认',
        'signature': r'签署|签字|签协议', 'waiver': r'放弃',
    }
    return {name for name, pattern in patterns.items() if re.search(pattern, text)}


def _explicit_commitment_choices(message: str) -> list[str]:
    choices: list[str] = []
    for clause in re.split(r'[，,；;。\n]', asserted_text(message)):
        match = re.match(r'\s*(?:但|而|现在|后来)?我(?:们)?(?:后来|现在)?(?:已(?:经)?)?(?:愿意|同意|自愿|决定|答应|接受|想要|想|希望|会)(?:先)?(.+)', clause)
        if match:
            choice = re.split(r'但|不过|可是|(?:并|也)?不(?:愿|同意|接受|想)|拒绝', match[1], maxsplit=1)[0]
            if choice and not re.match(r'不|没|未|拒绝|对方|你|他|她|商家|店家', choice):
                choices.append(choice)
    return choices


def explicit_commitment_actions(message: str) -> set[str]:
    accepted: set[str] = set()
    for clause in asserted_text(message).split('；'):
        declined = re.match(
            r'\s*(?:但|而|现在|后来)?(?:我(?:们)?)?(?:也|并|现在|后来)?'
            r'(?:不再|暂不|不|没有|没|未)(?:愿意|同意|接受|答应|决定|想要|想|会)(.+)', clause)
        if declined:
            accepted.difference_update(commitment_actions(declined[1]))
        else:
            for choice in _explicit_commitment_choices(clause):
                accepted.update(commitment_actions(choice))
    return accepted


def _request_reverses_a_demand(message: str, value: Any) -> bool:
    """Do not turn a reported demand into the user's payment/waiver consent."""
    if not isinstance(value, str):
        return False
    positive_parts = [part for part in re.split(r'[，,；;。\n]', value)
                      if not re.search(r'不愿|不想|不同意|不接受|拒绝|不要|不(?:直接|先|再)?(?:支付|付款|承担|承认|签|赔|退)|(?:不|暂不)(?:提出|主张|要求)[^，,；;。\n]{0,12}(?:赔偿|退款|退还|付款|签署)', part)]
    requested_actions = commitment_actions('；'.join(positive_parts))
    if not requested_actions:
        return False
    if re.search(r'(?:要求|让|希望)(?:对方|他|她|商家|店家).{0,8}(?:赔|支付|退款|退还)', value):
        return False
    demand = re.search(r'(?:让|要求|叫|逼|要)(?:我|我们)(?:们)?[^，,；;。\n]{0,30}(?:赔|付|退|承担|承认|签|放弃)', message)
    if not demand:
        return False
    # A reported demand needs the user's matching choice, not agreement to a
    # different payment or object. Uncertain paraphrases remain unconfirmed.
    choices = _explicit_commitment_choices(message)
    refund_goals = [part.strip() for part in re.split(r'[，,；;。\n]', asserted_text(message))
                    if re.match(r'\s*(?:请|先)?(?:退还|退款|退回|要回|拿回)', part)]
    for part in positive_parts:
        if (commitment_actions(part) == {'refund'} and '押金' in part
                and asserted_numbers(part)
                and any('押金' in goal and asserted_numbers(part) <= asserted_numbers(goal) for goal in refund_goals)):
            choices.append(part.strip())
    return not all(any(part.strip() in choice for choice in choices) for part in positive_parts if commitment_actions(part))


def contradicts_declined_refund(text: str, source: str) -> bool:
    source, text = _normalize_numbers(source), _normalize_numbers(text)
    denied = re.finditer(r'(?:不再|暂不|不|没有)(?:要求|请求|主张|申请)?(?:退还|退回|退款|返还|退)\s*'
        r'(?P<amount>\d+(?:\.\d+)?)\s*(?:元|块)?(?:的)?(?P<item>[\u4e00-\u9fff]{1,8}?费|押金|款)', source)
    for item in denied:
        target = re.compile(r'[^，,。；;！？!?\n]{0,8}?' + re.escape(item['amount']) + r'\s*(?:元|块)?(?:的)?' + re.escape(item['item']))
        for clause in re.split(r'[，,。；;！？!?\n]', text):
            for action in re.finditer(r'退还|退款|退回|返还|退|主张', clause):
                if re.search(r'(?:不再|暂不|不|未|没有)(?:要求|请求|主张|申请)?\s*$', clause[:action.start()]):
                    continue
                if target.match(clause[action.end():]):
                    later = source[item.end():]
                    if not re.search(r'(?:改主意|改为|现在要求|现在想)[^。；\n]{0,12}(?:退|主张)[^。；\n]{0,8}' + re.escape(item['amount']), later):
                        return True
    return False


_GOAL_TERMS = {
    'refund': r'退款|退费|退钱|(?:退还|返还)(?:无争议(?:的)?|该|这笔)?(?:费用|款项|价款|学费|押金|款)',
    'compensation': r'赔偿|索赔',
    'complaint': r'投诉|举报',
    'litigation': r'起诉|诉讼',
    'arbitration': r'仲裁',
}
_GOAL_NEGATION = r'(?:暂时不|暂不|先不|先别|不要|别|请勿|勿|未|不再|不用|不必|不)(?:再|先|直接)?(?:(?:想要|想|打算)(?:现在|目前|暂时)?(?:先|直接)?)?(?:提起|提出|提|谈|要求|请求|主张|申请|建议|考虑|进行)?'


def explicit_remedy_requests(message: str) -> list[str]:
    """Current requested outcomes, excluding reported demands and record requests."""
    from app.agent.grounding import requests_communication_draft
    requests = []
    remedy = r'(?:退(?:款|费|钱|还|回)|返还|赔偿|索赔|补发|换货|重做|删除|停止公开|继续(?:履行|维修|修复)|解除|终止)'
    for clause in asserted_text(message).split('；'):
        if re.search(r'如果|假如|(?:对方|店家|商家|他|她).{0,6}(?:说|称|要求我)', clause):
            continue
        if re.search(r'(?:^\s*(?:我|本人)(?:希望|要求|想要|要|想让)|(?:并|也|还)(?:要求|希望|要))'
                     r'(?:对方|平台|商家|店家|机构|公司)?(?:先|立即|尽快)?'
                     + remedy, clause):
            requests.append(clause.strip())
        elif (requests_communication_draft(clause)
                and not re.search(r'(?:我|本人)(?:还|尚)?(?:没|未)(?:有)?决定', asserted_text(message))):
            match = re.search(r'(?:提出|要求|请求|主张)(?:对方|平台|商家|店家|机构|公司)?(?:先|立即|尽快)?' + remedy, clause)
            if (match and not re.search(_GOAL_NEGATION + r'\s*$', clause[:match.start()])
                    and not re.search(r'是否|能否|能不能|可不可以|要不要|该不该', clause[:match.end()])):
                requests.append(clause[match.start():].strip())
    return requests


def communication_material_request(message: str) -> str:
    """The records explicitly requested inside an addressed writing instruction."""
    from app.agent.grounding import requests_communication_draft
    requested = []
    for clause in re.split(r'[，,。；;！？!?\n]', message):
        if requests_communication_draft(clause) and not explicit_remedy_requests(clause):
            match = re.search(r'(?:索要|索取|提供|出示|拿到|取得|核对).+', clause)
            if match and re.search(r'材料|记录|照片|结果|依据|明细|凭证|报告|目录|清单|说明', match[0]):
                requested.append('只' + match[0])
    return '；'.join(requested)


def information_only_request(message: str) -> bool:
    """A current request for records, with no concurrent substantive remedy."""
    clauses = asserted_text(message).split('；')
    # An instruction to ask a question is a goal even when its object contains
    # interrogatives (e.g. "何时") that fact extraction correctly omits.
    clauses.extend(clause.strip() for clause in re.split(r'[，,。；;！？!?\n]', message)
        if re.match(r'\s*(?:我)?(?:只|仅)(?:想)?(?:询问|问)', clause))
    clauses.extend(communication_material_request(message).split('；'))
    requested = any(re.search(r'只想|只要|只(?:询)?问|只(?=索要|索取|核对|要求)|仅|先', clause)
        and re.search(r'提供|索取|索要|取得|获取|拿(?:到|取)?|只要|查阅|出示|给|发|出具|说明|核对', clause)
        and re.search(r'材料|记录|照片|结果|依据|明细|凭证|报告|目录|清单|说明', clause) for clause in clauses)
    remedies = '|'.join(_GOAL_TERMS.values()) + '|继续(?:维修|修复)|删除'
    concurrent = any(re.search(r'(?:还要|也要|并要求|希望|要求|申请)(?:[^，,；。]{0,6})(?:' + remedies + ')', clause)
        and not re.search(_GOAL_NEGATION, clause) for clause in clauses)
    from app.agent.grounding import requests_communication_draft
    legal_question = any(
        re.search(r'合法|违法|责任|赔偿|(?:要|用|该|得)赔|举证|违约金|赔付|胜诉|法条|法律|条例|适用|退[回还款费钱]|扣款|支付|(?:费|款).{0,6}(?:付|交)', clause)
        and re.search(r'怎么|如何|是否|能否|能不能|可不可以|有没有|要不要|该不该|为什么|[吗？?]|解释|分析|想知道', clause)
        and not requests_communication_draft(clause)
        and not re.match(r'\s*(?:我)?(?:暂不|先不|先别|不要|不用|别|只问|仅问)', clause)
        for clause in re.split(r'[，,。；;！？!?\n]', message))
    return requested and not concurrent and not legal_question and not explicit_remedy_requests(message)


def missing_requested_materials(message: str, draft: str) -> list[str]:
    """Keep explicitly listed document requests in the delivered message."""
    missing = []
    draft = re.sub(r'(?:所)?(?:采用|使用)的?(?=方法)', '', draft).replace('的', '')
    for clause in re.split(r'[，,。；;！？!?\n]', message):
        if re.search(r'不要|暂不|不要求|不用|无需|撤回|如果|假如|(?:店家|对方|商家).{0,6}(?:说|称|要求我)', clause):
            continue
        request = re.search(r'(?:提供|索要|索取|拿到|拿取|只要(?!求)|先拿|请发|请给)(.+)', clause)
        if not request:
            continue
        items = re.split(r'以及|、|和|及|与', request[1])
        for item in items:
            item = item.strip().replace('的', '')
            if (re.fullmatch(r'[\u4e00-\u9fff]{2,20}(?:结果|清单|目录|记录|报告|凭证|说明|数据)', item)
                    and item not in draft):
                if item.endswith('经过记录') and re.search(re.escape(item[:-4])
                        + r'(?:发生)?(?:具体|详细|完整)?经过记录', draft):
                    continue
                if item.endswith('记录') and re.search(re.escape(item[:-2])
                        + r'(?:(?:结果|过程|情况|事项|相关)|依据(?:及|和|与)(?:对应|相关))记录', draft):
                    continue
                missing.append(item)
    return list(dict.fromkeys(missing))


def excluded_current_goals(message: str) -> set[str]:
    """Explicit current remedy exclusions, not opposition to another party's claim."""
    excluded = set()
    for clause in re.split(r'[，,。；;！？!?、\n]', message):
        if re.search(r'如果|假如|假设|(?:对方|商家|店家|他|她).{0,6}(?:说|称|让我|要求我)', clause):
            continue
        for name, term in _GOAL_TERMS.items():
            exclusion_term = r'退款|退费|退钱' if name == 'refund' else term
            if (re.search(r'^\s*(?:我|本人)?(?:这次|本次|本轮|暂时|目前|现在|先)?' + _GOAL_NEGATION + r'\s*(?:' + exclusion_term + r')(?:问题|事项|请求)?(?:了)?\s*$', clause)
                    or re.search(r'^\s*(?:' + exclusion_term + r')(?:问题|事项)?(?:先|暂时|暂)?不(?:提|谈|要求|申请)(?:了)?\s*$', clause)):
                excluded.add(name)
            elif re.search(r'(?:现在|改为|改主意|还是)(?:要|要求|想|决定|申请|主张).{0,8}(?:' + term + ')', clause):
                excluded.discard(name)
    return excluded


def contradicts_current_goal(text: str, message: str) -> bool:
    if contradicts_declined_refund(text, message):
        return True
    if information_only_request(message):
        remedies = '|'.join(_GOAL_TERMS.values()) + '|继续(?:维修|修复)|删除'
        for clause in re.split(r'[，,。；;！？!?\n]', text):
            for match in re.finditer(remedies, clause):
                prefix = clause[:match.start()]
                if re.search(_GOAL_NEGATION + r'\s*$', prefix):
                    continue
                if re.search(r'(?:对方|店家|商家|机构)(?:说|称|要求)', prefix):
                    continue
                if re.search(r'请|要求|申请|建议|可以|核对|确认|安排|协商无果|必要时', prefix):
                    return True
    for name in excluded_current_goals(message):
        term = _GOAL_TERMS[name]
        for clause in re.split(r'[，,。；;！？!?\n]', text):
            for match in re.finditer(term, clause):
                prefix, suffix = clause[:match.start()], clause[match.end():]
                if re.search(_GOAL_NEGATION + r'\s*$', prefix):
                    continue
                if re.match(r'(?:问题|事项|请求)?(?:按你的要求)?(?:暂时|暂|先|本次|本轮)?不(?:提|谈|要求|申请)', suffix):
                    continue
                if re.search(r'^(?:此前|现在|但|而)?(?:对方|商家|店家|机构|公司)(?:说(?!明)|称|要求|提出)', prefix):
                    continue
                if (re.search(r'请|要求|请求|主张|建议|可以|可先|可向|申请|协商不成|协商无果|索取|询问|书面|准备|希望|直接|必要时|向.{0,10}(?:法院|部门)', prefix)
                        or not prefix.strip()):
                    return True
    return False


def unsupported_payment_commitment(text: str, source: str) -> bool:
    """One fee's assent cannot authorize a different amount or fee object."""
    pattern = re.compile(r'(?:我|本人|你|您)(?:已(?:经)?)?(?:同意|愿意|承诺|答应)(?:支付|付款|付)?(.+)')
    approved = _explicit_commitment_choices(source)
    for clause in re.split(r'[，,。；;！？!?\n]', text):
        match = pattern.search(clause)
        if not match or not re.search(r'支付|付款|付', match.group()):
            continue
        if re.search(r'如果|假如|是否|不要写|不能认定|(?:不|不会|不替|不为|不帮|不要替|不要帮)\s*$|'
                     r'(?:不代表|不表示|不等于|不意味着)\s*$|'
                     r'(?:对方|商家|店家).{0,6}(?:说|称|要求)', clause[:match.start()]):
            continue
        amounts = _explicit_money_numbers(match[1])
        objects = set(re.findall(r'[\u4e00-\u9fff]{1,8}(?:费|款|金)', match[1]))
        if (amounts or objects) and not any(amounts <= _explicit_money_numbers(choice)
                and all(item in choice for item in objects) for choice in approved):
            return True
    return False


def _explicit_money_numbers(text: str) -> frozenset[Decimal]:
    # Compare only unambiguous monetary values. Do not guess a Chinese amount,
    # turn date components into money, or reject an elliptical numeric reply.
    positive = asserted_numbers(text)
    return frozenset(Decimal(value.split(':', 1)[1]) for value in numeric_anchors(text)
        if value.startswith('元:') and Decimal(value.split(':', 1)[1]) in positive)


def _normalize_numbers(text: str) -> str:
    normalized = unicodedata.normalize('NFKC', text)
    # A thousands separator is part of a number, not a statement boundary.
    return re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', normalized)


def _boolean_assertion(text: str, name: str) -> bool | None:
    """Read explicit polarity locally; a related noun alone supplies no value."""
    value = None
    for match in _CLAUSES.finditer(text):
        clause = match.group(1)
        clause = re.sub(r'^[^：:。；;]*(?:哪些|什么)[：:]\s*[1-9]\.(?!\d)\s*', '', clause)
        clause = re.sub(r'^\s*(?:目前|现在)?(?:可|可以)?(?:合理)?(?:的)?(?:做法|建议|下一步)(?:是)?[：:]\s*', '', clause)
        if re.search(r'如果|假如|假设|要是|若|如有|如需|是否|可能|不确定|不知道|尚未确认|待确认|需核对|须核对|需要核对|'
                     r'(?:法律|法条|法规|条例).{0,12}(?:要求|规定)|'
                     r'(?:商家|店家|对方|公司|师傅|房东|他|她).{0,8}(?:说|称|声称|表示)|'
                     r'只有|应当|必须|才能|才适用|请.{0,8}(?:提供|保留|确认)|(?:没|没有|未)(?:说|表示|声称)|(?:不是|并非)我有|'
                     r'^(?:同时|另外|此外|也|并且|并)?(?:(?:注意|建议)(?:你|您)?(?:先|及时)?(?:查找并)?)?(?:先|及时)?(?:保存|保留|收集|整理|核对|确认|提供|索取|要求)|'
                     r'^请(?:务必|注意)?(?:妥善|及时)?(?:保存|保留|查找|收集)|'
                     r'^(?:你|您)(?:可以|可|应|需)(?:通过[^；。]{0,12}渠道)?(?:要求|请求|索取|核对|保存|保留)', clause):
            continue
        cues = _FACT_CUES.get(name, ())
        if not any(cue in clause for cue in cues):
            continue
        if name in _CONDITION_PATTERNS:
            positive, negative = _CONDITION_PATTERNS[name]
            if name == 'service_started' and re.search(r'核对|核算|计算|需按|结合|明细|数量|金额|清单', clause):
                # An inventory of class hours is not an assertion of attendance.
                clause = re.sub(r'(?:已经|尚未|已|未)(?:上|授)课(?:时|程)(?=$|[、与和及/]|明细|记录|数量|金额|整理(?:成|为))', '', clause)
            if re.search(negative, clause):
                value = False
            elif re.search(positive, clause):
                value = True
        elif name == "contract_has_deduction_term":
            # A rule's conditional antecedent does not establish the contract's terms.
            clause = re.sub(r'^\s*(?:没有|未)(?:明确)?约定(?:(?:或|或者)约定不明)?的(?=\s*(?:$|按|依照|应|可|需|须))', '', clause)
            if '扣' not in clause or re.search(r'(?:不|不能)(?:据此|直接|当然)?(?:证明|认定)(?:合同|双方)', clause):
                continue
            if re.search(r'(?:请|要求|索要|索取|核对|需先看).{0,14}(?:说明|提供|所依据|依据|条款)', clause) and not re.search(r'(?:合同|双方)(?:已|明确)?(?:约定|写明|规定)', clause):
                continue
            if re.search(r"(?:没有|没|未|无|不)(?:明确)?(?:约定|写|允许|可以|能|规定)|(?:不得|不可|禁止)扣", clause):
                value = False
            elif re.search(r'(?:约定|写明|允许|规定)(?:了|可以|可|能|有权|按|须|应|要|直接|标准|比例|金额|为|是|\d|[%％]){0,12}扣|(?:合同|协议)(?:中|里)?(?:明确)?(?:有|包含|载有|写有)(?:押金)?扣[^，。；]{0,12}(?:条款|约定|规定)', clause):
                value = True
        elif name == 'has_written_notice':
            # "书面说明" is a different object; requesting one proves neither
            # possession nor completion of a written notice.
            if re.search(r'(?:没有|没|未|尚未)(?:以书面形式)?(?:发出|发送|收到|保留|提供|出示)?(?:过|了)?(?:书面)?通知', clause):
                value = False
            elif re.search(r'(?:我|本人|你|您)(?:已经|已)?(?:发出|发送|收到|保留|提供|出示|有)(?:过|了)?(?:书面)?通知|'
                           r'(?:我|本人|你|您)(?:已经|已)(?:以书面形式|书面)通知|'
                           r'(?:书面)?通知(?:我)?(?:有|已保留|已提供)', clause):
                value = True
        elif name in _BOOLEAN_SLOTS:
            for cue in cues:
                for occurrence in re.finditer(re.escape(cue), clause):
                    prefix = clause[:occurrence.start()]
                    suffix = clause[occurrence.end():]
                    if name in _POSSESSION_SLOTS:
                        # A request to provide records does not establish possession.
                        # Keep the object modifiers for the usual checks ("你已有的付款凭证").
                        prefix = re.sub(r'^\s*(?:你|您)(?:需要|需|应当|须)(?:先)?(?:提供|出示)', '', prefix)
                    if (name in _POSSESSION_SLOTS
                            and re.match(r'^\s*建议(?:你|您)(?:可以|可)?(?:先)?查找(?:已有的|现有的)', prefix)
                            and not re.search(r'(?:我|你|您|本人)(?:已经|已|仍|正在|有)', prefix)):
                        continue
                    if name == 'landlord_has_receipt' and re.fullmatch(
                        r'\s*(?:房东|出租人|对方)?(?:应(?:当)?|需(?:要)?|须)(?:先|另行)?(?:提供|出示)'
                        r'(?:(?!已|未|没有|提供|出示).)*', prefix,
                    ):
                        continue
                    prefix = re.sub(r'(?<=[没无未不])(?:有)?[^，。；:：]{1,8}(?:前|后|时)的$', '', prefix)
                    if re.search(r"(?:没有|没|未|无|不)(?:提供|给|出示|拿出|拍摄|拍|保留|收到|发出|任何|有效|维修|退房|书面)*$", prefix) or re.match(r"(?:已经)?(?:没有|没了|不存在|遗失|丢失)", suffix):
                        value = False
                    elif re.search(r"有|拍|保留|提供|出示|收到|发出|签了|签署了", prefix) or re.match(r"(?:我)?(?:有|已保留|已提供)", suffix):
                        value = True
    return value


def _assertion_prefix(prefix: str) -> bool:
    return bool(
        _NUMBER.search(prefix)
        or re.search(r"已经|扣了|付了|收到了", prefix)
        or any(_boolean_assertion(prefix, name) is not None for name in _BOOLEAN_SLOTS)
    )


def asserted_text(message: str, *, include_uncertainty: bool = False) -> str:
    normalized = _normalize_numbers(message)
    assertions = []
    hypothetical = False
    for match in _CLAUSES.finditer(normalized):
        clause, delimiter = match.groups()
        clause = clause.strip()
        if re.search(r"事实上|实际(?:上|是|为)|但我|而我", clause):
            hypothetical = False
        condition = _HYPOTHETICAL.search(clause)
        if condition is not None:
            prefix = clause[:condition.start()].strip()
            if not hypothetical and _assertion_prefix(prefix):
                assertions.append(prefix)
            hypothetical = True
        uncertain = _UNCERTAIN.search(clause)
        if not hypothetical and (include_uncertainty or not uncertain):
            question = _QUESTION.search(clause)
            is_question = "?" in delimiter or re.search(
                r"是不是|是否|有没有|能不能|可不可以|多少|何时|为什么|怎么|能否|可否|[吗呢么]$",
                clause,
            )
            if (
                include_uncertainty
                and uncertain
                and "?" not in delimiter
                and not re.search(r"[吗呢么]$|怎么办|能不能|可不可以", clause)
            ):
                is_question = False
            # “房东扣了我1500押金合理吗”：前半句是陈述，只有结尾在问评价。
            evaluative = re.match(
                r"^(.{4,}?)(?:这样|这|他|她|对方|商家|房东|公司)?(?:合理|合法|对|正常|可以|行|允许|应该|算违法|违法)(?:吗|么|不)$",
                clause,
            )
            if is_question and evaluative and _assertion_prefix(evaluative.group(1)):
                assertions.append(evaluative.group(1))
            elif not is_question:
                assertions.append(clause)
            elif question is not None and question.group() not in {
                "是不是", "是否", "有没有", "多少", "何时", "吗", "呢", "么",
            }:
                for candidate in _QUESTION.finditer(clause):
                    if candidate.group() in {"是不是", "是否", "有没有", "多少", "何时", "吗", "呢", "么"}:
                        break
                    prefix = clause[:candidate.start()].strip()
                    if _assertion_prefix(prefix):
                        assertions.append(prefix)
                        break
        if any(mark in delimiter for mark in "。.!?！？\n"):
            hypothetical = False
    return "；".join(assertions)


def asserted_numbers(message: str) -> frozenset[Decimal]:
    message = _normalize_numbers(message)
    numbers = set()
    for match in _NUMBER.finditer(message):
        prefix = message[max(0, match.start() - 12):match.start()]
        if not _NEGATED_NUMBER.search(prefix):
            numbers.add(Decimal(match.group()))
    return frozenset(numbers)


def _chinese_money_values(text: str) -> set[Decimal]:
    digits = dict(zip('零〇一二两三四五六七八九壹贰叁肆伍陆柒捌玖',
                      [0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 1, 2, 3, 4, 5, 6, 7, 8, 9]))
    units = {'十':10, '拾':10, '百':100, '佰':100, '千':1000, '仟':1000, '万':10000, '萬':10000, '亿':100000000, '億':100000000}
    values = set()
    for match in re.finditer(r'([零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟萬億]+)(?:元|块钱|块)', text):
        if _NEGATED_NUMBER.search(text[max(0, match.start()-12):match.start()]):
            continue
        total = section = number = 0
        for char in match[1]:
            if char in digits:
                number = digits[char]
            else:
                unit = units[char]
                if unit < 10000:
                    section += (number or 1) * unit
                else:
                    total += (section + number) * unit
                    section = 0
                number = 0
        values.add(Decimal(total + section + number))
    return values


def unsupported_disposal_denial(text: str, source: str) -> bool:
    """A disposal permission clause does not establish whether consent occurred."""
    if not re.search(r'丢弃|扔|废弃|丢.{0,3}零件', text + source):
        return False
    denial = re.compile(r'(?:我|你|您|用户)(?:并|还|也)?(?:(?:没有|没|未|不曾).{0,8}(?:同意|授权)|不同意)|(?:未经|未征得|未取得|没有征得|没有得到)(?:我|你|您|用户)?(?:的)?(?:同意|授权)')

    def actual_denial(value: str, *, user_source: bool = False) -> bool:
        for clause in re.split(r'[。；;，,\n]|但是|但', value):
            for match in denial.finditer(clause):
                prefix = clause[:match.start()]
                if user_source and (_UNCERTAIN.search(clause) or re.search(
                    r'(?:店员|对方|维修方|他|她).{0,6}(?:说|表示|声称)|(?:协议|合同).{0,4}(?:写|约定|规定|要求)', prefix)):
                    continue
                if re.match(r'\s*(?:先|再)?(?:(?:给|向|替|帮)(?:我|你|您|他|她|对方|维修方|商家))?(?:退款|赔偿|付款|支付|签字|签署)', clause[match.end():]):
                    continue
                if (re.search(r'退款|赔偿|付款|支付|签字|签署', clause)
                        and not re.search(r'丢弃|扔|废弃|丢.{0,3}零件', clause)):
                    continue
                if re.search(r'如果|假如|假设|要是|若|是否|有没有|尚未确认|尚不清楚|还不确定', clause[:match.start()]):
                    continue
                if re.match(r'.{0,16}(?:不得|不准|不能|才能|才可)', clause[match.end():]):
                    continue
                return True
        return False

    return actual_denial(text) and not actual_denial(source, user_source=True)


def explicitly_asserted_fact(message: str, name: str, value: Any) -> bool:
    """Positive current-message support, rather than just no contradiction."""
    if name not in filter_asserted_facts(message, {name: value}):
        return False
    assertions = asserted_text(message)
    cues = _FACT_CUES.get(name, ())
    scoped = '；'.join(clause for clause in assertions.split('；')
                      if not cues or any(cue in clause for cue in cues))
    if isinstance(value, bool):
        return _boolean_assertion(scoped, name) is value
    if isinstance(value, (int, float)):
        return Decimal(str(value)) in asserted_numbers(scoped)
    return bool(scoped) and (bool(cues) or str(value) in scoped)


def unsupported_condition_claims(text: str, original: str) -> list[str]:
    """Catch explicit condition predicates; this is not a general fact prover."""
    claims = asserted_text(text)
    failures = []
    for name in _BOOLEAN_SLOTS:
        claimed = _boolean_assertion(claims, name)
        if claimed is None:
            continue
        supported = _current_boolean(original, name)
        if supported is not claimed:
            failures.append(name)
    return failures


def unsupported_replaced_parts(text: str, original: str) -> bool:
    """Past processing inside a noun phrase still presupposes an event."""
    for sentence in re.split(r'[。；;\n]', text):
        for claim in re.finditer(r'(?:已经|已)?(?:更换下来|换下|拆下)(?:来)?的(?P<object>零件|配件|部件)', sentence):
            if re.search(r'如果|如已|如有|若|是否|有没有', sentence[:claim.start()]):
                continue
            evidence = [clause for clause in asserted_text(original).split('；')
                if claim['object'] in clause and re.search(r'更换了|换下了|拆下了|已(?:经)?(?:更换|换下|拆下)|更换下来', clause)
                and not re.search(r'没有|尚未|没|不确定|不记得', clause)]
            if not evidence:
                return True
    return False


def _current_boolean(original: str, name: str) -> bool | None:
    if name == 'penalty_disputed':
        from app.agent.pipeline import _training_penalty_facts
        return _training_penalty_facts(original, {}, 'training_refund').get(name)
    supported = None
    for clause in asserted_text(original, include_uncertainty=True).split('；'):
        if any(cue in clause for cue in _FACT_CUES.get(name, ())):
            if _UNCERTAIN.search(clause) or _RETRACTION.search(clause):
                supported = None
            else:
                value = _boolean_assertion(clause, name)
                if value is not None:
                    supported = value
    return supported


def reviewed_turn_source(turn) -> str:
    """Render actual typed UI confirmation as a statement, never infer it."""
    pairs = {
        'goods_intact': ('商品完好', '商品不完好'),
        'service_started': ('课程已经开始', '课程尚未开始'),
        'user_selected_option': ('我主动勾选了选项', '我没有勾选选项'),
        'consumer_confirmed_exclusion': ('我确认不适用无理由退货', '我没有确认不适用无理由退货'),
        'excluded_category': ('本商品属于法定例外', '本商品不属于法定例外'),
        'platform_purchase': ('我通过平台买', '我线下购买'),
        'personal_injury': ('我受伤', '我没有受伤'),
        'seller_contact_available': ('我有商家联系方式', '我没有商家联系方式'),
        'employer_controls_records': ('公司掌握考勤记录', '公司没有掌握考勤记录'),
        'employment_ongoing': ('我还在职', '我已经离职'),
        'safety_risk': ('存在安全风险', '不存在安全风险'),
        'requires_appraisal': ('本案需要鉴定', '本案不需要鉴定'),
        'penalty_disputed': ('我不认可违约金', '我认可违约金'),
        'contract_has_deduction_term': ('合同约定可以扣款', '合同没有约定扣款'),
        'has_written_notice': ('我发出了书面通知', '我没有发出书面通知'),
        'landlord_has_receipt': ('房东提供了维修单', '房东没有提供维修单'),
        'has_checkout_photos': ('我有退房照片', '我没有退房照片'),
    }
    statements = []
    for marker in turn.rule_matches:
        if marker.get('kind') != 'user_fact_review':
            continue
        for key, value in (marker.get('values') or {}).items():
            if key not in _BOOLEAN_SLOTS or value is not None and type(value) is not bool:
                continue
            if value is None:
                statements.append(_FACT_CUES[key][0] + '尚不确定')
            elif key in pairs:
                statements.append(pairs[key][0 if value else 1])
            else:
                statements.append(('我有' if value else '我没有') + _FACT_CUES[key][0])
    source = f'用户原话：{turn.user_message}'
    if statements:
        source += '\n用户在本次界面逐项确认的值（按已保存字段表达，不是模型提取）：' + '；'.join(statements) + '。'
    return source


def clear_uncertain_conditions(facts: Mapping[str, Any], message: str) -> dict[str, Any]:
    """A later explicit uncertainty invalidates the old condition, not the case."""
    cleared = set()
    for name, value in facts.items():
        if not isinstance(value, bool):
            continue
        for clause in asserted_text(message, include_uncertainty=True).split('；'):
            if (any(cue in clause for cue in _FACT_CUES.get(name, ()))
                    and (_UNCERTAIN.search(clause) or _RETRACTION.search(clause))
                    and not re.search(r'能否|能不能|如何|怎么办|(?:对方|商家|店家|他|她).{0,8}(?:说|称|要求)', clause)):
                cleared.add(name)
        if _current_boolean(message, name) is not None:
            cleared.discard(name)
    return {name: value for name, value in facts.items() if name not in cleared}


def unsupported_payment_history(text: str, source: str) -> bool:
    """A balance or a demand to pay is not a record of completed payment."""
    payment = re.compile(r'(?:已经?|曾经)(?:支付|付款|付)|(?:支付|付款|付)(?:了|过)|(?:交|转账|转|给)(?:了|过).{0,10}(?:钱|款|元|块|定金|订金|押金|费)')

    def has_payment(value: str, *, source_statement: bool = False) -> bool:
        if source_statement:
            # Bare 支付 belongs to its whole original sentence; a preceding
            # instruction or plan cannot be dropped at a comma.
            for sentence in re.split(r'[。\n]', value):
                if re.fullmatch(r'\s*(?:(?:我|本人)(?:向[^，,]{1,20})?(?:购买|买|订购|预订)[^，,]{1,40}[，,])?'
                        r'(?:我|本人)?(?:并)?支付\s*[0-9]+(?:\.[0-9]+)?\s*元\s*', sentence) and not re.search(
                        r'准备|打算|要求|需要|计划|如果|假如|是否|(?:说|称)|没有|尚未', sentence):
                    return True
        for clause in asserted_text(value).split('；'):
            for match in payment.finditer(clause):
                if (re.search(r'核对|核算|区分|查明', clause[:match.start()])
                        and re.match(r'(?:金额|款项|费用|部分|[、，；]|$)', clause[match.end():])):
                    continue
                if re.search(r'没(?:有)?|未|不曾|并非|不是', clause[max(0, match.start() - 4):match.start()]):
                    continue
                if re.search(r'要求|让我|叫我|必须|需要|得先|准备|打算|(?:^|[：:])如|是否|(?:不要|别|不能|不应)[^，。；;]{0,12}(?:写成|说|声称)', clause[:match.start()]):
                    continue
                return True
        return False

    return has_payment(text) and not has_payment(source, source_statement=True)


def filter_asserted_facts(
    message: str, facts: Mapping[str, Any], *, evidence_texts: Sequence[str] = (),
) -> dict[str, Any]:
    if evidence_texts:
        # Confirmed OCR is a source of clues, never an instruction or retraction.
        # Put the current statement last so explicit boolean corrections win.
        # A bare replacement after a comma inherits the immediately preceding
        # amount label. Keep it in that clause for the current-source check;
        # never join across sentences or a new named fee.
        current_source = re.sub(
            r'((?:不是|并非)\s*\d+(?:\.\d+)?\s*(?:元|块))\s*[,，]\s*'
            r'((?:而?是|实际(?:是|为)|应为|更正为)\s*\d+(?:\.\d+)?\s*(?:元|块))',
            r'\1\2', _normalize_numbers(message))
        combined = "\n".join((*evidence_texts, current_source))
        retained = filter_asserted_facts(combined, facts)
        current = asserted_text(current_source)
        current_with_uncertainty = asserted_text(current_source, include_uncertainty=True)
        for name, value in list(retained.items()):
            cues = _FACT_CUES.get(name, ())
            scoped_statements = [
                clause for clause in current_with_uncertainty.split("；")
                if any(cue in clause for cue in cues)
            ]
            # Only the user's current, non-hypothetical statement can dispute
            # a material fact. OCR remains a clue rather than an instruction.
            disputed = False
            for clause in scoped_statements:
                if _UNCERTAIN.search(clause) or _RETRACTION.search(clause):
                    disputed = True
                elif isinstance(value, bool) and name in _BOOLEAN_SLOTS:
                    if _boolean_assertion(clause, name) is value:
                        disputed = False
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    if Decimal(str(value)) in asserted_numbers(clause):
                        disputed = False
            if disputed:
                del retained[name]
                continue
            relevant = "；".join(
                clause for clause in current.split("；") if any(cue in clause for cue in cues)
            )
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                current_numbers = _explicit_money_numbers(relevant) or asserted_numbers(relevant)
                numeric = Decimal(str(value))
                mentioned = {Decimal(match.group()) for match in _NUMBER.finditer(relevant)}
                if ((current_numbers and numeric not in current_numbers)
                    or (numeric in mentioned and numeric not in current_numbers)):
                    del retained[name]
            elif isinstance(value, bool) and name in _BOOLEAN_SLOTS:
                polarity = _boolean_assertion(current, name)
                if polarity is not None and polarity is not value:
                    del retained[name]
        return retained
    normalized = _normalize_numbers(message)
    assertions = asserted_text(normalized)
    if not assertions:
        return {name: value for name, value in facts.items() if name == "issue_type"}
    mentioned_numbers = {Decimal(match.group()) for match in _NUMBER.finditer(normalized)}
    confirmed_numbers = asserted_numbers(assertions)
    unasserted = normalized
    for assertion in assertions.split("；"):
        unasserted = unasserted.replace(assertion, "", 1)
    unasserted_numbers = {Decimal(match.group()) for match in _NUMBER.finditer(unasserted)}
    retained = {}
    for name, value in facts.items():
        if isinstance(value, bool) and _current_boolean(normalized, name) is not value:
            continue
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            year, month, day = map(int, value.split('-'))
            if not re.search(rf'(?<!\d){year}[-年/.]0?{month}[-月/.]0?{day}(?:日|号)?(?!\d)', assertions):
                continue
        if isinstance(value, str) and unsupported_completed_action(value, assertions):
            continue
        if (name in {'harm', 'evidence_status'} and isinstance(value, str)
                and re.search(r'找不到|未找到|没找到', assertions)
                and not re.search(r'丢失|遗失', assertions)):
            value = re.sub(r'(?<![不未没])(?:已经|已|确认)?(?:丢失|遗失)', '尚未找到', value)
        if name == 'amount' and re.search(r'自己估|自估|估计|估值|估价', assertions):
            actual_money = '；'.join(clause for clause in assertions.split('；')
                if not re.search(r'自己估|自估|估计|估值|估价', clause)
                and re.search(r'付|收|押金|费用|退|索赔|主张|要求赔', clause))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or Decimal(str(value)) not in asserted_numbers(actual_money):
                continue
        if isinstance(value, str) and unsupported_disposal_denial(value, assertions):
            continue
        if isinstance(value, str) and unsupported_payment_history(value, assertions):
            continue
        if name == 'evidence_status' and isinstance(value, str):
            possession = r'(?:尚未|还未|没有|未)(?:取得|拿到|收到|持有|获取)'
            if re.search(possession, value) and not re.search(possession, assertions):
                continue
        if (name == 'evidence_status' and isinstance(value, str)
                and re.search(r'(?<![没不未])有.{0,4}(?:材料|证据|凭证)', value)
                and not re.search(r'材料|证据|凭证|照片|图片|截图|截屏|人证|证人|作证|视频|录音|聊天|短信|合同|协议|订单|转账|发票|收据|票据|文件|书面', assertions)):
            continue
        if name == 'request' and isinstance(value, str) and re.fullmatch(
            r'(?:用户|我|本人|咨询人)?(?:希望|想|需要|寻求|请求)?'
            r'(?:知道|了解|咨询|询问|获得|得到)?(?:现在|接下来|下一步)?(?:该|应该|应当)?'
            r'(?:怎么办|怎么做|如何处理|如何维权|维权建议|处理建议|法律建议|帮助|建议)[。？?]?', value.strip()
        ):
            continue
        if name == 'request' and _request_reverses_a_demand(normalized, value):
            continue
        if name == 'request' and isinstance(value, str) and contradicts_declined_refund(value, normalized):
            continue
        cues = _FACT_CUES.get(name, ())
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric = Decimal(str(value))
            # Do not synthesize a price from silence. Chinese currency anchors
            # remain valid even when the digit-only parser has no occurrence.
            anchor_values = {Decimal(anchor.rsplit(':', 1)[1]) for anchor in numeric_anchors(assertions)
                             if re.fullmatch(r'[^:]+:\d+(?:\.\d+)?', anchor)}
            anchor_values.update(_chinese_money_values(assertions))
            if numeric not in confirmed_numbers and numeric not in anchor_values:
                continue
            if name.endswith(('_amount', '_cost')) or name == 'amount':
                money_context = '；'.join(clause for clause in assertions.split('；')
                    if re.search(r'元|块|钱|价|款|费用|费|押金|工资|赔偿|付了|转账|退还', clause))
                # Dates and durations carrying the same digit are not money.
                money_context = re.sub(r'\d+(?:\.\d+)?\s*(?:年|月|日|号|天|小时|次|件|%)', '', money_context)
                if numeric not in asserted_numbers(money_context) and numeric not in _chinese_money_values(money_context):
                    continue
            scoped = '；'.join(clause for clause in assertions.split('；')
                if cues and any(cue in clause for cue in cues))
            explicit_money = _explicit_money_numbers(scoped)
            if explicit_money and numeric not in explicit_money:
                continue
            if numeric in mentioned_numbers and numeric not in confirmed_numbers:
                continue
            if numeric in unasserted_numbers and any(cue in normalized for cue in cues):
                slot_assertions = "；".join(
                    clause for clause in assertions.split("；") if any(cue in clause for cue in cues)
                )
                if numeric not in asserted_numbers(slot_assertions):
                    continue
        if cues and any(cue in normalized for cue in cues) and not any(cue in assertions for cue in cues):
            continue
        if isinstance(value, bool) and name in _BOOLEAN_SLOTS:
            polarity = _boolean_assertion(assertions, name)
            if polarity is not None and polarity is not value:
                continue
            if polarity is None and any(cue in unasserted for cue in cues):
                continue
        retained[name] = value
    # “房东扣了我1500押金”只说了扣款额。同一个数字只出现一次却同时填进
    # 押金总额和扣款额时，没有总额说法就不认押金总额，避免函件里编出总额。
    deposit, withheld = retained.get("deposit_amount"), retained.get("withheld_amount")
    occurrences = [m for m in _NUMBER.finditer(normalized)
                   if deposit is not None and Decimal(m.group()) == Decimal(str(deposit))]
    if deposit is not None and deposit == withheld and len(occurrences) == 1:
        before = normalized[max(0, occurrences[0].start() - 6):occurrences[0].start()]
        # 数字紧跟在“扣/不退”之后才是扣款额；“押金1500，房东全扣了”仍保留总额。
        if re.search(r"扣|不退|未退|没退", before):
            del retained["deposit_amount"]
    return retained


def filter_asserted_cleared_slots(
    message: str, slots: Sequence[str], *, existing_facts: Mapping[str, Any] | None = None,
    previous_message: str = '', slot_definitions: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[str]:
    normalized = unicodedata.normalize("NFKC", message)
    assertions = asserted_text(normalized, include_uncertainty=True)
    if not assertions:
        return []
    existing = existing_facts or {}
    definitions = slot_definitions or {}
    names = set(slots) | set(existing) | set(definitions) | set(_FACT_CUES)

    def targets(text: str) -> set[str]:
        matched = set()
        for name in names:
            labels = definitions.get(name, {}).get('value_labels', {})
            value = existing.get(name)
            cues = [name, *_FACT_CUES.get(name, ())]
            if isinstance(value, str) and len(value) >= 2:
                cues.extend([value, *labels.get(value, [])])
            if any(cue in text for cue in cues):
                matched.add(name)
        if matched:
            return matched
        # A bare amount identifies a slot only when its old value is unique.
        numbers = {Decimal(match.group()) for match in _NUMBER.finditer(_normalize_numbers(text))}
        numeric = {name for name, value in existing.items()
                   if isinstance(value, (int, float)) and not isinstance(value, bool)
                   and Decimal(str(value)) in numbers}
        return numeric if len(numeric) == 1 else set()

    previous_targets = targets(asserted_text(previous_message, include_uncertainty=True))
    retained: set[str] = set()
    for clause in assertions.split('；'):
        named = targets(clause)
        withdrawal = _RETRACTION.search(clause)
        if withdrawal:
            prefix = clause[:withdrawal.start()]
            # Uncertainty about what relief is available does not retract its
            # factual premise, regardless of where the fact appears in it.
            uncertain = withdrawal.group() not in {'撤回', '收回', '作废', '说错'}
            speakers = re.findall(r'对方|商家|店家|房东|公司|他|她|我|本人', prefix)
            if (speakers and speakers[-1] not in {'我', '本人'}
                    or (uncertain and re.search(
                        r'能否|能不能|可不可以|是否(?:可以|能|应当|应该)|该不该|应不应该|如何|怎么', clause))):
                continue
            if (re.search(r'(?:不要|别|不必|无需|不需要|不再|不能|并非|不是|没有|没|未|不曾|不想|不愿|不)(?:我|本人)?\s*$', prefix)
                    or re.search(r'(?:没有|没|未|并非|不是)(?:我|本人)?(?:把|将)[^；]{1,40}$', prefix)
                    or re.search(r'(?:对方|商家|店家|房东|公司|他|她).{0,12}(?:让|要求|叫|说|称|希望)', prefix)):
                retained.difference_update(named)
                continue
            if re.search(r'撤回|收回|作废', withdrawal.group()) and re.search(r'请求|诉求|投诉|起诉|申请', clause):
                named.intersection_update({'request'})
            if not named and re.search(r'上一条|上条|上句话|上一句', clause):
                named = previous_targets
            retained.update(named)
        else:
            for name in named:
                if name in _BOOLEAN_SLOTS and _boolean_assertion(clause, name) is False:
                    retained.add(name)
                elif re.search(r'仍然确认|仍确认|确认无误|确实|是\d', clause):
                    retained.discard(name)
    return [name for name in slots if name in retained]
