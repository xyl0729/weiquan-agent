import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';

let server;
let usePanelWidthsModule;
let HistoryListModule;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  usePanelWidthsModule = await server.ssrLoadModule('/src/composables/usePanelWidths.ts');
  HistoryListModule = await server.ssrLoadModule('/src/live/HistoryList.vue');
});

after(async () => {
  await server?.close();
});

test('usePanelWidths exports required constants and helpers', () => {
  assert.equal(usePanelWidthsModule.DEFAULT_LEFT_WIDTH, 264);
  assert.equal(usePanelWidthsModule.DEFAULT_RIGHT_WIDTH, 340);
  assert.equal(usePanelWidthsModule.MIN_LEFT_WIDTH, 220);
  assert.equal(usePanelWidthsModule.MAX_LEFT_WIDTH, 420);
  assert.equal(usePanelWidthsModule.MIN_RIGHT_WIDTH, 260);
  assert.equal(usePanelWidthsModule.MAX_RIGHT_WIDTH, 520);
  assert.equal(usePanelWidthsModule.MIN_MAIN_WIDTH, 480);
  assert.equal(usePanelWidthsModule.ICON_RAIL_WIDTH, 56);
});

test('clamp respects lower and upper bounds', () => {
  const { clamp } = usePanelWidthsModule;
  assert.equal(clamp(200, 220, 420), 220);
  assert.equal(clamp(300, 220, 420), 300);
  assert.equal(clamp(450, 220, 420), 420);
  assert.equal(clamp(500, 300, 200), 300);
});

test('panel widths dynamic clamping with and without right panel', () => {
  const { usePanelWidths } = usePanelWidthsModule;

  // Window 1440px with right panel: 1440 - right(340) - main(480) = 620 -> clamped to MAX_LEFT(420)
  const panelsLarge = usePanelWidths({ hasConversation: () => true });
  panelsLarge.windowWidth.value = 1440;
  assert.equal(panelsLarge.hasRightPanel.value, true);
  assert.equal(panelsLarge.maxLeftWidth.value, 420);
  assert.equal(panelsLarge.effectiveLeftWidth.value, 264);

  // Window 1200px with right panel: 1200 - rail(56) - right(340) - main(480) = 324
  panelsLarge.windowWidth.value = 1200;
  assert.equal(panelsLarge.maxLeftWidth.value, 324);
  panelsLarge.preferredLeftWidth.value = 400;
  assert.equal(panelsLarge.effectiveLeftWidth.value, 324);
  assert.equal(panelsLarge.preferredLeftWidth.value, 400);

  // When window widens back to 1440px, effective left restores to 400
  panelsLarge.windowWidth.value = 1440;
  assert.equal(panelsLarge.effectiveLeftWidth.value, 400);

  // Without right panel (e.g., width 1000px):
  // "右栏消失时不限制左栏到不存在的右栏宽度。"
  const panelsNarrow = usePanelWidths({ hasConversation: () => true });
  panelsNarrow.windowWidth.value = 1000;
  assert.equal(panelsNarrow.hasRightPanel.value, false);
  // Available: 1000 - 480 = 520 -> clamped to MAX_LEFT 420
  assert.equal(panelsNarrow.maxLeftWidth.value, 420);

  // Also when hasConversation is false, right panel is not displayed
  const panelsNoConv = usePanelWidths({ hasConversation: () => false });
  panelsNoConv.windowWidth.value = 1440;
  assert.equal(panelsNoConv.hasRightPanel.value, false);
  assert.equal(panelsNoConv.maxLeftWidth.value, 420);
});

test('drag right splitter: moving left increases width', () => {
  const { usePanelWidths } = usePanelWidthsModule;
  const panels = usePanelWidths({ hasConversation: () => true });
  panels.windowWidth.value = 1440;
  panels.preferredRightWidth.value = 340;

  panels.onPointerDown('right', {
    button: 0,
    pointerType: 'mouse',
    clientX: 1000,
    pointerId: 1,
    currentTarget: { setPointerCapture() {} },
  });
  assert.equal(panels.isDragging.value, 'right');

  // Dragging left (clientX = 950, delta = 50px leftwards) -> width increases to 340 + 50 = 390
  panels.onPointerMove({ clientX: 950 });
  assert.equal(panels.preferredRightWidth.value, 390);

  // Dragging right (clientX = 1020, delta = -20px) -> width decreases to 340 - 20 = 320
  panels.onPointerMove({ clientX: 1020 });
  assert.equal(panels.preferredRightWidth.value, 320);

  panels.onPointerUp({});
  assert.equal(panels.isDragging.value, null);
});

