from __future__ import annotations

import json

import pytest


@pytest.mark.parametrize('text,allowed', [
    ('学校并非只要不能证明自己没错就必然赔偿。', True),
    ('并非只因缺少记录就一定获赔。', True),
    ('有付款凭证也不能保证胜诉。', True),
    ('不能保证胜诉，但你必然获赔。', False),
    ('学校并非只要不能证明自己没错就必然赔偿。你一定获赔。', False),
    ('并非不能保证胜诉。', False),
    ('学校只要不能证明自己没错就必然赔偿。', False),
    ('学校并非只要不能证明自己没错就必然赔偿，可要求支付1800元。', False),
    ('不能保证胜诉，请按第1200条办理。', False),
])
def test_negated_outcome_guarantee_keeps_assertions_numbers_and_citations_guarded(text, allowed):
    from app.agent.grounding import _sentence_allowed
    assert _sentence_allowed(text, set()) is allowed


@pytest.mark.parametrize('reference', ['民法典第五百七十七条', '《中华人民共和国民法典》第577条',
    '现有资料尚不能确定《民法典》第577条', '《民法典》适用时，依据其第577条',
    '《民法典》第577条；第577条'])
@pytest.mark.parametrize('prefix', ['根据', '依'])
def test_named_inline_statute_is_retained_and_bound_to_delivered_source(reference, prefix):
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    local = build_local_answer(source)
    text = f'{prefix}{reference}，如履行不符合约定，可要求采取补救措施；具体责任仍须核对合同和履行证据。'
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply':text,
        'used_statute_ids':[]}),provider='fake',model='test')
    merged = merge_grounded_answer(source, local, candidate)
    assert merged.direct_reply == text
    assert merged.used_statute_ids == ['民法典.第五百七十七条']
    from app.providers.content_review import build_review_packet
    review = build_review_packet('consultation', source, merged)
    bound = next(unit for unit in review.units if unit.path == 'used_statute_ids[0]')
    law = next(item for item in review.sources if item.role == 'statute')
    original = next(item for item in review.sources if item.path == 'current_message')
    assert any(law.source_id in group for group in bound.required_source_groups)
    assert any(original.source_id in group for group in bound.required_source_groups)
    assert any(text in unit.text for unit in review.units)


@pytest.mark.parametrize('reference', ['劳动法第五百七十七条', '虚构民法典第五百七十七条',
    '民法典第578条', '民法典第5770条', '民法典第577条之一', '第577条'])
def test_inline_reference_requires_same_law_and_exact_supplied_article(reference):
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    local = build_local_answer(source)
    text = f'根据{reference}，如履行不符合约定，可要求采取补救措施。'
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply':text}),provider='fake',model='test')
    assert merge_grounded_answer(source, local, candidate).direct_reply != text


@pytest.mark.parametrize('selected, ambiguous, resolves', [
    (True, False, True), (False, False, False), (True, True, False),
])
def test_formal_plan_resolves_only_unambiguous_parenthesized_article_from_selected_sources(selected, ambiguous, resolves):
    source = packet(topic_id='service_contract', current_goal=None, review_plan=True,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    law = source.verified_statutes[0]
    if ambiguous:
        other = law.model_copy(update={'statute_id': '其他法规.第五百七十七条', 'law_name': '其他法规'})
        source = source.model_copy(update={'verified_statutes': [law, other]})
    local = build_local_answer(source)
    text = '服务未按约完成时，可要求补救（第五百七十七条），具体仍须核对合同。'
    answer = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply': text,
        'used_statute_ids': [law.statute_id] if selected else []}), provider='fake', model='test')
    merged = merge_grounded_answer(source, local, answer)
    if resolves:
        assert merged.direct_reply == text.replace('（', f'（《{law.law_name}》')
        assert law.statute_id in merged.used_statute_ids
    else:
        assert merged.direct_reply == local.direct_reply


def test_formal_plan_review_uses_original_statement_instead_of_extracted_fact_as_evidence():
    from app.providers.content_review import build_review_packet

    source = packet(topic_id='service_contract', current_goal=None, review_plan=True,
        current_message='我已经支付了2000元。', confirmed_facts={'amount': 2000})
    review = build_review_packet('consultation', source, build_local_answer(source))
    assert any(item.role == 'user_statement' and item.text == source.current_message for item in review.sources)
    assert all(item.role != 'extracted_fact' for item in review.sources)


@pytest.mark.parametrize('intervening, resolves', [('', True), ('《服务合同》另有约定；', False)])
@pytest.mark.parametrize('separator', ['；', '，'])
def test_formal_explanation_can_continue_an_explicit_law_reference_only_in_its_own_scope(intervening, resolves, separator):
    source = packet(topic_id='service_contract', current_goal=None, review_plan=True,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    law = source.verified_statutes[0]
    local = build_local_answer(source)
    first = f'依《{law.law_name}》{law.article_no}，服务未按约完成时可核对违约责任{separator}'
    text = first + intervening + f'{law.article_no}规定，实际责任还须核对合同和履行记录。'
    answer = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply': text,
        'used_statute_ids': [law.statute_id]}), provider='fake', model='test')
    merged = merge_grounded_answer(source, local, answer)
    if resolves:
        assert merged.direct_reply == first + f'《{law.law_name}》{law.article_no}规定，实际责任还须核对合同和履行记录。'
    else:
        assert merged.direct_reply == local.direct_reply


@pytest.mark.parametrize('edited_clause, resolves', [(False, True), (True, False)])
def test_formal_plan_binds_a_bare_article_followed_by_its_exact_original_clause(edited_clause, resolves):
    clause = '承租人应当妥善保管租赁物'
    law = general_statute().model_copy(update={'statute_id': '民法典.第七百一十四条',
        'article_no': '第七百一十四条', 'verified_text': clause + '，因保管不善造成租赁物毁损、灭失的，应当承担赔偿责任。'})
    source = packet(topic_id='rental_deposit', current_goal=None, review_plan=True, verified_statutes=[law],
        current_message='房东还没有退押金，我该怎么办？', case_summary='房东还没有退押金。')
    local = build_local_answer(source)
    cited_clause = clause.replace('保管', '购买') if edited_clause else clause
    text = f'押金可先与房东核对。{law.article_no}，{cited_clause}，仍须核对租赁物情况。'
    answer = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply': text,
        'used_statute_ids': [law.statute_id]}), provider='fake', model='test')
    merged = merge_grounded_answer(source, local, answer)
    if resolves:
        assert merged.direct_reply == text.replace(law.article_no, f'《{law.law_name}》{law.article_no}')
    else:
        assert merged.direct_reply == local.direct_reply


def test_formal_law_review_identifies_the_exact_law_and_original_evidence_for_each_citation():
    from app.providers.content_review import build_review_packet, review_payload

    source = packet(topic_id='service_contract', current_goal=None, review_plan=True,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    review = build_review_packet('consultation', source, build_local_answer(source))
    law = next(item for item in review.sources if item.role == 'statute')
    original = next(item for item in review.sources if item.path == 'current_message')
    wire = json.loads(review_payload(review, compact_references=True)['messages'][1]['content'])
    unit = next(item for item in wire['units'] if item['path'] == 'plan_citations[0]')
    assert unit['text'].startswith(f'本条原文用{law.source_id}的片段')
    assert unit['required_source_groups'] == [[original.source_id], [law.source_id]]


@pytest.mark.parametrize('selected, conflicting, resolves', [(True, False, True), (False, False, False), (True, True, False)])
def test_formal_legal_phrase_uses_only_its_unambiguous_selected_source(selected, conflicting, resolves):
    source = packet(topic_id='service_contract', current_goal=None, review_plan=True,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    law = source.verified_statutes[0]
    local = build_local_answer(source)
    prefix = '《另一本法规》另有规定，' if conflicting else '服务未按约完成的，'
    text = f'{prefix}依{law.article_no}可以核对补救条件，实际责任仍须依据履行记录判断。'
    answer = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply': text,
        'used_statute_ids': [law.statute_id] if selected else []}), provider='fake', model='test')
    merged = merge_grounded_answer(source, local, answer)
    if resolves:
        assert merged.direct_reply == text.replace(law.article_no, f'《{law.law_name}》{law.article_no}')
    else:
        assert merged.direct_reply == local.direct_reply


