import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp, h } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let docCompApi;
let DocumentComparisonTool;
let DocumentComparisonResults;
let ToolsWorkspace;
const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  docCompApi = await server.ssrLoadModule('/src/api/document-comparison.ts');
  DocumentComparisonTool = (
    await server.ssrLoadModule('/src/components/tools/DocumentComparisonTool.vue')
  ).default;
  DocumentComparisonResults = (
    await server.ssrLoadModule('/src/components/tools/DocumentComparisonResults.vue')
  ).default;
  ToolsWorkspace = (
    await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')
  ).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

beforeEach(() => {
  globalThis.fetch = originalFetch;
});

// --- Test Suite 1: Request & Side Validation ---

test('Document Comparison API: validates text inputs, character count, and line counts', () => {
  // Valid text payload
  const valid = docCompApi.validateComparisonRequest({
    before: { name: '前版合同', text: '甲方应退还押金。\n第二条 房屋完好。' },
    after: { name: '后版合同', text: '甲方应退还押金与预付款。\n第二条 房屋完好。' },
  });
  assert.equal(valid.before.name, '前版合同');
  assert.equal(valid.before.text, '甲方应退还押金。\n第二条 房屋完好。');
  assert.equal(valid.after.name, '后版合同');

  // Trailing empty line counts towards line count
  const countRes = docCompApi.normalizeTextAndCount('第一行\r\n第二行\r\n');
  assert.equal(countRes.normalized, '第一行\n第二行\n');
  assert.equal(countRes.lineCount, 3); // 2 lines + 1 trailing empty line
  assert.equal(countRes.charCount, 8);

  // Rejects empty name
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '   ', text: '内容' },
        after: { name: '后版', text: '内容' },
      }),
    /between 1 and 120/
  );

  // Rejects empty text
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: '' },
        after: { name: '后版', text: '内容' },
      }),
    /text cannot be empty/
  );

  // Rejects whitespace-only text
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: '   \n  \t  \n   ' },
        after: { name: '后版', text: '内容' },
      }),
    /text cannot be empty/
  );

  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: '内容' },
        after: { name: '后版', text: '     ' },
      }),
    /text cannot be empty/
  );

  // Non-empty text preserves original whitespace, indentations, and trailing newlines
  const indentedText = '  第一条 原始条款。\n\n  第二条 约定条款。\n';
  const preserved = docCompApi.validateComparisonRequest({
    before: { name: '前版', text: indentedText },
    after: { name: '后版', text: indentedText },
  });
  assert.equal(preserved.before.text, indentedText);
  assert.equal(preserved.after.text, indentedText);

  // Rejects text exceeding 12000 chars
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: 'x'.repeat(12001) },
        after: { name: '后版', text: '内容' },
      }),
    /exceeds 12000 characters/
  );

  // Rejects text exceeding 500 lines
  const lines501 = Array(501).fill('行').join('\n');
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: lines501 },
        after: { name: '后版', text: '内容' },
      }),
    /exceeds 500 lines/
  );
});

test('Document Comparison API: enforces mutual exclusivity of text and attachment_id', () => {
  // Valid attachment request
  const validAtt = docCompApi.validateComparisonRequest({
    before: { name: '前版', attachment_id: 'att-1' },
    after: { name: '后版', attachment_id: 'att-2' },
  });
  assert.equal(validAtt.before.attachment_id, 'att-1');
  assert.equal(validAtt.after.attachment_id, 'att-2');

  // Valid mixed request (before attachment, after text)
  const mixed = docCompApi.validateComparisonRequest({
    before: { name: '前版', attachment_id: 'att-1' },
    after: { name: '后版', text: '修改正文' },
  });
  assert.equal(mixed.before.attachment_id, 'att-1');
  assert.equal(mixed.after.text, '修改正文');

  // Both text and attachment on same side is strictly rejected
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: '正文', attachment_id: 'att-1' },
        after: { name: '后版', text: '正文' },
      }),
    /mutually exclusive/
  );

  // Neither text nor attachment is rejected
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版' },
        after: { name: '后版', text: '正文' },
      }),
    /either text or attachment_id must be provided/
  );

  // Empty attachment_id is rejected
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', attachment_id: '   ' },
        after: { name: '后版', text: '正文' },
      }),
    /must be a non-empty string/
  );
});

