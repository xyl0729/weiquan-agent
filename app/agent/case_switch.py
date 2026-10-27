"""Explicit change requests need clarification when the new topic is unknown."""
import re

_EXPLICIT_NEW_QUESTION = re.compile(
    r"(?:^|[。！？\n，,；;])\s*(?:(?:我|现在|接下来)\s*(?:想|要|再)?\s*)?"
    r"(?:换(?:一?个)?(?:问题|话题)|问(?:一?个)?新(?:问题|话题)|"
    r"另(?:外)?(?:一个问题|一件事|一起纠纷|一个案子))"
)


def explicit_new_question(message: str) -> bool:
    return bool(_EXPLICIT_NEW_QUESTION.search(message))


def explicit_separate_case(message: str) -> bool:
    """A different incident is a boundary even when its legal topic matches."""
    return bool(re.search(r'(?:^|[。！？\n，,；;])\s*(?:另(?:外)?(?:一件事|一起纠纷|一个案子))', message))
