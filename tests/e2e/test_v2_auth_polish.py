"""Root-owned auth usability checks using only isolated fake services."""
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import public, vue_entry, public_beta_server, browser, playwright


@pytest.mark.parametrize('width,height',[(1440,900),(390,844),(324,700)])
def test_password_eye_modes_preserve_values_and_never_submit(public_beta_server,browser,width,height):
    context=browser.new_context(viewport={'width':width,'height':height})
    page=context.new_page();writes=[]
    page.on('request',lambda r:writes.append(r.url) if r.method=='POST' else None)
    try:
        page.goto(public.BASE_URL)
        page.get_by_role('button',name='登录 / 注册',exact=True).filter(visible=True).first.click()
        dialog=page.get_by_role('dialog',name='登录账户',exact=True)
        password=dialog.get_by_label('密码',exact=True)
        password.fill('browser-only-example')
        expect(password).to_have_attribute('type','password')
        expect(password).to_have_attribute('autocomplete','current-password')
        before=len(writes)
        eye=dialog.get_by_role('button',name='显示密码',exact=True)
        eye.click()
        expect(password).to_have_attribute('type','text')
        expect(password).to_have_value('browser-only-example')
        expect(dialog.get_by_role('button',name='隐藏密码',exact=True)).to_have_attribute('aria-pressed','true')
        assert len(writes)==before
        dialog.get_by_role('button',name='隐藏密码',exact=True).press('Enter')
        expect(password).to_have_attribute('type','password')
        password.focus()
        password.evaluate("el=>el.dispatchEvent(new KeyboardEvent('keydown',{key:'A',bubbles:true,modifierCapsLock:true}))")
        expect(dialog).to_contain_text('大写锁定已开启')
        dialog.get_by_label('邮箱',exact=True).focus()
        expect(dialog.get_by_text('大写锁定已开启',exact=True)).not_to_be_visible()
        dialog.get_by_role('button',name='注册',exact=True).click()
        dialog=page.get_by_role('dialog',name='创建账户',exact=True)
        expect(dialog.get_by_role('navigation',name='其他账户操作',exact=True)).to_have_count(0)
        password=dialog.get_by_label('密码',exact=True)
        expect(password).to_have_attribute('type','password')
        expect(password).to_have_attribute('autocomplete','new-password')
        password.fill('registration-example')
        dialog.get_by_role('button',name='显示密码',exact=True).click()
        expect(password).to_have_attribute('type','text')
        dialog.get_by_role('button',name='隐藏密码',exact=True).click()
        expect(password).to_have_attribute('type','password')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert dialog.evaluate('(el)=>el.scrollWidth<=el.clientWidth')
        from pathlib import Path
        out=Path('.tmp/auth-polish-browser');out.mkdir(parents=True,exist_ok=True)
        # Clear before screenshots; never record even synthetic plaintext credentials.
        password.fill('')
        page.screenshot(path=str(out/f'register-{width}.png'))
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        page.get_by_role('button',name='登录 / 注册',exact=True).filter(visible=True).first.click()
        dialog=page.get_by_role('dialog',name='登录账户',exact=True)
        expect(dialog.get_by_label('密码',exact=True)).to_have_attribute('type','password')
        expect(dialog.get_by_label('密码',exact=True)).to_have_value('')
        assert len(writes)==before
        page.screenshot(path=str(out/f'login-{width}.png'))
        dialog.get_by_role('button',name='关闭对话框',exact=True).click()
        expect(dialog).to_have_count(0)
    finally:
        context.close()


