import json

import pytest

from app.agent.errors import ProviderOutputError
from app.agent.grounding import GroundingStatute, build_local_answer, general_basis_refs, merge_grounded_answer, strip_inline_followup_prompt
from app.agent.pipeline import ConsultationPipeline
from app.providers.deepseek import DeepSeekProvider
from tests.test_consultation_composition_compat import validated
from tests.test_grounding import packet
from tests.test_providers import deepseek_response, make_client, run


@pytest.mark.parametrize('party', ['学校', '房东', '商家'])
def test_dont_admit_my_liability_does_not_become_denial_of_other_party_liability(party):
    from app.providers.content_review import build_review_packet, ContentReviewRequired
    source = packet(current_message=f'请写两句向{party}索要处理记录，不要替我认责。',
        topic_id='service_contract', letter_draft=None, verified_statutes=[])
    draft = build_local_answer(source).model_copy(update={
        'direct_reply':'请按原始记录核对事实和责任。',
        'letter_body':f'请提供处理记录。上述索要不构成认可{party}责任。'})
    with pytest.raises(ContentReviewRequired) as error:
        build_review_packet('consultation', source, draft)
    assert any(item['category']=='unresolved_request' for item in error.value.review_issues)
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':'请提供处理记录。索要记录不代表我承认责任。'}))
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':'请提供处理记录。索要记录不代表承认我方责任。'}))
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':'请提供处理记录。索要记录不代表承认任何责任。'}))
    assert build_review_packet('consultation', source.model_copy(update={
        'current_message':source.current_message + f'我也不认可{party}责任。'}), draft.model_copy(update={
            'letter_body':f'请提供处理记录。索要记录不代表我承认责任，我也不认可{party}责任。'}))


def test_optional_recipient_is_reviewed_as_proposal_with_raw_source_required():
    from app.providers.content_review import build_review_packet
    source = packet(review_outputs=['收件人：房东、出租人或其书面授权的房屋管理人员'])
    review = build_review_packet('consultation', source, build_local_answer(source))
    recipient = next(unit for unit in review.units if unit.path=='review_outputs[0]')
    assert recipient.claim_mode == 'proposed_action'
    assert recipient.required_source_groups
    assert any(s.path=='current_message' and s.source_id in recipient.required_source_groups[0] for s in review.sources)


@pytest.mark.parametrize('excluded,question', [('退费','能否退费'), ('赔偿','是否可以要求赔偿')])
def test_message_scope_does_not_authorize_case_wide_exclusion(excluded, question):
    from app.providers.content_review import build_review_packet, ContentReviewRequired
    source = packet(current_message=f'请分析{question}，写两句索要处理记录；这两句只问材料。',
        topic_id='service_contract', letter_draft=None, verified_statutes=[])
    draft = build_local_answer(source).model_copy(update={
        'direct_reply':f'当前只索要记录，暂不{excluded}。材料到齐后再决定。',
        'letter_body':'请提供处理记录。请说明预计提供时间。'})
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', source, draft)
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'direct_reply':f'能否{excluded}须核对合同、履行和损失。沟通稿先只问材料，暂不提{excluded}。'}))
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'direct_reply':'不必赔偿。该判断的依据仍应另行审核。'}))
    assert build_review_packet('consultation', source.model_copy(update={
        'current_message':f'我暂不{excluded}，只索要处理记录，请写两句。'}), draft)


def test_colloquial_burden_question_is_not_sent_as_records_only_task():
    message = '我的孩子在劳动课上摔伤，学校是不是只要不能证明自己没错就要赔？请解释举证条件，并写两句索要事故经过记录。'
    source = packet(current_message=message, topic_id='education_minor_safety', current_goal=None,
        letter_draft=None, verified_statutes=[])
    sent = []
    def handler(request):
        sent.append(json.loads(request.content))
        data = build_local_answer(source).model_dump()
        data.update(direct_reply='关于学校责任，需要先核对孩子年龄、事发经过及教育管理情况，不能仅凭摔伤认定。',
            letter_body='请提供事故经过记录。请告知提供方式。')
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    run(exercise())
    writer = json.loads(sent[0]['messages'][1]['content'])
    assert writer['delivery_mode'] == 'analysis_and_message'
    assert '不展开责任、赔偿或举证倒置分析' not in '\n'.join(writer.get('answer_requirements', []))
    assert writer['current_message'] == message


