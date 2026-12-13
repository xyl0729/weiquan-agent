"""Browser acceptance against the production Vue build and isolated local server."""
import re

import pytest
from playwright.sync_api import expect

from app.auth.principal import LocalPrincipal
from app.billing.service import CaseEntitlementService
from tests.e2e.test_v2_case_workbench import start_case
from tests.e2e.test_v2_legal_tools import open_tool, prepare_private_tool_accounts
from tests.e2e.test_v2_production_ui import (
    browser, local, local_full_test_server, playwright, public, public_beta_server, vue_entry,
)


ORIGINAL = '手机号 13800138000，订单编号如下：4111111111111111，金额 399.00元。'
MASKED = '手机号 [已打码手机号]，订单编号如下：4111111111111111，金额 399.00元。'


def check_mask_and_undo(field, controls, touch):
    mask = controls.get_by_role('button', name='一键脱敏', exact=True).first
    undo = controls.get_by_role('button', name='撤销打码', exact=True).first
    expect(mask).to_be_disabled()
    field.fill(ORIGINAL)
    (mask.tap if touch else mask.click)()
    expect(field).to_have_value(MASKED)
    expect(controls.get_by_role('status').filter(has_text='已本地打码')).to_contain_text('手机号 1')
    if touch:
        for button in (mask, undo):
            bounds = button.bounding_box()
            assert bounds['width'] >= 40 and bounds['height'] >= 40
    (undo.tap if touch else undo.click)()
    expect(field).to_have_value(ORIGINAL)
    mask.click()
    field.press('End')
    field.press('Space')
    expect(undo).to_have_count(0)
    expect(controls.get_by_text('已本地打码', exact=False)).to_have_count(0)
    field.fill('金额 399.00元')
    mask.click()
    expect(controls.get_by_text('未检测到常见手机号', exact=False)).to_be_visible()
    field.fill('')


