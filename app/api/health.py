from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
import sqlite3
import threading
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.agent.errors import InvalidProviderError
from app.config import Settings
from app.db.engine import (
    SUPPORTED_DATABASE_REVISIONS,
    probe_database,
)
from app.providers.qwen import QWEN_PLATFORM_MODELS
from app.db.session import SessionStore
from app.deps import (
    get_active_settings,
    get_provider_health_service,
    get_quota_service,
)
from app.health.drain import get_drain_controller, is_draining
from app.health.service import ProviderHealthService
from app.health.system import disk_capacity, temp_directory_ready
from app.jurisdiction.rules import JurisdictionRegistry
from app.playbooks.registry import PlaybookRegistry
from app.rendering.renderer import PlanRenderer
from app.retrieval.database import connect_database, get_metadata
from app.observability.metrics import (
    OperationalMetrics,
    attachment_temp_snapshot,
)


router = APIRouter(tags=["health"])

_STATIC_CHECK_LOCK = threading.Lock()
_STATIC_CHECK_CACHE: dict[tuple[object, ...], str] = {}
_STATIC_CHECK_CACHE_MAX = 64


def clear_readiness_cache() -> None:
    with _STATIC_CHECK_LOCK:
        _STATIC_CHECK_CACHE.clear()


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/ready")
def ready(
    request: Request,
    settings: Settings = Depends(get_active_settings),
) -> JSONResponse:
    if is_draining(request):
        controller = get_drain_controller(request.app)
        return JSONResponse(
            status_code=503,
            content={
                "status": "draining",
                "checks": {"lifecycle": "draining"},
            },
            headers={"Retry-After": str(controller.retry_after_seconds)},
        )
    checks = _readiness_checks(request, settings)
    is_ready = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if is_ready else 503,
        content={
            "status": "ready" if is_ready else "not_ready",
            "checks": checks,
        },
    )


_KNOWN_HEALTH_PROVIDERS = frozenset(
    {"deepseek", "qwen", *QWEN_PLATFORM_MODELS, "zhipu"}
)


def _provider_status_payload(
    health_service: ProviderHealthService,
    provider_id: str,
) -> dict[str, Any]:
    state = health_service.status(provider_id)
    return {
        "provider": provider_id,
        "status": state.status,
        "last_result_at": (
            state.last_result_at.isoformat()
            if state.last_result_at is not None
            else None
        ),
        "updated_at": state.updated_at.isoformat(),
    }


@router.get("/api/providers/deepseek/status")
def deepseek_status(
    health_service: ProviderHealthService = Depends(
        get_provider_health_service
    ),
) -> dict[str, Any]:
    return _provider_status_payload(health_service, "deepseek")


@router.get("/api/providers/{provider_id}/status")
def provider_status(
    provider_id: str,
    settings: Settings = Depends(get_active_settings),
    health_service: ProviderHealthService = Depends(
        get_provider_health_service
    ),
) -> dict[str, Any]:
    normalized = provider_id.strip()
    if normalized not in _KNOWN_HEALTH_PROVIDERS or not settings.platform_provider_allowed(normalized):
        raise InvalidProviderError()
    return _provider_status_payload(health_service, normalized)


@router.get("/health")
def health(
    request: Request,
    settings: Settings = Depends(get_active_settings),
    health_service: ProviderHealthService = Depends(
        get_provider_health_service
    ),
) -> dict[str, Any]:
    checks = _readiness_checks(request, settings)
    active_provider: str | None = None
    if settings.llm_provider == "fake":
        checks["provider"] = "offline"
    else:
        active_provider = _health_provider_name(settings.llm_provider)
        state = health_service.status(active_provider)
        if state.status == "unknown" and active_provider in QWEN_PLATFORM_MODELS:
            gateway_state = health_service.status("qwen")
            if gateway_state.status != "unknown":
                state = gateway_state
        checks["provider"] = state.status

    pipeline = getattr(
        request.app.state,
        "consultation_pipeline",
        None,
    )
    controls_by_provider = getattr(
        pipeline,
        "usage_controls_by_provider",
        None,
    )
    controls = None
    if isinstance(controls_by_provider, Mapping):
        if active_provider is not None:
            controls = controls_by_provider.get(active_provider)
            if controls is None and active_provider in QWEN_PLATFORM_MODELS:
                controls = controls_by_provider.get("qwen")
        if controls is None:
            controls = controls_by_provider.get("deepseek")
    if controls is None:
        controls = getattr(pipeline, "usage_controls", None)
    if controls is not None and controls.enabled:
        checks["daily_spend_circuit"] = (
            "tripped"
            if controls.circuit.is_tripped()
            else "available"
        )
    else:
        checks["daily_spend_circuit"] = "inactive"

    if settings.deployment_mode == "production":
        budget = "unavailable"
        if checks["session_database"] == "ok":
            remaining = get_quota_service(request).platform_remaining_tokens()
            budget = "tripped" if remaining == 0 else "available"
        checks["platform_token_budget"] = budget
        if settings.platform_max_usd_per_million_tokens is not None:
            checks["daily_spend_circuit"] = budget

    checks["ocr"] = (
        "ok"
        if getattr(request.app.state, "ocr_ready", False)
        else "unavailable"
    )
    if is_draining(request):
        checks["lifecycle"] = "draining"
    required = {
        key: value
        for key, value in checks.items()
        if key
        not in {
            "provider",
            "daily_spend_circuit",
            "platform_token_budget",
            "ocr",
        }
    }
    return {
        "status": (
            "ok"
            if all(value == "ok" for value in required.values())
            else "degraded"
        ),
        "checks": checks,
    }


