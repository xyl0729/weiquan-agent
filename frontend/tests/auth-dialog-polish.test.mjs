import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server, AuthDialogModule;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  AuthDialogModule = (await server.ssrLoadModule('/src/live/AuthDialog.vue')).default;
});

after(async () => {
  await server?.close();
});

function mockSession() {
  return {
    login: async () => {},
    initialize: async () => {},
    newCase: () => {},
    sessions: { value: [] },
  };
}

test('AuthDialog template and logic wire password eye button, compact modal, and caps lock indicator', async () => {
  const authVue = await readFile(new URL('../src/live/AuthDialog.vue', import.meta.url), 'utf8');

  // 1. Modal compact prop
  assert.match(authVue, /<Modal[^>]*\bcompact\b/);

  // 2. Lucide Eye and EyeOff imported
  assert.match(authVue, /import\s*\{[^}]*\bEye\b[^}]*\}\s*from\s*['"]lucide-vue-next['"]/);
  assert.match(authVue, /import\s*\{[^}]*\bEyeOff\b[^}]*\}\s*from\s*['"]lucide-vue-next['"]/);

  // 3. Password eye button attributes
  assert.match(authVue, /<button[^>]*type=["']button["'][^>]*class=["'][^"']*live-password-toggle[^"']*["']/);
  assert.match(authVue, /:aria-label=["']showPassword\s*\?\s*['"]隐藏密码['"]\s*:\s*['"]显示密码['"]["']/);
  assert.match(authVue, /:aria-pressed=["']showPassword\s*\?\s*['"]true['"]\s*:\s*['"]false['"]["']/);
  assert.match(authVue, /:aria-controls=["']`?\$\{fieldId\}-password`?["']/);

  // 4. Input type toggle without element destruction (same input element with dynamic :type)
  assert.match(authVue, /:type=["']showPassword\s*\?\s*['"]text['"]\s*:\s*['"]password['"]["']/);

  // 5. CapsLock detection and restrained hint
  assert.match(authVue, /getModifierState\(['"]CapsLock['"]\)/);
  assert.match(authVue, /大写锁定已开启/);

  // 6. Resets on mode switch and pending submit
  assert.match(authVue, /showPassword\.value\s*=\s*false/);
  assert.match(authVue, /capsLockOn\.value\s*=\s*false/);

  // 7. No AI-flavor long filler explanation
  assert.doesNotMatch(authVue, /使用邮箱管理咨询记录与材料/);

  // 8. Retains original titles and labels
  assert.match(authVue, /登录账户/);
  assert.match(authVue, /创建账户/);
  assert.match(authVue, /验证邮箱/);
  assert.match(authVue, /找回密码/);
  assert.match(authVue, /设置新密码/);
  assert.match(authVue, /邮箱/);
  assert.match(authVue, /密码/);
  assert.match(authVue, /邮件验证码/);
});

test('Modal.vue supports compact size prop without altering default dialogs', async () => {
  const modalVue = await readFile(new URL('../src/live/Modal.vue', import.meta.url), 'utf8');
  assert.match(modalVue, /compact\?:\s*boolean/);
  assert.match(modalVue, /live-modal-compact/);
});

test('live.css styles compact auth modal with ~400-420px width, restrained shadow, and clean eye button', async () => {
  const liveCss = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // Modal compact width between 400px and 420px
  assert.match(liveCss, /\.live-modal\.live-modal-compact[\s\S]*?max-width:\s*(40\d|41\d|420)px;/);

  // Close button no longer awkward square box
  assert.match(liveCss, /\.live-modal\.live-modal-compact\s+\.live-icon-button[\s\S]*?border:\s*(none|0);/);

  // Password wrapper and toggle styling
  assert.match(liveCss, /\.live-password-wrapper/);
  assert.match(liveCss, /\.live-password-toggle/);
});

test('AuthDialog renders SSR in login mode with eye button, compact modal, and accessible names', async () => {
  const app = createSSRApp(AuthDialogModule, {
    session: mockSession(),
    policy: { version: '2026-10-26', title: '隐私政策', updated_at: '2026-10-26', content: 'test' },
    initialMode: 'login',
  });
  const html = await renderToString(app);

  // Title and compact modal
  assert.match(html, /<h2[^>]*>登录账户<\/h2>/);
  assert.match(html, /class="[^"]*live-modal-compact[^"]*"/);

  // Eye toggle button with correct attributes
  assert.match(html, /<button[^>]*type="button"[^>]*class="[^"]*live-password-toggle[^"]*"/);
  assert.match(html, /aria-label="显示密码"/);
  assert.match(html, /aria-pressed="false"/);
  assert.match(html, /aria-controls="[^"]*password"/);

  // Password input initially hidden
  assert.match(html, /<input[^>]*type="password"[^>]*autocomplete="current-password"/);

  // Accessible tab buttons
  assert.match(html, /<button[^>]*aria-pressed="true"[^>]*>\s*登录\s*<\/button>/);
  assert.match(html, /<button[^>]*aria-pressed="false"[^>]*>\s*注册\s*<\/button>/);
});

test('AuthDialog renders SSR in register mode with privacy consent, eye button, and accessible names', async () => {
  const app = createSSRApp(AuthDialogModule, {
    session: mockSession(),
    policy: { version: '2026-10-26', title: '隐私政策', updated_at: '2026-10-26', content: 'test' },
    initialMode: 'register',
  });
  const html = await renderToString(app);

  assert.match(html, /<h2[^>]*>创建账户<\/h2>/);
  assert.match(html, /<input[^>]*type="password"[^>]*autocomplete="new-password"/);
  assert.match(html, /aria-label="显示密码"/);
  assert.match(html, /我已阅读并同意隐私政策（2026-10-26）/);
  assert.match(html, /注册并发送验证邮件/);
});

test('AuthDialog renders SSR in reset mode with new password label and eye button', async () => {
  const app = createSSRApp(AuthDialogModule, {
    session: mockSession(),
    policy: null,
    initialMode: 'reset',
  });
  const html = await renderToString(app);

  assert.match(html, /<h2[^>]*>设置新密码<\/h2>/);
  assert.match(html, /<label[^>]*>新密码<\/label>/);
  assert.match(html, /aria-label="显示密码"/);
  assert.match(html, /保存新密码/);
});
