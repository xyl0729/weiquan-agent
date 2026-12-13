"""Free-form drafting keeps an explicit request supplied in the facts."""
from playwright.sync_api import expect

from app.providers.document_drafting import DocumentComposition
from tests.e2e.test_v2_drafting_pagination import drafting_qwen
from tests.e2e.test_v2_legal_tools import open_tool
from tests.e2e.test_v2_production_ui import (
    local, vue_entry, browser, playwright, local_full_test_server,
)


def test_ai_draft_uses_request_from_narrative(drafting_qwen, local_full_test_server, browser, monkeypatch):
    context = browser.new_context()
    page = context.new_page()
    facts = '我付了3200元买柜子，商家一直不发货，我要求退款。'
    narrative_request = '我要求退款。'
    packets = []
    provider = local_full_test_server.state.consultation_pipeline.platform_provider('qwen')

    async def compose(packet, **kwargs):
        packets.append(packet)
        return DocumentComposition(facts='我付了3200元买柜子，商家一直不发货。', request=narrative_request)

    monkeypatch.setattr(provider, 'generate_document', compose)
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '文书起草')
        region.get_by_role('radio', name='向对方交涉', exact=False).click()
        region.locator('#draft-facts').fill(facts)
        with page.expect_response(lambda response: response.url.endswith('/api/tools/documents/generate')) as generated:
            region.get_by_role('button', name='AI 智能起草', exact=True).click()
        response = generated.value
        assert response.ok, response.text()
        submitted = response.request.post_data_json
        assert submitted['document_use'] == 'negotiation'
        assert submitted['facts'] == facts and not submitted.get('request')
        assert len(packets) == 1 and packets[0].facts == facts and not packets[0].request
        body = response.json()['body']
        assert narrative_request in body
        expect(region.locator('#doc-edit-body')).to_have_value(body)
    finally:
        context.close()
