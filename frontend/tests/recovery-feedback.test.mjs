import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let createSession;
let createCaseManager;
let presentationModule;
let clientModule;
let responseDocumentModule;

const rootDir = fileURLToPath(new URL('..', import.meta.url));
const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;

function mockClient(overrides = {}) {
  return {
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }),
    consultStream: async () => fixture,
    clearCsrfToken: () => {},
    ...overrides,
  };
}

before(async () => {
  server = await createServer({
    root: rootDir,
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  createSession = (await server.ssrLoadModule('/src/composables/useConsultation.ts')).createConsultation;
  createCaseManager = (await server.ssrLoadModule('/src/composables/useCaseManagement.ts')).createCaseManager;
  presentationModule = await server.ssrLoadModule('/src/live/presentation.ts');
  clientModule = await server.ssrLoadModule('/src/api/client.ts');
  responseDocumentModule = await server.ssrLoadModule('/src/live/ResponseDocument.vue');
});

after(async () => {
  await server?.close();
});

test('shared recovery area is located outside home-only branch and accessible to both views', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  const feedbackIndex = appVue.indexOf('<LiveFeedback');
  const recoveryIndex = appVue.indexOf('class="live-recovery"');
  const homeWorkspaceIndex = appVue.indexOf('class="live-home-workspace');
  const consultationIndex = appVue.indexOf('class="live-case-workspace');

  assert.ok(feedbackIndex !== -1, 'LiveFeedback must exist');
  assert.ok(recoveryIndex !== -1, '.live-recovery must exist');
  assert.ok(homeWorkspaceIndex !== -1, '.live-home-workspace must exist');
  assert.ok(consultationIndex !== -1, '.live-case-workspace must exist');

  assert.ok(
    recoveryIndex > feedbackIndex && recoveryIndex < homeWorkspaceIndex,
    '.live-recovery must be placed in shared live-main area before home/consultation branch'
  );

  const homeSlice = appVue.slice(homeWorkspaceIndex, consultationIndex);
  assert.doesNotMatch(
    homeSlice,
    /class="live-recovery"/,
    'Home workspace should not contain duplicate .live-recovery'
  );
});

test('uninitialized recovery area provides reconnect button without duplicate role="alert" or duplicate error text', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const uninitializedBlockMatch = appVue.match(/<div v-if="!initialized" class="live-recovery"[^>]*>([\s\S]*?)<\/div>/);
  assert.ok(uninitializedBlockMatch, 'Must have uninitialized recovery block');
  const uninitializedBlock = uninitializedBlockMatch[0];

  assert.doesNotMatch(
    uninitializedBlock,
    /role=["']alert["']/,
    'Uninitialized recovery block must not have role="alert"'
  );
  assert.doesNotMatch(
    uninitializedBlock,
    /\{\{\s*error\s*\}\}/,
    'Uninitialized recovery block must not output duplicate {{ error }}'
  );
  assert.match(
    uninitializedBlock,
    /@click="initialize"/,
    'Uninitialized recovery block must have button calling initialize'
  );
});

test('bypass button is completely removed and recoveryNeeded cannot be cleared directly in template', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  assert.doesNotMatch(
    appVue,
    /仍要继续编辑发送/,
    'Bypass button text "仍要继续编辑发送" must not exist in App.vue'
  );

  const templateStart = appVue.indexOf('<template>');
  const templateContent = appVue.slice(templateStart);
  assert.doesNotMatch(
    templateContent,
    /recoveryNeeded\s*=\s*false/,
    'Template must not directly set recoveryNeeded = false'
  );
});

test('openSession resets recoveryNeeded only upon successful recovery, preserving draft and notice', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const openSessionMatch = appVue.match(/async function openSession\(id: string\) \{([\s\S]*?)\n\}/);
  assert.ok(openSessionMatch, 'openSession function must exist');
  const openSessionBody = openSessionMatch[1];

  assert.match(
    openSessionBody,
    /openRecoveredSession\(session,\s*id\)/,
    'openSession must use openRecoveredSession when recoveryNeeded is true'
  );
  assert.match(
    openSessionBody,
    /recoveryNeeded\.value\s*=\s*false;/,
    'openSession must reset recoveryNeeded to false upon success'
  );
});

