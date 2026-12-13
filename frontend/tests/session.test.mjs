import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
let server, createSession;
const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
function client(overrides = {}) { return {
  getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
  getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
  listSessions: async () => ({ sessions: [] }),
  consultStream: async () => fixture,
  clearCsrfToken: () => {},
  ...overrides,
}; }
before(async () => { server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' }); createSession = (await server.ssrLoadModule('/src/composables/useConsultation.ts')).createConsultation; });
after(async () => { await server?.close(); });
test('local mode initializes without probing accounts', async () => {
  const state = createSession(client({ getCurrentAccount: () => { throw Error('must not probe accounts'); } }));
  await state.initialize(); assert.equal(state.identity.value, 'local');
});
test('runtime failure never silently grants local privileges', async () => {
  const state = createSession(client({ getRuntimeConfig: async () => { throw Error('offline'); } }));
  await assert.rejects(state.initialize()); assert.equal(state.identity.value, 'guest');
});
test('send uses actual response and persists one turn without fixtures or repeated POSTs', async () => {
  let calls = 0;
  const state = createSession(client({ consultStream: async (body, options) => { calls++; assert.equal(body.message, '退押金'); options.onStage({ step: 'compose', index: 4, label: '生成答复' }); return fixture; } }));
  await state.initialize(); await state.send('退押金');
  assert.equal(calls, 1); assert.equal(state.turns.value.length, 1); assert.equal(state.sessionId.value, fixture.session_id); assert.equal(state.busy.value, false);
});
test('trial starts only after explicit acceptance and never accesses account history', async () => {
  let starts = 0, histories = 0;
  const state = createSession(client({ getRuntimeConfig: async () => ({ identity_mode: 'account' }), getCurrentAccount: async () => { throw { status: 401 }; }, listSessions: async () => { histories++; return { sessions: [] }; }, startTrial: async (input) => { assert.equal(input.privacyAccepted, true); starts++; return { identity_id: 'trial', quota: { remaining_total: 5 } }; } }));
  await state.initialize(); assert.equal(state.identity.value, 'guest'); assert.equal(starts, 0);
  await state.beginTrial(true); assert.equal(state.identity.value, 'trial'); assert.equal(starts, 1); assert.equal(histories, 0);
});
test('concurrent send is rejected and session switches cannot replace pending work', async () => {
  let release;
  const state = createSession(client({ consultStream: () => new Promise(resolve => { release = resolve; }) }));
  await state.initialize(); const first = state.send('退押金');
  await assert.rejects(state.send('另一条')); assert.throws(() => state.newCase());
  release(fixture); await first; assert.equal(state.turns.value.length, 1);
});
test('failed stream preserves draft and does not invent a successful turn', async () => {
  const state = createSession(client({ consultStream: async () => { throw Error('offline'); } }));
  await state.initialize(); await assert.rejects(state.send('需要帮助'));
  assert.equal(state.turns.value.length, 0); assert.equal(state.draft.value, '需要帮助'); assert.equal(state.busy.value, false);
});

test('failed account generation refreshes consumed token quota without retrying generation', async () => {
  let reads = 0, sends = 0;
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account' }),
    refreshCsrfToken: async () => {},
    getCurrentAccount: async () => ({ user: { id: 'user' }, quota: {
      daily_token_limit: 100000, used_tokens: reads++ ? 12000 : 0, reserved_tokens: 0,
      remaining_tokens: reads > 1 ? 88000 : 100000, day_resets_at: '2026-11-13T16:00:00Z',
    } }),
    consultStream: async () => { sends++; throw Error('review rejected'); },
  }));
  await state.initialize();
  await assert.rejects(state.send('请核对材料'));
  assert.equal(state.quota.value.used_tokens, 12000);
  assert.equal(sends, 1);
  assert.equal(state.turns.value.length, 0);
});
test('unconfirmed attachment is never sent to the model', async () => {
  let calls = 0; const state = createSession(client({ consultStream: async () => { calls++; return fixture; } }));
  await state.initialize(); state.attachments.value = [{ id: 'a', status: 'review_required' }];
  await assert.rejects(state.send('查看材料')); assert.equal(calls, 0);
});
test('history refresh failure does not turn a saved answer into a failed send', async () => {
  let calls = 0; const state = createSession(client({ listSessions: async () => { if (calls++) throw Error('offline'); return { sessions: [] }; } }));
  await state.initialize(); await state.send('退押金'); assert.equal(state.turns.value.length, 1);
});

test('pending upload blocks sending and identity changes until reviewed', async () => {
  let release; const state = createSession(client({ uploadAttachment: () => new Promise(resolve => { release = resolve; }) }));
  await state.initialize(); const upload = state.upload({ name: 'evidence.pdf' });
  await assert.rejects(state.send('查看材料')); assert.throws(() => state.newCase());
  release({ id: 'a', status: 'review_required' }); await upload;
  assert.equal(state.attachments.value.length, 1);
});
test('history loading cannot race a new message into the wrong session', async () => {
  let release; const state = createSession(client({ getSession: () => new Promise(resolve => { release = resolve; }) }));
  await state.initialize(); const loading = state.openSession('old');
  await assert.rejects(state.send('新咨询'));
  release({ session: { session_id: 'old' }, turns: [] }); await loading;
  assert.equal(state.sessionId.value, 'old');
});

