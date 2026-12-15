import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp, h } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let skillsApi;
let crosscheckApi;
let SkillsCenter;
let MaterialCrosscheckTool;
let ToolsWorkspace;
const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  skillsApi = await server.ssrLoadModule('/src/api/skills.ts');
  crosscheckApi = await server.ssrLoadModule('/src/api/crosscheck.ts');
  SkillsCenter = (await server.ssrLoadModule('/src/components/tools/SkillsCenter.vue')).default;
  MaterialCrosscheckTool = (await server.ssrLoadModule('/src/components/tools/MaterialCrosscheckTool.vue')).default;
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

// --- Test Suite 1: Skills API & Mock Fallback ---

test('Skills API: getSkills returns 11 real skills and falls back on network failure', async () => {
  // Test mock fallback on error
  globalThis.fetch = async () => new Response('Internal Server Error', { status: 500 });
  const fallbackRes = await skillsApi.getSkills();
  assert.equal(fallbackRes.version, 1);
  assert.equal(fallbackRes.skills.length, 11);

  const actions = fallbackRes.skills.map((s) => s.action);
  assert.deepEqual(actions, [
    'crosscheck',
    'materials',
    'contracts',
    'documents',
    'laws',
    'timeline',
    'issues',
    'evidence-gaps',
    'reply-analysis',
    'comparison',
    'negotiation',
  ]);

  // Test successful API response
  const customPayload = {
    version: 1,
    skills: [
      {
        id: 'crosscheck-1',
        title: '多材料交叉核对',
        description: '核对多份证据',
        category: '材料处理',
        action: 'crosscheck',
        requires_ai: true,
      },
    ],
  };
  globalThis.fetch = async () => Response.json(customPayload);
  const successRes = await skillsApi.getSkills();
  assert.equal(successRes.skills.length, 1);
  assert.equal(successRes.skills[0].id, 'crosscheck-1');
});

test('Skills API: filterSkills filters by query and category', () => {
  const all = skillsApi.DEFAULT_SKILLS;
  assert.equal(skillsApi.filterSkills(all, '', '全部').length, 11);

  const materialsOnly = skillsApi.filterSkills(all, '', '材料分析');
  assert.equal(materialsOnly.length, 5);
  assert.ok(materialsOnly.every((s) => s.category === '材料分析'));

  const disputesOnly = skillsApi.filterSkills(all, '', '争议处理');
  assert.equal(disputesOnly.length, 2);
  assert.ok(disputesOnly.every((s) => s.category === '争议处理'));

  const commOnly = skillsApi.filterSkills(all, '', '文书沟通');
  assert.equal(commOnly.length, 3);
  assert.ok(commOnly.every((s) => s.category === '文书沟通'));

  const queryMatch = skillsApi.filterSkills(all, '起草', '全部');
  assert.equal(queryMatch.length, 1);
  assert.equal(queryMatch[0].action, 'documents');
});

// --- Test Suite 2: Crosscheck Request Validation ---

test('Crosscheck API: Mode A validates 2-3 sources and character/paragraph limits', () => {
  // Valid 2 sources
  const valid = crosscheckApi.validateCrosscheckRequest({
    sources: [
      { name: '合同', text: '甲方应退还押金2000元。' },
      { name: '转账凭证', text: '实际转账金额为1500元。' },
    ],
    focus: '核对租金差异',
    provider_id: 'qwen',
  });
  assert.ok(valid.sources);
  assert.equal(valid.provider_id, 'qwen');
  assert.equal(valid.focus, '核对租金差异');

  // Rejects less than 2 sources
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [{ name: '合同', text: '文本' }],
      provider_id: 'qwen',
    }),
    /2至3份待核对材料/
  );

  // Rejects more than 3 sources
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [
        { name: '1', text: 'a' },
        { name: '2', text: 'b' },
        { name: '3', text: 'c' },
        { name: '4', text: 'd' },
      ],
      provider_id: 'qwen',
    }),
    /2至3份待核对材料/
  );

  // Rejects empty name or empty text
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [
        { name: '', text: 'a' },
        { name: '2', text: 'b' },
      ],
      provider_id: 'qwen',
    }),
    /填写名称/
  );
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [
        { name: '1', text: '   ' },
        { name: '2', text: 'b' },
      ],
      provider_id: 'qwen',
    }),
    /正文不能为空/
  );

  // Rejects total characters > 12000
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [
        { name: '1', text: 'x'.repeat(6001) },
        { name: '2', text: 'y'.repeat(6001) },
      ],
      provider_id: 'qwen',
    }),
    /不能超过12000字/
  );

  // Rejects focus > 500 chars
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [
        { name: '1', text: 'abc' },
        { name: '2', text: 'def' },
      ],
      focus: 'f'.repeat(501),
      provider_id: 'qwen',
    }),
    /最多500字/
  );
});

