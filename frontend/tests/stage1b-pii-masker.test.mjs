import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp, effectScope, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

const sid = 'd467e43c-4c63-4d20-9428-a274f963aeb3';
let server;
let masker, masking, toolCase, battlePack, tools, battlePackState;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom' });
  [masker, masking, toolCase, battlePack, tools, battlePackState] = await Promise.all([
    'utils/piiMasker', 'composables/usePiiMasking', 'api/tool-case', 'api/battle-pack', 'api/tools',
    'composables/useCaseBattlePack',
  ].map(path => server.ssrLoadModule(`/src/${path}.ts`)));
});
after(async () => { await server?.close(); });

test('validates and masks whole credentials, preserving full-width text once masked', () => {
  const original = '身份证１１０１０５１９４９１２３１００２Ｘ号码，银行卡４１１１－１１１１ １１１１ １１１１号码，电话＋８６ １３８-００１３-８０００，邮箱 test.user+one@example.cn。';
  const maskedText = '身份证[已打码身份证号]号码，银行卡[已打码银行卡号]号码，电话[已打码手机号]，邮箱 [已打码邮箱]。';
  const counts = { idCard: 1, bankCard: 1, phone: 1, email: 1, total: 4 };
  assert.deepEqual(masker.maskPii(original), { maskedText, changed: true, counts });
  assert.equal(masker.formatPiiMaskSummary(counts), '已本地打码：手机号 1、身份证 1、银行卡 1、邮箱 1');
  assert.deepEqual(masker.maskPii(maskedText), {
    maskedText, changed: false, counts: { idCard: 0, bankCard: 0, phone: 0, email: 0, total: 0 },
  });
});

test('preserves labelled business values, dates, decimals, ratios and invalid credentials', () => {
  const original = [
    '订单编号如下：4111111111111111', '【订单号】4111111111111111', '运单号是 13800138000',
    '「快递单号」：11010519491231002X',
    '金额：4111111111111111.00元', '399.00元；30%；2025-04-03 12:00；2025/04/03',
    '赔偿 4111111111111111 元，比例 ４１１１１１１１１１１１１１１１％',
    '身份证号：110105194912310021、110105194902310026、110105190002290025',
    '银行卡：4111111111111112、0000000000000000、91111111111111111111',
    '长数字 991380013800099、13800138000-123456789',
  ].join('\n');
  assert.equal(masker.maskPii(original).maskedText, original);
  for (const [value, replacement] of [
    ['3782822463100052', '[已打码银行卡号]'],
    ['6222021234567890128', '[已打码银行卡号]'],
    ['110105200002290021', '[已打码身份证号]'],
    ['138 0013 8000', '[已打码手机号]'],
    ['+8613800138000', '[已打码手机号]'],
  ]) assert.equal(masker.maskPii(value).maskedText, replacement, value);
  assert.equal(
    masker.maskPii('订单结束，信用卡号码如下：4111111111111111元').maskedText,
    '订单结束，信用卡号码如下：[已打码银行卡号]元',
  );
});

test('masks every complete phone number in space and punctuation lists in one pass', () => {
  for (const separator of [' ', ', ', '，', '、']) {
    const original = `电话：13800138000${separator}13900139000`;
    const maskedText = `电话：[已打码手机号]${separator}[已打码手机号]`;
    const result = masker.maskPii(original);
    assert.equal(result.maskedText, maskedText, original);
    assert.equal(result.counts.phone, 2);
    assert.equal(masker.maskPii(maskedText).changed, false);
  }
  const grouped = masker.maskPii('电话：＋８６ １３８-００１３-８０００ 139 0013 9000');
  assert.equal(grouped.maskedText, '电话：[已打码手机号] [已打码手机号]');
  assert.equal(masker.maskPii(grouped.maskedText).changed, false);
});

test('masks separate bank cards and standard groups without carving credentials out of long numbers', () => {
  for (const [input, expected] of [
    ['银行卡：4111111111111111 4012888888881881', '银行卡：[已打码银行卡号] [已打码银行卡号]'],
    ['银行卡：4111 1111 1111 1111 6222-0212-3456-7890-128', '银行卡：[已打码银行卡号] [已打码银行卡号]'],
    ['银行卡：4111 1111 1111 1111 138 0013 8000', '银行卡：[已打码银行卡号] [已打码手机号]'],
  ]) {
    const result = masker.maskPii(input);
    assert.equal(result.maskedText, expected, input);
    assert.equal(result.counts.total, 2);
    assert.equal(masker.maskPii(expected).changed, false);
  }
  for (const input of [
    '1380013800013900139000', '41111111111111114012888888881881',
    '13800138000-123456789', '4111  1111  1111  1111', '4111--1111--1111--1111',
  ]) assert.equal(masker.maskPii(input).changed, false, input);
});

