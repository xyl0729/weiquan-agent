"""Same-turn composition retry. Private state never enters public turn projections."""
from __future__ import annotations

import asyncio
from collections.abc import Sequence
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from app.agent.errors import ConsultationConflictError, RateLimitError
from app.agent.models import UsageInfo

PRIVATE_KEY = "_regeneration"
# More than the maximum 240s local consultation budget; crash recovery remains bounded.
CLAIM_TTL_SECONDS = 270
_REPLY_MAX_LENGTH = 1200
_PLAN_SUMMARY_MAX_LENGTH = 2000


class RegenerationConflict(ConsultationConflictError):
    pass


class RegenerationLimited(RateLimitError):
    pass


def public_response(value: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy({k: v for k, v in value.items() if k != PRIVATE_KEY})
    if len((value.get(PRIVATE_KEY) or {}).get('attempts', [])) >= 2:
        result['regeneration_available'] = False
    return result


def stored_response(response, snapshot):
    value = public_response(response)
    if snapshot is not None and value.get("degraded") is True:
        value[PRIVATE_KEY] = deepcopy(snapshot) | {"version": 1, "attempts": []}
    return value


def claim_state(value, *, token, now):
    state = value.get(PRIVATE_KEY)
    if (value.get("degraded") is not True or not any(value.get(k) for k in ("reply", "guidance", "plan"))
            or not isinstance(state, dict) or state.get("version") != 1
            or "packet" not in state or "draft" not in state):
        raise RegenerationConflict("This turn has no eligible frozen composition snapshot")
    attempts = state.get("attempts", [])
    if any(item["status"] == "started" and now - item["at"] < CLAIM_TTL_SECONDS
           for item in attempts):
        raise RegenerationConflict("本轮重新生成仍在处理中，请稍后查看结果。")
    if len(attempts) >= 2:
        raise RegenerationLimited("本轮重新生成次数已用完，请继续补充事实或发起新咨询。")
    if attempts and now - attempts[-1]["at"] < 30:
        raise RegenerationLimited("重新生成间隔过短，请稍后再试。")
    result = deepcopy(value)
    for attempt in result[PRIVATE_KEY]["attempts"]:
        if attempt["status"] == "started":
            attempt.update(status="abandoned", error="regeneration_interrupted")
    result[PRIVATE_KEY]["attempts"].append({"claim_id": token, "at": now, "status": "started"})
    return result


def finish_state(value, *, token, replacement, usage, error):
    result = deepcopy(value)
    state = result.get(PRIVATE_KEY) or {}
    attempts = state.get("attempts", [])
    if not attempts or attempts[-1]["claim_id"] != token or attempts[-1]["status"] != "started":
        raise RegenerationConflict("Regeneration token no longer owns this turn")
    attempts[-1].update(status="ok" if replacement is not None else "degraded", usage=deepcopy(usage), error=error)
    if replacement is not None:
        # Only composition text and its provenance can change. All legal fields stay frozen.
        old = immutable_response(public_response(value))
        if old != immutable_response(replacement):
            raise RegenerationConflict("Regeneration attempted to change immutable turn fields")
        result = deepcopy(replacement)
        result[PRIVATE_KEY] = state
    return result


def immutable_response(value):
    result = deepcopy(value)
    result.pop("degraded", None)
    result.pop("usage", None)
    result.pop("provider_error_code", None)
    result.pop("regeneration_available", None)
    for field, key in (("reply", "text"), ("guidance", "direct_answer"), ("plan", "summary")):
        if result.get(field):
            result[field].pop(key, None)
            if field in {'guidance', 'plan'}:
                guide = result[field].get('communication_guide')
                if isinstance(guide, dict):
                    guide.pop('message', None)
                if field == 'plan':
                    result[field].pop('communication_text', None)
                    result[field].pop('rendered_text', None)
    return result


def _compose_bounded_text(
    direct_reply: str,
    explanations: Sequence[str],
    *,
    max_length: int,
) -> str:
    """Keep direct_reply intact where possible and append only explanations that fit."""
    base = direct_reply.strip()
    if len(base) > max_length:
        base = base[:max_length].rstrip()
    parts = [base]
    current_length = len(base)
    for item in explanations:
        normalized = item.strip()
        if not normalized:
            continue
        if current_length + 2 + len(normalized) > max_length:
            break
        parts.append(normalized)
        current_length += 2 + len(normalized)
    return "\n\n".join(parts)


def _render_plan_text(pipeline: Any, replacement: dict[str, Any]) -> str | None:
    plan = replacement.get("plan")
    if not isinstance(plan, dict) or plan.get("rendered_text") is None:
        return None
    renderer = getattr(pipeline, "renderer", None)
    environment = getattr(renderer, "_environment", None)
    if environment is None:
        return plan.get("rendered_text")
    guide = plan.get("communication_guide")
    jurisdiction = plan.get("jurisdiction")
    if not isinstance(guide, dict) or not isinstance(jurisdiction, dict):
        return plan.get("rendered_text")
    plan_template = "consultation_plan.j2"
    scenario_id = replacement.get("scenario_id")
    registry = getattr(pipeline, "registry", None)
    if scenario_id and registry is not None:
        try:
            plan_template = registry.get(scenario_id).templates.plan
        except LookupError:
            plan_template = "consultation_plan.j2"
    raw_time_limit = plan.get("time_limit")
    time_limit_view = SimpleNamespace(**raw_time_limit) if isinstance(raw_time_limit, dict) else None
    citations_view = [
        SimpleNamespace(
            law_name=item.get("law_name", ""),
            article_no=item.get("article_no", ""),
            content=item.get("content", ""),
            effective_date=item.get("effective_date", ""),
            source_url=item.get("source_url", ""),
            applicability_notice=item.get("applicability_notice"),
        )
        for item in replacement.get("citations", [])
        if isinstance(item, dict)
    ]
    plan_view = SimpleNamespace(
        summary=plan.get("summary", ""),
        evidence_now=[
            SimpleNamespace(order=index, text=text)
            for index, text in enumerate(plan.get("evidence_now", []), start=1)
        ],
        time_limit=time_limit_view,
        citations=citations_view,
        actions=[
            SimpleNamespace(order=index, text=text)
            for index, text in enumerate(plan.get("actions", []), start=1)
        ],
        communication_guide=SimpleNamespace(**guide),
        jurisdiction=SimpleNamespace(
            code=jurisdiction.get("code"),
            name=jurisdiction.get("name"),
            messages=jurisdiction.get("notices", []),
        ),
        limitations=plan.get("limitations", []),
    )
    return environment.get_template(plan_template).render({"plan": plan_view})


class RegenerationService:
    def __init__(self, pipeline):
        self.pipeline = pipeline

    async def regenerate(self, session_id, turn_id, *, owner_id, client_identifier, provider_override=None):
        from uuid import uuid4
        from app.agent.errors import SafeApplicationError, ProviderError, ProviderOutputError, RequestInputError
        from app.agent.grounding import GroundingPacket, GroundedAnswerDraft, merge_grounded_answer
        from app.api.schemas import ConsultResponse
        from app.limits.quota import QuotaExceededError

        pipeline = self.pipeline
        if provider_override is None:
            # A user key is never frozen into the retry snapshot. Missing it must
            # not send this case to a different online service or spend server credit.
            turns = await asyncio.to_thread(pipeline.store.list_turns, session_id, owner_id=owner_id)
            previous = next((turn for turn in turns if turn.id == turn_id), None)
            if previous is not None and previous.provider_name == "custom":
                raise RequestInputError("本轮使用自有API，请重新填写配置后再重新生成")
        provider = provider_override if provider_override is not None else pipeline.regeneration_provider()
        controls = pipeline.regeneration_usage_controls(provider)
        token = str(uuid4())
        claimed = await asyncio.to_thread(
            pipeline.store.claim_regeneration,
            session_id,
            turn_id,
            owner_id=owner_id,
            token=token,
        )
        original = public_response(claimed)
        replacement, error, usage = None, None, {}
        review_error = None
        try:
            snapshot = claimed[PRIVATE_KEY]
            packet = GroundingPacket.model_validate(snapshot["packet"])
            draft = GroundedAnswerDraft.model_validate(snapshot["draft"])
            ConsultResponse.model_validate(original)
            if controls is not None:
                await asyncio.to_thread(controls.before_call, client_identifier)
            async with asyncio.timeout(pipeline.settings.llm_total_timeout_seconds):
                try:
                    composition = await provider.compose_grounded_answer(
                        packet, timeout_seconds=pipeline.settings.llm_total_timeout_seconds
                    )
                except BaseException as exc:
                    measured = getattr(exc, 'usage', None)
                    if isinstance(measured, UsageInfo):
                        usage = measured.model_dump(mode='json')
                        if controls is not None:
                            try:
                                accounted = await asyncio.shield(
                                    asyncio.to_thread(controls.after_call, client_identifier, measured)
                                )
                                usage = accounted.model_dump(mode='json')
                            except asyncio.CancelledError:
                                pass
                    raise
            # Account actual returned usage even when identity/grounding validation fails.
            usage = composition.usage.model_dump(mode="json")
            if controls is not None:
                accounted = await asyncio.to_thread(controls.after_call, client_identifier, composition.usage)
                usage = accounted.model_dump(mode="json")
            usage = usage | {"provider": provider.name, "model": provider.model,
                             "request_id": composition.request_id}
            if composition.provider != provider.name or composition.model != provider.model:
                raise ProviderOutputError()
            merged = (GroundedAnswerDraft.model_validate(composition.model_dump(include=set(GroundedAnswerDraft.model_fields)))
                      if getattr(provider, 'content_review_enabled', False)
                      else merge_grounded_answer(packet, draft, composition))
            replacement = deepcopy(original)
            # The validated direct reply is already bounded to 1200 characters.
            # Never cut a legal qualification to make room for optional explanation.
            has_plan = bool(replacement.get("plan"))
            explanations = merged.legal_explanation if has_plan else ()
            if replacement.get("reply"):
                replacement["reply"]["text"] = _compose_bounded_text(
                    merged.direct_reply,
                    explanations,
                    max_length=_REPLY_MAX_LENGTH,
                )
            if has_plan:
                replacement["plan"]["summary"] = _compose_bounded_text(
                    merged.direct_reply,
                    merged.legal_explanation,
                    max_length=_PLAN_SUMMARY_MAX_LENGTH,
                )
            elif not replacement.get("reply") and replacement.get("guidance"):
                replacement["guidance"]["direct_answer"] = _compose_bounded_text(
                    merged.direct_reply,
                    (),
                    max_length=_REPLY_MAX_LENGTH,
                )
            if merged.letter_body:
                for field in ('guidance', 'plan'):
                    section = replacement.get(field)
                    if section and section.get('communication_guide'):
                        section['communication_guide']['message'] = merged.letter_body
                        if field == 'plan':
                            section['communication_text'] = merged.letter_body
            if has_plan and replacement["plan"].get("rendered_text") is not None:
                replacement["plan"]["rendered_text"] = _render_plan_text(pipeline, replacement)
            replacement["degraded"] = False
            replacement["provider_error_code"] = None
            replacement["regeneration_available"] = False
            replacement["usage"] = usage
            ConsultResponse.model_validate(replacement)
        except TimeoutError:
            error = "provider_timeout"
            replacement = None
            if getattr(provider, 'content_review_enabled', False):
                review_error = ProviderError("provider_timeout", retryable=True)
        except (SafeApplicationError, ValueError) as exc:
            error = exc.code if isinstance(exc, SafeApplicationError) else "provider_invalid_output"
            replacement = None
            if (
                isinstance(exc, QuotaExceededError)
                or error in {
                    'content_review_required',
                    'content_review_unavailable',
                    'daily_token_quota_exceeded',
                    'platform_token_quota_exceeded',
                }
            ):
                review_error = exc
            elif getattr(provider, 'content_review_enabled', False):
                review_error = exc if isinstance(exc, SafeApplicationError) else ProviderOutputError()
        except BaseException:
            # Cancellation/bugs release the claim, but never manufacture a successful answer.
            await asyncio.shield(
                asyncio.to_thread(
                    pipeline.store.finish_regeneration,
                    session_id,
                    turn_id,
                    owner_id=owner_id,
                    token=token,
                    expected=original,
                    replacement=None,
                    usage=usage,
                    error="regeneration_interrupted",
                )
            )
            raise
        result = await asyncio.to_thread(
            pipeline.store.finish_regeneration,
            session_id,
            turn_id,
            owner_id=owner_id,
            token=token,
            expected=original,
            replacement=replacement,
            usage=usage,
            error=error,
        )
        if review_error is not None:
            raise review_error
        return result
