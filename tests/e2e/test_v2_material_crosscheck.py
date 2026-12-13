"""Independent browser acceptance of skills and crosscheck; no paid requests."""
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from tests.e2e.test_v2_ai_material_review import analysis_qwen
from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.providers.fake import FakeProvider
from app.providers.material_crosscheck import CrossCheckComposition
from tests.test_material_crosscheck import SOURCES, prose


@pytest.fixture
def crosscheck_qwen(analysis_qwen, monkeypatch):
    calls, state = [], {'fail': False}

    async def crosscheck(self, packet, **kwargs):
        calls.append(packet)
        if state['fail']:
            raise ProviderOutputError()
        output = prose()
        for reference, source in zip(output['issues'][0]['references'], packet.sources):
            reference['source_id'] = source.source_id
        return CrossCheckComposition(**output, usage=UsageInfo(input_tokens=13, output_tokens=7))

    monkeypatch.setattr(FakeProvider, 'crosscheck_materials', crosscheck)
    return calls, state


def open_crosscheck(page):
    page.goto(local.BASE_URL)
    expect(page.get_by_role('button', name='新咨询', exact=True)).to_be_enabled()
    entry = page.get_by_role('button', name='技能中心', exact=True).filter(visible=True)
    if entry.count():
        entry.click()
    else:
        page.get_by_role('button', name='打开独立法律工具', exact=True).click()
        page.get_by_role('tab', name='切换到技能中心', exact=True).click()
    skills = page.get_by_role('region', name='技能中心', exact=True)
    expect(skills).to_be_visible()
    skills.locator('.skill-card').filter(has=page.get_by_role('heading', name='多材料交叉核对', exact=True)).click()
    tool = page.get_by_role('region', name='多材料交叉核对工具', exact=True)
    expect(tool).to_be_visible()
    for index, source in enumerate(SOURCES, 1):
        tool.get_by_label(f'第 {index} 份材料名称', exact=True).fill(source['name'])
        tool.get_by_label(f'第 {index} 份材料正文', exact=True).fill(source['text'])
    return tool


def test_skills_search_opens_real_tool_without_model_call(crosscheck_qwen, local_full_test_server, browser):
    calls, _ = crosscheck_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(local.BASE_URL)
        expect(page.get_by_role('button', name='新咨询', exact=True)).to_be_enabled()
        page.get_by_role('button', name='技能中心', exact=True).click()
        skills = page.get_by_role('region', name='技能中心', exact=True)
        expect(skills.locator('.skill-card')).to_have_count(11)
        output = Path('.tmp/skills-crosscheck-browser')
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / 'skills-center-desktop.png'))
        skills.get_by_label('搜索技能', exact=True).fill('法规')
        expect(skills.locator('.skill-card')).to_have_count(1)
        skills.locator('.skill-card').click()
        expect(page.get_by_role('heading', name='法规查询', exact=True)).to_be_visible()
        assert calls == []
    finally:
        context.close()


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_crosscheck_real_api_quotes_download_and_geometry(crosscheck_qwen, local_full_test_server, browser, width, height):
    calls, _ = crosscheck_qwen
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        tool = open_crosscheck(page)
        # Five navigation tabs must not turn into tall columns of single characters.
        tabs = page.get_by_role('tablist', name='工具选择', exact=True).get_by_role('tab')
        assert all(tab.bounding_box()['height'] <= 60 for tab in tabs.all())
        with page.expect_response(lambda r: r.url.endswith('/api/tools/materials/crosscheck')) as response:
            tool.get_by_role('button', name='开始交叉核对', exact=True).click()
        assert response.value.status == 200
        report = tool.get_by_role('region', name='交叉核对报告', exact=True)
        expect(report).to_be_visible(timeout=15000)
        expect(report).to_contain_text('押金金额记载不同')
        for source in SOURCES:
            expect(report).to_contain_text(source['text'])
        with page.expect_download() as downloaded:
            report.get_by_role('button', name='下载报告 (TXT)', exact=True).click()
        text = downloaded.value.path().read_text(encoding='utf-8-sig')
        assert all(source['text'] in text for source in SOURCES)
        assert '不能直接认定欠付或退款余额' in text
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert tool.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        output = Path('.tmp/skills-crosscheck-browser')
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / f'crosscheck-{width}.png'), full_page=True)
        assert len(calls) == 1
        assert not errors
    finally:
        context.close()


