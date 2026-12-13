"""Independent headless acceptance of exact version comparison; no model calls."""
from pathlib import Path
import re

from playwright.sync_api import expect
import pytest

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from app.tools.document_comparison import compare_documents

OLD = '标题\n押金2000元\n7日内退还\n共同A\n删除条款\n共同B\n尾'
NEW = '标题\n押金3000元\n10日内退还\n共同A\n共同B\n新增条款\n尾'


def open_comparison(page):
    page.goto(local.BASE_URL)
    expect(page.locator('#live-message')).to_be_enabled()
    entry = page.get_by_role('button', name='文书版本对比', exact=True).filter(visible=True)
    if entry.count():
        entry.click()
    else:
        skills = page.get_by_role('button', name='技能中心', exact=True).filter(visible=True)
        if skills.count():
            skills.click()
        else:
            page.get_by_role('button', name='打开独立法律工具', exact=True).click()
            page.get_by_role('tab', name='切换到技能中心', exact=True).click()
        page.get_by_role('region', name='技能中心', exact=True).locator('.skill-card').filter(
            has=page.get_by_role('heading', name='文书版本对比', exact=True)).click()
    tool = page.get_by_role('region', name='文书版本对比工具', exact=True)
    expect(tool).to_be_visible()
    tool.locator('#compare-before-name').fill('原合同')
    tool.locator('#compare-after-name').fill('修改合同')
    tool.locator('#compare-before-text').fill(OLD)
    tool.locator('#compare-after-text').fill(NEW)
    return tool


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_comparison_exact_http_download_navigation_and_geometry(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page(); errors = []; posts = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: posts.append(r.url) if r.method == 'POST' else None)
    try:
        tool = open_comparison(page)
        assert page.locator('.tools-navbar-left').bounding_box()['height'] <= 40
        with page.expect_response(lambda r: r.url.endswith('/api/tools/documents/compare')) as response:
            tool.get_by_role('button', name='开始对比', exact=True).click()
        assert response.value.status == 200
        payload = response.value.request.post_data_json
        assert set(payload) == {'before', 'after'}
        report = tool.get_by_role('region', name='文书版本对比结果', exact=True)
        expect(report).to_be_visible()
        for text in ['押金2000元', '押金3000元', '7日内退还', '10日内退还', '删除条款', '新增条款']:
            expect(report).to_contain_text(text)
        expected = response.value.json()
        assert expected['summary']['changed_blocks'] == 3
        report.get_by_role('checkbox', name='只看差异', exact=True).uncheck()
        expect(report).to_contain_text('共同A')
        report.get_by_role('checkbox', name='只看差异', exact=True).check()
        changed_ids = [h['id'] for h in expected['hunks'] if h['kind'] != 'unchanged']
        for target_id in changed_ids[:2]:
            report.get_by_role('button', name='下一处变更', exact=True).click()
            expect(report.locator('.is-active-hunk')).to_have_attribute('data-hunk-id', target_id)
            expect(report.locator('.is-active-hunk')).to_be_in_viewport()
        report.get_by_role('button', name='上一处变更', exact=True).click()
        expect(report.locator('.is-active-hunk')).to_have_attribute('data-hunk-id', changed_ids[0])
        with page.expect_download() as downloaded:
            report.get_by_role('button', name='下载对比报告 (TXT)', exact=True).click()
        content = downloaded.value.path().read_text(encoding='utf-8-sig')
        assert all(s in content for s in ['原合同', '修改合同', '押金2000元', '押金3000元', '7日内退还', '10日内退还'])
        assert expected['notice'] in content
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert tool.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        output = Path('.tmp/version-comparison-browser'); output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / f'compare-{width}.png'), full_page=True)
        assert posts == [local.BASE_URL + '/api/tools/documents/compare']
        assert not errors
    finally:
        context.close()


