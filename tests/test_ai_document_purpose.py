import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent.errors import ProviderOutputError
from app.main import create_app
from app.providers.document_drafting import DocumentComposition, validate_composition
from app.tools.ai_documents import DocumentGenerationRequest, assemble_document
from app.tools.documents import preview_document
from app.tools.schemas import DocumentPreviewRequest
from tests.test_document_generation_api import DraftProvider
from tests.test_pipeline import make_pipeline


FACTS = '相机送修没修好，对方说旧零件丢了。协议写扔之前得我同意，我没同意。他口头说赔，但没说赔多少。'
REQUEST = '请说明旧零件去向和后续维修安排，赔偿金额另行核对。'


@pytest.mark.parametrize('goal', ['写两句发给店里，问校样和取件时间。', '拟一段消息，问校样和取件时间。', '给我两句能发的话，问校样和取件时间。'])
def test_requested_message_is_delivered_without_formal_letter_wrapper(goal):
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='只要求先看校样，还没有确认印刷。', request=goal)
    assert payload.packet().output_format == 'communication'
    body = '请提供电子校样。请告知最早取件日期。'
    result = assemble_document(payload, DocumentComposition(facts=payload.facts, request=body))
    assert result['body'] == body
    assert result['output_format'] == 'communication'
    assert result['missing_fields'] == []


@pytest.mark.parametrize('goal', ['不要写消息，请起草正式交涉函。', '对方让我写两句，我想做情况说明。', '请起草退款申请书。'])
def test_formal_document_is_not_reclassified_from_quoted_or_declined_message(goal):
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='交付时间尚未确定。', request=goal)
    assert payload.packet().output_format == 'document'


@pytest.mark.parametrize('paid', ['本月房租2800元已经支付', '我已经支付2800元房租'])
def test_full_message_may_retain_paid_fact_but_cannot_invent_new_payment(paid):
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='这个月房租2800元已经支付，上门时间未定。', request='拟两句发给房东，保留房租已付，问维修时间和联系人。')
    body = paid + '，请问维修师傅何时上门？请提供维修联系人。'
    assert validate_composition(json.dumps(dict(facts=payload.facts, request=body)), payload.packet())
    for wrong in ['请支付2800元，请告知上门时间。', '我承诺支付2800元，请告知上门时间。', '房租3800元已付，请告知上门时间。']:
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(dict(facts=payload.facts, request=wrong)), payload.packet())


def test_requested_message_cannot_be_empty_with_legacy_unspecified_document_use():
    payload = DocumentGenerationRequest(kind='factual_statement', facts='报告尚未收到。', request='帮我拟一段消息索要报告。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=payload.facts, request='')), payload.packet())


def test_message_request_in_facts_uses_same_delivery_mode_as_request_field():
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='报告没有收到。帮我写两句发给医院，索要报告并询问发送时间。')
    assert payload.packet().output_format == 'communication'
    assert payload.needs_user_request() is False
    quoted = payload.model_copy(update={'facts':'对方让我写两句消息。', 'request':'请起草正式情况说明。'})
    assert quoted.packet().output_format == 'document'


def test_message_past_payment_wording_requires_a_paid_source():
    payload = DocumentGenerationRequest(kind='factual_statement', facts='报价2800元，尚未付款。', request='写两句问维修时间。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=payload.facts, request='我已支付2800元。请告知维修时间。')), payload.packet())


@pytest.mark.parametrize('field', ['facts', 'request'])
@pytest.mark.parametrize('paid', ['我已支付2800元维修费。', '维修费2800元已经支付。', '维修费2800元已付。'])
def test_past_payment_cannot_borrow_another_fee_with_the_same_amount(field, paid):
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='我已付2800元房租。维修费报价2800元，尚未付款。', request='写两句问维修时间。')
    values = dict(facts=payload.facts, request='请告知上门时间。请提供联系人。')
    values[field] = paid + ('请告知上门时间。' if field == 'request' else '')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(values), payload.packet())


@pytest.mark.parametrize('facts,paid', [
    ('乙已经支付2800元房租。', '我已经支付2800元房租。'),
    ('我已经支付2800元房租。', '乙已经支付2800元房租。'),
])
def test_past_payment_cannot_reverse_the_payer(facts, paid):
    payload = DocumentGenerationRequest(kind='factual_statement', facts=facts, request='写两句问上门时间。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=facts, request=paid+'请告知上门时间。')), payload.packet())


@pytest.mark.parametrize('paid', ['我已经支付2800元房租。', '房租2800元已经支付。', '房租2800元已付。'])
def test_past_payment_keeps_the_same_payer_amount_and_fee(paid):
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='我已付2800元房租。维修费报价2800元，尚未付款。', request='写两句问维修时间。')
    body = paid+'请告知上门时间。'
    assert validate_composition(json.dumps(dict(facts=payload.facts, request=body)), payload.packet()).request == body


