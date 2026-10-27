"""Four task-specific skill results must remain grounded in actual paragraphs."""
import copy
import json

import pytest
from app.agent.errors import ProviderOutputError
from app.providers.practical_skills import prepare_skill, validate_skill, assemble_skill

SOURCES = [
    dict(source_id='text-1', name='我的情况', text='2026年8月1日交押金3200元，现要求核对退还。', attachment_id=None, origin='pasted_text'),
    dict(source_id='text-2', name='对方回复', text='房东回复：墙面维修费500元，没有票据，必须先同意扣款。', attachment_id=None, origin='pasted_text'),
]
SKILLS = ['timeline', 'issues', 'evidence-gaps', 'reply-analysis']


def prose(skill):
    reference = [dict(source_id='text-1', paragraph=1)]
    items = {
        'timeline': dict(date_text='2026年8月1日', event='交押金3200元。', certainty='材料记载', references=reference),
        'issues': dict(question='扣款理由和依据是否充分？', recorded_positions=['用户要求核对返还，对方提出维修扣款。'],
            to_verify='尚缺原始交接记录和维修凭证。', suggestion='核对双方签署的原件。', references=reference + [dict(source_id='text-2', paragraph=1)]),
        'evidence-gaps': dict(claim='请求核对返还押金。', known_clues='材料记载押金3200元。',
            needed_materials=['完整付款流水', '扣款凭证'], purpose='核对支付情况与扣款依据。', collection_tip='向对方书面索取材料并保留答复。', references=reference),
        'reply-analysis': dict(statement='墙面维修费500元。', interpretation='这是对方提出的扣款理由，不能视为已证实的损失。',
            check_question='具体维修了什么，是否有原始凭证？', response_direction='请求提供对应的维修和交接材料后再核对。',
            references=[dict(source_id='text-2', paragraph=1)]),
    }
    return dict(skill_id=skill, summary='按现有材料整理，仍需结合原件核对。', items=[items[skill]], next_steps=['保留完整材料原件。'])


@pytest.mark.parametrize('skill', SKILLS)
def test_each_skill_has_distinct_shape_and_exact_server_owned_quotes(skill):
    packet = prepare_skill(skill, SOURCES, opponent_source_id='text-2' if skill == 'reply-analysis' else None)
    result = assemble_skill(validate_skill(json.dumps(prose(skill), ensure_ascii=False), packet), packet)
    assert result['skill_id'] == skill
    refs = result['items'][0]['references']
    assert refs and all(r['quote'] == next(s['text'] for s in SOURCES if s['source_id'] == r['source_id']) for r in refs)


@pytest.mark.parametrize('skill', SKILLS)
@pytest.mark.parametrize('bad', ['wrong_task', 'unknown_source', 'unknown_paragraph', 'duplicate', 'empty', 'injected_quote', 'amount', 'guarantee'])
def test_invalid_task_prose_never_becomes_a_report(skill, bad):
    packet = prepare_skill(skill, SOURCES, opponent_source_id='text-2' if skill == 'reply-analysis' else None)
    raw = copy.deepcopy(prose(skill)); item = raw['items'][0]
    if bad == 'wrong_task': raw['skill_id'] = next(s for s in SKILLS if s != skill)
    if bad == 'unknown_source': item['references'][0]['source_id'] = 'private-other-case'
    if bad == 'unknown_paragraph': item['references'][0]['paragraph'] = 22
    if bad == 'duplicate': item['references'] *= 2
    if bad == 'empty': item['references'] = []
    if bad == 'injected_quote': item['references'][0]['quote'] = '模型伪造引文'
    field = {'timeline': 'event', 'issues': 'question', 'evidence-gaps': 'claim', 'reply-analysis': 'statement'}[skill]
    if bad == 'amount': item[field] = '应当退还2700元。'
    if bad == 'guarantee': item[field] = '可以放心签字，这没有风险。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)


