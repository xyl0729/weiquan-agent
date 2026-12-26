"""Live Vue acceptance: actual HTTP/SSE and isolated synthetic data, no preview fixtures."""
from pathlib import Path
import asyncio
import re
import threading

import pytest
from playwright.sync_api import expect
from app.agent.errors import ProviderError
from app.providers.fake import FakeProvider
from tests.e2e.test_v2_live_flow import vue_entry, local_full_test_server, browser, playwright
from tests.e2e import test_local_full_test_flow as legacy

OUT = Path(__file__).resolve().parents[2] / '.tmp/v2-final-ui'


def capture(page, name):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'{name}.png'))


def send(page, message):
    field = page.locator('#live-message')
    expect(field).to_be_enabled()
    field.fill(message)
    page.locator('#live-composer button[type=submit]').click()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
@pytest.mark.parametrize('name,message,kind', [
    ('emergency', '我现在呼吸困难，需要急救', 'emergency_guidance'),
    ('guidance', '租房子甲醛味道太重了', 'unverified_guidance'),
    ('overtime', '公司拒付加班费8600元，拒付日期2026-03-15，我有考勤记录和工资条。', 'initial_plan'),
])
def test_special_states(local_full_test_server, browser, width, height, name, message, kind):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.goto(legacy.BASE_URL)
        send(page, message)
        response = page.locator(f'.live-response[data-turn-kind="{kind}"]')
        expect(response).to_be_visible(timeout=15000)
        expect(page.locator('#live-message')).to_be_enabled()
        response.locator('.live-response-header').scroll_into_view_if_needed()
        capture(page, f'{name}-{width}')
        if kind == 'emergency_guidance':
            expect(response.locator('a[href="tel:120"]')).to_be_in_viewport()
            expect(response.locator('.live-emergency-alert')).to_contain_text('立即就医')
            # Generation disclosure can also mention evidence protection.
            # Exercise the emergency follow-up section rather than the first
            # details element containing that word anywhere in its body.
            materials = response.locator('details.live-emergency-followup')
            expect(materials).to_have_count(1)
            expect(materials.locator(':scope > summary')).to_contain_text('安全之后再处理')
            expect(materials).not_to_have_attribute('open', '')
            materials.locator(':scope > summary').click()
            expect(materials).to_have_attribute('open', '')
            expect(materials).to_contain_text('保存')
        if kind == 'unverified_guidance':
            expect(response).to_contain_text('一般处理思路')
        assert not errors
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_home_plan_tools_and_fact_drawer(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    page.add_init_script('''
        window.copiedText = [];
        Object.defineProperty(navigator, 'clipboard', {
            value: {writeText: async text => { window.copiedText.push(text); }}
        });
    ''')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.goto(legacy.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        capture(page, f'home-{width}')
        send(page, legacy.FOLLOWUP_MESSAGE)
        plan = page.locator('.plan-document-box')
        expect(plan).to_be_visible(timeout=15000)
        expect(page.locator('#live-message')).to_be_enabled()
        plan.locator('.plan-verdict-header').scroll_into_view_if_needed()
        if width <= 640:
            title = page.locator('.case-header-bar .case-title')
            expect(title).to_be_in_viewport()
            title_width = title.bounding_box()['width']
            expect(page.locator('.case-header-bar .case-topic-tag')).to_be_visible()
            expect(page.locator('.case-header-bar .case-stage-badge')).to_be_visible()
        capture(page, f'plan-top-{width}')
        disclosure = page.locator('.generation-disclosure').first
        expect(disclosure.locator('summary')).to_contain_text('未调用真实大模型')
        disclosure.locator('summary').click()
        expect(disclosure.locator('p')).to_be_visible()
        expect(disclosure.locator('p')).to_contain_text('不代表真实大模型的回答效果')
        capture(page, f'model-disclosure-{width}')
        disclosure.locator('summary').click()
        box = plan.get_by_role('checkbox').first
        expect(box).to_have_attribute('aria-checked', 'false')
        box.press('Space')
        expect(box).to_have_attribute('aria-checked', 'true')
        box.press('Enter')
        expect(box).to_have_attribute('aria-checked', 'false')
        plan.locator('.letter-card-wrap').scroll_into_view_if_needed()
        capture(page, f'plan-middle-{width}')
        letter = plan.locator('.letter-card-wrap')
        copy = letter.get_by_role('button', name='复制正文', exact=True)
        copy.click()
        review = letter.get_by_role('region', name='使用提示', exact=True)
        expect(review.get_by_role('alert')).to_contain_text('再次点击复制')
        assert page.evaluate('window.copiedText') == []
        checks = review.get_by_role('checkbox')
        expect(checks.first).to_be_visible()
        for check in checks.all():
            check.check()
        copy.click()
        expect(letter.get_by_role('button', name='已复制', exact=True)).to_be_visible()
        assert page.evaluate('window.copiedText') == [letter.locator('.message-text').inner_text()]
        citation = plan.locator('details.citation-details').last
        citation.locator('summary').click()
        expect(citation).to_have_attribute('open', '')
        expect(citation.locator('blockquote')).to_be_visible()
        expect(citation.locator('a')).to_have_attribute('href', re.compile(r'^https://'))
        capture(page, f'plan-bottom-{width}')
        if width <= 900:
            page.get_by_role('button', name='查看案件资料').filter(visible=True).click()
            panel = page.get_by_role('dialog')
        else:
            panel = page.locator('.live-details-sidebar')
        expect(panel).to_contain_text('押金总额')
        expect(panel).to_contain_text('2000 元')
        expect(panel).to_contain_text('根据你的陈述整理')
        details = panel.locator('.case-summary-panel')
        first_row = details.locator('.dl-row').first
        # Measure all positions in one animation frame while the drawer is sliding in.
        label, value, content_box = first_row.evaluate('''row => {
            const bounds = element => {
                const {x, y, width} = element.getBoundingClientRect();
                return {x, y, width};
            };
            return [bounds(row.querySelector('dt')), bounds(row.querySelector('dd')),
                    bounds(row.closest('.summary-content'))];
        }''')
        assert abs(label['y'] - value['y']) <= 4, 'Fact labels and values must share a row'
        assert value['x'] >= label['x'] + label['width'] + 8
        assert label['x'] - content_box['x'] >= 16, 'Case details need reading gutters'
        expect(details.locator('.panel-divider').first).to_have_css('border-top-width', '1px')
        expect(details.locator('.dl-dd').first).to_have_css('font-size', re.compile(r'^(1[3-9]|2[0-4])px$'))
        expect(details.locator('.upload-material-btn')).to_be_enabled()
        if width <= 900:
            expect(panel.get_by_role('heading', level=2)).to_have_count(1)
        capture(page, f'facts-{width}')
        if width <= 900:
            hotline = panel.locator('a[href="tel:12348"]')
            hotline.scroll_into_view_if_needed()
            expect(hotline).to_be_in_viewport()
            capture(page, f'facts-bottom-{width}')
            page.keyboard.press('Escape')
            expect(page.get_by_role('dialog')).to_have_count(0)
        # History must retain fact projections after reloading actual server data.
        page.reload()
        expect(page.locator('#live-message')).to_be_enabled()
        if width <= 900:
            page.get_by_role('button', name='查看历史咨询记录').click()
            page.get_by_role('dialog').locator('.live-history-open').first.click()
            page.get_by_role('button', name='查看案件资料').filter(visible=True).click()
            panel = page.get_by_role('dialog')
        else:
            page.locator('.live-sidebar .live-history-open').first.click()
            panel = page.locator('.live-details-sidebar')
        expect(panel).to_contain_text('2000 元')
        assert not errors
        if width <= 640:
            assert title_width >= 130
    finally:
        context.close()


class HeldProvider(FakeProvider):
    def __init__(self, gate):
        super().__init__()
        self.gate = gate

    async def extract_facts(self, *args, **kwargs):
        await asyncio.to_thread(self.gate.wait, 15)
        return await super().extract_facts(*args, **kwargs)


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_progress_and_same_turn_regeneration(local_full_test_server, browser, width, height):
    pipeline = local_full_test_server.state.consultation_pipeline
    gate = threading.Event()
    pipeline.provider = HeldProvider(gate)
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        send(page, legacy.FOLLOWUP_MESSAGE)
        expect(page.get_by_label('咨询处理进度')).to_be_visible()
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        capture(page, f'progress-{width}')
        gate.set()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        # A new isolated case exercises actual backend degradation and retry endpoints.
        page.get_by_role('button', name='新咨询', exact=True).click()
        pipeline.provider = FakeProvider(composition_error=ProviderError('provider_timeout'))
        send(page, legacy.FOLLOWUP_MESSAGE)
        retry = page.get_by_role('button', name='重新生成本轮回复')
        expect(retry).to_be_visible(timeout=15000)
        capture(page, f'degraded-{width}')
        expect(page.locator('.live-turn')).to_have_count(1)
        pipeline.provider = FakeProvider()
        retry.click()
        expect(page.locator('.live-degraded')).to_have_count(0, timeout=15000)
        expect(page.locator('.live-turn')).to_have_count(1)
        expect(page.locator('.plan-document-box')).to_be_visible()
    finally:
        gate.set()
        context.close()


def test_runtime_character_limit_preserves_overlength_paste(local_full_test_server, browser):
    settings = local_full_test_server.state.settings.model_copy(update={'max_message_length': 100})
    local_full_test_server.state.settings = settings
    local_full_test_server.state.consultation_pipeline.settings = settings
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        long_draft = '𠮷' * 101
        field.fill(long_draft)
        expect(field).to_have_value(long_draft)
        expect(page.locator('.live-count')).to_have_text('101 / 100')
        expect(page.locator('#live-composer')).to_contain_text('本轮咨询最多 100 字')
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        valid = '房东不退押金' + '𠮷' * 94
        assert len(valid) == 100
        field.fill(valid)
        expect(page.locator('.live-count')).to_have_text('100 / 100')
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(page.locator('.live-turn')).to_contain_text(valid)
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_emergency_supersedes_old_case_summary(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        send(page, legacy.FOLLOWUP_MESSAGE)
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        send(page, '我现在呼吸困难，需要急救')
        expect(page.locator('.live-response[data-turn-kind="emergency_guidance"]')).to_be_visible(timeout=15000)
        expect(page.locator('.live-active-turn')).to_have_count(0, timeout=15000)
        page.locator('.live-turn').last.scroll_into_view_if_needed()
        if width <= 900:
            page.get_by_role('button', name='查看案件资料').filter(visible=True).click()
            panel = page.get_by_role('dialog')
        else:
            panel = page.locator('.live-details-sidebar')
        expect(panel).to_contain_text('紧急避险优先')
        expect(panel).not_to_contain_text('2000 元')
        expect(panel).not_to_contain_text('当前扣减理由和合同依据不足')
        expect(panel.get_by_role('button', name='查看历史方案')).to_be_visible()
        capture(page, f'emergency-current-facts-{width}')
        if width <= 900:
            page.keyboard.press('Escape')
        send(page, '我现在还是呼吸困难，需要急救')
        expect(page.locator('.live-response[data-turn-kind="followup_answer"]')).to_be_visible(timeout=15000)
        expect(page.locator('#live-message')).to_be_enabled()
        expect(page.locator('.case-stage-badge')).to_have_text('优先确保安全')
        expect(page.locator('.case-header-bar')).not_to_contain_text('租房押金扣减')
        page.locator('.live-turn').last.scroll_into_view_if_needed()
        if width <= 900:
            page.get_by_role('button', name='查看案件资料').filter(visible=True).click()
            panel = page.get_by_role('dialog')
        expect(panel).not_to_contain_text('当前扣减理由和合同依据不足')
        expect(panel).not_to_contain_text('租房押金扣减')
        expect(panel).not_to_contain_text('2000 元')
        expect(panel).not_to_contain_text('适用地区')
        expect(panel).to_contain_text('紧急避险优先')
        capture(page, f'emergency-followup-facts-{width}')
        page.reload()
        expect(page.locator('#live-message')).to_be_enabled()
        if width <= 900:
            page.get_by_role('button', name='查看历史咨询记录').click()
            page.get_by_role('dialog').locator('.live-history-open').first.click()
            page.get_by_role('button', name='查看案件资料').filter(visible=True).click()
            panel = page.get_by_role('dialog')
        else:
            page.locator('.live-sidebar .live-history-open').first.click()
            panel = page.locator('.live-details-sidebar')
        expect(panel).to_contain_text('紧急避险优先')
        expect(panel).not_to_contain_text('2000 元')
        expect(panel).not_to_contain_text('当前扣减理由和合同依据不足')
    finally:
        context.close()

@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_all_scenarios_preserve_draft_and_never_auto_send(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        if width <= 900:
            toggle = page.locator('.scenario-toggle-btn')
            toggle.click()
            expect(toggle).to_have_attribute('aria-expanded', 'true')
        starters = page.locator('.starter')
        expect(starters).to_have_count(9)
        for index in range(9):
            field.fill('')
            starters.nth(index).click()
            expect(field).not_to_have_value('')
            expect(field).to_be_focused()
            expect(page.locator('.live-turn')).to_have_count(0)
        draft = '这是我尚未发送的个人案情，不应被范例覆盖。'
        field.fill(draft)
        starters.first.click()
        expect(field).to_have_value(draft)
        expect(page.get_by_text('已有草稿，未覆盖。你可以直接修改咨询内容。')).to_be_visible()
        expect(page.locator('.live-turn')).to_have_count(0)
        capture(page, f'all-scenarios-{width}')
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_history_delete_requires_confirmation_and_persists(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        send(page, legacy.FOLLOWUP_MESSAGE)
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        if width <= 900:
            page.get_by_role('button', name='查看历史咨询记录').click()
            history = page.get_by_role('dialog')
        else:
            history = page.locator('.live-sidebar')
        history.get_by_role('button', name='更多操作', exact=True).first.click()
        remove = history.locator('.live-history-delete').first
        remove.click()
        dialog = page.get_by_role('dialog', name='删除这条咨询？')
        expect(dialog.get_by_role('button', name='取消', exact=True)).to_be_focused()
        capture(page, f'delete-confirm-{width}')
        dialog.press('Escape')
        expect(dialog).to_have_count(0)
        expect(remove).to_be_focused()
        expect(history.locator('.live-history-open')).to_have_count(1)
        remove.click()
        dialog.get_by_role('button', name='确认删除', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(history.locator('.live-history-open')).to_have_count(0)
        expect(page.locator('.live-turn')).to_have_count(0)
        page.reload()
        expect(page.locator('#live-message')).to_be_enabled()
        if width <= 900:
            page.get_by_role('button', name='查看历史咨询记录').click()
            history = page.get_by_role('dialog')
        expect(history.locator('.live-history-open')).to_have_count(0)
    finally:
        context.close()


def test_removing_unconfirmed_material_preserves_draft_and_unblocks_send(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(legacy.FOLLOWUP_MESSAGE)
        page.locator('#live-file-input').set_input_files(str(legacy.ATTACHMENT_PATH))
        expect(page.get_by_role('button', name='确认并使用这些文字')).to_be_visible(timeout=15000)
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        page.get_by_role('button', name='移除材料', exact=True).click()
        expect(page.locator('.live-attachment')).to_have_count(0)
        expect(field).to_have_value(legacy.FOLLOWUP_MESSAGE)
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled()
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        expect(page.locator('.live-bound-materials')).to_have_count(0)
    finally:
        context.close()

@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_home_preserves_baseline_centering_and_mobile_gutters(local_full_test_server, browser, width, height):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    try:
        page.goto(legacy.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        form = page.locator('#live-composer').bounding_box()
        main = page.locator('#live-main').bounding_box()
        assert form['x'] - main['x'] >= 12
        assert main['x'] + main['width'] - form['x'] - form['width'] >= 12
        if width > 900:
            assert 600 <= form['width'] <= 850
            assert abs(form['x'] + form['width'] / 2 - (main['x'] + main['width'] / 2)) <= 4
        capture(page, f'home-layout-{width}')
    finally:
        context.close()


def test_failed_runtime_has_visible_retry_without_local_privilege_fallback(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    pattern = '**/api/runtime-config*'
    try:
        page.route(pattern, lambda route: route.fulfill(status=503, content_type='application/json', body='{}'))
        page.goto(legacy.BASE_URL)
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        page.locator('#live-message').fill('连接失败期间保留的咨询草稿')
        expect(page.get_by_role('alert')).to_have_count(1)
        expect(page.get_by_role('alert')).to_be_visible()
        expect(page.get_by_text('本地测试环境', exact=True)).to_have_count(0)
        retry = page.get_by_role('button', name=re.compile('重新连接|重试连接|重试'))
        expect(retry).to_be_enabled()
        page.unroute(pattern)
        retry.click()
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled(timeout=15000)
        expect(page.locator('#live-message')).to_be_enabled(timeout=15000)
        expect(page.get_by_role('alert')).to_have_count(0)
        expect(page.locator('#live-message')).to_have_value('连接失败期间保留的咨询草稿')
        expect(page.locator('.live-turn')).to_have_count(0)
    finally:
        context.close()


def test_failed_followup_requires_history_check_and_keeps_draft(local_full_test_server, browser):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    pattern = '**/api/consult/stream'
    try:
        page.goto(legacy.BASE_URL)
        send(page, legacy.FOLLOWUP_MESSAGE)
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        page.route(pattern, lambda route: route.abort())
        draft = '我还有补充证据，请核对后再整理。'
        send(page, draft)
        recovery = page.locator('.live-recovery')
        expect(recovery).to_be_visible(timeout=15000)
        expect(page.locator('#live-message')).to_have_value(draft)
        expect(page.locator('#live-composer button[type=submit]')).to_be_disabled()
        expect(page.get_by_role('button', name='仍要继续编辑发送')).to_have_count(0)
        page.unroute(pattern)
        recovery.get_by_role('button', name='核对历史记录').click()
        expect(page.locator('.live-turn')).to_have_count(1)
        expect(page.locator('#live-message')).to_have_value(draft)
        expect(page.locator('#live-composer button[type=submit]')).to_be_enabled()
        expect(recovery).to_have_count(0)
    finally:
        context.close()


@pytest.mark.parametrize('invalid_batch', ['invalid_member', 'too_many'])
def test_entire_attachment_batch_is_validated_before_any_upload(local_full_test_server, browser, invalid_batch):
    context = browser.new_context(viewport={'width': 390, 'height': 844})
    page = context.new_page()
    uploads = []
    page.on('request', lambda request: uploads.append(request.url)
            if request.method == 'POST' and '/api/attachments' in request.url else None)
    pdf = legacy.ATTACHMENT_PATH.read_bytes()
    files = [{'name': f'test-{i}.pdf', 'mimeType': 'application/pdf', 'buffer': pdf}
             for i in range(4 if invalid_batch == 'too_many' else 1)]
    if invalid_batch == 'invalid_member':
        files.append({'name': 'not-allowed.txt', 'mimeType': 'text/plain', 'buffer': b'not a PDF'})
    try:
        page.goto(legacy.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        page.locator('#live-message').fill(legacy.FOLLOWUP_MESSAGE)
        page.locator('#live-file-input').set_input_files(files)
        expect(page.get_by_role('alert')).to_be_visible(timeout=15000)
        assert uploads == [], 'Invalid batches must not partially upload otherwise valid files'
        expect(page.locator('.live-attachment')).to_have_count(0)
        expect(page.locator('#live-message')).to_have_value(legacy.FOLLOWUP_MESSAGE)
        page.get_by_role('button', name='关闭错误提示').click()
        expect(page.get_by_role('alert')).to_have_count(0)
    finally:
        context.close()
