import pytest


@pytest.mark.parametrize('question', [
    '请分析能不能要求退回扣款、要核对哪些证据',
    '你刚才提到的住房租赁条例还适用吗',
    '这笔检测费有没有必要付，说明理由',
])
def test_record_message_keeps_concurrent_entitlement_or_applicability_question(question):
    from app.agent.fact_assertions import information_only_request
    assert not information_only_request(question + '，写两句向对方索要明细和处理记录。')


@pytest.mark.parametrize('question,record', [
    ('请分析能不能要求退回扣款、要核对哪些证据', '维修记录'),
    ('学校是不是只要不能证明自己没错就要赔？请解释举证条件', '活动管理记录'),
    ('这笔检测费有没有必要付，说明理由', '检测记录'),
])
@pytest.mark.parametrize('model_prefix', ['只索要', '索要', '请对方出具', '取得'])
def test_mixed_question_does_not_store_message_scope_as_entire_case_goal(question, record, model_prefix):
    message = question + '，写两句索要' + record + '。'
    facts = ConsultationPipeline._guidance_facts({}, message=message)
    assert 'request' not in facts
    assert 'request' not in ConsultationPipeline._guidance_facts({'request':model_prefix+record}, message=message)
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    guide = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance',
        topic_id='service_contract', topic_label='服务纠纷', notice='待核对'), facts=facts, message=message)
    assert guide.communication_guide.objective == '只索要' + record
    assert '答复本轮问题' not in guide.communication_guide.message


def test_historical_material_summary_cannot_replace_multi_turn_question(tmp_path):
    from types import SimpleNamespace
    from tests.test_pipeline import make_pipeline
    pipeline, _ = make_pipeline(tmp_path)
    first = '12岁的孩子在学校劳动课摔伤，老师在场。请解释举证条件，并写两句索要事故记录。'
    current = '更正一下，孩子其实7岁，其余事实不变。学校责任怎么变化？仍请写两句索要事故记录。'
    turns = [SimpleNamespace(user_message=first,
        facts={'request':'请学校出具事故记录','harm':'劳动课摔伤'},
        response={'coverage':{'topic_id':'education_minor_safety'}})]
    facts = pipeline._guidance_context_facts(turns, 'education_minor_safety', message=current)
    assert facts == {'harm':'劳动课摔伤'}


@pytest.mark.parametrize('message', [
    '两句消息仍只索要扣款明细和维修记录。',
    '这段微信改为只问检测记录，不要提退款。',
    '沟通稿继续只要求提供事故经过记录。',
])
def test_followup_message_instructions_are_drafting_requests(message):
    from app.agent.grounding import requests_communication_draft
    assert requests_communication_draft(message)
    assert not requests_communication_draft('对方说：' + message)


@pytest.mark.parametrize('instruction', ['仍请写两句', '还是帮我拟一段消息', '继续给我写一段', '仍然请起草一份沟通稿'])
def test_continued_drafting_instruction_survives_without_a_template(instruction):
    from app.agent.grounding import requests_communication_draft
    from tests.test_consultation_composition_compat import validated
    from tests.test_grounding import packet
    message = '更正一处事实，其余不变。' + instruction + '索要处理记录，不要替我认责。'
    assert requests_communication_draft(message)
    assert not requests_communication_draft('对方要求我' + instruction + '索要处理记录。')
    source = packet(current_message=message, letter_draft=None)
    body = '请提供处理记录。索要记录不代表我承认责任。'
    assert validated(source, letter_body=body).letter_body == body


