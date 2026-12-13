"""Free-form input and faithful representation changes must work together."""
import json

import pytest

from app.agent.errors import ProviderOutputError
from app.providers.material_analysis import validate_material_analysis
from app.tools.ai_materials import prepare_material_analysis
from tests.test_ai_material_analysis import source, prose


def test_english_yuan_receipt_preserves_currency_without_guessing_an_exchange_rate():
    from app.providers.material_numbers import numeric_anchors
    assert numeric_anchors('180 yuan') == numeric_anchors('180元')
    assert numeric_anchors('180USD') != numeric_anchors('180元')
    assert not numeric_anchors('1800元') <= numeric_anchors('180 yuan')


def test_real_paragraph_label_is_metadata_but_wrong_label_stays_rejected():
    inputs = source('收据名称。\nServicefee180yuan')
    packet, _ = prepare_material_analysis(inputs, task='materials')
    raw = prose(packet)
    raw['findings'][0]['explanation'] = '收据第2段明确记载了Servicefee180yuan。'
    result = validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    assert '所引段落' in result.findings[0].explanation
    raw['findings'][0]['explanation'] = '收据第99段明确记载了Servicefee180yuan。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


def test_single_source_summary_can_name_its_real_paragraphs():
    packet, _ = prepare_material_analysis(source('收据名称。\nServicefee180yuan\nBoxdeposit300yuan\nPaidtotal480yuan'), task='materials')
    raw = prose(packet)
    raw['summary'] = '包含四行英文文本。第2行记载180元，第3行记载300元，第4行记载480元。'
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['summary'] = '第99行记载180元。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


def test_inline_numbered_requests_are_labels_but_money_and_days_are_not():
    from app.providers.material_numbers import numeric_anchors
    assert numeric_anchors('我要求：1）先核对碎片；2）再核对押金。') == set()
    assert numeric_anchors('金额：1元。')
    assert numeric_anchors('期限：1天。')


def validate(text, summary, name=None):
    inputs = source(text)
    if name:
        inputs[0]['name'] = name
    packet, _ = prepare_material_analysis(inputs, task='materials')
    raw = prose(packet)
    raw['findings'][0]['paragraph'] = 1
    raw['summary'] = summary
    return validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('original,summary', [
    ('我在2026/8/14交房了，对方还没回我', '交房日期记载为2026年8月14日。'),
    ('2026年08月14日交房', '交房日期记载为2026年8月14日。'),
    ('2026年08月14日交房', '8月14日交房。'),
    ('我付了3,200元，老板不认了', '材料记载付款3200元，需核对凭据。'),
    ('转账3200.00元', '材料记载付款3200元，需核对凭据。'),
    ('付了３２００元', '材料记载付款3200元，需核对凭据。'),
    ('转账￥3200', '材料记载付款3200元，需核对凭据。'),
    ('人民币3200已转给对方', '材料记载付款3200元，需核对凭据。'),
    ('我付了3200，对方不认', '材料记载付款3200元，需核对凭据。'),
    ('说好的退钱一直没给，不知道怎么办', '（1）核对付款；（2）保存沟通记录。'),
    ('押金3200元', '（1）3200元已付款。'),
])
def test_equivalent_forms_are_accepted(original, summary):
    assert validate(original, summary).summary == summary


@pytest.mark.parametrize('original,summary', [
    ('2026年8月14日交房', '约定退还2026元。'),
    ('约定7日内处理', '约定退还7元。'),
    ('2026年8月14日交房，2025年9月12日签约', '交房日期为2026年9月14日。'),
    ('退款3200元', '退款3200天内处理。'),
    ('押金3200元', '应退320元。'),
    ('没有给具体金额', '（1）元应当退还。'),
    ('退款3200天内处理', '退款3200元。'),
    ('订单号3200，对方未发货', '约定退款3200美元。'),
    ('付款3200美元', '付款3200欧元。'),
    ('付款3200USD', '付款3200元。'),
    ('付款USD3200', '付款EUR3200。'),
    ('付款$3200', '付款€3200。'),
    ('我付了3万', '付款3元。'),
    ('押金3千', '押金3元。'),
    ('我付了3万', '付款3。'),
    ('没有给具体金额', '（1）美元应退。'),
    ('没有给具体金额', '（1）分钟内答复。'),
    ('没有给具体金额', '金额：（1）欧元。'),
    ('没有给具体金额', '（1）3200元已付款。'),
    ('没有给具体金额', '先核对；（1）澳元应退。'),
    ('没有给具体金额', '先核对；（1）万元应退。'),
    ('没有给具体金额', '先核对；（1）$应退。'),
])
def test_numeric_roles_and_whole_dates_cannot_be_swapped(original, summary):
    with pytest.raises(ProviderOutputError):
        validate(original, summary)


def test_filename_number_is_allowed_only_in_its_source_title():
    inputs = source('对方说会退款，但没有给具体时间')
    inputs[0]['name'] = '租赁合同2026.pdf'
    packet, _ = prepare_material_analysis(inputs, task='materials')
    raw = prose(packet)
    raw['findings'][0]['paragraph'] = 1
    raw['sources'][0]['title'] = '租赁合同2026'
    assert validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    raw['summary'] = '应退2026元。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)


@pytest.mark.parametrize('kind', ['materials', 'contracts'])
@pytest.mark.parametrize('text', [
    '店家一直说等等，我也不知道找谁，没有签纸质合同',
    '老板：我不退\n我：为什么？\n老板：你自己看着办',
    '我付了3200后来又说要扣500；钥匙给他了但没有签收单',
])
def test_freeform_reaches_ai_without_template_or_focus(tmp_path, kind, text):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from tests.test_pipeline import make_pipeline
    from tests.test_ai_material_analysis import AnalysisProvider
    from app.providers.material_analysis import MaterialAnalysisComposition

    class FreeformProvider(AnalysisProvider):
        async def analyze_materials(self, packet, **kwargs):
            self.calls.append(packet)
            raw = prose(packet)
            raw['findings'][0]['paragraph'] = 1
            return MaterialAnalysisComposition(**raw)

    pipeline, _ = make_pipeline(tmp_path)
    provider = FreeformProvider(); provider.calls = []
    pipeline.provider = provider
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post(f'/api/tools/{kind}/analyze', json={'text': text})
        assert response.status_code == 200, response.text
        assert response.json()['analysis_mode'] == 'ai'
    assert len(provider.calls) == 1
    assert '\n'.join(p.text for p in provider.calls[0].sources[0].paragraphs) == text


def test_explicit_original_contract_clause_is_not_a_statute_citation():
    assert validate('合同第七条：退房后协商返还押金', '合同第七条约定返还押金。')
    with pytest.raises(ProviderOutputError):
        validate('第七条：退房后协商返还押金', '合同第八条约定返还押金。')
    with pytest.raises(ProviderOutputError):
        validate('某法律第七条提及退款', '合同第七条约定返还押金。')


def test_focus_and_statute_dates_do_not_authorize_fabricated_case_amounts():
    packet, _ = prepare_material_analysis(source('老板说不退款，具体金额还没核对'),
        task='materials', focus='我是不是可以要9999元？')
    raw = prose(packet); raw['findings'][0]['paragraph'] = 1
    raw['summary'] = '实际付款9999元。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
