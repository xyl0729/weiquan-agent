import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let http;
let clientModule;
let useConsultationModule;
let useLetterDraftModule;

const SESSION_UUID = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const SESSION_UUID_2 = '8b5c9313-83fa-4e2d-a867-0eb8055df4c6';
const TURN_UUID = '30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';
const PLAN_TURN_UUID = '41d9c001-e41f-4f0c-b93e-78ed53e59007';
const HISTORICAL_PLAN_UUID = '532b1111-a111-4111-8111-111111111111';

const validSeedLetterResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  active_plan_turn_id: PLAN_TURN_UUID,
  plan_turn_id: PLAN_TURN_UUID,
  is_current: true,
  unavailable_reason: null,
  source_text: '根据双方租房协议，房东应于退租交接后3日内退还押金。',
  required_before_send: ['核对交接照片', '确认银行卡号'],
  draft: {
    title: '协商沟通函',
    body: '房东您好，根据租赁合同第5条，现已办理房屋交接，请按期退还房屋押金。',
    revision: 0,
    updated_at: null,
  },
  saved_drafts: [],
};

const validSavedLetterResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  active_plan_turn_id: PLAN_TURN_UUID,
  plan_turn_id: PLAN_TURN_UUID,
  is_current: true,
  unavailable_reason: null,
  source_text: '根据双方租房协议，房东应于退租交接后3日内退还押金。',
  required_before_send: ['核对交接照片'],
  draft: {
    title: '关于尽快退还房屋押金的协商沟通函',
    body: '房东您好，我方已于10月20日交接房屋并拍照留存，请于3日内退还2000元押金。',
    revision: 1,
    updated_at: '2026-10-24T10:30:00Z',
  },
  saved_drafts: [
    {
      plan_turn_id: PLAN_TURN_UUID,
      title: '关于尽快退还房屋押金的协商沟通函',
      revision: 1,
      updated_at: '2026-10-24T10:30:00Z',
      is_current: true,
    },
  ],
};

const validHistoricalLetterResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  active_plan_turn_id: PLAN_TURN_UUID,
  plan_turn_id: HISTORICAL_PLAN_UUID,
  is_current: false,
  unavailable_reason: '历史草稿，尚未按新案情核对',
  source_text: '历史租房争议沟通建议',
  required_before_send: ['核对历史转账凭证'],
  draft: {
    title: '历史催告函草稿',
    body: '历史正文：请退还上期押金。',
    revision: 2,
    updated_at: '2026-10-22T08:00:00Z',
  },
  saved_drafts: [
    {
      plan_turn_id: HISTORICAL_PLAN_UUID,
      title: '历史催告函草稿',
      revision: 2,
      updated_at: '2026-10-22T08:00:00Z',
      is_current: false,
    },
    {
      plan_turn_id: PLAN_TURN_UUID,
      title: '当前沟通函',
      revision: 1,
      updated_at: '2026-10-24T10:00:00Z',
      is_current: true,
    },
  ],
};

const validEmptyLetterResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  active_plan_turn_id: null,
  plan_turn_id: null,
  is_current: false,
  unavailable_reason: '当前咨询暂无适用方案，无法起草协商文书。',
  source_text: null,
  required_before_send: [],
  draft: null,
  saved_drafts: [],
};

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  http = await server.ssrLoadModule('/src/api/http.js');
  clientModule = await server.ssrLoadModule('/src/api/client.ts');
  useConsultationModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  useLetterDraftModule = await server.ssrLoadModule('/src/composables/useLetterDraft.ts');
});

after(async () => {
  await server?.close();
});

// ==========================================
// 1. Validator Contract Tests
// ==========================================
test('1. validateSessionLetter accepts seed, saved, historical and empty responses', () => {
  assert.equal(typeof http.validateSessionLetter, 'function');

  // Seed response (revision 0, updated_at null)
  const seed = http.validateSessionLetter({ ...validSeedLetterResponse });
  assert.equal(seed.session_id, SESSION_UUID);
  assert.equal(seed.draft.revision, 0);
  assert.equal(seed.draft.updated_at, null);
  assert.equal(seed.is_current, true);

  // Saved response
  const saved = http.validateSessionLetter({ ...validSavedLetterResponse });
  assert.equal(saved.draft.revision, 1);
  assert.equal(saved.saved_drafts.length, 1);

  // Historical response
  const hist = http.validateSessionLetter({ ...validHistoricalLetterResponse });
  assert.equal(hist.is_current, false);
  assert.equal(hist.draft.revision, 2);

  // Empty response (draft is null)
  const empty = http.validateSessionLetter({ ...validEmptyLetterResponse });
  assert.equal(empty.draft, null);
  assert.equal(empty.active_plan_turn_id, null);
});

