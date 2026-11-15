import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server, DocumentDraftTool;
const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  DocumentDraftTool = (await server.ssrLoadModule('/src/components/tools/DocumentDraftTool.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

function createDraftComponent() {
  let setupResult;
  const app = createSSRApp({
    setup() {
      setupResult = DocumentDraftTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'user-regression',
          activeModelLabel: 'Qwen3.8-27B',
          selectedProviderId: 'qwen',
          isCustomModel: false,
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  return { app, getSetup: () => setupResult };
}

test('DocumentDraftTool: refund_request with empty request and non-empty facts calls generate API normally', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'factual_statement',
      title: '退款申请',
      body: '退款申请\n\n事实经过：\n我付了3200元买柜子，商家一直不发货，我要求退款。\n\n具体请求：\n请退还货款。',
      missing_fields: ['接收人', '提交人', '落款日期'],
      notice: 'AI草稿，请对照原始填写内容核对事实与请求。',
      generation_mode: 'ai',
      provider_id: 'qwen',
      model: 'qwen-turbo',
      usage: { input_tokens: 15, output_tokens: 10, total_tokens: 25 },
      quota: null,
    });
  };

  tool.selectUse('negotiation');
  tool.selectedKind.value = 'refund_request';
  tool.form.facts = '我付了3200元买柜子，商家一直不发货，我要求退款。';
  tool.form.request = '';

  await tool.generateAiDraft();

  assert.equal(tool.error.value, '');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.kind, 'factual_statement');
  assert.equal(calls[0].body.document_use, 'negotiation');
  assert.equal(calls[0].body.facts, '我付了3200元买柜子，商家一直不发货，我要求退款。');
  assert.equal(calls[0].body.request, undefined);
  assert.equal(tool.generationMode.value, 'ai');
  assert.ok(tool.previewResult.value);
  assert.equal(tool.editedTitle.value, '退款申请');
  assert.match(tool.editedBody.value, /请退还货款。/);
});

test('DocumentDraftTool: payment_notice with empty request and non-empty facts calls generate API normally', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'factual_statement',
      title: '催款通知',
      body: '催款通知\n\n事实经过：\n完成室内装修木工工工作，验收合格，尚欠款15000元未结清，请于3日内支付。\n\n具体请求：\n结清欠付劳务报酬15000元。',
      missing_fields: ['接收人', '提交人', '落款日期'],
      notice: 'AI草稿，请核对。',
      generation_mode: 'ai',
      provider_id: 'qwen',
      model: 'qwen-turbo',
      usage: { input_tokens: 20, output_tokens: 12, total_tokens: 32 },
      quota: null,
    });
  };

  tool.selectUse('negotiation');
  tool.selectedKind.value = 'payment_notice';
  tool.form.facts = '完成室内装修木工工工作，验收合格，尚欠款15000元未结清，请于3日内支付。';
  tool.form.request = '';

  await tool.generateAiDraft();

  assert.equal(tool.error.value, '');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.kind, 'factual_statement');
  assert.equal(calls[0].body.document_use, 'negotiation');
  assert.equal(calls[0].body.request, undefined);
  assert.equal(tool.generationMode.value, 'ai');
  assert.ok(tool.previewResult.value);
});

test('DocumentDraftTool: complaint_letter with empty request and non-empty facts calls generate API normally', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'factual_statement',
      title: '投诉申请',
      body: '投诉申请\n\n事实经过：\n商家虚假宣传并在无资质情况下提供医美注射，现向市场监管局投诉要求查处。\n\n具体请求：\n依法查处违规行为。',
      missing_fields: ['被申请人', '提交人', '落款日期'],
      notice: 'AI草稿已生成。',
      generation_mode: 'ai',
      provider_id: 'qwen',
      model: 'qwen-turbo',
      usage: { input_tokens: 25, output_tokens: 15, total_tokens: 40 },
      quota: null,
    });
  };

  tool.selectUse('complaint');
  tool.selectedKind.value = 'complaint_letter';
  tool.form.facts = '商家虚假宣传并在无资质情况下提供医美注射，现向市场监管局投诉要求查处。';
  tool.form.request = '   ';

  await tool.generateAiDraft();

  assert.equal(tool.error.value, '');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.kind, 'factual_statement');
  assert.equal(calls[0].body.document_use, 'complaint');
  assert.equal(calls[0].body.request, undefined);
  assert.equal(tool.generationMode.value, 'ai');
  assert.ok(tool.previewResult.value);
});

test('DocumentDraftTool: rejects generateAiDraft when request exceeds 2000 characters without calling API', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  let apiCalled = false;
  globalThis.fetch = async () => {
    apiCalled = true;
    return Response.json({});
  };

  tool.selectUse('negotiation');
  tool.selectedKind.value = 'refund_request';
  tool.form.facts = '购买手机出现严重故障，商家拒绝退款。';
  tool.form.request = '退款'.repeat(1001); // 2002 characters > 2000

  await tool.generateAiDraft();

  assert.equal(apiCalled, false, 'API must not be called when request exceeds 2000 characters');
  assert.match(tool.error.value, /具体诉求最多 2,000 字/);
  assert.equal(tool.previewResult.value, null);
  assert.equal(tool.loading.value, false);
});

test('DocumentDraftTool: passes explicit request when filled by user', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'factual_statement',
      title: '退款申请',
      body: '退款申请正文',
      missing_fields: [],
      notice: '已生成',
      generation_mode: 'ai',
      provider_id: 'qwen',
      model: 'qwen-turbo',
      usage: { input_tokens: 10, output_tokens: 10, total_tokens: 20 },
      quota: null,
    });
  };

  tool.selectUse('negotiation');
  tool.selectedKind.value = 'refund_request';
  tool.form.facts = '购买手机出现严重故障。';
  tool.form.request = '要求商家全额退还货款3500元。';

  await tool.generateAiDraft();

  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.request, '要求商家全额退还货款3500元。');
  assert.equal(calls[0].body.document_use, 'negotiation');
  assert.equal(tool.error.value, '');
});
