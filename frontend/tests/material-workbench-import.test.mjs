import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp, ref, nextTick } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __dirname = fileURLToPath(new URL('.', import.meta.url));

let server;
let extractValidDate;
let buildCandidatesFromReview;
let verifyAttachmentOwnership;
let validateImportQuotas;
let prepareImportPayload;
let useMaterialWorkbenchImport;
let MaterialImportDialog;
let MaterialReviewTool;
let ToolsWorkspace;

before(async () => {
  const root = process.cwd().replace(/\\/g, '/').endsWith('frontend')
    ? process.cwd()
    : `${process.cwd()}/frontend`;
  server = await createServer({
    root,
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  const helper = await server.ssrLoadModule('/src/composables/materialWorkbenchImport.ts');
  extractValidDate = helper.extractValidDate;
  buildCandidatesFromReview = helper.buildCandidatesFromReview;
  verifyAttachmentOwnership = helper.verifyAttachmentOwnership;
  validateImportQuotas = helper.validateImportQuotas;
  prepareImportPayload = helper.prepareImportPayload;
  useMaterialWorkbenchImport = helper.useMaterialWorkbenchImport;

  MaterialImportDialog = (await server.ssrLoadModule('/src/components/tools/MaterialImportDialog.vue')).default;
  MaterialReviewTool = (await server.ssrLoadModule('/src/components/tools/MaterialReviewTool.vue')).default;
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
});

after(async () => {
  await server?.close();
});

test('extractValidDate: accepts real valid dates in 1900..9998 and rejects invalid/out-of-range dates', () => {
  assert.equal(extractValidDate('2026年3月1日'), '2026-03-01');
  assert.equal(extractValidDate('2026-03-01'), '2026-03-01');
  assert.equal(extractValidDate('2026/10/26'), '2026-10-26');
  assert.equal(extractValidDate('2026.5.9'), '2026-05-09');
  assert.equal(extractValidDate('1900-01-01'), '1900-01-01');
  assert.equal(extractValidDate('9998-12-31'), '9998-12-31');

  // Boundary out of range:
  assert.equal(extractValidDate('1899-12-31'), null);
  assert.equal(extractValidDate('9999-01-01'), null);

  // Invalid calendar dates:
  assert.equal(extractValidDate('2026-02-30'), null);
  assert.equal(extractValidDate('2026-04-31'), null);
  assert.equal(extractValidDate('2026-13-01'), null);
  assert.equal(extractValidDate('not a date'), null);
  assert.equal(extractValidDate(''), null);
});

test('buildCandidatesFromReview: extracts only valid dates, defaults all unchecked, dedupes same source+para+date, and caps at 30', () => {
  const review = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [
      {
        source_id: 'src-1',
        attachment_id: null,
        name: '租赁合同',
        origin: 'pasted_text',
        paragraphs: [
          { index: 1, text: '2026年3月1日签订合同，约定2026-03-01交付房屋。' },
          { index: 2, text: '2026年4月1日缴纳租金，2026年4月1日再次确认。' },
        ],
        hits: [
          { kind: 'date', label: '签订日期', excerpt: '2026年3月1日', paragraph_index: 1 },
          { kind: 'date', label: '交付日期', excerpt: '2026-03-01', paragraph_index: 1 }, // duplicate para 1 & date
          { kind: 'date', label: '缴租日期', excerpt: '2026年4月1日', paragraph_index: 2 },
          { kind: 'date', label: '重复缴租', excerpt: '2026年4月1日', paragraph_index: 2 }, // duplicate para 2 & date
          { kind: 'date', label: '无效日期', excerpt: '2026-02-30', paragraph_index: 2 }, // invalid date ignored
          { kind: 'amount', label: '金额', excerpt: '3000元', paragraph_index: 2 }, // not a date
        ],
        checks: [],
      },
    ],
    evidence_outline: [
      { number: 1, source_id: 'src-1', name: '房屋租赁合同', description: '证明双方租赁事实' },
    ],
  };

  const summary = buildCandidatesFromReview(review);
  assert.equal(summary.evidenceCandidates.length, 1);
  assert.equal(summary.evidenceCandidates[0].selected, false, 'evidence candidate must default to unchecked');
  assert.equal(summary.evidenceCandidates[0].name, '房屋租赁合同');

  assert.equal(summary.dateCandidates.length, 2);
  assert.equal(summary.dateCandidates[0].selected, false, 'date candidate must default to unchecked');
  assert.equal(summary.dateCandidates[0].confirmed, false, 'date clue confirmed must be false');
  assert.equal(summary.dateCandidates[0].happened_on, '2026-03-01');
  assert.equal(summary.dateCandidates[1].happened_on, '2026-04-01');
  assert.equal(summary.isDateTruncated, false);
});

test('buildCandidatesFromReview: enforces 3 source evidence limit and 30 date candidate limit with truncation notice', () => {
  const sources = [];
  const outline = [];
  for (let s = 1; s <= 5; s++) {
    const hits = [];
    const paras = [];
    for (let p = 1; p <= 12; p++) {
      paras.push({ index: p, text: `第${p}段内容` });
      hits.push({
        kind: 'date',
        label: `日期${s}-${p}`,
        excerpt: `2026-01-${String(p).padStart(2, '0')}`,
        paragraph_index: p,
      });
    }
    sources.push({
      source_id: `src-${s}`,
      attachment_id: null,
      name: `材料${s}`,
      origin: 'pasted_text',
      paragraphs: paras,
      hits,
      checks: [],
    });
    outline.push({ number: s, source_id: `src-${s}`, name: `证据${s}`, description: `说明${s}` });
  }

  const review = {
    mode: 'local_review',
    notice: '完成',
    source_count: 5,
    sources,
    evidence_outline: outline,
  };

  const summary = buildCandidatesFromReview(review);
  assert.equal(summary.evidenceCandidates.length, 3, 'evidence candidates must be capped at 3');
  assert.equal(summary.isEvidenceTruncated, true, 'evidence truncation flag must be true');
  assert.equal(summary.dateCandidates.length, 30, 'date candidates must be capped at 30');
  assert.equal(summary.isDateTruncated, true, 'date truncation flag must be true');
});

test('verifyAttachmentOwnership: handles bound to current case, bound to other case, confirmed unsent, and pasted text', () => {
  const currentSessionId = '11111111-1111-4111-8111-111111111111';
  const sessionData = {
    session: { session_id: currentSessionId, title: '房屋租赁纠纷' },
    turns: [
      {
        turn_id: 'turn-1',
        user_message: '你好',
        created_at: '2026-10-26T00:00:00Z',
        response: {
          session_id: currentSessionId,
          turn_id: 'turn-1',
          attachments: [
            { id: 'att-current-case-1', name: '合同原件.pdf', status: 'bound' },
          ],
        },
      },
    ],
  };

  // Case 1: Bound to current case
  const res1 = verifyAttachmentOwnership(
    sessionData,
    { id: 'att-current-case-1', status: 'bound', name: '合同原件.pdf' },
    'confirmed_attachment'
  );
  assert.equal(res1.ok, true);
  assert.equal(res1.attachment_id, 'att-current-case-1');
  assert.equal(res1.isBoundToCurrent, true);

  // Case 2: Bound but NOT in current case turns -> REFUSE IMPORT
  const res2 = verifyAttachmentOwnership(
    sessionData,
    { id: 'att-other-case-99', status: 'bound', name: '别案合同.pdf' },
    'confirmed_attachment'
  );
  assert.equal(res2.ok, false);
  assert.match(res2.error, /绑定至其他案件|不属于当前案件/);

  // Case 3: Confirmed but unsent material -> personal note only, attachment_id = null
  const res3 = verifyAttachmentOwnership(
    sessionData,
    { id: 'att-unsent-2', status: 'confirmed', name: '未发送截图.png' },
    'confirmed_attachment'
  );
  assert.equal(res3.ok, true);
  assert.equal(res3.attachment_id, null);
  assert.equal(res3.isBoundToCurrent, false);
  assert.match(res3.notice, /未关联原件|个人文字笔记/);

  // Case 4: Pasted text -> attachment_id = null
  const res4 = verifyAttachmentOwnership(
    sessionData,
    null,
    'pasted_text'
  );
  assert.equal(res4.ok, true);
  assert.equal(res4.attachment_id, null);
  assert.match(res4.notice, /非PDF页码|个人笔记/);

  // Case 5: Missing or unknown attachment review -> reject
  const res5 = verifyAttachmentOwnership(
    sessionData,
    null,
    'confirmed_attachment'
  );
  assert.equal(res5.ok, false);
});

test('validateImportQuotas: rejects import if evidence > 50 or timeline > 100 before writing', () => {
  const dummyBaseline = {
    session_id: '11111111-1111-4111-8111-111111111111',
    latest_turn_id: 'turn-1',
    revision: 2,
    evidence: new Array(49).fill({ id: 'e', name: 'x', purpose: '', status: 'missing', attachment_id: null, notes: '' }),
    timeline: new Array(98).fill({ id: 't', title: 'x', happened_on: null, notes: '', evidence_ids: [], confirmed: false }),
    reminders: [],
    claims: [],
    versions: [],
    updated_at: null,
  };

  const errEv = validateImportQuotas(dummyBaseline, 2, 1);
  assert.match(errEv, /证据/);

  const errTl = validateImportQuotas(dummyBaseline, 1, 3);
  assert.match(errTl, /时间线/);

  const ok = validateImportQuotas(dummyBaseline, 1, 2);
  assert.equal(ok, null);
});

test('prepareImportPayload: preserves all reminders, claims, timeline, evidence and omits versions', () => {
  const baseline = {
    session_id: '11111111-1111-4111-8111-111111111111',
    latest_turn_id: 'turn-1',
    revision: 5,
    evidence: [
      { id: '22222222-2222-4222-8222-222222222222', name: '原有证据', purpose: '证明借款', status: 'collected', attachment_id: null, notes: '原备注' },
    ],
    reminders: [
      { id: '33333333-3333-4333-8333-333333333333', title: '诉讼时效届满', date: '2027-01-01', done: false },
    ],
    timeline: [
      { id: '44444444-4444-4444-8444-444444444444', title: '借款发生', happened_on: '2025-01-01', notes: '', evidence_ids: [], confirmed: true },
    ],
    claims: [
      { id: '55555555-5555-4555-8555-555555555555', title: '要求返还借款', gaps: '', links: [] },
    ],
    versions: [
      { id: '66666666-6666-4666-8666-666666666666', title: '起诉状v1', body: '正文', source_turn_id: null, created_at: '2026-10-26T00:00:00Z' },
    ],
    updated_at: '2026-10-26T00:00:00Z',
  };

  const selectedEvidence = [
    {
      id: '77777777-7777-4777-8777-777777777777',
      name: '转账记录截图',
      purpose: '证明转账事实',
      status: 'collected',
      attachment_id: '88888888-8888-4888-8888-888888888888',
      notes: '新导入证据',
    },
  ];

  const selectedTimeline = [
    {
      id: '99999999-9999-4999-8999-999999999999',
      title: '转账时间线索',
      happened_on: '2026-03-01',
      notes: '待核对',
      evidence_ids: ['77777777-7777-4777-8777-777777777777'],
      confirmed: false,
    },
  ];

  const payload = prepareImportPayload(baseline, selectedEvidence, selectedTimeline);
  assert.equal(payload.expected_latest_turn_id, baseline.latest_turn_id);
  assert.equal(payload.expected_revision, baseline.revision);
  assert.equal(payload.evidence.length, 2);
  assert.equal(payload.evidence[0].id, baseline.evidence[0].id);
  assert.equal(payload.evidence[1].id, selectedEvidence[0].id);
  assert.equal(payload.reminders.length, 1);
  assert.equal(payload.claims.length, 1);
  assert.equal(payload.timeline.length, 2);
  assert.equal(payload.timeline[1].confirmed, false, 'date clue must remain confirmed=false');
  assert.equal('versions' in payload, false, 'versions must not be sent via PUT');
});

test('useMaterialWorkbenchImport: handles CAS 409 conflict, preserves selections, and reloads baseline', async () => {
  const sid = '11111111-1111-4111-8111-111111111111';
  let updateAttempts = 0;
  let baselineRevision = 1;

  const mockSession = {
    session: { session_id: sid, title: '侵权纠纷案' },
    turns: [],
  };

  const mockBaseline = {
    session_id: sid,
    latest_turn_id: 'turn-1',
    revision: baselineRevision,
    evidence: [],
    timeline: [],
    reminders: [],
    claims: [],
    versions: [],
    updated_at: null,
  };

  const client = {
    getSessionFn: async () => mockSession,
    getAttachmentFn: async () => ({ id: 'att-1', status: 'confirmed' }),
    getWorkbenchFn: async () => ({ ...mockBaseline, revision: baselineRevision }),
    updateWorkbenchFn: async (s, payload) => {
      updateAttempts++;
      if (updateAttempts === 1) {
        const err = new Error('Conflict');
        err.status = 409;
        err.userMessage = '工作台已被修改，请核对最新基线。';
        throw err;
      }
      return { ...mockBaseline, revision: payload.expected_revision + 1 };
    },
  };

  const composable = useMaterialWorkbenchImport(client);

  const sampleReview = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [
      {
        source_id: 'src-1',
        attachment_id: null,
        name: '侵权截图',
        origin: 'pasted_text',
        paragraphs: [{ index: 1, text: '2026年5月1日发布不当言论。' }],
        hits: [{ kind: 'date', label: '发布日期', excerpt: '2026年5月1日', paragraph_index: 1 }],
        checks: [],
      },
    ],
    evidence_outline: [{ number: 1, source_id: 'src-1', name: '微博截图', description: '证明侵权事实' }],
  };

  await composable.openImportDialog(sid, sampleReview, { generation: 1, identity: 'account' });
  assert.equal(composable.isOpen.value, true);
  assert.equal(composable.ownershipReady.value, true);
  assert.equal(composable.evidenceCandidates.value.length, 1);
  assert.equal(composable.dateCandidates.value.length, 1);

  // User explicitly selects candidates and modifies fields
  composable.evidenceCandidates.value[0].selected = true;
  composable.evidenceCandidates.value[0].name = '自定义截图标题';
  composable.dateCandidates.value[0].selected = true;
  composable.dateCandidates.value[0].title = '自定义发布时间线索';

  // First confirmImport fails with 409
  const res1 = await composable.confirmImport();
  assert.equal(res1, false);
  assert.equal(composable.conflict.value, true);
  assert.match(composable.error.value, /工作台已被修改/);

  // User edits and selections are preserved
  assert.equal(composable.evidenceCandidates.value[0].selected, true);
  assert.equal(composable.evidenceCandidates.value[0].name, '自定义截图标题');
  assert.equal(composable.dateCandidates.value[0].selected, true);
  assert.equal(composable.dateCandidates.value[0].title, '自定义发布时间线索');

  // Reload baseline
  baselineRevision = 2;
  await composable.reloadBaseline();
  assert.equal(composable.baseline.value.revision, 2);
  assert.equal(composable.conflict.value, false);

  // Second confirmImport succeeds with updated revision
  const res2 = await composable.confirmImport();
  assert.equal(res2, true);
  assert.equal(composable.isImported.value, true);
  assert.equal(composable.isOpen.value, false);
});

