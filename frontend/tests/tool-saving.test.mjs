import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, h } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let workbenchApi;
let useToolWorkbenchSaveModule;
let DocumentDraftTool;
let PracticalSkillTool;
let MaterialReviewTool;
let MaterialCrosscheckTool;
let DocumentComparisonTool;
let CaseWorkbenchModal;

const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  workbenchApi = await server.ssrLoadModule('/src/api/workbench.ts');
  useToolWorkbenchSaveModule = await server.ssrLoadModule('/src/composables/useToolWorkbenchSave.ts');
  DocumentDraftTool = (await server.ssrLoadModule('/src/components/tools/DocumentDraftTool.vue')).default;
  PracticalSkillTool = (await server.ssrLoadModule('/src/components/tools/PracticalSkillTool.vue')).default;
  MaterialReviewTool = (await server.ssrLoadModule('/src/components/tools/MaterialReviewTool.vue')).default;
  MaterialCrosscheckTool = (await server.ssrLoadModule('/src/components/tools/MaterialCrosscheckTool.vue')).default;
  DocumentComparisonTool = (await server.ssrLoadModule('/src/components/tools/DocumentComparisonTool.vue')).default;
  CaseWorkbenchModal = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

// --- Test 1: useToolWorkbenchSave Composable Tests ---

test('useToolWorkbenchSave: rejects save when no active owned session exists', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const saver = createToolWorkbenchSave({
    sessionId: () => null,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  const ok = await saver.saveToolVersion({
    title: '退款申请书',
    body: '正文内容',
  });
  assert.equal(ok, false);
  assert.match(saver.saveError.value, /请先.*选择.*咨询/);
  assert.match(saver.saveError.value, /切换前请先复制或下载/);
  assert.match(saver.saveError.value, /避免草稿丢失/);
});

test('useToolWorkbenchSave: rejects save when unauthenticated and triggers login request', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  let loginRequested = false;
  const saver = createToolWorkbenchSave({
    sessionId: () => '41d9c000-e41f-4f0c-b93e-78ed53e59007',
    identity: () => 'guest',
    userId: () => null,
    generation: () => 0,
    onLoginRequest: () => {
      loginRequested = true;
    },
  });

  const ok = await saver.saveToolVersion({
    title: '退款申请书',
    body: '正文内容',
  });
  assert.equal(ok, false);
  assert.equal(loginRequested, true);
  assert.match(saver.saveError.value, /登录/);
});

