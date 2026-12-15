import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import require_write_principal
from app.auth.principal import RegisteredPrincipal
from app.limits.quota import QuotaExceededError
from app.limits.reservations import InMemoryQuotaStore, QuotaService, token_quota_scope
from app.providers.content_review import ContentReviewRequired
from app.providers.deepseek import DeepSeekProvider
from tests.test_ai_material_analysis_api import registered_app
from tests.test_pipeline import make_pipeline, FakeProvider
from tests.test_platform_qwen import QwenFake


def test_chinese_input_fits_account_but_platform_keeps_full_reserve():
    async def send(platform_limit):
        quota = QuotaService(InMemoryQuotaStore(), registered_daily_token_limit=34970,
                             platform_daily_token_limit=platform_limit)
        def respond(request):
            return httpx.Response(200, json={'choices': [{'message': {'content': '{}'}}],
                'usage': {'prompt_tokens': 9248, 'completion_tokens': 88, 'total_tokens': 9336}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = DeepSeekProvider(api_key='fixture', client=client)
            with token_quota_scope(quota, 'user'):
                await provider._request({'messages': [{'role': 'user', 'content': '租房押金' * 3000}]})
        return quota

    with pytest.raises(QuotaExceededError) as error:
        asyncio.run(send(34000))
    assert error.value.code == 'platform_token_quota_exceeded'
    quota = asyncio.run(send(100000))
    assert quota.registered_status('user').remaining_tokens == 25634
    assert quota.platform_remaining_tokens() == 90664


def test_deposit_extraction_with_34970_tokens_left(tmp_path):
    message = '租房合同到期了，房东不退押金怎么办？'
    fake = FakeProvider()
    pipeline, _ = make_pipeline(tmp_path, provider=fake)
    asyncio.run(pipeline.consult(message=message))
    quota = QuotaService(InMemoryQuotaStore(), registered_daily_token_limit=100000,
                         platform_daily_token_limit=1000000)
    prior = quota.reserve_tokens(user_id='user', tokens=65030)
    quota.settle_tokens(prior.id, 65030)

    def respond(request):
        return httpx.Response(200, json={
            'choices': [{'message': {'content': '{"candidate_topic_id":"general_rental",'
                '"turn_intent":"question","facts":{},"unknown_slots":[],"confidence":0.9}'}}],
            'usage': {'prompt_tokens': 9248, 'completion_tokens': 88, 'total_tokens': 9336},
        })

    async def extract():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = DeepSeekProvider(api_key='fixture', client=client, content_review_enabled=True)
            with token_quota_scope(quota, 'user'):
                await provider.extract_facts(message, fake.extraction_context_calls[0])

    asyncio.run(extract())
    assert quota.registered_status('user').remaining_tokens == 25634


def test_failed_review_returns_only_this_requests_personal_usage(tmp_path):
    provider = QwenFake()
    provider.content_review_enabled = True
    quota = QuotaService(InMemoryQuotaStore(), platform_daily_token_limit=1000000)
    owner = str(uuid4())
    previous = quota.reserve_tokens(user_id=owner, tokens=25283)
    quota.settle_tokens(previous.id, 25283)

    async def rejected(*args, **kwargs):
        def respond(request):
            return httpx.Response(200, json={'choices': [{'message': {'content': '{}'}}],
                'usage': {'prompt_tokens': 9000, 'completion_tokens': 500, 'total_tokens': 9500}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            wire = DeepSeekProvider(api_key='fixture', client=client)
            for _ in range(2):
                await wire._request({'messages': []})
        raise ContentReviewRequired([])

    provider.compose_grounded_answer = rejected
    pipeline, _ = make_pipeline(tmp_path, provider=provider)
    app = registered_app(pipeline, quota=quota)
    app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal(owner, 'session', 'user')
    with TestClient(app) as client:
        for attempt in range(1, 4):
            response = client.post('/api/consult', json={'message': '房东不退押金怎么办？'})
            assert response.status_code == 422, response.text
            assert response.json()['detail']['code'] == 'content_review_required'
            status = quota.registered_status(owner)
            assert status.used_tokens == 25283 + max(0, attempt * 19000 - 50000)
            assert status.reserved_tokens == 0
            assert quota.platform_remaining_tokens() == 1000000 - 25283 - attempt * 19000


def check_credit_concurrency(quota):
    user = str(uuid4())
    before = quota.platform_remaining_tokens()
    attempts = []
    for _ in range(3):
        reservation = quota.reserve_tokens(user_id=user, tokens=25000)
        quota.settle_tokens(reservation.id, 20000)
        attempts.append(reservation.id)
    with ThreadPoolExecutor(max_workers=5) as pool:
        refunds = list(pool.map(lambda i: quota.credit_failed_attempts(user, [i]), attempts * 3))
    assert sum(refunds) == 50000
    assert quota.registered_status(user).used_tokens == 10000
    assert quota.platform_remaining_tokens() == before - 60000


def test_credit_replay_and_concurrent_cap():
    check_credit_concurrency(QuotaService(InMemoryQuotaStore(), platform_daily_token_limit=1000000))
