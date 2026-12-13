"""Evidence-contract tests, not a substitute for semantic or legal acceptance."""
import asyncio
import json

import pytest

from app.agent.models import UsageInfo
from app.providers.content_review import (ContentReviewRequired, ContentReviewUnavailable,
    build_review_packet, parse_review, review_payload)
from app.providers.material_crosscheck import CrossCheckPacket, CrossCheckProse


def test_plain_payment_statement_is_not_rewritten_as_unknown_payment():
    from app.providers.document_drafting import DocumentDraftPacket, DocumentComposition
    original = DocumentDraftPacket(kind='refund_request', tone='plain',
        facts='我向乙购买二手相机，支付1800元。合同、付款记录和聊天尚待核对。',
        request='仅要求退货并返还1800元，不要求惩罚性赔偿。')
    candidate = DocumentComposition(facts='我向乙购买二手相机，并支付了1800元。合同、付款记录和聊天尚待核对。',
        request=original.request)
    assert build_review_packet('document', original, candidate)
    for fact in ['相机报价1800元。', '我准备支付1800元。', '对方要求支付1800元。', '我没有支付1800元。',
                 '准备付款，支付1800元。', '对方要求我付款，支付1800元。', '如果确认购买；支付1800元。', '支付1800元？']:
        with pytest.raises(ContentReviewRequired):
            build_review_packet('document', original.model_copy(update={'facts':fact}), candidate)


@pytest.mark.parametrize('task', ['document', 'consultation'])
def test_content_review_rejects_new_future_refusal_before_model_review(task):
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    from tests.test_grounding import packet
    text = '请提供工资结算明细，并告知付款日期。到账前我不会签离职确认单。'
    if task == 'document':
        original = DocumentDraftPacket(kind='factual_statement', tone='plain', output_format='communication',
            facts='我还没有签离职确认单，工资到账尚未核实。', request='索要工资结算明细并询问付款日期。')
        candidate = DocumentProse(facts=original.facts, request=text)
        valid = candidate.model_copy(update={'request':'我还没有签离职确认单，到账尚未核实。请提供工资结算明细并告知付款日期。'})
    else:
        original = packet(current_message='我还没有签离职确认单，工资到账尚未核实。索要工资结算明细并询问付款日期。',
            case_summary='工资到账待核对。', topic_id='service_contract', verified_statutes=[])
        candidate = GroundedAnswerDraft(direct_reply='需核对工资记录。', actions=['索要记录。'],
            evidence=['保留答复。'], letter_body=text)
        valid = candidate.model_copy(update={'letter_body':'我还没有签离职确认单，到账尚未核实。请提供工资结算明细并告知付款日期。'})
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet(task, original, candidate)
    assert caught.value.review_issues[0]['category'] == 'unsupported_commitment'
    assert build_review_packet(task, original, valid)


@pytest.mark.parametrize('extra', ['请退还该款。', '请返还无争议押金。', '请退费。'])
def test_material_draft_cannot_add_a_refund_to_the_specific_message(extra):
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    source = packet(current_message='我想知道怎么核对，写两句索要扣费明细和维修记录。',
        case_summary='押金扣款有争议。', topic_id='service_contract', verified_statutes=[])
    draft = GroundedAnswerDraft(direct_reply='取得后核对各项目与相应凭证。', actions=['索要记录。'],
        evidence=['保留原件。'], letter_body='请提供扣费明细和维修记录。' + extra)
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', source, draft)
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':'请提供扣费明细和维修记录。请说明各项费用的计算依据。'}))


@pytest.mark.parametrize('action', ['公开发布', '变更交付地点', '接受分期安排'])
@pytest.mark.parametrize('field', ['direct_reply', 'actions', 'letter_body', 'request'])
def test_no_permission_to_decide_does_not_become_user_opposition(action, field):
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    from tests.test_grounding import packet
    goal = f'请拟一段消息询问安排。不要替我同意{action}。'
    if field == 'request':
        original = DocumentDraftPacket(kind='factual_statement', document_use='negotiation',
            tone='plain', facts='安排尚待核对。', request=goal)
        candidate = DocumentProse(facts=original.facts, request=f'请告知安排。我不同意{action}。')
        task = 'document'
    else:
        original = packet(current_message=goal, topic_id='service_contract', verified_statutes=[])
        candidate = GroundedAnswerDraft(direct_reply='安排尚待核对。', actions=['询问安排。'],
            evidence=['保留原始沟通。'], letter_body='请告知安排。')
        text = f'你不同意{action}。' if field == 'direct_reply' else f'我不同意{action}。'
        candidate = candidate.model_copy(update={field: [text] if field == 'actions' else text})
        task = 'consultation'
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet(task, original, candidate)
    assert caught.value.review_issues[0]['category'] == 'unsupported_commitment'
    assert caught.value.repair_feedback['candidate_path'] == ('actions[0]' if field == 'actions' else field)


@pytest.mark.parametrize('wording', ['请告知安排。是否公开发布另行确认。',
                                   '请告知安排。不得替我决定是否公开发布。'])
def test_no_decision_instruction_permits_neutral_outgoing_request(wording):
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    original = DocumentDraftPacket(kind='factual_statement', document_use='negotiation', tone='plain',
        facts='交付安排待核对。', request='请询问安排，不要替我同意公开发布。')
    assert build_review_packet('document', original, DocumentProse(facts=original.facts, request=wording))
    opposed = original.model_copy(update={'facts': '我明确不同意公开发布，交付安排待核对。'})
    assert build_review_packet('document', opposed, DocumentProse(facts=opposed.facts,
        request='请告知安排。我不同意公开发布。'))
    requested_opposition = original.model_copy(update={'request': '我不同意公开发布，请告知安排。不要替我同意公开发布。'})
    assert build_review_packet('document', requested_opposition, DocumentProse(facts=original.facts,
        request='请告知安排。我不同意公开发布。'))


@pytest.mark.parametrize('claim', [
    '学校对已经尽到教育管理职责这一事实承担举证责任，受害方仍应证明相应其他责任要件。',
    '承运人对不可抗力免责事由承担举证责任。',
    '不能笼统说举证责任由学校承担，应区分谁证明什么。',
    '是否所有举证责任由医院承担，需结合具体争点分析。',
    '本段只讨论学校已经尽到教育、管理职责的证明。举证责任由学校承担。',
    '商家声称：\n举证责任由消费者承担。\n这只是商家的说法，不能据此确定证明责任。',
])
def test_scoped_proof_burden_and_questions_remain_reviewable(claim):
    from app.agent.grounding import GroundedAnswerDraft
    from tests.test_grounding import packet
    original = packet(current_message='双方分别需要证明什么？', current_goal=None)
    candidate = GroundedAnswerDraft(direct_reply=claim, actions=['核对记录。'], evidence=['保留原始材料。'])
    assert build_review_packet('consultation', original, candidate)


@pytest.mark.parametrize('text', ['是否不同意公开发布，仍由你决定。',
    '店员说你不同意公开发布；这仅为店员说法，仍需核对。',
    '如果你不同意公开发布，可另行明确告知对方。'])
def test_no_decision_guard_does_not_reject_questions_conditions_or_reported_positions(text):
    from app.agent.grounding import GroundedAnswerDraft
    from tests.test_grounding import packet
    original = packet(current_message='请拟消息问安排，不要替我同意公开发布。',
        topic_id='service_contract', verified_statutes=[])
    candidate = GroundedAnswerDraft(direct_reply=text, actions=['询问安排。'],
        evidence=['保留原始沟通。'], letter_body='请告知安排。')
    assert build_review_packet('consultation', original, candidate)


def test_latest_withdrawal_of_opposition_cannot_be_restored_from_history():
    from app.agent.grounding import GroundedAnswerDraft
    from tests.test_grounding import packet
    original = packet(current_message='之前不同意公开发布的表态撤回，是否同意还没决定。不要替我同意公开发布。',
        case_summary='用户之前不同意公开发布。', topic_id='service_contract', verified_statutes=[])
    original = original.model_copy(update={'review_sources': ['用户原话：我不同意公开发布。']})
    candidate = GroundedAnswerDraft(direct_reply='你不同意公开发布。', actions=['询问安排。'],
        evidence=['保留原始沟通。'])
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', original, candidate)


@pytest.mark.parametrize('action', ['公开发布', '变更交付地点', '延期交付'])
def test_assistant_no_decision_instruction_is_not_outgoing_prose(action):
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    original = DocumentDraftPacket(kind='factual_statement', document_use='negotiation', tone='plain',
        facts='安排待核对。', request=f'请问交付安排，不要替我同意{action}。')
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('document', original, DocumentProse(facts=original.facts,
            request=f'请告知交付安排。不要替我同意{action}。'))
    assert caught.value.review_issues[0]['category'] == 'unresolved_request'
    assert build_review_packet('document', original, DocumentProse(facts=original.facts,
        request=f'请告知交付安排。是否同意{action}另行确认。'))
    recipient_request = original.model_copy(update={'request': f'请告知交付安排，请勿擅自{action}。'})
    assert build_review_packet('document', recipient_request, DocumentProse(facts=original.facts,
        request=f'请告知交付安排，请勿擅自{action}。'))