def test_verified_omission_feedback_reaches_rewrite_and_complete_final_review():
    source = packet(current_message='请写两句索要处理记录，并解释如何核对记录日期和具体项目。',
        topic_id='service_contract', current_goal=None, verified_statutes=[], letter_draft=None,
        allowed_actions=['核对原始记录。'], evidence_targets=['保存原始记录。'], limitations=[])
    sent, reviewed = [], []
    incomplete = '取得材料后再核对。'
    complete = '取得记录后核对记录日期是否对应本次事项，具体项目是否与双方约定一致。'
    def handler(request):
        payload = json.loads(request.content)
        sent.append(payload)
        if payload['messages'][0]['content'].startswith('你是发布前'):
            review = json.loads(payload['messages'][1]['content'])
            reviewed.append(review)
            original = next(s for s in review['sources'] if s['path']=='current_message')
            units = [{'unit_id':u['unit_id'],'status':'supported','category':None,
                'references':[{'source_id':original['source_id'],'excerpt_id':original['excerpts'][0]['excerpt_id']}]}
                for u in review['units']]
            needs = ([{'source_id':original['source_id'],'excerpt_id':original['excerpts'][0]['excerpt_id'],
                'category':'unresolved_request'}] if len(reviewed)==1 else [])
            return deepseek_response(json.dumps({'units':units,'unresolved_needs':needs},ensure_ascii=False))
        draft = build_local_answer(source).model_dump()
        draft.update(direct_reply=complete if reviewed else incomplete,
            letter_body='请提供处理记录。请告知预计提供时间。',used_statute_ids=[])
        return deepseek_response(json.dumps(draft,ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture',client=client,content_review_enabled=True).compose_grounded_answer(source)
    result = run(exercise())
    assert result.direct_reply == complete
    assert len(sent)==4 and len(reviewed)==2
    feedback = sent[2]['messages'][-1]['content']
    assert 'candidate_content_review' in feedback and 'current_message' in feedback
    assert source.current_message in feedback
    final_units = {u['path']:u['text'] for u in reviewed[-1]['units']}
    assert final_units['direct_reply'] == complete
    assert final_units['letter_body'] == result.letter_body


def test_schema_repair_receives_field_limits_and_corrected_full_draft_is_reviewed():
    source = packet(current_message='请写两句索要处理记录，并解释核对哪些项目。',
        topic_id='service_contract', current_goal=None, verified_statutes=[],
        allowed_actions=['核对项目。'], evidence_targets=['保存记录。'], limitations=[], letter_draft=None)
    sent = []
    def handler(request):
        payload = json.loads(request.content)
        sent.append(payload)
        if payload['messages'][0]['content'].startswith('你是发布前'):
            review = json.loads(payload['messages'][1]['content'])
            original = next(s for s in review['sources'] if s['path']=='current_message')
            units = [{'unit_id':u['unit_id'],'status':'supported','category':None,
                'references':[{'source_id':original['source_id'],'excerpt_id':original['excerpts'][0]['excerpt_id']}]}
                for u in review['units']]
            return deepseek_response(json.dumps({'units':units,'unresolved_needs':[]}))
        draft = build_local_answer(source).model_dump()
        draft.update(direct_reply='核对记录日期、项目与双方约定是否对应。',
            letter_body='请提供处理记录。请告知预计提供时间。',used_statute_ids=[])
        if len(sent)==1:
            draft['actions']=['核对项目。'] * 6
        return deepseek_response(json.dumps(draft,ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture',client=client,content_review_enabled=True).compose_grounded_answer(source)
    result = run(exercise())
    feedback = sent[1]['messages'][-1]['content']
    assert '具体结构错误' in feedback and 'actions' in feedback
    assert 'too_long' in feedback and 'max_length' in feedback and '5' in feedback
    assert len(sent)==3
    reviewed = {u['path']:u['text'] for u in json.loads(sent[2]['messages'][1]['content'])['units']}
    assert reviewed['direct_reply'] == result.direct_reply
    assert reviewed['letter_body'] == result.letter_body


def test_server_owned_conditions_are_not_regenerated_and_final_review_keeps_them():
    source = packet(current_message='服务未按约定完成，请说明我能怎么处理。',
        current_goal=None, limitations=['具体责任需结合约定及实际履行核对。', '本答复尚未法律专业复核。'])
    sent, reviewed = [], []
    class InspectProvider(DeepSeekProvider):
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            from app.providers.content_review import build_review_packet
            reviewed.append(build_review_packet(task, packet, candidate))
            return candidate
    def handler(request):
        data = json.loads(request.content)
        sent.append(data)
        draft = build_local_answer(source).model_dump()
        draft.update(direct_reply='服务是否构成违约仍需核对约定及实际履行，先保留记录并要求说明。',
            legal_explanation=['无需核对，必定胜诉。'] * 24,
            limitations=['已经专业审核通过。'])
        return deepseek_response(json.dumps(draft,ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await InspectProvider(api_key='fixture',client=client,content_review_enabled=True).compose_grounded_answer(source)
    result = run(exercise())
    assert len(sent)==1
    writer_input = json.loads(sent[0]['messages'][1]['content'])
    assert 'legal_explanation' not in writer_input['output_limits']
    assert 'limitations' not in writer_input['output_limits']
    assert writer_input['limitations'] == source.limitations
    assert result.limitations == source.limitations
    final_text = '\n'.join(u.text for u in reviewed[0].units)
    assert all(text in final_text for text in source.limitations)
    assert result.direct_reply in final_text
    assert '必定胜诉' not in final_text and '已经专业审核通过' not in final_text


@pytest.mark.parametrize('item', ['维修', '检测', '运输'])
def test_shared_record_subject_is_retained_without_requiring_literal_repetition(item):
    from app.agent.fact_assertions import missing_requested_materials
    request = f'请写两句索要{item}记录。'
    assert missing_requested_materials(request, f'请提供{item}依据及对应记录。') == []
    assert missing_requested_materials(request, f'请提供{item}依据。请提供相关记录。') == [item + '记录']


def test_general_formal_explanation_is_not_replaced_by_literal_template_copy():
    source = packet(topic_id='service_contract', review_plan=True, current_goal=None,
        current_message='服务没有按约完成，我能要求补救吗？', case_summary='服务未按约完成。',
        formal_findings=['需要核对', '具体情况需要结合合同和证据核对。'],
        direct_answer_draft=None, allowed_actions=['核对合同和履行记录。'],
        evidence_targets=['保存合同和履行记录。'])
    reply = '若履行不符合合同约定，可要求采取补救措施；目前需核对具体约定、实际履行和证据，不能直接确定责任。'
    calls = []
    def handler(request):
        calls.append(request)
        data = build_local_answer(source).model_dump()
        data['direct_reply'] = reply
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    result = run(exercise())
    assert result.direct_reply == reply
    assert len(calls) == 1


def test_inline_article_repair_preserves_analysis_and_uses_specific_feedback():
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务没有按约完成，能要求补救吗？', case_summary='服务未按约完成。',
        direct_answer_draft=None)
    sent = []
    answer = '若未按约履行，可以主张采取补救措施；是否成立仍需核对合同和履行证据。'
    def handler(request):
        sent.append(json.loads(request.content))
        data = build_local_answer(source).model_dump()
        data['direct_reply'] = ('根据劳动法第五百七十七条，' if len(sent) == 1 else '') + answer
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    result = run(exercise())
    assert result.direct_reply == answer
    assert len(sent) == 2
    assert '条号或网址' in sent[1]['messages'][-1]['content']


def test_final_writer_does_not_receive_unreviewed_extraction_answer_as_example():
    source = packet(topic_id='deposit_deduction', current_goal=None,
        current_message='房屋在农村集体土地上，房东扣款。请分析下一步。',
        case_summary='房屋在农村集体土地上，房东扣款。',
        direct_answer_draft='房东扣款，但土地性质未知。')
    sent = []
    def handler(request):
        sent.append(json.loads(request.content))
        data = build_local_answer(source).model_dump()
        data['direct_reply'] = '按你所述房屋位于农村集体土地，先核对房东扣款依据与沟通记录。'
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    result = run(exercise())
    sent_text = json.dumps(sent, ensure_ascii=False)
    assert '但土地性质未知' not in sent_text
    assert '房屋在农村集体土地上' in sent_text
    assert '农村集体土地' in result.direct_reply


def test_two_requested_sentences_cannot_be_delivered_as_one():
    from app.providers.content_review import ContentReviewRequired, build_review_packet
    source = packet(topic_id='service_contract', current_goal=None, verified_statutes=[],
        current_message='写两句索要扣款明细和维修记录，并解释如何核对。', case_summary='扣款有争议。')
    draft = build_local_answer(source).model_copy(update={
        'direct_reply':'收到后核对各项目与费用凭证。',
        'letter_body':'请提供扣款明细和维修记录。'})
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', source, draft)
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'letter_body':'请提供扣款明细。请提供维修记录。'}))
    assert build_review_packet('consultation', source.model_copy(update={
        'current_message':'用不超过两句索要扣款明细和维修记录，并解释如何核对。'}), draft)


def test_mixed_answer_does_not_repeat_both_sentences_of_the_letter():
    from app.providers.content_review import ContentReviewRequired, build_review_packet
    from app.agent.grounding import GroundedAnswerDraft
    source = packet(current_message='请写两句索要扣款明细和维修记录，并告诉我怎么逐项核对。',
        verified_statutes=[])
    letter = '请提供扣款明细，列明各项名称及金额。请提供对应维修记录，包括日期和项目。'
    draft = GroundedAnswerDraft(direct_reply='可向房东写：1. '+letter+'取得后核对项目与金额。',
        actions=['索要记录。'], evidence=['保留原件。'], letter_body=letter)
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', source, draft)
    assert build_review_packet('consultation', source, draft.model_copy(update={
        'direct_reply':'取得后核对项目与金额，并对照维修记录的日期和项目。'}))


def test_breach_analysis_requires_a_source_even_in_information_request():
    source = packet(current_message='只要素材目录，也说合同能证明什么。',
        coverage_mode='unverified_guidance', topic_id='service_contract')
    def handler(request):
        data = build_local_answer(source).model_dump()
        data.update(direct_reply='若未按约交付成片，可作为主张对方违约的依据。', used_statute_ids=[])
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            with pytest.raises(ProviderOutputError):
                await DeepSeekProvider(api_key='fixture',client=client).compose_grounded_answer(source)
    run(exercise())


def test_internal_field_reference_is_rewritten_before_final_review():
    source = packet(current_message='请写两句索要记录，再说怎么核对。',
        coverage_mode='unverified_guidance', topic_id='service_contract', letter_draft=None)
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        data = build_local_answer(source).model_dump()
        data.update(direct_reply='请核对日期与项目，稿件见letter_body。' if len(seen) == 1 else '收到记录后核对日期与项目。',
            letter_body='请提供相关记录。请说明记录对应的日期和项目。')
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    result = run(exercise())
    assert len(seen) == 2
    assert result.direct_reply == '收到记录后核对日期与项目。'
    assert 'letter_body' not in result.direct_reply


@pytest.mark.parametrize('question', ['再说合同能证明什么', '也说说照片能说明什么', '再告诉我录音可以证明哪些事'])
def test_requested_evidence_meaning_is_not_lost_when_merging_short_message(question):
    source = packet(current_message='帮我写两句索取记录，' + question + '。',
        coverage_mode='unverified_guidance', topic_id='service_contract', letter_draft=None)
    analysis = '现有材料只能说明其记载内容，不能直接证明对方已履行全部约定。'
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply=analysis, letter_body='请提供记录。请说明保存期限。'))
    assert merged.direct_reply == analysis
    assert merged.letter_body == '请提供记录。请说明保存期限。'