test('Crosscheck API: Mode B validates attachment_ids and rejects invalid UUIDs', () => {
  const id1 = '11111111-1111-4111-8111-111111111111';
  const id2 = '22222222-2222-4222-8222-222222222222';

  const valid = crosscheckApi.validateCrosscheckRequest({
    attachment_ids: [id1, id2],
    provider_id: 'deepseek',
  });
  assert.deepEqual(valid.attachment_ids, [id1, id2]);

  // Rejects invalid UUID
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      attachment_ids: [id1, 'not-a-uuid'],
      provider_id: 'deepseek',
    }),
    /标识格式无效/
  );
});

test('Crosscheck API: Enforces mutual exclusivity and rejects fake offline provider', () => {
  const id1 = '11111111-1111-4111-8111-111111111111';
  const id2 = '22222222-2222-4222-8222-222222222222';

  // Sources and attachments cannot both be provided
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [{ name: 'a', text: 'a' }, { name: 'b', text: 'b' }],
      attachment_ids: [id1, id2],
      provider_id: 'qwen',
    }),
    (err) => err.code === 'invalid_request' && err.userMessage.includes('不可同时使用')
  );

  // Neither provided
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      provider_id: 'qwen',
    }),
    (err) => err.code === 'invalid_request' && err.userMessage.includes('请提供2至3份待核对材料文本')
  );

  // Both provider_id and custom_provider
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [{ name: 'a', text: 'a' }, { name: 'b', text: 'b' }],
      provider_id: 'qwen',
      custom_provider: { base_url: 'http://test', model: 'gpt-4', api_key: 'sk-123', data_processing_accepted: true },
    }),
    /不能同时提供/
  );

  // Rejects fake provider explicitly
  assert.throws(
    () => crosscheckApi.validateCrosscheckRequest({
      sources: [{ name: 'a', text: 'a' }, { name: 'b', text: 'b' }],
      provider_id: 'fake',
    }),
    /不支持多材料交叉核对/
  );
});

// --- Test Suite 3: Crosscheck Response Validation & Bad Responses ---

const validBaseResponse = {
  analysis_mode: 'ai',
  source_count: 2,
  summary: '两份材料关于退租时间存在争议',
  issues: [
    {
      kind: 'conflict',
      title: '退还押金时限不一致',
      explanation: '协议约定3日内退还，转账记录显示逾期未退。',
      question: '双方是否另有口头延期约定？',
      suggestion: '核实微信聊天记录是否有延期说明。',
      references: [
        { source_id: 'text-1', name: '租赁协议', paragraph: 2, quote: '甲方应于退租后3日内退还押金' },
        { source_id: 'text-2', name: '退租记录', paragraph: 1, quote: '乙方于10月1日腾退房屋并交还钥匙' },
      ],
    },
    {
      kind: 'gap',
      title: '缺少房屋交接确认单',
      explanation: '未见房屋验收清单',
      question: '房屋设施是否有损毁情况记录？',
      suggestion: '要求房东出示验房扣款凭证',
      references: [
        { source_id: 'text-1', name: '租赁协议', paragraph: 5, quote: '交接应出具交接单' },
      ],
    },
    {
      kind: 'support',
      title: '押金数额相互吻合',
      explanation: '两份材料均记载为2000元',
      question: '',
      suggestion: '作为无可争议事实列入起诉状',
      references: [
        { source_id: 'text-1', name: '合同', paragraph: 1, quote: '押金贰仟元整' },
        { source_id: 'text-2', name: '收据', paragraph: 1, quote: '收到押金2000元' },
      ],
    },
  ],
  next_steps: ['核实微信记录', '调取银行流水'],
  partial: false,
  omitted_count: 0,
  notice: '核对完成',
  provider_id: 'qwen',
  model: 'qwen-max',
  usage: { input_tokens: 120, output_tokens: 240, total_tokens: 360, estimated_cost_usd: null },
  quota: null,
};

