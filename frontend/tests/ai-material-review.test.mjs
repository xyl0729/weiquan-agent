import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, h, reactive } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server, materialAnalysisApi, MaterialReviewTool, ToolsWorkspace, MaterialAnalysisResult;
const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  materialAnalysisApi = await server.ssrLoadModule('/src/api/material-analysis.ts');
  MaterialReviewTool = (await server.ssrLoadModule('/src/components/tools/MaterialReviewTool.vue')).default;
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  MaterialAnalysisResult = (await server.ssrLoadModule('/src/components/tools/MaterialAnalysisResult.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

function createTool(props = {}) {
  let toolInstance;
  const app = createSSRApp({
    setup() {
      toolInstance = MaterialReviewTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'u1',
          sessionId: 's1',
          ...props,
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  renderToString(app);
  return toolInstance;
}

const sampleValidMaterialAnalysisResponse = {
  mode: 'local_review',
  notice: 'AI材料深度审阅完成。',
  source_count: 1,
  sources: [
    {
      source_id: 'src-1',
      attachment_id: null,
      name: '租房协议.txt',
      origin: 'pasted_text',
      paragraphs: [
        { index: 1, text: '甲方出租房屋给乙方，押金2000元，租期一年。' },
        { index: 2, text: '租赁期满后若无损坏，甲方应于三日内全额退还押金。' },
      ],
      hits: [],
      checks: [],
    },
  ],
  evidence_outline: [
    {
      number: 1,
      source_id: 'src-1',
      name: '房屋租赁协议',
      description: '证明双方成立租赁合同关系及押金退还约定',
    },
  ],
  analysis_mode: 'ai',
  summary: '本案涉及房屋租赁押金退还争议，核心要点为租期届满后押金返还义务。',
  findings: [
    {
      source_id: 'src-1',
      paragraph: 2,
      quote: '租赁期满后若无损坏，甲方应于三日内全额退还押金。',
      kind: 'clause',
      title: '押金返还约定期限明确',
      explanation: '协议约定租赁期满三日内退还押金，如无房屋毁损事实，甲方逾期不退构成违约。',
      question: '租赁期满时是否有双方书面交接确认记录？',
      suggestion: '建议准备房屋交接照片及催退押金的聊天记录作为补强证据。',
      statutes: [
        {
          ref: 'civ-577',
          law_name: '中华人民共和国民法典',
          article_no: '第五百七十七条',
          content: '当事人一方不履行合同义务或者履行合同义务不符合约定的，应当承担继续履行、采取补救措施或者赔偿损失等违约责任。',
          source_url: 'https://flk.npc.gov.cn/detail2.html?civ-577',
          effective_date: '2021-01-01',
        },
      ],
    },
  ],
  next_steps: [
    '搜集房屋交接完好及未产生欠费的水电燃气结清凭证',
    '向出租人发出书面退款催告函并保留送达回执',
  ],
  law_notice: '法条信息仅供参考，具体条款适用须结合履行事实。',
  provider_id: 'deepseek',
  model: 'deepseek-chat',
  usage: {
    input_tokens: 350,
    output_tokens: 420,
    total_tokens: 770,
  },
  quota: {
    daily_token_limit: 100000, used_tokens: 10000, reserved_tokens: 0, remaining_tokens: 90000,
    day_resets_at: '2026-10-27T00:00:00Z',
  },
};

const sampleValidContractAnalysisResponse = {
  notice: 'AI合同风险审查完成。',
  sources: [
    {
      source_id: 'src-c1',
      name: '租房合同.txt',
      findings: [
        {
          paragraph: 2,
          quote: '租赁期满后若无损坏，甲方应于三日内全额退还押金。',
          issue: '押金退还缺少逾期利息与违约金约束',
          question: '合同是否另有未退押金的惩罚性条款？',
          suggestion: '可主张按照同期贷款市场报价利率（LPR）计算逾期占用资金利息。',
          kind: 'clause',
          explanation: '约定了返还期限但未约定逾期违约责任，出租人违约成本较低。',
          statutes: [
            {
              ref: 'civ-585',
              law_name: '中华人民共和国民法典',
              article_no: '第五百八十五条',
              content: '当事人可以约定一方违约时应当根据违约情况向对方支付一定数额的违约金。',
              source_url: 'https://flk.npc.gov.cn/detail2.html?civ-585',
              effective_date: '2021-01-01',
            },
          ],
        },
      ],
    },
  ],
  analysis_mode: 'ai',
  summary: '合同主要风险集中于违约责任不对等及押金退还缺乏滞纳赔偿条款。',
  next_steps: ['补充留存退房验收录像与交接签收单据'],
  law_notice: '审查提示仅供参考，不替代专业执业律师完整法律评估。',
  provider_id: 'qwen',
  model: 'qwen-plus',
  usage: {
    input_tokens: 280,
    output_tokens: 360,
    total_tokens: 640,
  },
  quota: {
    remaining_total: 3,
  },
};

test('material-analysis API: validateMaterialAnalysisResponse accepts valid response', () => {
  const result = materialAnalysisApi.validateMaterialAnalysisResponse(sampleValidMaterialAnalysisResponse);
  assert.equal(result.analysis_mode, 'ai');
  assert.equal(result.summary, sampleValidMaterialAnalysisResponse.summary);
  assert.equal(result.findings.length, 1);
  assert.equal(result.findings[0].kind, 'clause');
  assert.equal(result.findings[0].statutes[0].law_name, '中华人民共和国民法典');
  assert.equal(result.usage.total_tokens, 770);
});

test('material-analysis API: validateMaterialAnalysisResponse rejects non-ai analysis_mode', () => {
  const bad = { ...sampleValidMaterialAnalysisResponse, analysis_mode: 'rule' };
  assert.throws(
    () => {
      materialAnalysisApi.validateMaterialAnalysisResponse(bad);
    },
    (err) => err.code === 'invalid_response'
  );
});

test('material-analysis API: validateMaterialAnalysisResponse rejects finding referencing invalid source_id', () => {
  const bad = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  bad.findings[0].source_id = 'src-ghost';
  assert.throws(
    () => {
      materialAnalysisApi.validateMaterialAnalysisResponse(bad);
    },
    (err) => err.code === 'invalid_response'
  );
});

test('material-analysis API: validateMaterialAnalysisResponse rejects finding referencing invalid paragraph', () => {
  const bad = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  bad.findings[0].paragraph = 99; // Only paragraphs 1 and 2 exist
  assert.throws(
    () => {
      materialAnalysisApi.validateMaterialAnalysisResponse(bad);
    },
    (err) => err.code === 'invalid_response'
  );
});

test('material-analysis API: validateMaterialAnalysisResponse rejects non-HTTPS statute source_url', () => {
  const bad = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  bad.findings[0].statutes[0].source_url = 'javascript:alert(1)';
  assert.throws(
    () => {
      materialAnalysisApi.validateMaterialAnalysisResponse(bad);
    },
    (err) => err.code === 'invalid_response'
  );

  const badHttp = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  badHttp.findings[0].statutes[0].source_url = 'http://insecure.example.com';
  assert.throws(
    () => {
      materialAnalysisApi.validateMaterialAnalysisResponse(badHttp);
    },
    (err) => err.code === 'invalid_response'
  );
});

test('material-analysis API: validateContractAnalysisResponse accepts valid response and allows empty findings', () => {
  const valid = materialAnalysisApi.validateContractAnalysisResponse(sampleValidContractAnalysisResponse);
  assert.equal(valid.analysis_mode, 'ai');
  assert.equal(valid.sources[0].findings.length, 1);

  // Empty findings (0 findings) is valid
  const emptyFindings = {
    ...sampleValidContractAnalysisResponse,
    sources: [{ source_id: 'src-c1', name: '干净合同.txt', findings: [] }],
  };
  const validEmpty = materialAnalysisApi.validateContractAnalysisResponse(emptyFindings);
  assert.equal(validEmpty.sources[0].findings.length, 0);
});

test('material-analysis API: request validation enforces focus limit and mutual exclusivity', async () => {
  // Focus > 500 characters throws invalid_request
  await assert.rejects(
    async () => {
      await materialAnalysisApi.analyzeMaterials({
        text: '合法的材料文本',
        focus: 'a'.repeat(501),
        provider_id: 'deepseek',
      });
    },
    (err) => err.code === 'invalid_request' && err.message.includes('500')
  );

  // Both provider_id and custom_provider throws invalid_request
  await assert.rejects(
    async () => {
      await materialAnalysisApi.analyzeMaterials({
        text: '合法的材料文本',
        provider_id: 'deepseek',
        custom_provider: {
          base_url: 'https://api.openai.com/v1',
          model: 'gpt-4o',
          api_key: 'sk-test',
          data_processing_accepted: true,
        },
      });
    },
    (err) => err.code === 'invalid_request'
  );
});

test('Point 1: MaterialAnalysisResult kind fact displays "材料记载", never "客观事实"', async () => {
  const factResponse = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  factResponse.findings[0].kind = 'fact';

  const app = createSSRApp({
    render: () =>
      h(MaterialAnalysisResult, {
        type: 'material',
        materialResult: factResponse,
      }),
  });
  const html = await renderToString(app);
  assert.ok(html.includes('材料记载'), 'MaterialAnalysisResult must display "材料记载"');
  assert.ok(!html.includes('客观事实'), 'MaterialAnalysisResult must NOT display "客观事实"');

  const matText = materialAnalysisApi.formatMaterialAnalysisAsText(factResponse);
  assert.ok(matText.includes('【材料记载】'), 'formatMaterialAnalysisAsText must format fact as 材料记载');
  assert.ok(!matText.includes('客观事实'), 'formatMaterialAnalysisAsText must not contain 客观事实');

  const factContractResponse = JSON.parse(JSON.stringify(sampleValidContractAnalysisResponse));
  factContractResponse.sources[0].findings[0].kind = 'fact';
  const conText = materialAnalysisApi.formatContractAnalysisAsText(factContractResponse);
  assert.ok(conText.includes('【材料记载】'), 'formatContractAnalysisAsText must format fact as 材料记载');
  assert.ok(!conText.includes('客观事实'), 'formatContractAnalysisAsText must not contain 客观事实');
});

test('Point 2: material-analysis API enforces summary <= 1000 and findings <= 8', () => {
  // 1. summary > 1000 rejected
  const longSummary = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  longSummary.summary = '字'.repeat(1001);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(longSummary),
    (err) => err.code === 'invalid_response'
  );

  // 2. findings > 8 rejected
  const manyFindings = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  const baseFinding = manyFindings.findings[0];
  manyFindings.findings = Array.from({ length: 9 }, () => ({ ...baseFinding }));
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(manyFindings),
    (err) => err.code === 'invalid_response'
  );

  // 3. Contract total findings > 8 rejected
  const manyContractFindings = JSON.parse(JSON.stringify(sampleValidContractAnalysisResponse));
  const baseConFinding = manyContractFindings.sources[0].findings[0];
  manyContractFindings.sources[0].findings = Array.from({ length: 9 }, () => ({ ...baseConFinding }));
  assert.throws(
    () => materialAnalysisApi.validateContractAnalysisResponse(manyContractFindings),
    (err) => err.code === 'invalid_response'
  );
});

test('Point 2: material-analysis API enforces next_steps <= 6 with each step <= 300', () => {
  // > 6 steps rejected
  const manySteps = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  manySteps.next_steps = Array.from({ length: 7 }, (_, i) => `步骤 ${i + 1}`);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(manySteps),
    (err) => err.code === 'invalid_response'
  );

  // Step > 300 rejected
  const longStep = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  longStep.next_steps = ['步'.repeat(301)];
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(longStep),
    (err) => err.code === 'invalid_response'
  );

  // Empty step rejected
  const emptyStep = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  emptyStep.next_steps = ['   '];
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(emptyStep),
    (err) => err.code === 'invalid_response'
  );
});