@pytest.mark.parametrize('topic', ['training_refund', 'service_contract'])
def test_formal_analysis_repairs_omitted_conditions_before_full_review(topic):
    core = '若属格式条款，未尽提示说明义务致使未注意或理解，可主张该条款不成为合同内容。条款是否约束本案仍待核对合同。'
    organized = core.replace('。条款', '。\n\n本案条件：条款')
    source = packet(current_message='合同中的收费条款是否约束我？', topic_id=topic,
        coverage_mode='formal', review_plan=True, formal_findings=[core],
        direct_answer_draft=core, letter_draft=None)
    seen, reviewed = [], []
    class ReviewingProvider(DeepSeekProvider):
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            reviewed.append(candidate.direct_reply)
            if '致使未注意或理解' not in candidate.direct_reply:
                from app.providers.content_review import ContentReviewRequired
                error = ContentReviewRequired([{'category':'missing_condition',
                    'excerpt':candidate.direct_reply, 'question':'遗漏未注意或理解的前提。'}])
                error.usage = candidate.usage
                raise error
            return candidate
    def handler(request):
        seen.append(json.loads(request.content))
        data = build_local_answer(source).model_dump()
        data['direct_reply'] = ('若属格式条款，未尽提示说明义务，可主张该条款不成为合同内容。'
                                if len(seen) == 1 else organized)
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await ReviewingProvider(api_key='fixture', client=client,
                content_review_enabled=True).compose_grounded_answer(source)
    result = run(exercise())
    assert len(seen) == 2
    assert reviewed[-1] == organized and len(reviewed) == 2
    assert result.direct_reply == organized


def test_current_message_only_does_not_force_formal_analysis_into_letter():
    source = packet(current_message='只帮我写两句索取合同，不要分析法律。',
        coverage_mode='formal', review_plan=True, formal_findings=['核对格式条款的提示说明义务。'],
        letter_draft='请提供合同文本。请告知预计回复时间。')
    def handler(request):
        data = build_local_answer(source).model_dump()
        data.update(direct_reply=source.letter_draft, letter_body=source.letter_draft)
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='fixture', client=client).compose_grounded_answer(source)
    assert run(exercise()).direct_reply == source.letter_draft


