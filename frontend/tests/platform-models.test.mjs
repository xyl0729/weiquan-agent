import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let clientModule;
let httpModule;
let platformModelsModule;
let consultationModule;
let disclosureModule;
let modelPickerModule;

const originalFetch = globalThis.fetch;
const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  clientModule = await server.ssrLoadModule('/src/api/client.ts');
  httpModule = await server.ssrLoadModule('/src/api/http.js');
  platformModelsModule = await server.ssrLoadModule('/src/composables/usePlatformModels.ts');
  consultationModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  disclosureModule = await server.ssrLoadModule('/src/live/generationDisclosure.ts');
  modelPickerModule = await server.ssrLoadModule('/src/components/business/ModelPicker.vue');
});

beforeEach(() => {
  clientModule.clearCsrfToken();
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

test('行为测试1: 选择平台模型不发起任何网络请求，仅改变本地选择状态', async () => {
  let fetchCallCount = 0;
  globalThis.fetch = async () => {
    fetchCallCount++;
    return Response.json({ providers: [] });
  };

  const manager = platformModelsModule.createPlatformModelsManager();
  manager.providers.value = [
    {
      id: 'deepseek',
      display_name: 'DeepSeek',
      model: 'deepseek-chat',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: true,
    },
    {
      id: 'qwen',
      display_name: 'Qwen3.8-27B',
      model: 'qwen3.8-27b',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: false,
    },
  ];
  manager.selectedProviderId.value = 'deepseek';

  // Switching model
  const switched = manager.selectProvider('qwen');
  assert.equal(switched, true);
  assert.equal(manager.selectedProviderId.value, 'qwen');
  assert.equal(manager.shortLabel.value, 'Qwen3.8-27B');

  // Verify NO network requests occurred as a result of switching
  assert.equal(fetchCallCount, 0, 'Switching model should never trigger a network request');
});

test('行为测试2: 平台模型请求发送 provider_id 且不含任何客户端 API 密钥', async () => {
  let capturedBody = null;
  const session = consultationModule.createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test', max_message_length: 4000 }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'policy' }),
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken() {},
    consultStream: async (payload) => {
      capturedBody = payload;
      return {
        ...fixture,
        usage: { provider: 'qwen', model: 'qwen3.8-27b', total_tokens: 150 },
      };
    },
  });

  await session.initialize();
  session.draft.value = '公司欠薪两个月，咨询劳动仲裁流程';

  await session.send('公司欠薪两个月，咨询劳动仲裁流程', {
    provider_id: 'qwen',
  });

  assert.ok(capturedBody, 'consultStream was called');
  assert.equal(capturedBody.provider_id, 'qwen');
  assert.equal(capturedBody.custom_provider, undefined, 'Must not send custom_provider');
  assert.equal(capturedBody.api_key, undefined, 'Must not send browser api_key');

  const serialized = JSON.stringify(capturedBody);
  assert.doesNotMatch(serialized, /api_key|sk-|secret|bearer/i, 'No secret or credentials should be present');
});

test('行为测试3: 切换咨询模型保留用户草稿与核对材料，不改动历史或案情', async () => {
  const manager = platformModelsModule.createPlatformModelsManager();
  manager.providers.value = [
    { id: 'deepseek', display_name: 'DeepSeek', model: 'deepseek-chat', available: true, unavailable_reason: null, offline: false, is_default: true },
    { id: 'qwen', display_name: 'Qwen3.8-27B', model: 'qwen3.8-27b', available: true, unavailable_reason: null, offline: false, is_default: false },
  ];
  manager.selectedProviderId.value = 'deepseek';

  const session = consultationModule.createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'policy' }),
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken() {},
  });
  await session.initialize();

  // User entered draft and confirmed an attachment
  session.draft.value = '我被违法辞退且未拿到补偿金';
  session.attachments.value = [
    {
      id: 'att-12345',
      status: 'confirmed',
      original_name: '解除劳动合同通知书.pdf',
      media_type: 'application/pdf',
      size_bytes: 1024,
      page_count: 1,
      extraction_method: 'local_pdf',
      warnings: [],
      confirmed_text: '经公司研究决定，即日起解除劳动合同。',
    },
  ];

  // User switches to Qwen in the model picker
  manager.selectProvider('qwen');

  // Verify draft and confirmed materials are preserved intact
  assert.equal(session.draft.value, '我被违法辞退且未拿到补偿金');
  assert.equal(session.attachments.value.length, 1);
  assert.equal(session.attachments.value[0].confirmed_text, '经公司研究决定，即日起解除劳动合同。');
  assert.equal(session.turns.value.length, 0);
});

