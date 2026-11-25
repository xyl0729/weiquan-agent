import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, h, reactive, nextTick } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let practicalSkillsApi;
let PracticalSkillTool;
let PracticalSkillResults;
let ToolsWorkspace;
let App;
const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  practicalSkillsApi = await server.ssrLoadModule('/src/api/practical-skills.ts');
  PracticalSkillTool = (await server.ssrLoadModule('/src/components/tools/PracticalSkillTool.vue')).default;
  PracticalSkillResults = (await server.ssrLoadModule('/src/components/tools/PracticalSkillResults.vue')).default;
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  App = (await server.ssrLoadModule('/src/live/App.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

// --- Test Suite 1: Request Validation ---

test('Practical Skills API: validates 1-3 sources and character/paragraph limits', () => {
  const valid = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'timeline',
    sources: [
      { name: '合同', text: '双方于2026年1月1日签订房屋租赁合同。' },
      { name: '转账凭证', text: '2026年1月2日转账押金2000元。' },
    ],
    focus: '重点梳理租赁与交房时间',
    provider_id: 'qwen',
  });
  assert.equal(valid.skill_id, 'timeline');
  assert.equal(Array.isArray(valid.sources), true);
  assert.equal(valid.sources.length, 2);
  assert.equal(valid.provider_id, 'qwen');
  assert.equal(valid.focus, '重点梳理租赁与交房时间');

  // Single source is allowed (1..3)
  const single = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'timeline',
    sources: [{ name: '唯一材料', text: '2026年5月发生漏水。' }],
    provider_id: 'deepseek',
  });
  assert.equal(single.sources.length, 1);

  // Rejects 0 sources
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [],
        provider_id: 'qwen',
      }),
    /请选择1–3份文本或已确认附件/
  );

  // Rejects > 3 sources
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [
          { name: '1', text: 'a' },
          { name: '2', text: 'b' },
          { name: '3', text: 'c' },
          { name: '4', text: 'd' },
        ],
        provider_id: 'qwen',
      }),
    /请选择1–3份文本或已确认附件/
  );

  // Rejects empty name
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '   ', text: '正文' }],
        provider_id: 'qwen',
      }),
    /填写名称/
  );

  // Rejects empty text
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '材料', text: '   ' }],
        provider_id: 'qwen',
      }),
    /正文不能为空/
  );

  // Rejects > 12000 chars
  const longText = 'a'.repeat(12001);
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '超长材料', text: longText }],
        provider_id: 'qwen',
      }),
    /不能超过12000字/
  );
});

test('Practical Skills API: validates attachment_ids and rejects UUID duplicates/invalid format', () => {
  const valid = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'issues',
    attachment_ids: ['a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d'],
    provider_id: 'qwen',
  });
  assert.equal(valid.attachment_ids.length, 1);

  // Rejects invalid UUID
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'issues',
        attachment_ids: ['not-a-uuid'],
        provider_id: 'qwen',
      }),
    /选中的附件标识格式无效/
  );

  // Rejects duplicates
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'issues',
        attachment_ids: [
          'a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d',
          'a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d',
        ],
        provider_id: 'qwen',
      }),
    /不能重复选择附件/
  );
});

test('Practical Skills API: enforces mutual exclusivity of sources/attachments and providers, and blocks fake', () => {
  // Rejects both sources and attachments
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '材料', text: '文本' }],
        attachment_ids: ['a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d'],
        provider_id: 'qwen',
      }),
    /两种来源不能混用/
  );

  // Rejects both provider_id and custom_provider
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '材料', text: '文本' }],
        provider_id: 'qwen',
        custom_provider: {
          base_url: 'https://api.openai.com/v1',
          model: 'gpt-4o',
          api_key: 'sk-xxx',
          data_processing_accepted: true,
          reasoning_enabled: false,
        },
      }),
    /平台模型与自有API只能选择一种/
  );

  // Rejects fake provider
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '材料', text: '文本' }],
        provider_id: 'fake',
      }),
    /当前模型不支持AI实务技能/
  );
});