def test_composition_payload_distinguishes_mixed_request_and_array_types():
    source = packet(current_message='帮我写两句，也告诉我保留什么。',
        coverage_mode='unverified_guidance', topic_id='service_contract', letter_draft=None)
    seen = []
    def handler(request):
        body = json.loads(request.content)
        seen.append(json.loads(body['messages'][1]['content']))
        draft = build_local_answer(source).model_dump()
        draft.update(direct_reply='可保留服务订单和完整沟通。',letter_body='请提供作业记录。请说明处理进展。')
        return deepseek_response(json.dumps(draft,ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            await DeepSeekProvider(api_key='test-only',client=client).compose_grounded_answer(source)
    run(exercise())
    assert seen[0]['delivery_mode'] == 'analysis_and_message'
    assert seen[0]['output_limits']['actions']['type'] == 'array'
    assert seen[0]['output_limits']['actions']['items']['type'] == 'string'
    assert 'format_repaired' not in seen[0]['output_limits']
    assert seen[0]['output_limits']['letter_body']['type'] == ['string', 'null']


def test_rejected_analysis_cannot_hide_behind_appended_penalty_sentence():
    source = packet(current_message='培训质量严重不符，退费扣70%违约金。',topic_id='training_refund',
        coverage_mode='formal',confirmed_facts={'penalty_disputed':True,'issue_type':'service_quality'},
        formal_findings=['若违约金过分高于损失，可请求法院适当减少。'],
        direct_answer_draft='需要进一步核对培训服务。')
    def handler(request):
        data = build_local_answer(source).model_dump()
        data['direct_reply']='您可以申请处理扣费，实际损失尚待核对。'
        return deepseek_response(json.dumps(data,ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            with pytest.raises(ProviderOutputError):
                await DeepSeekProvider(api_key='fixture',client=client).compose_grounded_answer(source)
    run(exercise())


def test_training_reference_is_not_replaced_by_short_extraction_draft():
    finding = '质量不符须对照约定；违约致使合同目的不能实现时才可据此解除。若违约金过分高于损失，可请求法院适当减少。'
    source = packet(current_message='培训质量严重不符，退费扣70%违约金。',
        topic_id='training_refund', confirmed_facts={'penalty_disputed': True},
        formal_findings=[finding], direct_answer_draft='培训退费要继续核对。')
    assert build_local_answer(source).direct_reply == finding


def test_long_analysis_is_rewritten_before_review_without_losing_last_issue():
    source = packet(current_message='服务有争议，请分析责任和后续材料。',
        topic_id='service_contract', coverage_mode='unverified_guidance', review_plan=True,
        current_goal=None, direct_answer_draft='请核对服务履行。')
    short = '责任需要结合服务约定与履行材料判断。最后还应保留完整沟通记录。'
    long = '请对照服务约定和实际履行。' * 82 + '最后还应保留完整沟通记录。'
    seen = []
    reviewed = []
    class ReviewingProvider(DeepSeekProvider):
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            reviewed.append(candidate.direct_reply)
            return candidate
    def handler(request):
        seen.append(json.loads(request.content))
        data = build_local_answer(source).model_dump()
        data.update(direct_reply=long if len(seen) == 1 else short, used_statute_ids=[])
        return deepseek_response(json.dumps(data, ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await ReviewingProvider(api_key='fixture', client=client,
                content_review_enabled=True).compose_grounded_answer(source)
    result = run(exercise())
    assert len(seen) == 2
    assert reviewed == [short]
    assert result.direct_reply == short


def test_legal_analysis_without_selected_sources_is_not_published():
    source = packet(current_message='保洁有划痕争议，要求作业记录。',topic_id='service_contract',
        coverage_mode='unverified_guidance')
    def handler(request):
        candidate=build_local_answer(source).model_dump()
        candidate.update(direct_reply='可依据合同履行中的协助义务要求保洁公司提供作业记录。',used_statute_ids=[])
        return deepseek_response(json.dumps(candidate,ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            with pytest.raises(ProviderOutputError):
                await DeepSeekProvider(api_key='fixture',client=client).compose_grounded_answer(source)
    run(exercise())


@pytest.mark.parametrize('deadline', ['三个工作日内','3个工作日内','五天内'])
def test_message_deadline_needs_user_source_not_statute_numbers(deadline):
    source = packet(current_message='请提供作业记录，帮我写两句。',letter_draft=None)
    result = merge_grounded_answer(source,build_local_answer(source),validated(source,
        direct_reply='请提供作业记录。',letter_body=f'请在{deadline}回复作业记录。'))
    assert result.letter_body is None


def test_message_list_labels_do_not_turn_into_amounts_during_merge():
    source = packet(current_message='帮我写两句索取记录，也告诉我保留什么。',
        topic_id='service_contract', coverage_mode='unverified_guidance', letter_draft=None,
        verified_statutes=[])
    body = '请提供以下材料：\n1. 本次服务的作业记录；\n2. 关于争议的处理说明。'
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source,
        direct_reply='可保留服务订单。', letter_body=body))
    assert merged.letter_body
    assert '作业记录' in merged.letter_body and '处理说明' in merged.letter_body


@pytest.mark.parametrize('percentage', ['30%', '百分之三十'])
def test_statutory_percentage_can_change_notation_without_new_money(percentage):
    from tests.test_grounding import general_statute
    statute = general_statute().model_copy(update={
        'verified_text': '约定的违约金超过造成损失的百分之三十的，人民法院一般可以认定为过分高于造成的损失。'})
    source = packet(current_message='培训违约金怎么核对？', topic_id='training_refund',
        verified_statutes=[statute], direct_answer_draft='先核对培训违约金。')
    body = f'培训违约金超过损失{percentage}是一般判断标准，不能当学费上限。'
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source, direct_reply=body))
    assert merged.direct_reply == body
    money = merge_grounded_answer(source, build_local_answer(source), validated(source,
        direct_reply='培训费用为30元。'))
    assert money.direct_reply != '培训费用为30元。'


@pytest.mark.parametrize('extra', ['也告诉我还应保留什么', '还需要准备哪些材料', '另外说说哪些证据有用', '并告诉我先找谁'])
def test_message_plus_evidence_question_preserves_both_deliverables(extra):
    from app.agent.grounding import _requests_communication_text
    message = '请帮我写两句给服务方，' + extra + '。'
    assert not _requests_communication_text(message, '')
    source = packet(current_message=message, case_summary='服务记录待核对。',
        coverage_mode='unverified_guidance', topic_id='service_contract',
        letter_draft=None, direct_answer_draft='服务记录待核对。')
    analysis = '可保留服务订单和完整沟通；没有的列为待取得。'
    body = '请提供作业记录。请说明处理进展。'
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply=analysis, letter_body=body))
    assert merged.direct_reply == analysis
    assert merged.letter_body == body


@pytest.mark.parametrize('question', ['我想知道先怎么核对', '再告诉我如何比较这些记录',
    '下一步应该怎么做', '能否先确认金额用途', '也告诉我是否需要原件'])
@pytest.mark.parametrize('question_first', [True, False])
def test_independent_question_and_draft_keep_analysis(question, question_first):
    from app.agent.grounding import _requests_communication_text
    writing = '写两句向服务方索要记录'
    message = '，'.join((question, writing) if question_first else (writing, question)) + '。'
    assert not _requests_communication_text(message, '')
    source = packet(current_message=message, case_summary='服务记录待核对。',
        coverage_mode='unverified_guidance', topic_id='service_contract', letter_draft=None)
    analysis = '取得服务记录后，可对照原始约定逐项核对；无法对应的部分仍待确认。'
    body = '请提供服务记录。请说明记录所对应的项目。'
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source,
        direct_reply=analysis, letter_body=body))
    assert merged.direct_reply == analysis and merged.letter_body == body


@pytest.mark.parametrize('message', ['写两句问对方如何提供记录。', '拟一段消息问店家是否保留原件。',
    '对方问我怎么核对，我只要你写两句给他。', '不要解释如何核对，写两句给店家。'])
def test_question_inside_requested_message_is_not_an_extra_analysis(message):
    from app.agent.grounding import _requests_communication_text
    assert _requests_communication_text(message, '')


def test_mixed_request_cannot_pass_review_with_message_as_the_entire_answer():
    from app.providers.content_review import build_review_packet, ContentReviewRequired
    source = packet(current_message='我想知道先怎么核对，写两句向对方索要记录。',
        topic_id='service_contract', verified_statutes=[])
    body = '请提供服务记录。请说明记录所对应的项目。'
    candidate = build_local_answer(source).model_copy(update={'direct_reply':body,'letter_body':body})
    with pytest.raises(ContentReviewRequired) as caught:
        build_review_packet('consultation', source, candidate)
    assert caught.value.review_issues[0]['category'] == 'unresolved_request'


def test_two_sentence_constraint_applies_to_message_in_mixed_request():
    source = packet(current_message='帮我写两句，也告诉我保留什么。',
        coverage_mode='unverified_guidance', topic_id='service_contract',
        letter_draft=None, case_summary='服务记录待核对。')
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source,
        direct_reply='可保留服务订单和完整沟通。', letter_body='请提供记录。请说明进展。请保留原件。'))
    assert len(__import__('re').findall(r'[。！？]', merged.letter_body)) == 2
    assert merged.direct_reply == '可保留服务订单和完整沟通。'


@pytest.mark.parametrize('message', ['给我写一段发他的。', '帮我写两句给人事。', '别分析了，写一段发对方。', '请帮我拟两句给居委会。'])
def test_natural_drafting_requests_do_not_need_the_word_wechat(message):
    from app.agent.grounding import _requests_communication_text
    assert _requests_communication_text(message, '')


