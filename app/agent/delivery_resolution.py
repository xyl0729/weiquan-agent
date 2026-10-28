"""Conservative, ordered remedy preferences for an already identified goods case."""
import re
from typing import Literal

from app.agent.fact_assertions import asserted_text

Resolution = Literal['refund', 'replacement']
_REMEDY = re.compile(r'退款|退货|补发|重新发货|重发|换成正确')
_NEGATIVE = re.compile(r'(?:不(?:再)?(?:要|想|希望|要求|选择)?|不要再|放弃|取消|不接受|拒绝)(?:商家|对方)?$')
_GOAL = re.compile(r'(?:我(?:现在|目前|之前|只|还是|就|仍然|更|已经|决定|想|希望|要|要求|选择|的诉求是|要的是|改成|改为){1,8}(?:让)?(?:商家|对方)?|(?:^|但|而|现在|目前)(?:只要|只想|还是要|要求|希望|改成|改为))$')
_UNDECIDED = re.compile(r'(?:还没|没有|尚未|暂未)(?:有)?(?:决定|选择|选好)|不确定|没想好|再考虑')
_COUNTERPARTY = re.compile(r'商家|对方|卖家|店家|客服|老板')


def delivery_resolution(text: str) -> Resolution | None:
    """A mention, a seller's proposal or a question is not the user's choice.

    Input is chronological user text, never assistant output. Later explicit
    changes/cancellations supersede earlier preferences; ambiguity stays unset.
    """
    selected: Resolution | None = None
    for clause in asserted_text(text, include_uncertainty=True).split('；'):
        if (_UNDECIDED.search(clause) or
            (len(_REMEDY.findall(clause)) > 1 and re.search(r'或者|或|还是', clause))):
            selected = None
            continue
        choices: list[Resolution] = []
        for match in _REMEDY.finditer(clause):
            remedy: Resolution = 'refund' if match[0] in {'退款', '退货'} else 'replacement'
            prefix = clause[:match.start()].strip()
            negative = _NEGATIVE.search(prefix)
            if negative:
                actor = prefix[:negative.start()]
                others = list(_COUNTERPARTY.finditer(actor))
                if others and others[-1].start() > actor.rfind('我'):
                    continue
                if selected == remedy:
                    selected = None
            elif _GOAL.search(prefix):
                choices.append(remedy)
        if choices:
            selected = choices[-1] if len(set(choices)) == 1 else None
    return selected


def has_delivery_context(topic_id: str, text: str) -> bool:
    # "补发工资条" and "错发个人资料" must keep their own topic's actions.
    return topic_id == 'return_refused' and bool(re.search(
        r'发错货|错发|发错|货不对|商品不对|补发|重新发货|重发|换成正确', text))
