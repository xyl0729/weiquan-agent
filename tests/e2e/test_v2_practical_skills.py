"""Independent UI/API acceptance for task-specific skills; synthetic models only."""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from tests.e2e.test_v2_ai_material_review import analysis_qwen
from tests.test_practical_skills import SOURCES, SKILLS, prose
from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.providers.fake import FakeProvider
from app.providers.practical_skills import validate_skill, assemble_skill, prepare_skill

NAMES = dict(zip(SKILLS, ['事件时间线', '争议焦点提炼', '证据缺口检查', '对方答复分析']))
START = dict(zip(SKILLS, ['开始整理时间线', '开始提炼争议焦点', '开始检查证据缺口', '开始分析对方答复']))


@pytest.fixture
def practical_qwen(analysis_qwen, monkeypatch):
    calls, state = [], {'fail': False, 'partial': False}

    async def analyze(self, packet, **kwargs):
        calls.append(packet)
        if state['fail']:
            raise ProviderOutputError()
        output = prose(packet.skill_id)
        if state['partial'] and packet.skill_id == 'reply-analysis':
            from tests.test_practical_skills import mixed_reply
            output = mixed_reply()
        mapping = dict(zip(['text-1', 'text-2'], [s.source_id for s in packet.sources]))
        for item in output['items']:
            for ref in item['references']:
                ref['source_id'] = mapping[ref['source_id']]
        return validate_skill(json.dumps(output, ensure_ascii=False), packet).model_copy(
            update={'usage': UsageInfo(input_tokens=12, output_tokens=8)})

    monkeypatch.setattr(FakeProvider, 'analyze_skill', analyze)
    return calls, state


def open_skill(page, skill):
    page.goto(local.BASE_URL)
    expect(page.locator('#live-message')).to_be_enabled()
    entry = page.get_by_role('button', name='技能中心', exact=True).filter(visible=True)
    if entry.count():
        entry.click()
    else:
        page.get_by_role('button', name='打开独立法律工具', exact=True).click()
        page.get_by_role('tab', name='切换到技能中心', exact=True).click()
    page.get_by_role('region', name='技能中心', exact=True).locator('.skill-card').filter(
        has=page.get_by_role('heading', name=NAMES[skill], exact=True)).click()
    tool = page.get_by_role('region', name=NAMES[skill], exact=True)
    expect(tool).to_be_visible()
    for index, source in enumerate(SOURCES):
        if index:
            tool.get_by_role('button', name='添加另一份材料', exact=False).click()
        card = tool.locator('.material-card').nth(index)
        card.locator('input').fill(source['name'])
        card.locator('textarea').fill(source['text'])
    return tool


@pytest.mark.parametrize('skill', SKILLS)
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (324, 700)])
def test_distinct_skills_api_quotes_download_geometry(practical_qwen, local_full_test_server, browser, skill, width, height):
    calls, _ = practical_qwen
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    try:
        tool = open_skill(page, skill)
        start = tool.get_by_role('button', name=START[skill], exact=True)
        if skill == 'reply-analysis':
            expect(start).to_be_disabled()
            tool.locator('.material-card').nth(1).get_by_role('button', name=re.compile('设为对方(?:答复|回复)'), exact=True).click()
        expect(start).to_be_enabled()
        with page.expect_response(lambda r: r.url.endswith('/api/skills/analyze')) as response:
            start.click()
        assert response.value.status == 200
        report = tool.get_by_role('region', name=NAMES[skill] + '分析结果', exact=True)
        expect(report).to_be_visible(timeout=15000)
        expected = assemble_skill(validate_skill(json.dumps(prose(skill), ensure_ascii=False),
            prepare_skill(skill, SOURCES, opponent_source_id='text-2' if skill == 'reply-analysis' else None)),
            prepare_skill(skill, SOURCES, opponent_source_id='text-2' if skill == 'reply-analysis' else None))
        for reference in expected['items'][0]['references']:
            expect(report).to_contain_text(reference['quote'])
        with page.expect_download() as downloaded:
            report.get_by_role('button', name='下载TXT报告', exact=True).click()
        content = downloaded.value.path().read_text(encoding='utf-8-sig')
        assert all(r['quote'] in content for r in expected['items'][0]['references'])
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert tool.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        output = Path('.tmp/practical-skills-browser'); output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / f'{skill}-{width}.png'), full_page=True)
        assert len(calls) == 1 and not errors
    finally:
        context.close()