test('Practical Skills API: reply-analysis requires opponent source, other skills forbid it', () => {
  // Reply analysis without opponent throws
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'reply-analysis',
        sources: [
          { name: '材料1', text: '诉求' },
          { name: '材料2', text: '答复' },
        ],
        provider_id: 'qwen',
      }),
    /请指定哪份文字是对方回复/
  );

  // Reply analysis with valid opponent index succeeds
  const validReplyText = practicalSkillsApi.validatePracticalSkillRequest({
    skill_id: 'reply-analysis',
    sources: [
      { name: '材料1', text: '诉求' },
      { name: '材料2', text: '答复' },
    ],
    opponent_source_index: 2,
    provider_id: 'qwen',
  });
  assert.equal(validReplyText.opponent_source_index, 2);

  // Reply analysis with out-of-range index throws
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'reply-analysis',
        sources: [
          { name: '材料1', text: '诉求' },
          { name: '材料2', text: '答复' },
        ],
        opponent_source_index: 3,
        provider_id: 'qwen',
      }),
    /请指定哪份文字是对方回复/
  );

  // Non-reply skills forbid opponent source
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillRequest({
        skill_id: 'timeline',
        sources: [{ name: '材料', text: '文本' }],
        opponent_source_index: 1,
        provider_id: 'qwen',
      }),
    /当前技能无需指定对方回复/
  );
});

// --- Test Suite 2: Response Validation & Items ---

const validUsage = {
  input_tokens: 150,
  output_tokens: 80,
  total_tokens: 230,
  estimated_cost_usd: 0.001,
};

test('Practical Skills API: validates Timeline response and formats text', () => {
  const timelineResponse = {
    analysis_mode: 'ai',
    skill_id: 'timeline',
    source_count: 2,
    summary: '根据合同与聊天记录整理了关键事件经过。',
    items: [
      {
        date_text: '2026年1月1日',
        event: '双方签订房屋租赁合同，约定租金及押金。',
        certainty: '材料记载',
        references: [
          {
            source_id: 'text-1',
            name: '房屋租赁合同',
            paragraph: 1,
            quote: '甲方出租房屋给乙方，租期自2026年1月1日起。',
          },
        ],
      },
      {
        date_text: '时间不明（约2026年3月中旬）',
        event: '租客微信联系房东反映水管漏水并要求维修。',
        certainty: '单方陈述',
        references: [
          {
            source_id: 'text-2',
            name: '微信聊天记录',
            paragraph: 2,
            quote: '师傅您好，卫生间水管一直在漏水，麻烦来看看。',
          },
        ],
      },
    ],
    next_steps: ['核实3月份漏水报修的准确日期', '保存维修师傅上门检查收据'],
    notice: '本结果为材料整理，不认定法律责任。',
    provider_id: 'qwen',
    model: 'qwen-plus',
    usage: validUsage,
    quota: null,
  };

  const parsed = practicalSkillsApi.validatePracticalSkillResponse(
    timelineResponse,
    { expectedSkillId: 'timeline' }
  );
  assert.equal(parsed.skill_id, 'timeline');
  assert.equal(parsed.items.length, 2);

  const formatted = practicalSkillsApi.formatSkillAsText(parsed);
  assert.match(formatted, /【事件时间线分析报告】/);
  assert.match(formatted, /2026年1月1日/);
  assert.match(formatted, /房屋租赁合同/);
});

test('Practical Skills API: validates Issues response', () => {
  const issuesResponse = {
    analysis_mode: 'ai',
    skill_id: 'issues',
    source_count: 2,
    summary: '梳理出租金退还与扣除修缮费用的核心争议。',
    items: [
      {
        question: '房东扣除2000元押金是否有事实及合同依据？',
        recorded_positions: [
          '房东主张水管漏水导致地板损坏需扣款',
          '租客主张属于自然老化且已及时报修',
        ],
        to_verify: '漏水起因是管道老化还是租客使用不当',
        suggestion: '调取物业报修记录及专业维修人员评估意见',
        references: [
          {
            source_id: 'text-1',
            name: '合同',
            paragraph: 4,
            quote: '自然老化损坏由甲方承担维修义务。',
          },
        ],
      },
    ],
    next_steps: ['向物业索取报修工单'],
    notice: '本结果不认定胜负。',
    provider_id: 'qwen',
    model: 'qwen-plus',
    usage: validUsage,
    quota: null,
  };

  const parsed = practicalSkillsApi.validatePracticalSkillResponse(
    issuesResponse,
    { expectedSkillId: 'issues' }
  );
  assert.equal(parsed.items.length, 1);
  assert.equal(parsed.items[0].recorded_positions.length, 2);
});

