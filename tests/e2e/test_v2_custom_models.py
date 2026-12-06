"""Root-owned browser acceptance; real app HTTP with synthetic custom providers."""
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    ROOT, OUT, vue_entry, local, public, browser, playwright,
    local_full_test_server, public_beta_server,
)
from tests.test_custom_provider_api import CustomFake, PROFILE

KEY = 'browser-only-api-sentinel'
MODEL = 'deepseek-flash'


@pytest.fixture
def custom_calls(monkeypatch):
    calls = []
    def build(profile, settings, **kwargs):
        calls.append(profile)
        instance = CustomFake()
        instance.model = profile.model
        return instance
    monkeypatch.setattr('app.api.providers.build_custom_provider', build)
    return calls


def open_settings(page):
    page.get_by_role('button', name='模型设置', exact=True).first.click()
    dialog = page.get_by_role('dialog', name='模型与咨询引擎设置', exact=True)
    expect(dialog).to_be_visible()
    return dialog


def configure(page):
    dialog = open_settings(page)
    dialog.get_by_role('tab', name=re.compile('自有API')).click()
    dialog.locator('#custom-api-key').fill(KEY)
    expect(dialog.locator('#custom-model')).to_have_value(MODEL)
    expect(dialog.locator('#custom-api-key')).to_have_attribute('type', 'password')
    expect(dialog.locator('#custom-data-consent')).not_to_be_checked()
    return dialog


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_custom_settings_need_consent_do_not_auto_call_and_clear_on_reload(
    local_full_test_server, browser, custom_calls, width, height,
):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    requests = []
    page.on('request', lambda request: requests.append(request.post_data_json)
            if request.method == 'POST' and request.url.endswith('/api/consult/stream') else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        dialog = configure(page)
        assert custom_calls == []
        expect(dialog.get_by_role('button', name='测试连接', exact=True)).to_be_disabled()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_be_visible()
        assert custom_calls == []
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='测试连接', exact=True).click()
        expect(dialog).to_contain_text('连接成功')
        assert len(custom_calls) == 1
        assert custom_calls[0].reasoning_enabled is False
        for key in ('Tab', 'Shift+Tab'):
            page.keyboard.press(key)
            assert dialog.evaluate('(element) => element.contains(document.activeElement)')
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / f'custom-settings-{width}.png'))
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(field).to_have_value(local.FOLLOWUP_MESSAGE)
        assert len(custom_calls) == 1  # save is local state only
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        assert len(requests) == 1 and len(custom_calls) == 2
        assert requests[0]['custom_provider']['model'] == MODEL
        assert requests[0]['custom_provider']['api_key'] == KEY
        assert requests[0]['custom_provider']['reasoning_enabled'] is False
        assert requests[0]['attachment_ids'] == []
        assert KEY not in page.locator('body').inner_text()
        assert KEY not in page.evaluate('JSON.stringify([localStorage,sessionStorage])')
        page.screenshot(path=str(OUT / f'custom-consultation-{width}.png'))
        page.reload()
        expect(field).to_be_enabled()
        dialog = open_settings(page)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        expect(dialog.locator('#custom-api-key')).to_have_value('')
        expect(dialog.locator('#custom-data-consent')).not_to_be_checked()
        dialog.locator('#custom-api-key').fill(KEY)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        field.fill('DRAFT TO KEEP WHILE CLEARING KEY')
        dialog = open_settings(page)
        dialog.get_by_role('button', name='停用自有模式并清空密钥', exact=True).click()
        expect(dialog.locator('#custom-api-key')).to_have_value('')
        dialog.get_by_role('button', name='取消', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(field).to_have_value('DRAFT TO KEEP WHILE CLEARING KEY')
        expect(page.get_by_role('button', name='选择咨询模型', exact=True).first).to_contain_text('离线演示')
        assert len(custom_calls) == 2
        assert not errors
    finally:
        context.close()


def test_guest_cannot_activate_custom_credentials(public_beta_server, browser, custom_calls):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    try:
        page.goto(public.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        expect(page.get_by_role('button', name='登录 / 注册', exact=True)).to_be_visible()
        expect(page.get_by_role('button', name='选择咨询模型', exact=True)).to_have_count(0)
        expect(page.get_by_role('button', name='模型设置', exact=True)).to_have_count(0)
        expect(page.locator('#custom-api-key')).to_have_count(0)
        response = context.request.post(public.BASE_URL + '/api/providers/custom/test',
            headers={'Origin': public.BASE_URL}, data=PROFILE)
        assert response.status == 401, response.text()
        assert custom_calls == []
    finally:
        context.close()


def test_qianwen_preset_changes_destination_with_fresh_consent_and_preserves_draft(
    local_full_test_server, browser, custom_calls,
):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        dialog = configure(page)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='千问 Qwen3.8-27B', exact=True).click()
        expect(dialog.locator('#custom-data-consent')).not_to_be_checked()
        expect(dialog.locator('#custom-base-url')).to_have_value('https://maas.qianwenaiapi.com/compatible-mode/v1')
        expect(dialog.locator('#custom-model')).to_have_value('qwen3.8-27b')
        assert custom_calls == []
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(field).to_have_value(local.FOLLOWUP_MESSAGE)
        assert custom_calls == []
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        assert len(custom_calls) == 1
        assert custom_calls[0].model == 'qwen3.8-27b'
        assert custom_calls[0].base_url == 'https://maas.qianwenaiapi.com/compatible-mode/v1'
        assert KEY not in page.locator('body').inner_text()
    finally:
        context.close()


def test_account_with_no_platform_quota_can_use_own_model_then_logout_clears_key(
    public_beta_server, browser, custom_calls,
):
    app, _ = public_beta_server
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    email = 'custom-browser@example.com'
    origin = {'Origin': public.BASE_URL}
    try:
        response = context.request.post(public.BASE_URL + '/api/auth/register', headers=origin, data={
            'email': email, 'password': public.PASSWORD,
            'privacy_version': '2026-08-10', 'privacy_accepted': True,
        })
        assert response.status == 202
        code = app.state.auth_mailer.verification_messages[-1][1]
        assert context.request.post(public.BASE_URL + '/api/auth/verify', headers=origin,
            data={'email': email, 'code': code}).status == 200
        assert context.request.post(public.BASE_URL + '/api/auth/login', headers=origin,
            data={'email': email, 'password': public.PASSWORD}).status == 200
        csrf = context.request.get(public.BASE_URL + '/api/auth/csrf').json()['csrf_token']
        assert context.request.post(public.BASE_URL + '/api/privacy/accept', headers={**origin, 'X-CSRF-Token': csrf},
            data={'policy_version': '2026-08-10', 'context': 'consultation'}).status == 200
        def no_quota(route):
            response = route.fetch()
            data = response.json()
            data['quota'].update(remaining_tokens=0, used_tokens=data['quota']['daily_token_limit'], reserved_tokens=0)
            route.fulfill(response=response, json=data)
        page.route('**/api/auth/me', no_quota)
        page.goto(public.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        dialog = configure(page)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled()
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        assert len(custom_calls) == 1
        page.get_by_role('button', name='退出账户', exact=True).click()
        page.get_by_role('button', name='确认退出', exact=True).click()
        expect(page.locator('.live-turn')).to_have_count(0)
        page.get_by_role('button', name='登录 / 注册', exact=True).click()
        auth = page.get_by_role('dialog')
        auth.get_by_label('邮箱', exact=True).fill(email)
        auth.get_by_label('密码', exact=True).fill(public.PASSWORD)
        auth.locator('button[type=submit]').click()
        expect(page.get_by_role('dialog')).to_have_count(0)
        dialog = open_settings(page)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        expect(dialog.locator('#custom-api-key')).to_have_value('')
        expect(dialog.locator('#custom-data-consent')).not_to_be_checked()
    finally:
        context.close()


def test_materials_survive_rate_limited_understanding_and_can_be_sent_after_recovery(
    local_full_test_server, browser, custom_calls, monkeypatch,
):
    from app.agent.errors import ProviderError
    class Limited(CustomFake):
        async def extract_facts(self, *args, **kwargs):
            raise ProviderError('provider_rate_limited')
    limited = True
    def build(profile, settings, **kwargs):
        instance = Limited() if limited else CustomFake()
        instance.model = profile.model
        custom_calls.append(profile)
        return instance
    monkeypatch.setattr('app.api.providers.build_custom_provider', build)
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    sent = []
    page.on('request', lambda request: sent.append(request.post_data_json)
            if request.method == 'POST' and request.url.endswith('/api/consult/stream') else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        dialog = configure(page)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-file-input').set_input_files(local.ATTACHMENT_PATH)
        review = page.locator('.live-materials')
        expect(review).to_be_visible(timeout=15000)
        review.get_by_label('核对并编辑全文', exact=True).fill(local.FOLLOWUP_MESSAGE)
        review.get_by_role('button', name='确认并使用这些文字', exact=True).click()
        expect(review.get_by_role('button', name='确认并使用这些文字', exact=True)).to_have_count(0)
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled()
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        expect(page.locator('.live-turn').last).to_contain_text('限流')
        expect(field).to_have_value(local.FOLLOWUP_MESSAGE)
        expect(page.locator('#live-composer-dock .docked-materials-count')).to_contain_text('1/3')
        expect(page.get_by_role('button', name='重新生成本轮回复', exact=True)).to_have_count(0)
        assert len(sent) == 1 and len(sent[0]['attachment_ids']) == 1
        limited = False
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(2, timeout=15000)
        expect(field).to_have_value('')
        assert len(sent) == 2 and sent[1]['attachment_ids'] == sent[0]['attachment_ids']
        expect(page.locator('.live-turn').last.locator('.live-bound-materials .live-attachment')).to_have_count(1)
        expect(page.locator('#live-composer-dock .docked-materials')).to_have_count(0)
    finally:
        context.close()