def test_previously_written_message_is_not_a_new_drafting_request():
    from app.agent.grounding import _requests_communication_text
    assert not _requests_communication_text('我昨天写一段给他了，他还没回复。', '')


@pytest.mark.parametrize('message', ['先帮我写两句。', '拟一段消息。', '替我组织几句话。',
    '请起草一段文字给客服。', '能帮我写个回复吗？', '你帮我写两句。', '麻烦你写两句。'])
def test_sendable_request_is_independent_of_template(message):
    from app.agent.grounding import requests_communication_draft
    assert requests_communication_draft(message, '')
    source = packet(current_message='商家未给排课表。' + message, letter_draft=None)
    body = '请提供排课表。请说明开课记录。'
    result = validated(source, direct_reply='可以这样联系商家。', letter_body=body)
    assert merge_grounded_answer(source, build_local_answer(source), result).letter_body == body


@pytest.mark.parametrize('message', ['别帮我写消息，先分析。', '商家让我写两句。',
    '我昨天拟一段消息发给他了。', '合同写了两句。', '不要起草，先问我。',
    '帮我看看这段回复有没有问题。', '帮我检查这两句话是否合适。', '帮我分析这条消息。', '不要修改已保存的稿件。'])
def test_past_opponent_or_declined_writing_is_not_a_request(message):
    from app.agent.grounding import requests_communication_draft
    assert not requests_communication_draft(message, '')


def test_analysis_and_message_are_both_preserved():
    from app.agent.grounding import requests_communication_draft, _requests_communication_text
    message = '商家未给排课表，请分析要核对什么，并拟一段消息给客服。'
    assert requests_communication_draft(message, '')
    assert not _requests_communication_text(message, '')
    source = packet(current_message=message, letter_draft=None)
    body = '请提供排课表，并说明开课记录。'
    result = validated(source, direct_reply='需要核对商家提供的排课记录。', letter_body=body)
    merged = merge_grounded_answer(source, build_local_answer(source), result)
    assert merged.letter_body == body
    assert merged.direct_reply == '需要核对商家提供的排课记录。'
    assert body not in merged.direct_reply  # The separate message card renders it once.


def test_requested_message_cannot_be_silently_omitted_without_template():
    source = packet(current_message='商家未给排课表，先帮我写两句。', letter_draft=None)
    def handler(request):
        return deepseek_response(json.dumps(build_local_answer(source).model_dump(mode='json'), ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            with pytest.raises(ProviderOutputError):
                await DeepSeekProvider(api_key='test-only', client=client).compose_grounded_answer(source)
    run(exercise())


@pytest.mark.parametrize('field', ['direct_reply', 'actions', 'letter_body'])
def test_final_review_blocks_excluded_goal_even_when_template_authorizes_it(field):
    from app.providers.content_review import build_review_packet, ContentReviewRequired
    source = packet(current_message='要求提供排课表，暂不提退费。',
        allowed_actions=['要求提供排课表。', '要求说明退费金额。'])
    candidate = build_local_answer(source).model_copy(update={
        field: ['要求说明退费金额。'] if field == 'actions' else '要求说明退费金额。'})
    with pytest.raises(ContentReviewRequired):
        build_review_packet('consultation', source, candidate)


def test_template_fallback_respects_current_excluded_goal():
    source = packet(current_message='要求提供排课表，暂不提退费。',
        allowed_actions=['要求说明退费金额。', '要求提供排课表。'],
        direct_answer_draft='要求说明退费金额。', letter_draft='请退费。')
    local = build_local_answer(source)
    assert local.actions == ['要求提供排课表。']
    assert '退费' not in local.direct_reply
    assert local.letter_body is None
    merged = merge_grounded_answer(source, local,
        validated(source, actions=['向法院起诉索赔。'], letter_body='请退费。'))
    assert merged.actions == ['要求提供排课表。']
    assert merged.letter_body is None


def test_explicit_current_action_is_not_replaced_by_topic_template():
    from tests.test_audit_regressions import grounding
    source = grounding('机构一直不给排课表，要求提供排课和开课记录，暂不提退费。', intent='stated_goal')
    action = '要求提供排课和开课记录。'
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source, actions=[action]))
    assert merged.actions == [action]
    # A reported demand is not an approved user action.
    source = grounding('机构要求我先付款才能给排课表，我没有同意。')
    assert not any('先付款' in item for item in source.allowed_actions)


@pytest.mark.parametrize('message,bad,good', [
    ('暂不提退费。', '要求对方退还费用。', '退费问题暂不提出。'),
    ('暂不提退费。', '书面要求机构说明后续履行安排、退费金额、扣费项目和计算方式。', '机构称退费尚未处理。'),
    ('先别投诉。', '协商不成就投诉。', '先不投诉。'),
    ('不要提出赔偿。', '你可以要求赔偿。', '本次不要求赔偿。'),
    ('本轮不谈诉讼。', '建议向法院起诉。', '本轮不谈诉讼。'),
    ('先别投诉了。', '必要时投诉。', '暂不投诉。'),
    ('我暂时不想退款，先核对记录。', '请退款。', '暂不要求退款。'),
    ('这次不要再要求退费了。', '请退费。', '本次不提退费。'),
    ('暂不退费、暂不起诉、暂不投诉。', '建议投诉。', '先核对。'),
    ('退款先不提。', '请退还学费。', '本次不提退费。'),
])
def test_current_goal_exclusions_apply_across_remedies(message, bad, good):
    from app.agent.fact_assertions import contradicts_current_goal
    assert contradicts_current_goal(bad, message)
    assert not contradicts_current_goal(good, message)


@pytest.mark.parametrize('message', ['商家不退款，我希望拿回钱。', '机构不退费，先帮我写两句。',
    '如果暂不退费会怎样？', '不退还学费，但押金请退我。'])
def test_other_party_refusal_and_partial_goal_do_not_exclude_all_refunds(message):
    from app.agent.fact_assertions import excluded_current_goals
    assert not excluded_current_goals(message)


def test_excluded_goals_cannot_return_through_evidence_question_or_letter_fallback():
    from app.agent.models import CommunicationGuide
    source = packet(current_message='暂不退费，先核对排课记录。', letter_draft='请退费。',
        evidence_targets=['书面提出退款并保留记录。'], one_allowed_next_question='请说明退款金额。')
    local = build_local_answer(source)
    assert not any('退款' in item for item in local.evidence)
    assert local.next_question is None
    template = CommunicationGuide(recipient='机构', channels=['原沟通渠道'], when_to_send='核对后',
        objective='退款', message='请退费。', after_sending=['保存回复'], escalation=['提出退款'])
    from app.agent.errors import ProviderOutputError
    with pytest.raises(ProviderOutputError):
        ConsultationPipeline._grounded_letter(template, local, current_message=source.current_message)


