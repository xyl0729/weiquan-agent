"""Opt-in synthetic material acceptance against the official Qianwen endpoint.

Dry-run by default. Live calls require an explicitly confirmed unexpired free
quota, are conservatively token-bounded, and never change billing settings or
retry automatically. The provider account bill is not verified by this script.
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
from pathlib import Path
import sys
import tempfile
from decimal import Decimal
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
from fastapi.testclient import TestClient
from app.agent.pipeline import ConsultationPipeline
from app.attachments.store import AttachmentStore
from app.config import Settings
from app.db.session import SessionStore
from app.jurisdiction.rules import JurisdictionRegistry
from app.main import create_app
from app.playbooks.registry import PlaybookRegistry
from app.providers.fake import FakeProvider
from app.rendering.renderer import PlanRenderer
from app.retrieval.database import get_statute_by_ref
import app.api.providers as provider_api
from scripts.smoke_material_followups import CASES, confirmed_material
from scripts.smoke_v2 import instrument, readonly, safe_error, snapshot_statutes
from contextlib import closing

MODEL = "qwen3.8-27b"
MODELS = (MODEL, "glm-5.3", "kimi-k3", "deepseek-v4-pro-0813")
BASE = "https://maas.qianwenaiapi.com/compatible-mode/v1"


def run_live(api_key, run_dir, model=MODEL, *, free_quota_tokens=0):
    if model not in MODELS or not 1 <= free_quota_tokens <= 500_000:
        raise ValueError("Explicit supported model and available free quota of at most 500000 tokens required")
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        response = client.get(BASE + "/models", headers={"Authorization": "Bearer " + api_key})
        response.raise_for_status()
        if not any(row.get("id") == model for row in response.json().get("data", [])):
            raise ValueError("Requested model is not listed")
    reserved_upper_tokens = 0
    quota_exhausted = False
    statutes = run_dir / "statutes.db"
    snapshot_statutes(ROOT / "data/statutes.db", statutes)
    settings = Settings(_env_file=None, deployment_mode="local", database_url=None,
        llm_provider="fake", deepseek_api_key=None, db_path=run_dir / "app.db",
        statutes_db_path=statutes, attachment_temp_dir=run_dir / "attachments", log_dir=run_dir / "logs")
    store = SessionStore(settings.database_path, ttl_hours=settings.session_ttl_hours)
    store.initialize()
    attachments = AttachmentStore(store, draft_ttl_seconds=settings.attachment_draft_ttl_seconds)
    pipeline = ConsultationPipeline(settings=settings, store=store, attachments=attachments,
        registry=PlaybookRegistry.from_directory(settings.playbooks_path), provider=FakeProvider(),
        jurisdictions=JurisdictionRegistry.from_path(settings.jurisdiction_path),
        renderer=PlanRenderer(settings.templates_path))
    app = create_app(settings, pipeline=pipeline)
    trace, http_events, rows, sessions = [], [], [], {}
    original_factory = provider_api.build_custom_provider
    http_count = 0

    def observed_factory(profile, settings, **kwargs):
        provider = original_factory(profile, settings, **kwargs)
        original_post = provider._post
        async def observe_post(*, headers, payload):
            nonlocal http_count, reserved_upper_tokens, quota_exhausted
            if payload.get("model") != model or provider._endpoint != BASE + "/chat/completions" or http_count >= 24:
                raise ValueError("Only bounded calls to the requested model are authorized")
            # UTF-8 bytes plus output cap and framing overestimate this synthetic
            # request. Retain the whole reservation even if usage is missing.
            bound = len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + 1024 + min(payload.get("max_tokens", 8192), 8192)
            if reserved_upper_tokens + bound > free_quota_tokens:
                quota_exhausted = True
                raise ValueError("Available free quota request budget exceeded")
            reserved_upper_tokens += bound
            http_count += 1
            response = await original_post(headers=headers, payload=payload)
            event = {"status": response.status_code}
            try:
                body = response.json()
                usage = body.get("usage") or {}
                message = (body.get("choices") or [{}])[0].get("message") or {}
                choice = (body.get("choices") or [{}])[0]
                event.update(usage={key: usage.get(key) for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cost")},
                    reasoning_details_present=bool(message.get("reasoning_details") or message.get("reasoning_content")),
                    finish_reason=choice.get("finish_reason"),
                    content_chars=len(message.get("content") or ""),
                    reasoning_tokens=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
                if usage.get("cost") is not None and Decimal(str(usage["cost"])) > 0:
                    raise ValueError("Unexpected nonzero reported model cost")
            except (KeyError, TypeError, json.JSONDecodeError):
                pass
            http_events.append(event)
            return response
        provider._post = observe_post
        instrument(provider, trace)
        return provider

    provider_api.build_custom_provider = observed_factory
    try:
        with TestClient(app) as client:
            for case in CASES:
                trace.clear()
                http_events.clear()
                row = {"name": case["name"], "accepted": False}
                started = monotonic()
                try:
                    ids = [confirmed_material(attachments, case["material"])] if case.get("material") else []
                    response = client.post("/api/consult", json={
                        "message": case["message"], "session_id": sessions.get(case["case"]), "attachment_ids": ids,
                        "custom_provider": {"base_url": BASE, "model": model, "api_key": api_key,
                            "data_processing_accepted": True, "reasoning_enabled": False},
                    })
                    if response.status_code != 200:
                        row["error"] = "api_request_rejected"
                    else:
                        payload = response.json()
                        if api_key in response.text:
                            raise ValueError("Credential must never appear in output")
                        sessions[case["case"]] = payload["session_id"]
                        facts = store.require_session(payload["session_id"]).facts
                        history = store.list_turns(payload["session_id"])
                        coverage = next((turn.response["coverage"] for turn in reversed(history) if turn.response.get("coverage")), {})
                        text = json.dumps(payload.get("reply") or payload.get("plan") or {}, ensure_ascii=False)
                        with closing(readonly(statutes)) as db:
                            valid_citations = all(
                                (record := get_statute_by_ref(db, citation["ref"])) is not None
                                and citation["content"] == record.content and citation["law_name"] == record.law_name
                                for citation in payload.get("citations", [])
                            )
                        checks = {
                            "real_custom_model": payload["usage"]["provider"] == "custom" and payload["usage"]["model"] == model,
                            "not_degraded": not payload["degraded"], "topic": coverage.get("topic_id") == case["topic"],
                            "kind": payload["turn_kind"] == case["kind"],
                            "facts": all(facts.get(key) == value for key, value in case["facts"].items()),
                            "no_hypothetical_fact": all(facts.get(key) is not True for key in case.get("not_true", ())),
                            "answers_current_detail": not case.get("terms") or any(term in text for term in case["terms"]),
                            "source_citations": valid_citations,
                            "real_operations": bool(trace) and all(event["ok"] for event in trace),
                        }
                        row.update(accepted=all(checks.values()), checks=checks, turn_kind=payload["turn_kind"],
                            facts=facts, reply=payload.get("reply"), plan=payload.get("plan"))
                except Exception as exc:
                    row["error"] = safe_error(exc)
                if quota_exhausted:
                    row["error"] = "local_quota_budget_exhausted"
                row.update(elapsed_seconds=round(monotonic() - started, 3), provider_operations=list(trace), http=list(http_events))
                rows.append(row)
                (run_dir / "synthetic-responses.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
                if not row["accepted"]:
                    break
    finally:
        provider_api.build_custom_provider = original_factory
    assert api_key.encode() not in settings.database_path.read_bytes()
    return rows, {"reserved_upper_tokens": reserved_upper_tokens, "quota_request_cap": free_quota_tokens,
                  "quota_exhausted": quota_exhausted, "billing_verified": False, "http_requests": http_count}


def main(argv=None, *, api_key=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model", choices=MODELS, default=MODEL)
    parser.add_argument("--free-quota-tokens", type=int, default=0)
    args = parser.parse_args(argv)
    if not args.live:
        print(json.dumps({"mode": "dry-run", "model": args.model, "scenario_count": len(CASES)}))
        return 0
    if not 1 <= args.free_quota_tokens <= 500_000:
        parser.error("--live requires --free-quota-tokens in 1..500000; verify unexpired quota first")
    logging.disable(logging.CRITICAL)
    key = api_key or getpass.getpass("Qianwen API key (hidden): ").strip()
    root = ROOT / ".tmp/v2-qianwen-smoke"
    root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    summary = {"mode": "live", "model": args.model, "automatic_retries": 0,
        "artifact_directory": run_dir.relative_to(ROOT).as_posix(), "all_successful": False}
    try:
        if not key:
            raise ValueError("Missing credential")
        rows, quota = run_live(key, run_dir, args.model, free_quota_tokens=args.free_quota_tokens)
        summary.update(scenarios=[{key: value for key, value in row.items() if key not in {"reply", "plan", "facts"}} for row in rows],
            quota=quota, all_successful=len(rows) == len(CASES) and all(row["accepted"] for row in rows))
    except Exception as exc:
        summary["blocker"] = safe_error(exc)
    (ROOT / ".tmp/v2-qianwen-live-latest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=True, indent=2))
    return 0 if summary["all_successful"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
