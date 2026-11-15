import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server, toolsApi, DocumentDraftTool;
const originalFetch = globalThis.fetch;

for (const mode of ['ai', 'template']) {
  test(`DocumentDraftTool: ${mode} draft keeps verification notice and missing fields after copy and download`, async () => {
    const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
    const originalDocument = globalThis.document;
    let copiedText, downloaded;
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async text => { copiedText = text; } } } });
    globalThis.document = {
      createElement: () => ({ click() { downloaded = this.download; } }),
      body: { appendChild() {}, removeChild() {} },
    };
    let state;
    const renderDraft = () => renderToString(createSSRApp({
      ...DocumentDraftTool,
      setup(props, context) {
        if (!state) {
          state = DocumentDraftTool.setup(props, context);
          state.form.facts = '对方声称已退费，我尚未确认到账。';
          state.generationMode.value = mode;
          state.previewResult.value = {
            kind: 'refund_request', title: '退款函', body: '请提供退款凭证。',
            missing_fields: ['收件人'], notice: '内容仅供参考，不代表事实已核实。',
          };
          state.editedTitle.value = '退款函';
          state.editedBody.value = '请提供退款凭证。';
          state.notice.value = state.previewResult.value.notice;
        }
        return state;
      },
    }, { generation: 1, identity: 'account', userId: 'user-purposeful' }));
    const assertHints = html => {
      const bodyIndex = html.indexOf('id="doc-edit-body"');
      const noticeIndex = html.indexOf('内容仅供参考，不代表事实已核实。');
      const missingIndex = html.indexOf('missing-field-tag');
      const reviewIndex = html.indexOf('document-export-review');
      const actionsIndex = html.indexOf('editor-actions-wrap');
      assert.ok(bodyIndex >= 0 && bodyIndex < noticeIndex, 'editable body is shown before usage conditions');
      assert.ok(noticeIndex < missingIndex && missingIndex < reviewIndex && reviewIndex < actionsIndex, 'usage conditions and missing information remain before export actions');
      assert.equal(html.split('内容仅供参考，不代表事实已核实。').length - 1, 1, 'specific usage notice appears once');
      assert.match(html, /复制或导出前核对/);
      assert.match(html, /missing-field-tag[^>]*>收件人/);
      assert.doesNotMatch(html, /未替换原始事实/);
      assert.match(html, /class="[^"]*copy-btn"/);
      assert.match(html, /下载 TXT/);
      assert.match(html, /保存到本咨询/);
    };
    try {
      assertHints(await renderDraft());
      await state.onCopy();
      assert.equal(copiedText, undefined, 'copy waits for user review');
      assert.match(state.error.value, /核对/);
      for (const key of ['missing', 'facts', 'amounts', 'commitments']) state.exportReview.checks[key] = true;
      await state.onCopy();
      assert.match(copiedText, /请提供退款凭证。/);
      assert.match(state.notice.value, /已复制/);
      assertHints(await renderDraft());
      state.onDownload();
      assert.match(downloaded, /\.txt$/);
      assert.match(state.notice.value, /已成功下载/);
      assertHints(await renderDraft());
    } finally {
      if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
      else delete globalThis.navigator;
      globalThis.document = originalDocument;
    }
  });
}

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  toolsApi = await server.ssrLoadModule('/src/api/tools.ts');
  DocumentDraftTool = (await server.ssrLoadModule('/src/components/tools/DocumentDraftTool.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

function createDraftComponent(props = {}) {
  let setupResult;
  const app = createSSRApp({
    setup() {
      setupResult = DocumentDraftTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'user-purposeful',
          activeModelLabel: 'Qwen3.8-27B',
          selectedProviderId: 'qwen',
          isCustomModel: false,
          ...props,
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  return { app, getSetup: () => setupResult };
}

test('API contract: previewDocument NEVER sends document_use or counterparty', async () => {
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'refund_request',
      title: '退款申请',
      body: '退款申请正文',
      missing_fields: [],
      notice: '模板预览已生成。',
    });
  };

  await toolsApi.previewDocument({
    kind: 'refund_request',
    facts: '这是测试事实经过',
    document_use: 'negotiation',
    counterparty: '某某公司',
  });

  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/api/tools/documents/preview');
  assert.equal(calls[0].body.document_use, undefined);
  assert.equal(calls[0].body.counterparty, undefined);
});

test('API contract: generateDocument sends document_use and counterparty with validation', async () => {
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'complaint_letter',
      title: '投诉申请书',
      body: '投诉申请书正文',
      missing_fields: [],
      notice: 'AI起草完成。',
      generation_mode: 'ai',
      provider_id: 'qwen',
      model: 'qwen-turbo',
      usage: { input_tokens: 10, output_tokens: 20, total_tokens: 30 },
    });
  };

  await toolsApi.generateDocument({
    kind: 'complaint_letter',
    document_use: 'complaint',
    counterparty: '  某某电商平台商家  ',
    facts: '购买商品存在严重假冒问题',
  });

  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/api/tools/documents/generate');
  assert.equal(calls[0].body.document_use, 'complaint');
  assert.equal(calls[0].body.counterparty, '某某电商平台商家');

  // Rejects counterparty > 120 chars
  await assert.rejects(
    toolsApi.generateDocument({
      kind: 'complaint_letter',
      document_use: 'complaint',
      counterparty: 'a'.repeat(121),
      facts: '购买商品存在严重假冒问题',
    }),
    /最多120字/
  );

  // Rejects counterparty with newline
  await assert.rejects(
    toolsApi.generateDocument({
      kind: 'complaint_letter',
      document_use: 'complaint',
      counterparty: '第一行\n第二行',
      facts: '购买商品存在严重假冒问题',
    }),
    /禁止换行/
  );

  // Rejects invalid document_use
  await assert.rejects(
    toolsApi.generateDocument({
      kind: 'complaint_letter',
      document_use: 'invalid_use',
      facts: '购买商品存在严重假冒问题',
    }),
    /不支持的文书用途/
  );
});