test('Practical Skills API: validates Evidence Gaps response', () => {
  const gapsResponse = {
    analysis_mode: 'ai',
    skill_id: 'evidence-gaps',
    source_count: 1,
    summary: '针对主张退还押金诉求，存在报修通知送达证明的缺口。',
    items: [
      {
        claim: '要求全额退还押金2000元',
        known_clues: '微信聊天记录中租客发送了漏水照片',
        needed_materials: ['房东收到报修的明确回复或电话录音', '物业交接单据'],
        purpose: '证明租客已尽合理通知义务，非故意拖延',
        collection_tip: '导出微信完整聊天记录并备份至本地',
        references: [
          {
            source_id: 'text-1',
            name: '聊天',
            paragraph: 1,
            quote: '图片已发送给您。',
          },
        ],
      },
    ],
    next_steps: ['去物业管理处调取报修单'],
    notice: '本结果为证据线索整理。',
    provider_id: 'qwen',
    model: 'qwen-plus',
    usage: validUsage,
    quota: null,
  };

  const parsed = practicalSkillsApi.validatePracticalSkillResponse(
    gapsResponse,
    { expectedSkillId: 'evidence-gaps' }
  );
  assert.equal(parsed.items.length, 1);
  assert.equal(parsed.items[0].needed_materials.length, 2);
});

test('Practical Skills API: validates Reply Analysis response and requires opponent source reference', () => {
  const replyResponse = {
    analysis_mode: 'ai',
    skill_id: 'reply-analysis',
    source_count: 2,
    summary: '对方提出了未按期通知抗辩，拆解其理由并给出应对方向。',
    items: [
      {
        statement: '是你自己一直没跟我说水管坏了，退房时才提，所以扣款。',
        interpretation: '对方抗辩租客怠于通知造成损害扩大',
        check_question: '聊天记录中是否有更早日期的报修通知记录',
        response_direction: '出示3月15日首次微信提醒记录反驳对方说法',
        references: [
          {
            source_id: 'text-2', // Opponent source
            name: '对方答复邮件',
            paragraph: 1,
            quote: '是你自己一直没跟我说水管坏了。',
          },
        ],
      },
    ],
    next_steps: ['出示带时间戳的微信记录'],
    notice: '分析仅供维权准备参考。',
    provider_id: 'deepseek',
    model: 'deepseek-chat',
    usage: validUsage,
    quota: null,
  };

  // With matching expectedOpponentSourceId
  const parsed = practicalSkillsApi.validatePracticalSkillResponse(
    replyResponse,
    { expectedSkillId: 'reply-analysis', expectedOpponentSourceId: 'text-2' }
  );
  assert.equal(parsed.items.length, 1);

  // If items do not reference expectedOpponentSourceId, it must throw!
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(replyResponse, {
        expectedSkillId: 'reply-analysis',
        expectedOpponentSourceId: 'text-1', // Does not match text-2!
      }),
    /must reference the designated opponent reply/
  );
});

test('Practical Skills API: rejects skill_id mismatch, bad quotes, duplicate refs, and non-integer tokens', () => {
  const base = {
    analysis_mode: 'ai',
    skill_id: 'timeline',
    source_count: 1,
    summary: '概述',
    items: [],
    next_steps: [],
    notice: '',
    provider_id: 'qwen',
    model: 'qwen-plus',
    usage: validUsage,
    quota: null,
  };

  // Skill mismatch
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(base, {
        expectedSkillId: 'issues',
      }),
    /Task mismatch/
  );

  // Empty quote
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse({
        ...base,
        items: [
          {
            date_text: '2026-01-01',
            event: '签约',
            certainty: '材料记载',
            references: [
              {
                source_id: 's1',
                name: '合同',
                paragraph: 1,
                quote: '   ', // Empty quote!
              },
            ],
          },
        ],
      }),
    /missing quote string/
  );

  // Duplicate reference in same item
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse({
        ...base,
        items: [
          {
            date_text: '2026-01-01',
            event: '签约',
            certainty: '材料记载',
            references: [
              { source_id: 's1', name: '合同', paragraph: 1, quote: '引用1' },
              { source_id: 's1', name: '合同', paragraph: 1, quote: '引用2' },
            ],
          },
        ],
      }),
    /duplicate reference/
  );

  // Bad tokens
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse({
        ...base,
        usage: { ...validUsage, input_tokens: -5 },
      }),
    /Invalid token usage values/
  );
});

// --- Test Suite 3: Component Setup & Behavioral Guarantees ---

