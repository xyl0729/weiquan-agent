"""End-to-end browser verification for Stage 1A S1-2 Case Battle Pack UI,
3-scenario official platform field-by-field copy, and DOCX export.
"""
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_case_workbench import start_case
from tests.e2e.test_v2_legal_tools import geometry
from tests.e2e.test_v2_production_ui import (
    browser,
    local,
    local_full_test_server,
    playwright,
    public,
    public_beta_server,
    vue_entry,
)

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_battle_pack_audit_scenarios_platform_copy_and_docx_export(
    local_full_test_server, browser, tmp_path, width, height
):
    context = browser.new_context(
        viewport={'width': width, 'height': height},
        accept_downloads=True,
        permissions=['clipboard-read', 'clipboard-write'],
    )
    page = context.new_page()
    errors: list[str] = []
    page.on('pageerror', lambda err: errors.append(str(err)))

    try:
        start_case(page)

        # Open Battle Pack directly via header CTA on desktop, or via Case Details drawer on mobile
        if width > 640:
            with page.expect_response(
                lambda r: r.request.method == 'GET' and '/battle-pack' in r.url
            ) as initial_pack:
                page.get_by_role('button', name='打开维权作战包', exact=True).click(timeout=5000)
            assert initial_pack.value.status == 200
        else:
            page.get_by_role('button', name='查看案件资料', exact=True).click(timeout=5000)
            details_drawer = page.get_by_role('dialog', name='案件资料与材料', exact=True)
            expect(details_drawer).to_be_visible()
            with page.expect_response(
                lambda r: r.request.method == 'GET' and '/battle-pack' in r.url
            ) as initial_pack:
                details_drawer.locator('.case-battle-pack-btn').click(timeout=5000)
            assert initial_pack.value.status == 200

        dialog = page.get_by_role('dialog', name='案件办理工作台', exact=True)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role('tab', name='维权作战包', exact=True)).to_have_attribute(
            'aria-selected', 'true'
        )

        # 1. Verify Evidence Completeness Audit Card with native <progress> (0-100) and priority gaps
        audit_card = dialog.locator('.bp-audit-card')
        expect(audit_card).to_be_visible(timeout=8000)
        progress = audit_card.locator('progress.bp-audit-progress')
        expect(progress).to_be_visible()
        raw_val = progress.get_attribute('value')
        assert raw_val is not None and 0 <= int(raw_val) <= 100
        assert progress.get_attribute('max') == '100'
        expect(audit_card.locator('.bp-score-number')).to_have_text(raw_val)
        expect(audit_card.locator('.bp-grade-badge')).to_be_visible()
        expect(audit_card.locator('.bp-gaps-box')).to_be_visible()

        # 2. Verify Scenario Switching & Platform Tabs (12315 / Court Online / Labor Inspection)
        scenario_group = dialog.get_by_role('group', name='切换维权场景', exact=True)
        platform_tabs = dialog.get_by_role('tablist', name='官方填报平台', exact=True)

        # Switch to E-commerce Counterfeit -> 12315 recommended
        with page.expect_response(
            lambda r: r.request.method == 'GET'
            and '/battle-pack' in r.url
            and 'scenario=ecommerce_counterfeit' in r.url
        ) as ecom_resp:
            scenario_group.get_by_role('button', name='网购假货', exact=True).click()
        assert ecom_resp.value.status == 200
        tab_12315 = platform_tabs.get_by_role('tab', name=re.compile('全国 12315'))
        expect(tab_12315).to_have_attribute('aria-selected', 'true')
        expect(tab_12315).to_contain_text('主推渠道')

        # Switch platform tab inside e-commerce to Court Online
        tab_court = platform_tabs.get_by_role('tab', name=re.compile('人民法院在线服务'))
        tab_court.click()
        expect(tab_court).to_have_attribute('aria-selected', 'true')
        expect(dialog.locator('.bp-platform-panel')).to_contain_text('信息网络买卖合同纠纷')

        # Switch back to 12315 and test one-click field copy + clipboard content
        tab_12315.click()
        expect(tab_12315).to_have_attribute('aria-selected', 'true')
        first_field_card = dialog.locator('.bp-field-card').first
        expected_field_text = first_field_card.locator('.bp-field-value').inner_text().strip()
        assert len(expected_field_text) > 0
        copy_btn = first_field_card.locator('.bp-copy-btn')
        copy_btn.click()
        expect(copy_btn).to_contain_text('已复制')
        clipboard_text = page.evaluate('() => navigator.clipboard.readText()')
        assert clipboard_text.strip() == expected_field_text

        # Switch to Labor Wage / Dismissal -> Labor Inspection recommended
        with page.expect_response(
            lambda r: r.request.method == 'GET'
            and '/battle-pack' in r.url
            and 'scenario=labor_wage_dismissal' in r.url
        ) as labor_resp:
            scenario_group.get_by_role('button', name='劳动欠薪/辞退', exact=True).click()
        assert labor_resp.value.status == 200
        tab_labor = platform_tabs.get_by_role('tab', name=re.compile('劳动监察与仲裁'))
        expect(tab_labor).to_have_attribute('aria-selected', 'true')
        expect(tab_labor).to_contain_text('主推渠道')
        expect(dialog.locator('.bp-platform-panel')).to_contain_text('全国根治欠薪线索反映平台')

        # Toggle privacy redaction off and back on
        redact_checkbox = dialog.locator('.bp-redact-checkbox')
        expect(redact_checkbox).to_be_checked()
        with page.expect_response(
            lambda r: r.request.method == 'GET'
            and '/battle-pack' in r.url
            and 'redact=false' in r.url
        ) as unredacted_resp:
            redact_checkbox.uncheck()
        assert unredacted_resp.value.status == 200
        expect(dialog.locator('.bp-redact-summary')).to_contain_text('脱敏已关闭')

        with page.expect_response(
            lambda r: r.request.method == 'GET'
            and '/battle-pack' in r.url
            and 'redact=true' in r.url
        ) as redacted_resp:
            redact_checkbox.check()
        assert redacted_resp.value.status == 200

        # 3. Export Battle Pack Word (.docx) & verify real ZIP / OOXML contents
        with page.expect_download() as pending_download:
            dialog.locator('.bp-export-docx-btn').click()
        download = pending_download.value
        assert re.fullmatch(r'case-battle-pack-[A-Za-z0-9_-]+\.docx', download.suggested_filename)
        target = tmp_path / download.suggested_filename
        download.save_as(target)

        with ZipFile(target) as zf:
            assert zf.testzip() is None
            names = set(zf.namelist())
            assert 'word/document.xml' in names
            assert 'word/styles.xml' in names
            # Local deterministic fake provider case -> has_ai_content is False -> no AI metadata
            assert 'docProps/custom.xml' not in names
            doc_xml = ET.fromstring(zf.read('word/document.xml'))
            full_text = '\n'.join(
                ''.join(t.text or '' for t in p.iter(W + 't'))
                for p in doc_xml.iter(W + 'p')
            )
            assert '维权作战包' in full_text
            assert '证据链完整度体检' in full_text
            assert '劳动保障监察' in full_text
            assert '三阶推诿话术反制包' in full_text
            assert '内容标识 ID：AIGC-' not in full_text

        # Geometry check across desktop and narrow mobile viewports
        geometry(page, dialog, 'battle-pack', width)

        # Escape closes workbench modal cleanly
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        assert not errors
    finally:
        context.close()