def test_formal_followup_retains_statutes_for_independent_applicability_review(tmp_path):
    from app.providers.fake import FakeProvider
    from app.agent.models import CaseContinuationResult, ExtractionResult
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider(responses=[ExtractionResult(candidate_topic_id='deposit_deduction',
        turn_intent='question', explicit_question='能否退回扣款？', bounded_answer='应先核对损坏和扣款依据。',
        facts={'deposit_amount':2000, 'withheld_amount':300, 'landlord_reason':'real_damage',
               'contract_has_deduction_term':False}, provider='fake', model='fake-deterministic-v1')],
        continuation_responses=[CaseContinuationResult(
        route='same_case', scenario_id='deposit_deduction', facts={},
        answer='应核对该规定适用的土地范围。', citation_refs=['民法典.第七百一十条'],
        confidence=.9, provider='fake', model='fake-deterministic-v1')])
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='押金2000元，房东扣300元，说墙面损坏，合同没有约定这种扣款。请分析能否退回扣款。'))
    assert first.draft is not None
    run(pipeline.consult(session_id=first.session_id,
        message='补充，房屋在农村集体土地上。住房租赁条例还适用吗？'))
    packet = provider.composition_packet_calls[-1]
    assert provider.continuation_calls == 1
    refs = {s.statute_id for s in packet.verified_statutes}
    assert '住房租赁条例.第十条' in refs
    assert '民法典.第七百一十一条' in refs
    assert '农村集体土地' in packet.current_message


def test_mixed_followup_delivers_new_letter_without_slot_change(tmp_path):
    from app.providers.fake import FakeProvider
    from app.agent.models import CaseContinuationResult, ExtractionResult
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider(responses=[ExtractionResult(candidate_topic_id='deposit_deduction',
        turn_intent='question', explicit_question='能否退回扣款？', bounded_answer='应先核对损坏和扣款依据。',
        facts={'deposit_amount':2000, 'withheld_amount':300, 'landlord_reason':'real_damage',
               'contract_has_deduction_term':False}, provider='fake', model='fake-deterministic-v1')],
        continuation_responses=[CaseContinuationResult(
        route='same_case', scenario_id='deposit_deduction', facts={},
        answer='还需核对适用范围。', confidence=.9, provider='fake', model='fake-deterministic-v1')])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='押金2000元，房东扣300元，说墙面损坏，合同没有约定这种扣款。请分析能否退回扣款。'))
    assert first.draft is not None
    second = run(pipeline.consult(session_id=first.session_id,
        message='房屋在农村集体土地上，住房租赁条例还适用吗？两句消息仍只索要扣款明细和维修记录。'))
    assert provider.continuation_calls == 1
    assert second.draft is not None
    guide = second.draft.plan.communication_guide
    assert '扣款明细' in guide.message and '维修记录' in guide.message
    assert '返还' not in guide.message
    assert store.list_turns(first.session_id)[-1].response['plan']['communication_guide']['message'] == guide.message


@pytest.mark.parametrize('goal,materials', [
    ('我要退还没上的课时费', '课时记录和扣费明细'),
    ('我要求退还押金', '扣款明细和维修记录'),
    ('我希望平台删除公开手机号', '处理记录'),
    ('我希望对方补发正确商品', '发货记录'),
    ('我要求退还未使用的课程费用', '课时记录'),
])
def test_specific_message_request_does_not_erase_the_case_remedy(goal, materials):
    from app.agent.fact_assertions import information_only_request, communication_material_request
    message = f'{goal}，帮我写两句索要{materials}。'
    assert not information_only_request(message)
    assert communication_material_request(message) == '只索要' + materials
    facts = ConsultationPipeline._guidance_facts({'request':'只索要'+materials}, message=message)
    assert goal in facts['request']
    assert '只索要' not in facts['request']
    assert materials in communication_material_request(message)


def test_formal_plan_keeps_remedy_in_case_goal_but_materials_in_current_letter(tmp_path):
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider()
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(message='押金2000元，房东扣300元，没有理由，合同没有约定可以扣。'
        '我要求退还押金，先写两句索要扣款明细和维修记录，再说能不能起诉。'))
    packet = provider.composition_packet_calls[-1]
    assert '我要求退还押金' in packet.current_goal
    assert '只索要扣款明细和维修记录' == packet.letter_objective
    assert '返还' not in result.draft.plan.communication_guide.message
    assert any('返还' in step.text for step in result.draft.plan.actions)