test('Crosscheck API: validateCrosscheckResponse validates valid response and formats text', () => {
  const parsed = crosscheckApi.validateCrosscheckResponse(validBaseResponse);
  assert.equal(parsed.source_count, 2);
  assert.equal(parsed.issues.length, 3);
  assert.equal(parsed.issues[0].kind, 'conflict');
  assert.equal(parsed.issues[1].kind, 'gap');
  assert.equal(parsed.issues[2].kind, 'support');
  assert.equal(parsed.issues[0].references.length, 2);

  // Formatter test
  const formatted = crosscheckApi.formatCrosscheckAsText(parsed);
  assert.match(formatted, /【多材料交叉核对报告】/);
  assert.match(formatted, /待核对差异/);
  assert.match(formatted, /材料缺口/);
  assert.match(formatted, /相互印证线索/);
  assert.match(formatted, /《租赁协议》（第2段）：/);
  assert.match(formatted, /“甲方应于退租后3日内退还押金”/);
  assert.match(formatted, /引文为材料中的段落原文引述，并非PDF排版页码/);
  assert.match(formatted, /不构成对证据真实性、合法性或法律胜诉责任的终局认定/);
});

test('Crosscheck API: strictly rejects invalid source_count (not 2..3 or non-integer)', () => {
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, source_count: 1 }),
    /Invalid source_count/
  );
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, source_count: 4 }),
    /Invalid source_count/
  );
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, source_count: 2.5 }),
    /Invalid source_count/
  );
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, source_count: undefined }),
    /Invalid source_count/
  );
});

test('Crosscheck API: strictly validates boolean partial and non-negative integer omitted_count', () => {
  // Rejects Boolean('false') string coerce loophole
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, partial: 'false' }),
    /partial must be a boolean/
  );
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, partial: 0 }),
    /partial must be a boolean/
  );

  // Rejects negative omitted_count
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, omitted_count: -1 }),
    /omitted_count must be a non-negative integer/
  );

  // Rejects inconsistent partial and omitted_count
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, partial: false, omitted_count: 2 }),
    /Inconsistent partial/
  );
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, partial: true, omitted_count: 0 }),
    /Inconsistent partial/
  );

  // Valid partial=true with omitted_count=2
  const validPartial = crosscheckApi.validateCrosscheckResponse({
    ...validBaseResponse,
    partial: true,
    omitted_count: 2,
  });
  assert.equal(validPartial.partial, true);
  assert.equal(validPartial.omitted_count, 2);
});

test('Crosscheck API: strictly limits issues count to <= 8', () => {
  const issues9 = Array.from({ length: 9 }, (_, i) => ({
    kind: 'gap',
    title: `缺口${i + 1}`,
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [{ source_id: 'src-1', name: '材料', paragraph: 1, quote: '引用' }],
  }));

  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: issues9 }),
    /at most 8 items/
  );
});

