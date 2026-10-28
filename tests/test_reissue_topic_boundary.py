"""Whole-pipeline controls for reissued documents and misdirected private data."""
import pytest

from app.agent.routing import topic_signal_score
from tests.test_pipeline import make_pipeline, run


@pytest.mark.parametrize('message', [
    '单位把我的个人资料错发给陌生人。',
    '学校把学生成绩单错发到了家长群。',
    '公司把工资单错发给其他同事了。',
])
def test_misdirected_non_goods_is_not_a_delivery_signal(message):
    assert topic_signal_score('return_refused', message) == 0


@pytest.mark.parametrize('message', [
    '单位把我的个人资料错发给陌生人。',
    '公司拖欠工资，我要求补发工资和工资条。',
])
def test_non_goods_inputs_never_receive_a_product_remedy_plan(tmp_path, message):
    pipeline, _ = make_pipeline(tmp_path)
    result = run(pipeline.consult(message=message))
    assert result.coverage.topic_id != 'return_refused'
    payload = result.public_payload()
    import json
    text = json.dumps(payload, ensure_ascii=False)
    assert '应补发商品' not in text
    assert '快递面单和外包装' not in text


@pytest.mark.parametrize('message', ['商家给我发错货了', '商家错发商品，要求补发', '订单错发了一件货'])
def test_actual_wrong_goods_keep_the_delivery_signal(message):
    assert topic_signal_score('return_refused', message) > 0
