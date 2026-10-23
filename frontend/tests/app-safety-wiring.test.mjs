import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFile } from 'node:fs/promises';

test('App.vue upload wires batch limit of 3, pre-checks all files, batch localBusy lock, failure break, and polling notice reset', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must enforce batch limit of 3
  assert.match(appVue, /attachments\.value\.length\s*\+\s*files\.length\s*>\s*3/);
  assert.match(appVue, /每轮最多上传 3 份材料/);

  // Must pre-check all files before uploading
  assert.match(appVue, /files\.map\(attachmentFileError\)\.find\(Boolean\)/);

  // Must reset dismissed polling notice before uploading
  assert.match(appVue, /dismissedPollingNotice\.value\s*=\s*'';\s*localBusy\.value\s*=\s*true;/);

  // Must lock localBusy across the whole upload batch and release in finally
  assert.match(appVue, /localBusy\.value\s*=\s*true;\s*try\s*\{[\s\S]*?for\s*\(\s*const file of files\s*\)[\s\S]*?\}\s*finally\s*\{\s*localBusy\.value\s*=\s*false;\s*\}/);

  // Must break on perform failure
  assert.match(appVue, /if\s*\(!await perform\([\s\S]*?session\.upload\(file\)[\s\S]*?\)\)\s*break;/);
});

test('App.vue regenerate wires privacy acceptance gate, recoveryNeeded flag, jumpToTurn scroll, and degraded notice', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must gate on privacy acceptance requirement
  assert.match(appVue, /async function regenerate\(\)\s*\{[\s\S]*?account\.value\?\.privacy_acceptance_required/);

  // Must reset recoveryNeeded before regenerate and set recoveryNeeded on failure
  assert.match(appVue, /recoveryNeeded\.value\s*=\s*false;/);
  assert.match(appVue, /recoveryNeeded\.value\s*=\s*true;/);

  // Must jump to latest turn on success
  assert.match(appVue, /await jumpToTurn\(turns\.value\.at\(-1\)\?\.turn_id\);/);

  // Must show notice when latestResponse is degraded
  assert.match(appVue, /latestResponse\.value\?\.degraded/);
  assert.match(appVue, /自动生成仍未完成，已保留本轮规则方案。/);
});

test('App.vue jumpToTurn and openPolicy properly close drawer and handle fallbacks', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // jumpToTurn must close drawer and fall back to live-composer when id is omitted
  assert.match(appVue, /async function jumpToTurn\((id\?: string|turnId\?: string)\)\s*\{[\s\S]*?drawer\.value\s*=\s*null;/);
  assert.match(appVue, /document\.getElementById\('live-composer'\)/);

  // openPolicy must close drawer, check locked, clear privacyError, and accept 'read' | 'trial' | 'accept'
  assert.match(appVue, /function openPolicy\(\s*mode:\s*'read'\s*\|\s*'trial'\s*\|\s*'accept'\s*\)\s*\{/);
  assert.match(appVue, /function openPolicy[\s\S]*?if\s*\(locked\.value\)\s*return;/);
  assert.match(appVue, /function openPolicy[\s\S]*?drawer\.value\s*=\s*null;/);
  assert.match(appVue, /function openPolicy[\s\S]*?privacyError\.value\s*=\s*'';/);
});

test('App.vue attachments watcher filters for processing status and refreshAttachment resets poller', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Watcher must check processing items rather than naive length
  assert.match(appVue, /watch\(\s*\(\)\s*=>\s*attachments\.value\.filter\(item\s*=>\s*item\.status\s*===\s*'processing'\)/);

  // refreshAttachment must reset poller and clear dismissed notice
  assert.match(appVue, /async function refreshAttachment\(id:\s*string\)\s*\{[\s\S]*?dismissedPollingNotice\.value\s*=\s*'';/);
  assert.match(appVue, /poller\.reset\(\)/);
});

test('App.vue refreshHistory guards against locked and wraps with localBusy', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must have dedicated refreshHistory function wrapping session.refreshHistory with locked & localBusy
  assert.match(appVue, /async function refreshHistory\(\)\s*\{[\s\S]*?if\s*\(locked\.value\)\s*return;\s*localBusy\.value\s*=\s*true;\s*try\s*\{[\s\S]*?await session\.refreshHistory\(\);[\s\S]*?\}\s*finally\s*\{\s*localBusy\.value\s*=\s*false;\s*\}\s*\}/);
});
