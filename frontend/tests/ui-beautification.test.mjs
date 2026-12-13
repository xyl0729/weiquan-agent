import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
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

// =========================================================================
// 1. Theme Controller (system / light / dark persistence + matchMedia cleanup)
// =========================================================================

test('theme.ts: defaults to light even on dark OS, resolves system/light/dark modes, persists cleanly, reacts to matchMedia and disposes listener', async () => {
  const {
    parseThemeMode,
    readStoredThemeMode,
    resolveTheme,
    createThemeController,
    THEME_STORAGE_KEY,
  } = await server.ssrLoadModule('/src/live/theme.ts');

  assert.equal(parseThemeMode('dark'), 'dark');
  assert.equal(parseThemeMode('light'), 'light');
  assert.equal(parseThemeMode('system'), 'system');
  assert.equal(parseThemeMode('invalid'), 'light');
  assert.equal(parseThemeMode(null), 'light');
  assert.equal(readStoredThemeMode(null), 'light');

  assert.equal(resolveTheme('system', true), 'dark');
  assert.equal(resolveTheme('system', false), 'light');
  assert.equal(resolveTheme('light', true), 'light');
  assert.equal(resolveTheme('dark', false), 'dark');

  const storeMap = new Map();
  const mockStorage = {
    getItem: (k) => (storeMap.has(k) ? storeMap.get(k) : null),
    setItem: (k, v) => { storeMap.set(k, v); },
  };
  const attrs = new Map();
  const mockDoc = {
    documentElement: {
      setAttribute: (k, v) => attrs.set(k, v),
      getAttribute: (k) => attrs.get(k) ?? null,
    },
  };
  // Even when OS prefers dark mode, default unstored theme MUST start in light mode
  let mediaMatches = true;
  const listeners = new Set();
  const mockMatchMedia = () => ({
    get matches() { return mediaMatches; },
    addEventListener: (_type, fn) => listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
  });

  const ctrl = createThemeController({
    storage: mockStorage,
    matchMedia: mockMatchMedia,
    doc: mockDoc,
  });

  assert.equal(ctrl.mode.value, 'light');
  assert.equal(ctrl.resolved.value, 'light');
  assert.equal(attrs.get('data-theme'), 'light');
  assert.equal(listeners.size, 1);

  // Explicit switch to system mode follows OS dark preference and reacts to changes
  ctrl.setMode('system');
  assert.equal(ctrl.mode.value, 'system');
  assert.equal(ctrl.resolved.value, 'dark');
  assert.equal(storeMap.get(THEME_STORAGE_KEY), 'system');
  assert.equal(attrs.get('data-theme'), 'dark');

  mediaMatches = false;
  for (const fn of listeners) fn({ matches: false });
  assert.equal(ctrl.resolved.value, 'light');
  assert.equal(attrs.get('data-theme'), 'light');

  // OS switches back to dark while in system mode
  mediaMatches = true;
  for (const fn of listeners) fn({ matches: true });
  assert.equal(ctrl.resolved.value, 'dark');
  assert.equal(attrs.get('data-theme'), 'dark');

  // Explicit override to light persists to storage
  ctrl.setMode('light');
  assert.equal(ctrl.mode.value, 'light');
  assert.equal(ctrl.resolved.value, 'light');
  assert.equal(storeMap.get(THEME_STORAGE_KEY), 'light');
  assert.equal(attrs.get('data-theme'), 'light');

  // Explicit override to dark
  ctrl.setMode('dark');
  assert.equal(ctrl.resolved.value, 'dark');
  assert.equal(storeMap.get(THEME_STORAGE_KEY), 'dark');
  assert.equal(attrs.get('data-theme'), 'dark');

  // Dispose removes matchMedia listener cleanly (idempotent)
  ctrl.dispose();
  assert.equal(listeners.size, 0);
  ctrl.dispose();
  assert.equal(listeners.size, 0);
});

// =========================================================================
// 2. Safe Keyword Highlighting (0 v-html, regex escaping, multi-term)
// =========================================================================