test('preserves every business list item and stops at an explicit sensitive label', () => {
  for (const separator of ['、', '，', ',', '/', ' ', '和', '及', ' 与 ']) {
    const original = ['快递单号：4111111111111111', '4012888888881881', '13800138000', '4111111111111111'].join(separator);
    assert.equal(masker.maskPii(original).maskedText, original);
  }
  for (const [input, expected] of [
    ['订单号：4111111111111111，4012888888881881', '订单号：4111111111111111，4012888888881881'],
    ['订单号：4111111111111111，银行卡号：4012888888881881', '订单号：4111111111111111，银行卡号：[已打码银行卡号]'],
    ['订单号：4111111111111111，电话：13800138000', '订单号：4111111111111111，电话：[已打码手机号]'],
    ['运单号：4111-1111-1111-1111 / 4012 8888 8888 1881', '运单号：4111-1111-1111-1111 / 4012 8888 8888 1881'],
    ['快递单号：SF123456789、4012888888881881', '快递单号：SF123456789、4012888888881881'],
  ]) {
    assert.equal(masker.maskPii(input).maskedText, expected);
    assert.equal(masker.maskPii(expected).changed, false);
  }
});

test('retains decimal protection and never reads a placeholder as another sensitive label', () => {
  for (const input of ['金额：10.13800138000', '金额：10．13800138000', '[已打码银行卡号]13800138000']) {
    const expected = input.startsWith('金额') ? input : '[已打码银行卡号][已打码手机号]';
    assert.equal(masker.maskPii(input).maskedText, expected);
    assert.equal(masker.maskPii(expected).changed, false);
  }
  const decimal = '银行卡：4111111111111111.13800138000';
  const masked = '银行卡：[已打码银行卡号].13800138000';
  assert.equal(masker.maskPii(decimal).maskedText, masked);
  assert.equal(masker.maskPii(masked).changed, false);
  for (const [input, expected] of [
    ['13800138000+8613900139000', '[已打码手机号][已打码手机号]'],
    ['11010519491231002X.13800138000', '11010519491231002X.[已打码手机号]'],
    ['one@example.com.13800138000', '[已打码邮箱].[已打码手机号]'],
  ]) {
    assert.equal(masker.maskPii(input).maskedText, expected);
    assert.equal(masker.maskPii(expected).changed, false);
  }
});

test('undo is local, survives repeat clicks, and is cleared by edit, submit, case and disposal', () => {
  const scope = effectScope();
  const text = ref('电话13800138000');
  const current = ref('case-a');
  const { mask, undo, canUndo, notice } = scope.run(() => masking.usePiiMasking(text, () => current.value));
  mask();
  mask();
  assert.equal(text.value, '电话[已打码手机号]');
  assert.equal(canUndo.value, true);
  undo();
  assert.equal(text.value, '电话13800138000');
  for (const invalidate of [
    () => { text.value += '手工编辑'; },
    () => { text.value = ''; },
    () => { current.value = 'case-b'; },
    () => scope.stop(),
  ]) {
    text.value = '电话13800138000';
    mask();
    invalidate();
    const afterEdit = text.value;
    assert.equal(canUndo.value, false);
    assert.equal(notice.value, '');
    undo();
    assert.equal(text.value, afterEdit);
  }
});

test('five AI tools send the active case through their API clients and show both error messages', async (t) => {
  for (const identity of ['account', 'local', 'guest', 'trial']) {
    assert.equal(toolCase.activeToolSessionId(identity, sid), ['account', 'local'].includes(identity) ? sid : undefined);
  }
  for (const invalid of [null, '', 'trial', '00000000-0000-0000-0000-000000000000']) {
    assert.equal(toolCase.activeToolSessionId('account', invalid), undefined);
  }
  const failures = [
    [402, 'case_entitlement_required', '请先选择案件并开通本案单案专业通行证后再使用此 AI 工具。'],
    [422, 'cross_case_attachment_forbidden', '所选材料已绑定到其他案件，请改选本案材料或改用粘贴文字。'],
  ];
  let request, failure;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') request = [url, JSON.parse(options.body)];
    return Response.json({ detail: { code: failure[1], message: '内部错误细节' } }, { status: failure[0] });
  });

  async function createTool(name, sessionId) {
    const { default: component } = await server.ssrLoadModule(`/src/components/tools/${name}.vue`);
    let tool;
    await renderToString(createSSRApp({
      setup() {
        tool = component.setup({ generation: 1, identity: 'account', userId: 'user', sessionId,
          selectedProviderId: 'qwen', skillId: 'timeline' }, { emit: () => {}, expose: () => {} });
        return () => null;
      },
    }));
    return tool;
  }

  for (const sessionId of [sid, undefined]) {
    const review = await createTool('MaterialReviewTool', sessionId);
    review.pastedText.value = '租赁合同和原始票据';
    const cross = await createTool('MaterialCrosscheckTool', sessionId);
    cross.cards.value[0].text = '票据原文';
    cross.cards.value[1].text = '聊天记录';
    const draft = await createTool('DocumentDraftTool', sessionId);
    draft.selectUse('negotiation');
    draft.form.facts = '我向商家付款后一直未收到货，希望退回货款。';
    const skill = await createTool('PracticalSkillTool', sessionId);
    skill.cards.value[0].text = '合同已到期，押金尚未退还。';
    for (const [path, run, error] of [
      ['/api/tools/materials/analyze', review.startReview, review.error],
      ['/api/tools/contracts/analyze', review.startContractReview, review.error],
      ['/api/tools/materials/crosscheck', cross.startCrosscheck, cross.error],
      ['/api/tools/documents/generate', draft.generateAiDraft, draft.error],
      ['/api/skills/analyze', skill.startAnalysis, skill.error],
    ]) {
      for (failure of failures) {
        request = undefined;
        await run();
        assert.equal(request?.[0], path);
        assert.equal(request[1].session_id, sessionId);
        assert.equal(Object.hasOwn(request[1], 'session_id'), Boolean(sessionId));
        assert.equal(error.value, failure[2]);
      }
    }
  }
});

