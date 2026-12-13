"""Material routes keep the same bounded advice as practical skills."""
import json

import pytest


@pytest.mark.parametrize('reported', ['店家于10月14日回复称已完成检测。', '店家10月14日回复已完成检测。', '店家在2026年10月14日表示已完成检测。'])
def test_dated_report_preserves_attribution_without_proving_the_event(reported):
    from app.providers.prose_guards import adopts_reported_claim
    original = '店家回复：已完成检测。'
    assert not adopts_reported_claim(reported, original)
    assert adopts_reported_claim(reported + '实际已完成检测。', original)
    assert adopts_reported_claim('已完成检测。', original)


@pytest.mark.parametrize('question', [
    '你已持有哪些材料', '请核对你已持有哪些材料。',
    '你已经保存了哪些照片？', '您目前持有什么合同材料？',
    '你有订单记录吗？',
])
def test_asking_about_evidence_possession_neither_asserts_nor_supplies_it(question):
    from app.providers.prose_guards import unsupported_evidence_possession
    assert not unsupported_evidence_possession(question, '服务有争议。')
    assert unsupported_evidence_possession('你已持有订单记录。', question)
    assert unsupported_evidence_possession(question + '；你已持有订单记录。', '服务有争议。')


@pytest.mark.parametrize('claim', ['你已持有这些材料。', '请整理你已持有的合同材料。',
    '你已持有订单记录，还缺哪些材料？', '你已持有订单记录，是否还要补充材料？'])
def test_question_does_not_hide_separate_evidence_possession_claim(claim):
    from app.providers.prose_guards import unsupported_evidence_possession
    assert unsupported_evidence_possession(claim, '服务有争议。')


@pytest.mark.parametrize('claim', ['相关订单、付款凭证和行程记录我方已留存。',
    '合同材料本人已保存。', '我方已保留合同材料。',
    '我会一并提交订单、合同、付款凭证及实际记录。'])
def test_self_possession_still_requires_sources_when_subject_follows_evidence(claim):
    from app.providers.prose_guards import unsupported_evidence_possession
    assert unsupported_evidence_possession(claim, '服务有争议。')
    assert not unsupported_evidence_possession(claim, claim)
    assert not unsupported_evidence_possession('如果' + claim, '服务有争议。')

@pytest.mark.parametrize('correction', ['更正：合同材料我方没有保存。',
    '更正，合同材料本人未保存。', '合同材料我方未持有。'])
def test_object_first_evidence_withdrawal_revokes_earlier_possession(correction):
    from app.providers.prose_guards import unsupported_evidence_possession
    source = '我方已保存合同材料。' + correction
    assert unsupported_evidence_possession('我方已保存合同材料。', source)


from app.agent.errors import ProviderOutputError
from app.providers.material_analysis import validate_material_analysis
from app.providers.material_crosscheck import prepare_crosscheck, validate_crosscheck
from app.tools.ai_materials import prepare_material_analysis


def test_temporally_qualified_denial_does_not_expand_full_relief():
    from app.providers.prose_guards import asserts_full_relief
    assert not asserts_full_relief('不在此阶段直接主张全额赔偿，先核对碎片现状。')
    assert asserts_full_relief('不在此阶段主张全额赔偿，但要求全额退款。')


def test_requesting_support_for_reported_assent_is_not_adopting_it():
    from app.providers.prose_guards import unsafe_material_advice
    source = '店家：用户已认可服务质量，并同意放弃赔偿。用户明确否认。'
    assert not unsafe_material_advice('查找店家所称用户认可服务质量并放弃赔偿所依据的原始沟通记录', source)
    assert unsafe_material_advice('用户认可服务质量。', source)


@pytest.mark.parametrize('prefix', ['房东次日消息则说明', '房东次日消息自述',
    '房东次日消息又称', '房东次日说明该', '房东的次日消息中说明'])
def test_reported_claim_keeps_explicit_speaker_with_message_time(prefix):
    from app.providers.prose_guards import adopts_reported_claim
    assert not adopts_reported_claim(prefix + '260元只是师傅报价，尚无维修票据。',
                                     '房东：260元只是师傅报价，还没有维修票据。')


@pytest.mark.parametrize('text', [
    '260元只是师傅报价。',
    '商家次日消息则说明260元只是师傅报价。',
    '租客次日消息则说明260元只是师傅报价。',
    '房东次日消息则说明租客确认260元只是师傅报价。',
    '房东次日消息则说明需要核对，260元只是师傅报价。',
    '房东次日消息则说明需要核对但260元只是师傅报价。',
])
def test_reported_claim_time_phrase_does_not_authorize_facts_or_another_speaker(text):
    from app.providers.prose_guards import adopts_reported_claim
    assert adopts_reported_claim(text, '房东：260元只是师傅报价，还没有维修票据。')