test('recovery guidance distinguishes history-enabled accounts from trial users', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const recoveryBlockMatch = appVue.match(/<div v-else-if="recoveryNeeded" class="live-recovery" role="status">([\s\S]*?)<\/div>\s*<\/div>/);
  assert.ok(recoveryBlockMatch, 'recoveryNeeded block must exist');
  const recoveryBlock = recoveryBlockMatch[0];

  assert.match(
    recoveryBlock,
    /<p v-if="canUseHistory">未收到完整答复。草稿已保留，请先查看历史记录，避免重复发送。<\/p>/,
    'Must show history verification guidance when canUseHistory is true'
  );
  assert.match(
    recoveryBlock,
    /@click="checkHistory"/,
    'Must provide button calling checkHistory when canUseHistory is true'
  );
  assert.match(
    recoveryBlock,
    /<p v-else>未收到完整答复。试用咨询不保存历史记录，草稿已保留，可稍候重试或另开咨询。<\/p>/,
    'Trial recovery guidance must explain trial does not store history and guide to retry or start new'
  );
  assert.match(
    recoveryBlock,
    /@click="requestNew"/,
    'Trial recovery must offer requestNew'
  );
});

test('an old background refresh cannot overwrite a newer history search', async () => {
  let initial = true;
  const pending = [];
  const client = mockClient({ listSessions: options => initial
    ? Promise.resolve({ sessions: [] })
    : new Promise(resolve => pending.push({ options, resolve })) });
  const session = createSession(client);
  await session.initialize();
  initial = false;
  const manager = createCaseManager(session, client);
  const old = session.refreshHistory();
  manager.searchQuery.value = '新关键词';
  const fresh = manager.search();
  pending[1].resolve({ sessions: [{ title: '新搜索结果' }] });
  await fresh;
  pending[0].resolve({ sessions: [{ title: '旧列表' }] });
  await old;
  assert.equal(manager.searchQuery.value, '新关键词');
  assert.equal(session.sessions.value[0].title, '新搜索结果');
});

test('an old history search cannot overwrite a newer filtered refresh', async () => {
  let initial = true;
  const pending = [];
  const client = mockClient({ listSessions: options => initial
    ? Promise.resolve({ sessions: [] })
    : new Promise(resolve => pending.push({ options, resolve })) });
  const session = createSession(client);
  await session.initialize();
  initial = false;
  const manager = createCaseManager(session, client);
  const old = manager.search('关键词');
  const fresh = session.refreshHistory();
  pending[1].resolve({ sessions: [{ title: '新列表' }] });
  await fresh;
  pending[0].resolve({ sessions: [{ title: '旧搜索结果' }] });
  await old;
  assert.equal(session.sessions.value[0].title, '新列表');
  assert.equal(manager.isSearching.value, false);
});

test('runtime behavior: preflight send validation errors are classified as safe rejections', async () => {
  const { isSafeValidationRejection } = presentationModule;
  const session = createSession(mockClient());
  await session.initialize();

  // Negative test: empty message
  let emptyError = null;
  try {
    await session.send('');
  } catch (err) {
    emptyError = err;
  }
  assert.ok(emptyError, 'Empty message must reject');
  assert.equal(isSafeValidationRejection(emptyError), true, 'Empty preflight error must be safe validation rejection');

  // Negative test: custom_provider and provider_id simultaneously
  let conflictError = null;
  try {
    await session.send('测试', {
      custom_provider: { api_url: 'https://example.com/v1', api_key: 'sk-123', model: 'gpt-4o' },
      provider_id: 'deepseek',
    });
  } catch (err) {
    conflictError = err;
  }
  assert.ok(conflictError, 'Conflicting provider options must reject');
  assert.equal(isSafeValidationRejection(conflictError), true, 'Conflicting provider options preflight must be safe validation rejection');
});

test('runtime negative test: context change after consultStream return must NOT be a safe rejection', async () => {
  const { isSafeValidationRejection } = presentationModule;
  let session;
  session = createSession(mockClient({
    loginAccount: async () => ({ user: { id: 'u1' }, quota: {} }),
    consultStream: async () => {
      // Simulate state transition during consultStream, bumping context version
      session.busy.value = false;
      await session.login('user@example.com', 'password123');
      return fixture;
    },
  }));
  await session.initialize();

  let postReturnError = null;
  try {
    await session.send('测试退押金');
  } catch (err) {
    postReturnError = err;
  }

  assert.ok(postReturnError, 'Must throw error when context changes after consultStream');
  assert.equal(postReturnError.message, '账户状态已改变，请重新查看记录。');
  assert.ok(postReturnError instanceof Error, 'Must be an instance of standard Error');
  assert.ok(!(postReturnError instanceof clientModule.ApiError), 'Must NOT be an ApiError');
  assert.equal(
    isSafeValidationRejection(postReturnError),
    false,
    'Post-response context change must NOT be classified as safe validation rejection'
  );
});

