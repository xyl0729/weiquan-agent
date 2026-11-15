import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp, nextTick } from 'vue';
import { renderToString } from 'vue/server-renderer';
import { readFile } from 'node:fs/promises';

let server;
const originalFetch = globalThis.fetch;
before(async () => { server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' }); });
after(async () => { globalThis.fetch = originalFetch; await server?.close(); });

test('content review failures retain consultation input, attachments and the previous turn', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const { responseError } = await server.ssrLoadModule('/src/api/http.js');
  const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
  for (const [code, status] of [['content_review_required', 422], ['content_review_unavailable', 503]]) {
    const failure = await responseError(Response.json({ detail: { code } }, { status }));
    const session = createConsultation({
      getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
      getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
      listSessions: async () => ({ sessions: [] }), clearCsrfToken() {},
      consultStream: async () => { throw failure; },
      regenerateTurn: async () => { throw failure; },
    });
    await session.initialize();
    session.sessionId.value = fixture.session_id;
    session.turns.value = [{ turn_id: fixture.turn_id, user_message: '此前问题', response: { ...fixture, degraded: true, regeneration_available: true } }];
    session.attachments.value = [{ id: 'material-one', status: 'confirmed', confirmed_text: '保留原材料' }];
    session.draft.value = '本次待核对内容';
    const previous = JSON.stringify(session.turns.value);
    await assert.rejects(session.send(), error => error.code === code);
    assert.equal(session.draft.value, '本次待核对内容');
    assert.equal(session.attachments.value[0].confirmed_text, '保留原材料');
    assert.equal(JSON.stringify(session.turns.value), previous);
    await assert.rejects(session.regenerateLatest(), error => error.code === code);
    assert.equal(JSON.stringify(session.turns.value), previous);
    assert.equal(session.busy.value, false);
  }
});

test('content review tool errors retain old drafts and do not interpret excerpt text as a transport failure', async () => {
  const tools = [
    ['/src/components/tools/DocumentDraftTool.vue', 'generateAiDraft', 'previewResult'],
    ['/src/components/tools/MaterialReviewTool.vue', 'startReview', 'reviewResult'],
    ['/src/components/tools/MaterialReviewTool.vue', 'startContractReview', 'contractReviewResult'],
    ['/src/components/tools/MaterialCrosscheckTool.vue', 'startCrosscheck', 'result'],
    ['/src/components/tools/PracticalSkillTool.vue', 'startAnalysis', 'result'],
  ];
  for (const [path, action, resultKey] of tools) {
    const component = (await server.ssrLoadModule(path)).default;
    for (const [code, status] of [['content_review_required', 422], ['content_review_unavailable', 503]]) {
      let state;
      await renderToString(createSSRApp({ setup() {
        state = component.setup({ generation: 1, identity: 'account', userId: 'u1', sessionId: 's1', selectedProviderId: 'qwen', isCustomModel: false, skillId: 'timeline' }, { emit() {}, expose() {} });
        return () => null;
      } }));
      if (state.form) {
        state.selectUse('negotiation');
        state.form.facts = '对方声称操作超时，尚未核对。';
        state.editedBody.value = '旧正文仍可使用';
      } else if (state.pastedText) {
        state.pastedText.value = '对方声称操作超时，尚未核对。';
        state.reviewMethod.value = 'ai';
      } else {
        state.cards.value = [{ id: 'one', name: '合同', text: '原材料一' }, { id: 'two', name: '回复', text: '原材料二' }];
      }
      await nextTick();
      const old = { kind: 'refund_request', title: '旧版本', body: '旧正文仍可使用', missing_fields: [], notice: '旧草稿提示' };
      state[resultKey].value = old;
      state.notice.value = '此前已完成';
      const previous = JSON.stringify(state[resultKey].value);
      const input = JSON.stringify(state.form || state.pastedText?.value || state.cards.value);
      let calls = 0;
      globalThis.fetch = async () => { calls++; return Response.json({ detail: { code, message: 'SECRET MODEL COMMENT', review_issues: [{ category: 'unsupported_fact', excerpt: '对方声称操作超时、无法解析，<script>alert("原文")</script>。', question: 'SECRET QUESTION' }] } }, { status }); };
      await state[action]();
      assert.equal(calls, 1, `${path} must reach the real API parser`);
      assert.equal(JSON.stringify(state[resultKey].value), previous, `${path} keeps the old result`);
      assert.equal(JSON.stringify(state.form || state.pastedText?.value || state.cards.value), input);
      assert.match(state.error.value, /内容核对未完成/);
      assert.match(state.error.value, /本次未生成新结果/);
      assert.match(state.error.value, /对方声称操作超时/);
      assert.doesNotMatch(state.error.value, /SECRET|请求超时，请检查网络/);
      assert.equal(state.notice.value, '');
      if (state.editedBody) {
        assert.equal(state.editedBody.value, '旧正文仍可使用');
        const html = await renderToString(createSSRApp({ ...component, setup: () => state }, { generation: 1, identity: 'account', userId: 'u1' }));
        assert.match(html, /&lt;script&gt;/);
        assert.doesNotMatch(html, /<script>|SECRET/);
        assert.match(html, /旧正文仍可使用/);
        assert.match(html, /class="[^\"]*copy-btn"/);
      }
    }
  }
});

test('positive usage from a custom provider receives the same bounded participation disclosure', async () => {
  const { generationDisclosure } = await server.ssrLoadModule('/src/live/generationDisclosure.ts');
  assert.equal(generationDisclosure({ usage: { provider: 'custom', total_tokens: 23 } }).kind, 'participated');
  assert.equal(generationDisclosure({ usage: { provider: 'custom', total_tokens: 23 }, degraded: true }).kind, 'degraded-participated');
  assert.equal(generationDisclosure({ usage: { provider: 'custom', total_tokens: 0 } }).kind, 'unknown');
});

test('saving a custom profile respects operator disable before any consultation can use it', async () => {
  const { createCustomModelManager } = await server.ssrLoadModule('/src/composables/useCustomModel.ts');
  for (const config of [null, { enabled: false, allowed_hosts: [], presets: [] }]) {
    const manager = createCustomModelManager();
    manager.serverConfig.value = config;
    manager.formProviderType.value = 'custom';
    manager.formApiKey.value = 'offline-browser-key';
    manager.formDataProcessingAccepted.value = true;
    assert.equal(manager.saveSettings().success, false);
    assert.equal(manager.getSnapshot(), null);
  }
});

test('new custom settings do not recommend previously failed endpoints or keep their fallback presets', async () => {
  const { createCustomModelManager } = await server.ssrLoadModule('/src/composables/useCustomModel.ts');
  const manager = createCustomModelManager();
  manager.initForm();
  assert.equal(manager.formBaseUrl.value, 'https://api.deepseek.com');
  assert.equal(manager.formModel.value, 'deepseek-flash');
  assert.ok(manager.availablePresets.value.every(p => !/openrouter|ps\.air-outer/.test(p.base_url)));
});

test('a configured model name does not assign a relay to an unrelated vendor', async () => {
  const { formatModelShortLabel } = await server.ssrLoadModule('/src/composables/useCustomModel.ts');
  const label = formatModelShortLabel('custom', {
    base_url: 'https://ps.air-outer.com/v1', model: 'gpt-6.1-sol', api_key: 'offline-key',
    data_processing_accepted: true, reasoning_enabled: false,
  });
  assert.match(label, /GPT-6\.1|gpt-6\.1/);
  assert.doesNotMatch(label, /OpenAI/);
});

test('a degraded consultation explains the safe rate-limit code without requiring another test call', async () => {
  const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
  const component = (await server.ssrLoadModule('/src/live/ResponseDocument.vue')).default;
  const html = await renderToString(createSSRApp(component, { response: {
    ...fixture, degraded: true, provider_error_code: 'provider_rate_limited',
    usage: { ...fixture.usage, provider: 'custom', total_tokens: 0 },
  } }));
  assert.match(html, /限流/);
  assert.doesNotMatch(html, /实际调用自有模型/);
});

test('explicit connection checks distinguish rate limits from rejected credentials using safe codes', async () => {
  const { responseError } = await server.ssrLoadModule('/src/api/http.js');
  for (const [code, expected] of [
    ['provider_rate_limited', /限流/], ['provider_rejected', /认证|访问.*拒绝/],
  ]) {
    const error = await responseError(Response.json({ detail: {
      code, message: 'private-upstream-error-must-not-be-shown',
    } }, { status: 503 }));
    assert.match(error.userMessage, expected);
    assert.doesNotMatch(error.userMessage, /private-upstream/);
  }
});

test('a degraded response retains unbound materials and draft, without storing API credentials in turns', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
  for (const [bound, degraded] of [[false, true], [false, false], [true, true]]) {
    const session = createConsultation({
      getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
      getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
      listSessions: async () => ({ sessions: [] }),
      clearCsrfToken() {},
      consultStream: async () => ({
        ...fixture, degraded, regeneration_available: bound,
        attachments: bound ? [{ id: 'material-one', status: 'bound' }] : [],
      }),
    });
    await session.initialize();
    session.attachments.value = [{ id: 'material-one', status: 'confirmed', confirmed_text: 'synthetic receipt' }];
    const profile = { base_url: 'https://openrouter.ai/api/v1', model: 'recursive/flint-v1.0:free', api_key: 'private-client-only-sentinel', data_processing_accepted: true };
    await session.send('synthetic material followup', { custom_provider: profile });
    assert.equal(session.draft.value, bound ? '' : 'synthetic material followup');
    assert.equal(session.attachments.value.length, bound ? 0 : 1);
    assert.doesNotMatch(JSON.stringify(session.turns.value), /private-client-only-sentinel|custom_provider/);
  }
});

