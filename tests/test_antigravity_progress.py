import json

from scripts.run_antigravity_visible import Progress


def test_progress_projects_only_metadata_and_never_raw_agent_content():
    progress = Progress()
    progress.feed({'event': 'step_update', 'step_update': {'step_index': 3, 'state': 'ACTIVE',
        'step_type': 'tool', 'tool_name': 'run_command',
        'tool_info': {'command': 'SECRET-COMMAND', 'output': 'SECRET-OUTPUT'},
        'thought': 'PRIVATE-REASONING', 'conversation_id': 'PRIVATE-ID'}})
    snapshot = progress.snapshot()
    assert snapshot['events'][0]['tool'] == 'run_command'
    serialized = json.dumps(snapshot)
    assert all(value not in serialized for value in ('SECRET-COMMAND', 'SECRET-OUTPUT', 'PRIVATE-REASONING', 'PRIVATE-ID'))


def test_turn_finish_never_claims_product_verification_or_echoes_response():
    progress = Progress()
    progress.feed({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'SECRET-RESPONSE'}})
    assert progress.snapshot()['status'] == 'turn_finished'
    assert 'SECRET-RESPONSE' not in json.dumps(progress.snapshot())


def test_malformed_progress_cannot_inject_tool_labels():
    progress = Progress()
    progress.feed({'event': 'step_update', 'step_update': {'step_index': 1, 'state': 'DONE',
        'step_type': 'tool', 'tool_name': '<script>alert(1)</script>'}})
    assert progress.snapshot()['events'][0]['tool'] is None
    progress.feed({'event': 'step_update', 'step_update': {'step_index': True, 'state': 'DONE'}})
    assert len(progress.snapshot()['events']) == 1