test('API contract: 422 specific validation error detail is displayed, not generic failure', async () => {
  globalThis.fetch = async () => {
    return Response.json(
      {
        detail: {
          code: 'document_request_required',
          message: '请补充你希望对方或接收单位处理什么，也可以直接在事情经过中说明自己的诉求。',
        },
      },
      { status: 422 }
    );
  };

  await assert.rejects(
    toolsApi.generateDocument({
      kind: 'refund_request',
      document_use: 'negotiation',
      facts: '这是没有诉求的事实',
    }),
    (err) => {
      assert.equal(err.status, 422);
      assert.equal(err.code, 'document_request_required');
      assert.ok(
        err.userMessage.includes('请补充你希望对方或接收单位处理什么'),
        `Expected specific 422 message, got: ${err.userMessage}`
      );
      return true;
    }
  );
});

for (const kind of ['refund_request', 'payment_notice', 'factual_statement', 'complaint_letter']) {
  test(`DocumentDraftTool: ${kind} fixed template stays selected while AI uses neutral kind and preserves purpose and input`, async () => {
    const { app, getSetup } = createDraftComponent();
    await renderToString(app);
    const tool = getSetup();
    const calls = [];
    globalThis.fetch = async (url, opts) => {
      const body = JSON.parse(opts.body);
      calls.push({ url: String(url), body });
      return Response.json({
        kind: body.kind, title: '事项核对函', body: '请确认维修安排。',
        missing_fields: [], notice: '请核对。', generation_mode: 'ai',
        provider_id: 'qwen', model: 'fixture',
        usage: { input_tokens: 1, output_tokens: 1, total_tokens: 2 },
      });
    };
    tool.selectKind(kind);
    tool.selectUse('negotiation');
    tool.form.facts = '本月房租2800元已付，维修师傅尚未上门。';
    tool.form.request = '请确认上门时间，不要求退款。';
    await tool.generateAiDraft();
    assert.equal(tool.error.value, '');
    assert.equal(calls[0].url, '/api/tools/documents/generate');
    assert.equal(calls[0].body.kind, 'factual_statement');
    assert.equal(calls[0].body.document_use, 'negotiation');
    assert.equal(calls[0].body.facts, tool.form.facts);
    assert.equal(calls[0].body.request, tool.form.request);
    assert.equal(tool.selectedKind.value, kind);
    tool.handleBackToForm();
    tool.confirmDiscard();
    await tool.generatePreview();
    assert.equal(tool.error.value, '');
    assert.equal(calls[1].url, '/api/tools/documents/preview');
    assert.equal(calls[1].body.kind, kind);
    assert.equal(calls[1].body.facts, tool.form.facts);
    assert.equal(calls[1].body.request, tool.form.request);
    assert.equal(calls[1].body.document_use, undefined);
  });
}

