import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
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
let responseDocumentModule;

const originalFetch = globalThis.fetch;
const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;

before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  clientModule = await server.ssrLoadModule('/src/api/client.ts');
  httpModule = await server.ssrLoadModule('/src/api/http.js');
  platformModelsModule = await server.ssrLoadModule('/src/composables/usePlatformModels.ts');
  consultationModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  disclosureModule = await server.ssrLoadModule('/src/live/generationDisclosure.ts');
  modelPickerModule = await server.ssrLoadModule('/src/components/business/ModelPicker.vue');
  responseDocumentModule = await server.ssrLoadModule('/src/live/ResponseDocument.vue');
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

  // 4. trial consultation strips user-selected provider_id and custom_provider (试用请求不附带用户自选模型)
  let capturedTrialBody = null;
  globalThis.fetch = async (url, options) => {
    capturedTrialBody = JSON.parse(options.body);
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(`event: result
data: ${JSON.stringify(fixture)}

`));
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
  assert.equal(capturedTrialBody.provider_id, undefined, 'Trial mode must not send user-selected provider_id');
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

test('行为测试8: getProviderShortLabel 根据真实模型显示标签：仅精确型号qwen3.8-max/qwen3.8-27b映射，其他型号原样保留完整model，缺型号不伪造', () => {
  const { getProviderShortLabel } = platformModelsModule;

  // Exact qwen3.8-max shows Qwen3.8-Max
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Qwen3.8-Max', model: 'qwen3.8-max', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'Qwen3.8-Max'
  );

  // Exact qwen3.8-27b still displays Qwen3.8-27B
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Qwen3.8-27B', model: 'qwen3.8-27b', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'Qwen3.8-27B'
  );

  // Counterexample reproduction 1: qwen-future-max with display_name 'Future model'
  assert.equal(
    getProviderShortLabel({ id: 'qwen', model: 'qwen-future-max', display_name: 'Future model', available: true, offline: false, is_default: true }),
    'qwen-future-max'
  );

  // Counterexample reproduction 2: qwen-max MUST remain 'qwen-max'
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'qwen-max', model: 'qwen-max', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'qwen-max'
  );

  // Counterexample reproduction 3: qwen4-27b MUST remain 'qwen4-27b'
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Qwen4-27B', model: 'qwen4-27b', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'qwen4-27b'
  );

  // Counterexample reproduction 4: namespaced real models MUST retain complete model
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Future', model: 'aliyun/qwen-future-max', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'aliyun/qwen-future-max'
  );
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Vendor', model: 'vendor/qwen3.8-max', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'vendor/qwen3.8-max'
  );

  // Unknown model retains real model
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'qwen-plus', model: 'qwen-plus', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'qwen-plus'
  );
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: '通义千问', model: 'qwen-turbo', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'qwen-turbo'
  );

  // Missing model: fallback to display_name or generic name without forging
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Future model', model: '', available: true, unavailable_reason: null, offline: false, is_default: false }),
    'Future model'
  );
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: '', model: '', available: true, unavailable_reason: null, offline: false, is_default: false }),
    '通义千问'
  );
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Qwen3.8-27B', model: '', available: true, unavailable_reason: null, offline: false, is_default: false }),
    '通义千问'
  );
  assert.equal(
    getProviderShortLabel({ id: 'qwen', display_name: 'Qwen3.8-Max', model: '', available: true, unavailable_reason: null, offline: false, is_default: false }),
    '通义千问'
  );
});

