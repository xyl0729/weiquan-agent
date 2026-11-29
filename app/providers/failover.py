"""Active provider circuit-breaker and multi-provider automatic failover."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
import logging
import threading
from time import monotonic
from typing import Any, TypeVar

from app.agent.errors import ProviderError, ProviderOutputError
from app.agent.grounding import GroundedAnswerComposition, GroundingPacket
from app.agent.models import (
    CaseContinuationContext,
    CaseContinuationResult,
    ExtractionResult,
    PolishingDraft,
)
from app.attachments.models import AttachmentEvidenceContext
from app.health.service import ProviderHealthService
from app.observability.request_context import current_request_id
from app.providers.base import LLMProvider
from app.providers.content_review import ContentReviewUnavailable
from app.providers.deepseek import _active_provider_deadline
from app.providers.document_drafting import DocumentComposition, DocumentDraftPacket
from app.providers.material_analysis import (
    MaterialAnalysisComposition,
    MaterialAnalysisPacket,
)
from app.providers.material_crosscheck import (
    CrossCheckComposition,
    CrossCheckPacket,
)
from app.providers.practical_skills import SkillComposition, SkillPacket


T = TypeVar("T")

# Shared by generation and review. Validation, rejected credentials,
# and content-review verdicts must propagate without trying another model.
FAILOVER_ERROR_CODES: frozenset[str] = frozenset(
    {
        "provider_rate_limited",
        "provider_timeout",
        "provider_network",
        "provider_server_error",
        "provider_busy",
    }
)

_REVIEWED_OPERATIONS: frozenset[str] = frozenset(
    {
        "compose_grounded_answer",
        "analyze_skill",
        "crosscheck_materials",
        "analyze_materials",
        "generate_document",
    }
)

_LOGGER = logging.getLogger("weiquan.provider")


def is_failover_error(error: ProviderError) -> bool:
    if type(error) is ContentReviewUnavailable and isinstance(error.__cause__, ProviderError):
        # Preserve the public review error while classifying the upstream cause.
        return error.__cause__.code in FAILOVER_ERROR_CODES
    return error.code in FAILOVER_ERROR_CODES


class FailoverProvider:
    """Wrap a primary LLMProvider with circuit-breaking and ordered fallback."""

    def __init__(
        self,
        *,
        primary: LLMProvider,
        primary_id: str | None = None,
        fallbacks: Sequence[tuple[str, LLMProvider]] = (),
        health_service: ProviderHealthService | None = None,
        circuit_half_open_seconds: int = 60,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if circuit_half_open_seconds <= 0:
            raise ValueError("熔断半开窗口必须大于零")
        resolved_primary_id = (
            primary_id
            or getattr(primary, "health_key", None)
            or primary.name
        )
        chain: list[tuple[str, LLMProvider]] = [(resolved_primary_id, primary)]
        seen_ids = {resolved_primary_id}
        for fallback_id, provider in fallbacks:
            normalized = fallback_id.strip()
            if not normalized or normalized in seen_ids:
                continue
            seen_ids.add(normalized)
            chain.append((normalized, provider))

        self.primary = primary
        self.primary_id = resolved_primary_id
        self.provider_chain: tuple[tuple[str, LLMProvider], ...] = tuple(chain)
        self._health_service = health_service
        self._half_open_seconds = int(circuit_half_open_seconds)
        if now is not None:
            self._now = now
        elif health_service is not None and callable(
            getattr(health_service, "_now", None)
        ):
            self._now = health_service._now
        else:
            self._now = lambda: datetime.now(UTC)
        self._probe_lock = threading.Lock()
        self._last_probe_at: dict[str, datetime] = {}

    @property
    def name(self) -> str:
        return self.primary.name

    @property
    def model(self) -> str:
        return self.primary.model

    @property
    def health_key(self) -> str:
        return getattr(self.primary, "health_key", self.primary_id)

    @property
    def content_review_enabled(self) -> bool:
        return bool(getattr(self.primary, "content_review_enabled", False))

    @property
    def reviewer_provider(self) -> Any:
        return getattr(self.primary, "reviewer_provider", None)

    async def analyze_skill(
        self,
        packet: SkillPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> SkillComposition:
        return await self._call_with_failover(
            "analyze_skill",
            lambda provider, remaining: provider.analyze_skill(
                packet,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def crosscheck_materials(
        self,
        packet: CrossCheckPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> CrossCheckComposition:
        return await self._call_with_failover(
            "crosscheck_materials",
            lambda provider, remaining: provider.crosscheck_materials(
                packet,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def analyze_materials(
        self,
        packet: MaterialAnalysisPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> MaterialAnalysisComposition:
        return await self._call_with_failover(
            "analyze_materials",
            lambda provider, remaining: provider.analyze_materials(
                packet,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def generate_document(
        self,
        packet: DocumentDraftPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> DocumentComposition:
        return await self._call_with_failover(
            "generate_document",
            lambda provider, remaining: provider.generate_document(
                packet,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def extract_facts(
        self,
        message: str,
        context: dict[str, object],
        evidence: tuple[AttachmentEvidenceContext, ...] = (),
        *,
        timeout_seconds: float | None = None,
    ) -> ExtractionResult:
        return await self._call_with_failover(
            "extract_facts",
            lambda provider, remaining: provider.extract_facts(
                message,
                context,
                evidence,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def continue_case(
        self,
        message: str,
        context: CaseContinuationContext,
        evidence: tuple[AttachmentEvidenceContext, ...] = (),
        *,
        timeout_seconds: float | None = None,
    ) -> CaseContinuationResult:
        return await self._call_with_failover(
            "continue_case",
            lambda provider, remaining: provider.continue_case(
                message,
                context,
                evidence,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def compose_grounded_answer(
        self,
        packet: GroundingPacket,
        *,
        timeout_seconds: float | None = None,
    ) -> GroundedAnswerComposition:
        return await self._call_with_failover(
            "compose_grounded_answer",
            lambda provider, remaining: provider.compose_grounded_answer(
                packet,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def polish_text(
        self,
        draft: PolishingDraft,
        *,
        timeout_seconds: float | None = None,
    ) -> str:
        return await self._call_with_failover(
            "polish_text",
            lambda provider, remaining: provider.polish_text(
                draft,
                timeout_seconds=remaining,
            ),
            timeout_seconds=timeout_seconds,
        )

    async def _call_with_failover(
        self,
        operation_name: str,
        invoker: Callable[[LLMProvider, float | None], Any],
        *,
        timeout_seconds: float | None,
    ) -> T:
        ordered_candidates = await self._select_candidates(operation_name)
        started = monotonic()
        last_error: ProviderError | None = None

        for index, (provider_id, provider) in enumerate(ordered_candidates):
            remaining = timeout_seconds
            active_deadline = _active_provider_deadline.get()
            if index > 0:
                candidates_remaining: list[float] = []
                if timeout_seconds is not None:
                    candidates_remaining.append(timeout_seconds - (monotonic() - started))
                if active_deadline is not None:
                    candidates_remaining.append(active_deadline - monotonic())
                if candidates_remaining:
                    remaining = min(candidates_remaining)
                    needs_review = (
                        operation_name in _REVIEWED_OPERATIONS
                        and bool(getattr(provider, "content_review_enabled", False))
                    )
                    review_reserve = (
                        float(getattr(provider, "_review_budget_reserve", 0.0))
                        if needs_review
                        else 0.0
                    )
                    min_window = float(getattr(provider, "_min_attempt_window", 0.0))
                    required_budget = review_reserve + min_window
                    if remaining <= required_budget:
                        _LOGGER.warning(
                            "provider.failover_skipped_budget",
                            extra={
                                "request_id": current_request_id(),
                                "provider": provider_id,
                                "category": last_error.code if last_error is not None else "provider_timeout",
                            },
                        )
                        if last_error is not None:
                            raise last_error
                        raise ProviderError("provider_timeout", retryable=True)
            try:
                result = await invoker(provider, remaining)
                if operation_name in {"extract_facts", "continue_case", "compose_grounded_answer"}:
                    identity = (getattr(result, "provider", None), getattr(result, "model", None))
                    if identity != (provider.name, provider.model):
                        raise ProviderOutputError("模型身份元数据无效")
                return result
            except ProviderError as exc:
                last_error = exc
                has_next = index + 1 < len(ordered_candidates)
                if not has_next or not is_failover_error(exc):
                    raise
                next_provider_id = ordered_candidates[index + 1][0]
                _LOGGER.warning(
                    "provider.failover_retryable_error",
                    extra={
                        "request_id": current_request_id(),
                        "operation": operation_name,
                        "from_provider": provider_id,
                        "to_provider": next_provider_id,
                        "error_code": exc.code,
                    },
                )

        if last_error is not None:
            raise last_error
        raise ProviderError("provider_unavailable")

    async def _select_candidates(
        self,
        operation_name: str,
    ) -> list[tuple[str, LLMProvider]]:
        candidates = [
            (provider_id, provider)
            for provider_id, provider in self.provider_chain
            if provider is self.primary
            or not self.content_review_enabled
            or getattr(provider, "content_review_enabled", False)
        ]
        if self._health_service is None or len(candidates) == 1:
            return candidates

        now = self._current_utc()
        eligible: list[tuple[str, LLMProvider]] = []
        skipped: list[tuple[str, LLMProvider]] = []

        for provider_id, provider in candidates:
            health_key = getattr(provider, "health_key", provider_id)
            if await self._is_candidate_eligible(health_key, now=now):
                eligible.append((provider_id, provider))
            else:
                skipped.append((provider_id, provider))

        if eligible:
            if skipped and skipped[0][0] == self.primary_id:
                _LOGGER.warning(
                    "provider.failover_circuit_skip",
                    extra={
                        "request_id": current_request_id(),
                        "operation": operation_name,
                        "from_provider": self.primary_id,
                        "to_provider": eligible[0][0],
                        "reason": "circuit_open",
                    },
                )
            return eligible

        # All providers in the chain are degraded and within the open window.
        # Fall back to the full chain starting with the primary provider so we
        # never artificially block requests when no healthy backup exists.
        _LOGGER.warning(
            "provider.failover_all_degraded_fallback",
            extra={
                "request_id": current_request_id(),
                "operation": operation_name,
                "primary_provider": self.primary_id,
            },
        )
        return candidates

    async def _is_candidate_eligible(
        self,
        health_key: str,
        *,
        now: datetime,
    ) -> bool:
        assert self._health_service is not None
        try:
            state = await asyncio.to_thread(
                self._health_service.status,
                health_key,
                now=now,
            )
        except Exception:
            # Fail open on telemetry read errors so monitoring hiccups never
            # drop healthy traffic.
            return True

        if state.status != "degraded":
            with self._probe_lock:
                self._last_probe_at.pop(health_key, None)
            return True

        # A half-open probe already succeeded and recovery is underway.
        if state.consecutive_successes > 0 and state.consecutive_failures == 0:
            return True

        half_open_window = timedelta(seconds=self._half_open_seconds)
        reference_time = state.last_result_at or state.updated_at
        if now - reference_time < half_open_window:
            return False

        with self._probe_lock:
            last_probe = self._last_probe_at.get(health_key)
            if last_probe is not None and now - last_probe < half_open_window:
                return False
            self._last_probe_at[health_key] = now
        return True

    def _current_utc(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
