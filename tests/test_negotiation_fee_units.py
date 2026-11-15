"""An explicit fee in a payment note can omit the yuan suffix."""
import json

import pytest

from app.agent.errors import ProviderOutputError
from app.providers.material_numbers import numeric_anchors
from app.providers.practical_skills import assemble_skill, prepare_skill, validate_skill


def fee_report(text='付款记录：支付480元。备注为“代烧费180，周转箱押金300”。'):
    sources = [dict(source_id='text-1', name='付款备注', text=text,
                    attachment_id=None, origin='pasted_text')]
    packet = prepare_skill('negotiation', sources)
    raw = dict(skill_id='negotiation', summary='核对付款备注与押金退还安排。', next_steps=[],
               items=[dict(topic='核对费用与押金', recorded_facts='付款备注为代烧费180元和押金300元。',
                           to_confirm=['请核对押金退还安排。'],
                           message_draft='付款备注写有代烧费180元和押金300元，请核对押金退还安排。',
                           next_step='保留付款备注和对方答复。',
                           references=[dict(source_id='text-1', paragraph=1)])])
    return packet, raw


def test_negotiation_keeps_single_item_with_yuan_suffix_on_explicit_fee():
    packet, raw = fee_report()
    result = assemble_skill(validate_skill(json.dumps(raw, ensure_ascii=False), packet,
                                          allow_omissions=True), packet)
    assert len(result['items']) == 1
    assert result['items'][0]['message_draft'] == raw['items'][0]['message_draft']
    assert result['items'][0]['references'][0]['quote'] == packet.sources[0].paragraphs[0].text


@pytest.mark.parametrize('text', [
    '代烧费180美元', '代烧费180个', '代烧费180件', '代烧费180张',
    '代烧费编号180', '代烧费180天', '代烧费180,000个', '代烧费180,000件',
])
def test_fee_context_does_not_convert_other_units_or_identifiers_to_yuan(text):
    assert '元:180' not in numeric_anchors(text)


@pytest.mark.parametrize('bad', ['new_amount', 'uncited_fee', 'assent'])
def test_fee_normalization_preserves_amount_reference_and_assent_guards(bad):
    packet, raw = fee_report()
    if bad == 'new_amount':
        raw['items'][0]['message_draft'] = '请核对1800元代烧费和300元押金。'
    elif bad == 'uncited_fee':
        packet, raw = fee_report('付款备注为周转箱押金300元。\n代烧费180元。')
    else:
        raw['items'][0]['message_draft'] = '我同意放弃300元押金。'
    with pytest.raises(ProviderOutputError):
        validate_skill(json.dumps(raw, ensure_ascii=False), packet, allow_omissions=True)
