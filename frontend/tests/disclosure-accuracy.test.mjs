import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
let server;
before(async()=>{server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});});
after(async()=>{await server?.close();});
test('case details never call uploaded material independently verified or infer national scope from a playbook id',async()=>{
 const component=(await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
 const html=await renderToString(createSSRApp(component,{latestResponse:{coverage:{playbook_id:'some-local-rule'},attachments:[{id:'a'}]}}));
 assert.doesNotMatch(html,/已核验 1 份|全国通用/);
 assert.match(html,/本轮使用/);
});
test('verification button does not promise login which the endpoint does not perform', async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/live/AuthDialog.vue',import.meta.url),'utf8');
 assert.doesNotMatch(source,/verify: '验证并登录'/);
});
test('attachment warnings explain review instead of showing internal codes',async()=>{
 const component=(await server.ssrLoadModule('/src/live/AttachmentReview.vue')).default;
 const html=await renderToString(createSSRApp(component,{attachment:{id:'a',original_name:'sample.pdf',status:'review_required',warnings:['review_amount','low_confidence'],blocks:[],confirmed_text:null}}));
 assert.doesNotMatch(html,/review_amount|low_confidence/);
 assert.match(html,/金额/);
});
test('case details show supplied fact values without inventing confirmation',async()=>{
 const component=(await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
 const html=await renderToString(createSSRApp(component,{latestResponse:{case_facts:[{key:'deposit_amount',label:'押金总额',value:'2000 元'}]}}));
 assert.match(html,/押金总额/); assert.match(html,/2000 元/); assert.match(html,/已整理事实/);
});

test('SSR regression: formal plan transitioning to emergency_guidance uses current response as authority', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };
  const emergencyResponse = {
    turn_id: 'turn-2',
    turn_kind: 'emergency_guidance',
    coverage: { topic_label: '你描述的这件事' },
    plan: null,
    verdict: null,
    case_facts: [],
    attachments: [],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: historicPlan,
    latestResponse: emergencyResponse,
  }));

  // Current conclusion must be emergency guidance, NEVER old plan verdict
  assert.match(html, /紧急避险优先/);
  assert.doesNotMatch(html, /支持全额退还押金/);

  // Topic must be 未分类, never leaked from old plan
  assert.match(html, /未分类/);
  assert.doesNotMatch(html, /房屋租赁/);

  // Old plan metadata (jurisdiction, time limit, facts, attachments) must not pollute new state
  assert.doesNotMatch(html, /北京市/);
  assert.doesNotMatch(html, /诉讼时效/);
  assert.doesNotMatch(html, /3000 元/);
  assert.doesNotMatch(html, /本轮使用 1 份材料/);
  assert.match(html, /暂未整理出可展示的关键事实/);
  assert.match(html, /0 份/);

  // Jump button must be explicitly labelled as historical plan
  assert.match(html, /查看历史方案/);
  assert.doesNotMatch(html, /查看最新方案/);
});

test('SSR regression: formal plan transitioning to unverified_guidance uses current response', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };
  const unverifiedResponse = {
    turn_id: 'turn-2',
    turn_kind: 'unverified_guidance',
    coverage: { topic_label: '你描述的这件事' },
    plan: null,
    verdict: null,
    case_facts: [],
    attachments: [],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: historicPlan,
    latestResponse: unverifiedResponse,
  }));

  assert.match(html, /一般处理思路/);
  assert.doesNotMatch(html, /支持全额退还押金/);
  assert.match(html, /未分类/);
  assert.doesNotMatch(html, /房屋租赁/);
  assert.doesNotMatch(html, /北京市/);
  assert.doesNotMatch(html, /3000 元/);
  assert.match(html, /查看历史方案/);
});

