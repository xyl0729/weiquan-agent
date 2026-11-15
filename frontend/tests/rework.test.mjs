import assert from 'node:assert/strict';
import { after, before, describe, it, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp, h } from 'vue';
import { renderToString } from 'vue/server-renderer';
import { deduplicatePlanSummary } from '../src/utils/format.ts';

describe('deduplicatePlanSummary', () => {
  it('returns empty string for null or empty input', () => {
    assert.equal(deduplicatePlanSummary(null), '');
    assert.equal(deduplicatePlanSummary('   '), '');
    assert.equal(deduplicatePlanSummary(undefined), '');
  });

  it('removes summary if identical to verdict.label or verdict.key_point', () => {
    const verdict = {
      label: '当前扣减理由和合同依据不足',
      key_point: '当前材料未显示合同约定的扣减情形，房东也未说明正当理由。',
    };
    assert.equal(deduplicatePlanSummary('当前扣减理由和合同依据不足', verdict), '');
    assert.equal(deduplicatePlanSummary('当前材料未显示合同约定的扣减情形，房东也未说明正当理由。', verdict), '');
  });

  it('deduplicates degraded rule summary template completely if already expressed by label and key_point', () => {
    const verdict = {
      label: '当前扣减理由和合同依据不足',
      key_point: '当前材料未显示合同约定的扣减情形，房东也未说明正当理由。',
    };
    const summary = '依据当前已确认事实，规则结果为“当前扣减理由和合同依据不足”。当前材料未显示合同约定的扣减情形，房东也未说明正当理由。';
    assert.equal(deduplicatePlanSummary(summary, verdict), '');
  });

  it('preserves genuinely novel model advice when summary extends the template', () => {
    const verdict = {
      label: '当前扣减理由和合同依据不足',
      key_point: '当前材料未显示合同约定的扣减情形，房东也未说明正当理由。',
    };
    const summary = '依据当前已确认事实，规则结果为“当前扣减理由和合同依据不足”。当前材料未显示合同约定的扣减情形，房东也未说明正当理由。建议优先发送书面函件催告退还。';
    const result = deduplicatePlanSummary(summary, verdict);
    assert.equal(result, '建议优先发送书面函件催告退还。');
  });

  it('keeps genuine independent model summary unchanged', () => {
    const verdict = {
      label: '当前扣减理由和合同依据不足',
      key_point: '当前材料未显示合同约定的扣减情形，房东也未说明正当理由。',
    };
    const summary = '房东擅自扣留押金属于违约行为，建议根据租赁合同约定主张全额返还。';
    assert.equal(deduplicatePlanSummary(summary, verdict), summary);
  });
});

let server;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
});
after(async () => {
  await server?.close();
});

test('PlanDocument displays a complete legal core once without dropping surrounding conditions', async () => {
  const { default: PlanDocument } = await server.ssrLoadModule('/src/components/business/PlanDocument.vue');
  const keyPoint = '若未提示说明致未注意或理解，可主张条款不成为合同内容。';
  const summary = '先核对合同。' + keyPoint + '本案是否满足前提仍未知。';
  const html = await renderToString(createSSRApp(PlanDocument, {
    turnId: 'once', verdict: { code: 'review', label: '核对条款', status: 'ready', rule_ids: [], key_point: keyPoint }, summary,
  }));
  assert.equal(html.split(keyPoint).length - 1, 1);
  assert.ok(html.includes(summary));
});

test('DegradedBanner displays concise copy without busy or stiff wording', async () => {
  const { default: DegradedBanner } = await server.ssrLoadModule('/src/components/business/DegradedBanner.vue');
  const html = await renderToString(createSSRApp(DegradedBanner));
  assert.match(html, /模型这次没有完整生成，以下为本地整理的基础建议/);
  assert.match(html, /本地整理的基础建议/);
  assert.doesNotMatch(html, /生成成功|AI成功/);
  assert.doesNotMatch(html, /暂时繁忙/);
  assert.doesNotMatch(html, /文字比较生硬/);
});