test('entitlement uses the case GET endpoint, validates its public flags and honors abort', async (t) => {
  const controller = new AbortController();
  let calls = 0;
  let payload = { enforcement_enabled: true, has_pro_pass: false, order: null, entitlement: null };
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls++;
    assert.equal(url, `/api/sessions/${sid}/entitlement`);
    assert.equal(options.method, 'GET');
    assert.equal(options.signal, controller.signal);
    return Response.json(payload);
  });
  const options = { signal: controller.signal };
  assert.deepEqual(await battlePack.fetchCaseEntitlement(sid, options), {
    enforcement_enabled: true, has_pro_pass: false,
  });
  for (payload of [{ enforcement_enabled: true, has_pro_pass: 'true' }, { has_pro_pass: false }, [], null]) {
    await assert.rejects(battlePack.fetchCaseEntitlement(sid, options), { code: 'invalid_response' });
  }
  await assert.rejects(battlePack.fetchCaseEntitlement('invalid', options), { code: 'invalid_request' });
  controller.abort();
  await assert.rejects(battlePack.fetchCaseEntitlement(sid, options), { name: 'AbortError' });
  assert.equal(calls, 5);
});

test('tool response metadata remains optional, nullable, and typed', () => {
  assert.deepEqual(toolCase.readAiToolCaseSnapshot({}), {});
  assert.deepEqual(toolCase.readAiToolCaseSnapshot({ session_id: null, material_snapshot_fingerprint: null }), {
    session_id: null, material_snapshot_fingerprint: null,
  });
  const metadata = { session_id: sid, material_snapshot_fingerprint: '0123456789abcdef' };
  const input = {
    kind: 'factual_statement', title: '说明', body: '经过', missing_fields: [], notice: '',
    generation_mode: 'ai', provider_id: 'deepseek', model: 'test',
    usage: { input_tokens: 1, output_tokens: 1, total_tokens: 2 }, ...metadata,
  };
  const result = tools.validateDocumentGenerateResponse(input);
  assert.equal(result.session_id, metadata.session_id);
  assert.equal(result.material_snapshot_fingerprint, metadata.material_snapshot_fingerprint);
  assert.throws(() => tools.validateDocumentGenerateResponse({ ...input, session_id: 123 }), {
    code: 'invalid_response',
  });
});

test('switching cases aborts entitlement and ignores a late response', async (t) => {
  const requests = [];
  t.mock.method(globalThis, 'fetch', (_url, { signal }) => new Promise(resolve => {
    requests.push({ signal, resolve });
  }));
  const sessionId = ref(sid);
  const scope = effectScope();
  try {
    const state = scope.run(() => battlePackState.createCaseBattlePack({
      sessionId, identity: ref('account'), account: ref({ user: { id: 'user' } }),
    }));
    const old = state.loadEntitlement();
    sessionId.value = '1a70526b-1ab0-4ab9-baf8-e9b56f35b523';
    assert.equal(requests[0].signal.aborted, true);
    assert.equal(state.entitlement.value, null);
    const current = state.loadEntitlement();
    requests[1].resolve(Response.json({ enforcement_enabled: true, has_pro_pass: false }));
    await current;
    requests[0].resolve(Response.json({ enforcement_enabled: true, has_pro_pass: true }));
    await old;
    assert.equal(state.entitlement.value?.has_pro_pass, false);
  } finally {
    scope.stop();
  }
});
