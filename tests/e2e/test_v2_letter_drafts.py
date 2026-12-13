"""Independent acceptance of editable negotiation drafts on real offline HTTP."""
import re
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import OUT,local,vue_entry,browser,playwright,local_full_test_server
from tests.e2e.test_v2_case_management import history_panel,facts_dialog


def confirm_export_review(dialog):
    review=dialog.locator('.document-export-review')
    details=review.locator('> details')
    if details.count() and details.get_attribute('open') is None:
        details.locator('> summary').click()
    for box in review.locator('input[type=checkbox]').all():
        if not box.is_checked():
            box.check()


def open_letter(page):
    button=page.get_by_role('button',name='协商文书',exact=True).filter(visible=True)
    if not button.count():
        page.get_by_role('button',name='查看案件资料',exact=True).click()
        button=page.get_by_role('button',name='协商文书',exact=True).filter(visible=True)
    button.first.click()
    dialog=page.get_by_role('dialog',name='协商文书',exact=True)
    expect(dialog).to_be_visible()
    return dialog


def consult(page):
    page.goto(local.BASE_URL)
    field=page.locator('#live-message');expect(field).to_be_enabled()
    field.fill(local.FOLLOWUP_MESSAGE)
    page.locator('#live-composer button[type=submit]').click()
    expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
    expect(field).to_be_enabled()
    return field


@pytest.mark.parametrize('width,height',[(1440,900),(390,844),(324,700)])
def test_letter_save_preview_download_discard_and_refresh_preserve_consultation(
    local_full_test_server,browser,tmp_path,width,height,
):
    context=browser.new_context(viewport={'width':width,'height':height},accept_downloads=True,
        permissions=['clipboard-read','clipboard-write'])
    page=context.new_page();errors=[];calls=[];downloads=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('request',lambda r:calls.append(r.url) if r.method=='POST' and r.url.endswith('/api/consult/stream') else None)
    page.on('download',lambda d:downloads.append(d.suggested_filename))
    try:
        field=consult(page)
        original=page.locator('.plan-document-box').inner_text()
        field.fill('DRAFT MUST STAY UNSENT')
        page.locator('#live-file-input').set_input_files({'name':'UNSENT-PRIVATE.pdf','mimeType':'application/pdf','buffer':local.ATTACHMENT_PATH.read_bytes()})
        material=page.get_by_role('dialog',name='发送前核对材料',exact=True)
        expect(material).to_be_visible(timeout=15000)
        material.get_by_role('button',name='确认并使用这些文字',exact=True).click()
        expect(material.get_by_role('button',name='关闭对话框',exact=True)).to_be_enabled()
        material.get_by_role('button',name='关闭对话框',exact=True).click()
        dialog=open_letter(page)
        title=dialog.get_by_label('文书标题',exact=True);body=dialog.get_by_label('文书正文',exact=True)
        expect(body).not_to_have_value('')
        title.fill('../我的协商稿')
        saved_body='您好，请核对押金扣减依据。我已整理合同和付款凭证。'
        body.fill(saved_body)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/letter')) as response:
            dialog.get_by_role('button',name='保存草稿',exact=True).click()
        assert response.value.status==200
        expect(dialog.get_by_role('button',name='关闭对话框',exact=True)).to_be_enabled()
        page.keyboard.press('Escape');expect(dialog).to_have_count(0)
        dialog=open_letter(page)
        expect(dialog.get_by_label('文书正文',exact=True)).to_have_value(saved_body)
        OUT.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(OUT/f'letter-editor-{width}.png'),animations='disabled')
        edited=saved_body+'\n<script>window.BAD_LETTER=1</script>\n这段编辑尚未保存。'
        dialog.get_by_label('文书正文',exact=True).fill(edited)
        dialog.get_by_role('button',name='预览文书',exact=True).click()
        preview=dialog.get_by_label('文书纯文本预览',exact=True)
        if preview.evaluate('(el)=>el instanceof HTMLTextAreaElement'):
            expect(preview).to_have_value(re.compile('这段编辑尚未保存'))
        else:
            expect(preview).to_contain_text('这段编辑尚未保存')
        assert not downloads and page.evaluate('window.BAD_LETTER === undefined')
        assert not dialog.locator('script').count()
        download=dialog.get_by_role('button',name='下载TXT',exact=True)
        box=download.bounding_box();container=dialog.bounding_box()
        assert box['y']+box['height']<=min(height,container['y']+container['height'])+1
        page.screenshot(path=str(OUT/f'letter-preview-{width}.png'),animations='disabled')
        download.click()
        expect(dialog.locator('.document-export-review [role="alert"]')).to_be_visible()
        assert not downloads
        confirm_export_review(dialog)
        with page.expect_download() as pending:download.click()
        result=pending.value
        assert re.fullmatch(r'[A-Za-z0-9_-]+\.txt',result.suggested_filename)
        file=tmp_path/result.suggested_filename;result.save_as(file)
        text=file.read_text(encoding='utf-8-sig')
        assert edited in text and '草稿' in text and 'UNSENT-PRIVATE' not in text
        dialog.get_by_role('button',name='复制正文',exact=True).click()
        page.wait_for_function('(expected)=>navigator.clipboard.readText().then(text=>text.includes(expected))',arg=edited)
        dialog.get_by_role('button',name='返回编辑',exact=True).click()
        dialog.get_by_role('button',name='关闭对话框',exact=True).click()
        expect(dialog.get_by_role('button',name='继续编辑',exact=True)).to_be_visible()
        confirmation=dialog.get_by_role('alertdialog',name='未保存修改提示',exact=True)
        assert confirmation.evaluate('(el)=>el.contains(document.activeElement)')
        for key in ('Tab','Shift+Tab'):
            page.keyboard.press(key)
            assert confirmation.evaluate('(el)=>el.contains(document.activeElement)')
        page.keyboard.press('Escape')
        expect(confirmation).to_have_count(0)
        expect(dialog.get_by_label('文书正文',exact=True)).to_have_value(edited)
        dialog.get_by_role('button',name='关闭对话框',exact=True).click()
        dialog.get_by_role('button',name='继续编辑',exact=True).click()
        expect(dialog.get_by_label('文书正文',exact=True)).to_have_value(edited)
        dialog.get_by_role('button',name='关闭对话框',exact=True).click()
        dialog.get_by_role('button',name=re.compile('放弃修改')).click()
        expect(dialog).to_have_count(0)
        expect(field).to_have_value('DRAFT MUST STAY UNSENT')
        expect(page.locator('#live-composer-dock')).to_contain_text('材料 (1/3)')
        assert page.locator('.plan-document-box').inner_text()==original
        assert len(calls)==1 and not errors
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.reload();expect(field).to_be_enabled()
        history_panel(page).locator('.live-history-open').first.click()
        expect(page.locator('.live-turn')).to_have_count(1)
        dialog=open_letter(page)
        expect(dialog.get_by_label('文书正文',exact=True)).to_have_value(saved_body)
        assert len(calls)==1 and not errors
    finally:context.close()


