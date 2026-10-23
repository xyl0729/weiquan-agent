import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
let server, api;
const originalFetch = globalThis.fetch;
const fixture = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
const encoder = new TextEncoder();
function stream(text, size = 7) {
  const bytes = encoder.encode(text);
  return new Response(new ReadableStream({ start(controller) {
    for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size));
    controller.close();
  }}), { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } });
}
const frame = (event, data) => 'event: ' + event + '\ndata: ' + JSON.stringify(data) + '\n\n';
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
  api = await server.ssrLoadModule('/src/api/client.ts');
});
beforeEach(() => api.clearCsrfToken());
after(async () => { globalThis.fetch = originalFetch; await server?.close(); });

test('stream decodes split UTF-8, ignores heartbeats and returns validated result', async () => {
  const steps = [];
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/consult/stream');
    assert.equal(options.credentials, 'same-origin');
    assert.equal(JSON.parse(options.body).message, '押金');
    return stream(': heartbeat\n\n' + frame('stage', { step: 'understand', index: 0, label: '理解你的描述' }) + frame('result', fixture), 1);
  };
  const result = await api.consultStream({ message: '押金' }, { onStage: s => steps.push(s) });
  assert.equal(result.turn_id, fixture.turn_id);
  assert.deepEqual(steps.map(s => s.step), ['understand']);
});
test('CRLF and multi-line SSE data are accepted', async () => {
  globalThis.fetch = async () => stream('event: result\r\ndata: ' + JSON.stringify(fixture, null, 2).replaceAll('\n', '\r\ndata: ') + '\r\n\r\n');
  assert.equal((await api.consultStream({ message: '押金' })).turn_id, fixture.turn_id);
});
test('account CSRF token is held only in memory and attached to POST', async () => {
  globalThis.fetch = async () => Response.json({ csrf_token: 'x'.repeat(32) });
  await api.refreshCsrfToken();
  globalThis.fetch = async (_, options) => {
    assert.equal(new Headers(options.headers).get('X-CSRF-Token'), 'x'.repeat(32));
    return stream(frame('result', fixture));
  };
  await api.consultStream({ message: '押金' });
});
test('trial stream uses the separate route and refuses attachments before a request', async () => {
  let calls = 0;
  globalThis.fetch = async (url) => { calls++; assert.equal(url, '/api/trial/consult/stream'); return stream(frame('result', fixture)); };
  await api.consultStream({ message: '押金' }, { trial: true });
  await assert.rejects(api.consultStream({ message: '押金', attachment_ids: ['x'] }, { trial: true }));
  assert.equal(calls, 1);
});
test('pre-stream HTTP errors never display arbitrary backend text', async () => {
  globalThis.fetch = async () => Response.json({ detail: { code: 'provider_unavailable', message: 'SECRET: internal stack' } }, { status: 503 });
  await assert.rejects(api.consultStream({ message: '押金' }), e => e.status === 503 && !e.userMessage.includes('SECRET'));
});
test('SSE errors are mapped safely and never automatically retried', async () => {
  let calls = 0;
  globalThis.fetch = async () => { calls++; return stream(frame('error', { status: 429, detail: { code: 'trial_quota_exceeded', message: 'SECRET' } })); };
  await assert.rejects(api.consultStream({ message: '押金' }), e => e.status === 429 && !e.userMessage.includes('SECRET'));
  assert.equal(calls, 1);
});
test('unexpected EOF, malformed JSON and invalid result are rejected', async () => {
  for (const text of [': heartbeat\n\n', 'event: result\ndata: broken\n\n', frame('result', {})]) {
    globalThis.fetch = async () => stream(text);
    await assert.rejects(api.consultStream({ message: '押金' }));
  }
});
test('out-of-order and invalid stages cannot misreport progress', async () => {
  const stages = [];
  globalThis.fetch = async () => stream(frame('stage', { step: 'compose', index: 4, label: 'arbitrary' }) + frame('stage', { step: 'facts', index: 1, label: 'backwards' }) + frame('stage', { step: 'fake', index: 9, label: 'invalid' }) + frame('result', fixture));
  await api.consultStream({ message: '押金' }, { onStage: s => stages.push(s) });
  assert.deepEqual(stages.map(s => s.index), [4]);
  assert.equal(stages[0].label, '生成答复');
});
test('caller cancellation is preserved and not retried', async () => {
  const controller = new AbortController(); controller.abort();
  let calls = 0;
  globalThis.fetch = async () => { calls++; throw new Error('should not fetch'); };
  await assert.rejects(api.consultStream({ message: '押金' }, { signal: controller.signal }), e => e.name === 'AbortError');
  assert.equal(calls, 0);
});

test('regeneration posts to the same turn endpoint without creating a consultation', async () => {
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/sessions/' + fixture.session_id + '/turns/' + fixture.turn_id + '/regenerate');
    assert.equal(options.method, 'POST');
    assert.equal(options.body, undefined);
    return Response.json(fixture);
  };
  assert.equal((await api.regenerateTurn(fixture.session_id, fixture.turn_id)).turn_id, fixture.turn_id);
});
test('regeneration rejects a different returned turn identity', async () => {
  globalThis.fetch = async () => Response.json({ ...fixture, turn_id: '00000000-0000-4000-8000-000000000001' });
  await assert.rejects(api.regenerateTurn(fixture.session_id, fixture.turn_id));
});
test('runtime limits are opt-in and reject malformed or partial limits',async()=>{
 globalThis.fetch=async(url)=>{assert.equal(url,'/api/runtime-config?include_limits=true');return new Response(JSON.stringify({identity_mode:'local_full_test',max_message_length:650,trial_max_message_length:350}),{headers:{'Content-Type':'application/json'}});};
 assert.equal((await api.getRuntimeConfig()).max_message_length,650);
 for(const extras of [{max_message_length:650},{max_message_length:0,trial_max_message_length:350},{max_message_length:650,trial_max_message_length:'350'}]){
  globalThis.fetch=async()=>new Response(JSON.stringify({identity_mode:'local_full_test',...extras}),{headers:{'Content-Type':'application/json'}});
  await assert.rejects(api.getRuntimeConfig());
 }
});
