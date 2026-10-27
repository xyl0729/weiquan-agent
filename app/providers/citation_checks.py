"""Separate model-written prose from server-hydrated legal citations."""
import re

_INLINE_LAW = re.compile(r'第[零〇一二三四五六七八九十百千万两\d\s]+条|《[^》\n]{1,100}(?:法|条例|规定|解释|办法)》|民法典')
_NAMED_LAW = re.compile(r'(?:根据|依据|依照|按照|违反|适用)([^，。；：\n]{2,40}?(?:法|条例|司法解释))')
_CLAUSE = r'(?:本合同|合同|本协议|协议)(第[零〇一二三四五六七八九十百千万两\d]+条)'


def inline_law(text: str, source_text: str = '') -> bool:
    known = {m[1] for m in re.finditer(_CLAUSE, source_text)}
    text = re.sub(_CLAUSE, lambda m: '该段约定' if m[1] in known else m[0], text)
    return bool(_INLINE_LAW.search(text)) or any(
        not m[1].endswith(('方法', '办法', '做法', '想法', '说法', '看法'))
        for m in _NAMED_LAW.finditer(text))