test('highlight.ts: splitHighlightSegments splits multi-term queries safely without HTML injection', async () => {
  const { splitHighlightSegments } = await server.ssrLoadModule('/src/utils/highlight.ts');

  assert.deepEqual(splitHighlightSegments('押金应当退还', ''), [
    { text: '押金应当退还', match: false },
  ]);

  assert.deepEqual(splitHighlightSegments('房东无故扣除押金，应当全额退还押金。', '押金 退还'), [
    { text: '房东无故扣除', match: false },
    { text: '押金', match: true },
    { text: '，应当全额', match: false },
    { text: '退还', match: true },
    { text: '押金', match: true },
    { text: '。', match: false },
  ]);

  // Regex special chars & HTML-like payload remain plain text segments
  const special = splitHighlightSegments('条款(1)+<script>测试', '(1)+ <script>');
  assert.equal(special.filter((s) => s.match).map((s) => s.text).join('|'), '(1)+|<script>');
  assert.equal(special.map((s) => s.text).join(''), '条款(1)+<script>测试');
});

// =========================================================================
// 3. TimeLimitCard Dynamic Verb & Status Tinting
// =========================================================================

test('timeLimit.ts & TimeLimitCard.vue: derives action verb from label without hardcoding 申请仲裁', async () => {
  const { resolveDeadlineVerb } = await server.ssrLoadModule('/src/utils/timeLimit.ts');
  assert.equal(resolveDeadlineVerb('劳动仲裁时效'), '申请仲裁');
  assert.equal(resolveDeadlineVerb('普通民事诉讼时效'), '提起诉讼');
  assert.equal(resolveDeadlineVerb('行政复议期限'), '申请复议');
  assert.equal(resolveDeadlineVerb('消费投诉期限'), '提交投诉');
  assert.equal(resolveDeadlineVerb('合同撤销权除斥期间'), '行使撤销权');
  assert.equal(resolveDeadlineVerb('异议期间'), '提出异议');
  assert.equal(resolveDeadlineVerb('一般法定保护期限'), '采取法律行动');

  const TimeLimitCard = (await server.ssrLoadModule('/src/components/business/TimeLimitCard.vue')).default;
  const civilHtml = await renderToString(createSSRApp(TimeLimitCard, {
    timeLimit: {
      label: '民事诉讼时效',
      start_date: '2026-01-01',
      deadline: '2029-01-01',
      remaining_days: 700,
      status: 'normal',
      legal_ref: '民法典.第188条',
      reminder: '三年诉讼时效',
    },
  }));
  assert.match(civilHtml, /2029 年 1 月 1 日前提起诉讼/);
  assert.doesNotMatch(civilHtml, /前申请仲裁/);

  const warningHtml = await renderToString(createSSRApp(TimeLimitCard, {
    timeLimit: {
      label: '劳动仲裁时效',
      start_date: '2025-12-01',
      deadline: '2026-12-01',
      remaining_days: 15,
      status: 'normal',
      legal_ref: null,
      reminder: '临近期限',
    },
  }));
  assert.match(warningHtml, /is-warning/);
  assert.match(warningHtml, /前申请仲裁/);
});

// =========================================================================
// 4. UserMessage Timestamp Rendering & PlanDocument Dossier Craft
// =========================================================================

test('UserMessage.vue formats createdAt timestamp cleanly', async () => {
  const UserMessage = (await server.ssrLoadModule('/src/components/business/UserMessage.vue')).default;
  const html = await renderToString(createSSRApp(UserMessage, {
    message: '房东扣了2000元押金',
    createdAt: '2026-06-15T09:30:00Z',
  }));
  assert.match(html, /房东扣了2000元押金/);
  assert.match(html, /class="message-time"/);
  assert.match(html, /\d{2}:\d{2}/);
});

test('PlanDocument.vue renders dossier status, progress bar, step 1 highlight, and citation copy button', async () => {
  const PlanDocument = (await server.ssrLoadModule('/src/components/business/PlanDocument.vue')).default;
  const html = await renderToString(createSSRApp(PlanDocument, {
    turnId: 't-dossier',
    verdict: { status: 'ready', label: '押金应当退还', key_point: '合同无扣减约定' },
    summary: '建议书面催告。',
    evidence: ['租赁合同', '转账凭证'],
    actions: ['发送书面催告函', '准备起诉材料'],
    citations: [{
      ref: '民法典.第577条',
      law_name: '中华人民共和国民法典',
      article_no: '第577条',
      content: '当事人一方不履行合同义务或者履行合同义务不符合约定的，应当承担继续履行、采取补救措施或者赔偿损失等违约责任。',
      effective_date: '2021-01-01',
      source_url: 'https://flk.npc.gov.cn',
      basis_scope: 'case',
    }],
  }));

  assert.match(html, /class="plan-document-box"/);
  assert.match(html, /data-verdict-status="ready"/);
  assert.match(html, /class="evidence-progress"/);
  assert.match(html, /is-first-step/);
  assert.match(html, /复制条文/);
});