test('keyboard navigation and double-click reset', () => {
  const { usePanelWidths } = usePanelWidthsModule;
  const panels = usePanelWidths({ hasConversation: () => true });
  panels.windowWidth.value = 1440;

  // Left splitter
  panels.onKeyDown('left', { key: 'ArrowRight', preventDefault() {} });
  assert.equal(panels.preferredLeftWidth.value, 274);
  panels.onKeyDown('left', { key: 'ArrowLeft', preventDefault() {} });
  assert.equal(panels.preferredLeftWidth.value, 264);
  panels.onKeyDown('left', { key: 'End', preventDefault() {} });
  assert.equal(panels.preferredLeftWidth.value, 420);
  panels.onKeyDown('left', { key: 'Home', preventDefault() {} });
  assert.equal(panels.preferredLeftWidth.value, 220);
  panels.resetDefault('left');
  assert.equal(panels.preferredLeftWidth.value, 264);

  // Right splitter: ArrowLeft widens (+10), ArrowRight narrows (-10)
  panels.onKeyDown('right', { key: 'ArrowLeft', preventDefault() {} });
  assert.equal(panels.preferredRightWidth.value, 350);
  panels.onKeyDown('right', { key: 'ArrowRight', preventDefault() {} });
  assert.equal(panels.preferredRightWidth.value, 340);
  panels.resetDefault('right');
  assert.equal(panels.preferredRightWidth.value, 340);
});

test('HistoryList.vue and live.css layout contract', async () => {
  const historyListVue = await readFile(new URL('../src/live/HistoryList.vue', import.meta.url), 'utf8');
  const liveCss = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // 1. History item is flex-direction: column to prevent fighting between open button and actions toolbar
  assert.match(liveCss, /\.live-history-item\s*\{[^}]*flex-direction:\s*column/);

  // 2. Title wrapping: normal white-space, word-break, no single-line nowrap cutting
  assert.match(liveCss, /\.history-item-title\s*\{[^}]*white-space:\s*normal/);
  assert.match(liveCss, /\.history-item-title\s*\{[^}]*word-break:\s*break-word/);

  // 3. Status and date: nowrap on meta row so status + clock + date stay on one single line
  assert.match(liveCss, /\.history-item-meta\s*\{[^}]*flex-wrap:\s*nowrap/);
  assert.match(liveCss, /\.history-item-meta\s*\{[^}]*white-space:\s*nowrap/);
  assert.match(liveCss, /\.history-status-indicator\s*\{[^}]*white-space:\s*nowrap/);

  // 4. "更多操作" button exists with aria-label="更多操作" and aria-expanded
  assert.match(historyListVue, /class="[^"]*history-more-btn[^"]*"[^>]*aria-label="更多操作"/);
  assert.match(historyListVue, /:aria-expanded="expandedSessionId === item\.session_id"/);

  // 5. Action toolbar appears in row 2 when expanded and retains all original button aria-labels
  assert.match(historyListVue, /v-if="expandedSessionId === item\.session_id"[^>]*class="history-row-actions"/);
  assert.match(historyListVue, /:aria-label="item\.pinned \? '取消置顶' : '置顶咨询'"/);
  assert.match(historyListVue, /aria-label="修改咨询标题"/);
  assert.match(historyListVue, /:aria-label="item\.archived \? '恢复咨询' : '归档咨询'"/);
  assert.match(historyListVue, /:aria-label="`删除咨询：\$\{item\.title\}`"/);

  // 6. No nested buttons: live-history-open does not contain another button inside it
  assert.doesNotMatch(historyListVue, /<button[^>]*class="live-history-open"[^>]*>(?:(?!<\/button>)[\s\S])*<button/);

  // 7. Touch screen accessibility: history-more-btn and history-action-btn target expansion
  assert.match(liveCss, /@media\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.history-more-btn/);
});

test('App.vue layout splitters contract', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');
  const liveCss = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // 1. App.vue imports and uses usePanelWidths composable
  assert.match(appVue, /import\s*\{\s*usePanelWidths\s*\}\s*from\s*'@\/composables\/usePanelWidths'/);
  assert.match(appVue, /const\s+panels\s*=\s*usePanelWidths/);

  // 2. Left splitter: role="separator", vertical, aria-label="调整咨询记录宽度"
  assert.match(appVue, /class="live-splitter left-splitter"/);
  assert.match(appVue, /aria-label="调整咨询记录宽度"/);
  assert.match(appVue, /role="separator"/);
  assert.match(appVue, /aria-orientation="vertical"/);

  // 3. Right splitter: role="separator", vertical, aria-label="调整案件资料宽度"
  assert.match(appVue, /class="live-splitter right-splitter desktop-details-col"/);
  assert.match(appVue, /aria-label="调整案件资料宽度"/);

  // 4. Splitter styling: 8px transparent hit area, 2px ink-blue line on hover/focus
  assert.match(liveCss, /\.live-splitter\s*\{[^}]*width:\s*8px/);
  assert.match(liveCss, /\.live-splitter\s*\{[^}]*cursor:\s*col-resize/);
  assert.match(liveCss, /\.live-splitter::after\s*\{[^}]*width:\s*2px/);
  assert.match(liveCss, /\.live-splitter:hover::after[^{]*\{[^}]*background-color:\s*var\(--color-primary\)/);

  // 5. Responsive hiding of splitters
  assert.match(liveCss, /@media\s*\(max-width:\s*900px\)\s*\{[\s\S]*?\.left-splitter\s*\{[^}]*display:\s*none\s*!important/);
  assert.match(liveCss, /@media\s*\(max-width:\s*1199px\)\s*\{[\s\S]*?\.right-splitter\s*\{[^}]*display:\s*none\s*!important/);
});
