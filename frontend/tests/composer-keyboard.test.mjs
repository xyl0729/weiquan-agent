import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';

let server;
let shouldSubmitComposer;
let createCompositionTracker;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  const mod = await server.ssrLoadModule('/src/live/composerKeyboard.ts');
  shouldSubmitComposer = mod.shouldSubmitComposer;
  createCompositionTracker = mod.createCompositionTracker;
});

after(async () => {
  await server?.close();
});

test('shouldSubmitComposer: handles null, undefined, empty object gracefully without throwing', () => {
  assert.equal(shouldSubmitComposer(null, false), false);
  assert.equal(shouldSubmitComposer(undefined, false), false);
  assert.equal(shouldSubmitComposer({}, false), false);
});

test('shouldSubmitComposer: plain Enter triggers send', () => {
  const event = { key: 'Enter' };
  assert.equal(shouldSubmitComposer(event, false), true);
});

test('shouldSubmitComposer: Shift + Enter allows newline and does not trigger send', () => {
  const event = { key: 'Enter', shiftKey: true };
  assert.equal(shouldSubmitComposer(event, false), false);
});

test('shouldSubmitComposer: Ctrl + Enter and Meta + Enter continue to trigger send', () => {
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true }, false), true);
  assert.equal(shouldSubmitComposer({ key: 'Enter', metaKey: true }, false), true);
});

test('shouldSubmitComposer: Shift modifier overrides Ctrl/Meta to allow newline', () => {
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true, shiftKey: true }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', metaKey: true, shiftKey: true }, false), false);
});

test('shouldSubmitComposer: Alt modifier or other keys do not trigger send', () => {
  assert.equal(shouldSubmitComposer({ key: 'Enter', altKey: true }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true, altKey: true }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'a' }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Escape' }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Tab' }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Space' }, false), false);
});

test('shouldSubmitComposer: long press event.repeat does not repeatedly send', () => {
  const event = { key: 'Enter', repeat: true };
  assert.equal(shouldSubmitComposer(event, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true, repeat: true }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', metaKey: true, repeat: true }, false), false);
});

test('shouldSubmitComposer: Chinese IME composition blocks sending (isComposing, keyCode 229, which 229, and composition state)', () => {
  assert.equal(shouldSubmitComposer({ key: 'Enter', isComposing: true }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true, isComposing: true }, false), false);

  assert.equal(shouldSubmitComposer({ key: 'Enter', keyCode: 229 }, false), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true, keyCode: 229 }, false), false);

  assert.equal(shouldSubmitComposer({ key: 'Enter', which: 229 }, false), false);

  assert.equal(shouldSubmitComposer({ key: 'Enter' }, true), false);
  assert.equal(shouldSubmitComposer({ key: 'Enter', ctrlKey: true }, true), false);

  assert.equal(shouldSubmitComposer({ key: 'Process', keyCode: 229 }, false), false);

  assert.equal(shouldSubmitComposer({ key: 'Enter', keyCode: 229 }, true), false);
});

test('composition tracker protects confirmation Enter in both temporal sequences and allows subsequent Enter', async () => {
  const trackerA = createCompositionTracker(200);

  trackerA.onCompositionStart();
  assert.equal(trackerA.isComposing, true);
  trackerA.onCompositionEnd();
  assert.equal(trackerA.isComposing, false);

  const confirmationEnter = {
    key: 'Enter',
    code: 'Enter',
    keyCode: 13,
    which: 13,
    isComposing: false,
  };

  assert.equal(
    shouldSubmitComposer(confirmationEnter, trackerA),
    false,
    'compose-end-enter sequence must not submit'
  );

  const trackerB = createCompositionTracker(200);
  trackerB.onCompositionStart();
  assert.equal(
    shouldSubmitComposer(confirmationEnter, trackerB),
    false,
    'compose-enter-end sequence must not submit'
  );
  trackerB.onCompositionEnd();

  const imeIntermediate = {
    key: 'Enter',
    keyCode: 229,
    which: 229,
  };
  assert.equal(shouldSubmitComposer(imeIntermediate, trackerA), false);

  await new Promise((resolve) => setTimeout(resolve, 250));

  const subsequentEnter = {
    key: 'Enter',
    code: 'Enter',
    keyCode: 13,
    which: 13,
    isComposing: false,
  };
  assert.equal(
    shouldSubmitComposer(subsequentEnter, trackerA),
    true,
    'subsequent Enter after lockout window must submit once'
  );

  trackerA.destroy();
  trackerB.destroy();
});

