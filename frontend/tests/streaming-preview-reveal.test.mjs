import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp, nextTick, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let api;
let createConsultation;
let revealMod;
const originalFetch = globalThis.fetch;
const fixture = JSON.parse(
  await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8'),
).response;
const emergencyFixture = JSON.parse(
  await readFile(new URL('../src/preview/fixtures/emergency_guidance.json', import.meta.url), 'utf8'),
).response;
const encoder = new TextEncoder();

function streamResponse(text, chunkSize = 11) {
  const bytes = encoder.encode(text);
  return new Response(
    new ReadableStream({
      start(controller) {
        for (let i = 0; i < bytes.length; i += chunkSize) {
          controller.enqueue(bytes.slice(i, i + chunkSize));
        }
        controller.close();
      },
    }),
    { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } },
  );
}

const frame = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

const SAMPLE_PREVIEW = {
  kind: 'deterministic_preview',
  topic_label: '租房押金扣减',
  coverage_mode: 'formal',
  statutes: [
    {
      ref: '住房租赁条例.第十条',
      law_name: '住房租赁条例',
      article_no: '第十条',
      summary: '除住房租赁合同约定的情形以外，出租人无正当理由不得扣减押金。',
      basis_scope: 'case_specific',
    },
  ],
  evidence_directions: [
    '保存租赁合同、补充协议和押金支付凭证',
    '保留入住与退房时的照片、视频及交接记录',
  ],
  notice: '以下为本地法规库已核法条与规则整理的准备方向，完整答复仍在核对生成中。',
};

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  api = await server.ssrLoadModule('/src/api/client.ts');
  createConsultation = (await server.ssrLoadModule('/src/composables/useConsultation.ts')).createConsultation;
  revealMod = await server.ssrLoadModule('/src/composables/useProgressiveReveal.ts');
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

// =========================================================================
// 1. SSE `event: preview` Parsing, Sanitization & AbortController Lifecycle
// =========================================================================

test('consultStream parses deterministic preview event, strips extra fields, and preserves stage/result', async () => {
  const stages = [];
  const previews = [];
  globalThis.fetch = async () =>
    streamResponse(
      frame('stage', { step: 'understand', index: 0, label: '理解你的描述' }) +
        frame('stage', { step: 'compose', index: 4, label: '生成答复' }) +
        frame('preview', {
          ...SAMPLE_PREVIEW,
          direct_reply: 'NEVER_SHOULD_APPEAR',
          extra_unreviewed: 'LEAK',
        }) +
        frame('result', fixture),
    );

  const result = await api.consultStream(
    { message: '房东扣押金' },
    {
      onStage: stage => stages.push(stage),
      onPreview: preview => previews.push(preview),
    },
  );

  assert.equal(result.turn_id, fixture.turn_id);
  assert.deepEqual(stages.map(s => s.step), ['understand', 'compose']);
  assert.equal(previews.length, 1);
  assert.deepEqual(previews[0], SAMPLE_PREVIEW);
  assert.equal('direct_reply' in previews[0], false);
  assert.equal('extra_unreviewed' in previews[0], false);
});

test('consultStream remains backward-compatible when onPreview is omitted or preview JSON is malformed', async () => {
  globalThis.fetch = async () =>
    streamResponse(
      frame('stage', { step: 'understand', index: 0, label: '理解你的描述' }) +
        'event: preview\ndata: {broken-json\n\n' +
        frame('preview', { kind: 'deterministic_preview', coverage_mode: 'emergency_guidance', statutes: [], evidence_directions: ['x'], notice: 'n' }) +
        frame('result', fixture),
    );

  const previews = [];
  const result = await api.consultStream(
    { message: '房东扣押金' },
    { onPreview: preview => previews.push(preview) },
  );
  assert.equal(result.turn_id, fixture.turn_id);
  assert.equal(previews.length, 0);
});

