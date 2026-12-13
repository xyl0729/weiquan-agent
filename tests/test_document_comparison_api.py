"""Text comparison is owned, bounded, stateless, and independent of model availability."""
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_pipeline import make_pipeline, create_confirmed_attachment
from tests.test_case_management import case
from tests.test_ai_material_analysis_api import registered_app

URL = '/api/tools/documents/compare'
BODY = dict(before=dict(name='原合同', text='押金2000元\n7日内退还'),
    after=dict(name='修改合同', text='押金3000元\n10日内退还'))


def test_route_runs_with_offline_provider_and_does_not_touch_cases_or_model(case, monkeypatch):
    client, pipeline, store, sid = case
    before, turns = deepcopy(store.require_session(sid)), deepcopy(store.list_turns(sid))
    def forbidden(*args, **kwargs):
        raise AssertionError('comparison must not resolve/call a model')
    monkeypatch.setattr(pipeline, 'platform_provider', forbidden)
    response = client.post(URL, json=BODY)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['summary']['modified_before_lines'] == 2
    assert data['before']['origin'] == 'pasted_text'
    assert 'usage' not in data and 'quota' not in data
    assert 'no-store' in response.headers['cache-control']
    assert store.require_session(sid) == before and store.list_turns(sid) == turns


@pytest.mark.parametrize('change', [
    {}, {'before': {}}, {'before': {'name': 'a', 'text': ''}},
    {'before': {'name': 'a', 'text': 'x', 'attachment_id': str(uuid4())}},
    {'before': {'name': 'a', 'text': 'x' * 12001}}, {'before': {'name': 'a', 'text': '\n'.join(['x'] * 501)}},
    {'before': {'name': 'a', 'text': 123}}, {'before': {'name': 'a\nb', 'text': 'x'}},
    {'before': {'name': 'a', 'text': 'sk-notarealkey12345678901234'}},
    {'before': {'name': 'a', 'text': 'x', 'extra': 'no'}}, {'provider_id': 'fake'},
])
def test_bad_inputs_fail_without_any_provider_calls(tmp_path, change):
    pipeline, _ = make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        body = BODY | change if change else {}
        assert client.post(URL, json=body).status_code == 422


def test_text_and_owned_attachment_can_be_mixed_and_same_attachment_compares_equal(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    aid = create_confirmed_attachment(pipeline, text='押金3000元\n10日内退还')
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        after = dict(name='确认的附件', attachment_id=aid)
        response = client.post(URL, json=dict(before=BODY['before'], after=after))
        assert response.status_code == 200, response.text
        assert response.json()['after']['attachment_id'] == aid
        assert response.json()['after']['origin'] == 'confirmed_attachment'
        assert client.post(URL, json=dict(before=after, after=after)).json()['identical']
    assert pipeline.attachments.get(aid).status == 'confirmed'


def test_foreign_and_unconfirmed_material_is_not_read(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    pending = pipeline.attachments.create_processing(original_name='pending.pdf', media_type='application/pdf',
        size_bytes=5, sha256='b' * 64).id
    foreign = pipeline.attachments.create_processing(owner_id=str(uuid4()), original_name='private.pdf',
        media_type='application/pdf', size_bytes=5, sha256='c' * 64).id
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        for aid, status in [(pending, 409), (foreign, 404)]:
            response = client.post(URL, json=BODY | {'after': dict(name='附件', attachment_id=aid)})
            assert response.status_code == status
            assert 'private.pdf' not in response.text


def test_free_comparison_has_no_ai_attempt_budget(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={'document_generation_attempt_limit_per_day': 1})
    with TestClient(registered_app(pipeline, settings=settings)) as client:
        for _ in range(3):
            response = client.post(URL, json=BODY)
            assert response.status_code == 200, response.text


def test_actual_registered_login_requires_csrf_and_trusted_origin():
    from tests.test_auth_api import _client, _register_and_verify, ORIGIN
    client, mailer = _client(); _register_and_verify(client, mailer)
    assert client.post('/api/auth/login', headers={'Origin': ORIGIN}, json={
        'email': 'user@example.com', 'password': 'password-12345'}).status_code == 200
    assert client.post(URL, json=BODY).status_code == 403
    assert client.post(URL, json=BODY, headers={'Origin': ORIGIN}).status_code == 403
    csrf = client.get('/api/auth/csrf').json()['csrf_token']
    assert client.post(URL, json=BODY, headers={'Origin': 'https://attacker.example', 'X-CSRF-Token': csrf}).status_code == 403
    response = client.post(URL, json=BODY, headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf})
    assert response.status_code == 200, response.text


def test_too_many_changes_return_explicit_error(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    before = '\n'.join(f'原文{i}\n锚点{i}' for i in range(201))
    after = '\n'.join(f'改文{i}\n锚点{i}' for i in range(201))
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.post(URL, json=dict(before=dict(name='前', text=before), after=dict(name='后', text=after)))
        assert response.status_code == 413
        assert '200' in response.json()['detail']['message']
