"""Actual browser download: current edited content, real DOCX, no model call on export."""
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import re

import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_legal_tools import open_tool, geometry
from tests.e2e.test_v2_production_ui import local, vue_entry, local_full_test_server, browser, playwright
from tests.e2e.test_v2_drafting_pagination import drafting_qwen

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def confirm_export(region):
    review = region.get_by_role('region', name='使用提示', exact=True)
    review.locator('details > summary').first.click()
    for check in review.get_by_role('checkbox').all():
        check.check()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_word_download_uses_current_edited_content_without_post(local_full_test_server, browser, tmp_path, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height}, accept_downloads=True)
    page = context.new_page(); errors = []; posts = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: posts.append(r.url) if r.method == 'POST' else None)
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '文书起草')
        region.locator('#draft-facts').fill('我已经付款2000元，对方尚未提供服务。')
        region.locator('.extra-elements-summary').click()
        region.get_by_role('button', name=re.compile('免费模板起草')).click()
        body = region.locator('#doc-edit-body')
        expect(body).to_be_visible()
        title = '../我核对的退款申请 & <测试>'
        text = '用户编辑后的事实：金额为1999元。\n\n【待填写：收件人】\n<script>window.DOCX_INJECTION=1</script>\n特殊字符：A&B 😀'
        region.locator('#doc-edit-title').fill(title); body.fill(text)
        confirm_export(region)
        page.evaluate('''()=>{
          const create=URL.createObjectURL.bind(URL),revoke=URL.revokeObjectURL.bind(URL);
          window.__docxUrls=[];window.__docxRevoked=[];
          URL.createObjectURL=(blob)=>{window.__docxMime=blob.type;const u=create(blob);window.__docxUrls.push(u);return u;};
          URL.revokeObjectURL=(url)=>{window.__docxRevoked.push(url);return revoke(url);};
        }''')
        before = len(posts)
        with page.expect_download() as pending:
            region.get_by_role('button', name='下载 Word', exact=True).click()
        download = pending.value
        assert re.fullmatch(r'[A-Za-z0-9_-]+\.docx', download.suggested_filename)
        target = tmp_path / download.suggested_filename; download.save_as(target)
        with ZipFile(target) as z:
            assert z.testzip() is None
            document = ET.fromstring(z.read('word/document.xml'))
            paragraphs = [''.join(t.text or '' for t in p.iter(W + 't')) for p in document.findall(f'{W}body/{W}p')]
            joined = '\n'.join(paragraphs)
            assert title in joined and text in joined
            assert '2000元' not in joined
            assert '草稿' in joined
            assert not any('vba' in name.lower() for name in z.namelist())
            assert 'docProps/custom.xml' not in z.namelist()
            assert '内容标识 ID' not in joined
        assert len(posts) == before
        assert page.evaluate('window.__docxMime') == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        page.wait_for_function('()=>window.__docxUrls.length>0 && window.__docxUrls.every(u=>window.__docxRevoked.includes(u))')
        assert page.evaluate('window.DOCX_INJECTION === undefined')
        expect(body).to_have_value(text)
        body.fill('   ')
        button = region.get_by_role('button', name='下载 Word', exact=True)
        # Empty drafts must never generate an apparently complete document.
        if button.is_enabled():
            button.click()
            expect(region.locator('.live-error')).to_be_visible()
        else:
            expect(button).to_be_disabled()
        body.fill(text)
        geometry(page, region, 'word-export', width)
        assert not errors
    finally:
        context.close()


def test_leaving_drafting_during_lazy_load_cannot_download_old_private_text(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, accept_downloads=True)
    page = context.new_page(); held = []; downloads = []
    page.on('download', lambda d: downloads.append(d))
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '文书起草')
        region.locator('#draft-facts').fill('不应在离开工作区后下载的旧文书。')
        region.locator('.extra-elements-summary').click()
        region.get_by_role('button', name=re.compile('免费模板起草')).click()
        expect(region.locator('#doc-edit-body')).to_be_visible()
        confirm_export(region)
        page.route('**/documentDocx-*.js', lambda route: held.append(route))
        region.get_by_role('button', name='下载 Word', exact=True).click()
        expect(region.get_by_role('button', name=re.compile('导出|下载 Word|准备 Word'))).to_be_disabled()
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(10)
        assert held, 'test must delay the actual lazy DOCX module'
        page.get_by_role('button', name='新咨询', exact=True).click()
        confirm = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(confirm).to_be_visible()
        confirm.get_by_role('button', name='确认离开', exact=True).click()
        expect(region).not_to_be_visible()
        held[0].continue_()
        page.wait_for_load_state('networkidle')
        assert downloads == [], 'an abandoned export must not download private text'
    finally:
        for route in held:
            try:
                route.abort()
            except Exception:
                pass
        context.close()


def test_ai_draft_exports_user_edit_without_another_model_call(drafting_qwen, local_full_test_server, browser):
    calls, _ = drafting_qwen
    context = browser.new_context(accept_downloads=True); page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '文书起草')
        region.get_by_role('radio', name='陈述情况或留档', exact=False).click()
        region.locator('#draft-facts').fill('已付款299元，约定的服务尚未提供。')
        region.locator('#draft-request').fill('请核对订单并协商退款。')
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        body = region.locator('#doc-edit-body')
        expect(body).to_have_value(re.compile('299元'))
        assert len(calls) == 1
        body.fill('AI草稿经过我核对后的最终正文：协商退款199元。')
        confirm_export(region)
        with page.expect_download() as pending:
            region.get_by_role('button', name='下载 Word', exact=True).click()
        with ZipFile(pending.value.path()) as z:
            assert z.testzip() is None
            xml = ET.fromstring(z.read('word/document.xml'))
            text = ''.join(t.text or '' for t in xml.iter(W + 't'))
            assert '协商退款199元' in text and '299元' not in text
            content_id = re.search(r'内容标识 ID：(AIGC-[0-9a-f]{16})', text)
            assert content_id and '本内容由 AI 辅助生成' in text
            core = ET.fromstring(z.read('docProps/core.xml'))
            assert core.findtext('{http://purl.org/dc/elements/1.1/}identifier') == content_id[1]
            custom = ET.fromstring(z.read('docProps/custom.xml'))
            props = {p.attrib['name']: p[0].text for p in custom}
            assert props['AIGC_ContentID'] == content_id[1]
            assert props['AIGC_Generated'] == 'true'
        assert len(calls) == 1
    finally:
        context.close()