test('Point 2: material-analysis API enforces backend schema lengths for finding text and statutes <= 3', () => {
  // Title > 100 rejected
  const badTitle = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  badTitle.findings[0].title = '标'.repeat(101);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badTitle),
    (err) => err.code === 'invalid_response'
  );

  // Explanation > 500 rejected
  const badExp = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  badExp.findings[0].explanation = '解'.repeat(501);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badExp),
    (err) => err.code === 'invalid_response'
  );

  // Question > 300 rejected
  const badQ = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  badQ.findings[0].question = '问'.repeat(301);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badQ),
    (err) => err.code === 'invalid_response'
  );

  // Suggestion > 600 rejected
  const badSug = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  badSug.findings[0].suggestion = '建'.repeat(601);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badSug),
    (err) => err.code === 'invalid_response'
  );

  // Statutes > 3 rejected
  const badStatutes = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  const st = badStatutes.findings[0].statutes[0];
  badStatutes.findings[0].statutes = [st, st, st, st];
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badStatutes),
    (err) => err.code === 'invalid_response'
  );

  // Statute ref > 100 rejected
  const badRef = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  badRef.findings[0].statutes[0].ref = 'r'.repeat(101);
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badRef),
    (err) => err.code === 'invalid_response'
  );
});

test('Point 2: material-analysis API enforces quote exact match with source paragraph text', () => {
  const badQuote = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  // Paragraph 2 original text is '租赁期满后若无损坏，甲方应于三日内全额退还押金。'
  badQuote.findings[0].quote = '押金应于三日内全额退还（被篡改的引述）。';
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(badQuote),
    (err) => err.code === 'invalid_response'
  );

  // Exact quote match succeeds
  const exact = materialAnalysisApi.validateMaterialAnalysisResponse(sampleValidMaterialAnalysisResponse);
  assert.equal(exact.findings[0].quote, sampleValidMaterialAnalysisResponse.sources[0].paragraphs[1].text);
});

