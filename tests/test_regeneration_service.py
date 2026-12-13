import asyncio
from copy import deepcopy
import pytest
from app.agent.errors import ProviderError, ProviderOutputError
from types import SimpleNamespace
import json
import sqlite3
from app.agent.models import UsageInfo
from app.agent.regeneration import RegenerationService
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run

MESSAGE = "\u7f51\u8d2d\u5546\u54c1\u6709\u8d28\u91cf\u95ee\u9898\uff0c\u5546\u5bb6\u62d2\u7edd\u9000\u8d27\uff0c\u4ef7\u6b3e800\u5143"

class CountingProvider(FakeProvider):
    async def compose_grounded_answer(self, packet, *, timeout_seconds=None):
        value = await super().compose_grounded_answer(packet, timeout_seconds=timeout_seconds)
        return value.model_copy(update={"usage": UsageInfo(input_tokens=3, output_tokens=4, total_tokens=7)})


def test_regeneration_refreshes_sendable_text_in_saved_turn(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider(composition_error=ProviderError('provider_timeout')))
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction='CN'))
    message = '关于商品质量问题，请书面回复退货处理安排。'
    class ReplacementProvider(CountingProvider):
        async def compose_grounded_answer(self, packet, **kwargs):
            value = await super().compose_grounded_answer(packet, **kwargs)
            return value.model_copy(update={'letter_body': message})
    pipeline.provider = ReplacementProvider()
    result = run(RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier='test'))
    assert result['plan']['communication_guide']['message'] == message
    assert result['plan']['communication_text'] == message
    assert store.list_turns(initial.session_id)[0].response['plan']['communication_text'] == message


def test_real_pipeline_same_turn_no_extraction(tmp_path):
    original_provider = FakeProvider(composition_error=ProviderError("provider_timeout"))
    pipeline, store = make_pipeline(tmp_path, provider=original_provider)
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction="CN"))
    assert initial.degraded
    old = store.list_turns(initial.session_id)[0]
    provider = CountingProvider()
    pipeline.provider = provider
    result = run(RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier="test"))
    assert result["degraded"] is False
    assert result["turn_id"] == initial.turn_id
    assert provider.composition_calls == 1
    assert len(store.list_turns(initial.session_id)) == 1
    current = store.list_turns(initial.session_id)[0]
    assert current.facts == old.facts and current.rule_matches == old.rule_matches
    assert result["verdict"] == old.response["verdict"]
    assert result["citations"] == old.response["citations"]
    assert result["case_facts"] == old.response["case_facts"]
    assert result["case_facts"]
    assert result["usage"]["total_tokens"] == 7


def test_repeated_provider_failure_preserves_original(tmp_path):
    provider = FakeProvider(composition_error=ProviderError("provider_timeout"))
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction="CN"))
    old = store.list_turns(initial.session_id)[0].response
    result = run(RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier="test"))
    assert result == old
    assert store.list_turns(initial.session_id)[0].response == old


def test_regeneration_keeps_the_successful_backup_identity(tmp_path):
    from app.providers.failover import FailoverProvider

    primary = FakeProvider(composition_error=ProviderError("provider_timeout"))
    pipeline, store = make_pipeline(tmp_path, provider=primary)
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction="CN"))

    class Backup(CountingProvider):
        name = "backup"
        model = "backup-model"

    pipeline.provider = FailoverProvider(primary=primary, fallbacks=[("backup", Backup())])
    result = run(RegenerationService(pipeline).regenerate(
        initial.session_id, initial.turn_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        client_identifier="test",
    ))
    assert not result["degraded"]
    assert (result["usage"]["provider"], result["usage"]["model"]) == ("backup", "backup-model")
    assert store.list_turns(initial.session_id)[0].response["usage"] == result["usage"]


