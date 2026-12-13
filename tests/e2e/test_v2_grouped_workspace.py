"""Independent acceptance for grouped navigation and explicit material reuse."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from tests.e2e.test_v2_ai_material_review import analysis_qwen
from tests.e2e.test_v2_negotiation import negotiation_qwen


def test_desktop_navigation_groups_tools_and_keeps_skills(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        page.goto(local.BASE_URL);expect(page.locator('#live-message')).to_be_enabled()
        nav=page.get_by_role('navigation',name='功能导航',exact=True)
        expect(nav.get_by_role('button')).to_have_count(6)
        for name in ['智能咨询','材料分析','沟通助手','文书起草','法规查询','技能中心']:
            expect(nav.get_by_role('button',name=name,exact=True)).to_be_visible()
        expect(nav.get_by_role('button',name='文书版本对比',exact=True)).to_have_count(0)
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        expect(page.get_by_role('region',name='协商沟通准备',exact=True)).to_be_visible()
        nav.get_by_role('button',name='技能中心',exact=True).click()
        expect(page.get_by_role('region',name='技能中心',exact=True).locator('.skill-card')).to_have_count(11)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    finally:context.close()


def ready(page):
    page.goto(local.BASE_URL);expect(page.locator('#live-message')).to_be_enabled()
    return page.get_by_role('navigation',name='功能导航',exact=True)


def leave(page):
    dialog=page.get_by_role('dialog',name='离开当前工具？',exact=True)
    expect(dialog).to_be_visible();dialog.get_by_role('button',name='确认离开',exact=True).click()
    expect(dialog).to_have_count(0)


def reused(page):
    button=page.get_by_role('button',name='沿用上次材料',exact=True)
    expect(button).to_be_visible();button.click()


def select_group(page,name):
    entry=page.get_by_role('navigation',name='功能导航',exact=True).get_by_role('button',name=name,exact=True).filter(visible=True)
    if entry.count():entry.click()
    else:
        if not page.get_by_role('region',name='独立法律工具工作区',exact=True).count():
            page.get_by_role('button',name='打开独立法律工具',exact=True).click()
        page.get_by_role('tab',name='切换到'+name,exact=True).click()


@pytest.mark.parametrize('width,height',[(1440,1000),(390,844),(324,700)])
def test_grouped_navigation_and_version_comparison_remain_accessible_on_small_screens(local_full_test_server,browser,width,height):
    context=browser.new_context(viewport={'width':width,'height':height});page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        ready(page)
        select_group(page,'材料分析');expect(page.locator('#material-paste-input')).to_be_visible()
        select_group(page,'沟通助手');expect(page.get_by_role('region',name='协商沟通准备',exact=True)).to_be_visible()
        select_group(page,'文书起草');expect(page.locator('#draft-facts')).to_be_visible()
        workspace=page.get_by_role('region',name='独立法律工具工作区',exact=True)
        comparison=workspace.get_by_role('tab',name=re.compile('文书版本对比|版本对比'))
        if comparison.count():comparison.click()
        else:workspace.get_by_role('button',name=re.compile('文书版本对比|版本对比')).click()
        expect(page.get_by_role('region',name='文书版本对比工具',exact=True)).to_be_visible()
        select_group(page,'技能中心')
        expect(page.get_by_role('region',name='技能中心',exact=True).locator('.skill-card')).to_have_count(11)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        out=Path('.tmp/workspace-grouped-browser');out.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(out/f'groups-{width}.png'))
        assert not errors
    finally:context.close()


def test_all_eleven_skill_cards_reach_their_group_without_model_calls(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page();posts=[]
    page.on('request',lambda r:posts.append(r.url) if r.method=='POST' else None)
    try:
        nav=ready(page)
        groups={
            '多材料交叉核对':'材料分析','材料审阅':'材料分析','合同约定审查':'材料分析',
            '事件时间线':'材料分析','争议焦点提炼':'材料分析','证据缺口检查':'材料分析',
            '对方答复分析':'沟通助手','协商沟通准备':'沟通助手',
            '文书起草':'文书起草','文书版本对比':'文书起草','法规查询':'法规查询',
        }
        for title,group in groups.items():
            nav.get_by_role('button',name='技能中心',exact=True).click()
            skills=page.get_by_role('region',name='技能中心',exact=True)
            expect(skills.locator('.skill-card')).to_have_count(11)
            skills.locator('.skill-card').filter(has=page.get_by_role('heading',name=title,exact=True)).click()
            expect(skills).to_have_count(0)
            expect(nav.get_by_role('button',name=group,exact=True)).to_have_class(re.compile('is-active'))
        assert not [url for url in posts if '/analyze' in url or '/generate' in url or '/crosscheck' in url]
    finally:context.close()


def test_raw_material_reuse_reaches_message_and_document_without_auto_analysis(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page();posts=[]
    page.on('request',lambda r:posts.append(r.url) if r.method=='POST' else None)
    raw='我只想问进度。\n对方还没有答复，也没有约定金额。'
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill(raw)
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        expect(tool.locator('.material-card textarea').first).to_have_value('')
        reused(page)
        assert raw in tool.locator('.material-card textarea').first.input_value()
        expect(tool.locator('textarea').last).to_have_value('')
        nav.get_by_role('button',name='文书起草',exact=True).click();leave(page)
        expect(page.locator('#draft-facts')).to_have_value('');reused(page)
        assert raw in page.locator('#draft-facts').input_value()
        expect(page.locator('#draft-request')).to_have_value('')
        assert not [url for url in posts if '/analyze' in url or '/generate' in url or '/crosscheck' in url]
    finally:context.close()


def test_cancel_leaving_preserves_current_input_and_does_not_switch(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('尚未保存的原始材料。')
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        dialog=page.get_by_role('dialog',name='离开当前工具？',exact=True)
        expect(dialog).to_be_visible();dialog.get_by_role('button',name='取消并去保存',exact=True).click()
        expect(page.locator('#material-paste-input')).to_have_value('尚未保存的原始材料。')
        expect(nav.get_by_role('button',name='材料分析',exact=True)).to_have_class(re.compile('is-active'))
    finally:context.close()


def test_replacing_existing_target_can_cancel_then_confirm(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('上次原始材料。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        editor=tool.locator('.material-card textarea').first;editor.fill('我正在编辑的另一份材料。')
        reused(page)
        dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
        dialog.get_by_role('button',name='取消',exact=True).click()
        expect(editor).to_have_value('我正在编辑的另一份材料。')
        reused(page);dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
        dialog.get_by_role('button',name=re.compile('确认|替换')).last.click()
        expect(dialog).to_have_count(0)
        assert '上次原始材料。' in editor.input_value()
    finally:context.close()


def test_new_consultation_without_session_id_discards_shared_materials(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('旧咨询的私密经过。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_be_visible()
        page.get_by_role('button',name='新咨询',exact=True).click()
        expect(page.locator('#live-message')).to_be_visible()
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
        expect(page.get_by_role('region',name='协商沟通准备',exact=True).locator('.material-card textarea').first).to_have_value('')
    finally:context.close()


def test_document_reuse_rejects_over_limit_without_truncation(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('甲'*4001)
        nav.get_by_role('button',name='文书起草',exact=True).click();leave(page)
        reuse=page.get_by_role('button',name='沿用上次材料',exact=True)
        expect(reuse).to_be_visible()
        if reuse.is_enabled():reuse.click()
        expect(page.locator('#draft-facts')).to_have_value('')
        expect(page.get_by_role('region',name='独立法律工具工作区',exact=True)).to_contain_text(re.compile('4000|4,000'))
    finally:context.close()


def test_new_consultation_after_confirmed_dirty_leave_also_discards_cache(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('这份材料不属于新的咨询。')
        page.get_by_role('button',name='新咨询',exact=True).click();leave(page)
        expect(page.locator('#live-message')).to_be_visible()
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
    finally:context.close()


def test_shared_material_is_not_persisted_to_browser_storage(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    private='原文ONLY-IN-CURRENT-MEMORY，不应写入浏览器存储。'
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill(private)
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page);reused(page)
        assert private not in page.evaluate('JSON.stringify([Object.entries(localStorage),Object.entries(sessionStorage)])')
        page.reload()
        nav=page.get_by_role('navigation',name='功能导航',exact=True)
        expect(nav.get_by_role('button',name='沟通助手',exact=True)).to_be_visible()
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        expect(tool).to_be_visible()
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
        expect(tool.locator('.material-card textarea').first).to_have_value('')
    finally:context.close()


def test_changing_case_drops_old_shared_raw_inputs(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        texts=['房东不退押金2000元，想知道怎么办。','公司拖欠工资5000元，想核对处理步骤。']
        for text in texts:
            assert context.request.post(local.BASE_URL+'/api/consult',data={'message':text,'attachment_ids':[]}).status==200
        nav=ready(page)
        entries=page.locator('.live-history-item .live-history-open');expect(entries).to_have_count(2)
        entries.nth(0).click();expect(page.locator('#thread')).to_contain_text(texts[1])
        nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('只属于第一个案件的细节。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_be_visible()
        entries.nth(1).click();expect(page.locator('#thread')).to_contain_text(texts[0])
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
        expect(page.get_by_role('region',name='协商沟通准备',exact=True).locator('.material-card textarea').first).to_have_value('')
    finally:context.close()


def test_switching_account_drops_shared_materials(public_beta_server,browser):
    from tests.e2e.test_v2_legal_tools import prepare_private_tool_accounts,switch_tool_account
    application,_=public_beta_server
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        emails=prepare_private_tool_accounts(context,application,'grouped-workspace')
        page.goto(public.BASE_URL);expect(page.get_by_role('button',name='退出账户',exact=True)).to_be_visible()
        nav=page.get_by_role('navigation',name='功能导航',exact=True)
        nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('ACCOUNT-A-PRIVATE-RAW-SOURCE')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_be_visible()
        switch_tool_account(page,emails[1])
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
        assert 'ACCOUNT-A-PRIVATE-RAW-SOURCE' not in page.locator('body').inner_text()
    finally:context.close()


def test_explicitly_clearing_reused_materials_does_not_resurrect_old_cache(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('用户随后决定清掉的材料。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page);reused(page)
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        tool.get_by_role('button',name='清空当前输入',exact=True).click()
        dialog=page.get_by_role('dialog',name='清空当前输入',exact=True)
        expect(dialog).to_be_visible();dialog.get_by_role('button',name='确认清空',exact=True).click()
        expect(dialog).to_have_count(0)
        nav.get_by_role('button',name='文书起草',exact=True).click()
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
        expect(page.locator('#draft-facts')).to_have_value('')
    finally:context.close()


def test_multisource_reuse_preserves_order_and_requires_new_opponent_selection(analysis_qwen,local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page();posts=[]
    page.on('request',lambda r:posts.append(r.url) if r.method=='POST' else None)
    sources=[('我的原话','我先问一下进度。\n\n原文仍有空行。'),('对方邮件','对方说需要进一步核对，请等待联系。')]
    try:
        nav=ready(page);nav.get_by_role('button',name='技能中心',exact=True).click()
        skills=page.get_by_role('region',name='技能中心',exact=True)
        skills.locator('.skill-card').filter(has=page.get_by_role('heading',name='对方答复分析',exact=True)).click()
        tool=page.get_by_role('region',name='对方答复分析',exact=True)
        for i,(name,text) in enumerate(sources):
            if i:tool.get_by_role('button',name='添加另一份材料',exact=False).click()
            card=tool.locator('.material-card').nth(i);card.locator('input').fill(name);card.locator('textarea').fill(text)
        tool.locator('.material-card').nth(1).get_by_role('button',name='设为对方回复',exact=True).click()
        tool.locator('textarea').last.fill('这份关注点不能变成另一项分析的事实。')
        expect(tool.get_by_role('button',name='开始分析对方答复',exact=True)).to_be_enabled()
        nav.get_by_role('button',name='技能中心',exact=True).click();leave(page)
        skills.locator('.skill-card').filter(has=page.get_by_role('heading',name='对方答复分析',exact=True)).click()
        reused(page)
        expect(tool.locator('.material-card')).to_have_count(2)
        for i,(name,text) in enumerate(sources):
            card=tool.locator('.material-card').nth(i)
            expect(card.locator('input')).to_have_value(name);expect(card.locator('textarea')).to_have_value(text)
        expect(tool.locator('textarea').last).to_have_value('')
        expect(tool.get_by_role('button',name='开始分析对方答复',exact=True)).to_be_disabled()
        assert not [url for url in posts if '/analyze' in url]
    finally:context.close()


def test_direct_group_tab_switch_can_reuse_newly_captured_materials(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='沟通助手',exact=True).click()
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        tool.locator('.material-card input').first.fill('用户提供的经过')
        tool.locator('.material-card textarea').first.fill('先整理交付记录，再询问未回复的原因。')
        workspace=page.get_by_role('region',name='独立法律工具工作区',exact=True)
        tab=workspace.get_by_role('tab',name=re.compile('对方答复|分析对方'))
        if tab.count():tab.click()
        else:workspace.get_by_role('button',name=re.compile('对方答复|分析对方')).click()
        leave(page)
        reply=page.get_by_role('region',name='对方答复分析',exact=True)
        expect(reply).to_be_visible();reused(page)
        expect(reply.locator('.material-card textarea').first).to_have_value('先整理交付记录，再询问未回复的原因。')
    finally:context.close()


def test_cancelling_new_consultation_preserves_existing_shared_copy(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('上次仍需沿用的原文。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        tool.locator('.material-card textarea').first.fill('当前没有保存的输入。')
        page.get_by_role('button',name='新咨询',exact=True).click()
        dialog=page.get_by_role('dialog',name='离开当前工具？',exact=True)
        expect(dialog).to_be_visible();dialog.get_by_role('button',name='取消并去保存',exact=True).click()
        expect(tool.locator('.material-card textarea').first).to_have_value('当前没有保存的输入。')
        reused(page);dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
        dialog.get_by_role('button',name='确认替换',exact=True).click()
        expect(tool.locator('.material-card textarea').first).to_have_value('上次仍需沿用的原文。')
    finally:context.close()


def test_reuse_is_disabled_during_inflight_analysis(negotiation_qwen,local_full_test_server,browser):
    from tests.test_practical_skills import SOURCES
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page();pending=[]
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('另一组未经分析的原始材料。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        for i,s in enumerate(SOURCES):
            if i:tool.get_by_role('button',name='添加另一份材料',exact=False).click()
            card=tool.locator('.material-card').nth(i);card.locator('input').fill(s['name']);card.locator('textarea').fill(s['text'])
        page.route('**/api/skills/analyze',lambda route:pending.append(route))
        tool.get_by_role('button',name='开始准备协商',exact=True).click()
        for _ in range(100):
            if pending:break
            page.wait_for_timeout(10)
        assert len(pending)==1
        reuse=tool.get_by_role('button',name='沿用上次材料',exact=True)
        # Both hiding the action and rendering it disabled prevent replacement in flight.
        if reuse.count():expect(reuse).to_be_disabled()
        else:expect(reuse).to_have_count(0)
    finally:context.close()


def test_bound_case_attachments_can_be_reused_without_reupload(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page();ids=[]
    bodies=['第一份确认原文，包含交付约定。','第二份确认原文，包含催告记录。']
    try:
        for i,text in enumerate(bodies):
            uploaded=context.request.post(local.BASE_URL+'/api/attachments',multipart={'file':{
                'name':f'grouped-{i}.pdf','mimeType':'application/pdf','buffer':local.ATTACHMENT_PATH.read_bytes()}})
            assert uploaded.status==200;aid=uploaded.json()['id'];ids.append(aid)
            assert context.request.patch(local.BASE_URL+f'/api/attachments/{aid}',data={'confirmed_text':text}).status==200
        consult=context.request.post(local.BASE_URL+'/api/consult',data={'message':local.FOLLOWUP_MESSAGE,'attachment_ids':ids})
        assert consult.status==200
        page.goto(local.BASE_URL);page.locator('.live-history-item .live-history-open').first.click()
        expect(page.locator('#thread')).to_contain_text(local.FOLLOWUP_MESSAGE)
        nav=page.get_by_role('navigation',name='功能导航',exact=True)
        nav.get_by_role('button',name='沟通助手',exact=True).click()
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        tool.get_by_role('tab',name='选择案件附件 (1–3份)',exact=True).click()
        expect(tool.get_by_role('checkbox')).to_have_count(2)
        for box in tool.get_by_role('checkbox').all():box.check()
        page.get_by_role('tab',name='对方答复分析',exact=True).click();leave(page);reused(page)
        target=page.get_by_role('region',name='对方答复分析',exact=True)
        if target.get_by_role('tab',name='选择案件附件 (1–3份)',exact=True).get_attribute('aria-selected')=='true':
            expect(target.get_by_role('checkbox')).to_have_count(2)
            for box in target.get_by_role('checkbox').all():expect(box).to_be_checked()
        else:
            expect(target.locator('.material-card')).to_have_count(2)
            for i,text in enumerate(bodies):expect(target.locator('.material-card textarea').nth(i)).to_have_value(text)
        assert '已指定为对方回复' not in target.inner_text()
    finally:context.close()


def test_leaving_document_draft_keeps_raw_facts_available_for_explicit_reuse(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    raw='我提供的原始经过。\n尚未核实责任和金额。'
    try:
        nav=ready(page);nav.get_by_role('button',name='文书起草',exact=True).click()
        page.locator('#draft-facts').fill(raw)
        page.locator('#draft-request').fill('这项诉求不能作为另一个工具的事实。')
        nav.get_by_role('button',name='材料分析',exact=True).click();leave(page);reused(page)
        expect(page.locator('#material-paste-input')).to_have_value(raw)
        assert '这项诉求不能作为另一个工具的事实。' not in page.locator('#material-paste-input').input_value()
    finally:context.close()


def test_three_sources_cannot_be_silently_dropped_when_reusing_into_two_version_comparison(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='沟通助手',exact=True).click()
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        for i in range(3):
            if i:tool.get_by_role('button',name='添加另一份材料',exact=False).click()
            card=tool.locator('.material-card').nth(i)
            card.locator('input').fill(f'来源{i+1}');card.locator('textarea').fill(f'第{i+1}份原文，不允许丢失。')
        nav.get_by_role('button',name='文书起草',exact=True).click();leave(page)
        page.get_by_role('tab',name='文书版本对比',exact=True).click();reused(page)
        comparison=page.get_by_role('region',name='文书版本对比工具',exact=True)
        expect(comparison.locator('#compare-before-text')).to_have_value('')
        expect(comparison.locator('#compare-after-text')).to_have_value('')
        expect(comparison).to_contain_text(re.compile('2|两|选择'))
    finally:context.close()


def test_single_source_replacement_clears_unrelated_old_comparison_version(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('本次唯一来源，尚无后版。')
        nav.get_by_role('button',name='文书起草',exact=True).click();leave(page)
        page.get_by_role('tab',name='文书版本对比',exact=True).click()
        comparison=page.get_by_role('region',name='文书版本对比工具',exact=True)
        comparison.locator('#compare-after-text').fill('不相关的旧后版，不应继续参与比较。')
        reused(page);page.get_by_role('dialog').get_by_role('button',name='确认替换',exact=True).click()
        expect(comparison.locator('#compare-before-text')).to_have_value('本次唯一来源，尚无后版。')
        expect(comparison.locator('#compare-after-text')).to_have_value('')
        expect(comparison.get_by_role('button',name='开始对比',exact=True)).to_be_disabled()
    finally:context.close()


def test_reuse_requires_confirmation_before_replacing_hidden_text_inputs(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('上次原始材料。')
        nav.get_by_role('button',name='沟通助手',exact=True).click();leave(page)
        tool=page.get_by_role('region',name='协商沟通准备',exact=True)
        tool.locator('.material-card textarea').first.fill('当前隐藏但还没保存的原文。')
        tool.get_by_role('tab',name='选择案件附件 (1–3份)',exact=True).click();reused(page)
        dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
        dialog.get_by_role('button',name='取消',exact=True).click()
        tool.get_by_role('tab',name='直接录入文本 (1–3份)',exact=True).click()
        expect(tool.locator('.material-card textarea').first).to_have_value('当前隐藏但还没保存的原文。')
    finally:context.close()


def test_unsupported_long_capture_does_not_offer_unrelated_older_materials(local_full_test_server,browser):
    context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
    try:
        nav=ready(page);nav.get_by_role('button',name='材料分析',exact=True).click()
        page.locator('#material-paste-input').fill('更早的材料，不能冒充最新双版本。')
        nav.get_by_role('button',name='文书起草',exact=True).click();leave(page)
        page.get_by_role('tab',name='文书版本对比',exact=True).click()
        comparison=page.get_by_role('region',name='文书版本对比工具',exact=True)
        comparison.locator('#compare-before-text').fill('甲'*7000)
        comparison.locator('#compare-after-text').fill('乙'*7000)
        nav.get_by_role('button',name='材料分析',exact=True).click();leave(page)
        expect(page.get_by_role('button',name='沿用上次材料',exact=True)).to_have_count(0)
        expect(page.locator('#material-paste-input')).to_have_value('')
    finally:context.close()