@pytest.mark.parametrize('action', ['要求退费', '申请仲裁', '提出索赔'])
def test_temporary_exclusion_cannot_become_an_unqualified_decision(action):
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    original = DocumentDraftPacket(kind='factual_statement', document_use='negotiation', tone='plain',
        facts='争议待核对。', request=f'请提供记录，暂不{action}。')
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('document', original, DocumentProse(facts=original.facts,
            request=f'请提供记录。我不{action}。'))
    assert caught.value.review_issues[0]['category'] == 'unresolved_request'
    assert build_review_packet('document', original, DocumentProse(facts=original.facts,
        request=f'请提供记录。我暂不{action}。'))
    with pytest.raises(ContentReviewRequired):
        build_review_packet('document', original, DocumentProse(facts=original.facts,
            request='请提供记录。'))


@pytest.mark.parametrize('field', ['request', 'letter_body'])
@pytest.mark.parametrize('missing', ['temporary', 'payment'])
def test_outgoing_message_preserves_explicit_temporary_and_payment_boundaries(field, missing):
    from app.agent.grounding import GroundedAnswerDraft
    from app.providers.document_drafting import DocumentDraftPacket, DocumentProse
    from tests.test_grounding import packet
    goal = '写两句索要校样和取件日期。暂不要求退款，不承诺付620元。'
    complete = '请提供校样并告知取件日期。暂不要求退款，也不承诺支付620元。'
    text = complete.replace('暂不要求退款，', '') if missing == 'temporary' else complete.replace('，也不承诺支付620元', '')
    if field == 'request':
        original = DocumentDraftPacket(kind='factual_statement', document_use='negotiation',tone='plain',
            facts='对方报价620元，尚未付款。',request=goal)
        candidate = DocumentProse(facts=original.facts, request=text)
        task='document'
    else:
        original=packet(current_message=goal,case_summary='对方报价620元，尚未付款。')
        candidate=GroundedAnswerDraft(direct_reply='先核对校样和取件日期。',actions=['联系店家。'],
            evidence=['保存沟通记录。'],letter_body=text)
        task='consultation'
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet(task,original,candidate)
    assert caught.value.repair_feedback['candidate_path']==field
    assert build_review_packet(task,original,candidate.model_copy(update={field:complete}))


@pytest.mark.parametrize('goal', [
    '店家说我暂不要求退款。请提供记录。',
    '如果我暂不要求退款，请提供记录。',
    '我暂不要求退款吗？请提供记录。',
    '暂不要求退款，消息里不要提退款。请提供记录。',
    '不承诺付620元，消息里不要提付款。请提供记录。',
    '暂不要求退款，现在改为要求退款。请提供记录。',
    '如果我不承诺付620元，请提供记录。',
    '店家说我不承诺付620元。请提供记录。',
])
def test_outgoing_boundary_check_keeps_reported_hypothetical_and_omitted_topics(goal):
    from app.providers.document_drafting import DocumentDraftPacket,DocumentProse
    original=DocumentDraftPacket(kind='factual_statement',document_use='negotiation',tone='plain',
        facts='材料待核对。',request=goal)
    assert build_review_packet('document',original,DocumentProse(facts=original.facts,request='请提供记录。'))


def test_one_repair_receives_sentence_material_and_boundary_omissions_together():
    from app.providers.document_drafting import DocumentDraftPacket,DocumentProse
    original=DocumentDraftPacket(kind='factual_statement',document_use='negotiation',tone='plain',
        facts='对方报价350元，未付款。',
        request='写两句索要交接记录和检测报告。暂不提出索赔，不承诺支付350元。')
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('document',original,DocumentProse(facts=original.facts,request='请提供交接记录。'))
    feedback=caught.value.repair_feedback['required_correction']
    assert all(term in feedback for term in ['2句','检测报告','暂不提出索赔','不承诺支付350元'])


@pytest.mark.parametrize('objection', ['不接受扣款', '不认可加修收费', '不承认责任'])
def test_requested_letter_keeps_user_objection_even_if_analysis_has_it(objection):
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    source = packet(current_message=f'我{objection}。请写两句索要相关记录，并告诉我怎么核对。',
        case_summary='费用有争议。', topic_id='service_contract', verified_statutes=[])
    draft = GroundedAnswerDraft(direct_reply=f'你{objection}，取得后逐项核对记录。',
        actions=['索要记录。'], evidence=['保留原件。'], letter_body='请提供相关记录。请说明各项依据。')
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', source, draft)
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':f'我{objection}，请提供相关记录。请说明各项依据。'}))


@pytest.mark.parametrize('objection,body', [
    ('不接受扣款', '在收到并核对上述材料前，我不接受该扣款。'),
    ('不认可收费', '在店家提供记录前，我不认可该收费。'),
    ('不承认责任', '在核对材料之前，我不承认该责任。'),
])
def test_unconditional_user_objection_cannot_be_limited_until_records_arrive(objection, body):
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    source = packet(current_message=f'请写两句索要记录，我{objection}。',
        case_summary='费用争议待核对。', topic_id='service_contract', verified_statutes=[])
    draft = GroundedAnswerDraft(direct_reply='先核对记录。', actions=['索要记录。'],
        evidence=['保留原件。'], letter_body='请提供记录。' + body)
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', source, draft)
    assert caught.value.review_issues[0]['category'] == 'unresolved_request'
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':f'请提供记录。我{objection}，收到材料后另行核对。'}))
    conditional = source.model_copy(update={'current_message':f'请写两句索要记录，{body}'})
    assert build_review_packet('consultation', conditional, draft)


@pytest.mark.parametrize('title,parts', [
    ('前台接收与转交均未核验箱内设备状态', ['前台接收未核验箱内设备状态', '转交未核验箱内设备状态']),
    ('送修和取回都未开机', ['送修未开机', '取回未开机']),
    ('入库及出库均有清点记录', ['入库有清点记录', '出库有清点记录']),
])
def test_compound_title_requires_review_of_each_claim_with_original_scope(title, parts):
    original = CrossCheckPacket(sources=[
        dict(source_id='a', name='第一份', paragraphs=[dict(index=1, text='接收时未拆箱，当日转交。')]),
        dict(source_id='b', name='第二份', paragraphs=[dict(index=1, text='后来开箱。')])])
    candidate = CrossCheckProse(summary='具体经过待核对。', issues=[dict(kind='gap', title=title,
        explanation='转交时是否检查未记载。', question='', suggestion='',
        references=[dict(source_id='a', paragraph=1)])], next_steps=[])
    review = build_review_packet('crosscheck', original, candidate)
    full = next(u for u in review.units if u.path == 'issues[0].title')
    claims = [u for u in review.units if u.path.startswith('issues[0].title.claims[')]
    assert len(claims) == len(parts)
    for unit, part in zip(claims, parts):
        assert f'待核对分项：{part}' in unit.text
        assert unit.allowed_source_ids == full.allowed_source_ids
        assert unit.required_source_groups == full.required_source_groups
    assert not [u for u in review.units if u.path.startswith('summary.claims[')]


@pytest.mark.parametrize('goal,missing,complete', [
    ('只要求提供检测结果和旧件清单，不要求退款。', '请提供检测结果。', '请提供检测结果和旧件清单。'),
    ('请发素材目录、保存期限说明。', '请发素材目录。', '请发素材目录和保存期限说明。'),
    ('索要验光数据及加工记录。', '请给加工记录。', '请提供验光数据及加工记录。'),
])
def test_document_review_requires_each_explicit_material_request(goal, missing, complete):
    from app.providers.document_drafting import DocumentDraftPacket, DocumentComposition
    original = DocumentDraftPacket(kind='factual_statement', tone='plain', facts='服务事项待核对。', request=goal)
    candidate = DocumentComposition(facts=original.facts, request=missing)
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('document', original, candidate)
    assert caught.value.review_issues[0]['category'] == 'unresolved_request'
    assert build_review_packet('document', original, candidate.model_copy(update={'request':complete}))


@pytest.mark.parametrize('claim', [
    '草稿未经签字付款，不构成已成立的合同。',
    '用户尚未付款或签字，因此目前不存在已成立或已同意的合同条款。尚不能判断条款效力。',
])
def test_unsigned_contract_draft_cannot_prove_no_contract_exists(claim):
    from tests.test_ai_material_analysis import task, prose
    from app.providers.material_analysis import MaterialAnalysisComposition
    original, _ = task('contracts')
    raw = prose(original)
    raw['summary'] = claim
    with pytest.raises(ContentReviewRequired):
        build_review_packet('materials', original, MaterialAnalysisComposition(**raw))
    raw['summary'] = '尚不能仅凭草稿未签字判断合同未成立，是否另有合意或履行待核对。'
    assert build_review_packet('materials', original, MaterialAnalysisComposition(**raw))


@pytest.mark.parametrize('record,action', [
    ('聊天里没有写我同意开始备料。', '备料'),
    ('记录未记载我授权拆机。', '拆机'),
    ('材料中未显示用户同意加做项目。', '加做项目'),
])
def test_missing_assent_record_cannot_be_rewritten_as_an_absolute_denial(record, action):
    from app.tools.ai_materials import prepare_material_analysis
    from app.providers.material_analysis import MaterialAnalysisComposition
    from tests.test_ai_material_analysis import prose, source
    original, _ = prepare_material_analysis(source(record), task='contracts')
    raw = prose(original)
    raw['findings'] = []
    raw['summary'] = '现有摘录不完整，其他沟通待核对。'
    raw['next_steps'] = [f'沟通中明确我未授权{action}。']
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('materials', original, MaterialAnalysisComposition(**raw))
    assert caught.value.review_issues[0]['category'] == 'unsupported_fact'
    for text in (f'本次材料未见同意{action}的记录，其他沟通待核对。',
                 f'如果确实未授权{action}，可据实向对方说明。',
                 f'不要将缺少记录写成我未授权{action}。'):
        raw['next_steps'] = [text]
        assert build_review_packet('materials', original, MaterialAnalysisComposition(**raw))
    original, _ = prepare_material_analysis(source(record + f'我明确没有授权{action}。'), task='contracts')
    raw['next_steps'] = [f'沟通中明确我未授权{action}。']
    assert build_review_packet('materials', original, MaterialAnalysisComposition(**raw))


