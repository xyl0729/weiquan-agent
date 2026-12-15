import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';

let server, api, http, useCustomModelModule, useConsultationModule, presentationModule;
const originalFetch = globalThis.fetch;
const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;

const SESSION_UUID = 'a1b2c3d4-e5f6-4a1b-8c2d-3e4f5a6b7c8d';
const TURN_UUID = 'b2c3d4e5-f6a1-4b2c-9d3e-4f5a6b7c8d9e';
const ATTACHMENT_UUID = 'c3d4e5f6-a1b2-4c3d-ae4f-5a6b7c8d9e0f';

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  api = await server.ssrLoadModule('/src/api/client.ts');
  http = await server.ssrLoadModule('/src/api/http.js');
  useCustomModelModule = await server.ssrLoadModule('/src/composables/useCustomModel.ts');
  useConsultationModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  presentationModule = await server.ssrLoadModule('/src/live/presentation.ts');
});

beforeEach(() => {
  api.clearCsrfToken();
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

test('GET /api/providers/custom/config and POST /api/providers/custom/test HTTP client contracts', async () => {
  globalThis.fetch = async (url) => {
    assert.equal(url, '/api/providers/custom/config');
    return Response.json({
      enabled: true,
      allowed_hosts: ['openrouter.ai', 'api.deepseek.com'],
      default_model: 'xingchen-agi/xing4.0-29b-a4b:free',
      default_base_url: 'https://openrouter.ai/api/v1',
      protocol: 'chat_completions',
      presets: [
        {
          id: 'openrouter',
          display_name: 'OpenRouter (星辰4.0 免费)',
          base_url: 'https://openrouter.ai/api/v1',
          model: 'xingchen-agi/xing4.0-29b-a4b:free',
          reasoning_enabled: true,
        },
        {
          id: 'openrouter-flint',
          display_name: 'OpenRouter (Flint 免费)',
          base_url: 'https://openrouter.ai/api/v1',
          model: 'recursive/flint-v1.0:free',
          reasoning_enabled: true,
        },
        {
          id: 'openrouter-nemotron',
          display_name: 'OpenRouter (Nemotron 免费)',
          base_url: 'https://openrouter.ai/api/v1',
          model: 'nvidia/nemotron-3.5-super-vl:free',
          reasoning_enabled: true,
        },
      ],
    });
  };

  const config = await http.getCustomProviderConfig();
  assert.equal(config.enabled, true);
  assert.equal(config.default_model, 'xingchen-agi/xing4.0-29b-a4b:free');
  assert.equal(config.presets.length, 3);
  assert.equal(config.presets[0].id, 'openrouter');
  assert.equal(config.presets[1].id, 'openrouter-flint');
  assert.equal(config.presets[2].id, 'openrouter-nemotron');

  // Test successful connection test
  let testBody = null;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/providers/custom/test');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers.get('Content-Type'), 'application/json');
    testBody = JSON.parse(options.body);
    return Response.json({
      connected: true,
      provider: 'custom',
      model: 'xingchen-agi/xing4.0-29b-a4b:free',
    });
  };

  const testPayload = {
    base_url: 'https://openrouter.ai/api/v1',
    model: 'xingchen-agi/xing4.0-29b-a4b:free',
    api_key: 'sk-test-key-12345',
    data_processing_accepted: true,
    reasoning_enabled: true,
  };

  const testResult = await http.testCustomProvider(testPayload);
  assert.equal(testResult.connected, true);
  assert.equal(testResult.provider, 'custom');
  assert.equal(testResult.model, 'xingchen-agi/xing4.0-29b-a4b:free');
  assert.equal(testBody.base_url, 'https://openrouter.ai/api/v1');
  assert.equal(testBody.data_processing_accepted, true);

  // Test missing consent interception
  await assert.rejects(
    http.testCustomProvider({ ...testPayload, data_processing_accepted: false }),
    (err) => err.userMessage?.includes('数据处理') || err.message?.includes('Request shape is invalid')
  );

  // Test safe error mapping: 503 error hides arbitrary upstream private message
  globalThis.fetch = async () =>
    Response.json(
      {
        detail: {
          code: 'provider_rate_limited',
          message: 'upstream 429 quota exhaustion internal detail',
        },
      },
      { status: 503 }
    );

  await assert.rejects(
    http.testCustomProvider(testPayload),
    (err) => err.status === 503 && err.userMessage.includes('限流') && !err.userMessage.includes('internal detail')
  );
});

test('createCustomModelManager manages state in memory, explicit test action, and save without network calls', async () => {
  const { createCustomModelManager } = useCustomModelModule;
  const manager = createCustomModelManager();
  assert.equal(manager.providerType.value, 'platform');
  assert.equal(manager.shortLabel.value, '平台默认 (DeepSeek)');

  // Unloaded server config blocks save
  manager.formProviderType.value = 'custom';
  manager.formApiKey.value = 'sk-custom-secret';
  manager.formDataProcessingAccepted.value = true;
  assert.equal(manager.saveSettings().success, false);

  // Operator disabled server config blocks save
  manager.serverConfig.value = {
    enabled: false,
    allowed_hosts: ['openrouter.ai'],
    default_model: 'xingchen-agi/xing4.0-29b-a4b:free',
    default_base_url: 'https://openrouter.ai/api/v1',
    protocol: 'chat_completions',
    presets: [],
  };
  assert.equal(manager.saveSettings().success, false);

  // Valid server config
  manager.serverConfig.value = {
    enabled: true,
    allowed_hosts: ['openrouter.ai'],
    default_model: 'xingchen-agi/xing4.0-29b-a4b:free',
    default_base_url: 'https://openrouter.ai/api/v1',
    protocol: 'chat_completions',
    presets: [
      {
        id: 'openrouter',
        display_name: 'OpenRouter (星辰4.0 免费)',
        base_url: 'https://openrouter.ai/api/v1',
        model: 'xingchen-agi/xing4.0-29b-a4b:free',
        reasoning_enabled: true,
      },
    ],
  };

  // Preset selection
  manager.applyPreset('openrouter');
  assert.equal(manager.formPresetId.value, 'openrouter');
  assert.equal(manager.formModel.value, 'xingchen-agi/xing4.0-29b-a4b:free');
  assert.equal(manager.formBaseUrl.value, 'https://openrouter.ai/api/v1');
  assert.equal(manager.formReasoningEnabled.value, true);

  // Consent is required
  manager.formApiKey.value = 'sk-custom-secret';
  manager.formDataProcessingAccepted.value = false;
  manager.formProviderType.value = 'custom';

  const testWithoutConsent = await manager.testConnection();
  assert.equal(testWithoutConsent, false);
  assert.match(manager.testError.value, /数据处理/);

  // Connection test with fake client
  let testedPayload = null;
  const fakeTestClient = async (payload) => {
    testedPayload = payload;
    return { connected: true, provider: 'custom', model: payload.model };
  };

  manager.formDataProcessingAccepted.value = true;
  for (const invalid of ['https://api.kado.so/v1', 'http://openrouter.ai/api/v1', 'https://openrouter.ai:8080/v1', 'https://openrouter.ai/v2']) {
    manager.formBaseUrl.value = invalid;
    assert.equal(manager.saveSettings().success, false);
    assert.equal(await manager.testConnection(fakeTestClient), false);
    assert.match(manager.testError.value, /许可域名/);
    assert.equal(testedPayload, null);
  }
  manager.formBaseUrl.value = 'https://openrouter.ai/api/v1';
  const testSuccess = await manager.testConnection(fakeTestClient);
  assert.equal(testSuccess, true);
  assert.equal(testedPayload.api_key, 'sk-custom-secret');
  assert.match(manager.testSuccess.value, /连接成功/);

  // Save settings: verified that save does NOT trigger network requests
  let fetchCount = 0;
  globalThis.fetch = async () => {
    fetchCount++;
    throw Error('Unexpected network call during save');
  };

  const saved = manager.saveSettings();
  assert.equal(saved.success, true);
  assert.equal(fetchCount, 0, 'saveSettings must not make automated network calls');
  assert.equal(manager.providerType.value, 'custom');
  assert.equal(manager.shortLabel.value, '星辰4.0/免费');
  assert.equal(manager.isCustomActive.value, true);
  assert.equal(manager.hasCustomApiKey.value, true);

  // Snapshot building
  const snapshot = manager.getSnapshot();
  assert.deepEqual(snapshot, {
    base_url: 'https://openrouter.ai/api/v1',
    model: 'xingchen-agi/xing4.0-29b-a4b:free',
    api_key: 'sk-custom-secret',
    data_processing_accepted: true,
    reasoning_enabled: true,
  });
});

test('consultation request passes custom_provider snapshot with session and attachments without saving key in turns', async () => {
  let streamBody = null;
  const fakeClient = {
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }),
    consultStream: async (body, options) => {
      streamBody = body;
      options.onStage({ step: 'compose', index: 4, label: '生成答复' });
      return {
        ...fixture,
        session_id: SESSION_UUID,
        turn_id: TURN_UUID,
        attachments: [
          {
            id: ATTACHMENT_UUID,
            status: 'bound',
            original_name: '劳动合同.pdf',
            media_type: 'application/pdf',
            size_bytes: 1024,
            page_count: 1,
            extraction_method: 'ocr',
            warnings: [],
            confirmed_text: '已确认合同文本',
          },
        ],
      };
    },
    clearCsrfToken: () => {},
  };

  const session = useConsultationModule.createConsultation(fakeClient);
  await session.initialize();

  const customSnapshot = {
    base_url: 'https://openrouter.ai/api/v1',
    model: 'xingchen-agi/xing4.0-29b-a4b:free',
    api_key: 'sk-secret-token',
    data_processing_accepted: true,
    reasoning_enabled: true,
  };

  // Add confirmed attachment with valid UUID
  session.attachments.value = [
    {
      id: ATTACHMENT_UUID,
      status: 'confirmed',
      original_name: '劳动合同.pdf',
      media_type: 'application/pdf',
      size_bytes: 1024,
      page_count: 1,
      extraction_method: 'ocr',
      warnings: [],
      confirmed_text: '已确认合同文本',
      blocks: [],
      error_code: null,
    },
  ];

  await session.send('申请仲裁事实核对', { custom_provider: customSnapshot });

  assert.equal(streamBody.message, '申请仲裁事实核对');
  assert.deepEqual(streamBody.attachment_ids, [ATTACHMENT_UUID]);
  assert.deepEqual(streamBody.custom_provider, customSnapshot);

  // Verify turn does NOT store custom_provider or sensitive keys
  assert.equal(session.turns.value.length, 1);
  assert.equal(session.turns.value[0].custom_provider, undefined);
  assert.doesNotMatch(JSON.stringify(session.turns.value), /sk-secret-token/);
});

