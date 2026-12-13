from copy import deepcopy
import pytest
from app.agent.regeneration import (claim_state, finish_state, public_response, RegenerationConflict, RegenerationLimited)


def document():
    return {"degraded": True, "reply": {"text": "original"}, "verdict": {"locked": True}, "_regeneration": {"version": 1, "packet": {}, "draft": {}, "attempts": []}}


def test_private_snapshot_never_public():
    assert "_regeneration" not in public_response(document())


def test_regeneration_can_update_message_but_cannot_change_recipient_or_channel():
    value = document()
    value['reply'] = None
    value['guidance'] = {'direct_answer': 'old', 'communication_guide': {'message': 'old', 'recipient': 'store', 'channels': ['chat']}}
    claimed = claim_state(value, token='a', now=100)
    replacement = public_response(value)
    replacement['guidance']['communication_guide']['message'] = 'new'
    assert finish_state(claimed, token='a', replacement=replacement, usage={}, error=None)['guidance']['communication_guide']['message'] == 'new'
    replacement['guidance']['communication_guide']['recipient'] = 'other'
    with pytest.raises(RegenerationConflict):
        finish_state(claimed, token='a', replacement=replacement, usage={}, error=None)


def test_claim_and_concurrent_conflict():
    value = document()
    claimed = claim_state(value, token="a", now=100)
    assert value == document()
    with pytest.raises(RegenerationConflict):
        claim_state(claimed, token="b", now=200)


@pytest.mark.parametrize("change", [{"degraded": False}, {"_regeneration": None}, {"reply": None}])
def test_ineligible_rejected(change):
    value = document() | change
    with pytest.raises(RegenerationConflict):
        claim_state(value, token="a", now=100)


def test_failed_attempt_preserves_public_and_limits():
    value = claim_state(document(), token="a", now=100)
    failed = finish_state(value, token="a", replacement=None, usage={"total_tokens": 8}, error="provider_timeout")
    assert public_response(failed) == public_response(document())
    assert failed["_regeneration"]["attempts"][0]["usage"]["total_tokens"] == 8
    with pytest.raises(RegenerationLimited):
        claim_state(failed, token="b", now=110)
    second = claim_state(failed, token="b", now=131)
    second = finish_state(second, token="b", replacement=None, usage={}, error="failed")
    with pytest.raises(RegenerationLimited):
        claim_state(second, token="c", now=200)


def test_finish_requires_token():
    value = claim_state(document(), token="a", now=100)
    with pytest.raises(RegenerationConflict):
        finish_state(value, token="b", replacement=None, usage={}, error=None)


@pytest.mark.parametrize("field,text_key", [("guidance", "direct_answer"), ("plan", "summary")])
def test_narrative_surfaces_preserve_structured_fields(field, text_key):
    value = document()
    value["reply"] = None
    value[field] = {text_key: "old", "actions": ["locked"]}
    claimed = claim_state(value, token="a", now=100)
    replacement = public_response(value)
    replacement[field][text_key] = "new"
    replacement["degraded"] = False
    result = finish_state(claimed, token="a", replacement=replacement, usage={}, error=None)
    assert result[field]["actions"] == ["locked"]
    replacement[field]["actions"] = ["changed"]
    with pytest.raises(RegenerationConflict):
        finish_state(claimed, token="a", replacement=replacement, usage={}, error=None)
