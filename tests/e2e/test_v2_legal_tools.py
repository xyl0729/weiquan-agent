"""Root-owned acceptance of independent tools using real local HTTP."""
from pathlib import Path
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)

OUT = Path('.tmp/v2-tools-browser-verified')


def prepare_private_tool_accounts(context, application, prefix):
    headers = {'Origin': public.BASE_URL}
    emails = (f'{prefix}-a@example.com', f'{prefix}-b@example.com')
    for email in emails:
        response = context.request.post(public.BASE_URL+'/api/auth/register', headers=headers,
            data={'email': email, 'password': public.PASSWORD, 'captcha_token': '',
                  'privacy_version': '2026-08-10', 'privacy_accepted': True})
        assert response.status == 202
        code = application.state.auth_mailer.verification_messages[-1][1]
        assert context.request.post(public.BASE_URL+'/api/auth/verify', headers=headers,
            data={'email': email, 'code': code}).status == 200
    assert context.request.post(public.BASE_URL+'/api/auth/login', headers=headers,
        data={'email': emails[0], 'password': public.PASSWORD}).status == 200
    csrf = context.request.get(public.BASE_URL+'/api/auth/csrf').json()['csrf_token']
    assert context.request.post(public.BASE_URL+'/api/privacy/accept',
        headers=headers | {'X-CSRF-Token': csrf},
        data={'policy_version': '2026-08-10', 'context': 'consultation'}).status == 200
    return emails


def switch_tool_account(page, email):
    page.get_by_role('button', name='退出账户', exact=True).click()
    page.get_by_role('button', name='确认退出', exact=True).click()
    page.get_by_role('button', name='登录 / 注册', exact=True).filter(visible=True).first.click()
    login = page.get_by_role('dialog', name='登录账户', exact=True)
    login.get_by_label('邮箱', exact=True).fill(email)
    login.get_by_label('密码', exact=True).fill(public.PASSWORD)
    login.locator('button[type=submit]').click()
    policy = page.get_by_role('dialog', name='隐私政策', exact=True)
    expect(policy).to_be_visible(); policy.get_by_role('checkbox').check()
    policy.get_by_role('button', name='同意并继续', exact=True).click()
    expect(policy).to_have_count(0)


def open_tool(page, name):
    # Wait for the async app and identity bootstrap before counting responsive entries.
    expect(page.get_by_role('button', name='新咨询', exact=True)).to_be_enabled()
    navigation_name = '材料分析' if name == '材料审阅' else name
    entry = page.get_by_role('button', name=re.compile(navigation_name)).filter(visible=True)
    if entry.count() == 0:
        page.get_by_role('button', name='打开独立法律工具', exact=True).click()
        page.get_by_role('tab', name=f'切换到{navigation_name}', exact=True).click()
    else:
        entry.first.click()
    region = page.get_by_role('region', name=f'{name}工作区', exact=True)
    expect(region).to_be_visible()
    return region


def geometry(page, region, name, width):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert region.evaluate('(el)=>el.scrollWidth <= el.clientWidth'), region.evaluate('''(el)=>{
        const bound=el.getBoundingClientRect();
        return [...el.querySelectorAll('*')].filter(child=>{
            const rect=child.getBoundingClientRect();
            return rect.width && (rect.right>bound.right+1 || rect.left<bound.left-1);
        }).slice(0,12).map(child=>({tag:child.tagName,classes:child.className,
            width:child.getBoundingClientRect().width,scroll:child.scrollWidth}));
    }''')
    for selector in ('.live-brand > span', '.live-header nav button'):
        for item in page.locator(selector).filter(visible=True).all():
            assert item.evaluate('''(el)=>{
                const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
                let node;
                while(node=walker.nextNode()) {
                    if(!node.textContent.trim()) continue;
                    const range=document.createRange();range.selectNodeContents(node);
                    if(range.getClientRects().length>1) return false;
                }
                return true;
            }'''), 'header text must not collapse into vertical words'
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT/f'{name}-{width}.png'), animations='disabled')


