from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from app.api.regeneration import router
from app.agent.errors import SafeApplicationError
from app.api.errors import safe_error_detail, safe_error_status
from fastapi.responses import JSONResponse
from app.auth.dependencies import get_auth_service
from app.deps import get_active_settings, get_consultation_pipeline, get_quota_service
from app.config import Settings
from tests.test_pipeline import make_pipeline, run
from tests.test_regeneration_service import MESSAGE
from app.providers.fake import FakeProvider
from app.agent.errors import ProviderError


@pytest.mark.parametrize('limit', [100000, 2600])
def test_account_regeneration_uses_daily_token_quota_and_preserves_failed_original(tmp_path, limit):
    import httpx
    from types import SimpleNamespace
    from app.auth.dependencies import require_write_principal
    from app.auth.principal import RegisteredPrincipal
    from app.providers.deepseek import DeepSeekProvider
    from app.limits.reservations import QuotaService, InMemoryQuotaStore
    owner = '11111111-1111-4111-8111-111111111111'
    pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider(composition_error=ProviderError('provider_timeout')))
    first = run(pipeline.consult(message=MESSAGE, jurisdiction='CN', owner_id=owner))
    provider = FakeProvider()
    original = provider.compose_grounded_answer
    sent = []
    def respond(request):
        sent.append(request)
        return httpx.Response(200, json={'choices':[{'message':{'content':'{}'}}],
            'usage':{'prompt_tokens':300,'completion_tokens':200,'total_tokens':500}})
    async def compose(*args, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            wire = DeepSeekProvider(api_key='synthetic', client=client, max_retries=0)
            for _ in range(2):
                await wire._request({'messages':[], 'max_tokens':128})
        return await original(*args, **kwargs)
    provider.compose_grounded_answer = compose
    pipeline.provider = provider
    client = client_for(pipeline)
    quota = QuotaService(InMemoryQuotaStore(), registered_daily_token_limit=limit, platform_daily_token_limit=1000000)
    client.app.dependency_overrides[require_write_principal] = lambda: RegisteredPrincipal(owner, 'session', 'user')
    client.app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(requires_privacy_acceptance=lambda **kw:False)
    client.app.dependency_overrides[get_quota_service] = lambda: quota
    response = client.post(f'/api/sessions/{first.session_id}/turns/{first.turn_id}/regenerate')
    assert response.status_code == (200 if limit == 100000 else 429), response.text
    assert quota.registered_status(owner).used_tokens == (1000 if limit == 100000 else 0)
    assert quota.platform_remaining_tokens() == (999000 if limit == 100000 else 999500)
    if limit == 2600:
        assert response.json()['detail']['code'] == 'daily_token_quota_exceeded'
        assert pipeline.store.list_turns(first.session_id, owner_id=owner)[0].response['degraded']


def client_for(pipeline, mode="local"):
    app = FastAPI()
    settings = pipeline.settings.model_copy(update={"deployment_mode": mode})
    app.state.settings = settings
    app.dependency_overrides[get_active_settings] = lambda: settings
    app.dependency_overrides[get_consultation_pipeline] = lambda: pipeline
    class Auth:
        def authenticate(self, token):
            from app.auth.errors import AuthenticationFailedError
            raise AuthenticationFailedError()
    app.dependency_overrides[get_auth_service] = lambda: Auth()
    # Any unexpected quota call fails the test: regeneration never reserves/consumes.
    app.dependency_overrides[get_quota_service] = lambda: object()
    @app.exception_handler(SafeApplicationError)
    async def safe_error(request, exc):
        return JSONResponse(safe_error_detail(exc.code, exc.safe_message), status_code=safe_error_status(exc))
    app.include_router(router)
    return TestClient(app)


def test_endpoint_same_id_no_quota_charge_and_repeat_conflict(tmp_path):
    pipeline, store = make_pipeline(tmp_path, provider=FakeProvider(composition_error=ProviderError("provider_timeout")))
    first = run(pipeline.consult(message=MESSAGE, jurisdiction="CN"))
    pipeline.provider = FakeProvider()
    client = client_for(pipeline)
    url = f"/api/sessions/{first.session_id}/turns/{first.turn_id}/regenerate"
    response = client.post(url)
    assert response.status_code == 200, response.text
    assert response.json()["turn_id"] == first.turn_id
    assert response.json()["degraded"] is False
    assert client.post(url).status_code == 409
    assert len(store.list_turns(first.session_id)) == 1


def test_trial_cookie_does_not_authorize_regeneration(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    client = client_for(pipeline, "test")
    response = client.post("/api/sessions/00000000-0000-4000-8000-000000000001/turns/00000000-0000-4000-8000-000000000002/regenerate",
        cookies={"trial_identity": "not-a-registered-session"})
    assert response.status_code == 401