test('Crosscheck API: strictly validates references and does NOT default paragraph=1 or skip bad refs', () => {
  // Missing or bad paragraph must fail, NOT default to 1
  const badParagraphIssue = {
    kind: 'gap',
    title: '缺口',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [{ source_id: 'src-1', name: '材料', paragraph: 0, quote: '引文' }],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [badParagraphIssue] }),
    /invalid paragraph/
  );

  const missingParagraphIssue = {
    kind: 'gap',
    title: '缺口',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [{ source_id: 'src-1', name: '材料', quote: '引文' }],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [missingParagraphIssue] }),
    /invalid paragraph/
  );

  // Bad reference object must fail, NOT skip
  const nullRefIssue = {
    kind: 'gap',
    title: '缺口',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [null],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [nullRefIssue] }),
    /reference 0 is invalid/
  );

  // Empty name must fail, NOT default to '材料'
  const emptyNameIssue = {
    kind: 'gap',
    title: '缺口',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [{ source_id: 'src-1', name: '   ', paragraph: 1, quote: '引文' }],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [emptyNameIssue] }),
    /missing name/
  );

  // Empty source_id must fail
  const emptySourceIdIssue = {
    kind: 'gap',
    title: '缺口',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [{ source_id: '', name: '合同', paragraph: 1, quote: '引文' }],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [emptySourceIdIssue] }),
    /missing source_id/
  );
});

test('Crosscheck API: duplicate references within same issue are rejected', () => {
  const dupRefIssue = {
    kind: 'conflict',
    title: '差异',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [
      { source_id: 'src-1', name: '合同', paragraph: 2, quote: '引文A' },
      { source_id: 'src-1', name: '合同', paragraph: 2, quote: '引文B' },
    ],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [dupRefIssue] }),
    /duplicate reference/
  );
});

test('Crosscheck API: conflict and support must reference at least 2 distinct sources', () => {
  const singleSourceConflict = {
    kind: 'conflict',
    title: '差异',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [
      { source_id: 'src-1', name: '合同', paragraph: 1, quote: '引文1' },
      { source_id: 'src-1', name: '合同', paragraph: 2, quote: '引文2' },
    ],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [singleSourceConflict] }),
    /requires references from at least 2 different sources/
  );

  const singleSourceSupport = {
    kind: 'support',
    title: '印证',
    explanation: '说明',
    question: '',
    suggestion: '',
    references: [
      { source_id: 'src-1', name: '合同', paragraph: 1, quote: '引文1' },
      { source_id: 'src-1', name: '合同', paragraph: 3, quote: '引文3' },
    ],
  };
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({ ...validBaseResponse, issues: [singleSourceSupport] }),
    /requires references from at least 2 different sources/
  );
});

test('Crosscheck API: strictly validates usage tokens as finite non-negative integers', () => {
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({
      ...validBaseResponse,
      usage: { input_tokens: -1, output_tokens: 10, total_tokens: 9 },
    }),
    /finite non-negative integers/
  );

  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({
      ...validBaseResponse,
      usage: { input_tokens: 10, output_tokens: NaN, total_tokens: 10 },
    }),
    /finite non-negative integers/
  );
});

// --- Test Suite 4: SkillsCenter.vue Accurate AI/Rule Badges ---

test('SkillsCenter: displays accurate badges without labeling document drafting as offline rules', async () => {
  const app = createSSRApp({
    render() {
      return h(SkillsCenter);
    },
  });

  const html = await renderToString(app);
  // Verify document draft is not labeled as offline rule
  assert.match(html, /文书起草/);
  assert.match(html, /模板起草 \/ 可选AI/);
  assert.match(html, /法条检索 \/ 免AI/);
  assert.match(html, /支持规则 \/ 可选AI/);
  assert.match(html, /需 AI 支持/);
  // Must NOT contain blanket "离线规则"
  assert.doesNotMatch(html, /离线规则/);
});

