"""Playwright v2 E2E for Phase 2-1: deterministic waiting preview card, skippable smooth reveal,
no-replay on reload/history switch, and prefers-reduced-motion compliance."""

from __future__ import annotations

import asyncio
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect

import tests.e2e.test_local_full_test_flow as legacy
from tests.e2e.test_local_full_test_flow import browser, playwright  # noqa: F401
from app.attachments.service import AttachmentService
from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeProvider
from tests.test_api import ApiExtractionWorker
from tests.test_pipeline import make_pipeline

ROOT = Path(__file__).resolve().parents[2]
E2E_PORT = 8779
E2E_BASE_URL = f"http://127.0.0.1:{E2E_PORT}"

_REVEAL_PROBE_SCRIPT = """
(() => {
  const prev = window.__revealProbe;
  if (prev && typeof prev.disconnect === "function") {
    prev.disconnect();
  }

  const SKIP_SELECTOR = '.live-reveal-skip-btn, button[aria-label="跳过逐字显现，直接显示全文"]';
  const states = [];
  const seenResponses = new Set();
  let skipButtonSeen = false;
  let pendingNodeSeen = false;
  let nonEmptyPendingSeen = false;
  const pendingSamples = [];

  function recordState(value) {
    if (value !== null && value !== undefined) {
      states.push(String(value));
    }
  }

  function inspectResponse(el) {
    if (!el || el.nodeType !== 1) return;
    if (el.hasAttribute("data-reveal-state")) {
      if (el.matches(".live-response")) {
        seenResponses.add(el);
      }
      recordState(el.getAttribute("data-reveal-state"));
    }
  }

  function inspectSkip(el) {
    if (el && el.nodeType === 1 && el.matches(SKIP_SELECTOR)) {
      skipButtonSeen = true;
    }
  }

  function inspectPending(el) {
    if (el && el.nodeType === 1 && el.matches(".reveal-pending")) {
      pendingNodeSeen = true;
      const text = el.textContent || "";
      if (text.length > 0) {
        nonEmptyPendingSeen = true;
        if (pendingSamples.length < 5) {
          pendingSamples.push(text.slice(0, 40));
        }
      }
    }
  }

  function scanSubtree(root) {
    if (!root || root.nodeType !== 1) return;
    inspectResponse(root);
    inspectSkip(root);
    inspectPending(root);
    for (const el of root.querySelectorAll("[data-reveal-state]")) {
      inspectResponse(el);
    }
    if (root.querySelector(SKIP_SELECTOR)) {
      skipButtonSeen = true;
    }
    for (const el of root.querySelectorAll(".reveal-pending")) {
      inspectPending(el);
    }
  }

  function scanDocument() {
    for (const el of document.querySelectorAll("[data-reveal-state]")) {
      inspectResponse(el);
    }
    if (document.querySelector(SKIP_SELECTOR)) {
      skipButtonSeen = true;
    }
    for (const el of document.querySelectorAll(".reveal-pending")) {
      inspectPending(el);
    }
  }

  function processRecords(records) {
    for (const record of records) {
      if (record.type === "attributes" && record.attributeName === "data-reveal-state") {
        if (record.oldValue !== null && record.oldValue !== undefined) {
          recordState(record.oldValue);
        }
        inspectResponse(record.target);
        if (record.target && record.target.nodeType === 1) {
          if (record.target.querySelector(SKIP_SELECTOR)) {
            skipButtonSeen = true;
          }
          for (const el of record.target.querySelectorAll(".reveal-pending")) {
            inspectPending(el);
          }
        }
      } else if (record.type === "childList") {
        for (const node of record.addedNodes) {
          scanSubtree(node);
        }
      }
    }
  }

  const observer = new MutationObserver((records) => {
    processRecords(records);
  });

  observer.observe(document, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["data-reveal-state"],
    attributeOldValue: true,
  });

  scanDocument();

  window.__revealProbe = {
    snapshot(disconnect = false) {
      processRecords(observer.takeRecords());
      scanDocument();
      if (disconnect) {
        observer.disconnect();
      }
      return {
        states: states.slice(),
        uniqueStates: Array.from(new Set(states)),
        responseCount: seenResponses.size,
        skipButtonSeen,
        pendingNodeSeen,
        nonEmptyPendingSeen,
        pendingSamples: pendingSamples.slice(),
      };
    },
    disconnect() {
      observer.disconnect();
    },
  };
})();
"""