def test_battle_pack_landscape_touch_targets_at_least_40px(local_full_test_server, browser):
    """Verify landscape mobile/touch viewport enforces >= 40px touch targets on header CTA & pane controls."""
    context = browser.new_context(
        viewport={'width': 844, 'height': 390},
        has_touch=True,
    )
    page = context.new_page()
    errors: list[str] = []
    page.on('pageerror', lambda err: errors.append(str(err)))

    try:
        start_case(page)
        header_bp_btn = page.get_by_role('button', name='打开维权作战包', exact=True)
        expect(header_bp_btn).to_be_visible()
        assert header_bp_btn.bounding_box()['height'] >= 40

        header_wb_btn = page.get_by_role('button', name='打开办理工作台', exact=True)
        expect(header_wb_btn).to_be_visible()
        assert header_wb_btn.bounding_box()['height'] >= 40

        with page.expect_response(
            lambda r: r.request.method == 'GET' and '/battle-pack' in r.url
        ) as resp:
            header_bp_btn.click()
        assert resp.value.status == 200

        dialog = page.get_by_role('dialog', name='案件办理工作台', exact=True)
        expect(dialog).to_be_visible()
        expect(dialog.locator('.bp-audit-card')).to_be_visible(timeout=8000)
        # Wait for modal entrance CSS transition to finish before measuring bounding boxes
        page.evaluate(
            '() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {})))'
        )

        for selector in (
            '.wb-tab-battle-pack',
            '.bp-export-docx-btn',
            '.bp-scenario-btn',
            '.bp-platform-tab',
            '.bp-copy-btn',
            '.bp-tier-copy-btn',
        ):
            el = dialog.locator(selector).first
            expect(el).to_be_visible()
            assert el.bounding_box()['height'] >= 40, f'{selector} height < 40px in landscape touch mode'

        assert not errors
    finally:
        context.close()