@pytest.mark.parametrize('topic,message,remedy,records', [
    ('privacy_reputation', '我希望平台删除公开手机号，拟一段消息索要处理记录，同时解释是否侵犯隐私。', '删除公开手机号', '处理记录'),
    ('service_contract', '相机送修后仍不能用。我希望退还维修费，先写两句索要检测记录，告诉我能否要求退款。', '退还维修费', '检测记录'),
])
def test_general_case_keeps_remedy_without_adding_it_to_narrow_message(topic, message, remedy, records):
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    facts = ConsultationPipeline._guidance_facts({}, message=message)
    result = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance', topic_id=topic,
        topic_label='隐私', notice='待核对'), facts=facts, message=message)
    assert remedy in facts['request']
    assert result.communication_guide.objective == '只索要' + records
    assert remedy not in result.communication_guide.message


def test_explicit_refund_inside_requested_message_remains_part_of_the_message():
    from app.agent.fact_assertions import communication_material_request, information_only_request
    message = '帮我写两句索要课时记录并要求退款。'
    assert not information_only_request(message)
    assert communication_material_request(message) == ''


@pytest.mark.parametrize('message,goal', [
    ('请分析培训违约金，并写两句向机构提出退费和扣费异议。', '退费和扣费异议'),
    ('请说明网页公开手机号是否合规，拟一段消息要求删除公开手机号。', '删除公开手机号'),
])
def test_remedy_requested_inside_a_draft_does_not_reopen_the_choice(message, goal):
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    facts = ConsultationPipeline._guidance_facts({}, message=message)
    assert goal in facts.get('request', '')
    assert not any(word in facts['request'] for word in ['写两句', '拟一段'])
    guide = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance',
        topic_id='unknown',topic_label='待核对',notice='一般依据'),facts=facts,message=message)
    assert goal in guide.communication_guide.objective
    assert guide.next_question is None


@pytest.mark.parametrize('message', [
    '请写两句向机构询问是否可以要求退费。',
    '请写两句，不要提出退款，只索要记录。',
    '对方要求我写两句请求赔偿。',
    '请写两句向机构要求退款或继续履行，我还没决定。',
])
def test_draft_question_denial_and_undecided_choice_are_not_adopted_remedies(message):
    from app.agent.fact_assertions import explicit_remedy_requests
    assert explicit_remedy_requests(message) == []


@pytest.mark.parametrize('message', [
    '摄影工作室说照片修好了，我没看过。写两句索要原片目录和加修明细，再说怎么核对。',
    '录音工作室说音频修好了，我还没听。拟一段消息索要音轨目录和加工记录，并解释如何核对。',
])
def test_requested_record_draft_with_analysis_does_not_become_equipment_repair(message):
    from app.agent.fact_assertions import information_only_request
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    assert information_only_request(message)
    facts = ConsultationPipeline._guidance_facts({}, message=message)
    assert facts.get('request') and '目录' in facts['request']
    guide = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance', topic_id='service_contract',
        topic_label='服务合同', notice='待核对'), facts=facts, message=message)
    assert not any(word in guide.model_dump_json() for word in ['零件', '送修', '维修方'])
    assert not information_only_request(message + '也要求退款。')


@pytest.mark.parametrize('question', ['房东扣款是否合法', '违约金怎么算', '我是否需要承担赔偿责任'])
def test_material_message_does_not_suppress_independent_legal_analysis(question):
    from app.agent.fact_assertions import information_only_request, communication_material_request
    message = f'我想知道{question}，帮我写两句索要扣费明细和维修记录。'
    assert not information_only_request(message)
    facts = ConsultationPipeline._guidance_facts({}, message=message)
    assert 'request' not in facts
    assert communication_material_request(message) == '只索要扣费明细和维修记录'


@pytest.mark.parametrize('goal', ['我不要求退款了，只索要扣费明细和维修记录，请写两句。',
    '我想知道先怎么核对，写两句向房东索要扣费明细和维修记录。'])
