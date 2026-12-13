"""Acceptance of free-form short replies and current-question composer context."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v2_production_ui import (
    local, public, vue_entry, browser, playwright, local_full_test_server, public_beta_server,
)
from app.agent.errors import ProviderOutputError
from app.providers.fake import FakeProvider


def send(page,text,count):
    field=page.locator('#live-message');expect(field).to_be_enabled();field.fill(text)
    page.locator('#live-composer button[type=submit]').click()
    expect(page.locator('.live-turn')).to_have_count(count,timeout=15000)
    expect(field).to_be_enabled();expect(field).to_have_value('')


def current_question(page,question):
    page.wait_for_function("""question => {
      const field=document.querySelector('#live-message');
      const dock=document.querySelector('#live-composer-dock');
      return (field?.placeholder||'').includes(question)||(dock?.innerText||'').includes(question);
    }""",arg=question)


@pytest.mark.parametrize('width,height',[(1440,1000),(390,844),(324,700)])
def test_short_replies_follow_current_question_without_rewriting_draft(local_full_test_server,browser,width,height):
    context=browser.new_context(viewport={'width':width,'height':height});page=context.new_page();posts=[];errors=[]
    page.on('request',lambda r:posts.append(r.url) if r.method=='POST' and '/api/consult/stream' in r.url else None)
    page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        page.goto(local.BASE_URL);send(page,'房东不退押金，没理由，合同没写可以扣。',1)
        current_question(page,'押金总额是多少元？')
        field=page.locator('#live-message');field.fill('我也可以继续描述其他事实，不需要固定格式。')
        expect(field).to_have_value('我也可以继续描述其他事实，不需要固定格式。')
        assert len(posts)==1
        # 同时追问两项金额时，裸数字不瞎猜归属；明确标注押金总额后先给出有条件方案，不再逐项卡住追问。
        send(page,'2000',2)
        expect(page.locator('.live-response')).to_have_count(2,timeout=15000)
        expect(page.locator('.live-response').last).to_have_attribute('data-status','need_more_facts')
        expect(page.locator('.live-response').last).to_contain_text('这条回答可能对应多个问题')
        send(page,'押金总额：2000元',3)
        expect(page.locator('.live-response')).to_have_count(3,timeout=15000)
        expect(page.locator('.live-response').last).to_have_attribute('data-status','ready')
        expect(page.locator('#live-pending-question-dock')).to_have_count(0)
        send(page,'500元',4)
        expect(page.locator('.live-response').last).to_have_attribute('data-status','ready')
        dock=page.locator('#live-composer-dock')
        assert '房东准备扣减或拒绝返还多少元？' not in (dock.inner_text()+(field.get_attribute('placeholder') or ''))
        assert len(posts)==4
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        output=Path('.tmp/consultation-quality-browser');output.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(output/f'short-replies-{width}.png'))
        page.get_by_role('button',name='新咨询',exact=True).click()
        expect(page.locator('.live-turn')).to_have_count(0)
        assert '押金总额' not in (field.get_attribute('placeholder') or '')
        assert not errors
    finally:context.close()


def test_boolean_answer_clears_pending_contract_question(local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        page.goto(local.BASE_URL);send(page,'押金2000元，房东扣500元，没理由。',1)
        current_question(page,'租赁合同是否明确约定了这种扣减情形？')
        send(page,'没有',2)
        expect(page.locator('.live-response').last).to_have_attribute('data-status','ready')
        expect(page.locator('#live-pending-question-dock')).to_have_count(0)
    finally:context.close()


def test_emergency_topic_does_not_keep_old_formal_question(local_full_test_server,browser):
    context=browser.new_context();page=context.new_page()
    try:
        page.goto(local.BASE_URL);send(page,'房东不退押金',1)
        current_question(page,'押金总额是多少元？')
        send(page,'另外一件事，有人正在打我，我现在很危险',2)
        expect(page.locator('.live-response').last).to_have_attribute('data-turn-kind','emergency_guidance')
        field=page.locator('#live-message');dock=page.locator('#live-composer-dock')
        assert '押金总额' not in (dock.inner_text()+(field.get_attribute('placeholder') or ''))
    finally:context.close()


def test_invalid_composition_keeps_facts_and_usable_rule_plan(monkeypatch,local_full_test_server,browser):
    async def fail(self,*args,**kwargs):raise ProviderOutputError()
    monkeypatch.setattr(FakeProvider,'compose_grounded_answer',fail)
    context=browser.new_context();page=context.new_page()
    try:
        page.goto(local.BASE_URL)
        send(page,'押金2000元，房东扣500元，没理由，合同没有约定扣款。',1)
        response=page.locator('.live-response').last
        expect(response.locator('.live-degraded')).to_be_visible()
        expect(response.locator('.live-degraded')).to_contain_text(re.compile('规则|参考'))
        expect(response.locator('.live-degraded')).to_contain_text(re.compile('未|失败|暂'))
        expect(page.locator('.plan-document-box')).to_be_visible()
        expect(page.locator('#live-message')).to_be_enabled()
        with page.expect_response(lambda r:'/api/sessions/' in r.url and r.request.method=='GET') as opened:
            page.locator('.live-history-item .live-history-open').first.click()
        detail=opened.value.json()
        assert detail['turns'][-1]['response']['provider_error_code']=='provider_invalid_output'
        facts=local_full_test_server.state.session_store.require_session(detail['session']['session_id']).facts
        assert facts['deposit_amount']==2000 and facts['withheld_amount']==500
    finally:context.close()


@pytest.mark.parametrize('width,height', [(1440, 1000), (390, 844)])
def test_changed_refund_goal_reaches_rendered_followup(local_full_test_server,browser,width,height):
    context=browser.new_context(viewport={'width':width,'height':height})
    page=context.new_page();errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    try:
        page.goto(local.BASE_URL)
        send(page,'商家发错货了，我希望补发正确商品。',1)
        send(page,'我不要补发了，现在只想退款。',2)
        response=page.locator('.live-response').last
        expect(response).to_contain_text('按你当前明确表达的退款诉求')
        expect(response).not_to_contain_text('补发正确商品作为首要诉求')
        expect(response).not_to_contain_text('不必先改成退款')
        expect(response).to_contain_text('退款要求')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.reload()
        if width <= 900:
            page.get_by_role('button',name='查看历史咨询记录').click()
            page.get_by_role('dialog').locator('.live-history-open').first.click()
        else:
            page.locator('.live-sidebar .live-history-open').first.click()
        expect(page.locator('.live-response').last).to_contain_text('按你当前明确表达的退款诉求')
        assert not errors
    finally:context.close()