test('parseConsultPreviewEvent enforces bounds, deduplication, and rejects empty or emergency payloads', () => {
  assert.equal(api.parseConsultPreviewEvent(null), null);
  assert.equal(api.parseConsultPreviewEvent({ kind: 'wrong' }), null);
  assert.equal(
    api.parseConsultPreviewEvent({
      kind: 'deterministic_preview',
      coverage_mode: 'formal',
      statutes: [],
      evidence_directions: [],
      notice: '提示',
    }),
    null,
  );
  assert.equal(
    api.parseConsultPreviewEvent({
      ...SAMPLE_PREVIEW,
      coverage_mode: 'emergency_guidance',
    }),
    null,
  );

  const manyStatutes = Array.from({ length: 7 }, (_, i) => ({
    ref: `民法典.第${i + 1}条`,
    law_name: '中华人民共和国民法典',
    article_no: `第${i + 1}条`,
    summary: '条文内容'.repeat(40),
    basis_scope: 'general',
  }));
  const parsed = api.parseConsultPreviewEvent({
    kind: 'deterministic_preview',
    topic_label: '租房押金',
    coverage_mode: 'formal',
    statutes: [...manyStatutes, manyStatutes[0]],
    evidence_directions: ['证据1', '证据1', '证据2', '证据3', '证据4', '证据5', '证据6'],
    notice: '',
  });
  assert.ok(parsed);
  assert.equal(parsed.statutes.length, 4);
  assert.ok(parsed.statutes.every(s => Array.from(s.summary).length <= 120));
  assert.deepEqual(parsed.evidence_directions, ['证据1', '证据2', '证据3', '证据4', '证据5']);
  assert.match(parsed.notice, /本地法规库已核法条/);
});

test('AbortController cancels stream cleanly and prevents late preview delivery', async () => {
  const controller = new AbortController();
  let streamController;
  const previews = [];

  globalThis.fetch = async (_, options) =>
    new Response(
      new ReadableStream({
        start(ctrl) {
          streamController = ctrl;
          options.signal.addEventListener('abort', () => {
            ctrl.error(new DOMException('Aborted', 'AbortError'));
          });
        },
      }),
      { headers: { 'Content-Type': 'text/event-stream' } },
    );

  const pending = api.consultStream(
    { message: '房东扣押金' },
    { signal: controller.signal, onPreview: p => previews.push(p) },
  );
  for (let i = 0; i < 6; i++) await Promise.resolve();
  streamController.enqueue(encoder.encode(frame('preview', SAMPLE_PREVIEW)));
  for (let i = 0; i < 6; i++) await Promise.resolve();
  assert.equal(previews.length, 1);

  controller.abort();
  await assert.rejects(pending, err => err.name === 'AbortError');
});

// =========================================================================
// 2. Consultation Store Lifecycle (preview + freshTurnId cleanup & no replay)
// =========================================================================

test('useConsultation updates preview during wait, sets freshTurnId on live result, and cleans up on cancel/error/openSession', async () => {
  let releaseStream;
  let capturedOptions;
  const state = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }),
    getSession: async id => ({
      session: { session_id: id, title: '历史咨询' },
      turns: [{ turn_id: 'hist-1', user_message: '旧问题', response: fixture, created_at: '2026-01-01T00:00:00Z' }],
    }),
    consultStream: (_body, options) => {
      capturedOptions = options;
      return new Promise((resolve, reject) => {
        releaseStream = { resolve, reject };
        options.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
      });
    },
    clearCsrfToken: () => {},
  });

  await state.initialize();

  // 1. Live send receives preview, then result clears preview and marks freshTurnId
  const sendPromise = state.send('房东不退押金');
  await Promise.resolve();
  capturedOptions.onPreview(SAMPLE_PREVIEW);
  assert.deepEqual(state.preview.value, SAMPLE_PREVIEW);
  assert.equal(state.freshTurnId.value, null);

  releaseStream.resolve(fixture);
  await sendPromise;
  assert.equal(state.preview.value, null);
  assert.equal(state.freshTurnId.value, fixture.turn_id);

  // Marking revealed clears freshTurnId so it will not replay
  state.markTurnRevealed(fixture.turn_id);
  assert.equal(state.freshTurnId.value, null);

  // 2. Opening a historical session clears preview and NEVER sets freshTurnId
  await state.openSession('hist-session');
  assert.equal(state.preview.value, null);
  assert.equal(state.freshTurnId.value, null);
  assert.equal(state.turns.value.length, 1);

  // 3. Cancel during wait immediately clears preview
  const secondSend = state.send('继续补充');
  await Promise.resolve();
  capturedOptions.onPreview(SAMPLE_PREVIEW);
  assert.deepEqual(state.preview.value, SAMPLE_PREVIEW);
  assert.equal(state.cancelSend(), true);
  assert.equal(state.preview.value, null);
  await assert.rejects(secondSend, err => err.name === 'AbortError');
  assert.equal(state.preview.value, null);
  assert.equal(state.freshTurnId.value, null);

  // 4. Error during wait clears preview
  const thirdSend = state.send('再发一次');
  await Promise.resolve();
  capturedOptions.onPreview(SAMPLE_PREVIEW);
  releaseStream.reject(new Error('stream failed'));
  await assert.rejects(thirdSend, /stream failed/);
  assert.equal(state.preview.value, null);
  assert.equal(state.freshTurnId.value, null);
});