test('QuestionPrompt supports answered state with neutral styling and jump anchor', async () => {
  const { default: QuestionPrompt } = await server.ssrLoadModule('/src/components/business/QuestionPrompt.vue');
  
  // Unanswered / pending question
  const pendingHtml = await renderToString(createSSRApp(QuestionPrompt, {
    question: '押金总额是多少元？',
    isAnswered: false,
  }));
  assert.match(pendingHtml, /data-answered="false"/);
  assert.match(pendingHtml, /还需确认/);
  assert.match(pendingHtml, /直接在下面的输入框回答就行/);

  // Answered question
  const answeredHtml = await renderToString(createSSRApp(QuestionPrompt, {
    question: '押金总额是多少元？',
    isAnswered: true,
  }));
  assert.match(answeredHtml, /data-answered="true"/);
  assert.match(answeredHtml, /is-answered/);
  assert.doesNotMatch(answeredHtml, /直接在下面的输入框回答就行/);
  assert.match(answeredHtml, /jump-to-latest/);
});

test('PlanDocument applies deduplication to degraded summary', async () => {
  const { default: PlanDocument } = await server.ssrLoadModule('/src/components/business/PlanDocument.vue');
  const verdict = {
    code: 'deduction_lacks_stated_basis',
    label: '当前扣减理由和合同依据不足',
    status: 'ready',
    rule_ids: ['no_reason_outside_contract'],
    key_point: '当前材料未显示合同约定的扣减情形，房东也未说明正当理由。',
  };
  const summary = '依据当前已确认事实，规则结果为“当前扣减理由和合同依据不足”。当前材料未显示合同约定的扣减情形，房东也未说明正当理由。';

  const html = await renderToString(createSSRApp(PlanDocument, {
    turnId: 'test-degraded',
    verdict,
    summary,
  }));

  // Verdict title and key_point are rendered
  assert.match(html, /当前扣减理由和合同依据不足/);
  assert.match(html, /当前材料未显示合同约定的扣减情形，房东也未说明正当理由。/);
  // But redundant summary text should be deduplicated away
  assert.doesNotMatch(html, /verdict-summary-text/);
});

test('CaseView passes isAnswered state to historic assistant turns and retains latest response emphasis', async () => {
  const { default: CaseView } = await server.ssrLoadModule('/src/views/CaseView.vue');
  const html = await renderToString(createSSRApp(CaseView)); // default is deposit multi-turn thread

  // Historic answered prompt in turn 0 should be marked as answered
  assert.match(html, /data-answered="true"/);
  // Also contains jump to latest button
  assert.match(html, /jump-to-latest/);
});

test('ScenarioGrid renders 9 starters with categories and mobile expand toggle', async () => {
  const { default: ScenarioGrid } = await server.ssrLoadModule('/src/components/business/ScenarioGrid.vue');
  const html = await renderToString(createSSRApp(ScenarioGrid));

  const starterKeys = [
    'deposit', 'renovation', 'return', 'counterfeit',
    'prepaid', 'autorenew', 'training', 'overtime', 'smallclaim'
  ];
  for (const key of starterKeys) {
    assert.match(html, new RegExp(`data-starter="${key}"`));
  }
  // Contains mobile toggle
  assert.match(html, /scenario-toggle-btn/);
});

test('Composer case variant separates input rows from action toolbar', async () => {
  const { default: Composer } = await server.ssrLoadModule('/src/components/business/Composer.vue');
  const html = await renderToString(createSSRApp(Composer, {
    variant: 'case',
    modelValue: '我已经发了催款通知',
  }));

  // Textarea should have rows="2"
  assert.match(html, /rows="2"/);
  assert.match(html, /case-textarea-wrap/);
  // Action toolbar row is separated
  assert.match(html, /case-toolbar-row/);
  assert.match(html, /case-toolbar-left/);
  assert.match(html, /case-toolbar-right/);
  // Preserves essential ids
  assert.match(html, /id="case-message"/);
  assert.match(html, /id="case-character-count"/);
  assert.match(html, /id="case-send"/);
});

test('CaseSummaryPanel uses simplified field names without awkward single-character wrap', async () => {
  const { default: CaseSummaryPanel } = await server.ssrLoadModule('/src/components/business/CaseSummaryPanel.vue');
  const { fixtures } = await server.ssrLoadModule('/src/preview/fixtures/index.ts');
  const html = await renderToString(createSSRApp(CaseSummaryPanel, {
    consultResponse: fixtures.initialPlan.response,
  }));

  // Uses simplified 4-char name "约定可扣", avoiding "合同约定可扣" wrap
  assert.match(html, /约定可扣/);
  assert.doesNotMatch(html, /合同约定可扣/);
  assert.match(html, /class="dl-dt"/);
});
