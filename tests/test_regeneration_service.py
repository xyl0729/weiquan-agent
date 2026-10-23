import asyncio
from copy import deepcopy
import pytest
from app.agent.errors import ProviderError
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
