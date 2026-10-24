"""Independent real-HTTP acceptance of personal action logs and summary downloads."""
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    OUT, local, vue_entry, browser, playwright, local_full_test_server,
)
from tests.e2e.test_v2_case_management import facts_dialog


def case_tool(page, name):
    button = page.get_by_role('button', name=name, exact=True).filter(visible=True)
    if not button.count():
        page.get_by_role('button', name='查看案件资料', exact=True).click()
        button = page.get_by_role('button', name=name, exact=True).filter(visible=True)
    button.first.click()
    title={'行动记录':'行动办理记录','导出摘要':'导出案件摘要'}[name]
    dialog = page.get_by_role('dialog', name=title, exact=True)
    expect(dialog).to_be_visible()
    return dialog


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_action_progress_and_explicit_export_keep_unsent_work(
    local_full_test_server, browser, tmp_path, width, height,
):
    context = browser.new_context(viewport={'width':width,'height':height}, accept_downloads=True)
    page = context.new_page()
    errors, consults, downloads = [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda r: consults.append(r.url) if r.method=='POST' and r.url.endswith('/api/consult/stream') else None)
    page.on('download', lambda d: downloads.append(d.suggested_filename))
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        expect(field).to_be_enabled()
        field.fill('DRAFT MUST REMAIN UNSENT')
        page.locator('#live-file-input').set_input_files({
            'name':'UNSENT-PRIVATE-MATERIAL.pdf','mimeType':'application/pdf',
            'buffer':local.ATTACHMENT_PATH.read_bytes(),
        })
        material = page.get_by_role('dialog', name='发送前核对材料', exact=True)
        expect(material).to_be_visible(timeout=15000)
        material.get_by_role('button', name='确认并使用这些文字', exact=True).click()
        close = material.get_by_role('button', name='关闭对话框', exact=True)
        expect(close).to_be_enabled()
        close.click()

        dialog = case_tool(page,'行动记录')
        status = dialog.get_by_label('第1步进度',exact=True)
        expect(status).to_have_value('pending')
        status.select_option('in_progress')
        note = '已整理付款凭证；尚未向对方发送。'
        dialog.get_by_label('第1步办理结果',exact=True).fill(note)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/actions')) as saved:
            dialog.get_by_role('button',name='保存第1步记录',exact=True).click()
        assert saved.value.status==200
        expect(dialog).not_to_contain_text('正在保存')
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        dialog = case_tool(page,'行动记录')
        expect(dialog.get_by_label('第1步进度',exact=True)).to_have_value('in_progress')
        expect(dialog.get_by_label('第1步办理结果',exact=True)).to_have_value(note)
        OUT.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(OUT/f'case-actions-{width}.png'),animations='disabled')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        note += '<script>window.BAD_EXPORT=1</script>'
        dialog.get_by_label('第1步办理结果',exact=True).fill(note)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/actions')) as saved:
            dialog.get_by_role('button',name='保存第1步记录',exact=True).click()
        assert saved.value.status==200
        expect(dialog).not_to_contain_text('正在保存')
        page.keyboard.press('Escape')

        export = case_tool(page,'导出摘要')
        expect(export.get_by_label('案件摘要纯文本预览',exact=True)).to_have_value(re.compile('已整理付款凭证'))
        assert not downloads, 'Opening the preview must not initiate a download'
        assert page.evaluate('window.BAD_EXPORT === undefined')
        assert export.locator('script').count()==0
        download_button=export.get_by_role('button',name='下载Markdown',exact=True)
        button_box=download_button.bounding_box()
        dialog_box=export.bounding_box()
        assert button_box['y']+button_box['height'] <= min(height,dialog_box['y']+dialog_box['height'])+1
        labels=export.locator('.meta-label')
        for label in labels.all():
            assert label.evaluate('(el)=>el.getBoundingClientRect().height <= parseFloat(getComputedStyle(el).lineHeight)*1.2')
        page.screenshot(path=str(OUT/f'case-export-{width}.png'),animations='disabled')
        with page.expect_download() as downloaded:
            export.get_by_role('button',name='下载Markdown',exact=True).click()
        result = downloaded.value
        assert re.fullmatch(r'weiquan-case-[0-9a-f-]{36}\.md',result.suggested_filename)
        path = tmp_path/result.suggested_filename
        result.save_as(path)
        text = path.read_text(encoding='utf-8-sig')
        assert '已整理付款凭证' in text and '&lt;script&gt;' in text
        assert 'UNSENT-PRIVATE-MATERIAL' not in text
        assert '原文来源' in text and 'https://' in text
        assert '本次导出未调用模型' in text
        page.keyboard.press('Escape')
        if width<1200:
            page.keyboard.press('Escape')
        expect(field).to_have_value('DRAFT MUST REMAIN UNSENT')
        expect(page.locator('#live-composer-dock')).to_contain_text('材料 (1/3)')
        expect(page.locator('.live-turn')).to_have_count(1)
        assert len(consults)==1 and not errors

        page.reload()
        expect(field).to_be_enabled()
        # Reload does not necessarily reopen the last case; select the saved history.
        from tests.e2e.test_v2_case_management import history_panel
        panel = history_panel(page)
        panel.locator('.live-history-open').first.click()
        expect(page.locator('.live-turn')).to_have_count(1)
        dialog = case_tool(page,'行动记录')
        expect(dialog.get_by_label('第1步进度',exact=True)).to_have_value('in_progress')
        expect(dialog.get_by_label('第1步办理结果',exact=True)).to_have_value(note)
        assert len(consults)==1 and not errors
    finally:
        context.close()


