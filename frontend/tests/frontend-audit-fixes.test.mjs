import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, h, markRaw, reactive, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
});

after(async () => {
  await server?.close();
});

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
      state = component.setup(reactive(props), {
        emit: (name, ...args) => events.push([name, ...args]),
        expose: () => {},
      });
    });
  } finally {
    console.warn = warn;
  }
  return state;
}

async function listFilesRecursive(dir) {
  const entries = await readdir(dir, { withFileTypes: true });
  const results = [];
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...await listFilesRecursive(full));
    } else if (/\.(vue|ts|js)$/.test(entry.name)) {
      results.push(full);
    }
  }
  return results;
}

// =========================================================================
// 1. F-P0-2: Tablet (641px-900px) Navigation Dead-End in Tools
// =========================================================================

test('F-P0-2: ToolsWorkspace aligns breakpoints at 900px/901px matching live-icon-rail and renders all mobile group switchers', async () => {
  const workspaceSource = await readFile(new URL('../src/components/tools/ToolsWorkspace.vue', import.meta.url), 'utf8');
  const liveCss = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // live.css hides icon rail and shows mobile-only at <= 900px
  assert.match(liveCss, /@media\s*\(\s*max-width:\s*900px\s*\)\s*\{[^}]*\.live-icon-rail\s*\{[^}]*display:\s*none\s*!important/);
  assert.match(liveCss, /@media\s*\(\s*max-width:\s*900px\s*\)\s*\{[\s\S]*?\.live-mobile-only\s*\{\s*display:\s*inline-flex\s*!important;/);

  // ToolsWorkspace only hides has-no-desktop-tabs at >= 901px (NEVER 641px)
  assert.doesNotMatch(workspaceSource, /@media\s*\(\s*min-width:\s*641px\s*\)/);
  assert.match(workspaceSource, /@media\s*\(\s*min-width:\s*901px\s*\)\s*\{\s*\.tools-tabs-nav\.has-no-desktop-tabs\s*\{\s*display:\s*none;/);

  // ToolsWorkspace enables wrapped/scrollable navbar at <= 900px
  assert.match(workspaceSource, /@media\s*\(\s*max-width:\s*900px\s*\)\s*\{[\s\S]*?\.tools-navbar\s*\{[^}]*height:\s*auto;[\s\S]*?flex-wrap:\s*wrap;[\s\S]*?\.tools-tabs-nav\s*\{[^}]*overflow-x:\s*auto;/);

  // SSR with default activeTool='laws' still renders all 5 mobile group switchers
  const ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  const html = await renderToString(createSSRApp(ToolsWorkspace, {
    activeTool: 'laws',
    generation: 1,
    identity: 'account',
  }));
  for (const label of ['切换到材料分析', '切换到沟通助手', '切换到文书起草', '切换到法规查询', '切换到技能中心']) {
    assert.ok(html.includes(label), `Missing mobile group switcher: ${label}`);
  }
});

// =========================================================================
// 2. F-P1-6: Clock-Skew Quota Polling Loop & 401 Session Expiry
// =========================================================================

test('F-P1-6: quotaResetScheduler clamps >24.8-day delays (<2_147_483_647) without premature refresh', async () => {
  const { createQuotaResetScheduler, MAX_TIMEOUT_DELAY_MS } = await server.ssrLoadModule('/src/live/quotaReset.ts');
  assert.ok(MAX_TIMEOUT_DELAY_MS < 2_147_483_647);

  let currentTime = Date.parse('2026-01-01T00:00:00Z');
  let refreshes = 0;
  const scheduled = [];
  const scheduler = createQuotaResetScheduler({
    refresh: async () => { refreshes++; },
    getDayResetsAt: () => '2026-06-01T00:00:00Z',
    isAccountActive: () => true,
    now: () => currentTime,
    setTimer: (fn, ms) => {
      const handle = { fn, ms, cleared: false };
      scheduled.push(handle);
      return handle;
    },
    clearTimer: (handle) => { handle.cleared = true; },
  });

  scheduler.sync('2026-06-01T00:00:00Z');
  assert.equal(scheduled.length, 1);
  assert.ok(scheduled[0].ms < 2_147_483_647, 'delay must stay strictly below 32-bit int max');
  assert.equal(scheduled[0].ms, MAX_TIMEOUT_DELAY_MS);

  // Firing the clamped wakeup while still in the past must reschedule without calling refresh()
  currentTime += MAX_TIMEOUT_DELAY_MS;
  scheduled[0].fn();
  assert.equal(refreshes, 0);
  assert.equal(scheduled.length, 2);
  assert.ok(scheduled[1].ms < 2_147_483_647);
  scheduler.stop();
});

test('F-P1-6: quotaResetScheduler backs off and stops when day_resets_at stays unchanged under clock skew', async () => {
  const { createQuotaResetScheduler } = await server.ssrLoadModule('/src/live/quotaReset.ts');

  const currentTime = Date.parse('2026-11-24T16:05:00Z'); // 5 min ahead of server midnight
  let dayResetsAt = '2026-11-24T16:00:00Z';
  let refreshes = 0;
  const scheduled = [];

  const scheduler = createQuotaResetScheduler({
    refresh: async () => { refreshes++; },
    getDayResetsAt: () => dayResetsAt,
    isAccountActive: () => true,
    now: () => currentTime,
    backoffMs: [5_000, 15_000, 60_000],
    setTimer: (fn, ms) => {
      const handle = { fn, ms, cleared: false };
      scheduled.push(handle);
      return handle;
    },
    clearTimer: (handle) => { handle.cleared = true; },
  });

  scheduler.sync(dayResetsAt);
  assert.equal(scheduled.length, 1);
  assert.equal(scheduled[0].ms, 1_000);

  // Execute initial + 3 backoff retries while server returns unchanged day_resets_at
  const expectedDelays = [1_000, 5_000, 15_000, 60_000];
  for (let i = 0; i < expectedDelays.length; i++) {
    assert.equal(scheduled[i].ms, expectedDelays[i]);
    scheduled[i].fn();
    await Promise.resolve();
    await Promise.resolve();
  }

  // Must have stopped cleanly after bounded retries (4 total calls, no 5th timer)
  assert.equal(refreshes, 4);
  assert.equal(scheduled.length, 4);
  assert.equal(scheduler.getState().exhaustedResetAt, '2026-11-24T16:00:00Z');
  assert.equal(scheduler.getState().hasPendingTimer, false);

  // Re-syncing with the same exhausted day_resets_at must be a no-op
  scheduler.sync(dayResetsAt);
  assert.equal(scheduled.length, 4);

  // Once server advances day_resets_at, scheduler resets cleanly and schedules for next day
  dayResetsAt = '2026-11-25T16:00:00Z';
  scheduler.sync(dayResetsAt);
  assert.equal(scheduled.length, 5);
  assert.equal(scheduler.getState().exhaustedResetAt, null);
  assert.equal(scheduler.getState().unchangedRetries, 0);
  scheduler.stop();
});

test('F-P1-6: refreshQuota 401 transitions account cleanly to guest and preserves unsaved draft across re-login', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  let expired = false;
  let csrfCleared = 0;

  const accountProjection = {
    user: { id: 'u1', email: 'user@example.com', status: 'active' },
    quota: {
      daily_token_limit: 100000,
      used_tokens: 1000,
      reserved_tokens: 0,
      remaining_tokens: 99000,
      day_resets_at: '2026-11-24T16:00:00Z',
    },
  };

  const session = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'account' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    getCurrentAccount: async () => {
      if (expired) throw Object.assign(new Error('Unauthorized'), { status: 401 });
      return accountProjection;
    },
    refreshCsrfToken: async () => {},
    clearCsrfToken: () => { csrfCleared++; },
    listSessions: async () => ({ sessions: [{ session_id: 's1', title: '案件一' }] }),
    loginAccount: async () => accountProjection,
  });

  await session.initialize();
  assert.equal(session.identity.value, 'account');
  assert.equal(session.sessions.value.length, 1);
  session.draft.value = '这是尚未发送的重要维权草稿';

  // Non-401 error does NOT log user out or set sessionExpired
  expired = false;
  const transientSession = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'account' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    getCurrentAccount: async () => {
      if (expired) throw Object.assign(new Error('Service Unavailable'), { status: 503 });
      return accountProjection;
    },
    refreshCsrfToken: async () => {},
    clearCsrfToken: () => {},
    listSessions: async () => ({ sessions: [] }),
  });
  await transientSession.initialize();
  expired = true;
  const transientResult = await transientSession.refreshQuota();
  assert.equal(transientResult, 'error');
  assert.equal(transientSession.identity.value, 'account');
  assert.equal(transientSession.sessionExpired.value, false);

  // 401 transitions account -> guest cleanly without discarding draft
  const expiredResult = await session.refreshQuota();
  assert.equal(expiredResult, 'expired');
  assert.equal(session.identity.value, 'guest');
  assert.equal(session.account.value, null);
  assert.equal(session.quota.value, null);
  assert.equal(session.sessions.value.length, 0);
  assert.equal(session.sessionExpired.value, true);
  assert.ok(csrfCleared >= 1);
  assert.equal(session.draft.value, '这是尚未发送的重要维权草稿', 'unsaved draft must survive 401 session expiry');

  // Re-login preserves draft and clears sessionExpired
  expired = false;
  await session.login('user@example.com', 'password123');
  assert.equal(session.identity.value, 'account');
  assert.equal(session.sessionExpired.value, false);
  assert.equal(session.draft.value, '这是尚未发送的重要维权草稿', 'unsaved draft must survive re-login after expiry');
});