@pytest.mark.parametrize('text', [
    '《民法典》对合同有规定。根据第577条，可以要求补救。',
    '《民法典》与《劳动法》对不同情形有规定，依据其第577条，可以要求补救。',
    '《民法典》第577条与《劳动法》调整不同事项；第577条支持补救。',
    '《民法典》第577条说明补救；第9999条要求付款。',
    '《民法典》可以支持577元赔偿，依据其第577条，可以要求补救。',
])
def test_separated_article_requires_unambiguous_law_without_hiding_amounts(text):
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    local = build_local_answer(source)
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply':text}),provider='fake',model='test')
    assert merge_grounded_answer(source, local, candidate).direct_reply != text


def test_inline_article_number_does_not_authorize_the_same_number_as_money():
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    local = build_local_answer(source)
    text = '根据民法典第577条，可以要求赔偿577元。'
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply':text}),provider='fake',model='test')
    assert merge_grounded_answer(source, local, candidate).direct_reply != text


def test_multiple_articles_keep_original_law_context_through_binding():
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    other = source.verified_statutes[0].model_copy(update={'statute_id':'民法典.第五百七十八条', 'article_no':'第五百七十八条'})
    source = source.model_copy(update={'verified_statutes':[*source.verified_statutes, other]})
    local = build_local_answer(source)
    text = '依据《民法典》第577条；第578条分析服务补救时，仍须核对合同和履行证据。'
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply':text, 'used_statute_ids':[]}),provider='fake',model='test')
    result = merge_grounded_answer(source, local, candidate)
    assert result.direct_reply == text
    assert set(result.used_statute_ids) == {item.statute_id for item in source.verified_statutes}


@pytest.mark.parametrize('second_law', ['《消费者权益保护法》', '《民法典》'])
def test_each_law_keeps_its_own_article_list_in_a_mixed_sentence(second_law):
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    base = source.verified_statutes[0]
    extra = [base.model_copy(update={'statute_id': '民法典.第五百七十八条', 'article_no': '第五百七十八条'}),
        base.model_copy(update={'statute_id': '消费者权益保护法.第二十三条', 'law_name': '中华人民共和国消费者权益保护法', 'article_no': '第二十三条'}),
        base.model_copy(update={'statute_id': '消费者权益保护法.第五十三条', 'law_name': '中华人民共和国消费者权益保护法', 'article_no': '第五十三条'})]
    source = source.model_copy(update={'verified_statutes': [base, *extra]})
    local = build_local_answer(source)
    text = ('依据《民法典》第577条、第578条和《消费者权益保护法》第23条、第53条，服务补救仍须核对合同及适用条件。'
        if second_law == '《消费者权益保护法》' else
        '依据《消费者权益保护法》第23条、第53条及《民法典》第577条、第578条，服务补救仍须核对合同及适用条件。')
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply': text, 'used_statute_ids': []}), provider='fake', model='test')
    merged = merge_grounded_answer(source, local, candidate)
    assert merged.direct_reply == text
    assert set(merged.used_statute_ids) == {'民法典.第五百七十七条', '民法典.第五百七十八条',
        '消费者权益保护法.第二十三条', '消费者权益保护法.第五十三条'}
    invalid = text.replace('《消费者权益保护法》第23条、第53条', '《消费者权益保护法》第23条、第578条')
    assert merge_grounded_answer(source, local, candidate.model_copy(update={'direct_reply': invalid})).direct_reply != invalid


def test_official_nested_title_article_range_requires_every_supplied_article():
    source = packet(topic_id='service_contract', current_goal=None,
        current_message='服务未按约完成，能要求补救吗？', case_summary='服务未按约完成。')
    title = '最高人民法院关于适用《中华人民共和国民法典》合同编通则若干问题的解释'
    base = source.verified_statutes[0]
    laws = [base.model_copy(update={'statute_id': f'民法典合同编通则解释.第{n}条',
        'law_name': title, 'article_no': f'第{n}条'}) for n in ('六十四', '六十五', '六十六')]
    source = source.model_copy(update={'verified_statutes': laws})
    local = build_local_answer(source)
    text = '依据《最高人民法院关于适用〈中华人民共和国民法典〉合同编通则若干问题的解释》第六十四条至第六十六条，服务补救仍须核对合同及适用条件。'
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'direct_reply': text, 'used_statute_ids': []}), provider='fake', model='test')
    final = merge_grounded_answer(source, local, candidate)
    assert final.direct_reply == text
    assert set(final.used_statute_ids) == {'民法典合同编通则解释.第六十四条',
        '民法典合同编通则解释.第六十五条', '民法典合同编通则解释.第六十六条'}
    missing = source.model_copy(update={'verified_statutes': [laws[0], laws[2]]})
    assert merge_grounded_answer(missing, local, candidate).direct_reply != text
    wrong_title = text.replace('中华人民共和国民法典', '中华人民共和国劳动法')
    assert merge_grounded_answer(source, local, candidate.model_copy(update={'direct_reply': wrong_title})).direct_reply != wrong_title


def test_statute_retrieval_includes_original_scope_and_capacity_rules(tmp_path):
    from tests.test_pipeline import make_pipeline
    pipeline, _ = make_pipeline(tmp_path)
    housing = {s.ref:s for s in pipeline._retrieve_statutes_by_refs(['住房租赁条例.第十条'])}
    assert housing['住房租赁条例.第二条'].content.endswith('城镇国有土地上住房租赁活动及其监督管理，适用本条例。')
    assert '2025年9月15日' in housing['住房租赁条例.第五十条'].content
    school = {s.ref:s for s in pipeline._retrieve_statutes_by_refs(['民法典.第一千二百条'])}
    assert '八周岁以上的未成年人' in school['民法典.第十九条'].content
    assert '不满八周岁的未成年人' in school['民法典.第二十条'].content
    assert '八周岁以上的未成年人不能辨认自己行为的，适用前款规定' in school['民法典.第二十一条'].content


@pytest.mark.parametrize('message,topic,substantive,needs_control', [
    ('孩子在校内活动摔伤，学校是不是只要不能证明自己没错就要赔？请解释举证条件。',
     'education_minor_safety', '民法典.第一千二百条', False),
    ('房东主张墙面损坏扣押金，谁要举证？维修记录在房东手里，他拒不提供，是否我就能赢？',
     'deposit_deduction', '民法典.第七百一十条', True),
    ('相机寄存后划伤，店家和我谁要证明保管过错？店家拒绝提交保管记录。',
     'service_contract', '民法典.第五百七十七条', True),
    ('押金2000元，房东扣300元说墙面要修。请分析能不能要求退回扣款、要核对哪些证据，并写两句索要扣款明细和维修记录。',
     'deposit_deduction', '民法典.第七百一十条', False),
])
def test_burden_questions_receive_official_procedure_sources(tmp_path,message,topic,substantive,needs_control):
    from tests.test_pipeline import make_pipeline
    from app.agent.models import CoverageResult
    pipeline, _ = make_pipeline(tmp_path)
    source = pipeline._build_grounding_packet(message=message,
        coverage=CoverageResult(mode='unverified_guidance',topic_id=topic,topic_label='争议',notice='待核对'),
        facts={},turns=[],actions=['核对相关事实。'],evidence=['保留原始材料。'],limitations=['适用仍须核对。'],
        statutes=pipeline._retrieve_statutes_by_refs([substantive]))
    refs={s.statute_id:s for s in source.verified_statutes}
    assert '民事诉讼法解释.第九十条' in refs
    assert '民事诉讼法解释.第九十一条' in refs
    assert ('民事诉讼证据规定.第九十五条' in refs) == needs_control
    assert refs['民事诉讼法解释.第九十条'].basis_scope == 'general'
    assert '但法律另有规定的除外' in refs['民事诉讼法解释.第九十条'].verified_text
    assert source.confirmed_facts == {}


@pytest.mark.parametrize('message', ['请写两句向学校索要事故记录，这次只问材料。', '服务没有按时完成，先核对约定。'])
def test_no_unrequested_procedure_sources_for_record_only_or_plain_requests(tmp_path,message):
    from tests.test_pipeline import make_pipeline
    from app.agent.models import CoverageResult
    from app.agent.grounding import PROCEDURE_BASIS_REFS
    pipeline, _ = make_pipeline(tmp_path)
    source = pipeline._build_grounding_packet(message=message,
        coverage=CoverageResult(mode='unverified_guidance',topic_id='service_contract',topic_label='服务纠纷',notice='待核对'),
        facts={},turns=[],actions=['核对原始记录。'],evidence=['保留原始材料。'],limitations=['适用仍须核对。'])
    assert not set(PROCEDURE_BASIS_REFS).intersection(s.statute_id for s in source.verified_statutes)


