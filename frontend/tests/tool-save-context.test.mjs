import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let useToolWorkbenchSaveModule;
let MaterialReviewTool;

const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  useToolWorkbenchSaveModule = await server.ssrLoadModule('/src/composables/useToolWorkbenchSave.ts');
  MaterialReviewTool = (await server.ssrLoadModule('/src/components/tools/MaterialReviewTool.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

function createMaterialTool(props = {}) {
  let exposed = null;
  const app = createSSRApp({
    setup() {
      const result = MaterialReviewTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'user-1',
          sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
          ...props,
        },
        {
          emit: () => {},
          expose: (exp) => {
            exposed = exp;
          },
        }
      );
      exposed = exposed || result;
      return () => null;
    },
  });
  renderToString(app);
  return exposed;
}

// =========================================================================
// PART 1: Context Binding Tests for useToolWorkbenchSave
// =========================================================================

test('useToolWorkbenchSave: context binding - sessionId change with identical fingerprint is not clean and triggers real POST to new session', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  let currentSid = '11111111-1111-4111-8111-111111111111';
  let currentIdent = 'account';
  let currentUserId = 'user-1';
  let currentGen = 0;

  const postedSessions = [];
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      const match = urlStr.match(/\/sessions\/([^/]+)\/workbench\/versions/);
      const targetSid = match ? match[1] : 'unknown';
      postedSessions.push(targetSid);
      const payload = JSON.parse(options.body);
      return new Response(
        JSON.stringify({
          id: `55555555-5555-4555-8555-${String(postedSessions.length).padStart(12, '0')}`,
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: currentSid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };

  const saver = createToolWorkbenchSave({
    sessionId: () => currentSid,
    identity: () => currentIdent,
    userId: () => currentUserId,
    generation: () => currentGen,
  });

  // Step 1: Save in Session A
  const ok1 = await saver.saveToolVersion({
    title: '分析报告',
    body: '正文内容',
    fingerprint: 'shared-fp-1',
  });
  assert.equal(ok1, true);
  assert.deepEqual(postedSessions, ['11111111-1111-4111-8111-111111111111']);
  assert.equal(saver.isSavedAndClean('shared-fp-1'), true);

  // Step 2: Switch to Session B with identical fingerprint
  currentSid = '22222222-2222-4222-8222-222222222222';

  // MUST NOT report clean! Must be false because context changed!
  assert.equal(saver.isSavedAndClean('shared-fp-1'), false, 'Session change must invalidate clean state');

  // Step 3: Next save with same fingerprint MUST NOT be short-circuited; MUST perform real POST to session-BBB
  const ok2 = await saver.saveToolVersion({
    title: '分析报告',
    body: '正文内容',
    fingerprint: 'shared-fp-1',
  });
  assert.equal(ok2, true);
  assert.deepEqual(postedSessions, ['11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'], 'Must POST to session-BBB, not deduplicate');
  assert.equal(saver.isSavedAndClean('shared-fp-1'), true);
});

test('useToolWorkbenchSave: context binding - identity change invalidates clean state and triggers auth rejection', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  let currentSid = '11111111-1111-4111-8111-111111111111';
  let currentIdent = 'account';
  let currentUserId = 'user-1';
  let currentGen = 0;
  let loginRequested = false;

  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      const payload = JSON.parse(options.body);
      return new Response(
        JSON.stringify({
          id: '55555555-5555-4555-8555-000000000001',
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: currentSid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };

  const saver = createToolWorkbenchSave({
    sessionId: () => currentSid,
    identity: () => currentIdent,
    userId: () => currentUserId,
    generation: () => currentGen,
    onLoginRequest: () => {
      loginRequested = true;
    },
  });

  const ok1 = await saver.saveToolVersion({
    title: '报告',
    body: '正文',
    fingerprint: 'fp-ident-1',
  });
  assert.equal(ok1, true);
  assert.equal(saver.isSavedAndClean('fp-ident-1'), true);

  // Switch identity to guest
  currentIdent = 'guest';
  assert.equal(saver.isSavedAndClean('fp-ident-1'), false, 'Identity change must invalidate clean state');

  const ok2 = await saver.saveToolVersion({
    title: '报告',
    body: '正文',
    fingerprint: 'fp-ident-1',
  });
  assert.equal(ok2, false, 'Must reject guest save even if fingerprint was saved under account');
  assert.equal(loginRequested, true);
});

test('useToolWorkbenchSave: context binding - userId change with identical fingerprint invalidates clean state and executes new POST', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  let currentSid = '11111111-1111-4111-8111-111111111111';
  let currentIdent = 'account';
  let currentUserId = 'user-1';
  let currentGen = 0;

  let postCount = 0;
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      postCount++;
      const payload = JSON.parse(options.body);
      return new Response(
        JSON.stringify({
          id: `55555555-5555-4555-8555-${String(postCount).padStart(12, '0')}`,
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: currentSid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };

  const saver = createToolWorkbenchSave({
    sessionId: () => currentSid,
    identity: () => currentIdent,
    userId: () => currentUserId,
    generation: () => currentGen,
  });

  await saver.saveToolVersion({
    title: '报告',
    body: '正文',
    fingerprint: 'fp-user-1',
  });
  assert.equal(postCount, 1);
  assert.equal(saver.isSavedAndClean('fp-user-1'), true);

  // Switch userId to user-2
  currentUserId = 'user-2';
  assert.equal(saver.isSavedAndClean('fp-user-1'), false, 'UserId change must invalidate clean state');

  const ok2 = await saver.saveToolVersion({
    title: '报告',
    body: '正文',
    fingerprint: 'fp-user-1',
  });
  assert.equal(ok2, true);
  assert.equal(postCount, 2, 'Must perform real POST for new userId');
});

test('useToolWorkbenchSave: context binding - generation change with identical fingerprint invalidates clean state and executes new POST', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  let currentSid = '11111111-1111-4111-8111-111111111111';
  let currentIdent = 'account';
  let currentUserId = 'user-1';
  let currentGen = 0;

  let postCount = 0;
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      postCount++;
      const payload = JSON.parse(options.body);
      return new Response(
        JSON.stringify({
          id: `55555555-5555-4555-8555-${String(postCount).padStart(12, '0')}`,
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: currentSid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };

  const saver = createToolWorkbenchSave({
    sessionId: () => currentSid,
    identity: () => currentIdent,
    userId: () => currentUserId,
    generation: () => currentGen,
  });

  await saver.saveToolVersion({
    title: '报告',
    body: '正文',
    fingerprint: 'fp-gen-1',
  });
  assert.equal(postCount, 1);
  assert.equal(saver.isSavedAndClean('fp-gen-1'), true);

  // Switch generation to 1
  currentGen = 1;
  assert.equal(saver.isSavedAndClean('fp-gen-1'), false, 'Generation change must invalidate clean state');

  const ok2 = await saver.saveToolVersion({
    title: '报告',
    body: '正文',
    fingerprint: 'fp-gen-1',
  });
  assert.equal(ok2, true);
  assert.equal(postCount, 2, 'Must perform real POST for new generation');
});

test('useToolWorkbenchSave: context binding - resetSaveState clears saved marker', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const saver = createToolWorkbenchSave({
    sessionId: () => '11111111-1111-4111-8111-111111111111',
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  saver.markSaved('fp-marked');
  assert.equal(saver.isSavedAndClean('fp-marked'), true);

  saver.resetSaveState();
  assert.equal(saver.isSavedAndClean('fp-marked'), false);
});

// =========================================================================
// PART 2: MaterialReviewTool Independent Saved State and Fingerprinting Tests
// =========================================================================

test('MaterialReviewTool: independent fingerprints and saved states for material vs contract reports', async () => {
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  const tool = createMaterialTool({
    sessionId: sid,
    identity: 'account',
    userId: 'user-1',
    generation: 1,
  });

  assert.ok(tool, 'Component instance must be created');

  const mockMaterialResult = {
    analysis_mode: 'ai',
    model: 'qwen-max',
    provider_id: 'qwen',
    notice: '证据梳理提示声明',
    law_notice: '法律参考声明',
    summary: '材料综合分析摘要',
    source_count: 1,
    findings: [],
    next_steps: ['步骤1'],
    evidence_outline: [{ number: 1, source_id: 's1', name: '材料1', description: '押金条' }],
    sources: [{ source_id: 's1', name: '材料1', origin: 'pasted_text', paragraphs: [], hits: [], checks: [] }],
    usage: { input_tokens: 10, output_tokens: 20, total_tokens: 30 },
    quota: null,
  };

  const mockContractResult = {
    analysis_mode: 'ai',
    model: 'qwen-max',
    provider_id: 'qwen',
    notice: '合同风险审查声明',
    law_notice: '法律参考声明',
    summary: '合同风险审查综合分析',
    next_steps: ['步骤2'],
    sources: [{ source_id: 's1', name: '材料1', findings: [] }],
    usage: { input_tokens: 15, output_tokens: 25, total_tokens: 40 },
    quota: null,
  };

  tool.pastedText.value = '押金约定与交接沟通记录：押金2000元，合同到期后退还。';
  tool.reviewResult.value = mockMaterialResult;
  tool.contractReviewResult.value = mockContractResult;

  const savedRequests = [];
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      const payload = JSON.parse(options.body);
      savedRequests.push(payload);
      return new Response(
        JSON.stringify({
          id: `55555555-5555-4555-8555-${String(savedRequests.length).padStart(12, '0')}`,
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: savedRequests.length + 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };

  // Initially: both generated reports are unsaved
  assert.equal(tool.isMaterialSavedClean.value, false, 'Material report must initially be unsaved');
  assert.equal(tool.isContractSavedClean.value, false, 'Contract report must initially be unsaved');
  assert.equal(tool.isDirty.value, true, 'Tool must be dirty while generated reports are unsaved');

  // Action 1: Save ONLY the Material report
  await tool.onSaveToCase('material');
  assert.equal(savedRequests.length, 1, 'Saving material report must perform 1 POST');
  assert.match(savedRequests[0].title, /材料审阅/);
  assert.ok(savedRequests[0].body.includes('证据梳理提示声明'));
  assert.ok(savedRequests[0].body.includes('qwen-max'));

  // State after saving material report:
  // Material report is clean, BUT contract report is STILL UNSAVED!
  assert.equal(tool.isMaterialSavedClean.value, true, 'Material report must now be marked clean');
  assert.equal(tool.isContractSavedClean.value, false, 'Contract report must remain dirty and unsaved');
  assert.equal(tool.isDirty.value, true, 'Tool MUST REMAIN DIRTY because contract report is not yet saved!');

  // Action 2: Save the Contract report
  await tool.onSaveToCase('contract');
  assert.equal(savedRequests.length, 2, 'Saving contract report must perform a REAL second POST!');
  assert.match(savedRequests[1].title, /合同/);
  assert.ok(savedRequests[1].body.includes('合同风险审查声明'));
  assert.ok(savedRequests[1].body.includes('qwen-max'));
  assert.notEqual(savedRequests[0].body, savedRequests[1].body, 'The two saved versions must have distinct content');

  // State after saving both reports:
  assert.equal(tool.isMaterialSavedClean.value, true);
  assert.equal(tool.isContractSavedClean.value, true);
  assert.equal(tool.isDirty.value, false, 'Tool must become clean once ALL current generated reports are saved!');

  // Action 3: Re-generation of material report with new data invalidates its clean state
  tool.reviewResult.value = {
    ...mockMaterialResult,
    summary: '材料重新审阅更新后的摘要内容',
  };

  assert.equal(tool.isMaterialSavedClean.value, false, 'Re-generated report with changed data must become unsaved');
  assert.equal(tool.isContractSavedClean.value, true, 'Contract report clean state must remain untouched');
  assert.equal(tool.isDirty.value, true, 'Tool must become dirty again after re-generation');

  // Save the changed summary first so the following changes isolate next_steps.
  await tool.onSaveToCase('material');
  assert.equal(savedRequests.length, 3);
  assert.equal(tool.isMaterialSavedClean.value, true);
  assert.equal(tool.isContractSavedClean.value, true);

  const materialStep = '补充材料建议：核对原始交接凭证并整理沟通记录。';
  tool.reviewResult.value = { ...tool.reviewResult.value, next_steps: [materialStep] };
  assert.equal(tool.isMaterialSavedClean.value, false, 'Changed material next_steps must invalidate saved state');
  assert.equal(tool.isContractSavedClean.value, true, 'Changing material next_steps must preserve contract saved state');
  assert.equal(tool.isDirty.value, true);
  await tool.onSaveToCase('material');
  assert.equal(savedRequests.length, 4, 'Changed material next_steps must produce a new POST');
  assert.ok(savedRequests[3].body.includes(materialStep), 'New material version must contain the changed next step');
  assert.equal(tool.isMaterialSavedClean.value, true);

  const contractStep = '补充合同建议：逐项核对条款原文及双方沟通记录。';
  tool.contractReviewResult.value = { ...tool.contractReviewResult.value, next_steps: [contractStep] };
  assert.equal(tool.isContractSavedClean.value, false, 'Changed contract next_steps must invalidate saved state');
  assert.equal(tool.isMaterialSavedClean.value, true, 'Changing contract next_steps must preserve material saved state');
  assert.equal(tool.isDirty.value, true);
  await tool.onSaveToCase('contract');
  assert.equal(savedRequests.length, 5, 'Changed contract next_steps must produce a new POST');
  assert.ok(savedRequests[4].body.includes(contractStep), 'New contract version must contain the changed next step');
  assert.equal(tool.isMaterialSavedClean.value, true);
  assert.equal(tool.isContractSavedClean.value, true);
  assert.equal(tool.isDirty.value, false);

  const outlineDescription = '更新后的拟证明事项：核对押金支付及交接沟通。';
  tool.reviewResult.value = {
    ...tool.reviewResult.value,
    evidence_outline: tool.reviewResult.value.evidence_outline.map((item) => ({
      ...item, description: outlineDescription,
    })),
  };
  assert.equal(tool.isMaterialSavedClean.value, false, 'Changed evidence outline description must invalidate saved state');
  assert.equal(tool.isContractSavedClean.value, true);
  assert.equal(tool.isDirty.value, true);
  await tool.onSaveToCase('material');
  assert.equal(savedRequests.length, 6, 'Changed evidence outline description must produce a new POST');
  assert.ok(savedRequests[5].body.includes(outlineDescription));
  assert.equal(tool.isMaterialSavedClean.value, true);

  const outlineTitle = '更新后的证据名称：押金交接往来记录';
  tool.reviewResult.value = {
    ...tool.reviewResult.value,
    evidence_outline: tool.reviewResult.value.evidence_outline.map((item) => ({
      ...item, name: outlineTitle,
    })),
  };
  assert.equal(tool.isMaterialSavedClean.value, false, 'Changed evidence outline title must invalidate saved state');
  assert.equal(tool.isContractSavedClean.value, true);
  assert.equal(tool.isDirty.value, true);
  await tool.onSaveToCase('material');
  assert.equal(savedRequests.length, 7, 'Changed evidence outline title must produce a new POST');
  assert.ok(savedRequests[6].body.includes(outlineTitle));
  assert.ok(savedRequests[6].body.includes(outlineDescription));
  assert.equal(tool.isMaterialSavedClean.value, true);
  assert.equal(tool.isContractSavedClean.value, true);
  assert.equal(tool.isDirty.value, false);
});

test('MaterialReviewTool: preserves generation model name on AI report save instead of current activeModelLabel', async () => {
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  // Component created with activeModelLabel set to DeepSeek (current UI dropdown)
  const tool = createMaterialTool({
    sessionId: sid,
    identity: 'account',
    userId: 'user-1',
    generation: 1,
    activeModelLabel: '平台默认 (DeepSeek)',
    selectedProviderId: 'deepseek',
  });

  // Report was generated earlier by Qwen (model stored in response)
  tool.pastedText.value = '押金合同';
  tool.reviewResult.value = {
    analysis_mode: 'ai',
    model: 'qwen-plus',
    provider_id: 'qwen',
    notice: '证据梳理提示声明',
    law_notice: '法律参考声明',
    summary: '材料综合分析摘要',
    source_count: 1,
    findings: [],
    next_steps: [],
    evidence_outline: [],
    sources: [],
    usage: { input_tokens: 10, output_tokens: 20, total_tokens: 30 },
    quota: null,
  };

  let savedBody = '';
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      const payload = JSON.parse(options.body);
      savedBody = payload.body;
      return new Response(
        JSON.stringify({
          id: '55555555-5555-4555-8555-000000000001',
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '33333333-3333-4333-8333-333333333333',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '33333333-3333-4333-8333-333333333333',
          revision: 1,
          evidence: [],
          reminders: [],
          versions: [],
          timeline: [],
          claims: [],
          updated_at: null,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  };

  await tool.onSaveToCase('material');
  assert.ok(savedBody.includes('qwen-plus'), 'Saved body must record generation model qwen-plus');
  assert.doesNotMatch(savedBody, /【审阅方式】.*DeepSeek/, 'Must not mislabel generation model as current active UI model DeepSeek');
});
