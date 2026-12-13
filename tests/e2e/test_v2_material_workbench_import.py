"""Material clues require explicit selection and save through real local HTTP."""
from pathlib import Path
import re
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import local, vue_entry, local_full_test_server, browser, playwright
from tests.e2e.test_v2_case_workbench import start_case
from tests.e2e.test_v2_legal_tools import open_tool
from tests.e2e.test_v2_case_table_export import seed


def prepare(page):
    region = open_tool(page, '材料审阅')
    region.get_by_label('材料全文内容', exact=True).fill('2026年3月9日支付健身年卡2000元。\n2026年5月1日健身房停止营业，尚未退费。')
    region.get_by_role('button', name='开始材料审阅', exact=True).click()
    expect(region.get_by_role('region', name='审阅结果与证据目录')).to_be_visible()
    region.get_by_role('button', name='加入当前案件', exact=True).click()
    dialog = page.get_by_role('dialog', name=re.compile('加入当前案件'))
    expect(dialog).to_be_visible()
    expect(dialog.get_by_label('事件标题', exact=True).first).to_be_enabled()
    return region, dialog


@pytest.mark.parametrize('width,height', [(1440,900),(390,844),(324,700)])
def test_material_selection_preserves_saved_notes(local_full_test_server,browser,width,height):
    context=browser.new_context(viewport={'width':width,'height':height});page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        start_case(page);url,before=seed(context)
        region,dialog=prepare(page)
        boxes=dialog.get_by_role('checkbox')
        assert boxes.count()==3
        for box in boxes.all():expect(box).not_to_be_checked()
        submit=dialog.get_by_role('button',name='确认导入所选项',exact=True)
        expect(submit).to_be_disabled()
        assert context.request.get(url).json()==before
        dialog.get_by_label('勾选导入此证据',exact=True).check()
        dialog.get_by_label('导入为时间线线索',exact=True).first.check()
        dialog.get_by_label('证据名称',exact=True).fill('健身卡材料原文笔记')
        dialog.get_by_label('事件标题',exact=True).first.fill('支付年卡费用，待核对')
        out=Path('.tmp/material-tables-browser');out.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(out/f'import-{width}.png'))
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth')
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            submit.click()
        assert saved.value.status==200
        expect(dialog).not_to_be_visible()
        after=context.request.get(url).json()
        assert after['revision']==before['revision']+1
        for key in ('reminders','claims','versions'):assert after[key]==before[key]
        assert after['evidence'][:-1]==before['evidence']
        assert after['timeline'][:-1]==before['timeline']
        evidence=after['evidence'][-1];event=after['timeline'][-1]
        assert evidence['name']=='健身卡材料原文笔记' and evidence['attachment_id'] is None
        assert event['title']=='支付年卡费用，待核对'
        assert event['confirmed'] is False and event['happened_on']=='2026-03-09'
        assert event['evidence_ids']==[evidence['id']]
        expect(region.get_by_role('button',name=re.compile('(加入|已导入)当前案件'))).to_be_disabled()
        assert not errors
    finally:context.close()


