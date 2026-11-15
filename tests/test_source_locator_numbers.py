import json

import pytest

from app.agent.errors import ProviderOutputError
from app.providers.material_numbers import numeric_anchors


def test_relative_previous_day_is_not_an_invented_duration():
    assert numeric_anchors('次日清点不能证明前一日已经少件。') == set()
    assert numeric_anchors('前一天尚未清点。') == set()
    assert numeric_anchors('须提前一日付款。') == {'literal:一日'}
    assert numeric_anchors('须提前一天付款。') == {'literal:一天'}
    assert numeric_anchors('前一日支付999元。') == {'元:999', 'literal:999'}


@pytest.mark.parametrize('text', ['同一天两次交接。', '同一日分别申请和到账。', '并非同一天维修。'])
def test_same_day_relation_is_not_a_one_day_duration(text):
    assert numeric_anchors(text) == set()
    for duration in ('一天内付款。', '提前一日支付。', '合同一日内履行。', '合同一天生效。'):
        assert numeric_anchors(duration)
    assert numeric_anchors(text + '新增费用999元。') == {'元:999', 'literal:999'}


def test_same_day_crosscheck_still_reviews_the_original_relation():
    from app.providers.material_crosscheck import prepare_crosscheck, validate_crosscheck
    from app.providers.content_review import build_review_packet, parse_review, ContentReviewRequired
    sources = [dict(source_id='text-1', attachment_id=None, name='前台记录', origin='pasted_text',
                    text='11月12日09:00前台接收外套。'),
               dict(source_id='text-2', attachment_id=None, name='洗护记录', origin='pasted_text',
                    text='11月12日10:20洗护间从前台接收外套。')]
    packet = prepare_crosscheck(sources)
    summary = '两份记录描述同一天不同环节的交接，不能据此认定相互印证。'
    candidate = validate_crosscheck(json.dumps({'summary':summary,'issues':[],
        'next_steps':['核对交接记录。']},ensure_ascii=False),packet)
    review = build_review_packet('crosscheck',packet,candidate)
    assert any(unit.text == summary for unit in review.units)
    assert all(any(p.text == source.text for source in review.sources) for s in packet.sources for p in s.paragraphs)
    rejected = {'units':[{'unit_id':unit.unit_id,'status':'uncertain','references':[],
        'category':'source_conflict'} for unit in review.units], 'unresolved_needs':[],
        'comparisons':[{'comparison_id':item.comparison_id,'asserted_relation':'none',
            'subject':None,'object':None,'stage':None,'time':None} for item in review.comparisons]}
    with pytest.raises(ContentReviewRequired):
        parse_review(json.dumps(rejected),review)


def test_verified_source_locators_are_not_amounts():
    locators = [('材料1', 1), ('材料3', 1)]
    assert numeric_anchors('材料1第1段与材料3记载费用800元。', locators=locators) == numeric_anchors('费用800元。')
    assert numeric_anchors('材料100元', locators=locators) == numeric_anchors('材料100元')
    assert numeric_anchors('材料1第99段', locators=locators)
    assert numeric_anchors('材料99', locators=locators)
    for label in ('押金800元', '2026年10月10日', '10月10日', '人民币800'):
        assert numeric_anchors(label, locators=[(label, 1)]) == numeric_anchors(label)


@pytest.mark.parametrize('task', ['materials', 'contracts', 'crosscheck', 'skill'])
def test_verified_material_names_do_not_reject_reports(task):
    from tests.test_validation_compatibility import tool_case
    validate, source, raw = tool_case(task)
    source = source.model_copy(update={'sources': [source.sources[0].model_copy(update={'name': '材料1'}), *source.sources[1:]]})
    raw['summary'] = '材料1记载维修情况，尚需核对。'
    if task in {'materials', 'contracts'}:
        raw['sources'][0]['purpose'] = '核对材料1第1段的维修安排。'
    if task == 'skill':
        raw['items'][0]['event'] = '材料1第1段记载押金3200元。'
    validate(json.dumps(raw, ensure_ascii=False), source)
    raw['summary'] += '新增费用9900元。'
    with pytest.raises(ProviderOutputError):
        validate(json.dumps(raw, ensure_ascii=False), source)


def test_timeline_preserves_partial_dates_without_model_inferred_year():
    from app.providers.practical_skills import prepare_skill, validate_skill
    from tests.test_practical_skills import prose
    source = prepare_skill('timeline', [dict(source_id='text-1', name='材料',
        text='2026年10月1日离职。10月10日支付工资8000元。', attachment_id=None, origin='pasted_text')])
    raw = prose('timeline')
    raw['items'][0].update(date_text='2026年10月10日', event='支付工资8000元。')
    result = validate_skill(json.dumps(raw, ensure_ascii=False), source)
    assert result.analysis.items[0].date_text == '10月10日'
    source = source.model_copy(update={'sources': [source.sources[0].model_copy(update={
        'paragraphs': [source.sources[0].paragraphs[0].model_copy(update={'text': '2025年10月10日支付工资8000元。'})]})]})
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), source)
