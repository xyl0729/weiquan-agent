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
