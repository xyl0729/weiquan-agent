"""Safety contract: these tests never contact a model."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[1]


def load_smoke():
    path = ROOT / "scripts/smoke_v2.py"
    assert path.exists(), "safe smoke runner has not been implemented"
    spec = importlib.util.spec_from_file_location("smoke_v2", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("args", [[], ["--dry-run"]])
def test_default_and_explicit_dry_run_never_construct_provider(args, monkeypatch, capsys):
    smoke = load_smoke()
    factory = Mock(side_effect=AssertionError("provider must not be constructed"))
    monkeypatch.setattr(smoke, "DeepSeekProvider", factory)
    monkeypatch.setattr(smoke, "Settings", lambda: SimpleNamespace(deepseek_api_key=SecretStr("secret-sentinel")))
    assert smoke.main(args) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["mode"] == "dry-run"
    assert "secret-sentinel" not in output
    factory.assert_not_called()


def test_live_without_key_blocks_before_provider(monkeypatch, capsys):
    smoke = load_smoke()
    factory = Mock(side_effect=AssertionError("no credential"))
    monkeypatch.setattr(smoke, "DeepSeekProvider", factory)
    monkeypatch.setattr(smoke, "Settings", lambda: SimpleNamespace(deepseek_api_key=None))
    assert smoke.main(["--live"]) == 2
    assert json.loads(capsys.readouterr().out)["blocker"] == "missing_credentials"
    factory.assert_not_called()


def test_configuration_exception_does_not_leak(monkeypatch, capsys):
    smoke = load_smoke()
    def broken():
        raise ValueError("secret-sentinel Authorization: Bearer unsafe")
    monkeypatch.setattr(smoke, "Settings", broken)
    assert smoke.main([]) == 2
    output = capsys.readouterr().out
    assert "secret-sentinel" not in output
    assert "Authorization" not in output
    assert json.loads(output)["blocker"] == "settings_invalid"


def test_degraded_is_never_success():
    smoke = load_smoke()
    assert not smoke.real_success(degraded=True, composed=True, provider_real=True, checks_ok=True)
    assert not smoke.real_success(degraded=False, composed=False, provider_real=True, checks_ok=True)
    assert not smoke.real_success(degraded=False, composed=True, provider_real=False, checks_ok=True)
    assert not smoke.real_success(degraded=False, composed=True, provider_real=True, checks_ok=False)
    assert smoke.real_success(degraded=False, composed=True, provider_real=True, checks_ok=True)


def test_error_summary_allowlists_instead_of_echoing_message():
    smoke = load_smoke()
    error = RuntimeError("secret-sentinel")
    error.category = "secret-sentinel"
    assert smoke.safe_error(error) == "internal_error"


def test_conflicting_modes_are_rejected():
    smoke = load_smoke()
    with pytest.raises(SystemExit):
        smoke.main(["--live", "--dry-run"])

def test_smoke_isolated_mode_allows_local_owner_without_production_identity():
    import ast
    from app.config import Settings
    smoke = load_smoke()
    tree = ast.parse(Path(smoke.__file__).read_text(encoding='utf-8-sig'))
    modes = [node.value for node in ast.walk(tree) if isinstance(node, ast.Dict)
             for key, node in zip(node.keys, node.values)
             if isinstance(key, ast.Constant) and key.value == 'deployment_mode' and isinstance(node, ast.Constant)]
    assert modes == ['local']
    assert Settings(_env_file=None, deployment_mode=modes[0]).deployment_mode == 'local'

def test_diagnostic_reports_only_allowlisted_validation_reason():
    smoke = load_smoke()
    outer = RuntimeError('secret-sentinel')
    outer.__cause__ = ValueError('成文结果增加了依据包之外的数字')
    assert smoke.validation_diagnostic(outer) == 'unapproved_number'
    outer.__cause__ = ValueError('secret-sentinel')
    assert smoke.validation_diagnostic(outer) == 'unclassified_validation'

def test_diagnostic_schema_reasons_do_not_include_model_input():
    from pydantic import BaseModel, Field, ValidationError
    class Payload(BaseModel):
        used_statute_ids: list[str] = Field(max_length=1)
    try:
        Payload(used_statute_ids=['secret-one', 'secret-two'])
    except ValidationError as exc:
        assert load_smoke().validation_diagnostic(exc) == 'schema_used_statute_ids_too_long'

def test_formaldehyde_smoke_expectation_matches_safety_routing():
    from tests.test_routing import make_registry, extraction
    from app.agent.routing import ScenarioRouter, SafetySignalGate
    smoke = load_smoke()
    _, message, expected_coverage, expected_turn = next(row for row in smoke.SCENARIOS if row[0] == 'formaldehyde')
    routed = ScenarioRouter(make_registry(), min_confidence=0.45).route(extraction('general_rental'), message=message)
    assert expected_coverage == routed.coverage.mode == 'unverified_guidance'
    assert expected_turn == 'unverified_guidance'
    assert 'urgent_medical' not in SafetySignalGate().detect(message)
    assert 'urgent_medical' in SafetySignalGate().detect('租房有甲醛异味，我现在呼吸困难，需要急救。')