// =========================================================================
// 3. Progressive Reveal Composable (rAF, skip, history no-replay, reduced motion, cleanup)
// =========================================================================

test('useProgressiveReveal advances smoothly via rAF, supports skip, and prevents replay', async () => {
  let clock = 1000;
  let nextHandle = 1;
  const frames = new Map();
  const cancelled = [];
  let completedCalls = 0;

  const key = ref('turn-live-1');
  const enabled = ref(true);
  const totalChars = ref(160);

  const reveal = revealMod.useProgressiveReveal({
    key: () => key.value,
    enabled: () => enabled.value,
    totalChars: () => totalChars.value,
    onComplete: () => { completedCalls++; },
    now: () => clock,
    matchMedia: () => ({ matches: false }),
    requestFrame: cb => {
      const id = nextHandle++;
      frames.set(id, cb);
      return id;
    },
    cancelFrame: id => {
      cancelled.push(id);
      frames.delete(id);
    },
  });

  assert.equal(reveal.isRevealing.value, true);
  assert.equal(reveal.state.value, 'revealing');
  assert.equal(reveal.revealedChars.value, revealMod.INITIAL_VISIBLE_CHARS);
  assert.equal(frames.size, 1);

  // Advance 400ms -> revealedChars grows monotonically without completing yet
  clock += 400;
  const [[firstId, firstCb]] = [...frames.entries()];
  frames.delete(firstId);
  firstCb(clock);
  assert.equal(reveal.isRevealing.value, true);
  assert.ok(reveal.revealedChars.value > revealMod.INITIAL_VISIBLE_CHARS);
  assert.ok(reveal.revealedChars.value < 160);
  assert.equal(frames.size, 1);

  // Skip immediately reveals full text and cancels pending rAF
  const pendingId = [...frames.keys()][0];
  reveal.skip();
  assert.equal(reveal.isRevealing.value, false);
  assert.equal(reveal.state.value, 'complete');
  assert.equal(reveal.revealedChars.value, null);
  assert.ok(cancelled.includes(pendingId));
  assert.equal(frames.size, 0);
  assert.equal(completedCalls, 1);

  // Re-toggling enabled for the SAME turn key must NOT replay
  enabled.value = false;
  await nextTick();
  enabled.value = true;
  await nextTick();
  assert.equal(reveal.isRevealing.value, false);
  assert.equal(frames.size, 0);

  reveal.dispose();
});