def test_reply_requires_explicit_opponent_source_and_findings_must_cite_it():
    with pytest.raises(ValueError):
        prepare_skill('reply-analysis', SOURCES)
    packet = prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2')
    raw = prose('reply-analysis')
    raw['items'][0]['references'] = [dict(source_id='text-1', paragraph=1)]
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)


def test_uncited_material_cannot_authorize_item_numbers():
    packet = prepare_skill('timeline', SOURCES)
    raw = prose('timeline'); raw['items'][0]['event'] = '已确认维修费500元。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)


def test_users_own_amount_cannot_be_attributed_to_opponent_reply():
    packet = prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2')
    raw = prose('reply-analysis')
    raw['items'][0]['references'].append(dict(source_id='text-1', paragraph=1))
    raw['items'][0]['statement'] = '对方承认应该退还押金3200元。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)


def test_natural_language_with_unknown_time_is_accepted():
    source = [dict(source_id='text-1', name='聊天', text='他说会处理，我还没有收到回复，不知道具体哪天。', attachment_id=None, origin='pasted_text')]
    raw = prose('timeline')
    raw['items'][0].update(date_text='时间不明', event='对方表示会处理，是否已处理仍待核对。', certainty='单方陈述')
    result = validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('timeline', source))
    assert result.analysis.items[0].date_text == '时间不明'


@pytest.mark.parametrize('skill', SKILLS)
def test_skill_cannot_expand_unspecified_claim_into_full_refund(skill):
    packet = prepare_skill(skill, SOURCES, opponent_source_id='text-2' if skill == 'reply-analysis' else None)
    raw = prose(skill)
    raw['summary'] = '对方缺少发票，可以坚持要求全额退还押金。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)


def test_explicit_full_refund_request_can_be_recorded_as_a_request():
    sources = copy.deepcopy(SOURCES)
    sources[0]['text'] += '我的诉求是全额退还押金，是否支持尚待核对。'
    raw = prose('evidence-gaps')
    raw['items'][0]['claim'] = '用户要求全额退还押金，具体依据待核对。'
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('evidence-gaps', sources))


def test_noting_absence_of_full_refund_request_is_not_a_new_claim():
    raw = prose('issues')
    raw['summary'] = '用户目前仅要求核对退还金额，未明确主张全额退款或赔偿。'
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


def test_full_refund_mentioned_only_as_absent_context_is_allowed():
    raw = prose('issues')
    raw['summary'] = '在没有明确的全额退款诉求下，主要需要核对维修证据。'
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


def test_explicit_caution_against_determining_full_refund_is_allowed():
    raw = prose('issues')
    raw['summary'] = '不能直接认定应全额退还或必须接受扣款，需要核对材料。'
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


def test_double_negation_does_not_disguise_new_full_refund_claim():
    raw = prose('issues')
    raw['summary'] = '并不是不能认定应全额退还押金。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


@pytest.mark.parametrize('summary', ['不代表必须全额退款。', '不能仅因没有发票，就要求全额退款。'])
def test_conditional_caution_is_not_an_asserted_remedy(summary):
    raw = prose('issues'); raw['summary'] = summary
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


@pytest.mark.parametrize('summary', ['不能仅因没有发票，就要求全额退款。但应当全额退款。',
    '不代表不能要求全额退款。'])
def test_caution_does_not_authorize_subsequent_or_double_negated_remedy(summary):
    raw = prose('issues'); raw['summary'] = summary
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


@pytest.mark.parametrize('source_note', ['用户未明确主张全额退款。', '我不要求全额退款。', '我不要全额退还押金。'])
def test_negated_refund_request_does_not_authorize_later_expansion(source_note):
    sources = copy.deepcopy(SOURCES)
    sources[0]['text'] += source_note
    raw = prose('issues')
    raw['summary'] = '用户未明确主张全额退款，但应当全额退还押金。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', sources))
