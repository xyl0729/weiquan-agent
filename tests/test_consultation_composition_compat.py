"""Harmless output formatting must not discard an otherwise grounded answer."""
import json
import pytest

from app.agent.errors import ProviderOutputError
from app.agent.grounding import GroundedAnswerComposition,build_local_answer,merge_grounded_answer
from app.agent.models import UsageInfo
from app.providers.deepseek import DeepSeekProvider
from tests.test_grounding import packet
from tests.test_providers import make_client,deepseek_response,run


def validated(source, **updates):
    draft=build_local_answer(source)
    body={**draft.model_dump(mode='json'),**updates}
    provider=DeepSeekProvider(api_key='test-only-placeholder')
    return provider._validate_grounded_composition(json.dumps(body,ensure_ascii=False),UsageInfo(),None,source,draft)


@pytest.mark.parametrize('field',['legal_explanation','limitations','used_statute_ids'])
def test_null_optional_collections_keep_server_owned_conditions(field):
    source = packet()
    expected = [] if field == 'used_statute_ids' else getattr(build_local_answer(source), field)
    assert getattr(validated(source,**{field:None}),field)==expected


def test_blank_question_is_none_only_when_backend_has_no_question():
    assert validated(packet(),next_question='  ').next_question is None
    with pytest.raises(ProviderOutputError):
        validated(packet(one_allowed_next_question='是否已联系商家？'),next_question='')


def test_copied_legal_fields_accept_outer_whitespace_only():
    source=packet()
    draft=build_local_answer(source)
    result=validated(source,legal_explanation=[' \n'+s+'\n ' for s in draft.legal_explanation],
                     limitations=[' \n'+s+'\n ' for s in source.limitations])
    assert result.legal_explanation==draft.legal_explanation
    assert result.limitations==source.limitations
    merged=merge_grounded_answer(source,build_local_answer(source),validated(source,limitations=['法院保证全部胜诉。']))
    assert '法院保证全部胜诉。' not in merged.limitations


@pytest.mark.parametrize('value',['2000.00','2,000.00'])
def test_equivalent_numeric_display_is_not_a_new_amount(value):
    source=packet(current_message='押金2000元没有退，怎么办？',confirmed_facts={'deposit_amount':2000})
    assert validated(source,direct_reply=f'对于押金{value}元未退的情况，需要核对合同和对方回复。').direct_reply


@pytest.mark.parametrize('value',['20000','200','-2000','2000.01'])
def test_changed_numbers_or_substrings_remain_rejected(value):
    source=packet(current_message='押金2000元没有退，怎么办？',confirmed_facts={'deposit_amount':2000},verified_statutes=[])
    reply=f'对于押金{value}元未退的情况，需要核对合同和对方回复。'
    merged=merge_grounded_answer(source,build_local_answer(source),validated(source,direct_reply=reply))
    assert reply not in merged.direct_reply


@pytest.mark.parametrize('suffix', [
    '金额为9999.00.', '金额为9999.00...', '支付日期为2099.12.31。', '金额为−2000元。',
])
def test_punctuation_or_unicode_sign_cannot_hide_unapproved_numbers(suffix):
    source=packet(current_message='押金2000元没有退，怎么办？',confirmed_facts={'deposit_amount':2000},verified_statutes=[])
    merged=merge_grounded_answer(source,build_local_answer(source),validated(source,direct_reply='对于押金未退的情况，需要核对合同和对方回复。'+suffix))
    assert suffix.rstrip('。.') not in merged.direct_reply


def test_date_separator_changes_preserve_known_values():
    source=packet(current_message='2026.10.28付的押金2000元没有退，怎么办？',confirmed_facts={'deposit_amount':2000})
    assert validated(source,direct_reply='对于2026-10-28支付的押金2000元未退的情况，需要核对合同和对方回复。')


@pytest.mark.parametrize('field',['actions','evidence'])
def test_required_collections_still_cannot_be_null(field):
    with pytest.raises(ProviderOutputError):validated(packet(),**{field:None})


def test_nullable_field_limits_are_sent_to_model():
    source=packet();sent={}
    def handler(request):
        sent.update(json.loads(request.content))
        return deepseek_response(json.dumps(build_local_answer(source).model_dump(mode='json'),ensure_ascii=False))
    async def exercise():
        async with make_client(handler) as client:
            return await DeepSeekProvider(api_key='test-only-placeholder',client=client).compose_grounded_answer(source)
    run(exercise())
    limits=json.loads(sent['messages'][1]['content'])['output_limits']
    assert limits['next_question']['maxLength']==500
    assert limits['letter_body']['maxLength']==1500
