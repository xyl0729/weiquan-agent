"""Grounded preparation is a proposal, never an automatic agreement."""
import copy
import json

import pytest

from app.agent.errors import ProviderOutputError
from app.providers.practical_skills import assemble_skill, prepare_skill, skill_instruction, validate_skill
from tests.test_practical_skills import SOURCES


def negotiation():
    return dict(skill_id='negotiation', summary='围绕扣款材料和退还诉求准备沟通，尚未达成协议。',
        items=[dict(topic='扣款依据与材料核对', recorded_facts='材料记载押金3200元，对方提出维修费500元，仍需核对。',
            to_confirm=['请说明维修项目与扣款计算依据，能否提供原始凭证？'],
            message_draft='关于押金和维修扣款，烦请提供维修明细与凭证。我们先核对交接情况及计算依据，再继续讨论退还事宜。',
            next_step='保留完整答复；未收到材料时记录尚待核对的问题。',
            references=[dict(source_id='text-1', paragraph=1), dict(source_id='text-2', paragraph=1)])],
        next_steps=['核对拟发送的消息与实际诉求，保留发送和答复记录。'])


def test_partial_negotiation_omits_an_unauthorized_commitment_as_a_whole():
    output = negotiation()
    bad = copy.deepcopy(output['items'][0])
    bad['message_draft'] = '我对维修费500元无异议。'
    output['items'].append(bad)
    packet = prepare_skill('negotiation', SOURCES)
    composition = validate_skill(json.dumps(output, ensure_ascii=False), packet, allow_omissions=True)
    assert composition.omitted_items == 1 and len(composition.analysis.items) == 1
    assert composition.analysis.items[0].message_draft == output['items'][0]['message_draft']


@pytest.mark.parametrize('text', [
    '这500元我来承担，余款请退回。',
    '扣款500元没问题，余款退给我就行。',
    '维修费500元由我承担。',
])
def test_oral_acceptance_does_not_make_a_decision_for_user(text):
    output = negotiation(); output['items'][0]['message_draft'] = text
    with pytest.raises(ProviderOutputError):
        run(output)


@pytest.mark.parametrize('text', [
    '如果你方便，我支付500元。',
    '假如明天方便联系，由我承担维修费500元。',
    '要是能收到消息，扣款500元没问题。',
])
def test_courtesy_condition_does_not_authorize_a_later_commitment(text):
    output = negotiation(); output['items'][0]['message_draft'] = text
    with pytest.raises(ProviderOutputError):
        run(output)


@pytest.mark.parametrize('text', [
    '这500元不是我来承担，请先说明依据。',
    '维修费500元不由我承担。',
    '维修费500元是否由我承担？',
    '如果维修费500元由我承担，应当先核对什么？',
    '扣款500元没问题的说法不属实。',
    '扣款500元没问题吗？请先提供依据。',
])
def test_oral_negations_conditions_and_questions_stay_available(text):
    output = negotiation(); output['items'][0]['message_draft'] = text
    assert run(output)['items'][0]['message_draft'] == text


def test_negotiation_keeps_object_specific_denial_but_rejects_later_commitment():
    output = negotiation()
    output['items'][0]['message_draft'] = '我来承担维修费的说法不属实。'
    assert run(output)['items'][0]['message_draft'] == output['items'][0]['message_draft']
    output['items'][0]['message_draft'] += '我来承担清洁费。'
    with pytest.raises(ProviderOutputError):
        run(output)


def run(output=None, sources=None):
    packet = prepare_skill('negotiation', sources or SOURCES)
    return assemble_skill(validate_skill(json.dumps(output or negotiation(), ensure_ascii=False), packet), packet)


@pytest.mark.parametrize('allow_omissions', [False, True])
def test_negotiation_current_status_cannot_authorize_future_refusal(allow_omissions):
    output = negotiation()
    output['items'][0]['message_draft'] = '到账前我不会签离职确认单。'
    output['items'].append(negotiation()['items'][0])
    packet = prepare_skill('negotiation', SOURCES)
    if allow_omissions:
        result = validate_skill(json.dumps(output), packet, allow_omissions=True)
        assert result.omitted_items == 1 and len(result.analysis.items) == 1
    else:
        with pytest.raises(ProviderOutputError):
            validate_skill(json.dumps(output), packet)


def test_negotiation_future_refusal_needs_its_cited_source_or_explicit_user_focus():
    sources = copy.deepcopy(SOURCES)
    sources[0]['text'] += '我不会承担维修费。'
    output = negotiation()
    output['items'][0]['message_draft'] = '我不会承担维修费。'
    packet = prepare_skill('negotiation', sources)
    assert validate_skill(json.dumps(output), packet).analysis.items[0].message_draft == '我不会承担维修费。'
    output['items'][0]['references'] = [dict(source_id='text-2', paragraph=1)]
    output['items'][0]['recorded_facts'] = '对方提出维修费500元，仍需核对。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(output), packet)
    explicit = packet.model_copy(update={'focus': '我不会承担维修费。'})
    assert validate_skill(json.dumps(output), explicit).analysis.items[0].message_draft == '我不会承担维修费。'


