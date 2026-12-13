import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server, toolsApi, ToolsWorkspace, LawSearchTool, MaterialReviewTool, DocumentDraftTool;
const originalFetch = globalThis.fetch;

for (const type of ['material', 'contract']) {
  test(`AI ${type} result keeps scope and law warnings beside the report`, async () => {
    const { default: MaterialAnalysisResult } = await server.ssrLoadModule('/src/components/tools/MaterialAnalysisResult.vue');
    const result = {
      analysis_mode: 'ai', source_count: 0, sources: [], findings: [], evidence_outline: [], next_steps: [],
      summary: '已保留材料中的待核对事项。',
      notice: '部分分析已省略，本报告并非完整审查。',
      law_notice: '法规库暂不可用，本次未提供法条。',
      model: 'offline-fixture', provider_id: 'fixture', usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 },
    };
    const html = await renderToString(createSSRApp(MaterialAnalysisResult, {
      type, [type === 'material' ? 'materialResult' : 'contractResult']: result,
    }));
    assert.match(html, /部分分析已省略，本报告并非完整审查。/);
    assert.match(html, /法规库暂不可用，本次未提供法条。/);
    assert.ok(html.indexOf(result.notice) < html.indexOf('综合摘要'));
    assert.doesNotMatch(html, /审查通过/);
    assert.match(html, /下载审/);
    assert.match(html, /保存到本咨询/);
  });
}

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  toolsApi = await server.ssrLoadModule('/src/api/tools.ts');
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  LawSearchTool = (await server.ssrLoadModule('/src/components/tools/LawSearchTool.vue')).default;
  MaterialReviewTool = (await server.ssrLoadModule('/src/components/tools/MaterialReviewTool.vue')).default;
  DocumentDraftTool = (await server.ssrLoadModule('/src/components/tools/DocumentDraftTool.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

test('tools API: searchLaws constructs correct query and validates response', async () => {
  const sampleResponse = {
    query: '押金',
    selected_law: '民法典',
    offset: 0,
    limit: 10,
    total: 1,
    total_statutes: 1,
    ingested_at: '2026-10-24',
    warning: '',
    corpus_notice: '本语料库为本地收录。',
    laws: [{ law_name: '民法典', law_short: '民法典', count: 1 }],
    items: [
      {
        ref: 'civ-585',
        law_name: '民法典',
        article_no: '第585条',
        content: '当事人可以约定一方违约时应当根据违约情况向对方支付一定数额的违约金…',
        chapter: '合同编',
        effective_date: '2021-01-01',
        source_url: 'https://flk.npc.gov.cn/detail2.html?民法典',
      },
    ],
  };

  let fetchedUrl = '';
  globalThis.fetch = async (url) => {
    fetchedUrl = String(url);
    return Response.json(sampleResponse);
  };

  const res = await toolsApi.searchLaws({ q: '押金', law: '民法典', offset: 0, limit: 10 });
  assert.equal(res.total, 1);
  assert.equal(res.items[0].ref, 'civ-585');
  assert.ok(fetchedUrl.includes('q=%E6%8A%BC%E9%87%91'));
  assert.ok(fetchedUrl.includes('law=%E6%B0%91%E6%B3%95%E5%85%B8'));
});

test('tools API: searchLaws validates input parameters', async () => {
  await assert.rejects(
    async () => toolsApi.searchLaws({ q: 'a'.repeat(121) }),
    /检索关键词最多120字/
  );
  await assert.rejects(
    async () => toolsApi.searchLaws({ law: 'a'.repeat(121) }),
    /法规名称最多120字/
  );
  await assert.rejects(
    async () => toolsApi.searchLaws({ offset: -1 }),
    /非负整数/
  );
  await assert.rejects(
    async () => toolsApi.searchLaws({ limit: 0 }),
    /1至50之间/
  );
});

test('tools API: searchLaws handles 503 law_library_unavailable', async () => {
  globalThis.fetch = async () => {
    return new Response(JSON.stringify({ detail: { code: 'law_library_unavailable' } }), {
      status: 503,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  await assert.rejects(
    async () => toolsApi.searchLaws({ q: '测试' }),
    (err) => {
      assert.equal(err.code, 'law_library_unavailable');
      assert.match(err.userMessage, /本地法规库暂不可用/);
      return true;
    }
  );
});

test('tools API: reviewMaterials enforces mutual exclusivity of text and attachment_ids', async () => {
  await assert.rejects(
    async () => toolsApi.reviewMaterials({ text: '一段文本', attachment_ids: ['a839a9c7-5645-4fd3-86ef-d753b0639999'] }),
    /只能二选一/
  );
  await assert.rejects(
    async () => toolsApi.reviewMaterials({ text: '', attachment_ids: [] }),
    /请提供审阅材料文本/
  );
});

test('tools API: reviewMaterials validates limits and validates response', async () => {
  await assert.rejects(
    async () => toolsApi.reviewMaterials({ text: 'x'.repeat(12001) }),
    /12,000字/
  );

  const sampleReview = {
    mode: 'local_review',
    notice: '材料审阅完成',
    source_count: 1,
    sources: [
      {
        source_id: 's-1',
        attachment_id: null,
        name: '粘贴文本',
        origin: 'pasted_text',
        paragraphs: [{ index: 1, text: '本人于2026年3月1日交纳押金3000元。' }],
        hits: [
          { kind: 'date', label: '日期', excerpt: '2026年3月1日', paragraph_index: 1 },
          { kind: 'amount', label: '金额', excerpt: '3000元', paragraph_index: 1 },
        ],
        checks: [
          { code: 'deposit_clause', label: '押金条款', message: '请核对合同退款时限', paragraph_index: 1, excerpt: '押金3000元' },
        ],
      },
    ],
    evidence_outline: [
      { number: 1, source_id: 's-1', name: '押金收据/合同', description: '证明押金交纳时间及金额事实' },
    ],
  };

  globalThis.fetch = async () => Response.json(sampleReview);

  const res = await toolsApi.reviewMaterials({ text: '本人于2026年3月1日交纳押金3000元。' });
  assert.equal(res.mode, 'local_review');
  assert.equal(res.sources[0].hits.length, 2);
  assert.equal(res.evidence_outline[0].number, 1);
});

test('tools API: reviewMaterials maps 409 and 422 errors safely', async () => {
  globalThis.fetch = async () => new Response(
    JSON.stringify({ detail: { code: 'material_confirmation_required' } }),
    { status: 409, headers: { 'Content-Type': 'application/json' } }
  );

  await assert.rejects(
    async () => toolsApi.reviewMaterials({ attachment_ids: ['a839a9c7-5645-4fd3-86ef-d753b0639999'] }),
    (err) => {
      assert.equal(err.code, 'material_confirmation_required');
      assert.match(err.userMessage, /尚未核对确认/);
      return true;
    }
  );
});

test('tools API: validateMaterialReviewResponse rejects mismatched source_count', () => {
  const bad = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 2,
    sources: [{
      source_id: 's1',
      attachment_id: null,
      name: 't1',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: 'abc' }],
      hits: [],
      checks: [],
    }],
    evidence_outline: [],
  };
  assert.throws(
    () => toolsApi.validateMaterialReviewResponse(bad),
    (err) => {
      assert.equal(err.code, 'invalid_response');
      assert.match(err.userMessage, /材料来源统计数量与实际列表不一致/);
      return true;
    }
  );
});

test('tools API: validateMaterialReviewResponse rejects duplicate paragraph index', () => {
  const bad = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 1,
    sources: [{
      source_id: 's1',
      attachment_id: null,
      name: 't1',
      origin: 'pasted_text',
      paragraphs: [
        { index: 1, text: 'first para' },
        { index: 1, text: 'duplicate index para' },
      ],
      hits: [],
      checks: [],
    }],
    evidence_outline: [],
  };
  assert.throws(
    () => toolsApi.validateMaterialReviewResponse(bad),
    (err) => {
      assert.equal(err.code, 'invalid_response');
      assert.match(err.userMessage, /材料段落序号重复/);
      return true;
    }
  );
});

test('tools API: validateMaterialReviewResponse rejects invalid hit/check paragraph ref or non-substring excerpt', () => {
  const missingPara = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 1,
    sources: [{
      source_id: 's1',
      attachment_id: null,
      name: 't1',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: 'hello world' }],
      hits: [{ kind: 'amount', label: '金额', excerpt: 'hello', paragraph_index: 99 }],
      checks: [],
    }],
    evidence_outline: [],
  };
  assert.throws(
    () => toolsApi.validateMaterialReviewResponse(missingPara),
    (err) => {
      assert.match(err.userMessage, /材料关键线索引用的段落不存在/);
      return true;
    }
  );

  const nonSubstring = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 1,
    sources: [{
      source_id: 's1',
      attachment_id: null,
      name: 't1',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: 'hello world' }],
      hits: [{ kind: 'amount', label: '金额', excerpt: 'not-in-text', paragraph_index: 1 }],
      checks: [],
    }],
    evidence_outline: [],
  };
  assert.throws(
    () => toolsApi.validateMaterialReviewResponse(nonSubstring),
    (err) => {
      assert.match(err.userMessage, /材料关键线索摘录内容非原文段落子串/);
      return true;
    }
  );
});

