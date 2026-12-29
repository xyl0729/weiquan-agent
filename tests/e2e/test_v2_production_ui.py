"""Independent acceptance of actual Vue interactions, with isolated fake services."""
from pathlib import Path
import os

import pytest
from playwright.sync_api import expect

from tests.e2e import test_local_full_test_flow as local
from tests.e2e import test_public_beta_flows as public
from tests.e2e.test_local_full_test_flow import browser, playwright, local_full_test_server
from tests.e2e.test_public_beta_flows import public_beta_server

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '.tmp/v2-production-ui-verified'


def vue_web_root() -> Path:
    web_root = Path(os.environ.get('V2_UI_ACCEPTANCE_WEB_ROOT', ROOT / 'frontend/dist'))
    assert (web_root / 'index.html').is_file(), f'Build frontend before browser tests: {web_root}'
    return web_root


@pytest.fixture(autouse=True)
def vue_entry(monkeypatch):
    web_root = vue_web_root()
    for module in (local, public):
        original = module.create_app

        def create_vue(*args, _create=original, **kwargs):
            return _create(*args, **kwargs, web_root=web_root)

        monkeypatch.setattr(module, 'create_app', create_vue)


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_three_consultation_materials_can_be_reviewed_without_covering_composer(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={'width': width, 'height': height}, has_touch=width < 640)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        submit = page.locator('#live-composer button[type=submit]')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        submit.click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        expect(field).to_be_enabled()
        draft = '补充本轮需要核对的三份材料。'
        field.fill(draft)
        page.locator('#live-file-input').set_input_files([
            {'name': f'evidence-{number}.pdf', 'mimeType': 'application/pdf', 'buffer': local.ATTACHMENT_PATH.read_bytes()}
            for number in range(3)
        ])
        dialog = page.get_by_role('dialog', name='发送前核对材料', exact=True)
        expect(dialog).to_be_visible(timeout=15000)
        confirm = dialog.get_by_role('button', name='确认并使用这些文字', exact=True)
        expect(confirm).to_have_count(3)
        dialog.get_by_label('核对并编辑全文', exact=True).first.fill('UNCONFIRMED EDIT 2000')
        assert dialog.bounding_box()['height'] <= height
        for key in ('Tab', 'Shift+Tab'):
            page.keyboard.press(key)
            assert dialog.evaluate('(element) => element.contains(document.activeElement)')
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / f'material-review-{width}.png'))
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        expect(field).to_have_value(draft)
        expect(submit).to_be_disabled()
        dock = page.locator('#live-composer-dock')
        assert dock.bounding_box()['height'] <= min(height * 0.45, 280)
        assert page.locator('#thread').bounding_box()['height'] >= height * 0.25
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=str(OUT / f'materials-compact-{width}.png'))
        dock.get_by_role('button', name='核对材料', exact=True).click()
        expect(dialog).to_be_visible()
        expect(dialog.get_by_label('核对并编辑全文', exact=True).first).to_have_value('UNCONFIRMED EDIT 2000')
        dialog.get_by_label('核对并编辑全文', exact=True).first.fill('NEW RECEIPT TEXT 2000')
        for remaining in (3, 2, 1):
            expect(confirm).to_have_count(remaining)
            confirm.first.click()
        expect(confirm).to_have_count(0)
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        expect(field).to_have_value(draft)
        expect(submit).to_be_enabled()
        requests = []
        page.on('request', lambda request: requests.append(request) if request.method == 'POST' and request.url.endswith('/api/consult/stream') else None)
        submit.click()
        expect(page.locator('.live-turn')).to_have_count(2, timeout=15000)
        bound = page.locator('.live-turn').last.locator('.live-bound-materials')
        expect(bound.locator('.live-attachment')).to_have_count(3, timeout=15000)
        expect(bound).to_contain_text('NEW RECEIPT TEXT 2000')
        assert len(requests) == 1
        assert len(requests[0].post_data_json['attachment_ids']) == 3
        assert not errors
    finally:
        context.close()