def _install_reveal_probe(page) -> None:
    """Install a MutationObserver before navigation/render to catch even 1-frame reveal replays."""
    page.evaluate(_REVEAL_PROBE_SCRIPT)


def _install_reveal_probe_on_next_load(page) -> None:
    """Install the same MutationObserver at document creation before page.reload()."""
    page.add_init_script(_REVEAL_PROBE_SCRIPT)


def _assert_no_reveal_replay(
    page,
    *,
    min_response_count: int = 1,
    disconnect: bool = False,
) -> dict:
    probe = page.evaluate(
        "(disconnect) => window.__revealProbe.snapshot(disconnect)",
        disconnect,
    )
    states = probe["states"]
    assert probe["responseCount"] >= min_response_count, (
        f"Expected at least {min_response_count} mounted .live-response node(s), got {probe}"
    )
    assert states, f"Expected captured data-reveal-state values, got {probe}"
    assert states[0] == "complete", (
        f"First captured data-reveal-state must be 'complete', got {probe}"
    )
    assert "revealing" not in states and set(states) == {"complete"}, (
        f"Unexpected reveal replay/state transition captured: {probe}"
    )
    assert not probe["skipButtonSeen"], (
        f"Skip reveal button must never appear during non-replaying render: {probe}"
    )
    assert not probe["pendingNodeSeen"] and not probe["nonEmptyPendingSeen"], (
        f"Pending reveal spans must never appear during non-replaying render: {probe}"
    )
    return probe


def _normalized_text(locator) -> str:
    return " ".join((locator.text_content() or "").split())


class _HoldComposeProvider(FakeProvider):
    """Pauses composition until released by the test so the browser observes `event: preview` live."""

    def __init__(self) -> None:
        super().__init__()
        self.hold_enabled = True
        self.entered = threading.Event()
        self.release = threading.Event()

    async def compose_grounded_answer(self, packet, *, timeout_seconds=None):
        if self.hold_enabled:
            self.entered.set()
            while not self.release.is_set():
                await asyncio.sleep(0.02)
        return await super().compose_grounded_answer(packet, timeout_seconds=timeout_seconds)