@pytest.mark.parametrize('failure', ['required', 'unavailable', 'provider_timeout', 'outer_timeout', 'platform_quota'])
def test_content_review_failure_keeps_old_version_and_raises_specific_issue(tmp_path, failure):
    from app.limits.quota import QuotaExceededError
    from app.providers.content_review import ContentReviewRequired, ContentReviewUnavailable
    provider = FakeProvider(composition_error=ProviderError('provider_timeout'))
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction='CN'))
    original = store.list_turns(initial.session_id)[0].response
    class Rejected(FakeProvider):
        content_review_enabled = True
        async def compose_grounded_answer(self, *args, **kwargs):
            if failure == 'outer_timeout':
                await asyncio.sleep(1)
            if failure == 'provider_timeout':
                raise ProviderError('provider_timeout')
            if failure == 'platform_quota':
                raise QuotaExceededError('platform_token_quota_exceeded')
            if failure == 'unavailable':
                raise ContentReviewUnavailable()
            error = ContentReviewRequired([{'category':'source_conflict', 'excerpt':'原始说法', 'question':'请核对。'}])
            error.usage = UsageInfo(input_tokens=5, output_tokens=2)
            raise error
    pipeline.provider = Rejected()
    if failure == 'outer_timeout':
        pipeline.settings = pipeline.settings.model_copy(update={'llm_total_timeout_seconds': .01})
    expected = {
        'required': ContentReviewRequired,
        'unavailable': ContentReviewUnavailable,
        'provider_timeout': ProviderError,
        'outer_timeout': ProviderError,
        'platform_quota': QuotaExceededError,
    }[failure]
    with pytest.raises(expected) as caught:
        run(RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier='test'))
    if failure in {'provider_timeout', 'outer_timeout'}:
        assert caught.value.code == 'provider_timeout'
        assert not isinstance(caught.value, ContentReviewUnavailable)
    if failure == 'platform_quota':
        assert caught.value.code == 'platform_token_quota_exceeded'
    assert store.list_turns(initial.session_id)[0].response == original


@pytest.mark.parametrize('cancelled', [False, True, 'timeout'])
@pytest.mark.parametrize('with_controls', [False, True])
def test_failed_retry_keeps_measured_usage_without_replacing_answer(tmp_path, cancelled, with_controls):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider(composition_error=ProviderError('provider_timeout')))
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction='CN'))
    original = store.list_turns(initial.session_id)[0].response
    class MeasuredFailure(FakeProvider):
        async def compose_grounded_answer(self, *args, **kwargs):
            if cancelled == 'timeout':
                try:
                    await asyncio.sleep(1)
                except asyncio.CancelledError as error:
                    error.usage = UsageInfo(input_tokens=3, output_tokens=4)
                    raise
            error = asyncio.CancelledError() if cancelled else ProviderOutputError()
            error.usage = UsageInfo(input_tokens=3, output_tokens=4)
            raise error
    pipeline.provider = MeasuredFailure()
    if cancelled == 'timeout':
        pipeline.settings = pipeline.settings.model_copy(update={'llm_total_timeout_seconds': 0.01})
    recorded = []
    if with_controls:
        pipeline.usage_controls_by_provider[pipeline.provider.name] = SimpleNamespace(
            before_call=lambda _: None,
            after_call=lambda _, usage: recorded.append(usage.total_tokens) or usage)
    async def exercise():
        return await RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier='test')
    if cancelled is True:
        with pytest.raises(asyncio.CancelledError):
            run(exercise())
    else:
        assert run(exercise()) == original
    assert store.list_turns(initial.session_id)[0].response == original
    with sqlite3.connect(tmp_path / 'app.db') as db:
        raw = json.loads(db.execute('SELECT response_json FROM turns WHERE id=?', (initial.turn_id,)).fetchone()[0])
    attempt = raw['_regeneration']['attempts'][-1]
    assert attempt['usage']['total_tokens'] == 7
    assert attempt['status'] == 'degraded'
    if cancelled == 'timeout':
        assert attempt['error'] == 'provider_timeout'
    assert recorded == ([7] if with_controls else [])