def test_letter_initial_seed_can_be_saved_without_artificial_edits(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':390,'height':844});page=context.new_page()
    try:
        consult(page);dialog=open_letter(page)
        button=dialog.get_by_role('button',name='保存草稿',exact=True)
        expect(button).to_be_enabled()
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/letter')) as saved:button.click()
        assert saved.value.status==200
        expect(dialog.get_by_role('button',name='关闭对话框',exact=True)).to_be_enabled()
        expect(button).to_be_disabled()
    finally:context.close()


def test_letter_conflict_refresh_keeps_visible_user_edits(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':390,'height':844});page=context.new_page()
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        consult(page)
        pattern='**/api/sessions/*/letter'
        page.route(pattern,lambda route:route.fulfill(status=503,content_type='application/json',body='{"detail":{"code":"temporarily_unavailable","message":"Unavailable"}}'))
        dialog=open_letter(page)
        expect(dialog.get_by_role('alert')).to_be_visible()
        expect(dialog).not_to_contain_text('暂无协商文书')
        retry=dialog.get_by_role('button',name=re.compile('重试|重新加载')).first
        with page.expect_response(lambda r:r.url.endswith('/letter') and r.status==503):retry.click()
        expect(retry).to_be_enabled()
        page.unroute(pattern);retry.click()
        expect(dialog.get_by_label('文书正文',exact=True)).to_be_visible()
        button=dialog.get_by_role('button',name='保存草稿',exact=True)
        dialog.get_by_label('文书正文',exact=True).fill('第一份已保存草稿')
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/letter')) as saved:button.click()
        assert saved.value.status==200
        expect(dialog.get_by_role('button',name='关闭对话框',exact=True)).to_be_enabled()
        body=dialog.get_by_label('文书正文',exact=True);body.fill('必须保留的本人编辑内容')
        def conflict(route):
            if route.request.method=='PATCH':route.fulfill(status=409,content_type='application/json',body='{"detail":{"code":"consultation_conflict","message":"Conflict"}}')
            else:route.continue_()
        page.route(pattern,conflict)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/letter')) as failed:button.click()
        assert failed.value.status==409
        expect(dialog.get_by_role('alert')).to_contain_text(re.compile('刷新|核对'))
        expect(body).to_have_value('必须保留的本人编辑内容')
        refresh=dialog.get_by_role('button',name=re.compile('刷新|重新加载')).first
        with page.expect_response(lambda r:r.request.method=='GET' and r.url.endswith('/letter')):refresh.click()
        expect(body).to_have_value('必须保留的本人编辑内容')
        page.unroute(pattern)
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/letter')) as saved:button.click()
        assert saved.value.status==200
        assert not errors
    finally:context.close()


@pytest.mark.parametrize('width,height',[(1440,900),(390,844),(324,700)])
def test_letter_editor_actions_stay_inside_the_dialog_without_parent_scrolling(local_full_test_server,browser,width,height):
    context=browser.new_context(viewport={'width':width,'height':height});page=context.new_page()
    try:
        consult(page);dialog=open_letter(page)
        expect(dialog.get_by_label('文书正文',exact=True)).to_be_visible()
        for name in ['预览文书','保存草稿','下载TXT']:
            box=dialog.get_by_role('button',name=name,exact=True).bounding_box();container=dialog.bounding_box()
            assert box['y']+box['height']<=min(height,container['y']+container['height'])+1
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:context.close()


def test_saved_historical_letter_is_explicitly_readonly_after_fact_correction(local_full_test_server,browser,tmp_path):
    context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True);page=context.new_page()
    try:
        consult(page);dialog=open_letter(page)
        dialog.get_by_label('文书正文',exact=True).fill('旧案情用户保存的协商草稿')
        with page.expect_response(lambda r:r.request.method=='PATCH' and r.url.endswith('/letter')) as saved:
            dialog.get_by_role('button',name='保存草稿',exact=True).click()
        plan=saved.value.json()['plan_turn_id']
        expect(dialog.get_by_role('button',name='关闭对话框',exact=True)).to_be_enabled()
        page.keyboard.press('Escape');expect(dialog).to_have_count(0)
        # Keep an unsent draft in the composer so saving fact corrections does not auto-trigger a fresh plan yet.
        page.locator('#live-message').fill('待发送的新问题草稿')
        facts=facts_dialog(page)
        facts.locator('.fact-field-card').filter(has_text='扣款金额').locator('input[type=number]').fill('300')
        facts.get_by_role('button',name='改动预览',exact=True).click()
        facts.get_by_role('button',name='确认并保存案情',exact=True).click()
        expect(facts).to_have_count(0)
        dialog=open_letter(page)
        expect(dialog).not_to_contain_text('此文书为历史案情草稿')
        dialog.get_by_label('选择文书草稿',exact=True).select_option(plan)
        expect(dialog.get_by_label('文书正文',exact=True)).to_have_value('旧案情用户保存的协商草稿')
        assert dialog.get_by_label('文书正文',exact=True).get_attribute('readonly') is not None or dialog.get_by_label('文书正文',exact=True).is_disabled()
        expect(dialog).to_contain_text(re.compile('历史.*草稿'))
        expect(dialog.get_by_role('option',name=re.compile('^当前适用草稿'))).to_have_count(0)
        save=dialog.get_by_role('button',name='保存草稿',exact=True)
        assert not save.count() or not save.is_enabled()
        dialog.get_by_role('button',name='预览文书',exact=True).click()
        confirm_export_review(dialog)
        with page.expect_download() as pending:dialog.get_by_role('button',name='下载TXT',exact=True).click()
        result=pending.value;file=tmp_path/result.suggested_filename;result.save_as(file)
        text=file.read_text(encoding='utf-8-sig')
        assert '历史' in text and '新案情' in text and '旧案情用户保存的协商草稿' in text
    finally:context.close()
