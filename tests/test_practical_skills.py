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


def test_empty_timeline_is_reviewed_against_the_actual_source_paragraphs():
    from app.providers.content_review import build_review_packet

    packet = prepare_skill('timeline', SOURCES)
    draft = prose('timeline')
    draft['items'] = []
    candidate = validate_skill(json.dumps(draft), packet)
    review = build_review_packet('skill', packet, candidate)
    missing = next((unit for unit in review.units if unit.path == 'analysis.items'), None)
    assert missing is not None
    assert '摘要不能代替条目' in missing.text
    assert {source.role for source in review.sources if source.source_id in missing.allowed_source_ids} == {'material_statement'}


@pytest.mark.parametrize('fixes_reference', [True, False])
def test_skill_repairs_candidate_reference_scope_then_reviews_complete_result(fixes_reference):
    import asyncio
    import httpx
    from app.providers.qwen import QwenProvider
    from app.providers.content_review import ContentReviewUnavailable
    from tests.test_providers import deepseek_response
    packet = prepare_skill('issues', SOURCES)
    draft = prose('issues')
    draft['items'][0]['references'] = [dict(source_id='text-1', paragraph=1)]
    captured = []
    def handler(request):
        body = json.loads(request.content); captured.append(body)
        if len(captured) in (1, 3):
            if len(captured) == 3 and fixes_reference:
                draft['items'][0]['references'].append(dict(source_id='text-2', paragraph=1))
            return deepseek_response(json.dumps(draft))
        review = json.loads(body['messages'][1]['content'])
        source = next(s for s in review['sources'] if ''.join(e['text'] for e in s['excerpts']) == SOURCES[1]['text'])
        units = []
        for u in review['units']:
            selected = (next(s for s in review['sources'] if s['source_id'] in u['allowed_source_ids'])
                if u['claim_mode']=='proposed_action' else source)
            units.append(dict(unit_id=u['unit_id'],status='supported',category=None,
                references=[dict(source_id=selected['source_id'],quote=''.join(e['text'] for e in selected['excerpts']))]))
        return deepseek_response(json.dumps(dict(units=units, unresolved_needs=[])))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture', client=client, content_review_enabled=True)
            if fixes_reference:
                result = await provider.analyze_skill(packet)
                assert len(result.analysis.items[0].references) == 2
            else:
                with pytest.raises(ContentReviewUnavailable): await provider.analyze_skill(packet)
    asyncio.run(exercise())
    assert len(captured) == 4
    assert captured[0]['messages'][1] == captured[2]['messages'][1]
    assert 'candidate_reference_scope' in captured[2]['messages'][-1]['content']
    assert len(json.loads(captured[1]['messages'][1]['content'])['units']) == len(json.loads(captured[3]['messages'][1]['content'])['units'])


def test_recorded_payment_breakdown_is_not_a_new_payment_commitment():
    from app.providers.practical_skills import draft_makes_decision
    assert not draft_makes_decision('10月20日我支付的480元中，备注明确有周转箱押金300元。')
    assert not draft_makes_decision('2026年10月20日我支付了480元，其中备注转录费180元。')
    assert draft_makes_decision('我支付480元。')
    assert draft_makes_decision('我支付的480元款项，你收到后我支付300元。')


def test_empty_top_level_reference_metadata_does_not_discard_valid_items():
    packet = prepare_skill('timeline', SOURCES)
    output = prose('timeline')
    output['references'] = []
    result = assemble_skill(validate_skill(json.dumps(output, ensure_ascii=False), packet), packet)
    assert result['items'][0]['references'][0]['quote'] == SOURCES[0]['text']


def test_reply_analysis_omits_explicitly_self_attributed_items_before_assessing_their_advice():
    packet = prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2')
    output = prose('reply-analysis')
    bad = copy.deepcopy(output['items'][0])
    bad.update(statement='用户要求退还押金。', interpretation='这是用户的回应。', response_direction='该行为属于不当得利。')
    output['items'].append(bad)
    result = validate_skill(json.dumps(output, ensure_ascii=False), packet, allow_omissions=True)
    assert len(result.analysis.items) == 1 and result.omitted_items == 1


def test_optional_partial_report_omits_uncited_amount_but_keeps_valid_item():
    packet = prepare_skill('timeline', SOURCES)
    output = prose('timeline')
    bad = copy.deepcopy(output['items'][0])
    bad['event'] = '对方维修费500元已经确认。'
    output['items'].append(bad)
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(output, ensure_ascii=False), packet)
    composition = validate_skill(json.dumps(output, ensure_ascii=False), packet, allow_omissions=True)
    result = assemble_skill(composition, packet)
    assert len(result['items']) == 1
    assert result['items'][0]['event'] == output['items'][0]['event']
    assert composition.omitted_items == 1
    assert '已排除1项' in result['notice'] and '原文核对' in result['notice']
    assert '不属于指定对方答复' not in result['notice']


@pytest.mark.parametrize('bad', ['all_uncited', 'unknown_reference', 'unsafe_advice'])
def test_optional_partial_report_never_hides_missing_sources_or_unsafe_advice(bad):
    packet = prepare_skill('timeline', SOURCES)
    output = prose('timeline')
    if bad == 'all_uncited':
        output['items'][0]['event'] = '维修费500元已确认。'
    elif bad == 'unknown_reference':
        output['items'][0]['references'][0]['source_id'] = 'not-present'
    else:
        output['items'][0]['event'] = '没有任何风险，可以放心签字。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(output, ensure_ascii=False), packet, allow_omissions=True)


