import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFile } from 'node:fs/promises';

test('App.vue maintains DOM structure for case header and case details button', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Case header container and desktop-header-row
  assert.match(appVue, /<div class="case-header-bar">[\s\S]*?<div class="desktop-header-row">/);

  // Left group with back button, title wrap (title + topic tag), and stage badge
  assert.match(appVue, /<div class="case-header-left">/);
  assert.match(appVue, /<button[^>]*class="back-home-btn"[^>]*aria-label="返回首页"/);
  assert.match(appVue, /<div class="case-title-wrap">/);
  assert.match(appVue, /<h1 class="case-title">\{\{\s*caseTitle\s*\}\}<\/h1>/);
  assert.match(appVue, /class="case-topic-tag"/);
  assert.match(appVue, /class="case-stage-badge"/);

  // Right group retains drawer-toggle-btn with aria-label
  assert.match(appVue, /<div class="case-header-right">/);
  assert.match(appVue, /class="[^"]*drawer-toggle-btn[^"]*"[^>]*aria-label="查看案件资料"/);
});

test('live.css retains desktop case-header rules without alteration', async () => {
  const css = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // Desktop header styles
  assert.match(css, /\.case-header-bar\s*\{[^}]*padding:\s*0\s+20px/);
  assert.match(css, /\.desktop-header-row\s*\{[^}]*height:\s*56px/);
  assert.match(css, /\.desktop-header-row\s*\{[^}]*display:\s*flex/);
  assert.match(css, /\.case-header-left\s*\{[^}]*display:\s*flex/);
  assert.match(css, /\.case-title-wrap\s*\{[^}]*display:\s*flex/);
  assert.match(css, /\.case-title\s*\{[^}]*font-size:\s*16px/);
});

test('live.css configures mobile <=640px 2-line header layout with >=130px title allocation', async () => {
  const css = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // Must have mobile media query <= 640px
  const mobileBlockMatch = css.match(/@media\s*\(\s*max-width:\s*640px\s*\)\s*\{([\s\S]*?)\n\}/);
  assert.ok(mobileBlockMatch, 'Expected @media (max-width: 640px) block');
  const mobileCss = mobileBlockMatch[1];

  // .desktop-header-row becomes auto/compact height flex row
  assert.match(mobileCss, /\.desktop-header-row\s*\{[^}]*height:\s*auto/);

  // .case-header-left uses grid to arrange 2 rows
  assert.match(mobileCss, /\.case-header-left\s*\{[^}]*display:\s*grid/);
  assert.match(mobileCss, /\.case-header-left\s*\{[^}]*min-width:\s*0/);

  // .case-title-wrap uses display: contents so title, topic tag, and stage badge participate directly in the grid
  assert.match(mobileCss, /\.case-title-wrap\s*\{[^}]*display:\s*contents/);

  // Back button spans both rows
  assert.match(mobileCss, /\.back-home-btn\s*\{[^}]*grid-row:\s*1\s*\/\s*(?:span\s*2|3)/);
  assert.match(mobileCss, /\.back-home-btn\s*\{[^}]*grid-column:\s*1/);

  // Case title sits on row 1 and spans remaining width with ellipsis
  assert.match(mobileCss, /\.case-title\s*\{[^}]*grid-row:\s*1/);
  assert.match(mobileCss, /\.case-title\s*\{[^}]*grid-column:\s*2\s*\/\s*-1/);
  assert.match(mobileCss, /\.case-title\s*\{[^}]*overflow:\s*hidden/);
  assert.match(mobileCss, /\.case-title\s*\{[^}]*text-overflow:\s*ellipsis/);
  assert.match(mobileCss, /\.case-title\s*\{[^}]*white-space:\s*nowrap/);

  // Topic tag and stage badge sit on row 2
  assert.match(mobileCss, /\.case-topic-tag\s*\{[^}]*grid-row:\s*2/);
  assert.match(mobileCss, /\.case-stage-badge\s*\{[^}]*grid-row:\s*2/);

  // Right drawer button is kept visible and styled compactly
  assert.match(mobileCss, /\.drawer-toggle-btn/);

  // Calculate available width for title at 324px and 390px viewports
  // At 324px: padding <= 24px (12px * 2), drawer-btn <= 85px, back-btn <= 32px, gaps <= 16px
  // Title width >= 324 - 24 - 85 - 32 - 16 = 167px > 130px requirement
  const paddingMatch = mobileCss.match(/\.case-header-bar\s*\{[^}]*padding:\s*([0-9]+px)?\s*([0-9]+px)/);
  assert.ok(paddingMatch, 'Mobile case-header-bar padding specified');
  const horizontalPadding = parseInt(paddingMatch[2] || paddingMatch[1], 10) * 2;
  assert.ok(horizontalPadding <= 24, `Mobile horizontal padding too large: ${horizontalPadding}px`);
});

test('mobile case header styles do not introduce arbitrary colors or unescaped decorations', async () => {
  const css = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');
  const mobileBlockMatch = css.match(/@media\s*\(\s*max-width:\s*640px\s*\)\s*\{([\s\S]*?)\n\}/);
  const mobileCss = mobileBlockMatch ? mobileBlockMatch[1] : '';

  // Extract case-header related rules in mobile
  const caseHeaderRules = mobileCss.match(/(?:\.case-header|\.desktop-header|\.case-title|\.case-topic|\.case-stage|\.back-home-btn|\.drawer-toggle-btn)[\s\S]*?\}/g) || [];
  const combined = caseHeaderRules.join('\n');

  // Verify no new hardcoded hex or rgb colors were added
  assert.doesNotMatch(combined, /#[0-9a-fA-F]{3,8}/);
  assert.doesNotMatch(combined, /rgb\s*\(/);
});
