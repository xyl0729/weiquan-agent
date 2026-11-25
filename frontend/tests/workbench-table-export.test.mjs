import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp, ref, nextTick } from 'vue';
import { renderToString } from 'vue/server-renderer';
import fs from 'node:fs';

let server;
let getWorkbenchTablesZip, resolveSafeZipFilename, isValidZipSignature, MAX_TABLES_ZIP_SIZE;
let createWorkbenchTableExport, defaultDownloadAdapter;
let createConsultation;
let CaseWorkbenchModal;

const sid = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const turn = '30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';

const deferred = () => {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

const makeZipBytes = (size = 100) => {
  const bytes = new Uint8Array(size);
  // Standard zip signature PK\x03\x04
  bytes[0] = 0x50;
  bytes[1] = 0x4b;
  bytes[2] = 0x03;
  bytes[3] = 0x04;
  return bytes;
};

before(async () => {
  const root = process.cwd().replace(/\\/g, '/').endsWith('frontend')
    ? process.cwd()
    : `${process.cwd()}/frontend`;
  server = await createServer({
    root,
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });

  ({
    getWorkbenchTablesZip,
    resolveSafeZipFilename,
    isValidZipSignature,
    MAX_TABLES_ZIP_SIZE,
  } = await server.ssrLoadModule('/src/api/workbench-export.ts'));

  ({
    createWorkbenchTableExport,
    defaultDownloadAdapter,
  } = await server.ssrLoadModule('/src/composables/useWorkbenchTableExport.ts'));

  ({ createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts'));
  CaseWorkbenchModal = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
});

after(async () => {
  await server?.close();
});

test('1. API query validation: rejects invalid UUID, revision, and redact parameters', async () => {
  await assert.rejects(
    () => getWorkbenchTablesZip('invalid-uuid', { expected_latest_turn_id: turn, expected_revision: 0 }),
    /无效的会话编号/
  );
  await assert.rejects(
    () => getWorkbenchTablesZip(sid, { expected_latest_turn_id: 'bad-turn', expected_revision: 0 }),
    /无效的预期轮次编号/
  );
  await assert.rejects(
    () => getWorkbenchTablesZip(sid, { expected_latest_turn_id: turn, expected_revision: -1 }),
    /缺少或非法的 expected_revision/
  );
  await assert.rejects(
    () => getWorkbenchTablesZip(sid, { expected_latest_turn_id: turn, expected_revision: 0, redact: 'true' }),
    /redact 参数必须为布尔值/
  );
});

test('2. API MIME validation: rejects non-zip content types', async () => {
  const origFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      new Response(JSON.stringify({ error: 'not a zip' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });

    await assert.rejects(
      () => getWorkbenchTablesZip(sid, { expected_latest_turn_id: turn, expected_revision: 0 }),
      (err) => err.code === 'invalid_response' && /非ZIP/.test(err.userMessage)
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('3. API Signature validation: rejects response lacking PK\\x03\\x04 header and rejects PK0506 / PK0708', async () => {
  assert.equal(isValidZipSignature(new Uint8Array([0x50, 0x4b, 0x03, 0x04])), true);
  assert.equal(isValidZipSignature(new Uint8Array([0x50, 0x4b, 0x05, 0x06])), false);
  assert.equal(isValidZipSignature(new Uint8Array([0x50, 0x4b, 0x07, 0x08])), false);
  assert.equal(isValidZipSignature(new Uint8Array([0x00, 0x01, 0x02, 0x03])), false);

  const origFetch = globalThis.fetch;
  try {
    const corruptBytes = new Uint8Array([0x00, 0x01, 0x02, 0x03]);
    globalThis.fetch = async () =>
      new Response(corruptBytes, {
        status: 200,
        headers: { 'content-type': 'application/zip' },
      });

    await assert.rejects(
      () => getWorkbenchTablesZip(sid, { expected_latest_turn_id: turn, expected_revision: 0 }),
      (err) => err.code === 'invalid_response' && /签名无效/.test(err.userMessage)
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('4. API Size limit validation: rejects zip payload exceeding 5MB', async () => {
  const origFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      new Response(makeZipBytes(10), {
        status: 200,
        headers: {
          'content-type': 'application/zip',
          'content-length': String(MAX_TABLES_ZIP_SIZE + 10),
        },
      });

    await assert.rejects(
      () => getWorkbenchTablesZip(sid, { expected_latest_turn_id: turn, expected_revision: 0 }),
      (err) => err.code === 'invalid_response' && /5MB/.test(err.userMessage)
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('5. Safe filename: strictly fixed by sessionId and ignores any Content-Disposition headers', () => {
  assert.equal(
    resolveSafeZipFilename('attachment; filename="../../etc/passwd"', sid),
    `weiquan-tables-${sid}.zip`
  );
  assert.equal(
    resolveSafeZipFilename('attachment; filename="evil.exe"', sid),
    `weiquan-tables-${sid}.zip`
  );
  assert.equal(
    resolveSafeZipFilename('attachment; filename="weiquan-tables-custom.zip"', sid),
    `weiquan-tables-${sid}.zip`
  );
  assert.equal(
    resolveSafeZipFilename('attachment; filename="valid-name.zip"', sid),
    `weiquan-tables-${sid}.zip`
  );
  assert.equal(
    resolveSafeZipFilename(null, sid),
    `weiquan-tables-${sid}.zip`
  );
});

test('6. Composable: dirty disables export and sets clear prompt to save first', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn } }];

  const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
  const isDirty = { value: true };
  let calls = 0;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty },
    { client: { getWorkbenchTablesZip: async () => { calls++; return { blob: new Blob([]), filename: 'x.zip', media_type: 'application/zip' }; } } }
  );

  assert.equal(exporter.canExport.value, false);
  const success = await exporter.exportTablesZip();
  assert.equal(success, false);
  assert.equal(calls, 0);
  assert.match(exporter.exportError.value || '', /未保存修改.*保存/);
});

test('7. Composable: actual latest turn mismatch with baseline rejects and prompts to refresh', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  // Session has advanced to turn-2, but workbench baseline was loaded at turn-1
  session.turns.value = [{ response: { turn_id: '99999999-9999-4999-8999-999999999999' } }];

  const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
  const isDirty = { value: false };
  let calls = 0;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty },
    { client: { getWorkbenchTablesZip: async () => { calls++; return { blob: new Blob([]), filename: 'x.zip', media_type: 'application/zip' }; } } }
  );

  assert.equal(exporter.canExport.value, false);
  const success = await exporter.exportTablesZip();
  assert.equal(success, false);
  assert.equal(calls, 0);
  assert.match(exporter.exportError.value || '', /新进展.*基线已过期.*刷新/);
});

test('8. Composable: double click prevention prevents concurrent launches', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn } }];

  const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
  const isDirty = { value: false };

  const slow = deferred();
  let calls = 0;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty },
    { client: { getWorkbenchTablesZip: async () => { calls++; return slow.promise; } } }
  );

  const p1 = exporter.exportTablesZip();
  assert.equal(exporter.exporting.value, true);
  const p2 = exporter.exportTablesZip();
  assert.equal(calls, 1);
  const res2 = await p2;
  assert.equal(res2, false);

  slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'ok.zip', media_type: 'application/zip' });
  const res1 = await p1;
  assert.equal(res1, true);
  assert.equal(exporter.exporting.value, false);
});