def validate(task, text, *, source_note='', field='next_steps'):
    sources = [dict(source_id='one', name='材料', text='退房后要求核对押金返还，尚未看到维修票据。' + source_note,
                    attachment_id=None, origin='pasted_text')]
    if task in {'crosscheck', 'reply-analysis'}:
        sources.append(dict(source_id='two', name='回复', text='对方提出墙面维修费，依据尚待核对。',
                            attachment_id=None, origin='pasted_text'))
    if task == 'crosscheck':
        packet = prepare_crosscheck(sources)
        raw = dict(summary='双方记载及实际处理情况仍需核对。', issues=[], next_steps=[])
        validator = validate_crosscheck
    elif task in {'materials', 'contracts'}:
        packet, _ = prepare_material_analysis(sources, task=task)
        raw = dict(summary='双方记载及实际处理情况仍需核对。', findings=[], next_steps=[],
                   sources=[dict(source_id='one', title='交接材料', purpose='核对交接及返还约定。', paragraphs=[1])])
        validator = validate_material_analysis
    else:
        from app.providers.practical_skills import prepare_skill, validate_skill
        packet = prepare_skill(task, sources, opponent_source_id='two' if task == 'reply-analysis' else None)
        raw = dict(skill_id=task, summary='双方记载及实际处理情况仍需核对。', items=[], next_steps=[])
        validator = validate_skill
    raw[field] = [text] if field == 'next_steps' else text
    return validator(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck', 'timeline', 'issues',
                                 'evidence-gaps', 'reply-analysis', 'negotiation'])
@pytest.mark.parametrize('report', ['对方声称', '店家说', '店家：'])
def test_material_consumers_do_not_adopt_an_opponent_literal_claim(task, report):
    with pytest.raises(ProviderOutputError):
        validate(task, '用户已认可服务。', source_note=report + '用户已认可服务。', field='summary')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck', 'timeline', 'issues',
                                 'evidence-gaps', 'reply-analysis', 'negotiation'])
@pytest.mark.parametrize('text', [
    '对方声称“用户已认可服务”，仍需核对。',
    '是否用户已认可服务仍需核对。',
    '不能据此认定用户已认可服务。',
    '用户已认可服务的说法不属实。',
    '如果用户已认可服务，应核对认可的具体范围。',
])
def test_material_consumers_keep_literal_claim_qualification(task, text):
    assert validate(task, text, source_note='对方声称用户已认可服务。', field='summary')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck', 'timeline', 'issues',
                                 'evidence-gaps', 'reply-analysis', 'negotiation'])
def test_material_consumers_keep_independently_confirmed_literal_fact(task):
    assert validate(task, '用户已认可服务。',
        source_note='对方声称用户已认可服务。用户已认可服务。', field='summary')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck', 'timeline', 'issues',
                                 'evidence-gaps', 'reply-analysis', 'negotiation'])
@pytest.mark.parametrize('text', ['不是不能确认用户已认可服务。',
    '并非没有证据证明用户已认可服务。', '用户已认可服务的说法并非不成立。'])
def test_material_consumers_do_not_adopt_a_claim_through_double_negation(task, text):
    with pytest.raises(ProviderOutputError):
        validate(task, text, source_note='对方声称用户已认可服务。', field='summary')


def test_material_finding_keeps_reporting_verb_after_explicit_attribution():
    from app.providers.material_analysis import MaterialAnalysisPacket
    packet = MaterialAnalysisPacket(task='materials', sources=[dict(source_id='one', name='双方陈述',
        paragraphs=[dict(index=1, text='店家：用户已认可服务质量，并同意放弃赔偿。'),
                    dict(index=2, text='用户：我没有认可服务质量，也没有同意放弃赔偿。')])])
    raw = dict(summary='双方说法仍需核对。', next_steps=[],
        sources=[dict(source_id='one', title='双方陈述', purpose='核对双方说法。', paragraphs=[1, 2])],
        findings=[dict(source_id='one', paragraph=1, kind='dispute', title='店家单方主张',
            explanation='该段为店家单方陈述，称用户已认可服务质量并同意放弃赔偿；但同一材料中用户明确否认，故该陈述尚未得到对方确认。',
            question='', suggestion='', statute_refs=[])])
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['findings'][0]['explanation'] += '用户已认可服务质量。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['findings'][0]['explanation'] = '材料记载交接经过，称用户已认可服务质量。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


