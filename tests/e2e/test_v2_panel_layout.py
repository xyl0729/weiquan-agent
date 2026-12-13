"""Check crowded history and user-controlled panel widths on the real Vue build."""
import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_case_management import history_panel
from tests.e2e.test_v2_production_ui import (
    OUT, local, vue_entry, browser, playwright, local_full_test_server,
)


def sample_history():
    titles = [
        '房东扣除押金两千元，已经退房但一直没有提供维修票据，请帮我核对下一步怎么处理',
        '健身房突然关门，预付的课程还有二十节没有使用，联系负责人退款没有得到明确回复',
        '收到商品后发现明显损坏，商家拒绝退货并且要求我承担来回运费，聊天记录已经保存',
        '劳动报酬和加班工资至今没有结清，劳动合同以及考勤和银行转账记录都还保留着',
        ('房东未按约定退回押金，请核对完整材料与时间线。' * 4)[:80],
    ]
    return [dict(
        session_id=f'00000000-0000-4000-8000-{i+1:012d}', title=titles[i % len(titles)],
        scenario_id='deposit_deduction',
        status=['ready', 'need_more_facts', 'escalate'][i % 3],
        pinned=i == 0, archived=False, metadata_revision=0,
        created_at='2026-10-23T00:00:00Z', updated_at='2026-10-23T00:00:00Z',
        expires_at='2026-11-23T00:00:00Z',
    ) for i in range(12)]


def assert_readable_history(panel):
    metrics = panel.locator('.live-history-item').evaluate_all('''items => items.map(item => {
      const title = item.querySelector('.history-item-title');
      const status = item.querySelector('.status-name');
      const date = item.querySelector('.history-item-meta small');
      const meta = item.querySelector('.history-item-meta');
      const measure = el => el && ({width:el.getBoundingClientRect().width,
        height:el.getBoundingClientRect().height,line:parseFloat(getComputedStyle(el).lineHeight),
        lineClamp:getComputedStyle(el).webkitLineClamp,overflow:getComputedStyle(el).overflow,
        text:el.textContent,fullTitle:el.title,
        scrollWidth:el.scrollWidth,clientWidth:el.clientWidth});
      return {title:measure(title),status:measure(status),date:measure(date),meta:measure(meta)};
    })''')
    assert len(metrics) == 12
    expected_status = {'ready': '方案已生成', 'need_more_facts': '需补充事实', 'escalate': '建议找专业人士'}
    assert sorted((row['title']['fullTitle'], row['status']['text']) for row in metrics) == sorted(
        (item['title'], expected_status[item['status']]) for item in sample_history()
    )
    width = panel.bounding_box()['width']
    for row in metrics:
        title = row['title']
        assert title['width'] >= min(150, width - 80), row
        assert title['scrollWidth'] <= title['clientWidth'] + 1, row
        assert title['lineClamp'] == '2' and title['overflow'] == 'hidden', row
        assert 0 < title['height'] <= 2 * title['line'] + 2, row
        assert title['fullTitle'] == title['text'], row
        assert row['meta']['scrollWidth'] <= row['meta']['clientWidth'] + 1, row
        assert row['date']['text'] == '10月23日', row
        for name in ['status', 'date']:
            value = row[name]
            assert 0 < value['height'] <= value['line'] + 2, row
            assert value['scrollWidth'] <= value['clientWidth'] + 1, row


@pytest.mark.parametrize('width,height', [(1440,900),(1024,768),(390,844),(324,700)])
def test_many_long_history_titles_do_not_crush_status_or_date(
    local_full_test_server, browser, width, height,
):
    context = browser.new_context(viewport={'width':width,'height':height}, timezone_id='UTC')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route('**/api/sessions?*', lambda route: route.fulfill(json={'sessions':sample_history()}))
    try:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
        panel = history_panel(page)
        expect(panel.locator('.live-history-item')).to_have_count(12)
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / f'panel-history-{width}.png'), animations='disabled')
        assert_readable_history(panel)
        if width > 900:
            left = page.get_by_role('separator', name='调整咨询记录宽度', exact=True)
            left.focus();left.press('Home')
            assert_readable_history(panel)
            panel.get_by_role('button', name='更多操作', exact=True).first.click()
            toolbar = panel.get_by_role('toolbar').first
            expect(toolbar).to_be_visible()
            assert toolbar.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
            assert toolbar.locator('button').evaluate_all('els => els.every(el => el.scrollWidth <= el.clientWidth + 1)')
            page.screenshot(path=str(OUT / f'panel-history-minimum-{width}.png'), animations='disabled')
        assert not errors
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        context.close()


