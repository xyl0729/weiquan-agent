from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.schemas import RuntimeConfigResponse
from app.config import Settings
from app.main import create_app


@pytest.mark.parametrize(
    ("deployment_mode", "identity_mode", "anonymous_trial_enabled"),
    [
        ("local", "local_full_test", True),
        ("test", "account", False),
        ("production", "account", False),
    ],
)
def test_runtime_config_uses_server_deployment_mode(
    deployment_mode: str,
    identity_mode: str,
    anonymous_trial_enabled: bool,
) -> None:
    settings = Settings(_env_file=None).model_copy(
        update={"deployment_mode": deployment_mode}
    )
    client = TestClient(create_app(settings))

    response = client.get("/api/runtime-config")

    assert response.status_code == 200
    assert response.json() == {
        "identity_mode": identity_mode,
        "anonymous_trial_enabled": anonymous_trial_enabled,
    }


def test_runtime_config_response_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        RuntimeConfigResponse.model_validate(
            {
                "identity_mode": "local_full_test",
                "deployment_mode": "local",
            }
        )

def test_opt_in_runtime_limits_match_actual_configuration_without_secrets():
    client = TestClient(create_app(Settings(_env_file=None, max_message_length=650, trial_max_message_length=350)))
    response=client.get('/api/runtime-config?include_limits=true')
    assert response.status_code == 200
    assert response.json() == {
        'identity_mode': 'local_full_test',
        'anonymous_trial_enabled': True,
        'max_message_length': 650,
        'trial_max_message_length': 350,
    }
