import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';

let server;
let http;
let clientModule;
let useCaseManagementModule;

const initialPlanFixture = JSON.parse(
  await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')
).response;

const factCollectionFixture = JSON.parse(
  await readFile(new URL('../src/preview/fixtures/fact_collection.json', import.meta.url), 'utf8')
).response;

const SESSION_UUID = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const TURN_UUID = '30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';

const legacySessionSummary = {
  session_id: SESSION_UUID,
  title: '退还租房押金咨询',
  scenario_id: 'deposit_deduction',
  status: 'ready',
  created_at: '2026-10-23T10:00:00Z',
  updated_at: '2026-10-23T10:30:00Z',
  expires_at: '2026-11-23T10:30:00Z',
  // missing pinned, archived, metadata_revision
};

const modernSessionSummary = {
  ...legacySessionSummary,
  pinned: true,
  archived: false,
  metadata_revision: 3,
};

const validFactsPayload = {
  session_id: SESSION_UUID,
  scenario_id: 'deposit_deduction',
  latest_turn_id: TURN_UUID,
  fields: [
    {
      key: 'deposit_amount',
      label: '押金总额',
      type: 'number',
      value: 2000,
      options: [],
      required: true,
      review_state: 'confirmed',
      source_turn_id: TURN_UUID,
      source_excerpt: '房东收了我2000元押金',
      attachment_ids: ['a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d'],
    },
    {
      key: 'deduction_agreed',
      label: '是否有扣减约定',
      type: 'boolean',
      value: false,
      options: [],
      required: false,
      review_state: 'unconfirmed',
      source_turn_id: null,
      source_excerpt: null,
      attachment_ids: [],
    },
    {
      key: 'rent_end_date',
      label: '退租日期',
      type: 'date',
      value: '2026-10-20',
      options: [],
      required: false,
      review_state: 'confirmed',
      source_turn_id: TURN_UUID,
      source_excerpt: '2026年10月20日交钥匙退房',
      attachment_ids: [],
    },
  ],
};

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  http = await server.ssrLoadModule('/src/api/http.js');
  clientModule = await server.ssrLoadModule('/src/api/client.ts');
  useCaseManagementModule = await server.ssrLoadModule('/src/composables/useCaseManagement.ts').catch(() => null);
});

after(async () => {
  await server?.close();
});

test('1. validateSessionSummary defaults missing pinned, archived, metadata_revision to false, false, 0', () => {
  const parsed = http.validateSessionSummary({ ...legacySessionSummary });
  assert.equal(parsed.pinned, false, 'pinned should default to false');
  assert.equal(parsed.archived, false, 'archived should default to false');
  assert.equal(parsed.metadata_revision, 0, 'metadata_revision should default to 0');
  assert.equal(parsed.title, '退还租房押金咨询');
});