// =========================================================================
// 5. Broken CTA Classes, Mobile Drawers, KPI Cards, Print & Dark Tokens Audit
// =========================================================================

test('Package A structural & styling audit across App, Tools, Tokens, Base and Live CSS', async () => {
  const [appVue, practicalVue, liveCss, tokensCss, baseCss, overviewVue, workbenchVue] = await Promise.all([
    readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/tools/PracticalSkillTool.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/live.css', import.meta.url), 'utf8'),
    readFile(new URL('../src/styles/tokens.css', import.meta.url), 'utf8'),
    readFile(new URL('../src/styles/base.css', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/CaseOverviewModal.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/CaseWorkbenchModal.vue', import.meta.url), 'utf8'),
  ]);

  // 1. Broken CTA classes fixed & .live-danger added
  assert.doesNotMatch(practicalVue, /live-button-primary|live-button-danger/);
  assert.match(practicalVue, /class="live-button live-primary start-btn"/);
  assert.match(practicalVue, /class="live-button live-button-sm live-danger confirm-clear-btn"/);
  assert.match(liveCss, /\.live-button\.live-danger\s*\{/);
  assert.match(appVue, /confirmation\.kind === 'delete' \? 'live-danger' : 'live-primary'/);

  // 2. Minimalist Ink-Black light brand scale + pure-neutral charcoal dark mode (zero navy/baby-blue)
  assert.match(tokensCss, /--brand-700:\s*#171717;/);
  assert.match(tokensCss, /--brand-600:\s*#262626;/);
  assert.match(tokensCss, /--brand-50:\s*#f5f5f5;/);
  assert.match(tokensCss, /--color-icon-rail:\s*#f4f4f5;/);
  assert.match(tokensCss, /--weight-bold:\s*700;/);
  assert.match(tokensCss, /--font-serif:\s*"Songti SC"/);
  assert.match(tokensCss, /:root\[data-theme="dark"\]\s*\{/);
  assert.match(tokensCss, /--color-bg:\s*#121212;/);
  assert.match(tokensCss, /--color-primary:\s*#f2f2f2;/);
  assert.match(tokensCss, /--color-primary-text:\s*#121212;/);
  assert.doesNotMatch(tokensCss, /#1e3a5f|#274c77|#6ea8fe|#0f141b/i);

  // 3. UserMessage passes :created-at (never stale :time)
  assert.match(appVue, /:created-at="turn\.created_at"/);
  assert.match(appVue, /:created-at="pendingSentAt"/);
  assert.doesNotMatch(appVue, /<UserMessage[\s\S]*?:time=/);

  // 4. Mobile Drawers & Coarse Touch Targets
  assert.match(appVue, /v-if="drawer === 'history'"[\s\S]*?:drawer="true"/);
  assert.match(appVue, /v-if="drawer === 'details'"[\s\S]*?:drawer="true"/);
  for (const sel of ['.live-quick-btn', '.tool-tab-btn', '.evidence-chip', '.law-copy-btn', '.page-number-btn']) {
    assert.ok(liveCss.includes(sel), `Coarse touch target missing selector: ${sel}`);
  }

  // 5. Print stylesheet & Shimmer skeleton utility
  assert.match(baseCss, /@media print\s*\{/);
  assert.match(baseCss, /@keyframes shimmer\s*\{/);

  // 8. No monospace on Chinese letters in live.css
  const letterBlock = liveCss.slice(liveCss.indexOf('.live-letter-text'), liveCss.indexOf('.live-letter-text') + 300);
  assert.doesNotMatch(letterBlock, /font-family:\s*monospace/);

  // 10. Dead .workbench-tab-btn pruned, Overview KPI filter cards, Workbench clean empty-state CTA
  assert.doesNotMatch(liveCss, /\.workbench-tab-btn\b/);
  assert.match(overviewVue, /class="overview-kpi-grid"/);
  assert.match(workbenchVue, /立即录入第一条证据/);
  assert.match(workbenchVue, /立即记录第一条事件/);
  assert.match(workbenchVue, /立即创建第一条主张/);
  assert.match(workbenchVue, /立即设置第一条提醒/);

  // 12. 3-state theme toggle in App.vue
  assert.match(appVue, /aria-label="界面外观主题"/);
});
