"""Formatting compatibility never bypasses source or commitment validation."""
import json

import pytest

from app.agent.errors import ProviderOutputError
from app.agent.grounding import build_local_answer, merge_grounded_answer
from app.providers.deepseek import DeepSeekProvider
from tests.test_grounding import packet
from tests.test_providers import deepseek_response, make_client, run


@pytest.mark.parametrize('question', [False, True])
def test_captured_qwen_questions_without_answer_preserve_only_valid_facts(question):
    from pathlib import Path
    from app.agent.models import UsageInfo
    from app.agent.routing import TopicRegistry
    from app.playbooks.registry import PlaybookRegistry
    books = PlaybookRegistry.from_directory(Path('app/playbooks'))
    context = {**books.provider_context(), **TopicRegistry.from_playbooks(books).provider_context()}
    message = '报名职业培训后授课质量严重不符，申请退费被扣70%违约金。'
    if question:
        message += '怎么办？'
    raw = dict(candidate_topic_id='training_refund', topic_label='培训服务退费',
        turn_intent='question' if question else 'new_fact',
        facts={'issue_type': 'service_quality', 'penalty_disputed': True},
        unknown_slots=['remaining_amount', 'has_written_contract', 'has_payment_proof', 'service_started'],
        risk_flags=[], explicit_question=message if question else None, bounded_answer=None,
        facts_to_verify=['培训合同中关于退费及违约金的条款', '已支付培训费用总额', '授课质量不符约定的证据'],
        confidence=.9)
    provider = DeepSeekProvider(api_key='offline')
    if question:
        with pytest.raises(ProviderOutputError):
            provider._validate_extraction_output(json.dumps(raw, ensure_ascii=False), UsageInfo(), None, context, message)
        return
    result = provider._validate_extraction_output(json.dumps(raw, ensure_ascii=False), UsageInfo(), None, context, message)
    assert result.facts == {'issue_type': 'service_quality', 'penalty_disputed': True}
    assert result.unknown_slots == []
    assert result.facts_to_verify == []
    raw['facts']['invented_slot'] = True
    with pytest.raises(ProviderOutputError):
        provider._validate_extraction_output(json.dumps(raw, ensure_ascii=False), UsageInfo(), None, context, message)


@pytest.mark.parametrize('message,expected', [
    ('对方欠我8000元货款，想走小额诉讼，需要准备什么？', 'small_claim_procedure'),
    ('对方欠我8000元货款，需要准备什么？', 'unknown'),
])
def test_generic_facts_do_not_erase_an_explicit_procedure_question(message, expected):
    from app.agent.models import UsageInfo
    from app.agent.routing import TopicRegistry
    from app.playbooks.registry import PlaybookRegistry
    from pathlib import Path
    books = PlaybookRegistry.from_directory(Path('app/playbooks'))
    context = {**books.provider_context(), **TopicRegistry.from_playbooks(books).provider_context()}
    raw = dict(candidate_topic_id='small_claim_procedure', topic_label='小额诉讼程序',
               turn_intent='question', facts={'amount': 8000, 'counterparty': '欠款方'},
               unknown_slots=['issue_type'] if expected != 'unknown' else [], risk_flags=[], explicit_question=message,
               bounded_answer='先核对合同或订单、交付和付款记录，以及法院要求的材料。', confidence='high')
    result = DeepSeekProvider(api_key='offline')._validate_extraction_output(
        json.dumps(raw, ensure_ascii=False), UsageInfo(), None, context, message)
    assert result.candidate_topic_id == expected
    if expected == 'small_claim_procedure':
        assert result.facts == {}
        assert 'issue_type' in result.unknown_slots