def test_formal_material_only_request_updates_template_before_review_and_delivery(tmp_path, goal):
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider()
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(message='押金2000元，房东扣300元，没有理由，合同没有约定可以扣。'
        + goal))
    assert result.draft is not None
    guide = result.draft.plan.communication_guide
    packet = provider.composition_packet_calls[-1]
    assert '扣费明细' in guide.objective and '维修记录' in guide.objective
    if '不要求退款' in goal:
        assert '不要求退款' in guide.objective
    assert packet.letter_objective == guide.objective
    assert any('沟通目的：' + guide.objective == text for text in packet.review_outputs)
    assert '扣费明细' in guide.message and '维修记录' in guide.message
    assert not any('返还' in text or '提起诉讼' in text for text in [guide.objective, guide.message, *guide.escalation])
    if '不要求退款' in goal:
        assert not any('返还' in text or '提起诉讼' in text for text in
            [*packet.allowed_actions, *[a.text for a in result.draft.plan.actions]])


def test_temporal_adverb_does_not_reverse_explicit_remedy_exclusion():
    from app.agent.fact_assertions import contradicts_current_goal, excluded_current_goals
    message = '我不想现在要求退款，只想先拿到验光数据和加工检测记录。'
    assert 'refund' in excluded_current_goals(message)
    assert not contradicts_current_goal('沟通目的：我不想现在要求退款；只想先拿到验光数据。', message)
    assert contradicts_current_goal('建议要求退款。', message)
    assert contradicts_current_goal('先不要求退款，但要求退费。', message)


@pytest.mark.parametrize('message', ['请更新两句微信，并解释现在能否认定店家责任。', '请更新给店家的消息。'])
def test_updating_a_message_requests_a_new_communication_draft(message):
    from app.agent.grounding import requests_communication_draft
    assert requests_communication_draft(message)
    assert not requests_communication_draft('店家要求我更新两句微信。')


@pytest.mark.parametrize('request_text', ['只想先拿到素材目录和保存期限的说明', '只要费用构成清单和计费方式的说明'])
def test_information_request_includes_catalogs_and_explanations(request_text):
    from app.agent.fact_assertions import information_only_request
    assert information_only_request(request_text)
    assert not information_only_request(request_text + '，也要求退款。')


@pytest.mark.parametrize('service,record', [('擦玻璃', '作业记录'), ('修音箱', '检测记录')])
def test_record_request_does_not_expand_to_entire_case_history(service, record):
    message = f'请人{service}，付了480元，对方说原来就有问题。我不想现在谈赔钱，只想先让他们给当天的{record}和处理说明。帮我写两句，也告诉我保留什么。'
    facts = ConsultationPipeline._guidance_facts({'amount': 480, 'request': '赔偿'}, message=message)
    assert facts['amount'] == 480
    assert record in facts['request'] and '不想现在谈赔钱' in facts['request']
    assert '付了480' not in facts['request'] and '对方说' not in facts['request']


@pytest.mark.parametrize('message', ['旅游团换了酒店，我该找谁、准备什么材料？', '快递延误了，我该找谁处理？'])
def test_mixed_service_profile_does_not_inject_food_or_medical_tasks(message):
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    result=GuidanceBuilder().build(CoverageResult(mode='unverified_guidance',topic_id='logistics_travel_food',
        topic_label='一般消费服务',notice='一般指引'),facts={},message=message)
    assert not any(word in '\n'.join([*result.actions,*result.evidence_now]) for word in ['就医','包装','剩余物品'])
    assert any('约定' in text for text in result.evidence_now)
    assert not any(word in result.communication_guide.recipient for word in ['承运','食品','旅行'])


@pytest.mark.parametrize('request_text', [
    '只问原片和加修明细什么时候能给我',
    '仅询问检测报告何时可以发来',
    '只询问物业巡检记录什么时候提供',
])
def test_only_asking_for_record_timing_preserves_narrow_goal(request_text):
    from app.agent.fact_assertions import information_only_request
    assert information_only_request(request_text)
    facts=ConsultationPipeline._guidance_facts({'request':'询问领取条件和办理方式'},message=request_text+'。帮我拟一段消息。')
    assert facts['request']==request_text


