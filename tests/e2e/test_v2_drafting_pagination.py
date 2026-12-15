"""Independent browser acceptance; isolated fake server, never real API credit."""
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_legal_tools import open_tool, geometry, prepare_private_tool_accounts
from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.providers.catalog import ProviderCatalog, ProviderResolver
from app.providers.document_drafting import DocumentComposition
from app.providers.fake import FakeProvider


def open_drafting_tool(page):
    tool = open_tool(page, '文书起草')
    tool.get_by_role('radio', name='向对方交涉', exact=True).click()
    return tool


@pytest.fixture
def drafting_qwen(monkeypatch):
    calls = []
    state = {'fail': False}
    settings_type, build = local.Settings, local.make_pipeline

    class SyntheticQwen(FakeProvider):
        name = 'qwen'
        model = 'browser-draft-fixture'

        async def generate_document(self, packet, **kwargs):
            calls.append(packet)
            if state['fail']:
                raise ProviderOutputError()
            return DocumentComposition(facts=packet.facts, request=packet.request,
                                       usage=UsageInfo(input_tokens=13, output_tokens=7))

    def settings(**kwargs):
        return settings_type(**(kwargs | {'llm_provider': 'qwen',
            'qwen_api_key': 'browser-synthetic-key', 'deepseek_api_key': None}))

    def pipeline(*args, **kwargs):
        result, store = build(*args, **kwargs)
        result.settings = result.settings.model_copy(update={'llm_provider': 'qwen',
            'qwen_api_key': settings().qwen_api_key, 'deepseek_api_key': None})
        result.provider_resolver = ProviderResolver(ProviderCatalog.from_settings(result.settings),
            {'fake': result.provider, **{name: SyntheticQwen() for name in ('qwen', 'qwen_flash', 'qwen_glm', 'qwen_kimi')}})
        return result, store

    monkeypatch.setattr(local, 'Settings', settings)
    monkeypatch.setattr(local, 'make_pipeline', pipeline)
    monkeypatch.setattr(public, 'Settings', settings)
    monkeypatch.setattr(public, 'make_pipeline', pipeline)
    return calls, state


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_law_jump_first_last_and_page_size(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    context.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.__copiedLaw=text}}})")
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/tools/laws') as response:
            region = open_tool(page, '法规查询')
        total = response.value.json()['total']
        pages = (total + 9) // 10
        expect(region.locator('.law-item-card')).to_have_count(10)
        card = region.locator('.law-item-card').first
        card.get_by_role('button', name='复制法条', exact=True).click()
        expect(card.get_by_role('button', name='已复制', exact=True)).to_be_visible()
        copied = page.evaluate('window.__copiedLaw')
        assert card.locator('h3').inner_text() in copied
        assert card.get_by_role('link', name='权威出处').get_attribute('href') in copied
        footer = region.locator('.law-pagination-bar')
        expect(footer).to_contain_text(f'第 1 / {pages} 页')
        jump = region.locator('#bottom-jump-input')
        jump.fill('3')
        jump.dispatch_event('keydown', {'key': 'Enter', 'code': 'Enter', 'isComposing': True})
        expect(footer).to_contain_text(f'第 1 / {pages} 页')
        jump.press('Enter')
        expect(footer).to_contain_text(f'第 3 / {pages} 页')
        footer.get_by_title('跳转到末页', exact=True).click()
        expect(footer).to_contain_text(f'第 {pages} / {pages} 页')
        expect(region.locator('.law-item-card')).to_have_count(total - (pages - 1) * 10)
        footer.get_by_title('跳转到第一页', exact=True).click()
        expect(footer).to_contain_text(f'第 1 / {pages} 页')
        region.get_by_label('每页条数', exact=True).select_option('50')
        expect(region.locator('.law-item-card')).to_have_count(50)
        pages = (total + 49) // 50
        expect(footer).to_contain_text(f'第 1 / {pages} 页')
        footer.get_by_title('跳转到末页', exact=True).click()
        expect(region.locator('.law-item-card')).to_have_count(total - (pages - 1) * 50)
        expect(footer).to_contain_text(f'第 {pages} / {pages} 页')
        geometry(page, region, 'quick-pagination', width)
    finally:
        context.close()