function createPracticalSkillInstance(props = {}) {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = PracticalSkillTool.setup(
        {
          skillId: 'timeline',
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

test('PracticalSkillTool: default 1 card, allows 3, prevents deletion below 1', () => {
  const tool = createPracticalSkillInstance();
  assert.equal(tool.cards.value.length, 1);

  tool.addCard();
  assert.equal(tool.cards.value.length, 2);

  tool.addCard();
  assert.equal(tool.cards.value.length, 3);

  // Exceeding 3 is blocked
  tool.addCard();
  assert.equal(tool.cards.value.length, 3);

  // Removing down to 1 is allowed
  tool.removeCard(2);
  assert.equal(tool.cards.value.length, 2);
  tool.removeCard(1);
  assert.equal(tool.cards.value.length, 1);

  // Removing below 1 is blocked
  tool.removeCard(0);
  assert.equal(tool.cards.value.length, 1);
});

test('PracticalSkillTool: adding or removing cards/attachments invalidates opponent selection', () => {
  const tool = createPracticalSkillInstance({ skillId: 'reply-analysis' });
  tool.addCard();
  assert.equal(tool.cards.value.length, 2);

  const card2Id = tool.cards.value[1].id;
  tool.selectOpponentCard(card2Id);
  assert.equal(tool.opponentCardId.value, card2Id);

  // Adding a card invalidates opponent selection!
  tool.addCard();
  assert.equal(tool.opponentCardId.value, null);

  // Re-selecting card 1
  const card1Id = tool.cards.value[0].id;
  tool.selectOpponentCard(card1Id);
  assert.equal(tool.opponentCardId.value, card1Id);

  // Removing card 3 invalidates opponent selection to prevent accidental shifting!
  tool.removeCard(2);
  assert.equal(tool.opponentCardId.value, null);
});

test('PracticalSkillTool: canSubmit blocks fake provider and requires valid input', () => {
  const fakeTool = createPracticalSkillInstance({ selectedProviderId: 'fake' });
  assert.equal(fakeTool.canSubmit.value, false);

  const onlineTool = createPracticalSkillInstance({ selectedProviderId: 'qwen' });
  assert.equal(onlineTool.canSubmit.value, false); // empty text

  onlineTool.cards.value[0].text = '材料正文';
  assert.equal(onlineTool.canSubmit.value, true);
});

test('PracticalSkillTool: switching input mode does not hide or discard unsaved typed material', () => {
  const tool = createPracticalSkillInstance();
  tool.cards.value[0].text = '这是未提交的材料内容';
  assert.equal(tool.isDirty.value, true);

  // Switch to attachments mode
  tool.mode.value = 'attachments';
  // isDirty must remain true because hidden cards contain unsaved text!
  assert.equal(tool.isDirty.value, true);

  // Switch back to cards
  tool.mode.value = 'cards';
  assert.equal(tool.cards.value[0].text, '这是未提交的材料内容');
});

test('PracticalSkillTool: reset clears inputs, results, and resets isDirty', () => {
  const tool = createPracticalSkillInstance();
  tool.cards.value[0].text = '测试正文';
  tool.focusText.value = '重点说明';
  assert.equal(tool.isDirty.value, true);

  tool.reset();
  assert.equal(tool.cards.value[0].text, '');
  assert.equal(tool.focusText.value, '');
  assert.equal(tool.isDirty.value, false);
});

test('PracticalSkillTool: switching mode cancels inflight analysis and blocks late response from backfilling', async () => {
  const tool = createPracticalSkillInstance({ sessionId: null });
  tool.cards.value[0].text = '材料1正文内容';
  assert.equal(tool.canSubmit.value, true);

  // Mock a delayed fetch response specifically for skill analysis
  let resolveFetch;
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/sessions/')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({ turns: [] }),
      };
    }
    return new Promise((resolve, reject) => {
      resolveFetch = () =>
        resolve({
          ok: true,
          status: 200,
          json: async () => ({
            analysis_mode: 'ai',
            skill_id: 'timeline',
            source_count: 1,
            summary: '迟到分析结果',
            items: [],
            next_steps: [],
            notice: '',
            provider_id: 'qwen',
            model: 'qwen-plus',
            usage: validUsage,
            quota: null,
          }),
        });
      if (options?.signal) {
        options.signal.addEventListener('abort', () => {
          const err = new Error('The operation was aborted');
          err.name = 'AbortError';
          reject(err);
        });
      }
    });
  };

  const analysisPromise = tool.startAnalysis();
  assert.equal(tool.busy.value, true);

  // Switch to attachments mode while request is in-flight
  tool.mode.value = 'attachments';

  // Mode switch must synchronously invalidate busy state
  assert.equal(tool.busy.value, false);

  // Delayed network response arrives
  if (resolveFetch) resolveFetch();
  await analysisPromise;

  // Crucial check: result must NOT be backfilled with the old text analysis
  assert.equal(tool.result.value, null);
  // Mode must remain attachments
  assert.equal(tool.mode.value, 'attachments');
});

