"""Exercise the built Vue checkout against the billing API and a local fake gateway."""
import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from app.auth.principal import LocalPrincipal
from app.billing.gateway import PaymentInitResult
from app.billing.service import CaseEntitlementService
from tests.e2e.test_v2_case_workbench import start_case
from tests.e2e.test_v2_case_management import history_panel
from tests.e2e.test_v2_production_ui import browser, local, local_full_test_server, playwright, vue_entry


ENTITLEMENT = re.compile(r'/api/sessions/[^/]+/entitlement$')
ORDERS = re.compile(r'/api/sessions/[^/]+/entitlement/orders$')
ORDER = re.compile(r'/api/sessions/[^/]+/entitlement/orders/[^/]+$')
BATTLE_PACK = re.compile(r'/api/sessions/[^/]+/battle-pack\?')
URLS = {
    'wechat': 'weixin://wxpay/bizpayurl?pr=G82eb32',
    'alipay': 'https://qr.alipay.com/' + 'r17cc8jj9i' * 16,
}
PRICE_FEN = 2675


class FakeChannel:
    def __init__(self, channel):
        self.channel = channel

    async def create_native_payment(self, *, order_id, amount_fen, currency, description, notify_url):
        assert order_id and amount_fen == PRICE_FEN and currency == 'CNY'
        return PaymentInitResult(self.channel, URLS[self.channel], 900)


class FakeGateways:
    def __init__(self, channels=tuple(URLS)):
        self.channels = channels

    def enabled_channels(self):
        return list(self.channels)

    def get(self, channel):
        assert channel in self.channels
        return FakeChannel(channel)