test('tools API: validateMaterialReviewResponse rejects outline with non-existent source_id', () => {
  const badOutline = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 1,
    sources: [{
      source_id: 's1',
      attachment_id: null,
      name: 't1',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: 'hello' }],
      hits: [],
      checks: [],
    }],
    evidence_outline: [{ number: 1, source_id: 'ghost-source', name: 'o1', description: 'desc' }],
  };
  assert.throws(
    () => toolsApi.validateMaterialReviewResponse(badOutline),
    (err) => {
      assert.match(err.userMessage, /证据目录条目引用的材料来源不存在/);
      return true;
    }
  );
});

test('tools API: previewDocument validates required facts and prohibits newlines in short fields', async () => {
  await assert.rejects(
    async () => toolsApi.previewDocument({ kind: 'refund_request', facts: '' }),
    /事实经过为必填项/
  );

  await assert.rejects(
    async () => toolsApi.previewDocument({ kind: 'refund_request', facts: '客观事实经过', sender: '张三\n李四' }),
    /申请人\/发件人禁止换行/
  );

  await assert.rejects(
    async () => toolsApi.previewDocument({ kind: 'refund_request', facts: '客观事实经过\0' }),
    /非法控制字符/
  );
});

test('tools API: previewDocument validates response shape and expectedKind', async () => {
  const sampleDoc = {
    kind: 'refund_request',
    title: '退款申请书',
    body: '致某某公司：\n根据双方签订的合同，现申请退还款项…',
    missing_fields: ['履行期限'],
    notice: '文书草稿已生成，请核对。',
  };

  globalThis.fetch = async () => Response.json(sampleDoc);

  const res = await toolsApi.previewDocument({
    kind: 'refund_request',
    facts: '合同到期，房东拒绝退还押金3000元。',
  });
  assert.equal(res.title, '退款申请书');
  assert.deepEqual(res.missing_fields, ['履行期限']);

  assert.throws(
    () => toolsApi.validateDocumentPreviewResponse(sampleDoc, 'payment_notice'),
    (err) => {
      assert.equal(err.code, 'invalid_response');
      assert.match(err.userMessage, /返回的文书类型与请求类型不一致/);
      return true;
    }
  );
});