def test_register_verify_reset_password_and_login_remain_usable(public_beta_server,browser):
    import re
    application,_=public_beta_server
    context=browser.new_context(viewport={'width':390,'height':844})
    page=context.new_page()
    try:
        page.goto(public.BASE_URL)
        page.get_by_role('button',name='登录 / 注册',exact=True).filter(visible=True).first.click()
        dialog=page.get_by_role('dialog',name='登录账户',exact=True)
        dialog.get_by_role('button',name='注册',exact=True).click()
        dialog=page.get_by_role('dialog',name='创建账户',exact=True)
        dialog.get_by_label('邮箱',exact=True).fill('auth-polish@example.com')
        dialog.get_by_label('密码',exact=True).fill('synthetic-before-reset')
        dialog.get_by_role('button',name='显示密码',exact=True).click()
        dialog.get_by_role('checkbox',name=re.compile('我已阅读')).check()
        dialog.get_by_role('button',name='注册并发送验证邮件',exact=True).click()
        dialog=page.get_by_role('dialog',name='验证邮箱',exact=True)
        expect(dialog).to_be_visible()
        code=application.state.auth_mailer.verification_messages[-1][1]
        dialog.get_by_label('邮件验证码',exact=True).fill(code)
        dialog.get_by_role('button',name='验证邮箱',exact=True).click()
        dialog=page.get_by_role('dialog',name='登录账户',exact=True)
        expect(dialog).to_be_visible()
        dialog.get_by_role('button',name='忘记密码',exact=True).click()
        dialog=page.get_by_role('dialog',name='找回密码',exact=True)
        dialog.get_by_label('邮箱',exact=True).fill('auth-polish@example.com')
        dialog.get_by_role('button',name='发送重置邮件',exact=True).click()
        expect(dialog).to_contain_text('请求已受理')
        reset_url=application.state.auth_mailer.password_reset_messages[-1][1]
        public._open_mail_link(page,reset_url)
        dialog=page.get_by_role('dialog',name='设置新密码',exact=True)
        expect(dialog).to_be_visible()
        assert '#' not in page.url
        password=dialog.get_by_label('新密码',exact=True)
        expect(password).to_have_attribute('type','password')
        password.fill('synthetic-after-reset')
        dialog.get_by_role('button',name='显示密码',exact=True).click()
        expect(password).to_have_attribute('type','text')
        dialog.get_by_role('button',name='保存新密码',exact=True).click()
        dialog=page.get_by_role('dialog',name='登录账户',exact=True)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_label('密码',exact=True)).to_have_attribute('type','password')
        expect(dialog.get_by_label('密码',exact=True)).to_have_value('')
        dialog.get_by_label('邮箱',exact=True).fill('auth-polish@example.com')
        dialog.get_by_label('密码',exact=True).fill('synthetic-after-reset')
        dialog.locator('form button[type=submit]').click()
        policy=page.get_by_role('dialog',name='隐私政策',exact=True)
        expect(policy).to_be_visible()
        policy.get_by_role('checkbox').check()
        policy.get_by_role('button',name='同意并继续',exact=True).click()
        expect(page.locator('#live-message')).to_be_enabled()
        expect(page.get_by_role('button',name='退出账户',exact=True)).to_be_visible()
    finally:
        context.close()


def test_submit_masks_visible_password_even_when_login_fails(public_beta_server,browser):
    context=browser.new_context()
    page=context.new_page();held=[]
    try:
        page.goto(public.BASE_URL)
        page.get_by_role('button',name='登录 / 注册',exact=True).filter(visible=True).first.click()
        dialog=page.get_by_role('dialog',name='登录账户',exact=True)
        dialog.get_by_label('邮箱',exact=True).fill('synthetic@example.com')
        password=dialog.get_by_label('密码',exact=True)
        password.fill('only-in-isolated-browser')
        dialog.get_by_role('button',name='显示密码',exact=True).click()
        page.route('**/api/auth/login',lambda route:held.append(route))
        dialog.locator('form button[type=submit]').click()
        expect(password).to_be_disabled()
        expect(password).to_have_attribute('type','password')
        expect(dialog.get_by_role('button',name='显示密码',exact=True)).to_be_disabled()
        assert held
        held[0].fulfill(status=401,content_type='application/json',body='{"detail":{"code":"invalid_credentials","message":"邮箱或密码不正确"}}')
        expect(password).to_be_enabled()
        expect(password).to_have_attribute('type','password')
        expect(password).to_have_value('only-in-isolated-browser')
    finally:
        context.close()
