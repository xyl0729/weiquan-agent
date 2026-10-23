import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
import fs from 'node:fs';
import path from 'node:path';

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

test('正式→紧急→coverage-null followup仍无历史判定/期限/地区 (Red-to-Green)', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    verdict: { label: '当前扣减理由和合同依据不足' },
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: {
      jurisdiction: { name: '上海市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 90 },
    },
    case_facts: [{ label: '押金总额', value: '2000 元' }],
    attachments: [],
  };

  const emergencyFollowup = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: null,
    status: 'escalate',
    case_facts: [],
    plan: null,
    verdict: null,
    attachments: [],
  };

  const turns = [
    { turn_id: 'turn-1', user_message: '房东不退押金', response: historicPlan },
    {
      turn_id: 'turn-2',
      user_message: '我现在呼吸困难，需要急救',
      response: {
        turn_id: 'turn-2',
        turn_kind: 'emergency_guidance',
        coverage: { mode: 'emergency_guidance', topic_label: '急救求助' },
        status: 'escalate',
        case_facts: [],
        plan: null,
        verdict: null,
      },
    },
    {
      turn_id: 'turn-3',
      user_message: '我现在还是呼吸困难，需要急救',
      response: emergencyFollowup,
    },
  ];

  let currentContext;
  try {
    const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
    currentContext = resolveSemanticContext(turns, emergencyFollowup);
  } catch {
    currentContext = undefined;
  }

  const html = await renderToString(
    createSSRApp(component, {
      latestPlan: historicPlan,
      latestResponse: emergencyFollowup,
      currentContext,
    })
  );

  assert.match(html, /紧急避险优先/);
  assert.doesNotMatch(html, /当前扣减理由和合同依据不足/);

  assert.match(html, /急救求助/);
  assert.doesNotMatch(html, /租房押金扣减/);

  assert.doesNotMatch(html, /2000\s*元/);
  assert.doesNotMatch(html, /适用地区/);
  assert.doesNotMatch(html, /上海市/);
  assert.doesNotMatch(html, /诉讼时效/);
  assert.doesNotMatch(html, /2026-12-31/);
  assert.match(html, /暂无自动计算的法定保护期限/);

  assert.match(html, /查看历史方案/);
});

test('一般指导重复同理: 正式→一般指导→coverage-null followup仍无历史判定/期限/地区', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    verdict: { label: '用人单位应依法支付加班费' },
    coverage: { mode: 'formal', topic_label: '劳动加班争议' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '劳动仲裁时效', deadline: '2026-06-30', remaining_days: 60 },
    },
    case_facts: [{ label: '加班时长', value: '40小时' }],
    attachments: [],
  };

  const guidanceFollowup = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: null,
    status: 'need_more_facts',
    case_facts: [],
    plan: null,
    verdict: null,
    attachments: [],
  };

  const turns = [
    { turn_id: 'turn-1', user_message: '加班没给钱', response: historicPlan },
    {
      turn_id: 'turn-2',
      user_message: '一般这种情况怎么办',
      response: {
        turn_id: 'turn-2',
        turn_kind: 'unverified_guidance',
        coverage: { mode: 'unverified_guidance', topic_label: '一般咨询' },
        case_facts: [],
      },
    },
    {
      turn_id: 'turn-3',
      user_message: '继续追问一般流程',
      response: guidanceFollowup,
    },
  ];

  let currentContext;
  try {
    const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
    currentContext = resolveSemanticContext(turns, guidanceFollowup);
  } catch {
    currentContext = undefined;
  }

  const html = await renderToString(
    createSSRApp(component, {
      latestPlan: historicPlan,
      latestResponse: guidanceFollowup,
      currentContext,
    })
  );

  assert.match(html, /一般处理思路/);
  assert.doesNotMatch(html, /用人单位应依法支付加班费/);
  assert.match(html, /一般咨询/);
  assert.doesNotMatch(html, /劳动加班争议/);
  assert.doesNotMatch(html, /40小时/);
  assert.doesNotMatch(html, /适用地区/);
  assert.doesNotMatch(html, /北京市/);
  assert.doesNotMatch(html, /劳动仲裁时效/);
  assert.match(html, /暂无自动计算的法定保护期限/);
  assert.match(html, /查看历史方案/);
});

