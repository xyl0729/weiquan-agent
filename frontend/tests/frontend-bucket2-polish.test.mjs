import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readdir, readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const srcRoot = fileURLToPath(new URL('../src', import.meta.url));
const distRoot = fileURLToPath(new URL('../dist', import.meta.url));

async function listFilesRecursive(dir) {
  const entries = await readdir(dir, { withFileTypes: true });
  const results = [];
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...(await listFilesRecursive(full)));
    } else {
      results.push(full);
    }
  }
  return results;
}

function extractStyleBlocks(filePath, content) {
  if (filePath.endsWith('.css')) return content;
  const blocks = [];
  const regex = /<style\b[^>]*>([\s\S]*?)<\/style>/g;
  let match;
  while ((match = regex.exec(content)) !== null) {
    blocks.push(match[1]);
  }
  return blocks.join('\n');
}

function stripCodeComments(source) {
  // Preserve string literals while removing /* ... */ and // ... comments
  return source.replace(
    /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|\/\*[\s\S]*?\*\/|\/\/[^\r\n]*/g,
    (match, quoted) => (quoted ? match : match.replace(/[^\r\n]/g, ' '))
  );
}

const HARDCODED_COLOR_RE = /(?:rgba?|hsla?)\s*\(|#[0-9a-f]{3,8}\b/i;

// =========================================================================
// 2A: Zero hardcoded rgb/rgba/hsl/hex in business CSS/Vue/TS/JS outside tokens.css
// =========================================================================

test('Bucket 2A: zero hardcoded hex/rgb/rgba/hsl (case-insensitive) in frontend/src styles and TS/JS runtime code outside tokens.css, and tokens.css defines light+dark neutral shadow tokens', async () => {
  // Verify case-insensitive gate catches uppercase RGB()/RGBA()/HSL()/HSLA() samples
  for (const sample of ['color: RGB(18, 18, 18);', 'box-shadow: 0 1px 2px RGBA(0, 0, 0, 0.2);', 'background: HSL(0, 0%, 10%);', 'background: HSLA(0, 0%, 10%, 0.5);']) {
    assert.match(sample, HARDCODED_COLOR_RE, `Expected gate regex to catch uppercase sample: ${sample}`);
  }

  const files = await listFilesRecursive(srcRoot);
  const targetFiles = files.filter((f) => /\.(css|vue|ts|js)$/.test(f));

  const violations = [];
  for (const file of targetFiles) {
    if (file.replace(/\\/g, '/').endsWith('/styles/tokens.css')) continue;
    const content = await readFile(file, 'utf8');
    const source = /\.(css|vue)$/.test(file)
      ? stripCodeComments(extractStyleBlocks(file, content))
      : stripCodeComments(content);
    const lines = source.split(/\r?\n/);
    lines.forEach((line, idx) => {
      if (HARDCODED_COLOR_RE.test(line)) {
        violations.push(`${file}:${idx + 1} -> ${line.trim()}`);
      }
    });
  }

  assert.deepEqual(
    violations,
    [],
    `Found hardcoded color/shadow values outside tokens.css:\n${violations.join('\n')}`
  );

  // Verify tokens.css defines semantic shadow tokens for both light & dark pure-neutral themes
  const tokensCss = await readFile(new URL('../src/styles/tokens.css', import.meta.url), 'utf8');
  const darkIdx = tokensCss.indexOf(':root[data-theme="dark"]');
  assert.ok(darkIdx > 0, 'tokens.css must define :root[data-theme="dark"]');
  const lightBlock = tokensCss.slice(0, darkIdx);
  const darkBlock = tokensCss.slice(darkIdx);

  const requiredShadowTokens = [
    '--shadow-control',
    '--shadow-control-active',
    '--shadow-composer',
    '--shadow-edge-left',
    '--shadow-modal',
    '--shadow-input-focus',
  ];

  for (const token of requiredShadowTokens) {
    assert.match(lightBlock, new RegExp(`${token}:`), `Light theme missing ${token}`);
    assert.match(darkBlock, new RegExp(`${token}:`), `Dark theme missing ${token}`);
  }

  // Visual system integrity: light minimalist charcoal + pure-neutral dark mode (0 blue)
  assert.match(lightBlock, /--brand-700:\s*#171717;/);
  assert.match(lightBlock, /--brand-600:\s*#262626;/);
  assert.match(darkBlock, /--color-bg:\s*#121212;/);
  assert.match(darkBlock, /--color-surface:\s*#1c1c1c;/);
  assert.match(darkBlock, /--color-primary:\s*#f2f2f2;/);
});

// =========================================================================
// 2B: Zero templated 3px/4px border-left card bars & zero bare 14px modal radius
// =========================================================================

test('Bucket 2B: zero border-left 3px/4px bars and zero bare border-radius: 14px across frontend/src', async () => {
  const files = await listFilesRecursive(srcRoot);
  const styleFiles = files.filter((f) => /\.(css|vue)$/.test(f));

  const thickLeftViolations = [];
  const radius14Violations = [];

  for (const file of styleFiles) {
    const content = await readFile(file, 'utf8');
    const css = extractStyleBlocks(file, content);
    const lines = css.split(/\r?\n/);
    lines.forEach((line, idx) => {
      if (/border-left\s*:\s*[3-9]px\b/.test(line)) {
        thickLeftViolations.push(`${file}:style:${idx + 1} -> ${line.trim()}`);
      }
      if (/border-radius[^;]*\b14px\b/.test(line)) {
        radius14Violations.push(`${file}:style:${idx + 1} -> ${line.trim()}`);
      }
    });
  }

  assert.deepEqual(
    thickLeftViolations,
    [],
    `Found remaining heavy border-left (3px/4px+) bars:\n${thickLeftViolations.join('\n')}`
  );
  assert.deepEqual(
    radius14Violations,
    [],
    `Found remaining bare border-radius: 14px:\n${radius14Violations.join('\n')}`
  );

  // Verify semantic differentiation is preserved on BaseCard, modals, chips, and blockquote
  const [baseCard, liveCss, workbenchModal, reviewTool] = await Promise.all([
    readFile(new URL('../src/components/common/BaseCard.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/live.css', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/CaseWorkbenchModal.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/components/tools/MaterialReviewTool.vue', import.meta.url), 'utf8'),
  ]);

  assert.match(baseCard, /\.border-status-ready\s*\{[^}]*border-color:\s*var\(--color-status-ready-border\)/);
  assert.match(baseCard, /\.border-status-need_more_facts\s*\{[^}]*border-color:\s*var\(--color-status-need-border\)/);
  assert.match(baseCard, /\.border-status-escalate\s*\{[^}]*border-color:\s*var\(--color-status-escalate-border\)/);
  assert.match(baseCard, /\.border-status-info\s*\{[^}]*border-color:\s*var\(--color-info-border\)/);
  assert.match(baseCard, /\.border-status-primary\s*\{[^}]*border-color:\s*var\(--color-primary-border\)/);

  // Modals converged to var(--radius-lg) & var(--shadow-modal)
  assert.match(liveCss, /\.live-modal\s*\{[^}]*border-radius:\s*var\(--radius-lg\);[^}]*box-shadow:\s*var\(--shadow-modal\);/);
  assert.match(liveCss, /\.live-modal\.live-modal-compact\s*\{[^}]*border-radius:\s*var\(--radius-lg\);[^}]*box-shadow:\s*var\(--shadow-modal\);/);
  assert.match(workbenchModal, /\.evidence-chip\s*\{[^}]*border-radius:\s*var\(--radius-full\);/);

  // Blockquote in MaterialReviewTool converged cleanly to restrained 2px typographic bar
  assert.match(reviewTool, /\.quote-content\s*\{[^}]*border-left:\s*2px solid var\(--color-border-strong\);/);
});

// =========================================================================
// 2C: Mobile touch targets (>= 40px) & landscape safe-area-inset-left/right
// =========================================================================

test('Bucket 2C: mobile & landscape-coarse key interactive buttons enforce >= 40px touch targets, home toolbar allows narrow wrap, and containers include safe-area-inset-left/right across widths', async () => {
  const [liveCss, baseSheet, baseDrawer, caseView, appHeader, modelPicker, liveFeedback, lawSearch, historyList, toolsWorkspace] =
    await Promise.all([
      readFile(new URL('../src/live/live.css', import.meta.url), 'utf8'),
      readFile(new URL('../src/components/common/BaseSheet.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/components/common/BaseDrawer.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/views/CaseView.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/components/business/AppHeader.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/components/business/ModelPicker.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/live/LiveFeedback.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/components/tools/LawSearchTool.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/live/HistoryList.vue', import.meta.url), 'utf8'),
      readFile(new URL('../src/components/tools/ToolsWorkspace.vue', import.meta.url), 'utf8'),
    ]);

  const mobile640 = liveCss.match(/@media\s*\(\s*max-width:\s*640px\s*\)\s*\{([\s\S]*?)\n\}/)?.[1] ?? '';
  assert.ok(mobile640.length > 0, 'Expected @media (max-width: 640px) block in live.css');

  // Home composer toolbar must allow wrapping on narrow viewports (e.g. 320/324px with 3000 chars)
  assert.match(mobile640, /\.live-home-composer-wrap\s+\.live-composer-toolbar\s*\{[^}]*flex-wrap:\s*wrap;/);
  assert.doesNotMatch(mobile640, /\.live-home-composer-wrap\s+\.live-composer-toolbar\s*\{[^}]*flex-wrap:\s*nowrap;/);

  // Key interactive buttons in live.css mobile block >= 40px
  assert.match(mobile640, /\.case-header-left\s+\.back-home-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.case-header-right\s+\.drawer-toggle-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.case-workbench-header-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.live-modal\s+\.live-modal-close\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.live-theme-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.live-header nav \.live-button,\s*\.live-header nav \.live-text-button\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.live-case-composer-dock\s+\.live-upload-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(mobile640, /\.live-case-composer-dock\s+\.live-button\.live-primary\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);

  // Landscape coarse-pointer touch targets >= 40px (e.g. 844x390 coarse) & compact modal / narrow header regressions
  assert.match(liveCss, /@media\s*\(max-width:\s*360px\)\s*\{[\s\S]*?\.live-brand\s*\{[^}]*min-width:\s*0;[^}]*flex:\s*0 1 auto;[^}]*overflow:\s*hidden;/);
  assert.match(liveCss, /@media\s*\(max-width:\s*360px\)\s*\{[\s\S]*?\.live-brand\s*>\s*span\s*\{[^}]*text-overflow:\s*ellipsis;/);
  assert.match(liveCss, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.live-modal\.live-modal-compact\s+\.live-modal-close\s*\{[^}]*width:\s*40px;[^}]*height:\s*40px;[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(liveCss, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.case-workbench-header-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(modelPicker, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.model-picker-gear-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(toolsWorkspace, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.back-consult-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(toolsWorkspace, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.tools-mobile-group-tier\s+\.tool-group-tab-btn[\s\S]*?min-height:\s*40px;/);
  assert.match(liveFeedback, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.live-feedback-close\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(lawSearch, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.pager-nav-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(lawSearch, /@media\s*\(max-width:\s*480px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.page-number-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);
  assert.match(historyList, /@media\s*\(max-width:\s*640px\),\s*\(hover:\s*none\)\s*and\s*\(pointer:\s*coarse\)\s*\{[\s\S]*?\.history-more-btn\s*\{[^}]*min-width:\s*40px;[^}]*min-height:\s*40px;/);

  // Landscape safe-area-inset-left / safe-area-inset-right across top bars, composer docks, drawers, sheets, tools, overlays (base + breakpoints)
  for (const [label, css] of [
    ['live.css', liveCss],
    ['BaseSheet.vue', baseSheet],
    ['CaseView.vue', caseView],
    ['AppHeader.vue', appHeader],
    ['LiveFeedback.vue', liveFeedback],
    ['ToolsWorkspace.vue', toolsWorkspace],
  ]) {
    assert.match(css, /env\(safe-area-inset-left/, `${label} must handle env(safe-area-inset-left)`);
    assert.match(css, /env\(safe-area-inset-right/, `${label} must handle env(safe-area-inset-right)`);
  }
  // ToolsWorkspace base & <=900px rules must carry horizontal safe-area (for 844x390 landscape phones)
  assert.match(toolsWorkspace, /\.tools-navbar\s*\{[^}]*padding-left:\s*max\(20px,\s*env\(safe-area-inset-left\)\);[^}]*padding-right:\s*max\(20px,\s*env\(safe-area-inset-right\)\);/);
  assert.match(toolsWorkspace, /\.tools-content-area\s*\{[^}]*padding-left:\s*max\(28px,\s*env\(safe-area-inset-left\)\);[^}]*padding-right:\s*max\(28px,\s*env\(safe-area-inset-right\)\);/);
  assert.match(toolsWorkspace, /@media\s*\(max-width:\s*900px\)\s*\{[\s\S]*?\.tools-navbar\s*\{[^}]*padding-left:\s*max\(14px,\s*env\(safe-area-inset-left\)\);[^}]*padding-right:\s*max\(14px,\s*env\(safe-area-inset-right\)\);/);
  assert.match(liveCss, /\.live-main\.is-home\s*\{[^}]*padding-left:\s*max\(32px,\s*env\(safe-area-inset-left\)\);[^}]*padding-right:\s*max\(32px,\s*env\(safe-area-inset-right\)\);/);
  assert.match(liveCss, /\.live-case-thread\s*\{[^}]*padding-left:\s*max\(28px,\s*env\(safe-area-inset-left\)\);[^}]*padding-right:\s*max\(28px,\s*env\(safe-area-inset-right\)\);/);
  assert.match(baseDrawer, /env\(safe-area-inset-left/, 'BaseDrawer.vue must handle env(safe-area-inset-left)');
  assert.match(baseDrawer, /env\(safe-area-inset-bottom/, 'BaseDrawer.vue must handle env(safe-area-inset-bottom)');
});

// =========================================================================
// Hard Gates: All 4 Frontend Hard Gates == 0 Violations
// =========================================================================

test('Bucket 2 Hard Gates: 0 inline style/:style, 0 v-html/innerHTML/outerHTML, 0 non-tokens hex/rgb/rgba/hsl in src, 0 PreviewApp in dist', async () => {
  const files = await listFilesRecursive(srcRoot);
  const codeFiles = files.filter((f) => /\.(vue|ts|js|css)$/.test(f));

  const styleViolations = [];
  const htmlViolations = [];
  const colorViolations = [];

  for (const file of codeFiles) {
    const content = await readFile(file, 'utf8');
    if (file.endsWith('.vue')) {
      const tpl = content.match(/<template>([\s\S]*)<\/template>/)?.[1] ?? '';
      if (/\b:?style\s*=/.test(tpl) || /\bv-bind:style\b/.test(tpl)) {
        styleViolations.push(file);
      }
      if (/\bv-html\b/.test(tpl)) {
        htmlViolations.push(file);
      }
    }
    const uncommented = stripCodeComments(content);
    if (/\.\s*(?:innerHTML|outerHTML)\b/.test(uncommented)) {
      htmlViolations.push(file);
    }
    if (!file.replace(/\\/g, '/').endsWith('/styles/tokens.css')) {
      if (HARDCODED_COLOR_RE.test(uncommented)) {
        colorViolations.push(file);
      }
    }
  }

  assert.deepEqual(styleViolations, [], `Template inline style/:style found: ${styleViolations.join(', ')}`);
  assert.deepEqual(htmlViolations, [], `Unsafe HTML sink found: ${htmlViolations.join(', ')}`);
  assert.deepEqual(colorViolations, [], `Hardcoded hex/rgb/rgba/hsl outside tokens.css found: ${colorViolations.join(', ')}`);

  // Gate 4: 0 PreviewApp leakage in production build output frontend/dist (if built)
  if (existsSync(distRoot)) {
    const distFiles = await listFilesRecursive(distRoot);
    const previewLeaks = [];
    for (const df of distFiles) {
      if (!/\.(js|mjs|css|html)$/.test(df)) continue;
      const text = await readFile(df, 'utf8');
      if (text.includes('PreviewApp')) {
        previewLeaks.push(df);
      }
    }
    assert.deepEqual(previewLeaks, [], `PreviewApp leaked into frontend/dist: ${previewLeaks.join(', ')}`);
  }
});