@pytest.mark.parametrize(
    'channel,channel_label,width,height,hide_enforcement',
    [
        ('wechat', '微信支付', 1440, 900, False),
        ('alipay', '支付宝', 844, 390, True),
    ],
)
def test_case_pass_checkout_and_402_unlock(
    local_full_test_server, browser, channel, channel_label, width, height, hide_enforcement,
):
    app = local_full_test_server
    app.state.settings.require_case_entitlement_for_ai_tools = True
    app.state.settings.case_pro_pass_price_fen = PRICE_FEN
    app.state.payment_gateways = FakeGateways()
    with browser.new_context(
        viewport={'width': width, 'height': height},
        has_touch=hide_enforcement,
        color_scheme='dark' if hide_enforcement else 'light',
        permissions=['clipboard-read', 'clipboard-write'],
    ) as context:
        page = context.new_page()
        external_requests = []
        errors = []
        polls = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        local_origin = urlsplit(local.BASE_URL).netloc

        def observe(request):
            if urlsplit(request.url).netloc != local_origin:
                external_requests.append(request.url)
            if ORDER.search(request.url):
                polls.append(request)

        page.on('request', observe)

        def entitlement_without_enforcement(route):
            response = route.fetch()
            route.fulfill(response=response, json={**response.json(), 'enforcement_enabled': False})

        if hide_enforcement:
            page.route(ENTITLEMENT, entitlement_without_enforcement)

        start_case(page)
        with page.expect_response(ENTITLEMENT) as entitlement, page.expect_response(BATTLE_PACK) as denied:
            page.get_by_role('button', name='打开维权作战包', exact=True).click()
        assert entitlement.value.json()['enforcement_enabled'] is not hide_enforcement
        assert denied.value.status == 402
        assert denied.value.json()['detail']['code'] == 'case_entitlement_required'
        sid = entitlement.value.url.split('/')[-2]
        pane = page.get_by_role('dialog', name='案件办理工作台', exact=True)
        entry = pane.get_by_role('button', name='开通单案专业通行证（¥26.75）', exact=True)
        expect(entry).to_be_visible()
        assert entry.bounding_box()['height'] >= 40
        expect(pane.locator('.bp-audit-card')).to_have_count(0)

        dialog = page.get_by_role('dialog', name='单案专业通行证', exact=True)
        expect(dialog).to_have_count(0)
        entry.click()
        expect(dialog).to_be_visible()
        expect(dialog.get_by_text('仅限当前案件使用 · 一次性购买，无自动续费')).to_be_visible()
        expect(dialog.get_by_text('¥26.75', exact=True)).to_be_visible()
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        expect(entry).to_be_focused()
        entry.click()
        expect(dialog).to_be_visible()
        page.locator('.live-modal-layer').filter(has=dialog).click(position={'x': 2, 'y': 2})
        expect(dialog).to_have_count(0)
        expect(entry).to_be_focused()
        entry.click()
        expect(dialog).to_be_visible()

        channel_button = dialog.get_by_role('button', name=channel_label, exact=True)
        channel_button.click()
        expect(channel_button).to_have_attribute('aria-pressed', 'true')
        submit = dialog.get_by_role('button', name='生成支付码', exact=True)
        for button in [channel_button, submit, dialog.get_by_role('button', name='关闭对话框')]:
            assert button.bounding_box()['height'] >= 40
        with page.expect_response(ORDERS) as created:
            submit.click()
        assert created.value.ok, created.value.text()
        request = created.value.request
        assert re.fullmatch(r'[!-~]{1,128}', request.headers['idempotency-key'])
        assert request.post_data_json == {'channel': channel}
        assert created.value.json()['amount_fen'] == PRICE_FEN
        order_id = created.value.json()['order_id']
        svg = dialog.locator('svg.cp-qr')
        expect(svg).to_be_visible()
        expect(svg).to_have_attribute('role', 'img')
        expect(svg.locator(':scope > path.cp-qr-modules')).to_have_count(1)
        assert re.fullmatch(r'0 0 (\d+) \1', svg.get_attribute('viewBox'))
        expect(dialog.locator('[style]')).to_have_count(0)
        expect(dialog.get_by_text('订单金额 ¥26.75')).to_be_visible()
        assert svg.evaluate("(el) => getComputedStyle(el).backgroundColor") == 'rgb(255, 255, 255)'
        assert svg.locator('path').evaluate("(el) => getComputedStyle(el).fill") == 'rgb(23, 23, 23)'
        copy = dialog.get_by_role('button', name='复制支付链接', exact=True)
        manual = dialog.get_by_role('button', name='我已完成支付，立即刷新', exact=True)
        for button in [copy, manual]:
            assert button.bounding_box()['height'] >= 40
        copy.click()
        assert page.evaluate('navigator.clipboard.readText()') == URLS[channel]

        with page.expect_response(ORDER, timeout=8000) as pending:
            pass
        assert pending.value.json()['status'] == 'pending'
        ledger = CaseEntitlementService(app.state.session_store)
        payment = dict(
            order_id=order_id, owner_id=LocalPrincipal().user_id, amount_fen=PRICE_FEN,
            currency='CNY', provider_channel=channel, provider_trade_no=f'fixture-{channel}',
        )
        if channel == 'alipay':
            assert ledger.capture_payment_and_grant(**payment) is None
            with page.expect_response(ORDER, timeout=8000) as reviewing:
                pass
            assert reviewing.value.json()['payment_reconciliation'] == 'review'
            expect(svg).to_have_count(0)
            expect(copy).to_have_count(0)
            expect(dialog.get_by_role('status')).to_contain_text('请勿重复支付')
            expect(manual).to_be_enabled()
            page.keyboard.press('Escape')
            with page.expect_response(ORDER) as restored:
                entry.click()
            assert restored.value.json()['order_id'] == order_id
            expect(dialog.get_by_role('status')).to_contain_text('请勿重复支付')
            dialog.get_by_role('button', name='微信支付', exact=True).click()
            expect(dialog.get_by_role('button', name=re.compile('生成支付码'))).to_have_count(0)
            page.reload()
            history_panel(page).locator('.live-history-open').first.click()
            if width < 1200:
                page.keyboard.press('Escape')
            page.get_by_role('button', name='打开维权作战包', exact=True).click()
            with page.expect_response(ORDER) as restored:
                entry.click()
            assert restored.value.json()['order_id'] == order_id
            expect(dialog.get_by_role('status')).to_contain_text('请勿重复支付')
            expect(manual).to_be_enabled()
        granted = ledger.capture_payment_and_grant(**payment, current_state_verified=channel == 'alipay')
        assert granted['status'] == 'active'
        with page.expect_response(ORDER, timeout=8000) as paid, page.expect_response(BATTLE_PACK) as unlocked:
            if channel == 'alipay':
                manual.click()
        assert paid.value.json()['status'] == 'paid'
        assert paid.value.json()['has_pro_pass'] is True
        assert unlocked.value.ok
        assert urlsplit(unlocked.value.url).path == f'/api/sessions/{sid}/battle-pack'
        expect(dialog).to_have_count(0)
        expect(pane.get_by_text('本案专业通行证已生效', exact=True)).to_be_visible()
        expect(pane.get_by_text('维权作战包已解锁。', exact=True)).to_be_visible()
        expect(pane.locator('.bp-audit-card')).to_be_visible()
        expect(pane.locator('.bp-entitlement')).to_be_focused()
        page.wait_for_timeout(3200)
        assert len(polls) == (5 if channel == 'alipay' else 2)
        assert external_requests == []
        assert errors == []


