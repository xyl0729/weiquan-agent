import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
let server;
before(async () => { server = await createServer({ server:{middlewareMode:true,hmr:false,ws:false}, appType:'custom' }); });
after(async () => { await server?.close(); });
async function info(usage, degraded=false) {
 const { generationDisclosure } = await server.ssrLoadModule('/src/live/generationDisclosure.ts');
 return generationDisclosure({usage,degraded});
}
test('simulation is never claimed as a real model call even with synthetic usage',async () => {
 assert.equal((await info({provider:'fake',total_tokens:123})).kind,'simulation');
 assert.equal((await info({provider:'fake',total_tokens:123},true)).kind,'simulation');
});
test('positive recorded real provider usage confirms participation, not authorship',async () => {
 assert.equal((await info({provider:'deepseek',total_tokens:123})).kind,'participated');
 assert.equal((await info({provider:'deepseek',total_tokens:123},true)).kind,'degraded-participated');
});
test('configuration and request id alone do not prove execution or no execution',async () => {
 for(const usage of [undefined,{provider:'deepseek',total_tokens:0,request_id:'present'}, {provider:'unknown',total_tokens:12}, {provider:'deepseek',total_tokens:-1}]) {
  assert.equal((await info(usage)).kind,'unknown');
 }
 assert.equal((await info({provider:'deepseek',total_tokens:0},true)).kind,'degraded-unknown');
});
test('local provider with case-review-v1 and case-clarification-v1 confirms local execution without model', async () => {
 const review = await info({ provider: 'local', model: 'case-review-v1' });
 assert.equal(review.kind, 'local-review');
 assert.match(review.label, /案情确认/);
 assert.match(review.label, /未调用大模型/);
 assert.notEqual(review.kind, 'simulation');
 assert.notEqual(review.kind, 'unknown');

 const clar = await info({ provider: 'local', model: 'case-clarification-v1' });
 assert.equal(clar.kind, 'local-clarification');
 assert.match(clar.label, /澄清/);
 assert.match(clar.label, /未调用大模型/);
 assert.notEqual(clar.kind, 'simulation');
 assert.notEqual(clar.kind, 'unknown');
});
test('disclosure renders no raw model, request identifier or accounting data',async () => {
 const component=(await server.ssrLoadModule('/src/live/GenerationDisclosure.vue')).default;
 const html=await renderToString(createSSRApp(component,{response:{usage:{provider:'deepseek',model:'private-model-name',request_id:'private-request-id',total_tokens:1234567,estimated_cost_usd:99},degraded:false}}));
 assert.match(html,/<details/);
 assert.doesNotMatch(html,/private-model-name|private-request-id|1234567|99/);
});