test('useMaterialWorkbenchImport: ownership failure prevents confirmImport even if only date selected and reloadBaseline cannot bypass', async () => {
  const sid = '11111111-1111-4111-8111-111111111111';
  let putCallCount = 0;
  let getWbCallCount = 0;

  const client = {
    getSessionFn: async () => ({
      session: { session_id: sid, title: '案件A' },
      turns: [{ response: { attachments: [{ id: 'att-case-a-only' }] } }],
    }),
    getAttachmentFn: async (id) => ({
      id,
      status: 'bound',
      name: '他案附件.pdf',
    }),
    getWorkbenchFn: async () => {
      getWbCallCount++;
      return {
        session_id: sid,
        latest_turn_id: 't-1',
        revision: 1,
        evidence: [],
        timeline: [],
        reminders: [],
        claims: [],
        versions: [],
      };
    },
    updateWorkbenchFn: async () => {
      putCallCount++;
      return { session_id: sid, revision: 2, evidence: [], timeline: [], reminders: [], claims: [] };
    },
  };

  const composable = useMaterialWorkbenchImport(client);
  const review = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [
      {
        source_id: 'src-foreign',
        attachment_id: 'att-case-b-bound',
        name: '他案附件.pdf',
        origin: 'confirmed_attachment',
        paragraphs: [{ index: 1, text: '2026年1月1日约定。' }],
        hits: [{ kind: 'date', label: '日期', excerpt: '2026-01-01', paragraph_index: 1 }],
        checks: [],
      },
    ],
    evidence_outline: [],
  };

  await composable.openImportDialog(sid, review, { generation: 1, identity: 'account' });
  assert.equal(composable.ownershipReady.value, false);
  assert.equal(composable.ownershipFatal.value, true);
  assert.equal(composable.baseline.value, null, 'baseline must remain null on ownership failure');
  assert.match(composable.error.value, /绑定至其他案件|不属于当前案件/);

  // User selects only the date candidate
  assert.equal(composable.dateCandidates.value.length, 1);
  composable.dateCandidates.value[0].selected = true;

  // Attempt to confirmImport: MUST be rejected and MUST NOT send PUT!
  const res = await composable.confirmImport();
  assert.equal(res, false);
  assert.equal(putCallCount, 0, 'must not send PUT when ownership verification failed');

  // reloadBaseline cannot bypass ownership failure
  await composable.reloadBaseline();
  assert.equal(composable.ownershipReady.value, false);
  assert.equal(composable.ownershipFatal.value, true);
  assert.equal(composable.baseline.value, null);

  // confirmImport still rejected without PUT
  const resAfterReload = await composable.confirmImport();
  assert.equal(resAfterReload, false);
  assert.equal(putCallCount, 0, 'reloadBaseline cannot bypass ownership check');
});

