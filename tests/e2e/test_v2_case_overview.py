"""Root-owned acceptance of saved cross-case work through real local HTTP."""
from datetime import date, timedelta
from pathlib import Path
import re
from uuid import uuid4

import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server
from tests.e2e.test_v2_case_workbench import start_case
from tests.e2e.test_v2_legal_tools import geometry, prepare_private_tool_accounts, switch_tool_account


def open_overview(page):
    entries = page.get_by_role('button', name=re.compile('待办总览')).filter(visible=True)
    if entries.count() == 0:
        page.get_by_role('button', name='查看历史咨询记录', exact=True).click()
        entries = page.get_by_role('button', name=re.compile('待办总览')).filter(visible=True)
    entries.first.click()
    dialog = page.get_by_role('dialog', name='案件待办总览', exact=True)
    expect(dialog).to_be_visible()
    return dialog


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_saved_overview_real_api_and_draft_guard(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width':width,'height':height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda e:errors.append(str(e)))
    try:
        start_case(page)
        sid = context.request.get(local.BASE_URL+'/api/sessions').json()['sessions'][0]['session_id']
        state = context.request.get(f'{local.BASE_URL}/api/sessions/{sid}/workbench').json()
        day = date.fromisoformat(page.evaluate("new Date().getFullYear()+'-'+String(new Date().getMonth()+1).padStart(2,'0')+'-'+String(new Date().getDate()).padStart(2,'0')"))
        reminders = [dict(id=str(uuid4()),title=title,date=(day+timedelta(days=delta)).isoformat(),done=done)
            for title,delta,done in [('昨天需要回访',-1,False),('今天核对回单',0,False),('明天整理材料',1,False),('不应出现的已完成事项',-2,True)]]
        response = context.request.put(f'{local.BASE_URL}/api/sessions/{sid}/workbench', data=dict(
            expected_latest_turn_id=state['latest_turn_id'],expected_revision=state['revision'],
            reminders=reminders,evidence=[dict(id=str(uuid4()), name='待补的转账回单',status='missing',purpose='',notes='不该出现在总览的备注')]))
        assert response.status == 200
        field = page.locator('#live-message')
        field.fill('这段尚未发送的内容必须保留')
        requests = []
        page.on('request',lambda r:requests.append(r.url))
        dialog = open_overview(page)
        expect(dialog).to_contain_text('昨天需要回访')
        expect(dialog).to_contain_text('今天核对回单')
        expect(dialog).to_contain_text('明天整理材料')
        expect(dialog).to_contain_text('待补的转账回单')
        expect(dialog).not_to_contain_text('不应出现的已完成事项')
        expect(dialog).not_to_contain_text('不该出现在总览的备注')
        expect(dialog).to_contain_text('不是法定期限')
        search = dialog.get_by_label('搜索案件标题', exact=True)
        search.fill('押')
        before = len([url for url in requests if '/workbench/overview?' in url])
        search.dispatch_event('keydown', {'key':'Enter','isComposing':True,'keyCode':229})
        page.wait_for_timeout(100)
        assert len([url for url in requests if '/workbench/overview?' in url]) == before
        expect(search).to_be_enabled()
        geometry(page, dialog, '案件待办总览', width)
        out = Path('.tmp/overview-browser')
        out.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out/f'overview-{width}.png'))
        dialog.locator('.overview-case-title-btn').first.click()
        expect(dialog).to_have_count(0)
        expect(field).to_have_value('这段尚未发送的内容必须保留')
        assert not any('/api/consult' in url for url in requests)
        assert not errors
    finally:
        context.close()