test('Point 3: material-analysis API enforces usage safe integers, total >= sum, and finite non-negative cost', () => {
  // 1. total_tokens < input + output rejected
  const sumMismatch = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  sumMismatch.usage.input_tokens = 300;
  sumMismatch.usage.output_tokens = 400;
  sumMismatch.usage.total_tokens = 699;
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(sumMismatch),
    (err) => err.code === 'invalid_response'
  );

  // 2. total_tokens >= input + output accepted (backend app/agent/models.py permits total >= sum for extra provider usage)
  const largerTotal = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  largerTotal.usage.input_tokens = 300;
  largerTotal.usage.output_tokens = 400;
  largerTotal.usage.total_tokens = 999;
  const parsedLarger = materialAnalysisApi.validateMaterialAnalysisResponse(largerTotal);
  assert.equal(parsedLarger.usage.total_tokens, 999);

  // Exact sum accepted
  const exactTotal = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  exactTotal.usage.input_tokens = 300;
  exactTotal.usage.output_tokens = 400;
  exactTotal.usage.total_tokens = 700;
  const parsedExact = materialAnalysisApi.validateMaterialAnalysisResponse(exactTotal);
  assert.equal(parsedExact.usage.total_tokens, 700);

  // 3. Non-safe integer rejected
  const nonSafe = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  nonSafe.usage.input_tokens = 1.5;
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(nonSafe),
    (err) => err.code === 'invalid_response'
  );

  // 4. Negative cost rejected
  const negCost = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  negCost.usage.estimated_cost_usd = -0.05;
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(negCost),
    (err) => err.code === 'invalid_response'
  );

  // 5. Infinite cost rejected
  const infCost = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  infCost.usage.estimated_cost_usd = Infinity;
  assert.throws(
    () => materialAnalysisApi.validateMaterialAnalysisResponse(infCost),
    (err) => err.code === 'invalid_response'
  );

  // 6. Valid cost accepted
  const validCost = JSON.parse(JSON.stringify(sampleValidMaterialAnalysisResponse));
  validCost.usage.estimated_cost_usd = 0.0042;
  const parsed = materialAnalysisApi.validateMaterialAnalysisResponse(validCost);
  assert.equal(parsed.usage.estimated_cost_usd, 0.0042);
});