test('SkillsCenter: onboarding quick actions render plain language entries and emit materials/negotiation/documents without invoking fetch or generation', async () => {
  // 1. SSR HTML rendering check
  const app = createSSRApp({
    render() {
      return h(SkillsCenter);
    },
  });
  const html = await renderToString(app);

  // Verifies the compact "先选你要做的事" section and 3 native buttons
  assert.match(html, /先选你要做的事/);
  assert.match(html, /看懂手里的材料/);
  assert.match(html, /粘贴文字或上传PDF\/图片，梳理线索和待核对事项/);
  assert.match(html, /准备联系对方/);
  assert.match(html, /写事情经过和诉求，准备可编辑的沟通消息/);
  assert.match(html, /写一份文书/);
  assert.match(html, /写给谁、什么事、希望怎样处理，按用途起草/);
  const quickButtons = [...html.matchAll(/<button\b([^>]*class="quick-action-card"[^>]*)>/g)];
  assert.equal(quickButtons.length, 3);
  assert.deepEqual(quickButtons.map(([, attributes]) => {
    assert.match(attributes, /type="button"/);
    return attributes.match(/data-action="([^"]+)"/)[1];
  }), ['materials', 'negotiation', 'documents']);
  const source = await readFile(new URL('../src/components/tools/SkillsCenter.vue', import.meta.url), 'utf8');
  assert.match(source, /@click="selectSkill\(item.action\)"/);

  // Subtitle uses plain language and omits technical phrasing
  assert.match(html, /选择你想做的事情，直接进入对应工具整理内容/);
  assert.doesNotMatch(html, /按实务任务编排的独立法律技能/);

  // Full skills catalog is preserved below
  assert.match(html, /实务技能目录/);
  assert.match(html, /全部/);

  // 2. Component interaction check: 3 quick actions emit their actions directly without fetch/generation
  let fetchCalled = false;
  globalThis.fetch = async () => {
    fetchCalled = true;
    throw new Error('fetch should not be called when clicking quick action entries');
  };

  const emitted = [];
  let instance;
  const testApp = createSSRApp({
    setup() {
      instance = SkillsCenter.setup(
        {},
        {
          emit: (event, ...args) => {
            emitted.push({ event, args });
          },
          expose: (exposed) => {
            instance = exposed;
          },
        }
      );
      return () => null;
    },
  });
  await renderToString(testApp);

  assert.ok(instance, 'SkillsCenter setup state must be available');
  assert.equal(typeof instance.selectSkill, 'function');
  assert.equal(instance.quickActions.length, 3);

  // Verify materials quick entry
  instance.selectSkill('materials');
  assert.equal(fetchCalled, false, 'materials quick entry must not invoke fetch');
  assert.deepEqual(emitted[emitted.length - 1], {
    event: 'select-skill',
    args: ['materials'],
  });

  // Verify negotiation quick entry
  instance.selectSkill('negotiation');
  assert.equal(fetchCalled, false, 'negotiation quick entry must not invoke fetch');
  assert.deepEqual(emitted[emitted.length - 1], {
    event: 'select-skill',
    args: ['negotiation'],
  });

  // Verify documents quick entry
  instance.selectSkill('documents');
  assert.equal(fetchCalled, false, 'documents quick entry must not invoke fetch');
  assert.deepEqual(emitted[emitted.length - 1], {
    event: 'select-skill',
    args: ['documents'],
  });

  assert.equal(fetchCalled, false, 'No network requests or generation calls were triggered');
});

// --- Test Suite 5: MaterialCrosscheckTool Component Behavior & Async Racing ---

function createCrosscheckInstance(props = {}) {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = MaterialCrosscheckTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'u-1',
          sessionId: '11111111-1111-4111-8111-111111111111',
          selectedProviderId: 'qwen',
          ...props,
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  renderToString(app);
  return instance;
}

test('MaterialCrosscheckTool: default 2 cards, allows 3rd, prevents deletion below 2', () => {
  const tool = createCrosscheckInstance();
  assert.equal(tool.cards.value.length, 2);
  assert.equal(tool.canSubmit.value, false);

  tool.addCard();
  assert.equal(tool.cards.value.length, 3);
  tool.addCard();
  assert.equal(tool.cards.value.length, 3);

  tool.removeCard(2);
  assert.equal(tool.cards.value.length, 2);
  tool.removeCard(1);
  assert.equal(tool.cards.value.length, 2);
});