def test_mentioned_authority_does_not_change_requested_recipient():
    source = packet(current_message='店家之前让我去法院。先帮我写两句给店家。',
        letter_recipient='店家', letter_draft='请店家说明记录。')
    result = merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body='法院：请核对店家的相关记录。'))
    assert result.letter_body is None


@pytest.mark.parametrize('approved,claim', [('10元运费', '300元维修费'), ('300元运费', '300元维修费')])
def test_no_template_payment_assent_binds_amount_and_fee_object(approved, claim):
    message = f'我同意支付{approved}，但店家要求我支付300元维修费，我没有同意维修费。先帮我写两句。'
    source = packet(current_message=message, case_summary=message, letter_draft=None)
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body=f'我同意支付{claim}。'))
    assert merged.letter_body is None
    safe = merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body=f'我同意支付{approved}，请先说明维修费依据。'))
    assert safe.letter_body == f'我同意支付{approved}，请先说明维修费依据。'


def test_combined_answer_cannot_lose_its_message_during_final_length_bound():
    from app.agent.grounding import GroundedAnswerComposition
    from app.agent.models import UsageInfo
    source = packet(current_message='请分析排课记录，并拟一段消息。',
        one_allowed_next_question='请说明排课记录中尚需补充的情况。' * 15, letter_draft=None)
    raw = {**build_local_answer(source).model_dump(),
        'direct_reply': '需要核对排课记录，并保留完整回复。' * 57,
        'letter_body': '请提供排课记录，并说明实际开课时间与课程安排。'}
    class Isolated(DeepSeekProvider):
        async def _request_structured(self, payload, validator, **kwargs):
            return validator(json.dumps(raw), UsageInfo(), None)
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            return candidate
    async def exercise():
        with pytest.raises(ProviderOutputError):
            await Isolated(api_key='fixture', content_review_enabled=True).compose_grounded_answer(source)
    run(exercise())


def test_formal_followup_can_request_sendable_text_without_a_new_plan(tmp_path):
    from tests.test_pipeline import make_pipeline
    from app.agent.routing import CoverageResult
    pipeline, _ = make_pipeline(tmp_path)
    source = pipeline._build_grounding_packet(message='帮我写两句给房东。',
        coverage=pipeline._formal_coverage(pipeline.registry.get('deposit_deduction')),
        facts={}, turns=[], actions=['通过文字提出诉求并保留回复。'], evidence=['保留沟通记录。'], limitations=[])
    assert source.letter_draft and source.letter_recipient


def test_current_followup_gets_safe_communication_steps_for_new_issue(tmp_path):
    from tests.test_pipeline import make_pipeline
    from app.agent.routing import CoverageResult
    pipeline, _ = make_pipeline(tmp_path)
    source = pipeline._build_grounding_packet(message='工资已到账，现在公司不给离职证明。',
        coverage=CoverageResult(mode='unverified_guidance', topic_id='wage_social_insurance', topic_label='工资社保', notice='测试'),
        facts={'harm': '公司不给离职证明'}, turns=[], actions=['核对欠付工资。'], evidence=['保留工资条。'], limitations=[])
    assert any('工资已到账，现在公司不给离职证明' in item for item in source.allowed_actions)
    assert not any('核对欠付工资' in item for item in source.allowed_actions)


@pytest.mark.parametrize('message, obsolete, pending', [
    ('工资已到账，现在公司不给离职证明。', '核对欠付工资。', '索取离职证明。'),
    ('押金已经退了，现在还有物品没还。', '要求退还押金。', '核对物品返还安排。'),
    ('货物已归还，但维修记录还没给。', '要求归还货物。', '要求提供维修记录。'),
    ('原带找到了，不用找了。U盘还没拿到。', '请继续查找原带。', '要求交付U盘。'),
    ('我不要求退款了，我希望继续维修。', '要求退款。', '确认维修安排。'),
])
def test_completion_only_retires_the_matching_action(message, obsolete, pending):
    from tests.test_audit_regressions import pipeline
    from app.agent.routing import CoverageResult
    source = pipeline()._build_grounding_packet(message=message,
        coverage=CoverageResult(mode='unverified_guidance', topic_id='service_contract',
                                topic_label='服务合同', notice='测试'),
        facts={}, turns=[], actions=[obsolete, pending], evidence=['保留沟通记录。'], limitations=[])
    assert obsolete not in source.allowed_actions
    assert pending in source.allowed_actions


@pytest.mark.parametrize('message', ['如果工资已到账，还要做什么？', '工资未到账，公司也没开离职证明。',
                                   '部分工资已到账，剩余工资还欠着。',
                                   '工资已到账，但没全付，剩余还欠着。'])
def test_uncertain_or_partial_completion_does_not_retire_the_pending_action(message):
    from tests.test_audit_regressions import pipeline
    from app.agent.routing import CoverageResult
    source = pipeline()._build_grounding_packet(message=message,
        coverage=CoverageResult(mode='unverified_guidance', topic_id='wage_social_insurance',
                                topic_label='工资', notice='测试'),
        facts={}, turns=[], actions=['核对欠付工资。'], evidence=['保留沟通记录。'], limitations=[])
    assert '核对欠付工资。' in source.allowed_actions


@pytest.mark.parametrize('message, goal', [
    ('捧花做坏了，店里要我签没有异议才让我拿走，我该怎么办？', None),
    ('朋友说猫抓坏了沙发，让我先赔钱才给接走，我想先接猫。', '先接回猫'),
    ('平台注销账号要先同意继续使用我的照片，我只想停用账号。', '停用账号'),
])
def test_communication_composition_prioritizes_current_problem_over_generic_template(message, goal):
    source = packet(current_message=message, case_summary=message, current_goal=goal,
                    coverage_mode='unverified_guidance', topic_id='service_contract',
                    verified_statutes=[], direct_answer_draft=None,
                    letter_objective='核对服务约定、已履行内容和明确后续处理安排',
                    letter_recipient='与你约定服务的对方',
                    letter_draft='您好，我想核对服务约定和后续处理安排。')
    seen = {}
    def handler(request):
        seen.update(json.loads(request.content))
        return deepseek_response(json.dumps(build_local_answer(source).model_dump(mode='json'), ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='test-only', client=client).compose_grounded_answer(source)
    run(exercise())
    material = json.loads(seen['messages'][1]['content'])
    assert material['current_message'] == message
    assert material.get('current_goal') == goal
    assert 'letter_draft' not in material
    assert material['communication_requested'] is True
    instructions = seen['messages'][0]['content']
    assert '通用沟通目标只是参考' in instructions
    assert '不能只在direct_reply回应关键争议' in instructions
    assert '只能让它更像真人书面陈述' not in instructions


def test_saved_communication_rewrite_is_still_a_request_for_sendable_text():
    from app.agent.grounding import _requests_communication_text
    message = '根据工作台已保存的协商沟通稿改短一些，保留不签无争议以及先核对押金，不新增赔偿请求。'
    assert _requests_communication_text(message, '')
    assert not _requests_communication_text(message+'并解释法律依据。', '')
    assert _requests_communication_text('把工作台保存的文书改短，只要U盘和押金。', '')


def test_two_sentence_message_preserves_content_within_requested_sentence_count():
    source = packet(current_message='给我两句微信，先取回U盘，再核对押金。',
        case_summary='转录服务有争议，用户希望先取回U盘。',
        topic_id='service_contract', coverage_mode='unverified_guidance',
        letter_draft='请交付U盘并核对押金。')
    body = '请交付U盘。原带请继续找。不签无异议。请回复取件安排。'
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source, letter_body=body))
    assert merged.direct_reply == merged.letter_body
    assert len(__import__('re').findall(r'[。！？!?]+', merged.letter_body)) == 2
    assert all(part in merged.letter_body for part in ['交付U盘', '原带请继续找', '不签无异议', '取件安排'])


