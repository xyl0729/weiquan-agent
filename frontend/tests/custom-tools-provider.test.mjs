import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { computed, createSSRApp, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let toolProviderSelection;
let MaterialCrosscheckTool;
let ToolsWorkspace;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  toolProviderSelection = await server.ssrLoadModule('/src/live/toolProviderSelection.ts');
  MaterialCrosscheckTool = (await server.ssrLoadModule('/src/components/tools/MaterialCrosscheckTool.vue')).default;
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
});

after(async () => {
  await server?.close();
});

// --- Test Suite 1: Pure Function Behavior ---

test('resolveEffectiveToolProviderId: custom API mode isolates platform provider to null', () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  // When custom API is active, platform provider selection is completely isolated (null)
  assert.equal(resolveEffectiveToolProviderId(true, 'fake'), null);
  assert.equal(resolveEffectiveToolProviderId(true, 'qwen'), null);
  assert.equal(resolveEffectiveToolProviderId(true, 'deepseek'), null);
  assert.equal(resolveEffectiveToolProviderId(true, null), null);
  assert.equal(resolveEffectiveToolProviderId(true, undefined), null);
});

test('resolveEffectiveToolProviderId: platform mode preserves original provider id', () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  // When custom API is not active, platform selection is preserved
  assert.equal(resolveEffectiveToolProviderId(false, 'fake'), 'fake');
  assert.equal(resolveEffectiveToolProviderId(false, 'qwen'), 'qwen');
  assert.equal(resolveEffectiveToolProviderId(false, 'deepseek'), 'deepseek');
  assert.equal(resolveEffectiveToolProviderId(false, null), null);
  assert.equal(resolveEffectiveToolProviderId(false, undefined), null);
});

test('isToolFakeBlocked: custom mode does not inherit fake blocking, platform fake still blocks', () => {
  const { isToolFakeBlocked } = toolProviderSelection;

  // Custom mode does NOT inherit fake blocking even if platform was on fake
  assert.equal(isToolFakeBlocked(true, 'fake'), false);
  assert.equal(isToolFakeBlocked(true, 'qwen'), false);

  // Switching back to platform fake still blocks
  assert.equal(isToolFakeBlocked(false, 'fake'), true);

  // Switching to platform real models does not block
  assert.equal(isToolFakeBlocked(false, 'deepseek'), false);
  assert.equal(isToolFakeBlocked(false, 'qwen'), false);
  assert.equal(isToolFakeBlocked(false, null), false);
});

// --- Test Suite 2: Reactive State Transition in Setup ---

test('reactive state transition: activating custom API clears fake id, deactivating restores fake id', () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  const isCustomActive = ref(false);
  const platformSelectedProviderId = ref('fake');

  const effectiveToolProviderId = computed(() =>
    resolveEffectiveToolProviderId(
      isCustomActive.value,
      platformSelectedProviderId.value
    )
  );

  // 1. Initial state: platform fake active
  assert.equal(effectiveToolProviderId.value, 'fake');

  // 2. User activates custom API: effective provider becomes null
  isCustomActive.value = true;
  assert.equal(effectiveToolProviderId.value, null);

  // 3. User deactivates custom API (switches back to platform): platform fake is restored
  isCustomActive.value = false;
  assert.equal(effectiveToolProviderId.value, 'fake');

  // 4. User changes platform model to qwen
  platformSelectedProviderId.value = 'qwen';
  assert.equal(effectiveToolProviderId.value, 'qwen');

  // 5. User re-activates custom API: isolated to null again
  isCustomActive.value = true;
  assert.equal(effectiveToolProviderId.value, null);
});

// --- Test Suite 3: MaterialCrosscheckTool Component Behavior ---