test('2. validateSessionSummary rejects title > 80 chars, invalid pinned type, negative revision', () => {
  assert.throws(
    () => http.validateSessionSummary({ ...modernSessionSummary, title: '长'.repeat(81) }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );
  assert.throws(
    () => http.validateSessionSummary({ ...modernSessionSummary, pinned: 'yes' }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );
  assert.throws(
    () => http.validateSessionSummary({ ...modernSessionSummary, archived: 1 }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );
  assert.throws(
    () => http.validateSessionSummary({ ...modernSessionSummary, metadata_revision: -1 }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );
  assert.throws(
    () => http.validateSessionSummary({ ...modernSessionSummary, metadata_revision: 1.5 }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );
});

test('3. listSessions sends default archived=active, and properly encodes q and filter', async () => {
  const originalFetch = globalThis.fetch;
  try {
    let capturedUrl = '';
    globalThis.fetch = async (url) => {
      capturedUrl = url;
      return Response.json({ sessions: [modernSessionSummary] });
    };

    // Default call
    await http.listSessions();
    assert.equal(capturedUrl, '/api/sessions?archived=active');

    // Call with search keyword and archived=all
    await http.listSessions({ q: '押金 & 房东', archived: 'all' });
    const urlObj = new URL(capturedUrl, 'http://localhost');
    assert.equal(urlObj.pathname, '/api/sessions');
    assert.equal(urlObj.searchParams.get('q'), '押金 & 房东');
    assert.equal(urlObj.searchParams.get('archived'), 'all');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('4. updateSessionMetadata sends PATCH with expected_revision, supports null title, pinned, archived', async () => {
  const originalFetch = globalThis.fetch;
  try {
    let capturedUrl = '';
    let capturedMethod = '';
    let capturedBody = null;

    globalThis.fetch = async (url, options) => {
      capturedUrl = url;
      capturedMethod = options.method;
      capturedBody = JSON.parse(options.body);
      return Response.json({
        ...modernSessionSummary,
        title: capturedBody.title === null ? '自动标题：押金纠纷' : capturedBody.title || modernSessionSummary.title,
        pinned: capturedBody.pinned ?? modernSessionSummary.pinned,
        archived: capturedBody.archived ?? modernSessionSummary.archived,
        metadata_revision: capturedBody.expected_revision + 1,
      });
    };

    // Rename
    const renamed = await http.updateSessionMetadata(SESSION_UUID, {
      expected_revision: 3,
      title: '修改后的案名',
    });
    assert.equal(capturedUrl, `/api/sessions/${SESSION_UUID}`);
    assert.equal(capturedMethod, 'PATCH');
    assert.equal(capturedBody.expected_revision, 3);
    assert.equal(capturedBody.title, '修改后的案名');
    assert.equal(renamed.metadata_revision, 4);

    // Restore auto title via null
    const restored = await http.updateSessionMetadata(SESSION_UUID, {
      expected_revision: 4,
      title: null,
    });
    assert.equal(capturedBody.title, null);
    assert.equal(restored.title, '自动标题：押金纠纷');

    // Pin & Archive
    await http.updateSessionMetadata(SESSION_UUID, {
      expected_revision: 5,
      pinned: true,
      archived: false,
    });
    assert.equal(capturedBody.pinned, true);
    assert.equal(capturedBody.archived, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('5. validateSessionFacts validates valid payload and rejects unknown structure or malformed field types', () => {
  const valid = http.validateSessionFacts(validFactsPayload);
  assert.equal(valid.fields.length, 3);
  assert.equal(valid.fields[0].key, 'deposit_amount');

  // Unknown structure: missing fields array
  assert.throws(
    () => http.validateSessionFacts({ session_id: SESSION_UUID }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );

  // Unknown field type: 'magic_type'
  assert.throws(
    () =>
      http.validateSessionFacts({
        ...validFactsPayload,
        fields: [{ ...validFactsPayload.fields[0], type: 'magic_type' }],
      }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );

  // Invalid review_state
  assert.throws(
    () =>
      http.validateSessionFacts({
        ...validFactsPayload,
        fields: [{ ...validFactsPayload.fields[0], review_state: 'verified_by_ai' }],
      }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );

  // Extra unauthorized fields in fact field
  assert.throws(
    () =>
      http.validateSessionFacts({
        ...validFactsPayload,
        fields: [{ ...validFactsPayload.fields[0], hacked_slot: true }],
      }),
    (err) => err.code === 'invalid_response' || /invalid/i.test(err.message)
  );
});

test('6. getSessionFacts returns empty fields for null scenario without inventing fields', async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      Response.json({
        session_id: SESSION_UUID,
        scenario_id: null,
        latest_turn_id: TURN_UUID,
        fields: [],
      });

    const res = await http.getSessionFacts(SESSION_UUID);
    assert.equal(res.scenario_id, null);
    assert.deepEqual(res.fields, []);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('7. updateSessionFacts sends POST with typed scalar updates, rejects empty updates, does not send unchanged fields', async () => {
  const originalFetch = globalThis.fetch;
  try {
    let capturedUrl = '';
    let capturedMethod = '';
    let capturedBody = null;

    globalThis.fetch = async (url, options) => {
      capturedUrl = url;
      capturedMethod = options.method;
      capturedBody = JSON.parse(options.body);
      return Response.json({
        session: modernSessionSummary,
        turns: [
          {
            turn_id: TURN_UUID,
            user_message: '房东不退押金',
            response: factCollectionFixture,
            created_at: '2026-10-23T10:00:00Z',
          },
        ],
      });
    };

    // Rejects empty updates
    await assert.rejects(
      http.updateSessionFacts(SESSION_UUID, {
        expected_latest_turn_id: TURN_UUID,
        expected_scenario_id: 'deposit_deduction',
        updates: {},
      }),
      (err) => err.code === 'invalid_request' || /updates/i.test(err.message)
    );

    // Sends typed updates (deposit_amount: 2500, deduction_agreed: false, other fields omitted)
    const result = await http.updateSessionFacts(SESSION_UUID, {
      expected_latest_turn_id: TURN_UUID,
      expected_scenario_id: 'deposit_deduction',
      updates: {
        deposit_amount: 2500,
        deduction_agreed: false,
      },
    });

    assert.equal(capturedUrl, `/api/sessions/${SESSION_UUID}/facts`);
    assert.equal(capturedMethod, 'POST');
    assert.equal(capturedBody.expected_latest_turn_id, TURN_UUID);
    assert.equal(capturedBody.expected_scenario_id, 'deposit_deduction');
    assert.deepEqual(capturedBody.updates, {
      deposit_amount: 2500,
      deduction_agreed: false,
    });
    assert.equal(result.turns.length, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('8. useCaseManagement handles search debounce, stale response isolation, and does not trigger consultation', async () => {
  const { createCaseManager } = await server.ssrLoadModule('/src/composables/useCaseManagement.ts');
  const sessionModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');

  let consultStreamCalls = 0;
  const mockClient = {
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async (opts = {}) => ({
      sessions: [
        {
          ...modernSessionSummary,
          title: `Result for ${opts.q || 'all'}`,
        },
      ],
    }),
    consultStream: async () => {
      consultStreamCalls++;
      return initialPlanFixture;
    },
    clearCsrfToken: () => {},
  };

  const consultation = sessionModule.createConsultation(mockClient);
  await consultation.initialize();
  consultation.draft.value = '重要未发送草稿';

  const caseMgr = createCaseManager(consultation, mockClient);

  // Setting search query must NOT invoke consultation stream!
  caseMgr.searchQuery.value = '押金';
  await caseMgr.searchNow();
  assert.equal(consultStreamCalls, 0, 'Search must never trigger consultation stream');
  assert.equal(consultation.draft.value, '重要未发送草稿', 'Draft must be preserved during search');
  assert.equal(caseMgr.sessions.value[0]?.title, 'Result for 押金');

  // Stale response isolation test
  let slowResolve;
  let fastResolve;
  const slowPromise = new Promise((resolve) => {
    slowResolve = resolve;
  });
  const fastPromise = new Promise((resolve) => {
    fastResolve = resolve;
  });

  let callCount = 0;
  mockClient.listSessions = async (opts) => {
    callCount++;
    if (callCount === 1) {
      return slowPromise;
    }
    return fastPromise;
  };

  const req1 = caseMgr.search('slow');
  const req2 = caseMgr.search('fast');

  // Fast resolves first
  fastResolve({
    sessions: [{ ...modernSessionSummary, title: 'Fast Result' }],
  });
  await req2;
  assert.equal(caseMgr.sessions.value[0]?.title, 'Fast Result');

  // Slow resolves later
  slowResolve({
    sessions: [{ ...modernSessionSummary, title: 'Slow Outdated Result' }],
  });
  await req1;
  // Outdated result must NOT overwrite the fast result!
  assert.equal(caseMgr.sessions.value[0]?.title, 'Fast Result');
});

test('9. facts saving preserves unsent draft & pending attachments, updates turns, and 409 conflict reports error without faking success', async () => {
  const { createCaseManager } = await server.ssrLoadModule('/src/composables/useCaseManagement.ts');
  const sessionModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');

  let patchFactsCalled = false;
  const mockClient = {
    getRuntimeConfig: async () => ({ identity_mode: 'local_full_test' }),
    getPrivacyPolicy: async () => ({ version: 'v1', text: 'privacy' }),
    listSessions: async () => ({ sessions: [modernSessionSummary] }),
    getSessionFacts: async () => validFactsPayload,
    updateSessionFacts: async () => {
      patchFactsCalled = true;
      return {
        session: modernSessionSummary,
        turns: [
          {
            turn_id: 'turn-new-fact',
            user_message: '',
            response: factCollectionFixture,
            created_at: '2026-10-23T11:00:00Z',
          },
        ],
      };
    },
    clearCsrfToken: () => {},
  };

  const consultation = sessionModule.createConsultation(mockClient);
  await consultation.initialize();
  consultation.sessionId.value = SESSION_UUID;
  consultation.draft.value = '正在输入的追问草稿';
  consultation.attachments.value = [{ id: 'att-1', original_name: '证据.pdf', status: 'confirmed' }];

  const caseMgr = createCaseManager(consultation, mockClient);
  await caseMgr.loadFacts(SESSION_UUID);
  assert.equal(caseMgr.facts.value?.fields.length, 3);

  // Save facts update
  await caseMgr.saveFactUpdates({ deposit_amount: 3000 });
  assert.equal(patchFactsCalled, true);
  assert.equal(consultation.draft.value, '正在输入的追问草稿', 'Draft must be intact after facts save');
  assert.equal(consultation.attachments.value.length, 1, 'Attachments must be intact after facts save');
  assert.equal(consultation.turns.value.length, 1);
  assert.equal(consultation.turns.value[0].turn_id, 'turn-new-fact');

  // 409 Conflict handling
  mockClient.updateSessionFacts = async () => {
    const err = new Error('案情已有更新，请核对后重试。');
    err.status = 409;
    err.userMessage = '案情已有更新，请核对后重试。';
    throw err;
  };

  await assert.rejects(
    caseMgr.saveFactUpdates({ deposit_amount: 3500 }),
    /案情已有更新/
  );
  // Turns should not have changed to any fake success
  assert.equal(consultation.turns.value.length, 1);
});