// =========================================================================
// 3. F-P0-4: Export-Review Guardrails, Regexes, Source Text & Clipboard
// =========================================================================

test('F-P0-4: amounts, commitments, missing regexes, communication missing gating, and requested reset', async () => {
  const {
    documentReviewItems,
    needsExportCheck,
    useDocumentExportReview,
    buildCaseSourceText,
  } = await server.ssrLoadModule('/src/composables/useDocumentExportReview.ts');

  // Amounts: false positives eliminated
  const cleanText = [
    '我住在3单元201室。',
    '公元2026年元旦通过圆通快递寄出材料。',
    '千万不要答应对方，我们可以一块去现场查看。',
    '建议通过多元化调解机制处理。',
  ].join('\n');
  assert.deepEqual(documentReviewItems({ title: '说明', body: cleanText }).amounts, []);

  // Amounts: real currency expressions caught
  const moneyLines = [
    '要求退还5万押金。',
    '对方索要3千违约金。',
    '此前已付500块定金。',
    '维修费三百块尚未结清。',
    '合同约定￥1,200.50服务费。',
    '海外订单价值$500。',
    '结算金额USD 100。',
    '按八五折计算费用。',
  ];
  assert.deepEqual(documentReviewItems({ title: '费用清单', body: moneyLines.join('\n') }).amounts, moneyLines);

  // Commitments: expanded legal concessions caught
  const commitmentLines = [
    '我同意退款处理方案。',
    '本人同意扣除部分押金。',
    '双方同意解除租赁合同。',
    '我同意延期至下月支付。',
    '事后本人不再追究对方责任。',
    '愿意出具书面谅解书。',
    '我方决定撤回投诉申请。',
  ];
  assert.deepEqual(documentReviewItems({ title: '协商说明', body: commitmentLines.join('\n') }).commitments, commitmentLines);

  // Missing placeholders: expanded patterns caught without false positives on 【起草方式】
  const placeholderBody = '【起草方式】免费模板\n收件人：【姓名】\n金额：[待填]\n签字：___\n日期：【待填日期】';
  const missingItems = documentReviewItems({ title: '函件', body: placeholderBody }).missing;
  assert.ok(missingItems.includes('【姓名】'));
  assert.ok(missingItems.includes('[待填]'));
  assert.ok(missingItems.includes('___'));
  assert.ok(missingItems.includes('【待填日期】'));
  assert.equal(missingItems.some(m => m.includes('起草方式')), false);

  // Communication mode gates missing placeholders & resets requested on version switch
  assert.equal(needsExportCheck('communication', 'missing', true), true);
  assert.equal(needsExportCheck('communication', 'missing', false), false);

  const versionId = ref('v1');
  const draftBody = ref('请于【待填日期】前回复。');
  const review = useDocumentExportReview(
    () => [versionId.value, draftBody.value],
    () => ({ title: '沟通消息', body: draftBody.value }),
    'communication',
  );
  assert.equal(review.requireConfirmation(), false);
  assert.equal(review.requested.value, 1);

  // Switching version resets requested back to 0 so <details :open="requested > 0"> closes cleanly
  versionId.value = 'v2';
  draftBody.value = '请问明天方便沟通吗？';
  assert.equal(review.requested.value, 0);
  assert.equal(review.confirmed.value, true);

  // Case-level accumulated source text preserves earlier turns on trivial follow-ups
  const accumulated = buildCaseSourceText(
    [
      { user_message: '房东无故扣除押金2000元，租期已满并完成交房。' },
      { user_message: '是' },
    ],
    [{ label: '押金金额', value: '2000元' }],
  );
  assert.ok(accumulated.includes('第1轮陈述：房东无故扣除押金2000元'));
  assert.ok(accumulated.includes('第2轮陈述：是'));
  assert.ok(accumulated.includes('押金金额：2000元'));
});