function createCrosscheckInstance(props = {}) {
  let instance;
  const app = createSSRApp({
    setup() {
      instance = MaterialCrosscheckTool.setup(
        {
          generation: 1,
          identity: 'account',
          userId: 'test-user',
          sessionId: '11111111-1111-4111-8111-111111111111',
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

test('MaterialCrosscheckTool: custom API with isolated provider (null) does NOT block submission', () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  // Platform was set to 'fake', but user enabled custom API
  const effectiveProviderId = resolveEffectiveToolProviderId(true, 'fake');
  assert.equal(effectiveProviderId, null);

  const tool = createCrosscheckInstance({
    selectedProviderId: effectiveProviderId,
    isCustomModel: true,
    customModelSnapshot: {
      provider_type: 'custom',
      base_url: 'https://api.deepseek.com',
      model: 'deepseek-chat',
      api_key: 'custom-key-123',
      data_processing_accepted: true,
      reasoning_enabled: false,
    },
    activeModelLabel: '自定义 (deepseek-chat)',
  });

  // Verify tool does not consider it fake
  assert.equal(tool.isFakeModel.value, false);
  assert.match(tool.displayModelLabel.value, /自有API \(deepseek-chat\)/);

  // Fill in required material cards
  tool.cards.value[0].text = '材料一：房屋租赁合同条款';
  tool.cards.value[1].text = '材料二：押金收据与交接单';

  // Submission must be ALLOWED under custom API
  assert.equal(tool.canSubmit.value, true);
});

test('MaterialCrosscheckTool: switching back to platform fake model blocks submission', () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  // User deactivates custom API; platform remains 'fake'
  const effectiveProviderId = resolveEffectiveToolProviderId(false, 'fake');
  assert.equal(effectiveProviderId, 'fake');

  const tool = createCrosscheckInstance({
    selectedProviderId: effectiveProviderId,
    isCustomModel: false,
    customModelSnapshot: null,
    activeModelLabel: '离线演示',
  });

  // Verify tool recognizes fake model
  assert.equal(tool.isFakeModel.value, true);
  assert.match(tool.displayModelLabel.value, /离线测试 \(fake - 不支持AI交叉核对\)/);

  // Fill in valid material cards
  tool.cards.value[0].text = '材料一：房屋租赁合同条款';
  tool.cards.value[1].text = '材料二：押金收据与交接单';

  // Submission must be BLOCKED because platform is fake
  assert.equal(tool.canSubmit.value, false);
});

// --- Test Suite 4: ToolsWorkspace SSR Rendering with Isolated Provider ---

test('ToolsWorkspace SSR: renders custom API model badge without fake warning', async () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  const effectiveProviderId = resolveEffectiveToolProviderId(true, 'fake');

  const app = createSSRApp(ToolsWorkspace, {
    activeTool: 'crosscheck',
    generation: 1,
    identity: 'account',
    userId: 'test-user',
    isCustomModel: true,
    customModelSnapshot: {
      provider_type: 'custom',
      base_url: 'https://api.deepseek.com',
      model: 'deepseek-custom',
      api_key: 'key',
      data_processing_accepted: true,
      reasoning_enabled: false,
    },
    selectedProviderId: effectiveProviderId,
    activeModelLabel: '自有API (deepseek-custom)',
  });

  const html = await renderToString(app);
  assert.match(html, /自有API \(deepseek-custom\)/);
  assert.doesNotMatch(html, /不支持AI交叉核对/);
});

test('ToolsWorkspace SSR: renders fake warning when in platform fake mode', async () => {
  const { resolveEffectiveToolProviderId } = toolProviderSelection;

  const effectiveProviderId = resolveEffectiveToolProviderId(false, 'fake');

  const app = createSSRApp(ToolsWorkspace, {
    activeTool: 'crosscheck',
    generation: 1,
    identity: 'account',
    userId: 'test-user',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: effectiveProviderId,
    activeModelLabel: '离线测试',
  });

  const html = await renderToString(app);
  assert.match(html, /不支持AI交叉核对/);
});

// --- Test Suite 5: App.vue Wiring Verification ---

test('App.vue imports resolveEffectiveToolProviderId and binds effectiveToolProviderId to ToolsWorkspace', async () => {
  const appContent = await readFile(resolve(__dirname, '../src/live/App.vue'), 'utf8');
  assert.match(appContent, /import\s*\{\s*resolveEffectiveToolProviderId\s*\}\s*from\s*['"]\.\/toolProviderSelection['"]/);
  assert.match(appContent, /resolveEffectiveToolProviderId\(\s*customModel\.isCustomActive\.value,\s*platformModels\.selectedProviderId\.value\s*\)/);
  assert.match(appContent, /:selected-provider-id="effectiveToolProviderId"/);
});