test('regeneration replaces the existing turn without adding a user message', async () => {
  let requested;
  const state = createSession(client({ regenerateTurn: async (sid, tid) => { requested = [sid, tid]; return { ...fixture, degraded: false }; } }));
  await state.initialize(); state.sessionId.value = fixture.session_id;
  state.turns.value = [{ turn_id: fixture.turn_id, user_message: '保留原话', response: { ...fixture, degraded: true }, created_at: 'original-time' }];
  await state.regenerateLatest();
  assert.deepEqual(requested, [fixture.session_id, fixture.turn_id]);
  assert.equal(state.turns.value.length, 1); assert.equal(state.turns.value[0].user_message, '保留原话');
  assert.equal(state.turns.value[0].created_at, 'original-time'); assert.equal(state.turns.value[0].response.degraded, false);
});
test('trial cannot use account-only regeneration', async () => {
  const state = createSession(client()); state.identity.value = 'trial';
  await assert.rejects(state.regenerateLatest());
});
test('server limits drive local and trial sending without silent truncation', async () => {
 let sent = 0;
 const state = createSession(client({ getRuntimeConfig: async () => ({ identity_mode: 'local_full_test', max_message_length: 120, trial_max_message_length: 100 }), consultStream: async () => { sent++; return fixture; } }));
 await state.initialize(); assert.equal(state.maxMessageLength.value, 120);
 state.draft.value = 'x'.repeat(121); await assert.rejects(state.send()); assert.equal(sent, 0); assert.equal(state.draft.value.length, 121);
 state.identity.value = 'trial'; assert.equal(state.maxMessageLength.value, 100);
});

test('custom trial limit > 3000 allows sending without hardcoded 3000 cap', async () => {
  let sentMessage = '';
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account', trial_max_message_length: 3500 }),
    getCurrentAccount: async () => { throw { status: 401 }; },
    startTrial: async () => ({ identity_id: 'trial', quota: { remaining_total: 5 } }),
    consultStream: async (body) => { sentMessage = body.message; return fixture; },
  }));
  await state.initialize();
  await state.beginTrial(true);
  assert.equal(state.identity.value, 'trial');
  assert.equal(state.maxMessageLength.value, 3500);
  const text3200 = '字'.repeat(3200);
  await state.send(text3200);
  assert.equal(sentMessage.length, 3200);
});

test('custom trial limit < 3000 enforces lower limit and preserves draft', async () => {
  let calls = 0;
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account', trial_max_message_length: 1500 }),
    getCurrentAccount: async () => { throw { status: 401 }; },
    startTrial: async () => ({ identity_id: 'trial', quota: { remaining_total: 5 } }),
    consultStream: async () => { calls++; return fixture; },
  }));
  await state.initialize();
  await state.beginTrial(true);
  assert.equal(state.identity.value, 'trial');
  assert.equal(state.maxMessageLength.value, 1500);
  state.draft.value = '字'.repeat(1501);
  await assert.rejects(state.send(), /最多 1500 字/);
  assert.equal(calls, 0);
  assert.equal(state.draft.value.length, 1501);
  state.draft.value = '字'.repeat(1500);
  await state.send();
  assert.equal(calls, 1);
});

test('astral plane characters are counted by Unicode code points matching Python len', async () => {
  let sentMessage = '';
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test', max_message_length: 10 }),
    consultStream: async (body) => { sentMessage = body.message; return fixture; },
  }));
  await state.initialize();
  assert.equal(state.maxMessageLength.value, 10);
  // '\ud842\udfb7' is 2 UTF-16 code units, but 1 Unicode code point
  const astral10 = '\ud842\udfb7'.repeat(10);
  assert.equal(astral10.length, 20);
  assert.equal(Array.from(astral10).length, 10);
  await state.send(astral10);
  assert.equal(sentMessage, astral10);

  const astral11 = '\ud842\udfb7'.repeat(11);
  state.draft.value = astral11;
  await assert.rejects(state.send(), /最多 10 字/);
  assert.equal(state.draft.value, astral11);
});