test('useProgressiveReveal never animates historical turns and respects prefers-reduced-motion', async () => {
  let scheduled = 0;
  let completedCalls = 0;

  // 1. Historical turn (enabled = false)
  const historical = revealMod.useProgressiveReveal({
    key: () => 'turn-history-1',
    enabled: () => false,
    totalChars: () => 200,
    onComplete: () => { completedCalls++; },
    matchMedia: () => ({ matches: false }),
    requestFrame: () => { scheduled++; return scheduled; },
    cancelFrame: () => {},
  });
  assert.equal(historical.isRevealing.value, false);
  assert.equal(historical.revealedChars.value, null);
  assert.equal(scheduled, 0);
  assert.equal(completedCalls, 0);
  historical.dispose();

  // 2. prefers-reduced-motion: reduce -> immediate full display with 0 rAF
  const reduced = revealMod.useProgressiveReveal({
    key: () => 'turn-reduced-1',
    enabled: () => true,
    totalChars: () => 200,
    onComplete: () => { completedCalls++; },
    matchMedia: () => ({ matches: true }),
    requestFrame: () => { scheduled++; return scheduled; },
    cancelFrame: () => {},
  });
  assert.equal(reduced.isRevealing.value, false);
  assert.equal(reduced.revealedChars.value, null);
  assert.equal(scheduled, 0);
  assert.equal(completedCalls, 1);
  reduced.dispose();

  // 3. Dynamic prefers-reduced-motion change mid-reveal finishes immediately and cleans up listener
  let mediaListener = null;
  let removedListener = false;
  let cancelledId = null;
  const dynamic = revealMod.useProgressiveReveal({
    key: () => 'turn-dynamic-1',
    enabled: () => true,
    totalChars: () => 200,
    now: () => 0,
    matchMedia: () => ({
      matches: false,
      addEventListener: (_type, fn) => { mediaListener = fn; },
      removeEventListener: (_type, fn) => { if (fn === mediaListener) removedListener = true; },
    }),
    requestFrame: () => 42,
    cancelFrame: id => { cancelledId = id; },
  });
  assert.equal(dynamic.isRevealing.value, true);
  assert.ok(typeof mediaListener === 'function');
  mediaListener({ matches: true });
  assert.equal(dynamic.isRevealing.value, false);
  assert.equal(cancelledId, 42);
  assert.equal(removedListener, true);
  dynamic.dispose();
});

test('useProgressiveReveal cleans up rAF and media listeners on dispose or session switch', async () => {
  let cancelled = 0;
  let removed = 0;
  const enabled = ref(true);

  const reveal = revealMod.useProgressiveReveal({
    key: () => 'turn-cleanup-1',
    enabled: () => enabled.value,
    totalChars: () => 180,
    now: () => 0,
    matchMedia: () => ({
      matches: false,
      addEventListener: () => {},
      removeEventListener: () => { removed++; },
    }),
    requestFrame: () => 99,
    cancelFrame: () => { cancelled++; },
  });

  assert.equal(reveal.isRevealing.value, true);
  reveal.dispose();
  assert.equal(reveal.isRevealing.value, false);
  assert.equal(cancelled, 1);
  assert.equal(removed, 1);
});

// =========================================================================
// 4. Component Rendering & Accessibility Contracts
// =========================================================================

test('LiveProgress renders WaitingPreviewCard when preview is present and skeleton when absent', async () => {
  const LiveProgress = (await server.ssrLoadModule('/src/live/LiveProgress.vue')).default;

  const htmlWithoutPreview = await renderToString(
    createSSRApp(LiveProgress, {
      stage: { step: 'retrieval', index: 2, label: '检索相关法条' },
      preview: null,
      canCancel: true,
    }),
  );
  assert.ok(htmlWithoutPreview.includes('live-progress-skeleton'));
  assert.equal(htmlWithoutPreview.includes('waiting-preview-card'), false);

  const htmlWithPreview = await renderToString(
    createSSRApp(LiveProgress, {
      stage: { step: 'compose', index: 4, label: '生成答复' },
      preview: SAMPLE_PREVIEW,
      canCancel: true,
    }),
  );
  assert.ok(htmlWithPreview.includes('waiting-preview-card'));
  assert.ok(htmlWithPreview.includes('已核法条与证据准备预览'));
  assert.ok(htmlWithPreview.includes('住房租赁条例'));
  assert.ok(htmlWithPreview.includes('第十条'));
  assert.ok(htmlWithPreview.includes('保存租赁合同、补充协议和押金支付凭证'));
  assert.equal(htmlWithPreview.includes('live-progress-skeleton'), false);

  // Unknown-topic preview (topic_label: null / empty / whitespace) renders cleanly with no empty pill.
  const WaitingPreviewCard = (await server.ssrLoadModule('/src/live/WaitingPreviewCard.vue')).default;
  for (const emptyLabel of [null, '', '   ']) {
    const htmlWithoutTopic = await renderToString(
      createSSRApp(WaitingPreviewCard, {
        preview: {
          ...SAMPLE_PREVIEW,
          topic_label: emptyLabel,
          coverage_mode: 'unverified_guidance',
          statutes: [],
        },
      }),
    );
    assert.ok(htmlWithoutTopic.includes('waiting-preview-card'));
    assert.ok(htmlWithoutTopic.includes('已核法条与证据准备预览'));
    assert.ok(htmlWithoutTopic.includes('保存租赁合同、补充协议和押金支付凭证'));
    assert.equal(htmlWithoutTopic.includes('waiting-preview-topic'), false);
  }
});