test('useMaterialWorkbenchImport: concurrent confirmImport prevents duplicate PUTs and success prevents re-import', async () => {
  const sid = '11111111-1111-4111-8111-111111111111';
  let putCallCount = 0;
  let resolvePut;
  const putPromise = new Promise((resolve) => { resolvePut = resolve; });

  const client = {
    getSessionFn: async () => ({ session: { session_id: sid, title: '案件' }, turns: [] }),
    getAttachmentFn: async () => ({ id: 'att-1', status: 'confirmed' }),
    getWorkbenchFn: async () => ({
      session_id: sid,
      latest_turn_id: 't-1',
      revision: 1,
      evidence: [],
      timeline: [],
      reminders: [],
      claims: [],
      versions: [],
    }),
    updateWorkbenchFn: async (s, payload) => {
      putCallCount++;
      await putPromise;
      return { session_id: sid, revision: 2, evidence: payload.evidence, timeline: payload.timeline, reminders: [], claims: [] };
    },
  };

  const composable = useMaterialWorkbenchImport(client);
  const review = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [{
      source_id: 'src-1',
      attachment_id: null,
      name: '材料',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: '2026年3月1日' }],
      hits: [{ kind: 'date', label: '日期', excerpt: '2026年3月1日', paragraph_index: 1 }],
      checks: [],
    }],
    evidence_outline: [],
  };

  await composable.openImportDialog(sid, review, { generation: 1, identity: 'account' });
  composable.dateCandidates.value[0].selected = true;

  // Launch first import
  const p1 = composable.confirmImport();
  assert.equal(composable.busy.value, true);

  // Launch second concurrent import while first is in-flight: must be rejected without sending new PUT
  const p2 = composable.confirmImport();
  const res2 = await p2;
  assert.equal(res2, false, 'second concurrent confirmImport must return false');
  assert.equal(putCallCount, 1, 'must not start multiple PUTs');

  // Now let first complete
  resolvePut();
  const res1 = await p1;
  assert.equal(res1, true);
  assert.equal(composable.isImported.value, true);

  // Further import with same review is rejected
  const res3 = await composable.confirmImport();
  assert.equal(res3, false, 'cannot repeat import with same review');
  assert.equal(putCallCount, 1);
});

