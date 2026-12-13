from __future__ import annotations

import pytest


@pytest.mark.parametrize('text', ['不代表你同意收费或承诺付款。', '索取材料不代表我同意收费或承诺付款。'])
def test_shared_negation_covers_fee_consent_and_payment_promise(text):
    from app.agent.fact_assertions import unsupported_payment_commitment
    assert not unsupported_payment_commitment(text, '我没同意报价，不知道有没有扣款。')
    assert unsupported_payment_commitment('我同意收费并承诺付款。', '我没同意报价。')
    assert unsupported_payment_commitment('不代表你同意收费。我承诺支付680元费用。', '我没同意报价。')


@pytest.mark.parametrize('text', ['请书面说明扣70%违约金所依据的合同条款。', '核对已付金额、已履行课时和余额。'])
def test_requests_for_basis_and_payment_inventory_do_not_assert_facts(text):
    from app.agent.fact_assertions import unsupported_condition_claims, unsupported_payment_history
    original = '报名职业培训后授课质量严重不符，申请退费被扣70%违约金。'
    assert not unsupported_condition_claims(text, original)
    assert not unsupported_payment_history(text, original)
    assert unsupported_payment_history('我已经付了800元。', original)
    assert unsupported_condition_claims('合同约定扣70%违约金。', original)


@pytest.mark.parametrize('message,value', [
    ('请提供检测报告和旧件清单。', '用户尚未取得检测报告和旧件清单'),
    ('我先向影楼索要底片目录。', '用户尚未持有底片目录'),
])
def test_requesting_materials_does_not_prove_nonpossession(message, value):
    from app.agent.fact_assertions import filter_asserted_facts
    assert 'evidence_status' not in filter_asserted_facts(message, {'evidence_status':value})
    assert filter_asserted_facts('我尚未取得检测报告。', {'evidence_status':'用户尚未取得检测报告'})


def test_quality_dispute_is_not_a_statement_about_deduction_terms():
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims('我对授课质量与约定不符及扣70%违约金提出异议。', '报名职业培训后授课质量严重不符，申请退费被扣70%违约金。')
    assert unsupported_condition_claims('合同约定扣70%违约金。', '机构要求扣70%违约金，合同还没找到。')


def test_colloquial_not_given_receipt_supports_no_receipt_but_not_extra_evidence():
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims('房东尚未提供维修发票。', '也没给维修发票。')
    assert unsupported_condition_claims('房东提供了维修发票。', '也没给维修发票。')


@pytest.mark.parametrize('text', [
    '房东主张实际损坏或欠费的，应提供维修报价、发票、收据及损坏部位对应材料。',
    '房东需出示维修单。',
])
def test_recommending_a_receipt_does_not_claim_it_was_already_provided(text):
    from app.agent.fact_assertions import filter_asserted_facts, unsupported_condition_claims

    original = '房东未说明扣押金的理由。'
    assert not unsupported_condition_claims(text, original)
    assert 'landlord_has_receipt' not in filter_asserted_facts(text, {'landlord_has_receipt': True})
    assert unsupported_condition_claims('房东已经提供了维修发票。', original) == ['landlord_has_receipt']
    assert unsupported_condition_claims('房东没有提供维修发票。', original) == ['landlord_has_receipt']
    assert unsupported_condition_claims('房东应提供补充材料以及已经交付的维修发票。', original) == ['landlord_has_receipt']


@pytest.mark.parametrize('text', [
    '此时要求对方提供当天的作业记录和书面处理说明是合理的初步步骤。',
    '违约致使合同目的不能实现才可据此解除。',
    '合同目的不能实现，并不证明合同没有约定扣费。',
    '请务必妥善保存现有的付款凭证、完整的沟通聊天记录。',
    '服务开始前未拍摄留证，目前无法还原先前状态。',
])
def test_legal_condition_and_requested_record_are_not_completed_fact(text):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims(text, '服务有争议。')


@pytest.mark.parametrize('text,slot', [
    ('我已经发出书面通知。', 'has_written_notice'),
    ('我已书面通知了商家。', 'has_written_notice'),
    ('我有书面通知。', 'has_written_notice'),
    ('合同约定可以扣费。', 'contract_has_deduction_term'),
    ('合同没有约定扣费。', 'contract_has_deduction_term'),
])
def test_explicit_notice_and_deduction_facts_still_need_sources(text, slot):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert slot in unsupported_condition_claims(text, '服务有争议。')
    assert not unsupported_condition_claims(text, text)


@pytest.mark.parametrize('text', [
    '需要核对合同约定、已上课时、付款凭证及机构主张的扣费依据。',
    '需要核对商品完好这一条件。',
    '赔偿额有约定按约定，没有约定或约定不明的，按适用规则确定。',
    '未明确约定的可先协商补充。',
    '注意保留好付款凭证和沟通记录。',
    '建议查找并保留付款凭证。',
    '同时注意保留付款凭证、与公司的全部沟通记录。',
    '建议你保留：已找到的合同原件、付款记录和完整聊天记录。',
    '此外建议您保存：合同文本、付款记录。',
    '你可以通过原联系渠道要求对方提供作业记录及书面说明。',
])
def test_requested_verification_is_not_a_confirmed_condition(text):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims(text, '有消费纠纷。')
    assert unsupported_condition_claims(text + '合同约定可以扣费。', '有消费纠纷。')
    assert unsupported_condition_claims(text + '我已保留付款凭证。', '有消费纠纷。')


