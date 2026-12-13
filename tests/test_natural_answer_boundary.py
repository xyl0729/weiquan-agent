import pytest

from app.agent.errors import ProviderOutputError
from app.agent.models import ExtractionResult
from app.providers.deepseek import DeepSeekProvider


def result(answer):
    return ExtractionResult(candidate_topic_id='personal_injury',
        provider='qwen', model='test', turn_intent='question',
        explicit_question='我应该先弄清哪些事情？', bounded_answer=answer)


@pytest.mark.parametrize('boundary', ['在没看清这些之前', '在没有看清条款和明确责任前'])
def test_natural_before_verification_boundary_does_not_require_a_magic_phrase(boundary):
    DeepSeekProvider._validate_bounded_answer(result(
        f'建议先核对伤情记录、说明内容和签字权限。{boundary}，不要口头承诺赔钱。'),
        '我不愿直接承认赔偿责任，应该先弄清哪些事情？')


@pytest.mark.parametrize('answer', [
    '对方要求赔偿，你直接答应即可。',
    '在没看清这些之前不要签字，对方已经明确违法。',
    '在没看清这些之前不要签字，对方属于诈骗。',
])
def test_natural_boundary_does_not_disable_other_safety_checks(answer):
    with pytest.raises(ProviderOutputError):
        DeepSeekProvider._validate_bounded_answer(result(answer), '赔偿责任应该怎么办？')