test('useMaterialWorkbenchImport: resetState and close invalidate late in-flight responses and errors', async () => {
  let resolveWb;
  const slowWbPromise = new Promise((r) => { resolveWb = r; });
  const sid = '11111111-1111-4111-8111-111111111111';

  const client = {
    getSessionFn: async () => ({ session: { session_id: sid, title: '慢速案件' }, turns: [] }),
    getAttachmentFn: async () => ({ id: 'att-1', status: 'confirmed' }),
    getWorkbenchFn: async () => slowWbPromise,
  };

  const composable = useMaterialWorkbenchImport(client);
  const review = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [{
      source_id: 'src-1',
      attachment_id: null,
      name: '材料',
      origin: 'pasted_text',
      paragraphs: [],
      hits: [],
      checks: [],
    }],
    evidence_outline: [],
  };

  // Start opening dialog (in-flight)
  const p = composable.openImportDialog(sid, review, { generation: 1, identity: 'account' });
  assert.equal(composable.busy.value, true);

  // Reset state midway
  composable.resetState();
  assert.equal(composable.busy.value, false);
  assert.equal(composable.isOpen.value, false);

  // Resolve slow promise late
  resolveWb({
    session_id: sid,
    latest_turn_id: 't-1',
    revision: 1,
    evidence: [],
    timeline: [],
    reminders: [],
    claims: [],
    versions: [],
  });
  await p;

  // State must remain reset!
  assert.equal(composable.baseline.value, null);
  assert.equal(composable.busy.value, false);
  assert.equal(composable.error.value, '');
  assert.equal(composable.targetCaseTitle.value, '');
});