def test_procedure_source_overflow_does_not_raise_or_silently_claim_full_coverage(tmp_path):
    from tests.test_pipeline import make_pipeline
    from app.agent.models import CoverageResult
    from app.retrieval.database import connect_database, StatuteRecord
    from app.agent.grounding import MAX_GROUNDING_STATUTES
    pipeline, _ = make_pipeline(tmp_path)
    with connect_database(pipeline.settings.statute_database_path) as db:
        statutes = [StatuteRecord(**dict(row)) for row in db.execute('SELECT * FROM statutes ORDER BY id LIMIT 20')]
    source = pipeline._build_grounding_packet(message='谁要举证？请分析各方责任。',
        coverage=CoverageResult(mode='unverified_guidance',topic_id='service_contract',topic_label='服务纠纷',notice='待核对'),
        facts={},turns=[],actions=['核对原始记录。'],evidence=['保留原始材料。'],limitations=['适用仍须核对。'],statutes=statutes)
    assert len(source.verified_statutes) == MAX_GROUNDING_STATUTES
    assert any('未能纳入全部举证程序依据' in text for text in source.limitations)


def test_burden_source_survives_public_response_and_saved_session(tmp_path):
    from tests.test_pipeline import make_pipeline, run
    from app.agent.models import ExtractionResult
    from app.providers.fake import FakeProvider
    class SelectProcedure(FakeProvider):
        async def compose_grounded_answer(self, source, **kwargs):
            self.composition_packet_calls.append(source)
            draft = build_local_answer(source)
            return GroundedAnswerComposition(**(draft.model_dump() | {
                'direct_reply':'对服务纠纷中的事实主张，主张一方原则上应提供证据；法律另有规定的除外，不能据此认定所有责任均由对方承担。',
                'used_statute_ids':['民事诉讼法解释.第九十条']}),provider=self.name,model=self.model)
    provider = SelectProcedure(responses=[ExtractionResult(candidate_topic_id='service_contract',
        topic_label='服务纠纷',facts={},confidence=.9,provider='fake',model=FakeProvider.model)])
    pipeline, store = make_pipeline(tmp_path,provider=provider)
    result = run(pipeline.consult(message='相机寄存后出现划伤，店家和我谁要举证？'))
    citations = result.public_payload()['citations']
    citation = next(s for s in citations if s['ref']=='民事诉讼法解释.第九十条')
    assert citation['basis_scope']=='general'
    assert '但法律另有规定的除外' in citation['content']
    assert '民事诉讼' in citation['applicability_notice']
    assert store.list_turns(result.session_id)[-1].response['citations'] == citations


def test_training_letter_can_call_penalty_deduction_fee_without_losing_dispute():
    source = packet(current_message='培训授课质量不符，被扣70%违约金，请写两句向机构说明扣费异议。',
        topic_id='training_refund',confirmed_facts={'penalty_disputed':True},
        letter_draft='我对违约金扣费提出异议，请说明依据。')
    local = build_local_answer(source)
    letter = '我对授课质量和扣费提出异议。请说明扣费依据、计算方式及损失材料。'
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'letter_body':letter}),provider='fake',model='test')
    assert merge_grounded_answer(source,local,candidate).letter_body==letter


def test_composition_cannot_drop_use_conditions_by_selecting_only_one():
    source = packet(limitations=['须核对订约日期，日期未知不能直接适用新规则。','本答复尚未专业复核。'])
    local = build_local_answer(source)
    candidate = GroundedAnswerComposition(**(local.model_dump() | {'limitations':[source.limitations[1]]}),provider='fake',model='fixture')
    assert merge_grounded_answer(source,local,candidate).limitations == source.limitations


@pytest.mark.parametrize('text,blocked', [
    ('赔偿额有约定的按约定；没有约定或约定不明的，需按适用规则确定。', False),
    ('赔偿额有约定按约定；没有约定或约定不明的，需按适用规则确定。', False),
    ('赔偿额有约定从约定，没有约定或约定不明的按市场价格计算。', False),
    ('未明确约定的可先协商补充。', False),
    ('赔偿额有约定按约定，没有约定先协议补充。', False),
    ('不能据此认定已约定或未约定。', False),
    ('不能据此认定已约定或未约定。但双方没有约定赔偿金额。', True),
    ('没有约定的赔偿金额就是100元。', True),
    ('没有约定或约定不明的按适用规则确定。但双方没有约定价格。', True),
    ('合同没有约定赔偿金额。', True),
    ('没有约定的，可以核对交易习惯。但我们没有约定赔偿金额。', True),
])
def test_absent_agreement_rule_condition_is_not_a_case_finding(text, blocked):
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='服务损坏物品，赔偿怎么核对？',case_summary='损坏有争议。',coverage_mode='unverified_guidance')
    assert _unverified_prose_overreach(text,source) is blocked


@pytest.mark.parametrize('topic,message', [
    ('unknown', '搬家公司磕坏书桌，我没买保险，对方只赔100元。'),
    ('logistics_travel_food', '物流运输过程中箱子损坏了，赔偿怎么算？'),
])
def test_cargo_damage_retrieves_specific_rules_without_assuming_insurance(topic, message):
    refs = general_basis_refs(topic, message)
    assert {'民法典.第八百三十二条', '民法典.第八百三十三条', '民法典.第四百九十七条'} <= set(refs)
    assert '民法典.第五百一十条' in refs
    assert '食品安全法.第一百四十八条' not in refs
    assert '民法典.第八百三十二条' not in general_basis_refs('service_contract', '维修店修坏书桌，要求核对费用。')


@pytest.mark.parametrize('text', [
    '搬家公司应按约定妥善完成搬运。',
    '保洁公司应按约定提供服务。',
    '维修方应当按照约定履行维修义务。',
    '服务方负有按约定全面履行及根据合同性质履行通知、协助等义务。',
])
def test_general_performance_duty_does_not_assert_specific_contract_terms(text):
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='服务有争议，需要核对。', case_summary='服务有争议。',
                    coverage_mode='unverified_guidance', confirmed_facts={})
    assert not _unverified_prose_overreach(text, source)
    assert _unverified_prose_overreach(text + '按双方约定赔偿900元。', source)
    assert _unverified_prose_overreach('店家应按约定免费维修。', source)
    assert _unverified_prose_overreach('店家应按约定在明天完成维修。', source)


@pytest.mark.parametrize('message', [
    '旅游团换了酒店，我能要求什么、找谁、准备哪些材料？',
    '家政服务临时取消，准备哪些证据？费用能要回来吗？',
    '健身私教改了课程，哪些材料有用？再拟一段消息。',
])
def test_material_request_does_not_discard_other_answers(message):
    source = packet(current_message=message, case_summary=message,
                    topic_id='service_contract', coverage_mode='unverified_guidance',
                    current_goal=None, confirmed_facts={}, turn_intent='question',
                    direct_answer_draft='相关材料可用于核对服务约定及履行情况，再向服务提供方提出处理请求。')
    result = build_local_answer(source)
    assert '服务约定及履行情况' in result.direct_reply
    assert '你问的是需要准备哪些材料' not in result.direct_reply


def test_required_proof_of_breach_does_not_assert_agreed_terms():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='猫寄养后生病，能认定店家责任吗？', confirmed_facts={}, coverage_mode='unverified_guidance',
        case_summary='猫寄养后生病，原因待核对。')
    assert not _unverified_prose_overreach('认定店家违约，需要证明其未按约定履行照料义务。', source)
    assert _unverified_prose_overreach('按双方约定赔偿900元。', source)


def test_inline_material_list_numbers_do_not_become_case_amounts():
    from app.agent.grounding import _sentence_allowed
    from decimal import Decimal
    allowed = {Decimal('480')}
    text = '关于还应保留什么：1.付款凭证，核对已付480元；2.完整沟通记录；3.现状照片；4.如有目击者，记下联系方式。'
    assert _sentence_allowed(text, allowed)
    assert not _sentence_allowed(text.replace('4.如有目击者', '4.支付900元'), allowed)
    assert not _sentence_allowed('材料：1.5元；2.5元。', allowed)
    assert not _sentence_allowed('费用：1.元；2.元。', allowed)