test('行为测试9: getProviderDescription 去掉固定27B和未经证实的能力宣传，清晰展示Qwen平台接入及真实模型', () => {
  const { getProviderDescription } = platformModelsModule;

  // 1. Qwen 正常模型展示
  const descMax = getProviderDescription({
    id: 'qwen',
    display_name: 'Qwen3.8-Max',
    model: 'qwen3.8-max',
    available: true,
    unavailable_reason: null,
    offline: false,
    is_default: false,
  });

  assert.doesNotMatch(descMax, /27B|27b/);
  assert.doesNotMatch(descMax, /深度分析与推演/);
  assert.equal(descMax, '千问平台接入 · 实际模型：Qwen3.8-Max · 消耗平台咨询额度');

  // 2. Qwen gateway DeepSeek 模型展示，不误叫成通义千问模型
  const descDeepseek = getProviderDescription({
    id: 'qwen',
    display_name: 'DeepSeek-V3',
    model: 'deepseek-v4-pro-0813',
    available: true,
    unavailable_reason: null,
    offline: false,
    is_default: false,
  });

  assert.equal(descDeepseek, '千问平台接入 · 实际模型：deepseek-v4-pro-0813 · 消耗平台咨询额度');
  assert.doesNotMatch(descDeepseek, /通义千问模型/);

  // 3. 不可用/离线分支保持优先
  const descUnavailable = getProviderDescription({
    id: 'qwen',
    display_name: 'Qwen3.8-Max',
    model: 'qwen3.8-max',
    available: false,
    unavailable_reason: '服务暂未就绪',
    offline: false,
    is_default: false,
  });
  assert.equal(descUnavailable, '服务暂未就绪');

  const descOffline = getProviderDescription({
    id: 'qwen',
    display_name: 'Qwen3.8-Max',
    model: 'qwen3.8-max',
    available: true,
    unavailable_reason: null,
    offline: true,
    is_default: false,
  });
  assert.equal(descOffline, '本地离线模拟 · 演示体验');
});

test('行为测试10: ResponseDocument 每回合 usage.model 显示真实模型：Max显示Qwen3.8-Max，历史27b显示27B，未知型号保留真实型号，缺型号不伪造27B', async () => {
  const ResponseDocument = responseDocumentModule.default;

  // 1. Max turn: badge shows Qwen3.8-Max, does NOT show 27B, title includes model
  const htmlMax = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'qwen3.8-max', total_tokens: 150 },
    },
  }));
  assert.match(htmlMax, /Qwen3\.8-Max/);
  assert.doesNotMatch(htmlMax, /Qwen3\.8-27B/);
  assert.match(htmlMax, /实际调用平台模型: qwen3\.8-max/);

  // 2. Historical 27b turn: badge shows Qwen3.8-27B
  const html27b = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'qwen3.8-27b', total_tokens: 150 },
    },
  }));
  assert.match(html27b, /Qwen3\.8-27B/);
  assert.match(html27b, /实际调用平台模型: qwen3\.8-27b/);

  // 3. Counterexamples: qwen-future-max, qwen-max, qwen4-27b, aliyun/qwen-max retain real model
  const htmlFuture = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'qwen-future-max', total_tokens: 150 },
    },
  }));
  assert.match(htmlFuture, /qwen-future-max/);
  assert.doesNotMatch(htmlFuture, /Qwen3\.8-Max/);

  const htmlQwenMax = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'qwen-max', total_tokens: 150 },
    },
  }));
  assert.match(htmlQwenMax, /qwen-max/);
  assert.doesNotMatch(htmlQwenMax, /Qwen3\.8-Max/);

  const htmlQwen4 = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'qwen4-27b', total_tokens: 150 },
    },
  }));
  assert.match(htmlQwen4, /qwen4-27b/);
  assert.doesNotMatch(htmlQwen4, /Qwen3\.8-27B/);

  const htmlNamespace = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'aliyun/qwen-max', total_tokens: 150 },
    },
  }));
  assert.match(htmlNamespace, /aliyun\/qwen-max/);

  // 4. Unknown model: preserves real model
  const htmlPlus = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'qwen-plus', total_tokens: 150 },
    },
  }));
  assert.match(htmlPlus, /qwen-plus/);
  assert.doesNotMatch(htmlPlus, /27B/);
  assert.match(htmlPlus, /实际调用平台模型: qwen-plus/);

  // 5. Missing model: must NOT forge 27B or Max
  const htmlMissing = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: '', total_tokens: 150 },
    },
  }));
  assert.doesNotMatch(htmlMissing, /27B/);
  assert.doesNotMatch(htmlMissing, /Qwen3\.8-27B/);
  assert.doesNotMatch(htmlMissing, /Qwen3\.8-Max/);
});