def test_fact_correction_invalidates_old_actions_and_export(local_full_test_server,browser):
    context = browser.new_context(viewport={'width':1440,'height':900})
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        field=page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        dialog=case_tool(page,'行动记录')
        dialog.get_by_label('第1步办理结果',exact=True).fill('OLD PERSONAL RESULT')
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/actions')) as saved:
            dialog.get_by_role('button',name='保存第1步记录',exact=True).click()
        assert saved.value.status==200
        expect(dialog).not_to_contain_text('正在保存')
        page.keyboard.press('Escape')
        facts=facts_dialog(page)
        facts.locator('.fact-field-card').filter(has_text='扣款金额').locator('input[type=number]').fill('300')
        facts.get_by_role('button',name='改动预览',exact=True).click()
        facts.get_by_role('button',name='确认并保存案情',exact=True).click()
        expect(facts).to_have_count(0)
        expect(page.locator('.live-turn')).to_have_count(2)
        dialog=case_tool(page,'行动记录')
        expect(dialog).to_contain_text('尚未按新事实重新分析')
        expect(dialog.get_by_label('第1步进度',exact=True)).to_have_count(0)
        page.keyboard.press('Escape')
        export=case_tool(page,'导出摘要')
        preview=export.get_by_label('案件摘要纯文本预览',exact=True)
        expect(preview).to_have_value(re.compile('尚未按新事实重新分析'))
        expect(preview).not_to_have_value(re.compile('OLD PERSONAL RESULT'))
        expect(preview).to_have_value(re.compile('未导出旧方案'))
    finally:
        context.close()


@pytest.mark.parametrize('tool,path', [('行动记录','actions'),('导出摘要','export')])
def test_case_tool_load_failure_is_retryable_without_unhandled_rejection(
    local_full_test_server,browser,tool,path,
):
    context=browser.new_context(viewport={'width':390,'height':844})
    page=context.new_page()
    errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    try:
        page.goto(local.BASE_URL)
        field=page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        pattern=f'**/api/sessions/*/{path}'
        page.route(pattern,lambda route:route.fulfill(status=503,content_type='application/json',body='{"detail":{"code":"temporarily_unavailable","message":"Unavailable"}}'))
        dialog=case_tool(page,tool)
        expect(dialog.get_by_role('alert').first).to_be_visible()
        expect(dialog).not_to_contain_text('当前暂无可编辑的行动方案')
        retry=dialog.get_by_role('button',name=re.compile('重试|重新加载|刷新')).first
        expect(retry).to_be_enabled()
        with page.expect_response(lambda r:r.url.endswith('/'+path) and r.status==503):
            retry.click()
        expect(retry).to_be_enabled()
        page.unroute(pattern)
        retry.click()
        if path=='actions':
            expect(dialog.get_by_label('第1步进度',exact=True)).to_be_visible()
        else:
            expect(dialog.get_by_label('案件摘要纯文本预览',exact=True)).to_have_value(re.compile('维权案件摘要'))
        assert not errors
    finally:
        context.close()


def test_action_conflict_keeps_edit_and_offers_record_review(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':390,'height':844})
    page=context.new_page()
    try:
        page.goto(local.BASE_URL)
        field=page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        dialog=case_tool(page,'行动记录')
        notes=dialog.get_by_label('第1步办理结果',exact=True)
        notes.fill('保留尚未保存的办理记录')
        pattern='**/api/sessions/*/actions'
        def conflict(route):
            if route.request.method=='PATCH':
                route.fulfill(status=409,content_type='application/json',body='{"detail":{"code":"consultation_conflict","message":"Conflict"}}')
            else:
                route.continue_()
        page.route(pattern,conflict)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/actions')) as response:
            dialog.get_by_role('button',name='保存第1步记录',exact=True).click()
        assert response.value.status==409
        expect(dialog.get_by_role('alert')).to_contain_text(re.compile('刷新|核对'))
        expect(notes).to_have_value('保留尚未保存的办理记录')
        page.unroute(pattern)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/actions')) as response:
            dialog.get_by_role('button',name='保存第1步记录',exact=True).click()
        assert response.value.status==200
    finally:
        context.close()