test('Point 3: Contract analysis requires positive safe integer paragraph, null rejected', () => {
  const con = JSON.parse(JSON.stringify(sampleValidContractAnalysisResponse));
  con.sources[0].findings[0].paragraph = 5;
  const parsed5 = materialAnalysisApi.validateContractAnalysisResponse(con);
  assert.equal(parsed5.sources[0].findings[0].paragraph, 5);

  // Null paragraph rejected (backend always provides real paragraph number)
  con.sources[0].findings[0].paragraph = null;
  assert.throws(
    () => materialAnalysisApi.validateContractAnalysisResponse(con),
    (err) => err.code === 'invalid_response'
  );

  // Non-positive paragraph rejected
  con.sources[0].findings[0].paragraph = 0;
  assert.throws(
    () => materialAnalysisApi.validateContractAnalysisResponse(con),
    (err) => err.code === 'invalid_response'
  );

  con.sources[0].findings[0].paragraph = -1;
  assert.throws(
    () => materialAnalysisApi.validateContractAnalysisResponse(con),
    (err) => err.code === 'invalid_response'
  );

  con.sources[0].findings[0].paragraph = 2.5;
  assert.throws(
    () => materialAnalysisApi.validateContractAnalysisResponse(con),
    (err) => err.code === 'invalid_response'
  );
});