test('runtime negative test: provider_configuration, 409 and 5xx are NOT safe validation rejections', () => {
  const { isSafeValidationRejection } = presentationModule;
  const { ApiError } = clientModule;

  // Provider configuration error is a 503 provider error, cannot be treated as preflight safe rejection
  const provConfigErr = new ApiError({ code: 'provider_configuration', status: 503, message: 'config error', userMessage: '配置错误' });
  assert.equal(isSafeValidationRejection(provConfigErr), false, 'provider_configuration must NOT be safe rejection');

  // 409 Conflict cannot be safe rejection
  const conflictErr = new ApiError({ code: 'consultation_conflict', status: 409, message: 'conflict', userMessage: '冲突' });
  assert.equal(isSafeValidationRejection(conflictErr), false, '409 consultation_conflict must NOT be safe rejection');

  // 5xx error cannot be safe rejection even if code matches
  const server500Err = new ApiError({ code: 'request_validation', status: 500, message: 'server error', userMessage: '服务器错误' });
  assert.equal(isSafeValidationRejection(server500Err), false, '500 error must NOT be safe rejection');

  // Whitelisted codes without 5xx/409 are safe rejections
  const safeReqVal = new ApiError({ code: 'request_validation', status: 422, message: '', userMessage: '' });
  assert.equal(isSafeValidationRejection(safeReqVal), true, '422 request_validation must be safe rejection');

  const safeInvReq = new ApiError({ code: 'invalid_request', status: 422, message: '', userMessage: '' });
  assert.equal(isSafeValidationRejection(safeInvReq), true, '422 invalid_request must be safe rejection');

  const safeInvProv = new ApiError({ code: 'invalid_provider', status: 422, message: '', userMessage: '' });
  assert.equal(isSafeValidationRejection(safeInvProv), true, '422 invalid_provider must be safe rejection');

  // Plain Error is not safe rejection
  assert.equal(isSafeValidationRejection(new Error('plain error')), false, 'Plain Error must NOT be safe rejection');
});

test('terminal generation rejections preserve the draft and allow manual retry without ambiguous-result recovery', async () => {
  const { requiresSubmissionRecovery } = presentationModule;
  assert.equal(typeof requiresSubmissionRecovery, 'function');
  const { ApiError } = clientModule;
  for (const [code, status] of [
    ['content_review_unavailable', 503],
    ['content_review_required', 422],
    ['provider_invalid_output', 503],
    ['provider_rejected', 503],
    ['provider_network', 503],
    ['provider_timeout', 503],
    ['provider_rate_limited', 503],
    ['provider_busy', 503],
    ['provider_unavailable', 503],
    ['trial_daily_capacity_exceeded', 429],
    ['trial_quota_exceeded', 429],
  ]) {
    const error = new ApiError({ code, status, message: '', userMessage: '本次正文暂未发布' });
    const session = createSession(mockClient({ consultStream: async () => { throw error; } }));
    await session.initialize();
    session.draft.value = '网购名牌运动鞋经鉴定为假货，要求商家退一赔三但被拒绝。';
    await assert.rejects(session.send(session.draft.value), caught => caught === error);
    assert.equal(session.draft.value, '网购名牌运动鞋经鉴定为假货，要求商家退一赔三但被拒绝。');
    assert.equal(session.turns.value.length, 0);
    assert.equal(requiresSubmissionRecovery(error), false);
  }
  for (const [code, status] of [['network_error', 0], ['stream_interrupted', 503], ['consultation_conflict', 409], ['content_review_unavailable', 0], ['provider_invalid_output', 0], ['internal_error', 500]]) {
    assert.equal(requiresSubmissionRecovery(new ApiError({ code, status, message: '', userMessage: '' })), true, code);
  }
  assert.equal(requiresSubmissionRecovery(new Error('context changed after success')), true);
});

