"""Independent workbench acceptance through actual HTTP and a headless browser."""
import re
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v2_production_ui import local, vue_entry, browser, playwright, local_full_test_server
from tests.e2e.test_v2_legal_tools import open_tool, geometry
from tests.e2e.test_v2_case_management import facts_dialog


def start_case(page):
    page.goto(local.BASE_URL)
    field = page.locator('#live-message')
    expect(field).to_be_enabled()
    field.fill(local.FOLLOWUP_MESSAGE)
    page.locator('#live-composer button[type=submit]').click()
    expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
    expect(field).to_be_enabled()


def workbench(page):
    page.get_by_role('button', name='打开办理工作台', exact=True).click(timeout=4000)
    dialog = page.get_by_role('dialog', name='案件办理工作台', exact=True)
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role('button', name='添加证据项')).to_be_enabled()
    return dialog


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_evidence_reminders_calendar_and_private_handoff(local_full_test_server, browser, tmp_path, width, height):
    context = browser.new_context(viewport={'width':width,'height':height},accept_downloads=True)
    page = context.new_page()
    errors = []
    page.on('pageerror',lambda error:errors.append(str(error)))
    try:
        start_case(page)
        dialog = workbench(page)
        dialog.get_by_role('button',name='添加证据项').click()
        dialog.get_by_label('证据名称',exact=True).fill('押金支付回单')
        dialog.get_by_label('拟证明目的',exact=True).fill('证明已经交付押金')
        dialog.get_by_label('备忘与补充说明',exact=True).fill('第一行：保存原件\n第二行：补齐银行流水')
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button',name='保存证据台账',exact=True).click()
        assert saved.value.status == 200
        expect(dialog.get_by_role('button',name='保存证据台账',exact=True)).to_be_disabled()
        expect(dialog.get_by_label('备忘与补充说明',exact=True)).to_have_value('第一行：保存原件\n第二行：补齐银行流水')
        dialog.get_by_role('tab',name=re.compile('办理提醒')).click()
        dialog.get_by_role('button',name='添加提醒项',exact=True).click()
        dialog.locator('.reminder-title-input').fill('回访房东13812345678')
        dialog.get_by_label('提醒日期',exact=True).fill('2026-12-01')
        with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button',name='保存办理提醒',exact=True).click()
        assert saved.value.status == 200
        with page.expect_download() as calendar:
            dialog.get_by_role('button',name=re.compile('导出.*日历')).click()
        content = calendar.value.path().read_text(encoding='utf-8')
        assert 'BEGIN:VCALENDAR' in content and '20261201' in content
        dialog.get_by_role('tab',name=re.compile('交接')).click()
        expect(dialog.get_by_label('交接材料包内容预览',exact=True)).not_to_have_value(re.compile('13812345678'))
        expect(dialog).to_contain_text('手机号1处')
        expect(dialog.get_by_role('checkbox',name=re.compile('邮箱'))).to_be_checked()
        with page.expect_download() as exported:
            dialog.get_by_role('button',name=re.compile('下载.*材料包')).click()
        text = exported.value.path().read_text(encoding='utf-8')
        assert '押金支付回单' in text and '13812345678' not in text
        if width <= 640:
            bounds = dialog.bounding_box()
            for tab in dialog.get_by_role('tab').all():
                rect = tab.bounding_box()
                assert rect['x'] >= bounds['x'] and rect['x'] + rect['width'] <= bounds['x'] + bounds['width']
        geometry(page, dialog, 'case-workbench', width)
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        dialog = workbench(page)
        expect(dialog.get_by_label('证据名称',exact=True)).to_have_value('押金支付回单')
        assert not errors
    finally:
        context.close()


def test_contract_check_quotes_match_original_and_download(local_full_test_server, browser):
    context = browser.new_context(accept_downloads=True)
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page,'材料审阅')
        text = '双方应妥善保存交付记录。\n任何情况下概不退款，最终解释权归商家所有。'
        region.locator('textarea').first.fill(text)
        region.get_by_role('button',name='合同风险审查',exact=True).click()
        result = region.get_by_role('region',name='合同风险审查结果',exact=True)
        expect(result).to_be_visible()
        expect(result).to_contain_text('任何情况下概不退款，最终解释权归商家所有。')
        expect(result).to_contain_text('本地规则')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        context.close()