def test_desktop_feature_rail_is_compact_and_keeps_history_available(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    try:
        page.goto(local.BASE_URL); expect(page.locator('#live-message')).to_be_enabled()
        nav = page.get_by_role('navigation', name='功能导航', exact=True)
        sidebar = page.locator('.live-sidebar')
        expect(nav).to_be_visible(); expect(sidebar).to_be_visible()
        box = nav.bounding_box(); history = sidebar.bounding_box()
        assert box['width'] <= 76 and box['x'] + box['width'] <= history['x'] + 1
        for name in ('法规查询', '材料分析', '文书起草', '智能咨询'):
            button = nav.get_by_role('button', name=re.compile(name))
            expect(button).to_be_visible()
            assert button.bounding_box()['width'] <= 48
            button.focus(); button.press('Enter')
            if name == '智能咨询':
                expect(page.locator('#live-message')).to_be_visible()
            else:
                region_name = '材料审阅' if name == '材料分析' else name
                expect(page.get_by_role('region', name=f'{region_name}工作区', exact=True)).to_be_visible()
            expect(sidebar).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT/'feature-rail-1440.png'), animations='disabled')
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_law_search_has_real_results_empty_state_and_preserves_unsent_consultation(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page(); errors = []; consultations = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: consultations.append(r.url) if r.method == 'POST' and '/consult' in r.url else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message'); expect(field).to_be_enabled()
        field.fill('UNSENT-CONSULTATION-DRAFT')
        region = open_tool(page, '法规查询')
        expect(region.locator('.law-item-card')).not_to_have_count(0)
        expect(region).to_contain_text('并非全国完整或实时法规库')
        assert region.get_by_role('link', name='权威出处').first.get_attribute('href').startswith('https://')
        region.get_by_label('条文关键词', exact=True).fill('违约金')
        with page.expect_response(lambda r: '/api/tools/laws?' in r.url and 'q=' in r.url) as result:
            region.get_by_role('button', name='查询法规', exact=True).click()
        assert result.value.status == 200
        expect(region.locator('.law-item-card')).not_to_have_count(0)
        geometry(page, region, 'laws', width)
        region.get_by_label('条文关键词', exact=True).fill('完全不存在的查询原文字符串')
        region.get_by_role('button', name='查询法规', exact=True).click()
        expect(region).to_contain_text('未找到相关条文')
        page.get_by_role('button', name='返回智能咨询', exact=True).click()
        expect(field).to_be_visible(); expect(field).to_have_value('UNSENT-CONSULTATION-DRAFT')
        assert not consultations and not errors
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_material_review_locates_original_paragraphs_and_downloads_catalogue(
    local_full_test_server, browser, tmp_path, width, height,
):
    context = browser.new_context(viewport={'width': width, 'height': height}, accept_downloads=True)
    page = context.new_page(); errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    try:
        page.goto(local.BASE_URL); expect(page.locator('#live-message')).to_be_enabled()
        region = open_tool(page, '材料审阅')
        original = '我已核对本段原文。\n2026年10月24日支付299元。\n合同写明概不退款。'
        region.get_by_label('材料全文内容', exact=True).fill(original)
        with page.expect_response(lambda r: r.url.endswith('/api/tools/materials/review')) as response:
            region.get_by_role('button', name='开始材料审阅', exact=True).click()
        assert response.value.status == 200
        expect(region.get_by_role('region', name='审阅结果与证据目录')).to_be_visible()
        region.get_by_role('button', name='查看原文段落', exact=True).click()
        expect(region.locator('.paragraph-row')).to_have_count(3)
        expect(region.locator('.paragraph-row').nth(1)).to_contain_text('2026年10月24日支付299元。')
        geometry(page, region, 'materials', width)
        with page.expect_download() as pending:
            region.get_by_role('button', name='下载证据目录 (TXT)', exact=True).click()
        download = pending.value
        assert re.fullmatch(r'[A-Za-z0-9_-]+\.txt', download.suggested_filename)
        target = tmp_path/download.suggested_filename; download.save_as(target)
        text = target.read_text(encoding='utf-8-sig')
        assert '证明事项待填写' in text and '299元' in text and '第2段' in text
        assert not errors
    finally:
        context.close()


def open_free_template_button(region):
    button = region.get_by_role('button', name=re.compile('免费模板起草'))
    if not button.is_visible():
        region.locator('details.extra-elements-details > summary').click()
    expect(button).to_be_visible()
    return button


def confirm_export_review(container):
    review = container.locator('.document-export-review')
    details = review.locator('> details')
    if details.count() and details.get_attribute('open') is None:
        details.locator('> summary').click()
    for box in review.locator('input[type=checkbox]').all():
        if not box.is_checked():
            box.check()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_document_drafting_previews_edits_and_downloads_current_text(
    local_full_test_server, browser, tmp_path, width, height,
):
    context = browser.new_context(viewport={'width': width, 'height': height}, accept_downloads=True)
    page = context.new_page(); errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    try:
        page.goto(local.BASE_URL); expect(page.locator('#live-message')).to_be_enabled()
        region = open_tool(page, '文书起草')
        facts = region.locator('#draft-facts')
        initial_facts_y = facts.bounding_box()['y']
        facts.fill('我已付款299元，请核对订单。')
        geometry(page, region, 'document-form', width)
        template_btn = open_free_template_button(region)
        with page.expect_response(lambda r: r.url.endswith('/api/tools/documents/preview')) as response:
            template_btn.click()
        assert response.value.status == 200
        body = region.locator('#doc-edit-body')
        expect(body).to_have_value(re.compile('我已付款299元'))
        expect(body).to_have_value(re.compile('【待填写：'))
        region.locator('#doc-edit-title').fill('../个人编辑稿')
        edited = '我自己编辑的正文。\n<script>window.TOOL_SCRIPT=1</script>'
        body.fill(edited)
        geometry(page, region, 'document-preview', width)
        download_btn = region.get_by_role('button', name='下载 TXT', exact=True)
        download_btn.click()
        expect(region.locator('.document-export-review [role="alert"]')).to_be_visible()
        confirm_export_review(region)
        with page.expect_download() as pending:
            download_btn.click()
        download = pending.value
        assert re.fullmatch(r'[A-Za-z0-9_-]+\.txt', download.suggested_filename)
        target = tmp_path/download.suggested_filename; download.save_as(target)
        text = target.read_text(encoding='utf-8-sig')
        assert edited in text and '../个人编辑稿' in text and '草稿' in text
        assert page.evaluate('window.TOOL_SCRIPT === undefined') and not errors
        assert initial_facts_y < height * 0.7, 'the primary facts input must begin in the top 70% of the first screen'
    finally:
        context.close()


def test_clearing_materials_ignores_late_upload_and_stops_the_remaining_batch(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page(); pending = []; posts = []
    try:
        page.goto(local.BASE_URL); expect(page.locator('#live-message')).to_be_enabled()
        region = open_tool(page, '材料审阅')
        region.get_by_role('tab', name='上传文件材料', exact=True).click()
        contents = local.ATTACHMENT_PATH.read_bytes()
        with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/api/attachments')) as uploaded:
            region.locator('#material-file-input').set_input_files({'name': 'first.pdf', 'mimeType': 'application/pdf', 'buffer': contents})
        late_attachment = uploaded.value.json()
        from uuid import uuid4
        late_attachment['id'] = str(uuid4()); late_attachment['original_name'] = 'late-1.pdf'
        expect(region.locator('.live-attachment')).to_have_count(1)
        expect(region.get_by_role('button', name='确认并使用这些文字', exact=True)).to_be_enabled()
        region.get_by_role('button', name='确认并使用这些文字', exact=True).click()
        expect(region.get_by_role('button', name='开始材料审阅', exact=True)).to_be_enabled()
        def hold(route):
            posts.append(route.request.url)
            pending.append(route)
        page.route('**/api/attachments', hold)
        region.locator('#material-file-input').set_input_files([
            {'name': f'late-{i}.pdf', 'mimeType': 'application/pdf', 'buffer': contents} for i in (1, 2)
        ])
        for _ in range(50):
            if pending:
                break
            page.wait_for_timeout(10)
        clear = region.get_by_role('button', name='清空内容', exact=True)
        expect(clear).to_be_enabled()
        assert len(pending) == 1
        clear.click()
        confirmation = page.get_by_role('dialog', name=re.compile('清空|未保存'))
        if confirmation.count():
            confirmation.get_by_role('button', name=re.compile('确认清空|放弃修改')).click()
        pending[0].fulfill(json=late_attachment)
        expect(region.locator('.live-attachment')).to_have_count(0)
        expect(region.locator('#material-file-input')).to_be_enabled()
        page.wait_for_timeout(100)
        assert len(posts) == 1, 'cleared batches must not upload their remaining files'
    finally:
        for route in pending:
            try:
                route.abort()
            except Exception:
                pass
        context.close()


def test_new_consultation_requested_from_dirty_tool_continues_after_confirmation(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}); page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message'); expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        region = open_tool(page, '文书起草'); region.locator('#draft-facts').fill('未下载的个人草稿')
        page.get_by_role('button', name='新咨询', exact=True).click()
        confirmation = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(confirmation).to_be_visible()
        confirmation.get_by_role('button', name='确认离开', exact=True).click()
        expect(page.locator('.plan-document-box')).to_have_count(0)
        expect(field).to_be_visible(); expect(field).to_have_value('')
    finally:
        context.close()


def test_late_private_review_cannot_reappear_after_logout_and_other_account_login(public_beta_server, browser):
    application, _ = public_beta_server
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page(); pending = []
    headers = {'Origin': public.BASE_URL}
    password = public.PASSWORD
    try:
        for email in ('tools-a@example.com', 'tools-b@example.com'):
            registered = context.request.post(public.BASE_URL+'/api/auth/register', headers=headers,
                data={'email': email, 'password': password, 'captcha_token': '',
                      'privacy_version': '2026-08-10', 'privacy_accepted': True})
            assert registered.status == 202
            code = application.state.auth_mailer.verification_messages[-1][1]
            assert context.request.post(public.BASE_URL+'/api/auth/verify', headers=headers, data={'email': email, 'code': code}).status == 200
        assert context.request.post(public.BASE_URL+'/api/auth/login', headers=headers,
            data={'email': 'tools-a@example.com', 'password': password}).status == 200
        csrf = context.request.get(public.BASE_URL+'/api/auth/csrf').json()['csrf_token']
        assert context.request.post(public.BASE_URL+'/api/privacy/accept', headers=headers | {'X-CSRF-Token': csrf},
            data={'policy_version': '2026-08-10', 'context': 'consultation'}).status == 200
        page.goto(public.BASE_URL); expect(page.get_by_role('button', name='退出账户', exact=True)).to_be_visible()
        region = open_tool(page, '材料审阅')
        region.get_by_label('材料全文内容', exact=True).fill('PRIVATE-OWNER-A')
        page.route('**/api/tools/materials/review', lambda route: pending.append(route))
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        for _ in range(50):
            if pending:
                break
            page.wait_for_timeout(10)
        assert len(pending) == 1
        page.get_by_role('button', name='退出账户', exact=True).click()
        page.get_by_role('button', name='确认退出', exact=True).click()
        page.get_by_role('button', name='登录 / 注册', exact=True).filter(visible=True).first.click()
        login = page.get_by_role('dialog', name='登录账户', exact=True)
        login.get_by_label('邮箱', exact=True).fill('tools-b@example.com')
        login.get_by_label('密码', exact=True).fill(password)
        login.locator('button[type=submit]').click()
        policy = page.get_by_role('dialog', name='隐私政策', exact=True)
        expect(policy).to_be_visible(); policy.get_by_role('checkbox').check()
        policy.get_by_role('button', name='同意并继续', exact=True).click()
        expect(region.get_by_label('材料全文内容', exact=True)).to_have_value('')
        pending[0].fulfill(json={'mode': 'local_review', 'notice': 'OLD-PRIVATE-A', 'source_count': 1,
            'sources': [{'source_id': 'pasted-text', 'attachment_id': None, 'name': '旧个人材料', 'origin': 'pasted_text',
                         'paragraphs': [{'index': 1, 'text': 'PRIVATE-OWNER-A'}], 'hits': [], 'checks': []}],
            'evidence_outline': [{'number': 1, 'source_id': 'pasted-text', 'name': '旧个人材料', 'description': '待填写'}]})
        page.wait_for_timeout(100)
        expect(region.get_by_role('region', name='审阅结果与证据目录')).to_have_count(0)
        expect(region).not_to_contain_text('PRIVATE-OWNER-A')
        expect(region.get_by_role('button', name='开始材料审阅', exact=True)).to_be_disabled()
    finally:
        for route in pending:
            try:
                route.abort()
            except Exception:
                pass
        context.close()


def test_document_return_to_elements_does_not_silently_discard_user_edits(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 390, 'height': 844}); page = context.new_page()
    try:
        page.goto(local.BASE_URL); expect(page.locator('#live-message')).to_be_enabled()
        region = open_tool(page, '文书起草')
        region.locator('#draft-facts').fill('已知事实需要保留。')
        open_free_template_button(region).click()
        body = region.locator('#doc-edit-body'); expect(body).to_be_visible()
        body.fill('USER EDIT MUST SURVIVE CANCEL')
        region.get_by_role('button', name='修改输入', exact=True).click()
        confirmation = page.get_by_role('dialog', name=re.compile('未保存的文书修改'))
        expect(confirmation).to_be_visible()
        confirmation.get_by_role('button', name='继续编辑', exact=True).click()
        expect(body).to_have_value('USER EDIT MUST SURVIVE CANCEL')
        region.get_by_role('button', name='修改输入', exact=True).click()
        confirmation.get_by_role('button', name='确定放弃', exact=True).click()
        expect(region.locator('#draft-facts')).to_have_value('已知事实需要保留。')
    finally:
        context.close()