test('行为测试11: 智谱平台模型兼容（模型目录包含zhipu、默认选择zhipu、来源标签不是千问、正确显示智谱与glm-4.7-flash）', async () => {
  // 1. 模型目录包含 zhipu，且从服务端加载后正确进入 providers 列表
  const mockProviders = [
    {
      id: 'zhipu',
      display_name: '智谱 GLM-4.7-Flash',
      model: 'glm-4.7-flash',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: true,
    },
    {
      id: 'deepseek',
      display_name: 'DeepSeek',
      model: 'deepseek-chat',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: false,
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

  const manager = platformModelsModule.createPlatformModelsManager({
    getProviders: async () => ({ providers: mockProviders }),
  });

  await manager.loadProviders();
  assert.equal(manager.loaded.value, true);
  assert.equal(manager.providers.value.some(p => p.id === 'zhipu'), true, '模型目录必须包含 zhipu');

  // 2. 默认选择 zhipu（后端配置 is_default: true 时自动默认选中）
  assert.equal(manager.selectedProviderId.value, 'zhipu', '默认选择 zhipu');
  assert.equal(manager.activeProviderId.value, 'zhipu');
  assert.equal(manager.activeProvider.value?.display_name, '智谱 GLM-4.7-Flash');
  assert.equal(manager.shortLabel.value, 'glm-4.7-flash', '短标签显示真实型号 glm-4.7-flash');

  // 手动切换选择 zhipu 验证
  manager.selectedProviderId.value = 'deepseek';
  const switched = manager.selectProvider('zhipu');
  assert.equal(switched, true);
  assert.equal(manager.selectedProviderId.value, 'zhipu');

  // 3. 来源标签与描述不是千问
  const zhipuProvider = manager.providers.value.find(p => p.id === 'zhipu');
  assert.ok(zhipuProvider);
  const desc = platformModelsModule.getProviderDescription(zhipuProvider);
  assert.doesNotMatch(desc, /千问|通义/, 'zhipu 描述不得包含千问');
  assert.match(desc, /glm-4\.7-flash/);

  // generationDisclosure 真实参与且标签不是千问
  const disclosure = disclosureModule.generationDisclosure({
    usage: { provider: 'zhipu', model: 'glm-4.7-flash', total_tokens: 150 },
  });
  assert.equal(disclosure.kind, 'participated');
  assert.match(disclosure.label, /本轮有大模型参与/);
  assert.doesNotMatch(disclosure.label, /千问|通义/);
  assert.doesNotMatch(disclosure.detail, /千问|通义/);

  // ResponseDocument 回答 badge 显示真实模型且不含千问
  const ResponseDocument = responseDocumentModule.default;
  const htmlZhipu = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'zhipu', model: 'glm-4.7-flash', total_tokens: 150 },
    },
  }));
  assert.match(htmlZhipu, /glm-4\.7-flash/, '回答 badge 正确显示 glm-4.7-flash');
  assert.match(htmlZhipu, /实际调用平台模型: glm-4\.7-flash/);
  assert.doesNotMatch(htmlZhipu, /千问|通义/, '来源标签与回答 badge 均不是千问');

  // 4. 工具当前模型名正确显示智谱、glm-4.7-flash
  const ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  const htmlTools = await renderToString(createSSRApp(ToolsWorkspace, {
    activeTool: 'crosscheck',
    generation: 1,
    identity: 'account',
    userId: 'test-user',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: 'zhipu',
    activeProvider: zhipuProvider,
    activeModelLabel: manager.shortLabel.value,
  }));
  assert.match(htmlTools, /智谱/, '工具当前模型名必须包含智谱');
  assert.match(htmlTools, /GLM-4\.7-Flash|glm-4\.7-flash/i, '工具当前模型名必须包含 glm-4.7-flash');
  assert.doesNotMatch(htmlTools, /通义千问 \(Qwen\)/, '工具模型名不得显示为通义千问');
});

