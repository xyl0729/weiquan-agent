import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp, markRaw, reactive, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
});
after(async () => { await server?.close(); });

async function setupComponent(path, props, events = []) {
  const component = (await server.ssrLoadModule(path)).default;
  let state;
  const app = createSSRApp({ setup: () => null });
  app.provide(Symbol.for('v-scx'), { modules: new Set() });
  const warn = console.warn;
  console.warn = (...args) => {
    if (typeof args[0] === 'string' && /onBeforeUnmount|onMounted/.test(args[0])) return;
    warn(...args);
  };
  try {
    app.runWithContext(() => {
      state = component.setup(reactive(props), { emit: (name, ...args) => events.push([name, ...args]), expose: () => {} });
    });
  } finally { console.warn = warn; }
  return state;
}

async function setupTool() {
  const state = await setupComponent('/src/components/tools/DocumentDraftTool.vue', {
    generation: 1, identity: 'account', userId: 'review-user', sessionId: null,
  });
  state.previewResult.value = { kind: 'refund_request', title: '申请', body: '请退还3200元。', missing_fields: ['落款日期'], notice: '草稿' };
  state.editedTitle.value = '申请';
  state.editedBody.value = '请退还3200元。';
  state.form.facts = '已支付3200元，但商家未发货。';
  return state;
}

