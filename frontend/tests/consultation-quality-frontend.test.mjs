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

test('each legal citation retains its own applicability conditions in the rendered answer', async () => {
  const CitationList = (await server.ssrLoadModule('/src/components/business/CitationList.vue')).default;
  const citations = [
    { ref: '民法典.第一千二百条', content: '学校未尽到教育管理职责时承担责任。', basis_scope: 'case_specific', applicability_notice: '须核对行为能力和学校过错。' },
    { ref: '住房租赁条例.第十条', content: '押金约定。', basis_scope: 'general', applicability_notice: '须核对城镇国有土地范围。' },
    { ref: '消保法.第二十五条', content: '退货条件。', basis_scope: 'general', applicability_notice: '须核对七日期间、商品完好和例外。' },
  ];
  const html = await renderToString(createSSRApp(CitationList, { citations }));
  for (const citation of citations) {
    const start = html.indexOf(`data-cite-ref="${citation.ref}"`);
    const end = html.indexOf('</details>', start);
    assert.ok(start >= 0 && html.slice(start, end).includes(citation.applicability_notice), citation.ref);
  }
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

test('resolveActivePendingQuestion: supports 1 to 3 questions, returns null when empty or >3 questions', async () => {
  const { resolveActivePendingQuestion, resolveActivePendingQuestions, resolveComposerPlaceholder } = await server.ssrLoadModule('/src/live/followupQuestion.ts');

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
  assert.deepEqual(
    resolveActivePendingQuestions({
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
    []
  );

  // 1 to 3 questions (supports multiple questions)
  const multiTurn = [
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
  ];
  assert.equal(resolveActivePendingQuestion({ turns: multiTurn }), '押金是多少？');
  assert.deepEqual(resolveActivePendingQuestions({ turns: multiTurn }), ['押金是多少？', '租期何时结束？']);

  const multiPlaceholder = resolveComposerPlaceholder(['押金是多少？', '租期何时结束？']);
  assert.doesNotMatch(multiPlaceholder, /快捷回答/);
  assert.match(resolveComposerPlaceholder(['押金是多少元？', '租期何时结束？']), /快捷回答填入内容/);
  assert.match(multiPlaceholder, /写明对应问题/);
  assert.doesNotMatch(multiPlaceholder, /1\.\s*是/);

  // More than 3 questions (>3) returns null / []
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
            questions: ['问题1', '问题2', '问题3', '问题4'],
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

test('Quick answer utilities: detection, key extraction, composition, draft merging', async () => {
  const {
    detectQuestionQuickType,
    extractQuestionKey,
    composeQuickAnswers,
    applyQuickAnswerToDraft,
  } = await server.ssrLoadModule('/src/live/followupQuestion.ts');

  // Type detection
  assert.equal(detectQuestionQuickType('押金总额是多少元？'), 'amount');
  assert.equal(detectQuestionQuickType('被拖欠的工资是多少钱？'), 'amount');
  assert.equal(detectQuestionQuickType('合同是否约定可扣除押金？'), 'boolean');
  assert.equal(detectQuestionQuickType('公司有没有出具解除通知？'), 'boolean');
  assert.equal(detectQuestionQuickType('具体发生地点是哪里？'), 'none');
  assert.equal(detectQuestionQuickType('需要核对适用条件，还是程序异议？'), 'none');
  const { resolveQuestionAnswerHint } = await server.ssrLoadModule('/src/live/followupQuestion.ts');
  assert.match(resolveQuestionAnswerHint(['需要核对适用条件，还是程序异议？']), /直接.*输入/);
  assert.doesNotMatch(resolveQuestionAnswerHint(['需要核对适用条件，还是程序异议？']), /点击/);
  assert.match(resolveQuestionAnswerHint(['合同是否约定可扣？']), /填入.*发送/);

  // Key extraction
  assert.equal(extractQuestionKey('1. 押金总额是多少元？'), '押金总额');
  assert.equal(extractQuestionKey('合同是否约定可扣？'), '合同是否约定可扣');

  // Composition
  const questions = ['押金总额是多少元？', '合同是否约定可扣？'];
  const answers = { 0: '2000元', 1: '否' };
  const composed = composeQuickAnswers(questions, answers);
  assert.equal(composed, '押金总额：2000元；合同是否约定可扣：否');

  // Draft merging
  assert.equal(applyQuickAnswerToDraft('', composed, ''), '押金总额：2000元；合同是否约定可扣：否');
  assert.equal(
    applyQuickAnswerToDraft('押金总额：2000元；合同是否约定可扣：否，房东态度很差', '押金总额：2000元；合同是否约定可扣：不确定', '押金总额：2000元；合同是否约定可扣：否'),
    '押金总额：2000元；合同是否约定可扣：不确定；房东态度很差'
  );
});

test('Labels utility: formats internal codes to Chinese labels and never leaks raw codes', async () => {
  const { resolveVerdictLabel, formatFactValue, isInternalCode } = await server.ssrLoadModule('/src/utils/labels.ts');

  assert.equal(isInternalCode('need_more_facts'), true);
  assert.equal(isInternalCode('overtime_compensation'), true);
  assert.equal(isInternalCode('加班费核算'), false);

  assert.equal(resolveVerdictLabel({ code: 'need_more_facts', label: 'need_more_facts', status: 'need_more_facts', rule_ids: [], key_point: '' }), '仍需核对关键事实');
  assert.equal(resolveVerdictLabel({ code: 'staged_dispute_resolution', label: '', status: 'ready', rule_ids: [], key_point: '' }), '劳动争议可按协商、调解、仲裁和诉讼路径处理');
  assert.equal(resolveVerdictLabel({ code: 'unknown_internal_code_xyz', label: 'unknown_internal_code_xyz', status: 'ready', rule_ids: [], key_point: '' }), '');

  assert.equal(formatFactValue('overtime_compensation'), '加班费核算');
  assert.equal(formatFactValue('need_more_facts'), '需补充关键事实');
  assert.equal(formatFactValue(true), '是');
  assert.equal(formatFactValue(false), '否');
  assert.equal(formatFactValue('unknown_unmapped_code'), '');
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
  assert.match(htmlRateLimited, /模型服务触发请求限流，请稍后手动重试/);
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

  assert.match(htmlInvalid, /AI返回内容未通过检查，本轮暂展示本地整理的参考内容/);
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

  assert.match(htmlNoCode, /AI本轮未生成成功，本轮暂展示本地整理的参考内容/);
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

test('ResponseDocument: communication body comes first, concrete reminders remain visible and metadata stays folded across branches', async () => {
  const { default: ResponseDocument } = await server.ssrLoadModule('/src/live/ResponseDocument.vue');

  const guideData = {
    recipient: '房东先生',
    channels: ['微信', '短信'],
    when_to_send: '退租交接当日',
    objective: '主张退还押金',
    message: '房东您好，房屋已按约交还，请于今日内退还押金2000元。',
    required_before_send: ['核对交接单原件', '确认银行卡号'],
    after_sending: ['留存聊天记录截图'],
    escalation: ['向调解委员会申请调解'],
  };

  // Branch 1: General guidance / non-plan turn
  const generalResponse = {
    turn_id: 'turn-guidance-1',
    turn_kind: 'unverified_guidance',
    status: 'ready',
    guidance: {
      direct_answer: '以下是沟通建议。',
      evidence_now: [],
      actions: [],
      communication_guide: guideData,
      limitations: [],
      next_question: null,
    },
    citations: [],
    attachments: [],
    degraded: false,
  };

  const generalHtml = await renderToString(createSSRApp(ResponseDocument, { response: generalResponse }));

  const headingIdx = generalHtml.indexOf('核对后发送的文字');
  const copyBtnIdx = generalHtml.indexOf('复制正文');
  const warningIdx = generalHtml.indexOf('待确认：核对交接单原件');
  const bodyIdx = generalHtml.indexOf('房东您好，房屋已按约交还，请于今日内退还押金2000元。');
  const guideSummaryIdx = generalHtml.indexOf('发送说明');
  const metaRecipientIdx = generalHtml.indexOf('房东先生');
  const nextStepsIdx = generalHtml.indexOf('发送后与下一步');
  const escalationIdx = generalHtml.indexOf('向调解委员会申请调解');

  assert.ok(headingIdx !== -1 && copyBtnIdx !== -1, 'Title and copy button must exist');
  assert.ok(warningIdx !== -1, 'required_before_send warning must be visible');
  assert.ok(bodyIdx !== -1, 'Letter body must exist');
  assert.ok(guideSummaryIdx !== -1, '发送说明 collapsible summary must exist');
  assert.ok(metaRecipientIdx !== -1, 'Metadata must exist');
  assert.ok(nextStepsIdx !== -1 && escalationIdx !== -1, 'Next steps must exist');

  // Concrete reminders remain outside the collapsed details, after the primary message.
  assert.ok(headingIdx < bodyIdx && bodyIdx < warningIdx, 'Body must precede supplementary reminders');
  assert.match(generalHtml, /<ul[^>]*class="review-reminders"[^>]*>[\s\S]*?待确认：确认银行卡号[\s\S]*?<\/ul>\s*<details/);
  assert.ok(bodyIdx < guideSummaryIdx, 'Body text must appear before metadata collapsible summary');
  assert.ok(guideSummaryIdx < metaRecipientIdx, 'Metadata must be inside 发送说明');
  assert.ok(metaRecipientIdx < nextStepsIdx, 'Next steps remain accessible after sending guide');

  // Must be default-folded (not open)
  assert.match(generalHtml, /<details[^>]*class="[^"]*live-letter-guide[^"]*"[^>]*>/);
  assert.doesNotMatch(generalHtml, /<details[^>]*class="[^"]*live-letter-guide[^"]*"[^>]*open/);

  // Branch 2: Emergency guidance branch
  const emergencyResponse = {
    turn_id: 'turn-emg-guide',
    turn_kind: 'emergency_guidance',
    status: 'need_more_facts',
    coverage: {
      mode: 'emergency_guidance',
      risk_flags: ['urgent_medical'],
      topic_label: '急救求助',
    },
    guidance: {
      direct_answer: null,
      actions: ['立即就医'],
      evidence_now: [],
      communication_guide: guideData,
      limitations: [],
      next_question: null,
    },
    citations: [],
    attachments: [],
    degraded: false,
  };

  const emergencyHtml = await renderToString(createSSRApp(ResponseDocument, { response: emergencyResponse }));

  const emgHeadingIdx = emergencyHtml.indexOf('核对后发送的文字');
  const emgWarningIdx = emergencyHtml.indexOf('待确认：核对交接单原件');
  const emgBodyIdx = emergencyHtml.indexOf('房东您好，房屋已按约交还，请于今日内退还押金2000元。');
  const emgGuideSummaryIdx = emergencyHtml.indexOf('发送说明');
  const emgMetaRecipientIdx = emergencyHtml.indexOf('房东先生');
  const emgNextStepsIdx = emergencyHtml.indexOf('发送后与下一步');

  assert.ok(emgHeadingIdx !== -1 && emgWarningIdx !== -1 && emgBodyIdx !== -1, 'Emergency branch elements must exist');
  assert.ok(emgHeadingIdx < emgWarningIdx, 'Emergency: Heading must precede warning');
  assert.ok(emgBodyIdx < emgWarningIdx, 'Emergency: Body precedes supplementary reminders');
  assert.ok(emgBodyIdx < emgGuideSummaryIdx, 'Emergency: Body text must appear before 发送说明');
  assert.ok(emgGuideSummaryIdx < emgMetaRecipientIdx, 'Emergency: Metadata must be inside 发送说明');
  assert.ok(emgMetaRecipientIdx < emgNextStepsIdx, 'Emergency: Next steps remain accessible');
  assert.doesNotMatch(emergencyHtml, /<details[^>]*class="[^"]*live-letter-guide[^"]*"[^>]*open/);

  // Branch 3: When required_before_send is empty, body text is immediately adjacent to heading/copy button
  const noWarningResponse = {
    ...generalResponse,
    guidance: {
      ...generalResponse.guidance,
      communication_guide: {
        ...guideData,
        required_before_send: [],
      },
    },
  };

  const noWarningHtml = await renderToString(createSSRApp(ResponseDocument, { response: noWarningResponse }));
  assert.doesNotMatch(noWarningHtml, /待确认：核对交接单原件|待确认：确认银行卡号/);
  const nwHeadingIdx = noWarningHtml.indexOf('核对后发送的文字');
  const nwBodyIdx = noWarningHtml.indexOf('房东您好，房屋已按约交还，请于今日内退还押金2000元。');
  assert.ok(nwHeadingIdx < nwBodyIdx, 'Heading precedes body');
  // There should be no dl or metadata between heading and body
  const headerCloseIdx = noWarningHtml.indexOf('</header>', nwHeadingIdx);
  const intermediateHtml = noWarningHtml.substring(headerCloseIdx, nwBodyIdx);
  assert.doesNotMatch(intermediateHtml, /<dl/);
  assert.doesNotMatch(intermediateHtml, /<dt>/);
});

test('generated consultation labels require checking before sending', async () => {
  const { ENUM_LABELS, resolveVerdictLabel } = await server.ssrLoadModule('/src/utils/labels.ts');
  const { default: VerdictCard } = await server.ssrLoadModule('/src/components/business/VerdictCard.vue');
  const { default: PlanDocument } = await server.ssrLoadModule('/src/components/business/PlanDocument.vue');
  const verdict = { code: 'ready', label: '', status: 'ready', rule_ids: [], key_point: '' };
  assert.equal(ENUM_LABELS.ready, '方案已生成');
  assert.equal(resolveVerdictLabel(verdict), '方案已生成');
  const verdictHtml = await renderToString(createSSRApp(VerdictCard, { verdict, summary: '处理建议' }));
  assert.match(verdictHtml, /方案已生成/);
  assert.doesNotMatch(verdictHtml, /方案已就绪/);
  const planHtml = await renderToString(createSSRApp(PlanDocument, {
    turnId: 'generated-plan',
    communicationGuide: { message: '请提供扣费依据。', required_before_send: [], channels: [], after_sending: [], escalation: [] },
  }));
  assert.match(planHtml, /核对后发送的文字/);
  assert.doesNotMatch(planHtml, /可以直接发给对方的文字/);
});