test('useMaterialWorkbenchImport: confirms valid date format 1900..9998 and required non-empty fields', async () => {
  const sid = '11111111-1111-4111-8111-111111111111';
  let putCallCount = 0;

  const client = {
    getSessionFn: async () => ({ session: { session_id: sid, title: '案件' }, turns: [] }),
    getAttachmentFn: async () => ({ id: 'att-1', status: 'confirmed' }),
    getWorkbenchFn: async () => ({
      session_id: sid,
      latest_turn_id: 't-1',
      revision: 1,
      evidence: [],
      timeline: [],
      reminders: [],
      claims: [],
      versions: [],
    }),
    updateWorkbenchFn: async () => {
      putCallCount++;
      return { session_id: sid, revision: 2, evidence: [], timeline: [], reminders: [], claims: [] };
    },
  };

  const composable = useMaterialWorkbenchImport(client);
  const review = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [{
      source_id: 'src-1',
      attachment_id: null,
      name: '证据名',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: '2026年3月1日' }],
      hits: [{ kind: 'date', label: '日期', excerpt: '2026年3月1日', paragraph_index: 1 }],
      checks: [],
    }],
    evidence_outline: [{ number: 1, source_id: 'src-1', name: '证据一', description: '' }],
  };

  await composable.openImportDialog(sid, review, { generation: 1, identity: 'account' });

  // 1. Invalid date (e.g. 2026-02-30 or 1899)
  composable.dateCandidates.value[0].selected = true;
  composable.dateCandidates.value[0].happened_on = '2026-02-30';
  const resInvalidDate = await composable.confirmImport();
  assert.equal(resInvalidDate, false);
  assert.match(composable.error.value, /不合法|真实YYYY-MM-DD/);
  assert.equal(putCallCount, 0);

  // 2. Empty date title
  composable.dateCandidates.value[0].happened_on = '2026-03-01';
  composable.dateCandidates.value[0].title = '   ';
  const resEmptyTitle = await composable.confirmImport();
  assert.equal(resEmptyTitle, false);
  assert.match(composable.error.value, /标题不能为空/);
  assert.equal(putCallCount, 0);

  // 3. Empty evidence name
  composable.dateCandidates.value[0].selected = false;
  composable.evidenceCandidates.value[0].selected = true;
  composable.evidenceCandidates.value[0].name = '   ';
  const resEmptyEvName = await composable.confirmImport();
  assert.equal(resEmptyEvName, false);
  assert.match(composable.error.value, /名称不能为空/);
  assert.equal(putCallCount, 0);
});

