import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { crc32 } from 'node:zlib';
import { createServer } from 'vite';

let server, labeling, docx;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' });
  docx = await server.ssrLoadModule('/src/utils/documentDocx.ts');
});
after(async () => { await server?.close(); });

function unzip(bytes) {
  const zip = Buffer.from(bytes);
  const end = zip.length - 22;
  assert.equal(zip.readUInt32LE(end), 0x06054b50);
  const count = zip.readUInt16LE(end + 10);
  assert.equal(zip.readUInt16LE(end + 8), count);
  const directory = zip.readUInt32LE(end + 16);
  assert.equal(directory + zip.readUInt32LE(end + 12), end);
  const files = new Map();
  let entry = directory;
  let nextLocal = 0;
  for (let i = 0; i < count; i++) {
    assert.equal(zip.readUInt32LE(entry), 0x02014b50);
    assert.equal(zip.readUInt16LE(entry + 10), 0);
    const size = zip.readUInt32LE(entry + 24);
    assert.equal(zip.readUInt32LE(entry + 20), size);
    const nameLength = zip.readUInt16LE(entry + 28);
    const name = zip.toString('utf8', entry + 46, entry + 46 + nameLength);
    assert(!files.has(name));
    const local = zip.readUInt32LE(entry + 42);
    assert.equal(local, nextLocal);
    assert.equal(zip.readUInt32LE(local), 0x04034b50);
    assert.equal(zip.readUInt16LE(local + 8), 0);
    assert.equal(zip.readUInt16LE(local + 26), nameLength);
    assert.equal(zip.toString('utf8', local + 30, local + 30 + nameLength), name);
    assert.equal(zip.readUInt32LE(local + 18), size);
    assert.equal(zip.readUInt32LE(local + 22), size);
    const start = local + 30 + nameLength + zip.readUInt16LE(local + 28);
    const data = zip.subarray(start, start + size);
    assert.equal(crc32(data), zip.readUInt32LE(local + 14));
    assert.equal(crc32(data), zip.readUInt32LE(entry + 16));
    files.set(name, data.toString('utf8'));
    nextLocal = start + size;
    entry += 46 + nameLength + zip.readUInt16LE(entry + 30) + zip.readUInt16LE(entry + 32);
  }
  assert.equal(entry, end);
  assert.equal(nextLocal, directory);
  return files;
}

test('AI DOCX contains matching disclosure, standard metadata parts and escaped XML', () => {
  const files = unzip(docx.createDocumentDocx('标题 & <"稿">', '退款 & <说明> 😀', true));
  assert.equal(files.size, 7);
  const body = files.get('word/document.xml');
  const id = body.match(/内容标识 ID：([\w-]+)/)?.[1];
  assert(id);
  assert.match(body, /AI 辅助生成/);
  assert.match(body, /退款 &amp; &lt;说明&gt; 😀/);
  const core = files.get('docProps/core.xml');
  assert.match(core, /<dc:creator>[^<]+<\/dc:creator>/);
  assert.match(core, /<dc:description>[^<]+<\/dc:description>/);
  assert.match(core, /<cp:keywords>[^<]+<\/cp:keywords>/);
  assert.match(core, /<dcterms:created xsi:type="dcterms:W3CDTF">[^<]+Z<\/dcterms:created>/);
  assert(core.includes(id));
  assert(core.includes('标题 &amp; &lt;&quot;稿&quot;&gt;'));
  const custom = files.get('docProps/custom.xml');
  for (const name of ['AIGC_Label', 'AIGC_ContentID', 'AIGC_Producer', 'AIGC_Generated']) {
    assert(custom.includes(`name="${name}"`));
  }
  assert(custom.includes(`<vt:lpwstr>${id}</vt:lpwstr>`));
  assert(custom.includes('<vt:bool>true</vt:bool>'));
  const types = files.get('[Content_Types].xml');
  const rels = files.get('_rels/.rels');
  assert.match(types, /PartName="\/docProps\/core.xml" ContentType="application\/vnd.openxmlformats-package.core-properties\+xml"/);
  assert.match(types, /PartName="\/docProps\/custom.xml" ContentType="application\/vnd.openxmlformats-officedocument.custom-properties\+xml"/);
  assert.match(rels, /package\/2006\/relationships\/metadata\/core-properties" Target="docProps\/core.xml"/);
  assert.match(rels, /officeDocument\/2006\/relationships\/custom-properties" Target="docProps\/custom.xml"/);
});

test('deterministic template DOCX has no AI content properties', () => {
  const files = unzip(docx.createDocumentDocx('模板', '预填正文', false));
  assert.equal(files.size, 5);
  assert(!files.get('word/document.xml').includes('AI 辅助生成'));
  assert(!files.get('_rels/.rels').includes('docProps'));
});

test('plain text disclosure is stable and idempotent', async () => {
  labeling = await server.ssrLoadModule('/src/utils/aiLabeling.ts');
  const original = '已付 99 元\n原文 😀';
  const text = labeling.labelAiText(original);
  assert(text.startsWith(original));
  assert.match(text, /AI 辅助生成/);
  assert.match(text, /内容标识 ID：AIGC-[\w-]+/);
  assert.equal(text, labeling.labelAiText(original));
  assert.equal(text, labeling.labelAiText(text));
  assert.notEqual(text.split('内容标识 ID：')[1], labeling.labelAiText(original + '。').split('内容标识 ID：')[1]);
  const old = '【免责提示】本报告由AI核对生成，仅供线索梳理参考。';
  assert.match(labeling.labelAiText(old), /^【免责提示】[^\n]+\n\n内容标识 ID：AIGC-[a-f0-9]{16}$/);
  assert(labeling.isAiDraft('正文\n声明：本审阅分析由AI辅助工具生成，仅供参考。'));
  assert(!labeling.isAiDraft('【免责提示】本报告由AI/规则工具生成，供案件线索梳理与分析参考。'));
});