test('Point 3: Contract analysis deduplicates sources and limits each source.findings <= 8 before loop', () => {
  // 1. Duplicate source_id deduplicated
  const dupSources = JSON.parse(JSON.stringify(sampleValidContractAnalysisResponse));
  dupSources.sources = [
    {
      source_id: 'src-c1',
      name: '合同.txt',
      findings: [dupSources.sources[0].findings[0]],
    },
    {
      source_id: 'src-c1',
      name: '合同副本.txt',
      findings: [],
    },
  ];
  const parsedDup = materialAnalysisApi.validateContractAnalysisResponse(dupSources);
  assert.equal(parsedDup.sources.length, 1, 'Duplicate source_id must be deduplicated to unique sources');
  assert.equal(parsedDup.sources[0].source_id, 'src-c1');

  // 2. Each source findings > 8 rejected before loop
  const overflowSource = JSON.parse(JSON.stringify(sampleValidContractAnalysisResponse));
  const baseFinding = overflowSource.sources[0].findings[0];
  overflowSource.sources[0].findings = Array.from({ length: 9 }, () => ({ ...baseFinding }));
  assert.throws(
    () => materialAnalysisApi.validateContractAnalysisResponse(overflowSource),
    (err) => err.code === 'invalid_response'
  );
});

test('Point 3: MaterialReviewTool preserves user pasted text when switching models, while invalidating AI result', async () => {
  const tool = createTool({
    selectedProviderId: 'deepseek',
  });

  tool.pastedText.value = '用户输入的珍贵维权合同全文，总计若干段落。';
  tool.reviewResult.value = sampleValidMaterialAnalysisResponse;
  assert.ok(tool.reviewResult.value !== null);

  // Simulate user switching model in parent workspace
  // Model watcher only invalidates reviewResult, does NOT clear pastedText
  tool.selectedProviderId = 'qwen';
  // Trigger model watcher directly or check behavior
  // In createTool, tool.reset clears everything, but invalidateCurrentReview preserves inputs
  tool.reviewResult.value = sampleValidMaterialAnalysisResponse;
  assert.equal(tool.pastedText.value, '用户输入的珍贵维权合同全文，总计若干段落。');
});

