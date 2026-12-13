"""Independent tools must preserve source provenance and existing cases."""
from copy import deepcopy
from uuid import uuid4

import pytest

from tests.test_case_management import case


def test_laws_browse_filter_literal_search_and_paging(case):
    client, _, _, _ = case
    first = client.get('/api/tools/laws', params={'limit': 2})
    assert first.status_code == 200, first.text
    data = first.json()
    assert data['total'] == data['total_statutes'] > 2
    assert data['laws'] and data['corpus_notice'] and data['warning']
    assert 'docs/' not in data['warning'] and '.md' not in data['warning']
    assert data['items'][0]['source_url'].startswith('https://')
    second = client.get('/api/tools/laws', params={'offset': 2, 'limit': 2}).json()
    assert not ({x['ref'] for x in data['items']} & {x['ref'] for x in second['items']})
    law = data['items'][0]['law_name']
    filtered = client.get('/api/tools/laws', params={'law': law}).json()
    assert all(x['law_name'] == law for x in filtered['items'])
    exact = client.get('/api/tools/laws', params={'q': data['items'][0]['article_no'], 'law': law}).json()
    assert data['items'][0]['ref'] in {x['ref'] for x in exact['items']}
    for q in ['%', '_', "' OR 1=1 --", '不存在的原文词语']:
        assert client.get('/api/tools/laws', params={'q': q}).json()['total'] == 0
    assert 'no-store' in first.headers['cache-control']


def test_material_review_has_exact_paragraph_provenance_and_no_legal_verdict(case):
    client, _, _, _ = case
    text = '甲方\n\n2026年10月24日支付2,000元。\n约定概不退款。\n2026-02-30仅为无效日期。'
    response = client.post('/api/tools/materials/review', json={'text': text})
    assert response.status_code == 200, response.text
    data = response.json(); source = data['sources'][0]
    paragraphs = {p['index']: p['text'] for p in source['paragraphs']}
    assert len(paragraphs) == 4 and data['mode'] == 'local_review'
    assert {h['kind'] for h in source['hits']} == {'date', 'amount', 'clause'}
    for hit in source['hits']:
        assert hit['excerpt'] in paragraphs[hit['paragraph_index']]
    assert not any(h['excerpt'] == '2026-02-30' for h in source['hits'])
    assert '不判断' in data['notice']
    assert data['evidence_outline'][0]['description'] == '证明事项待填写，请结合原件核对。'
    assert 'no-store' in response.headers['cache-control']


def test_material_amount_clues_preserve_explicit_signs(case):
    client, _, _, _ = case
    text = '余额-300元，冲销人民币-200元，调整+100元，另一账户−50元，退款-￥40元，记账¥-20元。'
    response = client.post('/api/tools/materials/review', json={'text': text})
    assert response.status_code == 200
    hits = response.json()['sources'][0]['hits']
    assert [hit['excerpt'] for hit in hits if hit['kind'] == 'amount'] == [
        '-300元', '人民币-200元', '+100元', '−50元', '-￥40元', '¥-20元',
    ]


@pytest.mark.parametrize('kind', ['refund_request', 'payment_notice', 'factual_statement'])
def test_document_templates_keep_user_elements_and_show_missing_fields(case, kind):
    client, _, _, _ = case
    response = client.post('/api/tools/documents/preview', json={'kind': kind, 'facts': '只确认已交付材料，金额尚待核对。'})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['kind'] == kind and data['title'] and data['notice']
    assert '只确认已交付材料，金额尚待核对。' in data['body']
    assert data['missing_fields'] and '【待填写：' in data['body']
    assert 'no-store' in response.headers['cache-control']


@pytest.mark.parametrize('body', [
    {}, {'text': ''}, {'text': ' '*8}, {'text': 'x'*12001},
    {'text': 'x', 'attachment_ids': [str(uuid4())]},
    {'attachment_ids': [str(uuid4())]*2}, {'attachment_ids': [str(uuid4()) for _ in range(4)]},
    {'text': 'x', 'extra': True}, {'text': 123}, {'text': 'x\x00y'},
    {'text': 'sk-notarealkey1234567890'}, {'text': '\n'.join(['x']*501)},
    {'text': '密钥sk-notarealkey1234567890'},
    {'text': '凭据Bearer syntheticcredential12345'},
    {'text': '访问凭据：sk-notarealkey1234567890'},
])
def test_invalid_material_inputs_are_rejected(case, body):
    client, _, _, _ = case
    assert client.post('/api/tools/materials/review', json=body).status_code == 422


