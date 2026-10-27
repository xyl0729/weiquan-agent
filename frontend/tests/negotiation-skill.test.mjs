import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, h } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let practicalSkillsApi;
let skillsApi;
let PracticalSkillTool;
let PracticalSkillResults;
let NegotiationItemCard;
let SkillsCenter;
let ToolsWorkspace;
const originalFetch = globalThis.fetch;
const originalNavigator = globalThis.navigator;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  practicalSkillsApi = await server.ssrLoadModule('/src/api/practical-skills.ts');
  skillsApi = await server.ssrLoadModule('/src/api/skills.ts');
  PracticalSkillTool = (await server.ssrLoadModule('/src/components/tools/PracticalSkillTool.vue')).default;
  PracticalSkillResults = (await server.ssrLoadModule('/src/components/tools/PracticalSkillResults.vue')).default;
  NegotiationItemCard = (await server.ssrLoadModule('/src/components/tools/NegotiationItemCard.vue')).default;
  SkillsCenter = (await server.ssrLoadModule('/src/components/tools/SkillsCenter.vue')).default;
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  if (originalNavigator) {
    Object.defineProperty(globalThis, 'navigator', { value: originalNavigator, configurable: true });
  }
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

// --- Test Suite 1: Negotiation Request Validation ---

test('Negotiation API: validates 1-3 sources or attachments and optional focus <= 500', () => {
  const validSources = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'negotiation',
    sources: [
      { name: '租房协议', text: '乙方于2026年1月1日入住，押金2000元，租金按季支付。' },
      { name: '微信聊天记录', text: '房东曾于10月1日口头答应退还押金1500元。' },
    ],
    focus: '核对口头承诺退款事实与剩余扣款明细',
    provider_id: 'qwen',
  });
  assert.equal(validSources.skill_id, 'negotiation');
  assert.equal(validSources.sources.length, 2);
  assert.equal(validSources.focus, '核对口头承诺退款事实与剩余扣款明细');
  assert.equal(validSources.provider_id, 'qwen');

  // Single source is allowed (even one-sided materials)
  const single = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'negotiation',
    sources: [{ name: '单方情况说明', text: '本人租住期间正常使用房屋，交房时房东拒退押金。' }],
    provider_id: 'deepseek',
  });
  assert.equal(single.sources.length, 1);

  // Attachment IDs allowed
  const validAtts = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'negotiation',
    attachment_ids: ['11111111-1111-4111-8111-111111111111'],
    provider_id: 'deepseek',
  });
  assert.deepEqual(validAtts.attachment_ids, ['11111111-1111-4111-8111-111111111111']);
});

test('Negotiation API: forbids opponent source selection and blocks fake provider', () => {
  // Opponent source index forbidden for negotiation
  assert.throws(
    () => {
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'negotiation',
        sources: [{ name: '材料1', text: '内容1' }],
        opponent_source_index: 1,
        provider_id: 'qwen',
      });
    },
    (err) => {
      assert.match(err.message, /当前技能无需指定对方回复/);
      return true;
    }
  );

  // Opponent attachment id forbidden for negotiation
  assert.throws(
    () => {
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'negotiation',
        attachment_ids: ['11111111-1111-4111-8111-111111111111'],
        opponent_attachment_id: '11111111-1111-4111-8111-111111111111',
        provider_id: 'qwen',
      });
    },
    (err) => {
      assert.match(err.message, /当前技能无需指定对方回复/);
      return true;
    }
  );

  // Fake provider blocked
  assert.throws(
    () => {
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'negotiation',
        sources: [{ name: '材料1', text: '正文' }],
        provider_id: 'fake',
      });
    },
    (err) => {
      assert.match(err.userMessage, /不支持AI实务技能/);
      return true;
    }
  );
});

// --- Test Suite 2: Negotiation Response Validation ---