test('Document Comparison API: strictly forbids provider/AI fields', () => {
  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: '正文1' },
        after: { name: '后版', text: '正文2' },
        provider_id: 'deepseek',
      }),
    /does not accept provider fields/
  );

  assert.throws(
    () =>
      docCompApi.validateComparisonRequest({
        before: { name: '前版', text: '正文1' },
        after: { name: '后版', text: '正文2' },
        custom_provider: { base_url: 'http://localhost' },
      }),
    /does not accept provider fields/
  );
});

// --- Test Suite 2: Response Validation & Reporting ---

test('Document Comparison API: validates deterministic comparison response and hunks', () => {
  const sampleResponse = {
    comparison_mode: 'deterministic',
    before: {
      name: '初稿',
      origin: 'pasted_text',
      attachment_id: null,
      line_count: 2,
      char_count: 20,
    },
    after: {
      name: '定稿',
      origin: 'confirmed_attachment',
      attachment_id: 'att-123',
      line_count: 2,
      char_count: 22,
    },
    identical: false,
    summary: {
      changed_blocks: 1,
      added_lines: 0,
      removed_lines: 0,
      modified_before_lines: 1,
      modified_after_lines: 1,
      unchanged_lines: 1,
    },
    hunks: [
      {
        id: 'block-1',
        kind: 'unchanged',
        before_lines: [{ line_no: 1, text: '第一行相同内容' }],
        after_lines: [{ line_no: 1, text: '第一行相同内容' }],
      },
      {
        id: 'block-2',
        kind: 'modified',
        before_lines: [{ line_no: 2, text: '旧版条款' }],
        after_lines: [{ line_no: 2, text: '新版条款修改' }],
      },
    ],
    notice: '比对完成，注意行号核实。',
  };

  const validated = docCompApi.validateComparisonResponse(sampleResponse);
  assert.equal(validated.comparison_mode, 'deterministic');
  assert.equal(validated.identical, false);
  assert.equal(validated.summary.changed_blocks, 1);
  assert.equal(validated.hunks.length, 2);

  // Formats text report with all required information
  const reportText = docCompApi.formatComparisonReportAsText(validated);
  assert.match(reportText, /【文书版本对比报告】/);
  assert.match(reportText, /前版名称：初稿/);
  assert.match(reportText, /后版名称：定稿/);
  assert.match(reportText, /后版附件ID：att-123/);
  assert.match(reportText, /提示：比对完成，注意行号核实。/);
  assert.match(reportText, /旧版条款/);
  assert.match(reportText, /新版条款修改/);
});

test('Document Comparison API: handles identical documents and required wording', () => {
  const identicalResponse = {
    comparison_mode: 'deterministic',
    before: {
      name: '前版',
      origin: 'pasted_text',
      attachment_id: null,
      line_count: 1,
      char_count: 10,
    },
    after: {
      name: '后版',
      origin: 'pasted_text',
      attachment_id: null,
      line_count: 1,
      char_count: 10,
    },
    identical: true,
    summary: {
      changed_blocks: 0,
      added_lines: 0,
      removed_lines: 0,
      modified_before_lines: 0,
      modified_after_lines: 0,
      unchanged_lines: 1,
    },
    hunks: [
      {
        id: 'block-1',
        kind: 'unchanged',
        before_lines: [{ line_no: 1, text: '完全一致的内容' }],
        after_lines: [{ line_no: 1, text: '完全一致的内容' }],
      },
    ],
    notice: '',
  };

  const validated = docCompApi.validateComparisonResponse(identicalResponse);
  assert.equal(validated.identical, true);

  const reportText = docCompApi.formatComparisonReportAsText(validated);
  assert.match(reportText, /两个版本的文字一致/);
  assert.doesNotMatch(reportText, /合同安全/);
});