def test_selecting_history_from_dirty_tool_opens_the_requested_case(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}); page = context.new_page()
    try:
        page.goto(local.BASE_URL); field = page.locator('#live-message'); expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE); page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        target = page.request.post(local.BASE_URL+'/api/consult', data={'message': '健身房关门了，预付3000元还有2000元没消费。'})
        assert target.status == 200
        sid = target.json()['session_id']
        page.get_by_role('button', name='刷新历史记录', exact=True).filter(visible=True).click()
        history = page.locator('.live-history-open').filter(has_text='健身房').filter(visible=True)
        expect(history).to_have_count(1)
        region = open_tool(page, '文书起草'); region.locator('#draft-facts').fill('未下载的草稿')
        history.click()
        confirmation = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(confirmation).to_be_visible()
        with page.expect_response(lambda r: r.request.method == 'GET' and r.url.endswith(f'/api/sessions/{sid}')) as opened:
            confirmation.get_by_role('button', name='确认离开', exact=True).click()
        assert opened.value.status == 200
        expect(page.locator('.live-turn').first).to_contain_text('健身房关门了')
    finally:
        context.close()


def test_tool_upload_review_is_separate_from_unsent_consultation_attachments(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}); page = context.new_page()
    try:
        page.goto(local.BASE_URL); field = page.locator('#live-message'); expect(field).to_be_enabled()
        field.fill('CONSULTATION DRAFT WITH UNSENT FILE')
        contents = local.ATTACHMENT_PATH.read_bytes()
        page.locator('#live-file-input').set_input_files({'name': 'composer-only.pdf', 'mimeType': 'application/pdf', 'buffer': contents})
        composer_materials = page.locator('.live-materials')
        expect(composer_materials).to_be_visible(timeout=15000)
        composer_materials.get_by_role('button', name='确认并使用这些文字', exact=True).click()
        expect(composer_materials).to_contain_text('已确认')
        region = open_tool(page, '材料审阅'); region.get_by_role('tab', name='上传文件材料', exact=True).click()
        with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/api/attachments')) as uploaded:
            region.locator('#material-file-input').set_input_files({'name': 'tool-only.pdf', 'mimeType': 'application/pdf', 'buffer': contents})
        tool_id = uploaded.value.json()['id']
        confirm = region.get_by_role('button', name='确认并使用这些文字', exact=True)
        expect(confirm).to_be_enabled(); confirm.click()
        with page.expect_response(lambda r: r.url.endswith('/api/tools/materials/review')) as reviewed:
            region.get_by_role('button', name='开始材料审阅', exact=True).click()
        assert reviewed.value.status == 200
        assert reviewed.value.request.post_data_json == {'attachment_ids': [tool_id]}
        expect(region).to_contain_text('tool-only.pdf')
        expect(region).not_to_contain_text('composer-only.pdf')
        page.get_by_role('button', name='返回智能咨询', exact=True).click()
        confirmation = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(confirmation).to_be_visible(); confirmation.get_by_role('button', name='确认离开', exact=True).click()
        expect(field).to_have_value('CONSULTATION DRAFT WITH UNSENT FILE')
        expect(composer_materials).to_contain_text('composer-only.pdf')
        expect(composer_materials).not_to_contain_text('tool-only.pdf')
    finally:
        context.close()