def test_past_payment_cannot_add_a_current_month():
    payload = DocumentGenerationRequest(kind='factual_statement', facts='我已付2800元房租。', request='写两句问维修时间。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=payload.facts,
            request='本月房租2800元已经支付。请告知上门时间。')), payload.packet())


@pytest.mark.parametrize('facts', [
    '我住店后已经支付780元房费。前台说会发电子发票，但还没约定发送时间，我目前没有收到。',
    '用户已支付780元房费，前台承诺会发送电子发票，但截至目前用户尚未收到，且双方未约定具体的发送时间。',
])
def test_hotel_message_keeps_source_paid_room_fee_with_a_user_narrative(facts):
    payload = DocumentGenerationRequest(kind='factual_statement', document_use='negotiation',
        facts='我住店后已经支付780元房费。前台说会发电子发票，但还没约定发送时间，我目前没有收到。',
        request='帮我拟两句微信发给酒店，索要电子发票并问发送时间，已支付780元这点要保留。消息里先不谈赔偿，不要写成酒店已经开票。')
    body = '我已支付780元房费。请问电子发票预计何时发送？'
    assert validate_composition(json.dumps(dict(facts=facts, request=body)), payload.packet()).request == body


@pytest.mark.parametrize('payer', ['乙', '对方', '他', '我朋友'])
def test_hotel_message_cannot_turn_another_payers_room_fee_into_users(payer):
    payload = DocumentGenerationRequest(kind='factual_statement',
        facts=f'{payer}住店后已经支付780元房费。', request='写两句问电子发票发送时间。')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=payload.facts,
            request='用户已支付780元房费。请告知电子发票发送时间。')), payload.packet())


def source(use, **changes):
    return DocumentGenerationRequest(**(dict(kind='factual_statement', facts=FACTS,
        request=REQUEST, document_use=use, recipient='维修店', sender='小王',
        date='2026年10月30日') | changes))


def test_use_and_complaint_party_reach_model_packet_without_free_template_changes():
    payload = source('complaint', recipient='投诉平台', counterparty='维修店')
    assert payload.packet().document_use == 'complaint'
    assert payload.packet().counterparty == '维修店'
    free = preview_document(DocumentPreviewRequest(kind=payload.kind, facts=payload.facts))
    assert free['title'] == '情况说明' and '事实经过：' in free['body']


def test_same_case_produces_use_specific_deliverables():
    prose = DocumentComposition(facts=FACTS, request=REQUEST)
    negotiation = assemble_document(source('negotiation'), prose)
    complaint = assemble_document(source('complaint', recipient='投诉平台', counterparty='维修店'), prose)
    statement = assemble_document(source('statement', recipient='', request=''),
        DocumentComposition(facts=FACTS, request=''))
    assert negotiation['title'] == '事项核对函'
    assert '致：维修店' in negotiation['body']
    assert negotiation['body'].index(FACTS) < negotiation['body'].index(REQUEST)
    assert complaint['title'] == '投诉申请书'
    assert '接收单位：投诉平台' in complaint['body']
    assert '被投诉对象：维修店' in complaint['body']
    assert complaint['body'].index(REQUEST) < complaint['body'].index(FACTS)
    assert statement['title'] == '情况说明'
    assert '致：' not in statement['body'] and '【待填写：接收人】' not in statement['body']
    assert '具体请求' not in statement['body'] and '接收人' not in statement['missing_fields']
    assert all(FACTS in doc['body'] for doc in (negotiation, complaint, statement))


def test_complaint_missing_parties_and_explicit_optional_data_are_preserved():
    doc = assemble_document(source('complaint', recipient='', counterparty='',
        amount='200元', deadline='协商后确定'), DocumentComposition(facts=FACTS, request=REQUEST))
    assert '接收单位' in doc['missing_fields'] and '被投诉对象' in doc['missing_fields']
    assert '【待填写：接收单位】' in doc['body']
    assert '【待填写：被投诉对象】' in doc['body']
    assert '200元' in doc['body'] and '协商后确定' in doc['body']


@pytest.mark.parametrize('facts', [FACTS, '对方要求我赔偿2000元。', '如果想退款，我该怎么办？'])
@pytest.mark.parametrize('use', ['negotiation', 'complaint'])
def test_action_document_requires_actual_user_request_before_model_call(facts, use):
    assert source(use, facts=facts, request='').needs_user_request()


def test_colloquial_request_in_facts_does_not_require_duplicate_form_field():
    payload = source('negotiation', facts=FACTS + '我希望先说明旧零件去向。', request='')
    assert payload.packet().document_use == 'negotiation'
    assert not payload.needs_user_request()
    assert not source('statement', request='').needs_user_request()


@pytest.mark.parametrize('goal', ['我就想先弄清旧零件去哪了。', '我现在只想先拿回旧件。',
    '我只是想让店里说明去向。', '我这次想先核对维修安排。'])