def test_resolved_optional_question_can_be_omitted_but_not_replaced():
    source = packet(current_message='先告诉我怎么联系服务方。', topic_id='service_contract',
                    coverage_mode='unverified_guidance',
                    one_allowed_next_question='你目前希望如何处理？')
    local = build_local_answer(source)
    composition = GroundedAnswerComposition(**{
        **local.model_dump(), 'provider': 'qwen', 'model': 'test', 'next_question': None,
    })
    assert merge_grounded_answer(source, local, composition).next_question is None
    invented = composition.model_copy(update={'next_question': '你愿意放弃退款吗？'})
    assert merge_grounded_answer(source, local, invented).next_question == local.next_question
    formal = source.model_copy(update={'coverage_mode': 'formal'})
    assert merge_grounded_answer(formal, local, composition).next_question == local.next_question
from pydantic import ValidationError


@pytest.mark.parametrize('text,blocked', [
    ('在责任尚未核实前，不替你认可任何赔偿方案或放弃权利。', False),
    ('不能代你同意支付费用。', False),
    ('不替你认可赔偿，但你同意支付费用。', True),
    ('你认可赔偿方案并放弃权利。', True),
    ('我代你认可赔偿方案。', True),
    ('本次提出退费及扣费异议不表示我承认违约责任或接受该扣费。', False),
    ('本次沟通不表示我同意支付费用。', False),
    ('本次沟通不表示我同意支付费用，但我同意支付赔偿。', True),
])
def test_refusing_to_assent_for_user_is_not_user_assent(text, blocked):
    from app.agent.grounding import _unverified_prose_overreach
    original = packet(current_message='我想核对旅行服务的安排。', case_summary='服务安排有争议。')
    assert _unverified_prose_overreach(text, original) is blocked


@pytest.mark.parametrize('message,wanted,only_draft', [
    ('先找谁、拿什么材料、怎么说？', True, False),
    ('宽带销户费有争议，我该怎么跟客服说？', True, True),
    ('希望对方说明寄养经过，应该怎么回复？', True, True),
    ('这个法条是怎么说的？', False, False),
    ('店员问我怎么说，我还没回复。', False, False),
])
def test_colloquial_communication_request_keeps_other_questions(message,wanted,only_draft):
    from app.agent.grounding import requests_communication_draft, _requests_communication_text
    assert requests_communication_draft(message) is wanted
    assert _requests_communication_text(message, '') is only_draft


@pytest.mark.parametrize('text', ['请保留更换下来的零件现状。', '请返还已经拆下的配件。'])
def test_past_processing_participles_need_original_support(text):
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='送去检测，没确认维修。', case_summary='用户送去检测。')
    assert _unverified_prose_overreach(text, source)
    assert not _unverified_prose_overreach('如已更换零件，请保留更换下来的零件现状。', source)
    assert not _unverified_prose_overreach('请说明是否已经拆下配件。', source)
    assert not _unverified_prose_overreach(text, source.model_copy(update={'current_message':'店家更换了零件，并拆下了配件。'}))


def test_denied_repair_does_not_invent_a_separate_payment_decision():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='我没确认修灯，店家报价460元。', case_summary='送修换刹车。')
    assert _unverified_prose_overreach('我没有同意支付460元。', source)
    assert not _unverified_prose_overreach('是否支付费用，核对后再决定。', source)
    assert not _unverified_prose_overreach('我没有同意支付460元。', source.model_copy(
        update={'current_message':'我没有同意支付460元。'}))


def test_requested_service_does_not_prove_processing_has_started():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='送店里换刹车，店家报价460元。', case_summary='送去处理。')
    assert _unverified_prose_overreach('店家在更换刹车过程中提出收费。', source)
    assert not _unverified_prose_overreach('如已开始更换刹车，请说明作业情况。', source)
    assert not _unverified_prose_overreach('店家在更换刹车过程中提出收费。', source.model_copy(
        update={'current_message':'店家已经开始更换刹车，过程中又提出收费。'}))


def test_general_performance_obligation_is_not_a_claim_of_prior_agreement():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='原带刚找到了，不用找了。现在老板说删差评才给U盘。',
                    case_summary='此前原带找不到，现在已找到。',
                    coverage_mode='unverified_guidance', topic_id='service_contract')
    assert not _unverified_prose_overreach('经营者应当按照约定全面履行义务。若双方未约定删评为交付条件，应核对其要求的依据。', source)
    assert _unverified_prose_overreach('根据我们之前约定，店家要交付U盘。', source)


@pytest.mark.parametrize('text,blocked', [
    ('如果宣传内容构成合同的一部分，旅行社未按约定提供服务，可能涉及履行不符合约定。', False),
    ('如果双方作出约定，商家未按约定提供商品，需核对责任。', False),
    ('如果有约定可以核对。但商家未按约定退款。', True),
    ('商家未按约定退款。', True),
])
def test_agreement_condition_spans_comma_but_not_a_new_statement(text,blocked):
    from app.agent.grounding import _unverified_prose_overreach
    original=packet(current_message='服务内容有争议。',case_summary='服务内容有争议。',coverage_mode='unverified_guidance')
    assert _unverified_prose_overreach(text,original) is blocked


def test_receivable_is_never_rewritten_as_the_users_debt():
    source = packet(current_message='程序异议', case_summary='对方欠我8000元货款，想走小额诉讼。',
                    coverage_mode='formal', topic_id='small_claim_procedure',
                    direct_answer_draft='本案金额和适用程序需要核对。')
    local = build_local_answer(source)
    composition = GroundedAnswerComposition(**{**local.model_dump(),
        'direct_reply': '你欠款8000元，是否属于小额诉讼标的额范围，需向法院核对。',
        'provider': 'qwen', 'model': 'test'})
    merged = merge_grounded_answer(source, local, composition)
    assert '你欠款' not in merged.direct_reply
    assert '8000元' in merged.direct_reply and '小额诉讼' in merged.direct_reply
    owing = source.model_copy(update={'case_summary': '我欠对方8000元。'})
    assert merge_grounded_answer(owing, local, composition).direct_reply == composition.direct_reply
    source = source.model_copy(update={'letter_draft': '请核对你欠我的8000元货款。',
                                      'letter_recipient': '欠款方'})
    composition = composition.model_copy(update={'letter_body': '我欠你8000元，请核对付款安排。'})
    assert merge_grounded_answer(source, build_local_answer(source), composition).letter_body is None


def test_missing_item_is_not_confirmed_lost_and_recovery_is_current():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='原带找不到了。', case_summary='原带找不到了。',
                    coverage_mode='unverified_guidance', topic_id='service_contract')
    assert _unverified_prose_overreach('原带已经丢失，应处理原带丢失问题。', source)
    assert not _unverified_prose_overreach('原带尚未找到，请核对查找进展。', source)
    assert not _unverified_prose_overreach('如果确认原带丢失，再核对损失。', source)
    assert _unverified_prose_overreach('请说明原带丢失经过。', source)
    assert not _unverified_prose_overreach('请核对是否存在遗失零件，并提供更换或遗失零件清单。', source)
    assert not _unverified_prose_overreach('找不到并不等同于确认丢失。', source)
    recovered = source.model_copy(update={'current_message': '原带刚找到了，不用找了。',
                                         'case_summary': '原带此前找不到。原带刚找到了。'})
    assert _unverified_prose_overreach('请继续查找原带。', recovered)
    assert not _unverified_prose_overreach('原带已找到，之前找不到的问题已有变化。', recovered)
    assert not _unverified_prose_overreach('原带曾经找不到，现在已找到。', recovered)


def test_checkout_photos_do_not_establish_the_condition_of_the_home():
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='我有退房照片，想核对300元扣款。', case_summary='用户保留退房照片。')
    claim = '房屋状态符合正常使用后的情形。'
    assert _unverified_prose_overreach(claim, source)
    assert not _unverified_prose_overreach('请核对房屋状态是否符合正常使用后的情形。', source)
    assert not _unverified_prose_overreach(claim, source.model_copy(update={'current_message': '退房时房屋完好。'}))

from app.agent.grounding import (
    GroundedAnswerComposition,
    GroundingPacket,
    GroundingStatute,
    build_local_answer,
    general_basis_refs,
    merge_grounded_answer,
    should_compose_grounded_answer,
)
from app.retrieval.database import StatuteRecord


def general_statute(ref: str = "民法典.第五百七十七条") -> GroundingStatute:
    return GroundingStatute(
        statute_id=ref,
        law_name="中华人民共和国民法典",
        article_no="第五百七十七条",
        verified_text=(
            "第五百七十七条　当事人一方不履行合同义务或者履行合同"
            "义务不符合约定的，应当承担继续履行、采取补救措施或者"
            "赔偿损失等违约责任。"
        ),
        official_url=(
            "https://flk.npc.gov.cn/detail?id="
            "ff808081729d1efe01729d50b5c500bf"
        ),
        basis_scope="general",
        applicability_notice=(
            "这是该类纠纷的一般规则，是否适用于本案仍需结合交易"
            "关系、具体约定和证据核对。"
        ),
    )


