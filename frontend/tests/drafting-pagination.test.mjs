import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server, toolsApi, ToolsWorkspace, LawSearchTool, DocumentDraftTool;
const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  toolsApi = await server.ssrLoadModule('/src/api/tools.ts');
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  LawSearchTool = (await server.ssrLoadModule('/src/components/tools/LawSearchTool.vue')).default;
  DocumentDraftTool = (await server.ssrLoadModule('/src/components/tools/DocumentDraftTool.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

// ==========================================
// 1. tools API: Law Search & Paging limits & Copy Helper
// ==========================================

test('tools API: searchLaws supports limit up to 50', async () => {
  let fetchedUrl = '';
  globalThis.fetch = async (url) => {
    fetchedUrl = String(url);
    return Response.json({
      query: '押金',
      selected_law: null,
      offset: 0,
      limit: 50,
      total: 5562,
      total_statutes: 28,
      ingested_at: '2026-10-25',
      warning: '',
      corpus_notice: '语料库',
      laws: [],
      items: [],
    });
  };

  const res = await toolsApi.searchLaws({ q: '押金', limit: 50, offset: 0 });
  assert.equal(res.limit, 50);
  assert.ok(fetchedUrl.includes('limit=50'));

  // Limit 51 should be rejected
  await assert.rejects(
    async () => toolsApi.searchLaws({ limit: 51 }),
    /1至50之间的整数/
  );
  // Limit 0 should be rejected
  await assert.rejects(
    async () => toolsApi.searchLaws({ limit: 0 }),
    /1至50之间的整数/
  );
});

test('tools API: formatLawItemAsText produces complete law citation with source', () => {
  const item = {
    ref: 'civ-585',
    law_name: '民法典',
    article_no: '第585条',
    content: '当事人可以约定一方违约时应当根据违约情况向对方支付一定数额的违约金…',
    chapter: '第三编 合同',
    effective_date: '2021-01-01',
    source_url: 'https://flk.npc.gov.cn/detail2.html?民法典',
  };

  const formatted = toolsApi.formatLawItemAsText(item);
  assert.match(formatted, /【民法典 第585条】（第三编 合同）/);
  assert.match(formatted, /当事人可以约定一方违约时应当根据违约情况向对方支付一定数额的违约金/);
  assert.match(formatted, /官方来源：https:\/\/flk\.npc\.gov\.cn\/detail2\.html\?民法典/);
});

test('tools API: copyTextToClipboard works in mock document environment', async () => {
  // Test fallback when navigator clipboard is absent
  globalThis.document = {
    createElement: () => ({
      style: {},
      focus: () => {},
      select: () => {},
    }),
    body: {
      appendChild: () => {},
      removeChild: () => {},
    },
    execCommand: (cmd) => cmd === 'copy',
  };

  const ok = await toolsApi.copyTextToClipboard('法条测试文本');
  assert.equal(ok, true);
  delete globalThis.document;
});

// ==========================================
// 2. tools API: complaint_letter & generateDocument
// ==========================================

test('tools API: previewDocument supports complaint_letter kind', async () => {
  const sampleDoc = {
    kind: 'complaint_letter',
    title: '投诉申请',
    body: '致某某主管部门：\n申请人就消费纠纷提起投诉申请…',
    missing_fields: ['被申请人'],
    notice: '草稿已生成，请核对。',
  };

  globalThis.fetch = async () => Response.json(sampleDoc);

  const res = await toolsApi.previewDocument({
    kind: 'complaint_letter',
    facts: '购买商品后商家拒绝履行退货义务。',
  });
  assert.equal(res.kind, 'complaint_letter');
  assert.equal(res.title, '投诉申请');
});

test('tools API: generateDocument validates mutual exclusivity of provider_id and custom_provider', async () => {
  await assert.rejects(
    async () => toolsApi.generateDocument({
      kind: 'complaint_letter',
      facts: '客观事实经过。',
      provider_id: 'deepseek',
      custom_provider: {
        base_url: 'https://api.openai.com/v1',
        model: 'gpt-4o',
        api_key: 'sk-test',
        data_processing_accepted: true,
      },
    }),
    /互斥|不能同时/
  );
});

test('tools API: generateDocument validates tone and facts', async () => {
  await assert.rejects(
    async () => toolsApi.generateDocument({
      kind: 'refund_request',
      facts: '',
    }),
    /事实经过为必填项/
  );

  await assert.rejects(
    async () => toolsApi.generateDocument({
      kind: 'refund_request',
      facts: '事实经过',
      // @ts-expect-error invalid tone
      tone: 'aggressive',
    }),
    /不支持的语气/
  );
});

test('tools API: generateDocument validates custom_provider requirement and data_processing_accepted', async () => {
  await assert.rejects(
    async () => toolsApi.generateDocument({
      kind: 'refund_request',
      facts: '事实经过',
      custom_provider: {
        base_url: '',
        model: 'gpt-4o',
        api_key: 'sk-test',
        data_processing_accepted: true,
      },
    }),
    /配置不完整/
  );

  await assert.rejects(
    async () => toolsApi.generateDocument({
      kind: 'refund_request',
      facts: '事实经过',
      // @ts-expect-error data_processing_accepted false
      custom_provider: {
        base_url: 'https://api.openai.com/v1',
        model: 'gpt-4o',
        api_key: 'sk-test',
        data_processing_accepted: false,
      },
    }),
    /未同意数据处理条款/
  );
});

test('tools API: generateDocument validates response shape and generation_mode', async () => {
  const validAiResponse = {
    kind: 'complaint_letter',
    title: '投诉申请',
    body: '致市场监督管理局：\n原始填写事实：对方未履约交付。\n【待填写：具体请求】',
    missing_fields: ['被申请人'],
    notice: 'AI起草内容已生成，请仔细核对。',
    generation_mode: 'ai',
    provider_id: 'deepseek',
    model: 'deepseek-chat',
    usage: {
      provider: 'deepseek',
      model: 'deepseek-chat',
      request_id: 'req-123',
      input_tokens: 15,
      output_tokens: 30,
      total_tokens: 45,
      estimated_cost_usd: null,
    },
    quota: null,
  };

  let postedBody = null;
  globalThis.fetch = async (url, opts) => {
    postedBody = JSON.parse(opts.body);
    return Response.json(validAiResponse);
  };

  const res = await toolsApi.generateDocument({
    kind: 'complaint_letter',
    facts: '对方未履约交付。',
    tone: 'firm',
    provider_id: 'deepseek',
  });

  assert.equal(res.generation_mode, 'ai');
  assert.equal(res.provider_id, 'deepseek');
  assert.equal(res.model, 'deepseek-chat');
  assert.equal(res.usage.total_tokens, 45);
  assert.equal(postedBody.tone, 'firm');
  assert.equal(postedBody.provider_id, 'deepseek');
  assert.equal(postedBody.custom_provider, undefined);

  // Rejects if generation_mode is missing or not 'ai'
  const invalidAi = { ...validAiResponse, generation_mode: 'template' };
  assert.throws(
    () => toolsApi.validateDocumentGenerateResponse(invalidAi),
    (err) => {
      assert.equal(err.code, 'invalid_response');
      assert.match(err.userMessage, /模式无效/);
      return true;
    }
  );
});

// ==========================================
// 3. LawSearchTool SSR & pagination elements
// ==========================================

test('LawSearchTool.vue SSR render: renders pagination controls, jump input, limit selector, and copy button', async () => {
  const app = createSSRApp(LawSearchTool, {
    generation: 1,
  });
  const html = await renderToString(app);
  // Verify limit selection options
  assert.match(html, /10条\/页/);
  assert.match(html, /20条\/页/);
  assert.match(html, /50条\/页/);
  // Verify jump input exists
  assert.match(html, /跳至/);
  assert.match(html, /页/);
  // Verify first and last page buttons
  assert.match(html, /首页/);
  assert.match(html, /末页/);
});

// ==========================================
// 4. DocumentDraftTool SSR & AI elements
// ==========================================

test('DocumentDraftTool.vue SSR render: renders complaint_letter tab, tone options, free preview and AI generate buttons', async () => {
  const app = createSSRApp(DocumentDraftTool, {
    generation: 1,
    identity: 'account',
    userId: 'user-1',
    activeModelLabel: 'DeepSeek',
    isCustomModel: false,
  });
  const html = await renderToString(app);
  // Complaint letter pill
  assert.match(html, /投诉申请/);
  // Tone selector
  assert.match(html, /客观严谨（默认）/);
  assert.match(html, /坚定有力/);
  assert.match(html, /诚恳协商/);
  // AI Generation button & Free template preview button
  assert.match(html, /AI 智能起草/);
  assert.match(html, /免费模板起草/);
  // Model indicator
  assert.match(html, /DeepSeek/);
  const settings = html.match(/<details\b([^>]*)class="extra-elements-details"([^>]*)>([\s\S]*?)<\/details>/);
  assert.ok(settings, 'template, tone and optional fields remain accessible in more settings');
  assert.doesNotMatch(settings[1] + settings[2], /\bopen\b/, 'more settings are collapsed by default');
  assert.match(settings[3], /投诉申请/);
  assert.match(settings[3], /客观严谨（默认）/);
  assert.match(settings[3], /draft-sender/);
  assert.match(settings[3], /免费模板起草/);
  const primaryActions = html.match(/<div class="form-actions-bar"[^>]*>([\s\S]*?)<\/div>/);
  assert.ok(primaryActions);
  assert.match(primaryActions[1], /AI 智能起草/);
  assert.doesNotMatch(primaryActions[1], /免费模板起草/, 'one drafting action is prominent');
});

test('DocumentDraftTool.vue SSR render: guest prompts login required without exposing draft form', async () => {
  const app = createSSRApp(DocumentDraftTool, {
    generation: 1,
    identity: 'guest',
  });
  const html = await renderToString(app);
  assert.match(html, /需要登录账户/);
  assert.doesNotMatch(html, /AI 智能起草/);
  assert.doesNotMatch(html, /免费模板起草/);
});