def test_confirming_two_tool_files_keeps_both_successful_server_results(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page(); held = []
    try:
        page.goto(local.BASE_URL); expect(page.locator('#live-message')).to_be_enabled()
        region = open_tool(page, '材料审阅')
        region.get_by_role('tab', name='上传文件材料', exact=True).click()
        contents = local.ATTACHMENT_PATH.read_bytes()
        region.locator('#material-file-input').set_input_files([
            {'name': name, 'mimeType': 'application/pdf', 'buffer': contents}
            for name in ('first-confirm.pdf', 'second-confirm.pdf')
        ])
        first = region.get_by_role('region', name='材料：first-confirm.pdf', exact=True)
        second = region.get_by_role('region', name='材料：second-confirm.pdf', exact=True)
        expect(second).to_be_visible()
        expect(region.locator('#material-file-input')).to_be_enabled()
        def delay_first(route):
            if route.request.method == 'PATCH' and not held:
                held.append((route, route.fetch()))
            else:
                route.continue_()
        page.route('**/api/attachments/*', delay_first)
        first.get_by_role('button', name='确认并使用这些文字', exact=True).click()
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(10)
        assert len(held) == 1 and held[0][1].status == 200
        button = second.get_by_role('button', name='确认并使用这些文字', exact=True)
        parallel = button.is_enabled()
        if parallel:
            button.click(); expect(second).to_contain_text('已确认')
        held[0][0].fulfill(response=held[0][1])
        expect(first).to_contain_text('已确认')
        if not parallel:
            expect(button).to_be_enabled(); button.click()
        expect(second).to_contain_text('已确认')
        expect(region.get_by_role('button', name='开始材料审阅', exact=True)).to_be_enabled()
    finally:
        for route, _ in held:
            try:
                route.abort()
            except Exception:
                pass
        context.close()


def test_switching_account_during_document_generation_unblocks_the_new_owner(public_beta_server, browser):
    application, _ = public_beta_server
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page(); pending = []
    try:
        _, second_email = prepare_private_tool_accounts(context, application, 'document-reset')
        page.goto(public.BASE_URL)
        expect(page.get_by_role('button', name='退出账户', exact=True)).to_be_visible()
        region = open_tool(page, '文书起草')
        region.locator('#draft-facts').fill('OWNER A PRIVATE FACTS')
        page.route('**/api/tools/documents/preview', lambda route: pending.append(route))
        open_free_template_button(region).click()
        for _ in range(50):
            if pending:
                break
            page.wait_for_timeout(10)
        assert len(pending) == 1
        switch_tool_account(page, second_email)
        expect(region.locator('#draft-facts')).to_be_enabled()
        expect(region.locator('#draft-facts')).to_have_value('')
        try:
            pending[0].fulfill(json={'kind': 'refund_request', 'title': 'OLD OWNER A',
                'body': 'OWNER A PRIVATE FACTS', 'missing_fields': [], 'notice': 'Old response'})
        except Exception:
            # An explicit abort may already have closed the invalidated request.
            pass
        expect(region.locator('#doc-edit-body')).to_have_count(0)
        expect(region).not_to_contain_text('OWNER A PRIVATE FACTS')
        region.locator('#draft-facts').fill('OWNER B CURRENT FACTS')
        page.unroute('**/api/tools/documents/preview')
        template_btn = open_free_template_button(region)
        with page.expect_response(lambda r: r.url.endswith('/api/tools/documents/preview')) as response:
            template_btn.click()
        assert response.value.status == 200
        expect(region.locator('#doc-edit-body')).to_have_value(re.compile('OWNER B CURRENT FACTS'))
    finally:
        for route in pending:
            try:
                route.abort()
            except Exception:
                pass
        context.close()