def test_overview_empty_state_and_close(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        dialog = open_overview(page)
        expect(dialog).to_contain_text(re.compile('暂无|没有'))
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        expect(page.locator('#live-message')).to_be_enabled()
    finally:
        context.close()


def test_loading_overview_can_be_closed_and_late_response_ignored(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    held = []
    try:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        page.route('**/api/sessions/workbench/overview?*', lambda route:held.append(route))
        dialog = open_overview(page)
        expect(dialog.get_by_role('button',name='关闭对话框',exact=True)).to_be_enabled()
        dialog.get_by_role('button',name='关闭对话框',exact=True).click()
        expect(dialog).to_have_count(0)
        page.unroute('**/api/sessions/workbench/overview?*')
        dialog = open_overview(page)
        expect(dialog).to_contain_text('暂无待办')
        assert held
        try:
            held[0].fulfill(status=500,body='late request')
        except Exception:
            pass  # An aborted fetch may already have released its browser route.
        expect(dialog).not_to_contain_text('late request')
    finally:
        context.close()


def test_overview_search_filter_jump_and_archive_real_http(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        # Synthetic local fake pipeline only; does not use a paid model.
        for number in range(21):
            result = context.request.post(local.BASE_URL+'/api/consult', data={'message':local.FOLLOWUP_MESSAGE})
            assert result.status == 200, result.text()
            value = result.json()
            sid = value['session_id']
            assert context.request.patch(f'{local.BASE_URL}/api/sessions/{sid}',
                data={'expected_revision':0,'title':f'跳页案件{number:02d}'}).status == 200
            assert context.request.put(f'{local.BASE_URL}/api/sessions/{sid}/workbench',data=dict(
                expected_latest_turn_id=value['turn_id'],expected_revision=0,evidence=[],
                reminders=[dict(id=str(uuid4()),title=f'回访事项{number:02d}',date='9998-01-01',done=False)])).status == 200
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        dialog = open_overview(page)
        expect(dialog).to_contain_text('21 个案件')
        expect(dialog.locator('.overview-case-card')).to_have_count(20)
        dialog.get_by_role('button',name='末页',exact=True).click()
        expect(dialog.locator('.overview-case-card')).to_have_count(1)
        expect(dialog).to_contain_text('第 2 / 2 页')
        dialog.get_by_label('跳转页码',exact=True).fill('1')
        dialog.get_by_role('button',name='跳转',exact=True).click()
        expect(dialog.locator('.overview-case-card')).to_have_count(20)
        overdue = dialog.get_by_role('tab',name=re.compile(r'^\d+\s+已逾期$'))
        overdue.click()
        expect(overdue).to_have_attribute('aria-selected', 'true')
        expect(dialog).to_contain_text('暂无待办事项')
        # Scope summary remains 21 even though this matter filter has zero cases.
        all_matters = dialog.get_by_role('tab',name=re.compile(r'^\d+\s+全部待办$'))
        expect(all_matters.locator('.kpi-value')).to_have_text('21')
        all_matters.click()
        expect(dialog.locator('.overview-case-card')).to_have_count(20)
        dialog.get_by_label('搜索案件标题',exact=True).fill('跳页案件20')
        dialog.get_by_role('button',name='搜索',exact=True).click()
        expect(dialog.locator('.overview-case-card')).to_have_count(1)
        expect(dialog).to_contain_text('跳页案件20')
        assert context.request.patch(f'{local.BASE_URL}/api/sessions/{sid}',
            data={'expected_revision':1,'archived':True}).status == 200
        dialog.get_by_role('button',name='刷新待办',exact=True).click()
        expect(dialog.locator('.overview-case-card')).to_have_count(0)
        dialog.get_by_role('tab',name='已归档',exact=True).click()
        expect(dialog.locator('.overview-case-card')).to_have_count(1)
        expect(dialog).to_contain_text('跳页案件20')
    finally:
        context.close()


def test_overview_account_switch_never_displays_previous_saved_work(public_beta_server, browser):
    application, _ = public_beta_server
    context = browser.new_context()
    page = context.new_page()
    try:
        emails = prepare_private_tool_accounts(context, application, 'overview')
        headers = {'Origin':public.BASE_URL,'X-CSRF-Token':context.request.get(public.BASE_URL+'/api/auth/csrf').json()['csrf_token']}
        result = context.request.post(public.BASE_URL+'/api/consult',headers=headers,data={'message':local.FOLLOWUP_MESSAGE})
        assert result.status == 200, result.text()
        case = result.json()
        sid = case['session_id']
        assert context.request.put(f'{public.BASE_URL}/api/sessions/{sid}/workbench',headers=headers,data=dict(
            expected_latest_turn_id=case['turn_id'],expected_revision=0,evidence=[],
            reminders=[dict(id=str(uuid4()),title='A账号私有办理事项',date='2026-12-01',done=False)])).status == 200
        page.goto(public.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        dialog = open_overview(page)
        expect(dialog).to_contain_text('A账号私有办理事项')
        page.keyboard.press('Escape')
        switch_tool_account(page, emails[1])
        expect(page.locator('#live-message')).to_be_enabled()
        dialog = open_overview(page)
        expect(dialog).to_contain_text('暂无待办')
        expect(dialog).not_to_contain_text('A账号私有办理事项')
    finally:
        context.close()