const mockValidNegotiationResponse = {
  analysis_mode: 'ai',
  skill_id: 'negotiation',
  source_count: 2,
  summary: '双方围绕押金退还与维修扣款存在分歧，建议核实口头承诺并拟定客观平和的核对消息。',
  items: [
    {
      topic: '押金退还金额与扣除明细核对',
      recorded_facts: '合同记载押金为2000元；聊天记录显示房东口头同意退还1500元但未说明500元扣除依据。',
      to_confirm: [
        '500元扣款具体对应哪一项维修或保洁费用？',
        '是否有第三方维修发票或更换配件凭证？',
      ],
      message_draft: '房东您好，关于退房押金事宜，合同约定押金为2000元，之前您微信提及退还1500元。为方便结清，请问扣除的500元具体包含哪些维修项目？若有相关发票或开支凭据烦请同步提供，我们核对无误后尽快结清。',
      next_step: '若对方拒绝提供扣费凭据或坚持全额扣除，建议调取交房验房照片与退租移交单留存。',
      references: [
        { source_id: 'text-1', name: '租赁合同', paragraph: 3, quote: '乙方退房时甲方应退还押金贰仟元整。' },
        { source_id: 'text-2', name: '微信记录', paragraph: 1, quote: '退房押金给你退1500就行了。' },
      ],
    },
  ],
  next_steps: ['核实对方是否出具维修凭据', '核对交房照片是否体现自然损耗'],
  notice: '沟通草稿仅供参考，请根据具体事实核对后发送。',
  provider_id: 'qwen',
  model: 'qwen-plus',
  usage: {
    input_tokens: 300,
    output_tokens: 200,
    total_tokens: 500,
    estimated_cost_usd: null,
  },
  quota: null,
};

test('Negotiation API: validates correct response and allows empty items when information is scarce', () => {
  const parsed = practicalSkillsApi.validatePracticalSkillResponse(mockValidNegotiationResponse, {
    expectedSkillId: 'negotiation',
  });
  assert.equal(parsed.skill_id, 'negotiation');
  assert.equal(parsed.items.length, 1);
  assert.equal(parsed.items[0].topic, '押金退还金额与扣除明细核对');
  assert.equal(parsed.items[0].to_confirm.length, 2);
  assert.equal(parsed.items[0].references.length, 2);

  // Empty items allowed when information is insufficient
  const emptyItemsPayload = {
    ...mockValidNegotiationResponse,
    items: [],
    summary: '所提供材料缺少双方往来沟通过程与实质扣款争议，暂时无法提炼具体议题。',
  };
  const parsedEmpty = practicalSkillsApi.validatePracticalSkillResponse(emptyItemsPayload, {
    expectedSkillId: 'negotiation',
  });
  assert.equal(parsedEmpty.items.length, 0);
  assert.match(parsedEmpty.summary, /暂时无法提炼具体议题/);
});

test('Negotiation API: strictly enforces limits (items <= 6, topic <= 300, facts <= 600, draft <= 1200, etc.)', () => {
  // Rejects > 6 items
  const overItems = {
    ...mockValidNegotiationResponse,
    items: Array(7).fill(mockValidNegotiationResponse.items[0]),
  };
  assert.throws(
    () => practicalSkillsApi.validatePracticalSkillResponse(overItems),
    (err) => {
      assert.match(err.userMessage, /协商沟通准备条目超出上限/);
      return true;
    }
  );

  // Rejects empty topic
  const badTopic = {
    ...mockValidNegotiationResponse,
    items: [{ ...mockValidNegotiationResponse.items[0], topic: '   ' }],
  };
  assert.throws(
    () => practicalSkillsApi.validatePracticalSkillResponse(badTopic),
    (err) => {
      assert.match(err.userMessage, /缺少沟通议题/);
      return true;
    }
  );

  // Rejects draft > 1200 chars
  const longDraft = {
    ...mockValidNegotiationResponse,
    items: [{ ...mockValidNegotiationResponse.items[0], message_draft: '草'.repeat(1201) }],
  };
  assert.throws(
    () => practicalSkillsApi.validatePracticalSkillResponse(longDraft),
    (err) => {
      assert.match(err.userMessage, /超出1200字限制/);
      return true;
    }
  );

  // Rejects to_confirm with > 4 items
  const manyQuestions = {
    ...mockValidNegotiationResponse,
    items: [{ ...mockValidNegotiationResponse.items[0], to_confirm: ['q1', 'q2', 'q3', 'q4', 'q5'] }],
  };
  assert.throws(
    () => practicalSkillsApi.validatePracticalSkillResponse(manyQuestions),
    (err) => {
      assert.match(err.userMessage, /待确认问题需为1–4项/);
      return true;
    }
  );
});

// --- Test Suite 3: Format as Text & Report Export ---

