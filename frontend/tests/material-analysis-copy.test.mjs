import assert from 'node:assert/strict';
import { after, afterEach, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, reactive, h } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let MaterialAnalysisResult;
let copyTextToClipboardHelper;

const originalClipboard = globalThis.navigator?.clipboard;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  MaterialAnalysisResult = (
    await server.ssrLoadModule('/src/components/tools/MaterialAnalysisResult.vue')
  ).default;
  const toolsModule = await server.ssrLoadModule('/src/api/tools.ts');
  copyTextToClipboardHelper = toolsModule.copyTextToClipboard;
});

after(async () => {
  if (globalThis.navigator) {
    if (originalClipboard !== undefined) {
      globalThis.navigator.clipboard = originalClipboard;
    } else {
      delete globalThis.navigator.clipboard;
    }
  }
  await server?.close();
});

beforeEach(() => {
  if (typeof globalThis.navigator === 'undefined') {
    Object.defineProperty(globalThis, 'navigator', {
      value: {},
      configurable: true,
      writable: true,
    });
  }
});

afterEach(() => {
  if (globalThis.navigator) {
    if (originalClipboard !== undefined) {
      globalThis.navigator.clipboard = originalClipboard;
    } else {
      delete globalThis.navigator.clipboard;
    }
  }
});

const sampleMaterialResult = {
  mode: 'local_review',
  analysis_mode: 'ai',
  notice: 'AI材料审阅完成。',
  source_count: 1,
  sources: [
    {
      source_id: 'src-1',
      attachment_id: null,
      name: '租房协议.txt',
      origin: 'pasted_text',
      paragraphs: [
        { index: 1, text: '甲方出租房屋给乙方，押金2000元。' },
      ],
      hits: [],
      checks: [],
    },
  ],
  evidence_outline: [
    { number: 1, source_id: 'src-1', name: '租房协议', description: '证明押金约定' },
  ],
  summary: '本案涉及房屋租赁押金退还。',
  findings: [
    {
      source_id: 'src-1',
      paragraph: 1,
      quote: '甲方出租房屋给乙方，押金2000元。',
      kind: 'clause',
      title: '押金返还约定',
      explanation: '协议约定租赁期满退还押金。',
      question: '租赁期满是否有交接确认？',
      suggestion: '建议保留房屋交接照片及微信聊天记录。',
      statutes: [],
    },
  ],
  next_steps: ['保留沟通证据'],
  provider_id: 'qwen',
  model: 'qwen-max',
  usage: { input_tokens: 100, output_tokens: 50, total_tokens: 150 },
  quota: null,
  law_notice: '法条仅供参考',
};

const sampleContractResult = {
  notice: '合同审查完成。',
  sources: [
    {
      source_id: 'src-c1',
      name: '租赁合同.txt',
      findings: [
        {
          paragraph: 1,
          quote: '违约金为总租金的50%',
          issue: '违约金约定过高',
          question: '实际损失是否能覆盖？',
          suggestion: '建议补充协商将违约金调减至合理范围。',
          kind: 'clause',
          explanation: '过高违约金可能不被裁判支持。',
          statutes: [],
        },
      ],
    },
  ],
  summary: '合同违约条款风险审查。',
  next_steps: ['重新协商违约金条款'],
  provider_id: 'qwen',
  model: 'qwen-plus',
  usage: { input_tokens: 80, output_tokens: 40, total_tokens: 120 },
  quota: null,
  law_notice: '法条仅供参考',
};

function mountViaSSRSetup(props = {}, emittedEvents = []) {
  let exposedInstance = {};
  const reactiveProps = reactive({
    type: 'material',
    materialResult: sampleMaterialResult,
    contractResult: null,
    hasActiveCase: true,
    isImported: false,
    isImportBusy: false,
    ...props,
  });

  const app = createSSRApp({ setup: () => null });
  app.provide(Symbol.for('v-scx'), { modules: new Set() });

  let setupResult;
  const origWarn = console.warn;
  console.warn = (...args) => {
    if (typeof args[0] === 'string' && args[0].includes('onBeforeUnmount')) return;
    origWarn(...args);
  };
  try {
    app.runWithContext(() => {
      setupResult = MaterialAnalysisResult.setup(
        reactiveProps,
        {
          emit: (event, ...args) => {
            emittedEvents.push({ event, args });
          },
          expose: (exp) => {
            exposedInstance = exp;
          },
        }
      );
    });
  } finally {
    console.warn = origWarn;
  }

  const instance = { ...setupResult, ...exposedInstance };
  return {
    instance,
    props: reactiveProps,
  };
}

