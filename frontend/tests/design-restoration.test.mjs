import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
import { readFile } from 'node:fs/promises';
let server;
before(async () => { server = await createServer({ server: { middlewareMode:true, hmr:false, ws:false }, appType:'custom' }); });
after(async () => { await server?.close(); });
test('live plan restores the existing navigable document and interactive evidence checklist', async () => {
 const component = (await server.ssrLoadModule('/src/live/ResponseDocument.vue')).default;
 const html = await renderToString(createSSRApp(component, { response: { turn_id:'real-42', turn_kind:'initial_plan', status:'ready', verdict:{status:'ready',label:'押金应当退还',key_point:'先核对约定'}, plan:{summary:'保留凭据后协商。', evidence_now:['租赁合同原件'],actions:['书面要求退还'],limitations:[]},citations:[],limitations:[] } }));
 assert.match(html, /class="plan-document-box"/);
 assert.match(html, /role="checkbox"/);
 assert.match(html, /plan-real-42-/);
 assert.match(html, /租赁合同原件/);
});
test('homepage offers the composer before scenario shortcuts in DOM order', async () => {
 const source = await readFile(new URL('../src/live/App.vue', import.meta.url),'utf8');
 assert.ok(source.indexOf('<form id="live-composer"') < source.indexOf('<ScenarioGrid'));
 assert.doesNotMatch(source, /先把下一步弄清楚/);
});