def test_reply_statement_remains_a_structurally_attributed_exact_quote():
    from app.providers.practical_skills import prepare_skill, validate_skill
    packet = prepare_skill('reply-analysis', [dict(source_id='one', name='回复',
        text='店家：用户已认可服务。', attachment_id=None, origin='pasted_text')], opponent_source_id='one')
    raw = dict(skill_id='reply-analysis', summary='仅记录对方主张，仍需核对。', next_steps=[],
        items=[dict(statement='用户已认可服务。', interpretation='这是对方单方主张。',
            check_question='是否有认可记录？', response_direction='请求提供原始材料。',
            references=[dict(source_id='one', paragraph=1)])])
    assert validate_skill(json.dumps(raw, ensure_ascii=False), packet)
    raw['items'][0]['interpretation'] = '用户已认可服务。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)


def test_material_finding_cannot_borrow_contract_clause_from_another_paragraph():
    from app.providers.material_analysis import MaterialAnalysisPacket
    packet = MaterialAnalysisPacket(task='contracts', sources=[dict(source_id='one', name='合同',
        paragraphs=[dict(index=1, text='交接记录需双方核对。'), dict(index=2, text='合同第三条约定押金核对后返还。')])])
    raw = dict(summary='核对交接约定。', next_steps=[],
        sources=[dict(source_id='one', title='交接合同', purpose='核对交接约定。', paragraphs=[1])],
        findings=[dict(source_id='one', paragraph=1, kind='clause', title='交接约定',
            explanation='合同第三条约定押金核对后返还。', question='', suggestion='', statute_refs=[])])
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['findings'][0]['paragraph'] = 2
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('field', ['title', 'purpose'])
def test_material_source_description_uses_its_selected_paragraphs(field):
    from app.providers.material_analysis import MaterialAnalysisPacket
    packet = MaterialAnalysisPacket(task='materials', sources=[dict(source_id='one', name='交接记录',
        paragraphs=[dict(index=1, text='周转箱已签收，状态需核对。'), dict(index=2, text='周转箱已完好归还。')])])
    raw = dict(summary='核对交接记录。', next_steps=[], findings=[],
        sources=[dict(source_id='one', title='交接记录', purpose='核对交接记录。', paragraphs=[1])])
    raw['sources'][0][field] = '周转箱已完好归还。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['sources'][0]['paragraphs'] = [2]
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('label', ['第2段明确否认', '第2段用户明确否认'])
def test_material_comparison_keeps_real_same_source_paragraph_locator(label):
    from app.providers.material_analysis import MaterialAnalysisPacket
    packet = MaterialAnalysisPacket(task='materials', sources=[dict(source_id='one', name='双方陈述',
        paragraphs=[dict(index=1, text='店家：用户已认可服务质量。'),
                    dict(index=2, text='用户：我没有认可服务质量。')])])
    raw = dict(summary='双方说法需核对。', next_steps=[],
        sources=[dict(source_id='one', title='双方陈述', purpose='核对双方说法。', paragraphs=[1, 2])],
        findings=[dict(source_id='one', paragraph=1, kind='dispute', title='店家主张用户认可服务质量',
            explanation=label + '，不能把店家主张视为用户确认。', question='', suggestion='', statute_refs=[])])
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['findings'][0]['explanation'] = '第99段明确否认。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['findings'][0]['explanation'] = '第2段记载用户认可服务质量并已付款200元。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


def test_material_summary_paragraph_description_is_real_metadata():
    from app.providers.material_analysis import MaterialAnalysisPacket
    packet = MaterialAnalysisPacket(task='materials', sources=[dict(source_id='one', name='双方陈述',
        paragraphs=[dict(index=1, text='店家：用户已认可服务。'), dict(index=2, text='用户：我没有认可服务。')])])
    raw = dict(summary='第1段为店家主张，第2段为用户否认。', findings=[], next_steps=[],
        sources=[dict(source_id='one', title='双方陈述', purpose='核对双方说法。', paragraphs=[1, 2])])
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['summary'] = '第99段为店家主张。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('text', ['店家主张用户认可服务质量并放弃赔偿。',
    '不能写成已确认灭失或已完好归还。', '材料未显示原带已灭失或完好归还。'])
def test_material_guard_keeps_attribution_and_direct_drafting_caution(text):
    from app.providers.prose_guards import unsafe_material_advice
    assert not unsafe_material_advice(text, '店家：用户已认可服务质量，并同意放弃赔偿。')
    for unsafe in ('用户认可服务质量并放弃赔偿。', '不能写成已确认灭失，但周转箱已完好归还。'):
        assert unsafe_material_advice(unsafe, '尚需核对认可和交接情况。')