test('tools API helpers: generateSafeDownloadFilename produces timestamped random txt filename', () => {
  const f1 = toolsApi.generateSafeDownloadFilename('refund-letter');
  assert.match(f1, /^refund-letter-\d+-[a-z0-9]+\.txt$/);
  const f2 = toolsApi.generateSafeDownloadFilename('evidence-outline');
  assert.match(f2, /^evidence-outline-\d+-[a-z0-9]+\.txt$/);
  assert.notEqual(f1, f2);
});

test('tools API helpers: formatEvidenceOutlineAsText formats outline and disclaimer', () => {
  const outline = [{ number: 1, source_id: 's1', name: '租赁合同', description: '证明押金约定' }];
  const sources = [
    {
      source_id: 's1',
      attachment_id: null,
      name: '租赁合同',
      origin: 'pasted_text',
      paragraphs: [],
      hits: [{ kind: 'amount', label: '金额', excerpt: '3000元', paragraph_index: 2 }],
      checks: [{ code: 'c1', label: '条款提示', message: '注意退款期限', paragraph_index: 2, excerpt: '3000元' }],
    },
  ];
  const text = toolsApi.formatEvidenceOutlineAsText(outline, sources);
  assert.match(text, /【材料证据目录】/);
  assert.match(text, /租赁合同/);
  assert.match(text, /不构成法定证据效力/);
  assert.match(text, /【材料来源明细与提取线索】/);
  assert.match(text, /3000元/);
});

