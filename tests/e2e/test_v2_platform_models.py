"""Platform picker acceptance uses a synthetic server provider, never real credit."""
import re

import pytest
from playwright.sync_api import expect

from app.providers.catalog import ProviderCatalog, ProviderResolver
from app.providers.qwen import QWEN_PLATFORM_MODELS
from tests.test_platform_qwen import QwenFake
from tests.e2e.test_v2_production_ui import (
    OUT, local, vue_entry, browser, playwright, local_full_test_server,
)


@pytest.fixture
def qwen_platform(monkeypatch):
    settings_type = local.Settings
    build = local.make_pipeline

    def settings(**kwargs):
        return settings_type(**(kwargs | {
            "qwen_api_key": "server-browser-sentinel", "deepseek_api_key": None, "zhipu_api_key": None,
        }))

    def pipeline(*args, **kwargs):
        result, store = build(*args, **kwargs)
        result.settings = result.settings.model_copy(update={
            "qwen_api_key": settings().qwen_api_key, "deepseek_api_key": None, "zhipu_api_key": None,
        })
        providers = {"fake": result.provider, "qwen": QwenFake()}
        for provider_id, model in QWEN_PLATFORM_MODELS.items():
            provider = QwenFake()
            provider.name = provider_id
            provider.model = model
            providers[provider_id] = provider
        result.provider_resolver = ProviderResolver(ProviderCatalog.from_settings(result.settings), providers)
        return result, store

    monkeypatch.setattr(local, "Settings", settings)
    monkeypatch.setattr(local, "make_pipeline", pipeline)


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844), (324, 700)])
def test_picker_keeps_draft_and_material_then_sends_platform_id(
    qwen_platform, local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.post_data_json)
        if r.method == "POST" and r.url.endswith("/api/consult/stream") else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator("#live-message")
        submit = page.locator("#live-composer button[type=submit]")
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        submit.click()
        expect(page.locator(".plan-document-box")).to_be_visible(timeout=15000)
        expect(field).to_be_enabled()
        assert len(requests) == 1
        draft = "如果房东拿不出扣款凭证，我该怎么要求退还押金？"
        confirmed_text = "我已退房，房东扣了2000元押金，未提供扣款凭证。"
        field.fill(draft)
        page.locator("#live-file-input").set_input_files(local.ATTACHMENT_PATH)
        materials = page.get_by_role("dialog", name="发送前核对材料", exact=True)
        expect(materials).to_be_visible(timeout=15000)
        materials.get_by_label("核对并编辑全文", exact=True).fill(confirmed_text)
        with page.expect_response(lambda response: response.request.method == "PATCH"
                                  and "/api/attachments/" in response.url) as confirmed:
            materials.get_by_role("button", name="确认并使用这些文字", exact=True).click()
        assert confirmed.value.ok
        attachment_id = confirmed.value.json()["id"]
        expect(materials.get_by_text("已确认，可发送", exact=True)).to_be_visible()
        materials.get_by_role("button", name="完成核对", exact=True).click()
        expect(materials).to_have_count(0)
        docked = page.get_by_role("region", name="待发送材料", exact=True)
        expect(docked).to_contain_text("材料 (1/3)")
        trigger = page.locator("#live-composer").get_by_role("button", name="选择咨询模型", exact=True)
        trigger.click()
        menu = page.get_by_role("listbox", name="咨询模型列表")
        expect(menu).to_be_visible()
        expect(menu.get_by_role("option", name="DeepSeek", exact=False)).to_have_attribute("aria-disabled", "true")
        menu.get_by_role("option", name="Qwen3.8-27B", exact=False).click()
        expect(menu).to_have_count(0)
        expect(trigger).to_contain_text("Qwen3.8-27B")
        expect(field).to_have_value(draft)
        expect(docked).to_contain_text("材料 (1/3)")
        expect(docked.get_by_text("已确认", exact=True)).to_be_visible()
        assert len(requests) == 1
        expect(page.locator(".live-turn")).to_have_count(1)
        trigger.press("Enter")
        expect(menu).to_be_visible()
        expect(menu.get_by_role("option", name="Qwen3.8-27B", exact=False)).to_have_attribute("aria-selected", "true")
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / f"platform-model-picker-{width}.png"))
        box = menu.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1
        assert box["y"] >= 0 and box["y"] + box["height"] <= height + 1
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()
        submit.click()
        expect(page.locator(".live-turn")).to_have_count(2, timeout=15000)
        expect(field).to_be_enabled()
        assert len(requests) == 2
        assert requests[1]["message"] == draft
        assert requests[1]["provider_id"] == "qwen"
        assert requests[1]["attachment_ids"] == [attachment_id]
        bound = page.locator(".live-turn").last.locator(".live-bound-materials .live-attachment")
        expect(bound).to_have_count(1)
        expect(bound).to_contain_text(confirmed_text)
        assert "custom_provider" not in requests[1]
        assert "server-browser-sentinel" not in str(requests)
        assert "server-browser-sentinel" not in page.locator("body").inner_text()
        assert "server-browser-sentinel" not in page.evaluate("JSON.stringify([localStorage,sessionStorage])")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors
    finally:
        context.close()