def test_two_sentence_request_does_not_publish_a_four_sentence_message():
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    original = packet(current_message='请写两句消息，索要检测报告。')
    candidate = GroundedAnswerDraft(direct_reply='可先索要报告。', actions=['保留回复。'], evidence=['核对记录。'],
        letter_body='你好。我是顾客。请给检测报告。谢谢。')
    with pytest.raises(ContentReviewRequired): build_review_packet('consultation', original, candidate)


def test_negotiation_skill_also_enforces_requested_message_length():
    from tests.test_negotiation_skill import negotiation, SOURCES
    from app.providers.practical_skills import validate_skill, prepare_skill
    original = prepare_skill('negotiation', SOURCES, focus='请写两句消息。')
    raw = negotiation()
    raw['items'][0]['message_draft'] = '请提供说明。请核对记录。请告知安排。谢谢。'
    final = validate_skill(json.dumps(raw,ensure_ascii=False), original)
    with pytest.raises(ContentReviewRequired): build_review_packet('skill',original,final)


def test_proposed_collection_wrong_review_reference_retries_review_not_candidate():
    from app.providers.content_review import ContentReviewProtocolError
    from tests.test_practical_skills import SOURCES, prose
    from app.providers.practical_skills import prepare_skill, validate_skill
    original = prepare_skill('evidence-gaps', SOURCES)
    final = validate_skill(json.dumps(prose('evidence-gaps'),ensure_ascii=False),original)
    packet = build_review_packet('skill',original,final)
    unit = next(u for u in packet.units if '.needed_materials[' in u.path)
    other = next(s for s in packet.sources if s.path=='sources[1].paragraphs[0].text')
    raw = dict(units=[dict(unit_id=unit.unit_id,status='supported',category=None,
        references=[dict(source_id=other.source_id,quote=other.text)])],unresolved_needs=[])
    with pytest.raises(ContentReviewProtocolError) as caught:parse_review(json.dumps(raw),packet)
    assert caught.value.repair_feedback['reason']=='review_reference_scope'


@pytest.mark.parametrize('text', ['朋友转述仅作线索，不作证据使用。', '这段转述不能作为证据。'])
def test_reported_source_is_not_categorically_excluded_from_evidence(text):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    original = grounding_packet(current_message='朋友转述对方说视频太大，我没直接问过。')
    candidate = GroundedAnswerDraft(direct_reply=text, actions=['保留原话。'], evidence=['保存记录。'])
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', original, candidate)


def test_reported_source_can_be_qualified_without_automatic_exclusion():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    candidate = GroundedAnswerDraft(direct_reply='朋友转述不等于对方确实这样说，先保留来源和原话，其证明力待结合其他材料判断。',
        actions=['保留原话。'], evidence=['保存记录。'])
    assert build_review_packet('consultation', grounding_packet(), candidate)


def test_consultation_protocol_fault_keeps_source_bound_missing_request_for_candidate_repair():
    from dataclasses import replace
    packet = replace(comparison(), task='consultation')
    raw = assessment(packet)
    raw['units'][0]['references'] = []
    source = next(s for s in packet.sources if s.role == 'material_statement')
    raw['unresolved_needs'] = [dict(source_id=source.source_id,
        excerpt_id=source.source_id + '.e1', category='unresolved_request')]
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(raw), packet)
    assert any(i['category'] == 'unresolved_request' and i['excerpt'] in source.text
               for i in caught.value.review_issues)


def test_empty_positive_references_request_complete_review_without_acceptance():
    from app.providers.content_review import ContentReviewProtocolError
    packet = comparison()
    raw = assessment(packet)
    raw['units'][0]['references'] = []
    with pytest.raises(ContentReviewProtocolError) as caught:
        parse_review(json.dumps(raw), packet)
    assert caught.value.repair_feedback['reason'] == 'missing_review_reference'
    assert caught.value.repair_feedback['candidate_path'] == packet.units[0].path
    raw['units'][1].update(status='unsupported', category='unsupported_fact')
    with pytest.raises(ContentReviewRequired):
        parse_review(json.dumps(raw), packet)


def test_review_uses_server_excerpt_ids_with_exact_source_text():
    packet = comparison()
    payload = json.loads(review_payload(packet)['messages'][1]['content'])
    sources = {s['source_id']: s for s in payload['sources']}
    for original in packet.sources:
        assert ''.join(x['text'] for x in sources[original.source_id]['excerpts']) == original.text
    raw = assessment(packet)
    def replace_refs(node):
        if isinstance(node, dict):
            if 'source_id' in node and 'quote' in node:
                selected = sources[node['source_id']]['excerpts'][0]
                node.pop('quote')
                node['excerpt_id'] = selected['excerpt_id']
            else:
                for v in node.values(): replace_refs(v)
        elif isinstance(node, list):
            for v in node: replace_refs(v)
    replace_refs(raw)
    assert parse_review(json.dumps(raw), packet) is None
    for fault in ['missing', 'wrong_source', 'both', 'one_side']:
        changed = json.loads(json.dumps(raw))
        ref = changed['units'][0]['references'][0]
        if fault == 'missing': ref['excerpt_id'] = 's999.e1'
        if fault == 'wrong_source': ref['source_id'] = changed['units'][0]['references'][1]['source_id']
        if fault == 'both': ref['quote'] = '甲记录：本次交接的设备已经交给乙。'
        if fault == 'one_side': changed['comparisons'][1]['stage']['references'].pop()
        with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(changed), packet)
    raw['units'][0].update(status='unsupported', category='unsupported_fact')
    with pytest.raises(ContentReviewRequired): parse_review(json.dumps(raw), packet)


def test_review_requests_source_grounded_explanation_for_positive_and_negative_units():
    packet=comparison()
    request=review_payload(packet)
    payload=json.loads(request['messages'][1]['content'])
    unit_schema=payload['response_schema']['$defs']['_UnitAssessment']
    assert 'explanation' in unit_schema['required']
    assert unit_schema['properties']['explanation']['minLength']==1
    assert '每个事实与法律结论' in request['messages'][0]['content']
    assert len(payload['units'])==len(packet.units)
    assert payload['comparisons']


@pytest.mark.parametrize('field', ['direct_reply', 'letter_body'])
def test_consultation_cannot_promote_chat_to_proven_possession(field):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    original = grounding_packet(current_message='摄像工作室说原始视频太大不方便给，只想核对素材目录。')
    candidate = GroundedAnswerDraft(direct_reply='请核对素材目录。',actions=['索取目录。'],evidence=['保留回复。'])
    candidate = candidate.model_copy(update={field:'保存对方说视频太大的聊天记录，这能证明素材客观存在且由对方持有。'})
    with pytest.raises(ContentReviewRequired): build_review_packet('consultation',original,candidate)


def test_excerpt_protocol_keeps_long_conditional_analysis_reviewable_and_bounded():
    from app.providers.content_review import ReviewSource, ReviewUnit, ReviewPacket
    text = ''.join(f'条件{index}成立时需核对相应事实。' for index in range(34))
    source = ReviewSource('s1', 'current_message', 'user_statement', text)
    packet = ReviewPacket('consultation', (source,),
        (ReviewUnit('u1','direct_reply',text,('s1',),(('s1',),)),), ())
    payload=json.loads(review_payload(packet)['messages'][1]['content'])
    refs=[dict(source_id='s1',excerpt_id=e['excerpt_id']) for e in payload['sources'][0]['excerpts']]
    raw=dict(units=[dict(unit_id='u1',status='supported',category=None,references=refs)],unresolved_needs=[])
    assert parse_review(json.dumps(raw),packet) is None
    raw['units'][0]['references'].append(refs[0])
    assert parse_review(json.dumps(raw),packet) is None
    raw['units'][0]['references'] *= 2
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(raw),packet)


@pytest.mark.parametrize('source,text,blocked', [
    ('合同解除条件待核对。', '若满足法定条件，您有权解除合同。', False),
    ('没有收到合同。', '您有合同。', True),
    ('宣传写的是四星酒店。', '我这边保留了宣传内容、订单和行程中的相关记录。', True),
    ('店家不承认口头报价。', '我已保存了聊天截图。', True),
    ('我已经保存了聊天截图。', '我已保存了聊天截图。', False),
    ('我已经保存了聊天截图。', '我已保存了聊天截图和付款凭证。', True),
    ('我保存了聊天截图。更正，我没有保存聊天截图。', '我已保存了聊天截图。', True),
    ('宣传写的是四星酒店。', '请查找并保存宣传内容、订单和行程记录。', False),
    ('宣传写的是四星酒店。', '如果你已保存聊天截图，可以提供。', False),
    ('宣传写的是四星酒店。', '我正在整理宣传内容和合同。', True),
    ('我正在整理合同。', '我正在整理合同。', False),
    ('宣传写的是四星酒店。', '我会查找相关材料，之后再补充。', False),
    ('宣传写的是四星酒店。', '请核对你已持有哪些材料。', False),
    ('你已持有哪些材料？', '你已持有合同材料。', True),
])
def test_claimed_evidence_possession_needs_original_support(source,text,blocked):
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    candidate=GroundedAnswerDraft(direct_reply=text,letter_body=text,actions=['核对记录。'],evidence=['保存现有材料。'])
    original=packet(current_message=source,case_summary=source)
    if blocked:
        with pytest.raises(ContentReviewRequired): build_review_packet('consultation',original,candidate)
    else:
        build_review_packet('consultation',original,candidate)