test('DocumentDraftTool: initial selection is empty, shows 3 purpose options, blocks AI generation if unselected', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  assert.equal(tool.selectedUse.value, null, 'Initial purpose should be null');

  // Fill facts
  tool.form.facts = '2026年3月租房缴纳押金3000元，期满后房东拒绝退还。';

  // Attempt AI generation without selecting purpose
  await tool.generateAiDraft();

  assert.ok(tool.error.value.includes('文书实际用途'), `Expected error prompting to choose purpose, got: ${tool.error.value}`);
});

test('DocumentDraftTool: switches purpose correctly, updates labels, shows counterparty only on complaint', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  // 1. Negotiation
  tool.selectUse('negotiation');
  assert.equal(tool.selectedUse.value, 'negotiation');
  assert.equal(tool.recipientLabel.value, '交涉收件方');
  assert.equal(tool.requestLabel.value, '希望对方处理什么（选填）');
  assert.equal(tool.showCounterparty.value, false);

  // 2. Complaint
  tool.selectUse('complaint');
  assert.equal(tool.selectedUse.value, 'complaint');
  assert.equal(tool.recipientLabel.value, '投诉接收部门');
  assert.equal(tool.requestLabel.value, '投诉请求（选填）');
  assert.equal(tool.showCounterparty.value, true);

  // 3. Statement
  tool.selectUse('statement');
  assert.equal(tool.selectedUse.value, 'statement');
  assert.equal(tool.recipientLabel.value, '说明接收方');
  assert.equal(tool.requestLabel.value, '补充说明或请求（选填）');
  assert.equal(tool.showCounterparty.value, false);
});

test('DocumentDraftTool: complaint allows counterparty to be empty or filled and passes to API', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url: String(url), body: JSON.parse(opts.body) });
    return Response.json({
      kind: 'factual_statement',
      title: '投诉申请书',
      body: '投诉申请书正文内容',
      missing_fields: ['被投诉对象'],
      notice: 'AI起草完成。',
      generation_mode: 'ai',
      provider_id: 'qwen',
      model: 'qwen-turbo',
      usage: { input_tokens: 10, output_tokens: 20, total_tokens: 30 },
    });
  };

  tool.selectUse('complaint');
  tool.form.facts = '对方擅自收取不合理费用，现要求全额退回。';
  // Counterparty left empty
  await tool.generateAiDraft();

  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.document_use, 'complaint');
  assert.equal(calls[0].body.counterparty, undefined);

  // Now fill counterparty
  tool.handleBackToForm();
  tool.form.counterparty = '某某物业服务有限公司';
  await tool.generateAiDraft();

  assert.equal(calls.length, 2);
  assert.equal(calls[1].body.document_use, 'complaint');
  assert.equal(calls[1].body.counterparty, '某某物业服务有限公司');
});