def test_negotiation_has_distinct_working_shape_and_server_owned_quotes():
    result = run()
    assert result['skill_id'] == 'negotiation' and result['analysis_mode'] == 'ai'
    assert result['items'][0]['message_draft'] == negotiation()['items'][0]['message_draft']
    assert result['items'][0]['references'][1]['quote'] == SOURCES[1]['text']
    assert '尚未达成协议' in result['summary']


def test_oral_material_needs_no_opponent_selector_or_fixed_user_template():
    sources = [dict(source_id='text-1', name='我随手写的经过', text='店家没交付，我想先问问进度，可对方还没回。',
        attachment_id=None, origin='pasted_text')]
    output = negotiation()
    output['summary'] = '只有用户经过，尚缺对方答复与具体履行约定。'
    item = output['items'][0]
    item['topic'] = '交付进度与约定核对'
    item['recorded_facts'] = '用户表示尚未收到交付，对方尚未回复。'
    item['to_confirm'] = ['请说明当前进度及双方约定的交付安排。']
    item['message_draft'] = '关于尚未交付的情况，烦请告知当前进度，并提供双方约定的交付安排，便于继续核对。'
    item['next_step'] = '保留沟通记录，补充约定内容与实际经过。'
    item['references'] = [dict(source_id='text-1', paragraph=1)]
    assert run(output, sources)['source_count'] == 1


@pytest.mark.parametrize('field,value', [
    ('recorded_facts', '已支付9000元。'),
    ('message_draft', '请在2026年12月31日退款。'),
    ('message_draft', '你必须按照民法典第999条处理。'),
    ('message_draft', '我同意扣除500元。'),
    ('message_draft', '本人接受你提出的方案。'),
    ('message_draft', '我们承诺撤回投诉。'),
    ('message_draft', '我放弃其他请求。'),
    ('message_draft', '我确认双方已达成和解。'),
    ('message_draft', '我们已经全部结清。'),
    ('message_draft', '我愿意承担维修费500元。'),
    ('message_draft', '我已明确同意扣除500元。'),
    ('message_draft', '我确认没有其他异议并已结清。'),
    ('message_draft', '我同意先核对材料并接受扣款500元。'),
    ('message_draft', '我确认尚未结清但已达成和解。'),
    ('message_draft', '我对扣款没有异议。'),
    ('message_draft', '我将放弃其他请求。'),
    ('message_draft', '我们将会明确接受方案。'),
    ('next_step', '补拍入住时的照片作为证据。'),
    ('message_draft', '没有票据就应当全额退款。'),
])
def test_unsupported_or_decisive_prose_is_rejected(field, value):
    output = negotiation()
    output['items'][0][field] = value
    with pytest.raises(ProviderOutputError):
        run(output)


@pytest.mark.parametrize('text', [
    '我不同意直接确认扣款，希望先核对凭证。',
    '双方尚未达成和解，请先提供材料供核对。',
    '请确认是否已经结清，并提供对应记录。',
    '我愿意先核对材料，再讨论处理方式。',
    '我确认尚未达成和解，请先提供材料。',
    '如果我同意扣款，具体依据应先说明。',
    '我同意先核对材料，具体处理方案尚待讨论。',
    '我已明确同意先核对凭证，再讨论后续处理。',
    '我确认尚未完全结清，请先提供材料。',
    '我不会放弃其他请求。',
    '我对扣款并非没有异议。',
    '我对扣款有异议。',
    '我对扣款没有异议的说法不属实。',
])
def test_questions_negations_and_willingness_to_check_are_allowed(text):
    output = negotiation(); output['items'][0]['message_draft'] = text
    assert run(output)['items'][0]['message_draft'] == text


@pytest.mark.parametrize('reference', [dict(source_id='unknown', paragraph=1), dict(source_id='text-1', paragraph=99)])
def test_unknown_references_are_not_rendered(reference):
    output = negotiation(); output['items'][0]['references'] = [reference]
    with pytest.raises(ProviderOutputError):
        run(output)


def test_material_shortage_can_return_no_items_without_fabrication():
    output = negotiation(); output['items'] = []; output['summary'] = '缺少明确诉求，请先补充希望对方如何处理。'
    assert run(output)['items'] == []


def test_limits_and_unknown_fields_remain_strict():
    for change in ['oversized', 'extra', 'many', 'empty_question']:
        output = negotiation()
        if change == 'oversized': output['items'][0]['message_draft'] = '文' * 1201
        if change == 'extra': output['items'][0]['accept_terms'] = True
        if change == 'many': output['items'] *= 7
        if change == 'empty_question': output['items'][0]['to_confirm'] = []
        with pytest.raises(ProviderOutputError): run(output)


def test_even_recorded_terms_are_not_automatically_accepted_by_the_draft():
    sources = copy.deepcopy(SOURCES); sources[0]['text'] += '对方要求我同意扣款，但我还没接受。'
    output = negotiation(); output['items'][0]['message_draft'] = '我同意扣款。'
    with pytest.raises(ProviderOutputError): run(output, sources)


def test_prompt_explicitly_supports_oral_input_and_requires_user_decisions():
    prompt = skill_instruction('negotiation')
    assert 'message_draft' in prompt and 'to_confirm' in prompt
    assert '不要求用户遵循模板' in prompt
    assert '和解' in prompt and '同意' in prompt
