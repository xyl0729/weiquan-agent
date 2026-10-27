"""Free-form drafting reaches the AI request without a second request field."""
import re
from playwright.sync_api import expect

from tests.e2e.test_v2_drafting_pagination import drafting_qwen
from tests.e2e.test_v2_legal_tools import open_tool
from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server,
)


def test_ai_draft_uses_request_from_narrative(drafting_qwen, local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    submissions = []
    facts = '我付了3200元买柜子，商家一直不发货，我要求退款。'

    def answer(route):
        submissions.append(route.request.post_data_json)
        route.fulfill(json={
            'kind': 'refund_request', 'title': '退款申请',
            'body': '退款申请\n\n事实经过：\n' + facts + '\n\n具体请求：\n请退还货款。',
            'missing_fields': ['接收人', '提交人', '落款日期'],
            'notice': '请对照原文核对。', 'generation_mode': 'ai',
            'provider_id': 'qwen', 'model': 'browser-draft-fixture',
            'usage': {'input_tokens': 13, 'output_tokens': 7, 'total_tokens': 20, 'estimated_cost_usd': None},
            'quota': None,
        })

    page.route('**/api/tools/documents/generate', answer)
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '文书起草')
        region.locator('#draft-facts').fill(facts)
        region.locator('#draft-request').fill('')
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        expect(region.locator('#doc-edit-body')).to_have_value(re.compile('请退还货款。'))
        assert len(submissions) == 1
        assert submissions[0]['facts'] == facts
        assert not submissions[0].get('request')
    finally:
        context.close()
