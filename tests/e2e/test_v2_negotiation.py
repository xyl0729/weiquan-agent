"""Independent browser acceptance; isolated synthetic models, never desktop input."""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from tests.e2e.test_v2_ai_material_review import analysis_qwen
from tests.e2e.test_v2_practical_skills import practical_qwen, open_skill
from tests.test_negotiation_skill import negotiation
from tests.test_practical_skills import SOURCES, SKILLS, prose
from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.providers.fake import FakeProvider
from app.providers.practical_skills import validate_skill


@pytest.fixture
def negotiation_qwen(analysis_qwen, monkeypatch):
    calls, state = [], {'fail': False, 'empty': False, 'literal': False}
    async def analyze(self, packet, **kwargs):
        calls.append(packet)
        if state['fail']: raise ProviderOutputError()
        output = negotiation()
        output['items'][0]['references'] = [dict(source_id=s.source_id, paragraph=p.index)
            for s in packet.sources for p in s.paragraphs][:4]
        if state['empty']:
            output['items'] = []; output['summary'] = '尚缺明确事项与诉求，请补充实际经过。'
        if state['literal']:
            # Model HTML is rejected by the shared server prose policy. Use a
            # valid long model draft, then exercise literal markup as user edits.
            output['items'][0]['message_draft'] = 'A' * 1000
        return validate_skill(json.dumps(output, ensure_ascii=False), packet).model_copy(
            update={'usage': UsageInfo(input_tokens=12, output_tokens=8)})
    monkeypatch.setattr(FakeProvider, 'analyze_skill', analyze)
    return calls, state


def open_negotiation(page, *, history=False):
    if not history:
        page.goto(local.BASE_URL)
        expect(page.locator('#live-message')).to_be_enabled()
    entry = page.get_by_role('button', name='技能中心', exact=True).filter(visible=True)
    if entry.count(): entry.click()
    else:
        page.get_by_role('button', name='打开独立法律工具', exact=True).click()
        page.get_by_role('tab', name='切换到技能中心', exact=True).click()
    skills = page.get_by_role('region', name='技能中心', exact=True)
    expect(skills.locator('.skill-card')).to_have_count(11)
    skills.locator('.skill-card').filter(has=page.get_by_role('heading', name='协商沟通准备', exact=True)).click()
    tool = page.get_by_role('region', name='协商沟通准备', exact=True)
    expect(tool).to_be_visible()
    if not history:
        for i, source in enumerate(SOURCES):
            if i: tool.get_by_role('button', name='添加另一份材料', exact=False).click()
            card = tool.locator('.material-card').nth(i)
            card.locator('input').fill(source['name']); card.locator('textarea').fill(source['text'])
    return tool


def generate(tool):
    tool.get_by_role('button', name='开始准备协商', exact=True).click()
    report = tool.get_by_role('region', name='协商沟通准备分析结果', exact=True)
    expect(report).to_be_visible()
    return report


def capture_clipboard(page):
    page.evaluate("""() => { window.__copies=[];
      Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>window.__copies.push(text)}});
    }""")


@pytest.mark.parametrize('width,height', [(1440,900),(390,844),(324,700)])
def test_edits_copy_download_quotes_and_geometry(negotiation_qwen, local_full_test_server, browser, width, height):
    calls, _ = negotiation_qwen
    context=browser.new_context(viewport={'width':width,'height':height}); page=context.new_page(); errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        tool=open_negotiation(page)
        with page.expect_response(lambda r:r.url.endswith('/api/skills/analyze')) as response:
            report=generate(tool)
        assert response.value.status==200 and response.value.request.post_data_json['skill_id']=='negotiation'
        for source in SOURCES: expect(report).to_contain_text(source['text'])
        capture_clipboard(page)
        edited='您好，请先提供明细和原始凭证，我们核对后再讨论下一步。这段由我修改。'
        report.get_by_role('textbox',name='可编辑沟通消息',exact=True).fill(edited)
        expect(report.locator('.draft-status-badge.modified')).to_be_visible()
        report.get_by_role('button',name='复制沟通消息',exact=True).click()
        copied = page.evaluate('window.__copies.at(-1)')
        assert copied.startswith(edited + '\n\n本内容由 AI 辅助生成')
        assert re.search(r'内容标识 ID：AIGC-[a-f0-9]{16}$', copied)
        report.get_by_role('button',name='复制分析报告',exact=True).click()
        copied=page.evaluate('window.__copies.at(-1)')
        assert edited in copied and '已人工修改' in copied
        with page.expect_download() as downloaded:
            report.get_by_role('button',name='下载TXT报告',exact=True).click()
        content=downloaded.value.path().read_text(encoding='utf-8-sig')
        assert edited in content and '已人工修改' in content
        assert negotiation()['items'][0]['message_draft'] not in content
        assert all(s['text'] in content for s in SOURCES)
        assert len(calls)==1
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert tool.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        out=Path('.tmp/negotiation-browser');out.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(out/f'negotiation-{width}.png'),full_page=True)
        assert not errors
    finally: context.close()


