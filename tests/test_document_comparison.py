"""Exact version differences preserve original lines and bounded cost."""
import random

import pytest

from app.tools.document_comparison import compare_documents


def run(before, after):
    return compare_documents(dict(name='前版', text=before), dict(name='后版', text=after))


def rebuild(result, side):
    rows = [line for h in result['hunks'] for line in h[side + '_lines']]
    assert [r['line_no'] for r in rows] == list(range(1, len(rows) + 1))
    return '\n'.join(r['text'] for r in rows)


@pytest.mark.parametrize('before,after', [
    ('押金2000元。', '押金2000元。'), ('金额2000元\n期限7日', '金额3000元\n期限10日'),
    ('第一条\n第三条', '第一条\n第二条\n第三条'), ('保留\n删除\n末条', '保留\n末条'),
    (' 条款  \n\n结尾\n', '条款\n\n结尾'), ('同文\n同文\n尾', '同文\n新增\n同文\n尾'),
    ('<script>alert(1)</script>\n金额-100', '<script>alert(2)</script>\n金额+100'),
])
def test_every_line_reconstructs_without_loss(before, after):
    result = run(before, after)
    assert rebuild(result, 'before') == before
    assert rebuild(result, 'after') == after
    assert result['comparison_mode'] == 'deterministic'
    assert result['identical'] == (before == after)
    assert '不判断' in result['notice']


def test_amount_and_deadline_changes_are_exact_modified_lines():
    result = run('条款\n押金2000元\n7日内返还\n签字', '条款\n押金3000元\n10日内返还\n签字')
    changed = [h for h in result['hunks'] if h['kind'] != 'unchanged']
    assert len(changed) == 1 and changed[0]['kind'] == 'modified'
    assert changed[0]['before_lines'] == [dict(line_no=2, text='押金2000元'), dict(line_no=3, text='7日内返还')]
    assert changed[0]['after_lines'] == [dict(line_no=2, text='押金3000元'), dict(line_no=3, text='10日内返还')]
    assert result['summary'] == dict(changed_blocks=1, added_lines=0, removed_lines=0,
        modified_before_lines=2, modified_after_lines=2, unchanged_lines=2)


def test_only_line_endings_are_normalized():
    result = run('首行\r\n第二行\r尾行\r\n', '首行\n第二行\n尾行\n')
    assert result['identical']
    assert rebuild(result, 'before') == '首行\n第二行\n尾行\n'
    assert result['before']['line_count'] == 4
    assert result['summary']['changed_blocks'] == 0


def test_new_and_removed_blank_lines_have_real_positions():
    result = run('首行\n末行', '首行\n\n末行\n')
    assert result['summary']['added_lines'] == 2
    additions = [line for h in result['hunks'] if h['kind'] == 'added' for line in h['after_lines']]
    assert additions == [dict(line_no=2, text=''), dict(line_no=4, text='')]
    assert all(not h['before_lines'] for h in result['hunks'] if h['kind'] == 'added')


def test_repeated_clause_random_matrix_reconstructs_both_versions_and_counts():
    rng = random.Random(20261027)
    for _ in range(80):
        before = '\n'.join(rng.choice(['a', '重复', '', '  ', '100元']) for _ in range(rng.randint(1, 35)))
        after = '\n'.join(rng.choice(['a', '重复', '', '  ', '100元']) for _ in range(rng.randint(1, 35)))
        if not before.strip() or not after.strip():
            continue
        result = run(before, after)
        assert rebuild(result, 'before') == before and rebuild(result, 'after') == after
        summary = result['summary']
        assert summary['changed_blocks'] == sum(h['kind'] != 'unchanged' for h in result['hunks'])
        assert summary['removed_lines'] + summary['modified_before_lines'] + summary['unchanged_lines'] == result['before']['line_count']
        assert summary['added_lines'] + summary['modified_after_lines'] + summary['unchanged_lines'] == result['after']['line_count']


@pytest.mark.parametrize('text', ['', '   ', 'x' * 12001, '\n'.join(['x'] * 501), '坏\x00文本', '访问凭据sk-notarealkey123456789012345'])
def test_invalid_text_is_rejected(text):
    with pytest.raises(ValueError):
        run(text, '合法文字')


def test_legal_limits_are_inclusive():
    assert run('x' * 12000, 'y' * 12000)['summary']['changed_blocks'] == 1
    assert run('\n'.join(['重复'] * 500), '\n'.join(['重复'] * 500))['identical']


def test_too_many_changes_are_not_silently_truncated():
    before = '\n'.join(f'原文{i}\n锚点{i}' for i in range(201))
    after = '\n'.join(f'改文{i}\n锚点{i}' for i in range(201))
    with pytest.raises(ValueError, match='变更'):
        run(before, after)
