import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let MaterialCrosscheckTool;

const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  MaterialCrosscheckTool = (await server.ssrLoadModule('/src/components/tools/MaterialCrosscheckTool.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

async function createCrosscheckInstance(props = {}) {
  let exposed = null;
  const app = createSSRApp({
    setup() {
      const result = MaterialCrosscheckTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'user-0001',
          sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
          selectedProviderId: 'qwen',
          ...props,
        },
        {
          emit: () => {},
          expose: (exp) => {
            exposed = exp;
          },
        }
      );
      exposed = exposed || result;
      return () => null;
    },
  });
  await renderToString(app);
  return exposed;
}

function getIsSavedClean(tool) {
  if (tool.isSavedClean && typeof tool.isSavedClean.value === 'boolean') {
    return tool.isSavedClean.value;
  }
  if (typeof tool.isSavedClean === 'function') {
    return tool.isSavedClean();
  }
  return false;
}

function getIsDirty(tool) {
  if (typeof tool.isDirty === 'function') {
    return tool.isDirty();
  }
  return tool.isDirty?.value ?? false;
}

const mockCrosscheckResultA = {
  analysis_mode: 'ai',
  source_count: 2,
  summary: '核对生成A：租金与违约金存在部分条款不一致。',
  issues: [
    {
      kind: 'conflict',
      title: '退押金期限条款差异',
      explanation: '合同约定退租后3个工作日退还，结算单写明为15日。',
      question: '双方是否重新签署过补充结算说明？',
      suggestion: '核对微信聊天与结算收据签字时间。',
      references: [
        { source_id: 'card-1', name: '房屋租赁合同', paragraph: 3, quote: '出租方应于退租验收合格后3个工作日内全额退还押金' },
        { source_id: 'card-2', name: '退租结算确认单', paragraph: 1, quote: '押金于结清水电后15个工作日内统一结算退还' },
      ],
    },
  ],
  next_steps: ['核实补充协议', '保存转账凭证'],
  partial: false,
  omitted_count: 0,
  notice: '多材料交叉核对完成（版本A）。',
  provider_id: 'qwen',
  model: 'qwen-plus',
  usage: { input_tokens: 180, output_tokens: 220, total_tokens: 400, estimated_cost_usd: null },
  quota: null,
};

const mockCrosscheckResultB = {
  analysis_mode: 'ai',
  source_count: 2,
  summary: '核对生成B：重新深度核对发现除押金外尚有物业交割缺失。',
  issues: [
    {
      kind: 'conflict',
      title: '退押金期限条款差异',
      explanation: '合同约定退租后3个工作日退还，结算单写明为15日。',
      question: '双方是否重新签署过补充结算说明？',
      suggestion: '核对微信聊天与结算收据签字时间。',
      references: [
        { source_id: 'card-1', name: '房屋租赁合同', paragraph: 3, quote: '出租方应于退租验收合格后3个工作日内全额退还押金' },
        { source_id: 'card-2', name: '退租结算确认单', paragraph: 1, quote: '押金于结清水电后15个工作日内统一结算退还' },
      ],
    },
    {
      kind: 'gap',
      title: '物业钥匙与门禁卡交割凭单缺失',
      explanation: '合同约定交还钥匙应有签收单，目前仅见微信语音提及。',
      question: '房东验收时是否出具纸质或电子收条？',
      suggestion: '补充调取房屋交接现场视频或照片记录。',
      references: [
        { source_id: 'card-1', name: '房屋租赁合同', paragraph: 7, quote: '承租方归还房屋钥匙及门禁卡时须由双方签字确认' },
      ],
    },
  ],
  next_steps: ['调取交接现场记录', '申请调解'],
  partial: false,
  omitted_count: 0,
  notice: '多材料交叉核对完成（版本B）。',
  provider_id: 'qwen',
  model: 'qwen-max',
  usage: { input_tokens: 240, output_tokens: 310, total_tokens: 550, estimated_cost_usd: null },
  quota: null,
};