test('2. validateSessionLetter rejects invalid structures and boundaries', () => {
  // Invalid session UUID
  assert.throws(() => http.validateSessionLetter({ ...validSeedLetterResponse, session_id: 'not-uuid' }));

  // Invalid latest_turn_id
  assert.throws(() => http.validateSessionLetter({ ...validSeedLetterResponse, latest_turn_id: 'bad-turn' }));

  // Non-boolean is_current
  assert.throws(() => http.validateSessionLetter({ ...validSeedLetterResponse, is_current: 'yes' }));

  // Title exceeding 80 characters
  assert.throws(() => http.validateSessionLetter({
    ...validSeedLetterResponse,
    draft: { ...validSeedLetterResponse.draft, title: 'x'.repeat(81) },
  }));

  // Empty title
  assert.throws(() => http.validateSessionLetter({
    ...validSeedLetterResponse,
    draft: { ...validSeedLetterResponse.draft, title: '   ' },
  }));

  // Body exceeding 12000 characters
  assert.throws(() => http.validateSessionLetter({
    ...validSeedLetterResponse,
    draft: { ...validSeedLetterResponse.draft, body: 'x'.repeat(12001) },
  }));

  // Negative revision
  assert.throws(() => http.validateSessionLetter({
    ...validSeedLetterResponse,
    draft: { ...validSeedLetterResponse.draft, revision: -1 },
  }));

  // Non-array required_before_send
  assert.throws(() => http.validateSessionLetter({
    ...validSeedLetterResponse,
    required_before_send: 'not-array',
  }));

  // Invalid saved_draft item
  assert.throws(() => http.validateSessionLetter({
    ...validSavedLetterResponse,
    saved_drafts: [{ plan_turn_id: 'not-uuid', title: 't', revision: 1, updated_at: '2026-10-24T00:00:00Z', is_current: true }],
  }));

  // saved_draft with revision 0 (saved drafts must have revision >= 1)
  assert.throws(() => http.validateSessionLetter({
    ...validSavedLetterResponse,
    saved_drafts: [{ plan_turn_id: PLAN_TURN_UUID, title: 't', revision: 0, updated_at: '2026-10-24T00:00:00Z', is_current: true }],
  }));
});