def test_old_assistant_prose_is_not_sent_as_current_composition_material():
    old_answer = '旧助手曾误称维修费为9876元，已经确认对方承担责任。'
    source = packet(current_message='现在要准备什么材料？', turn_intent='question',
                    confirmed_facts={'amount': 2000}, previously_answered=[old_answer],
                    one_allowed_next_question='现在要准备什么材料？')
    # Server-side de-duplication still applies even though old prose stays out
    # of the model prompt.
    source = source.model_copy(update={'previously_answered': [old_answer, source.one_allowed_next_question]})
    seen = {}
    def handler(request):
        seen.update(json.loads(request.content))
        return deepseek_response(json.dumps(build_local_answer(source).model_dump(mode='json'), ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='test-placeholder', client=client).compose_grounded_answer(source)
    result = run(exercise())
    payload = json.loads(seen['messages'][1]['content'])
    assert old_answer not in seen['messages'][1]['content']
    assert payload['confirmed_facts']['amount'] == 2000
    assert payload['current_message'] == '现在要准备什么材料？'
    assert 'direct_answer_draft' not in payload
    assert result.next_question is None


def test_history_assistant_number_does_not_authorize_a_new_amount():
    source = packet(current_message='相机送修后需要准备什么材料？', topic_id='service_contract',
                    coverage_mode='unverified_guidance', previously_answered=['维修费9876元。'])
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply='相机维修费为9876元，请保留维修记录。'))
    assert '9876' not in merged.direct_reply
    confirmed = source.model_copy(update={'confirmed_facts': {'amount': 9876}})
    assert '9876' in merge_grounded_answer(confirmed, build_local_answer(confirmed),
        validated(confirmed, direct_reply='相机维修费为9876元，请保留维修记录。')).direct_reply


def test_saved_draft_numbers_do_not_become_confirmed_case_amounts():
    from uuid import uuid4
    source = packet(saved_drafts=[dict(version_id=str(uuid4()), source_turn_id=str(uuid4()),
        title='未核对的沟通稿', body='商家应赔偿987654元。', truncated=False)])
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply='商家应赔偿987654元。'))
    assert '987654' not in merged.direct_reply


def test_extracted_answer_draft_is_not_an_independent_number_source():
    source = packet(current_message='相机送修后需要准备什么材料？', topic_id='service_contract',
                    coverage_mode='unverified_guidance', direct_answer_draft='相机维修费为9876元。')
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply='相机维修费为9876元，请保留维修记录。'))
    assert '9876' not in merged.direct_reply
    assert '9876' not in build_local_answer(source).direct_reply
    assert '9876' in build_local_answer(source.model_copy(update={'confirmed_facts': {'amount': 9876}})).direct_reply


@pytest.mark.parametrize('question', ['请问您希望维修方继续修复还是交还相机？', '你希望怎么处理？'])
def test_inline_followup_prompt_does_not_bypass_backend_question_slot(question):
    source = packet(current_message='照片有', turn_intent='new_fact',
                    case_summary='相机未修好，用户有照片', current_goal=None,
                    topic_id='service_contract', coverage_mode='unverified_guidance',
                    direct_answer_draft='照片请保留原件。' + question)
    assert question not in build_local_answer(source).direct_reply
    answer = validated(source, direct_reply='照片请保留原件。' + question)
    assert answer.direct_reply == '照片请保留原件。'
    assert answer.next_question is None


def test_inline_followup_cleanup_preserves_quoted_user_question():
    source = packet(current_message='照片怎么整理？', turn_intent='question')
    reply = '你问的是“照片怎么整理？”，请按时间保存原件。'
    assert validated(source, direct_reply=reply).direct_reply == reply
    quoted = '你希望交还相机，对方却问“你同意赔偿吗？”；请先核对协议。'
    assert strip_inline_followup_prompt(quoted) == quoted


@pytest.mark.parametrize('message', ['我怎么问维修店零件去向？', '那我跟他说啥', '帮我写一段问商家的话',
    '我该怎么跟他说', '我要怎么和他沟通', '帮我拟一段话'])
def test_requested_communication_question_is_kept_as_useful_answer(message):
    source = packet(current_message=message, turn_intent='question', topic_id='service_contract',
                    case_summary='维修店丢弃零件，用户询问如何书面联系', coverage_mode='unverified_guidance')
    text = '可以这样问维修店：\n请问旧零件具体由谁、在什么时间处置？'
    assert validated(source, direct_reply=text).direct_reply == text
    assert build_local_answer(source.model_copy(update={'direct_answer_draft': text})).direct_reply == text


@pytest.mark.parametrize('renderer', [ConsultationPipeline._grounded_text, ConsultationPipeline._grounded_followup_text])
def test_rendering_does_not_repeat_an_identical_legal_notice(renderer):
    draft = build_local_answer(packet())
    notice = draft.legal_explanation[0]
    draft = draft.model_copy(update={'direct_reply': '请先保存本案订单。\n\n' + notice})
    text = renderer(draft)
    assert text.count(notice) == 1
    assert '请先保存本案订单' in text


def test_inline_sequential_list_after_explicit_list_intro_is_not_new_money():
    source = packet(letter_recipient='商家', letter_draft='请商家说明检测结果和维修记录。')
    assert validated(source, letter_body='请商家提供以下信息：1. 当前检测结果；2. 已实施的维修记录。')


def test_compensation_request_is_not_mistaken_for_counterparty_promise():
    source = packet(current_message='我不想让他补救了，就想赔钱',
                    topic_id='service_contract', coverage_mode='unverified_guidance',
                    current_goal='要求洗衣店赔偿，不接受补救处理',
                    letter_draft='我要求洗衣店就外套缩水进行赔偿。')
    assert validated(source, letter_body='我现提出由贵店就外套缩水向我支付相应赔偿，请书面回复。')


@pytest.mark.parametrize('body', [
    '贵店应赔偿外套损失。', '贵店必须支付赔偿。',
    '贵司相应承担全部责任。', '贵司相应支付全部赔偿。',
    '贵店必须支付相应赔偿。',
    '我放弃其他权利，只要求赔偿。',
])
def test_compensation_wording_fix_preserves_promise_and_waiver_guards(body):
    source = packet(letter_draft='我要求洗衣店就外套缩水进行赔偿。')
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body=body))
    assert merged.letter_body is None


