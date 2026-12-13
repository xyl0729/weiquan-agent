"""A delivery keyword must not override the user's remedy or another domain."""
import pytest

from app.agent.grounding import build_local_answer
from app.agent.delivery_resolution import delivery_resolution
from app.agent.pipeline import ConsultationPipeline
from app.agent.routing import topic_signal_score
from tests.test_grounding import packet
from tests.test_pipeline import make_pipeline, run


@pytest.mark.parametrize('message', [
    '发错货了，我不要补发，只要退款。',
    '商家想补发，但我只想退款。',
    '我之前想重新发货，现在改成退款。',
])
def test_local_answer_respects_refund_instead_of_historical_replacement(message):
    draft = build_local_answer(packet(current_message=message,
        case_summary='商家发错货，我希望补发。；'+message,
        current_goal='我希望补发正确商品'))
    assert '补发正确商品作为首要诉求' not in draft.direct_reply
    assert '不必先改成退款' not in draft.direct_reply
    assert '退款' in draft.direct_reply


@pytest.mark.parametrize('message', [
    '我不要补发了。',
    '如果我要求补发，商家不同意怎么办？',
    '商家希望补发，我还没决定。',
    '退款和补发我还没有选好。',
])
def test_uncertain_or_denied_goal_does_not_become_replacement_preference(message):
    draft = build_local_answer(packet(current_message=message,
        case_summary='商家发错货。；'+message, current_goal=None,
        direct_answer_draft=None))
    assert '补发正确商品作为首要诉求' not in draft.direct_reply
    assert '不必先改成退款' not in draft.direct_reply


@pytest.mark.parametrize('topic,message', [
    ('wage_social_insurance', '公司拖欠工资，我要求补发工资和工资条。'),
    ('education_minor_safety', '学校把通知发错了，需要重新发通知。'),
    ('privacy_reputation', '单位把我的个人资料错发给陌生人。'),
])
def test_delivery_words_do_not_replace_another_topics_actions(topic, message):
    actions, evidence = ConsultationPipeline._grounding_content(topic, message,
        ['保存本领域沟通记录'], ['保存本领域原始材料'])
    assert actions == ['保存本领域沟通记录']
    assert evidence == ['保存本领域原始材料']


def test_refund_request_does_not_produce_replacement_actions():
    actions, evidence = ConsultationPipeline._grounding_content('return_refused',
        '商家发错货，我不要补发，只要退款。', ['联系商家'], ['订单'])
    assert not any('发送补发要求' in item or '应补发商品' in item for item in actions)
    assert any('退款' in item for item in actions)


@pytest.mark.parametrize('message', ['请公司补发工资条', '我要求补发工资', '学校需要重新发通知'])
def test_standalone_reissue_words_are_not_product_routing_signals(message):
    assert topic_signal_score('return_refused', message) == 0


def test_pipeline_retains_new_refund_goal_after_replacement_plan(tmp_path):
    from app.providers.fake import FakeProvider
    provider = FakeProvider()
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    first = run(pipeline.consult(message='商家发错货了，我希望补发正确商品。'))
    second = run(pipeline.consult(session_id=first.session_id,
        message='我不要补发了，现在只想退款。'))
    text = second.reply.text if second.reply else second.draft.plan.summary
    assert '补发正确商品作为首要诉求' not in text
    assert '不必先改成退款' not in text
    assert '退款' in text
    assert provider.composition_packet_calls[-1].current_goal == '当前诉求：退款'
    assert not any('发送补发要求' in action for action in
        provider.composition_packet_calls[-1].allowed_actions)


@pytest.mark.parametrize('text,expected', [
    ('我希望商家补发正确商品。', 'replacement'),
    ('我想让商家重新发货。', 'replacement'),
    ('不是退款，我要的是补发。', 'replacement'),
    ('我不要退款，只想补发。', 'replacement'),
    ('我希望补发；我不要补发了，现在只想退款。', 'refund'),
    ('我只想退款；我不退款了，还是要补发。', 'replacement'),
    ('我希望补发；我不要补发了。', None),
    ('商家希望补发。', None),
    ('如果我要补发，商家不答应呢？', None),
    ('我想退款吗？', None),
    ('我想退款或者补发，还没选好。', None),
    ('我想退款或者补发。', None),
    ('我要补发或退款。', None),
    ('我想补发，但不确定。', None),
    ('我希望补发；商家不接受补发。', 'replacement'),
    ('我只要退款；商家拒绝退款。', 'refund'),
    ('我希望补发；不要补发了。', None),
])
def test_remedy_preference_matrix(text, expected):
    assert delivery_resolution(text) == expected