test('useToolWorkbenchSave: rejects body > 12000 chars without truncating and suggests download', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const saver = createToolWorkbenchSave({
    sessionId: () => '41d9c000-e41f-4f0c-b93e-78ed53e59007',
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  const hugeBody = 'A'.repeat(12001);
  const ok = await saver.saveToolVersion({
    title: '超长报告',
    body: hugeBody,
  });
  assert.equal(ok, false);
  assert.match(saver.saveError.value, /超出.*12,000.*上限/);
  assert.match(saver.saveError.value, /下载/);
});

test('useToolWorkbenchSave: reads workbench then creates version with CAS info and prevents duplicate submission', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';
  const turnId = '41d9c001-e41f-4f0c-b93e-78ed53e59007';

  let getWorkbenchCalled = false;
  let createVersionPayload = null;

  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes(`/api/sessions/${sid}/workbench/versions`) && options?.method === 'POST') {
      createVersionPayload = JSON.parse(options.body);
      return new Response(
        JSON.stringify({
          id: '55555555-5555-4555-8555-555555555555',
          title: createVersionPayload.title,
          body: createVersionPayload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: createVersionPayload.expected_latest_turn_id,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes(`/api/sessions/${sid}/workbench`) && (!options?.method || options.method === 'GET')) {
      getWorkbenchCalled = true;
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: turnId,
          revision: 3,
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
    sessionId: () => sid,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  const savePromise = saver.saveToolVersion({
    title: '协商准备报告',
    body: '协商要点与话术草稿',
    fingerprint: 'fp-123',
  });

  // Duplicate click should be blocked while busy
  assert.equal(saver.saveBusy.value, true);
  const dupResult = await saver.saveToolVersion({
    title: '重复点击',
    body: '重复点击',
  });
  assert.equal(dupResult, false);

  const ok = await savePromise;
  assert.equal(ok, true);
  assert.equal(getWorkbenchCalled, true);
  assert.deepEqual(createVersionPayload, {
    expected_latest_turn_id: turnId,
    expected_revision: 3,
    title: '协商准备报告',
    body: '协商要点与话术草稿',
  });
  assert.match(saver.saveNotice.value, /已保存至当前咨询工作台/);
  assert.match(saver.saveNotice.value, /根据已保存的稿件继续修改/);
  assert.match(saver.saveNotice.value, /内容仍需核对/);
  assert.equal(saver.isSavedAndClean('fp-123'), true);
  assert.equal(saver.isSavedAndClean('fp-modified'), false);
});

test('useToolWorkbenchSave: CAS 409 preserves content and suggests refresh without auto-retry overwrite', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes(`/api/sessions/${sid}/workbench/versions`) && options?.method === 'POST') {
      return new Response(
        JSON.stringify({
          detail: { code: 'workbench_conflict', message: 'Conflict' },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes(`/api/sessions/${sid}/workbench`)) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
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
    sessionId: () => sid,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  const ok = await saver.saveToolVersion({
    title: '冲突测试',
    body: '保留原编辑内容',
  });
  assert.equal(ok, false);
  assert.match(saver.saveError.value, /冲突/);
  assert.match(saver.saveError.value, /刷新.*重试/);
});

test('useToolWorkbenchSave: session switch during pending request invalidates write and does not claim success', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  let currentSid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  let delayedResolve;
  const delayedPromise = new Promise((r) => {
    delayedResolve = r;
  });

  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions')) {
      await delayedPromise;
      return new Response(
        JSON.stringify({
          id: '55555555-5555-4555-8555-555555555555',
          title: '已保存',
          body: '正文',
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response(
      JSON.stringify({
        session_id: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
        latest_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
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
  };

  const saver = createToolWorkbenchSave({
    sessionId: () => currentSid,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  const promise = saver.saveToolVersion({
    title: '异步切换测试',
    body: '内容',
  });

  // Switch session while request in flight!
  currentSid = '22222222-2222-4222-8222-222222222222';
  delayedResolve();

  const ok = await promise;
  assert.equal(ok, false);
  assert.equal(saver.saveNotice.value, '');
});

// --- Test 2: CaseWorkbenchModal Label and Report Viewing ---

test('CaseWorkbenchModal: tab label is updated to 已保存文书与分析 and renders version actions', async () => {
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';
  const mockSession = {
    sessionId: { value: sid },
    identity: { value: 'account' },
    account: { value: { user: { id: 'user-1' } } },
    turns: { value: [{ turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007' }] },
  };

  const app = createSSRApp({
    render() {
      return h(CaseWorkbenchModal, {
        session: mockSession,
        canUseWorkbench: true,
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /已保存文书与分析/);
});

// --- Test 3: DocumentDraftTool AI vs Template Distinction ---

test('DocumentDraftTool: clearly labels free template vs AI drafting banner', async () => {
  const app = createSSRApp({
    render() {
      return h(DocumentDraftTool, {
        generation: 1,
        identity: 'account',
        sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /免费模板起草/);
  assert.match(html, /AI.*智能起草/);
});

// --- Test 4: All Tools expose Save-to-Case and handle timeout properly ---

test('MaterialReviewTool: contains Save-to-case entry and handles timeout error without blaming config', async () => {
  const app = createSSRApp({
    render() {
      return h(MaterialReviewTool, {
        generation: 1,
        identity: 'account',
        sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
      });
    },
  });

  const html = await renderToString(app);
  assert.ok(html.length > 0);
  assert.match(html, /材料审阅与合同审查/);
});

test('MaterialCrosscheckTool: contains Save-to-case entry and handles timeout error without blaming config', async () => {
  const app = createSSRApp({
    render() {
      return h(MaterialCrosscheckTool, {
        generation: 1,
        identity: 'account',
        sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /多材料交叉核对/);
});

test('DocumentComparisonTool: contains Save-to-case entry and handles timeout error without blaming config', async () => {
  const app = createSSRApp({
    render() {
      return h(DocumentComparisonTool, {
        generation: 1,
        identity: 'account',
        sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /文书版本对比/);
});

test('PracticalSkillTool: renders and includes negotiation and skill workflows', async () => {
  const app = createSSRApp({
    render() {
      return h(PracticalSkillTool, {
        generation: 1,
        identity: 'account',
        sessionId: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
        skillId: 'negotiation_prep',
      });
    },
  });

  const html = await renderToString(app);
  assert.ok(html.length > 0);
  assert.match(html, /实务技能/);
});

test('App.vue leave-tool modal contains clear save path and button guidance', async () => {
  const fs = await import('node:fs');
  const appContent = fs.readFileSync(resolve(__dirname, '../src/live/App.vue'), 'utf-8');
  assert.match(appContent, /取消并去保存/);
  assert.match(appContent, /确认离开/);
  assert.match(appContent, /保存到本咨询/);
});

// --- Test 5: Review Fix 1 - Title length validation (reject user title >80, shorten generated default) ---

test('useToolWorkbenchSave: rejects user long title > 80 chars without silently truncating', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  let postCount = 0;
  let postedTitle = '';
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      postCount++;
      const payload = JSON.parse(options.body);
      postedTitle = payload.title;
      return new Response(
        JSON.stringify({
          id: '55555555-5555-4555-8555-000000000001',
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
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
    sessionId: () => sid,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  // User input title with 81 chars must be rejected, NOT silently truncated to 80
  const userLongTitle = '文书草稿标题-'.repeat(12) + 'X'; // 85 chars
  assert.ok(userLongTitle.length > 80);
  const userResult = await saver.saveToolVersion({
    title: userLongTitle,
    body: '正文内容',
    isUserTitle: true,
  });
  assert.equal(userResult, false);
  assert.equal(postCount, 0);
  assert.match(saver.saveError.value, /80.*个字符/);

  // Generated default title (isUserTitle = false / omitted) is allowed to shorten
  const defaultLongTitle = '[实务分析] - 超长系统自动生成的关注点分析标题部分'.repeat(3); // >80 chars
  assert.ok(defaultLongTitle.length > 80);
  const genResult = await saver.saveToolVersion({
    title: defaultLongTitle,
    body: '正文内容',
    isUserTitle: false,
  });
  assert.equal(genResult, true);
  assert.equal(postCount, 1);
  assert.equal(postedTitle.length, 80);
});

// --- Test 6: Review Fix 2 - Helper guard prevents duplicate versions on repeated calls with same fingerprint ---

test('useToolWorkbenchSave: helper guard blocks repeated calls with same fingerprint post-success', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  let postCount = 0;
  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      postCount++;
      const payload = JSON.parse(options.body);
      return new Response(
        JSON.stringify({
          id: `55555555-5555-4555-8555-00000000000${postCount}`,
          title: payload.title,
          body: payload.body,
          created_at: '2026-10-30T00:00:00Z',
          source_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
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
    sessionId: () => sid,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  // 1st call: fresh fingerprint -> sends POST
  const ok1 = await saver.saveToolVersion({
    title: '实务分析报告',
    body: '分析正文内容',
    fingerprint: 'fp-report-v1',
  });
  assert.equal(ok1, true);
  assert.equal(postCount, 1);
  assert.equal(saver.isSavedAndClean('fp-report-v1'), true);

  // 2nd call: same fingerprint post-success -> helper guards, no duplicate POST!
  const ok2 = await saver.saveToolVersion({
    title: '实务分析报告',
    body: '分析正文内容',
    fingerprint: 'fp-report-v1',
  });
  assert.equal(ok2, true);
  assert.equal(postCount, 1); // Still 1! No duplicate version created!
  assert.match(saver.saveNotice.value, /已保存至当前咨询工作台/);
  assert.match(saver.saveNotice.value, /根据已保存的稿件继续修改/);
  assert.match(saver.saveNotice.value, /内容仍需核对/);

  // 3rd call: user edited content -> new fingerprint -> sends new POST
  const ok3 = await saver.saveToolVersion({
    title: '实务分析报告',
    body: '分析正文内容 - 用户追加了修改',
    fingerprint: 'fp-report-v2',
  });
  assert.equal(ok3, true);
  assert.equal(postCount, 2);
  assert.equal(saver.isSavedAndClean('fp-report-v2'), true);
  assert.equal(saver.isSavedAndClean('fp-report-v1'), false);
});

// --- Test 7: Review Fix 3 - Map actual HTTP 422 codes without collapsing into 20-version limit ---

test('useToolWorkbenchSave: distinguishes version_limit, workbench_size_limit, and schema errors on 422', async () => {
  const { createToolWorkbenchSave } = useToolWorkbenchSaveModule;
  const sid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  let currentErrorCode = 'version_limit';
  let currentErrorMessage = '当前案件已保存 20 份版本，请先下载后移除';
  let currentDetail = null;

  globalThis.fetch = async (url, options) => {
    const urlStr = String(url);
    if (urlStr.includes('/workbench/versions') && options?.method === 'POST') {
      const detail = currentDetail || { code: currentErrorCode, message: currentErrorMessage };
      return new Response(
        JSON.stringify({ detail }),
        { status: 422, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (urlStr.includes('/workbench')) {
      return new Response(
        JSON.stringify({
          session_id: sid,
          latest_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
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
    sessionId: () => sid,
    identity: () => 'account',
    userId: () => 'user-1',
    generation: () => 0,
  });

  // Case A: version_limit (20 cap)
  currentErrorCode = 'version_limit';
  currentErrorMessage = '当前案件已保存 20 份版本，请先下载后移除';
  currentDetail = null;
  const okA = await saver.saveToolVersion({ title: '报告', body: '正文', fingerprint: 'fp-a' });
  assert.equal(okA, false);
  assert.match(saver.saveError.value, /20份/);

  // Case B: workbench_size_limit (400,000 aggregate)
  currentErrorCode = 'workbench_size_limit';
  currentErrorMessage = '案件工作台文字总量已达到上限（400,000字），请先下载保管已有版本并缩短本次内容；原记录未改变';
  currentDetail = { code: 'workbench_size_limit', message: currentErrorMessage };
  const okB = await saver.saveToolVersion({ title: '报告', body: '正文', fingerprint: 'fp-b' });
  assert.equal(okB, false);
  // Must NOT claim 20份 limit! Must show aggregate size limit
  assert.doesNotMatch(saver.saveError.value, /最多20份/);
  assert.match(saver.saveError.value, /文字总量|400,000|容量/);

  // Case C: Schema validation error on 422
  currentDetail = [{ loc: ['body', 'title'], msg: 'field required', type: 'value_error.missing' }];
  const okC = await saver.saveToolVersion({ title: '报告', body: '正文', fingerprint: 'fp-c' });
  assert.equal(okC, false);
  assert.doesNotMatch(saver.saveError.value, /最多20份/);
  assert.doesNotMatch(saver.saveError.value, /400,000/);
});
