"""A third party's demand is not consent or the user's own injury."""
import pytest
from app.agent.fact_assertions import filter_asserted_facts
from app.agent.guidance import GuidanceBuilder
from tests.test_guidance import coverage


@pytest.mark.parametrize('message,goal',[
    ('他让我赔三千才给我接走，怎么办','赔偿3000元后接回猫'),
    ('店家要求我们先签互不追究的说明，我不愿意','签署互不追究说明'),
    ('老板让我签放弃工资的协议才能离职，我没同意','签署协议并放弃工资'),
    ('买家要求我先退款才给我退货，我不同意','先退款后收回商品'),
])
def test_counterparty_demands_cannot_become_user_requests(message,goal):
    assert 'request' not in filter_asserted_facts(message,{'request':goal})


@pytest.mark.parametrize('message,goal',[
    ('他让我赔三千，我同意赔偿3000元后接回猫','赔偿3000元后接回猫'),
    ('店家让我赔钱，我只想先接回猫，不愿直接承认赔偿责任','先接回猫，不愿直接承认赔偿责任'),
    ('对方让我赔钱，但我要求对方赔偿我的损失','要求对方赔偿我的损失'),
    ('他要求我支付三千元，我同意支付三千元后接回猫。','支付三千元后接回猫'),
    ('他要求我赔钱，我要先接回猫，不直接承认赔偿责任。','先接回猫，不直接承认赔偿责任'),
    ('他要求我支付三千元，我不同意支付。','不支付三千元，先接回猫'),
])
def test_explicit_user_choices_and_denials_remain_usable(message,goal):
    assert filter_asserted_facts(message,{'request':goal})['request']==goal


def test_agreeing_to_compensation_does_not_authorize_waiving_other_rights():
    assert 'request' not in filter_asserted_facts(
        '他让我赔三千，我同意赔偿猫抓坏的沙发，但不同意放弃其他权利。',
        {'request':'签署放弃其他权利的说明'})


@pytest.mark.parametrize('message,goal', [
    ('他让我赔钱，我同意赔偿沙发并不愿放弃其他权利。','放弃其他权利'),
    ('他让我赔偿沙发，我同意赔偿猫粮，但不同意赔偿沙发。','赔偿沙发'),
])
def test_only_the_specific_accepted_choice_is_authorized(message,goal):
    assert 'request' not in filter_asserted_facts(message, {'request':goal})


@pytest.mark.parametrize('topic',['service_contract','property_neighbor'])
def test_private_arrangement_does_not_assume_a_customer_service_platform(topic):
    result=GuidanceBuilder().build(coverage(topic),
        facts={'counterparty':'朋友','request':'先接回猫'},message='猫寄养在朋友家，我只想先接回猫')
    guide=result.communication_guide
    assert '平台' not in guide.recipient+' '.join(guide.channels)
    assert '物业' not in guide.recipient+' '.join(guide.channels)
    assert '行业主管' not in ' '.join(guide.escalation)
    assert '服务约定' not in guide.objective
    assert result.next_question != '你希望对方优先完成服务、重新处理，还是核对退款？'


def test_injury_guidance_does_not_assume_the_consulting_person_is_injured():
    result=GuidanceBuilder().build(coverage('personal_injury'),
        facts={'harm':'店员被抓伤','request':'先接回猫'},message='店家说员工受伤，要求我先签字才能接猫')
    assert '先根据伤情就医，并如实向医务人员说明受伤经过' not in result.actions
    assert any('受伤者' in item for item in result.actions)