def test_picker_directory_retry_outside_and_keyboard(qwen_platform, local_full_test_server, browser):
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    try:
        page.route("**/api/providers", lambda route: route.fulfill(status=503, json={"detail": "unavailable"}))
        page.goto(local.BASE_URL)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()
        trigger = page.locator("#live-composer").get_by_role("button", name="选择咨询模型", exact=True)
        trigger.click()
        menu = page.get_by_role("listbox", name="咨询模型列表")
        expect(menu).to_contain_text("加载平台模型目录失败")
        expect(menu.get_by_role("option")).to_have_count(0)
        page.unroute("**/api/providers")
        menu.get_by_role("button", name="重试", exact=True).click()
        options = menu.get_by_role("option")
        expect(options).to_have_count(6)
        assert {option.get_attribute("id").split("-opt-")[-1] for option in options.all()} == {
            "fake", "deepseek", "qwen", "qwen_flash", "qwen_glm", "qwen_kimi",
        }
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()
        trigger.press("ArrowDown")
        expect(menu).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(menu).to_have_attribute("aria-activedescendant", re.compile("-opt-qwen$"))
        page.keyboard.press("Enter")
        expect(trigger).to_contain_text("Qwen3.8-27B")
        trigger.click()
        # The popover covers the textarea centre. Click its uncovered right edge
        # so this actually exercises an outside pointer event.
        field.click(position={"x": field.bounding_box()["width"] - 5, "y": 5})
        expect(menu).to_have_count(0)
        expect(field).to_be_focused()
        expect(page.locator(".live-turn")).to_have_count(0)
    finally:
        context.close()


def test_platform_choice_deactivates_byok_without_sending_its_key(qwen_platform, local_full_test_server, browser):
    from tests.e2e.test_v2_custom_models import configure, KEY
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    requests = []
    page.on("request", lambda r: requests.append(r.post_data_json)
        if r.method == "POST" and r.url.endswith("/api/consult/stream") else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator("#live-message")
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        dialog = configure(page)
        dialog.locator("#custom-data-consent").check()
        dialog.get_by_role("button", name="保存设置", exact=True).click()
        expect(dialog).to_have_count(0)
        trigger = page.locator("#live-composer").get_by_role("button", name="选择咨询模型", exact=True)
        trigger.click()
        page.get_by_role("listbox").get_by_role("option", name="Qwen3.8-27B", exact=False).click()
        expect(field).to_have_value(local.FOLLOWUP_MESSAGE)
        assert requests == []
        page.locator("#live-composer button[type=submit]").click()
        expect(page.locator(".live-turn")).to_have_count(1, timeout=15000)
        assert len(requests) == 1 and requests[0]["provider_id"] == "qwen"
        assert "custom_provider" not in requests[0] and KEY not in str(requests)
    finally:
        context.close()