test('普通正式followup仍允许关联正式方案', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    verdict: { label: '当前扣减理由和合同依据不足' },
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: {
      jurisdiction: { name: '上海市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 90 },
    },
    case_facts: [{ label: '押金总额', value: '2000 元' }],
    attachments: [],
  };

  const formalFollowup = {
    turn_id: 'turn-2',
    turn_kind: 'followup_answer',
    coverage: null,
    status: 'ready',
    plan: null,
    verdict: null,
    attachments: [],
  };

  const turns = [
    { turn_id: 'turn-1', user_message: '房东不退押金', response: historicPlan },
    { turn_id: 'turn-2', user_message: '房东说水管漏水要扣钱', response: formalFollowup },
  ];

  let currentContext;
  try {
    const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
    currentContext = resolveSemanticContext(turns, formalFollowup);
  } catch {
    currentContext = undefined;
  }

  const html = await renderToString(
    createSSRApp(component, {
      latestPlan: historicPlan,
      latestResponse: formalFollowup,
      currentContext,
    })
  );

  assert.match(html, /当前扣减理由和合同依据不足/);
  assert.match(html, /租房押金扣减/);
  assert.match(html, /2000\s*元/);
  assert.match(html, /适用地区/);
  assert.match(html, /上海市/);
  assert.match(html, /诉讼时效/);
  assert.match(html, /2026-12-31/);
});

test('新正式plan恢复并明确null期限不回退 (包含followup_answer)', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const oldPlan = {
    turn_id: 'turn-1',
    verdict: { label: '用人单位应支付加班费' },
    coverage: { mode: 'formal', topic_label: '劳动纠纷' },
    plan: {
      jurisdiction: { name: '上海市' },
      time_limit: { label: '劳动仲裁时效', deadline: '2026-06-30', remaining_days: 60 },
    },
    case_facts: [{ label: '加班工时', value: '50小时' }],
  };

  const newPlanResponse = {
    turn_id: 'turn-3',
    turn_kind: 'plan_update',
    verdict: { label: '支持七天无理由退货' },
    coverage: { mode: 'formal', topic_label: '退货退款争议' },
    plan: {
      jurisdiction: { name: '杭州市' },
      time_limit: null,
    },
    case_facts: [{ label: '购买商品', value: '手机' }],
  };

  const newPlanFollowup = {
    turn_id: 'turn-4',
    turn_kind: 'followup_answer',
    coverage: null,
    plan: null,
    verdict: null,
    status: 'ready',
    case_facts: undefined,
  };

  const turns = [
    { turn_id: 'turn-1', user_message: '加班费', response: oldPlan },
    {
      turn_id: 'turn-2',
      user_message: '救命',
      response: { turn_id: 'turn-2', turn_kind: 'emergency_guidance' },
    },
    { turn_id: 'turn-3', user_message: '回到买手机退货', response: newPlanResponse },
    { turn_id: 'turn-4', user_message: '追问退货运费谁出', response: newPlanFollowup },
  ];

  let contextTurn3;
  let contextTurn4;
  try {
    const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
    contextTurn3 = resolveSemanticContext(turns.slice(0, 3), newPlanResponse);
    contextTurn4 = resolveSemanticContext(turns, newPlanFollowup);
  } catch {
    contextTurn3 = undefined;
    contextTurn4 = undefined;
  }

  const html3 = await renderToString(
    createSSRApp(component, {
      latestPlan: newPlanResponse,
      latestResponse: newPlanResponse,
      currentContext: contextTurn3,
    })
  );
  assert.match(html3, /支持七天无理由退货/);
  assert.match(html3, /退货退款争议/);
  assert.match(html3, /杭州市/);
  assert.doesNotMatch(html3, /劳动仲裁时效/);
  assert.match(html3, /暂无自动计算的法定保护期限/);

  const html4 = await renderToString(
    createSSRApp(component, {
      latestPlan: newPlanResponse,
      latestResponse: newPlanFollowup,
      currentContext: contextTurn4,
    })
  );
  assert.match(html4, /支持七天无理由退货/);
  assert.match(html4, /退货退款争议/);
  assert.match(html4, /杭州市/);
  assert.doesNotMatch(html4, /劳动仲裁时效/);
  assert.doesNotMatch(html4, /2026-06-30/);
  assert.match(html4, /暂无自动计算的法定保护期限/);
});

