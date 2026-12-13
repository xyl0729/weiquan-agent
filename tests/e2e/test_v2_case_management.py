"""Independent acceptance of case controls on real HTTP with offline models."""
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    OUT, local, vue_entry, browser, playwright, local_full_test_server,
)


def history_panel(page):
    panel = page.locator('.live-history').filter(visible=True)
    if panel.count() == 0:
        page.get_by_role('button', name='查看历史咨询记录', exact=True).click()
        panel = page.locator('.live-history').filter(visible=True)
    return panel.last


def history_action(panel, name):
    action = panel.get_by_role('button', name=name, exact=True).first
    if not action.is_visible():
        panel.get_by_role('button', name='更多操作', exact=True).first.click()
    return action


def facts_dialog(page):
    button = page.get_by_role('button', name='核对案件事实', exact=True)
    if button.count() == 0:
        page.get_by_role('button', name='查看案件资料', exact=True).click()
        button = page.get_by_role('button', name='核对案件事实', exact=True)
    button.filter(visible=True).first.click()
    dialog = page.get_by_role('dialog', name='核对案件事实', exact=True)
    expect(dialog).to_be_visible()
    expect(dialog.locator('.fact-field-card')).not_to_have_count(0)
    return dialog


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_history_search_rename_pin_archive_restore_preserves_current_draft(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={'width':width,'height':height})
    page = context.new_page()
    errors, calls = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: calls.append(r.url) if r.method == 'POST' and r.url.endswith('/api/consult/stream') else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        field.fill('DRAFT MUST SURVIVE CASE ORGANIZATION')
        panel = history_panel(page)
        history_action(panel, '修改咨询标题').click()
        title = panel.get_by_role('textbox', name='修改咨询标题', exact=True)
        title.fill('押金案件验收记录')
        title.press('Enter')
        expect(panel.locator('.live-history-open')).to_contain_text('押金案件验收记录')
        history_action(panel, '置顶咨询').click()
        expect(panel.locator('.pinned-indicator-icon')).to_have_count(1)
        search = panel.get_by_role('searchbox', name='搜索咨询记录', exact=True)
        search.fill('没有这个案件')
        search.press('Enter')
        expect(panel.locator('.live-history-open')).to_have_count(0)
        search.fill('押金案件验收记录')
        search.press('Enter')
        expect(panel.locator('.live-history-open')).to_have_count(1)
        history_action(panel, '归档咨询').click()
        expect(panel.locator('.live-history-open')).to_have_count(0)
        panel.get_by_role('tab', name='已归档', exact=True).click()
        expect(panel.locator('.live-history-open')).to_have_count(1)
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / f'case-history-{width}.png'), animations='disabled')
        history_action(panel, '恢复咨询').click()
        expect(panel.locator('.live-history-open')).to_have_count(0)
        panel.get_by_role('tab', name=re.compile('进行中|未归档')).click()
        expect(panel.locator('.live-history-open')).to_have_count(1)
        if width < 1200:
            page.keyboard.press('Escape')
        expect(field).to_have_value('DRAFT MUST SURVIVE CASE ORGANIZATION')
        expect(page.locator('.live-turn')).to_have_count(1)
        assert len(calls) == 1 and not errors
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_explicit_fact_review_keeps_draft_material_and_historical_plan(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={'width':width,'height':height})
    page = context.new_page()
    errors, reviews, consultations = [], [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    def observed(r):
        if r.method == 'POST' and r.url.endswith('/facts'):
            reviews.append(r.post_data_json)
        if r.method == 'POST' and r.url.endswith('/api/consult/stream'):
            consultations.append(r.url)
    page.on('request', observed)
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        original = page.locator('.live-turn').first.locator('.plan-document-box').inner_text()
        field.fill('DRAFT AND MATERIAL MUST STAY UNSENT')
        page.locator('#live-file-input').set_input_files(local.ATTACHMENT_PATH)
        material = page.get_by_role('dialog', name='发送前核对材料', exact=True)
        expect(material).to_be_visible(timeout=15000)
        material.get_by_role('button', name='确认并使用这些文字', exact=True).click()
        # Confirmation is asynchronous; closing while busy is deliberately blocked.
        close = material.get_by_role('button', name='关闭对话框', exact=True)
        expect(close).to_be_enabled()
        close.click()
        expect(material).to_have_count(0)
        dialog = facts_dialog(page)
        row = dialog.locator('.fact-field-card').filter(has_text='扣款金额')
        row.locator('input[type=number]').fill('300')
        dialog.get_by_role('button', name='改动预览', exact=True).click()
        expect(dialog).to_contain_text('300')
        assert not reviews and len(consultations) == 1
        page.screenshot(path=str(OUT / f'case-fact-preview-{width}.png'), animations='disabled')
        dialog.get_by_role('button', name='确认并保存案情', exact=True).click()
        expect(dialog).to_have_count(0, timeout=15000)
        expect(page.locator('.live-turn')).to_have_count(2)
        expect(field).to_have_value('DRAFT AND MATERIAL MUST STAY UNSENT')
        assert reviews[0]['updates'] == {'withheld_amount':300}
        assert len(reviews) == 1 and len(consultations) == 1
        expect(page.locator('.live-turn').last).to_contain_text('未调用模型')
        expect(page.locator('.live-turn').last).not_to_contain_text('暂无法确认模型调用情况')
        assert page.locator('.live-turn').first.locator('.plan-document-box').inner_text() == original
        expect(page.locator('#live-composer-dock')).to_contain_text('材料 (1/3)')
        page.locator('#live-composer-dock').get_by_role('button', name='查看材料', exact=True).click()
        material = page.get_by_role('dialog', name='发送前核对材料', exact=True)
        expect(material.get_by_text('selectable.pdf', exact=False).first).to_be_visible()
        material.get_by_role('button', name='关闭对话框', exact=True).click()
        if width == 324:
            notice = page.locator('.live-feedback-notice')
            expect(notice.get_by_role('button', name='关闭提示', exact=True)).to_be_visible()
            bounds = notice.bounding_box()
            details = page.get_by_role('button', name='查看案件资料', exact=True).bounding_box()
            assert bounds['y'] + bounds['height'] <= details['y']
        dialog = facts_dialog(page)
        row = dialog.locator('.fact-field-card').filter(has_text='扣款金额')
        expect(row.locator('input[type=number]')).to_have_value('300')
        expect(row).to_contain_text('已确认')
        page.keyboard.press('Escape')
        assert not errors and page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        context.close()