def test_malformed_generated_lists_keep_grounded_reply_and_verified_local_lists():
    from app.agent.models import UsageInfo
    source = packet(current_message='程序异议', topic_label='小额诉讼程序',
                    direct_answer_draft='可以向法院提出异议，由法院依法审查。')
    local = build_local_answer(source)
    raw = local.model_dump(mode='json')
    raw.update(direct_reply='关于程序异议，可以书面说明理由，由法院依法审查。',
               actions=[{'action_type': '格式损坏'}], evidence=[{'evidence_type': '格式损坏'}],
               legal_explanation=[{'text': '格式损坏'}], limitations=[{'limitation': '格式损坏'}],
               used_statute_ids=[{'statute_id': '未知条款'}])
    provider = DeepSeekProvider(api_key='offline')
    composition = provider._validate_grounded_composition(json.dumps(raw, ensure_ascii=False), UsageInfo(), None, source, local)
    merged = merge_grounded_answer(source, local, composition)
    assert merged.direct_reply == raw['direct_reply']
    assert merged.actions == local.actions and merged.evidence == local.evidence
    assert any('格式' in item and '本地' in item for item in merged.limitations)
    raw['direct_reply'] = '保证胜诉，必定赔偿99999元。'
    bad = provider._validate_grounded_composition(json.dumps(raw, ensure_ascii=False), UsageInfo(), None, source, local)
    assert merge_grounded_answer(source, local, bad).direct_reply == local.direct_reply


@pytest.mark.parametrize('value', [None, [], ''])
def test_list_format_repair_does_not_fill_missing_required_content(value):
    from app.agent.models import UsageInfo
    source = packet()
    local = build_local_answer(source)
    raw = local.model_dump(mode='json')
    raw['actions'] = value
    with pytest.raises(ProviderOutputError):
        DeepSeekProvider(api_key='offline')._validate_grounded_composition(
            json.dumps(raw, ensure_ascii=False), UsageInfo(), None, source, local)


@pytest.mark.parametrize('reply', [
    '包尺寸是否与约定不符、余料处置是否经过你同意、尾款支付与交包如何衔接，目前都还需要核对。',
    '余料处置是否征得你同意支付费用，目前还需要核对。',
])
def test_consent_question_does_not_become_an_asserted_payment_commitment(reply):
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='包做小了，店员说余料扔了，现在要先付尾款才交包。')
    assert not _unverified_prose_overreach(reply, source)


def test_consent_question_does_not_authorize_a_separate_commitment():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='包做小了，店员说余料扔了，现在要先付尾款才交包。')
    assert _unverified_prose_overreach('余料处置是否经过你同意、你同意支付尾款。', source)


def tool_case(task):
    if task == 'document':
        from app.providers.document_drafting import DocumentDraftPacket, validate_composition
        source = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='相机还没修好。', request='请说明维修安排。')
        return validate_composition, source, dict(facts=source.facts, request=source.request)
    if task == 'skill':
        from app.providers.practical_skills import prepare_skill, validate_skill
        from tests.test_practical_skills import SOURCES, prose
        return validate_skill, prepare_skill('timeline', SOURCES), prose('timeline')
    if task == 'crosscheck':
        from app.providers.material_crosscheck import prepare_crosscheck, validate_crosscheck
        source = prepare_crosscheck([
            dict(source_id=name, name=name, text='相机还没修好。', attachment_id=None, origin='pasted_text')
            for name in ('one', 'two')])
        return validate_crosscheck, source, dict(summary='维修安排仍需核对。', issues=[], next_steps=[])
    from app.providers.material_analysis import validate_material_analysis
    from app.tools.ai_materials import prepare_material_analysis
    source, _ = prepare_material_analysis([
        dict(source_id='one', name='材料', text='相机还没修好。', attachment_id=None, origin='pasted_text')], task=task)
    return validate_material_analysis, source, dict(summary='维修安排仍需核对。', findings=[], next_steps=[],
        sources=[dict(source_id='one', title='维修材料', purpose='核对维修安排。', paragraphs=[1])])


@pytest.mark.parametrize('task', ['document', 'skill', 'crosscheck', 'materials', 'contracts'])
def test_tools_do_not_invent_completed_user_procedures(task):
    validate, source, raw = tool_case(task)
    raw['facts' if task == 'document' else 'summary'] = '本人已经报警并向平台投诉。'
    with pytest.raises(ProviderOutputError):
        validate(json.dumps(raw, ensure_ascii=False), source)