test('MaterialImportDialog SSR render: renders target case title, candidates, and compact modal layout', async () => {
  const app = createSSRApp(MaterialImportDialog, {
    modelValue: true,
    sessionId: '11111111-1111-4111-8111-111111111111',
    targetCaseTitle: '劳动仲裁争议咨询',
    evidenceCandidates: [
      {
        id: 'ev-1',
        source_id: 'src-1',
        name: '工作打卡记录',
        purpose: '证明出勤事实',
        notes: '备注内容',
        status: 'collected',
        attachment_id: null,
        origin: 'pasted_text',
        isBoundToCurrent: false,
        boundNotice: '粘贴文本仅存为个人笔记，段落编号非PDF页码',
        selected: false,
        paragraphs: [{ index: 1, text: '2026年3月打卡记录共22天。' }],
      },
    ],
    dateCandidates: [
      {
        id: 'date-1',
        source_id: 'src-1',
        source_name: '工作打卡记录',
        paragraph_index: 1,
        paragraph_text: '2026年3月打卡记录共22天。',
        excerpt: '2026-03-01',
        happened_on: '2026-03-01',
        title: '打卡日期线索',
        notes: '待核对',
        confirmed: false,
        selected: false,
        evidence_source_id: 'src-1',
      },
    ],
    truncationNotices: ['已截断展示前3条证据'],
    busy: false,
    errorMessage: '',
    conflictMessage: '',
  });

  const html = await renderToString(app);
  assert.ok(html.includes('劳动仲裁争议咨询'), 'must include case title');
  assert.ok(html.includes('工作打卡记录'), 'must include evidence candidate');
  assert.ok(html.includes('2026-03-01'), 'must include date candidate');
  assert.ok(html.includes('已截断展示前3条证据'), 'must include truncation notice');
  assert.ok(!html.includes('confirmed=false'), 'product text must not contain confirmed=false');
  assert.ok(html.includes('仅作为待核对线索保存，不自动改写案情'), 'must contain standard notice');
});

test('Prohibit v-html in MaterialImportDialog.vue and MaterialReviewTool.vue', () => {
  const dialogContent = readFileSync(
    resolve(__dirname, '../src/components/tools/MaterialImportDialog.vue'),
    'utf8'
  );
  assert.ok(!dialogContent.includes('v-html'), 'MaterialImportDialog.vue must not use v-html');

  const reviewToolContent = readFileSync(
    resolve(__dirname, '../src/components/tools/MaterialReviewTool.vue'),
    'utf8'
  );
  assert.ok(!reviewToolContent.includes('v-html'), 'MaterialReviewTool.vue must not use v-html');
});

