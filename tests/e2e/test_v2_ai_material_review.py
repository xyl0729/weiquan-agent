"""Root-owned AI material acceptance through isolated HTTP, no paid model calls."""
import re
import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_legal_tools import open_tool, geometry
from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.providers.catalog import ProviderCatalog, ProviderResolver
from app.providers.fake import FakeProvider
from app.providers.material_analysis import MaterialAnalysisComposition
from tests.test_ai_material_analysis import TEXT, prose
from tests.e2e.test_v2_case_workbench import start_case
from tests.e2e.test_v2_case_table_export import seed


@pytest.fixture
def analysis_qwen(monkeypatch):
    calls, state = [], {'fail': False}
    settings_type, build = local.Settings, local.make_pipeline

    class SyntheticQwen(FakeProvider):
        name = 'qwen'
        model = 'browser-analysis-fixture'

        async def analyze_materials(self, packet, **kwargs):
            calls.append(packet)
            if state['fail']:
                raise ProviderOutputError()
            return MaterialAnalysisComposition(**prose(packet),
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

    for module in (local, public):
        monkeypatch.setattr(module, 'Settings', settings)
        monkeypatch.setattr(module, 'make_pipeline', pipeline)
    return calls, state


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_ai_material_contract_download_and_geometry(analysis_qwen, local_full_test_server, browser, width, height):
    calls, _ = analysis_qwen
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    requests, errors = [], []
    page.on('request', lambda r: requests.append(r.url) if r.method == 'POST' else None)
    page.on('pageerror', lambda e: errors.append(str(e)))
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '材料审阅')
        expect(region.get_by_role('radio', name='AI深度审阅')).to_have_attribute('aria-checked', 'true')
        region.get_by_label('材料全文内容', exact=True).fill(TEXT)
        region.locator('#material-focus-input').fill('核对扣款依据与交接材料')
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        report = region.get_by_role('region', name='AI材料审阅分析报告', exact=True)
        expect(report).to_be_visible(timeout=15000)
        expect(report).to_contain_text('押金约定与交接沟通记录')
        expect(report).to_contain_text('拟证明押金约定、交接情况及扣款理由')
        expect(report).to_contain_text('必须扣500元，否则押金不退')
        expect(report).to_contain_text('扣款理由和依据尚待说明')
        with page.expect_download() as downloaded:
            report.get_by_role('button', name='下载审阅报告 (TXT)', exact=True).click()
        text = downloaded.value.path().read_text(encoding='utf-8-sig')
        assert '押金约定与交接沟通记录' in text and '扣款理由和依据尚待说明' in text
        assert '必须扣500元' in text and '核对付款凭证' in text
        geometry(page, region, 'ai-material', width)
        region.get_by_role('button', name='合同风险审查', exact=True).click()
        contract = region.get_by_role('region', name='AI合同风险审查结果', exact=True)
        expect(contract).to_be_visible(timeout=15000)
        expect(contract).to_contain_text('扣款理由和依据尚待说明')
        expect(contract).to_contain_text('必须扣500元')
        geometry(page, region, 'ai-contract', width)
        assert [p.task for p in calls] == ['materials', 'contracts']
        assert all(p.focus == '核对扣款依据与交接材料' for p in calls)
        assert not any(url.endswith(('/materials/review', '/contracts/review')) for url in requests)
        assert not errors
    finally:
        context.close()


def test_ai_error_keeps_input_without_rule_fallback(analysis_qwen, local_full_test_server, browser):
    _, state = analysis_qwen
    context = browser.new_context()
    page = context.new_page()
    requests = []
    page.on('request', lambda r: requests.append(r.url) if r.method == 'POST' else None)
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '材料审阅')
        field = region.get_by_label('材料全文内容', exact=True)
        field.fill(TEXT)
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        expect(region.get_by_role('region', name='AI材料审阅分析报告')).to_be_visible(timeout=15000)
        state['fail'] = True
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        expect(region.get_by_role('alert')).to_contain_text('未通过材料与引用校验', timeout=15000)
        expect(field).to_have_value(TEXT)
        expect(region.get_by_role('region', name='AI材料审阅分析报告')).to_have_count(0)
        assert not any(url.endswith('/materials/review') for url in requests)
        region.get_by_role('radio', name='快速规则提取').click()
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        expect(region).to_contain_text('材料审阅结果', timeout=15000)
        assert any(url.endswith('/materials/review') for url in requests)
    finally:
        context.close()


def test_focus_edit_cancels_inflight_and_hides_stale_report(analysis_qwen, local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    pending = []
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '材料审阅')
        region.get_by_label('材料全文内容', exact=True).fill(TEXT)
        page.route('**/api/tools/materials/analyze', lambda route: pending.append(route))
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        page.wait_for_timeout(100)
        assert len(pending) == 1
        # Busy fields are intentionally disabled; simulate an external reactive input update.
        region.locator('#material-focus-input').evaluate("el=>{el.value='新的审阅侧重点';el.dispatchEvent(new Event('input',{bubbles:true}))}")
        pending[0].fulfill(status=503, json={'detail': {'code': 'provider_output_error', 'message': 'stale'}})
        page.wait_for_timeout(150)
        expect(region.get_by_role('region', name='AI材料审阅分析报告')).to_have_count(0)
        expect(region.get_by_role('button', name='开始材料审阅', exact=True)).to_be_enabled()
        expect(region.get_by_label('材料全文内容', exact=True)).to_have_value(TEXT)
        expect(region.get_by_role('alert')).to_have_count(0)
    finally:
        context.close()


