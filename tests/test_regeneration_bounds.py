import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from app.agent.errors import ProviderError
from app.agent.regeneration import RegenerationService
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.providers.fake import FakeProvider
from tests.test_pipeline import make_pipeline, run
from tests.test_regeneration_service import MESSAGE


def setup_case(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider(composition_error=ProviderError("provider_timeout")))
    initial = run(pipeline.consult(message=MESSAGE, jurisdiction="CN"))
    return pipeline, store, initial


def test_retry_never_cuts_a_legal_condition_mid_sentence(tmp_path):
    pipeline, store, initial = setup_case(tmp_path)
    pipeline.provider = FakeProvider()
    direct = "请核对合同及送达记录。" * 100 + "但只有满足法定条件时才适用。"
    merged = SimpleNamespace(direct_reply=direct, legal_explanation=[], letter_body=None)
    with patch("app.agent.grounding.merge_grounded_answer", return_value=merged):
        result = run(RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier="test"))
    assert result["plan"]["summary"] == direct


def test_retry_enforces_deadline_even_if_provider_ignores_timeout(tmp_path):
    pipeline, store, initial = setup_case(tmp_path)
    class SlowProvider(FakeProvider):
        async def compose_grounded_answer(self, packet, *, timeout_seconds=None):
            await asyncio.sleep(0.15)
            return await super().compose_grounded_answer(packet)
    pipeline.provider = SlowProvider()
    pipeline.settings = pipeline.settings.model_copy(update={"llm_total_timeout_seconds": 0.01})
    result = run(RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier="test"))
    assert result["degraded"] is True
    assert result == store.list_turns(initial.session_id)[0].response


def test_retry_cancel_preserves_original_and_records_released_claim(tmp_path):
    pipeline, store, initial = setup_case(tmp_path)
    class CancelledProvider(FakeProvider):
        async def compose_grounded_answer(self, packet, *, timeout_seconds=None):
            raise asyncio.CancelledError()
    pipeline.provider = CancelledProvider()
    async def scenario():
        try:
            await RegenerationService(pipeline).regenerate(initial.session_id, initial.turn_id,
                owner_id=LOCAL_DEVELOPMENT_OWNER_ID, client_identifier="test")
        except asyncio.CancelledError:
            return
        raise AssertionError("cancellation must propagate")
    run(scenario())
    assert store.list_turns(initial.session_id)[0].response["degraded"] is True
    audits = store.list_audit_records(session_id=initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    assert any(a.error_category == "regeneration_interrupted" for a in audits)


def test_abandoned_claim_expires_but_old_worker_cannot_commit():
    import pytest
    from app.agent.regeneration import CLAIM_TTL_SECONDS, claim_state, finish_state, RegenerationConflict
    from tests.test_regeneration_state import document
    assert CLAIM_TTL_SECONDS >= 260
    first = claim_state(document(), token="old", now=100)
    recovered = claim_state(first, token="new", now=100 + CLAIM_TTL_SECONDS + 1)
    assert recovered["_regeneration"]["attempts"][0]["status"] == "abandoned"
    assert recovered["_regeneration"]["attempts"][-1]["claim_id"] == "new"
    with pytest.raises(RegenerationConflict):
        finish_state(recovered, token="old", replacement=None, usage={}, error=None)


def test_abandoned_attempt_still_counts_towards_retry_cap():
    import pytest
    from app.agent.regeneration import CLAIM_TTL_SECONDS, claim_state, RegenerationLimited
    from tests.test_regeneration_state import document
    first = claim_state(document(), token="first", now=100)
    second = claim_state(first, token="second", now=100 + CLAIM_TTL_SECONDS + 1)
    with pytest.raises(RegenerationLimited):
        claim_state(second, token="third", now=100 + 2 * (CLAIM_TTL_SECONDS + 1))