test('regenerateTurn passes custom_provider in JSON body to correct session/turn route', async () => {
  let requestUrl = '';
  let requestMethod = '';
  let requestBody = null;

  globalThis.fetch = async (url, options) => {
    requestUrl = url;
    requestMethod = options.method;
    requestBody = options.body ? JSON.parse(options.body) : null;
    return Response.json({
      ...fixture,
      session_id: SESSION_UUID,
      turn_id: TURN_UUID,
      degraded: false,
    });
  };

  const customSnapshot = {
    base_url: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
    api_key: 'sk-deepseek-key',
    data_processing_accepted: true,
  };

  // Regeneration with custom provider uses /api/sessions/{session}/turns/{turn}/regenerate
  await http.regenerateTurn(SESSION_UUID, TURN_UUID, { custom_provider: customSnapshot });
  assert.equal(requestUrl, `/api/sessions/${SESSION_UUID}/turns/${TURN_UUID}/regenerate`);
  assert.equal(requestMethod, 'POST');
  assert.deepEqual(requestBody.custom_provider, customSnapshot);

  // Regeneration without custom provider
  requestBody = null;
  await http.regenerateTurn(SESSION_UUID, TURN_UUID);
  assert.equal(requestUrl, `/api/sessions/${SESSION_UUID}/turns/${TURN_UUID}/regenerate`);
  assert.equal(requestBody, null);
});