def test_contract_retry_failure_clears_old_report(analysis_qwen, local_full_test_server, browser):
    _, state = analysis_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '材料审阅')
        region.get_by_label('材料全文内容', exact=True).fill(TEXT)
        region.get_by_role('button', name='合同风险审查', exact=True).click()
        report = region.get_by_role('region', name='AI合同风险审查结果')
        expect(report).to_be_visible(timeout=15000)
        state['fail'] = True
        region.get_by_role('button', name='合同风险审查', exact=True).click()
        expect(region.get_by_role('alert')).to_contain_text('未通过材料与引用校验', timeout=15000)
        expect(report).to_have_count(0)
        expect(region.get_by_role('button', name='下载审查意见 (TXT)', exact=True)).to_have_count(0)
        expect(region.get_by_label('材料全文内容', exact=True)).to_have_value(TEXT)
    finally:
        context.close()


def test_ai_outline_explicit_import_preserves_workbench(analysis_qwen, local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        start_case(page)
        url, before = seed(context)
        region = open_tool(page, '材料审阅')
        region.get_by_label('材料全文内容', exact=True).fill(TEXT)
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        report = region.get_by_role('region', name='AI材料审阅分析报告')
        expect(report).to_be_visible(timeout=15000)
        report.get_by_role('button', name='加入当前案件', exact=True).click()
        dialog = page.get_by_role('dialog', name=re.compile('加入当前案件'))
        expect(dialog.get_by_label('证据名称', exact=True)).to_have_value('押金约定与交接沟通记录')
        expect(dialog.get_by_label('拟证明目的', exact=True)).to_have_value(re.compile('拟证明押金约定'))
        for box in dialog.get_by_role('checkbox').all():
            expect(box).not_to_be_checked()
        assert context.request.get(url).json() == before
        dialog.get_by_label('勾选导入此证据', exact=True).check()
        with page.expect_response(lambda r: r.request.method == 'PUT' and r.url.endswith('/workbench')) as saved:
            dialog.get_by_role('button', name='确认导入所选项', exact=True).click()
        assert saved.value.status == 200
        expect(dialog).not_to_be_visible()
        after = context.request.get(url).json()
        assert after['evidence'][:-1] == before['evidence']
        assert after['evidence'][-1]['name'] == '押金约定与交接沟通记录'
        assert after['evidence'][-1]['purpose'].startswith('拟证明押金约定')
        for key in ('timeline', 'claims', 'reminders', 'versions'):
            assert after[key] == before[key]
        expect(report.get_by_role('button', name=re.compile('(加入|已导入)当前案件'))).to_be_disabled()
    finally:
        context.close()


@pytest.mark.parametrize('profile_change', ['model', 'credential'])
def test_byok_profile_change_cancels_analysis_keeps_material(analysis_qwen, local_full_test_server, browser, profile_change):
    from tests.e2e.test_v2_custom_models import KEY
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    pending = []
    page.route('**/api/tools/materials/analyze', lambda route: pending.append(route))
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '材料审阅')
        page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True).click()
        dialog = page.get_by_role('dialog', name='模型与咨询引擎设置', exact=True)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        dialog.locator('#custom-api-key').fill(KEY + 'Ab')
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        region.get_by_label('材料全文内容', exact=True).fill(TEXT)
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        page.wait_for_timeout(100)
        assert len(pending) == 1
        page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True).click()
        if profile_change == 'model':
            dialog.locator('#custom-model').fill('synthetic-analysis-b')
        else:
            # Same-length keys that collide under a short hash still invalidate.
            dialog.locator('#custom-api-key').fill(KEY + 'BA')
        dialog.locator('#custom-data-consent').check()
        with page.expect_event('requestfailed', timeout=5000,
            predicate=lambda r: r.url.endswith('/api/tools/materials/analyze')):
            dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(region.get_by_label('材料全文内容', exact=True)).to_have_value(TEXT)
        expect(region.get_by_role('button', name='开始材料审阅', exact=True)).to_be_enabled()
        expect(region.get_by_role('region', name='AI材料审阅分析报告')).to_have_count(0)
        expect(region.get_by_role('alert')).to_have_count(0)
    finally:
        context.close()


@pytest.mark.parametrize('copy_fail', [False, True])
def test_ai_suggestion_copy_reports_actual_clipboard_outcome(analysis_qwen, local_full_test_server, browser, copy_fail):
    context = browser.new_context()
    context.add_init_script("""window.__copyCount=0;
        Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{
            window.__copyCount++; if(window.__copyFail) throw Error('synthetic permission denial');
            window.__copiedSuggestion=text;
        }}}); document.execCommand=()=>false;""")
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        region = open_tool(page, '材料审阅')
        region.get_by_label('材料全文内容', exact=True).fill(TEXT)
        region.get_by_role('button', name='开始材料审阅', exact=True).click()
        report = region.get_by_role('region', name='AI材料审阅分析报告')
        expect(report).to_be_visible(timeout=15000)
        page.evaluate('(value)=>window.__copyFail=value', copy_fail)
        button = report.locator('.copy-btn').first
        button.click()
        if copy_fail:
            # Do not retry through the old two-second false-success timer.
            page.wait_for_timeout(50)
            assert button.inner_text().strip() == '复制失败'
            assert report.get_by_role('button', name='已复制建议到剪贴板', exact=True).count() == 0
        else:
            expect(report.get_by_role('button', name='已复制建议到剪贴板', exact=True)).to_be_visible()
            copied = page.evaluate('window.__copiedSuggestion')
            assert copied.startswith('请对方书面列明扣款事项及凭据，并保存交接和沟通原件。\n\n本内容由 AI 辅助生成')
            assert re.search(r'内容标识 ID：AIGC-[a-f0-9]{16}$', copied)
        assert page.evaluate('window.__copyCount') == 1
    finally:
        context.close()