@pytest.mark.parametrize('topic,message,goal', [
    ('service_contract', '我没确认修灯，只想让他先给检测结果。', '要求店家先提供检测结果'),
    ('service_contract', '先把检测照片发我，别写成我要赔钱。帮我写两句。', '要求先提供检测结果'),
    ('privacy_reputation', '现在只想先取得后台记录。', '只要求提供后台记录'),
    ('housing_rental', '租的店面漏水，我只想先拿到物业巡检记录和维修安排，暂不谈减租。', '要求物业提供巡检记录和维修安排'),
])
def test_information_request_does_not_inherit_topic_remedies(topic, message, goal):
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    result = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance', topic_id=topic,
        topic_label='待核对', notice='一般指引'), facts={'request':goal}, message=message)
    assert result.next_question is None
    assert goal in result.communication_guide.objective
    assert all(not any(word in action for word in ['继续修复', '删除', '起诉']) for action in result.actions)
    assert not any('居住安全' in item for item in result.communication_guide.escalation)
    assert all('租赁平台' not in item for item in result.communication_guide.channels)


@pytest.mark.parametrize('action', ['按当前诉求核对能否继续修复及预计完成安排。',
    '可以申请退款。', '建议先要求删除全部记录。'])
def test_information_only_goal_checks_accompanying_actions(action):
    from app.agent.fact_assertions import contradicts_current_goal
    assert contradicts_current_goal(action, '我只想先索取相关材料。')
    assert not contradicts_current_goal('等收到材料后再决定如何处理。', '我只想先索取相关材料。')
    assert not contradicts_current_goal(action, '请先提供材料，也要求退款并修复。')

from app.agent.pipeline import ConsultationPipeline


@pytest.mark.parametrize('goal', ['只想先拿检测结果和旧件清单', '只要检测结果和旧件清单', '仅向店家索要检测报告', '先拿取验光数据和加工记录'])
def test_colloquial_information_goal_keeps_repair_profile_out(goal):
    from app.agent.fact_assertions import information_only_request
    from app.agent.guidance import GuidanceBuilder
    from app.agent.models import CoverageResult
    assert information_only_request(goal)
    result = GuidanceBuilder().build(CoverageResult(mode='unverified_guidance', topic_id='service_contract', topic_label='维修', notice='待核对'), facts={'request':goal}, message='投影仪送修，未同意维修。'+goal)
    assert result.next_question is None
    assert not any('继续修复' in s for s in result.actions)


def test_style_complaint_does_not_replace_current_legal_goal_with_entire_narrative():
    result=ConsultationPipeline._guidance_facts({'request':'核对旅行社变更行程后的处理责任'},
        message='旅游团更换了住宿。我不想听一堆大道理，想知道先找谁、拿什么材料、怎么说。')
    assert result['request']=='核对旅行社变更行程后的处理责任'


@pytest.mark.parametrize('message,model_request,goal', [
    ('我希望先核对欠款金额，帮我写两句发给朋友。', '发给朋友的微信消息写成两句', '核对欠款金额'),
    ('我希望公司补发拖欠的工资，请帮我起草一段沟通消息。', '帮我起草一段沟通消息', '补发拖欠的工资'),
    ('我只想先拿回修好的相机，维修费之后核对。帮我写两句发给店里。', '发给店里的微信消息写成两句', '拿回修好的相机'),
    ('我希望平台删除公开的手机号，帮我写一段投诉文字。', '帮我写一段投诉文字', '删除公开的手机号'),
    ('我希望平台保留举报记录，帮我写两句。', '要求平台保留举报记录，并代写两句发给平台', '保留举报记录'),
])
def test_case_goal_excludes_drafting_instructions_across_topics(message, model_request, goal):
    facts = ConsultationPipeline._guidance_facts({'request': model_request}, message=message)
    assert goal in facts['request']
    assert not any(word in facts['request'] for word in ('帮我写', '起草', '写成两句'))