def drag(page, handle, dx):
    box = handle.bounding_box()
    page.mouse.move(box['x']+box['width']/2, box['y']+min(100,box['height']/2))
    page.mouse.down()
    page.mouse.move(box['x']+box['width']/2+dx, box['y']+min(100,box['height']/2),steps=10)
    page.mouse.up()


def test_both_panels_drag_keyboard_reset_persist_and_refit(local_full_test_server, browser):
    context = browser.new_context(viewport={'width':1440,'height':900})
    page = context.new_page()
    errors = []
    calls = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: calls.append(r.url) if r.method == 'POST' and r.url.endswith('/api/consult/stream') else None)
    try:
        page.goto(local.BASE_URL)
        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.live-turn')).to_have_count(1, timeout=15000)
        expect(field).to_be_enabled()
        field.fill('PANEL RESIZE MUST PRESERVE THIS DRAFT')
        left = page.get_by_role('separator', name='调整咨询记录宽度', exact=True)
        right = page.get_by_role('separator', name='调整案件资料宽度', exact=True)
        expect(left).to_be_visible()
        expect(right).to_be_visible()
        sidebar = page.locator('.live-sidebar')
        details = page.locator('.live-details-sidebar')
        before = sidebar.bounding_box()['width']
        drag(page,left,60)
        assert sidebar.bounding_box()['width'] > before+40
        before = details.bounding_box()['width']
        drag(page,right,-60)
        assert details.bounding_box()['width'] > before+40
        main = page.locator('#live-main')
        main_widths = {'after drag': main.bounding_box()['width']}
        expect(field).to_have_value('PANEL RESIZE MUST PRESERVE THIS DRAFT')
        # Keyboard must work without a pointer and report its value accessibly.
        left.focus(); left.press('Home')
        assert abs(sidebar.bounding_box()['width']-220) < 2
        left.press('ArrowRight')
        assert abs(sidebar.bounding_box()['width']-230) < 2
        assert abs(float(left.get_attribute('aria-valuenow'))-230) < 2
        right.focus(); right.press('Home')
        assert abs(details.bounding_box()['width']-260) < 2
        drag(page,right,-50)
        saved_left = sidebar.bounding_box()['width']
        saved_right = details.bounding_box()['width']
        page.reload()
        expect(page.locator('.live-history-open')).to_have_count(1)
        assert abs(sidebar.bounding_box()['width']-saved_left) < 2
        page.locator('.live-history-open').click()
        expect(right).to_be_visible()
        assert abs(details.bounding_box()['width']-saved_right) < 2
        left.focus(); left.press('End')
        right.focus(); right.press('End')
        wide_left = sidebar.bounding_box()['width']
        wide_right = details.bounding_box()['width']
        for w in [1200,1024,390,1440]:
            page.set_viewport_size({'width':w,'height':900})
            page.wait_for_timeout(80)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            if w >= 1200:
                main_widths[f'after refit at {w}px'] = main.bounding_box()['width']
            if w <= 900:
                expect(left).to_be_hidden();expect(right).to_be_hidden()
        # Responsive clamping must not permanently replace a user's wider preference.
        assert abs(sidebar.bounding_box()['width']-wide_left) < 2
        assert abs(details.bounding_box()['width']-wide_right) < 2
        left.dblclick(); right.dblclick()
        assert abs(sidebar.bounding_box()['width']-264) < 2
        assert abs(details.bounding_box()['width']-340) < 2
        assert len(calls) == 1 and not errors
        page.screenshot(path=str(OUT / 'panel-resize-desktop.png'), animations='disabled')
        assert all(width >= 479 for width in main_widths.values()), main_widths
    finally:
        context.close()
