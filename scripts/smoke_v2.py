"""Opt-in, synthetic-only DeepSeek smoke. Run from the repository root.

No production app boot, user database, test helper, deployment or automatic retry.
Only safe summaries are printed; isolated synthetic history stays in .tmp/v2-smoke.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
from app.config import Settings
from app.agent.pipeline import ConsultationPipeline
from app.attachments.store import AttachmentStore
from app.db.session import SessionStore
from app.jurisdiction.rules import JurisdictionRegistry
from app.playbooks.registry import PlaybookRegistry
from app.providers.deepseek import DeepSeekProvider
from app.rendering.renderer import PlanRenderer
from app.retrieval.database import get_statute_by_ref
from scripts.live_budget import BudgetedTransport, LiveBudget

ARTIFACT_ROOT = ROOT / ".tmp" / "v2-smoke"
LIVE_BUDGET_PATH = ROOT / ".tmp" / "v2-live-budget.sqlite3"
SCENARIOS = (
    ("deposit", "押金2000元，房东扣2000元，没理由，而且合同没写可以扣。", "formal", "initial_plan"),
    ("overtime", "公司拒付加班费8600元，拒付日期2026-03-15，我有考勤记录和工资条。", "formal", "initial_plan"),
    ("formaldehyde", "租房有甲醛异味，我身体不适，房东拒绝处理。", "unverified_guidance", "unverified_guidance"),
)
ERRORS = {
    "provider_configuration", "provider_invalid_output", "provider_unavailable",
    "provider_busy", "provider_timeout", "provider_network", "provider_rejected",
    "provider_rate_limited", "provider_server_error", "storage_unavailable",
    "dependency_integrity_failed",
    "live_budget_exceeded",
}


def safe_error(exc):
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "smoke_timeout"
    category = getattr(exc, "category", getattr(exc, "code", None))
    return category if category in ERRORS else "internal_error"


def real_success(*, degraded, composed, provider_real, checks_ok):
    return bool(not degraded and composed and provider_real and checks_ok)


def readonly(path):
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def snapshot_statutes(source, destination):
    # Source opened strictly read-only; even accidental downstream writes are isolated.
    with closing(readonly(source)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)


def citation_check(result, source):
    citations = list(result.draft.plan.citations) if result.draft else list(result.reply_citations)
    valid = True
    with closing(readonly(source)) as db:
        metadata = dict(db.execute("SELECT key, value FROM metadata"))
        for citation in citations:
            statute = get_statute_by_ref(db, citation.ref)
            valid = valid and statute is not None
            if statute is not None:
                valid = valid and all((
                    citation.law_name == statute.law_name,
                    citation.article_no == statute.article_no,
                    citation.content == statute.content,
                    citation.effective_date.isoformat() == statute.effective_date,
                    str(citation.source_url).rstrip("/") == statute.source_url.rstrip("/"),
                ))
        if result.reply:
            valid = valid and set(result.reply.citation_refs).issubset({c.ref for c in citations})
    return {
        "count": len(citations), "valid_and_source_consistent": bool(valid),
        "placeholder_data": metadata.get("placeholder_data") == "true",
    }



# Diagnostic categories only: never emit exception messages, raw content or inputs.
def validation_diagnostic(exc):
    reasons = {
        '成文结果增加了依据包之外的数字': 'unapproved_number',
        '成文结果直接生成了网址或条号': 'inline_url_or_article',
        '成文结果包含未允许的确定性结论': 'unsafe_conclusion',
        '成文结果没有回应当前问题或诉求': 'missing_context_anchor',
        '成文结果引用了依据包之外的法条': 'unapproved_statute',
        '成文结果改变了后端允许的唯一问题': 'changed_question',
        '成文结果增加了未批准法律说明': 'unapproved_explanation',
        '成文结果删除边界后又增加了新限制': 'changed_limitations',
        '成文结果缺少具体动作或证据': 'missing_actions_or_evidence',
        '沟通正文包含代对方承诺或放弃权利的表述': 'unsafe_letter',
        '沟通正文出现依据包之外的第三方机构': 'changed_recipient',
    }
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if type(exc) is ValueError and str(exc) in reasons:
            return reasons[str(exc)]
        if type(exc).__name__ == 'ValidationError':
            fields = {'direct_reply', 'actions', 'evidence', 'legal_explanation', 'limitations', 'next_question', 'used_statute_ids', 'letter_body'}
            kinds = {'too_long', 'too_short', 'string_too_long', 'string_too_short', 'missing', 'string_type', 'list_type'}
            for item in exc.errors(include_input=False, include_context=False, include_url=False):
                loc = item.get('loc', ())
                if loc and loc[0] in fields and item.get('type') in kinds:
                    return 'schema_' + loc[0] + '_' + item['type']
            return 'schema_validation'
        exc = exc.__cause__
    return 'unclassified_validation'


def instrument(provider, trace):
    # Observe genuine provider results, not a fake or a replacement implementation.
    for name in ("extract_facts", "compose_grounded_answer", "continue_case", "polish_text"):
        original = getattr(provider, name)
        async def observed(*args, _original=original, _name=name, **kwargs):
            event = {"operation": _name, "ok": False}
            trace.append(event)
            try:
                value = await _original(*args, **kwargs)
                event["ok"] = True
                if _name == "compose_grounded_answer":
                    event["letter_returned"] = bool(value.letter_body)
                return value
            except Exception as exc:
                event["error"] = safe_error(exc)
                event["validation"] = validation_diagnostic(exc)
                raise
        setattr(provider, name, observed)


async def run_live(settings, run_dir, timeout, budget=None):
    statute_copy = run_dir / "statutes.db"
    snapshot_statutes(settings.statute_database_path, statute_copy)
    isolated = settings.model_copy(update={
        "deployment_mode": "local", "llm_provider": "deepseek",
        "db_path": run_dir / "app.db", "attachment_temp_dir": run_dir / "attachments",
        "statutes_db_path": statute_copy, "llm_max_retries": 0,
        "llm_total_timeout_seconds": min(settings.llm_total_timeout_seconds, timeout),
    })
    isolated.attachment_temp_path.mkdir()
    store = SessionStore(isolated.database_path, ttl_hours=isolated.session_ttl_hours)
    store.initialize()
    registry = PlaybookRegistry.from_directory(settings.playbooks_path)
    registry.verify_references(statute_copy)
    trace, http_events = [], []

    async def response_hook(response):
        entry = {"status": response.status_code}
        if response.status_code >= 400:
            # Never persist body, URL, headers or provider error text.
            await response.aread()
            text = response.text.lower()
            if "model" in text and any(word in text for word in ("not exist", "not found", "invalid", "unsupported", "deprecated")):
                entry["diagnosis"] = "model_unavailable"
            elif response.status_code in (401, 403):
                entry["diagnosis"] = "authentication_or_permission"
            else:
                entry["diagnosis"] = "http_rejection"
        http_events.append(entry)

    rows = []
    budget = budget or LiveBudget(LIVE_BUDGET_PATH)
    async with httpx.AsyncClient(transport=BudgetedTransport(budget), event_hooks={"response": [response_hook]}, follow_redirects=False) as client:
        provider = DeepSeekProvider(
            api_key=settings.deepseek_api_key, model=settings.deepseek_model,
            base_url=settings.deepseek_base_url,
            timeout_seconds=min(settings.llm_timeout_seconds, timeout),
            total_timeout_seconds=min(settings.llm_total_timeout_seconds, timeout),
            max_retries=0, client=client,
        )
        instrument(provider, trace)
        pipeline = ConsultationPipeline(
            settings=isolated, store=store,
            attachments=AttachmentStore(store, draft_ttl_seconds=settings.attachment_draft_ttl_seconds),
            registry=registry, provider=provider,
            jurisdictions=JurisdictionRegistry.from_path(settings.jurisdiction_path),
            renderer=PlanRenderer(settings.templates_path),
        )
        for scenario, message, expected_coverage, expected_turn in SCENARIOS:
            trace.clear()
            http_events.clear()
            started = monotonic()
            row = {"scenario": scenario, "attempts": 1, "real_writing_success": False}
            try:
                result = await asyncio.wait_for(pipeline.consult(message=message, jurisdiction="CN"), timeout=timeout)
                citations = citation_check(result, settings.statute_database_path)
                coverage = result.coverage.mode if result.coverage else None
                composed = any(e["operation"] == "compose_grounded_answer" and e["ok"] for e in trace)
                provider_real = type(provider) is DeepSeekProvider and result.provider_name == "deepseek"
                checks_ok = (coverage == expected_coverage and result.turn_kind == expected_turn
                             and citations["valid_and_source_consistent"]
                             and (coverage != "formal" or citations["count"] > 0))
                row.update({
                    "provider": "deepseek" if provider_real else "unexpected",
                    "degraded": result.degraded, "status": result.status,
                    "turn_kind": result.turn_kind, "coverage": coverage,
                    "contract_ok": checks_ok, "citations": citations,
                    "composition_success": composed,
                    "real_writing_success": real_success(degraded=result.degraded, composed=composed,
                                                         provider_real=provider_real, checks_ok=checks_ok),
                })
            except Exception as exc:
                row["error"] = safe_error(exc)
            row.update(elapsed_seconds=round(monotonic()-started, 3),
                       provider_operations=list(trace), http=list(http_events))
            rows.append(row)
            (run_dir / "summary.json").write_text(json.dumps(rows, ensure_ascii=True, indent=2), encoding="utf-8")
            # Any model/network/auth failure stops spending, including swallowed/degraded errors.
            if "error" in row or any("error" in e for e in trace) or any(e["status"] >= 400 for e in http_events):
                break
    attempted = {r["scenario"] for r in rows}
    rows.extend({"scenario": name, "attempts": 0, "real_writing_success": False,
                 "error": "skipped_after_failure"} for name, *_ in SCENARIOS if name not in attempted)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Authorize up to three synthetic consultations")
    mode.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=float, default=120.0, help="Per-consult wall-clock seconds (1..180)")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 180:
        parser.error("timeout must be between 1 and 180 seconds")
    logging.disable(logging.CRITICAL)
    summary = {"mode": "live" if args.live else "dry-run", "credentials_configured": False}
    started = monotonic()
    try:
        settings = Settings()  # Normal application loading, never read or print .env ourselves.
        summary["credentials_configured"] = bool(settings.deepseek_api_key and settings.deepseek_api_key.get_secret_value().strip())
    except Exception:
        summary["blocker"] = "settings_invalid"
        print(json.dumps(summary))
        return 2
    if not args.live:
        summary["scenario_count"] = len(SCENARIOS)
        print(json.dumps(summary))
        return 0
    if not summary["credentials_configured"]:
        summary["blocker"] = "missing_credentials"
        print(json.dumps(summary))
        return 2
    endpoint = urlparse(settings.deepseek_base_url)
    if endpoint.scheme != "https" or endpoint.hostname != "api.deepseek.com" or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment or endpoint.port not in (None, 443):
        summary["blocker"] = "non_official_endpoint"
        print(json.dumps(summary))
        return 2
    # Do not echo arbitrary model configuration text, even in developer artifacts.
    summary["model"] = settings.deepseek_model if re.fullmatch(r"deepseek-[a-z0-9.-]{1,48}", settings.deepseek_model) else "redacted_nonstandard_model"
    ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=ARTIFACT_ROOT))
    summary["artifact_directory"] = run_dir.relative_to(ROOT).as_posix()
    summary["started_utc"] = datetime.now(timezone.utc).isoformat()
    summary["automatic_retries"] = 0
    budget = LiveBudget(LIVE_BUDGET_PATH)
    try:
        summary["scenarios"] = asyncio.run(run_live(settings, run_dir, args.timeout, budget))
    except Exception as exc:
        summary["blocker"] = safe_error(exc)
    summary["elapsed_seconds"] = round(monotonic()-started, 3)
    summary["budget"] = budget.summary()
    success = len(summary.get("scenarios", [])) == 3 and all(r["real_writing_success"] for r in summary["scenarios"])
    summary["all_successful"] = success
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=True, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=True, indent=2))
    return 0 if success else 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