test('PracticalSkillTool: backToEdit preserves all inputs, cleans up old result, and allows re-analysis', () => {
  const tool = createPracticalSkillInstance({ skillId: 'reply-analysis' });
  tool.cards.value[0].name = '劳动合同';
  tool.cards.value[0].text = '甲方支付乙方工资5000元。';
  tool.addCard();
  tool.cards.value[1].name = '答复函';
  tool.cards.value[1].text = '已全额支付，无拖欠。';
  tool.selectOpponentCard(tool.cards.value[1].id);
  tool.focusText.value = '核实工资条与银行流水';

  assert.equal(tool.canSubmit.value, true);

  // Simulate analysis success
  tool.result.value = {
    analysis_mode: 'ai',
    skill_id: 'reply-analysis',
    source_count: 2,
    summary: '对方主张已全额支付。',
    items: [],
    next_steps: [],
    notice: '',
    provider_id: 'qwen',
    model: 'qwen-plus',
    usage: validUsage,
    quota: null,
  };

  assert.equal(tool.result.value !== null, true);

  // User clicks "返回修改材料"
  tool.backToEdit();

  // Result is cleared so form reappears
  assert.equal(tool.result.value, null);

  // All inputs remain perfectly intact!
  assert.equal(tool.cards.value.length, 2);
  assert.equal(tool.cards.value[0].name, '劳动合同');
  assert.equal(tool.cards.value[0].text, '甲方支付乙方工资5000元。');
  assert.equal(tool.cards.value[1].name, '答复函');
  assert.equal(tool.cards.value[1].text, '已全额支付，无拖欠。');
  assert.equal(tool.opponentCardId.value, tool.cards.value[1].id);
  assert.equal(tool.focusText.value, '核实工资条与银行流水');
  assert.equal(tool.mode.value, 'cards');

  // Can immediately re-analyze
  assert.equal(tool.canSubmit.value, true);
});

test('PracticalSkillTool: renders real labels and clear aria-labels distinguishing 1, 2, and 3 cards', async () => {
  const app = createSSRApp({
    setup() {
      return () =>
        h(PracticalSkillTool, {
          skillId: 'timeline',
          generation: 1,
          identity: 'account',
          userId: 'u-1',
          sessionId: '11111111-1111-4111-8111-111111111111',
          selectedProviderId: 'qwen',
          initialCards: [
            { id: 'c1', name: '材料1', text: '文本1' },
            { id: 'c2', name: '材料2', text: '文本2' },
            { id: 'c3', name: '材料3', text: '文本3' },
          ],
        });
    },
  });

  const html = await renderToString(app);

  // Assert card 1, 2, 3 labels exist and distinguish 1/2/3
  assert.match(html, /材料 1 正文内容：/);
  assert.match(html, /材料 2 正文内容：/);
  assert.match(html, /材料 3 正文内容：/);

  // Assert card 1, 2, 3 textareas have distinct aria-labels
  assert.match(html, /aria-label="材料 1 正文内容"/);
  assert.match(html, /aria-label="材料 2 正文内容"/);
  assert.match(html, /aria-label="材料 3 正文内容"/);

  // Assert for="..." and id="..." connection
  assert.match(html, /for="mat-text-c1"/);
  assert.match(html, /id="mat-text-c1"/);
  assert.match(html, /for="mat-text-c2"/);
  assert.match(html, /id="mat-text-c2"/);
  assert.match(html, /for="mat-text-c3"/);
  assert.match(html, /id="mat-text-c3"/);
});

// --- Test Suite 4: PracticalSkillResults Behavioral Tests ---

const baseResult = {
  analysis_mode: 'ai',
  skill_id: 'timeline',
  source_count: 1,
  summary: '时间线概述',
  items: [
    {
      date_text: '2026年1月1日',
      event: '签署合同',
      certainty: '材料记载',
      references: [],
    },
  ],
  next_steps: ['步骤1'],
  notice: '声明',
  provider_id: 'qwen',
  model: 'qwen-plus',
  usage: validUsage,
  quota: null,
};