def test_identical_and_return_to_edit_preserve_spaces(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_comparison(page)
        original = '  合同正文  \n\n尾行\n'
        for selector in ['#compare-before-text', '#compare-after-text']:
            tool.locator(selector).fill(original)
        tool.get_by_role('button', name='开始对比', exact=True).click()
        report = tool.get_by_role('region', name='文书版本对比结果', exact=True)
        expect(report).to_contain_text('两个版本的文字一致')
        with page.expect_download() as downloaded:
            report.get_by_role('button', name='下载对比报告 (TXT)', exact=True).click()
        content = downloaded.value.path().read_text(encoding='utf-8-sig')
        assert '  合同正文  ' in content and '尾行' in content
        report.get_by_role('checkbox', name='只看差异', exact=True).uncheck()
        rows = report.locator('.side-before .line-content')
        assert rows.all_text_contents() == original.split('\n')
        report.get_by_role('button', name='返回修改', exact=True).click()
        expect(tool.locator('#compare-before-text')).to_have_value(original)
        expect(tool.locator('#compare-after-text')).to_have_value(original)
    finally:
        context.close()


def test_api_error_keeps_both_inputs_and_retry_works(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_comparison(page)
        page.route('**/api/tools/documents/compare', lambda route: route.fulfill(status=503,
            json={'detail': {'code': 'temporarily_unavailable', 'message': '对比暂时不可用'}}))
        tool.get_by_role('button', name='开始对比', exact=True).click()
        expect(tool.get_by_role('alert')).to_be_visible()
        expect(tool.locator('#compare-before-text')).to_have_value(OLD)
        expect(tool.locator('#compare-after-text')).to_have_value(NEW)
        page.unroute('**/api/tools/documents/compare')
        tool.get_by_role('button', name='开始对比', exact=True).click()
        expect(tool.get_by_role('region', name='文书版本对比结果', exact=True)).to_be_visible()
    finally:
        context.close()


def test_whitespace_only_input_and_confirmed_clear(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_comparison(page)
        tool.locator('#compare-before-text').fill('  \n\n\t')
        expect(tool.get_by_role('button', name='开始对比', exact=True)).to_be_disabled()
        tool.get_by_role('button', name='清空重置', exact=True).click()
        dialog = page.get_by_role('dialog', name='确认清空内容', exact=True)
        expect(dialog).to_be_visible()
        dialog.get_by_role('button', name='取消', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(tool.locator('#compare-before-text')).to_have_value('  \n\n\t')
        expect(tool.locator('#compare-after-text')).to_have_value(NEW)
        tool.get_by_role('button', name='清空重置', exact=True).click()
        dialog.get_by_role('button', name='确定清空', exact=True).click()
        expect(tool.locator('#compare-before-text')).to_have_value('')
        expect(tool.locator('#compare-after-text')).to_have_value('')
        expect(tool.locator('#compare-before-name')).to_have_value('前版文书')
        expect(tool.locator('#compare-after-name')).to_have_value('后版文书')
    finally:
        context.close()


def test_changing_input_source_blocks_late_result_and_protects_hidden_text(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page(); pending = []
    try:
        tool = open_comparison(page)
        page.evaluate("""() => {
            const originalFetch = window.fetch.bind(window);
            window.fetch = (input, init) => String(input).endsWith('/api/tools/documents/compare')
                ? originalFetch(input, {...init, signal:undefined}) : originalFetch(input, init);
        }""")
        page.route('**/api/tools/documents/compare', lambda route: pending.append(route))
        tool.get_by_role('button', name='开始对比', exact=True).click()
        expect(tool.get_by_role('button', name='开始对比', exact=True)).to_be_disabled()
        assert len(pending) == 1
        before = tool.get_by_role('region', name='前版输入', exact=True)
        before.get_by_role('button', name='案件附件', exact=True).click()
        pending[0].fulfill(json=compare_documents(dict(name='原合同', text=OLD), dict(name='修改合同', text=NEW)))
        expect(tool.get_by_role('region', name='文书版本对比结果', exact=True)).to_have_count(0)
        skills_entry = page.get_by_role('button', name='技能中心', exact=True).filter(visible=True)
        if skills_entry.count():
            skills_entry.click()
        else:
            page.get_by_role('tab', name='切换到技能中心', exact=True).click()
        dialog = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(dialog).to_be_visible()
        dialog.get_by_role('button', name='取消并去保存', exact=True).click()
        before.get_by_role('button', name='粘贴文本', exact=True).click()
        expect(tool.locator('#compare-before-text')).to_have_value(OLD)
    finally:
        context.close()


def test_deterministic_report_survives_changing_ai_settings(local_full_test_server, browser):
    from tests.e2e.test_v2_custom_models import KEY
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_comparison(page)
        tool.get_by_role('button', name='开始对比', exact=True).click()
        report = tool.get_by_role('region', name='文书版本对比结果', exact=True)
        expect(report).to_be_visible()
        page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True).click()
        dialog = page.get_by_role('dialog', name='模型与咨询引擎设置', exact=True)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        dialog.locator('#custom-api-key').fill(KEY)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(report).to_be_visible()
        expect(report).to_contain_text('押金3000元')
        assert KEY not in page.locator('body').inner_text()
    finally:
        context.close()


def test_comparison_copy_failure_is_not_reported_as_success(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_comparison(page)
        tool.get_by_role('button', name='开始对比', exact=True).click()
        report = tool.get_by_role('region', name='文书版本对比结果', exact=True)
        expect(report).to_be_visible()
        page.evaluate("""() => {
          Object.defineProperty(navigator, 'clipboard', {configurable:true,
            value:{writeText:async()=>{throw Error('synthetic clipboard denial')}}});
          document.execCommand=()=>false;
        }""")
        copy = report.get_by_role('button', name='复制对比报告', exact=True)
        copy.click()
        expect(report).to_contain_text(re.compile('复制.*失败'))
        expect(copy).not_to_contain_text('已复制')
    finally:
        context.close()


def test_long_literal_markup_is_text_and_does_not_overflow_mobile(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 324, 'height': 700}); page = context.new_page()
    try:
        tool = open_comparison(page)
        old = '<script>window.__comparison_bad=true</script>' + 'A' * 1200
        new = '<img src=x onerror="window.__comparison_bad=true">' + 'B' * 1200
        tool.locator('#compare-before-text').fill(old)
        tool.locator('#compare-after-text').fill(new)
        tool.get_by_role('button', name='开始对比', exact=True).click()
        report = tool.get_by_role('region', name='文书版本对比结果', exact=True)
        expect(report).to_contain_text(old)
        expect(report).to_contain_text(new)
        assert page.evaluate('window.__comparison_bad === undefined')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert tool.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    finally:
        context.close()


def test_confirmed_case_attachments_compare_without_case_writes(local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        ids = []
        for index, text in enumerate([OLD, NEW], 1):
            upload = context.request.post(local.BASE_URL + '/api/attachments', multipart={'file': {
                'name': f'contract-version-{index}.pdf', 'mimeType': 'application/pdf',
                'buffer': local.ATTACHMENT_PATH.read_bytes()}})
            assert upload.status == 200
            aid = upload.json()['id']
            assert context.request.patch(local.BASE_URL + f'/api/attachments/{aid}', data={'confirmed_text': text}).status == 200
            ids.append(aid)
        consultation = context.request.post(local.BASE_URL + '/api/consult', data={
            'message': local.FOLLOWUP_MESSAGE, 'attachment_ids': ids})
        assert consultation.status == 200
        session_url = local.BASE_URL + '/api/sessions/' + consultation.json()['session_id']
        before = context.request.get(session_url).json()
        page.goto(local.BASE_URL)
        page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        page.get_by_role('button', name='技能中心', exact=True).click()
        page.get_by_role('region', name='技能中心', exact=True).locator('.skill-card').filter(
            has=page.get_by_role('heading', name='文书版本对比', exact=True)).click()
        tool = page.get_by_role('region', name='文书版本对比工具', exact=True)
        for side, aid in zip(['前版输入', '后版输入'], ids):
            region = tool.get_by_role('region', name=side, exact=True)
            region.get_by_role('button', name='案件附件', exact=True).click()
            region.locator(f'input[type=radio][value="{aid}"]').check()
        with page.expect_response(lambda r:r.url.endswith('/api/tools/documents/compare')) as response:
            tool.get_by_role('button', name='开始对比', exact=True).click()
        assert response.value.status == 200
        assert response.value.json()['before']['attachment_id'] == ids[0]
        assert response.value.json()['after']['attachment_id'] == ids[1]
        expect(tool.get_by_role('region', name='文书版本对比结果', exact=True)).to_contain_text('押金3000元')
        assert context.request.get(session_url).json() == before
    finally:
        context.close()