test('copy success: directly awaits copyTextToClipboard helper and displays copied status', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });

  let writtenText = '';
  globalThis.navigator.clipboard = {
    writeText: async (text) => {
      writtenText = text;
    },
  };

  const emitted = [];
  const { instance } = mountViaSSRSetup({}, emitted);

  assert.equal(instance.copiedKey.value, null);
  assert.equal(instance.copyFailedKey.value, null);

  await instance.handleCopy('建议保留房屋交接照片及微信聊天记录。', 'mat-sug-0');

  assert.match(writtenText, /^建议保留房屋交接照片及微信聊天记录。\n\n本内容由 AI 辅助生成[^\n]+\n\n内容标识 ID：AIGC-[a-f0-9]{16}$/);
  assert.equal(instance.copiedKey.value, 'mat-sug-0');
  assert.equal(instance.copyFailedKey.value, null);

  // Timer auto-clears feedback after 2000ms
  t.mock.timers.tick(2000);
  assert.equal(instance.copiedKey.value, null);
  assert.equal(instance.copyFailedKey.value, null);
});

test('copy failure: displays concise inline failure feedback and never displays success', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });

  globalThis.navigator.clipboard = {
    writeText: async () => {
      throw new Error('NotAllowedError: Permission denied');
    },
  };

  const { instance } = mountViaSSRSetup();

  await instance.handleCopy('某些建议', 'mat-sug-0');

  // Must NOT display success
  assert.notEqual(instance.copiedKey.value, 'mat-sug-0');
  assert.equal(instance.copiedKey.value, null);
  // Must show inline failure feedback
  assert.equal(instance.copyFailedKey.value, 'mat-sug-0');

  // Timer auto-clears failure feedback after 2000ms
  t.mock.timers.tick(2000);
  assert.equal(instance.copyFailedKey.value, null);
});

test('no double write: handleCopy does not emit copy-suggestion to prevent parent duplicate write', async () => {
  globalThis.navigator.clipboard = {
    writeText: async () => {},
  };

  const emitted = [];
  const { instance } = mountViaSSRSetup({}, emitted);

  await instance.handleCopy('应对建议', 'mat-sug-0');

  // Must not emit copy-suggestion
  const copySuggestionEmits = emitted.filter((e) => e.event === 'copy-suggestion');
  assert.equal(copySuggestionEmits.length, 0, 'Must not emit copy-suggestion causing double writes');
});

test('delayed in-flight copy: cancelled when result is replaced before resolution', async () => {
  let resolveClipboard;
  const delayedPromise = new Promise((resolve) => {
    resolveClipboard = resolve;
  });

  globalThis.navigator.clipboard = {
    writeText: async () => {
      await delayedPromise;
    },
  };

  const { instance, props } = mountViaSSRSetup();

  const inFlightAction = instance.handleCopy('建议内容', 'mat-sug-0');

  // User changes / replaces result while copy is awaiting; flush: sync resets copy state synchronously
  props.materialResult = {
    ...sampleMaterialResult,
    summary: '更换后的全新材料审阅结果',
  };

  // Delayed clipboard resolves late
  resolveClipboard();
  await inFlightAction;

  // Late resolution must NOT set copiedKey or copyFailedKey
  assert.equal(instance.copiedKey.value, null);
  assert.equal(instance.copyFailedKey.value, null);
});

test('delayed in-flight copy: cancelled when type is switched before resolution', async () => {
  let resolveClipboard;
  const delayedPromise = new Promise((resolve) => {
    resolveClipboard = resolve;
  });

  globalThis.navigator.clipboard = {
    writeText: async () => {
      await delayedPromise;
    },
  };

  const { instance, props } = mountViaSSRSetup();

  const inFlightAction = instance.handleCopy('建议内容', 'mat-sug-0');

  // Switch type from material to contract; flush: sync resets copy state synchronously
  props.type = 'contract';

  resolveClipboard();
  await inFlightAction;

  assert.equal(instance.copiedKey.value, null);
  assert.equal(instance.copyFailedKey.value, null);
});

test('delayed in-flight copy: cancelled when component unmounts before resolution', async () => {
  let resolveClipboard;
  const delayedPromise = new Promise((resolve) => {
    resolveClipboard = resolve;
  });

  globalThis.navigator.clipboard = {
    writeText: async () => {
      await delayedPromise;
    },
  };

  const { instance } = mountViaSSRSetup();

  const inFlightAction = instance.handleCopy('建议内容', 'mat-sug-0');

  // Component unmounts
  if (typeof instance.unmount === 'function') {
    instance.unmount();
  } else if (typeof instance.handleUnmount === 'function') {
    instance.handleUnmount();
  }

  resolveClipboard();
  await inFlightAction;

  assert.equal(instance.copiedKey.value, null);
  assert.equal(instance.copyFailedKey.value, null);
});

