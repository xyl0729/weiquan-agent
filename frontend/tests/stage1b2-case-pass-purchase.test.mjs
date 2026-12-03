import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { effectScope, ref } from 'vue';

const sid = '11111111-1111-4111-8111-111111111111';
const orderId = '22222222-2222-4222-8222-222222222222';
const fingerprint = '0123456789abcdef';
const urls = {
  wechat: 'weixin://wxpay/bizpayurl?pr=3Bb8d6Z',
  alipay: 'https://qr.alipay.com/' + 'a3Z4bb'.repeat(28),
};
const entitlement = {
  enforcement_enabled: true, has_pro_pass: false, price_fen: 1990, currency: 'CNY',
  sku_code: 'case_pro_pass', enabled_payment_channels: ['wechat', 'alipay'],
  order: null, entitlement: null,
};
const order = {
  order_id: orderId, sku_code: 'case_pro_pass', status: 'pending', amount_fen: 1990, currency: 'CNY',
  created_at: '2026-12-03T00:00:00Z', updated_at: '2026-12-03T00:00:00Z', paid_at: null,
  refunded_at: null, channel: 'wechat',
};
const checkout = { ...order, code_url: urls.wechat, expires_in_seconds: 900 };
const paid = { ...order, status: 'paid', has_pro_pass: true };
const errorResponse = (status, code) => Response.json({ detail: { code } }, { status });
let server, api, qr, purchase;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
  api = await server.ssrLoadModule('/src/api/battle-pack.ts');
});
after(async () => { await server.close(); });

test('validates the complete entitlement and keeps the legacy flags', async (t) => {
  let body = { ...entitlement, enabled_payment_channels: ['wechat', 'alipay', 'wechat'] };
  t.mock.method(globalThis, 'fetch', async () => Response.json(body));
  assert.deepEqual(await api.fetchCaseEntitlement(sid), entitlement);
  for (const invalid of [
    { price_fen: 0 }, { price_fen: 19.9 }, { price_fen: undefined },
    { currency: ' ' }, { sku_code: '' }, { enabled_payment_channels: 'wechat' },
    { enabled_payment_channels: ['card'] }, { enabled_payment_channels: [1] },
    { enforcement_enabled: 1 }, { has_pro_pass: 'false' }, { order: [] }, { entitlement: undefined },
  ]) {
    body = { ...entitlement, ...invalid };
    await assert.rejects(api.fetchCaseEntitlement(sid), { code: 'invalid_response' });
  }
  body = { enforcement_enabled: false, has_pro_pass: false };
  assert.deepEqual(await api.fetchCaseEntitlement(sid), body);
  const flags = { enforcement_enabled: true, has_pro_pass: false };
  body = { ...flags, entitlement: null, order: null };
  assert.deepEqual(await api.fetchCaseEntitlement(sid), flags);
  for (const invalid of [{ entitlement: 123 }, { order: [] }]) {
    body = { ...flags, ...invalid };
    await assert.rejects(api.fetchCaseEntitlement(sid), { code: 'invalid_response' });
  }
  assert.equal(api.formatFenToYuan(1990), '19.90');
  assert.equal(api.formatFenToYuan(1), '0.01');
});