@pytest.mark.parametrize('action,item', [('拍摄','证件照'),('检测','设备'),('维修','车灯'),('安装','空调')])
def test_scheduled_service_does_not_support_completed_service_participle(action,item):
    from app.agent.fact_assertions import unsupported_completed_action
    source = f'我预约了{item}的{action}服务。'
    assert unsupported_completed_action(f'关于此前{action}的{item}，请提供记录。',source)
    assert unsupported_completed_action(f'关于此前在你们店{action}的{item}，请提供记录。',source)
    assert not unsupported_completed_action(f'如果已经{action}，请提供记录。',source)
    assert not unsupported_completed_action(f'关于此前{action}的{item}，请提供记录。',f'我已完成{action}。')


@pytest.mark.parametrize('item', ['原带', '主板', '包裹'])
def test_unlocated_property_is_not_saved_as_confirmed_lost(item):
    result = filter_asserted_facts(f'对方说{item}找不到了。', {'harm': f'{item}丢失，存在交付争议'})
    assert result['harm'] == f'{item}尚未找到，存在交付争议'


def test_generic_material_possession_needs_a_user_material_reference():
    assert filter_asserted_facts('不对，他给错表了，那根本不是我的',
        {'harm': '给错手表', 'evidence_status': '用户自述有材料，尚未核验'}) == {'harm': '给错手表'}
    assert filter_asserted_facts('照片有', {'evidence_status': '用户自述有材料，尚未核验'})
    assert filter_asserted_facts('有聊天记录', {'evidence_status': '用户自述有材料，尚未核验'})
    assert filter_asserted_facts('截屏还在手机里', {'evidence_status': '有截图材料'})
    assert filter_asserted_facts('当时有邻居在场愿意作证', {'evidence_status': '有人证材料'})

from app.agent.fact_assertions import (
    filter_asserted_cleared_slots,
    filter_asserted_facts,
)
from app.agent.models import ExtractionResult
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run


def test_every_registered_boolean_stays_unknown_without_original_support():
    import yaml
    from pathlib import Path
    fields = set()
    for path in (Path(__file__).parents[1] / 'app/playbooks').glob('*.yaml'):
        slots = yaml.safe_load(path.read_text(encoding='utf8')).get('slots', {})
        fields.update(item['name'] for group in slots.values() if isinstance(group, list)
                      for item in group if item['type'] == 'boolean')
    for value in (True, False):
        assert filter_asserted_facts('请告诉我需要核对哪些情况。', dict.fromkeys(fields, value)) == {}
        assert filter_asserted_facts('商家拒绝处理，先提供处理依据。', dict.fromkeys(fields, value)) == {}


@pytest.mark.parametrize('message,name,value', [
    ('只拆袋试穿，吊牌未剪未洗。', 'goods_intact', True),
    ('法律要求商品完好才适用。', 'goods_intact', True),
    ('商家说商品完好。', 'goods_intact', True),
    ('报名了培训，想退费。', 'service_started', True),
    ('公司安排我周末来上班。', 'has_overtime_records', True),
    ('装修师傅说验收记录有。', 'has_acceptance_record', True),
    ('协议上要求付款。', 'has_payment_proof', True),
    ('开通了会员。', 'user_selected_option', True),
    ('我不记得有没有收到扣费前提醒。', 'has_pre_charge_notice', False),
])
def test_legal_conditions_and_related_clues_are_not_confirmed_facts(message, name, value):
    assert name not in filter_asserted_facts(message, {name: value})


@pytest.mark.parametrize('message,name,value', [
    ('商品完好，没有损坏。', 'goods_intact', True),
    ('商品已经破损。', 'goods_intact', False),
    ('我有付款凭证。', 'has_payment_proof', True),
    ('我没有书面合同。', 'has_written_contract', False),
    ('已经开课了。', 'service_started', True),
    ('还没有开始授课。', 'service_started', False),
    ('我保留了加班记录。', 'has_overtime_records', True),
    ('我没收到扣费前提醒。', 'has_pre_charge_notice', False),
    ('我购买时没有确认不适用无理由退货。', 'consumer_confirmed_exclusion', False),
    ('我主动勾选了续费选项。', 'user_selected_option', True),
])
def test_explicit_condition_assertions_remain_available(message, name, value):
    from app.agent.fact_assertions import explicitly_asserted_fact
    assert filter_asserted_facts(message, {name: value}) == {name: value}
    assert explicitly_asserted_fact(message, name, value)


def test_unmentioned_amount_and_inferred_calendar_date_stay_unknown():
    assert filter_asserted_facts('培训退费被拒。', {'remaining_amount': 800}) == {}
    assert filter_asserted_facts('收到商品第3天申请退货。', {'received_date': '2026-11-01'}) == {}


@pytest.mark.parametrize('source,claim', [
    ('只拆袋试穿，吊牌没剪没洗。', '未影响商品原有品质、功能和外观。'),
    ('报名了课程。', '课程已经开始。'),
    ('我周末去了公司。', '我保留了加班记录。'),
    ('店家让我付钱。', '我有付款凭证。'),
])
def test_final_prose_cannot_fill_a_condition_missing_from_original(source, claim):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert unsupported_condition_claims(claim, source)
    assert not unsupported_condition_claims('如有付款凭证，请保留原件。', source)
    assert not unsupported_condition_claims('商品是否完好还需核对。', source)