function createPracticalSkillResultsInstance(props = {}) {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = PracticalSkillResults.setup(
        {
          skillId: 'timeline',
          result: baseResult,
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

test('PracticalSkillResults: clipboard copy failure provides accessible error feedback and cleans stale notice', async () => {
  const resultsInstance = createPracticalSkillResultsInstance();

  const originalClipboard = globalThis.navigator?.clipboard;
  try {
    // 1. Mock clipboard failure on report copy
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        clipboard: {
          writeText: async () => {
            throw new Error('Clipboard denied');
          },
        },
      },
      configurable: true,
    });

    await resultsInstance.onCopyReport();
    assert.equal(resultsInstance.copySuccessNotice.value, false);
    assert.match(resultsInstance.copyErrorNotice.value, /复制.*失败/);

    // 2. Mock clipboard success
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        clipboard: {
          writeText: async () => true,
        },
      },
      configurable: true,
    });

    await resultsInstance.onCopyReport();
    assert.equal(resultsInstance.copySuccessNotice.value, true);
    assert.equal(resultsInstance.copyErrorNotice.value, '');

    // 3. Mock clipboard failure again - verifies stale success notice is cleared!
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

    await resultsInstance.onCopyReport();
    assert.equal(resultsInstance.copySuccessNotice.value, false);
    assert.match(resultsInstance.copyErrorNotice.value, /复制.*失败/);

    // 4. Test item copy failure
    await resultsInstance.onCopyItemText('2026年1月1日: 签署合同', 't-0');
    assert.equal(resultsInstance.copiedItemKey.value, null);
    assert.equal(resultsInstance.itemCopyErrorKey.value, 't-0');
    assert.match(resultsInstance.copyErrorNotice.value, /复制.*失败/);

    // 5. Test clearTimers cleans error state and notices
    resultsInstance.clearTimers();
    assert.equal(resultsInstance.copyErrorNotice.value, '');
    assert.equal(resultsInstance.itemCopyErrorKey.value, null);
    assert.equal(resultsInstance.copySuccessNotice.value, false);
  } finally {
    Object.defineProperty(globalThis, 'navigator', {
      value: originalClipboard,
      configurable: true,
    });
  }
});

test('PracticalSkillResults: unmount protection cancels timers and blocks delayed callbacks', async () => {
  const resultsInstance = createPracticalSkillResultsInstance();

  const originalClipboard = globalThis.navigator?.clipboard;
  try {
    let resolveWrite;
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        clipboard: {
          writeText: () =>
            new Promise((resolve) => {
              resolveWrite = resolve;
            }),
        },
      },
      configurable: true,
    });

    // Start a copy that is waiting for clipboard
    const copyPromise = resultsInstance.onCopyReport();

    // Trigger clearTimers as happens on unmount or result change
    resultsInstance.clearTimers();

    if (resolveWrite) resolveWrite(true);
    await copyPromise;

    // After cancel/unmount, success notice must not be set by stale sequence
    assert.equal(resultsInstance.copySuccessNotice.value, false);
  } finally {
    Object.defineProperty(globalThis, 'navigator', {
      value: originalClipboard,
      configurable: true,
    });
  }
});

test('PracticalSkillResults: cross-order copying clears previous notice and active timer without leaking stale state', async () => {
  const resultsInstance = createPracticalSkillResultsInstance();

  const originalClipboard = globalThis.navigator?.clipboard;
  try {
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        clipboard: {
          writeText: async () => true,
        },
      },
      configurable: true,
    });

    // 1. Copy report succeeds -> copySuccessNotice is true
    await resultsInstance.onCopyReport();
    assert.equal(resultsInstance.copySuccessNotice.value, true);
    assert.equal(resultsInstance.copiedItemKey.value, null);

    // 2. Immediately copy item -> copySuccessNotice must be immediately cleared, copiedItemKey set
    await resultsInstance.onCopyItemText('2026年1月1日: 签署合同', 'timeline-0');
    assert.equal(resultsInstance.copySuccessNotice.value, false, 'Report success notice must be cleared when item copy starts');
    assert.equal(resultsInstance.copiedItemKey.value, 'timeline-0');

    // 3. Reverse: copy item succeeds, then immediately copy report
    await resultsInstance.onCopyReport();
    assert.equal(resultsInstance.copiedItemKey.value, null, 'Item copy key must be cleared when report copy starts');
    assert.equal(resultsInstance.copySuccessNotice.value, true);
  } finally {
    Object.defineProperty(globalThis, 'navigator', {
      value: originalClipboard,
      configurable: true,
    });
  }
});