def test_material_conflict_keeps_selection_and_reload_merges(local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        start_case(page);url,before=seed(context)
        _,dialog=prepare(page)
        dialog.get_by_label('导入为时间线线索',exact=True).first.check()
        dialog.get_by_label('事件标题',exact=True).first.fill('冲突后保留的编辑')
        # A second tab saves another note after the import dialog read its baseline.
        evidence=[dict(e) for e in before['evidence']];evidence[0]['notes']='另一个窗口保存的备注'
        updated=context.request.put(url,data=dict(expected_revision=before['revision'],
            expected_latest_turn_id=before['latest_turn_id'],evidence=evidence,
            reminders=before['reminders'],timeline=before['timeline'],claims=before['claims']))
        assert updated.status==200
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as conflict:
            dialog.get_by_role('button',name='确认导入所选项',exact=True).click()
        assert conflict.value.status==409
        expect(dialog.get_by_label('导入为时间线线索',exact=True).first).to_be_checked()
        expect(dialog.get_by_label('事件标题',exact=True).first).to_have_value('冲突后保留的编辑')
        dialog.get_by_role('button',name='重新读取基线',exact=True).click()
        expect(dialog.get_by_role('button',name='确认导入所选项',exact=True)).to_be_enabled()
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button',name='确认导入所选项',exact=True).click()
        assert saved.value.status==200
        result=context.request.get(url).json()
        assert result['evidence'][0]['notes']=='另一个窗口保存的备注'
        assert result['timeline'][-1]['title']=='冲突后保留的编辑'
        assert result['timeline'][-1]['confirmed'] is False
    finally:context.close()


def test_editing_source_invalidates_old_import_preview(local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        start_case(page);url,before=seed(context)
        region,dialog=prepare(page)
        dialog.get_by_role('button',name='取消',exact=True).click()
        expect(dialog).not_to_be_visible()
        region.get_by_label('材料全文内容',exact=True).fill('替换为新的材料，旧日期不再适用。')
        old_import=region.get_by_role('button',name='加入当前案件',exact=True)
        assert old_import.count()==0 or old_import.is_disabled()
        assert context.request.get(url).json()==before
    finally:context.close()


def test_unsent_attachment_import_is_text_only(local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        start_case(page);url,before=seed(context)
        region=open_tool(page,'材料审阅')
        region.get_by_role('tab',name='上传文件材料',exact=True).click()
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/attachments')) as uploaded:
            region.locator('#material-file-input').set_input_files({'name':'year-card.pdf','mimeType':'application/pdf','buffer':local.ATTACHMENT_PATH.read_bytes()})
        aid=uploaded.value.json()['id']
        region.get_by_label('核对并编辑全文',exact=True).fill('2026年3月9日支付健身年卡2000元。')
        region.get_by_role('button',name='确认并使用这些文字',exact=True).click()
        region.get_by_role('button',name='开始材料审阅',exact=True).click()
        region.get_by_role('button',name='加入当前案件',exact=True).click()
        dialog=page.get_by_role('dialog',name=re.compile('加入当前案件'))
        expect(dialog).to_contain_text('不关联原件')
        dialog.get_by_label('勾选导入此证据',exact=True).check()
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button',name='确认导入所选项',exact=True).click()
        assert saved.value.status==200
        result=context.request.get(url).json()
        assert result['evidence'][-1]['attachment_id'] is None
        assert context.request.get(local.BASE_URL+f'/api/attachments/{aid}').json()['status']=='confirmed'
        assert result['timeline']==before['timeline']
    finally:context.close()


@pytest.mark.parametrize('action',['contract','failed_material_review'])
def test_other_review_actions_cannot_reimport_old_preview(local_full_test_server,browser,action):
    context=browser.new_context();page=context.new_page()
    try:
        start_case(page);url,_=seed(context)
        region,dialog=prepare(page)
        dialog.get_by_label('勾选导入此证据',exact=True).check()
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button',name='确认导入所选项',exact=True).click()
        assert saved.value.status==200
        after=context.request.get(url).json()
        if action=='contract':
            with page.expect_response(lambda r:r.url.endswith('/api/tools/contracts/review')) as reviewed:
                region.get_by_role('button',name='合同风险审查',exact=True).click()
            assert reviewed.value.status==200
            expect(region.get_by_role('button',name='合同风险审查',exact=True)).to_be_enabled()
        else:
            page.route('**/api/tools/materials/review',lambda route:route.fulfill(status=500,
                content_type='application/json',body='{"detail":"Injected isolated failure"}'))
            region.get_by_role('button',name='开始材料审阅',exact=True).click()
            expect(region.get_by_role('button',name='开始材料审阅',exact=True)).to_be_enabled()
        old_import=region.get_by_role('button',name=re.compile('(加入|已导入)当前案件'))
        assert old_import.count()==0 or old_import.is_disabled()
        assert context.request.get(url).json()==after
    finally:context.close()
