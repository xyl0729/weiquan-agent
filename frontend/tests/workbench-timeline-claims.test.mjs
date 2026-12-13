import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let createConsultation;
let createCaseWorkbench;
let validateWorkbenchResponse;
let updateWorkbench;
let CaseWorkbenchModal;

const sid = '88d1b796-8b81-40b8-9447-5396edf4434c';
const turn = '6a87c102-1a22-48a6-9811-23d9a117cb34';
const eid1 = '11111111-1111-4111-8111-111111111111';
const eid2 = '22222222-2222-4222-8222-222222222222';
const tid1 = '33333333-3333-4333-8333-333333333333';
const tid2 = '44444444-4444-4444-8444-444444444444';
const cid1 = '55555555-5555-4555-8555-555555555555';

const sampleEvidence = () => [
  { id: eid1, name: '租房合同原件', purpose: '证明双方存在租赁关系', status: 'collected', attachment_id: null, notes: '' },
  { id: eid2, name: '微信押金转账截图', purpose: '证明已支付押金3000元', status: 'collected', attachment_id: null, notes: '' },
];

const sampleTimeline = () => [
  {
    id: tid1,
    title: '签订房屋租赁合同',
    happened_on: '2025-05-01',
    notes: '在房产中介处签署纸质合同',
    evidence_ids: [eid1],
    confirmed: true,
  },
  {
    id: tid2,
    title: '口头通知退租但房东未出具书面回复',
    happened_on: null,
    notes: '电话通知房东交接钥匙',
    evidence_ids: [],
    confirmed: false,
  },
];

const sampleClaims = () => [
  {
    id: cid1,
    title: '房东应依法全额退还押金3000元',
    gaps: '尚缺退房现场房屋交接确认单',
    links: [
      {
        evidence_id: eid1,
        relation: 'supports',
        locator: '合同第4条约定押金于退租当日无息退还',
      },
      {
        evidence_id: eid2,
        relation: 'supports',
        locator: '转账凭证单号1000293847',
      },
    ],
  },
];

const makeWorkbenchData = () => ({
  session_id: sid,
  latest_turn_id: turn,
  revision: 1,
  evidence: sampleEvidence(),
  reminders: [],
  versions: [],
  timeline: sampleTimeline(),
  claims: sampleClaims(),
  updated_at: '2026-10-26T10:00:00Z',
});

