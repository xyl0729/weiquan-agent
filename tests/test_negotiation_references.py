"""A useful cross-material message can need more than four source paragraphs."""
import copy
import json

import pytest

from app.agent.errors import ProviderOutputError
from app.providers.practical_skills import assemble_skill, prepare_skill, validate_skill


def negotiation():
    texts = [
        '代烧费180元。\n周转箱押金300元。\n残片先保留。\n领取作品不等于归还箱子。\n约定版本待核对。',
        '支付480元。\n登记表未记载裂纹。\n估值1600元是个人估计。\n箱子放在取件架旁。\n照片没有拍到店员接收。',
        '店家称作品烧裂。\n店家要求签无争议。\n我不同意签无争议。\n店家称未看到箱子。\n我先核对箱子和押金。',
    ]
    sources = [dict(source_id=f'text-{i}', name=f'材料{i}', text=text,
                    attachment_id=None, origin='pasted_text') for i, text in enumerate(texts, 1)]
    refs = [dict(source_id=source['source_id'], paragraph=i)
            for source in sources for i in range(1, 6)]
    raw = dict(skill_id='negotiation', summary='按材料准备残片与周转箱核对消息。',
               items=[dict(topic='核对残片与周转箱', recorded_facts='代烧费180元，押金300元，支付480元。',
                           to_confirm=['能否核对现有残片和周转箱去向？'],
                           message_draft='请先保留残片并核对周转箱，我不同意签无争议。',
                           next_step='保存对方实际回复，核对原始记录。', references=refs[:4] + refs[5:8] + refs[10:13])],
               next_steps=['核对材料原件。'])
    return prepare_skill('negotiation', sources), raw, refs


@pytest.mark.parametrize('count', [10, 12])
def test_negotiation_keeps_every_verified_reference_for_one_cross_material_message(count):
    packet, raw, refs = negotiation()
    if count == 12:
        raw['items'][0]['references'] = refs[:12]
    result = assemble_skill(validate_skill(json.dumps(raw, ensure_ascii=False), packet), packet)
    assert len(result['items'][0]['references']) == count
    assert all(ref['quote'] for ref in result['items'][0]['references'])
    assert result['items'][0]['message_draft'] == raw['items'][0]['message_draft']


@pytest.mark.parametrize('bad', ['unknown', 'duplicate', 'amount', 'assent', 'too_many'])
def test_expanded_negotiation_references_keep_all_existing_guards(bad):
    packet, raw, refs = negotiation()
    item = raw['items'][0]
    if bad == 'unknown':
        item['references'][-1]['source_id'] = 'other-case'
    elif bad == 'duplicate':
        item['references'][-1] = copy.deepcopy(item['references'][0])
    elif bad == 'amount':
        item['message_draft'] = '请退还999元。'
    elif bad == 'assent':
        item['message_draft'] = '我同意签署无争议。'
    else:
        item['references'] = refs[:13]
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet, allow_omissions=True)


def test_other_skills_keep_their_four_reference_limit():
    packet, _, refs = negotiation()
    packet = packet.model_copy(update={'skill_id': 'timeline'})
    raw = dict(skill_id='timeline', summary='按材料整理。', next_steps=[],
               items=[dict(date_text='时间不明', event='按材料核对代烧安排。', certainty='待核对',
                           references=refs[:5])])
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet)