test('message delivery copies only the current message and keeps usage conditions in the view and export', async () => {
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const copied = [];
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async text => copied.push(text) } } });
  try {
    const tools = await server.ssrLoadModule('/src/api/tools.ts');
    const response = tools.validateDocumentGenerateResponse({ kind: 'factual_statement', title: '沟通消息',
      body: '本月房租2800元已付，请问师傅何时上门？请提供维修联系人。', output_format: 'communication',
      missing_fields: [], notice: '未经过法律专业人员复核', generation_mode: 'ai', provider_id: 'qwen', model: 'fixture',
      usage: { input_tokens: 1, output_tokens: 1, total_tokens: 2 } });
    assert.equal(response.output_format, 'communication');
    assert.throws(() => tools.validateDocumentGenerateResponse({ ...response, output_format: 'approved' }));
    const state = await setupTool();
    state.previewResult.value = response;
    state.editedTitle.value = response.title;
    state.editedBody.value = response.body;
    await state.onCopy();
    assert.deepEqual(copied, []);
    state.exportReview.setCheck('amounts', true);
    await state.onCopy();
    assert.deepEqual(copied, [response.body]);
    state.editedBody.value = '请告知上门时间。请提供维修联系人。';
    await state.onCopy();
    assert.equal(copied.at(-1), state.editedBody.value);
    assert.equal(state.error.value, '');
    assert.equal(state.exportReview.confirmed.value, true);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('saved communication keeps message and usage conditions through workbench copy, recovery and exports', async () => {
  const originalFetch = globalThis.fetch;
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const originalDocument = globalThis.document;
  const originalWindow = globalThis.window;
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  const sid = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
  const turnId = '33333333-3333-4333-8333-333333333333';
  const versions = [], copied = [], blobs = [];
  const body = '请发完整报告。请告知发送时间。';
  const notice = '报告来源尚待核实，发送时间未定。';
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async text => copied.push(text) } } });
  globalThis.fetch = async (url, options) => {
    if (options?.method === 'POST') {
      const payload = JSON.parse(options.body);
      const version = { id: `55555555-5555-4555-8555-${String(versions.length + 1).padStart(12, '0')}`,
        title: payload.title, body: payload.body, metadata: payload.metadata,
        source_turn_id: turnId, created_at: '2026-11-15T00:00:00Z' };
      versions.push(version);
      return Response.json(version);
    }
    return Response.json({ session_id: sid, latest_turn_id: turnId, revision: versions.length,
      evidence: [], reminders: [], versions, timeline: [], claims: [], updated_at: null });
  };
  try {
    const state = await setupComponent('/src/components/tools/DocumentDraftTool.vue', {
      generation: 1, identity: 'account', userId: 'review-user', sessionId: sid,
    });
    state.previewResult.value = { kind: 'factual_statement', title: '沟通消息', body,
      output_format: 'communication', missing_fields: ['报告发送时间'], notice };
    state.editedTitle.value = '沟通消息';
    state.editedBody.value = body;
    state.generationMode.value = 'ai';
    await state.onSaveVersionToCase();
    assert.equal(versions[0].body, body, 'saved message must not acquire document provenance in its body');
    assert.equal(versions[0].metadata.output_format, 'communication');
    assert.deepEqual(versions[0].metadata.missing_fields, ['报告发送时间']);
    assert.ok(versions[0].metadata.notice.includes(notice));

    const api = await server.ssrLoadModule('/src/api/workbench.ts');
    const restored = await api.getWorkbench(sid);
    state.applyRecover(restored.versions[0]);
    assert.equal(state.editedBody.value, body);
    assert.deepEqual(state.previewResult.value.missing_fields, ['报告发送时间']);
    await state.onCopy();
    assert.equal(copied.length, 0, 'communication with missing_fields must require confirmation before copy');
    state.exportReview.setCheck('missing', true);
    await state.onCopy();
    assert.match(copied.at(-1), /^请发完整报告。请告知发送时间。\n\n本内容由 AI 辅助生成[^\n]+\n\n内容标识 ID：AIGC-[a-f0-9]{16}$/);
    state.editedBody.value = '请发完整报告。请提供发送日期。';
    await state.onSaveVersionToCase();
    assert.equal(versions[1].body, '请发完整报告。请提供发送日期。');
    assert.equal(versions[1].metadata.notice, versions[0].metadata.notice, 'history provenance must not accumulate on editing');

    const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
    const session = markRaw(createConsultation({}));
    session.identity.value = 'account';
    session.sessionId.value = sid;
    const workbench = await setupComponent('/src/live/CaseWorkbenchModal.vue', {
      session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false,
    });
    workbench.workbenchData.value = { ...restored, versions: [versions[1]] };
    const beforeWorkbenchCopyCount = copied.length;
    await workbench.copyVersionText(versions[1]);
    assert.equal(copied.length, beforeWorkbenchCopyCount, 'workbench communication with missing_fields must require confirmation before copy');
    workbench.savedMessageReview.setCheck('missing', true);
    await workbench.copyVersionText(versions[1]);
    assert.match(copied.at(-1), /^请发完整报告。请提供发送日期。\n\n本内容由 AI 辅助生成[^\n]+\n\n内容标识 ID：AIGC-[a-f0-9]{16}$/);
    const component = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
    const html = await renderToString(createSSRApp({ ...component, setup: () => workbench }, {
      session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false,
    }));
    assert.ok(html.includes(notice));
    assert.ok(html.includes('报告发送时间'));

    URL.createObjectURL = value => { blobs.push(value); return 'blob:message'; };
    URL.revokeObjectURL = () => {};
    globalThis.document = { createElement: () => ({ click() {} }), body: { appendChild() {}, removeChild() {} } };
    state.exportReview.setCheck('missing', true);
    state.onDownload();
    const text = await blobs[0].text();
    assert.ok(text.includes('请发完整报告。请提供发送日期。'));
    assert.ok(text.includes(notice));
    assert.ok(text.includes('报告发送时间'));
    assert.match(text, /使用前核对提示/);
    globalThis.window = {};
    await state.onDownloadDocx();
    const docx = Buffer.from(await blobs[1].arrayBuffer()).toString('utf8');
    assert.ok(docx.includes('请发完整报告。请提供发送日期。'));
    assert.ok(docx.includes(notice));
    assert.ok(docx.includes('报告发送时间'));
    assert.match(docx, /使用前核对提示/);
    globalThis.window = { URL: { createObjectURL: value => { blobs.push(value); return 'blob:workbench'; }, revokeObjectURL() {} }, document: globalThis.document };
    workbench.downloadVersionText(versions[1]);
    const savedText = await blobs[2].text();
    assert.ok(savedText.startsWith('请发完整报告。请提供发送日期。'));
    assert.ok(savedText.includes(notice));
    assert.ok(savedText.includes('报告发送时间'));
    assert.equal(versions[1].body, '请发完整报告。请提供发送日期。');
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
    globalThis.window = originalWindow;
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('formal draft exports and history retain specific missing conditions outside the editable body', async () => {
  const state = await setupTool();
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  let blob;
  try {
    URL.createObjectURL = value => { blob = value; return 'blob:formal'; };
    URL.revokeObjectURL = () => {};
    globalThis.document = { createElement: () => ({ click() {} }), body: { appendChild() {}, removeChild() {} } };
    for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
    state.onDownload();
    assert.ok((await blob.text()).includes('落款日期'));
    assert.equal(state.editedBody.value, '请退还3200元。');
    const sid = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
    const turnId = '33333333-3333-4333-8333-333333333333';
    const saving = await setupComponent('/src/components/tools/DocumentDraftTool.vue', {
      generation: 1, identity: 'account', userId: 'review-user', sessionId: sid,
    });
    saving.previewResult.value = state.previewResult.value;
    saving.editedTitle.value = state.editedTitle.value;
    saving.editedBody.value = state.editedBody.value;
    let saved;
    globalThis.fetch = async (_url, options) => {
      if (options?.method === 'POST') {
        saved = { ...JSON.parse(options.body), id: '55555555-5555-4555-8555-000000000001',
          source_turn_id: turnId, created_at: '2026-11-15T00:00:00Z' };
        return Response.json(saved);
      }
      return Response.json({ session_id: sid, latest_turn_id: turnId, revision: 0,
        evidence: [], reminders: [], versions: [], timeline: [], claims: [], updated_at: null });
    };
    await saving.onSaveVersionToCase();
    assert.ok(saved.body.startsWith('【起草方式】免费固定模板起草'));
    assert.ok(saved.body.endsWith('请退还3200元。'));
    assert.deepEqual(saved.metadata.missing_fields, ['落款日期']);
    saving.applyRecover(saved);
    assert.deepEqual(saving.previewResult.value.missing_fields, ['落款日期']);
    assert.equal(saving.exportReview.confirmed.value, false);
    for (const key of ['missing', 'facts', 'amounts', 'commitments']) saving.exportReview.checks[key] = true;
    saving.onDownload();
    assert.ok((await blob.text()).includes('落款日期'));
    assert.equal(saving.editedBody.value, saved.body);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.document = originalDocument;
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
  }
});

test('formal export opens review and only requires checks relevant to the current document', async () => {
  const state = await setupTool();
  assert.ok(state.exportReview, 'export review must be available to the actual document handlers');
  assert.equal(state.exportReview.confirmed.value, false);
  await state.onCopy();
  state.onDownload();
  await state.onDownloadDocx();
  assert.match(state.error.value, /核对/);
  assert.equal(state.exportReview.requested.value, 3, 'each blocked export must reopen the review even if it was manually collapsed');
  for (const key of ['missing', 'facts', 'amounts']) state.exportReview.checks[key] = true;
  assert.equal(state.exportReview.confirmed.value, true);
  state.editedBody.value += '\n我愿意协商。';
  assert.equal(state.exportReview.confirmed.value, false, 'editing must synchronously invalidate confirmation');
  state.editedBody.value = '请退还3200元。';
  assert.equal(state.exportReview.confirmed.value, false, 'undoing an edit must not resurrect confirmation');
});

test('export review lists pending verification from actual draft wording', async () => {
  const { documentReviewItems } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
  const items = documentReviewItems({ title: '退款协商函', body:
    '合同、付款记录和聊天记录尚待核对。\n材料真实性未核实。\n请退还1800元。\n我不同意放弃其余权利。' });
  assert.deepEqual(items.facts, ['合同、付款记录和聊天记录尚待核对。', '材料真实性未核实。']);
  assert.deepEqual(items.amounts, ['请退还1800元。']);
  assert.deepEqual(items.commitments, ['我不同意放弃其余权利。']);
});

test('export facts include an undetermined time even when also listed under amounts', async () => {
  const { documentReviewItems } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
  const text = '商家报价85元，尚未付款。取伞时间目前尚未确定。';
  const items = documentReviewItems({ title: '事项核对函', body: text });
  assert.deepEqual(items.facts, [text]);
  assert.deepEqual(items.amounts, [text]);
});

test('export facts preserve colloquial unconfirmed actions and missing agreements', async () => {
  const { documentReviewItems } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
  const lines = ['我只让他们先出排版图，还没确认雕刻，也没付款，交件日期没有约定。',
    '对方说样式还未确认，我认为已确认；双方说法有待核对。', '尺寸未定，颜色没定。', '已经确认并已付款。'];
  const items = documentReviewItems({ title: '事项核对函', body: lines.join('\n') });
  assert.deepEqual(items.facts, lines.slice(0, 3));
});

test('whole document and saved version copies retain body and usage notice exactly once', async () => {
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const copied = [];
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async text => copied.push(text) } } });
  try {
    const { DOCUMENT_EXPORT_REVIEW_NOTICE: notice } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
    const state = await setupTool();
    for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
    const body = state.editedBody.value;
    await state.onCopy();
    assert.ok(copied[0].includes(body));
    assert.ok(copied[0].endsWith(notice));
    assert.equal(state.editedBody.value, body);

    const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
    const session = markRaw(createConsultation({}));
    const workbench = await setupComponent('/src/live/CaseWorkbenchModal.vue', { session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false });
    const version = { id: 'version-a', title: '申请', body, source_turn_id: null, created_at: '2026-11-15' };
    await workbench.copyVersionText(version);
    await workbench.copyVersionText({ ...version, body: `${body}\n\n${notice}` });
    assert.deepEqual(copied.slice(1), [`${body}\n\n${notice}`, `${body}\n\n${notice}`]);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('AI copies retain review notices and receive labels while deterministic comparisons stay unchanged', async () => {
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const copied = [];
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async text => copied.push(text) } } });
  try {
    const { DOCUMENT_EXPORT_REVIEW_NOTICE: notice } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
    const skill = await setupComponent('/src/components/tools/PracticalSkillResults.vue', { skillId: 'timeline', result: {
      skill_id: 'timeline', source_count: 2, model: 'fixture', provider_id: 'fixture', summary: '交接时间待核实。',
      items: [], next_steps: [], usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 }, notice: '原始声明',
    }});
    await skill.onCopyReport();
    assert.ok(copied.at(-1).includes('交接时间待核实。'));
    assert.ok(copied.at(-1).includes(notice));
    assert.match(copied.at(-1), /内容标识 ID：AIGC-[a-f0-9]{16}$/);
    await skill.onCopyItemText('请告知交接时间。', 'fixture');
    assert.match(copied.at(-1), /^请告知交接时间。\n\n本内容由 AI 辅助生成[^\n]+\n\n内容标识 ID：AIGC-[a-f0-9]{16}$/);

    const crosscheck = await setupComponent('/src/components/tools/MaterialCrosscheckTool.vue', { generation: 1, identity: 'account', sessionId: null });
    crosscheck.result.value = { source_count: 2, summary: '不同交接环节可能并存。', issues: [], next_steps: [] };
    await crosscheck.onCopyReport();
    assert.ok(copied.at(-1).includes('不同交接环节可能并存。'));
    assert.ok(copied.at(-1).includes(notice));
    assert.match(copied.at(-1), /内容标识 ID：AIGC-[a-f0-9]{16}$/);

    const comparison = await setupComponent('/src/components/tools/DocumentComparisonResults.vue', { result: {
      before: { name: '原稿', origin: 'pasted_text', line_count: 1, char_count: 2 },
      after: { name: '改稿', origin: 'pasted_text', line_count: 1, char_count: 2 },
      identical: true, summary: { unchanged_lines: 1 }, hunks: [],
    }, beforeName: '原稿', afterName: '改稿' });
    await comparison.onCopyReport();
    assert.ok(copied.at(-1).includes('两个版本的文字一致'));
    assert.ok(copied.at(-1).endsWith(notice));
    assert.doesNotMatch(copied.at(-1), /内容标识 ID/);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('title and input changes invalidate confirmation and cannot clear review by saving', async () => {
  const state = await setupTool();
  assert.ok(state.exportReview);
  for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
  state.editedTitle.value = '修改标题';
  assert.equal(state.exportReview.confirmed.value, false);
  for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
  state.form.facts += '新增事实';
  assert.equal(state.exportReview.confirmed.value, false);
});

