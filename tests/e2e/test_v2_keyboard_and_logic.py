from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from tests.e2e import test_local_full_test_flow as legacy
from tests.e2e.test_v2_live_flow import (
    browser,
    local_full_test_server,
    playwright,
    vue_entry,
)


OUT = Path(__file__).resolve().parents[2] / ".tmp/v2-logic-ui"


def record_consults(page):
    requests = []
    page.on("request", lambda request: requests.append(request) if (
        request.method == "POST"
        and urlsplit(request.url).path == "/api/consult/stream"
    ) else None)
    return requests


def send_with_enter(page, message, count):
    field = page.locator("#live-message")
    expect(field).to_be_enabled()
    field.fill(message)
    field.press("Enter")
    expect(page.locator(".live-turn")).to_have_count(count, timeout=15000)
    expect(field).to_be_enabled()
    expect(field).to_have_value("")


def facts_panel(page, width):
    if width <= 900:
        page.get_by_role("button", name="查看案件资料").filter(visible=True).click()
        return page.get_by_role("dialog").locator(".case-summary-panel")
    return page.locator(".live-details-sidebar .case-summary-panel")


def close_facts(page, width):
    if width <= 900:
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(0)


def assert_empty_facts(panel):
    section = panel.locator(".summary-section").filter(has_text="已整理事实")
    expect(section.locator(".dl-row")).to_have_count(0)
    expect(section).to_contain_text("暂未整理出可展示的关键事实")


@pytest.mark.parametrize("shortcut", ["Enter", "Control+Enter", "Meta+Enter"])
def test_home_and_followup_shortcuts_send_once(local_full_test_server, browser, shortcut):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    requests = record_consults(page)
    try:
        page.goto(legacy.BASE_URL)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()
        field.fill("房东不退押金")
        field.press(shortcut)
        expect(page.locator(".live-turn")).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        field.fill("押金2000元")
        field.press("Shift+Enter")
        expect(field).to_have_value("押金2000元\n")
        assert len(requests) == 1
        field.fill("押金2000元，房东扣500元，没有理由，合同没有约定可以扣。")
        field.press(shortcut)
        expect(page.locator(".live-turn")).to_have_count(2, timeout=15000)
        expect(page.locator(".plan-document-box")).to_be_visible()
        expect(field).to_be_enabled()
        field.fill("这一句暂不发送")
        field.dispatch_event("keydown", {"key": "Enter", "repeat": True})
        expect(field).to_have_value("这一句暂不发送")
        expect(page.locator(".live-turn")).to_have_count(2)
        assert len(requests) == 2
    finally:
        context.close()


@pytest.mark.parametrize("in_conversation", [False, True], ids=["home", "followup"])
@pytest.mark.parametrize("end_before_enter", [False, True], ids=["compose-enter-end", "compose-end-enter"])
def test_composition_confirmation_never_submits(
    local_full_test_server, browser, in_conversation, end_before_enter,
):
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    requests = record_consults(page)
    try:
        page.goto(legacy.BASE_URL)
        if in_conversation:
            send_with_enter(page, "房东不退押金", 1)
        original_count = len(requests)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()
        message = "押金总额2000元" if in_conversation else "租房子甲醛味道太重了"
        field.fill(message)
        field.evaluate("""(element, endBeforeEnter) => {
            element.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }));
            const finish = () => element.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true }));
            if (endBeforeEnter) finish();
            element.dispatchEvent(new KeyboardEvent('keydown', {
                key: 'Enter', code: 'Enter', keyCode: 13, which: 13,
                bubbles: true, cancelable: true, isComposing: false
            }));
            if (!endBeforeEnter) finish();
        }""", end_before_enter)
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        assert len(requests) == original_count
        expect(field).to_have_value(message)
        expect(page.locator(".live-turn")).to_have_count(original_count)
        field.dispatch_event("keydown", {"key": "Enter", "keyCode": 229, "which": 229})
        field.dispatch_event("keyup", {"key": "Enter"})
        page.wait_for_timeout(350)
        field.press("Enter")
        expect(page.locator(".live-turn")).to_have_count(original_count + 1, timeout=15000)
        expect(field).to_have_value("")
        assert len(requests) == original_count + 1
    finally:
        context.close()


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844), (324, 700)])
def test_question_amount_and_topic_switch_keep_live_facts_correct(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(legacy.BASE_URL)
        send_with_enter(page, "房东不退押金", 1)
        send_with_enter(page, "押金总额是2000元?", 2)
        expect(page.locator(".plan-document-box")).to_have_count(0)
        page.locator(".live-turn").last.scroll_into_view_if_needed()
        panel = facts_panel(page, width)
        assert_empty_facts(panel)
        expect(panel).not_to_contain_text("2000 元")
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / f"question-not-fact-{width}.png"))
        close_facts(page, width)

        send_with_enter(page, "押金2000元，房东扣500元，没有理由，合同没有约定可以扣。", 3)
        expect(page.locator(".plan-document-box")).to_be_visible()
        panel = facts_panel(page, width)
        expect(panel).to_contain_text("2000 元")
        expect(panel).to_contain_text("500 元")
        close_facts(page, width)

        send_with_enter(page, "不是押金问题，我说的是租房子甲醛味道太重了", 4)
        expect(page.locator('.live-response[data-turn-kind="unverified_guidance"]')).to_be_visible()
        expect(page.locator(".case-topic-tag")).to_have_text("一般房屋租赁")
        send_with_enter(page, "我应该收集什么材料？", 5)
        expect(page.locator(".case-topic-tag")).to_have_text("一般房屋租赁")
        page.locator(".live-turn").last.scroll_into_view_if_needed()
        page.screenshot(path=str(OUT / f"topic-switch-response-{width}.png"))
        panel = facts_panel(page, width)
        expect(panel).to_contain_text("一般处理思路")
        expect(panel).to_contain_text("一般房屋租赁")
        assert_empty_facts(panel)
        expect(panel).not_to_contain_text("2000 元")
        expect(panel).not_to_contain_text("当前扣减理由和合同依据不足")
        expect(panel).to_contain_text("历史方案")
        page.screenshot(path=str(OUT / f"topic-switch-facts-{width}.png"))
        close_facts(page, width)

        page.reload()
        expect(page.locator("#live-message")).to_be_enabled()
        if width <= 900:
            page.get_by_role("button", name="查看历史咨询记录").click()
            page.get_by_role("dialog").locator(".live-history-open").first.click()
        else:
            page.locator(".live-sidebar .live-history-open").first.click()
        expect(page.locator(".live-turn")).to_have_count(5)
        expect(page.locator(".case-topic-tag")).to_have_text("一般房屋租赁")
        panel = facts_panel(page, width)
        expect(panel).to_contain_text("一般处理思路")
        expect(panel).to_contain_text("一般房屋租赁")
        assert_empty_facts(panel)
        close_facts(page, width)
        page.locator(".live-turn").last.scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(OUT / f"topic-switch-restored-{width}.png"))
        assert not errors
    finally:
        context.close()