test('guest or trial preserves draft when logging in, but logout clears draft, turns, attachments, and history', async () => {
  let loginCalled = false;
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account' }),
    getCurrentAccount: async () => { throw { status: 401 }; },
    startTrial: async () => ({ identity_id: 'trial', quota: { remaining_total: 5 } }),
    loginAccount: async () => { loginCalled = true; return { user: { id: 'u1', email: 'test@example.com', status: 'active' }, quota: { daily_token_limit: 100000, used_tokens: 0, reserved_tokens: 0, remaining_tokens: 100000, day_resets_at: '', } }; },
    logoutAccount: async () => {},
    listSessions: async () => ({ sessions: [{ session_id: 's-1', title: '会话' }] }),
  }));
  await state.initialize();
  assert.equal(state.identity.value, 'guest');
  state.draft.value = '用户已输入的咨询草稿';

  // Guest -> Trial retains draft
  await state.beginTrial(true);
  assert.equal(state.identity.value, 'trial');
  assert.equal(state.draft.value, '用户已输入的咨询草稿');

  // Trial / Guest -> Login retains draft
  await state.login('test@example.com', 'password');
  assert.equal(loginCalled, true);
  assert.equal(state.identity.value, 'account');
  assert.equal(state.draft.value, '用户已输入的咨询草稿');
  assert.equal(state.sessions.value.length, 1);

  // Set turns and attachments under account
  state.turns.value = [{ turn_id: 't-1', user_message: '咨询', response: fixture, created_at: '' }];
  state.attachments.value = [{ id: 'att-1', name: 'f.pdf', status: 'confirmed' }];

  // Logout clears draft, history, attachments, turns
  await state.logout();
  assert.equal(state.identity.value, 'guest');
  assert.equal(state.draft.value, '');
  assert.equal(state.turns.value.length, 0);
  assert.equal(state.attachments.value.length, 0);
  assert.equal(state.sessions.value.length, 0);
});

test('account logout clears draft, history, attachments, turns even when logout API rejects', async () => {
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account' }),
    getCurrentAccount: async () => { throw { status: 401 }; },
    loginAccount: async () => ({ user: { id: 'u1', email: 'test@example.com', status: 'active' }, quota: { daily_token_limit: 100000, used_tokens: 0, reserved_tokens: 0, remaining_tokens: 100000, } }),
    logoutAccount: async () => { throw new Error('network disconnect'); },
    listSessions: async () => ({ sessions: [{ session_id: 's-1', title: '旧案' }] }),
  }));
  await state.initialize();
  await state.login('test@example.com', 'password');
  assert.equal(state.identity.value, 'account');
  assert.equal(state.sessions.value.length, 1);

  state.draft.value = '未发送的敏感案情';
  state.turns.value = [{ turn_id: 't-1', user_message: '问题', response: fixture, created_at: '' }];
  state.attachments.value = [{ id: 'att-1', name: 'contract.pdf', status: 'confirmed' }];

  await assert.rejects(state.logout(), /network disconnect/);
  assert.equal(state.identity.value, 'guest');
  assert.equal(state.draft.value, '');
  assert.equal(state.turns.value.length, 0);
  assert.equal(state.attachments.value.length, 0);
  assert.equal(state.sessions.value.length, 0);
});

test('direct login from accountA to accountB clears unsent draft and isolation data', async () => {
  let currentUser = 'user-a@example.com';
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account' }),
    getCurrentAccount: async () => { throw { status: 401 }; },
    loginAccount: async ({ email }) => ({ user: { id: email, email, status: 'active' }, quota: { daily_token_limit: 100000, used_tokens: 0, reserved_tokens: 0, remaining_tokens: 100000, } }),
    listSessions: async () => ({ sessions: [{ session_id: `session-of-${currentUser}`, title: currentUser }] }),
  }));
  await state.initialize();
  await state.login('user-a@example.com', 'password');
  assert.equal(state.identity.value, 'account');
  assert.equal(state.account.value.user.email, 'user-a@example.com');

  state.draft.value = 'User A secret unsent draft';
  state.turns.value = [{ turn_id: 't-1', user_message: 'User A turn', response: fixture, created_at: '' }];
  state.attachments.value = [{ id: 'att-a', name: 'a.pdf', status: 'confirmed' }];

  currentUser = 'user-b@example.com';
  await state.login('user-b@example.com', 'password');
  assert.equal(state.identity.value, 'account');
  assert.equal(state.account.value.user.email, 'user-b@example.com');
  assert.equal(state.draft.value, '', 'Account A unsent draft must be cleared on account B login');
  assert.equal(state.turns.value.length, 0);
  assert.equal(state.attachments.value.length, 0);
  assert.equal(state.sessions.value[0]?.session_id, 'session-of-user-b@example.com');
});

test('inputLimits change never silently truncates unsent draft of current identity', async () => {
  const longDraft = '这是一段非常长的草稿'.repeat(20);
  const state = createSession(client({
    getRuntimeConfig: async () => ({ identity_mode: 'account', max_message_length: 50, trial_max_message_length: 30 }),
    getCurrentAccount: async () => { throw { status: 401 }; },
    startTrial: async () => ({ identity_id: 'trial', quota: { remaining_total: 5 } }),
  }));
  await state.initialize();
  state.draft.value = longDraft;

  // Begin trial switches maxMessageLength to 30, but draft must NOT be truncated
  await state.beginTrial(true);
  assert.equal(state.draft.value, longDraft);
  assert.equal(state.maxMessageLength.value, 30);

  // Attempting to send rejects due to limit, but draft remains intact
  await assert.rejects(state.send(), /最多 30 字/);
  assert.equal(state.draft.value, longDraft);
});