test('9. Composable: context/account/redact/turn/dirty change invalidates late response and errors', async () => {
  // Test A: Account user change invalidates late download
  {
    const session = createConsultation({});
    session.identity.value = 'account';
    session.account.value = { user: { id: 'user-A' } };
    session.sessionId.value = sid;
    session.turns.value = [{ response: { turn_id: turn } }];
    const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
    const isDirty = { value: false };
    const slow = deferred();
    let downloads = 0;

    const exporter = createWorkbenchTableExport(
      session,
      { workbenchData, isDirty },
      {
        downloadAdapter: () => downloads++,
        client: { getWorkbenchTablesZip: () => slow.promise },
      }
    );

    const pending = exporter.exportTablesZip();
    session.account.value = { user: { id: 'user-B' } };
    slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
    const ok = await pending;
    assert.equal(ok, false);
    assert.equal(downloads, 0);
  }

  // Test B: Session ID change invalidates late download
  {
    const session = createConsultation({});
    session.identity.value = 'account';
    session.sessionId.value = sid;
    session.turns.value = [{ response: { turn_id: turn } }];
    const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
    const isDirty = { value: false };
    const slow = deferred();
    let downloads = 0;

    const exporter = createWorkbenchTableExport(
      session,
      { workbenchData, isDirty },
      {
        downloadAdapter: () => downloads++,
        client: { getWorkbenchTablesZip: () => slow.promise },
      }
    );

    const pending = exporter.exportTablesZip();
    session.sessionId.value = '88888888-8888-4888-8888-888888888888';
    slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
    const ok = await pending;
    assert.equal(ok, false);
    assert.equal(downloads, 0);
  }

  // Test C: Becoming dirty invalidates late download
  {
    const session = createConsultation({});
    session.identity.value = 'account';
    session.sessionId.value = sid;
    session.turns.value = [{ response: { turn_id: turn } }];
    const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
    const isDirty = { value: false };
    const slow = deferred();
    let downloads = 0;

    const exporter = createWorkbenchTableExport(
      session,
      { workbenchData, isDirty },
      {
        downloadAdapter: () => downloads++,
        client: { getWorkbenchTablesZip: () => slow.promise },
      }
    );

    const pending = exporter.exportTablesZip();
    isDirty.value = true;
    slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
    const ok = await pending;
    assert.equal(ok, false);
    assert.equal(downloads, 0);
  }

  // Test D: Redact option change invalidates late download
  {
    const session = createConsultation({});
    session.identity.value = 'account';
    session.sessionId.value = sid;
    session.turns.value = [{ response: { turn_id: turn } }];
    const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
    const isDirty = { value: false };
    const redact = { value: true };
    const slow = deferred();
    let downloads = 0;

    const exporter = createWorkbenchTableExport(
      session,
      { workbenchData, isDirty, redact },
      {
        downloadAdapter: () => downloads++,
        client: { getWorkbenchTablesZip: () => slow.promise },
      }
    );

    const pending = exporter.exportTablesZip();
    redact.value = false;
    slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
    const ok = await pending;
    assert.equal(ok, false);
    assert.equal(downloads, 0);
  }

  // Test E: Late server error after context change does not leak into UI
  {
    const session = createConsultation({});
    session.identity.value = 'account';
    session.sessionId.value = sid;
    session.turns.value = [{ response: { turn_id: turn } }];
    const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
    const isDirty = { value: false };
    const slow = deferred();

    const exporter = createWorkbenchTableExport(
      session,
      { workbenchData, isDirty },
      { client: { getWorkbenchTablesZip: () => slow.promise } }
    );

    const pending = exporter.exportTablesZip();
    session.identity.value = 'anonymous';
    slow.reject(new Error('Server error after switch'));
    const ok = await pending;
    assert.equal(ok, false);
    assert.equal(exporter.exportError.value, null);
  }
});

