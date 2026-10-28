import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
import { readFile } from 'node:fs/promises';

let server;
before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
});
after(async () => {
  await server?.close();
});

test('resolveActivePendingQuestion: only extracts when latest turn is fact_collection with exactly 1 question and need_more_facts', async () => {
  const { resolveActivePendingQuestion, resolveComposerPlaceholder } = await server.ssrLoadModule('/src/live/followupQuestion.ts');

  // Single question in latest turn
  const singleTurn = [
    {
      turn_id: 't1',
      user_message: '房东不退押金',
      response: {
        turn_id: 't1',
        turn_kind: 'fact_collection',
        status: 'need_more_facts',
        questions: ['押金金额是多少元？'],
        limitations: [],
        citations: [],
        attachments: [],
        degraded: false,
      },
    },
  ];
  assert.equal(resolveActivePendingQuestion({ turns: singleTurn }), '押金金额是多少元？');

  const placeholder = resolveComposerPlaceholder('押金金额是多少元？');
  assert.match(placeholder, /2000/);
  assert.match(placeholder, /没有/);
});

test('resolveActivePendingQuestion: returns null when questions is empty or has multiple questions', async () => {
  const { resolveActivePendingQuestion } = await server.ssrLoadModule('/src/live/followupQuestion.ts');

  // Empty questions
  assert.equal(
    resolveActivePendingQuestion({
      turns: [
        {
          turn_id: 't1',
          user_message: 'hello',
          response: {
            turn_id: 't1',
            turn_kind: 'fact_collection',
            status: 'need_more_facts',
            questions: [],
            limitations: [],
            citations: [],
            attachments: [],
            degraded: false,
          },
        },
      ],
    }),
    null
  );

  // Multiple questions (>1)
  assert.equal(
    resolveActivePendingQuestion({
      turns: [
        {
          turn_id: 't1',
          user_message: 'hello',
          response: {
            turn_id: 't1',
            turn_kind: 'fact_collection',
            status: 'need_more_facts',
            questions: ['押金是多少？', '租期何时结束？'],
            limitations: [],
            citations: [],
            attachments: [],
            degraded: false,
          },
        },
      ],
    }),
    null
  );
});

test('resolveActivePendingQuestion: latest-only isolation - does not restore answered questions or old plans from history', async () => {
  const { resolveActivePendingQuestion } = await server.ssrLoadModule('/src/live/followupQuestion.ts');

  // Turn 1 had fact_collection with 1 question.
  // Turn 2 is now initial_plan (ready).
  const historyWithAnsweredQuestion = [
    {
      turn_id: 't1',
      user_message: '房东不退押金',
      response: {
        turn_id: 't1',
        turn_kind: 'fact_collection',
        status: 'need_more_facts',
        questions: ['押金金额是多少元？'],
        limitations: [],
        citations: [],
        attachments: [],
        degraded: false,
      },
    },
    {
      turn_id: 't2',
      user_message: '2000',
      response: {
        turn_id: 't2',
        turn_kind: 'initial_plan',
        status: 'ready',
        verdict: {
          code: 'valid_deposit_claim',
          label: '房东无权擅自扣减押金',
          status: 'ready',
          key_point: '已明确扣款依据不足',
        },
        plan: {
          summary: '根据事实出具方案',
        },
        questions: [],
        limitations: [],
        citations: [],
        attachments: [],
        degraded: false,
      },
    },
  ];

  // Must be null! Cannot revive t1 question.
  assert.equal(resolveActivePendingQuestion({ turns: historyWithAnsweredQuestion }), null);
});

