import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile, readdir, stat } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, nextTick } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __dirname = fileURLToPath(new URL('.', import.meta.url));
const srcRoot = resolve(__dirname, '../src');

let server;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
});

after(async () => {
  await server?.close();
});

async function walkFiles(dir, exts) {
  const out = [];
  const entries = await readdir(dir, { withFileTypes: true });
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...(await walkFiles(full, exts)));
    } else if (!exts || exts.some((ext) => entry.name.endsWith(ext))) {
      out.push(full);
    }
  }
  return out;
}

test('F-P2-14: tokens.css defines unified semantic tokens and styles have zero hardcoded hex colors or inline style attributes', async () => {
  const tokensCss = await readFile(join(srcRoot, 'styles/tokens.css'), 'utf8');
  for (const token of [
    '--color-primary:',
    '--color-danger-text:',
    '--color-danger-soft:',
    '--color-danger-border:',
    '--color-warning-text:',
    '--color-warning-soft:',
    '--color-warning-border:',
    '--color-success-text:',
    '--color-success-soft:',
    '--color-success-border:',
    '--color-info-text:',
    '--color-info-soft:',
    '--color-info-border:',
  ]) {
    assert.ok(tokensCss.includes(token), `tokens.css should define ${token}`);
  }

  const allFiles = await walkFiles(srcRoot, ['.vue', '.css', '.ts', '.js']);
  const hexViolations = [];
  const inlineStyleViolations = [];

  for (const file of allFiles) {
    const content = await readFile(file, 'utf8');
    if (file.endsWith('.vue') && /\bstyle\s*=\s*"/.test(content)) {
      inlineStyleViolations.push(file);
    }
    if (file.endsWith('tokens.css')) continue;
    if (file.endsWith('.css') || file.endsWith('.vue')) {
      const cssOnly = file.endsWith('.css')
        ? content
        : (content.match(/<style[\s\S]*?<\/style>/g) || []).join('\n');
      const hexMatches = cssOnly.match(/#[0-9a-fA-F]{3,8}\b/g);
      if (hexMatches && hexMatches.length > 0) {
        hexViolations.push(`${file}: ${hexMatches.slice(0, 5).join(', ')}`);
      }
    }
  }

  assert.deepEqual(inlineStyleViolations, [], 'strict CSP: zero inline style="..." allowed');
  assert.deepEqual(hexViolations, [], 'all styles outside tokens.css must use semantic var(--...) tokens');
});

test('F-P2-13: urlState parses, builds, and syncs view/tool/case cleanly with popstate cleanup', async () => {
  const { parseUrlState, buildUrlForState, createUrlStateSync } = await server.ssrLoadModule('/src/live/urlState.ts');
  const validUuid = '11111111-1111-4111-8111-111111111111';

  // Clean / lands on Home (consultation, no case, no tool)
  assert.deepEqual(parseUrlState(''), { view: 'consultation', tool: null, caseId: null });
  assert.equal(buildUrlForState({ view: 'consultation', tool: null, caseId: null }, 'https://example.com/'), '/');

  // Tools view + valid tool
  assert.deepEqual(parseUrlState('?view=tools&tool=laws'), { view: 'tools', tool: 'laws', caseId: null });
  assert.equal(
    buildUrlForState({ view: 'tools', tool: 'materials', caseId: null }, 'https://example.com/'),
    '/?view=tools&tool=materials'
  );

  // Invalid tool falls back to laws when view=tools, and malformed case UUID is ignored
  assert.deepEqual(parseUrlState('?view=tools&tool=unknown&case=bad-id'), {
    view: 'tools',
    tool: 'laws',
    caseId: null,
  });

  // Valid case UUID preserved across consultation and tools
  assert.deepEqual(parseUrlState(`?case=${validUuid}`), {
    view: 'consultation',
    tool: null,
    caseId: validUuid,
  });
  assert.equal(
    buildUrlForState({ view: 'consultation', tool: null, caseId: validUuid }, 'https://example.com/'),
    `/?case=${validUuid}`
  );
  assert.equal(
    buildUrlForState({ view: 'tools', tool: 'documents', caseId: validUuid }, 'https://example.com/'),
    `/?view=tools&tool=documents&case=${validUuid}`
  );

  // Sync + popstate lifecycle with mock window
  const historyCalls = [];
  const listeners = new Map();
  const mockWin = {
    location: { href: 'https://example.com/', pathname: '/', search: '', hash: '' },
    history: {
      pushState(state, _title, url) {
        historyCalls.push({ kind: 'push', state, url });
        const parsed = new URL(url, 'https://example.com');
        mockWin.location.href = parsed.href;
        mockWin.location.pathname = parsed.pathname;
        mockWin.location.search = parsed.search;
        mockWin.location.hash = parsed.hash;
      },
      replaceState(state, _title, url) {
        historyCalls.push({ kind: 'replace', state, url });
        const parsed = new URL(url, 'https://example.com');
        mockWin.location.href = parsed.href;
        mockWin.location.pathname = parsed.pathname;
        mockWin.location.search = parsed.search;
        mockWin.location.hash = parsed.hash;
      },
    },
    addEventListener(type, fn) {
      listeners.set(type, fn);
    },
    removeEventListener(type, fn) {
      if (listeners.get(type) === fn) listeners.delete(type);
    },
  };

  const sync = createUrlStateSync({ win: mockWin });
  assert.equal(sync.sync({ view: 'tools', tool: 'laws', caseId: null }, 'push'), true);
  assert.equal(mockWin.location.search, '?view=tools&tool=laws');
  // Duplicate sync is a no-op
  assert.equal(sync.sync({ view: 'tools', tool: 'laws', caseId: null }, 'push'), false);
  assert.equal(historyCalls.length, 1);

  const navigated = [];
  const stop = sync.start((state) => navigated.push(state));
  assert.equal(listeners.has('popstate'), true);

  mockWin.location.search = `?case=${validUuid}`;
  mockWin.location.href = `https://example.com/?case=${validUuid}`;
  listeners.get('popstate')();
  assert.deepEqual(navigated, [{ view: 'consultation', tool: null, caseId: validUuid }]);

  stop();
  assert.equal(listeners.has('popstate'), false);
});

test('F-P0-3: AsyncPanelLoading and AsyncPanelError render cleanly and App/ToolsWorkspace async-split heavy panels', async () => {
  const AsyncPanelLoading = (await server.ssrLoadModule('/src/components/common/AsyncPanelLoading.vue')).default;
  const AsyncPanelError = (await server.ssrLoadModule('/src/components/common/AsyncPanelError.vue')).default;

  const loadingHtml = await renderToString(createSSRApp(AsyncPanelLoading));
  assert.match(loadingHtml, /role="status"/);
  assert.match(loadingHtml, /正在加载模块/);
  assert.doesNotMatch(loadingHtml, /\bstyle="/);

  const errorHtml = await renderToString(createSSRApp(AsyncPanelError));
  assert.match(errorHtml, /role="alert"/);
  assert.match(errorHtml, /模块加载失败/);
  assert.match(errorHtml, /重新加载/);
  assert.doesNotMatch(errorHtml, /\bstyle="/);

  const appSource = await readFile(join(srcRoot, 'live/App.vue'), 'utf8');
  const workspaceSource = await readFile(join(srcRoot, 'components/tools/ToolsWorkspace.vue'), 'utf8');

  for (const asyncName of [
    'ToolsWorkspace',
    'LetterDraftModal',
    'FactsReviewModal',
    'ModelDialog',
    'ActionsRecordModal',
    'CaseWorkbenchModal',
    'CaseOverviewModal',
  ]) {
    assert.match(
      appSource,
      new RegExp(`const\\s+${asyncName}\\s*=\\s*defineAsyncPanel\\(`),
      `App.vue must async-split ${asyncName} with shared boundaries`
    );
  }
  assert.match(
    workspaceSource,
    /const\s+DocumentDraftTool\s*=\s*defineAsyncPanel\(/,
    'ToolsWorkspace.vue must async-split DocumentDraftTool'
  );
  assert.doesNotMatch(
    workspaceSource,
    /import\s+DocumentDraftTool\s+from/,
    'ToolsWorkspace.vue must not eagerly import DocumentDraftTool'
  );
  assert.match(appSource, /:pending-recover-version="pendingRecoverVersion"/);
});

test('F-P2-16: downloadBlob defers URL.revokeObjectURL and no synchronous revokeObjectURL remains in download helpers', async () => {
  const { downloadBlob } = await server.ssrLoadModule('/src/utils/download.ts');

  const revoked = [];
  let clicked = false;
  let appended = false;
  let removed = false;
  const scheduled = [];
  const origWindow = globalThis.window;
  const origSetTimeout = globalThis.setTimeout;

  try {
    const fakeAnchor = {
      href: '',
      download: '',
      parentNode: null,
      click() {
        clicked = true;
      },
    };
    globalThis.window = {
      URL: {
        createObjectURL: () => 'blob:deferred-test',
        revokeObjectURL: (u) => revoked.push(u),
      },
      document: {
        createElement: () => fakeAnchor,
        body: {
          appendChild(el) {
            appended = true;
            el.parentNode = this;
          },
          removeChild(el) {
            removed = true;
            el.parentNode = null;
          },
        },
      },
    };
    globalThis.setTimeout = (fn, ms) => {
      scheduled.push({ fn, ms });
      return 1;
    };

    downloadBlob(new Blob(['hello']), 'test.txt');
    assert.equal(appended, true);
    assert.equal(clicked, true);
    assert.equal(removed, true);
    assert.deepEqual(revoked, [], 'revokeObjectURL must NOT be called synchronously');
    assert.equal(scheduled.length, 1);
    assert.equal(scheduled[0].ms, 1000);

    scheduled[0].fn();
    assert.deepEqual(revoked, ['blob:deferred-test']);
  } finally {
    globalThis.window = origWindow;
    globalThis.setTimeout = origSetTimeout;
  }

  for (const rel of [
    'live/CaseWorkbenchModal.vue',
    'composables/useCaseActions.ts',
    'composables/useCaseWorkbench.ts',
    'composables/useLetterDraft.ts',
    'composables/useWorkbenchTableExport.ts',
  ]) {
    const content = await readFile(join(srcRoot, rel), 'utf8');
    assert.doesNotMatch(content, /revokeObjectURL/, `${rel} should delegate to shared downloadBlob`);
  }
});

test('F-P2-15: attachmentFileError enforces 10MB limit and AttachmentReview emits draft updates without mutating props', async () => {
  const { attachmentFileError, MAX_ATTACHMENT_BYTES } = await server.ssrLoadModule('/src/live/attachments.ts');
  assert.equal(MAX_ATTACHMENT_BYTES, 10 * 1024 * 1024);

  assert.equal(
    attachmentFileError({ name: 'ok.pdf', type: 'application/pdf', size: MAX_ATTACHMENT_BYTES }),
    ''
  );
  assert.match(
    attachmentFileError({ name: 'huge.pdf', type: 'application/pdf', size: MAX_ATTACHMENT_BYTES + 1 }),
    /10MB/
  );
  assert.match(
    attachmentFileError({ name: 'empty.png', type: 'image/png', size: 0 }),
    /为空/
  );

  const reviewSource = await readFile(join(srcRoot, 'live/AttachmentReview.vue'), 'utf8');
  assert.doesNotMatch(reviewSource, /props\.attachment[^\n]*draft_text\s*=/, 'must not mutate props.attachment.draft_text');
  assert.match(reviewSource, /emit\('update:draft-text'/);
  assert.match(reviewSource, /URL\.createObjectURL/);
  assert.match(reviewSource, /onBeforeUnmount/);

  const materialReviewSource = await readFile(join(srcRoot, 'components/tools/MaterialReviewTool.vue'), 'utf8');
  assert.match(materialReviewSource, /pollingErrors/);
  assert.match(materialReviewSource, /手动刷新状态/);
});

test('F-P1-9 & F-P2-17: useConsultation supports cancelSend + regenerateLatest context guard; useCaseManagement lazy-loads facts and cleans debounceTimer', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const { createCaseManager } = await server.ssrLoadModule('/src/composables/useCaseManagement.ts');

  let receivedSignal = null;
  let rejectStream = null;
  let factsCalls = 0;

  const mockClient = {
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken: () => {},
    consultStream: (_payload, opts) => {
      receivedSignal = opts.signal;
      return new Promise((_resolve, reject) => {
        rejectStream = reject;
        opts.signal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    },
    getSessionFacts: async () => {
      factsCalls++;
      return { session_id: 's1', scenario_id: 'sc1', latest_turn_id: 't1', fields: [] };
    },
  };

  const session = createConsultation(mockClient);
  await session.initialize();

  // Streaming cancellation via cancelSend()
  const sendPromise = session.send('房东克扣押金不退');
  assert.ok(receivedSignal, 'consultStream should receive AbortSignal');
  assert.equal(receivedSignal.aborted, false);
  assert.equal(session.cancelSend(), true);
  assert.equal(receivedSignal.aborted, true);
  await assert.rejects(sendPromise, (err) => err?.name === 'AbortError');
  assert.equal(session.busy.value, false);

  // Lazy /facts loading: switching sessionId must NOT eagerly fetch /facts
  const manager = createCaseManager(session, mockClient);
  session.sessionId.value = '11111111-1111-4111-8111-111111111111';
  await nextTick();
  assert.equal(factsCalls, 0, 'switching sessionId must not eagerly call getSessionFacts');
  manager.dispose();

  // Check regenerateTurn timeout & circular re-export removal in http.js
  const httpSource = await readFile(join(srcRoot, 'api/http.js'), 'utf8');
  assert.match(httpSource, /REGENERATE_TIMEOUT_MS\s*=\s*255_000/);
  assert.doesNotMatch(httpSource, /export \* from ['"]\.\/workbench['"]/);
});

test('F-P2-12 & F-P3-18: dead components deleted, shared toolHelpers extracted, and App.vue removes per-render allocations', async () => {
  for (const deleted of [
    'components/business/TrialBanner.vue',
    'components/common/SectionHeader.vue',
    'live/HomeScenarios.vue',
  ]) {
    await assert.rejects(stat(join(srcRoot, deleted)), `${deleted} should be deleted`);
  }

  const { formatToolError, isToolHandleDirty } = await server.ssrLoadModule('/src/utils/toolHelpers.ts');
  assert.match(formatToolError({ name: 'TimeoutError' }, 'fallback'), /请求超时/);
  assert.equal(formatToolError({ code: 'content_review_required', userMessage: '需核对' }, 'fallback'), '需核对');
  assert.equal(isToolHandleDirty({ isDirty: true, reset() {} }), true);
  assert.equal(isToolHandleDirty({ isDirty: () => true, reset() {} }), true);
  assert.equal(isToolHandleDirty({ isDirty: () => false, reset() {} }), false);

  const appSource = await readFile(join(srcRoot, 'live/App.vue'), 'utf8');
  assert.doesNotMatch(appSource, /:time="new Date\(\)\.toISOString\(\)"/);
  assert.doesNotMatch(appSource, /:custom-model-snapshot="customModel\.getSnapshot\(\)"/);
  assert.doesNotMatch(appSource, /\bGitCompare\b/);
});