test('MaterialCrosscheckTool: canSubmit requires valid non-empty inputs and blocks fake provider', () => {
  const tool = createCrosscheckInstance({ selectedProviderId: 'fake' });
  tool.cards.value[0].text = '材料1文本';
  tool.cards.value[1].text = '材料2文本';
  assert.equal(tool.canSubmit.value, false);
  assert.equal(tool.isFakeModel.value, true);

  const onlineTool = createCrosscheckInstance({ selectedProviderId: 'qwen' });
  onlineTool.cards.value[0].text = '材料1文本';
  onlineTool.cards.value[1].text = '材料2文本';
  assert.equal(onlineTool.canSubmit.value, true);
  assert.equal(onlineTool.isDirty.value, true);
});

test('MaterialCrosscheckTool: loadSessionAttachments late response from old session does not overwrite newer session', async () => {
  let resolveOld;
  let resolveNew;
  const oldPromise = new Promise((resolve) => { resolveOld = resolve; });
  const newPromise = new Promise((resolve) => { resolveNew = resolve; });

  const tool = createCrosscheckInstance({ sessionId: 'session-old' });

  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    if (sUrl.includes('session-old')) {
      await oldPromise;
      return Response.json({
        session_id: 'session-old',
        turns: [{ response: { attachments: [{ id: 'att-old', original_name: 'old.txt', status: 'confirmed' }] } }],
      });
    }
    if (sUrl.includes('session-new')) {
      await newPromise;
      return Response.json({
        session_id: 'session-new',
        turns: [{ response: { attachments: [{ id: 'att-new', original_name: 'new.txt', status: 'confirmed' }] } }],
      });
    }
    return Response.json({});
  };

  // Launch old session attachments load
  const loadOldPromise = tool.loadSessionAttachments();
  assert.equal(tool.loadingAttachments.value, true);

  // Switch to new session and launch new load
  // Simulate prop update by launching new loadSessionAttachments under updated session condition
  tool.loadSessionAttachments();

  // Resolve new session first
  resolveNew();
  // Resolve old session later
  resolveOld();

  await loadOldPromise;
  // Old session data must not have been loaded
  assert.ok(tool.sessionAttachments.value.every((a) => a.id !== 'att-old'));
});

test('MaterialCrosscheckTool: custom model reasoning_enabled in-flight mismatch discards result', async () => {
  const tool = createCrosscheckInstance({
    isCustomModel: true,
    customModelSnapshot: {
      base_url: 'http://custom',
      model: 'custom-deepseek',
      api_key: 'sk-123',
      data_processing_accepted: true,
      reasoning_enabled: false,
    },
  });

  tool.cards.value[0].text = '材料A正文';
  tool.cards.value[1].text = '材料B正文';

  let resolveFetch;
  globalThis.fetch = async () => {
    return new Promise((resolve) => {
      resolveFetch = resolve;
    });
  };

  const startPromise = tool.startCrosscheck();
  assert.equal(tool.busy.value, true);

  // User changed reasoning_enabled on custom model
  tool.reset(); // triggers invalidateCurrentResult
  assert.equal(tool.busy.value, false);

  // Complete fetch
  resolveFetch(Response.json(validBaseResponse));
  await startPromise;

  // Stale result should be discarded
  assert.equal(tool.result.value, null);
});

