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

test('daily token quota validates public results and renders remaining, reserved and reset', async () => {
  const quota = { daily_token_limit: 100000, used_tokens: 23000, reserved_tokens: 10000,
    remaining_tokens: 67000, day_resets_at: '2026-11-13T16:00:00Z' };
  globalThis.fetch = async () => stream(frame('result', { ...fixture, quota }));
  assert.deepEqual((await api.consultStream({ message: '押金' })).quota, quota);
  const view = await server.ssrLoadModule('/src/live/presentation.ts');
  const label = view.quotaLabel('account', quota);
  for (const part of ['67,000', '100,000', '23,000', '10,000', '北京时间零点']) assert.ok(label.includes(part));
  globalThis.fetch = async () => stream(frame('result', { ...fixture, quota: { ...quota, remaining_tokens: 100000 } }));
  await assert.rejects(() => api.consultStream({ message: '押金' }));
});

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

test('configured long stream delivers an 89-second answer without replay', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  t.mock.method(performance, 'now', () => 0);
  let writer, calls = 0, signal;
  globalThis.fetch = async (_, options) => {
    calls++; signal = options.signal;
    return new Response(new ReadableStream({ start(controller) {
      writer = controller;
      signal.addEventListener('abort', () => controller.error(new DOMException('Aborted', 'AbortError')));
    }}), { headers: { 'Content-Type': 'text/event-stream', 'X-Consult-Timeout-Ms': '255000' } });
  };
  const pending = api.consultStream({ message: '旅游行程与宣传不符' });
  const settled = pending.then(value => value, error => error);
  for (let i = 0; i < 10; i++) await Promise.resolve();
  t.mock.timers.tick(89_000);
  if (!signal.aborted) { writer.enqueue(encoder.encode(frame('result', fixture))); writer.close(); }
  const result = await settled;
  assert.equal(result.turn_id, fixture.turn_id);
  assert.equal(calls, 1);
});

