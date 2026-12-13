"""Independent acceptance of simplified workspace controls and real screenshots."""
import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import local, vue_entry, browser, playwright, local_full_test_server


@pytest.mark.parametrize('width,height', [(1440,900), (390,844), (324,700)])
def test_workspace_has_one_model_picker_and_preserves_work_when_details_toggle(
    local_full_test_server, browser, width, height,
):
    from pathlib import Path
    output=Path('.tmp/v2-farui-workspace-verified');output.mkdir(parents=True,exist_ok=True)
    context=browser.new_context(viewport={'width':width,'height':height})
    page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        page.goto(local.BASE_URL)
        field=page.locator('#live-message');expect(field).to_be_enabled()
        picker=page.get_by_role('button',name='选择咨询模型',exact=True).filter(visible=True)
        expect(picker).to_have_count(1)
        page.screenshot(path=str(output/f'home-{width}.png'),animations='disabled')
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        document=page.locator('.plan-document-box');expect(document).to_be_visible(timeout=15000)
        expect(field).to_be_enabled();expect(picker).to_have_count(1)
        original=document.inner_text();field.fill('尚未发送的案情补充')
        if width>=1024:
            details=page.locator('.live-details-sidebar')
            expect(details).to_be_visible()
            before=page.locator('.live-main').bounding_box()['width']
            toggle=page.locator('.details-edge-toggle-btn')
            toggle.click();expect(details).to_be_hidden()
            expect(page.locator('.right-splitter')).to_be_hidden()
            assert page.locator('.live-main').bounding_box()['width']>before+200
            expect(field).to_have_value('尚未发送的案情补充')
            toggle.click();expect(details).to_be_visible()
            expect(page.locator('.right-splitter')).to_be_visible()
            for name in ['协商文书','行动记录','导出摘要']:
                expect(details.get_by_role('button',name=name,exact=True)).to_be_visible()
        else:
            page.get_by_role('button',name='查看案件资料',exact=True).click()
            dialog=page.get_by_role('dialog',name='案件资料与材料',exact=True)
            expect(dialog).to_be_visible()
            tools=dialog.locator('.case-tools-secondary-grid')
            for name in ['协商文书','行动记录','导出摘要']:
                expect(tools.get_by_role('button',name=name,exact=True)).to_be_visible()
            # Measure the grid and buttons together while the drawer can still be sliding in.
            assert tools.evaluate('''grid => {
                const bounds = grid.getBoundingClientRect();
                return grid.scrollWidth <= grid.clientWidth && [...grid.querySelectorAll('button')].every(button => {
                    const box = button.getBoundingClientRect();
                    return box.left >= bounds.left - 1 && box.right <= bounds.right + 1;
                });
            }'''), 'tool labels and buttons must fit inside the drawer grid'
            page.keyboard.press('Escape');expect(dialog).to_have_count(0)
        expect(field).to_have_value('尚未发送的案情补充')
        assert document.inner_text()==original
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=str(output/f'consultation-{width}.png'),animations='disabled')
        assert not errors
    finally:
        context.close()