@pytest.mark.parametrize('text', ['目前可合理的做法是：先保留合同、支付凭证及退房影像。',
    '建议先保留付款凭证。', '下一步是：收集验收记录。'])
def test_advice_with_intro_does_not_assert_evidence_possession(text):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims(text, '双方有争议。')
    assert unsupported_condition_claims('我已保留付款凭证。', '双方有争议。')


def test_explicit_false_or_unknown_correction_overrides_earlier_condition():
    from app.agent.fact_assertions import unsupported_condition_claims
    assert unsupported_condition_claims('商品完好。', '商品完好。\n更正：商品已经破损。')
    assert unsupported_condition_claims('商品完好。', '商品完好。\n更正：商品是否完好还不确定。')
    assert not unsupported_condition_claims('商品已经破损。', '商品完好。\n更正：商品已经破损。')


def test_penalty_objection_uses_the_same_original_demand_as_pipeline():
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims('我不认可70%违约金。', '申请退费被扣70%违约金。')
    assert unsupported_condition_claims('我不认可违约金。', '我接受机构扣除违约金。')


@pytest.mark.parametrize('text', [
    '请核对已上课时与未上课时。',
    '二是把已付款、已上课时和未上课时整理成明细。',
    '将未上课程整理为清单。',
    '该比例需要结合已上、未上课时和对应金额来核对。',
    '请提供已授课时明细。',
    '制作已上课程、未上课程及对应金额的明细。',
    '退款比例需按已上和未上课时、合同约定及实际履行价值核算。',
])
def test_class_hour_inventory_does_not_assert_service_started(text):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert not unsupported_condition_claims(text, '报名培训后申请退费。')


@pytest.mark.parametrize('text,value', [
    ('课程已经开始。', True), ('已经上课了。', True),
    ('我已上课时发现内容不符。', True), ('还没有开始授课。', False),
    ('尚未上课。', False), ('我已上课程。', True), ('我未上课程。', False),
])
def test_class_hour_inventory_fix_preserves_explicit_start_claims(text, value):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert filter_asserted_facts(text, {'service_started': value}) == {'service_started': value}
    assert unsupported_condition_claims(text, '报名培训后申请退费。')


@pytest.mark.parametrize('message,name,value', [
    ('商品没有损坏。', 'goods_intact', True),
    ('商品不是完好的。', 'goods_intact', False),
    ('我不认可违约金。', 'penalty_disputed', True),
    ('我认可违约金。', 'penalty_disputed', False),
])
def test_condition_polarity_is_not_reversed_by_substring_matching(message,name,value):
    assert filter_asserted_facts(message,{name:value}) == {name:value}
    assert filter_asserted_facts(message,{name:not value}) == {}


def test_chinese_amounts_remain_supported_but_new_amount_is_not_invented():
    source='押金三千元，房东扣五百元。'
    assert filter_asserted_facts(source,{'deposit_amount':3000,'withheld_amount':500}) == {'deposit_amount':3000,'withheld_amount':500}
    assert filter_asserted_facts(source,{'repair_cost':9000}) == {}


def test_later_uncertainty_and_metalinguistic_denial_do_not_confirm_conditions():
    assert filter_asserted_facts('商品完好。更正：商品是否完好还不确定。', {'goods_intact':True}) == {}
    assert filter_asserted_facts('我没说我有付款凭证。', {'has_payment_proof':True}) == {}
    assert filter_asserted_facts('不是我有付款凭证，是对方要求我提供。', {'has_payment_proof':True}) == {}
    assert filter_asserted_facts('我现在还在职。', {'employment_ongoing':True}) == {'employment_ongoing':True}
    assert filter_asserted_facts('我签了书面合同。', {'has_written_contract':True}) == {'has_written_contract':True}


def test_date_boundary_and_quantity_unit_cannot_authorize_other_fact():
    assert filter_asserted_facts('实际收货日期是2026年11月10日。', {'received_date':'2026-11-01'}) == {}
    assert filter_asserted_facts('3天内处理退款。', {'purchase_amount':3}) == {}


def test_current_uncertainty_clears_old_condition_without_erasing_other_facts(tmp_path):
    from app.agent.models import CaseContinuationResult
    pipeline,_=make_pipeline(tmp_path)
    playbook=pipeline.registry.get('return_refused')
    old={'issue_type':'seven_day_return','goods_intact':True,'purchase_amount':800}
    extraction=ExtractionResult(candidate_topic_id=playbook.id, facts={},provider='fake',model='fake')
    facts,_=pipeline._merge_facts(playbook,old,extraction,message='更正，商品是否完好我还不确定。')
    assert facts=={'issue_type':'seven_day_return','purchase_amount':800}
    continuation=CaseContinuationResult(route='same_case',scenario_id=playbook.id,facts={},
        answer='先核对商品现状。',confidence=.9,provider='fake',model='fake')
    facts,_=pipeline._apply_continuation_facts(playbook,old,continuation,message='更正，商品是否完好我还不确定。')
    assert facts=={'issue_type':'seven_day_return','purchase_amount':800}


