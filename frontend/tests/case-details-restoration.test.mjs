import assert from 'node:assert/strict';
import { test, before, after } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
});

after(async () => {
  await server?.close();
});

test('CaseDetails renders structured layout, dividers, and footer', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const html = await renderToString(
    createSSRApp(component, {
      latestResponse: {
        case_facts: [
          { label: '押金总额', value: '2000 元' },
          { label: '约定可扣', value: '否' },
        ],
      },
      latestPlan: {
        turn_id: 't-1',
        plan: {
          time_limit: { deadline: '2026-12-31', remaining_days: 90 },
        },
      },
    })
  );

  // Header and sections
  assert.match(html, /class="[^"]*summary-header[^"]*"/);
  assert.match(html, /<h3[^>]*class="[^"]*panel-title[^"]*"[^>]*>案件资料<\/h3>/);
  assert.match(html, /class="[^"]*summary-section[^"]*"/);
  assert.match(html, /class="[^"]*summary-dl[^"]*"/);
  assert.match(html, /class="[^"]*dl-row[^"]*"/);
  assert.match(html, /<dt[^>]*class="[^"]*dl-dt[^"]*"[^>]*>押金总额<\/dt>/);
  assert.match(html, /<dd[^>]*class="[^"]*dl-dd[^"]*"[^>]*>2000 元<\/dd>/);
  assert.match(html, /class="[^"]*panel-divider[^"]*"/);
  assert.match(html, /class="[^"]*summary-footer[^"]*"/);
  assert.match(html, /12348/);
});

test('CaseDetails hideTitle prop hides duplicate header when used in mobile drawer', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  const html = await renderToString(
    createSSRApp(component, {
      hideTitle: true,
      latestResponse: {
        case_facts: [{ label: '测试事实', value: '有效' }],
      },
    })
  );

  assert.doesNotMatch(html, /<h3[^>]*class="[^"]*panel-title[^"]*"[^>]*>案件资料<\/h3>/);
  assert.match(html, /测试事实/);
});

test('CaseDetails supports uploadDisabled and uploadHint for trial/locked usability', async () => {
  const component = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;
  
  // Disabled with trial hint
  const disabledHtml = await renderToString(
    createSSRApp(component, {
      uploadDisabled: true,
      uploadHint: '试用模式不支持上传附件',
    })
  );
  assert.match(disabledHtml, /class="[^"]*upload-material-btn[^"]*"[^>]*disabled/);
  assert.match(disabledHtml, /试用模式不支持上传附件/);
  assert.match(disabledHtml, /class="[^"]*upload-hint-text[^"]*"/);

  // Enabled without hint
  const enabledHtml = await renderToString(
    createSSRApp(component, {
      uploadDisabled: false,
    })
  );
  assert.doesNotMatch(enabledHtml, /class="[^"]*upload-material-btn[^"]*"[^>]*disabled/);
  assert.doesNotMatch(enabledHtml, /class="[^"]*upload-hint-text[^"]*"/);
});

test('CaseDetails.vue scoped CSS defines complete layout, gutters, 2-column dl, and divider', async () => {
  const source = await readFile(new URL('../src/live/CaseDetails.vue', import.meta.url), 'utf8');

  // Gutters >= 16px
  assert.match(source, /\.summary-content\s*\{[^}]*padding:\s*(?:var\(--space-4\)|(?:1[6-9]|[2-9]\d)px)/);

  // 2-column dl layout with baseline alignment
  assert.match(source, /\.dl-row\s*\{[^}]*display:\s*flex/);
  assert.match(source, /\.dl-row\s*\{[^}]*align-items:\s*baseline/);
  assert.match(source, /\.dl-dt\s*\{[^}]*flex-shrink:\s*0/);
  assert.match(source, /\.dl-dd\s*\{[^}]*word-break:\s*break-word/);

  // 1px divider border-top
  assert.match(source, /\.panel-divider\s*\{[^}]*border-top:\s*1px\s+solid/);

  // Scrollable container and non-crushing footer
  assert.match(source, /\.case-summary-panel\s*\{[^}]*overflow-y:\s*auto/);
  assert.match(source, /\.summary-footer\s*\{[^}]*margin-top:\s*auto/);

  // Typography >= 13px (no small unreadable body)
  assert.match(source, /\.dl-dt\s*\{[^}]*font-size:\s*(?:var\(--text-sm\)|(?:1[3-9]|2[0-4])px)/);
  assert.match(source, /\.dl-dd\s*\{[^}]*font-size:\s*(?:var\(--text-(?:base|sm)\)|(?:1[3-9]|2[0-4])px)/);

  // Design tokens without forbidden styles
  assert.doesNotMatch(source, /linear-gradient/);
  assert.doesNotMatch(source, /box-shadow:\s*(?!none)[^;]+;\s*[^}]*\.dl-row/);
});

test('App.vue wires CaseDetails upload permissions and mobile hideTitle exactly', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Desktop CaseDetails has upload-disabled and upload-hint, no hide-title
  const desktopMatch = appVue.match(/<aside[^>]*class="[^"]*desktop-details-col[^"]*"[\s\S]*?<CaseDetails([\s\S]*?)\/>/);
  assert.ok(desktopMatch, 'Desktop CaseDetails must be present');
  const desktopProps = desktopMatch[1];
  assert.match(desktopProps, /:upload-disabled="locked\s*\|\|\s*!canUseHistory\s*\|\|\s*attachments\.length\s*>=\s*3"/);
  assert.match(desktopProps, /:upload-hint="!canUseHistory/);
  assert.doesNotMatch(desktopProps, /hide-title/);

  // Mobile CaseDetails has upload-disabled, upload-hint, and hide-title
  const mobileMatch = appVue.match(/<Modal[\s\S]*?drawer === 'history'[\s\S]*?<CaseDetails([\s\S]*?)\/>/);
  assert.ok(mobileMatch, 'Mobile CaseDetails must be present');
  const mobileProps = mobileMatch[1];
  assert.match(mobileProps, /:upload-disabled="locked\s*\|\|\s*!canUseHistory\s*\|\|\s*attachments\.length\s*>=\s*3"/);
  assert.match(mobileProps, /:upload-hint="!canUseHistory/);
  assert.match(mobileProps, /:hide-title="true"|hide-title/);
});
