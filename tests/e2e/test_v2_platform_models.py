"""Platform picker acceptance uses a synthetic server provider, never real credit."""
import pytest
from playwright.sync_api import expect

from app.providers.catalog import ProviderCatalog, ProviderResolver
from tests.test_platform_qwen import QwenFake
from tests.e2e.test_v2_production_ui import (
    OUT, local, vue_entry, browser, playwright, local_full_test_server,
)


@pytest.fixture
def qwen_platform(monkeypatch):
    settings_type = local.Settings
    build = local.make_pipeline

    def settings(**kwargs):
        return settings_type(**(kwargs | {"qwen_api_key": "server-browser-sentinel", "deepseek_api_key": None}))

    def pipeline(*args, **kwargs):
        result, store = build(*args, **kwargs)
        result.settings = result.settings.model_copy(update={"qwen_api_key": settings().qwen_api_key, "deepseek_api_key": None})
        result.provider_resolver = ProviderResolver(ProviderCatalog.from_settings(result.settings),
            {"fake": result.provider, "qwen": QwenFake()})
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
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator("#live-file-input").set_input_files(local.ATTACHMENT_PATH)
        materials = page.locator(".live-materials")
        expect(materials).to_be_visible(timeout=15000)
        materials.get_by_role("button", name="确认并使用这些文字", exact=True).click()
        expect(materials.get_by_text("已确认，可发送", exact=True)).to_be_visible()
        trigger = page.locator("#live-composer").get_by_role("button", name="选择咨询模型", exact=True)
        trigger.click()
        menu = page.get_by_role("listbox", name="咨询模型列表")
        expect(menu).to_be_visible()
        expect(menu.get_by_role("option", name="DeepSeek", exact=False)).to_have_attribute("aria-disabled", "true")
        menu.get_by_role("option", name="Qwen3.8-27B", exact=False).click()
        expect(menu).to_have_count(0)
        expect(trigger).to_contain_text("Qwen3.8-27B")
        expect(field).to_have_value(local.FOLLOWUP_MESSAGE)
        assert requests == []
        expect(page.locator(".live-turn")).to_have_count(0)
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
        page.locator("#live-composer button[type=submit]").click()
        expect(page.locator(".live-turn")).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        assert len(requests) == 1
        assert requests[0]["provider_id"] == "qwen"
        assert len(requests[0]["attachment_ids"]) == 1
        assert "custom_provider" not in requests[0]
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
        expect(menu.get_by_role("option")).to_have_count(3)
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()
        trigger.press("ArrowDown")
        expect(menu).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(menu).to_have_attribute("aria-activedescendant", __import__("re").compile("-opt-qwen$"))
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
