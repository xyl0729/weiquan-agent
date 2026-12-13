"""Tests for multi-provider health reporting on /internal/metrics and /health."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.deps import initialize_execution_dependencies
from app.main import create_app
from tests.test_pipeline import make_pipeline


def _degrade_provider(health_service, provider: str, model: str) -> None:
    base = datetime.now(UTC) - timedelta(minutes=3)
    for minute in range(3):
        health_service.record(
            provider=provider,
            model=model,
            outcome="timeout",
            duration_ms=500,
            occurred_at=base + timedelta(minutes=minute),
        )


def _healthy_provider(health_service, provider: str, model: str) -> None:
    base = datetime.now(UTC) - timedelta(minutes=3)
    for minute in range(3):
        health_service.record(
            provider=provider,
            model=model,
            outcome="success",
            duration_ms=120,
            occurred_at=base + timedelta(minutes=minute),
        )


def test_internal_metrics_reports_active_qwen_and_all_configured_providers(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(
        update={
            "llm_provider": "qwen",
            "qwen_api_key": "sk-qwen-test-key",
            "deepseek_api_key": "sk-deepseek-test-key",
            "zhipu_api_key": "sk-zhipu-test-key",
        }
    )
    application = create_app(settings, pipeline=pipeline)
    _, _, health_service = initialize_execution_dependencies(application)
    _degrade_provider(health_service, "qwen", "qwen3.8-27b")
    _healthy_provider(health_service, "deepseek", "deepseek-flash")

    client = TestClient(application)
    metrics = client.get("/internal/metrics").json()

    assert metrics["provider"]["name"] == "qwen"
    assert metrics["provider"]["status"] == "degraded"
    assert metrics["provider"]["failure_count"] == 3
    assert set(metrics["providers"]) == {
        "qwen",
        "qwen_flash",
        "qwen_glm",
        "qwen_kimi",
        "deepseek",
        "zhipu",
    }
    assert metrics["providers"]["qwen"]["status"] == "degraded"
    assert metrics["providers"]["qwen_flash"]["status"] == "unknown"
    assert metrics["providers"]["deepseek"]["status"] == "healthy"
    assert metrics["providers"]["zhipu"]["status"] == "unknown"

    health = client.get("/health").json()
    assert health["checks"]["provider"] == "degraded"


def test_internal_metrics_keeps_distinct_qwen_platform_catalog_ids(
    tmp_path: Path,
) -> None:
    pipeline, _ = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(
        update={
            "llm_provider": "qwen_flash",
            "qwen_api_key": "sk-qwen-test-key",
            "deepseek_api_key": "sk-deepseek-test-key",
        }
    )
    application = create_app(settings, pipeline=pipeline)
    _, _, health_service = initialize_execution_dependencies(application)
    _healthy_provider(health_service, "qwen", "qwen3.8-27b")
    _degrade_provider(health_service, "qwen_flash", "qwen3.8-flash")
    _healthy_provider(health_service, "deepseek", "deepseek-flash")

    client = TestClient(application)
    metrics = client.get("/internal/metrics").json()

    assert metrics["provider"]["name"] == "qwen_flash"
    assert metrics["provider"]["status"] == "degraded"
    assert set(metrics["providers"]) == {
        "qwen_flash",
        "deepseek",
        "qwen",
        "qwen_glm",
        "qwen_kimi",
    }
    assert metrics["providers"]["qwen_flash"]["status"] == "degraded"
    assert metrics["providers"]["qwen"]["status"] == "healthy"
    assert metrics["providers"]["deepseek"]["status"] == "healthy"

    health = client.get("/health").json()
    assert health["checks"]["provider"] == "degraded"

    flash_status = client.get("/api/providers/qwen_flash/status")
    assert flash_status.status_code == 200
    assert flash_status.json()["provider"] == "qwen_flash"
    assert flash_status.json()["status"] == "degraded"

    deepseek_status = client.get("/api/providers/deepseek/status")
    assert deepseek_status.status_code == 200
    assert deepseek_status.json()["provider"] == "deepseek"
    assert deepseek_status.json()["status"] == "healthy"

    invalid_status = client.get("/api/providers/nonexistent/status")
    assert invalid_status.status_code == 422
    assert invalid_status.json()["detail"]["code"] == "invalid_provider"