def test_crosscheck_error_keeps_input_and_removes_old_report(crosscheck_qwen, local_full_test_server, browser):
    _, state = crosscheck_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        tool = open_crosscheck(page)
        button = tool.get_by_role('button', name='开始交叉核对', exact=True)
        button.click()
        report = tool.get_by_role('region', name='交叉核对报告', exact=True)
        expect(report).to_be_visible(timeout=15000)
        state['fail'] = True
        button.click()
        expect(tool.get_by_role('alert')).to_be_visible(timeout=15000)
        expect(report).to_have_count(0)
        for index, source in enumerate(SOURCES, 1):
            expect(tool.get_by_label(f'第 {index} 份材料正文', exact=True)).to_have_value(source['text'])
    finally:
        context.close()


def test_crosscheck_source_edit_cancels_late_report(crosscheck_qwen, local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    pending = []
    try:
        tool = open_crosscheck(page)
        page.route('**/api/tools/materials/crosscheck', lambda route: pending.append(route))
        tool.get_by_role('button', name='开始交叉核对', exact=True).click()
        expect(tool.get_by_role('button', name='正在深度交叉核对…', exact=True)).to_be_visible()
        assert len(pending) == 1
        field = tool.get_by_label('第 1 份材料正文', exact=True)
        field.evaluate("el => {el.value='新的材料待核对';el.dispatchEvent(new Event('input',{bubbles:true}))}")
        # A cancelled server response must never refill the new input's report.
        from app.providers.material_crosscheck import assemble_crosscheck, prepare_crosscheck
        response = assemble_crosscheck(CrossCheckComposition(**prose()), prepare_crosscheck(SOURCES))
        response.update(provider_id='qwen', model='late-fixture', quota=None,
            usage=dict(input_tokens=13, output_tokens=7, total_tokens=20, estimated_cost_usd=None))
        pending[0].fulfill(json=response)
        expect(tool.get_by_role('region', name='交叉核对报告', exact=True)).to_have_count(0)
        expect(field).to_have_value('新的材料待核对')
    finally:
        context.close()


def test_switching_input_mode_does_not_hide_unsaved_material(crosscheck_qwen, local_full_test_server, browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        tool = open_crosscheck(page)
        tool.get_by_role('tab', name='选择案件已确认材料', exact=True).click()
        skills_entry = page.get_by_role('button', name='技能中心', exact=True).filter(visible=True)
        if skills_entry.count():
            skills_entry.click()
        else:
            page.get_by_role('tab', name='切换到技能中心', exact=True).click()
        dialog = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(dialog).to_be_visible()
        dialog.get_by_role('button', name='取消并去保存', exact=True).click()
        tool.get_by_role('tab', name='文本卡片录入 (2–3份)', exact=True).click()
        expect(tool.get_by_label('第 1 份材料正文', exact=True)).to_have_value(SOURCES[0]['text'])
    finally:
        context.close()


def test_confirmed_case_files_are_reused_without_changing_case(crosscheck_qwen, local_full_test_server, browser):
    calls, _ = crosscheck_qwen
    context = browser.new_context()
    page = context.new_page()
    try:
        ids = []
        for index, source in enumerate(SOURCES, 1):
            upload = context.request.post(local.BASE_URL + '/api/attachments', multipart={'file': {
                'name': f'material-{index}.pdf', 'mimeType': 'application/pdf',
                'buffer': local.ATTACHMENT_PATH.read_bytes()}})
            assert upload.status == 200
            attachment_id = upload.json()['id']
            assert context.request.patch(local.BASE_URL + f'/api/attachments/{attachment_id}',
                data={'confirmed_text': source['text']}).status == 200
            ids.append(attachment_id)
        consultation = context.request.post(local.BASE_URL + '/api/consult', data={
            'message': local.FOLLOWUP_MESSAGE, 'attachment_ids': ids})
        assert consultation.status == 200, consultation.text()
        sid = consultation.json()['session_id']
        session_url = local.BASE_URL + f'/api/sessions/{sid}'
        before = context.request.get(session_url).json()
        page.goto(local.BASE_URL)
        page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        page.get_by_role('button', name='技能中心', exact=True).click()
        page.get_by_role('region', name='技能中心', exact=True).locator('.skill-card').filter(
            has=page.get_by_role('heading', name='多材料交叉核对', exact=True)).click()
        tool = page.get_by_role('region', name='多材料交叉核对工具', exact=True)
        tool.get_by_role('tab', name='选择案件已确认材料', exact=True).click()
        expect(tool.get_by_role('checkbox')).to_have_count(2)
        for box in tool.get_by_role('checkbox').all():
            box.check()
        tool.get_by_role('button', name='开始交叉核对', exact=True).click()
        report = tool.get_by_role('region', name='交叉核对报告', exact=True)
        expect(report).to_be_visible(timeout=15000)
        assert {s.source_id for s in calls[0].sources} == set(ids)
        assert context.request.get(session_url).json() == before
        for source in SOURCES:
            expect(report).to_contain_text(source['text'])
    finally:
        context.close()
