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

test('LiveFeedback renders error, notice, and pollingNotice with accessibility roles and close buttons', async () => {
  const { default: LiveFeedback } = await server.ssrLoadModule('/src/live/LiveFeedback.vue');

  const html = await renderToString(createSSRApp(LiveFeedback, {
    error: '网络连接超时，请重试。',
    notice: '已有草稿，未覆盖。你可以直接修改咨询内容。',
    pollingNotice: '材料仍在处理中，自动核对已暂停。请稍后点击刷新状态，或移除材料。',
  }));

  // Both error and notices must be rendered
  assert.match(html, /网络连接超时，请重试。/);
  assert.match(html, /已有草稿，未覆盖。你可以直接修改咨询内容。/);
  assert.match(html, /材料仍在处理中，自动核对已暂停。请稍后点击刷新状态，或移除材料。/);

  // Accessible semantics
  assert.match(html, /role="alert"/);
  assert.match(html, /role="status"/);

  // Close buttons with accessible labels
  assert.match(html, /aria-label="关闭错误提示"/);
  assert.match(html, /aria-label="关闭提示"/);
  assert.match(html, /aria-label="关闭材料处理提示"/);

  // No emoji characters
  assert.doesNotMatch(html, /[\u{1F300}-\u{1F9FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u);
});

test('LiveFeedback renders empty when no feedback props are passed', async () => {
  const { default: LiveFeedback } = await server.ssrLoadModule('/src/live/LiveFeedback.vue');
  const html = await renderToString(createSSRApp(LiveFeedback, {}));

  assert.doesNotMatch(html, /role="alert"/);
  assert.doesNotMatch(html, /role="status"/);
  assert.doesNotMatch(html, /live-feedback-item/);
});

test('LiveFeedback stylesheet uses design tokens and does not hardcode colors', async () => {
  const source = await readFile(new URL('../src/live/LiveFeedback.vue', import.meta.url), 'utf8');

  // Verify no hardcoded hex colors like #123456 or rgb(
  assert.doesNotMatch(source, /#[0-9a-fA-F]{3,8}/);
  assert.doesNotMatch(source, /rgba?\(/);

  // Verify use of semantic tokens
  assert.match(source, /var\(--color-status-escalate/);
  assert.match(source, /var\(--color-info/);
});

test('App.vue connects LiveFeedback instead of broken ToastRegion props and avoids duplicate homepage error', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must import LiveFeedback
  assert.match(appVue, /import LiveFeedback from ['"]\.\/LiveFeedback\.vue['"]/);

  // Must not pass error/notice props to ToastRegion
  assert.doesNotMatch(appVue, /<ToastRegion[^>]*:error/);
  assert.doesNotMatch(appVue, /<ToastRegion[^>]*:notice/);

  // Must bind LiveFeedback with error, notice, and pollingNotice
  assert.match(appVue, /<LiveFeedback/);
  assert.match(appVue, /:error="error"/);
  assert.match(appVue, /:notice="notice"/);
  assert.match(appVue, /@clear-error/);
  assert.match(appVue, /@clear-notice/);

  // Notice clearing must not blindly clear attachment polling notice
  assert.doesNotMatch(appVue, /@clear-notice="[^"]*poller\.reset/);

  // Verification that fake duplicate error is not rendered on homepage
  const home = appVue.slice(appVue.indexOf('<!-- Starters / Scenario Grid'), appVue.indexOf('<!-- Consultation View State'));
  assert.doesNotMatch(home, /<p[^>]*class="live-error"/);
});