test('actual TXT download retains current body and separately includes user review notice', async () => {
  const state = await setupTool();
  assert.ok(state.exportReview);
  for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
  const originalDocument = globalThis.document;
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  let blob;
  try {
    URL.createObjectURL = (value) => { blob = value; return 'blob:local-test'; };
    URL.revokeObjectURL = () => {};
    globalThis.document = { createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {}, removeChild() {} } };
    state.onDownload();
    const text = await blob.text();
    assert.ok(text.includes(state.editedBody.value));
    assert.match(text, /使用前核对提示/);
    assert.match(text, /12348/);
    assert.doesNotMatch(text, /审核通过|专业审查通过|内容保证正确/);
  } finally {
    globalThis.document = originalDocument;
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
  }
});

test('tool TXT downloads retain the report and include the usage notice once', async () => {
  const tools = await server.ssrLoadModule('/src/api/tools.ts');
  const review = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
  const originalDocument = globalThis.document;
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  const blobs = [];
  try {
    URL.createObjectURL = value => { blobs.push(value); return 'blob:tool-report'; };
    URL.revokeObjectURL = () => {};
    globalThis.document = { createElement: () => ({ click() {} }), body: { appendChild() {}, removeChild() {} } };
    tools.downloadTextFile('report.txt', '请退还3200元。\n对方陈述仍待核实。');
    const text = await blobs[0].text();
    assert.ok(text.startsWith('请退还3200元。\n对方陈述仍待核实。\n\n'));
    assert.match(text, /使用前核对提示/);
    assert.match(text, /不代表事实已核实或律师审查通过/);
    assert.match(text, /12348/);
    tools.downloadTextFile('draft.txt', `申请正文\n\n${review.DOCUMENT_EXPORT_REVIEW_NOTICE}`);
    assert.equal((await blobs[1].text()).split('使用前核对提示').length - 1, 1);
  } finally {
    globalThis.document = originalDocument;
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
  }
});