test('failed send with custom provider preserves user draft and does not add false turn', async () => {
  const fakeClient = {
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }),
    consultStream: async () => {
      throw Error('503 Upstream Provider Offline');
    },
    clearCsrfToken: () => {},
  };

  const session = useConsultationModule.createConsultation(fakeClient);
  await session.initialize();

  const customSnapshot = {
    base_url: 'https://openrouter.ai/api/v1',
    model: 'xingchen-agi/xing4.0-29b-a4b:free',
    api_key: 'sk-invalid',
    data_processing_accepted: true,
  };

  await assert.rejects(
    session.send('公司无故扣减押金', { custom_provider: customSnapshot })
  );

  assert.equal(session.draft.value, '公司无故扣减押金', 'Draft must be preserved on failure');
  assert.equal(session.turns.value.length, 0, 'No fake turn must be recorded');
  assert.equal(session.busy.value, false, 'Busy state must reset');
});

test('clearSecrets completely purges in-memory keys and custom profile', async () => {
  const { createCustomModelManager } = useCustomModelModule;
  const manager = createCustomModelManager();
  manager.serverConfig.value = {
    enabled: true,
    allowed_hosts: ['openrouter.ai'],
    default_model: 'xingchen-agi/xing4.0-29b-a4b:free',
    default_base_url: 'https://openrouter.ai/api/v1',
    protocol: 'chat_completions',
    presets: [],
  };
  manager.formBaseUrl.value = manager.serverConfig.value.default_base_url;
  manager.formApiKey.value = 'sk-confidential-user-key';
  manager.formDataProcessingAccepted.value = true;
  manager.formProviderType.value = 'custom';
  manager.saveSettings();

  assert.equal(manager.providerType.value, 'custom');
  assert.equal(manager.hasCustomApiKey.value, true);

  // Logout / account switch / explicit deactivation
  manager.clearSecrets();

  assert.equal(manager.providerType.value, 'platform');
  assert.equal(manager.hasCustomApiKey.value, false);
  assert.equal(manager.formApiKey.value, '');
  assert.equal(manager.activeCustomProfile.value, null);
  assert.equal(manager.shortLabel.value, '平台默认 (DeepSeek)');
});