def test_account_login_battle_pack_direct_entry_and_escape_focus_restore(
    public_beta_server, browser
):
    """Account-authenticated flow: login, start case, open battle pack directly, and restore focus on Escape."""
    application, _ = public_beta_server
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    errors: list[str] = []
    page.on('pageerror', lambda err: errors.append(str(err)))

    try:
        page.goto(public.BASE_URL)
        page.get_by_role('button', name='登录 / 注册', exact=True).click()
        auth_dialog = page.get_by_role('dialog')
        auth_dialog.get_by_role('button', name='注册', exact=True).click()
        auth_dialog.get_by_label('邮箱', exact=True).fill('battle-pack-account@example.com')
        auth_dialog.get_by_label('密码', exact=True).fill(public.PASSWORD)
        auth_dialog.get_by_role('checkbox').check()
        auth_dialog.locator('button[type=submit]').click()
        expect(auth_dialog.get_by_label('邮件验证码')).to_be_visible()

        code = application.state.auth_mailer.verification_messages[-1][1]
        auth_dialog.get_by_label('邮件验证码').fill(code)
        auth_dialog.locator('button[type=submit]').click()

        expect(auth_dialog.get_by_label('密码', exact=True)).to_be_visible()
        auth_dialog.get_by_label('密码', exact=True).fill(public.PASSWORD)
        auth_dialog.locator('button[type=submit]').click()

        policy = page.get_by_role('dialog')
        expect(policy.get_by_role('heading', name='隐私政策')).to_be_visible()
        policy.get_by_role('checkbox').check()
        policy.get_by_role('button', name='同意并继续').click()
        expect(page.get_by_role('dialog')).to_have_count(0)

        field = page.locator('#live-message')
        expect(field).to_be_enabled()
        field.fill(local.FOLLOWUP_MESSAGE)
        page.locator('#live-composer button[type=submit]').click()
        expect(page.locator('.plan-document-box')).to_be_visible(timeout=15000)
        expect(field).to_be_enabled()

        header_bp_btn = page.get_by_role('button', name='打开维权作战包', exact=True)
        expect(header_bp_btn).to_be_visible()
        with page.expect_response(
            lambda r: r.request.method == 'GET' and '/battle-pack' in r.url
        ) as resp:
            header_bp_btn.click()
        assert resp.value.status == 200

        dialog = page.get_by_role('dialog', name='案件办理工作台', exact=True)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role('tab', name='维权作战包', exact=True)).to_have_attribute(
            'aria-selected', 'true'
        )
        expect(dialog.locator('.bp-audit-card')).to_be_visible(timeout=8000)

        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        expect(header_bp_btn).to_be_focused()
        assert not errors
    finally:
        context.close()
