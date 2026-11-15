import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { parse } from '@vue/compiler-sfc';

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

test('App.vue and live.css wire homepage centering, max-width and mobile gutters without regressions', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const css = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // Main container binds .is-home when not in conversation
  assert.match(appVue, /<main[^>]*id="live-main"[^>]*:class="[^"]*is-home[^"]*"/);

  // Homepage container uses live-home-workspace
  assert.match(appVue, /class="[^"]*live-home-workspace[^"]*"/);

  // live.css specifies max-width 820px, margin auto, and desktop padding >= 12px
  assert.match(css, /\.live-main\.is-home\s*\{[^}]*max-width:\s*820px/);
  assert.match(css, /\.live-main\.is-home\s*\{[^}]*margin:\s*0 auto/);
  assert.match(css, /\.live-main\.is-home\s*\{[^}]*padding:\s*24px\s+32px/);

  // Mobile media query provides >= 12px gutters (e.g. 14px)
  assert.match(css, /@media\s*\([^)]*max-width:\s*900px\)\s*\{[\s\S]*?\.live-main\.is-home\s*\{[^}]*padding:\s*16px\s+14px/);
});

test('App.vue wires #thread, .desktop-header-row, and docked composer layout matching live.css', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Case workspace container
  assert.match(appVue, /class="[^"]*live-case-workspace[^"]*"/);

  // Case header bar contains desktop-header-row with left and right groups
  assert.match(appVue, /<div class="case-header-bar">[\s\S]*?<div class="desktop-header-row">/);
  assert.match(appVue, /class="case-header-left"/);
  assert.match(appVue, /class="case-header-right"/);
  assert.match(appVue, /class="back-home-btn"[^>]*aria-label="返回首页"/);

  // Conversation thread has id="thread" and .live-case-thread with inner container
  assert.match(appVue, /id="thread"\s+class="[^"]*live-case-thread[^"]*"/);
  assert.match(appVue, /<div class="thread-inner">/);

  // Turns have turn-group and programmatic tabindex="-1"
  assert.match(appVue, /class="[^"]*turn-group[^"]*"[^>]*tabindex="-1"/);

  // Composer dock has id="live-composer-dock", .live-case-composer-dock, and .composer-dock-inner
  assert.match(appVue, /id="live-composer-dock"\s+class="[^"]*live-case-composer-dock[^"]*"/);
  assert.match(appVue, /<div class="composer-dock-inner">/);

  // Composer form has .compact-composer and submit has id="case-send"
  assert.match(appVue, /id="live-composer"[^>]*compact-composer/);
  assert.match(appVue, /id="case-send"/);
});

test('App.vue provides guest trial action "阅读政策并开始试用", mobile privacy, and interactive recovery', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Guest trial button with exact accessible label
  assert.match(appVue, /<button[^>]*@click="openPolicy\('trial'\)"[^>]*>[\s\S]*?阅读政策并开始试用[\s\S]*?<\/button>/);

  // Identity strip exists on homepage
  assert.match(appVue, /class="live-identity-strip"/);

  // Mobile drawer has privacy link
  assert.match(appVue, /class="live-mobile-history-wrap"[\s\S]*?openPolicy\('read'\)/);

  // Re-initialization retry action when initialize fails
  assert.match(appVue, /@click="initialize"/);

  // Recovery actions when recoveryNeeded is true
  assert.match(appVue, /recoveryNeeded/);
});

test('App.vue mobile case details button retains aria-label="查看案件资料" and binds latestResponse', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Mobile details toggle button has authoritative aria-label
  assert.match(appVue, /<button[^>]*aria-label="查看案件资料"[^>]*@click="drawer\s*=\s*'details'/);

  // Case details panel binds latestResponse
  assert.match(appVue, /:latest-response="latestResponse"/);
});

test('App.vue correctly binds ResponseDocument props and events without bogus regenerating prop', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  const { descriptor } = parse(appVue);
  assert.ok(descriptor.template?.ast, 'App.vue template AST must exist');

  function findComponentNodes(node, tagName) {
    const results = [];
    if (node?.tag === tagName) {
      results.push(node);
    }
    if (node?.children) {
      for (const child of node.children) {
        if (child.type === 1) {
          results.push(...findComponentNodes(child, tagName));
        }
      }
    }
    return results;
  }

  const responseDocNodes = findComponentNodes(descriptor.template.ast, 'ResponseDocument');
  assert.ok(responseDocNodes.length >= 1, 'must find ResponseDocument component');

  for (const node of responseDocNodes) {
    const props = node.props;

    // ResponseDocument props: :busy="locked", :answered
    const busyProp = props.find((p) => p.name === 'bind' && p.arg?.content === 'busy');
    assert.ok(busyProp && busyProp.exp?.content === 'locked', ':busy="locked" must be bound');

    const answeredProp = props.find((p) => p.name === 'bind' && p.arg?.content === 'answered');
    assert.ok(
      answeredProp && answeredProp.exp?.content.replace(/\s+/g, '') === 'index<turns.length-1',
      ':answered must bind index < turns.length - 1'
    );

    // Does NOT pass non-existent regenerating prop
    const regeneratingProp = props.find((p) => p.name === 'bind' && p.arg?.content === 'regenerating');
    assert.equal(regeneratingProp, undefined, 'does not pass non-existent regenerating prop');

    // Connects @new-case and @jump-latest events
    const newCaseHandler = props.find((p) => p.name === 'on' && p.arg?.content === 'new-case');
    assert.ok(newCaseHandler && newCaseHandler.exp?.content === 'requestNew', '@new-case="requestNew" must be bound');

    const jumpLatestHandler = props.find((p) => p.name === 'on' && p.arg?.content === 'jump-latest');
    assert.ok(
      jumpLatestHandler && /jumpToTurn/.test(jumpLatestHandler.exp?.content || ''),
      '@jump-latest="jumpToTurn..." must be bound'
    );
  }
});

test('App.vue removes fake hidden error DOM and CSS hack, keeping unified LiveFeedback', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const css = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // No fake hidden <p class="live-error"> DOM on homepage
  const home = appVue.slice(appVue.indexOf('<!-- Starters / Scenario Grid'), appVue.indexOf('<!-- Consultation View State'));
  assert.doesNotMatch(home, /<p[^>]*class="live-error"[^>]*>/);

  // No hidden error CSS hack in scoped style or live.css
  assert.doesNotMatch(appVue, /\.live-home-wrap\s+\.live-error\s*\{\s*display:\s*none;\s*\}/);

  // Programmatic focus outline suppression in live.css
  assert.match(css, /\[tabindex=["']-1["']\]:focus/);

  // Unified LiveFeedback is bound
  assert.match(appVue, /<LiveFeedback/);
});
