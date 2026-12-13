import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, markRaw, nextTick, reactive, ref } from 'vue';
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
    if (typeof args[0] === 'string' && /onBeforeUnmount|onMounted|onUnmounted/.test(args[0])) return;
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

function createMockClassList() {
  const set = new Set();
  return {
    add: (cls) => set.add(cls),
    remove: (cls) => set.delete(cls),
    contains: (cls) => set.has(cls),
    values: () => [...set],
  };
}

class FakeHTMLElement {
  constructor(id = '') {
    this.id = id;
    this.isConnected = true;
    this.hidden = false;
    this.focused = 0;
    this.focusables = [];
    this.initialFocus = null;
    this._onFocus = null;
  }
  focus() {
    this.focused++;
    if (this._onFocus) this._onFocus(this);
  }
  closest() {
    return null;
  }
  getClientRects() {
    return [{ width: 10, height: 10 }];
  }
  contains(node) {
    return node === this || this.focusables.includes(node);
  }
  querySelector(selector) {
    if (selector === '[data-initial-focus]') return this.initialFocus;
    return null;
  }
  querySelectorAll() {
    return this.focusables;
  }
}

async function listFilesRecursive(dir) {
  const entries = await readdir(dir, { withFileTypes: true });
  const results = [];
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...(await listFilesRecursive(full)));
    } else {
      results.push(full);
    }
  }
  return results;
}

// =========================================================================
// 1. Background scroll lock styles & modalStack / Drawer / Sheet behavior
// =========================================================================

test('Bucket 1.1: base.css defines background scroll lock for live-modal-open, drawer-open, and sheet-open', async () => {
  const baseCss = await readFile(new URL('../src/styles/base.css', import.meta.url), 'utf8');
  assert.match(baseCss, /body\.live-modal-open/);
  assert.match(baseCss, /body\.drawer-open/);
  assert.match(baseCss, /body\.sheet-open/);
  assert.match(baseCss, /html:has\(>\s*body\.live-modal-open\)/);
  assert.match(baseCss, /html:has\(>\s*body\.drawer-open\)/);
  assert.match(baseCss, /html:has\(>\s*body\.sheet-open\)/);
  assert.match(
    baseCss,
    /body\.sheet-open\s*\{[^}]*overflow:\s*hidden;[^}]*overscroll-behavior:\s*none;/
  );

  // modalStack adds and removes live-modal-open cleanly across nested layers
  const { modalStack } = await server.ssrLoadModule('/src/live/modalStack.ts');
  const oldDoc = globalThis.document;
  const bodyClassList = createMockClassList();
  const rootEl = { inert: false };
  globalThis.document = {
    getElementById: (id) => (id === 'root' ? rootEl : null),
    body: { classList: bodyClassList },
  };
  try {
    const layer1 = { inert: false };
    const layer2 = { inert: false };
    const release1 = modalStack.add(layer1);
    assert.equal(bodyClassList.contains('live-modal-open'), true);
    assert.equal(rootEl.inert, true);

    const release2 = modalStack.add(layer2);
    assert.equal(bodyClassList.contains('live-modal-open'), true);
    assert.equal(layer1.inert, true);
    assert.equal(layer2.inert, false);

    release2();
    assert.equal(bodyClassList.contains('live-modal-open'), true);
    assert.equal(layer1.inert, false);

    release1();
    assert.equal(bodyClassList.contains('live-modal-open'), false);
    assert.equal(rootEl.inert, false);
  } finally {
    if (oldDoc === undefined) delete globalThis.document;
    else globalThis.document = oldDoc;
  }
});

// =========================================================================
// 2. App.vue unmount dispose vs interactive cancelSend & SkillsCenter guard
// =========================================================================

test('Bucket 1.2a: App.vue onBeforeUnmount invokes session.dispose() with 0 post-unmount account/quota calls, while interactive cancelSend() still refreshes quota', async () => {
  const appSource = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const unmountMatch = appSource.match(/onBeforeUnmount\(\(\) => \{[\s\S]*?\n\}\);/);
  assert.ok(unmountMatch, 'App.vue must define onBeforeUnmount');
  assert.match(unmountMatch[0], /session\.dispose\(\)/);

  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');

  const initialProjection = {
    user: { id: 'u1', email: 'user@example.com', status: 'active' },
    quota: {
      daily_token_limit: 100000,
      used_tokens: 1000,
      reserved_tokens: 0,
      remaining_tokens: 99000,
      day_resets_at: '2026-12-01T00:00:00Z',
    },
  };
  const updatedProjection = {
    ...initialProjection,
    quota: {
      ...initialProjection.quota,
      used_tokens: 2500,
      remaining_tokens: 97500,
    },
  };

  // Case A: Unmount dispose() during active account stream -> aborts stream, 0 account/quota requests, 0 state writeback
  let disposeAccountCalls = 0;
  let disposeSignal = null;
  let resolveLateQuota;
  const disposedSession = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'account', max_message_length: 4000 }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'policy' }),
    getCurrentAccount: async () => {
      disposeAccountCalls++;
      if (disposeAccountCalls === 1) return initialProjection;
      return new Promise((resolve) => {
        resolveLateQuota = () => resolve(updatedProjection);
      });
    },
    refreshCsrfToken: async () => {},
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken: () => {},
    consultStream: (_payload, opts) =>
      new Promise((_resolve, reject) => {
        disposeSignal = opts.signal;
        opts.signal.addEventListener('abort', () => {
          reject(Object.assign(new Error('Aborted'), { name: 'AbortError' }));
        });
      }),
  });

  await disposedSession.initialize();
  assert.equal(disposeAccountCalls, 1);
  assert.equal(disposedSession.quota.value.remaining_tokens, 99000);

  // Also kick off an in-flight refreshQuota before dispose to prove late resolution never writes back
  const lateQuotaPromise = disposedSession.refreshQuota();
  assert.equal(disposeAccountCalls, 2);

  disposedSession.draft.value = '公司拖欠工资两个月';
  const disposedSend = disposedSession.send('公司拖欠工资两个月');
  await Promise.resolve();
  assert.equal(disposedSession.busy.value, true);
  assert.ok(disposeSignal && !disposeSignal.aborted);

  disposedSession.dispose();
  assert.equal(disposeSignal.aborted, true, 'dispose() must abort active SSE stream');
  await assert.rejects(disposedSend, (err) => err?.name === 'AbortError');
  // No additional getCurrentAccount() request triggered by catch(AbortError)
  assert.equal(disposeAccountCalls, 2);

  // Late in-flight refreshQuota resolves after dispose -> must NOT overwrite account/quota
  resolveLateQuota();
  assert.equal(await lateQuotaPromise, 'skipped');
  assert.equal(disposedSession.quota.value.remaining_tokens, 99000);
  // Subsequent refreshQuota after dispose is skipped with 0 network calls
  assert.equal(await disposedSession.refreshQuota(), 'skipped');
  assert.equal(disposeAccountCalls, 2);

  // Case B: Interactive user cancelSend() during active account stream -> aborts stream AND refreshes quota
  let cancelAccountCalls = 0;
  let cancelSignal = null;
  const interactiveSession = createConsultation({
    getRuntimeConfig: async () => ({ identity_mode: 'account', max_message_length: 4000 }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'policy' }),
    getCurrentAccount: async () => {
      cancelAccountCalls++;
      return cancelAccountCalls === 1 ? initialProjection : updatedProjection;
    },
    refreshCsrfToken: async () => {},
    listSessions: async () => ({ sessions: [] }),
    clearCsrfToken: () => {},
    consultStream: (_payload, opts) =>
      new Promise((_resolve, reject) => {
        cancelSignal = opts.signal;
        opts.signal.addEventListener('abort', () => {
          reject(Object.assign(new Error('Aborted'), { name: 'AbortError' }));
        });
      }),
  });

  // Idle cancelSend must remain a safe no-op returning false
  assert.equal(interactiveSession.cancelSend(), false);

  await interactiveSession.initialize();
  assert.equal(cancelAccountCalls, 1);

  interactiveSession.draft.value = '房东无故扣留押金';
  const interactiveSend = interactiveSession.send('房东无故扣留押金');
  await Promise.resolve();
  assert.equal(interactiveSession.busy.value, true);
  assert.ok(cancelSignal && !cancelSignal.aborted);

  assert.equal(interactiveSession.cancelSend(), true);
  assert.equal(cancelSignal.aborted, true);
  assert.equal(interactiveSession.cancelSend(), false);

  await assert.rejects(interactiveSend, (err) => err?.name === 'AbortError');
  assert.equal(interactiveSession.busy.value, false);
  assert.equal(cancelAccountCalls, 2, 'Interactive cancelSend() must still refresh account quota');
  assert.equal(interactiveSession.quota.value.remaining_tokens, 97500);
});

