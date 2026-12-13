import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { parse } from '@vue/compiler-sfc';

let server;
let api;
let http;
let consultationModule;
let presentationModule;

const originalFetch = globalThis.fetch;
const fixture = JSON.parse(
  await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')
).response;
const encoder = new TextEncoder();

function stream(text) {
  const bytes = encoder.encode(text);
  return new Response(
    new ReadableStream({
      start(controller) {
        controller.enqueue(bytes);
        controller.close();
      },
    }),
    { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } }
  );
}

const frame = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

function mockAccount() {
  return {
    user: {
      id: '11111111-1111-4111-8111-111111111111',
      email: 'user@example.com',
      role: 'user',
      status: 'active',
      verified_at: '2026-10-01T00:00:00Z',
      created_at: '2026-10-01T00:00:00Z',
    },
    quota: {
      daily_token_limit: 100000,
      used_tokens: 0,
      reserved_tokens: 0,
      remaining_tokens: 100000,
      day_resets_at: '2026-12-02T16:00:00Z',
    },
    privacy_version: '2026-10-25',
    privacy_acceptance_required: false,
  };
}

before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  api = await server.ssrLoadModule('/src/api/client.ts');
  http = await server.ssrLoadModule('/src/api/http.js');
  consultationModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  presentationModule = await server.ssrLoadModule('/src/live/presentation.ts');
});