@pytest.mark.parametrize('width,height,touch', [(1440, 900, False), (390, 844, True), (844, 390, True)])
def test_pii_masking_consultation_and_tools(local_full_test_server, browser, width, height, touch):
    with browser.new_context(viewport={'width': width, 'height': height}, has_touch=touch) as context:
        page = context.new_page()
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        form = page.locator('#live-composer')
        check_mask_and_undo(field, form, touch)

        field.fill(f'{local.FOLLOWUP_MESSAGE} {ORIGINAL}')
        form.get_by_role('button', name='一键脱敏', exact=True).click()
        form.locator('button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        expect(field).to_have_value('')
        expect(form.get_by_role('button', name='撤销打码', exact=True)).to_have_count(0)
        check_mask_and_undo(field, form, touch)

        materials = open_tool(page, '材料审阅')
        check_mask_and_undo(materials.locator('.paste-textarea'), materials, touch)

        workspace = page.get_by_role('region', name='独立法律工具工作区', exact=True)
        workspace.get_by_role('tab', name='多材料交叉核对', exact=True).click()
        check_mask_and_undo(workspace.locator('textarea').first, workspace, touch)
        workspace.get_by_role('tab', name='事件时间线', exact=True).click()
        check_mask_and_undo(workspace.locator('textarea[id^="mat-text-"]').first, workspace, touch)
        documents_tab = workspace.get_by_role('tab', name='切换到文书起草', exact=True)
        if documents_tab.is_visible():
            documents_tab.click()
            documents = workspace.get_by_role('region', name='文书起草工作区', exact=True)
        else:
            documents = open_tool(page, '文书起草')
        check_mask_and_undo(documents.locator('#draft-facts'), documents, touch)


def test_switch_case_discards_tool_mask_undo(local_full_test_server, browser):
    with browser.new_context(viewport={'width': 1440, 'height': 900}) as context:
        page = context.new_page()
        start_case(page)
        target = page.request.post(f'{local.BASE_URL}/api/consult', data={'message': '健身房关门了，预付3000元还有2000元没消费。'})
        assert target.ok
        sid = target.json()['session_id']
        page.get_by_role('button', name='刷新历史记录', exact=True).filter(visible=True).click()
        history = page.locator('.live-history-open').filter(has_text='健身房').filter(visible=True)

        documents = open_tool(page, '文书起草')
        documents.locator('#draft-facts').fill(ORIGINAL)
        documents.get_by_role('button', name='一键脱敏', exact=True).click()
        expect(documents.get_by_role('button', name='撤销打码', exact=True)).to_be_visible()

        history.click()
        confirmation = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        with page.expect_response(lambda r: r.request.method == 'GET' and r.url.endswith(f'/api/sessions/{sid}')) as opened:
            confirmation.get_by_role('button', name='确认离开', exact=True).click()
        assert opened.value.ok
        expect(page.locator('.live-turn').first).to_contain_text('健身房关门了')
        documents = open_tool(page, '文书起草')
        expect(documents.get_by_role('button', name='撤销打码', exact=True)).to_have_count(0)
        expect(documents.get_by_text('已本地打码', exact=False)).to_have_count(0)
        expect(documents.locator('#draft-facts')).to_have_value('')


def test_logout_discards_mask_undo_before_server_response(public_beta_server, browser):
    application, _ = public_beta_server
    with browser.new_context(viewport={'width': 1440, 'height': 900}) as context:
        prepare_private_tool_accounts(context, application, 'mask-logout')
        page = context.new_page()
        page.goto(public.BASE_URL)
        documents = open_tool(page, '文书起草')
        documents.locator('#draft-facts').fill(ORIGINAL)
        documents.get_by_role('button', name='一键脱敏', exact=True).click()
        undo = documents.get_by_role('button', name='撤销打码', exact=True)
        expect(undo).to_be_visible()

        pending = []
        logout_route = '**/api/auth/logout'
        page.route(logout_route, lambda route: pending.append(route))
        page.get_by_role('button', name='退出账户', exact=True).click()
        with page.expect_request(logout_route):
            page.get_by_role('button', name='确认退出', exact=True).click()
        expect(undo).to_have_count(0)
        expect(documents.get_by_text('已本地打码', exact=False)).to_have_count(0)
        expect(documents.locator('#draft-facts')).to_have_value('')
        assert len(pending) == 1
        with page.expect_response(logout_route) as logged_out:
            pending[0].continue_()
        assert logged_out.value.ok


def test_battle_pack_entitlement_refresh_and_402(local_full_test_server, browser):
    application = local_full_test_server
    with browser.new_context(viewport={'width': 1440, 'height': 900}) as context:
        page = context.new_page()
        start_case(page)
        with page.expect_response(re.compile(r'/api/sessions/[^/]+/entitlement$')) as status:
            page.get_by_role('button', name='打开维权作战包', exact=True).click()
        assert status.value.ok
        assert status.value.json()['enforcement_enabled'] is False
        assert status.value.json()['has_pro_pass'] is False
        sid = status.value.url.split('/')[-2]
        dialog = page.get_by_role('dialog', name='案件办理工作台', exact=True)
        audit = dialog.locator('.bp-audit-card')
        expect(audit).to_be_visible()
        active = dialog.get_by_text('本案专业通行证已生效', exact=True)
        required = dialog.get_by_text('请先开通本案单案专业通行证', exact=False)
        expect(active).to_have_count(0)
        expect(required).to_have_count(0)

        refresh = dialog.get_by_role('button', name='刷新体检', exact=True)
        pack_route = re.compile(rf'/api/sessions/{sid}/battle-pack\?')
        status_route = f'**/api/sessions/{sid}/entitlement'
        application.state.settings.require_case_entitlement_for_ai_tools = True
        page.route(status_route, lambda route: route.fulfill(status=503))
        with page.expect_response(pack_route) as denied:
            refresh.click()
        assert denied.value.status == 402
        expect(required).to_be_visible()
        expect(audit).to_have_count(0)

        page.unroute(status_route)
        owner = LocalPrincipal().user_id
        ledger = CaseEntitlementService(application.state.session_store)
        order = ledger.create_order(
            owner_id=owner, session_id=sid, idempotency_key='browser-fixture-order', amount_fen=1990,
            material_snapshot_fingerprint='0123456789abcdef',
        )
        ledger.capture_payment_and_grant(
            order_id=order['order_id'], owner_id=owner, amount_fen=1990,
            provider_channel='fixture', provider_trade_no='browser-fixture-trade',
        )
        with page.expect_response(pack_route) as available:
            refresh.click()
        assert available.value.ok
        expect(active).to_be_visible()
        expect(required).to_have_count(0)
        expect(audit).to_be_visible()