test('latest case_facts=[] 不回填旧事实', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    verdict: { label: '当前扣减理由和合同依据不足' },
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: null,
    case_facts: [{ label: '押金总额', value: '2000 元' }],
  };

  const responseWithEmptyFacts = {
    turn_id: 'turn-2',
    turn_kind: 'followup_answer',
    coverage: null,
    plan: null,
    verdict: null,
    case_facts: [],
  };

  const html = await renderToString(
    createSSRApp(component, {
      latestPlan: historicPlan,
      latestResponse: responseWithEmptyFacts,
    })
  );

  assert.doesNotMatch(html, /2000\s*元/);
  assert.match(html, /暂未整理出可展示的关键事实/);
});

test('未知上下文status=escalate不猜emergency，保持unknown (保守不宣称紧急)', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
  const escalateResponse = {
    turn_id: 'turn-1',
    status: 'escalate',
    turn_kind: 'followup_answer',
    coverage: null,
    plan: null,
    verdict: null,
  };

  const context = resolveSemanticContext([], escalateResponse);
  assert.equal(context.kind, 'unknown');
  assert.equal(context.isSuperseded, false);
  assert.equal(context.activePlan, null);
});

test('formal followup无plan不把activePlan覆盖为无plan response从而丢失现有方案', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
  const formalPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    coverage: { mode: 'formal', topic_label: '租房押金' },
    plan: {
      jurisdiction: { name: '上海市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 90 },
    },
    verdict: { label: '应全额退款' },
  };

  const planlessFollowup = {
    turn_id: 'turn-2',
    turn_kind: 'followup_answer',
    coverage: null,
    plan: null,
    verdict: null,
  };

  const context = resolveSemanticContext(
    [{ turn_id: 'turn-1', response: formalPlan }],
    planlessFollowup
  );

  assert.equal(context.kind, 'formal');
  assert.equal(context.isSuperseded, false);
  assert.ok(context.activePlan);
  assert.equal(context.activePlan.turn_id, 'turn-1');
  assert.equal(context.activePlan.plan?.jurisdiction?.name, '上海市');
});

test('指导过渡解除回formal(mode=formal无plan)正确沿用最近正式plan并恢复展示', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;

  const formalPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    coverage: { mode: 'formal', topic_label: '租房押金' },
    plan: {
      jurisdiction: { name: '上海市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 90 },
    },
    verdict: { label: '房东应依法退还押金' },
    case_facts: [{ label: '押金金额', value: '2500 元' }],
  };

  const emergencyTurn = {
    turn_id: 'turn-2',
    turn_kind: 'emergency_guidance',
    coverage: { mode: 'emergency_guidance', topic_label: '紧急避险' },
    plan: null,
  };

  const returnToFormal = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: { mode: 'formal', topic_label: '租房押金' },
    plan: null,
    verdict: null,
  };

  const turns = [
    { turn_id: 'turn-1', response: formalPlan },
    { turn_id: 'turn-2', response: emergencyTurn },
    { turn_id: 'turn-3', response: returnToFormal },
  ];

  const context = resolveSemanticContext(turns, returnToFormal);
  assert.equal(context.kind, 'formal');
  assert.equal(context.isSuperseded, false);
  assert.ok(context.activePlan);
  assert.equal(context.activePlan.turn_id, 'turn-1');

  const html = await renderToString(
    createSSRApp(component, {
      latestPlan: formalPlan,
      latestResponse: returnToFormal,
      currentContext: context,
    })
  );

  assert.match(html, /房东应依法退还押金/);
  assert.match(html, /租房押金/);
  assert.match(html, /上海市/);
  assert.match(html, /2500\s*元/);
  assert.match(html, /诉讼时效/);
  assert.match(html, /2026-12-31/);
});