def test_possession_repair_identifies_the_exact_unsupported_claim_and_field():
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    text = '请说明处理方案。相关订单、付款凭证和行程记录我方已留存。'
    candidate = GroundedAnswerDraft(direct_reply='请核对记录。', letter_body=text,
        actions=['核对记录。'], evidence=['查找相关材料。'])
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', packet(current_message='宣传与实际服务有差异。'), candidate)
    feedback = caught.value.repair_feedback
    assert feedback['candidate_path'] == 'letter_body'
    assert feedback['candidate_text'] == text
    assert '相关订单、付款凭证和行程记录我方已留存' in feedback['required_correction']


@pytest.mark.parametrize('field', ['direct_reply', 'letter_body', 'actions', 'evidence', 'limitations', 'next_question'])
def test_amount_description_does_not_support_completed_payment(field):
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    text = '凭证用于核对已付寄养费900元。'
    candidate = GroundedAnswerDraft(direct_reply='请核对订单。', actions=['核对记录。'],
        evidence=['查找相关材料。']).model_copy(update={field: [text] if field in {'actions', 'evidence', 'limitations'} else text})
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', packet(current_message='寄养费900元。'), candidate)
    assert caught.value.repair_feedback['candidate_path'] == (field + '[0]' if isinstance(getattr(candidate, field), list) else field)
    build_review_packet('consultation', packet(current_message='我支付了900元寄养费。'), candidate)


def test_final_review_reports_payment_and_evidence_faults_in_one_repair():
    from tests.test_grounding import packet
    from app.agent.grounding import GroundedAnswerDraft
    candidate = GroundedAnswerDraft(direct_reply='请向宠物店索要记录，并保留寄养协议、付款凭证。',
        actions=['保存现有记录。'], evidence=['用于核对已付寄养费900元。'],
        letter_body='我已保存寄养合同。请提供照护记录。')
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', packet(current_message='寄养费900元，先要照护记录。'), candidate)
    assert {f['candidate_path'] for f in caught.value.repair_feedback['all_candidate_faults']} == {'evidence[0]', 'letter_body'}


@pytest.mark.parametrize('repaired', [False, True])
def test_payment_list_repair_is_bounded_and_final_text_is_reviewed(repaired):
    from tests.test_grounding import packet
    from app.agent.grounding import build_local_answer
    from app.providers.qwen import QwenProvider
    from tests.test_providers import make_client, deepseek_response
    evidence = '核对寄养费900元的支付情况及相应记录。'
    original = packet(current_message='寄养费900元，先核对寄养记录。',
        topic_id='service_contract', confirmed_facts={'amount': 900},
        direct_answer_draft='先核对寄养记录。', evidence_targets=[evidence])
    calls = []
    def handler(request):
        body = json.loads(request.content); calls.append(body)
        if len(calls) <= 2:
            draft = build_local_answer(original).model_dump()
            draft['evidence'] = [evidence if repaired and len(calls) == 2 else '核对已付寄养费900元的支付情况及相应记录。']
            return deepseek_response(json.dumps(draft))
        review = json.loads(body['messages'][1]['content'])
        return deepseek_response(json.dumps(dict(units=[dict(unit_id=u['unit_id'], status='supported', category=None,
            references=[dict(source_id=s['source_id'], quote=''.join(e['text'] for e in s['excerpts']))
                for s in review['sources'] if s['source_id'] in u['allowed_source_ids'] and s['role'] in {'user_statement', 'statute'}])
            for u in review['units']], unresolved_needs=[])))
    async def exercise():
        async with make_client(handler) as client:
            provider = QwenProvider(api_key='fixture', client=client, content_review_enabled=True)
            if repaired:
                result = await provider.compose_grounded_answer(original)
                assert result.evidence == [evidence]
                review = json.loads(calls[-1]['messages'][1]['content'])
                assert next(u['text'] for u in review['units'] if u['path'] == 'evidence[0]') == evidence
            else:
                with pytest.raises(ContentReviewRequired): await provider.compose_grounded_answer(original)
    asyncio.run(exercise())
    assert len(calls) == (3 if repaired else 2)
    assert 'evidence[0]' in calls[1]['messages'][-1]['content']


def test_appended_communication_cannot_hide_discarded_legal_analysis():
    from app.agent.grounding import build_local_answer
    from tests.test_grounding import packet
    from app.providers.qwen import QwenProvider
    from app.agent.errors import ProviderOutputError
    from tests.test_providers import make_client, deepseek_response
    original=packet(current_message='先找谁、拿什么材料、怎么说？',
        letter_draft='请提供记录。',letter_recipient='对方')
    candidate=build_local_answer(original).model_dump()
    candidate.update(direct_reply='依据民法典第五百七十七条，应当核对约定。',letter_body='请提供记录。')
    calls=[]
    def handler(request):
        calls.append(json.loads(request.content))
        return deepseek_response(json.dumps(candidate))
    async def exercise():
        async with make_client(handler) as client:
            with pytest.raises(ProviderOutputError):
                await QwenProvider(api_key='fixture',client=client,content_review_enabled=True).compose_grounded_answer(original)
    asyncio.run(exercise())
    assert len(calls)==2
    assert all('units' not in json.loads(call['messages'][1]['content']) for call in calls)


@pytest.mark.parametrize('text', [
    '门岗登记仅证明司机乙将餐桌交给门岗丙代收。',
    '维修记录证实设备已经修好。',
    '考勤表能够证明员工实际出勤。',
])
def test_material_record_does_not_itself_authenticate_the_recorded_event(text):
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}',name=f'材料{i}',
        paragraphs=[dict(index=1,text='当事人对记录内容有异议。')]) for i in range(2)])
    final = CrossCheckProse(summary=text,issues=[],next_steps=[])
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('crosscheck',original,final)
    assert caught.value.repair_feedback['candidate_path']=='summary'


@pytest.mark.parametrize('text', [
    '门岗登记记载司机交付，真实性及实际交接尚待核对。',
    '门岗登记不能证明客户已收到餐桌。',
    '请提供能够证明顾客授权的记录。',
    '如经核实记录真实且完整，再判断能否证明实际交付。',
    '店家主张“维修记录证明设备已经修好”，顾客对此有异议。',
    '该记录只能证明材料中存在这项记载，不能证明实际交付。',
])
def test_record_qualification_or_request_is_not_a_proof_assertion(text):
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}',name=f'材料{i}',
        paragraphs=[dict(index=1,text='当事人对记录内容有异议。')]) for i in range(2)])
    assert build_review_packet('crosscheck',original,CrossCheckProse(summary=text,issues=[],next_steps=[]))


def comparison(kind='conflict', texts=None):
    texts = texts or ['甲记录：本次交接的设备已经交给乙。', '乙记录：本次交接的设备没有交给乙。']
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1, text=text)]) for i, text in enumerate(texts)])
    final = CrossCheckProse(summary='请核对本次交接记录。', next_steps=[], issues=[dict(
        kind=kind, title='交接情况', explanation='双方关于本次交接的记载待核对。',
        question='', suggestion='', references=[dict(source_id=f'm{i}', paragraph=1) for i in range(len(texts))])])
    return build_review_packet('crosscheck', original, final)


def assessment(packet, relation='conflict'):
    sources = [s for s in packet.sources if s.role == 'material_statement']
    refs = [dict(source_id=s.source_id, quote=s.text) for s in sources]
    return dict(units=[dict(unit_id=u.unit_id, status='supported', category=None,
        references=refs) for u in packet.units], unresolved_needs=[], comparisons=[dict(
        comparison_id=c.comparison_id, asserted_relation='none' if c.path == 'summary' else relation,
        **{axis: None if c.path == 'summary' or relation == 'none' else dict(status='same', references=refs)
           for axis in ('subject', 'object', 'stage', 'time')}) for c in packet.comparisons])


def test_both_quotes_alone_do_not_establish_comparable_events():
    packet = comparison()
    raw = assessment(packet)
    raw.pop('comparisons')
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(raw), packet)