test('10. Composable: dispose cancels ongoing export and suppresses late download', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn } }];
  const workbenchData = { value: { session_id: sid, latest_turn_id: turn, revision: 1 } };
  const isDirty = { value: false };
  const slow = deferred();
  let downloads = 0;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty },
    {
      downloadAdapter: () => downloads++,
      client: { getWorkbenchTablesZip: () => slow.promise },
    }
  );

  const pending = exporter.exportTablesZip();
  exporter.dispose();
  assert.equal(exporter.exporting.value, false);

  slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
  const ok = await pending;
  assert.equal(ok, false);
  assert.equal(downloads, 0);
});

test('11. Blob URL release and anchor cleanup in defaultDownloadAdapter', () => {
  let createdUrl = null;
  let revokedUrl = null;
  let appendedChild = null;
  let removedChild = null;
  let clicked = false;

  const mockUrl = 'blob:http://localhost/test-uuid';
  const originalWindow = globalThis.window;

  const fakeElement = {
    href: '',
    download: '',
    parentNode: null,
    click() {
      clicked = true;
    },
  };

  const fakeDocument = {
    createElement(tag) {
      if (tag === 'a') return fakeElement;
      return {};
    },
    body: {
      appendChild(node) {
        appendedChild = node;
        node.parentNode = fakeDocument.body;
      },
      removeChild(node) {
        removedChild = node;
        node.parentNode = null;
      },
    },
  };

  globalThis.window = {
    document: fakeDocument,
    URL: {
      createObjectURL(blob) {
        createdUrl = mockUrl;
        return mockUrl;
      },
      revokeObjectURL(url) {
        revokedUrl = url;
      },
    },
  };

  const originalSetTimeout = globalThis.setTimeout;
  const scheduled = [];
  globalThis.setTimeout = (fn, ms) => {
    scheduled.push({ fn, ms });
    return 1;
  };

  try {
    const blob = new Blob([makeZipBytes()]);
    defaultDownloadAdapter(blob, 'test.zip');

    assert.equal(createdUrl, mockUrl);
    assert.equal(clicked, true);
    assert.equal(appendedChild, fakeElement);
    assert.equal(removedChild, fakeElement);
    assert.equal(revokedUrl, null, 'revokeObjectURL should be deferred rather than synchronous');
    assert.equal(scheduled.length, 1);
    assert.equal(scheduled[0].ms, 1000);
    scheduled[0].fn();
    assert.equal(revokedUrl, mockUrl);
  } finally {
    globalThis.setTimeout = originalSetTimeout;
    globalThis.window = originalWindow;
  }
});

