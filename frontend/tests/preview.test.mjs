import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp, h } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
});
after(async () => { await server?.close(); });

test('progress preview does not announce a completed plan in its header', async () => {
  const { default: CaseView } = await server.ssrLoadModule('/src/views/CaseView.vue');
  const html = await renderToString(createSSRApp(CaseView, { variant: 'progress' }));
  const header = html.match(/id="case-stage"[^>]*>[\s\S]*?<\/div>/)?.[0];
  assert.ok(header, 'case status must be rendered');
  assert.match(header, /生成中/);
  assert.doesNotMatch(header, /方案已就绪/);
});

test('two plans for the same topic have distinct section anchors', async () => {
  const { default: AssistantTurn } = await server.ssrLoadModule('/src/components/business/AssistantTurn.vue');
  const { fixtures } = await server.ssrLoadModule('/src/preview/fixtures/index.ts');
  const response = fixtures.initialPlan.response;
  const html = await renderToString(createSSRApp({ render: () => h('div', [
    h(AssistantTurn, { response }),
    h(AssistantTurn, { response: { ...response, turn_id: 'second-turn', turn_kind: 'plan_update' } }),
  ]) }));
  const ids = [...html.matchAll(/\sid="(plan-[^"]+)"/g)].map(match => match[1]);
  assert.ok(ids.length > 0);
  assert.equal(new Set(ids).size, ids.length, 'plan anchors must be unique per turn');
});