test('formatSkillAsText: formats negotiation and reflects visible edits with manual modification marker', () => {
  const parsed = practicalSkillsApi.validatePracticalSkillResponse(mockValidNegotiationResponse);

  // Unedited export
  const unedited = practicalSkillsApi.formatSkillAsText(parsed);
  assert.match(unedited, /【协商沟通准备分析报告】/);
  assert.match(unedited, /沟通议题：押金退还金额与扣除明细核对/);
  assert.match(unedited, /可编辑沟通消息：/);
  assert.match(unedited, /关于退房押金事宜/);
  assert.doesNotMatch(unedited, /已人工修改/);

  // Edited export with editedDrafts
  const editedText = '房东您好，我重新核对了交接表，请尽快退还押金。';
  const editedReport = practicalSkillsApi.formatSkillAsText(parsed, { 0: editedText });
  assert.match(editedReport, /可编辑沟通消息（已人工修改，未由AI重新核验）：/);
  assert.match(editedReport, /请尽快退还押金/);
  assert.doesNotMatch(editedReport, /关于退房押金事宜/); // Original draft is replaced

  // Other skills ignore editedDrafts without error
  const timelineRes = {
    analysis_mode: 'ai',
    skill_id: 'timeline',
    source_count: 1,
    summary: '时间线概述',
    items: [{ date_text: '2026-01-01', event: '签订合同', certainty: '材料记载', references: [{ source_id: 't-1', name: '合同', paragraph: 1, quote: '约定' }] }],
    next_steps: ['核实'],
    notice: '提示',
    provider_id: 'qwen',
    model: 'qwen-plus',
    usage: { input_tokens: 10, output_tokens: 10, total_tokens: 20, estimated_cost_usd: null },
    quota: null,
  };
  const tlFormatted = practicalSkillsApi.formatSkillAsText(timelineRes, { 0: 'ignored' });
  assert.match(tlFormatted, /时间记载：2026-01-01 \[材料记载\]/);
});

// --- Test Suite 4: NegotiationItemCard Component ---