def packet(**updates: object) -> GroundingPacket:
    values: dict[str, object] = {
        "current_message": "我希望商家重新发货",
        "turn_intent": "stated_goal",
        "case_summary": "用户反映商家发错货，当前希望补发正确商品。",
        "confirmed_facts": {},
        "current_goal": "要求商家重新发货",
        "completed_actions": [],
        "coverage_mode": "formal",
        "topic_id": "return_refused",
        "topic_label": "退货换货被拒",
        "formal_findings": [],
        "allowed_actions": [
            "通过平台聊天向商家发送补发要求，写明订单号、错发商品、"
            "应补发商品和答复期限，并保存发送及已读记录。",
            "商家逾期不回复时，通过订单售后或平台客服提交投诉。",
        ],
        "evidence_targets": [
            "保存订单详情、实际收到商品、快递面单和外包装的照片。",
        ],
        "verified_statutes": [general_statute()],
        "limitations": [
            "当前只确认一般合同履行规则，具体责任仍需结合订单和沟通记录核对。",
        ],
        "previously_answered": [],
        "one_allowed_next_question": None,
        "direct_answer_draft": (
            "可以把补发正确商品作为当前诉求，并通过平台聊天明确提出。"
        ),
    }
    values.update(updates)
    return GroundingPacket.model_validate(values)


def test_training_composition_cannot_omit_the_penalty_dispute() -> None:
    source = packet(
        current_message="培训授课质量不符，退费被扣高额违约金。",
        case_summary="培训授课质量不符，退费被扣高额违约金。",
        current_goal=None, direct_answer_draft=None,
        topic_id="training_refund", topic_label="培训服务退费",
        confirmed_facts={"issue_type": "service_quality", "penalty_disputed": True},
        formal_findings=[
            "应核对课程质量和违约金依据；若学员需承担违约责任且约定违约金过分高于损失，可请求人民法院或仲裁机构适当减少。",
        ],
        letter_recipient="培训机构", letter_objective="提出扣费异议并要求依据",
        letter_draft="我对课程质量及违约金扣费提出异议，请提供合同依据和损失材料。",
    )
    local = build_local_answer(source)
    assert "违约金" in local.direct_reply and "质量" in local.direct_reply
    composition = GroundedAnswerComposition(**{
        **local.model_dump(), "provider": "qwen", "model": "test",
        "direct_reply": "关于培训退费，请核对合同与授课质量，并联系机构协商。",
        "letter_body": "请核对授课质量，并说明退费安排。",
    })
    merged = merge_grounded_answer(source, local, composition)
    assert "违约金" in merged.direct_reply and "损失" in merged.direct_reply
    assert merged.letter_body is None
    retained = composition.model_copy(update={
        "direct_reply": local.direct_reply,
        "letter_body": source.letter_draft,
    })
    assert merge_grounded_answer(source, local, retained).letter_body == source.letter_draft
    concession = retained.model_copy(update={
        "letter_body": "我承认违约，同意扣除违约金，仍对扣费提出异议，请提供依据和损失材料。",
    })
    assert merge_grounded_answer(source, local, concession).letter_body is None
    # Captured live output mentioned loss and the penalty, but omitted the
    # conditional right to judicial/arbitral reduction.
    captured = retained.model_copy(update={
        "direct_reply": "授课质量是否与约定相符，需结合课程说明逐项对照；违约金的合同依据、计算方式和对应损失也需由机构说明。申请退费不等于你承认违约，最终退款金额目前不能仅凭扣费比例确定。",
    })
    preserved = merge_grounded_answer(source, local, captured)
    assert preserved.direct_reply.startswith(captured.direct_reply)
    assert "减少" in preserved.direct_reply and "法院" in preserved.direct_reply
    assert "若" in preserved.direct_reply and "损失" in preserved.direct_reply
    off_topic_adjustment = captured.model_copy(update={
        "direct_reply": captured.direct_reply + "课程调整安排请继续核对。",
    })
    assert "适当减少" in merge_grounded_answer(source, local, off_topic_adjustment).direct_reply
    short = source.model_copy(update={
        "current_message": "帮我写两句话发给机构。",
        "turn_intent": "stated_goal",
    })
    assert build_local_answer(short).direct_reply == short.letter_draft
    evidence_question = source.model_copy(update={
        "current_message": "需要准备哪些材料？", "turn_intent": "question",
    })
    assert "需要准备哪些材料" in build_local_answer(evidence_question).direct_reply


@pytest.mark.parametrize(("message", "intent", "reply"), [
    ("合同照片有了。", "new_fact", "合同照片请保留完整原件，按页整理。"),
    ("材料怎么发？", "question", "材料可通过原先联系机构的渠道提交，保留发送记录。"),
    ("违约金材料怎么发？", "question", "违约金材料请保留完整原件，通过原先联系机构的渠道提交。"),
    ("需要准备哪些材料？", "question", "需要准备合同、宣传页面、课时记录及退费沟通原件。"),
    ("帮我写两句话发给机构。", "stated_goal", "我对违约金扣费提出异议。请提供合同依据。"),
])
def test_training_merge_preserves_the_current_followup(
    message: str, intent: str, reply: str,
) -> None:
    source = packet(
        current_message=message, turn_intent=intent,
        case_summary="培训授课质量不符，退费被扣高额违约金。" + message,
        topic_id="training_refund", topic_label="培训退费",
        confirmed_facts={"issue_type": "service_quality", "penalty_disputed": True},
        formal_findings=[
            "若学员需承担违约责任且约定违约金过分高于损失，可请求人民法院或仲裁机构适当减少。",
        ],
        direct_answer_draft=reply,
        letter_recipient="培训机构",
        letter_draft="我对课程质量及违约金扣费提出异议，请提供合同依据和损失材料。",
    )
    local = build_local_answer(source)
    composition = GroundedAnswerComposition(**{
        **local.model_dump(), "direct_reply": reply, "letter_body": None,
        "provider": "qwen", "model": "test",
    })
    assert merge_grounded_answer(source, local, composition).direct_reply == reply


def test_training_merge_allows_a_material_submission_message() -> None:
    source = packet(
        current_message="帮我写两句话发给机构，说明我把合同照片发过去。",
        case_summary="培训授课质量不符，退费被扣高额违约金。",
        topic_id="training_refund",
        confirmed_facts={"issue_type": "service_quality", "penalty_disputed": True},
        letter_recipient="培训机构",
        letter_draft="请查收合同照片，并确认是否收齐。",
    )
    local = build_local_answer(source)
    composition = GroundedAnswerComposition(**{
        **local.model_dump(), "letter_body": source.letter_draft,
        "provider": "qwen", "model": "test",
    })
    merged = merge_grounded_answer(source, local, composition)
    assert merged.direct_reply == source.letter_draft
    assert merged.letter_body == source.letter_draft


def test_training_letter_requesting_the_contract_clause_preserves_basis_request():
    source = packet(current_message='培训退费被扣70%违约金。',topic_id='training_refund',
        confirmed_facts={'penalty_disputed':True},
        letter_draft='我对违约金有异议，请提供依据。')
    local = build_local_answer(source)
    letter = '我对退费扣70%违约金提出异议，请提供包含扣费标准的合同文本及相关退费规则条款、计算方式及损失证明。'
    candidate = GroundedAnswerComposition(**{**local.model_dump(),'letter_body':letter},provider='fake',model='fixture')
    assert merge_grounded_answer(source,local,candidate).letter_body == letter


def test_training_legal_question_with_photos_still_requires_conditional_adjustment() -> None:
    source = packet(
        current_message="合同照片写了违约金，扣费是否合法？", turn_intent="question",
        case_summary="培训授课质量不符，退费被扣高额违约金。",
        topic_id="training_refund",
        confirmed_facts={"issue_type": "service_quality", "penalty_disputed": True},
        formal_findings=[
            "若学员需承担违约责任且约定违约金过分高于损失，可请求人民法院或仲裁机构适当减少。",
        ],
    )
    local = build_local_answer(source)
    composition = GroundedAnswerComposition(**{
        **local.model_dump(),
        "direct_reply": "应核对授课质量、违约金条款及机构说明的损失，不能仅凭合同照片确定扣费是否合法。",
        "provider": "qwen", "model": "test",
    })
    merged = merge_grounded_answer(source, local, composition)
    assert "若" in merged.direct_reply
    assert "法院" in merged.direct_reply and "适当减少" in merged.direct_reply