def test_natural_first_person_goals_in_narrative_need_no_template_rewrite(goal):
    payload = source('negotiation', facts=FACTS + goal, request='')
    assert not payload.needs_user_request()
    assert validate_composition(json.dumps(dict(facts=FACTS, request='请核实旧零件去向。')), payload.packet())


@pytest.mark.parametrize('text', ['店家说我就想先核实赔偿。', '我只是想问是否可以赔偿。',
    '如果我想先拿回旧件，是否可以？', '我现在不想要求赔偿。'])
def test_others_hypotheses_questions_and_withdrawals_are_not_user_goals(text):
    assert source('negotiation', facts=text, request='').needs_user_request()


def test_action_document_cannot_silently_drop_request_stated_in_narrative():
    payload = source('negotiation', facts=FACTS + '我希望先说明旧零件去向。', request='')
    with pytest.raises(ProviderOutputError):
        assemble_document(payload, DocumentComposition(facts=FACTS, request=''))


@pytest.mark.parametrize('use', ['negotiation', 'complaint'])
def test_assembly_cannot_append_unreviewed_original_request(use):
    with pytest.raises(ProviderOutputError):
        assemble_document(source(use), DocumentComposition(facts=FACTS, request=''))


@pytest.mark.parametrize('use', [None, 'statement'])
def test_statement_supplement_can_be_in_reviewed_facts_without_appending_instructions(use):
    payload = source(use, request='补充：店家声称可以丢弃，但我没有授权。只整理经过，不新增诉求。')
    facts = FACTS + '店家声称可以丢弃，但我没有授权。'
    doc = assemble_document(payload, DocumentComposition(facts=facts, request=''))
    assert facts in doc['body']
    assert '只整理经过' not in doc['body']
    assert '为处理上述事项' not in doc['body']


@pytest.mark.parametrize('goal', ['我现在只想先拿回200元。', '我想先把200元拿回来。'])
def test_colloquial_money_back_keeps_actual_refund_amount(goal):
    payload = source('negotiation', facts='已支付2000元，已消费1800元。'+goal, request='')
    assert not payload.needs_user_request()
    assert validate_composition(json.dumps(dict(facts=payload.facts, request='请退还200元。')), payload.packet())
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=payload.facts, request='请退还2000元。')), payload.packet())


def test_retrieving_parts_does_not_authorize_refunding_background_payment():
    payload = source('negotiation', facts='已支付2000元。我现在只想先拿回旧零件。', request='')
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=payload.facts, request='请退还2000元。')), payload.packet())


@pytest.mark.parametrize('changes', [dict(document_use='lawsuit'), dict(counterparty='x'*121),
    dict(counterparty='维修店\n法院'), dict(counterparty='sk-secret123456789012345678901234')])
def test_purpose_fields_reject_invalid_or_unsafe_input(changes):
    with pytest.raises(ValidationError):
        source('complaint', **changes)


@pytest.mark.parametrize('use', ['negotiation', 'complaint', 'statement'])
def test_document_use_never_authorizes_added_refund_amount_or_consent(use):
    payload = source(use, facts='已支付2000元，消费1800元。我不同意扣款。', request='先退还200元。')
    for value in (dict(facts=payload.facts, request='请退还2000元。'),
                  dict(facts=payload.facts, request='我同意扣款。')):
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(value), payload.packet())


def test_api_rejects_missing_request_without_spending_a_model_call(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    calls = []
    class Provider(DraftProvider):
        async def generate_document(self, packet, **kwargs):
            calls.append(packet)
            return await super().generate_document(packet, **kwargs)
    pipeline.provider = Provider()
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        result = client.post('/api/tools/documents/generate', json=dict(
            kind='factual_statement', facts=FACTS, document_use='negotiation'))
        assert result.status_code == 422
        assert result.json()['detail']['code'] == 'document_request_required'
        assert '希望' in result.text
    assert calls == []


def test_named_party_digits_do_not_authorize_added_money():
    payload = source('complaint', facts='商家未交付商品。', request='请核对履行情况。', counterparty='711便利店')
    valid = dict(facts='711便利店未交付商品。', request='请核对履行情况。')
    assert validate_composition(json.dumps(valid), payload.packet())
    for invalid in (dict(facts='711便利店欠款711元。', request=valid['request']),
                    dict(facts=valid['facts'], request='请退还711元。')):
        with pytest.raises(ProviderOutputError):
            validate_composition(json.dumps(invalid), payload.packet())


@pytest.mark.parametrize('name', ['711', '711元', '711万元'])
def test_bare_number_in_party_field_is_not_general_numeric_evidence(name):
    payload = source('complaint', facts='商家未交付商品。', request='请核对履行情况。', counterparty=name)
    with pytest.raises(ProviderOutputError):
        validate_composition(json.dumps(dict(facts=f'商家欠款{name}。', request='请核对履行情况。')), payload.packet())