test('12. CaseWorkbenchModal: renders handoff tab in modal and template includes download tables zip button', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.account.value = { user: { id: 'u1' } };
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn, plan: {}, turn_kind: 'initial_plan' } }];

  const app = createSSRApp(CaseWorkbenchModal, {
    session,
    canUseWorkbench: true,
  });

  const html = await renderToString(app);
  assert.match(html, /交接材料包/);

  // Verify the component template contains the button and updated styling/prompt
  const filePath = process.cwd().replace(/\\/g, '/').endsWith('frontend')
    ? 'src/live/CaseWorkbenchModal.vue'
    : 'frontend/src/live/CaseWorkbenchModal.vue';
  const source = fs.readFileSync(filePath, 'utf8');
  assert.match(source, /download-tables-zip-btn/);
  assert.match(source, /下载表格 ZIP/);
  assert.match(source, /handleExportTablesZip/);
  assert.match(source, /工作台有未保存修改，表格仅导出已保存记录，请先去对应标签页保存。/);
});

test('13. Composable regression: isDirty true -> false in same tick during slow export must abort and cancel download', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn } }];

  const workbenchData = ref({ session_id: sid, latest_turn_id: turn, revision: 1 });
  const isDirty = ref(false);
  const slow = deferred();
  let downloads = 0;
  let capturedSignal = null;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty },
    {
      downloadAdapter: () => downloads++,
      client: {
        getWorkbenchTablesZip: (_sid, _params, signal) => {
          capturedSignal = signal;
          return slow.promise;
        },
      },
    }
  );

  const pending = exporter.exportTablesZip();
  assert.equal(exporter.exporting.value, true);
  assert.equal(capturedSignal.aborted, false);

  // In the same tick, dirty flips true then false
  isDirty.value = true;
  isDirty.value = false;

  slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
  const result = await pending;

  assert.equal(capturedSignal.aborted, true, 'signal should be aborted');
  assert.equal(result, false, 'export result should be false');
  assert.equal(downloads, 0, 'downloads should not be called');
  assert.equal(exporter.exporting.value, false);
});

test('14. Composable regression: redact false -> true in same tick during slow export must abort and cancel download', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn } }];

  const workbenchData = ref({ session_id: sid, latest_turn_id: turn, revision: 1 });
  const isDirty = ref(false);
  const redact = ref(false);
  const slow = deferred();
  let downloads = 0;
  let capturedSignal = null;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty, redact },
    {
      downloadAdapter: () => downloads++,
      client: {
        getWorkbenchTablesZip: (_sid, _params, signal) => {
          capturedSignal = signal;
          return slow.promise;
        },
      },
    }
  );

  const pending = exporter.exportTablesZip();
  assert.equal(exporter.exporting.value, true);
  assert.equal(capturedSignal.aborted, false);

  // In the same tick, redact flips false -> true -> false
  redact.value = true;
  redact.value = false;

  slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
  const result = await pending;

  assert.equal(capturedSignal.aborted, true, 'signal should be aborted');
  assert.equal(result, false, 'export result should be false');
  assert.equal(downloads, 0, 'downloads should not be called');
  assert.equal(exporter.exporting.value, false);
});

