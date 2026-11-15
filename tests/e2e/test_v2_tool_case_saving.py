"""Independent browser acceptance of edited reports and actual case persistence."""
import re
import socket
import json

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import local, vue_entry, browser, playwright
from tests.e2e.test_v2_ai_material_review import analysis_qwen
from tests.e2e.test_v2_negotiation import negotiation_qwen, open_negotiation, generate
from tests.e2e.test_v2_case_workbench import start_case, workbench
from tests.e2e.test_v2_drafting_pagination import drafting_qwen
from tests.e2e.test_v2_legal_tools import open_tool
from tests.e2e.test_v2_material_crosscheck import crosscheck_qwen
from tests.e2e.test_v2_document_comparison import OLD, NEW
from tests.test_ai_material_analysis import TEXT as MATERIAL_TEXT
from tests.test_material_crosscheck import SOURCES as CROSSCHECK_SOURCES
from tests.test_practical_skills import SOURCES


def _isolated_server(tmp_path, monkeypatch):
    # Keep concurrent acceptance suites and the user's port 8000 independent.
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(local, 'PORT', port)
    monkeypatch.setattr(local, 'BASE_URL', f'http://127.0.0.1:{port}')
    yield from local.local_full_test_server.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def saving_server(negotiation_qwen, vue_entry, tmp_path, monkeypatch):
    yield from _isolated_server(tmp_path, monkeypatch)


@pytest.fixture
def document_saving_server(drafting_qwen, vue_entry, tmp_path, monkeypatch):
    yield from _isolated_server(tmp_path, monkeypatch)


def owned_report(page, context):
    start_case(page)
    sessions = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions']
    assert len(sessions) == 1
    sid = sessions[0]['session_id']
    tool = open_negotiation(page, history=True)
    for index, source in enumerate(SOURCES):
        if index:
            tool.get_by_role('button', name='添加另一份材料', exact=False).click()
        card = tool.locator('.material-card').nth(index)
        card.locator('input').fill(source['name'])
        card.locator('textarea').fill(source['text'])
    return sid, tool, generate(tool)


def version_state(context, sid):
    response = context.request.get(local.BASE_URL + f'/api/sessions/{sid}/workbench')
    assert response.status == 200
    return response.json()