@pytest.mark.parametrize("message", ["合同照片有了。", "材料怎么发？"])
def test_training_local_fallback_keeps_the_current_followup(message: str) -> None:
    source = packet(
        current_message=message,
        turn_intent="question" if "怎么" in message else "new_fact",
        case_summary="培训授课质量不符，退费被扣高额违约金。",
        topic_id="training_refund", topic_label="培训退费",
        confirmed_facts={"issue_type": "service_quality", "penalty_disputed": True},
        formal_findings=[
            "若学员需承担违约责任且约定违约金过分高于损失，可请求人民法院或仲裁机构适当减少。",
        ], direct_answer_draft=None,
    )
    local = build_local_answer(source)
    assert "法院" not in local.direct_reply and "违约金" not in local.direct_reply


def test_grounding_packet_is_frozen_and_bounded() -> None:
    value = packet()

    with pytest.raises(ValidationError):
        value.current_goal = "改成退款"  # type: ignore[misc]


def test_general_basis_mapping_is_explicit_and_does_not_guess() -> None:
    assert general_basis_refs("service_contract", "会员服务没履行") == (
        "民法典.第五百零九条",
        "民法典.第五百七十七条",
        "消费者权益保护法.第三十九条",
    )
    assert general_basis_refs("logistics_travel_food", "外卖有异物") == (
        "食品安全法.第一百四十八条",
        "消费者权益保护法.第三十九条",
        "民法典.第五百七十七条",
    )
    assert general_basis_refs("logistics_travel_food", "快递包裹丢失") == (
        "消费者权益保护法.第三十九条",
        "民法典.第五百七十七条",
    )
    assert general_basis_refs("general_rental", "房东一直不维修") == (
        "民法典.第五百零九条",
        "民法典.第七百一十三条",
    )
    assert general_basis_refs("general_rental", "房东突然涨租") == (
        "民法典.第五百零九条",
    )
    assert general_basis_refs("privacy_reputation", "有人造谣") == (
        "民法典.第一千零二十四条",
    )
    assert general_basis_refs("unknown", "随便一件事") == ()


@pytest.mark.parametrize(
    ("topic_id", "message", "expected"),
    [
        (
            "education_minor_safety",
            "孩子被同学校园欺凌，学校没有处理",
            (
                "民法典.第一千一百九十九条",
                "民法典.第一千二百条",
                "民法典.第一千二百零一条",
            ),
        ),
        (
            "medical_service_dispute",
            "医院拒绝提供与纠纷有关的病历",
            (
                "民法典.第一千二百二十五条",
                "民法典.第一千二百二十二条",
            ),
        ),
        (
            "medical_service_dispute",
            "手术前没有告知医疗风险，后来造成损害",
            (
                "民法典.第一千二百一十八条",
                "民法典.第一千二百一十九条",
            ),
        ),
        (
            "traffic_accident",
            "交通事故中有人受伤并住院",
            (
                "民法典.第一千二百零八条",
                "民法典.第一千一百七十九条",
            ),
        ),
        (
            "personal_injury",
            "我在商场摔伤并支付了医疗费",
            (
                "民法典.第一千一百九十八条",
                "民法典.第一千一百七十九条",
            ),
        ),
        (
            "personal_injury",
            "我被邻居饲养的狗咬伤",
            (
                "民法典.第一千二百四十五条",
                "民法典.第一千一百七十九条",
            ),
        ),
        (
            "workplace_harassment",
            "领导利用从属关系对我实施性骚扰",
            (
                "民法典.第一千零一十条",
                "劳动争议调解仲裁法.第二条",
                "劳动争议调解仲裁法.第六条",
            ),
        ),
        (
            "debt_collection",
            "朋友借钱不还，我有借条",
            (
                "民法典.第六百六十七条",
                "民法典.第六百七十五条",
            ),
        ),
        (
            "debt_collection",
            "民间借贷约定了很高的利息",
            (
                "民法典.第六百六十七条",
                "民法典.第六百七十五条",
                "民法典.第六百八十条",
            ),
        ),
        (
            "debt_collection",
            "催收人员爆通讯录并持续骚扰联系人",
            (
                "民法典.第九百九十五条",
                "民法典.第一千零三十二条",
            ),
        ),
        (
            "property_neighbor",
            "楼上漏水，物业一直不处理",
            (
                "民法典.第九百四十二条",
                "民法典.第二百八十八条",
            ),
        ),
        (
            "privacy_reputation",
            "对方公开我的个人信息并造谣",
            (
                "民法典.第一千零二十四条",
                "民法典.第一千零三十四条",
                "民法典.第一千零三十五条",
            ),
        ),
        (
            "family_support_property",
            "对方不付抚养费，也不让我探望孩子",
            (
                "民法典.第一千零六十七条",
                "民法典.第一千零八十六条",
            ),
        ),
        (
            "game_account_dispute",
            "游戏平台把我的账号封禁了",
            (
                "民法典.第五百零九条",
                "消费者权益保护法.第三十九条",
            ),
        ),
        (
            "payment_fraud",
            "有人冒充客服骗我转账",
            (
                "民法典.第一千一百六十五条",
                "消费者权益保护法.第四十四条",
                "消费者权益保护法.第五十五条",
            ),
        ),
    ],
)
def test_general_basis_mapping_selects_only_relevant_verified_law(
    topic_id: str,
    message: str,
    expected: tuple[str, ...],
) -> None:
    assert general_basis_refs(topic_id, message) == expected


def test_local_answer_confirms_replacement_goal_with_concrete_action() -> None:
    draft = build_local_answer(packet())

    assert "补发" in draft.direct_reply
    assert "不必先改成退款" in draft.direct_reply
    assert "如果还没正式提出" in draft.direct_reply
    assert any("订单号" in action and "答复期限" in action for action in draft.actions)
    assert draft.next_question is None
    assert draft.used_statute_ids == ["民法典.第五百七十七条"]


def test_local_privacy_answer_directly_confirms_delete_request() -> None:
    value = packet(
        current_message="对方还在公开个人信息，我先要求删除可以吗？",
        turn_intent="question",
        case_summary="对方持续公开用户个人信息。",
        current_goal="要求删除公开的个人信息并停止传播",
        coverage_mode="unverified_guidance",
        topic_id="privacy_reputation",
        topic_label="隐私、个人信息、名誉和网络骚扰",
        direct_answer_draft=None,
    )

    draft = build_local_answer(value)

    assert "可以先要求删除" in draft.direct_reply
    assert "先完整保存" in draft.direct_reply
    assert "向平台举报" in draft.direct_reply


def test_local_school_answer_escalates_persistent_nonresponse() -> None:
    value = packet(
        current_message="是同学欺凌，学校一直不处理，我接下来怎么办？",
        turn_intent="question",
        case_summary="孩子在学校被同学欺凌，学校未处理。",
        current_goal="要求学校保护孩子并处理欺凌事件",
        coverage_mode="unverified_guidance",
        topic_id="education_minor_safety",
        topic_label="教育、未成年人和校园安全",
        direct_answer_draft=None,
    )

    draft = build_local_answer(value)

    assert "不要只停留在口头催促" in draft.direct_reply
    assert "采取保护措施" in draft.direct_reply
    assert "教育主管部门" in draft.direct_reply


def test_food_amount_answer_explains_rule_without_automatic_promise() -> None:
    value = packet(
        current_message="30元外卖里有虫子，我已经拍照但吃掉一部分，可以要求多少",
        turn_intent="question",
        case_summary="用户反映30元外卖中有虫子，已拍照并吃掉一部分。",
        current_goal="确定可以提出的金额诉求",
        coverage_mode="unverified_guidance",
        topic_id="logistics_travel_food",
        topic_label="物流、旅游与食品消费",
        allowed_actions=[
            "保存订单、付款记录和照片，并通过平台工单向商家提出书面诉求。",
        ],
        evidence_targets=[
            "保留原始照片、订单、付款记录、包装和与商家的完整沟通记录。",
        ],
        verified_statutes=[],
        one_allowed_next_question="目前是否仍保留包装或剩余食品？",
        direct_answer_draft=None,
    )

    draft = build_local_answer(value)

    assert "吃掉一部分" in draft.direct_reply
    assert "不等于" in draft.direct_reply
    assert "实际损失" in draft.direct_reply
    assert "价款十倍" in draft.direct_reply
    assert "损失三倍" in draft.direct_reply
    assert "一千元" in draft.direct_reply
    assert "自动成立" in draft.direct_reply
    assert "30元" not in draft.direct_reply
    assert draft.used_statute_ids == []