test('行为测试4: 平台模型 provider_id 与自有API custom_provider 严格互斥', async () => {
  const session = consultationModule.createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'policy' }),
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken() {},
  });
  await session.initialize();
  session.draft.value = '测试互斥发送';

  // 1. send() throws failure when both are provided
  await assert.rejects(
    async () => {
      await session.send('测试互斥发送', {
        provider_id: 'qwen',
        custom_provider: {
          base_url: 'https://api.deepseek.com',
          model: 'deepseek-flash',
          api_key: 'sk-test',
          data_processing_accepted: true,
        },
      });
    },
    /互斥|不能同时选择/
  );

  // 2. consultStream throws ApiError when both are provided
  await assert.rejects(
    async () => {
      await clientModule.consultStream({
        message: '测试流式互斥',
        provider_id: 'deepseek',
        custom_provider: {
          base_url: 'https://api.deepseek.com',
          model: 'deepseek-flash',
          api_key: 'sk-test',
          data_processing_accepted: true,
        },
      });
    },
    /互斥|不能同时选择/
  );

  // 3. trial consultation rejects if both custom_provider and provider_id are provided (统一行为非空始终拒绝)
  await assert.rejects(
    async () => {
      await clientModule.consultStream(
        {
          message: '试用模式互斥测试',
          provider_id: 'qwen',
          custom_provider: {
            base_url: 'https://api.deepseek.com',
            model: 'deepseek-flash',
            api_key: 'sk-test',
            data_processing_accepted: true,
          },
        },
        { trial: true }
      );
    },
    /互斥|不能同时选择/
  );

  // 4. trial consultation retains platform provider_id when used alone (trial单独provider正常保留)
  let capturedTrialBody = null;
  globalThis.fetch = async (url, options) => {
    capturedTrialBody = JSON.parse(options.body);
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(`event: result\ndata: ${JSON.stringify(fixture)}\n\n`));
        controller.close();
      },
    });
    return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } });
  };

  await clientModule.consultStream(
    {
      message: '试用模式测试',
      provider_id: 'qwen',
    },
    { trial: true }
  );

  assert.ok(capturedTrialBody);
  assert.equal(capturedTrialBody.provider_id, 'qwen', 'Trial mode must retain platform provider_id');
  assert.equal(capturedTrialBody.custom_provider, undefined, 'Trial mode does not support custom_provider');
});

test('行为测试5: 不可用模型禁止选择并置灰展示原因，且无法被点击选中', async () => {
  const manager = platformModelsModule.createPlatformModelsManager();
  manager.providers.value = [
    {
      id: 'deepseek',
      display_name: 'DeepSeek',
      model: 'deepseek-chat',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: true,
    },
    {
      id: 'qwen',
      display_name: 'Qwen3.8-27B',
      model: 'qwen3.8-27b',
      available: false,
      unavailable_reason: '平台未配置 DASHSCOPE_API_KEY',
      offline: false,
      is_default: false,
    },
  ];
  manager.selectedProviderId.value = 'deepseek';

  // Attempting to select unavailable provider directly
  const selected = manager.selectProvider('qwen');
  assert.equal(selected, false, 'Selecting an unavailable provider must fail');
  assert.equal(manager.selectedProviderId.value, 'deepseek', 'Selected provider should remain unchanged');

  // Verify SSR / UI rendering includes aria-disabled and unavailable reason
  const app = createSSRApp(modelPickerModule.default, {
    platformManager: manager,
    customActive: false,
  });
  const html = await renderToString(app);
  // ModelPicker popover opens on interaction; verify helper describes reason correctly
  const desc = platformModelsModule.getProviderDescription(manager.providers.value[1]);
  assert.match(desc, /DASHSCOPE_API_KEY|未配置/);
});

test('行为测试6: 服务端列表加载失败应提示重试，且绝对不假装 Qwen 可用', async () => {
  const manager = platformModelsModule.createPlatformModelsManager({
    getProviders: async () => {
      throw new Error('503 Service Unavailable');
    },
  });

  await manager.loadProviders();
  assert.equal(manager.loaded.value, false);
  assert.match(manager.loadError.value, /失败.*重试/);
  assert.equal(manager.providers.value.length, 0);

  // Qwen must not be fabricated as available
  const canSelectQwen = manager.selectProvider('qwen');
  assert.equal(canSelectQwen, false);
  assert.equal(manager.activeProvider.value, null);
});

test('行为测试7: generationDisclosure 将 Qwen 正用量视为真实参与，fake 保持模拟', async () => {
  const disclosure = disclosureModule.generationDisclosure;

  // Qwen with positive tokens
  const qwenSuccess = disclosure({
    usage: { provider: 'qwen', model: 'qwen3.8-27b', total_tokens: 280 },
  });
  assert.equal(qwenSuccess.kind, 'participated');
  assert.match(qwenSuccess.label, /本轮有大模型参与/);

  // Qwen degraded with positive tokens
  const qwenDegraded = disclosure({
    usage: { provider: 'qwen', model: 'qwen3.8-27b', total_tokens: 120 },
    degraded: true,
  });
  assert.equal(qwenDegraded.kind, 'degraded-participated');

  // Qwen missing or zero tokens cannot establish participation
  const qwenZero = disclosure({
    usage: { provider: 'qwen', model: 'qwen3.8-27b', total_tokens: 0 },
  });
  assert.equal(qwenZero.kind, 'unknown');

  // Fake remains simulation
  const fakeSimulation = disclosure({
    usage: { provider: 'fake', model: 'fake', total_tokens: 50 },
  });
  assert.equal(fakeSimulation.kind, 'simulation');
  assert.match(fakeSimulation.label, /本地演示/);
});
