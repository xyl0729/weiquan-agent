"""Deployment checks must report real configuration without leaking credentials."""
import json
import os
import subprocess
import sys
from pathlib import Path

from app.config import Settings
from tests.test_config import production_values


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_platform_providers.py"


def invoke(*args, env=None, cwd=None):
    # Controlled environment: never load a developer or deployment .env.
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {"PATH", "SYSTEMROOT", "TEMP", "TMP", "PYTHONPATH"}}
    environment.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or ROOT,
                          env=environment, text=True, capture_output=True, check=False)


def test_production_report_keeps_both_providers_and_qwen_default_secret_free(tmp_path):
    from scripts.check_platform_providers import build_report

    values = production_values(tmp_path)
    values.update(llm_provider="qwen", qwen_api_key="qwen-secret-sentinel")
    settings = Settings(**values)
    report = build_report(settings, required_providers=("deepseek", "qwen"))
    assert report["ready"] is True
    assert report["default_provider_id"] == "qwen"
    assert {p['id'] for p in report['providers']} == {'deepseek', 'qwen', 'qwen_flash', 'qwen_glm', 'qwen_kimi'}
    assert all(p['available'] for p in report['providers'])
    assert [p['id'] for p in report['providers'] if p['is_default']] == ['qwen']
    assert report["providers"][1]["model"] == "qwen3.8-27b"
    encoded = json.dumps(report)
    for secret in ("qwen-secret-sentinel", "deepseek-secret-value", "database-secret",
                   "aliyun-access-key-secret", "session-secret-value"):
        assert secret not in encoded


def test_required_qwen_missing_fails_with_actionable_server_env_hint(tmp_path):
    # A nearby .env must not turn an unconfigured process into a false success.
    (tmp_path / ".env").write_text("QWEN_API_KEY=must-not-load\n", encoding="utf-8")
    result = invoke("--require", "qwen", env={"DEEPSEEK_API_KEY": "ds-sentinel"}, cwd=tmp_path)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["ready"] is False
    assert report["errors"][0]["code"] == "required_provider_unconfigured"
    assert "QWEN_API_KEY" in report["errors"][0]["hint"]
    assert "ds-sentinel" not in result.stdout + result.stderr


def test_cli_uses_process_keys_without_network_or_dotenv(tmp_path):
    (tmp_path / ".env").write_text("LLM_PROVIDER=invalid-from-dotenv\n", encoding="utf-8")
    result = invoke("--require", "deepseek", "--require", "qwen", cwd=tmp_path, env={
        "LLM_PROVIDER": "qwen", "QWEN_API_KEY": "qwen-cli-sentinel",
        "DEEPSEEK_API_KEY": "ds-cli-sentinel"})
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["ready"] is True
    assert report["default_provider_id"] == "qwen"
    assert report["network_checked"] is False
    assert "qwen-cli-sentinel" not in result.stdout + result.stderr
    assert "ds-cli-sentinel" not in result.stdout + result.stderr


def test_invalid_settings_errors_do_not_echo_input_or_url_credentials():
    result = invoke("--require", "qwen", env={
        "QWEN_API_KEY": "invalid-settings-key-sentinel",
        "QWEN_BASE_URL": "https://user:url-password-sentinel@example.test/v1"})
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["ready"] is False
    assert report["errors"][0]["code"] == "invalid_settings"
    assert "qwen_base_url" in report["errors"][0]["fields"]
    assert "sentinel" not in result.stdout + result.stderr


def test_production_validation_remains_enforced_without_leaking_secrets():
    result = invoke("--require", "qwen", env={
        "DEPLOYMENT_MODE": "production", "LLM_PROVIDER": "qwen",
        "QWEN_API_KEY": "production-key-sentinel"})
    assert result.returncode == 2
    assert json.loads(result.stdout)["errors"][0]["code"] == "invalid_settings"
    assert "production-key-sentinel" not in result.stdout + result.stderr