test('checkout sends only the scheduled fields and validates inputs, channel and payment URL', async (t) => {
  const options = { channel: 'wechat', idempotencyKey: 'one-attempt', materialSnapshotFingerprint: fingerprint };
  const requests = [];
  let body = checkout;
  t.mock.method(globalThis, 'fetch', async (path, init) => {
    requests.push(JSON.parse(init.body));
    assert.equal(path, `/api/sessions/${sid}/entitlement/orders`);
    assert.equal(init.method, 'POST');
    assert.equal(init.credentials, 'same-origin');
    assert.equal(init.headers.get('Idempotency-Key'), options.idempotencyKey);
    return Response.json(body);
  });
  assert.deepEqual(await api.createCasePassOrder(sid, { ...options, amount_fen: 1 }), checkout);
  await api.createCasePassOrder(sid, { ...options, materialSnapshotFingerprint: undefined });
  assert.deepEqual(requests, [
    { channel: 'wechat', material_snapshot_fingerprint: fingerprint }, { channel: 'wechat' },
  ]);
  for (const invalid of [
    { channel: 'card' }, { idempotencyKey: '' }, { idempotencyKey: 'with space' },
    { idempotencyKey: 'k'.repeat(129) }, { materialSnapshotFingerprint: 'invalid' },
  ]) await assert.rejects(api.createCasePassOrder(sid, { ...options, ...invalid }), { code: 'invalid_request' });
  await assert.rejects(api.createCasePassOrder('invalid', options), { code: 'invalid_request' });
  assert.equal(requests.length, 2);
  body = { ...checkout, channel: 'alipay', code_url: urls.alipay };
  await assert.rejects(api.createCasePassOrder(sid, options), { code: 'invalid_response' });
  assert.deepEqual(await api.createCasePassOrder(sid, { ...options, channel: 'alipay' }), body);
  for (const code_url of ['javascript:alert(1)', 'http://qr.alipay.com/', 'data:text/html,x', 'https://qr.alipay.com/\tx']) {
    body = { ...checkout, channel: 'alipay', code_url };
    await assert.rejects(api.createCasePassOrder(sid, { ...options, channel: 'alipay' }), { code: 'invalid_response' });
  }
  for (const value of ['weixin://other/a', 'weixin://wxpay/a b', 'weixin://wxpay/a\u0000', 'weixin://wxpay/' + 'a'.repeat(271)]) {
    assert.throws(() => api.validatePaymentCodeUrl('wechat', value), { code: 'invalid_response' });
  }
});

test('billing failures preserve status and code and expose safe Chinese text', async (t) => {
  let response;
  t.mock.method(globalThis, 'fetch', async () => response);
  for (const [status, code, message] of [
    [401, 'authentication_required', /登录/],
    [403, 'csrf_invalid', /安全校验/],
    [404, 'session_not_found', /案件/],
    [404, 'billing_order_not_found', /订单/],
    [409, 'case_entitlement_already_active', /已生效/],
    [409, 'billing_order_conflict', /冲突/],
    [422, 'request_validation', /参数/],
    [503, 'payment_channel_unavailable', /渠道/],
    [503, 'payment_gateway_unavailable', /网关/],
    [503, 'service_draining', /暂缓/],
  ]) {
    response = errorResponse(status, code);
    await assert.rejects(api.createCasePassOrder(sid, { channel: 'wechat', idempotencyKey: 'key' }),
      { status, code, userMessage: message });
  }
});

test('order status is bound to the requested order', async (t) => {
  let body;
  const { signal } = new AbortController();
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, `/api/sessions/${sid}/entitlement/orders/${orderId}`);
    assert.equal(init.signal, signal);
    return Response.json(body);
  });
  for (const status of ['paid', 'pending', 'closed']) {
    body = { ...order, status, has_pro_pass: status === 'paid' };
    assert.deepEqual(await api.fetchCasePassOrder(sid, orderId, { signal }), body);
  }
  body = { ...body, order_id: sid };
  await assert.rejects(api.fetchCasePassOrder(sid, orderId, { signal }), { code: 'invalid_response' });
  await assert.rejects(api.fetchCasePassOrder(sid, 'wrong', { signal }), { code: 'invalid_request' });
});

test('SVG path encodes three finder patterns, timing and a quiet zone', async () => {
  qr ??= await server.ssrLoadModule('/src/utils/qrSvg.ts');
  for (const url of ['A', ...Object.values(urls), 'https://qr.alipay.com/' + 'x'.repeat(249)]) {
    const result = qr.createQrSvg(url);
    const { size, quietZone, viewBox, path } = result;
    assert.deepEqual(qr.createQrSvg(url), result);
    assert.equal(quietZone, 4);
    assert.equal(viewBox, `0 0 ${size + 8} ${size + 8}`);
    assert.match(path, /^(M\d+,\d+h\d+v1h-\d+z)+$/);
    const modules = new Set();
    for (const [, x, y, width] of path.matchAll(/M(\d+),(\d+)h(\d+)v1h-\d+z/g)) {
      assert.ok(+x >= 4 && +x + +width <= size + 4 && +y >= 4 && +y < size + 4);
      for (let col = +x; col < +x + +width; col++) modules.add(`${col - 4},${+y - 4}`);
    }
    for (const [left, top] of [[0, 0], [size - 7, 0], [0, size - 7]]) {
      for (let dy = 0; dy < 7; dy++) for (let dx = 0; dx < 7; dx++) {
        assert.equal(modules.has(`${left + dx},${top + dy}`), Math.max(Math.abs(dx - 3), Math.abs(dy - 3)) !== 2);
      }
    }
    for (let i = 8; i < size - 8; i++) {
      assert.equal(modules.has(`${i},6`), i % 2 === 0);
      assert.equal(modules.has(`6,${i}`), i % 2 === 0);
    }
  }
  assert.equal(qr.createQrSvg('x'.repeat(271)).size, 57);
  assert.throws(() => qr.createQrSvg('x'.repeat(272)), RangeError);
  const modal = await readFile(new URL('../src/live/CasePassPurchaseModal.vue', import.meta.url), 'utf8');
  assert.doesNotMatch(modal, /(?:\s|^):?style\s*=|v-html/);
});