def test_edited_negotiation_report_saves_once_reopens_complete_and_leaves_clean(saving_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    page = context.new_page()
    errors = []
    posts = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda request: posts.append(request.post_data_json)
            if request.method == 'POST' and request.url.endswith('/workbench/versions') else None)
    try:
        sid, tool, report = owned_report(page, context)
        edited = '这是我修改后的消息：先核对交接和实际凭证，不同意直接扣款。完整结尾保存标记。'
        report.get_by_role('textbox', name='可编辑沟通消息', exact=True).fill(edited)
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith(f'/sessions/{sid}/workbench/versions')) as saved:
            report.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert saved.value.status == 200
        expect(tool).to_contain_text(re.compile('已保存|保存成功|成功保存'))
        state = version_state(context, sid)
        assert len(state['versions']) == 1
        body = state['versions'][0]['body']
        assert edited in body and '已人工修改' in body
        assert all(source['text'] in body for source in SOURCES)
        assert '不认定证据真伪' in body  # Preserve the server report's limitations.
        assert len(posts) == 1 and posts[0]['body'] == body
        expect(report.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()

        page.get_by_role('button', name='返回智能咨询', exact=True).click()
        expect(page.get_by_role('dialog', name='离开当前工具？', exact=True)).to_have_count(0)
        expect(page.locator('#live-message')).to_be_enabled()
        dialog = workbench(page)
        dialog.get_by_role('tab', name=re.compile('已保存文书与分析')).click()
        expect(dialog.locator('.version-body-text')).to_have_text(body)
        page.keyboard.press('Escape')

        page.reload()
        page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        dialog = workbench(page)
        dialog.get_by_role('tab', name=re.compile('已保存文书与分析')).click()
        expect(dialog.locator('.version-body-text')).to_have_text(body)
        assert len(version_state(context, sid)['versions']) == 1
        assert not errors
    finally:
        context.close()


def test_negotiation_save_conflict_is_visible_and_preserves_edited_report(saving_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    page = context.new_page()
    try:
        sid, tool, report = owned_report(page, context)
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith('/workbench/versions')) as saved:
            report.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert saved.value.status == 200
        original = version_state(context, sid)['versions']
        assert len(original) == 1
        edited = '保存冲突后仍须保留的人工修改消息。'
        editor = report.get_by_role('textbox', name='可编辑沟通消息', exact=True)
        editor.fill(edited)

        def conflict(route):
            if route.request.method == 'POST':
                route.fulfill(status=409, content_type='application/json',
                              body='{"detail":{"code":"consultation_conflict","message":"revision changed"}}')
            else:
                route.continue_()

        page.route('**/api/sessions/*/workbench/versions', conflict)
        report.get_by_role('button', name='保存到本咨询', exact=True).click()
        expect(tool.get_by_role('alert')).to_contain_text(re.compile('冲突|已更新|已被修改'))
        expect(editor).to_have_value(edited)
        expect(report).to_be_visible()
        assert version_state(context, sid)['versions'] == original
        page.get_by_role('button', name='返回智能咨询', exact=True).click()
        expect(page.get_by_role('dialog', name='离开当前工具？', exact=True)).to_be_visible()
    finally:
        context.close()


def test_ai_document_save_reload_restore_and_edit_preserves_ai_provenance(document_saving_server, browser):
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        start_case(page)
        sid = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions'][0]['session_id']
        region = open_tool(page, '文书起草')
        region.get_by_role('radio', name='向对方交涉', exact=True).click()
        region.locator('#draft-facts').fill('已付款299元，尚未收到商品。')
        region.locator('#draft-request').fill('请核对订单和款项。')
        with page.expect_response(lambda response: response.url.endswith('/api/tools/documents/generate')) as generated:
            region.get_by_role('button', name='AI 智能起草', exact=True).click()
        assert generated.value.status == 200
        assert generated.value.json()['provider_id'] == 'qwen'
        original_draft = region.locator('#doc-edit-body').input_value()
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith('/workbench/versions')) as saved:
            region.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert saved.value.status == 200
        first_state = version_state(context, sid)
        assert len(first_state['versions']) == 1
        stored = first_state['versions'][0]['body']
        assert original_draft in stored
        assert 'AI' in stored and 'browser-draft-fixture' in stored
        assert '免费固定模板' not in stored
        expect(region.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()

        page.reload()
        page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        dialog = workbench(page)
        dialog.get_by_role('tab', name=re.compile('已保存文书与分析')).click()
        expect(dialog.locator('.version-body-text')).to_have_text(stored)
        dialog.get_by_role('button', name='恢复编辑', exact=True).click()
        page.get_by_role('button', name='载入到起草工具', exact=True).click()
        editor = page.locator('#doc-edit-body')
        expect(editor).to_be_visible()
        assert stored in editor.input_value()
        editor.fill(editor.input_value() + '\n已人工核对后补充：请提供真实处理进度。')
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith('/workbench/versions')) as resaved:
            page.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert resaved.value.status == 200
        versions = version_state(context, sid)['versions']
        assert len(versions) == 2
        assert stored in versions[-1]['body']
        assert 'AI' in versions[-1]['body'] and 'browser-draft-fixture' in versions[-1]['body']
        assert '免费固定模板' not in versions[-1]['body']
        expect(page.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()
        assert not errors
    finally:
        context.close()


def _open_saved_case_skill(page, title, region_name):
    page.get_by_role('button', name='技能中心', exact=True).filter(visible=True).click()
    skills = page.get_by_role('region', name='技能中心', exact=True)
    skills.locator('.skill-card').filter(has=page.get_by_role('heading', name=title, exact=True)).click()
    tool = page.get_by_role('region', name=region_name, exact=True)
    expect(tool).to_be_visible()
    return tool


def test_regenerated_crosscheck_on_identical_inputs_saves_distinct_report(
    saving_server, crosscheck_qwen, browser,
):
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    page = context.new_page()
    try:
        start_case(page)
        sid = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions'][0]['session_id']
        tool = _open_saved_case_skill(page, '多材料交叉核对', '多材料交叉核对工具')
        for index, source in enumerate(CROSSCHECK_SOURCES, 1):
            tool.get_by_label(f'第 {index} 份材料名称', exact=True).fill(source['name'])
            tool.get_by_label(f'第 {index} 份材料正文', exact=True).fill(source['text'])
        with page.expect_response(lambda response: response.url.endswith('/api/tools/materials/crosscheck')) as first:
            tool.get_by_role('button', name='开始交叉核对', exact=True).click()
        assert first.value.status == 200
        report = tool.get_by_role('region', name='交叉核对报告', exact=True)
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith(f'/sessions/{sid}/workbench/versions')) as saved:
            report.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert saved.value.status == 200
        body_a = version_state(context, sid)['versions'][0]['body']

        # A second valid generated response differs only in its safe summary.
        # Keep all source locators, quotes, amounts and notices unchanged.
        response_b = first.value.json()
        response_b['summary'] += ' 本轮补充梳理：请继续核对原始材料中的差异。'

        def second_report(route):
            route.fulfill(status=200, content_type='application/json',
                          body=json.dumps(response_b, ensure_ascii=False))

        page.route('**/api/tools/materials/crosscheck', second_report)
        tool.get_by_role('button', name='开始交叉核对', exact=True).click()
        expect(report).to_contain_text('本轮补充梳理')
        expect(report.get_by_role('button', name='保存到本咨询', exact=True)).to_be_enabled()
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith(f'/sessions/{sid}/workbench/versions')) as resaved:
            report.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert resaved.value.status == 200
        versions = version_state(context, sid)['versions']
        assert len(versions) == 2
        assert versions[0]['body'] == body_a and versions[1]['body'] != body_a
        assert response_b['summary'] in versions[1]['body']
        assert response_b['notice'] in versions[1]['body']
        assert all(source['text'] in versions[1]['body'] for source in CROSSCHECK_SOURCES)
        expect(report.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()
        page.get_by_role('button', name='返回智能咨询', exact=True).click()
        expect(page.get_by_role('dialog', name='离开当前工具？', exact=True)).to_have_count(0)
    finally:
        context.close()


@pytest.mark.parametrize('kind', ['material', 'crosscheck', 'comparison'])
def test_material_and_comparison_reports_save_complete_to_original_case_once(
    saving_server, crosscheck_qwen, browser, kind,
):
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    page = context.new_page()
    errors, posts = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda request: posts.append(request.post_data_json)
            if request.method == 'POST' and request.url.endswith('/workbench/versions') else None)
    try:
        start_case(page)
        sid = context.request.get(local.BASE_URL + '/api/sessions').json()['sessions'][0]['session_id']
        if kind == 'material':
            tool = open_tool(page, '材料审阅')
            tool.get_by_label('材料全文内容', exact=True).fill(MATERIAL_TEXT)
            endpoint, submit, report_name = '/api/tools/materials/analyze', '开始材料审阅', 'AI材料审阅分析报告'
            fragments = ['押金约定与交接沟通记录', '必须扣500元，否则押金不退', '扣款理由和依据尚待说明']
        elif kind == 'crosscheck':
            tool = _open_saved_case_skill(page, '多材料交叉核对', '多材料交叉核对工具')
            for index, source in enumerate(CROSSCHECK_SOURCES, 1):
                tool.get_by_label(f'第 {index} 份材料名称', exact=True).fill(source['name'])
                tool.get_by_label(f'第 {index} 份材料正文', exact=True).fill(source['text'])
            endpoint, submit, report_name = '/api/tools/materials/crosscheck', '开始交叉核对', '交叉核对报告'
            fragments = [source['text'] for source in CROSSCHECK_SOURCES] + ['不能直接认定欠付或退款余额']
        else:
            tool = _open_saved_case_skill(page, '文书版本对比', '文书版本对比工具')
            tool.locator('#compare-before-name').fill('原合同')
            tool.locator('#compare-after-name').fill('修改合同')
            tool.locator('#compare-before-text').fill(OLD)
            tool.locator('#compare-after-text').fill(NEW)
            endpoint, submit, report_name = '/api/tools/documents/compare', '开始对比', '文书版本对比结果'
            fragments = ['原合同', '修改合同', '押金2000元', '押金3000元', '7日内退还', '10日内退还', '删除条款', '新增条款']
        with page.expect_response(lambda response: response.url.endswith(endpoint)) as generated:
            tool.get_by_role('button', name=submit, exact=True).click()
        assert generated.value.status == 200
        report = tool.get_by_role('region', name=report_name, exact=True)
        expect(report).to_be_visible()
        if kind == 'material':
            # Both results coexist on identical input; they are separate reports,
            # not duplicate submissions of the same generated output.
            with page.expect_response(lambda response: response.url.endswith('/api/tools/contracts/analyze')) as contract_generated:
                tool.get_by_role('button', name='合同风险审查', exact=True).click()
            assert contract_generated.value.status == 200
            contract_report = tool.get_by_role('region', name='AI合同风险审查结果', exact=True)
            expect(contract_report).to_be_visible()
            expect(report).to_be_visible()
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and response.url.endswith(f'/sessions/{sid}/workbench/versions')) as saved:
            report.get_by_role('button', name='保存到本咨询', exact=True).click()
        assert saved.value.status == 200
        versions = version_state(context, sid)['versions']
        assert len(versions) == 1 and len(posts) == 1
        body = versions[0]['body']
        assert posts[0]['body'] == body
        assert all(fragment in body for fragment in fragments)
        assert generated.value.json()['notice'] in body
        expect(report.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()
        if kind == 'material':
            # Saving the material report must not mark its still-unsaved sibling clean.
            page.get_by_role('button', name='返回智能咨询', exact=True).click()
            leave = page.get_by_role('dialog', name='离开当前工具？', exact=True)
            expect(leave).to_be_visible()
            leave.get_by_role('button', name='取消并去保存', exact=True).click()
            expect(contract_report).to_be_visible()
            with page.expect_response(lambda response: response.request.method == 'POST'
                                      and response.url.endswith(f'/sessions/{sid}/workbench/versions')) as contract_saved:
                contract_report.get_by_role('button', name='保存到本咨询', exact=True).click()
            assert contract_saved.value.status == 200
            both = version_state(context, sid)['versions']
            assert len(both) == 2 and len(posts) == 2
            assert both[0]['title'] != both[1]['title'] and both[0]['body'] != both[1]['body']
            assert '必须扣500元，否则押金不退' in both[1]['body']
            assert contract_generated.value.json()['notice'] in both[1]['body']
            expect(report.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()
            expect(contract_report.get_by_role('button', name=re.compile('已保存|保存到本咨询'))).to_be_disabled()
        page.get_by_role('button', name='返回智能咨询', exact=True).click()
        expect(page.get_by_role('dialog', name='离开当前工具？', exact=True)).to_have_count(0)
        expect(page.locator('#live-message')).to_be_enabled()
        dialog = workbench(page)
        dialog.get_by_role('tab', name=re.compile('已保存文书与分析')).click()
        expect(dialog.locator('.version-body-text')).to_have_text(body)
        assert len(version_state(context, sid)['versions']) == (2 if kind == 'material' else 1)
        assert not errors
    finally:
        context.close()