test('workbench version download and view include usage limits while body remains unchanged', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const session = markRaw(createConsultation({}));
  session.identity.value = 'account';
  session.sessionId.value = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
  const state = await setupComponent('/src/live/CaseWorkbenchModal.vue', {
    session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false,
  });
  const version = { id: 'version-a', title: '退款申请', body: '请退还3200元。\n【待填日期】', source_turn_id: null, created_at: '2026-11-05' };
  state.workbenchData.value = {
    session_id: session.sessionId.value, latest_turn_id: 'turn-a', revision: 1,
    evidence: [], reminders: [], timeline: [], claims: [], versions: [version], updated_at: null,
  };
  const originalWindow = globalThis.window;
  let blob;
  try {
    globalThis.window = {
      URL: { createObjectURL(value) { blob = value; return 'blob:version'; }, revokeObjectURL() {} },
      document: { createElement: () => ({ click() {} }), body: { appendChild() {}, removeChild() {} } },
    };
    state.downloadVersionText(version);
    const text = await blob.text();
    assert.ok(text.startsWith('请退还3200元。\n【待填日期】\n\n'));
    assert.match(text, /使用前核对提示/);
    assert.match(text, /不代表事实已核实或律师审查通过/);
    assert.match(text, /12348/);
    assert.equal(version.body, '请退还3200元。\n【待填日期】');
  } finally { globalThis.window = originalWindow; }
  const component = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
  const html = await renderToString(createSSRApp({ ...component, setup: () => state }, {
    session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false,
  }));
  assert.match(html, /使用前核对提示/);
  assert.match(html, /12348/);
});

