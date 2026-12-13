"""Purpose selection and final document workflows against isolated services."""
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import local, vue_entry, browser, playwright, local_full_test_server
from tests.e2e.test_v2_drafting_pagination import drafting_qwen
from tests.e2e.test_v2_legal_tools import open_tool, geometry


FACTS = '相机送修没修好，对方说旧零件丢了。协议写扔之前得我同意，我没同意。他口头说赔，但没说赔多少。'
REQUEST = '请核实旧零件去向和后续维修安排，赔偿金额之后再核对。'


@pytest.fixture
def purpose_server(drafting_qwen, vue_entry, local_full_test_server):
    return local_full_test_server


def choose_use(tool, label):
    tool.get_by_role('radio', name=label, exact=False).click()


def fill_recipient(tool, value):
    field = tool.locator('#draft-recipient')
    if not field.is_visible():
        tool.locator('.extra-elements-summary').click()
    field.fill(value)


@pytest.mark.parametrize('width,height', [(1440, 1000), (390, 844)])
@pytest.mark.parametrize('use,label,title', [
    ('negotiation', '向对方交涉', '事项核对函'),
    ('complaint', '向平台或部门投诉', '投诉申请书'),
    ('statement', '陈述情况或留档', '情况说明'),
])
def test_use_controls_request_and_final_document_then_downloads_edits(
    purpose_server, browser, drafting_qwen, tmp_path, width, height, use, label, title,
):
    calls, _ = drafting_qwen
    context = browser.new_context(viewport={'width': width, 'height': height}, accept_downloads=True)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    try:
        page.goto(local.BASE_URL)
        tool = open_tool(page, '文书起草')
        choose_use(tool, label)
        tool.locator('#draft-facts').fill(FACTS)
        tool.locator('#draft-request').fill('' if use == 'statement' else REQUEST)
        if use != 'statement':
            fill_recipient(tool, '投诉平台' if use == 'complaint' else '维修店')
        if use == 'complaint':
            tool.get_by_label('被投诉对象', exact=False).fill('维修店')
        geometry(page, tool, f'purpose-{use}-form', width)
        with page.expect_response(lambda response: response.url.endswith('/api/tools/documents/generate')) as generated:
            tool.get_by_role('button', name='AI 智能起草', exact=True).click()
        assert generated.value.status == 200, generated.value.text()
        sent = generated.value.request.post_data_json
        assert sent['document_use'] == use
        assert calls[-1].document_use == use
        result = generated.value.json()
        assert result['title'] == title
        if use == 'complaint':
            assert sent['recipient'] == '投诉平台' and sent['counterparty'] == '维修店'
            assert '接收单位：投诉平台' in result['body'] and '被投诉对象：维修店' in result['body']
            assert result['body'].index(REQUEST) < result['body'].index(FACTS)
        elif use == 'negotiation':
            assert result['body'].index(FACTS) < result['body'].index(REQUEST)
        else:
            assert '【待填写：接收人】' not in result['body']
            assert '【待填写：具体请求】' not in result['body']
        editor = tool.locator('#doc-edit-body')
        expect(editor).to_have_value(result['body'])
        edited = result['body'] + '\n人工核对后保留的结尾。'
        editor.fill(edited)
        review = tool.get_by_role('region', name='使用提示', exact=True)
        review.locator('details > summary').first.click()
        for check in review.get_by_role('checkbox').all():
            check.check()
        with page.expect_download() as downloaded:
            tool.get_by_role('button', name='下载 TXT', exact=True).click()
        target = tmp_path / f'{use}-{width}.txt'
        downloaded.value.save_as(target)
        assert edited in target.read_text(encoding='utf-8-sig')
        assert not errors
        geometry(page, tool, f'purpose-{use}-result', width)
    finally:
        context.close()


def test_missing_goal_shows_specific_prompt_preserves_input_and_uses_no_model(purpose_server, browser, drafting_qwen):
    calls, _ = drafting_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        tool = open_tool(page, '文书起草')
        choose_use(tool, '向对方交涉')
        tool.locator('#draft-facts').fill(FACTS)
        with page.expect_response(lambda response: response.url.endswith('/api/tools/documents/generate')) as generated:
            tool.get_by_role('button', name='AI 智能起草', exact=True).click()
        assert generated.value.status == 422
        expect(tool.get_by_role('alert')).to_contain_text('希望')
        expect(tool.locator('#draft-facts')).to_have_value(FACTS)
        expect(tool.locator('#doc-edit-body')).to_have_count(0)
        assert not calls
    finally:
        context.close()


def test_free_template_does_not_require_use_or_send_ai_fields(purpose_server, browser, drafting_qwen):
    calls, _ = drafting_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        tool = open_tool(page, '文书起草')
        tool.locator('#draft-facts').fill(FACTS)
        tool.locator('.extra-elements-summary').click()
        with page.expect_response(lambda response: response.url.endswith('/api/tools/documents/preview')) as preview:
            tool.get_by_role('button', name='免费模板起草', exact=True).click()
        assert preview.value.status == 200
        sent = preview.value.request.post_data_json
        assert 'document_use' not in sent and 'counterparty' not in sent
        expect(tool.locator('#doc-edit-body')).to_have_value(re.compile(FACTS))
        assert not calls
    finally:
        context.close()