test('PracticalSkillResults: delayed stale copy callbacks cannot overwrite state or schedule timers', async () => {
  const resultsInstance = createPracticalSkillResultsInstance();

  const originalClipboard = globalThis.navigator?.clipboard;
  try {
    // Scenario A: Inflight report copy is delayed; item copy finishes first
    let resolveReport;
    let callCount = 0;
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        clipboard: {
          writeText: () => {
            callCount++;
            if (callCount === 1) {
              return new Promise((resolve) => {
                resolveReport = resolve;
              });
            }
            return Promise.resolve(true);
          },
        },
      },
      configurable: true,
    });

    const reportPromise = resultsInstance.onCopyReport();
    // Inflight: report copy has started but not finished yet
    // Now trigger item copy which finishes immediately
    await resultsInstance.onCopyItemText('2026年1月1日: 签署合同', 'timeline-0');
    assert.equal(resultsInstance.copiedItemKey.value, 'timeline-0');
    assert.equal(resultsInstance.copySuccessNotice.value, false);

    // Now late report callback resolves
    if (resolveReport) resolveReport(true);
    await reportPromise;

    // Must NOT overwrite item copy state or enable report notice/timer
    assert.equal(resultsInstance.copySuccessNotice.value, false, 'Stale report copy must not set copySuccessNotice');
    assert.equal(resultsInstance.copiedItemKey.value, 'timeline-0', 'Active item copy key must remain untouched');

    // Scenario B: Inflight item copy is delayed; report copy finishes first
    let resolveItem;
    callCount = 0;
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        clipboard: {
          writeText: () => {
            callCount++;
            if (callCount === 1) {
              return new Promise((resolve) => {
                resolveItem = resolve;
              });
            }
            return Promise.resolve(true);
          },
        },
      },
      configurable: true,
    });

    const itemPromise = resultsInstance.onCopyItemText('2026年1月1日: 签署合同', 'timeline-1');
    // Now trigger report copy which finishes immediately
    await resultsInstance.onCopyReport();
    assert.equal(resultsInstance.copySuccessNotice.value, true);
    assert.equal(resultsInstance.copiedItemKey.value, null);

    // Now late item callback resolves
    if (resolveItem) resolveItem(true);
    await itemPromise;

    // Must NOT overwrite report copy state or set copiedItemKey
    assert.equal(resultsInstance.copiedItemKey.value, null, 'Stale item copy must not set copiedItemKey');
    assert.equal(resultsInstance.copySuccessNotice.value, true, 'Active report copy notice must remain untouched');
  } finally {
    Object.defineProperty(globalThis, 'navigator', {
      value: originalClipboard,
      configurable: true,
    });
  }
});