test('popstate away from consultation and back to same case clears freshTurnId, skips replay, and leaves 0 pending rAF', async () => {
  const { createUrlStateSync } = await server.ssrLoadModule('/src/live/urlState.ts');

  const caseId = '11111111-1111-4111-8111-111111111111';
  const liveFixture = { ...fixture, session_id: caseId, turn_id: 'turn-popstate-1' };
  let releaseStream;
  const state = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [] }),
    getSession: async id => ({ session: { session_id: id, title: '同案咨询' }, turns: [] }),
    consultStream: () => new Promise((resolve, reject) => { releaseStream = { resolve, reject }; }),
    clearCsrfToken: () => {},
  });
  await state.initialize();

  // Receive a fresh live turn so progressive reveal is active.
  const pendingSend = state.send('房东无故扣押金');
  await Promise.resolve();
  releaseStream.resolve(liveFixture);
  await pendingSend;
  assert.equal(state.freshTurnId.value, liveFixture.turn_id);

  // Set up App.vue's unified consultation view reveal guard + real popstate sync.
  const currentView = ref('consultation');
  const activeTool = ref('laws');
  const stopGuard = revealMod.useConsultationViewRevealGuard(
    () => currentView.value,
    () => state.markTurnRevealed(),
  );

  const listeners = new Map();
  const mockWin = {
    location: {
      pathname: '/',
      search: `?case=${caseId}`,
      hash: '',
      href: `http://localhost/?case=${caseId}`,
    },
    history: {
      pushState: () => {},
      replaceState: () => {},
    },
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type, fn) => {
      if (listeners.get(type) === fn) listeners.delete(type);
    },
  };
  const urlSync = createUrlStateSync({ win: mockWin });
  const stopPop = urlSync.start(target => {
    if (target.view === 'tools') {
      currentView.value = 'tools';
      if (target.tool) activeTool.value = target.tool;
    } else {
      currentView.value = 'consultation';
    }
  });

  // Mount initial ResponseDocument reveal while animation is mid-flight.
  let clock = 2000;
  let nextHandle = 1;
  const activeFrames = new Map();
  const cancelledHandles = [];
  let scheduledCount = 0;

  const revealOptions = () => ({
    key: () => liveFixture.turn_id,
    enabled: () => liveFixture.turn_id === state.freshTurnId.value,
    totalChars: () => 240,
    now: () => clock,
    matchMedia: () => ({ matches: false }),
    requestFrame: cb => {
      scheduledCount++;
      const id = nextHandle++;
      activeFrames.set(id, cb);
      return id;
    },
    cancelFrame: id => {
      cancelledHandles.push(id);
      activeFrames.delete(id);
    },
  });

  const firstMountReveal = revealMod.useProgressiveReveal(revealOptions());
  assert.equal(firstMountReveal.isRevealing.value, true);
  assert.equal(activeFrames.size, 1);

  // Advance one animation frame -> still revealing (not skipped, not complete).
  clock += 200;
  const [[firstId, firstCb]] = [...activeFrames.entries()];
  activeFrames.delete(firstId);
  firstCb(clock);
  assert.equal(firstMountReveal.isRevealing.value, true);
  assert.equal(activeFrames.size, 1);
  const inFlightHandle = [...activeFrames.keys()][0];

  // Browser history back (`popstate`) to same-case tools view -> leaves consultation & unmounts ResponseDocument.
  mockWin.location.search = `?view=tools&tool=laws&case=${caseId}`;
  mockWin.location.href = `http://localhost/?view=tools&tool=laws&case=${caseId}`;
  listeners.get('popstate')();
  firstMountReveal.dispose();

  assert.equal(currentView.value, 'tools');
  assert.equal(state.freshTurnId.value, null);
  assert.ok(cancelledHandles.includes(inFlightHandle));
  assert.equal(activeFrames.size, 0);

  // Browser history forward (`popstate`) back to same-case consultation -> remounts ResponseDocument.
  const scheduledBeforeReturn = scheduledCount;
  mockWin.location.search = `?case=${caseId}`;
  mockWin.location.href = `http://localhost/?case=${caseId}`;
  listeners.get('popstate')();
  assert.equal(currentView.value, 'consultation');

  const remountedReveal = revealMod.useProgressiveReveal(revealOptions());
  assert.equal(remountedReveal.isRevealing.value, false);
  assert.equal(remountedReveal.state.value, 'complete');
  assert.equal(remountedReveal.revealedChars.value, null);
  assert.equal(scheduledCount, scheduledBeforeReturn);
  assert.equal(activeFrames.size, 0);

  remountedReveal.dispose();
  stopPop();
  stopGuard();

  // Verify App.vue wires the unified consultation reveal guard across all view transitions including handlePopState.
  const appSource = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  assert.match(appSource, /useConsultationViewRevealGuard\s*\(\s*\(\)\s*=>\s*currentView\.value\s*,\s*\(\)\s*=>\s*session\.markTurnRevealed\(\)\s*,?\s*\)/);
  assert.match(appSource, /async function handlePopState\([\s\S]*?currentView\.value\s*=\s*'tools'/);
});