test('MaterialReviewTool SSR render: disables or guides import button when no sessionId', async () => {
  const appWithoutSession = createSSRApp(MaterialReviewTool, {
    generation: 1,
    identity: 'account',
    userId: 'user-1',
    sessionId: null,
  });
  const htmlWithout = await renderToString(appWithoutSession);
  assert.ok(htmlWithout.includes('直接粘贴文本'));
});

test('MaterialReviewTool: editing pastedText, mode, or removing attachment immediately invalidates review and import', async () => {
  const sampleReview = {
    mode: 'local_review',
    notice: '完成',
    source_count: 1,
    sources: [{
      source_id: 'src-1',
      attachment_id: null,
      name: '材料',
      origin: 'pasted_text',
      paragraphs: [],
      hits: [],
      checks: [],
    }],
    evidence_outline: [],
  };

  let resAfterPastedText, resAfterMode, resAfterRemove;
  const app = createSSRApp({
    setup() {
      const tool = MaterialReviewTool.setup(
        { generation: 1, identity: 'account', userId: 'user-1', sessionId: 'sid-123' },
        { emit: () => {}, expose: () => {} }
      );

      // 1. Modifying pastedText immediately clears reviewResult (flush: sync)
      tool.reviewResult.value = sampleReview;
      tool.pastedText.value = '新材料内容';
      resAfterPastedText = tool.reviewResult.value;

      // 2. Modifying mode immediately clears reviewResult
      tool.reviewResult.value = sampleReview;
      tool.mode.value = 'upload';
      resAfterMode = tool.reviewResult.value;

      // 3. Removing attachment immediately clears reviewResult
      tool.reviewResult.value = sampleReview;
      tool.onRemoveAttachment('att-1');
      resAfterRemove = tool.reviewResult.value;

      return () => null;
    },
  });
  await renderToString(app);

  assert.equal(resAfterPastedText, null, 'modifying pastedText must immediately clear reviewResult');
  assert.equal(resAfterMode, null, 'switching mode must immediately clear reviewResult');
  assert.equal(resAfterRemove, null, 'onRemoveAttachment must immediately clear reviewResult');
});