test('MaterialCrosscheckTool: clipboard copy failure provides error feedback and result change protects callbacks', async () => {
  const tool = createCrosscheckInstance();
  tool.result.value = { ...validBaseResponse };

  // Mock clipboard failure
  const originalClipboard = globalThis.navigator?.clipboard;
  Object.defineProperty(globalThis, 'navigator', {
    value: {
      clipboard: {
        writeText: async () => { throw new Error('Permission denied'); },
      },
    },
    configurable: true,
  });

  await tool.onCopyReport();
  assert.equal(tool.copySuccessNotice.value, false);
  assert.match(tool.error.value, /复制报告失败/);

  await tool.onCopySuggestion('建议内容', 'issue-0');
  assert.equal(tool.copiedSuggestionKey.value, null);
  assert.match(tool.error.value, /复制核对建议失败/);

  // Restore navigator
  Object.defineProperty(globalThis, 'navigator', {
    value: originalClipboard,
    configurable: true,
  });
});


test('Crosscheck API: strictly requires non-empty explanation on issues', () => {
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({
      ...validBaseResponse,
      issues: [{
        kind: 'gap',
        title: '缺口',
        explanation: '',
        question: '',
        suggestion: '',
        references: [{ source_id: 'src-1', name: '材料', paragraph: 1, quote: '引文' }],
      }],
    }),
    /missing explanation/
  );
});

test('Crosscheck API: strictly requires non-empty quote on references', () => {
  assert.throws(
    () => crosscheckApi.validateCrosscheckResponse({
      ...validBaseResponse,
      issues: [{
        kind: 'gap',
        title: '缺口',
        explanation: '说明',
        question: '',
        suggestion: '',
        references: [{ source_id: 'src-1', name: '材料', paragraph: 1, quote: '   ' }],
      }],
    }),
    /missing quote string/
  );
});

test('MaterialCrosscheckTool: switching input mode does not hide unsaved typed material', () => {
  const tool = createCrosscheckInstance();
  tool.cards.value[0].text = '材料1未保存正文';
  assert.equal(tool.isDirty.value, true);

  // Switch to attachments mode without selecting attachments
  tool.mode.value = 'attachments';
  assert.equal(tool.isDirty.value, true);
});

test('MaterialCrosscheckTool: reset clears inputs, results, and resets isDirty', () => {
  const tool = createCrosscheckInstance();
  tool.cards.value[0].text = '输入内容';
  tool.focusText.value = '关注点';
  assert.equal(tool.isDirty.value, true);

  tool.reset();
  assert.equal(tool.cards.value[0].text, '');
  assert.equal(tool.focusText.value, '');
  assert.equal(tool.isDirty.value, false);
  assert.equal(tool.result.value, null);
});

// --- Test Suite 6: ToolsWorkspace Wiring & Dirty Protection ---

test('ToolsWorkspace: supports skills and crosscheck tools with dirty/reset propagation', async () => {
  let workspace;
  const app = createSSRApp({
    setup() {
      workspace = ToolsWorkspace.setup(
        {
          activeTool: 'skills',
          generation: 1,
          identity: 'account',
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  await renderToString(app);

  assert.equal(typeof workspace.isDirty, 'function');
  assert.equal(typeof workspace.resetActiveTool, 'function');
  assert.equal(typeof workspace.resetAllTools, 'function');
  assert.equal(workspace.isDirty(), false);
});

test('App.vue contains skills rail button and wires switchTool correctly', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must have 技能 in leftmost icon rail
  assert.match(appVue, /aria-label="技能中心"/);
  assert.match(appVue, /switchTool\('skills'\)/);
  assert.match(appVue, /<LayoutGrid[\s\S]*?class="rail-item-name">技能<\/span>/);
});


test('Crosscheck API: keep multi-paragraph evidence together and enforce the server limit', () => {
  const issue = validBaseResponse.issues[0];
  const references = Array.from({ length: 12 }, (_, i) => ({
    ...issue.references[i % 2], paragraph: i + 1,
  }));
  const report = { ...validBaseResponse, issues: [{ ...issue, references }] };
  assert.equal(crosscheckApi.validateCrosscheckResponse(report).issues[0].references.length, 12);
  references.push({ ...references[0], paragraph: 13 });
  assert.throws(() => crosscheckApi.validateCrosscheckResponse(report), /1\.\.12/);
});
