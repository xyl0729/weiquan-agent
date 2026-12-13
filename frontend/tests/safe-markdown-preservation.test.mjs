import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';

let server;
let parse;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
  parse = (await server.ssrLoadModule('/src/utils/format.ts')).parseSafeMarkdown;
});
after(async () => server?.close());

for (const text of ['2026.10.28 签订协议', '3000.50元是对方报价', '1.5倍并非已经确认的赔偿']) {
  test(`date or decimal remains visible unchanged: ${text}`, () => {
    const blocks = parse(text);
    assert.equal(blocks[0].type, 'paragraph');
    assert.equal(blocks[0].inlines.map(t => t.text || '').join(''), text);
  });
}

test('explicit list numbers remain available for faithful rendering', () => {
  const blocks = parse('3. 核对凭证\n5. 再讨论损失');
  assert.deepEqual(blocks[0].items.map(i => i.number), ['3', '5']);
});