// ==========================================
// 2. HTTP Request Contract Tests
// ==========================================
test('3. getSessionLetter formats URL and accepts optional plan_turn_id', async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  try {
    globalThis.fetch = async (url, options) => {
      calls.push({ url, options });
      return new Response(JSON.stringify(validSeedLetterResponse), {
        headers: { 'Content-Type': 'application/json' },
      });
    };

    // Without planTurnId
    await http.getSessionLetter(SESSION_UUID);
    assert.equal(calls[0].url, `/api/sessions/${SESSION_UUID}/letter`);
    assert.equal(calls[0].options.cache, 'no-store');

    // With planTurnId
    await http.getSessionLetter(SESSION_UUID, PLAN_TURN_UUID);
    assert.equal(calls[1].url, `/api/sessions/${SESSION_UUID}/letter?plan_turn_id=${PLAN_TURN_UUID}`);

    // Rejects invalid UUID before fetch
    await assert.rejects(() => http.getSessionLetter('invalid-sid'));
    await assert.rejects(() => http.getSessionLetter(SESSION_UUID, 'invalid-plan-id'));
    assert.equal(calls.length, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('4. saveSessionLetter sends PATCH with validated JSON body and CSRF token', async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  try {
    globalThis.fetch = async (url, options) => {
      calls.push({ url, options });
      return new Response(JSON.stringify(validSavedLetterResponse), {
        headers: { 'Content-Type': 'application/json' },
      });
    };

    const payload = {
      expected_latest_turn_id: TURN_UUID,
      plan_turn_id: PLAN_TURN_UUID,
      expected_revision: 0,
      title: '  催告函标题  ',
      body: '第一行\r\n第二行\r第三行',
    };

    await http.saveSessionLetter(SESSION_UUID, payload);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, `/api/sessions/${SESSION_UUID}/letter`);
    assert.equal(calls[0].options.method, 'PATCH');

    const body = JSON.parse(calls[0].options.body);
    assert.equal(body.expected_latest_turn_id, TURN_UUID);
    assert.equal(body.plan_turn_id, PLAN_TURN_UUID);
    assert.equal(body.expected_revision, 0);
    assert.equal(body.title, '催告函标题'); // trimmed
    assert.equal(body.body, '第一行\n第二行\n第三行'); // normalized CRLF/CR to LF
  } finally {
    globalThis.fetch = originalFetch;
  }
});

// ==========================================
// 3. Composable Behavior & Lifecycle Tests
// ==========================================
function createTestConsultation() {
  const session = useConsultationModule.createConsultation({});
  session.identity.value = 'account';
  session.account.value = { user: { id: 'user-001', email: 'test@example.com' } };
  session.sessionId.value = SESSION_UUID;
  session.turns.value = [
    {
      turn_id: PLAN_TURN_UUID,
      user_message: '我想退押金',
      response: {
        session_id: SESSION_UUID,
        turn_id: PLAN_TURN_UUID,
        turn_kind: 'initial_plan',
        plan: {
          summary: '退押金协商',
          actions: ['发送书面催告函'],
          communication_text: '房东您好，请按期退还押金。',
        },
      },
    },
    {
      turn_id: TURN_UUID,
      user_message: '房东不理我',
      response: {
        session_id: SESSION_UUID,
        turn_id: TURN_UUID,
        turn_kind: 'followup_answer',
        plan: null,
      },
    },
  ];
  return session;
}

test('5. createLetterDraft initial state, loadLetter, and dirty detection', async () => {
  const session = createTestConsultation();
  let clientLoads = 0;
  const mockClient = {
    getSessionLetter: async () => {
      clientLoads++;
      return { ...validSeedLetterResponse };
    },
    saveSessionLetter: async () => {
      return { ...validSavedLetterResponse };
    },
  };

  const draft = useLetterDraftModule.createLetterDraft(session, mockClient);
  assert.equal(draft.letterData.value, null);
  assert.equal(draft.isDirty.value, false);

  await draft.loadLetter(SESSION_UUID);
  assert.equal(clientLoads, 1);
  assert.equal(draft.localTitle.value, '协商沟通函');
  assert.equal(draft.localBody.value, validSeedLetterResponse.draft.body);
  assert.equal(draft.isDirty.value, false);
  assert.equal(draft.isSeed.value, true);
  assert.equal(draft.isHistorical.value, false);

  // Edit local title and body
  draft.localTitle.value = '新文书标题';
  assert.equal(draft.isDirty.value, true);

  // Discard reverts back to server draft
  draft.discardEdits();
  assert.equal(draft.localTitle.value, '协商沟通函');
  assert.equal(draft.isDirty.value, false);
});

test('6. saveLetter updates state without secondary GET and retains newer typing', async () => {
  const session = createTestConsultation();
  let getCalls = 0;
  let resolveSave;
  const savePromise = new Promise(r => { resolveSave = r; });

  const mockClient = {
    getSessionLetter: async () => {
      getCalls++;
      return { ...validSeedLetterResponse };
    },
    saveSessionLetter: async () => {
      return savePromise;
    },
  };

  const draft = useLetterDraftModule.createLetterDraft(session, mockClient);
  await draft.loadLetter(SESSION_UUID);
  assert.equal(getCalls, 1);

  draft.localBody.value = '即将提交的正文';
  const saveOp = draft.saveLetter();
  assert.equal(draft.letterSaving.value, true);

  // While save is in-flight, user types new content
  draft.localBody.value = '即将提交的正文，并且又添加了新补充';

  // Server acknowledges the save
  resolveSave({
    ...validSavedLetterResponse,
    draft: {
      ...validSavedLetterResponse.draft,
      body: '即将提交的正文',
      revision: 1,
      updated_at: '2026-10-24T12:00:00Z',
    },
  });

  await saveOp;
  assert.equal(draft.letterSaving.value, false);
  // Zero secondary GET!
  assert.equal(getCalls, 1);
  // Newer user typing is retained and remains marked as dirty!
  assert.equal(draft.localBody.value, '即将提交的正文，并且又添加了新补充');
  assert.equal(draft.isDirty.value, true);
  assert.equal(draft.saveNotice.value, '文书草稿已保存。');
});

test('7. 409 conflict and network error retain user edits and display clear error message', async () => {
  const session = createTestConsultation();
  const mockClient = {
    getSessionLetter: async () => ({ ...validSeedLetterResponse }),
    saveSessionLetter: async () => {
      const err = new Error('Conflict');
      err.status = 409;
      err.userMessage = '文书已被修改或案情已更新，请刷新核对后重试。';
      throw err;
    },
  };

  const draft = useLetterDraftModule.createLetterDraft(session, mockClient);
  await draft.loadLetter(SESSION_UUID);

  draft.localTitle.value = '修改后的标题';
  draft.localBody.value = '修改后的正文内容';

  await assert.rejects(() => draft.saveLetter());

  // Editing buffer is NOT wiped
  assert.equal(draft.localTitle.value, '修改后的标题');
  assert.equal(draft.localBody.value, '修改后的正文内容');
  assert.equal(draft.isDirty.value, true);
  assert.match(draft.saveError.value, /已被修改|已更新|刷新/);
});

test('8. Safe UUID filename and download adapter formatting', async () => {
  const session = createTestConsultation();
  let downloadedBlob = null;
  let downloadedFilename = '';
  let copiedText = '';

  const options = {
    downloadAdapter: (blob, filename) => {
      downloadedBlob = blob;
      downloadedFilename = filename;
    },
    clipboardAdapter: async (text) => {
      copiedText = text;
      return true;
    },
    uuidGenerator: () => 'e522510f-7f72-4ce0-a540-302efd1b827e',
  };

  const mockClient = {
    getSessionLetter: async () => ({ ...validSavedLetterResponse }),
    saveSessionLetter: async () => ({ ...validSavedLetterResponse }),
  };

  const draft = useLetterDraftModule.createLetterDraft(session, mockClient, options);
  await draft.loadLetter(SESSION_UUID);

  // Test copyBody
  const copiedOk = await draft.copyBody();
  assert.equal(copiedOk, true);
  assert.ok(copiedText.startsWith(validSavedLetterResponse.draft.body));
  assert.match(copiedText, /核对交接照片/);
  assert.match(copiedText, /不代表事实已核实或律师审查通过/);
  assert.match(copiedText, /12348/);

  // Test downloadTxt
  draft.downloadTxt();
  assert.equal(downloadedFilename, 'letter-e522510f-7f72-4ce0-a540-302efd1b827e.txt');
  assert.ok(downloadedBlob);

  const downloadedText = await downloadedBlob.text();
  assert.match(downloadedText, /【协商草稿，发送前请核对】/);
  assert.match(downloadedText, /文书标题：关于尽快退还房屋押金的协商沟通函/);
  assert.match(downloadedText, /核对交接照片/);
});

test('9. Safe UUID fallback generation rejects directory traversal', () => {
  const safeFilename = useLetterDraftModule.generateSafeTxtFilename(() => '../../dangerous/path/bad.txt');
  assert.match(safeFilename, /^letter-[0-9a-f-]{36}\.txt$/);
  assert.equal(safeFilename.includes('..'), false);
  assert.equal(safeFilename.includes('/'), false);
  assert.equal(safeFilename.includes('\\'), false);
});

// ==========================================
// 4. UI Component SSR Rendering Tests
// ==========================================
test('10. CaseDetails renders compact letter draft button when canUseLetter is true', async () => {
  const CaseDetailsComp = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;

  // Case A: canUseLetter false -> no button rendered
  const htmlWithout = await renderToString(
    createSSRApp(CaseDetailsComp, {
      canUseLetter: false,
      canUseActions: false,
      latestResponse: { case_facts: [] },
    })
  );
  assert.equal(htmlWithout.includes('协商文书'), false);
  assert.equal(htmlWithout.includes('letter-draft-btn'), false);

  // Case B: canUseLetter true -> button rendered
  const htmlWith = await renderToString(
    createSSRApp(CaseDetailsComp, {
      canUseLetter: true,
      letterDisabled: false,
      canUseActions: true,
      latestResponse: { case_facts: [] },
    })
  );
  assert.ok(htmlWith.includes('协商文书'));
  assert.ok(htmlWith.includes('letter-draft-btn'));
  assert.ok(htmlWith.includes('行动记录'));
  assert.ok(htmlWith.includes('导出摘要'));

  // Case C: letterDisabled true -> button has disabled attribute
  const htmlDisabled = await renderToString(
    createSSRApp(CaseDetailsComp, {
      canUseLetter: true,
      letterDisabled: true,
      latestResponse: { case_facts: [] },
    })
  );
  assert.match(htmlDisabled, /class="[^"]*letter-draft-btn[^"]*"[^>]*disabled/);
});

test('11. LetterDraftModal renders accessible dialog, aria-labels, buttons and historical warning', async () => {
  const ModalComp = (await server.ssrLoadModule('/src/live/LetterDraftModal.vue')).default;

  // Editable seed draft
  const htmlSeed = await renderToString(
    createSSRApp(ModalComp, {
      letterData: validSeedLetterResponse,
      loading: false,
      error: '',
      saving: false,
      saveError: '',
      saveNotice: '',
      busy: false,
      localTitle: '协商沟通函',
      localBody: '文书正文内容',
      isDirty: false,
      isHistorical: false,
      selectedPlanTurnId: null,
    })
  );

  assert.ok(htmlSeed.includes('协商文书'));
  assert.ok(htmlSeed.includes('aria-label="文书标题"'));
  assert.ok(htmlSeed.includes('aria-label="文书正文"'));
  assert.ok(htmlSeed.includes('aria-label="保存草稿"'));
  assert.ok(htmlSeed.includes('aria-label="预览文书"'));
  assert.ok(htmlSeed.includes('aria-label="复制正文"'));
  assert.ok(htmlSeed.includes('aria-label="下载TXT"'));
  assert.ok(htmlSeed.includes('方案原文引用'));
  assert.ok(htmlSeed.includes('发送前核对事项'));

  // Historical read-only draft
  const htmlHistorical = await renderToString(
    createSSRApp(ModalComp, {
      letterData: validHistoricalLetterResponse,
      loading: false,
      error: '',
      saving: false,
      saveError: '',
      saveNotice: '',
      busy: false,
      localTitle: '历史催告函草稿',
      localBody: '历史正文',
      isDirty: false,
      isHistorical: true,
      selectedPlanTurnId: HISTORICAL_PLAN_UUID,
    })
  );

  assert.ok(htmlHistorical.includes('历史草稿'));
  assert.ok(htmlHistorical.includes('尚未按最新案情核对'));
  // Inputs have readonly
  assert.match(htmlHistorical, /id="letter-title"[^>]*readonly/);
  assert.match(htmlHistorical, /id="letter-body"[^>]*readonly/);
});

test('12. LetterDraftModal displays saveError above form without hiding editing inputs', async () => {
  const ModalComp = (await server.ssrLoadModule('/src/live/LetterDraftModal.vue')).default;

  const html = await renderToString(
    createSSRApp(ModalComp, {
      letterData: validSeedLetterResponse,
      loading: false,
      error: '',
      saving: false,
      saveError: '文书已被修改或案情已更新，请刷新核对后重试。',
      saveNotice: '',
      busy: false,
      localTitle: '用户修改标题',
      localBody: '用户修改正文',
      isDirty: true,
      isHistorical: false,
      selectedPlanTurnId: null,
    })
  );

  assert.ok(html.includes('文书已被修改或案情已更新'));
  // Form elements remain rendered and visible
  assert.ok(html.includes('id="letter-title"'));
  assert.ok(html.includes('id="letter-body"'));
  assert.ok(html.includes('用户修改标题'));
  assert.ok(html.includes('用户修改正文'));
});