@pytest.mark.parametrize('rewrites_claim', [True, False])
def test_crosscheck_rewrite_preserves_the_difference_as_a_gap_when_stage_is_unverified(rewrites_claim):
    from app.providers.qwen import QwenProvider
    from tests.test_providers import deepseek_response
    import httpx

    packet = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1, text=value)]) for i, value in enumerate([
            '收据记载已转账押金1500元。', '确认书记载应付押金1200元。'])])
    refs = [dict(source_id='m0', paragraph=1), dict(source_id='m1', paragraph=1)]
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) in (1, 3):
            repaired = len(calls) == 3 and rewrites_claim
            issue = dict(kind='conflict', title='押金数额待核对', question='', suggestion='',
                explanation='收据写已转账1500元；确认书写应付1200元，需核对对应款项。' if repaired
                else '同一笔款项的金额互相矛盾，分别写为1500元和1200元。', references=refs)
            return deepseek_response(json.dumps(dict(summary='请核对押金记录。', issues=[issue], next_steps=[])))
        review = json.loads(body['messages'][1]['content'])
        original = [dict(source_id=s['source_id'], excerpt_id=s['excerpts'][0]['excerpt_id'])
                    for s in review['sources'] if s['role'] == 'material_statement']
        units = [dict(unit_id=u['unit_id'], status='supported', category=None,
            references=[r for r in original if r['source_id'] in u['allowed_source_ids']]) for u in review['units']]
        comparisons = []
        for item in review['comparisons']:
            conflict = item['declared_kind'] == 'conflict' or '金额互相矛盾' in item['text']
            comparisons.append(dict(comparison_id=item['comparison_id'], asserted_relation='conflict' if conflict else 'none',
                **{axis: dict(status='unknown' if axis == 'stage' else 'same', references=original) if conflict else None
                   for axis in ('subject', 'object', 'stage', 'time')}))
        return deepseek_response(json.dumps(dict(units=units, comparisons=comparisons, unresolved_needs=[])))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await QwenProvider(api_key='fixture', client=client, content_review_enabled=True).crosscheck_materials(packet)

    if rewrites_claim:
        result = asyncio.run(exercise())
        assert result.issues[0].kind == 'gap'
        assert [ref.source_id for ref in result.issues[0].references] == ['m0', 'm1']
    else:
        with pytest.raises(ContentReviewRequired):
            asyncio.run(exercise())
    assert len(calls) == 4


@pytest.mark.parametrize('axis', ['subject', 'object', 'stage', 'time'])
@pytest.mark.parametrize('status', ['different', 'unknown'])
@pytest.mark.parametrize('kind', ['conflict', 'support'])
def test_comparison_requires_all_four_axes_to_align(axis, status, kind):
    packet = comparison(kind)
    raw = assessment(packet, kind)
    raw['comparisons'][1][axis]['status'] = status
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(raw), packet)
    assert caught.value.review_issues[0]['category'] == 'source_conflict'
    assert caught.value.repair_feedback['comparison_faults'] == [
        {'candidate_path': 'issues[0]', 'unaligned_dimensions': {axis: status}},
    ]


@pytest.mark.parametrize('corruption', ['one_side', 'invented_quote', 'omitted', 'duplicate', 'deny_kind'])
def test_alignment_evidence_and_all_comparison_targets_are_mandatory(corruption):
    packet = comparison('support' if corruption == 'deny_kind' else 'conflict')
    raw = assessment(packet, 'support' if corruption == 'deny_kind' else 'conflict')
    if corruption == 'one_side': raw['comparisons'][1]['stage']['references'].pop()
    if corruption == 'invented_quote': raw['comparisons'][1]['object']['references'][0]['quote'] = '另一次交接'
    if corruption == 'omitted': raw['comparisons'].pop()
    if corruption == 'duplicate': raw['comparisons'].append(raw['comparisons'][1])
    if corruption == 'deny_kind': raw['comparisons'][1]['asserted_relation'] = 'none'
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(raw), packet)


def test_aligned_true_conflict_and_cautious_gap_are_permitted():
    packet = comparison()
    assert parse_review(json.dumps(assessment(packet)), packet) is None
    packet = comparison('gap')
    assert parse_review(json.dumps(assessment(packet, 'none')), packet) is None
    # The public conflict label means pending differences, not a proven contradiction.
    packet = comparison('conflict')
    assert parse_review(json.dumps(assessment(packet, 'none')), packet) is None


def test_missing_reference_with_negative_alignment_keeps_both_for_candidate_repair():
    packet = comparison()
    raw = assessment(packet)
    title = next(unit for unit in packet.units if unit.path == 'issues[0].title')
    item = next(item for item in raw['units'] if item['unit_id'] == title.unit_id)
    item['references'] = item['references'][:-1]
    raw['comparisons'][1]['subject']['status'] = 'different'
    with pytest.raises(ContentReviewRequired) as caught:
        parse_review(json.dumps(raw), packet)
    assert caught.value.repair_feedback['reason'] == 'required_evidence_not_reviewed'
    assert caught.value.repair_feedback['unit_id'] == title.unit_id
    assert caught.value.repair_feedback['candidate_path'] == title.path
    assert caught.value.repair_feedback['candidate_text'] == title.text
    assert any(item['category'] == 'source_conflict' for item in caught.value.review_issues)


def test_noncomparison_explanation_does_not_hide_another_unsupported_relationship():
    packet = comparison('support')
    raw = assessment(packet, 'support')
    raw['comparisons'][0]['subject'] = dict(status='different', references=raw['units'][0]['references'])
    raw['comparisons'][1]['stage']['status'] = 'different'
    with pytest.raises(ContentReviewRequired):
        parse_review(json.dumps(raw), packet)
    raw['comparisons'][1]['stage']['status'] = 'same'
    parse_review(json.dumps(raw), packet)
    raw['comparisons'][0]['subject']['references'][0]['quote'] = '伪造原话'
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(raw), packet)


def test_crosscheck_does_not_invent_a_sendable_reply_when_none_was_requested():
    from app.providers.material_crosscheck import validate_crosscheck
    packet = CrossCheckPacket(sources=[dict(source_id=f'm{i}',name=f'材料{i}',
        paragraphs=[dict(index=1,text='请提供检测照片。')]) for i in range(2)],focus='请比较材料。')
    result = validate_crosscheck(json.dumps(dict(summary='请核对记录。',issues=[],
        next_steps=['保存原件。', '可发送文字：我们正在核实是否发送检测照片，请您补充情况。'])),packet)
    assert result.next_steps == ['保存原件。']


@pytest.mark.parametrize('defect', ['all_materials', 'past_processing', 'absence_as_event'])
def test_crosscheck_candidate_defects_are_repaired_before_model_review(defect):
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}',name=f'材料{i}',
        paragraphs=[dict(index=1,text='安排检测；尚未决定是否维修。')]) for i in range(3)])
    candidate = CrossCheckProse(summary='核对检测。',next_steps=[],issues=[dict(kind='gap',title='检测照片尚未提供' if defect=='absence_as_event' else '检测记录',
        explanation='三份材料均未包含检测照片。' if defect=='all_materials' else '检测结果待核对。',
        question='是否完成检测？',suggestion='补充更换下来的零件照片。' if defect=='past_processing' else '索取检测照片。',
        references=[dict(source_id='m0',paragraph=1)])])
    with pytest.raises(ContentReviewRequired): build_review_packet('crosscheck',original,candidate)


def test_candidate_reference_feedback_identifies_actual_missing_source():
    from app.providers.content_review import ContentReviewProtocolError
    packet = comparison('gap')
    from dataclasses import replace
    target = next(u for u in packet.units if u.path == 'issues[0].explanation')
    source = next(s for s in packet.sources if s.role == 'material_statement')
    packet = replace(packet, units=tuple(replace(u, allowed_source_ids=tuple(
        sid for sid in u.allowed_source_ids if sid != source.source_id)) if u == target else u for u in packet.units))
    with pytest.raises(ContentReviewProtocolError) as caught:
        parse_review(json.dumps(assessment(packet, 'none')), packet)
    feedback = caught.value.repair_feedback
    assert feedback['candidate_path'] == target.path
    assert feedback['reference_fault']['source_path'] == source.path
    assert feedback['reference_fault']['quote'] == source.text
    assert feedback['all_reference_faults'][0]['candidate_path'] == target.path


def test_law_review_links_complete_units_without_repeating_the_whole_answer():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import build_local_answer
    original = grounding_packet()
    candidate = build_local_answer(original)
    review = build_review_packet('consultation', original, candidate)
    citation = next(u for u in review.units if u.path.startswith('used_statute_ids['))
    assert 'u1' in citation.text
    assert candidate.direct_reply not in citation.text
    assert review.units[0].text == candidate.direct_reply
    assert citation.required_source_groups


@pytest.mark.parametrize('message,expected', [
    ('授课质量严重不符，申请退费。', 'service_quality'),
    ('机构已经停业。', 'closure'),
    ('不是授课质量不符，只想问退费。', None),
    ('如果机构停业怎么办？', None),
    ('质量不符而且机构停业。', None),
    ('机构停业了吗？', None),
    ('我之前说机构停业，现在更正为仍在营业。', None),
    ('听说机构停业，我没核实。', None),
    ('如果不能退费，机构停业该怎么办？', None),
    ('合同写着机构停业可以退款。', None),
])
def test_explicit_dispute_label_is_not_a_proven_legal_condition(message, expected):
    from app.providers.deepseek import _explicit_enum_value
    definition = {'type': 'enum', 'value_labels': {'service_quality': ['服务质量不符'], 'closure': ['机构停业']}}
    assert _explicit_enum_value(message, definition) == expected


@pytest.mark.parametrize('message', ['设备已经交付了吗？', '材料记载设备已经交付，我并未确认。',
    '我之前说设备已经交付，现在撤回。', '假如客户付款，设备已经交付之后怎么办？'])