test('zero persistence: custom keys and profiles never touch localStorage or sessionStorage', async () => {
  const { createCustomModelManager } = useCustomModelModule;
  const manager = createCustomModelManager();
  manager.serverConfig.value = {
    enabled: true,
    allowed_hosts: ['openrouter.ai'],
    default_model: 'xingchen-agi/xing4.0-29b-a4b:free',
    default_base_url: 'https://openrouter.ai/api/v1',
    protocol: 'chat_completions',
    presets: [],
  };
  manager.applyPreset('openrouter');
  manager.formApiKey.value = 'sk-sensitive-test-secret';
  manager.formDataProcessingAccepted.value = true;
  manager.saveSettings();

  if (typeof globalThis.localStorage !== 'undefined') {
    const raw = JSON.stringify(globalThis.localStorage);
    assert.doesNotMatch(raw, /sk-sensitive-test-secret|openrouter/);
  }
  if (typeof globalThis.sessionStorage !== 'undefined') {
    const raw = JSON.stringify(globalThis.sessionStorage);
    assert.doesNotMatch(raw, /sk-sensitive-test-secret|openrouter/);
  }
});

test('sendBlockReason enforces account-only BYOK and bypasses platform quota check only for accounts', async () => {
  const { sendBlockReason } = presentationModule;

  const baseAccountState = {
    initialized: true,
    identity: 'account',
    locked: false,
    draft: '咨询拖欠工资问题',
    attachments: [],
    quota: { daily_token_limit: 100000, used_tokens: 100000, reserved_tokens: 0, remaining_tokens: 0, day_resets_at: '', },
    privacyRequired: false,
    isCustomProvider: false,
  };

  // Platform default with quota=0 -> blocked
  assert.match(sendBlockReason(baseAccountState), /额度/);

  // Custom provider with quota=0 for account -> allowed
  assert.equal(sendBlockReason({ ...baseAccountState, isCustomProvider: true }), '');

  // Custom provider for guest or trial -> strictly blocked
  assert.match(sendBlockReason({ ...baseAccountState, identity: 'guest', isCustomProvider: true }), /登录|试用/);
  assert.match(sendBlockReason({ ...baseAccountState, identity: 'trial', isCustomProvider: true }), /登录用户/);

  // Other gates still apply to custom provider
  assert.match(
    sendBlockReason({ ...baseAccountState, isCustomProvider: true, attachments: [{ status: 'review_required' }] }),
    /核对/
  );
  assert.match(
    sendBlockReason({ ...baseAccountState, isCustomProvider: true, privacyRequired: true }),
    /隐私/
  );
});

test('model short label rules for free presets, vendor relays and custom endpoints', async () => {
  const { getShortModelLabel } = useCustomModelModule;

  assert.equal(getShortModelLabel('xingchen-agi/xing4.0-29b-a4b:free'), '星辰4.0/免费');
  assert.equal(getShortModelLabel('recursive/flint-v1.0:free'), 'Flint/免费');
  assert.equal(getShortModelLabel('nvidia/nemotron-3.5-super-vl:free'), 'Nemotron/免费');
  assert.equal(getShortModelLabel('deepseek-chat'), 'DeepSeek-V3');
  assert.equal(getShortModelLabel('deepseek-reasoner'), 'DeepSeek-R1');
  assert.equal(getShortModelLabel('deepseek-flash'), 'DeepSeek (自有)');
  assert.equal(getShortModelLabel('gpt-6.1-sol'), 'GPT-6.1 / 自有');
  assert.equal(getShortModelLabel('custom-provider/my-model'), 'my-model');
  assert.equal(getShortModelLabel(''), '未指定');
});