beforeEach(() => {
  api.clearCsrfToken();
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

test('runtime-config validator accepts anonymous_trial_enabled boolean and rejects malformed types', async () => {
  for (const enabled of [true, false]) {
    globalThis.fetch = async () =>
      Response.json({
        identity_mode: 'account',
        anonymous_trial_enabled: enabled,
        max_message_length: 4000,
        trial_max_message_length: 3000,
      });
    const config = await api.getRuntimeConfig();
    assert.equal(config.identity_mode, 'account');
    assert.equal(config.anonymous_trial_enabled, enabled);
  }

  for (const badValue of ['false', 0, null, {}]) {
    globalThis.fetch = async () =>
      Response.json({
        identity_mode: 'account',
        anonymous_trial_enabled: badValue,
      });
    await assert.rejects(() => api.getRuntimeConfig());
  }
});

test('account guest mode hides model selection and enforces trial closed state', async () => {
  let trialStarts = 0;
  const session = consultationModule.createConsultation({
    getRuntimeConfig: async () => ({
      identity_mode: 'account',
      anonymous_trial_enabled: false,
      max_message_length: 4000,
      trial_max_message_length: 3000,
    }),
    getPrivacyPolicy: async () => ({ version: '2026-10-25', text: 'policy' }),
    getCurrentAccount: async () => {
      throw { status: 401 };
    },
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken() {},
    startTrial: async () => {
      trialStarts++;
      return { identity_id: 'trial-1', quota: { remaining_total: 5 } };
    },
  });

  await session.initialize();
  assert.equal(session.identity.value, 'guest');
  assert.equal(session.anonymousTrialEnabled.value, false);
  assert.equal(session.canSelectModel.value, false);

  await assert.rejects(
    () => session.beginTrial(true),
    /受邀\/已注册账户/
  );
  assert.equal(trialStarts, 0);

  await assert.rejects(
    () => session.send('房东不退押金'),
    /受邀\/已注册账户/
  );

  assert.match(
    presentationModule.quotaLabel('guest', null, { anonymousTrialEnabled: false }),
    /受邀\/已注册账户/
  );
  assert.match(
    presentationModule.sendBlockReason({
      initialized: true,
      identity: 'guest',
      locked: false,
      draft: '房东不退押金',
      attachments: [],
      quota: null,
      privacyRequired: false,
      anonymousTrialEnabled: false,
    }),
    /当前仅限受邀\/已注册账户登录使用/
  );
  assert.equal(
    presentationModule.requiresSubmissionRecovery(
      new api.ApiError({ code: 'trial_unavailable', status: 403, message: '', userMessage: '' })
    ),
    false
  );
  assert.equal(
    presentationModule.requiresSubmissionRecovery(
      new api.ApiError({ code: 'trial_model_selection_forbidden', status: 403, message: '', userMessage: '' })
    ),
    false
  );
});

test('account trial mode keeps model selection hidden and strips provider_id / custom_provider from requests', async () => {
  let capturedPayload = null;
  let capturedOptions = null;
  const session = consultationModule.createConsultation({
    getRuntimeConfig: async () => ({
      identity_mode: 'account',
      anonymous_trial_enabled: true,
      max_message_length: 4000,
      trial_max_message_length: 3000,
    }),
    getPrivacyPolicy: async () => ({ version: '2026-10-25', text: 'policy' }),
    getCurrentAccount: async () => {
      throw { status: 401 };
    },
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken() {},
    startTrial: async () => ({ identity_id: 'trial-1', quota: { remaining_total: 5 } }),
    consultStream: async (payload, options) => {
      capturedPayload = payload;
      capturedOptions = options;
      return { ...fixture, quota: { remaining_total: 4 } };
    },
  });

  await session.initialize();
  assert.equal(session.canSelectModel.value, false);
  await session.beginTrial(true);
  assert.equal(session.identity.value, 'trial');
  assert.equal(session.canSelectModel.value, false);

  await session.send('房东不退押金怎么办', {
    provider_id: 'qwen_kimi',
    custom_provider: null,
  });

  assert.equal(capturedOptions.trial, true);
  assert.equal(capturedPayload.message, '房东不退押金怎么办');
  assert.equal('provider_id' in capturedPayload, false);
  assert.equal('custom_provider' in capturedPayload, false);
});

test('logged-in account and local_full_test modes keep model selection enabled and pass provider_id', async () => {
  for (const mode of ['account', 'local_full_test']) {
    let capturedPayload = null;
    const session = consultationModule.createConsultation({
      getRuntimeConfig: async () => ({
        identity_mode: mode,
        anonymous_trial_enabled: false,
        max_message_length: 4000,
        trial_max_message_length: 3000,
      }),
      getPrivacyPolicy: async () => ({ version: '2026-10-25', text: 'policy' }),
      getCurrentAccount: async () => mockAccount(),
      refreshCsrfToken: async () => 'x'.repeat(32),
      listSessions: async () => ({ sessions: [] }),
      clearCsrfToken() {},
      consultStream: async (payload) => {
        capturedPayload = payload;
        return fixture;
      },
    });

    await session.initialize();
    assert.equal(session.canSelectModel.value, true);
    await session.send('公司拖欠加班费怎么维权', { provider_id: 'qwen' });
    assert.equal(capturedPayload.provider_id, 'qwen');
  }
});

test('trial transport endpoints never attach provider_id or custom_provider', async () => {
  const sentBodies = [];
  globalThis.fetch = async (url, options) => {
    sentBodies.push({ url, body: JSON.parse(options.body) });
    if (url === '/api/trial/consult/stream') {
      return stream(frame('result', fixture));
    }
    return Response.json(fixture);
  };

  await api.consultStream(
    {
      message: '房东扣押金',
      provider_id: 'qwen_kimi',
    },
    { trial: true }
  );

  await api.consultStream(
    {
      message: '房东扣押金',
      custom_provider: {
        base_url: 'https://api.openai.com/v1',
        model: 'gpt-6.1-sol',
        api_key: 'sk-test-never-sent',
        data_processing_accepted: true,
      },
    },
    { trial: true }
  );

  await http.trialConsult({
    message: '房东扣押金',
    provider_id: 'qwen_glm',
    providerId: 'qwen_kimi',
  });

  assert.equal(sentBodies.length, 3);
  assert.equal(sentBodies[0].url, '/api/trial/consult/stream');
  assert.deepEqual(sentBodies[0].body, { message: '房东扣押金' });
  assert.equal(sentBodies[1].url, '/api/trial/consult/stream');
  assert.deepEqual(sentBodies[1].body, { message: '房东扣押金' });
  assert.equal(sentBodies[2].url, '/api/trial/consult');
  assert.deepEqual(sentBodies[2].body, { message: '房东扣押金' });
});

test('App.vue gates ModelPicker, sidebar model settings, ModelDialog, and closed trial UI cleanly', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const { descriptor } = parse(appVue);
  assert.ok(descriptor.template?.ast, 'App.vue template AST must exist');

  function findTags(node, tagName) {
    const found = [];
    if (node?.tag === tagName) found.push(node);
    if (node?.children) {
      for (const child of node.children) {
        if (child.type === 1) found.push(...findTags(child, tagName));
      }
    }
    return found;
  }

  const pickers = findTags(descriptor.template.ast, 'ModelPicker');
  assert.equal(pickers.length, 2, 'App.vue should have 2 ModelPicker instances (home + dock)');
  for (const picker of pickers) {
    const vIf = picker.props.find((p) => p.name === 'if');
    assert.ok(vIf && vIf.exp?.content === 'canSelectModel', 'Every ModelPicker must be gated by v-if="canSelectModel"');
  }

  const dialogs = findTags(descriptor.template.ast, 'ModelDialog');
  assert.equal(dialogs.length, 1);
  const dialogIf = dialogs[0].props.find((p) => p.name === 'if');
  assert.ok(
    dialogIf && /canSelectModel/.test(dialogIf.exp?.content || ''),
    'ModelDialog must be gated by canSelectModel'
  );

  assert.match(appVue, /<div\s+v-if="canSelectModel"\s+class="live-sidebar-model-wrap">/);
  assert.match(appVue, /<template\s+v-if="anonymousTrialEnabled">[\s\S]*?开启免费试用[\s\S]*?<\/template>/);
  assert.match(appVue, /<template\s+v-if="anonymousTrialEnabled">[\s\S]*?阅读政策并开始试用[\s\S]*?<\/template>/);
  assert.match(appVue, /当前仅限受邀\/已注册账户登录使用，暂未开放匿名试用/);
  assert.doesNotMatch(descriptor.template.content, /\s:?style\s*=/);
  assert.doesNotMatch(descriptor.template.content, /\bv-html\b/);
});