def test_enum_supplement_cannot_promote_questions_reports_or_retractions(message):
    from app.providers.deepseek import _explicit_enum_value
    definition = {'type': 'enum', 'value_labels': {'delivered': ['设备已经交付']}}
    assert _explicit_enum_value(message, definition) is None


@pytest.mark.parametrize('quote,accepted', [
    ('当事人一方迟延履行债务致使不能实现合同目的。', True),
    ('当事人一方迟延履行债务致使实现合同目的。', False),
    ('当事人一方迟延履行债务导致不能实现合同目的。', False),
])
def test_only_terminal_statute_punctuation_can_be_reanchored(quote, accepted):
    from tests.test_grounding import packet as grounding_packet, general_statute
    from app.agent.grounding import GroundedAnswerDraft
    law = general_statute().model_copy(update={'verified_text': '当事人一方迟延履行债务致使不能实现合同目的；'})
    original = grounding_packet(verified_statutes=[law])
    candidate = GroundedAnswerDraft(direct_reply='需结合约定核对。', actions=['核对记录。'], evidence=['保存原文。'], used_statute_ids=[law.statute_id])
    review = build_review_packet('consultation', original, candidate)
    facts = next(s for s in review.sources if s.role == 'user_statement')
    statute = next(s for s in review.sources if s.role == 'statute')
    rows = [dict(unit_id=u.unit_id, status='supported', category=None,
        references=[dict(source_id=facts.source_id, quote=facts.text)] +
        ([dict(source_id=statute.source_id, quote=quote)] if u.path.startswith('used_statute_ids[') else [])) for u in review.units]
    if accepted:
        parse_review(json.dumps(dict(units=rows, unresolved_needs=[])), review)
    else:
        with pytest.raises(ContentReviewUnavailable):
            parse_review(json.dumps(dict(units=rows, unresolved_needs=[])), review)


@pytest.mark.parametrize('changed,accepted', [('第五百七十七条 当事人不履行义务。', True),
    ('第五百七十七条 当事人履行义务。', False)])
def test_statute_whitespace_can_reanchor_without_changing_words(changed, accepted):
    from app.providers.content_review import ReviewPacket, ReviewSource, ReviewUnit
    packet = ReviewPacket('consultation', (ReviewSource('s1','statutes[0]','statute','第五百七十七条\u3000当事人不履行义务。'),),
        (ReviewUnit('u1','direct_reply','核对义务。',('s1',),(('s1',),)),), ())
    raw = json.dumps(dict(units=[dict(unit_id='u1',status='supported',category=None,
        references=[dict(source_id='s1',quote=changed)])],unresolved_needs=[]))
    if accepted:
        parse_review(raw, packet)
    else:
        with pytest.raises(ContentReviewUnavailable): parse_review(raw, packet)


@pytest.mark.parametrize('repair_passes', [False, True])
def test_consultation_negative_review_repairs_candidate_once_and_rechecks_all(repair_passes):
    from app.agent.grounding import build_local_answer
    from tests.test_grounding import packet as grounding_packet
    from app.providers.qwen import QwenProvider
    from tests.test_providers import make_client, deepseek_response
    original = grounding_packet(current_message='请先核对维修记录。', direct_answer_draft='请先核对维修记录。')
    calls = []
    def handler(request):
        body = json.loads(request.content); calls.append(body)
        if len(calls) in (1, 3):
            draft = build_local_answer(original).model_dump()
            if len(calls) == 3:
                draft['direct_reply'] = '请先核对维修记录，再根据原始记录核对。'
            return deepseek_response(json.dumps(draft))
        review = json.loads(body['messages'][1]['content'])
        passed = repair_passes and len(calls) == 4
        return deepseek_response(json.dumps(dict(units=[dict(unit_id=u['unit_id'],
            status='supported' if passed else 'uncertain', category=None if passed else 'missing_condition',
            references=[dict(source_id=s['source_id'], quote=''.join(e['text'] for e in s['excerpts'])) for s in review['sources']
                        if s['source_id'] in u['allowed_source_ids'] and s['role'] in {'user_statement', 'statute'}])
            for u in review['units']], unresolved_needs=[])))
    async def exercise():
        async with make_client(handler) as client:
            provider = QwenProvider(api_key='fixture', client=client, content_review_enabled=True)
            if repair_passes:
                result = await provider.compose_grounded_answer(original)
                assert result.direct_reply.startswith('请先核对维修记录，再根据原始记录核对。')
                assert result.direct_reply == json.loads(calls[-1]['messages'][1]['content'])['units'][0]['text']
            else:
                with pytest.raises(ContentReviewRequired):
                    await provider.compose_grounded_answer(original)
    asyncio.run(exercise())
    assert len(calls) == 4
    assert calls[2]['messages'][-1]['role'] == 'user'
    first = json.loads(calls[1]['messages'][1]['content'])
    final = json.loads(calls[3]['messages'][1]['content'])
    assert first['sources'] == final['sources']
    assert first['units'][0]['text'] != final['units'][0]['text']


@pytest.mark.parametrize('repair_kind', ['gap', 'support'])
@pytest.mark.parametrize('negative_label', [False, True])
def test_compatible_stages_require_candidate_repair_not_review_relabeling(repair_kind, negative_label):
    from app.providers.qwen import QwenProvider
    from tests.test_providers import deepseek_response
    import httpx
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1, text=text)]) for i, text in enumerate([
            '客服称退款申请已提交。', '财务记录尚未打款。', '客户称尚未到账。'])])
    candidate = dict(summary='申请、打款和到账是不同环节。', next_steps=[], issues=[dict(
        kind='support', title='不同环节可并存', explanation='申请已提交与尚未打款可以同时成立，尚缺打款凭证。',
        question='', suggestion='', references=[dict(source_id='m0', paragraph=1), dict(source_id='m1', paragraph=1)])])
    calls = []
    def handler(request):
        body = json.loads(request.content); calls.append(body)
        if len(calls) in (1, 3):
            if len(calls) == 3:
                candidate['issues'][0]['kind'] = repair_kind
            return deepseek_response(json.dumps(candidate))
        review = json.loads(body['messages'][1]['content'])
        refs = [dict(source_id=s['source_id'], quote=''.join(e['text'] for e in s['excerpts'])) for s in review['sources'] if s['role']=='material_statement']
        return deepseek_response(json.dumps(dict(units=[dict(unit_id=u['unit_id'],
            status='unsupported' if negative_label and u['path']=='issues[0].kind' and candidate['issues'][0]['kind']=='support' else 'supported',
            category='source_conflict' if negative_label and u['path']=='issues[0].kind' and candidate['issues'][0]['kind']=='support' else None,
            references=[r for r in refs if r['source_id'] in u['allowed_source_ids']]) for u in review['units']], unresolved_needs=[], comparisons=[dict(
                comparison_id=c['comparison_id'], asserted_relation='none', subject=None, object=None, stage=None, time=None)
                for c in review['comparisons']])))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture', client=client, content_review_enabled=True)
            if repair_kind == 'gap':
                result = await provider.crosscheck_materials(original)
                assert result.issues[0].kind == 'gap'
                assert result.issues[0].explanation == candidate['issues'][0]['explanation']
            else:
                with pytest.raises((ContentReviewUnavailable, ContentReviewRequired)):
                    await provider.crosscheck_materials(original)
    asyncio.run(exercise())
    assert len(calls) == 4
    assert '上稿未通过核对' in calls[2]['messages'][-1]['content']


def test_crosscheck_cannot_omit_requested_sendable_message():
    from app.providers.material_crosscheck import validate_crosscheck
    from app.agent.errors import ProviderOutputError
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1, text=text)]) for i, text in enumerate([
            '客服称申请已提交。', '财务记录尚未打款。'])], focus='区分申请和打款，拟一段消息询问进度。')
    candidate = dict(summary='申请和打款是不同环节。', issues=[], next_steps=['向客服询问进度。'])
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(candidate), original)
    candidate['next_steps'] = ['可发送文字：请提供申请记录，并说明当前打款进度。']
    assert validate_crosscheck(json.dumps(candidate), original).next_steps == candidate['next_steps']


def test_summary_cannot_bypass_alignment_with_no_conflict_issue():
    packet = comparison('gap')
    raw = assessment(packet, 'none')
    raw['comparisons'][0].update(asserted_relation='conflict', **{
        axis: dict(status='unknown', references=[]) for axis in ('subject', 'object', 'stage', 'time')})
    with pytest.raises(ContentReviewRequired): parse_review(json.dumps(raw), packet)


def test_review_payload_hides_undeclared_law_but_keeps_original_raw_sources():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = grounding_packet()
    final = GroundedAnswerDraft(direct_reply='请核对。', actions=['核对约定。'], evidence=['保存原文。'])
    packet = build_review_packet('consultation', source, final)
    payload = json.loads(review_payload(packet)['messages'][1]['content'])
    assert not any(s['role'] == 'statute' for s in payload['sources'])
    assert any(s['role'] == 'user_statement' for s in payload['sources'])