def test_failed_page_size_change_keeps_committed_result_and_page(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/tools/laws') as response:
            region = open_tool(page, '法规查询')
        pages = (response.value.json()['total'] + 9) // 10
        expect(region.locator('.law-item-card')).to_have_count(10)
        region.locator('#bottom-jump-input').fill('3')
        region.locator('#bottom-jump-input').press('Enter')
        footer = region.locator('.law-pagination-bar')
        expect(footer).to_contain_text(f'第 3 / {pages} 页')
        first = region.locator('.law-item-card').first.inner_text()
        page.route('**/api/tools/laws?**', lambda route: route.fulfill(
            status=503, json={'detail': {'code': 'unavailable', 'message': 'fixture failure'}}))
        region.get_by_label('每页条数', exact=True).select_option('20')
        expect(region.get_by_role('alert')).to_be_visible()
        expect(footer).to_contain_text(f'第 3 / {pages} 页')
        expect(region.locator('.law-item-card').first).to_have_text(first, use_inner_text=True)
        expect(region.get_by_label('每页条数', exact=True)).to_have_value('10')
    finally:
        context.close()


def test_paging_does_not_apply_unsubmitted_search_draft(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '法规查询')
        expect(region.locator('.law-item-card')).to_have_count(10)
        region.get_by_label('条文关键词', exact=True).fill('完全不存在且未提交的查询')
        with page.expect_response(lambda r: '/api/tools/laws?' in r.url) as response:
            region.locator('.law-pagination-bar').get_by_role('button', name='下一页', exact=True).click()
        query = parse_qs(urlsplit(response.value.url).query)
        assert not query.get('q')
        pages = (response.value.json()['total'] + 9) // 10
        expect(region.locator('.law-pagination-bar')).to_contain_text(f'第 2 / {pages} 页')
        expect(region.locator('.law-item-card')).to_have_count(10)
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_ai_draft_uses_selected_qwen_and_downloads_edited_output(
    drafting_qwen, local_full_test_server, browser, tmp_path, width, height,
):
    calls, _ = drafting_qwen
    context = browser.new_context(viewport={'width': width, 'height': height}, accept_downloads=True)
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_drafting_tool(page)
        expect(region).to_contain_text('Qwen3.8-27B')
        region.get_by_role('radio', name='向平台或部门投诉', exact=True).click()
        region.locator('#draft-facts').fill('已付款299元，尚未收到商品。')
        region.locator('#draft-request').fill('请核对订单并退还已支付的299元。')
        geometry(page, region, 'ai-draft-form', width)
        with page.expect_response(lambda r: r.url.endswith('/api/tools/documents/generate')) as response:
            region.get_by_role('button', name='AI 智能起草', exact=True).click()
        assert response.value.status == 200, response.value.text()
        assert response.value.json()['provider_id'] == 'qwen'
        assert len(calls) == 1 and calls[0].document_use == 'complaint'
        body = region.locator('#doc-edit-body')
        expect(body).not_to_have_value(re.compile('原始填写事实'))
        expect(body).to_have_value(re.compile('299元'))
        body.fill('人工核对后的投诉正文。')
        review = region.get_by_role('region', name='使用提示', exact=True)
        review.locator('details > summary').first.click()
        for check in review.get_by_role('checkbox').all():
            check.check()
        with page.expect_download() as pending:
            region.get_by_role('button', name='下载 TXT', exact=True).click()
        target = tmp_path / 'draft.txt'
        pending.value.save_as(target)
        assert '人工核对后的投诉正文。' in target.read_text(encoding='utf-8-sig')
        geometry(page, region, 'ai-draft-preview', width)
        assert 'browser-synthetic-key' not in page.locator('body').inner_text()
    finally:
        context.close()


def test_failed_ai_draft_preserves_facts_and_free_template_still_works(
    drafting_qwen, local_full_test_server, browser,
):
    calls, state = drafting_qwen
    state['fail'] = True
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_drafting_tool(page)
        facts = '已付款299元，尚未收到商品。'
        region.locator('#draft-facts').fill(facts)
        region.locator('#draft-request').fill('请核对订单并协商退款。')
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        expect(region.get_by_role('alert')).to_be_visible()
        expect(region.locator('#draft-facts')).to_have_value(facts)
        region.get_by_text('更多设置：语气、补充信息、固定模板', exact=True).click()
        region.get_by_role('button', name='免费模板起草', exact=True).click()
        expect(region.locator('#doc-edit-body')).to_have_value(re.compile('299元'))
        assert len(calls) == 1
    finally:
        context.close()


def test_switching_to_byok_preserves_form_and_uses_only_custom_snapshot(
    drafting_qwen, local_full_test_server, browser, monkeypatch,
):
    from tests.e2e.test_v2_custom_models import KEY, MODEL

    class CustomDraft(FakeProvider):
        name = 'custom'
        model = MODEL

        async def generate_document(self, packet, **kwargs):
            return DocumentComposition(facts=packet.facts, request=packet.request,
                                       usage=UsageInfo(input_tokens=5, output_tokens=5))

    monkeypatch.setattr('app.api.providers.build_custom_provider', lambda *a, **kw: CustomDraft())
    calls, _ = drafting_qwen
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    sent = []
    page.on('request', lambda r: sent.append(r.post_data_json)
            if r.method == 'POST' and r.url.endswith('/api/tools/documents/generate') else None)
    try:
        page.goto(local.BASE_URL)
        region = open_drafting_tool(page)
        expect(region).to_contain_text('Qwen3.8-27B')
        facts = '已经付款，商品尚未收到。'
        region.locator('#draft-facts').fill(facts)
        region.locator('#draft-request').fill('请核对订单并协商退款。')
        page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True).click()
        dialog = page.get_by_role('dialog', name='模型与咨询引擎设置', exact=True)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        dialog.locator('#custom-api-key').fill(KEY)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(region.locator('#draft-facts')).to_have_value(facts)
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        expect(region.locator('#doc-edit-body')).to_have_value(re.compile(facts))
        expect(region.locator('#doc-edit-body')).not_to_have_value(re.compile('原始填写事实'))
        assert len(sent) == 1 and not calls
        assert sent[0]['custom_provider']['api_key'] == KEY
        assert sent[0]['custom_provider']['model'] == MODEL
        assert 'provider_id' not in sent[0]
        assert KEY not in page.locator('body').inner_text()
        assert KEY not in page.evaluate('JSON.stringify([localStorage,sessionStorage])')
    finally:
        context.close()