test('15. Composable regression: baseline latest_turn_id changed to B, await nextTick, changed back to A must abort and cancel download', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: 'turn-A' } }];

  const workbenchData = ref({ session_id: sid, latest_turn_id: 'turn-A', revision: 1 });
  const isDirty = ref(false);
  const slow = deferred();
  let downloads = 0;
  let capturedSignal = null;

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty },
    {
      downloadAdapter: () => downloads++,
      client: {
        getWorkbenchTablesZip: (_sid, _params, signal) => {
          capturedSignal = signal;
          return slow.promise;
        },
      },
    }
  );

  const pending = exporter.exportTablesZip();
  assert.equal(exporter.exporting.value, true);
  assert.equal(capturedSignal.aborted, false);

  // Baseline latest_turn_id changes to turn-B, await nextTick, then changes back to turn-A
  workbenchData.value = { ...workbenchData.value, latest_turn_id: 'turn-B' };
  await nextTick();
  workbenchData.value = { ...workbenchData.value, latest_turn_id: 'turn-A' };

  slow.resolve({ blob: new Blob([makeZipBytes()]), filename: 'late.zip', media_type: 'application/zip' });
  const result = await pending;

  assert.equal(capturedSignal.aborted, true, 'signal should be aborted');
  assert.equal(result, false, 'export result should be false');
  assert.equal(downloads, 0, 'downloads should not be called');
  assert.equal(exporter.exporting.value, false);
});

test('16. Composable regression: context change clears existing exportError and exportNotice (clearFeedback=true)', async () => {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn } }];

  const workbenchData = ref({ session_id: sid, latest_turn_id: turn, revision: 1 });
  const isDirty = ref(true);

  const exporter = createWorkbenchTableExport(
    session,
    { workbenchData, isDirty }
  );

  // Trigger an error (e.g. dirty export)
  const ok = await exporter.exportTablesZip();
  assert.equal(ok, false);
  assert.notEqual(exporter.exportError.value, null);

  // Context change (e.g. isDirty becomes false)
  isDirty.value = false;
  // With sync watch and clearFeedback=true, exportError is cleared immediately
  assert.equal(exporter.exportError.value, null);
});

test('17. CaseWorkbenchModal: synchronously calls disposeTableExport before both final emit(\'close\') calls, does not dispose on cancel, and unmount falls back', () => {
  const filePath = process.cwd().replace(/\\/g, '/').endsWith('frontend')
    ? 'src/live/CaseWorkbenchModal.vue'
    : 'frontend/src/live/CaseWorkbenchModal.vue';
  const source = fs.readFileSync(filePath, 'utf8');

  // Verify handleRequestClose when not dirty calls disposeTableExport before emit('close')
  assert.match(
    source,
    /function\s+handleRequestClose\(\)\s*\{[\s\S]*?if\s*\(isDirty\.value\)\s*\{[\s\S]*?unsavedCloseConfirmOpen\.value\s*=\s*true;[\s\S]*?\}\s*else\s*\{[\s\S]*?disposeTableExport\(\);\s*emit\('close'\);[\s\S]*?\}/
  );

  // Verify confirmCloseWithoutSaving calls disposeTableExport before emit('close')
  assert.match(
    source,
    /function\s+confirmCloseWithoutSaving\(\)\s*\{[\s\S]*?disposeTableExport\(\);\s*emit\('close'\);/
  );

  // Verify cancel confirm does NOT call disposeTableExport
  assert.match(
    source,
    /@click="unsavedCloseConfirmOpen\s*=\s*false"/
  );
  assert.doesNotMatch(
    source,
    /@click="[^"]*disposeTableExport[^"]*unsavedCloseConfirmOpen\s*=\s*false[^"]*"/
  );

  // Verify onBeforeUnmount still has disposeTableExport as fallback
  assert.match(
    source,
    /onBeforeUnmount\(\(\)\s*=>\s*\{[\s\S]*?disposeTableExport\(\);[\s\S]*?\}\);/
  );
});