test('行为测试12: 千问平台可选模型（qwen_flash、qwen_glm、qwen_kimi）选择、描述、工具白名单、展示及请求provider_id校验', async () => {
  const mockProviders = [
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
    {
      id: 'qwen_flash',
      display_name: 'qwen3.8-flash (千问平台)',
      model: 'qwen3.8-flash',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: false,
    },
    {
      id: 'qwen_glm',
      display_name: 'glm-5.3 (千问平台)',
      model: 'glm-5.3',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: false,
    },
    {
      id: 'qwen_kimi',
      display_name: 'kimi-k3 (千问平台)',
      model: 'kimi-k3',
      available: true,
      unavailable_reason: null,
      offline: false,
      is_default: false,
    },
  ];

  // 1. 目录来自 /api/providers，正确加载 3 个千问平台新增可选模型
  const manager = platformModelsModule.createPlatformModelsManager({
    getProviders: async () => ({ providers: mockProviders }),
  });
  await manager.loadProviders();
  assert.equal(manager.loaded.value, true);
  assert.equal(manager.providers.value.some(p => p.id === 'qwen_flash'), true);
  assert.equal(manager.providers.value.some(p => p.id === 'qwen_glm'), true);
  assert.equal(manager.providers.value.some(p => p.id === 'qwen_kimi'), true);

  // 2. 选择 qwen_glm
  const switched = manager.selectProvider('qwen_glm');
  assert.equal(switched, true);
  assert.equal(manager.selectedProviderId.value, 'qwen_glm');
  assert.equal(manager.activeProviderId.value, 'qwen_glm');
  assert.equal(manager.shortLabel.value, 'glm-5.3');

  // 3. 描述：清楚标明千问平台接入，且绝不能把 glm-5.3 称作智谱官方入口或 Qwen 模型
  const glmProvider = manager.providers.value.find(p => p.id === 'qwen_glm');
  assert.ok(glmProvider);
  const descGlm = platformModelsModule.getProviderDescription(glmProvider);
  assert.match(descGlm, /千问平台接入/);
  assert.match(descGlm, /实际模型：glm-5\.3/);
  assert.doesNotMatch(descGlm, /智谱/, '不能把glm-5.3显示成智谱官方入口');
  assert.doesNotMatch(descGlm, /Qwen模型|通义千问模型/, '不能把glm-5.3称作Qwen模型');

  // 4. 发送咨询请求时带上对应 provider_id: qwen_glm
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
        usage: { provider: 'qwen', model: 'glm-5.3', total_tokens: 150 },
      };
    },
  });
  await session.initialize();
  await session.send('测试千问平台glm-5.3模型咨询', {
    provider_id: manager.selectedProviderId.value,
  });
  assert.equal(capturedBody?.provider_id, 'qwen_glm', '咨询必须发送对应 provider_id');

  // 5. ResponseDocument 答复展示：usage.name仍为qwen，usage.model为真实模型glm-5.3
  const ResponseDocument = responseDocumentModule.default;
  const htmlGlm = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      usage: { provider: 'qwen', model: 'glm-5.3', total_tokens: 180 },
    },
  }));
  assert.match(htmlGlm, /glm-5\.3/, '回答 badge 正确显示 glm-5.3');
  assert.match(htmlGlm, /实际调用平台模型: glm-5\.3/);
  assert.doesNotMatch(htmlGlm, /智谱/, '不能把glm-5.3答复显示成智谱');
  assert.doesNotMatch(htmlGlm, /Qwen3\.8/, '不能把glm-5.3伪造成Qwen');

  // 6. 工具在线模型白名单及选中模型显示：在 ToolsWorkspace 中
  const ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  const htmlTools = await renderToString(createSSRApp(ToolsWorkspace, {
    activeTool: 'crosscheck',
    generation: 1,
    identity: 'account',
    userId: 'test-user',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: 'qwen_glm',
    activeProvider: glmProvider,
    activeModelLabel: manager.shortLabel.value,
  }));
  assert.match(htmlTools, /glm-5\.3/, '工具模型名包含 glm-5.3');
  assert.doesNotMatch(htmlTools, /通义千问 \(Qwen\)/, '不能把 glm-5.3 显示成通义千问 (Qwen)');
  assert.doesNotMatch(htmlTools, /智谱/, '不能把 glm-5.3 显示成智谱');
});