def test_account_ai_success_updates_visible_quota_without_reloading(
    drafting_qwen, public_beta_server, browser, monkeypatch,
):
    application, _ = public_beta_server
    import httpx
    from app.providers.deepseek import DeepSeekProvider
    from app.deps import get_consultation_pipeline
    from starlette.requests import Request
    pipeline = get_consultation_pipeline(Request({'type':'http', 'app':application, 'headers':[]}))
    provider = pipeline.platform_provider('qwen')
    original = provider.generate_document
    async def metered(packet, **kwargs):
        def respond(request):
            return httpx.Response(200, json={'choices':[{'message':{'content':'{}'}}],
                'usage':{'prompt_tokens':13,'completion_tokens':7,'total_tokens':20}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            wire = DeepSeekProvider(api_key='synthetic', client=client, max_retries=0)
            await wire._request({'messages':[], 'max_tokens':128})
        return await original(packet, **kwargs)
    monkeypatch.setattr(provider, 'generate_document', metered)
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    try:
        prepare_private_tool_accounts(context, application, 'ai-draft-quota')
        page.goto(public.BASE_URL)
        expect(page.locator('.live-quota')).to_contain_text('今日剩余 10,000,000 / 10,000,000 token')
        region = open_drafting_tool(page)
        region.locator('#draft-facts').fill('已经付款，商品尚未收到。')
        region.locator('#draft-request').fill('请核对订单并协商退款。')
        with page.expect_response(lambda r: r.url.endswith('/api/tools/documents/generate')) as response:
            region.get_by_role('button', name='AI 智能起草', exact=True).click()
        assert response.value.status == 200, response.value.text()
        assert response.value.json()['quota']['remaining_tokens'] == 9999980
        expect(region.locator('#doc-edit-body')).to_be_visible()
        expect(page.locator('.live-quota')).to_contain_text('今日剩余 9,999,980 / 10,000,000 token')
        expect(page.locator('.live-quota')).to_contain_text('已用 20')
    finally:
        context.close()


def test_account_token_quota_refreshes_at_daily_reset_without_reloading(public_beta_server, browser):
    application, _ = public_beta_server
    context = browser.new_context(viewport={'width':1440, 'height':900})
    page = context.new_page()
    try:
        prepare_private_tool_accounts(context, application, 'daily-token-reset')
        page.clock.install(time=__import__('datetime').datetime(2026, 11, 13, 15, 59, 58,
            tzinfo=__import__('datetime').timezone.utc))
        reads = []
        def account(route):
            response = route.fetch()
            data = response.json()
            reset = '2026-11-13T16:00:00Z' if not reads else '2026-11-14T16:00:00Z'
            remaining = 0 if not reads else 10000000
            data['quota'].update(used_tokens=10000000-remaining, remaining_tokens=remaining,
                reserved_tokens=0, day_resets_at=reset)
            reads.append(reset)
            route.fulfill(response=response, json=data)
        page.route('**/api/auth/me', account)
        page.goto(public.BASE_URL)
        expect(page.locator('.live-quota')).to_contain_text('今日剩余 0 / 10,000,000 token')
        page.locator('#live-message').fill('请帮我核对记录。')
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        page.clock.run_for(3000)
        expect(page.locator('.live-quota')).to_contain_text('今日剩余 10,000,000 / 10,000,000 token')
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled()
        assert len(reads) == 2
    finally:
        context.close()


@pytest.mark.parametrize('profile_change', ['model', 'credential'])
def test_byok_profile_change_cancels_pending_draft_without_losing_facts(
    drafting_qwen, local_full_test_server, browser, profile_change,
):
    from tests.e2e.test_v2_custom_models import KEY
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    pending = []
    page.route('**/api/tools/documents/generate', lambda route: pending.append(route))
    try:
        page.goto(local.BASE_URL)
        region = open_drafting_tool(page)
        expect(region).to_contain_text('Qwen3.8-27B')
        page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True).click()
        dialog = page.get_by_role('dialog', name='模型与咨询引擎设置', exact=True)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        dialog.locator('#custom-api-key').fill(KEY + 'Ab' if profile_change == 'credential' else KEY)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        facts = '已经付款，商品尚未收到。'
        region.locator('#draft-facts').fill(facts)
        region.locator('#draft-request').fill('请核对订单并协商退款。')
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        expect(region.get_by_role('button', name='AI起草中…', exact=True)).to_be_visible()
        page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True).click()
        if profile_change == 'model':
            dialog.locator('#custom-model').fill('synthetic-profile-b')
        else:
            # Distinct same-length synthetic credentials must count as a change.
            # These suffixes collide under DJB2: a short hash cannot replace
            # equality of the actual credential/configuration fields.
            dialog.locator('#custom-api-key').fill(KEY + 'BA')
        dialog.locator('#custom-data-consent').check()
        with page.expect_event('requestfailed', timeout=5000,
                               predicate=lambda r: r.url.endswith('/api/tools/documents/generate')):
            dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(region.get_by_role('button', name='AI 智能起草', exact=True)).to_be_enabled()
        expect(region.locator('#draft-facts')).to_have_value(facts)
        expect(region.locator('#doc-edit-body')).to_have_count(0)
        assert len(pending) == 1
    finally:
        context.close()