test('active feedback timer: cancelled immediately upon reset or unmount without stale timer firing', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });

  globalThis.navigator.clipboard = {
    writeText: async () => {},
  };

  const { instance } = mountViaSSRSetup();

  await instance.handleCopy('应对建议', 'mat-sug-0');
  assert.equal(instance.copiedKey.value, 'mat-sug-0');

  // Unmount cancels timer and clears feedback immediately
  if (typeof instance.unmount === 'function') {
    instance.unmount();
  } else if (typeof instance.handleUnmount === 'function') {
    instance.handleUnmount();
  }
  assert.equal(instance.copiedKey.value, null);

  // Advancing timer does nothing unexpected
  t.mock.timers.tick(2000);
  assert.equal(instance.copiedKey.value, null);
});

test('contract analysis copy: works identically with contract suggestion key', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });

  let copied = '';
  globalThis.navigator.clipboard = {
    writeText: async (t) => {
      copied = t;
    },
  };

  const { instance } = mountViaSSRSetup({
    type: 'contract',
    materialResult: null,
    contractResult: sampleContractResult,
  });

  await instance.handleCopy('建议补充协商将违约金调减至合理范围。', 'con-sug-src-c1-0');

  assert.match(copied, /^建议补充协商将违约金调减至合理范围。\n\n本内容由 AI 辅助生成[^\n]+\n\n内容标识 ID：AIGC-[a-f0-9]{16}$/);
  assert.equal(instance.copiedKey.value, 'con-sug-src-c1-0');
  assert.equal(instance.copyFailedKey.value, null);

  t.mock.timers.tick(2000);
  assert.equal(instance.copiedKey.value, null);
});

test('rendered template: provides accessible inline feedback and prohibits v-html', async () => {
  const app = createSSRApp({
    render() {
      return h(MaterialAnalysisResult, {
        type: 'material',
        materialResult: sampleMaterialResult,
      });
    },
  });

  const html = await renderToString(app);

  // Prohibits v-html
  assert.ok(!html.includes('v-html'), 'Must not contain v-html');
  // Copy button has aria-label and aria-live status
  assert.ok(html.includes('copy-btn'), 'Renders copy-btn');
  assert.ok(html.includes('复制建议'), 'Renders initial button text');
  assert.ok(html.includes('aria-live="polite"'), 'Renders accessible aria-live polite feedback');
});

test('same-tick A->B->A props mutation: flush sync immediately clears feedback and cancels in-flight copy', async () => {
  let resolveClipboard;
  const delayedPromise = new Promise((resolve) => {
    resolveClipboard = resolve;
  });

  globalThis.navigator.clipboard = {
    writeText: async () => {
      await delayedPromise;
    },
  };

  const { instance, props } = mountViaSSRSetup();

  const originalResult = props.materialResult;
  const tempResult = {
    ...sampleMaterialResult,
    summary: '同tick临时切换材料',
  };

  const inFlightAction = instance.handleCopy('测试建议', 'mat-sug-0');

  // Same tick mutation: A -> B -> A
  props.materialResult = tempResult;
  props.materialResult = originalResult;

  resolveClipboard();
  await inFlightAction;

  assert.equal(instance.copiedKey.value, null, 'Must not retain feedback after same-tick A->B->A change');
  assert.equal(instance.copyFailedKey.value, null);
});

test('same-tick A->B->A props mutation: flush sync immediately resets active copied feedback', async () => {
  globalThis.navigator.clipboard = {
    writeText: async () => {},
  };

  const { instance, props } = mountViaSSRSetup();

  await instance.handleCopy('测试建议', 'mat-sug-0');
  assert.equal(instance.copiedKey.value, 'mat-sug-0', 'Feedback active after successful copy');

  const originalResult = props.materialResult;
  const tempResult = {
    ...sampleMaterialResult,
    summary: '同tick临时结果',
  };

  // Same tick mutation: A -> B -> A
  props.materialResult = tempResult;
  assert.equal(instance.copiedKey.value, null, 'Feedback reset synchronously on A -> B');
  props.materialResult = originalResult;
  assert.equal(instance.copiedKey.value, null, 'Feedback stays cleared even when restored to A');
});
