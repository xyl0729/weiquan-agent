import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';

let server;
let parseSafeMarkdown;
let parseInlineTokens;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  const formatMod = await server.ssrLoadModule('/src/utils/format.ts');
  parseSafeMarkdown = formatMod.parseSafeMarkdown;
  parseInlineTokens = formatMod.parseInlineTokens;
});

after(async () => {
  await server?.close();
});

test('parseInlineTokens: extracts bold and plain text, leaves malicious HTML as plain text', () => {
  const tokens = parseInlineTokens('根据**民法典**第五百八十二条规定，<img onerror="alert(1)">为恶意内容。');
  assert.deepEqual(tokens, [
    { type: 'text', text: '根据' },
    { type: 'bold', text: '民法典' },
    { type: 'text', text: '第五百八十二条规定，<img onerror="alert(1)">为恶意内容。' },
  ]);
});

test('parseInlineTokens: handles newlines as br tokens', () => {
  const tokens = parseInlineTokens('第一行内容\n第二行**重点**');
  assert.deepEqual(tokens, [
    { type: 'text', text: '第一行内容' },
    { type: 'br' },
    { type: 'text', text: '第二行' },
    { type: 'bold', text: '重点' },
  ]);
});

test('parseInlineTokens: unclosed asterisks remain plain text', () => {
  const tokens = parseInlineTokens('**未闭合粗体内容');
  assert.deepEqual(tokens, [
    { type: 'text', text: '**未闭合粗体内容' },
  ]);
});

test('parseSafeMarkdown: parses headings, paragraphs, and numbered lists', () => {
  const input = [
    '**关于宠物健康纠纷的处理思路**',
    '',
    '购买宠物后短时间内发病，消费者主张权利需要重点固定就医记录。',
    '',
    '1. **核对买卖合同**：确认健康保障期与约定事项。',
    '2. **保存病历发票**：就医病历与付款记录切勿遗失。',
    '',
    '若商家拒绝沟通，可向12315投诉。',
  ].join('\n');

  const blocks = parseSafeMarkdown(input);
  assert.equal(blocks.length, 4);

  // Block 0: Heading
  assert.equal(blocks[0].type, 'paragraph');
  assert.equal(blocks[0].isHeading, true);
  assert.deepEqual(blocks[0].inlines, [{ type: 'bold', text: '关于宠物健康纠纷的处理思路' }]);

  // Block 1: Paragraph
  assert.equal(blocks[1].type, 'paragraph');
  assert.equal(blocks[1].isHeading, undefined);
  assert.equal(blocks[1].inlines[0].text, '购买宠物后短时间内发病，消费者主张权利需要重点固定就医记录。');

  // Block 2: Ordered list
  assert.equal(blocks[2].type, 'ordered-list');
  assert.equal(blocks[2].items.length, 2);
  assert.equal(blocks[2].items[0].number, '1');
  assert.deepEqual(blocks[2].items[0].inlines, [
    { type: 'bold', text: '核对买卖合同' },
    { type: 'text', text: '：确认健康保障期与约定事项。' },
  ]);
  assert.equal(blocks[2].items[1].number, '2');
  assert.deepEqual(blocks[2].items[1].inlines, [
    { type: 'bold', text: '保存病历发票' },
    { type: 'text', text: '：就医病历与付款记录切勿遗失。' },
  ]);

  // Block 3: Final Paragraph
  assert.equal(blocks[3].type, 'paragraph');
  assert.equal(blocks[3].inlines[0].text, '若商家拒绝沟通，可向12315投诉。');
});

test('parseSafeMarkdown: Chinese list markers like 1、 2、', () => {
  const input = '1、第一步\n2、第二步';
  const blocks = parseSafeMarkdown(input);
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, 'ordered-list');
  assert.equal(blocks[0].items.length, 2);
  assert.equal(blocks[0].items[0].number, '1');
  assert.equal(blocks[0].items[0].inlines[0].text, '第一步');
  assert.equal(blocks[0].items[1].number, '2');
  assert.equal(blocks[0].items[1].inlines[0].text, '第二步');
});

test('parseSafeMarkdown: bullet lists with - or *', () => {
  const input = '- 项目一\n- 项目二';
  const blocks = parseSafeMarkdown(input);
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, 'unordered-list');
  assert.equal(blocks[0].items.length, 2);
  assert.equal(blocks[0].items[0].inlines[0].text, '项目一');
  assert.equal(blocks[0].items[1].inlines[0].text, '项目二');
});

test('parseSafeMarkdown: empty or null returns empty array', () => {
  assert.deepEqual(parseSafeMarkdown(null), []);
  assert.deepEqual(parseSafeMarkdown(''), []);
  assert.deepEqual(parseSafeMarkdown('   \n\n  '), []);
});