@pytest.mark.parametrize('task', ['document', 'skill', 'crosscheck', 'materials', 'contracts'])
@pytest.mark.parametrize('wrapper', ['fence', 'singleton'])
def test_all_tools_accept_the_same_unambiguous_json_wrapper(task, wrapper):
    validate, source, raw = tool_case(task)
    plain = validate(json.dumps(raw, ensure_ascii=False), source)
    content = ('```json\n' + json.dumps(raw, ensure_ascii=False) + '\n```'
               if wrapper == 'fence' else json.dumps([raw], ensure_ascii=False))
    assert validate(content, source) == plain


@pytest.mark.parametrize('task', ['document', 'skill', 'crosscheck', 'materials', 'contracts'])
def test_wrapper_does_not_allow_unknown_fields(task):
    validate, source, raw = tool_case(task)
    with pytest.raises(ProviderOutputError):
        validate(json.dumps([{**raw, 'unexpected_field': 'extra'}]), source)


def test_optional_unsafe_letter_does_not_discard_valid_consultation_reply():
    source = packet(current_message='押金1200元未退，怎么办？', confirmed_facts={'deposit_amount': 1200},
        direct_answer_draft='请核对押金1200元的扣款依据。',
        letter_draft=None, letter_recipient='房东')
    body = build_local_answer(source).model_dump(mode='json')
    body.update(direct_reply='请先核对押金1200元的扣款依据。', letter_body='我放弃追究所有责任。')
    calls = []
    def handler(request):
        calls.append(request)
        return deepseek_response(json.dumps(body, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            result = await DeepSeekProvider(api_key='test-placeholder', client=client).compose_grounded_answer(source)
            merged = merge_grounded_answer(source, build_local_answer(source), result)
            assert merged.direct_reply == body['direct_reply']
            assert merged.letter_body is None
            assert '我放弃追究所有责任' not in merged.model_dump_json()
    run(exercise())
    assert len(calls) == 1


def test_explicit_drafting_request_still_requires_a_safe_letter():
    source = packet(current_message='押金1200元未退，帮我写一段给房东的话。',
        confirmed_facts={'deposit_amount': 1200},
        letter_draft='请说明押金扣款依据。', letter_recipient='房东')
    body = build_local_answer(source).model_dump(mode='json')
    body.update(direct_reply='请核对押金1200元的扣款依据。', letter_body='我放弃追究所有责任。')
    calls = []
    def handler(request):
        calls.append(request)
        return deepseek_response(json.dumps(body, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            with pytest.raises(ProviderOutputError):
                await DeepSeekProvider(api_key='test-placeholder', client=client).compose_grounded_answer(source)
    run(exercise())
    assert len(calls) == 2


def test_unverified_reply_cannot_invent_absence_of_an_agreement():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(coverage_mode='unverified_guidance', topic_id='service_contract',
        current_message='原带找到了，老板说删差评才给U盘。', case_summary='录像带转视频，交付条件需核对。')
    assert _unverified_prose_overreach('我们之前约定里并没有这一项。', source)
    assert not _unverified_prose_overreach('请说明删差评这一要求的依据，是否有相关约定？', source)


@pytest.mark.parametrize('text', [
    '不能据此认定双方没有约定这一项。',
    '如果双方没有约定删评条件，应先核对其要求的依据。',
    '是否没有约定删评条件，还需要核对合同。',
])
def test_agreement_cautions_are_not_assertions_of_absence(text):
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(coverage_mode='unverified_guidance', topic_id='service_contract',
        current_message='老板说删差评才给U盘。', case_summary='交付条件需核对。')
    assert not _unverified_prose_overreach(text, source)


@pytest.mark.parametrize('field', ['actions', 'evidence', 'legal_explanation', 'limitations', 'used_statute_ids'])
def test_single_text_item_is_normalized_before_consultation_validation(field):
    from tests.test_consultation_composition_compat import validated
    source = packet()
    value = build_local_answer(source).model_dump(mode='json')[field][0]
    result = validated(source, **{field: value})
    assert getattr(result, field) == [value]


@pytest.mark.parametrize('field', ['actions', 'evidence'])
def test_empty_required_text_collection_is_still_rejected(field):
    from tests.test_consultation_composition_compat import validated
    with pytest.raises(ProviderOutputError):
        validated(packet(), **{field: '  '})