test('formal→unverified→无coverage followup: 继承活动主题且不回填旧押金主题', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;

  const depositPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: {
      jurisdiction: { name: '上海市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 90 },
    },
    verdict: { label: '房东应退还押金' },
    case_facts: [{ label: '押金总额', value: '2000 元' }],
  };

  const guidanceTurn = {
    turn_id: 'turn-2',
    turn_kind: 'unverified_guidance',
    coverage: { mode: 'unverified_guidance', topic_label: '一般房屋租赁' },
    plan: null,
    verdict: null,
    case_facts: [],
  };

  const followupTurn = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: null,
    plan: null,
    verdict: null,
    case_facts: [],
  };

  const turns = [
    { turn_id: 'turn-1', response: depositPlan },
    { turn_id: 'turn-2', response: guidanceTurn },
    { turn_id: 'turn-3', response: followupTurn },
  ];

  const contextResult = resolveSemanticContext(turns, followupTurn);
  assert.equal(contextResult.kind, 'unverified');
  assert.equal(contextResult.isSuperseded, true);
  assert.equal(contextResult.activePlan, null);
  assert.equal(contextResult.activeTopicLabel, '一般房屋租赁');

  const renderedHtml = await renderToString(
    createSSRApp(component, {
      latestPlan: depositPlan,
      latestResponse: followupTurn,
      currentContext: contextResult,
    })
  );

  assert.match(renderedHtml, /一般房屋租赁/);
  assert.match(renderedHtml, /一般处理思路/);
  assert.doesNotMatch(renderedHtml, /租房押金扣减/);
  assert.doesNotMatch(renderedHtml, /未分类/);
  assert.doesNotMatch(renderedHtml, /2000\s*元/);
});

test('emergency→followup: 保持安全优先且不回填旧押金主题', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;

  const depositPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: { jurisdiction: { name: '上海市' } },
    verdict: { label: '房东应退还押金' },
  };

  const emergencyTurn = {
    turn_id: 'turn-2',
    turn_kind: 'emergency_guidance',
    coverage: null,
    status: 'escalate',
  };

  const emergencyFollowup = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: null,
    status: 'escalate',
    plan: null,
    verdict: null,
  };

  const turns = [
    { turn_id: 'turn-1', response: depositPlan },
    { turn_id: 'turn-2', response: emergencyTurn },
    { turn_id: 'turn-3', response: emergencyFollowup },
  ];

  const contextResult = resolveSemanticContext(turns, emergencyFollowup);
  assert.equal(contextResult.kind, 'emergency');
  assert.equal(contextResult.isSuperseded, true);
  assert.equal(contextResult.activeTopicLabel, null);

  const renderedHtml = await renderToString(
    createSSRApp(component, {
      latestPlan: depositPlan,
      latestResponse: emergencyFollowup,
      currentContext: contextResult,
    })
  );

  assert.match(renderedHtml, /紧急避险优先/);
  assert.doesNotMatch(renderedHtml, /租房押金扣减/);
});

test('指导A→指导B: 边界更新主题且无coverage指导清空主题', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');

  const guidanceATurn = {
    turn_id: 'turn-1',
    turn_kind: 'unverified_guidance',
    coverage: { mode: 'unverified_guidance', topic_label: '一般房屋租赁' },
  };

  const guidanceBTurn = {
    turn_id: 'turn-2',
    turn_kind: 'unverified_guidance',
    coverage: { mode: 'unverified_guidance', topic_label: '侵权纠纷' },
  };

  const followupTurn = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: null,
  };

  const guidanceCTurn = {
    turn_id: 'turn-4',
    turn_kind: 'unverified_guidance',
    coverage: null,
  };

  const contextB = resolveSemanticContext(
    [{ turn_id: 'turn-1', response: guidanceATurn }],
    guidanceBTurn
  );
  assert.equal(contextB.kind, 'unverified');
  assert.equal(contextB.activeTopicLabel, '侵权纠纷');

  const contextFollowup = resolveSemanticContext(
    [
      { turn_id: 'turn-1', response: guidanceATurn },
      { turn_id: 'turn-2', response: guidanceBTurn },
    ],
    followupTurn
  );
  assert.equal(contextFollowup.kind, 'unverified');
  assert.equal(contextFollowup.activeTopicLabel, '侵权纠纷');

  const contextC = resolveSemanticContext(
    [
      { turn_id: 'turn-1', response: guidanceATurn },
      { turn_id: 'turn-2', response: guidanceBTurn },
      { turn_id: 'turn-3', response: followupTurn },
    ],
    guidanceCTurn
  );
  assert.equal(contextC.kind, 'unverified');
  assert.equal(contextC.activeTopicLabel, null);
});

