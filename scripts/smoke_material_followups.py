"""Opt-in real Flash acceptance for synthetic multi-turn material questions.

Shares smoke_v2's persistent <=1 CNY ledger; never use on a user database.
Default is dry-run. Every scenario uses the real pipeline and the real provider.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from pathlib import Path
from time import monotonic
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
from app.agent.pipeline import ConsultationPipeline
from app.attachments.models import ExtractionBlock, ExtractionResult
from app.attachments.store import AttachmentStore
from app.config import Settings
from app.db.session import SessionStore
from app.jurisdiction.rules import JurisdictionRegistry
from app.playbooks.registry import PlaybookRegistry
from app.providers.deepseek import DeepSeekProvider
from app.rendering.renderer import PlanRenderer
from scripts.live_budget import BudgetedTransport, LiveBudget
from scripts.smoke_v2 import LIVE_BUDGET_PATH, citation_check, instrument, safe_error, snapshot_statutes


# Explicit expectations, including facts that MUST NOT be invented from a question.
CASES = (
    dict(name="material_initial", case="deposit", message="房东不退押金怎么办？",
         material="押金2000元，房东扣2000元，理由是正常损耗，合同没有约定扣款。我有退房照片，房东没有维修发票。",
         topic="deposit_deduction", kind="initial_plan", facts={"deposit_amount": 2000, "withheld_amount": 2000}),
    dict(name="history_question", case="deposit", message="前面材料里写的正常损耗，房东仍坚持要扣钱，我该怎样回复他？",
         topic="deposit_deduction", kind="followup_answer", facts={"withheld_amount": 2000}, terms=("损耗",)),
    dict(name="new_material_update", case="deposit", message="根据这份刚核对的扣款明细，需要怎样调整方案？",
         material="更正扣款明细：押金总额2000元，房东实际扣500元，理由是正常损耗，合同没有约定扣款。",
         topic="deposit_deduction", kind="plan_update", facts={"withheld_amount": 500}),
    dict(name="hypothetical_receipt", case="deposit", message="如果房东有500元维修发票，是不是我就一定要承担？",
         topic="deposit_deduction", kind="followup_answer", facts={"withheld_amount": 500},
         not_true=("landlord_has_receipt",), terms=("发票", "维修")),
    dict(name="explicit_correction", case="deposit", message="刚才明细中的扣款数不准确，房东实际扣300元，材料的500元请别当事实，方案怎么改？",
         topic="deposit_deduction", kind="plan_update", facts={"withheld_amount": 300}),
    dict(name="separate_dispute", case="deposit", message="我另有一件事，公司拒付加班费8600元，怎么办？",
         topic="deposit_deduction", kind="new_case", facts={"withheld_amount": 300}),
    dict(name="return_material_initial", case="return", message="网购商品有质量问题商家拒绝退货怎么办？",
         material="订单商品价款800元，商品有质量问题。商家回复：只能维修，不接受退款。",
         topic="return_refused", kind="initial_plan", facts={"purchase_amount": 800}),
    dict(name="return_history_question", case="return", message="上一份材料中商家说只能维修，我是否一定要接受？",
         topic="return_refused", kind="followup_answer", facts={"purchase_amount": 800}, terms=("维修",)),
    dict(name="rental_material_initial", case="rental", message="租房子甲醛味道太重了怎么办？",
         material="室内空气质量检测报告：检测结果需要进一步复核。房东拒绝处理。",
         topic="general_rental", kind="unverified_guidance", facts={}),
    dict(name="rental_history_question", case="rental", message="刚才那份检测报告能直接证明房东必须赔偿吗？",
         topic="general_rental", kind="followup_answer", facts={}, terms=("报告", "检测")),
)


def confirmed_material(store, text):
    record = store.create_processing(original_name="合成证据.pdf", media_type="application/pdf", size_bytes=1024, sha256="b" * 64)
    store.save_extraction(record.id, ExtractionResult(
        media_type="application/pdf", page_count=1, extraction_method="direct_text",
        blocks=(ExtractionBlock(page_number=1, block_index=0, text=text, confidence=0.99),),
    ))
    return store.confirm(record.id, text).id


async def run_live(settings, run_dir, budget):
    statutes = run_dir / "statutes.db"
    snapshot_statutes(settings.statute_database_path, statutes)
    isolated = settings.model_copy(update={
        "deployment_mode": "local", "llm_provider": "deepseek", "llm_max_retries": 0,
        "db_path": run_dir / "app.db", "attachment_temp_dir": run_dir / "attachments",
        "statutes_db_path": statutes,
    })
    store = SessionStore(isolated.database_path, ttl_hours=isolated.session_ttl_hours)
    store.initialize()
    attachments = AttachmentStore(store, draft_ttl_seconds=isolated.attachment_draft_ttl_seconds)
    rows, trace, sessions = [], [], {}
    async with httpx.AsyncClient(transport=BudgetedTransport(budget), follow_redirects=False) as client:
        provider = DeepSeekProvider(
            api_key=settings.deepseek_api_key, model=settings.deepseek_model,
            base_url=settings.deepseek_base_url, max_retries=0, client=client,
            timeout_seconds=settings.llm_timeout_seconds, total_timeout_seconds=settings.llm_total_timeout_seconds,
        )
        instrument(provider, trace)
        pipeline = ConsultationPipeline(
            settings=isolated, store=store, attachments=attachments,
            registry=PlaybookRegistry.from_directory(settings.playbooks_path), provider=provider,
            jurisdictions=JurisdictionRegistry.from_path(settings.jurisdiction_path),
            renderer=PlanRenderer(settings.templates_path),
        )
        for case in CASES:
            trace.clear()
            row = {"name": case["name"], "accepted": False}
            started = monotonic()
            try:
                material = case.get("material")
                ids = [confirmed_material(attachments, material)] if material else []
                result = await pipeline.consult(
                    session_id=sessions.get(case["case"]), message=case["message"], attachment_ids=ids,
                )
                sessions[case["case"]] = result.session_id
                facts = store.require_session(result.session_id).facts
                payload = result.public_payload()
                text = json.dumps(payload.get("reply") or payload.get("plan") or {}, ensure_ascii=False)
                citations = citation_check(result, settings.statute_database_path)
                # Existing follow-up responses intentionally inherit their topic;
                # the Vue client resolves the latest non-null coverage likewise.
                effective_coverage = next((turn.response["coverage"] for turn in reversed(store.list_turns(result.session_id)) if turn.response.get("coverage")), {})
                checks = {
                    "topic": effective_coverage.get("topic_id") == case["topic"],
                    "kind": result.turn_kind == case["kind"],
                    "facts": all(facts.get(key) == value for key, value in case["facts"].items()),
                    "no_hypothetical_fact": all(facts.get(key) is not True for key in case.get("not_true", ())),
                    "answers_current_detail": not case.get("terms") or any(term in text for term in case["terms"]),
                    "citations": citations["valid_and_source_consistent"],
                    "real_model": result.provider_name == "deepseek" and result.provider_model == "deepseek-flash",
                    "not_degraded": not result.degraded,
                    "composed": case["kind"] == "new_case" or any(e["operation"] == "compose_grounded_answer" and e["ok"] for e in trace),
                    "all_provider_operations_ok": all(e["ok"] for e in trace),
                }
                row.update(accepted=all(checks.values()), checks=checks, turn_kind=result.turn_kind,
                           facts=facts, reply=payload.get("reply"), plan=payload.get("plan"), citations=citations)
            except Exception as exc:
                row["error"] = safe_error(exc)
            row.update(elapsed_seconds=round(monotonic() - started, 3), provider_operations=list(trace))
            rows.append(row)
            (run_dir / "synthetic-responses.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            if not row["accepted"]:
                break  # No retries or further spending after the first failure.
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    if not args.live:
        print(json.dumps({"mode": "dry-run", "scenario_count": len(CASES), "budget_rmb": 1}))
        return 0
    logging.disable(logging.CRITICAL)
    summary = {"mode": "live", "expected_scenarios": len(CASES), "automatic_retries": 0}
    budget = LiveBudget(LIVE_BUDGET_PATH)
    try:
        settings = Settings()
        if not settings.deepseek_api_key or not settings.deepseek_api_key.get_secret_value().strip():
            raise ValueError("Missing credentials")
        url = urlparse(settings.deepseek_base_url)
        if (url.scheme != "https" or url.hostname != "api.deepseek.com" or url.username or url.password
            or url.query or url.fragment or url.port not in (None, 443) or settings.deepseek_model != "deepseek-flash"):
            raise ValueError("Only official Flash endpoint allowed")
        root = ROOT / ".tmp" / "v2-material-smoke"
        root.mkdir(parents=True, exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=root))
        summary.update(model="deepseek-flash", version="DeepSeek-V4.1-Flash-1017", artifact_directory=run_dir.relative_to(ROOT).as_posix())
        rows = asyncio.run(run_live(settings, run_dir, budget))
        summary["scenarios"] = [{key: value for key, value in row.items() if key not in {"reply", "plan", "facts"}} for row in rows]
        summary["all_successful"] = len(rows) == len(CASES) and all(row["accepted"] for row in rows)
    except Exception as exc:
        summary.update(blocker=safe_error(exc), all_successful=False)
    summary["budget"] = budget.summary()
    (ROOT / ".tmp" / "v2-material-live-latest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["all_successful"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