test('tools API helpers: formatDocumentAsText formats title, body, and non-court notice', () => {
  const text = toolsApi.formatDocumentAsText('退款申请书', '申请人张三请求退款。');
  assert.match(text, /【退款申请书】/);
  assert.match(text, /申请人张三请求退款。/);
  assert.match(text, /不具有律师函或司法裁判文书效力/);
  assert.match(text, /保存版本至案件/);
});

test('ToolsWorkspace.vue SSR render: renders navigation tabs and back button', async () => {
  const app = createSSRApp(ToolsWorkspace, {
    activeTool: 'laws',
    generation: 1,
    identity: 'guest',
  });
  const html = await renderToString(app);
  assert.match(html, /法规查询/);
  assert.match(html, /材料分析/);
  assert.match(html, /文书起草/);
  assert.match(html, /返回咨询/);
  assert.match(html, /aria-label="独立法律工具工作区"/);
});

test('LawSearchTool.vue SSR render: renders query field and category selector', async () => {
  const app = createSSRApp(LawSearchTool, {
    generation: 1,
  });
  const html = await renderToString(app);
  assert.match(html, /条文关键词/);
  assert.match(html, /法规分类/);
  assert.match(html, /查询法规/);
  assert.match(html, /id="law-search-input"/);
});

test('MaterialReviewTool.vue SSR render: guest identity prompts login required', async () => {
  const app = createSSRApp(MaterialReviewTool, {
    generation: 1,
    identity: 'guest',
  });
  const html = await renderToString(app);
  assert.match(html, /需要登录账户/);
  assert.match(html, /登录 \/ 注册账户/);
});

test('MaterialReviewTool.vue SSR render: account identity renders paste & upload tabs', async () => {
  const app = createSSRApp(MaterialReviewTool, {
    generation: 1,
    identity: 'account',
    userId: 'user-123',
  });
  const html = await renderToString(app);
  assert.match(html, /直接粘贴文本/);
  assert.match(html, /上传文件材料/);
  assert.match(html, /开始材料审阅/);
  assert.match(html, /不与原始 PDF 页码绑定/);
});

test('DocumentDraftTool.vue SSR render: guest prompts login required, account renders template cards', async () => {
  const guestApp = createSSRApp(DocumentDraftTool, {
    generation: 1,
    identity: 'guest',
  });
  const guestHtml = await renderToString(guestApp);
  assert.match(guestHtml, /需要登录账户/);

  const accountApp = createSSRApp(DocumentDraftTool, {
    generation: 1,
    identity: 'account',
    userId: 'user-123',
  });
  const accountHtml = await renderToString(accountApp);
  assert.match(accountHtml, /退款申请/);
  assert.match(accountHtml, /催款通知/);
  assert.match(accountHtml, /情况说明/);
  assert.match(accountHtml, /<label for="draft-facts"[^>]*>\s*事情经过\s*<\/label>/);
  assert.match(accountHtml, /<textarea id="draft-facts"/);
  assert.match(accountHtml, /免费模板起草/);
  assert.match(accountHtml, /向对方交涉/);
  assert.match(accountHtml, /生成后请及时下载保存或保存到本咨询/);
  assert.doesNotMatch(accountHtml, /class="[^"]*save-version-btn/);
});