def test_non_food_logistics_amount_does_not_receive_food_compensation() -> None:
    value = packet(
        current_message="快递包裹丢失了，可以要求多少赔偿",
        turn_intent="question",
        case_summary="用户反映快递包裹丢失，询问赔偿金额。",
        current_goal="确定快递丢失的赔偿诉求",
        coverage_mode="unverified_guidance",
        topic_id="logistics_travel_food",
        topic_label="物流、旅游与食品消费",
        verified_statutes=[],
        direct_answer_draft="先按包裹价值和能够证明的实际损失提出书面诉求。",
    )

    draft = build_local_answer(value)

    assert "包裹价值" in draft.direct_reply
    assert "价款十倍" not in draft.direct_reply
    assert "损失三倍" not in draft.direct_reply
    assert "一千元" not in draft.direct_reply


def test_local_answer_replaces_unanchored_draft_for_deposit_damage() -> None:
    value = packet(
        current_message="房东说墙面有划痕，要扣全部押金，我该怎么回应？",
        turn_intent="question",
        case_summary="房东以墙面划痕为由要求扣除全部押金。",
        current_goal="反对无依据地扣除全部押金",
        topic_id="deposit_deduction",
        topic_label="租房押金扣减",
        direct_answer_draft=(
            "目前信息不足，不能直接判断结论，需要进一步核对情况。"
        ),
    )

    draft = build_local_answer(value)

    assert "墙面划痕" in draft.direct_reply
    assert "不等于可以直接扣除全部押金" in draft.direct_reply
    assert "实际费用和对应凭证" in draft.direct_reply
    assert "入住与退租时的照片" in draft.direct_reply
    assert "目前信息不足" not in draft.direct_reply


@pytest.mark.parametrize("message", ["房东说正常损耗，扣了500元怎么办？", "房东扣了全部押金怎么办？"])
def test_deposit_fallback_does_not_invent_wall_scratches(message):
    value = packet(
        current_message=message, turn_intent="question", case_summary=message,
        current_goal=None, topic_id="deposit_deduction", topic_label="租房押金扣减",
        direct_answer_draft="现有信息不足，暂时无法判断。",
    )
    reply = build_local_answer(value).direct_reply
    assert "墙面" not in reply and "划痕" not in reply
    if "500" in message:
        assert "全部押金" not in reply


def test_current_receipt_question_is_not_replaced_by_generic_damage_advice():
    direct = "不一定，维修发票本身不能证明损坏由你造成，还需核对维修项目和实际损失。"
    value = packet(
        current_message="如果房东有维修发票，我就一定要承担吗？", turn_intent="question",
        case_summary="押金2000元，争议扣款500元，房东称是正常损耗。", current_goal=None,
        topic_id="deposit_deduction", topic_label="租房押金扣减", direct_answer_draft=direct,
    )
    assert build_local_answer(value).direct_reply == direct


def test_food_safety_statute_uses_specific_applicability_notice() -> None:
    statute = StatuteRecord(
        id=1,
        law_name="中华人民共和国食品安全法",
        law_short="食品安全法",
        article_no="第一百四十八条",
        article_num=148,
        content="第一百四十八条　用于测试的已核验正文。",
        chapter="第九章　法律责任",
        effective_date="2025-12-01",
        source_url=(
            "https://flk.npc.gov.cn/detail?id="
            "7b5a76d0461745a08d3f964916b87ef3"
        ),
    )

    grounded = GroundingStatute.from_statute(
        statute,
        basis_scope="general",
    )

    assert "不符合食品安全标准" in grounded.applicability_notice
    assert "经营者明知" in grounded.applicability_notice
    assert "不等于自动适用" in grounded.applicability_notice
    assert "完整沟通记录" in grounded.applicability_notice


@pytest.mark.parametrize('ref,required', [
    ('住房租赁条例.第十条', ['城镇国有土地', '2025-09-15']),
    ('住房租赁条例.第三十五条', ['城镇国有土地', '2025-09-15']),
    ('民法典.第一千一百九十九条', ['无民事行为能力', '教育管理职责']),
    ('食品安全法.第一百四十八条', ['不符合食品安全标准', '经营者明知']),
])
def test_formal_source_keeps_specific_application_conditions(ref, required):
    from app.retrieval.database import connect_database, get_statute_by_ref
    from app.rendering.models import LegalCitation
    from pathlib import Path
    with connect_database(Path(__file__).resolve().parents[1] / 'data/statutes.db') as connection:
        statute = get_statute_by_ref(connection, ref)
    grounded = GroundingStatute.from_statute(statute, basis_scope='case_specific')
    public = LegalCitation.from_statute(statute)
    for phrase in required:
        assert phrase in grounded.applicability_notice
    assert public.applicability_notice == grounded.applicability_notice
    assert public.basis_scope == grounded.basis_scope
    assert public.content == statute.content
    if ref.startswith('住房租赁条例.'):
        assert public.basis_scope == 'general'


@pytest.mark.parametrize('ref,phrases', [
    ('民法典.第十九条', ['八周岁以上', '第二十一条', '不能辨认']),
    ('民法典.第二十条', ['不满八周岁', '无需再以能否辨认']),
    ('民法典.第二十一条', ['八周岁以上', '不能辨认', '不能只凭年龄']),
    ('民法典.第一千一百九十九条', ['学校证明', '教育管理职责', '其他责任要件', '不是全部举证责任']),
    ('民法典.第一千二百条', ['未尽教育管理职责', '不能套用', '过错推定', '第二十一条']),
])
def test_capacity_and_school_notices_keep_proof_object_and_exceptions(ref, phrases):
    from app.retrieval.database import connect_database, get_statute_by_ref
    from app.rendering.models import LegalCitation
    from pathlib import Path
    with connect_database(Path(__file__).resolve().parents[1] / 'data/statutes.db') as db:
        statute = get_statute_by_ref(db, ref)
    source = GroundingStatute.from_statute(statute, basis_scope='general')
    assert all(phrase in source.applicability_notice for phrase in phrases)
    citation = LegalCitation.from_statute(statute, basis_scope='general')
    assert citation.applicability_notice == source.applicability_notice
    assert source.verified_text == citation.content == statute.content


def test_valid_composition_can_only_select_locked_content() -> None:
    source = packet()
    draft = build_local_answer(source)
    composition = GroundedAnswerComposition(
        direct_reply="可以把补发正确商品作为当前诉求，并通过平台聊天留痕。",
        actions=source.allowed_actions,
        evidence=source.evidence_targets,
        legal_explanation=draft.legal_explanation,
        limitations=source.limitations,
        next_question=None,
        used_statute_ids=["民法典.第五百七十七条"],
        provider="fake",
        model="fake-deterministic-v1",
    )

    merged = merge_grounded_answer(source, draft, composition)

    assert merged.direct_reply == composition.direct_reply
    assert merged.actions == source.allowed_actions
    assert merged.used_statute_ids == ["民法典.第五百七十七条"]


@pytest.mark.parametrize(
    "updates",
    [
        {"used_statute_ids": ["消费者权益保护法.第五十五条"]},
        {"next_question": "你还想退款还是补发？"},
        {"actions": ["直接去法院起诉并保证胜诉。"]},
        {"direct_reply": "详见 https://example.com"},
        {"direct_reply": "依据第五十五条，你一定能获得三倍赔偿。"},
    ],
)
def test_composition_cannot_expand_grounding_packet(
    updates: dict[str, object],
) -> None:
    source = packet()
    draft = build_local_answer(source)
    values: dict[str, object] = {
        "direct_reply": draft.direct_reply,
        "actions": source.allowed_actions,
        "evidence": source.evidence_targets,
        "legal_explanation": draft.legal_explanation,
        "limitations": source.limitations,
        "next_question": source.one_allowed_next_question,
        "used_statute_ids": ["民法典.第五百七十七条"],
        "provider": "fake",
        "model": "fake-deterministic-v1",
    }
    values.update(updates)
    composition = GroundedAnswerComposition.model_validate(values)

    # 越界内容逐项丢弃并回退到本地草稿，而不是整篇作废。
    merged = merge_grounded_answer(source, draft, composition)
    visible = "\n".join([merged.direct_reply, *merged.actions])
    assert "消费者权益保护法.第五十五条" not in merged.used_statute_ids
    assert merged.next_question == draft.next_question
    assert "https://" not in visible
    assert "胜诉" not in visible and "三倍赔偿" not in visible