test('same-turn composition retry respects the server frozen-snapshot capability', async () => {
  const { eligibleForRegeneration } = await server.ssrLoadModule('/src/live/regeneration.ts');
  const response = { degraded: true, reply: { text: 'retained rule answer' } };
  assert.equal(eligibleForRegeneration({ ...response, regeneration_available: false }), false);
  assert.equal(eligibleForRegeneration({ ...response, regeneration_available: true }), true);
});

test('regeneration forwards current credentials without retaining them in a rewritten turn', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
  let forwarded;
  const session = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }), clearCsrfToken() {},
    consultStream: async () => ({ ...fixture, degraded: true, regeneration_available: true }),
    regenerateTurn: async (sessionId, turnId, body) => {
      forwarded = body;
      return { ...fixture, session_id: sessionId, turn_id: turnId, degraded: false, regeneration_available: false };
    },
  });
  await session.initialize();
  const profile = { base_url: 'https://openrouter.ai/api/v1', model: 'recursive/flint-v1.0:free', api_key: 'private-regeneration-only-key', data_processing_accepted: true };
  await session.send('synthetic question', { custom_provider: profile });
  await session.regenerateLatest({ custom_provider: profile });
  assert.equal(forwarded.custom_provider.api_key, profile.api_key);
  assert.doesNotMatch(JSON.stringify(session.turns.value), /private-regeneration-only-key|custom_provider/);
});