@pytest.fixture
def gated_preview_server(tmp_path: Path) -> Iterator[_HoldComposeProvider]:
    assert (ROOT / "frontend/dist/index.html").exists(), "Build frontend before live browser tests"
    provider = _HoldComposeProvider()
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    settings = Settings(
        _env_file=None,
        deployment_mode="local",
        public_base_url=E2E_BASE_URL,
        cors_origins=E2E_BASE_URL,
        llm_provider="fake",
        db_path=store.path,
        statutes_db_path=pipeline.settings.statutes_db_path,
        attachment_temp_dir=tmp_path / "browser-attachments",
    )
    pipeline.settings = settings
    service = AttachmentService(
        pipeline.attachments,
        temp_dir=settings.attachment_temp_path,
        max_file_bytes=settings.max_attachment_bytes,
        max_pdf_pages=settings.max_attachment_pdf_pages,
        max_image_pixels=settings.max_attachment_image_pixels,
        max_extracted_chars=settings.max_attachment_extracted_chars,
        low_confidence_threshold=settings.attachment_low_confidence_threshold,
        extraction_timeout_seconds=settings.attachment_extraction_timeout_seconds,
        worker=ApiExtractionWorker(),
    )
    app = create_app(
        settings,
        pipeline=pipeline,
        web_root=ROOT / "frontend/dist",
    )
    app.state.attachment_store = pipeline.attachments
    app.state.attachment_service = service
    config = uvicorn.Config(app, host="127.0.0.1", port=E2E_PORT, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{E2E_BASE_URL}/api/runtime-config", timeout=1.0)
            if resp.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        server.should_exit = True
        pytest.fail("Gated preview E2E server did not start in time")

    try:
        yield provider
    finally:
        provider.release.set()
        server.should_exit = True
        thread.join(timeout=5)


def test_waiting_preview_card_skippable_reveal_and_no_history_replay(
    gated_preview_server: _HoldComposeProvider,
    browser,  # noqa: F811
) -> None:
    provider = gated_preview_server
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(E2E_BASE_URL)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()
        field.fill(legacy.FOLLOWUP_MESSAGE)
        page.locator("#live-composer button[type=submit]").click()

        # 1. While LLM composition is paused, waiting preview card appears with verified statutes & evidence.
        assert provider.entered.wait(timeout=10), "compose_grounded_answer was not reached"
        preview_card = page.get_by_test_id("waiting-preview-card")
        expect(preview_card).to_be_visible(timeout=10000)
        expect(preview_card).to_contain_text("已核法条与证据准备预览")
        expect(preview_card).to_contain_text("已核法条")
        expect(preview_card).to_contain_text("证据准备方向")
        expect(preview_card).to_contain_text("中华人民共和国民法典")

        # 2. Release gate -> preview card collapses cleanly, finalized response starts smooth reveal with skip button.
        provider.release.set()
        expect(preview_card).to_have_count(0, timeout=10000)
        expect(page.locator(".plan-document-box")).to_be_visible(timeout=10000)

        skip_btn = page.get_by_role("button", name="跳过逐字显现，直接显示全文", exact=True)
        expect(skip_btn).to_be_visible(timeout=3000)
        expect(page.locator(".live-response").first).to_have_attribute("data-reveal-state", "revealing")
        expect(page.locator(".live-response .reveal-pending").first).to_be_attached()

        # 3. Clicking skip immediately displays full text and removes skip button + pending spans.
        skip_btn.focus()
        page.keyboard.press("Enter")
        expect(skip_btn).to_have_count(0, timeout=3000)
        expect(page.locator(".live-response").first).to_have_attribute("data-reveal-state", "complete")
        expect(page.locator(".live-response .reveal-pending")).to_have_count(0)
        expected_plan_text = _normalized_text(page.locator(".plan-document-box"))
        assert expected_plan_text

        # 4. Reload & open historical session -> NEVER replays reveal animation.
        _install_reveal_probe_on_next_load(page)
        page.reload()
        expect(page.locator("#live-message")).to_be_enabled()
        page.locator(".live-sidebar .live-history-open").first.click()
        expect(page.locator(".plan-document-box")).to_be_visible(timeout=10000)
        _assert_no_reveal_replay(page, min_response_count=1, disconnect=False)
        expect(page.locator(".live-response").first).to_have_attribute(
            "data-reveal-state", "complete", timeout=500
        )
        expect(page.get_by_role("button", name="跳过逐字显现，直接显示全文")).to_have_count(0)
        expect(page.locator(".live-response .reveal-pending")).to_have_count(0)
        assert _normalized_text(page.locator(".plan-document-box")) == expected_plan_text

        page.wait_for_timeout(200)
        _assert_no_reveal_replay(page, min_response_count=1, disconnect=True)
        assert _normalized_text(page.locator(".plan-document-box")) == expected_plan_text
        assert not errors
    finally:
        context.close()


def test_prefers_reduced_motion_renders_finalized_turn_immediately(
    gated_preview_server: _HoldComposeProvider,
    browser,  # noqa: F811
) -> None:
    provider = gated_preview_server
    provider.hold_enabled = False
    context = browser.new_context(
        viewport={"width": 1440, "height": 900},
        reduced_motion="reduce",
    )
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(E2E_BASE_URL)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()
        _install_reveal_probe(page)
        field.fill(legacy.FOLLOWUP_MESSAGE)
        page.locator("#live-composer button[type=submit]").click()

        expect(page.locator(".plan-document-box")).to_be_visible(timeout=15000)
        _assert_no_reveal_replay(page, min_response_count=1, disconnect=False)
        expect(page.locator(".live-response").first).to_have_attribute(
            "data-reveal-state", "complete", timeout=500
        )
        expect(page.get_by_role("button", name="跳过逐字显现，直接显示全文")).to_have_count(0)
        expect(page.locator(".live-response .reveal-pending")).to_have_count(0)
        plan_text = _normalized_text(page.locator(".plan-document-box"))
        summary_text = _normalized_text(page.locator(".verdict-summary-text"))
        assert plan_text and summary_text

        page.wait_for_timeout(200)
        _assert_no_reveal_replay(page, min_response_count=1, disconnect=True)
        assert _normalized_text(page.locator(".plan-document-box")) == plan_text
        assert _normalized_text(page.locator(".verdict-summary-text")) == summary_text
        assert not errors
    finally:
        context.close()


def test_popstate_back_and_forward_during_reveal_never_replays(
    gated_preview_server: _HoldComposeProvider,
    browser,  # noqa: F811
) -> None:
    """Browser back/forward (popstate) away from consultation mid-reveal (without clicking skip)
    and returning to the same case must render full text immediately with no rollback or replay."""
    provider = gated_preview_server
    provider.hold_enabled = False
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(E2E_BASE_URL)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()

        # 1. Establish a same-case session first (turn 1).
        field.fill(legacy.FIRST_MESSAGE)
        page.locator("#live-composer button[type=submit]").click()
        expect(page.locator(".live-response")).to_have_count(1, timeout=15000)
        expect(page).to_have_url(re.compile(r"[?&]case=[0-9a-f-]+"), timeout=10000)
        case_url = page.url

        # 2. Push a same-case tools entry into browser history, then return to consultation
        #    so browser Back (`popstate`) navigates to the same-case tools view.
        tools_url_pattern = re.compile(r"(?=.*[?&]view=tools)(?=.*[?&]case=[0-9a-f-]+)")
        page.get_by_role("button", name="法规查询", exact=True).click()
        expect(page).to_have_url(tools_url_pattern, timeout=5000)
        page.get_by_role("button", name="智能咨询", exact=True).click()
        expect(page).to_have_url(case_url, timeout=5000)
        expect(page.locator(".live-response")).to_have_count(1, timeout=10000)

        # 3. Trigger finalized initial_plan reveal and catch it mid-flight (do NOT click skip).
        provider.entered.clear()
        provider.release.clear()
        provider.hold_enabled = True
        case_field = page.locator("#live-message")
        expect(case_field).to_be_enabled()
        case_field.fill(legacy.FOLLOWUP_MESSAGE)
        page.locator("#case-send").click()

        assert provider.entered.wait(timeout=10), "compose_grounded_answer was not reached"
        provider.release.set()

        latest_response = page.locator(".live-response").nth(1)
        expect(latest_response).to_be_visible(timeout=10000)
        expect(latest_response).to_have_attribute("data-reveal-state", "revealing", timeout=3000)
        expect(latest_response.locator(".reveal-pending").first).to_be_attached()
        expect(page.get_by_role("button", name="跳过逐字显现，直接显示全文", exact=True)).to_be_visible()
        expected_plan_text = _normalized_text(latest_response.locator(".plan-document-box"))
        assert expected_plan_text

        # 4. Mid-reveal, navigate back via browser history (`popstate`) to the same-case tools view.
        page.go_back()
        expect(page).to_have_url(tools_url_pattern, timeout=5000)
        expect(page.locator(".live-response")).to_have_count(0, timeout=5000)

        # 5. Install MutationObserver BEFORE history forward (`popstate`) back to consultation so
        #    even a single frame of `data-reveal-state="revealing"`, skip button, or pending text fails.
        _install_reveal_probe(page)
        page.go_forward()
        expect(page).to_have_url(case_url, timeout=5000)
        expect(page.locator(".plan-document-box")).to_be_visible(timeout=10000)
        expect(page.locator(".live-response")).to_have_count(2, timeout=5000)

        returned_latest = page.locator(".live-response").nth(1)
        _assert_no_reveal_replay(page, min_response_count=2, disconnect=False)
        expect(returned_latest).to_have_attribute("data-reveal-state", "complete", timeout=500)
        expect(page.get_by_role("button", name="跳过逐字显现，直接显示全文")).to_have_count(0)
        expect(page.locator(".live-response .reveal-pending")).to_have_count(0)
        assert _normalized_text(returned_latest.locator(".plan-document-box")) == expected_plan_text

        # Wait briefly and verify no rollback / replay starts asynchronously.
        page.wait_for_timeout(200)
        _assert_no_reveal_replay(page, min_response_count=2, disconnect=True)
        expect(returned_latest).to_have_attribute("data-reveal-state", "complete", timeout=500)
        expect(page.get_by_role("button", name="跳过逐字显现，直接显示全文")).to_have_count(0)
        expect(page.locator(".live-response .reveal-pending")).to_have_count(0)
        assert _normalized_text(returned_latest.locator(".plan-document-box")) == expected_plan_text
        assert not errors
    finally:
        context.close()