def test_failure_preserves_natural_input_and_retry(practical_qwen, local_full_test_server, browser):
    _, state = practical_qwen
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'timeline')
        state['fail'] = True
        tool.get_by_role('button', name=START['timeline'], exact=True).click()
        expect(tool.get_by_role('alert')).to_be_visible(timeout=15000)
        expect(tool.locator('.card-textarea').first).to_have_value(SOURCES[0]['text'])
        state['fail'] = False
        tool.get_by_role('button', name=START['timeline'], exact=True).click()
        expect(tool.get_by_role('region', name=NAMES['timeline'] + '分析结果', exact=True)).to_be_visible(timeout=15000)
    finally:
        context.close()


def test_mode_switch_cancels_late_text_result(practical_qwen, local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page(); pending = []
    try:
        tool = open_skill(page, 'timeline')
        page.route('**/api/skills/analyze', lambda route: pending.append(route))
        tool.get_by_role('button', name=START['timeline'], exact=True).click()
        expect(tool.get_by_role('button', name='正在分析材料…', exact=True)).to_be_visible()
        assert len(pending) == 1
        tool.get_by_role('tab', name='选择案件附件 (1–3份)', exact=True).click()
        packet = prepare_skill('timeline', SOURCES)
        response = assemble_skill(validate_skill(json.dumps(prose('timeline')), packet), packet)
        response.update(provider_id='qwen', model='late-fixture', quota=None,
            usage=dict(input_tokens=12, output_tokens=8, total_tokens=20, estimated_cost_usd=None))
        pending[0].fulfill(json=response)
        expect(tool.get_by_role('region', name=NAMES['timeline'] + '分析结果', exact=True)).to_have_count(0)
        expect(tool.get_by_role('tab', name='选择案件附件 (1–3份)', exact=True)).to_have_attribute('aria-selected', 'true')
        tool.get_by_role('tab', name='直接录入文本 (1–3份)', exact=True).click()
        expect(tool.locator('.card-textarea').first).to_have_value(SOURCES[0]['text'])
    finally:
        context.close()


def test_hidden_inputs_still_prompt_before_leaving(practical_qwen, local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'timeline')
        tool.get_by_role('tab', name='选择案件附件 (1–3份)', exact=True).click()
        page.get_by_role('navigation', name='功能导航', exact=True).get_by_role('button', name='技能中心', exact=True).click()
        dialog = page.get_by_role('dialog', name='离开当前工具？', exact=True)
        expect(dialog).to_be_visible()
        dialog.get_by_role('button', name='取消并去保存', exact=True).click()
        expect(dialog).to_have_count(0)
        tool.get_by_role('tab', name='直接录入文本 (1–3份)', exact=True).click()
        expect(tool.locator('.card-textarea').first).to_have_value(SOURCES[0]['text'])
    finally:
        context.close()


def test_removing_opponent_never_reassigns_other_source(practical_qwen, local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'reply-analysis')
        card = tool.locator('.material-card').nth(1)
        card.get_by_role('button', name=re.compile('设为对方(?:答复|回复)'), exact=True).click()
        expect(tool.get_by_role('button', name=START['reply-analysis'], exact=True)).to_be_enabled()
        card.get_by_role('button', name='删除该材料', exact=True).click()
        expect(tool.get_by_role('button', name=START['reply-analysis'], exact=True)).to_be_disabled()
        expect(tool.get_by_role('button', name=re.compile('已指定为对方(?:答复|回复)'), exact=True)).to_have_count(0)
    finally:
        context.close()


def test_result_can_return_to_edit_without_losing_material(practical_qwen, local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'issues')
        focus = tool.locator('#practical-skill-focus')
        focus.fill('请先核对双方说法，不推算应退金额。')
        tool.get_by_role('button', name=START['issues'], exact=True).click()
        report = tool.get_by_role('region', name=NAMES['issues'] + '分析结果', exact=True)
        expect(report).to_be_visible(timeout=15000)
        report.get_by_role('button', name='返回修改材料', exact=True).click()
        expect(report).to_have_count(0)
        for index, source in enumerate(SOURCES):
            expect(tool.locator('.card-textarea').nth(index)).to_have_value(source['text'])
            expect(tool.locator('.material-card input').nth(index)).to_have_value(source['name'])
        expect(focus).to_have_value('请先核对双方说法，不推算应退金额。')
        tool.get_by_role('button', name=START['issues'], exact=True).click()
        expect(report).to_be_visible(timeout=15000)
    finally:
        context.close()


def test_copy_failure_is_explicit_and_clears_old_success(practical_qwen, local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'timeline')
        tool.get_by_role('button', name=START['timeline'], exact=True).click()
        report = tool.get_by_role('region', name=NAMES['timeline'] + '分析结果', exact=True)
        expect(report).to_be_visible(timeout=15000)
        page.evaluate("""() => {
          window.copyFails = false;
          Object.defineProperty(navigator, 'clipboard', {configurable:true,
            value:{writeText: async () => {if(window.copyFails) throw Error('denied')}}});
          document.execCommand = () => false;
        }""")
        copy = report.get_by_role('button', name='复制分析报告', exact=True)
        copy.click()
        expect(copy).to_contain_text('已复制')
        page.evaluate('window.copyFails = true')
        copy.click()
        expect(report).to_contain_text(re.compile('复制.*失败'))
        expect(copy).not_to_contain_text('已复制')
    finally:
        context.close()


def test_confirmed_case_reply_sources_are_read_only(practical_qwen, local_full_test_server, browser):
    calls, _ = practical_qwen
    context = browser.new_context(); page = context.new_page()
    try:
        ids = []
        for index, source in enumerate(SOURCES, 1):
            upload = context.request.post(local.BASE_URL + '/api/attachments', multipart={'file': {
                'name': f'skill-source-{index}.pdf', 'mimeType': 'application/pdf',
                'buffer': local.ATTACHMENT_PATH.read_bytes()}})
            assert upload.status == 200
            aid = upload.json()['id']
            assert context.request.patch(local.BASE_URL + f'/api/attachments/{aid}',
                data={'confirmed_text': source['text']}).status == 200
            ids.append(aid)
        consultation = context.request.post(local.BASE_URL + '/api/consult', data={
            'message': local.FOLLOWUP_MESSAGE, 'attachment_ids': ids})
        assert consultation.status == 200
        session_url = local.BASE_URL + '/api/sessions/' + consultation.json()['session_id']
        before = context.request.get(session_url).json()
        page.goto(local.BASE_URL)
        page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        page.get_by_role('button', name='技能中心', exact=True).click()
        page.get_by_role('region', name='技能中心', exact=True).locator('.skill-card').filter(
            has=page.get_by_role('heading', name=NAMES['reply-analysis'], exact=True)).click()
        tool = page.get_by_role('region', name=NAMES['reply-analysis'], exact=True)
        tool.get_by_role('tab', name='选择案件附件 (1–3份)', exact=True).click()
        expect(tool.get_by_role('checkbox')).to_have_count(2)
        for box in tool.get_by_role('checkbox').all():
            box.check()
        tool.locator('.attachment-select-card').nth(1).get_by_role('button', name=re.compile('设为对方(?:答复|回复)'), exact=True).click()
        tool.get_by_role('button', name=START['reply-analysis'], exact=True).click()
        report = tool.get_by_role('region', name=NAMES['reply-analysis'] + '分析结果', exact=True)
        expect(report).to_be_visible(timeout=15000)
        expect(report).to_contain_text(SOURCES[1]['text'])
        assert {s.source_id for s in calls[0].sources} == set(ids)
        assert calls[0].opponent_source_id == ids[1]
        assert context.request.get(session_url).json() == before
    finally:
        context.close()


def test_custom_api_works_over_offline_platform_then_disable_restores_offline(monkeypatch, local_full_test_server, browser):
    from tests.test_custom_provider_api import CustomFake
    from tests.e2e.test_v2_custom_models import KEY
    import re
    calls = []

    class SkillCustom(CustomFake):
        async def analyze_skill(self, packet, **kwargs):
            calls.append(packet)
            return validate_skill(json.dumps(prose(packet.skill_id)), packet).model_copy(
                update={'usage': UsageInfo(input_tokens=12, output_tokens=8)})

    def build(profile, settings, **kwargs):
        provider = SkillCustom(); provider.model = profile.model
        return provider

    monkeypatch.setattr('app.api.providers.build_custom_provider', build)
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'timeline')
        start = tool.get_by_role('button', name=START['timeline'], exact=True)
        expect(start).to_be_disabled()
        settings_button = page.get_by_role('button', name='打开模型与咨询引擎设置', exact=True)
        settings_button.click()
        dialog = page.get_by_role('dialog', name='模型与咨询引擎设置', exact=True)
        dialog.get_by_role('tab', name=re.compile('自有API')).click()
        dialog.locator('#custom-api-key').fill(KEY)
        dialog.locator('#custom-data-consent').check()
        dialog.get_by_role('button', name='保存设置', exact=True).click()
        expect(dialog).to_have_count(0)
        expect(start).to_be_enabled()
        with page.expect_response(lambda r: r.url.endswith('/api/skills/analyze')) as response:
            start.click()
        assert response.value.status == 200
        expect(tool.get_by_role('region', name=NAMES['timeline'] + '分析结果', exact=True)).to_be_visible()
        assert len(calls) == 1 and response.value.json()['provider_id'] == 'custom'
        assert KEY not in page.locator('body').inner_text()
        settings_button.click()
        dialog.get_by_role('button', name='停用自有模式并清空密钥', exact=True).click()
        dialog.get_by_role('button', name='取消', exact=True).click()
        expect(start).to_be_disabled()
        expect(tool.locator('.card-textarea').first).to_have_value(SOURCES[0]['text'])
    finally:
        context.close()


