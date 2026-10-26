import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp, reactive } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let MaterialImportDialog;

before(async () => {
  const root = process.cwd().replace(/\\/g, '/').endsWith('frontend')
    ? process.cwd()
    : `${process.cwd()}/frontend`;
  server = await createServer({
    root,
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  MaterialImportDialog = (
    await server.ssrLoadModule('/src/components/tools/MaterialImportDialog.vue')
  ).default;
});

after(async () => {
  await server?.close();
});

test('MaterialImportDialog template: editable textarea "拟证明目的" between name and notes with v-model, maxlength 500, disabled busy, and hint', async () => {
  const vueContent = await readFile(
    new URL('../src/components/tools/MaterialImportDialog.vue', import.meta.url),
    'utf8'
  );

  // Prohibit v-html for security
  assert.doesNotMatch(vueContent, /v-html/, 'Must not use v-html');

  // Verify label is exactly '拟证明目的' for root get_by_label('拟证明目的', exact=True)
  assert.match(
    vueContent,
    /<label\s+[^>]*:for="['"]ev-purpose-['"]\s*\+\s*ev\.id"[^>]*>拟证明目的<\/label>/,
    'Must have label "拟证明目的" targeting ev-purpose-<id>'
  );

  // Verify textarea attributes: id, v-model="ev.purpose", maxlength="500", :disabled="busy", placeholder
  assert.match(
    vueContent,
    /<textarea\b[^>]*:id="['"]ev-purpose-['"]\s*\+\s*ev\.id"[^>]*>/,
    'Textarea must have matching id ev-purpose-<id>'
  );
  assert.match(
    vueContent,
    /<textarea\b[^>]*\bv-model="ev\.purpose"[^>]*>/,
    'Textarea must bind v-model="ev.purpose"'
  );
  assert.match(
    vueContent,
    /<textarea\b[^>]*\bmaxlength="500"[^>]*>/,
    'Textarea must enforce maxlength="500"'
  );
  assert.match(
    vueContent,
    /<textarea\b[^>]*:disabled="busy"[^>]*>/,
    'Textarea must bind :disabled="busy"'
  );
  assert.match(
    vueContent,
    /<textarea\b[^>]*\bplaceholder="需与原件核对"[^>]*>/,
    'Textarea must have placeholder hint "需与原件核对"'
  );

  // Ensure textarea is positioned between ev-name and ev-notes without rewriting dialog layout
  const nameMatch = vueContent.indexOf("'ev-name-' + ev.id");
  const purposeMatch = vueContent.indexOf("'ev-purpose-' + ev.id");
  const notesMatch = vueContent.indexOf("'ev-notes-' + ev.id");

  assert.ok(nameMatch !== -1, 'Must contain ev-name-');
  assert.ok(purposeMatch !== -1, 'Must contain ev-purpose-');
  assert.ok(notesMatch !== -1, 'Must contain ev-notes-');
  assert.ok(
    nameMatch < purposeMatch && purposeMatch < notesMatch,
    '拟证明目的 textarea must be strictly between 证据名称 and 证据备注'
  );

  // Styling: import-textarea has 324px non-overflow styles (width 100%, box-sizing border-box, max-width 100%, resize vertical)
  assert.match(vueContent, /\.import-textarea\s*\{[^}]*resize:\s*vertical/, 'Must have resize: vertical');
  assert.match(vueContent, /\.import-textarea\s*\{[^}]*box-sizing:\s*border-box/, 'Must have box-sizing: border-box');
  assert.match(vueContent, /\.import-textarea\s*\{[^}]*max-width:\s*100%/, 'Must have max-width: 100%');
});

test('MaterialImportDialog SSR: renders initial purpose value, label association, and respects busy=false', async () => {
  const candidate = {
    id: 'test-ev-1',
    source_id: 'src-1',
    name: '微信聊天记录截图',
    purpose: '拟证明押金约定及退还承诺事实',
    notes: '第1段至第3段记录',
    status: 'collected',
    attachment_id: null,
    origin: 'pasted_text',
    isBoundToCurrent: false,
    boundNotice: '粘贴文本仅存为个人笔记',
    selected: true,
    paragraphs: [{ index: 1, text: '2026年3月1日约定押金退还事宜。' }],
  };

  const app = createSSRApp(MaterialImportDialog, {
    modelValue: true,
    sessionId: 'session-123',
    targetCaseTitle: '房屋租赁纠纷案件',
    evidenceCandidates: [candidate],
    dateCandidates: [],
    busy: false,
  });

  const html = await renderToString(app);

  // Exact label for root test expectation (ignoring scoped css data-v attribute)
  const labelMatch = html.match(/<label\b([^>]*)>(.*?)<\/label>/s);
  assert.match(
    html,
    /<label\b[^>]*for="ev-purpose-test-ev-1"[^>]*>\s*拟证明目的\s*<\/label>/,
    'Label text must exactly match 拟证明目的'
  );

  // Verify exact text content of the label is '拟证明目的'
  const matchedLabel = html.match(/<label\b[^>]*for="ev-purpose-test-ev-1"[^>]*>([\s\S]*?)<\/label>/);
  assert.ok(matchedLabel, 'Label for ev-purpose-test-ev-1 must exist');
  assert.equal(matchedLabel[1].trim(), '拟证明目的', 'Label innerText must strictly be "拟证明目的"');

  // Textarea rendered with id and value
  assert.ok(
    html.includes('id="ev-purpose-test-ev-1"'),
    'Textarea must have id="ev-purpose-test-ev-1"'
  );
  assert.ok(
    html.includes('maxlength="500"'),
    'Textarea must render maxlength="500"'
  );
  assert.ok(
    html.includes('placeholder="需与原件核对"'),
    'Textarea must render placeholder="需与原件核对"'
  );
  assert.ok(
    html.includes('拟证明押金约定及退还承诺事实'),
    'Textarea must render initial purpose text'
  );

  // Busy=false: textarea should not be disabled
  const textareaMatch = html.match(/<textarea\b[^>]*id="ev-purpose-test-ev-1"[^>]*>[\s\S]*?<\/textarea>/);
  assert.ok(textareaMatch, 'Textarea must be rendered');
  assert.doesNotMatch(textareaMatch[0], /\bdisabled\b/, 'Textarea should not be disabled when busy is false');
});

test('MaterialImportDialog SSR: disables textarea when busy=true', async () => {
  const candidate = {
    id: 'test-ev-busy',
    source_id: 'src-1',
    name: '借款合同',
    purpose: '拟证明借款事实',
    notes: '借款合同扫描件',
    status: 'collected',
    attachment_id: null,
    origin: 'pasted_text',
    isBoundToCurrent: false,
    boundNotice: '粘贴文本',
    selected: false,
    paragraphs: [],
  };

  const app = createSSRApp(MaterialImportDialog, {
    modelValue: true,
    sessionId: 'session-123',
    targetCaseTitle: '借款合同纠纷',
    evidenceCandidates: [candidate],
    dateCandidates: [],
    busy: true,
  });

  const html = await renderToString(app);
  const textareaMatch = html.match(/<textarea\b[^>]*id="ev-purpose-test-ev-busy"[^>]*>[\s\S]*?<\/textarea>/);
  assert.ok(textareaMatch, 'Textarea must be rendered');
  assert.match(textareaMatch[0], /\bdisabled\b/, 'Textarea must be disabled when busy is true');
});

test('MaterialImportDialog reactivity: updating ev.purpose is reflected in reactive evidenceCandidates', async () => {
  const state = reactive({
    evidenceCandidates: [
      {
        id: 'ev-reactivity',
        source_id: 'src-1',
        name: '打款回执',
        purpose: '初始AI拟证明目的',
        notes: '',
        status: 'collected',
        attachment_id: null,
        origin: 'pasted_text',
        isBoundToCurrent: false,
        boundNotice: '',
        selected: true,
        paragraphs: [],
      },
    ],
  });

  // Verify reactive change modifies purpose
  assert.equal(state.evidenceCandidates[0].purpose, '初始AI拟证明目的');
  state.evidenceCandidates[0].purpose = '用户人工核对修改后的拟证明目的';
  assert.equal(state.evidenceCandidates[0].purpose, '用户人工核对修改后的拟证明目的');

  const app = createSSRApp(MaterialImportDialog, {
    modelValue: true,
    sessionId: 'session-123',
    targetCaseTitle: '合同纠纷',
    evidenceCandidates: state.evidenceCandidates,
    dateCandidates: [],
    busy: false,
  });

  const html = await renderToString(app);
  assert.ok(
    html.includes('用户人工核对修改后的拟证明目的'),
    'Rendered HTML must reflect modified ev.purpose'
  );
});