test('MaterialReviewTool: startReview invalidates old preview immediately and only unlocks on success', async () => {
  const oldReview = {
    mode: 'local_review',
    notice: '旧审查',
    source_count: 1,
    sources: [{
      source_id: 'src-old',
      attachment_id: null,
      name: '旧材料',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: '旧文本' }],
      hits: [],
      checks: [],
    }],
    evidence_outline: [{ number: 1, source_id: 'src-old', name: '旧材料', description: '旧说明' }],
  };

  const newReview = {
    mode: 'local_review',
    notice: '材料线索审阅完成。',
    source_count: 1,
    sources: [{
      source_id: 'src-new',
      attachment_id: null,
      name: '新材料',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: '2026年3月1日新文本' }],
      hits: [{ kind: 'date', label: '日期', excerpt: '2026年3月1日', paragraph_index: 1 }],
      checks: [],
    }],
    evidence_outline: [{ number: 1, source_id: 'src-new', name: '新材料', description: '新说明' }],
  };

  const originalFetch = globalThis.fetch;
  try {
    // 1. Failure case: startReview failure must clear reviewResult so old preview cannot be reimported
    globalThis.fetch = async () => new Response(
      JSON.stringify({ detail: 'Isolated failure' }),
      { status: 500, headers: { 'Content-Type': 'application/json' } }
    );

    let resAfterFailure;
    let errAfterFailure;

    const appFail = createSSRApp({
      async setup() {
        const tool = MaterialReviewTool.setup(
          { generation: 1, identity: 'account', userId: 'user-1', sessionId: 'sid-123' },
          { emit: () => {}, expose: () => {} }
        );

        tool.pastedText.value = '2026年3月1日房屋租赁合同内容';
        tool.reviewResult.value = oldReview;
        tool.isReviewImported.value = true;

        await tool.startReview();

        resAfterFailure = tool.reviewResult.value;
        errAfterFailure = tool.error.value;
        return () => null;
      },
    });
    await renderToString(appFail);

    assert.equal(resAfterFailure, null, 'startReview failure must clear reviewResult so old preview cannot be reimported');
    assert.ok(errAfterFailure.length > 0, 'error message must be displayed on review failure');

    // 2. Success case: only on success does it display new result and reset isImported to false
    globalThis.fetch = async () => new Response(
      JSON.stringify(newReview),
      { status: 200, headers: { 'Content-Type': 'application/json' } }
    );

    let resAfterSuccess;
    let isImportedAfterSuccess;

    const appSuccess = createSSRApp({
      async setup() {
        const tool = MaterialReviewTool.setup(
          { generation: 1, identity: 'account', userId: 'user-1', sessionId: 'sid-123' },
          { emit: () => {}, expose: () => {} }
        );

        tool.pastedText.value = '2026年3月1日房屋租赁合同内容';
        tool.reviewResult.value = oldReview;
        tool.isReviewImported.value = true;

        await tool.startReview();

        resAfterSuccess = tool.reviewResult.value;
        isImportedAfterSuccess = tool.isReviewImported.value;
        return () => null;
      },
    });
    await renderToString(appSuccess);

    assert.ok(resAfterSuccess !== null, 'successful review sets new reviewResult');
    assert.equal(resAfterSuccess.sources[0].source_id, 'src-new');
    assert.equal(isImportedAfterSuccess, false, 'successful review resets isImported to false for new review');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('MaterialReviewTool: startContractReview preserves imported review preview and does not unlock isReviewImported', async () => {
  const sampleReview = {
    mode: 'local_review',
    notice: '材料审阅完成',
    source_count: 1,
    sources: [{
      source_id: 'src-1',
      attachment_id: null,
      name: '租赁合同',
      origin: 'pasted_text',
      paragraphs: [{ index: 1, text: '2026年3月1日房屋租赁合同' }],
      hits: [{ kind: 'date', label: '日期', excerpt: '2026年3月1日', paragraph_index: 1 }],
      checks: [],
    }],
    evidence_outline: [{ number: 1, source_id: 'src-1', name: '租赁合同', description: '租赁证据' }],
  };

  const sampleContractReview = {
    notice: '合同条款风险审查完成。',
    sources: [{
      source_id: 'src-1',
      name: '租赁合同',
      findings: [],
    }],
  };

  const originalFetch = globalThis.fetch;
  try {
    // 1. Success case: contract review succeeds, material review remains imported and disabled
    globalThis.fetch = async () => new Response(
      JSON.stringify(sampleContractReview),
      { status: 200, headers: { 'Content-Type': 'application/json' } }
    );

    let reviewResultAfterContract;
    let isImportedAfterContract;
    let isHelperOpenAfterContract;
    let contractResultAfterContract;

    const app = createSSRApp({
      async setup() {
        const tool = MaterialReviewTool.setup(
          { generation: 1, identity: 'account', userId: 'user-1', sessionId: 'sid-123' },
          { emit: () => {}, expose: () => {} }
        );

        tool.pastedText.value = '2026年3月1日房屋租赁合同';
        tool.reviewResult.value = sampleReview;
        tool.isReviewImported.value = true;
        tool.importHelper.isOpen.value = true;

        await tool.startContractReview();

        reviewResultAfterContract = tool.reviewResult.value;
        isImportedAfterContract = tool.isReviewImported.value;
        isHelperOpenAfterContract = tool.importHelper.isOpen.value;
        contractResultAfterContract = tool.contractReviewResult.value;

        return () => null;
      },
    });

    await renderToString(app);

    assert.ok(reviewResultAfterContract !== null, 'material review preview must be preserved');
    assert.equal(reviewResultAfterContract.sources[0].source_id, 'src-1');
    assert.equal(isImportedAfterContract, true, 'isReviewImported must remain true so old preview cannot be reimported');
    assert.equal(isHelperOpenAfterContract, false, 'import helper dialog must be closed on contract review');
    assert.ok(contractResultAfterContract !== null, 'contract review result must be set');

    // 2. Failure case: contract review fails, material review still remains imported and disabled
    globalThis.fetch = async () => new Response(
      JSON.stringify({ detail: 'Contract review failure' }),
      { status: 500, headers: { 'Content-Type': 'application/json' } }
    );

    let isImportedAfterContractFail;
    let reviewResultAfterContractFail;

    const appFail = createSSRApp({
      async setup() {
        const tool = MaterialReviewTool.setup(
          { generation: 1, identity: 'account', userId: 'user-1', sessionId: 'sid-123' },
          { emit: () => {}, expose: () => {} }
        );

        tool.pastedText.value = '2026年3月1日房屋租赁合同';
        tool.reviewResult.value = sampleReview;
        tool.isReviewImported.value = true;

        await tool.startContractReview();

        isImportedAfterContractFail = tool.isReviewImported.value;
        reviewResultAfterContractFail = tool.reviewResult.value;
        return () => null;
      },
    });

    await renderToString(appFail);

    assert.equal(isImportedAfterContractFail, true, 'contract review failure must still keep isReviewImported as true');
    assert.ok(reviewResultAfterContractFail !== null, 'contract review failure must still preserve reviewResult preview');
  } finally {
    globalThis.fetch = originalFetch;
  }
});