def test_style_only_followup_does_not_replace_existing_case_goal():
    facts = ConsultationPipeline._guidance_facts({'request': '要求退还未使用的课程费用'}, message='请把刚才的消息改短一点。')
    assert facts['request'] == '要求退还未使用的课程费用'
    facts = ConsultationPipeline._guidance_facts({'request': '把刚才的消息改短一点'}, message='请把刚才的消息改短一点。')
    assert 'request' not in facts


def test_explicit_user_goal_takes_priority_over_model_added_output_task():
    message = '我希望平台先保留举报记录，帮我写两句发给平台，不要承诺撤回举报。'
    facts = ConsultationPipeline._guidance_facts(
        {'request': '要求平台先保留举报记录，并向平台发送书面信息要求保留举报记录、不承诺撤回举报'}, message=message)
    assert facts['request'] == '我希望平台先保留举报记录；不要承诺撤回举报'


def test_request_for_opponent_to_provide_written_evidence_remains_a_case_goal():
    value = '我希望对方写一份收费明细'
    assert ConsultationPipeline._guidance_facts({'request': value}, message=value)['request'] == value
    value = '写字楼退租后返还押金'
    assert ConsultationPipeline._guidance_facts({'request': value})['request'] == value


def test_writing_followup_preserves_the_latest_substantive_goal_end_to_end(tmp_path):
    from app.agent.models import ExtractionResult
    from app.providers.fake import FakeProvider
    from tests.test_pipeline import make_pipeline, run
    provider = FakeProvider(responses=[
        ExtractionResult(candidate_topic_id='privacy_reputation', confidence=.99, facts={'request': '删除公开信息'},
                         provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='privacy_reputation', confidence=.99, facts={'request': '帮我写两句投诉消息'},
                         provider='fake', model='fake-deterministic-v1'),
        ExtractionResult(candidate_topic_id='privacy_reputation', confidence=.99, facts={'request': '把消息改短一点'},
                         provider='fake', model='fake-deterministic-v1'),
    ])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='有人公开我的手机号，我希望删除公开信息。'))
    run(pipeline.consult(session_id=first.session_id, message='我希望平台先保存举报记录，帮我写两句投诉消息。'))
    run(pipeline.consult(session_id=first.session_id, message='把消息改短一点。'))
    goal = store.require_session(first.session_id).facts['request']
    assert '保存举报记录' in goal
    assert '改短' not in goal and '帮我写' not in goal
    assert '保存举报记录' in provider.composition_packet_calls[-1].current_goal


def test_copyable_draft_surfaces_placeholders_and_attachment_preconditions():
    from app.agent.models import CommunicationGuide
    from app.agent.grounding import GroundedAnswerDraft
    template = CommunicationGuide(recipient='平台', channels=['工单'], when_to_send='核对后发送',
        objective='核对处理', message='请核对处理。', after_sending=['保存回复'], escalation=['必要时咨询专业人员'],
        required_before_send=['核对接收方'])
    draft = GroundedAnswerDraft(direct_reply='请核对处理。', actions=['保留记录'], evidence=['保留材料'],
                               letter_body='链接是【请填写链接】，截图已附。请核对处理。')
    guide = ConsultationPipeline._grounded_letter(template, draft)
    assert '核对接收方' in guide.required_before_send
    assert any('待填写' in item for item in guide.required_before_send)
    assert any('附件' in item and '已附' in item for item in guide.required_before_send)
    assert len(guide.required_before_send) == len(set(guide.required_before_send))
    full = template.model_copy(update={'required_before_send': [f'核对事项{i}' for i in range(8)]})
    bounded = ConsultationPipeline._grounded_letter(full, draft)
    assert len(bounded.required_before_send) == 8
    assert all(any(item in note for note in bounded.required_before_send) for item in full.required_before_send)
    assert any('附件' in note and '待填写' in note for note in bounded.required_before_send)