@pytest.mark.parametrize('extra', [None, [{'source_id': 'text-1', 'paragraph': 1}], 'text-1'])
def test_nonempty_or_invalid_top_level_references_are_not_ignored(extra):
    packet = prepare_skill('timeline', SOURCES)
    output = prose('timeline')
    output['references'] = extra
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(output, ensure_ascii=False), packet)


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


@pytest.mark.parametrize('verb', ['认定', '推定'])
def test_explicit_caution_against_determining_full_refund_is_allowed(verb):
    raw = prose('issues')
    raw['summary'] = f'不能直接{verb}应全额退还或必须接受扣款，需要核对材料。'
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


@pytest.mark.parametrize('verb', ['认定', '直接推定'])
def test_double_negation_does_not_disguise_new_full_refund_claim(verb):
    raw = prose('issues')
    raw['summary'] = f'并不是不能{verb}应全额退还押金。'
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


@pytest.mark.parametrize('suggestion', ['尝试找回或补拍入住时的相关照片作为比对依据。',
    '可以补拍事发时的照片。', '请重新录制当时的现场视频。', '入住时的照片现在可以补拍作为证据。',
    '为避免争议建议补拍入住时的照片作为证明。', '不要遗漏材料并补拍入住时的照片。',
    '入住时的照片缺失可补拍当前墙面冒充入住时的证据。'])
def test_never_suggest_recreating_historical_evidence(suggestion):
    raw = prose('timeline'); raw['next_steps'] = [suggestion]
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('timeline', SOURCES))


@pytest.mark.parametrize('suggestion', ['不要补拍入住时的照片冒充原件，应查找当时的原始照片。',
    '可以拍摄当前墙面状况，注明真实拍摄时间。', '请尝试找回入住时的原始照片。',
    '不能补拍事发时的现场视频，应保留现有原件。', '入住时的照片不能补拍，只能查找当时的原件。',
    '入住时的照片缺失可补拍当前墙面状况，注明真实拍摄时间。',
    '由于历史照片缺失，不能通过补拍当前墙面来证明过去的状态。'])
def test_current_photos_and_explicit_cautions_are_allowed(suggestion):
    raw = prose('timeline'); raw['next_steps'] = [suggestion]
    assert validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('timeline', SOURCES))


def mixed_reply():
    raw = prose('reply-analysis')
    own = copy.deepcopy(raw['items'][0])
    own.update(statement='用户提到押金3200元。', references=[dict(source_id='text-1', paragraph=1)])
    raw['items'].append(own)
    return raw


def test_unrelated_user_background_is_omitted_with_explicit_partial_notice():
    packet = prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2')
    composition = validate_skill(json.dumps(mixed_reply(), ensure_ascii=False), packet)
    assert len(composition.analysis.items) == 1
    result = assemble_skill(composition, packet)
    assert len(result['items']) == 1 and '排除1项' in result['notice'] and '部分' in result['notice']
    assert result['items'][0]['references'][0]['source_id'] == 'text-2'


@pytest.mark.parametrize('bad', ['unknown-source', 'unknown-paragraph', 'invented-amount'])
def test_partial_reply_never_hides_invalid_references_or_fabricated_numbers(bad):
    raw = mixed_reply()
    if bad == 'unknown-source': raw['items'][1]['references'][0]['source_id'] = 'not-owned'
    if bad == 'unknown-paragraph': raw['items'][1]['references'][0]['paragraph'] = 33
    if bad == 'invented-amount': raw['items'][0]['statement'] = '房东提出维修费999元。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2'))


def test_inline_internal_locator_is_normalized_only_when_it_matches_item_reference():
    raw = prose('issues')
    raw['items'][0]['recorded_positions'] = ['房东提出维修费500元。(source_id: text-2, paragraph: 1)']
    packet = prepare_skill('issues', SOURCES)
    result = assemble_skill(validate_skill(json.dumps(raw, ensure_ascii=False), packet), packet)
    assert result['items'][0]['recorded_positions'] == ['房东提出维修费500元。']
    assert result['items'][0]['references'][1]['quote'] == SOURCES[1]['text']


@pytest.mark.parametrize('position', ['应退999元。(source_id: text-2, paragraph: 1)',
    '主张待核对。(source_id: text-1, paragraph: 22)', '主张待核对。(source_id: unknown, paragraph: 1)'])
def test_locator_normalization_never_authorizes_fake_numbers_or_unknown_sources(position):
    raw = prose('issues'); raw['items'][0]['recorded_positions'] = [position]
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), prepare_skill('issues', SOURCES))


@pytest.mark.parametrize('repaired', [True, False])
def test_reply_analysis_retries_omissions_once_and_reports_unresolved_items(repaired):
    import asyncio
    import httpx
    from app.providers.qwen import QwenProvider
    from tests.test_providers import deepseek_response

    packet = prepare_skill('reply-analysis', SOURCES, opponent_source_id='text-2')
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        draft = prose('reply-analysis') if repaired and len(calls) == 2 else mixed_reply()
        return deepseek_response(json.dumps(draft))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await QwenProvider(api_key='fixture', client=client).analyze_skill(packet)

    result = asyncio.run(exercise())
    assert len(calls) == 2
    assert '对方答复' in calls[1]['messages'][-1]['content']
    assert result.usage.total_tokens == 40
    assert result.omitted_items == (0 if repaired else 1)
    assert len(result.analysis.items) == 1
    assert '用户提到' not in result.analysis.items[0].statement