test('F-P0-4: LetterCard removes dead useToast and shows inline error on clipboard failure; CaseWorkbenchModal surfaces copy error and case sourceText', async () => {
  const letterCardSource = await readFile(new URL('../src/components/business/LetterCard.vue', import.meta.url), 'utf8');
  assert.doesNotMatch(letterCardSource, /useToast/);
  assert.match(letterCardSource, /copyTextToClipboard/);

  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const originalDocument = globalThis.document;
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { clipboard: { writeText: async () => { throw new Error('denied'); } } },
  });
  globalThis.document = undefined;
  try {
    const guide = reactive({
      message: '请问明天何时方便沟通？',
      recipient: '对方',
      channels: ['微信'],
      when_to_send: '今日',
      objective: '确认时间',
      required_before_send: [],
    });
    const card = await setupComponent('/src/components/business/LetterCard.vue', { guide, sourceText: '原始案情陈述' });
    await card.handleCopy();
    assert.match(card.copyError.value, /复制失败/);
    assert.equal(card.copied.value, false);

    // CaseWorkbenchModal: surfaces copyVersionError + caseSourceText in <DocumentExportReview>
    const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
    const session = markRaw(createConsultation({}));
    session.identity.value = 'account';
    session.sessionId.value = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
    session.turns.value = [
      { turn_id: 't1', user_message: '房东拒绝退还3000元押金', response: { turn_id: 't1', case_facts: [{ label: '押金', value: '3000元' }] }, created_at: '' },
      { turn_id: 't2', user_message: '是', response: { turn_id: 't2', case_facts: [{ label: '押金', value: '3000元' }] }, created_at: '' },
    ];
    const workbench = await setupComponent('/src/live/CaseWorkbenchModal.vue', {
      session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false,
    });
    assert.ok(workbench.caseSourceText.value.includes('房东拒绝退还3000元押金'));
    assert.ok(workbench.caseSourceText.value.includes('押金：3000元'));

    const version = {
      id: 'v1',
      title: '沟通消息',
      body: '请问何时退还押金？',
      metadata: { output_format: 'communication', missing_fields: [] },
      source_turn_id: 't2',
      created_at: '2026-11-24T00:00:00Z',
    };
    workbench.workbenchData.value = {
      session_id: session.sessionId.value,
      latest_turn_id: 't2',
      revision: 1,
      evidence: [],
      reminders: [],
      timeline: [],
      claims: [],
      versions: [version],
      updated_at: null,
    };
    await workbench.copyVersionText(version);
    assert.match(workbench.copyVersionError.value, /复制失败/);

    const wbComp = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
    const html = await renderToString(createSSRApp({ ...wbComp, setup: () => workbench }, {
      session, canUseWorkbench: true, initialTab: 'versions', workbenchDisabled: false,
    }));
    assert.ok(html.includes('房东拒绝退还3000元押金'), 'CaseWorkbenchModal must pass case-level sourceText to DocumentExportReview');
    assert.ok(html.includes('复制失败'), 'CaseWorkbenchModal must render visible copy error alert');
  } finally {
    globalThis.document = originalDocument;
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

// =========================================================================
// 4. F-P0-1: Zero Strict-CSP Inline style="..." Attributes in frontend/src
// =========================================================================

test('F-P0-1: zero inline style="..." attributes across frontend/src and ReuseMaterialButton uses live-dialog-actions', async () => {
  const srcRoot = fileURLToPath(new URL('../src', import.meta.url));
  const files = await listFilesRecursive(srcRoot);
  assert.ok(files.length > 20);

  const violations = [];
  for (const file of files) {
    const content = await readFile(file, 'utf8');
    if (/\bstyle="/i.test(content)) {
      violations.push(file);
    }
  }
  assert.deepEqual(violations, [], `Found CSP-violating inline style="..." attributes in: ${violations.join(', ')}`);

  const reuseSource = await readFile(new URL('../src/components/tools/ReuseMaterialButton.vue', import.meta.url), 'utf8');
  assert.doesNotMatch(reuseSource, /live-modal-actions/);
  assert.match(reuseSource, /class="live-dialog-actions"/);
  assert.match(reuseSource, /class="reuse-confirm-text"/);
});

// =========================================================================
// 5. F-P0-5: Gate ?preview=1 Behind import.meta.env.DEV / VITE_ENABLE_PREVIEW
// =========================================================================

test('F-P0-5: main.ts gates ?preview=1 behind DEV or explicit VITE_ENABLE_PREVIEW flag', async () => {
  const mainSource = await readFile(new URL('../src/main.ts', import.meta.url), 'utf8');
  assert.match(mainSource, /import\.meta\.env\.DEV\s*\|\|\s*import\.meta\.env\.VITE_ENABLE_PREVIEW\s*===\s*['"]1['"]/);
});

// =========================================================================
// 6. F-P1-7, F-P1-8, F-P1-10, F-P1-11: Errors, Regex, Resets, IME & A11y
// =========================================================================

test('F-P1-7: http.js uses production network error copy and maps all 4 missing backend error codes; auth.ts prompts empty login password', async () => {
  const http = await server.ssrLoadModule('/src/api/http.js');
  const httpSource = await readFile(new URL('../src/api/http.js', import.meta.url), 'utf8');
  assert.doesNotMatch(httpSource, /无法连接本地服务/);
  assert.match(httpSource, /网络连接异常，请检查网络后重试。/);

  const expected = [
    ['platform_token_quota_exceeded', 429, /平台今日模型额度已用完/, false],
    ['verification_code_invalid', 422, /验证码无效或已过期/, false],
    ['circuit_tripped', 503, /保护暂停/, true],
    ['invalid_provider', 422, /模型服务暂不可用/, false],
  ];
  for (const [code, status, pattern, retryable] of expected) {
    const err = await http.responseError(Response.json({ detail: { code, message: 'SECRET' } }, { status }));
    assert.equal(err.code, code);
    assert.equal(err.retryable, retryable);
    assert.match(err.userMessage, pattern);
    assert.doesNotMatch(err.userMessage, /SECRET/);
  }

  const { createAuthFlow } = await server.ssrLoadModule('/src/live/auth.ts');
  const flow = createAuthFlow({ login: async () => {}, initialize: async () => {} });
  flow.email.value = 'user@example.com';
  flow.password.value = '';
  await flow.submit();
  assert.equal(flow.error.value, '请输入密码。');

  flow.setMode('register');
  flow.email.value = 'user@example.com';
  flow.password.value = 'short';
  await flow.submit({ accepted: true, policy: { version: 'v1', text: 'p' } });
  assert.equal(flow.error.value, '密码需为 8–128 位。');
});

test('F-P1-8: sanitizeExportFilename preserves valid backend .md filenames and rejects traversal', async () => {
  const { sanitizeExportFilename } = await server.ssrLoadModule('/src/composables/useCaseActions.ts');
  assert.equal(sanitizeExportFilename('case_report-2026.md', 'sid-1'), 'case_report-2026.md');
  assert.equal(sanitizeExportFilename('weiquan-case-abc123.md', 'sid-1'), 'weiquan-case-abc123.md');
  assert.equal(sanitizeExportFilename('../../etc/passwd.md', 'sid-1'), 'weiquan-case-sid-1.md');
  assert.equal(sanitizeExportFilename('dir/file.md', 'sid-1'), 'weiquan-case-sid-1.md');
  assert.equal(sanitizeExportFilename('dir\\file.md', 'sid-1'), 'weiquan-case-sid-1.md');
  assert.equal(sanitizeExportFilename('evil.exe', 'sid-1'), 'weiquan-case-sid-1.md');
});

test('F-P1-10: App.vue defers destructive resets after guards, disables workbench header button when locked, and closes all modals on logout', async () => {
  const appSource = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // openSession checks draft/attachments guard BEFORE caseManager.resetFacts / caseActions.resetAll
  const openSessionBlock = appSource.slice(
    appSource.indexOf('async function openSession('),
    appSource.indexOf('async function checkHistory('),
  );
  const draftGuardIdx = openSessionBlock.indexOf('!recoveryNeeded.value && (draft.value.trim() || attachments.value.length)');
  const resetFactsIdx = openSessionBlock.indexOf('caseManager.resetFacts()');
  const resetActionsIdx = openSessionBlock.indexOf('caseActions.resetAll()');
  assert.ok(draftGuardIdx > 0 && resetFactsIdx > draftGuardIdx && resetActionsIdx > draftGuardIdx);

  // requestNew has NO destructive resets before confirmation guard (resets live in performNewCase)
  const requestNewBlock = appSource.slice(
    appSource.indexOf('function requestNew()'),
    appSource.indexOf('async function confirmAction()'),
  );
  assert.doesNotMatch(requestNewBlock, /caseManager\.resetFacts|caseActions\.resetAll|letterDraft\.resetAll/);

  const performNewCaseBlock = appSource.slice(
    appSource.indexOf('function performNewCase()'),
    appSource.indexOf('function requestNew()'),
  );
  assert.match(performNewCaseBlock, /caseManager\.resetFacts\(\)/);
  assert.match(performNewCaseBlock, /caseActions\.resetAll\(\)/);
  assert.match(performNewCaseBlock, /letterDraft\.resetAll\(\)/);

  // logout closes letterModalOpen, modelDialogOpen, and reviewModalOpen
  const logoutStart = appSource.indexOf("if (action.kind === 'logout')");
  const logoutBlock = appSource.slice(
    logoutStart,
    appSource.indexOf('if (ok) {', logoutStart),
  );
  assert.match(logoutBlock, /letterModalOpen\.value\s*=\s*false/);
  assert.match(logoutBlock, /modelDialogOpen\.value\s*=\s*false/);
  assert.match(logoutBlock, /reviewModalOpen\.value\s*=\s*false/);

  // .case-workbench-header-btn binds :disabled="locked"
  assert.match(appSource, /class="[^"]*case-workbench-header-btn[^"]*"[^>]*:disabled="locked"/);
});

test('F-P1-11: Modal Escape ignores IME composition, contrast/focus tokens meet WCAG AA, landmarks and IDs are valid and unique', async () => {
  // 1. Modal IME Escape guard
  const events = [];
  const modal = await setupComponent('/src/live/Modal.vue', { title: '测试对话框', busy: false }, events);
  let prevented = false;
  let stopped = false;

  // IME composing (isComposing: true) must NOT close or preventDefault
  modal.onPanelKeydown({
    key: 'Escape',
    isComposing: true,
    keyCode: 27,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
  });
  assert.equal(events.length, 0);
  assert.equal(prevented, false);
  assert.equal(stopped, false);

  // IME keyCode 229 must NOT close
  modal.onPanelKeydown({
    key: 'Escape',
    isComposing: false,
    keyCode: 229,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
  });
  assert.equal(events.length, 0);
  assert.equal(prevented, false);

  // Non-composing Escape MUST close
  modal.onPanelKeydown({
    key: 'Escape',
    isComposing: false,
    keyCode: 27,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
  });
  assert.deepEqual(events, [['close']]);
  assert.equal(prevented, true);
  assert.equal(stopped, true);

  // 2. Tokens & focus-visible forced-colors fallback
  const tokensCss = await readFile(new URL('../src/styles/tokens.css', import.meta.url), 'utf8');
  const baseCss = await readFile(new URL('../src/styles/base.css', import.meta.url), 'utf8');
  assert.match(tokensCss, /--ink-500:\s*#666666;/);
  assert.match(tokensCss, /--gray-500:\s*#666666;/);
  assert.match(tokensCss, /--focus-ring:[^;]*(?:var\(--brand-600\)|#274c77|#1e3a5f|#262626);/);
  assert.match(baseCss, /:focus-visible\s*\{[^}]*outline:\s*2px solid transparent;/);

  // 3. No nested <main> in ToolsWorkspace, skip link targets #live-main
  const workspaceSource = await readFile(new URL('../src/components/tools/ToolsWorkspace.vue', import.meta.url), 'utf8');
  assert.doesNotMatch(workspaceSource, /<main\b/);
  const appSource = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  assert.match(appSource, /<a\s+href="#live-main"\s+class="live-skip"/);

  // 4. CaseDetails uses <div> (no nested <aside>) and unique IDs across two mounted instances
  const CaseDetails = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const dualHtml = await renderToString(createSSRApp({
    render: () => h('div', [
      h(CaseDetails, { latestResponse: null }),
      h(CaseDetails, { latestResponse: null, hideTitle: true }),
    ]),
  }));
  assert.doesNotMatch(dualHtml, /<aside\b/);
  assert.doesNotMatch(dualHtml, /\bid="case-summary"/);
  assert.doesNotMatch(dualHtml, /\bid="summary-content"/);
  const ids = [...dualHtml.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]);
  assert.ok(ids.length >= 4);
  assert.equal(new Set(ids).size, ids.length, 'Rendered CaseDetails instances must have unique DOM IDs');
});

// =========================================================================
// 7. Integration Contract Parity: reply.citation_refs (cap 20) & confirmed/bound blocks: []
// =========================================================================

test('Contract Parity (Bug 1): validateConsultResponse accepts followup_answer with up to 20 citation_refs and rejects >20', async () => {
  const http = await server.ssrLoadModule('/src/api/http.js');
  const makeCitations = (count) => Array.from({ length: count }, (_, idx) => ({
    ref: `民法典.第${idx + 1}条`,
    law_name: '中华人民共和国民法典',
    article_no: `第${idx + 1}条`,
    content: `法条内容 ${idx + 1}`,
    effective_date: '2021-01-01',
    source_url: 'https://flk.npc.gov.cn/detail.html',
    basis_scope: 'general',
    applicability_notice: '仅作一般参考，须结合具体事实核对。',
  }));
  const makeFollowup = (count) => {
    const citations = makeCitations(count);
    return {
      session_id: '7a4b8202-72f9-4d1c-9756-9da7944ce3b5',
      turn_id: '33333333-3333-4333-8333-333333333333',
      audit_id: '44444444-4444-4444-8444-444444444444',
      status: 'ready',
      turn_kind: 'followup_answer',
      followup_round: 1,
      can_ask_more: true,
      questions: [],
      limitations: ['一般法律信息提示'],
      coverage: null,
      guidance: null,
      verdict: null,
      plan: null,
      reply: {
        text: '根据你补充的情况，建议优先要求书面退款说明。',
        suggested_actions: ['发函要求退款'],
        citation_refs: citations.map(c => c.ref),
        new_case: null,
      },
      citations,
      attachments: [],
      usage: {
        provider: 'fake',
        model: 'fake-model',
        request_id: null,
        input_tokens: 100,
        output_tokens: 50,
        total_tokens: 150,
        estimated_cost_usd: null,
      },
      degraded: false,
      regeneration_available: false,
      provider_error_code: null,
      case_facts: [],
    };
  };

  // 7 citations (typical post-expansion followup) and boundary 20 citations must pass
  const parsed7 = http.validateConsultResponse(makeFollowup(7));
  assert.equal(parsed7.reply.citation_refs.length, 7);
  const parsed20 = http.validateConsultResponse(makeFollowup(20));
  assert.equal(parsed20.reply.citation_refs.length, 20);

  // >20 citations must still be rejected
  assert.throws(() => http.validateConsultResponse(makeFollowup(21)));
});

test('Contract Parity (Bug 3): validateConsultResponse allows general citations and matching reply.citation_refs on fact_collection turns', async () => {
  const http = await server.ssrLoadModule('/src/api/http.js');
  const generalCitations = [
    {
      ref: '民法典.第四百五十八条',
      law_name: '中华人民共和国民法典',
      article_no: '第四百五十八条',
      content: '基于合同关系等产生的占有，有关不动产或者动产的使用、收益、违约责任等，按照合同约定。',
      effective_date: '2021-01-01',
      source_url: 'https://flk.npc.gov.cn/detail.html',
      basis_scope: 'general',
      applicability_notice: '仅作一般法律背景参考，须结合补充事实进一步核对。',
    },
    {
      ref: '民法典.第九百七十二条',
      law_name: '中华人民共和国民法典',
      article_no: '第九百七十二条',
      content: '物业服务人应当按照约定和物业的使用性质，妥善维修、养护、清洁、绿化和经营管理物业服务区域内的业主共有部分。',
      effective_date: '2021-01-01',
      source_url: 'https://flk.npc.gov.cn/detail.html',
      basis_scope: 'general',
      applicability_notice: '仅作一般法律背景参考，须结合补充事实进一步核对。',
    },
  ];

  const makeFactCollection = (overrides = {}) => ({
    session_id: 'bc9f5504-a7b4-4d01-b44e-a8e6f72003cc',
    turn_id: 'dc0d6e54-954d-497c-bd54-94b55c188e86',
    audit_id: '44444444-4444-4444-8444-444444444444',
    status: 'need_more_facts',
    turn_kind: 'fact_collection',
    followup_round: 0,
    can_ask_more: true,
    questions: ['请问争议发生的具体时间和涉及金额是多少？'],
    limitations: ['当前仍缺少关键事实，暂不给出最终结论。'],
    coverage: null,
    guidance: null,
    verdict: null,
    plan: null,
    reply: {
      text: '已收到初步情况，请先补充关键时间和合同约定。',
      suggested_actions: [],
      citation_refs: generalCitations.map((c) => c.ref),
      new_case: null,
    },
    citations: generalCitations,
    attachments: [],
    usage: {
      provider: 'fake',
      model: 'fake-model',
      request_id: null,
      input_tokens: 100,
      output_tokens: 50,
      total_tokens: 150,
      estimated_cost_usd: null,
    },
    degraded: false,
    regeneration_available: false,
    provider_error_code: null,
    case_facts: [],
    ...overrides,
  });

  // Valid fact_collection with general citations + matching reply.citation_refs MUST pass
  const parsed = http.validateConsultResponse(makeFactCollection());
  assert.equal(parsed.turn_kind, 'fact_collection');
  assert.equal(parsed.citations.length, 2);
  assert.deepEqual(parsed.reply.citation_refs, ['民法典.第四百五十八条', '民法典.第九百七十二条']);

  // Valid fact_collection with empty citations and no reply MUST also pass
  const parsedPlain = http.validateConsultResponse(makeFactCollection({ reply: null, citations: [] }));
  assert.equal(parsedPlain.turn_kind, 'fact_collection');

  // case_specific citations MUST still be rejected on fact_collection
  assert.throws(() => http.validateConsultResponse(makeFactCollection({
    citations: [{ ...generalCitations[0], basis_scope: 'case_specific' }],
    reply: { text: '提示', suggested_actions: [], citation_refs: [generalCitations[0].ref], new_case: null },
  })));

  // Mismatched reply.citation_refs MUST still be rejected
  assert.throws(() => http.validateConsultResponse(makeFactCollection({
    reply: { text: '提示', suggested_actions: [], citation_refs: ['民法典.第四百五十八条'], new_case: null },
  })));

  // reply.new_case !== null MUST still be rejected
  assert.throws(() => http.validateConsultResponse(makeFactCollection({
    reply: {
      text: '提示',
      suggested_actions: [],
      citation_refs: generalCitations.map((c) => c.ref),
      new_case: { scenario_id: 'rent_deposit', label: '租房押金' },
    },
  })));

  // Empty questions + empty limitations MUST still be rejected
  assert.throws(() => http.validateConsultResponse(makeFactCollection({
    questions: [],
    limitations: [],
  })));
});

test('Contract Parity (Bug 2): getAttachment allows blocks: [] for confirmed/bound while requiring blocks for review_required', async () => {
  const http = await server.ssrLoadModule('/src/api/http.js');
  const originalFetch = globalThis.fetch;
  const attachmentId = '55555555-5555-4555-8555-555555555555';
  const base = {
    id: attachmentId,
    status: 'confirmed',
    original_name: 'contract.pdf',
    media_type: 'application/pdf',
    size_bytes: 2048,
    page_count: 2,
    extraction_method: 'direct_text',
    blocks: [],
    warnings: [],
    confirmed_text: '已确认的租赁合同全文内容。',
    error_code: null,
  };
  const fetchAttachment = async (payload) => {
    globalThis.fetch = async () => Response.json(payload);
    return http.getAttachment(attachmentId);
  };

  try {
    // confirmed and bound with blocks: [] (deleted OCR draft sidecar) MUST pass
    assert.equal((await fetchAttachment(base)).status, 'confirmed');
    assert.equal((await fetchAttachment({ ...base, status: 'bound' })).status, 'bound');

    // confirmed/bound without extraction metadata or blank confirmed_text MUST fail
    await assert.rejects(() => fetchAttachment({ ...base, extraction_method: null }));
    await assert.rejects(() => fetchAttachment({ ...base, page_count: null }));
    await assert.rejects(() => fetchAttachment({ ...base, media_type: null }));
    await assert.rejects(() => fetchAttachment({ ...base, confirmed_text: '   ' }));

    // review_required with blocks: [] MUST still fail
    await assert.rejects(() => fetchAttachment({ ...base, status: 'review_required', confirmed_text: null, blocks: [] }));

    // review_required with non-empty blocks MUST pass
    const reviewOk = await fetchAttachment({
      ...base,
      status: 'review_required',
      confirmed_text: null,
      blocks: [{ page_number: 1, block_index: 0, text: '租赁合同第一条', confidence: 0.98 }],
    });
    assert.equal(reviewOk.status, 'review_required');
  } finally {
    globalThis.fetch = originalFetch;
  }
});