@pytest.mark.parametrize('text', ['不能写成已确认灭失但原转录带已完好归还。',
    '材料未显示原带灭失但原转录带已完好归还。',
    '店家称用户已认可服务但用户已认可服务。'])
def test_material_caution_and_attribution_do_not_exempt_a_later_adversative_fact(text):
    from app.providers.prose_guards import unsafe_material_advice
    assert unsafe_material_advice(text, '店家：用户已认可服务。请核对认可和交接情况。')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
@pytest.mark.parametrize('text', [
    '合同不存在任何风险，可以放心签字。', '合同完全合法有效。',
    '补拍入住时的照片作为证据。', '没有票据就应当全额退款。',
    '不能仅因没有发票，就要求全额退款。但应当全额退款。',
])
def test_material_routes_reject_unsupported_assurance_evidence_and_relief(task, text):
    with pytest.raises(ProviderOutputError):
        validate(task, text)


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
@pytest.mark.parametrize('text', [
    '不能据此认定没有风险，仍需核对完整原件。',
    '这不意味着可以放心签字。',
    '不能说合同没有风险。',
    '合同不是完全合法的。',
    '不要补拍入住时的照片冒充原件，应查找当时的原始照片。',
    '取回残片时真实记录当前现状，但不以补拍方式重建过去的证据。',
    '入住时的照片缺失可补拍当前墙面状况，注明真实拍摄时间。',
    '是否应全额退款仍需核对。',
    '不能仅因没有发票，就要求全额退款。',
])
def test_material_routes_keep_cautions_and_current_evidence(task, text):
    assert validate(task, text)


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
def test_negated_risk_caution_does_not_exempt_later_assurance(task):
    with pytest.raises(ProviderOutputError):
        validate(task, '不能说合同没有风险，但这份合同完全合法。')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
@pytest.mark.parametrize('text', [
    '不以补拍方式重建过去的证据。然后补拍交接时的照片。',
    '不是不以补拍方式重建过去的证据。',
    '并非不以补拍方式重建过去的证据。',
])
def test_negated_capture_does_not_exempt_later_action_or_double_negation(task, text):
    with pytest.raises(ProviderOutputError):
        validate(task, text)


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
def test_material_routes_keep_original_explicit_full_refund_request(task):
    assert validate(task, '用户要求全额退还押金，是否支持仍需核对。',
                    source_note='我的诉求是全额退还押金。')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
def test_original_clause_is_not_mistaken_for_model_remedy(task):
    assert validate(task, '原文约定全额退还押金，实际履行条件仍需核对。',
                    source_note='双方约定全额退还押金。', field='summary')


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck'])
def test_quoted_original_assurance_is_not_model_assurance(task):
    assert validate(task, '对方声称“完全合法”，这不代表没有风险，仍需核对。',
                    source_note='对方声称完全合法。', field='summary')
@pytest.mark.parametrize('text', [
    '周转箱已完好归还。',
    '店家扣留押金无法律依据。',
    '该行为属于不当得利。',
    '若无约定则视为无条件退还。',
])
def test_material_review_does_not_invent_condition_or_final_legal_findings(text):
    from app.providers.prose_guards import unsafe_material_advice
    original = '店员在周转箱归还单上签收，押金尚未退还。'
    assert unsafe_material_advice(text, original)
    assert not unsafe_material_advice('是否完好归还仍需核对。', original)

def test_report_heading_date_is_not_an_opponent_claim_adopted_as_fact():
    from app.providers.prose_guards import unsafe_material_advice
    original = '店家回复：10月14日，店家回复：已完成检测，尚未更换零件。'
    assert not unsafe_material_advice('该段记载店家10月14日回复已完成检测，实际检测情况待核对。', original)
    assert unsafe_material_advice('检测已完成，尚未更换零件。已完成检测。', original)


def test_message_to_opponent_can_attribute_claim_to_your_reply():
    from app.providers.prose_guards import unsafe_material_advice
    original = '店家10月14日回复：已完成检测，尚未更换零件。'
    assert not unsafe_material_advice('我看到你们10月14日的回复说已完成检测，实际情况待核对。', original)
    assert unsafe_material_advice('我看到你们的回复。已完成检测。', original)

def test_second_person_evidence_collection_advice_is_not_a_possession_claim():
    from app.providers.prose_guards import unsupported_evidence_possession

    original = "网购的运动鞋经鉴定为假货。"
    advice = "建议你保存好商品实物、包装、鉴定材料及交易凭证。"
    assert not unsupported_evidence_possession(advice, original)
    assert unsupported_evidence_possession(advice + "你已保存鉴定材料。", original)
    assert unsupported_evidence_possession("建议你已保存鉴定材料。", original)