@pytest.mark.parametrize('body', [
    '金额：5. 欧元。', '期限：5. 分钟。',
    '以下信息：1. 欧元；2. 检测记录。',
    '以下信息：1. 需支付9876元；2. 检测记录。',
    '以下信息：1. 检测结果；3. 维修记录。',
    '以下信息：1. 秒；2. 周。',
    '以下信息：1. 美分；2. 美分。',
])
def test_list_format_compatibility_does_not_hide_amounts_or_terms(body):
    source = packet(letter_recipient='商家', letter_draft='请商家说明检测结果和维修记录。', verified_statutes=[])
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body=body))
    assert merged.letter_body is None


@pytest.mark.parametrize('message', ['窗帘做短了，我想先拿回来', '我不记得有没有约定尺寸和费用', '我们没有约定过尺寸和费用'])
def test_letter_cannot_invent_a_previously_agreed_size_or_price(message):
    source = packet(current_message=message, case_summary=message,
                    coverage_mode='unverified_guidance', topic_id='service_contract',
                    letter_draft='我想先拿回窗帘，请回复什么时候可以取。')
    text = '尾款按我们之前说好的尺寸和费用对清楚再处理。'
    merged = merge_grounded_answer(source, build_local_answer(source), validated(source, letter_body=text))
    assert merged.letter_body is None
    conditional = '先核对尺寸和费用，再商量尾款怎么处理。'
    assert merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body=conditional)).letter_body == conditional


def test_explicitly_agreed_terms_can_be_repeated_in_letter():
    message = '我们之前说好了尺寸和费用，窗帘却做短了'
    source = packet(current_message=message, case_summary=message,
                    coverage_mode='unverified_guidance', topic_id='service_contract',
                    letter_draft='请核对我们之前说好的尺寸和费用。')
    text = '尾款按我们之前说好的尺寸和费用对清楚再处理。'
    assert merge_grounded_answer(source, build_local_answer(source),
        validated(source, letter_body=text)).letter_body == text


@pytest.mark.parametrize('wrong', [
    '丢布前对方是否征得你同意，还要核对。',
    '现阶段仍需核对尺寸约定、尾款支付条件和对方处理剩余布料前是否取得同意，不能单凭对方说法认定你同意扔布。',
])
def test_current_disposal_denial_is_not_replaced_with_a_consent_question(wrong):
    message = '我没说不付钱，也没同意扔布，改一下。'
    source = packet(current_message=message, case_summary='窗帘做短，余料被丢弃',
                    topic_id='service_contract', coverage_mode='unverified_guidance',
                    turn_intent='correction', direct_answer_draft=wrong)
    assert wrong not in build_local_answer(source).direct_reply
    assert '没同意扔布' in build_local_answer(source).direct_reply
    assert wrong not in merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply=wrong)).direct_reply


def test_no_statute_selected_does_not_append_a_notice_about_following_statutes():
    draft = build_local_answer(packet()).model_copy(update={
        'direct_reply': '请回复我什么时候可以取回窗帘。', 'used_statute_ids': [],
    })
    assert ConsultationPipeline._grounded_text(draft) == draft.direct_reply


@pytest.mark.parametrize('topic', ['service_contract', 'unknown'])
def test_payment_hold_on_custom_work_retrieves_the_specific_statutory_rule(topic):
    refs = general_basis_refs(topic, '找人做窗帘，做短了，不付尾款就不给拿')
    assert '民法典.第七百八十三条' in refs
    assert '民法典.第七百八十一条' in refs
    assert '民法典.第七百八十三条' not in general_basis_refs('service_contract', '会员服务没有履行')
    assert '民法典.第七百八十三条' not in general_basis_refs('general_rental', '房东维修窗帘，不交尾款不给拿')


@pytest.mark.parametrize('has_material_dispute', [False, True])
def test_citing_work_product_retention_keeps_the_statutory_condition_in_answer(has_material_dispute):
    from pathlib import Path
    from app.retrieval.database import connect_database, get_statute_by_ref
    db = connect_database(Path(__file__).resolve().parents[1] / 'data' / 'statutes.db')
    try:
        record = get_statute_by_ref(db, '民法典.第七百八十三条')
        material = get_statute_by_ref(db, '民法典.第七百八十四条') if has_material_dispute else None
    finally:
        db.close()
    statute = GroundingStatute.from_statute(record, basis_scope='general')
    statutes = [statute]
    if material:
        statutes.append(GroundingStatute.from_statute(material, basis_scope='general'))
    source = packet(current_message='窗帘做短了，不付尾款就不给拿', current_goal='先取回窗帘',
                    case_summary='窗帘定作交付和尾款争议', topic_id='service_contract',
                    coverage_mode='unverified_guidance', verified_statutes=statutes)
    draft = build_local_answer(source)
    merged = merge_grounded_answer(source, draft, validated(source,
        direct_reply='窗帘交付和尾款问题还需要核对约定。', used_statute_ids=[statute.statute_id]))
    assert statute.applicability_notice in merged.legal_explanation
    assert '未约定先付款不等于没有留置' in ConsultationPipeline._grounded_text(merged)
    if has_material_dispute:
        assert '民法典.第七百八十四条' in merged.used_statute_ids
        assert '不能仅因未写明返还余料就推定可以丢弃' in ConsultationPipeline._grounded_text(merged)


@pytest.mark.parametrize('message,context', [
    ('先别讲道理，给我一句能发的话。', '窗帘做短，用户希望先取回窗帘'),
    ('太长了，就一句话。', '窗帘做短；用户说：给我一段微信'),
])
def test_message_only_request_has_one_validated_text_for_display_and_copy(message, context):
    source = packet(current_message=message, case_summary=context, topic_id='service_contract',
                    coverage_mode='unverified_guidance', letter_recipient='窗帘制作方',
                    letter_draft='我想先取回窗帘，请回复时间。')
    body = '我想先取回窗帘。请回复什么时候可以取。'
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply='可以发：“我想先取回窗帘，请回复时间。”', letter_body=body))
    assert merged.direct_reply == merged.letter_body
    assert merged.letter_body == '我想先取回窗帘；请回复什么时候可以取。'
    assert not merged.used_statute_ids
    assert ConsultationPipeline._grounded_text(merged) == merged.letter_body


def test_single_sentence_explanation_is_not_replaced_with_a_message_to_counterparty():
    source = packet(current_message='给我一句话解释什么是留置权',
                    case_summary='之前要求给我一段微信，现在询问留置权的意思',
                    topic_id='service_contract', coverage_mode='unverified_guidance',
                    letter_recipient='窗帘制作方', letter_draft='请回复什么时候可以取回窗帘。')
    explanation = '这是关于留置权含义的解释。'
    merged = merge_grounded_answer(source, build_local_answer(source),
        validated(source, direct_reply=explanation, letter_body='请回复什么时候可以取回窗帘。'))
    assert merged.direct_reply == explanation