test('invalid wait budgets stay bounded and heartbeats cannot extend the deadline', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  t.mock.method(performance, 'now', () => 0);
  for (const [header, wait] of [['255000', 255000], ['Infinity', 75000], ['999999999', 75000], ['-1', 75000]]) {
    let signal, writer, calls = 0;
    globalThis.fetch = async (_, options) => {
      calls++; signal = options.signal;
      return new Response(new ReadableStream({ start(controller) {
        writer = controller;
        signal.addEventListener('abort', () => controller.error(new DOMException('Aborted', 'AbortError')));
      }}), { headers: { 'Content-Type': 'text/event-stream', 'X-Consult-Timeout-Ms': header } });
    };
    const pending = api.consultStream({ message: '核对旅游安排' });
    const settled = pending.then(value => value, error => error);
    for (let i = 0; i < 10; i++) await Promise.resolve();
    t.mock.timers.tick(wait - 1);
    assert.equal(signal.aborted, false);
    writer.enqueue(encoder.encode(': keep-alive\n\n'));
    for (let i = 0; i < 5; i++) await Promise.resolve();
    t.mock.timers.tick(1);
    const error = await settled;
    assert.equal(error.code, 'consult_timeout');
    assert.equal(error.retryable, false);
    assert.equal(calls, 1);
  }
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

test('content review HTTP errors expose fixed category guidance with bounded literal excerpts', async () => {
  for (const [category, explanation] of [
    ['unsupported_fact', /事实.*来源/], ['role_reversal', /当事人|主体|角色/],
    ['unsupported_commitment', /承诺/], ['legal_applicability', /法律|法条/],
    ['missing_condition', /条件/], ['unresolved_request', /诉求/],
    ['source_conflict', /冲突|矛盾/],
  ]) {
    const error = await api.responseError(Response.json({ detail: {
      code: 'content_review_required', message: 'SECRET MODEL ADVICE',
      review_issues: [{ category, excerpt: '待核对原文', question: 'SECRET QUESTION' }],
    } }, { status: 422 }));
    assert.equal(error.code, 'content_review_required');
    assert.equal(error.retryable, false);
    assert.equal(error.isValidationRejection, false);
    assert.match(error.userMessage, /内容核对未完成/);
    assert.match(error.userMessage, /本次未生成新结果/);
    assert.match(error.userMessage, explanation);
    assert.match(error.userMessage, /待核对原文/);
    assert.doesNotMatch(error.userMessage, /SECRET/);
  }
  const error = await api.responseError(Response.json({ detail: {
    code: 'content_review_required', review_issues: [
      { category: 'arbitrary', excerpt: 'SECRET UNKNOWN' },
      { category: 'constructor', excerpt: 'SECRET PROTOTYPE' },
      { category: ['unsupported_fact'], excerpt: 'SECRET COERCED CATEGORY' },
      { category: 'unsupported_fact', excerpt: '甲'.repeat(200) + 'SECRET TAIL', question: 'SECRET QUESTION' },
      { category: 'missing_condition', excerpt: '<script>alert("原文")</script>' },
      { category: 'source_conflict', excerpt: '第三条原文' },
      { category: 'role_reversal', excerpt: 'SECRET FOURTH' },
    ],
  } }, { status: 422 }));
  assert.match(error.userMessage, /甲{200}/);
  assert.ok(error.userMessage.includes('<script>alert("原文")</script>'));
  assert.match(error.userMessage, /第三条原文/);
  assert.doesNotMatch(error.userMessage, /SECRET/);
});

test('malformed or unknown review details never become user advice', async () => {
  for (const review_issues of ['SECRET', [{ category: 'unknown', excerpt: 'SECRET' }], [{ category: 'unsupported_fact', excerpt: { message: 'SECRET' } }]]) {
    const error = await api.responseError(Response.json({ detail: { code: 'content_review_required', review_issues } }, { status: 422 }));
    assert.match(error.userMessage, /内容核对未完成/);
    assert.doesNotMatch(error.userMessage, /SECRET|object Object/);
  }
  const error = await api.responseError(Response.json({ detail: { code: 'content_review_unavailable', message: 'SECRET FREE TEXT' } }, { status: 503 }));
  assert.match(error.userMessage, /内容核对未完成/);
  assert.match(error.userMessage, /稍后重试/);
  assert.equal(error.retryable, true);
  assert.doesNotMatch(error.userMessage, /SECRET/);
  const unknown = await api.responseError(Response.json({ detail: { code: 'unknown', review_issues: [{ category: 'unsupported_fact', excerpt: 'SECRET' }] } }, { status: 422 }));
  assert.doesNotMatch(unknown.userMessage, /SECRET/);
});

test('SSE content review rejection preserves safe issues and never returns a later candidate', async () => {
  let calls = 0;
  globalThis.fetch = async () => { calls++; return stream(frame('error', { status: 422, detail: {
    code: 'content_review_required', message: 'SECRET MODEL ADVICE',
    review_issues: [{ category: 'role_reversal', excerpt: '出租人与承租人', question: 'SECRET QUESTION' }],
  } }) + frame('result', fixture)); };
  await assert.rejects(api.consultStream({ message: '押金' }), error => {
    assert.equal(error.status, 422);
    assert.match(error.userMessage, /出租人与承租人/);
    assert.doesNotMatch(error.userMessage, /SECRET/);
    return true;
  });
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
test('ApiError isValidationRejection classifies whitelisted codes without generalizing all 4xx', () => {
  assert.equal(new api.ApiError({ code: 'invalid_request', message: '', userMessage: '' }).isValidationRejection, true);
  assert.equal(new api.ApiError({ code: 'request_validation', message: '', userMessage: '' }).isValidationRejection, true);
  assert.equal(new api.ApiError({ code: 'invalid_provider', message: '', userMessage: '' }).isValidationRejection, true);
  assert.equal(new api.ApiError({ code: 'provider_configuration', status: 503, message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'provider_configuration', message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'offline', message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'consult_timeout', message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'invalid_response', message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'case_no_progress', status: 409, message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'consultation_conflict', status: 409, message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'session_not_found', status: 422, message: '', userMessage: '' }).isValidationRejection, false);
  assert.equal(new api.ApiError({ code: 'request_validation', status: 500, message: '', userMessage: '' }).isValidationRejection, false);
});

test('known token quota rejection does not require duplicate-submission recovery', async () => {
  const view = await server.ssrLoadModule('/src/live/presentation.ts');
  assert.equal(view.requiresSubmissionRecovery(new api.ApiError({ code:'daily_token_quota_exceeded',
    status:429, message:'', userMessage:'' })), false);
  assert.equal(view.requiresSubmissionRecovery(new api.ApiError({ code:'network_error',
    status:0, message:'', userMessage:'' })), true);
});