test('composition tracker reset on blur or unmount clears lockout immediately and avoids leaks', () => {
  const tracker = createCompositionTracker(200);

  tracker.onCompositionStart();
  tracker.onCompositionEnd();
  assert.equal(
    shouldSubmitComposer({ key: 'Enter' }, tracker),
    false,
    'recently ended composition is initially locked out'
  );

  tracker.reset();
  assert.equal(tracker.isComposing, false);
  assert.equal(tracker.lastEndedAt, 0);

  assert.equal(
    shouldSubmitComposer({ key: 'Enter' }, tracker),
    true,
    'reset clears lockout immediately without waiting for timer'
  );

  tracker.destroy();
});

test('App.vue wires composition events, shortcut handler, blur cleanup, and updated hints', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  const shortcutMatches = [...appVue.matchAll(/@keydown="shortcut"/g)];
  assert.equal(shortcutMatches.length, 2, 'both textareas must bind @keydown="shortcut"');

  const compStartMatches = [...appVue.matchAll(/@compositionstart="onCompositionStart"/g)];
  assert.equal(compStartMatches.length, 2, 'both textareas must bind @compositionstart');

  const compEndMatches = [...appVue.matchAll(/@compositionend="onCompositionEnd"/g)];
  assert.equal(compEndMatches.length, 2, 'both textareas must bind @compositionend');

  const blurMatches = [...appVue.matchAll(/@blur="(?:resetComposition|onFollowupBlur)"/g)];
  assert.equal(blurMatches.length, 2, 'both textareas must bind blur cleanup');

  assert.match(appVue, /compositionTracker\.destroy\(\)/, 'App.vue cleans up tracker on unmount');

  const hintRefMatches = [...appVue.matchAll(/aria-describedby="live-compose-hint"/g)];
  assert.equal(hintRefMatches.length, 2, 'both textareas must bind aria-describedby="live-compose-hint"');

  assert.doesNotMatch(appVue, /Ctrl\s*\/\s*⌘\s*\+\s*Enter\s*发送；Enter\s*换行。/, 'old shortcut hint must be replaced');
  assert.match(appVue, /Enter\s*发送；Shift\s*\+\s*Enter\s*换行。/, 'synchronized hint must be present');

  assert.match(appVue, /event\.ctrlKey\s*\|\|\s*event\.metaKey/, 'must retain compatibility check expression');

  assert.match(appVue, /event\.repeat[\s\S]*?event\.key === 'Enter'[\s\S]*?event\.preventDefault\(\)/, 'shortcut must prevent newline flood on repeat Enter');
});

test('App.vue send() is strictly guarded by blockReason before sending', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  assert.match(
    appVue,
    /async function send\([^)]*\)\s*\{[\s\S]*?if\s*\(\s*blockReason\.value\s*\)\s*return;[\s\S]*?await\s+perform\s*\(\s*\(\)\s*=>\s*session\.send/,
    'send must abort when blockReason exists and protect sending via perform'
  );

  assert.match(appVue, /recoveryNeeded\.value/, 'blockReason checks recoveryNeeded');
  assert.match(appVue, /sendBlockReason/, 'blockReason invokes sendBlockReason');
  assert.match(appVue, /draftLength\.value > maxLength\.value/, 'blockReason checks max length');
});

test('AttachmentReview and AuthDialog are not modified with shortcut handlers', async () => {
  const attachmentReview = await readFile(new URL('../src/live/AttachmentReview.vue', import.meta.url), 'utf8');
  assert.doesNotMatch(attachmentReview, /@keydown="shortcut"/);

  const authDialog = await readFile(new URL('../src/live/AuthDialog.vue', import.meta.url), 'utf8');
  assert.doesNotMatch(authDialog, /@keydown="shortcut"/);
});
