import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';

let server, responseError;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
  ({ responseError } = await server.ssrLoadModule('/src/api/http.js'));
});
after(async () => { await server?.close(); });

test('missing document goal uses a fixed helpful message without reflecting server text', async () => {
  const error = await responseError(Response.json({ detail: {
    code: 'document_request_required', message: 'UNTRUSTED_SERVER_DETAIL',
  } }, { status: 422 }));
  assert.equal(error.code, 'document_request_required');
  assert.match(error.userMessage, /希望/);
  assert.doesNotMatch(error.userMessage, /UNTRUSTED_SERVER_DETAIL/);
});

for (const detail of [
  'UNTRUSTED_SERVER_DETAIL',
  [{ loc: ['body'], msg: 'Value error, UNTRUSTED_SERVER_DETAIL', input: 'synthetic-sensitive-input' }],
  { code: 'request_validation', message: 'UNTRUSTED_SERVER_DETAIL' },
]) {
  test(`unrelated 422 stays sanitized (${Array.isArray(detail) ? 'array' : typeof detail})`, async () => {
    const error = await responseError(Response.json({ detail }, { status: 422 }));
    assert.doesNotMatch(error.userMessage, /UNTRUSTED_SERVER_DETAIL|synthetic-sensitive-input/);
  });
}

test('unrelated validation text containing 希望 is not treated as a missing document goal', async () => {
  const error = await responseError(Response.json({ detail: [
    { loc: ['body', 'sender'], msg: '希望联系人的名称不能换行' },
  ] }, { status: 422 }));
  assert.notEqual(error.code, 'document_request_required');
  assert.doesNotMatch(error.userMessage, /希望对方或接收单位处理什么/);
});