test('PracticalSkillResults: renders "返回修改材料" button with accessible aria-label', async () => {
  const app = createSSRApp({
    setup() {
      return () =>
        h(PracticalSkillResults, {
          skillId: 'timeline',
          result: baseResult,
        });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /aria-label="返回修改材料"/);
  assert.match(html, /返回修改材料/);
});

// --- Test Suite 5: ToolsWorkspace & App.vue Integration ---

test('ToolsWorkspace: supports timeline, issues, evidence-gaps, reply-analysis with dirty and reset', async () => {
  let workspace;
  const app = createSSRApp({
    setup() {
      workspace = ToolsWorkspace.setup(
        {
          activeTool: 'timeline',
          generation: 1,
          identity: 'account',
        },
        { emit: () => {}, expose: () => {} }
      );
      return () =>
        h(ToolsWorkspace, {
          activeTool: 'timeline',
          generation: 1,
          identity: 'account',
        });
    },
  });
  const html = await renderToString(app);

  assert.equal(typeof workspace.isDirty, 'function');
  assert.equal(typeof workspace.resetActiveTool, 'function');
  assert.equal(typeof workspace.resetAllTools, 'function');
  assert.equal(workspace.isDirty(), false);

  // Should render the compact tab for '时间线'
  assert.match(html, /时间线/);
});

test('PracticalSkillTool: switching skill preserves user inputs (cards, attachments, focus) while clearing previous result', () => {
  const reactiveProps = reactive({
    skillId: 'timeline',
    generation: 1,
    identity: 'account',
    userId: 'u-1',
    sessionId: '11111111-1111-4111-8111-111111111111',
    selectedProviderId: 'qwen',
  });
  let tool;
  const app = createSSRApp({
    setup() {
      tool = PracticalSkillTool.setup(reactiveProps, { emit: () => {}, expose: () => {} });
      return () => null;
    },
  });
  renderToString(app);
  tool.cards.value[0].text = '关键合同条款与转账记录';
  tool.focusText.value = '重点梳理签约时间';
  tool.result.value = { ...baseResult };

  reactiveProps.skillId = 'issues';

  assert.equal(tool.cards.value[0].text, '关键合同条款与转账记录', 'cards text must be preserved on skill change');
  assert.equal(tool.focusText.value, '重点梳理签约时间', 'focusText must be preserved on skill change');
  assert.equal(tool.result.value, null, 'previous result must be cleared on skill change');

  // Case session switch must reset
  reactiveProps.sessionId = '22222222-2222-4222-8222-222222222222';
  assert.equal(tool.cards.value[0].text, '', 'case session change must reset cards');
  assert.equal(tool.focusText.value, '', 'case session change must reset focusText');
});

test('App practical skill switching confirms result loss, preserves inputs, and resets other contexts', async () => {
  // Keep the SSR setup scope alive until all reactive transitions finish.
  await renderToString(createSSRApp({
    async setup() {
      const state = App.setup({}, { emit: () => {}, expose: () => {} });
      const props = reactive({ skillId: 'timeline', generation: 1, identity: 'account',
        userId: 'u-1', sessionId: '11111111-1111-4111-8111-111111111111', selectedProviderId: 'qwen' });
      const tool = PracticalSkillTool.setup(props, { emit: () => {}, expose: () => {} });
      state.toolsWorkspaceRef.value = {
        isDirty: () => tool.isDirty.value,
        resetActiveTool: () => tool.reset(),
        resetAllTools: () => tool.reset(),
        getActiveToolRawSources: () => tool.getRawSources(),
      };
      state.currentView.value = 'tools';
      state.activeTool.value = 'timeline';
      tool.cards.value[0].text = 'Original evidence';
      tool.focusText.value = 'Original focus';
      tool.result.value = { ...baseResult };

      state.switchTool('issues');
      assert.equal(state.confirmation.value?.kind, 'leave-tool');
      assert.equal(state.confirmation.value?.targetTool, 'issues');
      assert.equal(state.activeTool.value, 'timeline');
      const html = await renderToString(createSSRApp({ ...App, setup: () => state }));
      assert.match(html, /材料和关注点会保留/);
      state.confirmation.value = null;
      assert.equal(tool.cards.value[0].text, 'Original evidence');
      assert.equal(tool.focusText.value, 'Original focus');
      assert.notEqual(tool.result.value, null);

      state.switchTool('issues');
      await state.confirmAction();
      assert.equal(state.confirmation.value, null);
      assert.equal(state.activeTool.value, 'issues');
      props.skillId = state.activeTool.value;
      assert.equal(tool.cards.value[0].text, 'Original evidence');
      assert.equal(tool.focusText.value, 'Original focus');
      assert.equal(tool.result.value, null);

      state.switchTool('materials');
      assert.equal(state.confirmation.value?.kind, 'leave-tool');
      await state.confirmAction();
      assert.equal(state.activeTool.value, 'materials');
      assert.equal(tool.cards.value[0].text, '');
      tool.cards.value[0].text = 'Another case';
      tool.focusText.value = 'Another focus';
      state.performNewCase();
      assert.equal(tool.cards.value[0].text, '');
      assert.equal(tool.focusText.value, '');
      assert.equal(tool.isDirty.value, false);
      return () => null;
    },
  }));
});

test('App saved-version viewing preserves tool drafts and recovery cannot discard another dirty tool', async () => {
  let failure;
  await renderToString(createSSRApp({
    async setup() {
      try {
      const state = App.setup({}, { emit: () => {}, expose: () => {} });
      state.identity.value = 'local';
      state.sessionId.value = '11111111-1111-4111-8111-111111111111';
      state.currentView.value = 'tools';
      state.activeTool.value = 'negotiation';
      let resets = 0;
      let recovered = null;
      state.toolsWorkspaceRef.value = {
        isDirty: () => true,
        resetActiveTool: () => { resets++; },
        recoverDocumentVersion: version => { recovered = version; },
      };
      state.draft.value = 'Unsent consultation draft';
      state.onOpenWorkbenchFromTools();
      assert.equal(state.workbenchModalOpen.value, true);
      assert.equal(state.activeTool.value, 'negotiation');
      const version = { title: 'Saved draft', body: 'Saved text' };
      state.onRecoverVersionFromWorkbench(version);
      await nextTick();
      assert.equal(state.activeTool.value, 'negotiation');
      assert.equal(recovered, null);
      assert.equal(resets, 0);
      assert.equal(state.draft.value, 'Unsent consultation draft');
      assert.match(state.notice.value, /未保存/);

      state.activeTool.value = 'documents';
      state.onRecoverVersionFromWorkbench(version);
      await nextTick();
      assert.deepEqual(state.pendingRecoverVersion.value, version);
      } catch (cause) {
        failure = cause;
      }
      return () => null;
    },
  }));
  if (failure) throw failure;
});
