"""Explicit change requests need clarification when the new topic is unknown."""
import re

_EXPLICIT_NEW_QUESTION = re.compile(
    r"(?:^|[。！？\n，,；;])\s*(?:(?:我|现在|接下来)\s*(?:想|要|再)?\s*)?"
    r"(?:换(?:一?个)?(?:问题|话题)|问(?:一?个)?新(?:问题|话题)|"
    r"另(?:外)?(?:一个问题|一件事|一起纠纷|一个案子)|"
    r"新的问题(?=[，,。:：\s]|$))"
)

_SAME_CASE = re.compile(
    r'(?:^|[。！？\n，,；;])\s*(?:还是|仍是|仍然是|这是|这仍是)?'
    r'(?:同一件事|同一个案子|同一案件)(?=[，,。:：\s]|$)|'
    r'(?:^|[。！？\n，,；;])\s*(?:还是|仍然)(?:继续)?刚才(?:这个|的)(?:案子|案件|事)(?:的补充)?'
)


def _is_case_supplement(message: str, boundary: re.Match) -> bool:
    return (bool(re.match(r'(?:要|需要)?补充', message[boundary.end():]))
            or any(match.start() > boundary.start() for match in _SAME_CASE.finditer(message)))


def explicit_new_question(message: str) -> bool:
    return any(not _is_case_supplement(message, match)
               and not (match.group().endswith('问题')
                        and _SAME_CASE.search(message[:match.start()]))
               for match in _EXPLICIT_NEW_QUESTION.finditer(message))


def explicit_separate_case(message: str) -> bool:
    """A different incident is a boundary even when its legal topic matches."""
    boundaries = re.finditer(
        r'(?:^|[。！？\n，,；;])\s*(?:我\s*)?(?:'
        r'(?:还有|再问)(?:一件事|一起纠纷|一个案子)(?=[，,。:：\s]|$)|'
        r'另(?:外)?(?:一件事|一起纠纷|一个案子)|'
        r'(?:再)?换(?:个|一件)事(?:儿)?(?=[，,。:：\s]|$))', message)
    return any(not _is_case_supplement(message, match) for match in boundaries)


def explicit_same_case(message: str) -> bool:
    if explicit_separate_case(message):
        return False
    return bool(_SAME_CASE.search(message) or (
        re.search(r'更正|纠正|说错|改正', message)
        and re.search(r'(?:其余|其他)(?:事实|情况|信息)?(?:不变|没变|保持不变)', message)
        and not explicit_new_question(message)))