test('new_case/fact_collection边界: 清空活动主题并置为superseded', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');

  const formalPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: { jurisdiction: { name: '上海市' } },
    verdict: { label: '房东应退押金' },
  };

  const collectionTurn = {
    turn_id: 'turn-2',
    turn_kind: 'fact_collection',
    coverage: null,
  };

  const newCaseTurn = {
    turn_id: 'turn-3',
    turn_kind: 'new_case',
    coverage: null,
  };

  const contextCollection = resolveSemanticContext(
    [{ turn_id: 'turn-1', response: formalPlan }],
    collectionTurn
  );
  assert.equal(contextCollection.kind, 'fact_collection');
  assert.equal(contextCollection.isSuperseded, true);
  assert.equal(contextCollection.activeTopicLabel, null);
  assert.equal(contextCollection.activePlan, null);

  const contextNewCase = resolveSemanticContext(
    [{ turn_id: 'turn-1', response: formalPlan }],
    newCaseTurn
  );
  assert.equal(contextNewCase.kind, 'fact_collection');
  assert.equal(contextNewCase.isSuperseded, true);
  assert.equal(contextNewCase.activeTopicLabel, null);
  assert.equal(contextNewCase.activePlan, null);
});

test('恢复正式上下文: 包含活动主题恢复与方案关联', async () => {
  const { resolveSemanticContext } = await server.ssrLoadModule('/src/live/semanticContext.ts');

  const formalPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: { jurisdiction: { name: '上海市' } },
    verdict: { label: '房东应退押金' },
  };

  const emergencyTurn = {
    turn_id: 'turn-2',
    turn_kind: 'emergency_guidance',
    coverage: null,
  };

  const returnFormalTurn = {
    turn_id: 'turn-3',
    turn_kind: 'followup_answer',
    coverage: { mode: 'formal', topic_label: '租房押金扣减' },
    plan: null,
    verdict: null,
  };

  const contextResult = resolveSemanticContext(
    [
      { turn_id: 'turn-1', response: formalPlan },
      { turn_id: 'turn-2', response: emergencyTurn },
    ],
    returnFormalTurn
  );

  assert.equal(contextResult.kind, 'formal');
  assert.equal(contextResult.isSuperseded, false);
  assert.equal(contextResult.activeTopicLabel, '租房押金扣减');
  assert.equal(contextResult.activePlan?.turn_id, 'turn-1');
});

test('App.vue结构验证: 移动端资料弹窗CaseDetails始终渲染且不被v-else阻断', async () => {
  const appFilePath = path.resolve('src/live/App.vue');
  const appContent = fs.readFileSync(appFilePath, 'utf8');

  assert.match(appContent, /drawer === 'details'/);
  assert.doesNotMatch(appContent, /<CaseDetails\s+v-else/);
  assert.match(appContent, /<CaseDetails[\s\S]*?:hide-title="true"/);
});

test('App.vue确实引入resolveSemanticContext并为桌面和移动端CaseDetails绑定current-context', async () => {
  const appFile = path.resolve('src/live/App.vue');
  const content = fs.readFileSync(appFile, 'utf8');

  assert.match(content, /import\s*\{\s*resolveSemanticContext\s*\}\s*from\s*['"]\.\/semanticContext['"]/);
  assert.match(content, /const\s+currentContext\s*=\s*computed\(\s*\(\)\s*=>\s*resolveSemanticContext\(/);

  const matches = content.match(/:current-context="currentContext"/g);
  assert.ok(matches, 'Should bind :current-context="currentContext"');
  assert.equal(matches.length, 2, 'Should bind currentContext to both desktop and mobile CaseDetails');
});