def test_typed_review_values_bind_to_their_immutable_turn_marker():
    from types import SimpleNamespace
    from app.agent.fact_assertions import reviewed_turn_source, unsupported_condition_claims
    turn=SimpleNamespace(user_message='【案情核对】我确认以下内容：商品是否完好：否',
        rule_matches=[{'kind':'user_fact_review','values':{'goods_intact':False}}])
    original='用户原话：商品完好。\n'+reviewed_turn_source(turn)
    assert unsupported_condition_claims('商品完好。',original)
    assert not unsupported_condition_claims('商品不完好。',original)
    turn.rule_matches[0]['values']['goods_intact']=None
    assert unsupported_condition_claims('商品完好。',reviewed_turn_source(turn))
    turn.rule_matches=[]
    assert '按已保存字段表达' not in reviewed_turn_source(turn)
    from app.agent.fact_assertions import _BOOLEAN_SLOTS, _current_boolean
    for key in _BOOLEAN_SLOTS:
        for value in (True, False):
            turn.rule_matches=[{'kind':'user_fact_review','values':{key:value}}]
            turn.user_message='用户在界面确认'
            assert _current_boolean(reviewed_turn_source(turn),key) is value


@pytest.mark.parametrize('field,old_claim,current_claim', [
    ('goods_intact', '商品完好。', '商品不完好。'),
    ('service_started', '课程已经开始。', '课程尚未开始。'),
    ('has_payment_proof', '我有付款凭证。', '我没有付款凭证。'),
])
def test_composition_uses_user_correction_after_historical_material(tmp_path, field, old_claim, current_claim):
    from time import monotonic
    from types import SimpleNamespace
    from app.agent.fact_assertions import unsupported_condition_claims
    from app.agent.grounding import GroundedAnswerComposition, build_local_answer
    from app.agent.models import UsageInfo
    from app.agent.pipeline import _RunState
    from app.providers.content_review import build_review_packet
    from tests.test_grounding import packet

    class ReviewedProvider(FakeProvider):
        content_review_enabled = True

        async def compose_grounded_answer(self, source, **kwargs):
            original = '\n'.join([*source.review_sources, source.current_message])
            assert not unsupported_condition_claims(current_claim, original)
            assert unsupported_condition_claims(old_claim, original)
            draft = build_local_answer(source).model_copy(update={'direct_reply': current_claim})
            review = build_review_packet('consultation', source, draft)
            assert any(row.role == 'historical_user_statement' for row in review.sources)
            assert any(row.role == 'material_statement' for row in review.sources)
            return GroundedAnswerComposition(**draft.model_dump(), provider=self.name, model=self.model)

    pipeline, _ = make_pipeline(tmp_path)
    pipeline._historical_materials = lambda *args, **kwargs: (
        (SimpleNamespace(original_name='旧材料', confirmed_text=old_claim),), False)
    turn = SimpleNamespace(user_message='用户在界面更正本案事实。',
        rule_matches=[{'kind': 'user_fact_review', 'values': {field: False}}],
        response={'coverage': {'topic_id': 'return_refused'}})
    state = _RunState(turns=(turn,), provider_deadline=monotonic() + 30, persist=False)
    result, _, _ = run(pipeline._compose_grounded_answer(
        run=state, packet=packet(current_message='请继续。'), is_followup=True,
        provider=ReviewedProvider(), usage_controls=None, client_identifier='source-order-test',
        base_usage=UsageInfo(), base_request_id=None))
    assert result.direct_reply == current_claim


@pytest.mark.parametrize('goal_text', ['用户希望知道现在该怎么办', '希望获得法律建议', '我想知道如何维权'])
def test_advice_question_is_not_a_request_to_the_counterparty(goal_text):
    facts = filter_asserted_facts('花店要我签没有异议才让我拿走，我该怎么办？',
                                  {'harm': '领取附加签字条件', 'request': goal_text})
    assert facts == {'harm': '领取附加签字条件'}


def test_concrete_request_to_ask_for_pickup_arrangements_is_preserved():
    facts = {'request': '询问什么时候可以取回物品'}
    assert filter_asserted_facts('我想问他什么时候可以取回物品', facts) == facts


@pytest.mark.parametrize('message', [
    '不付尾款就不给拿', '我还没付过钱', '他让我付了钱才给拿',
    '如果我已经付过钱呢？',
])
def test_payment_history_cannot_be_inferred_from_balance_or_payment_demand(message):
    result = filter_asserted_facts('对方拒绝交付物品。' + message, {
        'harm': '对方拒绝交付物品',
        'evidence_status': '用户自述支付过部分款项，付款凭证尚未核实',
    })
    assert 'evidence_status' not in result
    assert result['harm'] == '对方拒绝交付物品'


@pytest.mark.parametrize('message', ['我付过定金', '已经支付了部分款项', '我先付了200元，剩下的没付'])
def test_explicit_payment_history_remains_usable(message):
    facts = {'evidence_status': '用户自述支付过部分款项，付款凭证尚未核实'}
    assert filter_asserted_facts(message, facts) == facts


def test_giving_photos_is_not_treated_as_a_payment_claim():
    facts = {'evidence_status': '用户自述给了对方照片'}
    assert filter_asserted_facts('交接时给了照片', facts) == facts