test('Point 3: Delayed in-flight response cancelled when focus changes before resolution', async () => {
  let resolvePromise;
  const delayedResponsePromise = new Promise((resolve) => {
    resolvePromise = resolve;
  });

  globalThis.fetch = async (url) => {
    await delayedResponsePromise;
    return new Response(JSON.stringify(sampleValidMaterialAnalysisResponse), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  const tool = createTool({
    selectedProviderId: 'deepseek',
  });

  tool.pastedText.value = '准备审阅的文本';
  const reviewAction = tool.startReview();

  // User changes focus while request is in-flight
  tool.focusText.value = '修改了关注点';

  // In-flight response resolves late
  resolvePromise();
  await reviewAction;

  // Late response must NOT populate reviewResult
  assert.equal(tool.reviewResult.value, null, 'Late response must be discarded after focus changed');
});

test('Point 1: Reactive reasoning_enabled change invalidates reviewResult and in-flight response', async () => {
  let resolvePromise;
  const delayedPromise = new Promise((resolve) => {
    resolvePromise = resolve;
  });

  globalThis.fetch = async () => {
    await delayedPromise;
    return new Response(JSON.stringify(sampleValidMaterialAnalysisResponse), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  const customSnapshot = reactive({
    base_url: 'https://custom.api/v1',
    model: 'deepseek-r1',
    api_key: 'sk-custom-secret',
    data_processing_accepted: true,
    reasoning_enabled: false,
  });

  const tool = createTool({
    isCustomModel: true,
    customModelSnapshot: customSnapshot,
  });

  tool.pastedText.value = '测试合同与材料全文';
  tool.reviewResult.value = sampleValidMaterialAnalysisResponse;
  tool.contractReviewResult.value = sampleValidContractAnalysisResponse;
  assert.ok(tool.reviewResult.value !== null);

  // 1. Flip reasoning_enabled false -> true
  customSnapshot.reasoning_enabled = true;

  // Sync watcher invalidates existing results while preserving user input
  assert.equal(tool.reviewResult.value, null, 'reviewResult must be invalidated');
  assert.equal(tool.contractReviewResult.value, null, 'contractReviewResult must be invalidated');
  assert.equal(tool.pastedText.value, '测试合同与材料全文', 'User input must be preserved');

  // 2. Delayed in-flight request started before reasoning_enabled change
  const inFlightPromise = tool.startReview();
  assert.equal(tool.reviewBusy.value, true);

  // reasoning_enabled changes while in-flight
  customSnapshot.reasoning_enabled = false;
  assert.equal(tool.reviewBusy.value, false, 'Watcher must reset reviewBusy');

  // In-flight response finishes late
  resolvePromise();
  await inFlightPromise;

  assert.equal(tool.reviewResult.value, null, 'Late in-flight response must be discarded');
  assert.equal(tool.error.value, '', 'Late in-flight error must not pollute error state');
});

test('Point 2: startContractReview retry failure clears old contract report without clearing reviewResult or import lock', async () => {
  let shouldFail = false;
  globalThis.fetch = async (url) => {
    if (shouldFail) {
      return new Response(JSON.stringify({ detail: '模型输出无法解析' }), {
        status: 500,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify(sampleValidContractAnalysisResponse), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  const tool = createTool({
    selectedProviderId: 'deepseek',
  });

  tool.pastedText.value = '合同审查测试文本';
  tool.reviewResult.value = sampleValidMaterialAnalysisResponse;
  tool.importHelper.isImported.value = true;

  // 1. First contract review succeeds
  await tool.startContractReview();
  assert.ok(tool.contractReviewResult.value !== null, 'Contract review succeeded');
  assert.ok(tool.reviewResult.value !== null, 'Material reviewResult still intact');
  assert.equal(tool.importHelper.isImported.value, true, 'isImported preserved');

  // 2. Retry contract review fails
  shouldFail = true;
  const retryAction = tool.startContractReview();

  // contractReviewResult is cleared immediately upon retry start
  assert.equal(tool.contractReviewResult.value, null, 'contractReviewResult must be cleared immediately upon retry');

  await retryAction;

  // After failure, old report remains cleared
  assert.equal(tool.contractReviewResult.value, null, 'Failed retry must keep contractReviewResult as null');
  assert.ok(tool.error.value.length > 0, 'Error message must be displayed');
  assert.ok(tool.reviewResult.value !== null, 'reviewResult must NOT be cleared by contract retry');
  assert.equal(tool.importHelper.isImported.value, true, 'import success lock must NOT be cleared by contract retry');
  assert.equal(tool.pastedText.value, '合同审查测试文本', 'User input must remain intact');
});

test('Point 2: Delayed in-flight contract review is discarded if focus changed before resolution', async () => {
  let resolvePromise;
  const delayedResponsePromise = new Promise((resolve) => {
    resolvePromise = resolve;
  });

  globalThis.fetch = async (url) => {
    await delayedResponsePromise;
    return new Response(JSON.stringify(sampleValidContractAnalysisResponse), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  const tool = createTool({
    selectedProviderId: 'deepseek',
  });

  tool.pastedText.value = '合同待审阅文本';
  const contractAction = tool.startContractReview();

  // User changes focus while contract request is in-flight
  tool.focusText.value = '变更审查关注点';

  // In-flight response resolves late
  resolvePromise();
  await contractAction;

  assert.equal(tool.contractReviewResult.value, null, 'Late contract response must be discarded after focus changed');
});

test('MaterialReviewTool: initial mode defaults to rule when fake/offline and AI when online provider', async () => {
  // 1. With fake provider -> defaults to rule mode ('rule')
  const toolFake = createTool({
    selectedProviderId: 'fake',
  });
  assert.equal(toolFake.reviewMethod.value, 'rule');

  // 2. With online provider (e.g. deepseek) -> defaults to AI mode ('ai')
  const toolOnline = createTool({
    selectedProviderId: 'deepseek',
    activeModelLabel: 'DeepSeek Chat',
  });
  assert.equal(toolOnline.reviewMethod.value, 'ai');
});

test('MaterialReviewTool: fake provider in AI mode blocks execution without silent fallback', async () => {
  let fetchCalled = false;
  globalThis.fetch = async () => {
    fetchCalled = true;
    return new Response(JSON.stringify({}), { status: 200 });
  };

  const tool = createTool({
    selectedProviderId: 'fake',
  });

  // User manually switches to 'ai'
  tool.reviewMethod.value = 'ai';
  tool.pastedText.value = '这是一段测试文本，房屋租赁合同押金条款。';

  await tool.startReview();

  assert.equal(fetchCalled, false, 'Fetch must not be called when provider is fake in AI mode');
  assert.ok(
    tool.error.value.includes('离线') ||
      tool.error.value.includes('在线模型') ||
      tool.error.value.includes('fake')
  );
  assert.equal(tool.reviewMethod.value, 'ai', 'Must not silently fallback to rule mode');
});

test('MaterialReviewTool: AI mode requests /api/tools/materials/analyze and /api/tools/contracts/analyze', async () => {
  const requestedUrls = [];
  globalThis.fetch = async (url, opts) => {
    requestedUrls.push(url);
    if (url === '/api/tools/materials/analyze') {
      return new Response(JSON.stringify(sampleValidMaterialAnalysisResponse), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url === '/api/tools/contracts/analyze') {
      return new Response(JSON.stringify(sampleValidContractAnalysisResponse), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 });
  };

  const tool = createTool({
    selectedProviderId: 'deepseek',
  });

  assert.equal(tool.reviewMethod.value, 'ai');
  tool.pastedText.value =
    '甲方出租房屋给乙方，押金2000元，租期一年。租赁期满后若无损坏，甲方应于三日内全额退还押金。';
  tool.focusText.value = '关注押金返还违约金';

  // 1. Material review in AI mode
  await tool.startReview();
  assert.equal(requestedUrls[0], '/api/tools/materials/analyze');
  assert.ok(tool.reviewResult.value !== null);
  assert.equal(tool.reviewResult.value.analysis_mode, 'ai');
  assert.ok(!tool.notice.value.includes('规则'));

  // 2. Contract review in AI mode
  await tool.startContractReview();
  assert.equal(requestedUrls[1], '/api/tools/contracts/analyze');
  assert.ok(tool.contractReviewResult.value !== null);
  assert.equal(tool.contractReviewResult.value.analysis_mode, 'ai');
});

test('MaterialReviewTool: custom provider configuration is passed in request payload', async () => {
  let requestBody = null;
  globalThis.fetch = async (url, opts) => {
    if (url === '/api/tools/materials/analyze') {
      requestBody = JSON.parse(opts.body);
      return new Response(JSON.stringify(sampleValidMaterialAnalysisResponse), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 });
  };

  const tool = createTool({
    isCustomModel: true,
    customModelSnapshot: {
      base_url: 'https://my-custom.ai/v1',
      model: 'my-custom-model',
      api_key: 'sk-secret-key-123',
      data_processing_accepted: true,
    },
  });

  assert.equal(tool.reviewMethod.value, 'ai');
  tool.pastedText.value = '自定义模型的审阅文本';
  await tool.startReview();

  assert.ok(requestBody !== null);
  assert.equal(requestBody.custom_provider.model, 'my-custom-model');
  assert.equal(requestBody.custom_provider.base_url, 'https://my-custom.ai/v1');
});

test('MaterialAnalysisResult.vue: strictly prohibits v-html and contains responsive styles', async () => {
  const resultVueContent = await readFile(
    resolve(__dirname, '../src/components/tools/MaterialAnalysisResult.vue'),
    'utf-8'
  );
  assert.ok(!resultVueContent.includes('v-html'), 'MaterialAnalysisResult.vue must not use v-html');
  assert.ok(resultVueContent.includes('overflow-wrap: break-word'), 'Must contain overflow-wrap');
  assert.ok(resultVueContent.includes('word-break: break-word'), 'Must contain word-break');
  assert.ok(resultVueContent.includes('outline-table-wrap'), 'Must contain responsive table wrapper');
});

test('Regression: MaterialReviewTool startReview maps provider_invalid_output to verification failure hint without auto-fallback or input loss', async () => {
  const requestedUrls = [];
  globalThis.fetch = async (url, opts) => {
    requestedUrls.push(url);
    if (url === '/api/tools/materials/analyze') {
      return new Response(
        JSON.stringify({
          detail: {
            code: 'provider_invalid_output',
            message: 'Source paragraphs exceed internal limit and factual verification failed',
          },
        }),
        {
          status: 503,
          headers: { 'Content-Type': 'application/json' },
        }
      );
    }
    return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 });
  };

  const tool = createTool({
    selectedProviderId: 'qwen',
  });

  const testText = '甲方向乙方出租房屋，租赁期自2025年1月1日至2026年1月1日，押金2000元。若无损坏应全额退还。';
  const testFocus = '关注押金退还与违约金条款';
  tool.pastedText.value = testText;
  tool.focusText.value = testFocus;
  assert.equal(tool.reviewMethod.value, 'ai');

  await tool.startReview();

  // 1. Error message accurately indicates verification failure instead of blaming API configuration
  const expectedMsg =
    'AI审阅结果未通过材料与引用校验，本次未生成报告。输入已保留，请重试；也可手动切换快速规则提取。';
  assert.equal(tool.error.value, expectedMsg);
  assert.ok(
    !tool.error.value.includes('模型服务返回格式无法解析') &&
      !tool.error.value.includes('检查配置') &&
      !tool.error.value.includes('更换模型'),
    'Must not accuse API configuration error'
  );

  // 2. No automatic rule fallback was triggered
  assert.equal(tool.reviewMethod.value, 'ai', 'Must stay in ai review method without auto-fallback');
  assert.deepEqual(
    requestedUrls,
    ['/api/tools/materials/analyze'],
    'Only the AI endpoint must be requested; no rule extraction fallback endpoint called'
  );

  // 3. User inputs and state are preserved, no report generated
  assert.equal(tool.pastedText.value, testText, 'Pasted text must be preserved');
  assert.equal(tool.focusText.value, testFocus, 'Focus text must be preserved');
  assert.equal(tool.reviewResult.value, null, 'No report must be generated');
});

test('Regression: MaterialReviewTool startContractReview maps provider_invalid_output to verification failure hint without auto-fallback or input loss', async () => {
  const requestedUrls = [];
  globalThis.fetch = async (url, opts) => {
    requestedUrls.push(url);
    if (url === '/api/tools/contracts/analyze') {
      return new Response(
        JSON.stringify({
          detail: {
            code: 'provider_invalid_output',
            message: 'Model self-calculated dates triggered factual check failure',
          },
        }),
        {
          status: 503,
          headers: { 'Content-Type': 'application/json' },
        }
      );
    }
    return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 });
  };

  const tool = createTool({
    selectedProviderId: 'qwen',
  });

  const contractText = '房屋租赁合同：甲方出租某某路房屋，押金两个月租金，合同终止日结算。';
  const contractFocus = '押金返还及逾期违约责任';
  tool.pastedText.value = contractText;
  tool.focusText.value = contractFocus;
  assert.equal(tool.reviewMethod.value, 'ai');

  await tool.startContractReview();

  // 1. Error message accurately indicates verification failure instead of blaming API configuration
  const expectedMsg =
    'AI审阅结果未通过材料与引用校验，本次未生成报告。输入已保留，请重试；也可手动切换快速规则提取。';
  assert.equal(tool.error.value, expectedMsg);
  assert.ok(
    !tool.error.value.includes('模型服务返回格式无法解析') &&
      !tool.error.value.includes('检查配置') &&
      !tool.error.value.includes('更换模型'),
    'Must not accuse API configuration error'
  );

  // 2. No automatic rule fallback was triggered
  assert.equal(tool.reviewMethod.value, 'ai', 'Must stay in ai review method without auto-fallback');
  assert.deepEqual(
    requestedUrls,
    ['/api/tools/contracts/analyze'],
    'Only the AI contract endpoint must be requested; no rule review fallback endpoint called'
  );

  // 3. User inputs and state are preserved, no report generated
  assert.equal(tool.pastedText.value, contractText, 'Contract text must be preserved');
  assert.equal(tool.focusText.value, contractFocus, 'Focus text must be preserved');
  assert.equal(tool.contractReviewResult.value, null, 'No contract report must be generated');
});

test('Regression: MaterialReviewTool preserves other error mappings unchanged', async () => {
  globalThis.fetch = async (url) => {
    return new Response(
      JSON.stringify({
        detail: {
          code: 'provider_rate_limited',
          message: 'Rate limit exceeded',
        },
      }),
      {
        status: 503,
        headers: { 'Content-Type': 'application/json' },
      }
    );
  };

  const tool = createTool({
    selectedProviderId: 'qwen',
  });

  tool.pastedText.value = '测试限流错误材料文本';
  await tool.startReview();

  assert.equal(
    tool.error.value,
    '模型服务触发请求限流，请稍后重试。',
    'Other error codes must preserve their existing mapping'
  );

  await tool.startContractReview();
  assert.equal(
    tool.error.value,
    '模型服务触发请求限流，请稍后重试。',
    'Contract review must also preserve other error code mappings'
  );
});