def test_copy_item_does_not_leave_report_success_stuck(practical_qwen, local_full_test_server, browser):
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'timeline')
        tool.get_by_role('button', name=START['timeline'], exact=True).click()
        report = tool.get_by_role('region', name=NAMES['timeline'] + '分析结果', exact=True)
        expect(report).to_be_visible(timeout=15000)
        page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{}}})")
        copy = report.get_by_role('button', name='复制分析报告', exact=True)
        copy.click()
        expect(copy).to_contain_text('已复制')
        report.get_by_role('button', name='复制该事件', exact=True).click()
        expect(copy).not_to_contain_text('已复制', timeout=3500)
    finally:
        context.close()


def test_partial_reply_notice_is_visible_and_downloaded(practical_qwen, local_full_test_server, browser):
    _, state = practical_qwen
    state['partial'] = True
    context = browser.new_context(); page = context.new_page()
    try:
        tool = open_skill(page, 'reply-analysis')
        tool.locator('.material-card').nth(1).get_by_role('button', name=re.compile('设为对方(?:答复|回复)'), exact=True).click()
        tool.get_by_role('button', name=START['reply-analysis'], exact=True).click()
        report = tool.get_by_role('region', name=NAMES['reply-analysis'] + '分析结果', exact=True)
        expect(report).to_be_visible(timeout=15000)
        note = report.get_by_role('note')
        expect(note).to_contain_text('已排除1项')
        expect(note).to_contain_text('部分分析')
        expect(report).not_to_contain_text('用户提到押金3200元。')
        with page.expect_download() as downloaded:
            report.get_by_role('button', name='下载TXT报告', exact=True).click()
        assert '已排除1项' in downloaded.value.path().read_text(encoding='utf-8-sig')
    finally:
        context.close()