test('SafeMarkdownText splits tokens cleanly without v-html and ResponseDocument wires skip button & emergency bypass', async () => {
  const SafeMarkdownText = (await server.ssrLoadModule('/src/components/common/SafeMarkdownText.vue')).default;
  const partialHtml = await renderToString(
    createSSRApp(SafeMarkdownText, {
      content: '建议先**书面联系**房东核对押金扣减依据。',
      revealChars: 5,
    }),
  );
  assert.ok(partialHtml.includes('reveal-pending'));
  assert.match(partialHtml, /<strong[^>]*>书面<\/strong>/);
  assert.match(partialHtml, /<strong[^>]*class="reveal-pending"[^>]*aria-hidden="true"[^>]*>联系<\/strong>/);

  const fullHtml = await renderToString(
    createSSRApp(SafeMarkdownText, {
      content: '建议先**书面联系**房东核对押金扣减依据。',
      revealChars: null,
    }),
  );
  assert.equal(fullHtml.includes('reveal-pending'), false);
  assert.match(fullHtml, /<strong[^>]*>书面联系<\/strong>/);

  // Emergency guidance must never render skip button or revealing state
  const ResponseDocument = (await server.ssrLoadModule('/src/live/ResponseDocument.vue')).default;
  const emergencyHtml = await renderToString(
    createSSRApp(ResponseDocument, {
      response: emergencyFixture,
      animateReveal: true,
    }),
  );
  assert.ok(emergencyHtml.includes('data-reveal-state="complete"'));
  assert.equal(emergencyHtml.includes('跳过逐字显现'), false);

  // Verify accessible skip button wiring and full interactive CSS states
  const responseSource = await readFile(new URL('../src/live/ResponseDocument.vue', import.meta.url), 'utf8');
  const liveCss = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');
  assert.match(responseSource, /aria-label="跳过逐字显现，直接显示全文"/);
  assert.match(liveCss, /\.live-reveal-skip-btn:hover:not\(:disabled\)/);
  assert.match(liveCss, /\.live-reveal-skip-btn:active:not\(:disabled\)/);
  assert.match(liveCss, /\.live-reveal-skip-btn:focus-visible/);
  assert.match(liveCss, /\.live-reveal-skip-btn:disabled/);
});
