"""User-triggered ZIP download against real isolated HTTP, never a real model."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import re
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import local, vue_entry, local_full_test_server, browser, playwright
from tests.e2e.test_v2_case_workbench import start_case, workbench
from tests.test_case_timeline_claims import items


def seed(context):
    sid = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions'][0]['session_id']
    url = f'{local.BASE_URL}/api/sessions/{sid}/workbench'
    state = context.request.get(url).json()
    e, event, claim = items()
    e.update(name='付款,回单', notes='联系13800138000，邮箱fixture@example.test')
    response = context.request.put(url, data=dict(expected_revision=state['revision'],
        expected_latest_turn_id=state['latest_turn_id'], evidence=[e], reminders=[], timeline=[event], claims=[claim]))
    assert response.status == 200
    return url, context.request.get(url).json()


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_tables_download_redaction_and_unsaved_gate(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width':width,'height':height}, accept_downloads=True)
    page = context.new_page(); errors=[]
    page.on('pageerror', lambda e:errors.append(str(e)))
    try:
        start_case(page); url, state = seed(context)
        dialog = workbench(page)
        dialog.get_by_role('tab',name=re.compile('交接')).click()
        button = dialog.get_by_role('button',name='下载表格 ZIP',exact=True)
        expect(button).to_be_enabled()
        for redact in (True, False):
            privacy = dialog.get_by_role('checkbox',name=re.compile('邮箱'))
            privacy.set_checked(redact)
            with page.expect_download() as pending:
                button.click()
            download=pending.value
            assert re.fullmatch(r'weiquan-tables-[0-9a-f-]+\.zip',download.suggested_filename)
            with ZipFile(download.path()) as z:
                assert z.testzip() is None
                assert len(z.namelist()) == 4
                evidence=z.read('证据台账.csv').decode('utf-8-sig')
                assert '付款,回单' in evidence
                assert ('13800138000' in evidence) is (not redact)
                assert ('fixture@example.test' in evidence) is (not redact)
                assert '支付服务费' in z.read('事件时间线.csv').decode('utf-8-sig')
        assert context.request.get(url).json()==state
        out=Path('.tmp/material-tables-browser');out.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(out/f'tables-{width}.png'))
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth')
        dialog.get_by_role('tab',name=re.compile('证据台账')).click()
        dialog.get_by_label('备忘与补充说明',exact=True).fill('还未保存的新备注')
        dialog.get_by_role('tab',name=re.compile('交接')).click()
        expect(button).to_be_disabled()
        assert context.request.get(url).json()==state
        assert not errors
    finally:
        context.close()


def test_closing_workbench_cancels_late_table_download(local_full_test_server,browser):
    context=browser.new_context(accept_downloads=True);page=context.new_page();held=[];downloads=[]
    page.on('download',lambda d:downloads.append(d))
    try:
        start_case(page);seed(context)
        dialog=workbench(page);dialog.get_by_role('tab',name=re.compile('交接')).click()
        def delay(route):
            response=route.fetch()
            assert response.status==200
            held.append((route,response.body()))
        page.route('**/workbench/tables.zip?*',delay)
        dialog.get_by_role('button',name='下载表格 ZIP',exact=True).click()
        for _ in range(100):
            if held:break
            page.wait_for_timeout(10)
        assert held
        dialog.get_by_role('button',name='关闭对话框',exact=True).click()
        expect(dialog).not_to_be_visible()
        route,data=held[0]
        try:route.fulfill(status=200,content_type='application/zip',body=data)
        except Exception:pass  # The browser may already have aborted the intercepted fetch.
        page.wait_for_load_state('networkidle')
        assert downloads==[]
    finally:
        for route,_ in held:
            try:route.abort()
            except Exception:pass
        context.close()