test('SSR regression: formal plan transitioning to fact_collection with empty facts and attachments', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };
  const factResponse = {
    turn_id: 'turn-2',
    turn_kind: 'fact_collection',
    coverage: { topic_label: '你描述的这件事' },
    plan: null,
    verdict: null,
    case_facts: [],
    attachments: [],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: historicPlan,
    latestResponse: factResponse,
  }));

  assert.match(html, /待补充关键事实/);
  assert.doesNotMatch(html, /支持全额退还押金/);
  assert.match(html, /未分类/);
  assert.doesNotMatch(html, /房屋租赁/);
  assert.doesNotMatch(html, /北京市/);
  assert.doesNotMatch(html, /3000 元/);
  assert.match(html, /查看历史方案/);
  assert.match(html, /暂未整理出可展示的关键事实/);
});

test('SSR regression: active latest plan shows current plan label and full details', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const activePlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-1' }],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: activePlan,
    latestResponse: activePlan,
  }));

  assert.match(html, /支持全额退还押金/);
  assert.match(html, /房屋租赁/);
  assert.match(html, /北京市/);
  assert.match(html, /3000 元/);
  assert.match(html, /查看最新方案/);
  assert.doesNotMatch(html, /查看历史方案/);
});

test('SSR regression: new response with explicit null time_limit does not fall back to old plan deadline', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };
  const updatedPlanWithNullTimeLimit = {
    turn_id: 'turn-2',
    turn_kind: 'plan_update',
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: null,
    },
    verdict: { label: '待补充关键事实' },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: historicPlan,
    latestResponse: updatedPlanWithNullTimeLimit,
  }));

  // Old deadline and time_limit label must NOT appear
  assert.doesNotMatch(html, /2026-12-31/);
  assert.doesNotMatch(html, /诉讼时效/);
  assert.doesNotMatch(html, /还剩 100 天/);
  assert.match(html, /暂无自动计算的法定保护期限/);
});

test('SSR regression: new_case turn does not fall back to old plan topic or deadline', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };
  const newCaseResponse = {
    turn_id: 'turn-2',
    turn_kind: 'new_case',
    coverage: null,
    plan: null,
    verdict: null,
    case_facts: [],
    attachments: [],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: historicPlan,
    latestResponse: newCaseResponse,
  }));

  // Must not fall back to old plan's topic '房屋租赁', should be '未分类'
  assert.match(html, /未分类/);
  assert.doesNotMatch(html, /房屋租赁/);

  // Must not fall back to old plan's deadline
  assert.doesNotMatch(html, /2026-12-31/);
  assert.doesNotMatch(html, /诉讼时效/);
  assert.match(html, /暂无自动计算的法定保护期限/);

  // Conclusion must be 待补充关键事实, not old verdict
  assert.match(html, /待补充关键事实/);
  assert.doesNotMatch(html, /支持全额退还押金/);

  // Jump button indicates historical plan
  assert.match(html, /查看历史方案/);
});

test('SSR regression: ordinary followup_answer without new plan can reference historical plan time limit', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const historicPlan = {
    turn_id: 'turn-1',
    turn_kind: 'initial_plan',
    verdict: { label: '支持全额退还押金' },
    coverage: { topic_label: '房屋租赁' },
    plan: {
      jurisdiction: { name: '北京市' },
      time_limit: { label: '诉讼时效', deadline: '2026-12-31', remaining_days: 100 },
    },
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [{ id: 'att-old' }],
  };
  const followupResponse = {
    turn_id: 'turn-2',
    turn_kind: 'followup_answer',
    coverage: { topic_label: '房屋租赁' },
    plan: null,
    verdict: null,
    case_facts: [{ label: '押金金额', value: '3000 元' }],
    attachments: [],
  };

  const html = await renderToString(createSSRApp(component, {
    latestPlan: historicPlan,
    latestResponse: followupResponse,
  }));

  // Followup answer can reference historical plan's time limit
  assert.match(html, /2026-12-31/);
  assert.match(html, /还剩 100 天/);
  assert.match(html, /查看历史方案/);
});