const deferred = () => {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

function setupManager(overrides = {}, options = {}) {
  const session = createConsultation({});
  session.identity.value = 'account';
  session.account.value = { user: { id: 'user-001' } };
  session.sessionId.value = sid;
  session.turns.value = [{ response: { turn_id: turn, plan: {}, turn_kind: 'initial_plan' } }];

  const client = {
    getWorkbench: async () => makeWorkbenchData(),
    updateWorkbench: async (_sid, payload) => ({
      ...makeWorkbenchData(),
      revision: payload.expected_revision + 1,
      evidence: payload.evidence,
      reminders: payload.reminders,
      timeline: payload.timeline,
      claims: payload.claims,
    }),
    createWorkbenchVersion: async () => ({ id: 'v1', title: 't', body: 'b', source_turn_id: null, created_at: 'now' }),
    getHandoff: async () => ({ filename: 'h.md', media_type: 'text/markdown', content: 'test', notice: 'n' }),
    getRemindersCalendar: async () => ({ filename: 'r.ics', media_type: 'text/calendar', content: 'test' }),
    ...overrides,
  };

  return { session, manager: createCaseWorkbench(session, client, options) };
}

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  ({ createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts'));
  ({ createCaseWorkbench } = await server.ssrLoadModule('/src/composables/useCaseWorkbench.ts'));
  ({ validateWorkbenchResponse, updateWorkbench } = await server.ssrLoadModule('/src/api/workbench.ts'));
  CaseWorkbenchModal = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
});

after(async () => {
  await server?.close();
});

test('1. Legacy API response without timeline/claims defaults to empty arrays', () => {
  const legacyData = {
    session_id: sid,
    latest_turn_id: turn,
    revision: 0,
    evidence: sampleEvidence(),
    reminders: [],
    versions: [],
    updated_at: null,
  };
  const parsed = validateWorkbenchResponse(legacyData);
  assert.deepEqual(parsed.timeline, []);
  assert.deepEqual(parsed.claims, []);
});

test('2. API response rejects invalid timeline or claims', () => {
  const base = makeWorkbenchData();

  // Invalid timeline: non-existent evidence_id
  assert.throws(() => {
    validateWorkbenchResponse({
      ...base,
      timeline: [
        {
          id: tid1,
          title: '签订合同',
          happened_on: '2026-01-01',
          notes: '',
          evidence_ids: ['99999999-9999-4999-8999-999999999999'],
          confirmed: false,
        },
      ],
    });
  });

  // Invalid timeline date out of range (< 1900 or > 9998 or invalid calendar day)
  assert.throws(() => {
    validateWorkbenchResponse({
      ...base,
      timeline: [
        {
          id: tid1,
          title: '签订合同',
          happened_on: '1899-12-31',
          notes: '',
          evidence_ids: [],
          confirmed: false,
        },
      ],
    });
  });

  assert.throws(() => {
    validateWorkbenchResponse({
      ...base,
      timeline: [
        {
          id: tid1,
          title: '签订合同',
          happened_on: '2026-02-30', // February 30 does not exist
          notes: '',
          evidence_ids: [],
          confirmed: false,
        },
      ],
    });
  });

  // Invalid claim: duplicate evidence_id in same claim
  assert.throws(() => {
    validateWorkbenchResponse({
      ...base,
      claims: [
        {
          id: cid1,
          title: '主张1',
          gaps: '',
          links: [
            { evidence_id: eid1, relation: 'supports', locator: 'p1' },
            { evidence_id: eid1, relation: 'opposes', locator: 'p2' },
          ],
        },
      ],
    });
  });

  // Invalid claim: evidence_id not in evidence array
  assert.throws(() => {
    validateWorkbenchResponse({
      ...base,
      claims: [
        {
          id: cid1,
          title: '主张1',
          gaps: '',
          links: [
            { evidence_id: '99999999-9999-4999-8999-999999999999', relation: 'supports', locator: 'p1' },
          ],
        },
      ],
    });
  });

  // Invalid claim link relation
  assert.throws(() => {
    validateWorkbenchResponse({
      ...base,
      claims: [
        {
          id: cid1,
          title: '主张1',
          gaps: '',
          links: [
            { evidence_id: eid1, relation: 'unknown_relation', locator: 'p1' },
          ],
        },
      ],
    });
  });
});

test('3. Timeline and Claims CRUD operations and sorting in useCaseWorkbench', async () => {
  const { manager } = setupManager();
  await manager.loadWorkbench(sid);

  assert.equal(manager.localTimeline.value.length, 2);
  assert.equal(manager.localClaims.value.length, 1);

  // Add new timeline event
  const okTimeline = manager.addTimeline({
    title: '新发生事实',
    happened_on: '2024-01-01',
    notes: '最早发生的事项',
    evidence_ids: [eid1],
    confirmed: false,
  });
  assert.equal(okTimeline, true);

  // Verify sortedTimeline puts '2024-01-01' first, '2025-05-01' second, and null at the end
  const sorted = manager.sortedTimeline.value;
  assert.equal(sorted.length, 3);
  assert.equal(sorted[0].happened_on, '2024-01-01');
  assert.equal(sorted[1].happened_on, '2025-05-01');
  assert.equal(sorted[2].happened_on, null);

  // Update timeline item by ID (must not update wrong index)
  manager.updateTimeline(tid2, { confirmed: true, notes: '已核对电话通话录音' });
  const updatedT2 = manager.localTimeline.value.find((t) => t.id === tid2);
  assert.equal(updatedT2.confirmed, true);
  assert.equal(updatedT2.notes, '已核对电话通话录音');

  // Add new claim
  const okClaim = manager.addClaim({
    title: '补充主张违约金500元',
    gaps: '需计算逾期利息天数',
    links: [{ evidence_id: eid1, relation: 'supports', locator: '合同第8条第2款' }],
  });
  assert.equal(okClaim, true);
  assert.equal(manager.localClaims.value.length, 2);

  // Update claim
  const newClaim = manager.localClaims.value[1];
  manager.updateClaim(newClaim.id, { gaps: '已核算完毕，无缺口' });
  assert.equal(manager.localClaims.value.find((c) => c.id === newClaim.id).gaps, '已核算完毕，无缺口');
});

test('4. Evidence deletion cleans up references in timeline and claims with notification', async () => {
  const { manager } = setupManager();
  await manager.loadWorkbench(sid);

  // Confirm eid1 is currently referenced in tid1 and cid1
  assert.ok(manager.localTimeline.value[0].evidence_ids.includes(eid1));
  assert.ok(manager.localClaims.value[0].links.some((l) => l.evidence_id === eid1));

  // Remove evidence eid1
  manager.removeEvidence(eid1);

  // eid1 should be deleted from localEvidence
  assert.equal(manager.localEvidence.value.some((e) => e.id === eid1), false);

  // tid1 should no longer have eid1 in evidence_ids
  const t1 = manager.localTimeline.value.find((t) => t.id === tid1);
  assert.equal(t1.evidence_ids.includes(eid1), false);

  // cid1 should no longer have a link pointing to eid1
  const c1 = manager.localClaims.value.find((c) => c.id === cid1);
  assert.equal(c1.links.some((l) => l.evidence_id === eid1), false);
  // but eid2 link is retained
  assert.equal(c1.links.length, 1);
  assert.equal(c1.links[0].evidence_id, eid2);

  // Manager should have a hint/notice for the user
  assert.match(manager.notice.value, /证据/);
});

test('5. Deep copy and dirty detection prevents baseline pollution and allows discardEdits', async () => {
  const { manager } = setupManager();
  await manager.loadWorkbench(sid);

  assert.equal(manager.isDirty.value, false);
  assert.equal(manager.isTimelineDirty.value, false);
  assert.equal(manager.isClaimsDirty.value, false);

  // Mutating timeline triggers dirty
  manager.updateTimeline(tid1, { title: '合同签署日' });
  assert.equal(manager.isTimelineDirty.value, true);
  assert.equal(manager.isDirty.value, true);

  // Baseline data should remain intact (not polluted by reference)
  assert.equal(manager.workbenchData.value.timeline[0].title, '签订房屋租赁合同');

  // Discard edits restores baseline cleanly
  manager.discardEdits();
  assert.equal(manager.isDirty.value, false);
  assert.equal(manager.localTimeline.value[0].title, '签订房屋租赁合同');
});

test('6. Concurrent edits during save are preserved without loss', async () => {
  const slow = deferred();
  const { manager } = setupManager({ updateWorkbench: () => slow.promise });
  await manager.loadWorkbench(sid);

  // User starts editing
  manager.updateTimeline(tid1, { notes: '正在提交的备注' });
  const savePromise = manager.saveWorkbench();

  // User types another edit while save is in flight
  manager.updateTimeline(tid1, { notes: '并发写入的更新备注' });
  manager.updateClaim(cid1, { gaps: '并发修改的主张缺口' });

  // Server responds with the first saved version
  const serverResponse = makeWorkbenchData();
  serverResponse.revision = 2;
  serverResponse.timeline[0].notes = '正在提交的备注';
  slow.resolve(serverResponse);

  await savePromise;

  // Local state must keep the newer in-flight edits!
  const finalT1 = manager.localTimeline.value.find((t) => t.id === tid1);
  assert.equal(finalT1.notes, '并发写入的更新备注');
  const finalC1 = manager.localClaims.value.find((c) => c.id === cid1);
  assert.equal(finalC1.gaps, '并发修改的主张缺口');
  assert.equal(manager.isDirty.value, true);
});

test('7. Deleting timeline or claim items during save must not resurrect the submitted items', async () => {
  const slow = deferred();
  const { manager } = setupManager({ updateWorkbench: () => slow.promise });
  await manager.loadWorkbench(sid);

  manager.updateTimeline(tid1, { notes: '触发保存' });
  const running = manager.saveWorkbench();

  // User deletes tid2 and cid1 during save
  manager.removeTimeline(tid2);
  manager.removeClaim(cid1);

  const accepted = makeWorkbenchData();
  accepted.revision = 2;
  accepted.timeline[0].notes = '触发保存';
  slow.resolve(accepted);
  await running;

  assert.equal(manager.localTimeline.value.some((t) => t.id === tid2), false);
  assert.equal(manager.localClaims.value.some((c) => c.id === cid1), false);
  assert.equal(manager.isDirty.value, true);
});

test('8. CAS conflict (409) and baseline refresh retains unsaved edits', async () => {
  const { manager } = setupManager({
    updateWorkbench: async () => {
      const err = new Error('conflict');
      err.status = 409;
      throw err;
    },
    getWorkbench: async () => {
      const remote = makeWorkbenchData();
      remote.revision = 3;
      return remote;
    },
  });

  await manager.loadWorkbench(sid);
  manager.updateTimeline(tid1, { title: '冲突前修改' });

  await manager.saveWorkbench();
  assert.equal(manager.isConflict.value, true);
  assert.ok(manager.saveError.value.includes('冲突'));

  // Refresh baseline retaining edits
  const refreshed = await manager.refreshBaselineRetainingEdits();
  assert.equal(refreshed, true);
  assert.equal(manager.workbenchData.value.revision, 3);
  assert.equal(manager.localTimeline.value.find((t) => t.id === tid1).title, '冲突前修改');
  assert.equal(manager.isConflict.value, false);
});

test('9. SSR rendering displays 事件时间线 and 主张与证据 tabs in modal', async () => {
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
  assert.match(html, /事件时间线/);
  assert.match(html, /主张与证据/);
  assert.match(html, /证据台账/);
  assert.match(html, /办理提醒/);
});