def test_case_pass_disables_checkout_without_channels(local_full_test_server, browser):
    local_full_test_server.state.settings.require_case_entitlement_for_ai_tools = True
    with browser.new_context(viewport={'width': 1440, 'height': 900}) as context:
        page = context.new_page()
        start_case(page)
        page.get_by_role('button', name='打开维权作战包', exact=True).click()
        page.get_by_role('button', name=re.compile('开通单案专业通行证')).click()
        dialog = page.get_by_role('dialog', name='单案专业通行证', exact=True)
        expect(dialog.get_by_text('当前暂未启用在线支付渠道', exact=False)).to_be_visible()
        expect(dialog.get_by_role('button', name='生成支付码', exact=True)).to_be_disabled()


def test_first_checkout_succeeds_after_refund_while_dialog_was_closed(
    local_full_test_server, browser,
):
    app = local_full_test_server
    app.state.settings.require_case_entitlement_for_ai_tools = True
    app.state.settings.case_pro_pass_price_fen = PRICE_FEN
    app.state.payment_gateways = FakeGateways(('wechat',))
    with browser.new_context(viewport={'width': 1440, 'height': 900}) as context:
        page = context.new_page()
        start_case(page)
        page.get_by_role('button', name='打开维权作战包', exact=True).click()
        pane = page.get_by_role('dialog', name='案件办理工作台', exact=True)
        entry = pane.get_by_role('button', name='开通单案专业通行证（¥26.75）', exact=True)
        entry.click()
        dialog = page.get_by_role('dialog', name='单案专业通行证', exact=True)
        expect(dialog.get_by_role('button', name='支付宝', exact=True)).to_have_count(0)
        submit = dialog.get_by_role('button', name='生成支付码', exact=True)
        with page.expect_response(ORDERS) as original:
            submit.click()
        assert original.value.ok
        original_order = original.value.json()['order_id']
        original_key = original.value.request.headers['idempotency-key']
        expect(dialog.locator('.cp-qr')).to_be_visible()
        dialog.get_by_role('button', name='关闭对话框').click()
        expect(dialog).to_have_count(0)

        ledger = CaseEntitlementService(app.state.session_store)
        owner = LocalPrincipal().user_id
        ledger.capture_payment_and_grant(
            order_id=original_order, owner_id=owner, amount_fen=PRICE_FEN,
            currency='CNY', provider_channel='wechat', provider_trade_no='fixture-refund',
        )
        ledger.record_refund_and_revoke(
            order_id=original_order, owner_id=owner, idempotency_key='fixture-refund',
        )

        entry.click()
        with page.expect_response(ORDERS) as regenerated:
            submit.click()
        assert regenerated.value.ok
        assert regenerated.value.request.headers['idempotency-key'] != original_key
        assert regenerated.value.json()['order_id'] != original_order
        expect(dialog.locator('.cp-qr')).to_be_visible()