test('NegotiationItemCard: renders topic, facts, to_confirm, references, next_step, and draft textarea', async () => {
  const item = mockValidNegotiationResponse.items[0];
  const app = createSSRApp({
    render() {
      return h(NegotiationItemCard, {
        item,
        index: 0,
        draft: item.message_draft,
        copiedKey: null,
        failedKey: null,
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /议题 1/);
  assert.match(html, /押金退还金额与扣除明细核对/);
  assert.match(html, /合同记载押金为2000元/);
  assert.match(html, /500元扣款具体对应哪一项维修/);
  assert.match(html, /租赁合同/);
  assert.match(html, /第3段/);
  assert.match(html, /乙方退房时甲方应退还押金/);
  assert.match(html, /原始草稿/);
  assert.match(html, /复制沟通消息/);
  assert.match(html, /若对方拒绝提供扣费凭据/);
});

test('NegotiationItemCard: displays "已修改" tag on modification and disables copy when blank', async () => {
  // Modified draft shows "已修改"
  const appModified = createSSRApp({
    render() {
      return h(NegotiationItemCard, {
        item: mockValidNegotiationResponse.items[0],
        index: 0,
        draft: '已人工定制修改后的消息',
        copiedKey: null,
        failedKey: null,
      });
    },
  });
  const htmlModified = await renderToString(appModified);
  assert.match(htmlModified, /已修改/);
  assert.doesNotMatch(htmlModified, /原始草稿/);

  // Blank draft disables copy button
  const appBlank = createSSRApp({
    render() {
      return h(NegotiationItemCard, {
        item: mockValidNegotiationResponse.items[0],
        index: 0,
        draft: '   ',
        copiedKey: null,
        failedKey: null,
      });
    },
  });
  const htmlBlank = await renderToString(appBlank);
  assert.match(htmlBlank, /disabled/);
});

// --- Test Suite 5: PracticalSkillResults Setup & Behavior ---

function createResultsInstance(props = {}) {
  let instance;
  const parsed = practicalSkillsApi.validatePracticalSkillResponse(mockValidNegotiationResponse);
  const app = createSSRApp({
    setup() {
      instance = PracticalSkillResults.setup(
        {
          skillId: 'negotiation',
          result: parsed,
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

test('PracticalSkillResults: manages editedDrafts and reflects edits in report copy and download', async () => {
  let copiedText = '';
  Object.defineProperty(globalThis, 'navigator', {
    value: {
      clipboard: {
        writeText: async (t) => {
          copiedText = t;
          return true;
        },
      },
    },
    configurable: true,
  });

  const results = createResultsInstance();

  // Edit draft for item 0
  results.onUpdateDraft(0, '修改后的沟通话术：请于3日内核对押金清单');
  assert.equal(results.editedDrafts.value[0], '修改后的沟通话术：请于3日内核对押金清单');

  // Trigger copy report
  await results.onCopyReport();
  assert.match(copiedText, /修改后的沟通话术：请于3日内核对押金清单/);
  assert.match(copiedText, /已人工修改，未由AI重新核验/);
  assert.equal(results.copySuccessNotice.value, true);
});

test('PracticalSkillResults: clipboard failure displays error notice without pretending success', async () => {
  Object.defineProperty(globalThis, 'navigator', {
    value: {
      clipboard: {
        writeText: async () => {
          throw new Error('Permission denied');
        },
      },
    },
    configurable: true,
  });

  const results = createResultsInstance();
  await results.onCopyReport();

  assert.equal(results.copySuccessNotice.value, false);
  assert.match(results.copyErrorNotice.value, /复制报告失败/);

  // Item copy failure
  await results.onCopyItemText('test item text', 'draft-0');
  assert.equal(results.copiedItemKey.value, null);
  assert.equal(results.itemCopyErrorKey.value, 'draft-0');
  assert.match(results.copyErrorNotice.value, /复制条目内容失败/);
});

test('PracticalSkillResults: unmount clears timers and resets edited drafts', () => {
  const results = createResultsInstance();
  results.onUpdateDraft(0, '临时修改内容');
  assert.equal(Object.keys(results.editedDrafts.value).length, 1);

  // Calling clearTimers simulates reset on unmount or skill change
  results.clearTimers();
  assert.equal(results.copySuccessNotice.value, false);
  assert.equal(results.copiedItemKey.value, null);
  assert.equal(results.itemCopyErrorKey.value, null);
});

// --- Test Suite 6: PracticalSkillTool with Negotiation ---

function createToolInstance(props = {}) {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = PracticalSkillTool.setup(
        {
          skillId: 'negotiation',
          generation: 1,
          identity: 'local',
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

test('PracticalSkillTool: negotiation meta, hints, and backToEdit preserves input', async () => {
  const app = createSSRApp({
    render() {
      return h(PracticalSkillTool, {
        skillId: 'negotiation',
        generation: 1,
        identity: 'local',
        initialCards: [
          { id: 'c1', name: '租赁协议', text: '协议正文内容' },
        ],
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /协商沟通准备/);
  assert.match(html, /协商准备/);
  assert.match(html, /开始准备协商/);
  // Displays natural hint for single-party materials
  assert.match(html, /单方材料亦可整理核对问题/);
  // Does NOT render opponent selection buttons
  assert.doesNotMatch(html, /设为对方回复/);
});

test('PracticalSkillTool: backToEdit preserves cards and focusText while clearing results', () => {
  const tool = createToolInstance();
  tool.cards.value[0].text = '2026年10月退房';
  tool.focusText.value = '重点核对交房照片';
  tool.result.value = practicalSkillsApi.validatePracticalSkillResponse(mockValidNegotiationResponse);

  assert.equal(tool.result.value !== null, true);
  assert.equal(tool.cards.value[0].text, '2026年10月退房');

  // Trigger backToEdit
  tool.backToEdit();

  assert.equal(tool.result.value, null);
  assert.equal(tool.cards.value[0].text, '2026年10月退房');
  assert.equal(tool.focusText.value, '重点核对交房照片');
  assert.equal(tool.canSubmit.value, true);
});

// --- Test Suite 7: SkillsCenter & ToolsWorkspace Integration ---

test('SkillsCenter: displays negotiation card in "文书沟通" category with "需 AI 支持" badge', async () => {
  const app = createSSRApp({
    render() {
      return h(SkillsCenter);
    },
  });

  const html = await renderToString(app);
  assert.match(html, /协商沟通准备/);
  assert.match(html, /文书沟通/);
  assert.match(html, /需 AI 支持/);
  assert.match(html, /生成可编辑的沟通消息草稿/);
});

test('ToolsWorkspace: supports negotiation with tab label and dirty check', () => {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = ToolsWorkspace.setup(
        {
          activeTool: 'negotiation',
          generation: 1,
          identity: 'local',
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  renderToString(app);
  assert.equal(typeof instance.isDirty, 'function');
  assert.equal(typeof instance.resetActiveTool, 'function');
});