@pytest.mark.parametrize('changes', [
    {'kind': 'lawyer_letter'}, {'facts': ''}, {'facts': 'x'*4001}, {'sender': 'a\nb'},
    {'amount': 100}, {'date': None}, {'extra': 'no'}, {'facts': 'x\x00y'},
    {'facts': 'sk-notarealkey1234567890'}, {'sender': 'x'*121},
    {'facts': '密钥sk-notarealkey1234567890'},
    {'request': '凭据Bearer syntheticcredential12345'},
    {'sender': '访问凭据：sk-notarealkey1234567890'},
])
def test_invalid_document_inputs_are_rejected(case, changes):
    client, _, _, _ = case
    response = client.post('/api/tools/documents/preview', json={'kind': 'refund_request', 'facts': '已付款。'} | changes)
    assert response.status_code == 422


def test_tools_do_not_mutate_existing_case_or_call_model(case, monkeypatch):
    client, pipeline, store, sid = case
    before, turns = deepcopy(store.require_session(sid)), deepcopy(store.list_turns(sid))
    async def forbidden(*args, **kwargs):
        raise AssertionError('No model calls allowed')
    monkeypatch.setattr(pipeline.provider, 'extract_facts', forbidden)
    monkeypatch.setattr(pipeline.provider, 'compose_grounded_answer', forbidden)
    assert client.post('/api/tools/materials/review', json={'text': '材料原文'}).status_code == 200
    assert client.post('/api/tools/documents/preview', json={'kind': 'payment_notice', 'facts': '材料原文'}).status_code == 200
    assert store.require_session(sid) == before and store.list_turns(sid) == turns


def test_material_attachment_ownership_confirmation_expiry_and_readonly(case):
    from datetime import UTC, datetime, timedelta
    from tests.test_pipeline import create_confirmed_attachment
    client, pipeline, store, _ = case
    attachment_id = create_confirmed_attachment(pipeline, text='已核对文字\n2026-10-24支付300元。')
    before = pipeline.attachments.get(attachment_id)
    response = client.post('/api/tools/materials/review', json={'attachment_ids': [attachment_id]})
    assert response.status_code == 200, response.text
    source = response.json()['sources'][0]
    assert source['attachment_id'] == attachment_id and source['origin'] == 'confirmed_attachment'
    assert source['paragraphs'][0]['text'] == '已核对文字'
    assert pipeline.attachments.get(attachment_id) == before
    processing = pipeline.attachments.create_processing(original_name='待确认.pdf', media_type='application/pdf', size_bytes=5, sha256='b'*64)
    denied = client.post('/api/tools/materials/review', json={'attachment_ids': [processing.id]})
    assert denied.status_code == 409 and denied.json()['detail']['code'] == 'material_confirmation_required'
    other = pipeline.attachments.create_processing(owner_id=str(uuid4()), original_name='他人.pdf', media_type='application/pdf', size_bytes=5, sha256='c'*64)
    for item in (other.id, str(uuid4())):
        assert client.post('/api/tools/materials/review', json={'attachment_ids': [item]}).status_code == 404
    with store._connect() as connection:
        connection.execute('UPDATE attachments SET expires_at=? WHERE id=?', ((datetime.now(UTC)-timedelta(seconds=1)).isoformat(), attachment_id))
    assert client.post('/api/tools/materials/review', json={'attachment_ids': [attachment_id]}).status_code == 404