test('resolveActivePendingQuestion: must disappear on status ready, emergency guidance, new case, or busy state', async () => {
  const { resolveActivePendingQuestion } = await server.ssrLoadModule('/src/live/followupQuestion.ts');

  const baseResponse = {
    turn_id: 't1',
    status: 'need_more_facts',
    questions: ['是否签署了书面合同？'],
    limitations: [],
    citations: [],
    attachments: [],
    degraded: false,
  };

  // 1. Status is ready
  assert.equal(
    resolveActivePendingQuestion({
      turns: [{ turn_id: 't1', user_message: 'msg', response: { ...baseResponse, turn_kind: 'fact_collection', status: 'ready' } }],
    }),
    null
  );

  // 2. Emergency guidance
  assert.equal(
    resolveActivePendingQuestion({
      turns: [{ turn_id: 't1', user_message: 'msg', response: { ...baseResponse, turn_kind: 'emergency_guidance' } }],
    }),
    null
  );

  // 3. New case
  assert.equal(
    resolveActivePendingQuestion({
      turns: [{ turn_id: 't1', user_message: 'msg', response: { ...baseResponse, turn_kind: 'new_case' } }],
    }),
    null
  );

  // 4. Busy (in-flight response, user already submitted)
  assert.equal(
    resolveActivePendingQuestion({
      turns: [{ turn_id: 't1', user_message: 'msg', response: { ...baseResponse, turn_kind: 'fact_collection' } }],
      busy: true,
    }),
    null
  );

  // 5. Empty turns or null turns
  assert.equal(resolveActivePendingQuestion({ turns: [] }), null);
  assert.equal(resolveActivePendingQuestion({ turns: null }), null);
});

test('ResponseDocument: renders concise degradation banner with error code and safe reason without claiming AI success', async () => {
  const { default: ResponseDocument } = await server.ssrLoadModule('/src/live/ResponseDocument.vue');

  const fixture = JSON.parse(
    await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')
  ).response;

  // Case 1: degraded with provider_rate_limited
  const htmlRateLimited = await renderToString(
    createSSRApp(ResponseDocument, {
      response: {
        ...fixture,
        degraded: true,
        provider_error_code: 'provider_rate_limited',
      },
      canRegenerate: true,
    })
  );

  // Contains concise user-friendly message
  assert.match(htmlRateLimited, /AI本轮未生成成功，已展示规则整理的参考方案，事实记录仍可继续补充或重试/);
  // Explains safe rate limit
  assert.match(htmlRateLimited, /限流/);
  // Retains provider_error_code
  assert.match(htmlRateLimited, /provider_rate_limited/);
  // Retains retry button
  assert.match(htmlRateLimited, /重新生成本轮回复/);
  // Role is status
  assert.match(htmlRateLimited, /role="status"/);
  // Does not claim AI success
  assert.doesNotMatch(htmlRateLimited, /AI本轮生成成功/);

  // Case 2: degraded with provider_invalid_output
  const htmlInvalid = await renderToString(
    createSSRApp(ResponseDocument, {
      response: {
        ...fixture,
        degraded: true,
        provider_error_code: 'provider_invalid_output',
      },
      canRegenerate: false,
    })
  );

  assert.match(htmlInvalid, /AI本轮未生成成功，已展示规则整理的参考方案，事实记录仍可继续补充或重试/);
  assert.match(htmlInvalid, /未通过校验/);
  assert.match(htmlInvalid, /provider_invalid_output/);
  // When canRegenerate is false, retry button must not show
  assert.doesNotMatch(htmlInvalid, /重新生成本轮回复/);

  // Case 3: degraded without provider_error_code
  const htmlNoCode = await renderToString(
    createSSRApp(ResponseDocument, {
      response: {
        ...fixture,
        degraded: true,
        provider_error_code: null,
      },
      canRegenerate: true,
    })
  );

  assert.match(htmlNoCode, /AI本轮未生成成功，已展示规则整理的参考方案，事实记录仍可继续补充或重试/);
});

test('App.vue follows wiring requirements: pending question dock selectors, draft preservation, and no auto-send', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must import resolveActivePendingQuestion and resolveComposerPlaceholder
  assert.match(appVue, /resolveActivePendingQuestion/);
  assert.match(appVue, /resolveComposerPlaceholder/);

  // Must define activeFollowupQuestion / pending question dock in template
  assert.match(appVue, /id="live-pending-question-dock"/);
  assert.match(appVue, /data-testid="live-pending-question"/);
  assert.match(appVue, /live-pending-question-text/);

  // Must bind placeholder dynamically to textarea
  assert.match(appVue, /:placeholder="followupPlaceholder"/);

  // Draft must NOT be mutated automatically upon active question
  // There should be no watch that sets draft.value = ... from the question
  assert.doesNotMatch(appVue, /watch\([\s\S]*?draft\.value\s*=\s*activeFollowupQuestion/);
  assert.doesNotMatch(appVue, /watch\([\s\S]*?draft\.value\s*=\s*['"]2000['"]/);

  // Must not have auto-send or auto-post on question arrival
  assert.doesNotMatch(appVue, /watch\([\s\S]*?activeFollowupQuestion[\s\S]*?send\(\)/);
});