def test_confirmed_prefill_versions_comparison_and_restore_without_model_calls(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(8000)
    errors, generations = [], []
    page.on('pageerror',lambda error:errors.append(str(error)))
    page.on('request',lambda request: generations.append(request.url) if request.method=='POST' and '/api/tools/documents/' in request.url else None)
    try:
        start_case(page)
        dialog = facts_dialog(page)
        dialog.locator('.fact-field-card').filter(has_text='扣款金额').locator('input[type=number]').fill('300')
        dialog.get_by_role('button',name='改动预览',exact=True).click()
        dialog.get_by_role('button',name='确认并保存案情',exact=True).click()
        expect(dialog).to_have_count(0)
        region = open_tool(page,'文书起草')
        region.locator('#draft-facts').fill('保留我的原始输入')
        region.get_by_role('button',name='填入案件事实',exact=True).click()
        seed = page.get_by_role('dialog',name=re.compile('核对并引入案件事实|案件事实预填核对'))
        expect(seed).to_be_visible()
        expect(seed.locator('.seed-field-text')).to_contain_text('300')
        expect(seed.locator('.seed-field-text')).not_to_contain_text('2000')
        expect(region.locator('#draft-facts')).to_have_value('保留我的原始输入')
        assert not generations
        seed.get_by_role('button',name='确认预填到表单',exact=True).click()
        assert '300' in region.locator('#draft-facts').input_value()
        region.locator('.extra-elements-summary').click()
        region.get_by_role('button',name='免费模板起草',exact=True).click()
        title,body = region.locator('#doc-edit-title'), region.locator('#doc-edit-body')
        expect(title).to_be_visible()
        for heading,content in [('第一稿','第一稿：请核对付款凭证。'),('第二稿','第二稿：补充已联系对方的记录。')]:
            title.fill(heading);body.fill(content)
            with page.expect_response(lambda response:response.request.method=='POST' and response.url.endswith('/workbench/versions')) as saved:
                region.get_by_role('button',name='保存到本咨询',exact=True).click()
            assert saved.value.status == 200
        assert len(generations) == 1 and generations[0].endswith('/preview')
        page.get_by_role('button',name='返回智能咨询',exact=True).click()
        leave = page.get_by_role('dialog',name='离开当前工具？',exact=True)
        if leave.count(): leave.get_by_role('button',name='确认离开',exact=True).click()
        dialog = workbench(page)
        dialog.get_by_role('tab',name=re.compile('已保存文书与分析')).click()
        expect(dialog.locator('.version-row-card')).to_have_count(2)
        dialog.get_by_role('button', name='版本逐行比对', exact=True).click()
        dialog.locator('.version-select').first.select_option(index=0)
        dialog.locator('.version-select').last.select_option(index=1)
        expect(dialog.locator('.diff-lines-container')).to_contain_text('请核对付款凭证')
        expect(dialog.locator('.diff-lines-container')).to_contain_text('补充已联系对方的记录')
        dialog.get_by_role('tab',name=re.compile('证据台账')).click()
        dialog.get_by_role('button',name='添加证据项').click()
        dialog.get_by_label('证据名称',exact=True).fill('恢复前保留的证据')
        dialog.get_by_role('tab',name=re.compile('已保存文书与分析')).click()
        dialog.get_by_role('button',name=re.compile('恢复编辑|恢复至编辑区')).first.click()
        confirm = page.get_by_role('dialog',name=re.compile('载入历史文书版本|恢复历史版本至文书编辑区|恢复版本确认'))
        expect(confirm).to_contain_text('未保存')
        confirm.get_by_role('button',name='取消',exact=True).click()
        dialog.get_by_role('tab',name=re.compile('证据台账')).click()
        expect(dialog.get_by_label('证据名称',exact=True)).to_have_value('恢复前保留的证据')
        dialog.get_by_role('tab',name=re.compile('已保存文书与分析')).click()
        dialog.get_by_role('button',name=re.compile('恢复编辑|恢复至编辑区')).first.click()
        confirm.get_by_role('button',name='保存修改并载入',exact=True).click()
        first_version = next(item for item in saved.value.json()['versions'] if item['title'] == '第一稿')
        assert first_version['body'].endswith('第一稿：请核对付款凭证。')
        expect(page.locator('#doc-edit-title')).to_have_value('第一稿')
        expect(page.locator('#doc-edit-body')).to_have_value(first_version['body'])
        assert len(generations) == 1 and not errors
        sid = saved.value.json()['session_id']
        state = context.request.get(local.BASE_URL + f'/api/sessions/{sid}/workbench').json()
        assert state['evidence'][0]['name'] == '恢复前保留的证据'
    finally:
        context.close()


def test_late_version_baseline_cannot_save_after_starting_new_case(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(8000)
    pending, posts = [], []
    page.on('request', lambda request: posts.append(request.url)
            if request.method == 'POST' and request.url.endswith('/workbench/versions') else None)
    try:
        start_case(page)
        region = open_tool(page, '文书起草')
        region.locator('#draft-facts').fill('旧案件的私人事实，不可保存至新案件。')
        region.locator('.extra-elements-summary').click()
        region.get_by_role('button', name='免费模板起草',exact=True).click()
        expect(region.locator('#doc-edit-body')).to_be_visible()
        page.route('**/api/sessions/*/workbench', lambda route: pending.append(route)
                   if route.request.method == 'GET' else route.continue_())
        with page.expect_request(lambda request:request.method=='GET' and request.url.endswith('/workbench')):
            region.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert len(pending) == 1
        baseline = context.request.get(pending[0].request.url)
        assert baseline.status == 200
        page.get_by_role('button', name='新咨询', exact=True).click()
        confirm = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        confirm.get_by_role('button', name='确认离开', exact=True).click()
        expect(page.locator('#live-message')).to_be_enabled()
        pending[0].fulfill(response=baseline)
        page.wait_for_timeout(150)
        assert not posts
        assert '文书版本已成功保存' not in page.locator('body').inner_text()
    finally:
        context.close()