@pytest.mark.parametrize('fault', ['missing_raw', 'forbidden_law'])
def test_invalid_evidence_can_be_reassessed_once_without_changing_candidate(fault):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerComposition
    from app.providers.qwen import QwenProvider
    original = grounding_packet(current_message='460元是报价，我没付款也没同意修灯。',
        confirmed_facts={'counterparty': '维修店'})
    candidate = GroundedAnswerComposition(direct_reply=original.current_message, actions=['请提供检测照片。'],
        evidence=['保存报价记录。'], provider='qwen', model='fixture', usage=UsageInfo(total_tokens=10))
    packet = build_review_packet('consultation', original, candidate)
    raw = next(s for s in packet.sources if s.role == 'user_statement')
    bad = next(s for s in packet.sources if s.role == ('extracted_fact' if fault == 'missing_raw' else 'statute'))
    calls = []
    class Provider(QwenProvider):
        async def _request(self, payload):
            calls.append(payload)
            ref = bad if len(calls) == 1 else raw
            data = dict(units=[dict(unit_id=u.unit_id, status='supported', category=None,
                references=[dict(source_id=ref.source_id, quote=ref.text)]) for u in packet.units], unresolved_needs=[])
            return json.dumps(data), UsageInfo(total_tokens=7), 'fixture'
    result = asyncio.run(Provider(api_key='fixture', content_review_enabled=True)._review_candidate(
        'consultation', original, candidate, []))
    assert len(calls) == 2
    assert result.direct_reply == candidate.direct_reply and result.usage.total_tokens == 24
    first = json.loads(calls[0]['messages'][1]['content'])
    retry = json.loads(calls[1]['messages'][1]['content'])
    assert first['sources'] == retry['sources'] and first['units'] == retry['units']
    assert retry['repair_feedback']


@pytest.mark.parametrize('negative', [False, True])
def test_repeat_bad_evidence_stops_and_negative_review_is_never_retried(negative):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerComposition
    from app.providers.qwen import QwenProvider
    source = grounding_packet(confirmed_facts={'counterparty': '维修店'})
    candidate = GroundedAnswerComposition(direct_reply='待核对。', actions=['核对约定。'],
        evidence=['保存原文。'], provider='qwen', model='fixture', usage=UsageInfo(total_tokens=10))
    packet = build_review_packet('consultation', source, candidate)
    extracted = next(s for s in packet.sources if s.role == 'extracted_fact')
    calls = []
    class Provider(QwenProvider):
        async def _request(self, payload):
            calls.append(payload)
            units = [dict(unit_id=u.unit_id, status='supported', category=None,
                references=[dict(source_id=extracted.source_id, quote=extracted.text)]) for u in packet.units]
            if negative: units[-1].update(status='unsupported', category='unsupported_fact')
            return json.dumps(dict(units=units, unresolved_needs=[])), UsageInfo(total_tokens=7), 'fixture'
    with pytest.raises(ContentReviewRequired if negative else ContentReviewUnavailable) as caught:
        asyncio.run(Provider(api_key='fixture', content_review_enabled=True)._review_candidate(
            'consultation', source, candidate, []))
    assert len(calls) == (1 if negative else 2)
    assert caught.value.usage.total_tokens == 10 + 7 * len(calls)


@pytest.mark.parametrize('texts,axis', [
    (['财务记录：已经提交退款申请。', '客户消息：尚未收到退款。'], 'stage'),
    (['清点记录：昨天仓库没有货物。', '清点记录：今天仓库有货物。'], 'time'),
    (['维修记录：甲的电脑已交付。', '维修记录：乙的电脑未交付。'], 'subject'),
    (['验收记录：甲收到显示器。', '验收记录：甲未收到键盘。'], 'object'),
])
def test_unrelated_coexisting_records_do_not_pass_as_conflicts(texts, axis):
    packet = comparison(texts=texts)
    raw = assessment(packet)
    # Reference-backed expected alignment is an engineering fixture, not model scoring.
    raw['comparisons'][1][axis]['status'] = 'different'
    with pytest.raises(ContentReviewRequired): parse_review(json.dumps(raw), packet)


def test_review_marks_suggestions_as_suggestions_and_requires_raw_fact_sources():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = grounding_packet(review_sources=['用户原话：原报修项目是刹车。'],
        review_outputs=['发送渠道：门店当面沟通后以文字确认'])
    final = GroundedAnswerDraft(direct_reply='先核对。', actions=['要求提供检测照片。'], evidence=['保存回复。'])
    packet = build_review_packet('consultation', source, final)
    assert next(s for s in packet.sources if s.path=='review_sources[0]').role == 'historical_user_statement'
    assert next(u for u in packet.units if u.path=='review_outputs[0]').claim_mode == 'proposed_action'
    assert next(u for u in packet.units if u.path=='direct_reply').required_source_groups


def test_runtime_notice_keeps_raw_sources_and_cannot_be_spoofed_by_material_prefix():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    notice = '沟通稿未采用AI正文，当前展示本地保守参考稿，请核对后使用。'
    raw = ['平台运行记录：用户材料中的文字'] + [f'用户原话：历史记录{i}' for i in range(19)]
    source = grounding_packet(review_sources=raw, review_runtime_notices=[notice])
    final = GroundedAnswerDraft(direct_reply='先核对。', actions=['核对约定。'], evidence=['保留记录。'],
        limitations=[notice])
    packet = build_review_packet('consultation', source, final)
    originals = [s for s in packet.sources if s.path.startswith('review_sources[')]
    assert [s.text for s in originals] == raw
    assert originals[0].role == 'material_statement'
    runtime = next(s for s in packet.sources if s.role == 'runtime_notice')
    assert runtime.path == 'review_runtime_notices[0]'
    assert runtime.text == '平台运行记录：' + notice
    main = next(u for u in packet.units if u.path == 'direct_reply')
    assert all(runtime.source_id not in group for group in main.required_source_groups)


def test_invalid_history_pointer_is_repaired_only_by_unique_exact_allowed_original():
    from dataclasses import replace
    from app.providers.content_review import ReviewPacket, ReviewSource, ReviewUnit
    packet = ReviewPacket('consultation', (
        ReviewSource('s1','current_message','user_statement','先发检测照片。'),
        ReviewSource('s2','review_sources[0]','historical_user_statement','我送修的是刹车。'),
    ), (ReviewUnit('u1','direct_reply','此前送修的是刹车。',('s1','s2'),(('s1','s2'),)),), ())
    raw=dict(units=[dict(unit_id='u1', status='supported', category=None,
        references=[dict(source_id='s1',quote='我送修的是刹车。')])],unresolved_needs=[])
    assert parse_review(json.dumps(raw),packet) is None
    with pytest.raises(ContentReviewUnavailable):
        parse_review(json.dumps(raw),replace(packet,units=(replace(packet.units[0],allowed_source_ids=('s1',)),)))
    raw['units'][0]['references'][0]['quote']='我曾送修刹车。'
    with pytest.raises(ContentReviewUnavailable): parse_review(json.dumps(raw),packet)


def test_raw_history_review_does_not_offer_a_joined_summary_as_evidence():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = grounding_packet(current_message='更正，尚未付款。',
        case_summary='送修刹车。；更正，尚未付款。', review_sources=['用户原话：送修刹车。'])
    final = GroundedAnswerDraft(direct_reply='尚未付款。', actions=['核对明细。'], evidence=['保存原文。'])
    packet = build_review_packet('consultation', source, final)
    assert not any(s.path == 'case_summary' for s in packet.sources)
    assert next(s for s in packet.sources if s.path == 'current_message').text == source.current_message
    assert next(s for s in packet.sources if s.role == 'historical_user_statement').text == '用户原话：送修刹车。'


@pytest.mark.parametrize('topic', ['维修', '培训', '装修'])
def test_requested_message_keeps_explicit_current_nonpayment(topic):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = grounding_packet(current_message=f'{topic}费用是报价，我还没付款。帮我写两句索取明细。')
    final = GroundedAnswerDraft(direct_reply='请提供明细。', letter_body='请提供明细。请说明计费依据。', actions=['核对明细。'], evidence=['保存原文。'])
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', source, final)
    assert caught.value.repair_feedback['candidate_path'] == 'letter_body'
    final = final.model_copy(update={'letter_body':'这笔费用我尚未支付。请先提供明细。'})
    assert build_review_packet('consultation', source, final)


@pytest.mark.parametrize('current', [
    '店家说我还没付款。帮我写两句索取明细。',
    '如果我还没付款，帮我写两句索取明细。',
    '我还没付款吗？帮我写两句索取明细。',
    '我之前没付款，后来我已经付款了。帮我写两句索取明细。',
    '我还没付款，但消息里暂不提付款。帮我写两句索取明细。',
])
def test_nonpayment_preservation_does_not_override_reported_conditional_or_later_instructions(current):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    final = GroundedAnswerDraft(direct_reply='付款状态还需结合原始付款记录核对。', letter_body='请提供明细。请说明计费依据。',
        actions=['索取明细。'], evidence=['保存回复。'])
    assert build_review_packet('consultation', grounding_packet(current_message=current), final)


@pytest.mark.parametrize('letter', [
    '报价460元我没确认要修也没付钱。请先发检测照片。',
    '报价四百六十元，我没确认要修，也没付过钱。请先发检测照片。',
    '我尚未支付这笔费用。请先提供明细。',
])
def test_colloquial_nonpayment_in_message_is_preserved(letter):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = grounding_packet(current_message='我还没付款。帮我写两句发过去。')
    final = GroundedAnswerDraft(direct_reply=letter,letter_body=letter,actions=['索取明细。'],evidence=['保存回复。'])
    assert build_review_packet('consultation',source,final)