LETTER_DRAFT = (
    "您好，我想书面反映一项与“退货换货被拒”相关的情况。"
    "我的当前请求是：请补发正确商品。"
    "请确认收到，并以书面方式告知处理联系人和下一步安排。"
)
LETTER_RECIPIENT = "与事件直接相关、能够登记和处理问题的负责人"


def letter_packet(**updates: object) -> GroundingPacket:
    values: dict[str, object] = {
        "letter_recipient": LETTER_RECIPIENT,
        "letter_objective": "确认收到情况说明，并告知处理联系人和下一步安排",
        "letter_draft": LETTER_DRAFT,
    }
    values.update(updates)
    return packet(**values)


def letter_composition(
    source: GroundingPacket,
    letter_body: str | None,
) -> GroundedAnswerComposition:
    draft = build_local_answer(source)
    return GroundedAnswerComposition(
        direct_reply=draft.direct_reply,
        actions=source.allowed_actions,
        evidence=source.evidence_targets,
        legal_explanation=draft.legal_explanation,
        limitations=source.limitations,
        next_question=source.one_allowed_next_question,
        used_statute_ids=["民法典.第五百七十七条"],
        letter_body=letter_body,
        provider="fake",
        model="fake-deterministic-v1",
    )


def test_local_answer_carries_letter_draft_from_packet() -> None:
    assert build_local_answer(letter_packet()).letter_body == LETTER_DRAFT
    assert build_local_answer(packet()).letter_body is None


def test_unmodified_letter_template_passes_validation() -> None:
    """模板正文必须能通过校验。

    收件人字段是角色描述而非称呼，模板正文本身也不含那串字，
    早期版本据此比对会把未改动的模板一并拒掉。
    """
    source = letter_packet()
    draft = build_local_answer(source)

    merged = merge_grounded_answer(
        source,
        draft,
        letter_composition(source, LETTER_DRAFT),
    )

    assert merged.letter_body == LETTER_DRAFT


def test_letter_may_be_rewritten_for_the_specific_case() -> None:
    source = letter_packet()
    draft = build_local_answer(source)
    rewritten = (
        "您好，我是这笔订单的买家。收到的商品与下单商品不一致，"
        "希望尽快补发正确商品。请确认收到，并以书面方式告知"
        "处理联系人和下一步安排。"
    )

    merged = merge_grounded_answer(
        source,
        draft,
        letter_composition(source, rewritten),
    )

    assert merged.letter_body == rewritten


@pytest.mark.parametrize(
    "letter_body",
    [
        # 代对方许诺义务：对方并未作出承诺。
        "您好，关于这笔订单，您必须全额退款。请确认收到。",
        # 限期加威胁：把沟通信写成催告函。
        "您好，请于三日内退款，否则我将起诉。请确认收到。",
        # 替用户放弃权利。
        "您好，我放弃主张其他赔偿，只要补发。请确认收到。",
        # 混入依据包之外的第三方机构。
        "您好，我已向市场监管部门举报此事。请确认收到。",
    ],
)
def test_letter_rejects_overreaching_rewrites(letter_body: str) -> None:
    source = letter_packet()
    draft = build_local_answer(source)

    # 越界正文被丢弃（保留模板），其余成文照常使用。
    merged = merge_grounded_answer(
        source,
        draft,
        letter_composition(source, letter_body),
    )
    assert merged.letter_body is None


def test_letter_allows_deadline_request_and_law_name() -> None:
    source = letter_packet().model_copy(update={'current_message':'请写一段消息要求商家三日内补发正确商品。'})
    draft = build_local_answer(source)
    body = "您好，根据《民法典》相关规定，请于三日内补发正确商品。请确认收到。"

    merged = merge_grounded_answer(source, draft, letter_composition(source, body))
    assert merged.letter_body == body


def test_letter_requires_a_draft_in_the_packet() -> None:
    """依据包没给草稿时，模型不得凭空生成正文。"""
    source = packet()
    draft = build_local_answer(source)

    merged = merge_grounded_answer(source, draft, letter_composition(source, LETTER_DRAFT))
    assert merged.letter_body is None


def test_missing_letter_body_falls_back_to_no_letter() -> None:
    source = letter_packet()
    draft = build_local_answer(source)

    for empty in (None, "   "):
        merged = merge_grounded_answer(
            source,
            draft,
            letter_composition(source, empty),
        )
        assert merged.letter_body is None


def test_second_stage_is_used_for_contextual_or_legal_answer() -> None:
    source = packet()
    draft = build_local_answer(source)

    assert should_compose_grounded_answer(source, draft, is_followup=True)
    assert not should_compose_grounded_answer(
        source.model_copy(
            update={
                "coverage_mode": "emergency_guidance",
                "verified_statutes": [],
            }
        ),
        draft.model_copy(update={"used_statute_ids": []}),
        is_followup=False,
    )

def test_all_verified_packet_citations_fit_composition_without_dropping_refs():
    refs = [f'checked-ref-{index}' for index in range(20)]
    source = packet(verified_statutes=[general_statute(ref) for ref in refs])
    draft = build_local_answer(source)
    composed = GroundedAnswerComposition(
        **(draft.model_dump() | {'used_statute_ids': refs}),
        provider='fake', model='fake',
    )
    assert merge_grounded_answer(source, draft, composed).used_statute_ids == refs
    with pytest.raises(ValidationError):
        GroundedAnswerComposition(**(draft.model_dump() | {'used_statute_ids': refs + ['extra']}), provider='fake', model='fake')
    bad = composed.model_copy(update={'used_statute_ids': ['outside-packet']})
    assert merge_grounded_answer(source, draft, bad).used_statute_ids == []
@pytest.mark.parametrize('text', [
    '材料未记载某项，不等于双方从未约定。',
    '未展示原件不代表双方未约定相关内容。',
    '请勿继续维修，只提供检测结果。',
])
def test_record_limits_and_negative_repair_instruction_are_not_new_facts(text):
    from app.agent.grounding import _unverified_prose_overreach
    source = packet(current_message='我还没同意维修，也没有付款，只想先拿检测结果。', coverage_mode='unverified_guidance')
    assert not _unverified_prose_overreach(text, source)



@pytest.mark.parametrize("message,accepted", [
    ("请告知需准备几份起诉状和证据材料。", True),
    ("请告知需准备几份起诉状，否则我会起诉。", False),
    ("请告知起诉状的格式，我会向媒体曝光。", False),
])
def test_court_letter_distinguishes_pleading_from_escalation(message, accepted):
    from app.agent.grounding import _merged_letter
    source = packet(topic_id="small_claim_procedure", letter_recipient="人民法院立案部门",
                    letter_draft="请说明立案需要的材料。")
    draft = GroundedAnswerComposition(**(build_local_answer(source).model_dump() | {"letter_body": message}),
                                      provider="fake", model="test")
    if accepted:
        assert _merged_letter(source, draft) == message
    else:
        with pytest.raises(ValueError):
            _merged_letter(source, draft)


@pytest.mark.parametrize('letter', [
    '您好，我于[请补充购买日期]购买了商品。请处理退货。',
    '商品存在质量问题（具体问题请补充），现要求退货。',
    '商品存在质量问题（请具体说明问题，如外观破损、功能故障等），现要求退货。',
    '订单号：【待填写】。请处理退货。',
    '您好，我于（请填写购买日期）购买了商品。请处理退货。',
    '我的订单号是【订单号】，请处理退货。',
    '合同签订时间为XX年XX月XX日，请处理延期问题。',
])
def test_sendable_letter_rejects_unfilled_fields(letter):
    from app.agent.grounding import _merged_letter
    source = packet(letter_recipient='商家', letter_draft='请说明处理方式。')
    candidate = GroundedAnswerComposition(**(build_local_answer(source).model_dump() | {'letter_body': letter}),
                                          provider='fake', model='test')
    with pytest.raises(ValueError, match='占位'):
        _merged_letter(source, candidate)


def test_sendable_letter_can_request_order_number():
    from app.agent.grounding import _merged_letter
    source = packet(letter_recipient='商家', letter_draft='请说明处理方式。')
    message = '请核对退货申请（请告知订单号及购买日期），并书面回复处理方式。'
    candidate = GroundedAnswerComposition(**(build_local_answer(source).model_dump() | {'letter_body': message}),
                                          provider='fake', model='test')
    assert _merged_letter(source, candidate) == message