test('actual App recovery functions require successful history verification before manual unlock', async () => {
  const source = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const names = ['locked', 'historyChecked', 'sessionId', 'identity', 'historyError',
    'recoveryNeeded', 'canUseHistory', 'drawer', 'notice'];
  const state = Object.fromEntries(names.map(name => [name, { value: null }]));
  state.locked.value = false;
  state.identity.value = 'account';
  state.recoveryNeeded.value = true;
  state.canUseHistory.value = true;
  let refresh = async () => { state.historyError.value = new Error('offline'); };
  const checkBody = source.match(/async function checkHistory\(\) \{([\s\S]*?)\n\}/)[1];
  const resumeBody = source.match(/function resumeEditingUnsubmitted\(\) \{([\s\S]*?)\n\}/)[1];
  const actions = new Function(...names, 'refreshHistory', 'openSession',
    'return { check: async()=>{' + checkBody + '}, resume:()=>{' + resumeBody + '} };'
  )(...names.map(name => state[name]), () => refresh(), async () => {});

  state.historyChecked.value = true;
  await actions.check();
  assert.equal(state.historyChecked.value, false);
  actions.resume();
  assert.equal(state.recoveryNeeded.value, true);

  refresh = async () => { state.historyError.value = null; state.sessionId.value = 'loaded'; };
  await actions.check();
  assert.equal(state.historyChecked.value, false);
  state.sessionId.value = null;
  refresh = async () => { state.historyError.value = null; };
  await actions.check();
  assert.equal(state.historyChecked.value, true);
  state.locked.value = true;
  actions.resume();
  assert.equal(state.recoveryNeeded.value, true);
  state.locked.value = false;
  actions.resume();
  assert.equal(state.recoveryNeeded.value, false);
  assert.equal(state.historyChecked.value, false);
});

test('SSR: degraded failure notice appears in exactly one place with no duplicate bottom card', async () => {
  const ResponseDocument = responseDocumentModule.default;
  const html = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      degraded: true,
      provider_error_code: 'provider_invalid_output',
      regeneration_available: true,
    },
    canRegenerate: true,
    busy: false,
  }));

  // Degraded top notice is rendered
  assert.match(html, /class="[^"]*live-degraded[^"]*"/);
  // Count of live-degraded banner containers is exactly 1 (no bottom notice)
  const degradedBanners = html.match(/<div[^>]*class="[^"]*\blive-degraded(?:\s|")[^>]*>/g) || [];
  assert.equal(degradedBanners.length, 1, 'Must have only one degraded notice banner');
  // Bottom notice is completely absent
  assert.doesNotMatch(html, /live-degraded-bottom-notice/);
  assert.doesNotMatch(html, /live-degraded-bottom-text/);
});

test('SSR: technical code and reason are encapsulated in <details>, not in main plain text', async () => {
  const ResponseDocument = responseDocumentModule.default;
  const html = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      degraded: true,
      provider_error_code: 'provider_invalid_output',
      regeneration_available: true,
    },
    canRegenerate: true,
  }));

  // Details element and summary exist
  assert.match(html, /<details class="live-degraded-details"/);
  assert.match(html, /<summary[^>]*>查看错误详情<\/summary>/);

  // Technical code and Chinese technical reason appear inside <details>
  assert.match(html, /<p class="live-degraded-detail-text">模型服务返回内容未通过校验 · provider_invalid_output<\/p>/);

  // Plain explanation in .live-degraded-text contains human-friendly message and does NOT inline raw code
  assert.match(html, /<p class="live-degraded-text">AI返回内容未通过检查，本轮暂展示本地整理的参考内容。<\/p>/);
  const mainTextMatch = html.match(/<p class="live-degraded-text">([^<]*)<\/p>/);
  assert.ok(mainTextMatch);
  assert.doesNotMatch(mainTextMatch[1], /provider_invalid_output/);
  assert.doesNotMatch(mainTextMatch[1], /未通过校验/);

  // Safe whitelist code appears on data-provider-error-code
  assert.match(html, /data-provider-error-code="provider_invalid_output"/);
});

