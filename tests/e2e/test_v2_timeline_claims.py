"""User-facing timeline/claim CRUD against the actual isolated HTTP store."""
import re
from pathlib import Path
from uuid import uuid4
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import local, vue_entry, local_full_test_server, browser, playwright
from tests.e2e.test_v2_case_workbench import start_case, workbench


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_notes_can_be_edited_saved_reopened_and_exported(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page(); errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    try:
        start_case(page)
        sid = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions'][0]['session_id']
        url = f'{local.BASE_URL}/api/sessions/{sid}/workbench'
        state = context.request.get(url).json()
        eid = str(uuid4())
        payload = dict(expected_revision=state['revision'], expected_latest_turn_id=state['latest_turn_id'],
            evidence=[dict(id=eid, name='服务费付款回单', purpose='证明已支付费用', status='collected', attachment_id=None, notes='')],
            reminders=[],
            timeline=[dict(id=str(uuid4()), title='支付服务费', happened_on='2026-03-09', notes='核对原件', confirmed=False, evidence_ids=[eid])],
            claims=[dict(id=str(uuid4()), title='退还未消费费用', gaps='待补消费明细', links=[dict(evidence_id=eid, relation='supports', locator='第2页')])])
        assert context.request.put(url, data=payload).status == 200
        dialog = workbench(page)
        dialog.get_by_role('tab', name=re.compile('事件时间线')).click()
        title = dialog.get_by_label(re.compile('^事件标题'))
        expect(title).to_have_value('支付服务费')
        title.fill('已支付服务费（个人核对）')
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button', name=re.compile('保存.*时间线')).click()
        assert saved.value.status == 200
        state = context.request.get(url).json()
        assert state['timeline'][0]['title'] == '已支付服务费（个人核对）'
        out = Path('.tmp/features-browser-preview'); out.mkdir(exist_ok=True, parents=True)
        page.screenshot(path=str(out / f'timeline-{width}.png'))
        dialog.get_by_role('tab', name=re.compile('主张与证据')).click()
        for row in dialog.locator('.claim-link-row').all():
            assert row.evaluate('el=>el.scrollWidth<=el.clientWidth'), 'claim evidence row must not clip its inputs'
        dialog.get_by_label(re.compile('^主张标题')).fill('请退还未消费费用')
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button', name=re.compile('保存.*主张')).click()
        assert saved.value.status == 200
        state = context.request.get(url).json()
        assert state['claims'][0]['title'] == '请退还未消费费用'
        assert state['timeline'][0]['title'] == '已支付服务费（个人核对）'
        assert state['claims'][0]['links'][0]['locator'] == '第2页'
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth')
        page.screenshot(path=str(out / f'claims-{width}.png'))
        dialog.get_by_role('button', name='关闭对话框', exact=True).click()
        dialog = workbench(page)
        dialog.get_by_role('tab', name=re.compile('事件时间线')).click()
        expect(dialog.get_by_label(re.compile('^事件标题'))).to_have_value('已支付服务费（个人核对）')
        handoff = context.request.get(f'{local.BASE_URL}/api/sessions/{sid}/handoff').json()['content']
        assert '已支付服务费' in handoff and '请退还未消费费用' in handoff
        assert not errors
    finally:
        context.close()


def test_create_notes_and_remove_evidence_cleans_references_in_actual_ui(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        start_case(page)
        sid = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions'][0]['session_id']
        dialog = workbench(page)
        dialog.get_by_role('button', name='添加证据项', exact=True).click()
        dialog.get_by_label('证据名称', exact=True).fill('付款回单')
        dialog.get_by_role('tab', name=re.compile('事件时间线')).click()
        dialog.get_by_role('button', name='添加事件项', exact=True).click()
        dialog.get_by_label(re.compile('^事件标题')).fill('电话协商退款')
        dialog.get_by_role('button', name='付款回单', exact=True).click()
        dialog.get_by_role('button', name='待核对，点击设为本人已核对', exact=True).click()
        dialog.get_by_role('tab', name=re.compile('主张与证据')).click()
        dialog.get_by_role('button', name='添加主张项', exact=True).click()
        dialog.get_by_label(re.compile('^主张标题')).fill('核对服务费账目')
        dialog.get_by_role('button', name='关联证据', exact=True).click()
        dialog.get_by_label('关联证明关系', exact=True).select_option('related')
        dialog.get_by_label('页码或段落定位', exact=True).fill('第1页')
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as response:
            dialog.get_by_role('button', name='保存主张与证据', exact=True).click()
        assert response.value.status == 200
        state = context.request.get(f'{local.BASE_URL}/api/sessions/{sid}/workbench').json()
        assert state['timeline'][0]['confirmed'] is True
        assert state['timeline'][0]['happened_on'] is None
        assert state['claims'][0]['links'][0]['relation'] == 'related'
        assert state['claims'][0]['links'][0]['evidence_id'] == state['evidence'][0]['id']
        dialog.get_by_role('tab', name=re.compile('证据台账')).click()
        dialog.get_by_role('button', name='删除此证据项', exact=True).click()
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as response:
            dialog.get_by_role('button', name='保存证据台账', exact=True).click()
        assert response.value.status == 200
        state = context.request.get(f'{local.BASE_URL}/api/sessions/{sid}/workbench').json()
        assert state['evidence'] == []
        assert state['timeline'][0]['evidence_ids'] == []
        assert state['claims'][0]['links'] == []
    finally:
        context.close()
