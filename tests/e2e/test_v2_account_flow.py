"""Vue public-account workflow, isolated test server and in-memory email only."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
import tests.e2e.test_public_beta_flows as legacy
from tests.e2e.test_public_beta_flows import public_beta_server, browser, playwright

ROOT = Path(__file__).resolve().parents[2]
@pytest.fixture(autouse=True)
def vue_entry(monkeypatch):
    original = legacy.create_app
    monkeypatch.setattr(legacy, 'create_app', lambda *args, **kwargs: original(*args, **kwargs, web_root=ROOT/'frontend/dist'))

def test_vue_register_verify_login_consult_logout(public_beta_server, browser):
    application, _ = public_beta_server
    context = browser.new_context(viewport={'width':390, 'height':844})
    page=context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        page.get_by_role('button', name='登录 / 注册', exact=True).click()
        dialog=page.get_by_role('dialog')
        dialog.get_by_role('button', name='注册', exact=True).click()
        dialog.get_by_label('邮箱', exact=True).fill('vue-browser@example.com')
        dialog.get_by_label('密码', exact=True).fill(legacy.PASSWORD)
        dialog.get_by_role('checkbox').check()
        dialog.locator('button[type=submit]').click()
        expect(dialog.get_by_label('邮件验证码')).to_be_visible()
        output = ROOT / '.tmp/v2-live-verified'
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / 'account-verification-390.png'))
        code=application.state.auth_mailer.verification_messages[-1][1]
        dialog.get_by_label('邮件验证码').fill(code)
        dialog.locator('button[type=submit]').click()
        # Verification does not grant a login session: remain in the login flow.
        expect(dialog.get_by_label('密码', exact=True)).to_be_visible()
        dialog.get_by_label('密码', exact=True).fill(legacy.PASSWORD)
        dialog.locator('button[type=submit]').click()
        policy=page.get_by_role('dialog')
        expect(policy.get_by_role('heading', name='隐私政策')).to_be_visible()
        policy.get_by_role('checkbox').check()
        policy.get_by_role('button', name='同意并继续').click()
        expect(page.get_by_role('dialog')).to_have_count(0)
        page.locator('#live-message').fill('房东不退押金')
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        page.locator('#live-message').fill('PRIVATE-ACCOUNT-DRAFT')
        page.get_by_role('button', name='退出账户').click()
        page.get_by_role('button', name='确认退出').click()
        expect(page.get_by_role('button', name='登录 / 注册', exact=True)).to_be_visible()
        expect(page.locator('.live-turn')).to_have_count(0)
        expect(page.locator('#live-message')).to_have_value('')
        page.get_by_role('button', name='登录 / 注册', exact=True).click()
        dialog=page.get_by_role('dialog')
        dialog.get_by_role('button', name='忘记密码').click()
        dialog.get_by_label('邮箱', exact=True).fill('vue-browser@example.com')
        dialog.locator('button[type=submit]').click()
        expect(dialog.get_by_role('status')).to_contain_text('请求已受理')
        reset_url=application.state.auth_mailer.password_reset_messages[-1][1]
        page.goto('about:blank')
        page.goto(reset_url)
        dialog=page.get_by_role('dialog')
        expect(dialog.get_by_label('新密码', exact=True)).to_be_visible()
        assert 'token=' not in page.url
        dialog.get_by_label('新密码', exact=True).fill(legacy.NEW_PASSWORD)
        dialog.locator('button[type=submit]').click()
        expect(dialog.get_by_label('邮箱', exact=True)).to_be_visible()
        dialog.get_by_label('邮箱', exact=True).fill('vue-browser@example.com')
        dialog.get_by_label('密码', exact=True).fill(legacy.NEW_PASSWORD)
        dialog.locator('button[type=submit]').click()
        expect(page.get_by_role('button', name='退出账户')).to_be_visible()
    finally:
        context.close()

def test_vue_trial_policy_and_no_history(public_beta_server, browser):
    context=browser.new_context(viewport={'width':324, 'height':700})
    page=context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        page.locator('.live-identity-strip').get_by_role('button', name='阅读政策并开始试用', exact=True).click()
        policy=page.get_by_role('dialog')
        expect(policy.get_by_role('button', name='同意并开始试用')).to_be_disabled()
        policy.get_by_role('checkbox').check()
        policy.get_by_role('button', name='同意并开始试用').click()
        expect(policy).to_have_count(0)
        expect(page.locator('#live-file-input')).to_be_disabled()
        page.locator('#live-message').fill('房东不退押金')
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(page.locator('#live-message')).to_be_enabled()
        page.get_by_role('button', name='查看案件资料').filter(visible=True).click()
        details = page.get_by_role('dialog')
        expect(details).to_contain_text('已整理事实')
        expect(details).to_contain_text('待补充关键事实')
        expect(details.locator('.upload-material-btn')).to_be_disabled()
        expect(details).to_contain_text('试用')
        expect(details).to_contain_text('上传')
        page.keyboard.press('Escape')
        expect(details).to_have_count(0)
        page.reload()
        expect(page.locator('#live-message')).to_be_enabled()
        expect(page.locator('.live-turn')).to_have_count(0)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        context.close()