async function setupPurchase(t, handler) {
  purchase ??= await server.ssrLoadModule('/src/composables/useCasePassPurchase.ts');
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: 0 });
  const fetch = t.mock.method(globalThis, 'fetch', handler);
  const session = {
    sessionId: ref(sid), identity: ref('account'), account: ref({ user: { id: 'owner' } }),
  };
  const generation = ref(0);
  const scope = effectScope();
  t.after(() => scope.stop());
  const unlocked = t.mock.fn();
  const state = scope.run(() => purchase.useCasePassPurchase({
    session, generation: () => generation.value, offer: () => entitlement,
    fingerprint: () => fingerprint, onUnlocked: unlocked,
  }));
  state.open();
  return { state, session, generation, scope, fetch, unlocked };
}

async function drainPromises() {
  await new Promise(resolve => setImmediate(resolve));
}

test('paid stops polling and clears the checkout state before notifying the pane', async (t) => {
  const { state, fetch, unlocked } = await setupPurchase(t, async (_url, { method }) =>
    Response.json(method === 'POST' ? checkout : paid));
  await state.submit();
  assert.ok(state.order.value);
  t.mock.timers.tick(2999);
  assert.equal(fetch.mock.callCount(), 1);
  t.mock.timers.tick(1);
  await drainPromises();
  assert.equal(unlocked.mock.callCount(), 1);
  assert.equal(state.order.value, null);
  assert.equal(state.opened.value, false);
  t.mock.timers.tick(300000);
  assert.equal(fetch.mock.callCount(), 2);
});

test('expiry aborts a hung poll and the automatic polling limit leaves only manual refresh', async (t) => {
  let pendingSignal;
  let expires = 4;
  const { state, fetch } = await setupPurchase(t, async (_url, { method, signal }) => {
    if (method === 'POST') return Response.json({ ...checkout, expires_in_seconds: expires });
    if (expires === 4) {
      pendingSignal = signal;
      return new Promise(() => {});
    }
    return Response.json({ ...order, has_pro_pass: false });
  });
  await state.submit();
  t.mock.timers.tick(3000);
  assert.equal(pendingSignal.aborted, false);
  t.mock.timers.tick(1000);
  assert.equal(pendingSignal.aborted, true);
  assert.equal(state.canRegenerate.value, true);
  assert.equal(state.qr.value, null);
  expires = 900;
  await state.submit();
  assert.notEqual(fetch.mock.calls[0].arguments[1].headers.get('Idempotency-Key'),
    fetch.mock.calls[2].arguments[1].headers.get('Idempotency-Key'));
  const before = fetch.mock.callCount();
  for (let i = 0; i < 61; i++) {
    t.mock.timers.tick(3000);
    await drainPromises();
  }
  assert.equal(fetch.mock.callCount() - before, 60);
  assert.equal(state.canRegenerate.value, true);
  await state.refresh();
  t.mock.timers.tick(300000);
  assert.equal(fetch.mock.callCount() - before, 61);
});

test('a closed order clears its QR and stops polling', async (t) => {
  const { state, fetch, unlocked } = await setupPurchase(t, async (_url, { method }) =>
    Response.json(method === 'POST' ? checkout : { ...order, status: 'closed', has_pro_pass: false }));
  await state.submit();
  t.mock.timers.tick(3000);
  await drainPromises();
  assert.equal(state.qr.value, null);
  assert.equal(state.canRegenerate.value, true);
  assert.match(state.notice.value, /已失效/);
  t.mock.timers.tick(300000);
  assert.equal(fetch.mock.callCount(), 2);
  assert.equal(unlocked.mock.callCount(), 0);
});