@router.get("/internal/metrics", include_in_schema=False)
def internal_metrics(
    request: Request,
    settings: Settings = Depends(get_active_settings),
    health_service: ProviderHealthService = Depends(
        get_provider_health_service
    ),
) -> dict[str, Any]:
    operational = getattr(
        request.app.state,
        "operational_metrics",
        None,
    )
    if not isinstance(operational, OperationalMetrics):
        operational = OperationalMetrics()
        request.app.state.operational_metrics = operational

    queues: dict[str, dict[str, int | str]] = {}
    executor_names: list[str] = ["ocr", "deepseek"]
    state_dict = getattr(request.app.state, "_state", None)
    if isinstance(state_dict, Mapping):
        for attr_name in sorted(state_dict):
            if attr_name.endswith("_executor"):
                queue_name = attr_name.removesuffix("_executor")
                if queue_name and queue_name not in executor_names:
                    executor_names.append(queue_name)

    for name in executor_names:
        executor = getattr(
            request.app.state,
            f"{name}_executor",
            None,
        )
        snapshot = getattr(executor, "snapshot", lambda: None)()
        if snapshot is not None:
            queues[name] = {
                "name": snapshot.name,
                "running": snapshot.running,
                "waiting": snapshot.waiting,
                "max_concurrency": snapshot.max_concurrency,
                "max_waiting": snapshot.max_waiting,
            }

    provider_names = _configured_health_providers(request, settings)
    providers: dict[str, dict[str, Any]] = {
        name: _provider_health_snapshot(health_service, name)
        for name in provider_names
    }
    primary_provider_name = (
        settings.llm_provider
        if settings.llm_provider != "fake"
        else provider_names[0]
    )
    provider = dict(
        providers.get(primary_provider_name)
        or _provider_health_snapshot(health_service, primary_provider_name)
    )

    return {
        "queue": queues,
        "provider": provider,
        "providers": providers,
        "consult_stream": operational.snapshot("consult_stream").to_dict(),
        "mail": operational.snapshot("mail").to_dict(),
        "captcha": operational.snapshot("captcha").to_dict(),
        "attachment": attachment_temp_snapshot(
            settings.attachment_temp_path
        ).to_dict(),
    }


def _health_provider_name(provider_id: str) -> str:
    return provider_id.strip()


def _configured_health_providers(
    request: Request,
    settings: Settings,
) -> list[str]:
    names: list[str] = []

    def add(name: str) -> None:
        normalized = name.strip()
        if (normalized and normalized != "fake" and normalized not in names
                and settings.platform_provider_allowed(normalized)):
            names.append(normalized)

    if settings.llm_provider != "fake":
        add(settings.llm_provider)
    if settings.deepseek_api_key is not None:
        add("deepseek")
    if settings.qwen_api_key is not None:
        add("qwen")
        for provider_id in QWEN_PLATFORM_MODELS:
            add(provider_id)
    if settings.zhipu_api_key is not None:
        add("zhipu")

    pipeline = getattr(request.app.state, "consultation_pipeline", None)
    resolver = getattr(pipeline, "provider_resolver", None)
    catalog = getattr(resolver, "catalog", None)
    for entry in getattr(catalog, "entries", ()):
        if getattr(entry, "available", False) and not getattr(entry, "offline", False):
            add(str(entry.id))

    if not names:
        names.append("deepseek")
    return names


def _provider_health_snapshot(
    health_service: ProviderHealthService,
    provider_name: str,
) -> dict[str, Any]:
    try:
        provider_state = health_service.status(provider_name)
        return {
            "name": provider_name,
            "status": provider_state.status,
            "sample_count": provider_state.sample_count,
            "failure_count": provider_state.failure_count,
            "last_result_at": (
                provider_state.last_result_at.isoformat()
                if provider_state.last_result_at is not None
                else None
            ),
        }
    except Exception:
        return {
            "name": provider_name,
            "status": "unavailable",
            "sample_count": 0,
            "failure_count": 0,
            "last_result_at": None,
        }