test('actual Word download retains body and includes review notice in the DOCX payload', async () => {
  const state = await setupTool();
  for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
  const originalDocument = globalThis.document;
  const originalWindow = globalThis.window;
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  let blob;
  try {
    URL.createObjectURL = value => { blob = value; return 'blob:docx-test'; };
    URL.revokeObjectURL = () => {};
    globalThis.window = {};
    globalThis.document = { createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {}, removeChild() {} } };
    await state.onDownloadDocx();
    assert.ok(blob, 'real Word export must download a blob after confirmation');
    const bytes = Buffer.from(await blob.arrayBuffer());
    assert.equal(bytes.readUInt32LE(0), 0x04034b50);
    const payload = bytes.toString('utf8');
    assert.ok(payload.includes(state.editedBody.value));
    assert.match(payload, /使用前核对提示/);
    assert.match(payload, /12348/);
  } finally {
    globalThis.document = originalDocument;
    globalThis.window = originalWindow;
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
  }
});

test('editing while Word module is loading cancels the previously confirmed export', async () => {
  const state = await setupTool();
  for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
  const exporting = state.onDownloadDocx();
  state.editedBody.value = '加载期间修改的正文';
  await exporting;
  assert.equal(state.exportReview.confirmed.value, false);
  assert.doesNotMatch(state.notice.value, /成功下载/);
});