test('already-active checkout unlocks immediately', async (t) => {
  const { state, unlocked, fetch } = await setupPurchase(t, async () =>
    errorResponse(409, 'case_entitlement_already_active'));
  await state.submit();
  t.mock.timers.tick(300000);
  assert.equal(unlocked.mock.callCount(), 1);
  assert.equal(fetch.mock.callCount(), 1);
});

test('a conflict on a reopened checkout allows regeneration with a new key', async (t) => {
  let reply = () => Response.json(checkout);
  const { state, fetch } = await setupPurchase(t, async () => reply());
  await state.submit();
  state.close();
  state.open();
  reply = () => errorResponse(409, 'billing_order_conflict');
  await state.submit();
  assert.equal(state.canRegenerate.value, true);
  assert.equal(state.canSubmit.value, true);
  assert.equal(state.qr.value, null);
  assert.match(state.notice.value, /原订单状态已变化/);
  reply = () => Response.json({ ...checkout, order_id: sid });
  await state.submit();
  assert.equal(state.order.value.order_id, sid);
  assert.ok(state.qr.value);
  const keys = fetch.mock.calls.map(({ arguments: [, init] }) => init.headers.get('Idempotency-Key'));
  assert.equal(keys[1], keys[0]);
  assert.notEqual(keys[2], keys[0]);
});

test('switching away from an active payment code warns against paying twice', async (t) => {
  const { state, fetch } = await setupPurchase(t, async () => Response.json(checkout));
  await state.submit();
  state.chooseChannel('alipay');
  assert.equal(state.channel.value, 'alipay');
  assert.equal(state.order.value, null);
  assert.equal(state.qr.value, null);
  assert.equal(state.canSubmit.value, true);
  assert.match(state.notice.value, /已切换支付渠道.*请勿重复支付/);
  t.mock.timers.tick(3000);
  assert.equal(fetch.mock.callCount(), 1);
});

test('same-attempt retries keep the key and snapshot, while switching channel rotates the key', async (t) => {
  const { state, fetch } = await setupPurchase(t, async () => errorResponse(503, 'payment_gateway_unavailable'));
  await state.submit();
  await state.submit();
  state.close();
  state.open();
  await state.submit();
  state.chooseChannel('alipay');
  await state.submit();
  const calls = fetch.mock.calls.map(({ arguments: [, init] }) => init);
  const keys = calls.map(init => init.headers.get('Idempotency-Key'));
  assert.equal(keys[0], keys[1]);
  assert.equal(keys[0], keys[2]);
  assert.notEqual(keys[0], keys[3]);
  assert.deepEqual(JSON.parse(calls[3].body), { channel: 'alipay', material_snapshot_fingerprint: fingerprint });
});

for (const action of ['case', 'identity', 'user', 'generation', 'close', 'unmount']) {
  for (const phase of ['checkout', 'poll']) {
    test(`${action} synchronously aborts ${phase} and clears the payment state`, async (t) => {
      let requestSignal, release;
      const { state, session, generation, scope, unlocked, fetch } = await setupPurchase(t,
        async (_url, { method, signal }) => {
          if (phase === 'poll' && method === 'POST') return Response.json(checkout);
          requestSignal = signal;
          return new Promise(resolve => { release = resolve; });
        });
      const submitted = state.submit();
      if (phase === 'poll') {
        await submitted;
        t.mock.timers.tick(3000);
      }
      assert.equal(requestSignal.aborted, false);
      const count = fetch.mock.callCount();
      if (action === 'case') session.sessionId.value = orderId;
      if (action === 'identity') session.identity.value = 'guest';
      if (action === 'user') session.account.value = { user: { id: 'new' } };
      if (action === 'generation') generation.value++;
      if (action === 'close') state.close();
      if (action === 'unmount') scope.stop();
      assert.equal(requestSignal.aborted, true);
      assert.equal(state.order.value, null);
      assert.equal(state.qr.value, null);
      assert.equal(state.opened.value, false);
      release(Response.json(phase === 'poll' ? paid : checkout));
      await submitted;
      await drainPromises();
      t.mock.timers.tick(300000);
      assert.equal(fetch.mock.callCount(), count);
      assert.equal(unlocked.mock.callCount(), 0);
    });
  }
}