def _file_fingerprint(path: Path) -> tuple[str, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def _dir_fingerprint(
    directory: Path,
    *,
    pattern: str | None = None,
) -> tuple[str, tuple[tuple[str, int, int], ...]] | None:
    try:
        entries = (
            directory.glob(pattern)
            if pattern is not None
            else directory.iterdir()
        )
        items: list[tuple[str, int, int]] = []
        for entry in sorted(entries, key=lambda p: p.name):
            if entry.is_file():
                st = entry.stat()
                items.append((entry.name, st.st_mtime_ns, st.st_size))
    except OSError:
        return None
    return (str(directory), tuple(items))


def _cached_static_check(
    cache_key: tuple[object, ...],
    evaluator: Callable[[], str],
) -> str:
    with _STATIC_CHECK_LOCK:
        cached = _STATIC_CHECK_CACHE.get(cache_key)
    if cached is not None:
        return cached
    value = evaluator()
    with _STATIC_CHECK_LOCK:
        if len(_STATIC_CHECK_CACHE) >= _STATIC_CHECK_CACHE_MAX:
            _STATIC_CHECK_CACHE.clear()
        _STATIC_CHECK_CACHE[cache_key] = value
    return value


def _readiness_checks(
    request: Request,
    settings: Settings,
) -> dict[str, str]:
    checks: dict[str, str] = {}
    try:
        if settings.deployment_mode == "production":
            engine = getattr(request.app.state, "database_engine", None)
            if engine is None:
                from app.db.engine import create_database_engine

                engine = create_database_engine(settings)
                request.app.state.database_engine = engine
            probe_database(
                engine,
                supported_revisions=set(SUPPORTED_DATABASE_REVISIONS),
            )
        else:
            store = SessionStore(
                settings.database_path,
                ttl_hours=settings.session_ttl_hours,
            )
            store.initialize()
        checks["session_database"] = "ok"
    except Exception:
        checks["session_database"] = "unavailable"

    statute_fp = _file_fingerprint(settings.statute_database_path)

    def _check_statute_database() -> str:
        try:
            connection = connect_database(settings.statute_database_path)
            try:
                metadata = get_metadata(connection)
            finally:
                connection.close()
            return (
                "ok"
                if metadata.get("placeholder_data") == "false"
                else "unverified"
            )
        except Exception:
            return "unavailable"

    checks["statute_database"] = _cached_static_check(
        (
            "statute_database",
            str(settings.statute_database_path),
            statute_fp,
            id(connect_database),
            id(get_metadata),
        ),
        _check_statute_database,
    )

    if settings.law_library_db_path is not None:
        law_lib_path = settings.law_library_database_path
        law_lib_fp = _file_fingerprint(law_lib_path)

        def _check_law_library() -> str:
            try:
                connection = sqlite3.connect(
                    law_lib_path.as_uri() + "?mode=ro",
                    uri=True,
                )
                try:
                    metadata = dict(
                        connection.execute("SELECT key,value FROM metadata")
                    )
                    count = connection.execute(
                        "SELECT count(*) FROM statutes"
                    ).fetchone()[0]
                finally:
                    connection.close()
                return (
                    "ok"
                    if count > 0
                    and metadata.get("placeholder_data") == "false"
                    and metadata.get("verification_mode") == "machine_verified"
                    else "unverified"
                )
            except Exception:
                return "unavailable"

        checks["law_library"] = _cached_static_check(
            ("law_library", str(law_lib_path), law_lib_fp),
            _check_law_library,
        )

    playbooks_fp = _dir_fingerprint(settings.playbooks_path, pattern="*.yaml")

    def _check_playbooks() -> str:
        try:
            registry = PlaybookRegistry.from_directory(settings.playbooks_path)
            registry.verify_references(settings.statute_database_path)
            return "ok"
        except Exception:
            return "invalid"

    checks["playbooks"] = _cached_static_check(
        (
            "playbooks",
            str(settings.playbooks_path),
            playbooks_fp,
            statute_fp,
            id(PlaybookRegistry),
        ),
        _check_playbooks,
    )

    jurisdiction_fp = _file_fingerprint(settings.jurisdiction_path)

    def _check_jurisdiction() -> str:
        try:
            JurisdictionRegistry.from_path(settings.jurisdiction_path)
            return "ok"
        except Exception:
            return "invalid"

    checks["jurisdiction"] = _cached_static_check(
        (
            "jurisdiction",
            str(settings.jurisdiction_path),
            jurisdiction_fp,
            id(JurisdictionRegistry),
        ),
        _check_jurisdiction,
    )

    templates_fp = _dir_fingerprint(settings.templates_path)

    def _check_templates() -> str:
        try:
            PlanRenderer(settings.templates_path)
            return "ok"
        except Exception:
            return "invalid"

    checks["templates"] = _cached_static_check(
        (
            "templates",
            str(settings.templates_path),
            templates_fp,
            id(PlanRenderer),
        ),
        _check_templates,
    )

    checks["temporary_storage"] = (
        "ok" if temp_directory_ready(settings) else "unavailable"
    )
    if settings.deployment_mode != "production":
        checks["disk"] = "ok"
    else:
        try:
            checks["disk"] = (
                "ok" if disk_capacity(settings).available else "full"
            )
        except OSError:
            checks["disk"] = "unavailable"
    return checks