def test_offline_ai_is_explicitly_unavailable_and_template_stays_free(local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    ai_calls = []
    page.on('request', lambda r: ai_calls.append(r.url)
            if r.method == 'POST' and r.url.endswith('/api/tools/documents/generate') else None)
    try:
        page.goto(local.BASE_URL)
        region = open_drafting_tool(page)
        expect(region).to_contain_text('离线演示')
        facts = '已经付款，商品尚未收到。'
        region.locator('#draft-facts').fill(facts)
        region.locator('#draft-request').fill('请核对订单并协商退款。')
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        expect(region.get_by_role('alert')).to_contain_text('离线演示')
        expect(region.locator('#draft-facts')).to_have_value(facts)
        region.get_by_text('更多设置：语气、补充信息、固定模板', exact=True).click()
        region.get_by_role('button', name='免费模板起草', exact=True).click()
        expect(region.locator('#doc-edit-body')).to_have_value(re.compile(facts))
        assert not ai_calls
    finally:
        context.close()


def test_ai_requests_missing_goal_before_call_but_statement_can_omit_it(drafting_qwen, local_full_test_server, browser):
    calls, _ = drafting_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        region = open_drafting_tool(page)
        facts = '支付2000元年卡费用，使用不到两个月健身房停业。'
        region.locator('#draft-facts').fill(facts)
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        expect(region.get_by_role('alert')).to_contain_text('希望')
        assert len(calls) == 0
        expect(region.locator('#draft-facts')).to_have_value(facts)
        region.get_by_role('radio', name='陈述情况或留档', exact=True).click()
        region.get_by_role('button', name='AI 智能起草', exact=True).click()
        body = region.locator('#doc-edit-body')
        expect(body).to_have_value(re.compile('2000元'))
        expect(body).not_to_have_value(re.compile('原始填写事实|待填写：金额|待填写：具体请求'))
        assert len(calls) == 1 and calls[0].document_use == 'statement'
    finally:
        context.close()