test('Document Comparison API: formatComparisonReportAsText exports full text with hunks, real line numbers, spaces, and trailing empty line for identical documents', () => {
  const identicalMultiLineResponse = {
    comparison_mode: 'deterministic',
    before: {
      name: '劳动合同前版',
      origin: 'pasted_text',
      attachment_id: null,
      line_count: 3,
      char_count: 28,
    },
    after: {
      name: '劳动合同后版',
      origin: 'pasted_text',
      attachment_id: null,
      line_count: 3,
      char_count: 28,
    },
    identical: true,
    summary: {
      changed_blocks: 0,
      added_lines: 0,
      removed_lines: 0,
      modified_before_lines: 0,
      modified_after_lines: 0,
      unchanged_lines: 3,
    },
    hunks: [
      {
        id: 'block-1',
        kind: 'unchanged',
        before_lines: [
          { line_no: 1, text: '  第一条 双方约定内容如下：' },
          { line_no: 2, text: '    甲方应当按月支付工资。' },
          { line_no: 3, text: '' },
        ],
        after_lines: [
          { line_no: 1, text: '  第一条 双方约定内容如下：' },
          { line_no: 2, text: '    甲方应当按月支付工资。' },
          { line_no: 3, text: '' },
        ],
      },
    ],
    notice: '测试提示',
  };

  const validated = docCompApi.validateComparisonResponse(identicalMultiLineResponse);
  assert.equal(validated.identical, true);

  const reportText = docCompApi.formatComparisonReportAsText(validated);
  // Summary statement
  assert.match(reportText, /两个版本的文字一致/);
  // Details header
  assert.match(reportText, /--- 对比详情 ---/);
  assert.match(reportText, /\[未变块 #block-1\]/);
  // Real line numbers and preserved leading whitespace
  assert.match(reportText, /前 1 \| 后 1:   第一条 双方约定内容如下：/);
  assert.match(reportText, /前 2 \| 后 2:     甲方应当按月支付工资。/);
  // Trailing empty line is outputted as real line 3
  assert.match(reportText, /前 3 \| 后 3: $/m);
});

test('Document Comparison API: rejects changed_blocks > 200 with 413 error', () => {
  assert.throws(
    () =>
      docCompApi.validateComparisonResponse({
        comparison_mode: 'deterministic',
        before: { name: 'A', origin: 'pasted_text', attachment_id: null, line_count: 1, char_count: 1 },
        after: { name: 'B', origin: 'pasted_text', attachment_id: null, line_count: 1, char_count: 1 },
        identical: false,
        summary: {
          changed_blocks: 201,
          added_lines: 201,
          removed_lines: 0,
          modified_before_lines: 0,
          modified_after_lines: 0,
          unchanged_lines: 0,
        },
        hunks: [],
        notice: '',
      }),
    /exceeds 200 limit/
  );
});

// --- Test Suite 3: Component Behavioral Guarantees ---

function createDocComparisonInstance(props = {}) {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = DocumentComparisonTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'u-1',
          sessionId: null,
          selectedProviderId: 'fake',
          ...props,
        },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  renderToString(app);
  return instance;
}

test('DocumentComparisonTool: fake provider does not block AI-free comparison', () => {
  const tool = createDocComparisonInstance({ selectedProviderId: 'fake' });
  tool.beforeText.value = '前版正文内容';
  tool.afterText.value = '后版正文内容修改';

  // Even though selectedProviderId is 'fake', canSubmit is TRUE!
  assert.equal(tool.canSubmit.value, true);
});

test('DocumentComparisonTool: canSubmit rejects whitespace-only text and accepts valid whitespace-padded text preserving body', () => {
  const tool = createDocComparisonInstance();

  // Initially empty -> canSubmit is false
  assert.equal(tool.canSubmit.value, false);

  // Whitespace-only in before -> false
  tool.beforeText.value = '   \n  \t  ';
  tool.afterText.value = '合法修改内容';
  assert.equal(tool.canSubmit.value, false);

  // Whitespace-only in after -> false
  tool.beforeText.value = '合法原始内容';
  tool.afterText.value = '     ';
  assert.equal(tool.canSubmit.value, false);

  // Both whitespace-only -> false
  tool.beforeText.value = '  \n  ';
  tool.afterText.value = '  \n  ';
  assert.equal(tool.canSubmit.value, false);

  // Valid text with indentation and trailing newline -> true
  const indentedBefore = '  第一条 原始条款内容。\n  第二条 约定。\n';
  const indentedAfter = '  第一条 修改条款内容。\n  第二条 约定。\n';
  tool.beforeText.value = indentedBefore;
  tool.afterText.value = indentedAfter;
  assert.equal(tool.canSubmit.value, true);

  // Raw text is preserved as-is without premature trimming
  assert.equal(tool.beforeText.value, indentedBefore);
  assert.equal(tool.afterText.value, indentedAfter);
});

test('DocumentComparisonTool: dirty check covers hidden mode typed text and attachments', () => {
  const tool = createDocComparisonInstance();
  assert.equal(tool.isDirty.value, false);

  // Typed text in before
  tool.beforeText.value = '一些准备比对的文本';
  assert.equal(tool.isDirty.value, true);

  // Switch beforeMode to attachment: typed text is hidden, but dirty MUST remain true!
  tool.beforeMode.value = 'attachment';
  assert.equal(tool.isDirty.value, true);

  // Reset clears dirty
  tool.reset();
  assert.equal(tool.isDirty.value, false);

  // Custom name triggers dirty
  tool.beforeName.value = '特定合同版本A';
  assert.equal(tool.isDirty.value, true);
  tool.reset();

  // Selected attachment triggers dirty
  tool.beforeAttachmentId.value = 'att-xyz';
  assert.equal(tool.isDirty.value, true);
});

test('DocumentComparisonTool: backToEdit preserves all inputs and allows immediate resubmission', () => {
  const tool = createDocComparisonInstance();
  tool.beforeName.value = '初稿';
  tool.beforeText.value = '合同第一行条款';
  tool.afterName.value = '修改稿';
  tool.afterText.value = '合同第一行条款修改';

  // Mock a completed result
  tool.result.value = {
    comparison_mode: 'deterministic',
    before: { name: '初稿', origin: 'pasted_text', attachment_id: null, line_count: 1, char_count: 7 },
    after: { name: '修改稿', origin: 'pasted_text', attachment_id: null, line_count: 1, char_count: 9 },
    identical: false,
    summary: { changed_blocks: 1, added_lines: 0, removed_lines: 0, modified_before_lines: 1, modified_after_lines: 1, unchanged_lines: 0 },
    hunks: [{ id: 'block-1', kind: 'modified', before_lines: [{ line_no: 1, text: '合同第一行条款' }], after_lines: [{ line_no: 1, text: '合同第一行条款修改' }] }],
    notice: '',
  };

  assert.equal(tool.result.value !== null, true);

  // Call backToEdit()
  tool.backToEdit();

  // Result is cleared, but inputs remain intact
  assert.equal(tool.result.value, null);
  assert.equal(tool.beforeName.value, '初稿');
  assert.equal(tool.beforeText.value, '合同第一行条款');
  assert.equal(tool.afterName.value, '修改稿');
  assert.equal(tool.afterText.value, '合同第一行条款修改');

  // Form can immediately be re-submitted
  assert.equal(tool.canSubmit.value, true);
});

test('DocumentComparisonTool: switching mode or inputs cancels and prevents late backfill', async () => {
  const tool = createDocComparisonInstance({ sessionId: null });
  tool.beforeText.value = '初始文本';
  tool.afterText.value = '修改文本';

  let resolveFetch;
  globalThis.fetch = async (url, options) => {
    return new Promise((resolve) => {
      resolveFetch = () =>
        resolve({
          ok: true,
          status: 200,
          json: async () => ({
            comparison_mode: 'deterministic',
            before: { name: '前版文书', origin: 'pasted_text', attachment_id: null, line_count: 1, char_count: 4 },
            after: { name: '后版文书', origin: 'pasted_text', attachment_id: null, line_count: 1, char_count: 4 },
            identical: true,
            summary: { changed_blocks: 0, added_lines: 0, removed_lines: 0, modified_before_lines: 0, modified_after_lines: 0, unchanged_lines: 1 },
            hunks: [],
            notice: '',
          }),
        });

      if (options?.signal) {
        options.signal.addEventListener('abort', () => {
          const err = new Error('The operation was aborted');
          err.name = 'AbortError';
          // Resolving with abort error
          resolve({
            ok: false,
            status: 499,
            json: async () => ({ message: 'Aborted' }),
          });
        });
      }
    });
  };

  // Start comparison
  const promise = tool.startComparison();
  assert.equal(tool.busy.value, true);

  // User changes mode while request is in-flight
  tool.beforeMode.value = 'attachment';

  // Simulated delayed response arrives
  if (resolveFetch) {
    resolveFetch();
  }

  await promise;

  // Because mode was switched, late response was dropped and result is NOT backfilled!
  assert.equal(tool.result.value, null);
});

test('DocumentComparisonResults: renders accessible region, toggle, buttons and hunk data tags', async () => {
  const mockResult = {
    comparison_mode: 'deterministic',
    before: { name: '版本A', origin: 'pasted_text', attachment_id: null, line_count: 2, char_count: 10 },
    after: { name: '版本B', origin: 'pasted_text', attachment_id: null, line_count: 2, char_count: 12 },
    identical: false,
    summary: { changed_blocks: 1, added_lines: 0, removed_lines: 0, modified_before_lines: 1, modified_after_lines: 1, unchanged_lines: 1 },
    hunks: [
      { id: 'block-1', kind: 'unchanged', before_lines: [{ line_no: 1, text: '无变动' }], after_lines: [{ line_no: 1, text: '无变动' }] },
      { id: 'block-2', kind: 'modified', before_lines: [{ line_no: 2, text: '前版文本' }], after_lines: [{ line_no: 2, text: '后版文本修改' }] },
    ],
    notice: '注意核实',
  };

  const app = createSSRApp({
    render() {
      return h(DocumentComparisonResults, {
        result: mockResult,
        beforeName: '版本A',
        afterName: '版本B',
      });
    },
  });

  const html = await renderToString(app);

  // Validates accessibility markers
  assert.match(html, /aria-label="文书版本对比结果"/);
  assert.match(html, /只看差异/);
  assert.match(html, /上一处变更/);
  assert.match(html, /下一处变更/);
  assert.match(html, /返回修改/);
  assert.match(html, /复制对比报告/);
  assert.match(html, /下载对比报告 \(TXT\)/);
  assert.match(html, /data-hunk-id="block-2"/);
  assert.match(html, /后版文本修改/);
});

test('DocumentComparisonTool: renders accessible regions, textareas, name inputs and start button', async () => {
  const app = createSSRApp({
    render() {
      return h(DocumentComparisonTool, {
        generation: 1,
        identity: 'local',
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /aria-label="文书版本对比工具"/);
  assert.match(html, /aria-label="前版输入"/);
  assert.match(html, /aria-label="后版输入"/);
  assert.match(html, /id="compare-before-name"/);
  assert.match(html, /id="compare-after-name"/);
  assert.match(html, /id="compare-before-text"/);
  assert.match(html, /id="compare-after-text"/);
  assert.match(html, /开始对比/);
  assert.match(html, /本地比对 \/ 免AI/);
});

test('ToolsWorkspace and App.vue: include comparison tool and rail button', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // App.vue leftmost icon rail has comparison button
  assert.match(appVue, /aria-label="文书版本对比"/);
  assert.match(appVue, /switchTool\('comparison'\)/);
  assert.match(appVue, /<GitCompare[\s\S]*?class="rail-item-name">对比<\/span>/);

  // ToolsWorkspace supports comparison
  const app = createSSRApp({
    render() {
      return h(ToolsWorkspace, {
        activeTool: 'comparison',
        generation: 1,
        identity: 'local',
      });
    },
  });

  const html = await renderToString(app);
  assert.match(html, /文书版本对比工具/);
  assert.match(html, /版本对比/);
});

test('DocumentComparisonTool: renders clear confirmation modal with title and action buttons in default slot', async () => {
  const originalSetup = DocumentComparisonTool.setup;
  try {
    DocumentComparisonTool.setup = (props, ctx) => {
      const bindings = originalSetup(props, ctx);
      bindings.clearModalOpen.value = true;
      return bindings;
    };

    const app = createSSRApp({
      render() {
        return h(DocumentComparisonTool, {
          generation: 1,
          identity: 'local',
        });
      },
    });

    const html = await renderToString(app);

    // Modal title renders correctly
    assert.match(html, /确认清空内容/);
    // Modal actions wrapper class
    assert.match(html, /class="live-modal-actions"/);
    // Both cancel and confirm clear buttons are rendered in DOM
    assert.match(html, /<button[^>]*class="live-button"[^>]*>\s*取消\s*<\/button>/);
    assert.match(html, /<button[^>]*class="live-button live-primary"[^>]*>\s*确定清空\s*<\/button>/);
    // No #footer slot
    assert.doesNotMatch(html, /#footer/);
  } finally {
    DocumentComparisonTool.setup = originalSetup;
  }
});