@pytest.mark.parametrize('placeholder', ['XX号店面', '某某路门店', '[店铺地址]', '____号'])
def test_common_placeholders_are_disclosed_before_sending(placeholder):
    from app.agent.models import CommunicationGuide
    from app.agent.grounding import GroundedAnswerDraft
    guide = CommunicationGuide(recipient='物业',channels=['消息'],when_to_send='核对后',objective='提供记录',
        message='请提供记录。',after_sending=['保存回复'],escalation=['咨询'])
    draft = GroundedAnswerDraft(direct_reply='请提供记录。',actions=['核对'],evidence=['记录'],letter_body=f'我是{placeholder}租户，请提供巡检记录。')
    assert ConsultationPipeline._grounded_letter(guide,draft).required_before_send


@pytest.mark.parametrize('message', [
    '我希望修改做短的窗帘。',
    '我希望修改合同中写错的姓名。',
    '我希望修改有问题的维修方案。',
])
def test_substantive_modification_is_not_a_drafting_command(message):
    facts = ConsultationPipeline._guidance_facts({'request': '要求退款'}, message=message)
    assert facts['request'] == message.rstrip('。')


@pytest.mark.parametrize('message', [
    '我希望缩短维修工期。',
    '我希望改短做长的窗帘。',
    '我希望重写合同中错误的姓名。',
])
def test_physical_or_contract_changes_remain_substantive_goals(message):
    facts = ConsultationPipeline._guidance_facts({'request': '要求退款'}, message=message)
    assert facts['request'] == message.rstrip('。')


@pytest.mark.parametrize('message', [
    '我希望修改一下刚才的沟通消息。',
    '我希望把刚才的回复改短。',
    '帮我把刚才的消息改短。',
    '请把文稿缩短一点。',
    '重写一下。',
])
def test_draft_edits_preserve_the_substantive_case_goal(message):
    facts = ConsultationPipeline._guidance_facts({'request': '要求退款'}, message=message)
    assert facts['request'] == '要求退款'


def test_mixed_goal_and_prefixed_draft_edit_do_not_persist_style_as_a_goal():
    facts = ConsultationPipeline._guidance_facts({'request': '继续维修'},
        message='我希望退还押金，帮我把刚才的消息改短。')
    assert facts['request'] == '我希望退还押金'


@pytest.mark.parametrize('goal', ['把窗帘改短', '把合同中写错的姓名改成真实姓名'])
def test_change_object_does_not_get_deleted_from_model_extracted_goal(goal):
    assert ConsultationPipeline._guidance_facts({'request': goal})['request'] == goal


@pytest.mark.parametrize('message', [
    '我希望把刚才的回复写成两句。',
    '我希望把消息改成微信口吻。',
    '我希望修改一下刚才的内容。',
])
def test_contextual_rephrasing_preserves_the_case_goal(message):
    assert ConsultationPipeline._guidance_facts({'request': '要求退款'}, message=message)['request'] == '要求退款'


@pytest.mark.parametrize('instruction', [
    '帮我把那段话改短',
    '改成客气一点的语气',
    '帮我写得强硬一点',
    '语气委婉一些',
])
def test_tone_and_referential_edit_instructions_do_not_become_case_goals(instruction):
    facts = ConsultationPipeline._guidance_facts({'request': '继续维修'},
        message='我希望退款，' + instruction + '。')
    assert facts['request'] == '我希望退款'
    assert ConsultationPipeline._guidance_facts({'request': '要求退款'},
        message=instruction + '。')['request'] == '要求退款'


@pytest.mark.parametrize('message', [
    '我希望把维修工期改成三天。',
    '我希望公司重写错误的工资证明。',
    '我希望对方态度客气一点。',
])
def test_service_terms_and_opponents_conduct_are_not_tone_instructions(message):
    assert ConsultationPipeline._guidance_facts({'request': '继续维修'},message=message)['request'] == message.rstrip('。')
