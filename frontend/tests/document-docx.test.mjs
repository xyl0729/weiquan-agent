import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
let server, createDocumentDocx;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
  ({ createDocumentDocx } = await server.ssrLoadModule('/src/utils/documentDocx.ts'));
});
after(async () => { await server?.close(); });

// Independent reader for uncompressed ZIP: validate every payload against its CRC.
function readZip(bytes) {
  const data = Buffer.from(bytes), files = new Map();
  let offset = 0;
  while (data.readUInt32LE(offset) === 0x04034b50) {
    assert.equal(data.readUInt16LE(offset + 8), 0);
    const size = data.readUInt32LE(offset + 18);
    const nameLength = data.readUInt16LE(offset + 26), extraLength = data.readUInt16LE(offset + 28);
    const name = data.subarray(offset + 30, offset + 30 + nameLength).toString('utf8');
    const start = offset + 30 + nameLength + extraLength;
    const content = data.subarray(start, start + size);
    let crc = 0xffffffff;
    for (const byte of content) {
      crc ^= byte;
      for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    assert.equal((crc ^ 0xffffffff) >>> 0, data.readUInt32LE(offset + 14), name);
    assert(!files.has(name)); files.set(name, content.toString('utf8'));
    offset = start + size;
  }
  assert.equal(data.readUInt32LE(offset), 0x02014b50);
  assert.equal(data.readUInt32LE(data.length - 22), 0x06054b50);
  assert.equal(data.readUInt16LE(data.length - 12), files.size);
  return files;
}

test('real DOCX preserves edited Unicode and escapes markup without executable relationships', () => {
  const bytes = createDocumentDocx('退款申请书 & <已修改>', '第一段：付款2000元。\r\n\r\n第二段：【待填写：收件人】\n保留 emoji 😀 与 A&B <xml> "引号"\n  缩进\t制表');
  const files = readZip(bytes);
  for (const file of ['[Content_Types].xml', '_rels/.rels', 'word/document.xml', 'word/styles.xml', 'word/_rels/document.xml.rels']) assert(files.has(file), file);
  const xml = files.get('word/document.xml');
  assert(xml.includes('退款申请书 &amp; &lt;已修改&gt;'));
  assert(xml.includes('【待填写：收件人】'));
  assert(xml.includes('😀'));
  assert(xml.includes('A&amp;B &lt;xml&gt;'));
  assert.match(xml, /xml:space="preserve"/);
  for (const text of files.values()) assert(!/TargetMode="External"|INCLUDETEXT|INCLUDEPICTURE|<w:instrText|<w:object|vbaProject/.test(text));
  mkdirSync('../.tmp/docx-export-qa', { recursive: true });
  writeFileSync('../.tmp/docx-export-qa/edited-chinese.docx', bytes);
});

test('blank content is rejected and invalid XML characters cannot corrupt export', () => {
  assert.throws(() => createDocumentDocx('空白', ' \n\t'));
  const xml = readZip(createDocumentDocx('测试', '正文\u0000\u0001尾部\ud800')).get('word/document.xml');
  assert(!xml.includes('\u0000')); assert(!xml.includes('\u0001'));
});

test('long multi-page document is not truncated', () => {
  const body = Array.from({ length: 160 }, (_, i) => `第${i + 1}段 这是用户核对后的事实，不得自动改写。`).join('\n');
  const bytes = createDocumentDocx('长文书', body);
  const xml = readZip(bytes).get('word/document.xml');
  assert(xml.includes('第160段'));
  assert.equal((xml.match(/这是用户核对后的事实/g) || []).length, 160);
  writeFileSync('../.tmp/docx-export-qa/long-document.docx', bytes);
});

test('paragraph and run properties follow OOXML child ordering', () => {
  const xml = readZip(createDocumentDocx('标题', '正文')).get('word/document.xml');
  for (const [, props] of xml.matchAll(/<w:pPr>([\s\S]*?)<\/w:pPr>/g)) {
    const border = props.indexOf('<w:pBdr>'), spacing = props.indexOf('<w:spacing'), align = props.indexOf('<w:jc');
    if (border >= 0 && spacing >= 0) assert(border < spacing, 'pBdr must precede spacing');
    if (align >= 0 && spacing >= 0) assert(spacing < align, 'spacing must precede jc');
  }
  for (const [, props] of xml.matchAll(/<w:rPr>([\s\S]*?)<\/w:rPr>/g)) {
    const color = props.indexOf('<w:color'), size = props.indexOf('<w:sz ');
    if (color >= 0 && size >= 0) assert(color < size, 'color must precede sz');
  }
});

test('Word export integration does not introduce replacement-character labels', () => {
  const source = readFileSync('src/components/tools/DocumentDraftTool.vue', 'utf8');
  assert(!source.includes('\ufffd'), 'Word labels and notices must remain valid readable UTF-8 Chinese');
});
