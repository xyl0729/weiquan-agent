"""Bounded, exact line comparison; never invokes a model or changes a case."""
from difflib import SequenceMatcher

from app.tools.schemas import clean_text


class ComparisonTooComplex(ValueError):
    pass


def comparison_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 12000:
        raise ValueError('每版正文应为非空文本，最多12000字符')
    clean_text(value)  # Validate controls/credentials without stripping original whitespace.
    value = value.replace('\r\n', '\n').replace('\r', '\n')
    if len(value.split('\n')) > 500:
        raise ValueError('每版最多500行，空行和末尾空行也计入')
    return value


def compare_documents(before, after):
    def source(raw):
        name = raw.get('name')
        if not isinstance(name, str):
            raise ValueError('请填写版本名称')
        name = clean_text(name, multiline=False)
        if not name or len(name) > 120:
            raise ValueError('版本名称应为1至120字')
        text = comparison_text(raw.get('text'))
        lines = text.split('\n')
        return dict(name=name, origin=raw.get('origin', 'pasted_text'),
            attachment_id=raw.get('attachment_id'), line_count=len(lines), char_count=len(text)), lines

    before_meta, old = source(before)
    after_meta, new = source(after)
    summary = dict(changed_blocks=0, added_lines=0, removed_lines=0,
        modified_before_lines=0, modified_after_lines=0, unchanged_lines=0)
    hunks = []
    kinds = dict(equal='unchanged', replace='modified', delete='removed', insert='added')
    for tag, i, j, a, b in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != 'equal':
            summary['changed_blocks'] += 1
            if summary['changed_blocks'] > 200:
                raise ComparisonTooComplex('变更超过200处，请选取需要对比的条款后重试')
        if tag == 'equal':
            summary['unchanged_lines'] += j - i
        elif tag == 'replace':
            summary['modified_before_lines'] += j - i
            summary['modified_after_lines'] += b - a
        elif tag == 'delete':
            summary['removed_lines'] += j - i
        else:
            summary['added_lines'] += b - a
        hunks.append(dict(id=f'block-{len(hunks)+1}', kind=kinds[tag],
            before_lines=[dict(line_no=k+1, text=old[k]) for k in range(i, j)],
            after_lines=[dict(line_no=k+1, text=new[k]) for k in range(a, b)]))
    return dict(comparison_mode='deterministic', before=before_meta, after=after_meta,
        identical=summary['changed_blocks'] == 0, summary=summary, hunks=hunks,
        notice='本工具只对比已提供的文字，不判断条款是否合法或是否应当签署。'
        'CRLF/CR换行统一为LF，空格、标点、空行和末尾空行均参与比对；行号不是原PDF页码。'
        '不保存文本、不调用AI、不扣AI额度，不会自动修改案件或文书。')
