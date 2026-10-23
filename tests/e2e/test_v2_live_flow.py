"""Real Vue DOM with an isolated fake backend; never production or real models."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
import tests.e2e.test_local_full_test_flow as legacy
from tests.e2e.test_local_full_test_flow import browser, playwright, local_full_test_server

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture(autouse=True)
def vue_entry(monkeypatch):
    original = legacy.create_app
    assert (ROOT / 'frontend/dist/index.html').exists(), 'Build frontend before live browser tests'
    monkeypatch.setattr(legacy, 'create_app', lambda *args, **kwargs: original(*args, **kwargs, web_root=ROOT / 'frontend/dist'))

@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_live_consult_history_and_compact_composer(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width':width, 'height':height})
    page = context.new_page()
    errors=[]
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.goto(legacy.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        page.locator('#live-message').fill(legacy.FIRST_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(page.locator('#live-message')).to_be_enabled()
        page.locator('#live-message').fill(legacy.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        expect(page.locator('.live-turn')).to_have_count(2)
        expect(page.locator('.live-turn').first.locator('.live-questions.is-answered')).to_be_visible()
        expect(page.get_by_role('button', name='跳至最新答复')).to_be_visible()
        expect(page.locator('.generation-disclosure').last).to_contain_text('未调用真实大模型')
        page.locator('.plan-document-box').click()
        textarea=page.locator('#live-message')
        # Locator assertions retry without CSP-blocked string evaluation.
        expect(textarea).to_have_css('height', __import__('re').compile(r'^(34|36)px$'))
        assert textarea.bounding_box()['height'] <= 45
        textarea.focus()
        expect(page.locator('.compact-composer')).to_have_class(__import__('re').compile('is-expanded'))
        textarea.fill('补充事实。'*150)
        assert textarea.evaluate('(el) => el.scrollHeight > el.clientHeight')
        assert textarea.bounding_box()['height'] <= 140
        textarea.fill('')
        page.locator('.plan-document-box').click()
        page.locator('#thread').evaluate('(el) => { el.scrollTop = el.scrollHeight; }')
        expect(textarea).to_be_in_viewport()
        expect(page.locator('#case-send')).to_be_in_viewport()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.reload()
        expect(page.locator('#live-message')).to_be_enabled()
        if width <= 900:
            page.get_by_role('button', name='查看历史咨询记录').click()
            history=page.get_by_role('dialog').locator('.live-history-open').first
        else:
            history=page.locator('.live-sidebar .live-history-open').first
        history.click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=10000)
        expect(page.get_by_role('dialog')).to_have_count(0)
        expect(page.locator('.live-turn')).to_have_count(2)
        output = ROOT / '.tmp/v2-live-verified'
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / f'case-{width}.png'))
        assert not errors
    finally:
        context.close()

def test_live_home_attachment_requires_review_then_binds(local_full_test_server, browser):
    context = browser.new_context(viewport={'width':1440, 'height':900})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        page.locator('#live-message').fill(legacy.FOLLOWUP_MESSAGE)
        page.locator('#live-file-input').set_input_files(str(legacy.ATTACHMENT_PATH))
        review = page.get_by_role('button', name='确认并使用这些文字')
        expect(review).to_be_visible(timeout=15000)
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        output = ROOT / '.tmp/v2-live-verified'
        output.mkdir(parents=True, exist_ok=True)
        review.scroll_into_view_if_needed()
        page.screenshot(path=str(output / 'attachment-review.png'))
        review.click()
        expect(page.locator('.live-attachment')).to_contain_text('已确认，可发送')
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled()
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        page.locator('.live-bound-materials > summary').click()
        expect(page.locator('.live-bound-materials')).to_contain_text('本轮已使用')
        page.reload()
        expect(page.locator('.live-sidebar .live-history-open')).to_have_count(1)
        page.locator('.live-sidebar .live-history-open').click()
        expect(page.locator('.live-turn')).to_have_count(1)
        page.locator('.live-bound-materials > summary').click()
        expect(page.locator('.live-bound-materials')).to_contain_text('本轮已使用')
    finally:
        context.close()
