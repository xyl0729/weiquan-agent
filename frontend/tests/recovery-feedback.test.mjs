import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFile } from 'node:fs/promises';

test('shared recovery area is located outside home-only branch and accessible to both views', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Verify .live-recovery is outside <div v-if="!hasConversation">
  const feedbackIndex = appVue.indexOf('<LiveFeedback');
  const recoveryIndex = appVue.indexOf('class="live-recovery"');
  const homeWorkspaceIndex = appVue.indexOf('class="live-home-workspace');
  const consultationIndex = appVue.indexOf('class="live-case-workspace');

  assert.ok(feedbackIndex !== -1, 'LiveFeedback must exist');
  assert.ok(recoveryIndex !== -1, '.live-recovery must exist');
  assert.ok(homeWorkspaceIndex !== -1, '.live-home-workspace must exist');
  assert.ok(consultationIndex !== -1, '.live-case-workspace must exist');

  // Recovery area must appear right after LiveFeedback and BEFORE the home / consultation view branch
  assert.ok(
    recoveryIndex > feedbackIndex && recoveryIndex < homeWorkspaceIndex,
    '.live-recovery must be placed in shared live-main area before home/consultation branch'
  );

  // Home workspace must not contain a duplicate .live-recovery
  const homeSlice = appVue.slice(homeWorkspaceIndex, consultationIndex);
  assert.doesNotMatch(
    homeSlice,
    /class="live-recovery"/,
    'Home workspace should not contain duplicate .live-recovery'
  );
});

test('uninitialized recovery area provides reconnect button without duplicate role="alert" or duplicate error text', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Must match the uninitialized recovery block
  const uninitializedBlockMatch = appVue.match(/<div v-if="!initialized" class="live-recovery"[^>]*>([\s\S]*?)<\/div>/);
  assert.ok(uninitializedBlockMatch, 'Must have uninitialized recovery block');

  const uninitializedBlock = uninitializedBlockMatch[0];

  // Must NOT have role="alert" (LiveFeedback is the single source of role="alert")
  assert.doesNotMatch(
    uninitializedBlock,
    /role=["']alert["']/,
    'Uninitialized recovery block must not have role="alert"'
  );

  // Must NOT duplicate {{ error }} text
  assert.doesNotMatch(
    uninitializedBlock,
    /\{\{\s*error\s*\}\}/,
    'Uninitialized recovery block must not output duplicate {{ error }}'
  );

  // Must provide reconnect button bound to initialize
  assert.match(
    uninitializedBlock,
    /@click="initialize"/,
    'Uninitialized recovery block must have button calling initialize'
  );
  assert.match(
    uninitializedBlock,
    /重新连接/,
    'Uninitialized recovery button must be labeled 重新连接'
  );

  // Must NOT depend on error ref presence so user can still reconnect after dismissing toast
  assert.match(
    appVue,
    /<div v-if="!initialized" class="live-recovery"/,
    'Uninitialized recovery must be conditioned on !initialized, not !initialized && error'
  );
});

test('bypass button is completely removed and recoveryNeeded cannot be cleared directly in template', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // "仍要继续编辑发送" bypass must be completely deleted
  assert.doesNotMatch(
    appVue,
    /仍要继续编辑发送/,
    'Bypass button text "仍要继续编辑发送" must not exist in App.vue'
  );

  // Template must never directly set recoveryNeeded = false
  const templateStart = appVue.indexOf('<template>');
  const templateContent = appVue.slice(templateStart);
  assert.doesNotMatch(
    templateContent,
    /recoveryNeeded\s*=\s*false/,
    'Template must not directly set recoveryNeeded = false'
  );
});

test('openSession resets recoveryNeeded only upon successful recovery, preserving draft and notice', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Verify openSession implementation
  const openSessionMatch = appVue.match(/async function openSession\(id: string\) \{([\s\S]*?)\n\}/);
  assert.ok(openSessionMatch, 'openSession function must exist');
  const openSessionBody = openSessionMatch[1];

  // Must call perform with openRecoveredSession when recoveryNeeded
  assert.match(
    openSessionBody,
    /openRecoveredSession\(session,\s*id\)/,
    'openSession must use openRecoveredSession when recoveryNeeded is true'
  );

  // Must reset recoveryNeeded.value = false inside if (recoveryNeeded.value) after perform succeeds
  assert.match(
    openSessionBody,
    /if\s*\(recoveryNeeded\.value\)\s*\{[\s\S]*?notice\.value\s*=\s*'已加载历史记录，未收到回复时的草稿仍保留。请核实内容是否已处理，避免重复发送。';[\s\S]*?recoveryNeeded\.value\s*=\s*false;[\s\S]*?\}/,
    'openSession must reset recoveryNeeded to false and set notice upon success'
  );
});

test('checkHistory handler checks session history or refreshes and opens drawer', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Verify checkHistory exists and handles both sessionId and !sessionId
  const checkHistoryMatch = appVue.match(/async function checkHistory\(\) \{([\s\S]*?)\n\}/);
  assert.ok(checkHistoryMatch, 'checkHistory function must exist');
  const checkHistoryBody = checkHistoryMatch[1];

  assert.match(
    checkHistoryBody,
    /if\s*\(locked\.value\)\s*return;/,
    'checkHistory must guard against locked state'
  );

  assert.match(
    checkHistoryBody,
    /if\s*\(sessionId\.value\)\s*\{[\s\S]*?await openSession\(sessionId\.value\);[\s\S]*?\}\s*else\s*\{[\s\S]*?await refreshHistory\(\);[\s\S]*?drawer\.value\s*=\s*'history';[\s\S]*?\}/,
    'checkHistory must open session when sessionId exists, or refreshHistory and open drawer when sessionId is absent'
  );
});

test('recovery guidance distinguishes history-enabled accounts from trial users', async () => {
  const appVue = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  const recoveryBlockMatch = appVue.match(/<div v-else-if="recoveryNeeded" class="live-recovery" role="status">([\s\S]*?)<\/div>\s*<\/div>/);
  assert.ok(recoveryBlockMatch, 'recoveryNeeded block must exist');
  const recoveryBlock = recoveryBlockMatch[0];

  // For canUseHistory: guides to check history and provides button calling checkHistory
  assert.match(
    recoveryBlock,
    /<p v-if="canUseHistory">未收到完整答复。草稿已保留，请先查看历史记录，避免重复发送。<\/p>/,
    'Must show history verification guidance when canUseHistory is true'
  );
  assert.match(
    recoveryBlock,
    /@click="checkHistory"/,
    'Must provide button calling checkHistory when canUseHistory is true'
  );

  // For trial (!canUseHistory): does not tell user to search nonexistent history, offers requestNew
  assert.match(
    recoveryBlock,
    /<p v-else>未收到完整答复。试用咨询不保存历史记录，草稿已保留，可稍候重试或另开咨询。<\/p>/,
    'Trial recovery guidance must explain trial does not store history and guide to retry or start new'
  );
  assert.match(
    recoveryBlock,
    /<button[^>]*v-else[^>]*@click="requestNew"[^>]*>\s*另开咨询\s*<\/button>/,
    'Trial recovery must offer 另开咨询 calling requestNew with explicit confirmation'
  );
});