def test_bound_material_is_reviewed_without_rebinding(case):
    import asyncio
    from tests.test_pipeline import create_confirmed_attachment
    client, pipeline, store, sid = case
    attachment_id = create_confirmed_attachment(pipeline, text='合同扣款300元。')
    asyncio.run(pipeline.consult(session_id=sid, message='请结合这份材料继续说明。', attachment_ids=[attachment_id]))
    before = pipeline.attachments.get(attachment_id)
    assert before.status == 'bound'
    assert client.post('/api/tools/materials/review', json={'attachment_ids': [attachment_id]}).status_code == 200
    assert pipeline.attachments.get(attachment_id) == before


def test_combined_attachment_length_limit(case):
    from tests.test_pipeline import create_confirmed_attachment
    client, pipeline, _, _ = case
    ids = [create_confirmed_attachment(pipeline, text='材料'*3500) for _ in range(2)]
    response = client.post('/api/tools/materials/review', json={'attachment_ids': ids})
    assert response.status_code == 422 and response.json()['detail']['code'] == 'material_review_limit'


def test_law_library_missing_is_safe_and_query_limits_are_enforced(case, monkeypatch):
    from app.tools import laws
    client, _, _, _ = case
    for params in ({'limit': 0}, {'limit': 51}, {'offset': -1}, {'offset': 10**30}, {'q': 'x'*121}, {'law': 'x'*121}):
        assert client.get('/api/tools/laws', params=params).status_code == 422
    import sqlite3
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('secret server path')
    monkeypatch.setattr(laws.sqlite3, 'connect', unavailable)
    response = client.get('/api/tools/laws')
    assert response.status_code == 503 and 'secret server path' not in response.text


def test_registered_tools_require_csrf_and_do_not_use_quota():
    from tests.test_auth_api import ORIGIN, _client, _register_and_verify
    client, mailer = _client()
    endpoints = [('/api/tools/materials/review', {'text': '材料原文'}),
                 ('/api/tools/documents/preview', {'kind': 'refund_request', 'facts': '已付款。'})]
    for path, body in endpoints:
        assert client.post(path, headers={'Origin': ORIGIN}, json=body).status_code == 401
    assert client.get('/api/tools/laws').status_code == 200
    _register_and_verify(client, mailer)
    client.post('/api/auth/login', headers={'Origin': ORIGIN}, json={'email': 'user@example.com', 'password': 'password-12345'})
    headers = {'Origin': ORIGIN, 'X-CSRF-Token': client.get('/api/auth/csrf').json()['csrf_token']}
    before = client.get('/api/auth/me').json()['quota']
    for path, body in endpoints:
        assert client.post(path, headers={'Origin': ORIGIN}, json=body).status_code == 403
        assert client.post(path, headers=headers | {'Origin': 'https://evil.example'}, json=body).status_code == 403
        assert client.post(path, headers=headers, json=body).status_code == 200
    assert client.get('/api/auth/me').json()['quota'] == before


def test_material_checks_without_detected_clues_do_not_invent_defects(case):
    client, _, _, _ = case
    data = client.post('/api/tools/materials/review', json={'text': '原件内容需要逐项核对。'}).json()
    assert not data['sources'][0]['hits']
    assert len(data['sources'][0]['checks']) == 2
    assert all(x['paragraph_index'] is None and x['excerpt'] is None for x in data['sources'][0]['checks'])


def test_fully_entered_document_preserves_text_and_has_no_missing_fields(case):
    client, _, _, _ = case
    body = dict(kind='refund_request', sender='申请人甲', recipient='商家乙', subject='订单核对',
                facts='我已付款。\r\n请核对订单。', request='请原路退款。', amount='待核对金额为299元',
                deadline='收到后协商处理', date='2026年10月24日')
    response = client.post('/api/tools/documents/preview', json=body).json()
    assert response['missing_fields'] == []
    assert '【待填写：' not in response['body'] and '\r' not in response['body']
    assert all(value.replace('\r\n', '\n') in response['body'] for key, value in body.items() if key != 'kind')

def test_colloquial_unpaid_wages_returns_labor_rules_first(case):
    client, *_ = case
    response = client.get('/api/tools/laws', params={'q': '公司不发工资'})
    assert response.status_code == 200
    result = response.json()
    assert result['items']
    assert '劳动' in result['items'][0]['law_name']