def test_guest_can_open_privacy_next_to_draft_without_implicit_consent(public_beta_server, browser):
    context = browser.new_context(viewport={'width': 390, 'height': 844}, has_touch=True)
    page = context.new_page()
    try:
        page.goto(public.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        expect(page.get_by_role('button', name='选择咨询模型', exact=True)).to_have_count(0)
        expect(page.get_by_role('button', name='模型设置', exact=True)).to_have_count(0)
        field.fill('房东不退押金，我还没有同意政策。')
        form = page.locator('#live-composer')
        expect(form.locator('button[type=submit]')).to_be_disabled()
        page.get_by_role('button', name='阅读政策并开始试用', exact=True).first.click()
        policy = page.get_by_role('dialog', name='隐私政策', exact=True)
        expect(policy).to_be_visible()
        expect(policy.get_by_role('checkbox')).not_to_be_checked()
        expect(policy.get_by_role('button', name='同意并开始试用', exact=True)).to_be_disabled()
        page.keyboard.press('Escape')
        expect(policy).to_have_count(0)
        expect(field).to_have_value('房东不退押金，我还没有同意政策。')
        expect(form.locator('button[type=submit]')).to_be_disabled()
        expect(page.locator('.live-turn')).to_have_count(0)
    finally:
        context.close()


@pytest.mark.parametrize('tab,field,value,endpoint,payload_key', [
    ('劳动赔偿', '#calc-labor-wage', '6200', 'labor', 'monthly_wage'),
    ('消费食安预付', '#calc-cons-price', '280', 'consumer', 'purchase_amount'),
    ('诉讼费与小额门槛', '#calc-lit-amount', '2000', 'litigation-fee', 'claim_amount'),
    ('逾期利息与时效倒计时', '#calc-int-principal', '15000', 'interest-deadline', 'principal_yuan'),
])
def test_calculator_submits_edited_numbers(local_full_test_server, browser, tab, field, value, endpoint, payload_key):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    try:
        page.goto(local.BASE_URL)
        navigation = page.get_by_role('navigation', name='功能导航')
        navigation.get_by_role('button', name='法规查询', exact=True).click()
        page.locator('.tool-subtab-btn[aria-label="赔偿与诉讼费计算器"]').click()
        calculator = page.get_by_role('region', name='维权赔偿与诉讼费计算器工作区')
        calculator.get_by_role('tab', name=tab, exact=True).click()
        calculator.locator(field).fill(value)
        requests = []
        page.on('request', lambda request: requests.append(request)
                if request.url.endswith('/api/tools/calculators/' + endpoint) and request.method == 'POST' else None)
        calculator.get_by_role('button', name='立即精确试算').click()
        result = calculator.get_by_role('region', name='试算明细与法律依据')
        feedback = calculator.get_by_role('alert')
        expect(result.or_(feedback)).to_be_visible(timeout=10000)
        assert result.is_visible(), feedback.inner_text() if feedback.is_visible() else '计算结果未显示'
        assert len(requests) == 1
        assert requests[0].post_data_json[payload_key] == int(value)
    finally:
        page.close()


def test_channel_guide_submits_edited_amount(local_full_test_server, browser):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    try:
        page.goto(local.BASE_URL)
        navigation = page.get_by_role('navigation', name='功能导航')
        navigation.get_by_role('button', name='法规查询', exact=True).click()
        page.locator('.tool-subtab-btn[aria-label="官方维权渠道与反制话术"]').click()
        guide = page.get_by_role('region', name='维权渠道与反制话术工作区')
        guide.locator('#ch-amount').fill('2000')
        requests = []
        page.on('request', lambda request: requests.append(request)
                if request.url.endswith('/api/tools/channels/route') and request.method == 'POST' else None)
        guide.get_by_role('button', name='生成维权渠道、填报清单与起诉状').click()
        result = guide.get_by_role('region', name='官方维权升级阶梯')
        feedback = guide.get_by_role('alert')
        expect(result.or_(feedback)).to_be_visible(timeout=10000)
        assert result.is_visible(), feedback.inner_text() if feedback.is_visible() else '维权渠道未显示'
        assert len(requests) == 1
        assert requests[0].post_data_json['amount_yuan'] == 2000
    finally:
        page.close()


@pytest.mark.parametrize('start_trial', [False, True], ids=['guest', 'trial'])
def test_long_home_scrolls_at_the_workspace_edge(public_beta_server, browser, start_trial):
    context = browser.new_context(viewport={'width': 1920, 'height': 875})
    page = context.new_page()
    try:
        page.goto(public.BASE_URL)
        strip = page.locator('.live-home-workspace .live-identity-strip')
        expect(strip).to_contain_text('未登录用户可免费试用')
        if start_trial:
            strip.get_by_role('button', name='阅读政策并开始试用').click()
            policy = page.get_by_role('dialog', name='隐私政策')
            policy.get_by_role('checkbox').check()
            policy.get_by_role('button', name='同意并开始试用').click()
            expect(strip).to_contain_text('试用咨询不保存历史记录')

        page.set_viewport_size({'width': 1920, 'height': 400})
        page.locator('.scenario-toggle-btn').click()
        main = page.locator('#live-main')
        assert main.evaluate('element => element.scrollHeight > element.clientHeight')
        box = main.bounding_box()
        workspace = page.locator('.live-layout').bounding_box()
        assert abs(box['x'] + box['width'] - workspace['x'] - workspace['width']) <= 1
        page.mouse.move(box['x'] + box['width'] / 2, box['y'] + 90)
        page.mouse.wheel(0, 200)
        page.wait_for_function("() => document.querySelector('#live-main').scrollTop > 0")
    finally:
        context.close()


def test_escape_after_failed_delete_closes_only_confirmation_not_history(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        page.locator('#live-message').fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        page.get_by_role('button', name='查看历史咨询记录', exact=True).click()
        history = page.get_by_role('dialog').filter(has=page.locator('.live-history-open'))
        expect(history).to_be_visible()
        history.get_by_role('button', name='更多操作', exact=True).first.click()
        history.locator('.live-history-delete').first.click()
        confirmation = page.get_by_role('dialog', name='删除这条咨询？', exact=True)

        def fail_delete(route):
            if route.request.method == 'DELETE':
                route.fulfill(status=503, content_type='application/json', body='{"detail":{"code":"temporarily_unavailable","message":"删除暂时无法完成"}}')
            else:
                route.continue_()

        page.route('**/api/sessions/*', fail_delete)
        with page.expect_response(lambda response: response.request.method == 'DELETE' and '/api/sessions/' in response.url) as deleted:
            confirmation.get_by_role('button', name='确认删除', exact=True).click()
        assert deleted.value.status == 503
        expect(confirmation.get_by_role('button', name='取消', exact=True)).to_be_enabled()
        expect(confirmation).to_be_visible()
        page.keyboard.press('Escape')
        expect(confirmation).to_have_count(0)
        expect(history).to_be_visible()
        expect(history.locator('.live-history-open')).to_have_count(1)
    finally:
        context.close()


def test_guest_with_trial_disabled_hides_trial_and_model_picker_and_guides_login(
    public_beta_server, browser,
):
    application, _ = public_beta_server
    application.state.settings = application.state.settings.model_copy(
        update={'rollout_stage': 'invited'}
    )
    context = browser.new_context(viewport={'width': 1280, 'height': 800})
    page = context.new_page()
    try:
        page.goto(public.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        expect(page.get_by_role('button', name='选择咨询模型', exact=True)).to_have_count(0)
        expect(page.get_by_role('button', name='模型设置', exact=True)).to_have_count(0)
        expect(page.locator('.live-sidebar-model-wrap')).to_have_count(0)
        expect(page.get_by_role('button', name='阅读政策并开始试用', exact=True)).to_have_count(0)
        expect(page.get_by_role('button', name='开启免费试用', exact=True)).to_have_count(0)
        strip = page.locator('.live-identity-strip')
        expect(strip).to_contain_text('当前仅限受邀/已注册账户登录使用')
        strip.get_by_role('button', name='登录账户', exact=True).click()
        expect(page.get_by_role('dialog')).to_be_visible()
    finally:
        context.close()
