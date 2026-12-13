import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { readFile, readdir } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
let server;
before(async () => { server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom' }); });
after(async () => { await server?.close(); });
const load = name => server.ssrLoadModule(`/src/live/${name}`);
const render = async (name, props) => renderToString(createSSRApp((await load(name)).default, props));

test('production entry lazy-loads preview only behind explicit preview=1', async () => {
  const entry = await readFile(new URL('../src/main.ts', import.meta.url), 'utf8');
  assert.match(entry, /get\(['"]preview['"]\)\s*===\s*['"]1['"]/);
  assert.match(entry, /import\(['"]\.\/preview\/PreviewApp.vue['"]\)/);
  assert.doesNotMatch(entry, /import PreviewApp from/);
  assert.match(entry, /live\/App.vue/);
});
test('live graph has no fixtures, persistent storage or unsafe HTML rendering', async () => {
  const root = new URL('../src/live/', import.meta.url);
  for (const file of await readdir(root)) {
    const text = await readFile(new URL(file, root), 'utf8');
    assert.doesNotMatch(text, /preview\/fixtures|localStorage|sessionStorage|v-html|innerHTML|\beval\(|:style=| style=/, file);
  }
});
test('quota and send gates use actual state and unconfirmed attachments block sends', async () => {
  const { quotaLabel, sendBlockReason } = await load('presentation.ts');
  assert.equal(quotaLabel('local', { remaining_total: 3 }), '本地完整测试');
  assert.match(quotaLabel('trial', { remaining_total: 7 }), /7/);
  const state = { initialized: true, identity: 'local', locked: false, draft: '咨询', attachments: [], quota: null, privacyRequired: false };
  assert.equal(sendBlockReason(state), '');
  assert.match(sendBlockReason({ ...state, attachments: [{ status: 'review_required' }] }), /核对/);
  assert.match(sendBlockReason({ ...state, identity: 'guest' }), /登录|试用/);
  assert.match(sendBlockReason({ ...state, identity: 'trial', quota: { remaining_total: 0 } }), /额度/);
  assert.match(sendBlockReason({ ...state, privacyRequired: true }), /隐私/);
});
test('unknown server failures never expose raw message; trusted API uses userMessage', async () => {
  const { safeMessage } = await load('presentation.ts');
  const { ApiError } = await server.ssrLoadModule('/src/api/client.ts');
  assert.equal(safeMessage(Error('secret backend body')), '操作未完成，请稍后重试。');
  assert.equal(safeMessage({ userMessage: 'untrusted body' }), '操作未完成，请稍后重试。');
  assert.equal(safeMessage(new ApiError({ code: 'test', message: 'private', userMessage: '安全提示' })), '安全提示');
});
test('privacy is full escaped text, versioned and never prechecked', async () => {
  const html = await render('PrivacyDialog.vue', { policy: { version: 'v-live', text: '<script>private</script>\n完整政策' }, mode: 'trial' });
  assert.match(html, /v-live/); assert.match(html, /完整政策/); assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /checked|<script>private/);
});
test('attachment review includes page text, warnings and editable confirmation, bound files read-only', async () => {
  const attachment = { id: 'a', status: 'review_required', original_name: '材料.pdf', blocks: [{ page_number: 2, block_index: 0, text: '<b>原文</b>', confidence: null }], warnings: ['请核实日期'], confirmed_text: null };
  const html = await render('AttachmentReview.vue', { attachment });
  assert.match(html, /第 2 页/); assert.match(html, /&lt;b&gt;原文/); assert.match(html, /textarea/); assert.match(html, /请核实日期/);
  const bound = await render('AttachmentReview.vue', { attachment: { ...attachment, status: 'bound', confirmed_text: '已确认内容' } });
  assert.match(bound, /已确认内容/); assert.doesNotMatch(bound, /textarea|确认并使用|移除材料/);
});
test('answered questions are neutral, response and law text escaped, no internal usage is rendered', async () => {
  const response = { turn_id: 't', status: 'need_more_facts', turn_kind: 'fact_collection', questions: ['何时发生？'], limitations: [], citations: [{ ref: 'law.1', law_name: '测试法律', article_no: '第一条', content: '<script>法条原文</script>', source_url: 'javascript:alert(1)', effective_date: '2026-01-01' }], attachments: [], usage: { model: 'DO_NOT_SHOW_MODEL', total_tokens: 999 }, degraded: false };
  const html = await render('ResponseDocument.vue', { response, answered: true });
  assert.match(html, /is-answered/); assert.match(html, /已补充/); assert.match(html, /&lt;script&gt;法条原文/);
  assert.doesNotMatch(html, /DO_NOT_SHOW_MODEL|javascript:|<script>/);
});
test('auth register refuses implicit policy and verification retains email, refreshes actual identity', async () => {
  const { createAuthFlow } = await load('auth.ts');
  const calls = []; const state = { login: async (...args) => calls.push(['login', ...args]), initialize: async () => calls.push(['initialize']) };
  const api = { registerAccount: async input => calls.push(['register', input]), verifyEmail: async input => calls.push(['verify', input]) };
  const auth = createAuthFlow(state, api);
  auth.mode.value = 'register'; auth.email.value = 'person@example.test'; auth.password.value = 'password12';
  await auth.submit({ policy: { version: 'v2', text: 'policy' }, accepted: false, captchaToken: null });
  assert.equal(calls.length, 0); assert.match(auth.error.value, /同意/);
  await auth.submit({ policy: { version: 'v2', text: 'policy' }, accepted: true, captchaToken: null });
  assert.equal(auth.mode.value, 'verify'); assert.equal(calls[0][1].privacyVersion, 'v2'); assert.equal(auth.password.value, '');
  auth.code.value = '123'; await auth.submit({}); assert.equal(calls.length, 1);
  auth.code.value = '123456'; await auth.submit({}); assert.deepEqual(calls.at(-1), ['initialize']); assert.equal(auth.code.value, '');
});
test('auth reset secret consumed from fragment and removed from URL without rendering', async () => {
  const { consumeResetFragment } = await load('auth.ts'); let url;
  const token = consumeResetFragment({ hash: '#action=reset-password&token=abcdefghijklmnop', pathname: '/', search: '?x=1' }, { replaceState: (...args) => { url = args[2]; } });
  assert.equal(token, 'abcdefghijklmnop'); assert.equal(url, '/?x=1');
  assert.equal(consumeResetFragment({ hash: '#unrelated', pathname: '/', search: '' }, { replaceState() {} }), '');
});
test('CAPTCHA disabled never invokes loader; enabled requires genuine one-use SDK success', async () => {
  const { createCaptchaGate } = await load('captcha.ts'); let loads = 0; let options;
  const loadSdk = async () => { loads++; return value => { options = value; value.getInstance({ reset() {}, destroy() {} }); }; };
  const gate = createCaptchaGate(loadSdk);
  await gate.configure({ enabled: false, scene_id: '', prefix: '', region: 'cn' }, 'slot', 'button');
  assert.equal(loads, 0); assert.equal(gate.consume(), null);
  await gate.configure({ enabled: true, scene_id: 'scene', prefix: 'prefix', region: 'cn' }, 'slot', 'button');
  assert.throws(() => gate.consume(), /验证/);
  options.success('actual-sdk-response'); assert.equal(gate.consume(), 'actual-sdk-response'); assert.throws(() => gate.consume());
  gate.dispose(); options.success('stale-response'); assert.throws(() => gate.consume());
});
test('attachment polling is bounded, does not overlap work, and stops on disposal', async () => {
  const { createAttachmentPoller } = await load('attachments.ts'); let refreshes = 0; let callback; let canceled = 0;
  const state = { attachments: { value: [{ id: 'a', status: 'processing' }] }, busy: { value: false }, working: { value: false }, refreshAttachment: async () => { refreshes++; } };
  const poll = createAttachmentPoller(state, { maxAttempts: 2, schedule: fn => { callback = fn; return 1; }, cancel: () => canceled++ });
  poll.start(); state.working.value = true; await callback(); assert.equal(refreshes, 0);
  state.working.value = false; await callback(); await callback(); assert.equal(refreshes, 2);
  await callback(); assert.equal(refreshes, 2); assert.match(poll.notice.value, /核对|刷新/);
  poll.stop(); assert.ok(canceled > 0);
});
test('regeneration targets same turn once, never consults or appends a user turn', async () => {
  const { regenerateLatest } = await load('regeneration.ts');
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts'); let calls = 0;
  const response = { session_id: 's', turn_id: 't', degraded: true, turn_kind: 'initial_plan', quota: null };
  const state = createConsultation({ regenerateTurn: async (session, turn) => { calls++; assert.equal(session, 's'); assert.equal(turn, 't'); return { ...response, degraded: false }; }, listSessions: async () => ({ sessions: [] }) });
  state.identity.value = 'local'; state.sessionId.value = 's'; state.turns.value = [{ turn_id: 't', user_message: '原问题', response }];
  await regenerateLatest(state);
  assert.equal(calls, 1); assert.equal(state.turns.value.length, 1); assert.equal(state.turns.value[0].user_message, '原问题'); assert.equal(state.turns.value[0].response.degraded, false);
});
test('live App renders a guarded runtime loading state without any preview data', async () => {
  const html = await render('App.vue');
  assert.match(html, /确认服务/); assert.doesNotMatch(html, /2000元|8600元|已离职|设计稿预览/);
});
test('auth forgot/reset sends only explicit requests and never discloses reset secret', async () => {
  const { createAuthFlow } = await load('auth.ts'); const calls = [];
  const auth = createAuthFlow({}, { requestPasswordReset: async value => calls.push(['forgot', value]), resetPassword: async value => calls.push(['reset', value]) });
  auth.mode.value = 'forgot'; auth.email.value = 'a@example.test'; await auth.submit();
  assert.deepEqual(calls[0], ['forgot', 'a@example.test']);
  auth.setResetSecret('secret-for-test-only'); auth.password.value = 'new-password'; await auth.submit();
  assert.deepEqual(calls[1], ['reset', { token: 'secret-for-test-only', newPassword: 'new-password' }]);
  assert.equal(auth.mode.value, 'login'); assert.doesNotMatch(auth.notice.value, /secret/); assert.equal(auth.password.value, '');
});
test('CAPTCHA enabled SDK failure blocks action instead of falling back to disabled', async () => {
  const { createCaptchaGate } = await load('captcha.ts');
  const gate = createCaptchaGate(async () => { throw new Error('private SDK body'); });
  await gate.configure({ enabled: true, scene_id: 'scene', prefix: 'prefix', region: 'cn' }, 'slot', 'button');
  assert.equal(gate.canSubmit.value, false); assert.equal(gate.status.value, 'error'); assert.throws(() => gate.consume());
  assert.doesNotMatch(gate.message.value, /private SDK body/);
});
test('regeneration delegates to the shared session operation, not a duplicate HTTP adapter', async () => {
  const { regenerateLatest } = await load('regeneration.ts'); let calls = 0;
  const expected = { turn_id: 'same-turn' };
  const state = { busy: { value: false }, working: { value: false }, identity: { value: 'local' }, account: { value: null }, regenerateLatest: async () => { calls++; return expected; } };
  assert.equal(await regenerateLatest(state), expected); assert.equal(calls, 1);
});

test('modal stack restores inert state and background lock even when dialogs close out of order', async () => {
  const { createModalStack } = await load('modalStack.ts'); let locks = 0; let unlocks = 0;
  const stack = createModalStack(() => locks++, () => unlocks++);
  const first = { inert: false }; const second = { inert: false };
  const removeFirst = stack.add(first); const removeSecond = stack.add(second);
  assert.equal(first.inert, true); assert.equal(second.inert, false); assert.equal(locks, 1);
  removeFirst(); assert.equal(unlocks, 0); assert.equal(second.inert, false);
  removeSecond(); assert.equal(unlocks, 1); assert.equal(first.inert, false);
});
test('recovery history viewing preserves draft and never resends consultation', async () => {
  const { openRecoveredSession } = await load('history.ts'); let opens = 0;
  const state = { draft: { value: '未收到回复的草稿' }, openSession: async id => { assert.equal(id, 'saved'); opens++; state.draft.value = ''; } };
  await openRecoveredSession(state, 'saved'); assert.equal(opens, 1); assert.equal(state.draft.value, '未收到回复的草稿');
});


/**
 * Browser acceptance entry points for the main-session harness.
 * They take an existing Playwright-compatible page; no dependency, browser, server,
 * network interception, fixtures or account secrets are created by node --test.
 * These functions are NOT counted as executed browser tests by this test file.
 */
export async function runLocalLiveBrowserFlow(page, baseUrl) {
  const paths = [];
  const requestListener = request => { paths.push({ path: new URL(request.url()).pathname, method: request.method() }); };
  page.on('request', requestListener);
  try {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(baseUrl);
    await page.getByText('本地完整测试', { exact: true }).first().waitFor();
    assert.equal(paths.some(item => item.path.includes('AliyunCaptcha.js')), false);
    assert.equal(paths.some(item => item.path.includes('PreviewApp')), false);
    await page.getByRole('button', { name: '押金被扣不退', exact: true }).click();
    assert.equal(paths.filter(item => item.path.endsWith('/consult/stream')).length, 0, 'choosing a scenario must only fill draft');
    const marker = `界面验收${Date.now()}`;
    await page.locator('#live-message').fill(`${marker}。这是本地测试材料：租约已到期，房屋已交还，房东未说明理由拒绝退押金；我想了解应先整理什么证据。`);
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await page.locator('.live-turn').first().waitFor({ timeout: 90000 });
    await page.getByRole('button', { name: '发送', exact: true }).waitFor();
    assert.equal(await page.locator('.live-turn').count(), 1);
    assert.equal(paths.filter(item => item.path.endsWith('/consult/stream') && item.method === 'POST').length, 1);
    await page.getByRole('button', { name: '新建咨询', exact: true }).click();
    assert.equal(await page.locator('.live-turn').count(), 0);
    const historyRow = page.locator('.live-sidebar .live-history-list li').filter({ hasText: marker });
    assert.equal(await historyRow.count(), 1, 'new consultation keeps saved history');
    await historyRow.locator('.live-history-open').click();
    await page.locator('.live-turn').first().waitFor();
    assert.equal(await page.locator('.live-turn').count(), 1);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('button', { name: '记录', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '咨询记录', exact: true });
    await dialog.waitFor();
    assert.equal(await page.locator('#root').evaluate(element => element.inert), true);
    await dialog.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await page.locator('#root').evaluate(element => element.inert), false);
    assert.equal(await page.getByRole('button', { name: '记录', exact: true }).evaluate(element => element === document.activeElement), true);
    assert.equal(await page.locator('body').evaluate(element => element.scrollWidth <= window.innerWidth), true);
    await page.getByRole('button', { name: '记录', exact: true }).click();
    const mobileRow = page.getByRole('dialog').locator('.live-history-list li').filter({ hasText: marker });
    await mobileRow.locator('.live-history-delete').click();
    await page.getByRole('button', { name: '取消', exact: true }).click();
    assert.equal(paths.filter(item => item.method === 'DELETE').length, 0, 'cancel must not delete');
    await mobileRow.locator('.live-history-delete').click();
    await page.getByRole('button', { name: '确认删除', exact: true }).click();
    await page.getByRole('dialog', { name: '删除这条咨询？', exact: true }).waitFor({ state: 'hidden' });
    await page.getByRole('dialog', { name: '咨询记录', exact: true }).waitFor({ state: 'hidden' });
    assert.equal(paths.filter(item => item.method === 'DELETE' && item.path.includes('/sessions/')).length, 1);
    return { consultationPosts: 1, deletedOwnTestSession: true, viewports: ['1440x900', '390x844'] };
  } finally { page.off('request', requestListener); }
}

export async function runLiveAttachmentBrowserFlow(page, baseUrl, materialPath) {
  await page.goto(baseUrl);
  await page.getByText('本地完整测试', { exact: true }).first().waitFor();
  await page.locator('#live-file-input').setInputFiles(materialPath);
  const review = page.locator('.live-materials .live-attachment').first();
  await review.getByLabel('核对并编辑全文').waitFor({ timeout: 90000 });
  await page.locator('#live-message').fill('这是测试材料，请根据我确认的文字梳理证据。');
  assert.equal(await page.getByRole('button', { name: '发送', exact: true }).isDisabled(), true);
  await review.getByLabel('核对并编辑全文').fill('本地人工核对测试文字：双方约定在房屋交还后核算应退押金。');
  await review.getByRole('button', { name: '确认并使用这些文字', exact: true }).click();
  await review.getByText('已确认，可发送', { exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: '发送', exact: true }).isDisabled(), false);
  await review.getByRole('button', { name: '移除材料', exact: true }).click();
  await review.waitFor({ state: 'hidden' });
  return { upload: true, unconfirmedSendBlocked: true, editConfirm: true, delete: true };
}

test('CAPTCHA missing SDK readiness callback times out closed instead of hanging forever', async () => {
  const { createCaptchaGate } = await load('captcha.ts');
  const gate = createCaptchaGate(async () => () => {}, 5);
  await gate.configure({ enabled: true, scene_id: 'scene', prefix: 'prefix', region: 'cn' }, 'slot', 'button');
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(gate.status.value, 'error'); assert.equal(gate.canSubmit.value, false); assert.throws(() => gate.consume()); gate.dispose();
});


test('a response without a turn kind is labelled as a reply, not an invented plan', async () => {
  const html = await render('ResponseDocument.vue', { response: { turn_id: 't', turn_kind: null, questions: [], limitations: [], citations: [], attachments: [], degraded: false } });
  assert.match(html, />答复</); assert.doesNotMatch(html, />初步方案</);
});

test('email verification clears previous-account history even if identity reload fails', async () => {
  const { createAuthFlow } = await load('auth.ts');
  const state = { sessions: { value: [{ session_id: 'old-account' }] }, newCase() {}, initialize: async () => { throw Error('private backend data'); } };
  const auth = createAuthFlow(state, { verifyEmail: async () => ({}) });
  auth.mode.value = 'verify'; auth.email.value = 'new@example.test'; auth.code.value = '123456';
  await auth.submit(); assert.deepEqual(state.sessions.value, []); assert.equal(auth.authenticated.value, false); assert.doesNotMatch(auth.error.value, /private/);
});