function setupMockWorkbenchFetch(sid, savedRequests) {
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      const payload = JSON.parse(options.body);
      savedRequests.push(payload);
      return new Response(
        JSON.stringify({
          id: `55555555-5555-4555-8555-00000000000${savedRequests.length}`,
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: savedRequests.length + 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };
}

// -----------------------------------------------------------------------------
// Test 1: Fingerprint must distinguish different results on same inputs
// -----------------------------------------------------------------------------
test('MaterialCrosscheckTool: re-generating result B with same inputs is not clean and saves new version', async () => {
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';
  const tool = await createCrosscheckInstance({ sessionId: sid });

  tool.cards.value[0].name = '房屋租赁合同';
  tool.cards.value[0].text = '押金两千元，退租后三日内返还。';
  tool.cards.value[1].name = '退租结算确认单';
  tool.cards.value[1].text = '退租交割完毕，押金十五日内返还。';
  tool.focusText.value = '押金返还期限';

  const savedRequests = [];
  setupMockWorkbenchFetch(sid, savedRequests);

  // 1. Initial output A generated
  tool.result.value = { ...mockCrosscheckResultA };

  // Assert tool is dirty and unsaved
  assert.equal(getIsSavedClean(tool), false, 'Initial result A must not be clean');
  assert.equal(getIsDirty(tool), true, 'Tool must be dirty before save');

  // 2. Save result A
  await tool.onSaveToConsultation();
  assert.equal(savedRequests.length, 1, 'Saving result A must perform 1 POST');
  assert.match(savedRequests[0].body, /核对生成A/);
  assert.equal(getIsSavedClean(tool), true, 'Result A must be marked clean after save');
  assert.equal(getIsDirty(tool), false, 'Tool must not be dirty after save');

  // 3. Repeated save on identical result A must NOT post again
  await tool.onSaveToConsultation();
  assert.equal(savedRequests.length, 1, 'Repeated save on identical result A must be skipped');

  // 4. Same inputs, but re-generated result B with different output
  tool.result.value = { ...mockCrosscheckResultB };

  // BEHAVIOR ASSERTION:
  // Must NOT treat result B as clean!
  // Buggy code only checks inputs + hasResult (Boolean), causing isSavedClean to stay true!
  assert.equal(
    getIsSavedClean(tool),
    false,
    'Re-generating result B with different output must invalidate clean state even if inputs are identical'
  );
  assert.equal(getIsDirty(tool), true, 'Tool must become dirty again after new result B is generated');

  // 5. Saving result B must perform a REAL second POST
  await tool.onSaveToConsultation();
  assert.equal(savedRequests.length, 2, 'Saving result B must perform a real 2nd POST to workbench');
  assert.match(savedRequests[1].body, /核对生成B/);
  assert.match(savedRequests[1].body, /物业钥匙与门禁卡交割凭单缺失/);
  assert.equal(getIsSavedClean(tool), true, 'Result B must be marked clean after save');
  assert.equal(getIsDirty(tool), false, 'Tool must be clean after saving result B');

  // 6. Repeated save on identical result B must NOT post a 3rd time
  await tool.onSaveToConsultation();
  assert.equal(savedRequests.length, 2, 'Identical result B cannot be saved repeatedly');
});

// -----------------------------------------------------------------------------
// Test 2: Actual result model & provenance preserved in saved body
// -----------------------------------------------------------------------------
test('MaterialCrosscheckTool: saved report preserves actual result.model and provenance rather than activeModelLabel', async () => {
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  // Current UI dropdown / active model is DeepSeek
  const tool = await createCrosscheckInstance({
    sessionId: sid,
    activeModelLabel: '平台默认 (DeepSeek)',
    selectedProviderId: 'deepseek',
  });

  tool.cards.value[0].name = '材料1';
  tool.cards.value[0].text = '材料1内容';
  tool.cards.value[1].name = '材料2';
  tool.cards.value[1].text = '材料2内容';

  // Result was produced with Qwen (qwen-max from provider qwen)
  tool.result.value = { ...mockCrosscheckResultB, model: 'qwen-max', provider_id: 'qwen' };

  const savedRequests = [];
  setupMockWorkbenchFetch(sid, savedRequests);

  await tool.onSaveToConsultation();
  assert.equal(savedRequests.length, 1);

  const savedBody = savedRequests[0].body;

  // BEHAVIOR ASSERTION:
  // Must preserve actual result model & provenance in 【使用模型】
  // Buggy code used displayModelLabel.value which resolved to 'DeepSeek'
  assert.ok(
    savedBody.includes('qwen-max'),
    'Saved body must contain actual result model qwen-max'
  );
  assert.doesNotMatch(
    savedBody,
    /【使用模型】.*DeepSeek/,
    'Saved body must not mislabel generation model as current UI activeModelLabel (DeepSeek)'
  );
  assert.match(
    savedBody,
    /【使用模型】.*qwen-max/,
    '【使用模型】header must reflect actual result model'
  );
});

// -----------------------------------------------------------------------------
// Test 3: Input modifications invalidate clean state
// -----------------------------------------------------------------------------
test('MaterialCrosscheckTool: input edits invalidate clean state and keep tool dirty', async () => {
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';
  const tool = await createCrosscheckInstance({ sessionId: sid });

  tool.cards.value[0].name = '合同';
  tool.cards.value[0].text = '合同原文字';
  tool.cards.value[1].name = '收据';
  tool.cards.value[1].text = '收据原文字';

  const savedRequests = [];
  setupMockWorkbenchFetch(sid, savedRequests);

  tool.result.value = { ...mockCrosscheckResultA };
  await tool.onSaveToConsultation();
  assert.equal(getIsSavedClean(tool), true);

  // Edit focusText -> changes fingerprint
  tool.focusText.value = '新增关注点：水电气费结算';
  assert.equal(getIsSavedClean(tool), false, 'Focus modification must invalidate clean state');
  assert.equal(getIsDirty(tool), true, 'Tool must be dirty after input modification');
});