@pytest.mark.parametrize("message,facts,expected", [
    ("押金总额是2000元?", {"deposit_amount": 2000}, {}),
    ("押金是不是2000元", {"deposit_amount": 2000}, {}),
    ("如果押金2000元，房东扣500元，能退吗？", {"deposit_amount": 2000, "withheld_amount": 500}, {}),
    ("假设押金2000元；合同没有约定扣款呢？", {"deposit_amount": 2000, "contract_has_deduction_term": False}, {}),
    ("押金2000元，能退吗？", {"deposit_amount": 2000}, {"deposit_amount": 2000}),
    ("押金２０００元能退吗？", {"deposit_amount": 2000}, {"deposit_amount": 2000}),
    ("押金2000元，可不可以退500元？", {"deposit_amount": 2000, "withheld_amount": 500}, {"deposit_amount": 2000}),
    ("押金2000元，房东扣了500元", {"deposit_amount": 2000, "withheld_amount": 500}, {"deposit_amount": 2000, "withheld_amount": 500}),
    ("押金可能2000元，房东扣了500元", {"deposit_amount": 2000, "withheld_amount": 500}, {"withheld_amount": 500}),
    ("押金不是2000元，是3000元", {"deposit_amount": 2000}, {}),
    ("押金不是2000元，是3000元", {"deposit_amount": 3000}, {"deposit_amount": 3000}),
    ("押金不足2000元", {"deposit_amount": 2000}, {}),
    ("合同没有约定可以扣。", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("合同是否允许扣款？", {"contract_has_deduction_term": True}, {}),
    ("我已经联系房东。如果有维修发票呢？", {"landlord_has_receipt": True}, {}),
    ("工资8000元，我能要2000元加班费吗？", {"base_salary": 8000, "claimed_amount": 2000}, {"base_salary": 8000}),
    ("押金2000元，房东没有扣500元", {"deposit_amount": 2000, "withheld_amount": 500}, {"deposit_amount": 2000}),
    ("押金2000元，房东没扣除500元", {"withheld_amount": 500}, {}),
    ("押金2000元，房东不退500元", {"withheld_amount": 500}, {"withheld_amount": 500}),
    ("合同没有约定扣款能退吗？", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("我有退房照片能证明吗？", {"has_checkout_photos": True}, {"has_checkout_photos": True}),
    ("合同约定可以扣款能退吗？", {"contract_has_deduction_term": True}, {"contract_has_deduction_term": True}),
    ("合同是否约定可以扣款能退吗？", {"contract_has_deduction_term": True}, {}),
    ("合同明确约定不得扣款", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("合同明确约定不可扣款", {"contract_has_deduction_term": False}, {"contract_has_deduction_term": False}),
    ("合同签过了，如果合同约定可以扣款呢？", {"contract_has_deduction_term": True}, {}),
    ("合同没有约定扣款，如果合同约定可以扣款呢？", {"contract_has_deduction_term": True}, {}),
    ("我有退房照片，如果没有退房照片呢？", {"has_checkout_photos": False}, {}),
    ("我有退房照片，如果没有退房照片呢？", {"has_checkout_photos": True}, {"has_checkout_photos": True}),
    ("押金500元，房东扣300元，如果扣500元呢？", {"withheld_amount": 500}, {}),
    ("押金500元，房东扣300元，如果扣500元呢？", {"deposit_amount": 500, "withheld_amount": 300}, {"deposit_amount": 500, "withheld_amount": 300}),
])
def test_only_asserted_parts_can_supply_fact_values(message, facts, expected):
    assert filter_asserted_facts(message, facts) == expected


@pytest.mark.parametrize("message,slots,expected", [
    ("如果没有退房照片呢？", ["has_checkout_photos"], []),
    ("我已经联系房东，如果没有退房照片怎么办？", ["has_checkout_photos"], []),
    ("我不确定有没有退房照片了", ["has_checkout_photos"], ["has_checkout_photos"]),
    ("金额还没确认，先撤回800元这个信息", ["purchase_amount"], ["purchase_amount"]),
    ("我没有退房照片了，扣款金额会是500元吗？", ["has_checkout_photos", "withheld_amount"], ["has_checkout_photos"]),
    ("我有退房照片，如果没有退房照片呢？", ["has_checkout_photos"], []),
    ("合同签过了，如果不确定合同扣款条款呢？", ["contract_has_deduction_term"], []),
    ("刚才说错了，撤回上一条信息", ["has_checkout_photos"], []),
])
def test_fact_retraction_requires_assertion_not_hypothesis(message, slots, expected):
    assert filter_asserted_cleared_slots(message, slots) == expected


@pytest.mark.parametrize('message,slots,expected', [
    ('我已经联系商家，质量问题仍未解决。', ['issue_type', 'purchase_amount'], []),
    ('商品价款是800元。', ['purchase_amount'], []),
    ('房东扣了500元。', ['withheld_amount'], []),
    ('不要撤回商品金额，800元仍然确认。', ['purchase_amount'], []),
    ('我没有撤回商品金额。', ['purchase_amount'], []),
    ('别撤回商品金额。', ['purchase_amount'], []),
    ('我不需要撤回商品金额。', ['purchase_amount'], []),
    ('商家让我撤回商品金额。', ['purchase_amount'], []),
    ('撤回退押金的请求。', ['deposit_amount'], []),
    ('金额还没确认，先撤回800元这个信息。', ['purchase_amount', 'issue_type'], ['purchase_amount']),
    ('撤回500元扣款，押金总额2000元仍然确认。',
     ['withheld_amount', 'deposit_amount'], ['withheld_amount']),
    ('押金总额不确定，扣款500元仍然确认。',
     ['withheld_amount', 'deposit_amount'], ['deposit_amount']),
])
def test_clearing_facts_requires_the_users_slot_specific_withdrawal(message, slots, expected):
    assert filter_asserted_cleared_slots(message, slots) == expected


@pytest.mark.parametrize('message,expected', [
    ('刚才说错了，撤回上一条信息。', ['has_checkout_photos']),
    ('我没有撤回上一条信息。', []),
    ('商家让我撤回上一条信息。', []),
])
def test_previous_statement_retraction_is_bound_to_its_actual_facts(message, expected):
    assert filter_asserted_cleared_slots(message,
        ['purchase_amount', 'issue_type', 'has_checkout_photos'],
        existing_facts={'purchase_amount': 800, 'issue_type': 'quality_problem', 'has_checkout_photos': True},
        previous_message='我有退房照片。') == expected


def test_enum_fact_retraction_uses_the_current_scenarios_labels():
    assert filter_asserted_cleared_slots('质量问题还不确定，先撤回。', ['issue_type', 'purchase_amount'],
        existing_facts={'issue_type': 'quality_problem', 'purchase_amount': 800},
        slot_definitions={'issue_type': {'value_labels': {'quality_problem': ['质量问题']}}}) == ['issue_type']


def test_a_bare_amount_cannot_clear_multiple_equal_valued_facts():
    assert filter_asserted_cleared_slots('撤回500元这个信息。', ['deposit_amount', 'withheld_amount'],
        existing_facts={'deposit_amount': 500, 'withheld_amount': 500}) == []
    assert filter_asserted_cleared_slots('撤回500元扣款信息。', ['deposit_amount', 'withheld_amount'],
        existing_facts={'deposit_amount': 500, 'withheld_amount': 500}) == ['withheld_amount']


@pytest.mark.parametrize('message,expected', [
    ('我没有把商品价款说错。', []),
    ('商家不确认商品价款。', []),
    ('我现在不确定能否要求退还800元商品价款。', []),
    ('我不知道800元商品价款能否要求退还。', []),
    ('我不确定商品价款800元能否退还。', []),
    ('我不确定800元商品价款是否应该退还。', []),
    ('商品价款800元这件事并不是我说错了。', []),
    ('并不是我把商品价款说错了。', []),
    ('我把商品价款说错了。', ['purchase_amount']),
    ('商家不确认商品价款，我确认商品价款是800元。', []),
    ('商家确认商品价款，但我现在不确定商品价款。', ['purchase_amount']),
    ('我现在不确定商品价款是否800元。', ['purchase_amount']),
    ('我不知道商品价款是多少。', ['purchase_amount']),
    ('我现在不确定能否退款，但我撤回800元商品价款这个信息。', ['purchase_amount']),
])
def test_fact_withdrawal_tracks_polarity_speaker_and_the_uncertain_proposition(message, expected):
    assert filter_asserted_cleared_slots(message, ['purchase_amount'],
        existing_facts={'purchase_amount': 800}) == expected


def test_uncertain_remedy_does_not_withdraw_the_underlying_issue():
    assert filter_asserted_cleared_slots('我不知道质量问题能否要求退款。', ['issue_type'],
        existing_facts={'issue_type': 'quality_problem'},
        slot_definitions={'issue_type': {'value_labels': {'quality_problem': ['质量问题']}}}) == []


def test_wrong_model_retraction_keeps_the_locked_case_facts(tmp_path):
    from app.agent.models import CaseContinuationResult
    from app.retrieval.database import rebuild_database
    from app.retrieval.schema import load_seed_bundle
    from tests.test_pipeline import PROJECT_ROOT
    statute_path = tmp_path / 'statutes.db'
    rebuild_database(load_seed_bundle(PROJECT_ROOT / 'data' / 'seed_statutes.yaml'), statute_path)
    provider = FakeProvider(continuation_responses=[CaseContinuationResult(
        route='same_case', scenario_id='return_refused', cleared_slots=['issue_type'],
        answer='继续处理质量问题。', confidence=.99, provider='fake', model='fake-deterministic-v1')])
    provider.content_review_enabled = True
    pipeline, store = make_pipeline(tmp_path, provider=provider, statute_path=statute_path)
    first = run(pipeline.consult(message='网购商品有质量问题，商家拒绝退货，价款800元', jurisdiction='CN'))
    updated = run(pipeline.consult(session_id=first.session_id, message='我已经联系商家，质量问题仍未解决。'))
    assert store.require_session(first.session_id).facts['issue_type'] == 'quality_problem'
    assert updated.reply is not None and '已撤回' not in updated.reply.text
    assert not any(match.get('cleared_slots') for turn in store.list_turns(first.session_id)
                   for match in turn.rule_matches)


@pytest.mark.parametrize("message,model_facts,expected", [
    ("押金总额是2000元?", {"deposit_amount": 2000, "contract_has_deduction_term": False}, {}),
    (
        "押金2000元，如果房东扣500元，有退房照片是不是就能要回来？",
        {"deposit_amount": 2000, "withheld_amount": 500, "has_checkout_photos": True},
        {"deposit_amount": 2000},
    ),
    (
        "押金2000元，合同签过了，合同是不是约定可以扣款？",
        {"deposit_amount": 2000, "contract_has_deduction_term": True},
        {"deposit_amount": 2000},
    ),
])
def test_shared_extraction_boundary_rejects_unasserted_model_facts(
    tmp_path, message, model_facts, expected,
):
    provider = FakeProvider(responses=[ExtractionResult(
        candidate_topic_id="deposit_deduction",
        facts=model_facts,
        turn_intent="question",
        explicit_question=message,
        bounded_answer="需要先核对真实发生的情况，不能把假设当成已确认事实。",
        confidence=0.99,
        provider="fake",
        model="fake-deterministic-v1",
    )])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    result = run(pipeline.consult(message=message))
    assert not result.degraded
    assert result.rendered is None
    assert store.require_session(result.session_id).facts == expected
@pytest.mark.parametrize('material', ['付款凭证', '体检照片', '书面合同'])
def test_joined_material_advice_does_not_assert_possession(material):
    from app.agent.fact_assertions import unsupported_condition_claims
    source = '我想核对服务期间发生了什么。'
    assert not unsupported_condition_claims(f'先向店家索要记录，并保留{material}。', source)
    assert unsupported_condition_claims(f'先向店家索要记录，并且我有{material}。', source)
    assert unsupported_condition_claims(f'并保留{material}。你有付款凭证。', source)


def test_requested_payment_evidence_does_not_establish_possession():
    from app.agent.fact_assertions import unsupported_condition_claims
    source = '健身房突然关门停业，卡里还有3000元未消费，负责人失联。'
    advice = '你需要提供合同、付款凭证和余额截图来证明消费关系及剩余金额。'
    assert not unsupported_condition_claims(advice, source)
    assert 'has_payment_proof' in unsupported_condition_claims('你需要提供你已有的付款凭证。', source)
    assert 'has_payment_proof' in unsupported_condition_claims('你有付款凭证。', advice)


def test_payment_condition_is_not_a_completed_payment_or_its_source():
    from app.agent.fact_assertions import unsupported_payment_history
    conditional = '如已付寄养费900元，请保留凭证。'
    assert not unsupported_payment_history(conditional, '寄养费900元。')
    assert unsupported_payment_history('已付寄养费900元。', conditional)
    assert unsupported_payment_history('如已付寄养费900元，请保留凭证。你已付检查费480元。', '寄养费900元。')


@pytest.mark.parametrize('source', ['报价760元。不要把报价写成已经付款。', '我还没付钱，别说我已经付款。'])
def test_prohibiting_a_payment_claim_cannot_authorize_it(source):
    from app.agent.fact_assertions import unsupported_payment_history
    assert unsupported_payment_history('已付760元。', source)
    assert not unsupported_payment_history('不要把报价写成已经付款。', source)
    assert not unsupported_payment_history('已付760元。', '我支付了760元。')


def test_declining_to_make_a_payment_promise_is_not_a_payment_promise():
    from app.agent.fact_assertions import unsupported_payment_commitment
    source = '不要替我承诺付尾款。'
    assert not unsupported_payment_commitment('不替你承诺付尾款。', source)
    assert unsupported_payment_commitment('不替你承诺付尾款。但我同意支付300元尾款。', source)


def test_material_list_heading_does_not_assert_possession():
    from app.agent.fact_assertions import unsupported_condition_claims
    source = '保洁有争议。'
    assert not unsupported_condition_claims('关于还应保留什么：1.付款凭证；2.完整聊天记录。', source)
    assert unsupported_condition_claims('关于还应保留什么：1.我有付款凭证；2.完整聊天记录。', source)
    assert unsupported_condition_claims('我有付款凭证。', source)


@pytest.mark.parametrize('moment', ['清洁前', '交接后', '维修时'])
def test_temporal_photo_description_keeps_explicit_absence(moment):
    from app.agent.fact_assertions import unsupported_condition_claims
    source = f'我没有{moment}的照片。'
    assert not unsupported_condition_claims(f'{moment}的照片没有。', source)
    assert unsupported_condition_claims(f'你有{moment}的照片。', source)


def test_declined_refund_cannot_become_a_conditional_backup_demand():
    from app.agent.fact_assertions import filter_asserted_facts
    message = '300押金退我，不退180转录费。'
    assert 'request' not in filter_asserted_facts(message, {
        'request': '要求退还300元押金，若不退还则主张180元转录费。'})
    assert filter_asserted_facts(message, {'request': '要求退还300元押金，不要求退180元转录费。'})['request']
    from app.agent.fact_assertions import contradicts_declined_refund
    assert not contradicts_declined_refund('300元押金退我，180元转录费不退。', message)


@pytest.mark.parametrize('verb', ['所采用的', '采用的', '所使用的', '使用的', '所采用', '采用'])
def test_material_request_allows_method_qualifier_without_losing_object(verb):
    from app.agent.fact_assertions import missing_requested_materials
    request = '只索要清洗方法说明和交接记录，暂不退款。'
    assert missing_requested_materials(request, f'请提供清洗{verb}方法说明及交接记录。') == []
    assert missing_requested_materials(request, f'请提供消毒{verb}方法说明及交接记录。') == ['清洗方法说明']
    assert missing_requested_materials(request, f'请提供清洗{verb}方法说明。') == ['交接记录']


@pytest.mark.parametrize('object_name,qualifier', [('处理', '结果'), ('检测', '过程'), ('清洗', '情况'), ('维修', '事项'), ('维修', '相关')])
def test_material_request_allows_record_detail_without_changing_its_object(object_name, qualifier):
    from app.agent.fact_assertions import missing_requested_materials
    request = f'帮我写两句索要{object_name}记录和交接记录。'
    assert missing_requested_materials(request, f'请提供{object_name}{qualifier}记录和交接记录。') == []
    assert missing_requested_materials(request, '请提供其他处理结果和交接记录。') == [f'{object_name}记录']
    assert missing_requested_materials(request, f'请提供{object_name}{qualifier}记录。') == ['交接记录']
    assert missing_requested_materials(f'请提供{object_name}{qualifier}记录。', f'请提供{object_name}记录。') == [f'{object_name}{qualifier}记录']


@pytest.mark.parametrize('event', ['事故', '故障', '交接纠纷'])
def test_requested_event_account_keeps_object_across_descriptive_words(event):
    from app.agent.fact_assertions import missing_requested_materials
    request = f'请写两句索要{event}经过记录和活动管理记录。'
    draft = f'请提供{event}发生的具体经过记录。请提供活动管理记录。'
    assert missing_requested_materials(request, draft) == []
    assert missing_requested_materials(request, draft.replace(event, '其他事件')) == [f'{event}经过记录']
    assert missing_requested_materials(request, draft.replace('活动管理记录', '安全方案和人员分工记录')) == ['活动管理记录']


@pytest.mark.parametrize('slot,text,affirmation', [
    ('contract_has_deduction_term', '合同扣款约定也还没有核对', '合同约定可以扣款'),
    ('goods_intact', '商品完好情况还没核实', '商品完好'),
    ('has_checkout_photos', '我有退房照片这件事尚未查明', '我有退房照片'),
])
def test_unchecked_predicate_stays_unknown_without_hiding_next_assertion(slot, text, affirmation):
    from app.agent.fact_assertions import unsupported_condition_claims, clear_uncertain_conditions
    assert filter_asserted_facts(text, {slot: True}) == {}
    assert clear_uncertain_conditions({slot: True}, text) == {}
    assert unsupported_condition_claims(text, '事情还需要进一步核对。') == []
    assert slot in unsupported_condition_claims(text + '。' + affirmation, '事情还需要进一步核对。')


@pytest.mark.parametrize('text', ['用于核对押金金额、返还条件及扣款约定',
    '用于证明押金金额、返还条件及扣款约定', '请索取扣款条款原文', '扣款约定'])
def test_deduction_term_noun_is_not_an_assertion_that_the_contract_contains_it(text):
    from app.agent.fact_assertions import unsupported_condition_claims
    assert filter_asserted_facts(text, {'contract_has_deduction_term':True}) == {}
    assert unsupported_condition_claims(text, '合同还没找到。') == []
    assert unsupported_condition_claims(text + '。合同有扣款约定。', '合同还没找到。')
    assert filter_asserted_facts('合同有押金扣款条款。', {'contract_has_deduction_term':True})


def test_asking_store_to_refund_deposit_is_not_accepting_its_signature_demand():
    source = '店家要求我签字才能拿U盘。我没同意。先取回U盘，退还已签收周转箱的300元押金。'
    assert filter_asserted_facts(source, {'request': '交付U盘并退还300元押金。'})['request']
    assert filter_asserted_facts(source, {'request': '交付U盘并退还300元押金，暂不提出原带赔偿金额。'})['request']
    assert 'request' not in filter_asserted_facts('店家要求我退还300元押金，我没同意。', {'request': '退还300元押金。'})


@pytest.mark.parametrize('slot,label,prior', [
    ('withheld_amount', '扣款', '房东扣款500元。'),
    ('repair_cost', '维修费', '维修费500元。'),
    ('purchase_amount', '货款', '货款500元。'),
])
def test_adjacent_bare_amount_correction_keeps_its_label_with_historical_evidence(slot, label, prior):
    message = f'{label}不是500元，是300元。'
    assert filter_asserted_facts(message, {slot:300}, evidence_texts=[prior]) == {slot:300}
    assert filter_asserted_facts(message, {slot:500}, evidence_texts=[prior]) == {}
    assert filter_asserted_facts(f'如果{message}', {slot:300}, evidence_texts=[prior]) == {}
    assert filter_asserted_facts(f'{label}不是500元，具体金额不确定。', {slot:300}, evidence_texts=[prior]) == {}
    assert filter_asserted_facts(f'{label}不是500元，另收包装费是300元。', {slot:300}, evidence_texts=[prior]) == {}
def test_subjectless_online_purchase_supports_restating_the_same_transaction():
    from app.agent.fact_assertions import unsupported_condition_claims

    sample = "网购名牌运动鞋经鉴定为假货，要求商家退一赔三但被拒绝。"
    letter = "我网购的运动鞋经鉴定为假货。请书面说明拒绝退一赔三的理由。"
    assert not unsupported_condition_claims(letter, sample)
    assert unsupported_condition_claims(letter, "如果网购运动鞋经鉴定为假货，怎么办？") == ["platform_purchase"]
    assert unsupported_condition_claims(letter, "网购商品鉴定流程怎么走？") == ["platform_purchase"]
    assert unsupported_condition_claims(letter, sample + "更正：我是在实体店买的。") == ["platform_purchase"]


def test_advice_to_look_for_existing_records_does_not_assert_possession():
    from app.agent.fact_assertions import unsupported_condition_claims

    sample = "网购名牌运动鞋经鉴定为假货，要求商家退一赔三但被拒绝。"
    advice = "建议你可查找已有的商品实物、包装、鉴定材料及交易凭证，如有则妥善保存。"
    assert not unsupported_condition_claims(advice, sample)
    assert unsupported_condition_claims(advice + "你已有鉴定材料。", sample) == ["has_authentication_evidence"]