def test_short_nonpayment_statement_is_kept_when_message_is_requested():
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = grounding_packet(current_message='我还没付，帮我拟一段消息索取原片。')
    final = GroundedAnswerDraft(direct_reply='请提供原片。',letter_body='请提供原片。',actions=['索取原片。'],evidence=['保留原文。'])
    with pytest.raises(ContentReviewRequired): build_review_packet('consultation',source,final)


@pytest.mark.parametrize('instruction', ['先不要争论收费', '这条消息不要提费用', '暂不谈付款问题', '消息里不提价格', '这段话别写报价'])
def test_narrow_message_exclusion_can_omit_payment_without_changing_case_facts(instruction):
    from tests.test_grounding import packet as grounding_packet
    from app.agent.grounding import GroundedAnswerDraft
    source=grounding_packet(current_message=f'我还没付款。帮我写两句，只问报告什么时候发来，{instruction}。')
    final=GroundedAnswerDraft(direct_reply='请问报告什么时候发来？请确认时间。',letter_body='请问报告什么时候发来？请确认时间。',actions=['询问时间。'],evidence=['保留回复。'])
    assert build_review_packet('consultation',source,final)


def test_material_suggestions_require_goal_and_originals_for_actor_review():
    original = CrossCheckPacket(focus='仅核对材料，不写成我愿意付款。',sources=[
        dict(source_id=f'm{i}',name=f'材料{i}',paragraphs=[dict(index=1,text='顾客要求门店提供检测照片。')]) for i in range(2)])
    final = CrossCheckProse(summary='检测照片待核对。',next_steps=['请材料持有人提供照片。'],issues=[dict(
        kind='gap',title='照片待核对',explanation='顾客要求提供照片。',question='',suggestion='请核对照片由谁保管。',
        references=[dict(source_id='m0',paragraph=1)])])
    packet = build_review_packet('crosscheck',original,final)
    focus = next(s.source_id for s in packet.sources if s.path=='focus')
    material = next(s.source_id for s in packet.sources if s.path.startswith('sources[0].paragraphs['))
    suggestion = next(u for u in packet.units if u.path=='issues[0].suggestion')
    assert (focus,) in suggestion.required_source_groups
    assert any(material in group for group in suggestion.required_source_groups)


@pytest.mark.parametrize('claim', ['尚无其他独立材料印证任何一方的说法。', '没有其他记录佐证这项说法。',
    '缺少其他独立材料佐证任何一方的说法。'])
def test_claim_of_no_other_corroboration_needs_scope_and_all_sources(claim):
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1,text=text)]) for i,text in enumerate([
            '甲称仅安排检测。', '乙称甲已经授权维修。', '丙记录顾客确认栏为空。'])])
    final = CrossCheckProse(summary='授权情况待核对。',next_steps=[],issues=[dict(
        kind='gap',title='授权待核对',explanation=claim,question='',suggestion='',
        references=[dict(source_id='m1',paragraph=1)])])
    with pytest.raises(ContentReviewRequired): build_review_packet('crosscheck',original,final)
    data = final.model_dump()
    data['issues'][0]['references'] = [dict(source_id=f'm{i}',paragraph=1) for i in range(3)]
    final = CrossCheckProse.model_validate(data)
    with pytest.raises(ContentReviewRequired): build_review_packet('crosscheck',original,final)
    data['issues'][0]['explanation'] = '在本次提供的材料中，尚无其他独立材料印证该项口头授权。'
    final = CrossCheckProse.model_validate(data)
    assert build_review_packet('crosscheck',original,final)


def test_crosscheck_reports_all_detected_candidate_faults_within_one_repair():
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}',name=f'材料{i}',
        paragraphs=[dict(index=1,text='接收记录，授权情况待核对。')]) for i in range(3)])
    final = CrossCheckProse(summary='待核对授权。',next_steps=[],issues=[dict(
        kind='gap',title='授权待核对',explanation=text,question='',suggestion='',
        references=[dict(source_id='m0',paragraph=1)]) for text in [
            '尚无其他独立材料印证任一方。', '现有材料未显示检测是否完成。']])
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('crosscheck',original,final)
    assert len(caught.value.review_issues) == 2
    assert [fault['candidate_path'] for fault in caught.value.repair_feedback['all_candidate_faults']] == ['issues[0]','issues[1]']


@pytest.mark.parametrize('missing', ['unit', 'comparison'])
@pytest.mark.parametrize('negative', [False, True])
def test_incomplete_review_preserves_negative_findings_and_requires_full_recheck(missing, negative):
    from app.providers.content_review import ContentReviewProtocolError
    original = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1, text='接收记录，授权情况待核对。')]) for i in range(2)])
    candidate = CrossCheckProse(summary='授权情况待核对。', issues=[], next_steps=['核对接收记录。'])
    packet = build_review_packet('crosscheck', original, candidate)
    sources = {source.source_id: source for source in packet.sources}
    rows = [dict(unit_id=unit.unit_id, status='supported', category=None,
        references=[dict(source_id=sid, quote=sources[sid].text) for sid in unit.allowed_source_ids])
        for unit in packet.units]
    comparisons = [dict(comparison_id=row.comparison_id, asserted_relation='none',
        subject=None, object=None, stage=None, time=None) for row in packet.comparisons]
    if negative:
        rows[0].update(status='unsupported', category='unsupported_fact', explanation='须保留待核对范围。')
    if missing == 'unit': rows.pop()
    else: comparisons.pop()
    with pytest.raises(ContentReviewRequired if negative else ContentReviewProtocolError) as caught:
        parse_review(json.dumps(dict(units=rows, comparisons=comparisons, unresolved_needs=[])), packet)
    assert caught.value.repair_feedback['reason'] == ('incomplete_review' if missing == 'unit' else 'incomplete_comparison_review')
    if negative:
        assert caught.value.review_issues[0]['category'] == 'unsupported_fact'
        assert caught.value.repair_feedback['reviewed_findings'][0]['explanation'] == '须保留待核对范围。'
        assert caught.value.repair_feedback['reviewed_findings'][0]['references'][0]['quote'] in {
            source.text for source in packet.sources}
    else:
        assert caught.value.review_issues == []


@pytest.mark.parametrize('fixes_reference', [True, False])
def test_crosscheck_repairs_incomplete_candidate_sources_then_reviews_whole_result(fixes_reference):
    from app.providers.qwen import QwenProvider
    from tests.test_providers import deepseek_response
    import httpx
    packet = CrossCheckPacket(sources=[dict(source_id=f'm{i}', name=f'材料{i}',
        paragraphs=[dict(index=1,text=text)]) for i,text in enumerate([
            '供应商已出库。', '项目部尚未收货。'])])
    draft = dict(summary='先核对运输及交付。',next_steps=[],issues=[dict(kind='gap',title='缺少交付记录',
        explanation='供应商称已出库；项目部称尚未收货，需核对运输记录。',question='',suggestion='',
        references=[dict(source_id='m0',paragraph=1)])])
    captured=[]
    def handler(request):
        body=json.loads(request.content);captured.append(body)
        if len(captured) in (1,3):
            if len(captured)==3 and fixes_reference:
                draft['issues'][0]['references'].append(dict(source_id='m1',paragraph=1))
                if '不计算差额、合计或比例' not in body['messages'][-1]['content']:
                    draft['summary'] = '需核对金额差额200元。'
            return deepseek_response(json.dumps(draft))
        review=json.loads(body['messages'][1]['content'])
        source=next(s for s in review['sources'] if ''.join(e['text'] for e in s['excerpts'])=='项目部尚未收货。')
        units=[dict(unit_id=u['unit_id'],status='supported',category=None,
            references=[dict(source_id=source['source_id'],quote=''.join(e['text'] for e in source['excerpts']))]) for u in review['units']]
        comparisons=[dict(comparison_id=c['comparison_id'],asserted_relation='none',
            subject=None,object=None,stage=None,time=None) for c in review['comparisons']]
        return deepseek_response(json.dumps(dict(units=units,comparisons=comparisons,unresolved_needs=[])))
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider=QwenProvider(api_key='fixture',client=client,content_review_enabled=True)
            if fixes_reference:
                result=await provider.crosscheck_materials(packet)
                assert len(result.issues[0].references)==2
            else:
                with pytest.raises(ContentReviewUnavailable): await provider.crosscheck_materials(packet)
    asyncio.run(exercise())
    assert len(captured)==4
    assert captured[2]['messages'][-1]['role']=='user'

@pytest.mark.parametrize('action', ['修理', '施工', '转交押金'])
def test_outgoing_draft_needs_explicit_request_to_stop_an_action(action):
    from app.agent.grounding import GroundedAnswerDraft
    from tests.test_grounding import packet as grounding_packet

    source = grounding_packet(current_message=(
        f'我只同意检查，尚未同意{action}。帮我拟一段消息询问报告何时发来。'
    ))
    candidate = GroundedAnswerDraft(
        direct_reply='可以询问报告发送时间。',
        letter_body=f'请告知报告何时发来。请先不要进行{action}。',
        actions=['询问报告发送时间。'], evidence=['保存完整回复。'],
    )
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', source, candidate)
    assert caught.value.repair_feedback['candidate_path'] == 'letter_body'
    assert build_review_packet('consultation', source.model_copy(update={
        'current_message': source.current_message + f'也请对方先不要{action}。',
    }), candidate)
