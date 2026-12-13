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

test('LiveProgress renders compact SSE stages without fake percentages or background saving promises', async () => {
  const { default: LiveProgress } = await server.ssrLoadModule('/src/live/LiveProgress.vue');
  const stage = { step: 'retrieval', index: 1, label: '正在检索法条依据' };
  const html = await renderToString(createSSRApp(LiveProgress, { stage }));

  // Stage label is rendered
  assert.match(html, /正在检索法条依据/);
  // All progress steps rendered
  assert.match(html, /live-progress/);
  assert.match(html, /aria-current="step"/);
  // No fake percentage numbers (e.g. 50%, 80%, etc.)
  assert.doesNotMatch(html, /\d+%/);
  // No false promise about background persistence if leaving page
  assert.doesNotMatch(html, /后台仍必保存|离开页面后台|自动保存完成/);
  assert.match(html, /处理中请勿重复发送/);
});

test('live.css defines compact reading-first composer with low default height, expansion, and internal scrolling', async () => {
  const css = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // Compact dock styling rules
  assert.match(css, /\.live-case-composer-dock/);
  assert.match(css, /\.live-case-composer-dock\s+\.live-composer/);
  
  // Low default height for consultation dock textarea
  assert.match(css, /\.live-case-composer-dock[\s\S]*?min-height:\s*3[0-9]px/);
  
  // Moderate expansion and max-height with internal scrolling
  assert.match(css, /max-height:\s*(?:1[0-4][0-9]px|2[0-5]vh)/);
  assert.match(css, /overflow-y:\s*auto/);

  // Programmatic focus outline distinction (not looking like an active text input box)
  assert.match(css, /\[tabindex=["']-1["']\]:focus:not\(:focus-visible\)|(?:turn-group|live-turn):focus/);

  // Safe area padding for mobile
  assert.match(css, /env\(safe-area-inset-bottom\)/);
});

test('App.vue consultation composer arranges upload and send on single compact toolbar row with subtle hints', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Consultation composer dock exists
  assert.match(appVue, /id="live-composer-dock"/);
  assert.match(appVue, /live-case-composer-dock/);

  // Upload and send actions exist within compact toolbar
  assert.match(appVue, /live-composer-toolbar/);
  assert.match(appVue, /live-file-input/);
  assert.match(appVue, /case-send/);
  assert.match(appVue, /live-count/);
  assert.match(appVue, /live-compose-hint/);

  // Shortcut checks for Ctrl/Cmd+Enter send vs Enter newline
  assert.match(appVue, /event\.ctrlKey\s*\|\|\s*event\.metaKey/);
});