test('SSR: distinct human-friendly explanations for different provider error codes', async () => {
  const ResponseDocument = responseDocumentModule.default;

  // 1. invalid_output: explain check failed, shows local reference, no wrong demand for user format or claiming configuration error
  const htmlInvalid = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'provider_invalid_output' },
  }));
  assert.match(htmlInvalid, /AI返回内容未通过检查，本轮暂展示本地整理的参考内容。/);
  assert.doesNotMatch(htmlInvalid, /格式|配置错误/);

  // 2. timeout / busy / rate limit: guides to manual retry later
  const htmlTimeout = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'provider_timeout' },
  }));
  assert.match(htmlTimeout, /模型服务请求超时，请稍后手动重试。/);

  const htmlBusy = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'provider_busy' },
  }));
  assert.match(htmlBusy, /模型服务当前繁忙，请稍后手动重试。/);

  const htmlRateLimit = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'provider_rate_limited' },
  }));
  assert.match(htmlRateLimit, /模型服务触发请求限流，请稍后手动重试。/);

  // 3. rejected / configuration: guides to model settings to verify permissions/quota/configuration, does NOT assert key error
  const htmlRejected = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'provider_rejected' },
  }));
  assert.match(htmlRejected, /模型服务认证或访问被拒绝，请前往模型设置核对权限、额度或配置。/);
  assert.doesNotMatch(htmlRejected, /密钥错误/);

  const htmlConfig = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'provider_configuration' },
  }));
  assert.match(htmlConfig, /模型服务配置或端点不正确，请前往模型设置核对配置、权限或额度。/);
  assert.doesNotMatch(htmlConfig, /密钥错误/);

  // 4. Unknown code or missing code: does not assert cause, does not claim uncharged quota or never called model
  const htmlUnknown = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, provider_error_code: 'completely_unknown_code' },
  }));
  assert.match(htmlUnknown, /AI本轮未生成成功，本轮暂展示本地整理的参考内容。/);
  assert.doesNotMatch(htmlUnknown, /未扣额度|未调用模型/);
});

test('SSR: unknown error code is sanitized and never echoed in HTML or data attributes', async () => {
  const ResponseDocument = responseDocumentModule.default;
  const unknownCode = 'secret_internal_vendor_leak_stacktrace_code';
  const html = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      degraded: true,
      provider_error_code: unknownCode,
    },
  }));

  // Unknown raw code must NEVER appear anywhere in the rendered HTML
  assert.doesNotMatch(html, new RegExp(unknownCode));
  // data-provider-error-code must not expose the unknown code
  assert.doesNotMatch(html, /data-provider-error-code/);
  // Details contains safe fallback text
  assert.match(html, /服务返回未归类异常/);
});

test('SSR: retry button behavior with busy and regeneration_available gates', async () => {
  const ResponseDocument = responseDocumentModule.default;

  // Case 1: canRegenerate=true, regeneration_available=true, busy=false -> button is available and enabled
  const htmlAllowed = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, regeneration_available: true },
    canRegenerate: true,
    busy: false,
  }));
  assert.match(htmlAllowed, /<button[^>]*class="[^"]*live-degraded-btn[^"]*"[^>]*>/);
  assert.match(htmlAllowed, /重新生成本轮回复/);
  const buttonTagMatch = htmlAllowed.match(/<button[^>]*class="[^"]*live-degraded-btn[^"]*"[^>]*>/);
  assert.ok(buttonTagMatch);
  assert.doesNotMatch(buttonTagMatch[0], /\bdisabled\b/);

  // Case 2: busy=true -> retry button is disabled
  const htmlBusy = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, regeneration_available: true },
    canRegenerate: true,
    busy: true,
  }));
  const busyButtonMatch = htmlBusy.match(/<button[^>]*class="[^"]*live-degraded-btn[^"]*"[^>]*>/);
  assert.ok(busyButtonMatch);
  assert.match(busyButtonMatch[0], /\bdisabled\b/);

  // Case 3: regeneration_available=false -> retry button is NOT rendered, shows fallback guidance
  const htmlNoRegen = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, regeneration_available: false },
    canRegenerate: true,
    busy: false,
  }));
  assert.doesNotMatch(htmlNoRegen, /重新生成本轮回复/);
  assert.match(htmlNoRegen, /可以在下方补充问题继续咨询；当前内容仅供整理参考。/);

  // Case 4: canRegenerate=false -> retry button is NOT rendered, shows fallback guidance
  const htmlCannot = await renderToString(createSSRApp(ResponseDocument, {
    response: { ...fixture, degraded: true, regeneration_available: true },
    canRegenerate: false,
    busy: false,
  }));
  assert.doesNotMatch(htmlCannot, /重新生成本轮回复/);
  assert.match(htmlCannot, /可以在下方补充问题继续咨询；当前内容仅供整理参考。/);
});

test('SSR: normal non-degraded response displays no failure notice, details or retry', async () => {
  const ResponseDocument = responseDocumentModule.default;
  const html = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      ...fixture,
      degraded: false,
      provider_error_code: null,
    },
    canRegenerate: true,
    busy: false,
  }));

  assert.doesNotMatch(html, /live-degraded/);
  assert.doesNotMatch(html, /查看错误详情/);
  assert.doesNotMatch(html, /重新生成本轮回复/);
  assert.doesNotMatch(html, /可以在下方补充问题继续咨询；当前内容仅供整理参考。/);
});