test('Bucket 1.2b: SkillsCenter aborts in-flight fetch on unmount and drops stale responses on rapid switch', async () => {
  const originalFetch = globalThis.fetch;
  const pending = [];
  globalThis.fetch = (_url, init) =>
    new Promise((resolve, reject) => {
      const entry = { signal: init?.signal, resolve, reject };
      pending.push(entry);
      init?.signal?.addEventListener('abort', () => {
        reject(Object.assign(new Error('Aborted'), { name: 'AbortError' }));
      });
    });

  try {
    // 1. Rapid second request aborts first and ignores stale resolution
    const state = await setupComponent('/src/components/tools/SkillsCenter.vue', {});
    const p1 = state.loadSkills();
    assert.equal(pending.length, 1);
    assert.equal(state.loading.value, true);

    const p2 = state.loadSkills();
    assert.equal(pending.length, 2);
    assert.equal(pending[0].signal.aborted, true, 'First request must be aborted when second starts');
    assert.equal(pending[1].signal.aborted, false);

    // Resolve second request with custom skill list
    pending[1].resolve(
      Response.json({
        version: 2,
        skills: [
          {
            id: 'fresh-skill',
            title: '最新技能项',
            description: '验证最新响应生效',
            category: '材料分析',
            action: 'materials',
            requires_ai: false,
          },
        ],
      })
    );
    await Promise.all([p1, p2]);
    assert.equal(state.skills.value.length, 1);
    assert.equal(state.skills.value[0].id, 'fresh-skill');
    assert.equal(state.loading.value, false);

    // 2. Unmount mid-flight aborts controller, swallows AbortError, and prevents state writeback
    pending.length = 0;
    const state2 = await setupComponent('/src/components/tools/SkillsCenter.vue', {});
    const initialIds = state2.skills.value.map((s) => s.id);
    const pUnmount = state2.loadSkills();
    assert.equal(pending.length, 1);
    state2.disposeSkillsRequest();
    assert.equal(pending[0].signal.aborted, true, 'In-flight request must abort on unmount');
    await pUnmount; // Must resolve cleanly without throwing unhandled AbortError
    assert.deepEqual(
      state2.skills.value.map((s) => s.id),
      initialIds
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

// =========================================================================
// 3. BaseDrawer / BaseSheet / LetterDraftModal focus trap & IME-safe Escape
// =========================================================================

for (const [label, path, lockClass] of [
  ['BaseDrawer', '/src/components/common/BaseDrawer.vue', 'drawer-open'],
  ['BaseSheet', '/src/components/common/BaseSheet.vue', 'sheet-open'],
]) {
  test(`Bucket 1.3: ${label} locks scroll, traps Tab/Shift+Tab, ignores IME Escape, and restores trigger focus`, async () => {
    const oldDoc = globalThis.document;
    const oldHTMLElement = globalThis.HTMLElement;
    const bodyClassList = createMockClassList();
    let activeEl = null;

    const triggerBtn = markRaw(new FakeHTMLElement('trigger'));
    const panelEl = markRaw(new FakeHTMLElement('panel'));
    const firstBtn = markRaw(new FakeHTMLElement('first'));
    const lastBtn = markRaw(new FakeHTMLElement('last'));
    for (const el of [triggerBtn, panelEl, firstBtn, lastBtn]) {
      el._onFocus = (target) => {
        activeEl = target;
      };
    }
    panelEl.focusables = [firstBtn, lastBtn];
    activeEl = triggerBtn;

    globalThis.HTMLElement = FakeHTMLElement;
    globalThis.document = {
      get activeElement() {
        return activeEl;
      },
      body: { classList: bodyClassList },
    };

    try {
      const events = [];
      const props = reactive({ modelValue: false, title: `${label}标题` });
      const component = (await server.ssrLoadModule(path)).default;
      let state;
      const app = createSSRApp({ setup: () => null });
      app.provide(Symbol.for('v-scx'), { modules: new Set() });
      const warn = console.warn;
      console.warn = () => {};
      try {
        app.runWithContext(() => {
          state = component.setup(props, {
            emit: (name, ...args) => events.push([name, ...args]),
            expose: () => {},
          });
        });
      } finally {
        console.warn = warn;
      }

      state.panelRef.value = panelEl;

      // Open -> locks scroll and focuses first focusable inside panel
      props.modelValue = true;
      await nextTick();
      await nextTick();
      assert.equal(bodyClassList.contains(lockClass), true);
      assert.equal(activeEl, firstBtn);

      // Shift+Tab from first -> wraps to last
      let prevented = false;
      state.handleKeydown({
        key: 'Tab',
        shiftKey: true,
        preventDefault: () => { prevented = true; },
        stopPropagation: () => {},
      });
      assert.equal(prevented, true);
      assert.equal(activeEl, lastBtn);

      // Tab from last -> wraps to first
      prevented = false;
      state.handleKeydown({
        key: 'Tab',
        shiftKey: false,
        preventDefault: () => { prevented = true; },
        stopPropagation: () => {},
      });
      assert.equal(prevented, true);
      assert.equal(activeEl, firstBtn);

      // IME Escape (isComposing: true) -> must NOT close
      prevented = false;
      state.handleKeydown({
        key: 'Escape',
        isComposing: true,
        keyCode: 27,
        preventDefault: () => { prevented = true; },
        stopPropagation: () => {},
      });
      assert.equal(events.length, 0);
      assert.equal(prevented, false);

      // IME Escape (keyCode: 229) -> must NOT close
      state.handleKeydown({
        key: 'Escape',
        isComposing: false,
        keyCode: 229,
        preventDefault: () => { prevented = true; },
        stopPropagation: () => {},
      });
      assert.equal(events.length, 0);
      assert.equal(prevented, false);

      // Real Escape -> emits close
      let stopped = false;
      state.handleKeydown({
        key: 'Escape',
        isComposing: false,
        keyCode: 27,
        preventDefault: () => { prevented = true; },
        stopPropagation: () => { stopped = true; },
      });
      assert.equal(prevented, true);
      assert.equal(stopped, true);
      assert.deepEqual(events, [
        ['update:modelValue', false],
        ['close'],
      ]);

      // Closing restores scroll lock & trigger focus
      props.modelValue = false;
      await nextTick();
      assert.equal(bodyClassList.contains(lockClass), false);
      assert.equal(activeEl, triggerBtn);
    } finally {
      if (oldDoc === undefined) delete globalThis.document;
      else globalThis.document = oldDoc;
      if (oldHTMLElement === undefined) delete globalThis.HTMLElement;
      else globalThis.HTMLElement = oldHTMLElement;
    }
  });
}

test('Bucket 1.3: LetterDraftModal confirm overlay guards IME Escape, focuses confirm button, and restores trigger focus', async () => {
  const oldDoc = globalThis.document;
  const oldHTMLElement = globalThis.HTMLElement;
  let activeEl = null;

  const triggerBtn = markRaw(new FakeHTMLElement('close-trigger'));
  const continueBtn = markRaw(new FakeHTMLElement('continue-edit'));
  const discardBtnEl = markRaw(new FakeHTMLElement('discard'));
  const overlayEl = markRaw(new FakeHTMLElement('overlay'));
  for (const el of [triggerBtn, continueBtn, discardBtnEl, overlayEl]) {
    el._onFocus = (target) => {
      activeEl = target;
    };
  }
  activeEl = triggerBtn;

  globalThis.HTMLElement = FakeHTMLElement;
  globalThis.document = {
    get activeElement() {
      return activeEl;
    },
    body: new FakeHTMLElement('body'),
    getElementById: () => null,
    querySelector: () => null,
  };

  try {
    const events = [];
    const state = await setupComponent(
      '/src/live/LetterDraftModal.vue',
      {
        letterData: null,
        loading: false,
        error: '',
        saving: false,
        saveError: '',
        saveNotice: '',
        busy: false,
        localTitle: '草稿标题',
        localBody: '修改后的正文',
        isDirty: true,
        isHistorical: false,
        selectedPlanTurnId: null,
      },
      events
    );

    state.continueEditBtn.value = continueBtn;
    state.discardBtn.value = discardBtnEl;
    state.confirmOverlayRef.value = overlayEl;

    // Triggering modal close while dirty opens confirm overlay and captures trigger focus
    state.handleModalClose();
    await nextTick();
    await nextTick();
    assert.equal(state.confirmActionType.value, 'close');
    assert.equal(activeEl, continueBtn);

    // IME Escape (isComposing: true) must NOT cancel confirm overlay
    let prevented = false;
    state.onConfirmKeyDown({
      key: 'Escape',
      isComposing: true,
      keyCode: 27,
      preventDefault: () => { prevented = true; },
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    assert.equal(state.confirmActionType.value, 'close');
    assert.equal(prevented, false);

    // IME Escape (keyCode: 229) on window capture listener must NOT cancel confirm overlay
    state.onWindowKeyDownWhenConfirm({
      key: 'Escape',
      isComposing: false,
      keyCode: 229,
      preventDefault: () => { prevented = true; },
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    assert.equal(state.confirmActionType.value, 'close');
    assert.equal(prevented, false);

    // Non-IME Escape cancels confirm overlay and restores focus to trigger element
    state.onConfirmKeyDown({
      key: 'Escape',
      isComposing: false,
      keyCode: 27,
      preventDefault: () => { prevented = true; },
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    await nextTick();
    assert.equal(state.confirmActionType.value, null);
    assert.equal(prevented, true);
    assert.equal(activeEl, triggerBtn);
  } finally {
    if (oldDoc === undefined) delete globalThis.document;
    else globalThis.document = oldDoc;
    if (oldHTMLElement === undefined) delete globalThis.HTMLElement;
    else globalThis.HTMLElement = oldHTMLElement;
  }
});

// =========================================================================
// 4. ModelPicker / ModelDialog Lucide icons, aria-hidden, :active, :focus-visible
// =========================================================================

test('Bucket 1.4: ModelPicker & ModelDialog replace unicode glyph icons with Lucide icons + aria-hidden', async () => {
  const [pickerSource, dialogSource] = await Promise.all([
    readFile(new URL('../src/components/business/ModelPicker.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/ModelDialog.vue', import.meta.url), 'utf8'),
  ]);

  assert.doesNotMatch(pickerSource, /[⚙✓▾]/);
  assert.doesNotMatch(dialogSource, /[⚙✓▾]/);
  assert.match(pickerSource, /from 'lucide-vue-next'/);
  assert.match(pickerSource, /<ChevronDown\b[^>]*aria-hidden="true"/);
  assert.match(pickerSource, /<Settings\b[^>]*aria-hidden="true"/);
  assert.match(pickerSource, /<Check\b[^>]*aria-hidden="true"/);
  assert.match(dialogSource, /from 'lucide-vue-next'/);
  assert.match(dialogSource, /<Check\b[^>]*aria-hidden="true"/);

  // SSR render check: ModelPicker renders Lucide SVGs with aria-hidden="true"
  const ModelPicker = (await server.ssrLoadModule('/src/components/business/ModelPicker.vue')).default;
  const html = await renderToString(
    createSSRApp(ModelPicker, {
      platformManager: {
        providers: ref([]),
        selectedProviderId: ref(null),
        activeProviderId: ref(null),
        activeProvider: ref(null),
        shortLabel: ref('DeepSeek'),
        loading: ref(false),
        loaded: ref(true),
        loadError: ref(''),
        loadProviders: async () => {},
        selectProvider: () => true,
      },
    })
  );
  assert.doesNotMatch(html, /[⚙✓▾]/);
  assert.match(html, /<svg[^>]*aria-hidden="true"/);

  // SSR render check: ModelDialog testSuccess renders Check SVG with aria-hidden="true"
  const ModelDialog = (await server.ssrLoadModule('/src/live/ModelDialog.vue')).default;
  const dialogHtml = await renderToString(
    createSSRApp(ModelDialog, {
      identity: 'account',
      busy: false,
      providerType: 'custom',
      formProviderType: 'custom',
      formPresetId: 'custom',
      formBaseUrl: 'https://example.com/v1',
      formModel: 'test-model',
      formApiKey: 'sk-test',
      formReasoningEnabled: false,
      formDataProcessingAccepted: true,
      availablePresets: [],
      serverConfig: { enabled: true, allowed_hosts: ['example.com'] },
      testing: false,
      testError: '',
      testSuccess: '连接正常',
    })
  );
  assert.doesNotMatch(dialogHtml, /[⚙✓▾]/);
  assert.match(dialogHtml, /连接正常/);
  assert.match(dialogHtml, /<svg[^>]*aria-hidden="true"/);
});

test('Bucket 1.4: decorative icons carry aria-hidden, buttons have :active, and bare outline:none controls have :focus-visible', async () => {
  const [baseBtn, baseDrawer, baseSheet, toastRegion, baseBadge, liveCss] = await Promise.all([
    readFile(new URL('../src/components/common/BaseButton.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/common/BaseDrawer.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/common/BaseSheet.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/common/ToastRegion.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/common/BaseBadge.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/live.css', import.meta.url), 'utf8'),
  ]);

  assert.match(baseBtn, /<Loader2\b[^>]*aria-hidden="true"/);
  assert.match(baseDrawer, /<X\b[^>]*aria-hidden="true"/);
  assert.match(baseSheet, /<X\b[^>]*aria-hidden="true"/);
  assert.match(toastRegion, /<X\b[^>]*aria-hidden="true"/);
  assert.match(baseBadge, /<component\b[^>]*aria-hidden="true"/);

  // :active states for secondary, danger, and text buttons
  assert.match(liveCss, /\.live-button:active:not\(:disabled\)/);
  assert.match(liveCss, /\.live-text-button:active:not\(:disabled\)/);
  assert.match(baseBtn, /\.variant-danger:active:not\(:disabled\)/);

  // :focus-visible rings using tokens.css variables on formerly bare outline:none controls
  for (const relPath of [
    '../src/components/tools/ChannelGuideTool.vue',
    '../src/components/tools/DocumentComparisonTool.vue',
    '../src/components/tools/NegotiationItemCard.vue',
    '../src/components/tools/PracticalSkillTool.vue',
    '../src/components/tools/SkillsCenter.vue',
    '../src/live/CaseOverviewModal.vue',
    '../src/live/HistoryList.vue',
    '../src/components/business/ModelPicker.vue',
    '../src/components/business/Composer.vue',
  ]) {
    const src = await readFile(new URL(relPath, import.meta.url), 'utf8');
    assert.match(src, /var\(--focus-ring\)/, `${relPath} must use var(--focus-ring) for :focus-visible`);
  }
  assert.match(liveCss, /\.workbench-inline-input:focus-visible[\s\S]*?var\(--focus-ring\)/);
  assert.match(liveCss, /\.live-splitter:focus-visible[\s\S]*?var\(--focus-ring\)/);
});

// =========================================================================
// 5. theme-color synchronization & JS element.style.* convergence
// =========================================================================

test('Bucket 1.5a: theme.ts synchronizes <meta name="theme-color"> from tokens.css --color-bg across init, light/dark/system switches, and safely degrades when meta or computed styles are missing', async () => {
  const { initThemeEarly, createThemeController, applyThemeToDocument } = await server.ssrLoadModule('/src/live/theme.ts');
  const tokensCss = await readFile(new URL('../src/styles/tokens.css', import.meta.url), 'utf8');
  const darkIdx = tokensCss.indexOf(':root[data-theme="dark"]');
  assert.ok(darkIdx > 0, 'tokens.css must define :root[data-theme="dark"]');
  const lightBg = tokensCss.slice(0, darkIdx).match(/--color-bg:\s*([^;]+);/)?.[1]?.trim();
  const darkBg = tokensCss.slice(darkIdx).match(/--color-bg:\s*([^;]+);/)?.[1]?.trim();
  assert.ok(lightBg && darkBg && lightBg !== darkBg, 'tokens.css must define distinct light & dark --color-bg tokens');

  const attrs = new Map();
  let metaContent = lightBg;
  const metaEl = {
    setAttribute: (k, v) => {
      if (k === 'content') metaContent = v;
    },
    getAttribute: (k) => (k === 'content' ? metaContent : null),
  };
  const mockDoc = {
    documentElement: {
      setAttribute: (k, v) => attrs.set(k, v),
      getAttribute: (k) => attrs.get(k) ?? null,
    },
    querySelector: (selector) => (selector === 'meta[name="theme-color"]' ? metaEl : null),
    defaultView: {
      getComputedStyle: (el) => ({
        getPropertyValue: (prop) => {
          if (prop !== '--color-bg') return '';
          return el.getAttribute('data-theme') === 'dark' ? darkBg : lightBg;
        },
      }),
    },
  };

  const store = new Map([['weiquan.theme.v1', 'dark']]);
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, v); },
  };

  // initThemeEarly syncs dark theme-color from computed --color-bg token
  const early = initThemeEarly({ storage, doc: mockDoc, matchMedia: null });
  assert.equal(early, 'dark');
  assert.equal(attrs.get('data-theme'), 'dark');
  assert.equal(metaContent, darkBg);

  // Controller reacts to setMode and system media query changes
  let mediaMatches = false;
  const listeners = new Set();
  const ctrl = createThemeController({
    storage,
    doc: mockDoc,
    matchMedia: () => ({
      get matches() { return mediaMatches; },
      addEventListener: (_t, fn) => listeners.add(fn),
      removeEventListener: (_t, fn) => listeners.delete(fn),
    }),
  });
  assert.equal(metaContent, darkBg);

  ctrl.setMode('light');
  assert.equal(metaContent, lightBg);

  ctrl.setMode('system');
  assert.equal(metaContent, lightBg);

  mediaMatches = true;
  for (const fn of listeners) fn({ matches: true });
  assert.equal(attrs.get('data-theme'), 'dark');
  assert.equal(metaContent, darkBg);

  ctrl.dispose();

  // Safely degrades without hardcoded colors when getComputedStyle is unavailable
  let untouchedMeta = 'initial-token';
  const docWithoutComputed = {
    documentElement: {
      setAttribute: () => {},
      getAttribute: () => 'dark',
    },
    querySelector: () => ({
      setAttribute: (_k, v) => { untouchedMeta = v; },
    }),
  };
  assert.doesNotThrow(() => applyThemeToDocument('dark', docWithoutComputed));
  assert.equal(untouchedMeta, 'initial-token');

  // Safely skips when <meta name="theme-color"> does not exist
  const docWithoutMeta = {
    documentElement: {
      setAttribute: () => {},
      getAttribute: () => null,
    },
    querySelector: () => null,
  };
  assert.doesNotThrow(() => initThemeEarly({ storage, doc: docWithoutMeta, matchMedia: null }));
});

test('Bucket 1.5b: tools.ts clipboard fallback uses CSS class with zero inline style writes', async () => {
  const toolsSource = await readFile(new URL('../src/api/tools.ts', import.meta.url), 'utf8');
  assert.doesNotMatch(toolsSource, /\.style\./);
  assert.match(toolsSource, /clipboard-copy-buffer/);

  const baseCss = await readFile(new URL('../src/styles/base.css', import.meta.url), 'utf8');
  assert.match(baseCss, /\.clipboard-copy-buffer\s*\{[^}]*position:\s*fixed;/);

  const { copyTextToClipboard } = await server.ssrLoadModule('/src/api/tools.ts');
  const oldNav = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const oldDoc = globalThis.document;
  let created = null;
  let removed = false;
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: {} });
  globalThis.document = {
    createElement: (tag) => {
      created = {
        tag,
        value: '',
        className: '',
        attrs: {},
        setAttribute(k, v) { this.attrs[k] = v; },
        focus() {},
        select() {},
      };
      return created;
    },
    body: {
      appendChild() {},
      removeChild() { removed = true; },
    },
    execCommand: (cmd) => cmd === 'copy',
  };
  try {
    const ok = await copyTextToClipboard('维权文书正文');
    assert.equal(ok, true);
    assert.equal(created.className, 'clipboard-copy-buffer');
    assert.equal(created.attrs['aria-hidden'], 'true');
    assert.equal(removed, true);
  } finally {
    globalThis.document = oldDoc;
    if (oldNav) Object.defineProperty(globalThis, 'navigator', oldNav);
    else delete globalThis.navigator;
  }
});

// =========================================================================
// 6. P2 Regression Tests: Stacked Overlays & LetterDraftModal Focus Containment
// =========================================================================

for (const [label, path, lockClass] of [
  ['BaseDrawer', '/src/components/common/BaseDrawer.vue', 'drawer-open'],
  ['BaseSheet', '/src/components/common/BaseSheet.vue', 'sheet-open'],
]) {
  test(`P2-1 Regression: stacked dual ${label} handles one Escape for top layer only and keeps ${lockClass} until all layers close`, async () => {
    const oldDoc = globalThis.document;
    const oldWin = globalThis.window;
    const oldHTMLElement = globalThis.HTMLElement;
    const bodyClassList = createMockClassList();
    const keydownListeners = new Set();
    let activeEl = null;

    const triggerEl = markRaw(new FakeHTMLElement('outer-trigger'));
    const panel1 = markRaw(new FakeHTMLElement('panel-1'));
    const btn1 = markRaw(new FakeHTMLElement('btn-1'));
    const panel2 = markRaw(new FakeHTMLElement('panel-2'));
    const btn2 = markRaw(new FakeHTMLElement('btn-2'));
    for (const el of [triggerEl, panel1, btn1, panel2, btn2]) {
      el._onFocus = (target) => {
        activeEl = target;
      };
    }
    panel1.focusables = [btn1];
    panel2.focusables = [btn2];
    activeEl = triggerEl;

    globalThis.HTMLElement = FakeHTMLElement;
    globalThis.document = {
      get activeElement() {
        return activeEl;
      },
      body: { classList: bodyClassList },
    };
    globalThis.window = {
      addEventListener: (type, fn) => {
        if (type === 'keydown') keydownListeners.add(fn);
      },
      removeEventListener: (type, fn) => {
        if (type === 'keydown') keydownListeners.delete(fn);
      },
    };

    try {
      const component = (await server.ssrLoadModule(path)).default;
      const mountLayer = (title) => {
        const events = [];
        const props = reactive({ modelValue: false, title });
        let state;
        const app = createSSRApp({ setup: () => null });
        app.provide(Symbol.for('v-scx'), { modules: new Set() });
        const warn = console.warn;
        console.warn = () => {};
        try {
          app.runWithContext(() => {
            state = component.setup(props, {
              emit: (name, ...args) => events.push([name, ...args]),
              expose: () => {},
            });
          });
        } finally {
          console.warn = warn;
        }
        return { props, state, events };
      };

      const layer1 = mountLayer(`${label} 1`);
      const layer2 = mountLayer(`${label} 2`);
      layer1.state.panelRef.value = panel1;
      layer2.state.panelRef.value = panel2;

      // Open layer 1
      layer1.props.modelValue = true;
      await nextTick();
      await nextTick();
      assert.equal(bodyClassList.contains(lockClass), true);
      assert.equal(activeEl, btn1);
      assert.equal(keydownListeners.size, 1, 'Shared overlay stack must attach only one window keydown listener');

      // Open layer 2 on top of layer 1
      layer2.props.modelValue = true;
      await nextTick();
      await nextTick();
      assert.equal(bodyClassList.contains(lockClass), true);
      assert.equal(activeEl, btn2);
      assert.equal(keydownListeners.size, 1);

      // Dispatch a single Escape via window -> ONLY top layer (layer 2) receives close
      const dispatchEscape = () => {
        const event = {
          key: 'Escape',
          isComposing: false,
          keyCode: 27,
          preventDefault() {},
          stopPropagation() {},
          stopImmediatePropagation() {},
        };
        for (const fn of [...keydownListeners]) fn(event);
      };
      dispatchEscape();
      assert.deepEqual(layer2.events, [['update:modelValue', false], ['close']]);
      assert.deepEqual(layer1.events, [], 'Lower layer must NOT close when pressing Escape once');

      // Close layer 2 -> lockClass MUST remain because layer 1 is still open; focus returns to layer 1
      layer2.props.modelValue = false;
      await nextTick();
      assert.equal(bodyClassList.contains(lockClass), true, `${lockClass} must remain while lower layer is open`);
      assert.equal(activeEl, btn1);

      // Second Escape closes layer 1
      dispatchEscape();
      assert.deepEqual(layer1.events, [['update:modelValue', false], ['close']]);

      // Closing last layer removes scroll lock & restores original trigger focus
      layer1.props.modelValue = false;
      await nextTick();
      assert.equal(bodyClassList.contains(lockClass), false, `${lockClass} must be removed once all layers close`);
      assert.equal(activeEl, triggerEl);
      assert.equal(keydownListeners.size, 0, 'Window keydown listener must detach when stack empties');
    } finally {
      if (oldDoc === undefined) delete globalThis.document;
      else globalThis.document = oldDoc;
      if (oldWin === undefined) delete globalThis.window;
      else globalThis.window = oldWin;
      if (oldHTMLElement === undefined) delete globalThis.HTMLElement;
      else globalThis.HTMLElement = oldHTMLElement;
    }
  });
}

test('P2-2 Regression: LetterDraftModal confirm overlay blocks focus escape from outer header close button to #draft-select', async () => {
  const modalSource = await readFile(new URL('../src/live/LetterDraftModal.vue', import.meta.url), 'utf8');
  assert.match(modalSource, /class="letter-content-area"\s+:inert="Boolean\(confirmActionType\)"/);
  assert.match(modalSource, /class="live-dialog-actions letter-modal-footer"\s+:inert="Boolean\(confirmActionType\)"/);

  const oldDoc = globalThis.document;
  const oldHTMLElement = globalThis.HTMLElement;
  let activeEl = null;

  const headerCloseBtn = markRaw(new FakeHTMLElement('modal-close-btn'));
  const draftSelect = markRaw(new FakeHTMLElement('draft-select'));
  const continueBtn = markRaw(new FakeHTMLElement('continue-edit'));
  const discardBtnEl = markRaw(new FakeHTMLElement('discard'));
  const overlayEl = markRaw(new FakeHTMLElement('overlay'));
  const outerHeaderEl = markRaw(new FakeHTMLElement('modal-header'));
  outerHeaderEl.inert = false;
  const modalPanelEl = markRaw(new FakeHTMLElement('modal-panel'));
  modalPanelEl.querySelector = (sel) => (sel === '.live-modal-header' ? outerHeaderEl : null);
  overlayEl.closest = (sel) => (sel === '.live-modal' ? modalPanelEl : null);
  overlayEl.focusables = [continueBtn, discardBtnEl];

  for (const el of [headerCloseBtn, draftSelect, continueBtn, discardBtnEl, overlayEl, outerHeaderEl, modalPanelEl]) {
    el._onFocus = (target) => {
      activeEl = target;
    };
  }
  activeEl = headerCloseBtn;

  globalThis.HTMLElement = FakeHTMLElement;
  globalThis.document = {
    get activeElement() {
      return activeEl;
    },
    body: markRaw(new FakeHTMLElement('body')),
    getElementById: (id) => (id === 'draft-select' ? draftSelect : null),
    querySelector: (sel) => (sel === '[data-live-modal] .live-modal-header' ? outerHeaderEl : null),
  };

  try {
    const state = await setupComponent('/src/live/LetterDraftModal.vue', {
      letterData: null,
      loading: false,
      error: '',
      saving: false,
      saveError: '',
      saveNotice: '',
      busy: false,
      localTitle: '草稿标题',
      localBody: '未保存正文',
      isDirty: true,
      isHistorical: false,
      selectedPlanTurnId: null,
    });
    state.continueEditBtn.value = continueBtn;
    state.discardBtn.value = discardBtnEl;
    state.confirmOverlayRef.value = overlayEl;

    // 1. Triggering close opens confirm overlay, sets outer header inert, and focuses continueBtn
    state.handleModalClose();
    await nextTick();
    await nextTick();
    assert.equal(state.confirmActionType.value, 'close');
    assert.equal(outerHeaderEl.inert, true, 'Outer modal header must become inert while confirm overlay is open');
    assert.equal(activeEl, continueBtn);

    // 2. Clicking/focusing outer header close button or #draft-select while confirm overlay is open
    //    must redirect focus back inside confirm overlay and NOT overwrite original trigger
    activeEl = headerCloseBtn;
    state.onWindowFocusInWhenConfirm({ target: headerCloseBtn });
    assert.equal(activeEl, continueBtn, 'Focus moving to outer header close button must return to confirm overlay');

    state.handleModalClose();
    assert.equal(activeEl, continueBtn);

    // 3. Pressing Tab/Shift+Tab on window capture while focus is on outer header close button or confirm buttons
    //    must strictly cycle between continueBtn and discardBtn and NEVER reach #draft-select
    activeEl = headerCloseBtn;
    let prevented = false;
    let stopped = false;
    state.onWindowKeyDownWhenConfirm({
      key: 'Tab',
      shiftKey: false,
      preventDefault: () => { prevented = true; },
      stopPropagation: () => { stopped = true; },
      stopImmediatePropagation: () => {},
    });
    assert.equal(prevented, true);
    assert.equal(stopped, true);
    assert.equal(activeEl, continueBtn);
    assert.notEqual(activeEl, draftSelect);

    // Tab forward: continueBtn -> discardBtn
    state.onWindowKeyDownWhenConfirm({
      key: 'Tab',
      shiftKey: false,
      preventDefault: () => {},
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    assert.equal(activeEl, discardBtnEl);

    // Tab forward again: discardBtn -> continueBtn (never escapes to #draft-select)
    state.onWindowKeyDownWhenConfirm({
      key: 'Tab',
      shiftKey: false,
      preventDefault: () => {},
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    assert.equal(activeEl, continueBtn);
    assert.notEqual(activeEl, draftSelect);

    // Shift+Tab: continueBtn -> discardBtn
    state.onWindowKeyDownWhenConfirm({
      key: 'Tab',
      shiftKey: true,
      preventDefault: () => {},
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    assert.equal(activeEl, discardBtnEl);

    // 4. Canceling confirm overlay synchronously restores outer header inert=false and returns focus to headerCloseBtn
    state.cancelDiscard();
    assert.equal(outerHeaderEl.inert, false, 'Outer modal header inert must be restored immediately on cancel');
    await nextTick();
    assert.equal(activeEl, headerCloseBtn);
  } finally {
    if (oldDoc === undefined) delete globalThis.document;
    else globalThis.document = oldDoc;
    if (oldHTMLElement === undefined) delete globalThis.HTMLElement;
    else globalThis.HTMLElement = oldHTMLElement;
  }
});

test('P2-4 Regression: SkillsCenter forced-colors focus outline and BaseButton dark danger:active >= 4.5:1 contrast', async () => {
  const [skillsSource, buttonSource, tokensCss] = await Promise.all([
    readFile(new URL('../src/components/tools/SkillsCenter.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/common/BaseButton.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/styles/tokens.css', import.meta.url), 'utf8'),
  ]);

  // 1. SkillsCenter search wrapper provides forced-colors-visible outline
  assert.match(skillsSource, /\.search-input-wrapper:focus-within\s*\{[^}]*outline:\s*2px solid transparent;/);
  assert.match(
    skillsSource,
    /@media\s*\(forced-colors:\s*active\)\s*\{[\s\S]*?\.search-input-wrapper:focus-within[\s\S]*?outline:\s*2px solid Highlight;/
  );

  // 2. BaseButton dark mode danger:active uses semantic tokens (no hardcoded hex) with >= 4.5:1 contrast
  assert.match(
    buttonSource,
    /:root\[data-theme="dark"\]\s+\.base-button\.variant-danger:active:not\(:disabled\)\s*\{[^}]*background-color:\s*var\(--color-danger-border\);[^}]*color:\s*var\(--color-on-danger\);/
  );
  const darkBlock = tokensCss.slice(tokensCss.indexOf(':root[data-theme="dark"]'));
  const bgHex = darkBlock.match(/--color-danger-border:\s*(#[0-9a-fA-F]{6});/)?.[1];
  const fgHex = darkBlock.match(/--color-on-danger:\s*(#[0-9a-fA-F]{6});/)?.[1];
  assert.ok(bgHex && fgHex, 'Dark danger tokens must be defined in tokens.css');
  const luminance = (hex) => {
    const rgb = [0, 2, 4].map((i) => parseInt(hex.slice(1 + i, 3 + i), 16) / 255);
    const lin = rgb.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  };
  const [l1, l2] = [luminance(bgHex), luminance(fgHex)].sort((a, b) => b - a);
  const contrast = (l1 + 0.05) / (l2 + 0.05);
  assert.ok(contrast >= 4.5, `Dark danger:active contrast (${contrast.toFixed(2)}:1) must be >= 4.5:1`);
});

test('P2-5 Regression: LetterDraftModal switch confirmation is not overwritten by outer close attempts and loads target draft on discard', async () => {
  const oldDoc = globalThis.document;
  const oldHTMLElement = globalThis.HTMLElement;
  let activeEl = null;

  const draftSelect = markRaw(new FakeHTMLElement('draft-select'));
  const headerCloseBtn = markRaw(new FakeHTMLElement('modal-close-btn'));
  const continueBtn = markRaw(new FakeHTMLElement('continue-edit'));
  const discardBtnEl = markRaw(new FakeHTMLElement('discard'));
  const overlayEl = markRaw(new FakeHTMLElement('overlay'));
  const outerHeaderEl = markRaw(new FakeHTMLElement('modal-header'));
  outerHeaderEl.inert = false;
  const modalPanelEl = markRaw(new FakeHTMLElement('modal-panel'));
  modalPanelEl.querySelector = (sel) => (sel === '.live-modal-header' ? outerHeaderEl : null);
  overlayEl.closest = (sel) => (sel === '.live-modal' ? modalPanelEl : null);
  overlayEl.focusables = [continueBtn, discardBtnEl];

  for (const el of [draftSelect, headerCloseBtn, continueBtn, discardBtnEl, overlayEl, outerHeaderEl, modalPanelEl]) {
    el._onFocus = (target) => {
      activeEl = target;
    };
  }
  activeEl = draftSelect;

  globalThis.HTMLElement = FakeHTMLElement;
  globalThis.document = {
    get activeElement() {
      return activeEl;
    },
    body: markRaw(new FakeHTMLElement('body')),
    getElementById: (id) => (id === 'draft-select' ? draftSelect : null),
    querySelector: (sel) => (sel === '[data-live-modal] .live-modal-header' ? outerHeaderEl : null),
  };

  try {
    const events = [];
    const state = await setupComponent(
      '/src/live/LetterDraftModal.vue',
      {
        letterData: {
          session_id: 's1',
          latest_turn_id: 't2',
          active_plan_turn_id: 'turn-current',
          plan_turn_id: 'turn-current',
          is_current: true,
          unavailable_reason: null,
          source_text: null,
          required_before_send: [],
          draft: { title: '当前草稿', body: '当前正文', revision: 1, updated_at: '2026-11-30T00:00:00Z' },
          saved_drafts: [
            { plan_turn_id: 'turn-hist', title: '历史草稿', revision: 1, updated_at: '2026-11-29T00:00:00Z', is_current: false },
          ],
        },
        loading: false,
        error: '',
        saving: false,
        saveError: '',
        saveNotice: '',
        busy: false,
        localTitle: '当前草稿',
        localBody: '本地未保存修改',
        isDirty: true,
        isHistorical: false,
        selectedPlanTurnId: null,
      },
      events
    );
    state.continueEditBtn.value = continueBtn;
    state.discardBtn.value = discardBtnEl;
    state.confirmOverlayRef.value = overlayEl;

    // 1. Switch to historical draft while dirty -> opens 'switch' confirm overlay
    const mockSelect = { value: 'turn-hist' };
    state.onDraftSelectChange({ target: mockSelect });
    await nextTick();
    await nextTick();
    assert.equal(mockSelect.value, '__current__', 'Select must visually revert until confirmed');
    assert.equal(state.confirmActionType.value, 'switch');
    assert.equal(state.pendingSwitchTurnId.value, 'turn-hist');
    assert.equal(outerHeaderEl.inert, true);
    assert.equal(activeEl, continueBtn);

    // 2. Attempt outer close via pointer/focus and keyboard Tab while switch confirm is open
    activeEl = headerCloseBtn;
    state.onWindowFocusInWhenConfirm({ target: headerCloseBtn });
    assert.equal(activeEl, continueBtn);
    state.handleModalClose();
    assert.equal(state.confirmActionType.value, 'switch', 'Outer close must NOT overwrite switch action');
    assert.equal(state.pendingSwitchTurnId.value, 'turn-hist', 'Target historical draft ID must be preserved');

    state.onWindowKeyDownWhenConfirm({
      key: 'Tab',
      shiftKey: false,
      preventDefault: () => {},
      stopPropagation: () => {},
      stopImmediatePropagation: () => {},
    });
    assert.equal(activeEl, discardBtnEl);

    // 3. Click "放弃修改" -> emits discard + selectDraft('turn-hist'), NEVER emits close
    state.confirmDiscard();
    assert.equal(state.confirmActionType.value, null);
    assert.equal(outerHeaderEl.inert, false);
    assert.deepEqual(events, [
      ['discard'],
      ['selectDraft', 'turn-hist'],
    ]);
    assert.equal(events.some(([name]) => name === 'close'), false, 'Must not close modal when confirming switch');
    await nextTick();
    assert.equal(activeEl, draftSelect);
  } finally {
    if (oldDoc === undefined) delete globalThis.document;
    else globalThis.document = oldDoc;
    if (oldHTMLElement === undefined) delete globalThis.HTMLElement;
    else globalThis.HTMLElement = oldHTMLElement;
  }
});

test('P2-6 Regression: mixed BaseDrawer + BaseSheet stack handles inner unmount and detached trigger safely', async () => {
  const oldDoc = globalThis.document;
  const oldWin = globalThis.window;
  const oldHTMLElement = globalThis.HTMLElement;
  const bodyClassList = createMockClassList();
  const keydownListeners = new Set();
  let activeEl = null;

  const triggerEl = markRaw(new FakeHTMLElement('page-trigger'));
  const drawerPanel = markRaw(new FakeHTMLElement('drawer-panel'));
  const drawerBtn = markRaw(new FakeHTMLElement('drawer-btn'));
  const sheetPanel = markRaw(new FakeHTMLElement('sheet-panel'));
  const sheetBtn = markRaw(new FakeHTMLElement('sheet-btn'));
  for (const el of [triggerEl, drawerPanel, drawerBtn, sheetPanel, sheetBtn]) {
    el._onFocus = (target) => {
      activeEl = target;
    };
  }
  drawerPanel.focusables = [drawerBtn];
  sheetPanel.focusables = [sheetBtn];
  activeEl = triggerEl;

  globalThis.HTMLElement = FakeHTMLElement;
  globalThis.document = {
    get activeElement() {
      return activeEl;
    },
    body: { classList: bodyClassList },
  };
  globalThis.window = {
    addEventListener: (type, fn) => {
      if (type === 'keydown') keydownListeners.add(fn);
    },
    removeEventListener: (type, fn) => {
      if (type === 'keydown') keydownListeners.delete(fn);
    },
  };

  try {
    const BaseDrawer = (await server.ssrLoadModule('/src/components/common/BaseDrawer.vue')).default;
    const BaseSheet = (await server.ssrLoadModule('/src/components/common/BaseSheet.vue')).default;

    const mountOverlay = (comp, title) => {
      const events = [];
      const props = reactive({ modelValue: false, title });
      let state;
      const app = createSSRApp({ setup: () => null });
      app.provide(Symbol.for('v-scx'), { modules: new Set() });
      const warn = console.warn;
      console.warn = () => {};
      try {
        app.runWithContext(() => {
          state = comp.setup(props, {
            emit: (name, ...args) => events.push([name, ...args]),
            expose: () => {},
          });
        });
      } finally {
        console.warn = warn;
      }
      return { props, state, events };
    };

    const drawer = mountOverlay(BaseDrawer, '外层抽屉');
    const sheet = mountOverlay(BaseSheet, '内层浮层');
    drawer.state.panelRef.value = drawerPanel;
    sheet.state.panelRef.value = sheetPanel;

    // Open outer Drawer, then inner Sheet
    drawer.props.modelValue = true;
    await nextTick();
    await nextTick();
    assert.equal(bodyClassList.contains('drawer-open'), true);
    assert.equal(activeEl, drawerBtn);

    sheet.props.modelValue = true;
    await nextTick();
    await nextTick();
    assert.equal(bodyClassList.contains('drawer-open'), true);
    assert.equal(bodyClassList.contains('sheet-open'), true);
    assert.equal(activeEl, sheetBtn);

    // One Escape closes only top Sheet, leaving Drawer open
    const event = {
      key: 'Escape',
      isComposing: false,
      keyCode: 27,
      preventDefault() {},
      stopPropagation() {},
      stopImmediatePropagation() {},
    };
    for (const fn of [...keydownListeners]) fn(event);
    assert.deepEqual(sheet.events, [['update:modelValue', false], ['close']]);
    assert.deepEqual(drawer.events, []);

    // Simulate inner Sheet unmounting while still open (calls deactivateOpenState)
    sheet.state.deactivateOpenState();
    assert.equal(bodyClassList.contains('sheet-open'), false, 'Inner unmount must release sheet-open');
    assert.equal(bodyClassList.contains('drawer-open'), true, 'Outer drawer-open must stay active');
    assert.equal(activeEl, drawerBtn, 'Focus must return to outer drawer after inner unmount');

    // Detach original trigger from DOM before closing outer Drawer -> must NOT throw or focus detached node
    triggerEl.isConnected = false;
    const prevFocusCount = triggerEl.focused;
    drawer.props.modelValue = false;
    await nextTick();
    assert.equal(bodyClassList.contains('drawer-open'), false);
    assert.equal(triggerEl.focused, prevFocusCount, 'Must not call focus() on detached trigger');
    assert.equal(keydownListeners.size, 0);
  } finally {
    if (oldDoc === undefined) delete globalThis.document;
    else globalThis.document = oldDoc;
    if (oldWin === undefined) delete globalThis.window;
    else globalThis.window = oldWin;
    if (oldHTMLElement === undefined) delete globalThis.HTMLElement;
    else globalThis.HTMLElement = oldHTMLElement;
  }
});

test('P2-7 Regression: copyTextToClipboard fallback removes textarea on execCommand throw and restores focus to connected trigger', async () => {
  const { copyTextToClipboard } = await server.ssrLoadModule('/src/api/tools.ts');
  const oldNav = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const oldDoc = globalThis.document;

  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      clipboard: {
        writeText: async () => {
          throw new Error('Clipboard denied');
        },
      },
    },
  });

  const makeMockEnv = ({ throwOnExec, triggerConnected }) => {
    let activeEl = null;
    const triggerBtn = {
      id: 'copy-trigger',
      isConnected: triggerConnected,
      focused: 0,
      focus() {
        this.focused++;
        activeEl = this;
      },
      closest: () => null,
    };
    activeEl = triggerBtn;

    const children = [];
    const doc = {
      get activeElement() {
        return activeEl;
      },
      createElement: () => {
        const ta = {
          value: '',
          className: '',
          tabIndex: 0,
          setAttribute() {},
          focus() {
            activeEl = ta;
          },
          select() {},
        };
        return ta;
      },
      body: {
        appendChild(node) {
          children.push(node);
        },
        removeChild(node) {
          const idx = children.indexOf(node);
          if (idx >= 0) children.splice(idx, 1);
        },
      },
      execCommand() {
        if (throwOnExec) throw new Error('execCommand crashed');
        return true;
      },
    };
    return { doc, triggerBtn, children, getActive: () => activeEl };
  };

  try {
    // 1. execCommand throws -> returns false, textarea is STILL removed in finally, focus restored to trigger
    const envErr = makeMockEnv({ throwOnExec: true, triggerConnected: true });
    globalThis.document = envErr.doc;
    const okErr = await copyTextToClipboard('敏感正文内容');
    assert.equal(okErr, false);
    assert.equal(envErr.children.length, 0, 'Temporary textarea must be removed from DOM even if execCommand throws');
    assert.equal(envErr.getActive(), envErr.triggerBtn, 'Focus must be restored to original trigger on error');

    // 2. execCommand succeeds -> returns true, textarea removed, focus restored to trigger (not body)
    const envOk = makeMockEnv({ throwOnExec: false, triggerConnected: true });
    globalThis.document = envOk.doc;
    const okSuccess = await copyTextToClipboard('维权文书正文');
    assert.equal(okSuccess, true);
    assert.equal(envOk.children.length, 0);
    assert.equal(envOk.getActive(), envOk.triggerBtn, 'Focus must be restored to original trigger after copy');
    assert.equal(envOk.triggerBtn.focused, 1);

    // 3. Detached trigger -> no error and does not attempt focus on detached element
    const envDetached = makeMockEnv({ throwOnExec: false, triggerConnected: false });
    globalThis.document = envDetached.doc;
    const okDetached = await copyTextToClipboard('维权文书正文');
    assert.equal(okDetached, true);
    assert.equal(envDetached.children.length, 0);
    assert.equal(envDetached.triggerBtn.focused, 0);
  } finally {
    if (oldDoc === undefined) delete globalThis.document;
    else globalThis.document = oldDoc;
    if (oldNav) Object.defineProperty(globalThis, 'navigator', oldNav);
    else delete globalThis.navigator;
  }
});

// =========================================================================
// 7. Hard Gates Static Verification across frontend/src (excluding index.html / public/favicon.svg)
// =========================================================================

test('Bucket 1 Hard Gates (frontend/src): zero template style/:style, zero v-html/innerHTML/outerHTML, zero non-tokens.css hex in frontend/src', async () => {
  const srcRoot = fileURLToPath(new URL('../src', import.meta.url));
  const files = await listFilesRecursive(srcRoot);
  const codeFiles = files.filter((f) => /\.(vue|ts|js|css)$/.test(f));

  const styleViolations = [];
  const htmlViolations = [];
  const hexViolations = [];

  for (const file of codeFiles) {
    const content = await readFile(file, 'utf8');
    if (file.endsWith('.vue')) {
      const tpl = content.match(/<template>([\s\S]*)<\/template>/)?.[1] ?? '';
      if (/\b:?style\s*=/.test(tpl) || /\bv-bind:style\b/.test(tpl)) {
        styleViolations.push(file);
      }
      if (/\bv-html\b/.test(tpl)) {
        htmlViolations.push(file);
      }
    }
    if (/\.\s*(?:innerHTML|outerHTML)\b/.test(content)) {
      htmlViolations.push(file);
    }
    if (!file.replace(/\\/g, '/').endsWith('/styles/tokens.css')) {
      if (/#[0-9a-fA-F]{3,8}\b/.test(content)) {
        hexViolations.push(file);
      }
    }
  }

  assert.deepEqual(styleViolations, [], `Template inline style/:style found in: ${styleViolations.join(', ')}`);
  assert.deepEqual(htmlViolations, [], `Unsafe HTML sink found in: ${htmlViolations.join(', ')}`);
  assert.deepEqual(hexViolations, [], `Hardcoded hex outside tokens.css found in: ${hexViolations.join(', ')}`);
});