def test_failure_keeps_inputs_then_retry_succeeds(negotiation_qwen,local_full_test_server,browser):
    _, state=negotiation_qwen
    context=browser.new_context();page=context.new_page()
    try:
        tool=open_negotiation(page);state['fail']=True
        tool.get_by_role('button',name='开始准备协商',exact=True).click()
        expect(tool.get_by_role('alert')).to_be_visible()
        for card,source in zip(tool.locator('.material-card').all(),SOURCES):
            expect(card.locator('textarea')).to_have_value(source['text'])
        state['fail']=False;generate(tool)
    finally:context.close()


def test_blank_message_copy_denied_and_clipboard_failure_explicit(negotiation_qwen,local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        report=generate(open_negotiation(page));draft=report.get_by_role('textbox',name='可编辑沟通消息',exact=True)
        draft.fill('   ');copy=report.locator('.copy-draft-btn');expect(copy).to_be_disabled()
        draft.fill('请提供原始凭证。')
        page.evaluate("""() => {
          Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error('synthetic denial')}}});
          document.execCommand=()=>false;
        }""")
        copy.click();expect(report.get_by_role('alert')).to_contain_text('复制')
        expect(copy).to_have_attribute('aria-label','复制沟通消息失败')
        expect(copy).not_to_have_class('is-copied')
    finally:context.close()


def test_edit_invalidates_previous_copy_success_immediately(negotiation_qwen,local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        report=generate(open_negotiation(page));capture_clipboard(page)
        copy=report.locator('.copy-draft-btn');copy.click()
        expect(copy).to_have_attribute('aria-label','已复制沟通消息')
        report.get_by_role('textbox',name='可编辑沟通消息',exact=True).fill('新消息尚未复制。')
        expect(copy).to_have_attribute('aria-label','复制沟通消息',timeout=600)
    finally:context.close()


def test_edit_during_pending_clipboard_drops_stale_success(negotiation_qwen,local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        report=generate(open_negotiation(page))
        page.evaluate("""() => {
          Object.defineProperty(navigator,'clipboard',{configurable:true,
            value:{writeText:text=>new Promise(resolve=>{window.__resolveCopy=resolve})}});
        }""")
        copy=report.locator('.copy-draft-btn');copy.click()
        report.get_by_role('textbox',name='可编辑沟通消息',exact=True).fill('这是后来修改的内容。')
        page.evaluate('window.__resolveCopy()')
        page.wait_for_timeout(100)
        expect(copy).to_have_attribute('aria-label','复制沟通消息',timeout=600)
    finally:context.close()


def test_back_to_materials_preserves_sources_but_new_report_resets_edits(negotiation_qwen,local_full_test_server,browser):
    calls,_=negotiation_qwen
    context=browser.new_context();page=context.new_page()
    try:
        tool=open_negotiation(page);report=generate(tool)
        report.get_by_role('textbox',name='可编辑沟通消息',exact=True).fill('仅这一份报告的人工作稿。')
        report.get_by_role('button',name='返回修改材料',exact=True).click()
        for card,source in zip(tool.locator('.material-card').all(),SOURCES):
            expect(card.locator('textarea')).to_have_value(source['text'])
        report=generate(tool)
        expect(report.get_by_role('textbox',name='可编辑沟通消息',exact=True)).to_have_value(negotiation()['items'][0]['message_draft'])
        assert len(calls)==2
    finally:context.close()


def test_material_shortage_is_explicit_and_has_no_fake_message(negotiation_qwen,local_full_test_server,browser):
    _,state=negotiation_qwen;state['empty']=True
    context=browser.new_context();page=context.new_page()
    try:
        report=generate(open_negotiation(page))
        expect(report).to_contain_text('尚缺明确事项与诉求')
        expect(report.get_by_role('textbox',name='可编辑沟通消息',exact=True)).to_have_count(0)
    finally:context.close()


def test_owned_case_materials_are_read_only(negotiation_qwen,local_full_test_server,browser):
    calls,_=negotiation_qwen
    context=browser.new_context();page=context.new_page()
    try:
        ids=[]
        for i,source in enumerate(SOURCES):
            upload=context.request.post(local.BASE_URL+'/api/attachments',multipart={'file':{
                'name':f'negotiation-{i}.pdf','mimeType':'application/pdf','buffer':local.ATTACHMENT_PATH.read_bytes()}})
            assert upload.status==200;aid=upload.json()['id']
            assert context.request.patch(local.BASE_URL+f'/api/attachments/{aid}',data={'confirmed_text':source['text']}).status==200
            ids.append(aid)
        consultation=context.request.post(local.BASE_URL+'/api/consult',data={'message':local.FOLLOWUP_MESSAGE,'attachment_ids':ids})
        assert consultation.status==200
        session_url=local.BASE_URL+'/api/sessions/'+consultation.json()['session_id']
        before=context.request.get(session_url).json()
        page.goto(local.BASE_URL);page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        tool=open_negotiation(page,history=True)
        tool.get_by_role('tab',name='选择案件附件 (1–3份)',exact=True).click()
        expect(tool.get_by_role('checkbox')).to_have_count(2)
        for box in tool.get_by_role('checkbox').all():box.check()
        report=generate(tool);expect(report).to_contain_text(SOURCES[1]['text'])
        assert {s.source_id for s in calls[0].sources}==set(ids)
        assert context.request.get(session_url).json()==before
    finally:context.close()


def test_literal_markup_and_long_message_stay_text_on_mobile(negotiation_qwen,local_full_test_server,browser):
    _,state=negotiation_qwen;state['literal']=True
    context=browser.new_context(viewport={'width':324,'height':700});page=context.new_page()
    try:
        report=generate(open_negotiation(page))
        editor=report.get_by_role('textbox',name='可编辑沟通消息',exact=True)
        expect(editor).to_have_value('A'*1000)
        editor.fill('<script>window.__neg_bad=true</script>'+'A'*1000)
        expect(editor).to_have_value('<script>window.__neg_bad=true</script>'+'A'*1000)
        assert page.evaluate('window.__neg_bad===undefined')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    finally:context.close()


def test_offline_platform_does_not_pretend_to_generate(local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        tool=open_negotiation(page)
        expect(tool.get_by_role('button',name='开始准备协商',exact=True)).to_be_disabled()
        expect(tool.get_by_role('region',name='协商沟通准备分析结果',exact=True)).to_have_count(0)
    finally:context.close()


@pytest.mark.parametrize('skill',SKILLS)
def test_skill_item_clipboard_preserves_text_with_ai_label(practical_qwen,local_full_test_server,browser,skill):
    from tests.e2e.test_v2_practical_skills import START, NAMES
    context=browser.new_context();page=context.new_page()
    try:
        tool=open_skill(page,skill)
        if skill=='reply-analysis':
            tool.locator('.material-card').nth(1).get_by_role('button',name='设为对方回复',exact=True).click()
        tool.get_by_role('button',name=START[skill],exact=True).click()
        report=tool.get_by_role('region',name=NAMES[skill]+'分析结果',exact=True)
        expect(report).to_be_visible();capture_clipboard(page)
        report.locator('.item-copy-btn').first.click()
        item=prose(skill)['items'][0]
        expected={
            'timeline':lambda:f"{item['date_text']} [{item['certainty']}]: {item['event']}",
            'issues':lambda:f"焦点: {item['question']}\n待核实: {item['to_verify']}\n建议: {item['suggestion']}",
            'evidence-gaps':lambda:f"诉求: {item['claim']}\n缺少材料: {'、'.join(item['needed_materials'])}\n证明目的: {item['purpose']}",
            'reply-analysis':lambda:f"对方陈述: {item['statement']}\n解读: {item['interpretation']}\n回应方向: {item['response_direction']}",
        }[skill]()
        copied = page.evaluate('window.__copies.at(-1)')
        assert copied.startswith(expected + '\n\n本内容由 AI 辅助生成')
        assert re.search(r'内容标识 ID：AIGC-[a-f0-9]{16}$', copied)
    finally:context.close()