test('App.vue integration contract: wires leftmost icon rail, pending actions, and dirty confirmation', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const liveCss = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // 1. App.vue loads ToolsWorkspace (eager or async code-split)
  assert.match(appVue, /(?:import\s+ToolsWorkspace|const\s+ToolsWorkspace\s*=\s*defineAsync(?:Component|Panel)\(\(\)\s*=>\s*import\(['"]@\/components\/tools\/ToolsWorkspace\.vue['"]\)\))/);

  // 2. Icon rail feature navigation entries
  assert.match(appVue, /class="[^"]*sidebar-feature-nav[^"]*"/);
  assert.match(appVue, /class="[^"]*live-icon-rail[^"]*"/);
  assert.match(appVue, /智能咨询/);
  assert.match(appVue, /法规查询/);
  assert.match(appVue, /材料分析/);
  assert.match(appVue, /文书起草/);

  // 3. Mobile header tool toggle button
  assert.match(appVue, /class="live-text-button live-mobile-only"[^>]*@click="openMobileTools"/);

  // 4. Leave tool dirty confirmation modal and pendingAction
  assert.match(appVue, /confirmation\.kind\s*===\s*'leave-tool'/);
  assert.match(appVue, /当前工具中有未保存的输入内容或审阅结果/);
  assert.match(appVue, /确认离开/);
  assert.match(appVue, /pendingAction/);

  // 5. Auth watcher resets tools without dirty prompt blocking
  assert.match(appVue, /toolsGeneration\.value\+\+/);
  assert.match(appVue, /toolsWorkspaceRef\.value\?\.resetAllTools\(\)/);

  // 6. Tools workspace component rendering in main
  assert.match(appVue, /<ToolsWorkspace[\s\S]*?v-if="currentView\s*===\s*'tools'"/);

  // 7. Styling in live.css
  assert.match(liveCss, /\.live-icon-rail/);
  assert.match(liveCss, /\.rail-item/);
  assert.match(liveCss, /\.sidebar-feature-nav/);
  assert.match(liveCss, /\.sidebar-nav-item/);
  assert.match(liveCss, /\.live-main\.is-tools/);
});

test('tools API: validateMaterialReviewResponse rejects duplicate source_id', () => {
  const payload = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 2,
    sources: [
      {
        source_id: 'src-1',
        attachment_id: null,
        name: '材料1',
        origin: 'pasted_text',
        paragraphs: [{ index: 1, text: '一段文字' }],
        hits: [],
        checks: [],
      },
      {
        source_id: 'src-1',
        attachment_id: null,
        name: '材料2',
        origin: 'pasted_text',
        paragraphs: [{ index: 1, text: '二段文字' }],
        hits: [],
        checks: [],
      },
    ],
    evidence_outline: [],
  };
  assert.throws(() => toolsApi.validateMaterialReviewResponse(payload), (err) => Boolean(err?.userMessage?.includes('材料来源编号重复')));
});

test('tools API: validateMaterialReviewResponse rejects check with null paragraph_index but non-null excerpt', () => {
  const payload = {
    mode: 'local_review',
    notice: 'ok',
    source_count: 1,
    sources: [
      {
        source_id: 'src-1',
        attachment_id: null,
        name: '材料1',
        origin: 'pasted_text',
        paragraphs: [{ index: 1, text: '一段文字' }],
        hits: [],
        checks: [
          {
            code: 'warn',
            label: '提示',
            message: '全局提示',
            paragraph_index: null,
            excerpt: '非法摘录',
          },
        ],
      },
    ],
    evidence_outline: [],
  };
  assert.throws(() => toolsApi.validateMaterialReviewResponse(payload), (err) => Boolean(err?.userMessage?.includes('未指定段落时不得包含摘录')));
});

test('MaterialReviewTool: confirming two attachments concurrently keeps both successful results', async () => {
  let setupResult;
  const app = createSSRApp({
    setup() {
      setupResult = MaterialReviewTool.setup(
        { generation: 1, identity: 'account', userId: 'user-1' },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  await renderToString(app);

  const id1 = '11111111-1111-4111-8111-111111111111';
  const id2 = '22222222-2222-4222-8222-222222222222';

  setupResult.materialAttachments.value = [
    { id: id1, filename: 'first.pdf', file_size: 100, page_count: 1, preview_url: '', pages: [], text: '待核对1', status: 'ready' },
    { id: id2, filename: 'second.pdf', file_size: 100, page_count: 1, preview_url: '', pages: [], text: '待核对2', status: 'ready' },
  ];

  let resolveAtt1, resolveAtt2;
  globalThis.fetch = (url) => {
    const sUrl = String(url);
    if (sUrl.includes(id1)) {
      return new Promise((r) => { resolveAtt1 = r; });
    }
    if (sUrl.includes(id2)) {
      return new Promise((r) => { resolveAtt2 = r; });
    }
    return Promise.resolve(Response.json({}));
  };

  const p1 = setupResult.onConfirmAttachment(id1, '已确认文本1');
  const p2 = setupResult.onConfirmAttachment(id2, '已确认文本2');

  const makeReview = (id, filename, text) => ({
    id,
    status: 'confirmed',
    original_name: filename,
    media_type: 'application/pdf',
    size_bytes: 1024,
    page_count: 1,
    extraction_method: 'direct_text',
    blocks: [
      {
        page_number: 1,
        block_index: 0,
        text,
        confidence: 1.0,
      },
    ],
    warnings: [],
    confirmed_text: text,
    error_code: null,
  });

  resolveAtt2(Response.json(makeReview(id2, 'second.pdf', '已确认文本2')));
  await p2;

  assert.equal(setupResult.materialAttachments.value[1].status, 'confirmed');

  resolveAtt1(Response.json(makeReview(id1, 'first.pdf', '已确认文本1')));
  await p1;

  assert.equal(setupResult.materialAttachments.value[0].status, 'confirmed');
});

test('DocumentDraftTool: delayed preview response followed by reset clears loading and ignores late response', async () => {
  let setupResult;
  const app = createSSRApp({
    setup() {
      setupResult = DocumentDraftTool.setup(
        { generation: 1, identity: 'account', userId: 'user-1' },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  await renderToString(app);

  let resolvePreview;
  globalThis.fetch = () => new Promise((resolve) => {
    resolvePreview = resolve;
  });

  setupResult.form.facts = '测试事实经过内容';
  const previewPromise = setupResult.generatePreview();
  assert.equal(setupResult.loading.value, true);

  // During in-flight generation, user switches identity or resets
  setupResult.reset();
  assert.equal(setupResult.loading.value, false);
  assert.equal(setupResult.previewResult.value, null);

  // Late response resolves
  resolvePreview(Response.json({
    kind: 'refund_request',
    title: '退款申请',
    body: '正文内容',
    missing_fields: [],
    notice: '文书草稿预览已生成。',
  }));
  await previewPromise;

  assert.equal(setupResult.loading.value, false);
  assert.equal(setupResult.previewResult.value, null);
});

test('DocumentDraftTool: switching template while generating aborts in-flight request and ignores old response', async () => {
  let setupResult;
  const app = createSSRApp({
    setup() {
      setupResult = DocumentDraftTool.setup(
        { generation: 1, identity: 'account', userId: 'user-1' },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  await renderToString(app);

  let resolvePreview;
  globalThis.fetch = () => new Promise((resolve) => {
    resolvePreview = resolve;
  });

  setupResult.form.facts = '退款申请事实经过';
  setupResult.selectedKind.value = 'refund_request';

  const previewPromise = setupResult.generatePreview();
  assert.equal(setupResult.loading.value, true);

  // Switch to payment notice while refund request is in flight
  setupResult.selectKind('payment_notice');
  assert.equal(setupResult.selectedKind.value, 'payment_notice');
  assert.equal(setupResult.loading.value, false);

  // Refund request resolves late
  resolvePreview(Response.json({
    kind: 'refund_request',
    title: '退款申请书',
    body: '退款正文',
    missing_fields: [],
    notice: '已生成',
  }));
  await previewPromise;

  assert.equal(setupResult.selectedKind.value, 'payment_notice');
  assert.equal(setupResult.previewResult.value, null);
  assert.equal(setupResult.loading.value, false);
});