test('DocumentDraftTool: switching purpose with edited preview opens discard modal and does not silently lose edits', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  globalThis.fetch = async () => Response.json({
    kind: 'factual_statement',
    title: '退款协商函',
    body: '协商函正文',
    missing_fields: [],
    notice: '完成',
    generation_mode: 'ai',
    provider_id: 'qwen',
    model: 'qwen-turbo',
    usage: { input_tokens: 10, output_tokens: 20, total_tokens: 30 },
  });

  tool.selectUse('negotiation');
  tool.form.facts = '押金未退还';
  await tool.generateAiDraft();

  assert.ok(tool.previewResult.value !== null);

  // Edit preview body
  tool.editedBody.value = '用户手工修改后的退款协商函正文';
  assert.equal(tool.hasPreviewEdits.value, true);

  // Attempt to switch to complaint
  tool.selectUse('complaint');

  // Should NOT have switched yet
  assert.equal(tool.selectedUse.value, 'negotiation');
  assert.equal(tool.unsavedModalOpen.value, true);
  assert.equal(tool.editedBody.value, '用户手工修改后的退款协商函正文');

  // User cancels discard
  tool.cancelDiscard();
  assert.equal(tool.unsavedModalOpen.value, false);
  assert.equal(tool.selectedUse.value, 'negotiation');
  assert.equal(tool.editedBody.value, '用户手工修改后的退款协商函正文');

  // User tries again and confirms discard
  tool.selectUse('complaint');
  assert.equal(tool.unsavedModalOpen.value, true);
  tool.confirmDiscard();
  assert.equal(tool.unsavedModalOpen.value, false);
  assert.equal(tool.selectedUse.value, 'complaint');
  assert.equal(tool.previewResult.value, null);
});

test('DocumentDraftTool: untouched unsaved AI draft is protected when purpose changes', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();
  tool.selectUse('negotiation');
  tool.previewResult.value = { kind: 'refund_request', title: 'AI成稿', body: '尚未保存的正文', missing_fields: [] };
  tool.editedTitle.value = 'AI成稿';
  tool.editedBody.value = '尚未保存的正文';
  tool.generationMode.value = 'ai';
  assert.equal(tool.hasPreviewEdits.value, false);
  tool.selectUse('complaint');
  assert.equal(tool.unsavedModalOpen.value, true);
  assert.equal(tool.previewResult.value.body, '尚未保存的正文');
  tool.cancelDiscard();
  assert.equal(tool.selectedUse.value, 'negotiation');
});

for (const [label, discard] of [
  ['document kind', tool => tool.selectKind('situation_statement')],
  ['back to form', tool => tool.handleBackToForm()],
  ['reset', tool => tool.requestReset()],
]) {
  test(`DocumentDraftTool: untouched unsaved AI draft is protected on ${label}`, async () => {
    const { app, getSetup } = createDraftComponent();
    await renderToString(app);
    const tool = getSetup();
    tool.selectedKind.value = 'refund_request';
    tool.previewResult.value = { kind: 'refund_request', title: 'AI成稿', body: '尚未保存的正文', missing_fields: [] };
    tool.editedTitle.value = 'AI成稿';
    tool.editedBody.value = '尚未保存的正文';
    tool.generationMode.value = 'ai';
    discard(tool);
    assert.equal(tool.unsavedModalOpen.value, true);
    assert.equal(tool.previewResult.value.body, '尚未保存的正文');
    tool.cancelDiscard();
    assert.equal(tool.previewResult.value.body, '尚未保存的正文');
    discard(tool);
    tool.confirmDiscard();
    assert.equal(tool.previewResult.value, null);
  });
}

test('DocumentDraftTool: dirty state, reset and historical recovery isolation', async () => {
  const { app, getSetup } = createDraftComponent();
  await renderToString(app);
  const tool = getSetup();

  assert.equal(tool.isDirty.value, false);

  tool.selectUse('negotiation');
  assert.equal(tool.isDirty.value, true, 'Selecting purpose makes tool dirty');

  tool.reset();
  assert.equal(tool.selectedUse.value, null);
  assert.equal(tool.form.counterparty, '');
  assert.equal(tool.isDirty.value, false);

  // Test historical recovery does not get wrapped with new purpose
  tool.applyRecover({
    title: '历史文书版本',
    body: '【起草方式】AI智能起草\n---\n\n历史文书正文内容',
    kind: 'refund_request',
  });

  assert.equal(tool.generationMode.value, 'historical');
  assert.equal(tool.previewResult.value.title, '历史文书版本');
  // It shouldn't force new purpose
  assert.equal(tool.selectedUse.value, null);
});