test('communication copy works without checkbox ceremony and copies current text after edits', async () => {
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const copied = [];
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async value => copied.push(value) } } });
  try {
    const guide = reactive({ message: '请问我的体检报告什么时候能发来？请告知具体时间，谢谢。', recipient: '对方', channels: [], required_before_send: [] });
    const card = await setupComponent('/src/components/business/LetterCard.vue', { guide, sourceText: '对方要求认责，本人拒绝。' });
    await card.handleCopy();
    assert.deepEqual(copied, [guide.message]);
    guide.message = '修改后的沟通文字';
    await card.handleCopy();
    assert.deepEqual(copied, ['请问我的体检报告什么时候能发来？请告知具体时间，谢谢。', '修改后的沟通文字']);

    const response = reactive({ turn_id: 'turn-a', guidance: { communication_guide: guide }, case_facts: [{ label: '陈述', value: '尚有争议' }] });
    const result = await setupComponent('/src/live/ResponseDocument.vue', { response });
    await result.copyLetter();
    assert.equal(copied[2], guide.message);
    response.case_facts[0].value = '更新事实';
    await result.copyLetter();
    assert.equal(copied.length, 4);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('specific issues and lawyer entry retain original denial without asserting legal risk', async () => {
  const panel = (await server.ssrLoadModule('/src/components/common/DocumentExportReview.vue')).default;
  const html = await renderToString(createSSRApp(panel, {
    title: '关于和解的咨询', body: '我不认可对方要求我放弃权利。金额为三千二百元。',
    sourceText: '对方让我承诺退款，我没有同意。', missingFields: ['发送日期'], requiredBeforeSend: ['核对付款凭证'],
    mode: 'communication', checks: { missing: false, facts: false, amounts: false, commitments: false },
  }));
  assert.match(html, /发送日期/);
  assert.match(html, /核对付款凭证/);
  assert.match(html, /我不认可对方要求我放弃权利/);
  assert.match(html, /对方让我承诺退款，我没有同意/);
  assert.match(html, /金额/);
  assert.match(html, /权利或承诺/);
  assert.match(html, /tel:12348/);
  assert.match(html, /type="checkbox"/);
  assert.doesNotMatch(html, /已认责|已放弃权利|律师已审查|风险已确认/);
});

test('ordinary timing request has no empty checklist, duplicated body or prominent lawyer block', async () => {
  const panel = (await server.ssrLoadModule('/src/components/common/DocumentExportReview.vue')).default;
  const html = await renderToString(createSSRApp(panel, {
    mode: 'communication', title: '沟通文字', body: '请问报告什么时候发来？',
    checks: { missing: false, facts: false, amounts: false, commitments: false },
  }));
  assert.doesNotMatch(html, /type="checkbox"|待填信息|未核实事实|金额|重要承诺|tel:12348|请问报告什么时候发来/);
  assert.match(html, /未经过法律专业人员复核/);
});

test('changing a formal document to include a commitment requires checking the new excerpt', async () => {
  const state = await setupTool();
  for (const key of ['missing', 'facts', 'amounts']) state.exportReview.checks[key] = true;
  assert.equal(state.exportReview.confirmed.value, true);
  state.editedBody.value = '我同意和解，并放弃后续索赔。';
  for (const key of ['missing', 'facts']) state.exportReview.checks[key] = true;
  assert.equal(state.exportReview.confirmed.value, false);
  state.exportReview.checks.commitments = true;
  assert.equal(state.exportReview.confirmed.value, true);
});

test('export review lists fee percentages and discounts alongside monetary amounts', async () => {
  const state = await setupComponent('/src/components/common/DocumentExportReview.vue', {
    title: '费用异议', body: '不接受扣70%违约金。\n对方建议扣百分之三十。\n对方称按七折结算。\n请先提供明细。',
    checks: { missing: false, facts: false, amounts: false, commitments: false },
  });
  assert.deepEqual(state.amountExcerpts.value, ['不接受扣70%违约金。', '对方建议扣百分之三十。', '对方称按七折结算。']);
});

test('letter modal blocks copy/download events but still permits saving a draft', async () => {
  const events = [];
  const state = await setupComponent('/src/live/LetterDraftModal.vue', {
    letterData: { draft: { title: '协商函', body: '请协商退款', revision: 0 }, required_before_send: ['核对账目'], saved_drafts: [] },
    localTitle: '协商函', localBody: '请协商退款', isHistorical: false, isDirty: true,
    loading: false, busy: false, saving: false, selectedPlanTurnId: null,
  }, events);
  assert.ok(state.exportReview);
  state.requestExport('copyBody');
  state.requestExport('downloadTxt');
  assert.equal(events.length, 0);
  for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
  state.requestExport('copyBody');
  state.requestExport('downloadTxt');
  assert.deepEqual(events.map(([name]) => name), ['copyBody', 'downloadTxt']);
  const source = await import('node:fs/promises').then(fs => fs.readFile(new URL('../src/live/LetterDraftModal.vue', import.meta.url), 'utf8'));
  assert.match(source, /@click="emit\('save'\)"/);
  assert.doesNotMatch(source, /:disabled="[^"]*exportReview[^\n]*"\s+aria-label="保存草稿"/);
});

test('communication requires confirmation for quoted money and binding commitments', async () => {
  const { useDocumentExportReview } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');
  const draft = ref('260元只是报价，我尚未授权更换，也未付款。');
  const review = useDocumentExportReview(() => [draft.value], () => ({
    title: '沟通文字', body: draft.value,
  }), 'communication');
  assert.equal(review.requireConfirmation(), false);
  review.setCheck('amounts', true);
  assert.equal(review.requireConfirmation(), true);
  draft.value = '我同意支付260元并放弃退款。';
  review.setCheck('amounts', true);
  assert.equal(review.requireConfirmation(), false);
  review.setCheck('commitments', true);
  assert.equal(review.requireConfirmation(), true);
  draft.value = '请告知何时可以取车。';
  assert.equal(review.requireConfirmation(), true);
});
