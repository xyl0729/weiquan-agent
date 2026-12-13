import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { crc32 } from 'node:zlib';
import { createServer } from 'vite';
import { createSSRApp, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let battlePackApi;
let battlePackComposable;
let docx;

const SID_A = '11111111-1111-4111-8111-111111111111';
const SID_B = '22222222-2222-4222-8222-222222222222';
const TURN_1 = '33333333-3333-4333-8333-333333333333';

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  battlePackApi = await server.ssrLoadModule('/src/api/battle-pack.ts');
  battlePackComposable = await server.ssrLoadModule('/src/composables/useCaseBattlePack.ts');
  docx = await server.ssrLoadModule('/src/utils/documentDocx.ts');
});

after(async () => {
  await server?.close();
});

function unzipStored(bytes) {
  const zip = Buffer.from(bytes);
  const end = zip.length - 22;
  assert.equal(zip.readUInt32LE(end), 0x06054b50);
  const count = zip.readUInt16LE(end + 10);
  const directory = zip.readUInt32LE(end + 16);
  const files = new Map();
  let entry = directory;
  for (let i = 0; i < count; i++) {
    assert.equal(zip.readUInt32LE(entry), 0x02014b50);
    const size = zip.readUInt32LE(entry + 24);
    const nameLen = zip.readUInt16LE(entry + 28);
    const name = zip.toString('utf8', entry + 46, entry + 46 + nameLen);
    const local = zip.readUInt32LE(entry + 42);
    assert.equal(zip.readUInt32LE(local), 0x04034b50);
    const start = local + 30 + nameLen + zip.readUInt16LE(local + 28);
    const data = zip.subarray(start, start + size);
    assert.equal(crc32(data), zip.readUInt32LE(local + 14));
    assert.equal(crc32(data), zip.readUInt32LE(entry + 16));
    files.set(name, data.toString('utf8'));
    entry += 46 + nameLen + zip.readUInt16LE(entry + 30) + zip.readUInt16LE(entry + 32);
  }
  return files;
}

function makeBattlePackFixture(overrides = {}) {
  const effectiveScenario = overrides.effective_scenario ?? 'rental_deposit';
  const scenarioLabels = {
    rental_deposit: '租房押金 / 扣押金退租',
    ecommerce_counterfeit: '网购假货 / 退一赔三 / 售后拒退',
    labor_wage_dismissal: '劳动欠薪 / 违法辞退 / 加班费',
    general: '通用维权场景',
  };

  const checklistsByScenario = {
    rental_deposit: [
      {
        platform_id: 'court_online',
        platform_name: '人民法院在线服务（小额诉讼 / 房屋租赁合同纠纷）',
        official_entry: '微信搜索「人民法院在线服务」小程序',
        recommended: true,
        applicable_note: '优先向房屋所在地基层法院在线立案。',
        pre_submit_checks: ['核对被告身份信息', '按编号上传证据 PDF'],
        citations: [{ ref: '民法典.第七百一十条', summary: '正常损耗不承担赔偿责任。' }],
        fields: [
          {
            field_id: 'plaintiff_info',
            label: '原告信息（承租人）',
            value: '姓名：[待补充：本人真实姓名]',
            required: true,
            char_limit: 300,
            char_count: 15,
            over_limit: false,
            fill_tip: '与身份证一致。',
          },
          {
            field_id: 'facts_and_reasons',
            label: '事实与理由（签约 / 入住 / 退租交接 / 拒退）',
            value: '原告支付押金 3,000 元，正常退租后被告拒退押金。',
            required: true,
            char_limit: 1500,
            char_count: 25,
            over_limit: false,
            fill_tip: '按时间顺序陈述。',
          },
        ],
      },
      {
        platform_id: 'platform_12345',
        platform_name: '12345 政务服务热线 / 住建房管反映（辅助调解）',
        official_entry: '拨打区号+12345 热线',
        recommended: false,
        applicable_note: '可转办住建房管部门调解。',
        pre_submit_checks: ['写明房屋所在街道'],
        citations: [],
        fields: [
          {
            field_id: 'hotline_content',
            label: '反映事实与具体诉求',
            value: '房东拒退押金 3,000 元。',
            required: true,
            char_limit: 800,
            char_count: 13,
            over_limit: false,
            fill_tip: '保留工单号。',
          },
        ],
      },
    ],
    ecommerce_counterfeit: [
      {
        platform_id: 'platform_12315',
        platform_name: '全国 12315 平台（市场监管投诉 / 举报）',
        official_entry: '微信/支付宝搜索「全国12315」小程序',
        recommended: true,
        applicable_note: '网购假货优先提交 12315 投诉并同步举报。',
        pre_submit_checks: ['提取营业执照企业全称'],
        citations: [{ ref: '消费者权益保护法.第五十五条', summary: '欺诈退一赔三，不足500元按500元计。' }],
        fields: [
          {
            field_id: 'respondent_enterprise',
            label: '被投诉企业名称与营业执照信息',
            value: '企业全称：[待补充]',
            required: true,
            char_limit: 300,
            char_count: 10,
            over_limit: false,
            fill_tip: '填写营业执照完整名称。',
          },
          {
            field_id: 'complaint_facts',
            label: '投诉内容（事实与经过）',
            value: '实付 999 元购得假冒商品，主张退一赔三。',
            required: true,
            char_limit: 800,
            char_count: 20,
            over_limit: false,
            fill_tip: '控制在 800 字以内。',
          },
        ],
      },
      {
        platform_id: 'court_online',
        platform_name: '人民法院在线服务（信息网络买卖合同纠纷）',
        official_entry: '微信搜索「人民法院在线服务」小程序',
        recommended: false,
        applicable_note: '12315 未果后向收货地法院起诉。',
        pre_submit_checks: ['附 12315 调解记录'],
        citations: [],
        fields: [
          {
            field_id: 'court_claims',
            label: '诉讼请求（退货退款及三倍赔偿）',
            value: '退还货款 999 元并赔偿 2,997 元。',
            required: true,
            char_limit: 500,
            char_count: 18,
            over_limit: false,
            fill_tip: '分项列明。',
          },
        ],
      },
    ],
    labor_wage_dismissal: [
      {
        platform_id: 'labor_inspection',
        platform_name: '劳动保障监察 / 劳动争议仲裁在线申请',
        official_entry: '微信小程序「全国根治欠薪线索反映平台」',
        recommended: true,
        applicable_note: '欠薪并行提交劳动监察，2N/加班费申请劳动仲裁。',
        pre_submit_checks: ['核对工商全称'],
        citations: [{ ref: '劳动合同法.第八十七条', summary: '违法解除支付 2N 赔偿金。' }],
        fields: [
          {
            field_id: 'labor_requests',
            label: '请求事项（欠薪 / 加班费 / N 或 2N 赔偿金）',
            value: '支付拖欠工资 12,000 元及违法解除赔偿金 2N。',
            required: true,
            char_limit: 600,
            char_count: 23,
            over_limit: false,
            fill_tip: '写明计算基数。',
          },
        ],
      },
      {
        platform_id: 'court_online',
        platform_name: '人民法院在线服务（仲裁后续起诉 / 欠薪支付令 / 强制执行）',
        official_entry: '微信搜索「人民法院在线服务」小程序',
        recommended: false,
        applicable_note: '先裁后审。',
        pre_submit_checks: ['附仲裁裁决书'],
        citations: [],
        fields: [
          {
            field_id: 'court_labor_claims',
            label: '诉讼请求（与仲裁请求衔接）',
            value: '支付欠薪及赔偿金。',
            required: true,
            char_limit: 600,
            char_count: 9,
            over_limit: false,
            fill_tip: '与仲裁一致。',
          },
        ],
      },
    ],
  };

  return {
    session_id: overrides.session_id ?? SID_A,
    case_title: overrides.case_title ?? '退租押金维权案',
    latest_turn_id: TURN_1,
    workbench_revision: overrides.workbench_revision ?? 2,
    snapshot_fingerprint: overrides.snapshot_fingerprint ?? 'abcdef0123456789',
    generated_at: '2026-12-02T14:00:00Z',
    requested_scenario: overrides.requested_scenario ?? 'auto',
    detected_scenario: overrides.detected_scenario ?? 'rental_deposit',
    detected_scenario_label: scenarioLabels[overrides.detected_scenario ?? 'rental_deposit'],
    effective_scenario: effectiveScenario,
    effective_scenario_label: scenarioLabels[effectiveScenario],
    available_scenarios: [
      { id: 'rental_deposit', label: scenarioLabels.rental_deposit, short_label: '租房押金', description: '押金争议' },
      { id: 'ecommerce_counterfeit', label: scenarioLabels.ecommerce_counterfeit, short_label: '网购假货', description: '假货退一赔三' },
      { id: 'labor_wage_dismissal', label: scenarioLabels.labor_wage_dismissal, short_label: '劳动欠薪/辞退', description: '欠薪辞退' },
      { id: 'general', label: scenarioLabels.general, short_label: '通用维权', description: '通用' },
    ],
    jurisdiction_label: '上海市',
    small_claim_threshold_yuan: 65000,
    has_ai_content: overrides.has_ai_content ?? false,
    ai_disclosure: overrides.has_ai_content ? '本内容由 AI 辅助生成，请核对后使用。' : null,
    redacted: overrides.redacted ?? true,
    redaction_summary: overrides.redaction_summary ?? {
      redacted: overrides.redacted ?? true,
      phone_matches: 1,
      national_id_matches: 0,
      email_matches: 0,
      bank_card_matches: 0,
    },
    confirmed_facts: [
      { key: 'deposit_amount', label: '押金金额', value: 3000, display_value: '3,000 元', source_turn_id: TURN_1 },
    ],
    bound_attachments: [],
    reminders: [{ id: 'rem-1', title: '跟进催告', date: '2026-12-10', done: false }],
    document_versions_count: 1,
    evidence_audit: {
      score: 65,
      grade: 'needs_gap_fill',
      grade_label: '基础证据已具雏形，仍需补齐关键缺口',
      summary: '本案证据链完整度参考评分 65/100。',
      required_total: 4,
      required_present: 2,
      missing_required_count: 2,
      items: [
        {
          id: 'rental_contract',
          title: '住房租赁合同及补充协议',
          importance: 'required',
          weight: 25,
          proof_purpose: '证明租赁关系与押金数额',
          how_to_obtain: '拍照原件每页',
          keywords: ['租赁合同'],
          status: 'present',
          matched_evidence: ['租房合同原件'],
          gap_advice: '已匹配到本案已备证据。',
        },
        {
          id: 'rental_handover_media',
          title: '入住与退租房屋现状影像及交接记录',
          importance: 'required',
          weight: 20,
          proof_purpose: '证明正常退租无损坏',
          how_to_obtain: '保存退房视频与水电表照片',
          keywords: ['退房', '视频'],
          status: 'missing',
          matched_evidence: [],
          gap_advice: '补拍退租全景视频。',
        },
      ],
      top_gaps: ['【必备】补齐「入住与退租房屋现状影像及交接记录」：补拍退租全景视频。'],
    },
    chronology_index: {
      timeline: [
        {
          id: 'tl-1',
          happened_on: '2026-10-01',
          date_label: '2026-10-01',
          title: '退租并交还钥匙',
          confirmed: true,
          notes: '水电已结清',
          linked_evidence_labels: ['证据 1：租房合同原件'],
        },
      ],
      evidence_catalog: [
        {
          index: 1,
          index_label: '证据 1',
          source: 'workbench',
          item_id: 'ev-1',
          attachment_id: null,
          name: '租房合同原件',
          status: 'collected',
          status_label: '已备',
          purpose: '证明租赁及押金约定',
          linked_claims: [
            {
              claim_id: 'cl-1',
              claim_title: '返还押金 3000 元',
              relation: 'supports',
              relation_label: '支持',
              locator: '第3条',
            },
          ],
          notes: '原件在手',
        },
      ],
    },
    filing_checklists: checklistsByScenario[effectiveScenario] ?? checklistsByScenario.rental_deposit,
    documents_and_rebuttals: {
      latest_version: overrides.latest_version !== undefined
        ? overrides.latest_version
        : {
            version_id: 'ver-1',
            title: '押金催告函',
            output_format: 'document',
            created_at: '2026-12-01T10:00:00Z',
            source_turn_id: TURN_1,
            body: '请于三日内退还押金 3000 元。',
            is_ai_draft: Boolean(overrides.has_ai_content),
            missing_fields: ['房东收件地址'],
          },
      communication_summary: {
        title: '书面协商与催告要点',
        key_points: ['明确押金金额与退租日期', '设定 3 个工作日回复期限'],
        draft_snippet: '您好，请于 3 个工作日内退还房屋租赁押金 3,000 元。',
      },
      rebuttals: [
        {
          id: 'rental_normal_wear_deduct',
          category: 'rental',
          category_label: '房屋租赁',
          objection_quote: '墙面有使用痕迹，押金要扣一半做翻新。',
          legal_flaw: '自然磨损不属于承租人赔偿范围。',
          trap_warning: '切勿在无明细票据情况下口头同意折价扣款。',
          scripts: {
            mild: '温和提醒：退租时房屋属正常使用损耗，请核对后退还押金。',
            firm: '依法施压：依《民法典》第710条正常损耗不赔，请三日内全额退还。',
            ultimatum: '升级告知：逾期未退我将通过人民法院在线服务小额诉讼立案。',
          },
          citations: ['民法典.第七百一十条'],
        },
      ],
      disclaimer: '本维权作战包仅供辅助整理，不构成律师代理意见。',
    },
    disclaimer: '本维权作战包仅供辅助整理，不构成律师代理意见。',
    ...overrides,
  };
}

function makeSessionState(sessionId = SID_A, identity = 'account', userId = 'u-1') {
  return {
    sessionId: ref(sessionId),
    identity: ref(identity),
    account: ref(userId ? { user: { id: userId } } : null),
    turns: ref([{ turn_id: TURN_1 }]),
  };
}

// ---------------------------------------------------------------------------
// 1. API Request & Strict Validation
// ---------------------------------------------------------------------------

test('fetchCaseBattlePack builds exact GET query and validates response schema', async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  const validPayload = makeBattlePackFixture({ effective_scenario: 'ecommerce_counterfeit', requested_scenario: 'ecommerce_counterfeit', redacted: false });

  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init?.method });
    return new Response(JSON.stringify(validPayload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  try {
    const res = await battlePackApi.fetchCaseBattlePack(SID_A, {
      scenario: 'ecommerce_counterfeit',
      redact: false,
    });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].method, 'GET');
    assert.equal(calls[0].url, `/api/sessions/${SID_A}/battle-pack?scenario=ecommerce_counterfeit&redact=false`);
    assert.equal(res.effective_scenario, 'ecommerce_counterfeit');
    assert.equal(res.redacted, false);
    assert.equal(res.filing_checklists[0].platform_id, 'platform_12315');

    // Invalid UUID rejected before network
    await assert.rejects(
      () => battlePackApi.fetchCaseBattlePack('not-a-uuid'),
      (err) => err.code === 'invalid_request' && err.userMessage.includes('无效')
    );
    assert.equal(calls.length, 1);

    // Invalid scenario rejected before network
    await assert.rejects(
      () => battlePackApi.fetchCaseBattlePack(SID_A, { scenario: 'invalid_scene' }),
      (err) => err.code === 'invalid_request'
    );
    assert.equal(calls.length, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('validateBattlePackResponse rejects malformed score/grade/platform and maps HTTP 404 cleanly', async () => {
  const badScore = makeBattlePackFixture();
  badScore.evidence_audit.score = 105;
  assert.throws(() => battlePackApi.validateBattlePackResponse(badScore), (err) => err.code === 'invalid_response');

  const badGrade = makeBattlePackFixture();
  badGrade.evidence_audit.grade = 'super_ready';
  assert.throws(() => battlePackApi.validateBattlePackResponse(badGrade), (err) => err.code === 'invalid_response');

  const badPlatform = makeBattlePackFixture();
  badPlatform.filing_checklists[0].platform_id = 'unknown_channel';
  assert.throws(() => battlePackApi.validateBattlePackResponse(badPlatform), (err) => err.code === 'invalid_response');

  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(JSON.stringify({ detail: { code: 'session_not_found', message: 'not found' } }), {
      status: 404,
      headers: { 'Content-Type': 'application/json' },
    });
  try {
    await assert.rejects(
      () => battlePackApi.fetchCaseBattlePack(SID_A),
      (err) => err.status === 404 && err.userMessage.includes('案件不存在')
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

// ---------------------------------------------------------------------------
// 2. Race-Condition Cancellation & Cross-Case Isolation
// ---------------------------------------------------------------------------

test('createCaseBattlePack aborts stale in-flight request on case switch and prevents cross-case bleed', async () => {
  const session = makeSessionState(SID_A, 'account', 'user-1');
  const pending = [];

  const ctrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: (sid, opts) =>
      new Promise((resolve, reject) => {
        pending.push({ sid, opts, resolve, reject });
      }),
  });

  const pA = ctrl.loadBattlePack();
  assert.equal(pending.length, 1);
  assert.equal(pending[0].sid, SID_A);
  assert.equal(pending[0].opts.signal.aborted, false);

  // Switch session synchronously before Case A returns
  session.sessionId.value = SID_B;
  assert.equal(pending[0].opts.signal.aborted, true, 'Case A signal must abort immediately on session switch');
  assert.equal(ctrl.pack.value, null);

  // Start Case B request
  const pB = ctrl.loadBattlePack();
  assert.equal(pending.length, 2);
  assert.equal(pending[1].sid, SID_B);

  // Case B resolves first
  pending[1].resolve(makeBattlePackFixture({ session_id: SID_B, case_title: '案件B' }));
  await pB;
  assert.equal(ctrl.pack.value?.session_id, SID_B);
  assert.equal(ctrl.pack.value?.case_title, '案件B');

  // Case A resolves late -> MUST be discarded!
  pending[0].resolve(makeBattlePackFixture({ session_id: SID_A, case_title: '案件A泄漏' }));
  await pA;
  assert.equal(ctrl.pack.value?.session_id, SID_B);
  assert.equal(ctrl.pack.value?.case_title, '案件B');

  // Logout immediately wipes snapshot
  session.identity.value = 'guest';
  assert.equal(ctrl.pack.value, null);
  ctrl.dispose();
});

// ---------------------------------------------------------------------------
// 3. 3-Scenario Switching & Redaction Toggle
// ---------------------------------------------------------------------------

test('createCaseBattlePack switches across 3 scenarios & redaction toggle and updates recommended platform', async () => {
  const session = makeSessionState(SID_A, 'account', 'user-1');
  const requests = [];

  const ctrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async (sid, opts) => {
      requests.push({ sid, scenario: opts.scenario, redact: opts.redact });
      const effective = opts.scenario === 'auto' ? 'rental_deposit' : opts.scenario;
      return makeBattlePackFixture({
        session_id: sid,
        requested_scenario: opts.scenario,
        effective_scenario: effective,
        redacted: opts.redact,
      });
    },
  });

  await ctrl.loadBattlePack();
  assert.equal(ctrl.activeChecklist.value?.platform_id, 'court_online');
  assert.equal(ctrl.redact.value, true);

  await ctrl.setScenario('ecommerce_counterfeit');
  assert.equal(ctrl.pack.value?.effective_scenario, 'ecommerce_counterfeit');
  assert.equal(ctrl.activeChecklist.value?.platform_id, 'platform_12315');

  await ctrl.setScenario('labor_wage_dismissal');
  assert.equal(ctrl.pack.value?.effective_scenario, 'labor_wage_dismissal');
  assert.equal(ctrl.activeChecklist.value?.platform_id, 'labor_inspection');

  await ctrl.setRedact(false);
  assert.equal(ctrl.pack.value?.redacted, false);
  assert.deepEqual(
    requests.map((r) => `${r.scenario}:${r.redact}`),
    ['auto:true', 'ecommerce_counterfeit:true', 'labor_wage_dismissal:true', 'labor_wage_dismissal:false']
  );

  ctrl.dispose();
});

// ---------------------------------------------------------------------------
// 4. Field Copy & S0-3 AI Labeling Linkage
// ---------------------------------------------------------------------------

test('copyItem honors S0-3 AI labeling for has_ai_content=true vs false without mislabeling deterministic rebuttals/templates', async () => {
  const copiedTexts = [];
  const session = makeSessionState(SID_A, 'account', 'user-1');

  // Case 1: has_ai_content = true
  const aiPack = makeBattlePackFixture({ has_ai_content: true });
  const aiCtrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async () => aiPack,
    copyAdapter: async (text) => {
      copiedTexts.push(text);
      return true;
    },
    copyFeedbackMs: 50,
  });
  await aiCtrl.loadBattlePack();

  // Pure deterministic official filing checklist fields & communication summaries MUST NOT be mislabeled
  const okFacts = await aiCtrl.copyItem(
    'field:court_online:facts_and_reasons',
    'filing_field',
    '原告支付押金 3,000 元，正常退租后被告拒退押金。',
    { fieldId: 'facts_and_reasons' }
  );
  assert.equal(okFacts, true);
  assert.equal(copiedTexts.at(-1), '原告支付押金 3,000 元，正常退租后被告拒退押金。');
  assert.doesNotMatch(copiedTexts.at(-1), /AI 辅助生成/);
  assert.doesNotMatch(copiedTexts.at(-1), /内容标识 ID/);

  await aiCtrl.copyItem(
    'field:court_online:litigation_claims',
    'filing_field',
    '1. 判令被告立即向原告返还房屋租赁押金本金 3,000 元；',
    { fieldId: 'litigation_claims' }
  );
  assert.equal(copiedTexts.at(-1), '1. 判令被告立即向原告返还房屋租赁押金本金 3,000 元；');

  await aiCtrl.copyItem(
    'comm:draft',
    'communication_draft',
    '您好，请于 3 个工作日内退还房屋租赁押金 3,000 元。'
  );
  assert.equal(copiedTexts.at(-1), '您好，请于 3 个工作日内退还房屋租赁押金 3,000 元。');

  // If a filing field itself carries an AI draft marker, labelAiText IS applied
  await aiCtrl.copyItem(
    'field:court_online:ai_marked',
    'filing_field',
    '【起草方式】AI智能起草\n事实正文内容。',
    { fieldId: 'facts_and_reasons' }
  );
  assert.match(copiedTexts.at(-1), /本内容由 AI 辅助生成，请核对后使用。/);
  assert.match(copiedTexts.at(-1), /内容标识 ID：AIGC-[a-f0-9]{16}/);

  // Pure placeholder template field -> NOT mislabeled
  await aiCtrl.copyItem(
    'field:court_online:plaintiff_info',
    'filing_field',
    '姓名：[待补充：本人真实姓名]',
    { fieldId: 'plaintiff_info' }
  );
  assert.equal(copiedTexts.at(-1), '姓名：[待补充：本人真实姓名]');

  // Deterministic 3-tier rebuttal script -> NEVER mislabeled even when has_ai_content=true
  await aiCtrl.copyItem(
    'rebuttal:rental_normal_wear_deduct:firm',
    'rebuttal',
    '依法施压：依《民法典》第710条正常损耗不赔，请三日内全额退还。'
  );
  assert.doesNotMatch(copiedTexts.at(-1), /AI 辅助生成/);
  assert.doesNotMatch(copiedTexts.at(-1), /内容标识 ID/);

  // Saved document snapshot: is_ai_draft=true -> labeled; is_ai_draft=false -> NOT labeled
  await aiCtrl.copyItem('doc:ai', 'saved_document', 'AI草稿正文', { isAiDraft: true });
  assert.match(copiedTexts.at(-1), /内容标识 ID：AIGC-[a-f0-9]{16}/);

  await aiCtrl.copyItem('doc:tpl', 'saved_document', '纯模板草稿正文', { isAiDraft: false });
  assert.equal(copiedTexts.at(-1), '纯模板草稿正文');

  aiCtrl.dispose();

  // Case 2: has_ai_content = false -> narrative filing field & communication draft NOT labeled
  const nonAiPack = makeBattlePackFixture({ has_ai_content: false });
  const plainCtrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async () => nonAiPack,
    copyAdapter: async (text) => {
      copiedTexts.push(text);
      return true;
    },
    copyFeedbackMs: 50,
  });
  await plainCtrl.loadBattlePack();

  await plainCtrl.copyItem(
    'field:court_online:facts_and_reasons',
    'filing_field',
    '纯确定性事实正文',
    { fieldId: 'facts_and_reasons' }
  );
  assert.equal(copiedTexts.at(-1), '纯确定性事实正文');

  await plainCtrl.copyItem('comm:draft', 'communication_draft', '纯确定性催告话术');
  assert.equal(copiedTexts.at(-1), '纯确定性催告话术');
  plainCtrl.dispose();

  // Clipboard failure surfaces friendly Chinese error
  const failCtrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async () => nonAiPack,
    copyAdapter: async () => false,
  });
  await failCtrl.loadBattlePack();
  const failOk = await failCtrl.copyItem('field:fail', 'filing_field', '待复制文本');
  assert.equal(failOk, false);
  assert.equal(failCtrl.copiedKey.value, null);
  assert.match(failCtrl.copyError.value, /复制失败/);
  failCtrl.dispose();
});

// ---------------------------------------------------------------------------
// 5. buildBattlePackDocxSpec -> Real ZIP Unzip Verification (AI vs Non-AI)
// ---------------------------------------------------------------------------

test('buildBattlePackDocxSpec generates valid DOCX ZIP with AI metadata when has_ai_content=true and without when false', () => {
  // Branch A: has_ai_content = true
  const aiPack = makeBattlePackFixture({ has_ai_content: true });
  const aiSpec = docx.buildBattlePackDocxSpec(aiPack);
  assert.equal(aiSpec.aiGenerated, true);

  const aiBytes = docx.createStructuredTableDocx(aiSpec);
  const aiFiles = unzipStored(aiBytes);
  assert.equal(aiFiles.size, 7);
  const aiDocXml = aiFiles.get('word/document.xml');
  assert.match(aiDocXml, /退租押金维权案 — 维权作战包/);
  assert.match(aiDocXml, /65\/100/);
  assert.match(aiDocXml, /退租并交还钥匙/);
  assert.match(aiDocXml, /证据 1/);
  assert.match(aiDocXml, /人民法院在线服务/);
  assert.match(aiDocXml, /温和提醒/);
  assert.match(aiDocXml, /本内容由 AI 辅助生成/);
  const contentId = aiDocXml.match(/内容标识 ID：(AIGC-[a-f0-9]{16})/)?.[1];
  assert.ok(contentId, 'AI battle pack DOCX must contain AIGC content ID');

  const coreXml = aiFiles.get('docProps/core.xml');
  const customXml = aiFiles.get('docProps/custom.xml');
  assert.ok(coreXml && coreXml.includes(contentId));
  assert.ok(customXml && customXml.includes(`<vt:lpwstr>${contentId}</vt:lpwstr>`));
  assert.ok(customXml.includes('<vt:bool>true</vt:bool>'));

  // Branch B: has_ai_content = false
  const plainPack = makeBattlePackFixture({ has_ai_content: false });
  const plainSpec = docx.buildBattlePackDocxSpec(plainPack);
  assert.equal(plainSpec.aiGenerated, false);

  const plainBytes = docx.createStructuredTableDocx(plainSpec);
  const plainFiles = unzipStored(plainBytes);
  assert.equal(plainFiles.size, 5);
  assert.equal(plainFiles.has('docProps/core.xml'), false);
  assert.equal(plainFiles.has('docProps/custom.xml'), false);
  const plainDocXml = plainFiles.get('word/document.xml');
  assert.match(plainDocXml, /退租押金维权案 — 维权作战包/);
  assert.doesNotMatch(plainDocXml, /本内容由 AI 辅助生成/);
  assert.doesNotMatch(plainDocXml, /内容标识 ID：AIGC-/);
});

// ---------------------------------------------------------------------------
// 6. Component SSR & Hard-Gate Static Check on CaseBattlePackPane.vue
// ---------------------------------------------------------------------------

test('CaseBattlePackPane.vue renders cleanly in SSR and obeys all frontend hard gates', async () => {
  const source = await readFile(new URL('../src/live/CaseBattlePackPane.vue', import.meta.url), 'utf8');
  const tpl = source.match(/<template>([\s\S]*)<\/template>/)?.[1] ?? '';

  assert.doesNotMatch(tpl, /\b:?style\s*=/, 'Zero inline style or :style allowed');
  assert.doesNotMatch(tpl, /\bv-html\b/, 'Zero v-html allowed');
  assert.match(tpl, /<progress\b/, 'Evidence audit progress must use native <progress>');
  assert.doesNotMatch(source, /border-left:\s*[34]px/, 'Thick colored sidebar borders are forbidden');

  const Pane = (await server.ssrLoadModule('/src/live/CaseBattlePackPane.vue')).default;
  const html = await renderToString(
    createSSRApp(Pane, {
      session: makeSessionState(SID_A, 'account', 'user-1'),
      generation: 1,
      workbenchRevision: 2,
    })
  );
  assert.ok(html.includes('一键本案维权作战包'));
  assert.ok(html.includes('导出作战包 Word (.docx)'));
  assert.ok(html.includes('敏感信息自动脱敏'));
});

// ---------------------------------------------------------------------------
// 7. Review Hardening Regression Tests (2 P0 + 3 P1)
// ---------------------------------------------------------------------------

test('P0-1: fail-closed clears stale unredacted snapshot on 503 redact/scenario failure and blocks mismatched DOCX export', async () => {
  const session = makeSessionState(SID_A, 'account', 'user-1');
  const downloads = [];
  let shouldFail503 = false;

  const ctrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async (sid, opts) => {
      if (shouldFail503) {
        const err = new Error('Service Unavailable');
        err.status = 503;
        err.userMessage = '服务繁忙，请稍后再试。';
        throw err;
      }
      const effective = opts.scenario === 'auto' ? 'rental_deposit' : opts.scenario;
      return makeBattlePackFixture({
        session_id: sid,
        requested_scenario: opts.scenario,
        effective_scenario: effective,
        redacted: opts.redact,
        case_title: opts.redact ? '已脱敏案件[手机号已隐藏]' : '未脱敏案件13812345678',
      });
    },
    downloadAdapter: (blob, filename) => downloads.push({ blob, filename }),
  });

  // Load unredacted snapshot containing raw phone number
  await ctrl.loadBattlePack({ redact: false });
  assert.equal(ctrl.pack.value?.redacted, false);
  assert.ok(ctrl.pack.value?.case_title.includes('13812345678'));

  // Toggle redact false -> true while server fails 503 -> stale unredacted snapshot MUST be cleared immediately
  shouldFail503 = true;
  const resAfterRedactFail = await ctrl.setRedact(true);
  assert.equal(resAfterRedactFail, null);
  assert.equal(ctrl.pack.value, null, 'Old unredacted snapshot must be wiped fail-closed on 503');
  assert.equal(ctrl.activeChecklist.value, null);
  assert.match(ctrl.error.value, /服务繁忙/);
  assert.equal(ctrl.exportDocx(), null, 'DOCX export must be blocked after fail-closed clear');
  assert.equal(downloads.length, 0);

  // Recover with redacted rental_deposit, then fail scenario switch to ecommerce_counterfeit
  shouldFail503 = false;
  await ctrl.loadBattlePack({ scenario: 'rental_deposit', redact: true });
  assert.equal(ctrl.pack.value?.requested_scenario, 'rental_deposit');

  shouldFail503 = true;
  const resAfterScenarioFail = await ctrl.setScenario('ecommerce_counterfeit');
  assert.equal(resAfterScenarioFail, null);
  assert.equal(ctrl.pack.value, null, 'Old scenario snapshot must be cleared fail-closed on 503');
  assert.equal(ctrl.exportDocx(), null);
  assert.equal(downloads.length, 0);

  // Defensive exportDocx guard if pack state diverges from current session/redact
  shouldFail503 = false;
  await ctrl.loadBattlePack({ scenario: 'rental_deposit', redact: true });
  ctrl.pack.value = makeBattlePackFixture({ session_id: SID_A, redacted: false, requested_scenario: 'rental_deposit' });
  const blocked = ctrl.exportDocx();
  assert.equal(blocked, null);
  assert.equal(ctrl.pack.value, null);
  assert.match(ctrl.exportError.value, /已阻止导出/);
  assert.equal(downloads.length, 0);

  ctrl.dispose();
});

test('P0-2: fetchCaseBattlePack and createCaseBattlePack reject mismatched response session_id', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(JSON.stringify(makeBattlePackFixture({ session_id: SID_B, case_title: '他人案件B' })), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });

  try {
    await assert.rejects(
      () => battlePackApi.fetchCaseBattlePack(SID_A),
      (err) => err.code === 'invalid_response' && err.userMessage.includes('与当前案件不一致')
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  // Composable also enforces session_id equality even with an injected fetcher
  const session = makeSessionState(SID_A, 'account', 'user-1');
  const ctrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async () => makeBattlePackFixture({ session_id: SID_B, case_title: '串案数据B' }),
  });
  const res = await ctrl.loadBattlePack();
  assert.equal(res, null);
  assert.equal(ctrl.pack.value, null);
  assert.match(ctrl.error.value, /与当前案件不一致/);
  ctrl.dispose();
});

test('P1-3: generation prop is plumbed App -> CaseWorkbenchModal -> CaseBattlePackPane and aborts stale requests', async () => {
  const [appVue, modalVue, paneVue] = await Promise.all([
    readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/CaseWorkbenchModal.vue', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/CaseBattlePackPane.vue', import.meta.url), 'utf8'),
  ]);

  assert.match(appVue, /<CaseWorkbenchModal[\s\S]*?:generation="toolsGeneration"/);
  assert.match(modalVue, /generation\?:\s*number/);
  assert.match(modalVue, /<CaseBattlePackPane[\s\S]*?:generation="props\.generation"/);
  assert.match(paneVue, /generation\?:\s*number/);
  assert.match(paneVue, /createCaseBattlePack\(props\.session,\s*\{\s*generation:\s*\(\)\s*=>\s*props\.generation/);

  // Runtime generation bump aborts in-flight request & clears snapshot synchronously
  const session = makeSessionState(SID_A, 'account', 'user-1');
  const generation = ref(1);
  const pending = [];
  const ctrl = battlePackComposable.createCaseBattlePack(session, {
    generation: () => generation.value,
    fetchBattlePack: (sid, opts) =>
      new Promise((resolve) => {
        pending.push({ sid, opts, resolve });
      }),
  });

  const p1 = ctrl.loadBattlePack();
  assert.equal(pending.length, 1);
  assert.equal(pending[0].opts.signal.aborted, false);

  generation.value++;
  assert.equal(pending[0].opts.signal.aborted, true, 'In-flight request must abort on generation bump');
  pending[0].resolve(makeBattlePackFixture({ session_id: SID_A, case_title: '过期代际数据' }));
  await p1;
  assert.equal(ctrl.pack.value, null);

  // Loaded snapshot is also wiped immediately when generation increments
  const p2 = ctrl.loadBattlePack();
  pending[1].resolve(makeBattlePackFixture({ session_id: SID_A, case_title: '当前代际数据' }));
  await p2;
  assert.equal(ctrl.pack.value?.case_title, '当前代际数据');
  generation.value++;
  assert.equal(ctrl.pack.value, null);
  ctrl.dispose();
});

test('P1-5: touch and mobile landscape media queries enforce >= 40px target height for battle pack buttons', async () => {
  const [liveCss, paneVue] = await Promise.all([
    readFile(new URL('../src/live/live.css', import.meta.url), 'utf8'),
    readFile(new URL('../src/live/CaseBattlePackPane.vue', import.meta.url), 'utf8'),
  ]);

  assert.match(
    liveCss,
    /@media\s*\(pointer:\s*coarse\)[\s\S]*?orientation:\s*landscape[\s\S]*?\.case-battle-pack-header-btn[\s\S]*?min-height:\s*40px;[\s\S]*?height:\s*40px;/
  );
  assert.match(paneVue, /\.bp-action-btn\s*\{[^}]*min-height:\s*40px/);
  assert.match(paneVue, /\.bp-scenario-btn\s*\{[^}]*min-height:\s*40px/);
  assert.match(paneVue, /\.bp-platform-tab\s*\{[^}]*min-height:\s*40px/);
  assert.match(paneVue, /\.bp-copy-btn\s*\{[^}]*min-height:\s*40px/);
  assert.match(
    paneVue,
    /@media[\s\S]*?pointer:\s*coarse[\s\S]*?orientation:\s*landscape[\s\S]*?\.bp-tier-copy-btn[\s\S]*?min-height:\s*40px;/
  );
});

test('P1-scenario-consistency: rejects stale scenario or mismatched redaction in HTTP 200 response', async () => {
  const originalFetch = globalThis.fetch;

  // 1. API client rejects stale rental_deposit returned when requesting ecommerce_counterfeit
  globalThis.fetch = async () =>
    new Response(
      JSON.stringify(
        makeBattlePackFixture({
          session_id: SID_A,
          requested_scenario: 'rental_deposit',
          effective_scenario: 'rental_deposit',
          redacted: true,
        })
      ),
      { status: 200, headers: { 'Content-Type': 'application/json' } }
    );
  try {
    await assert.rejects(
      () =>
        battlePackApi.fetchCaseBattlePack(SID_A, {
          scenario: 'ecommerce_counterfeit',
          redact: true,
        }),
      (err) => err.code === 'invalid_response' && err.userMessage.includes('场景与当前选择不一致')
    );

    // Also reject when requested_scenario matches but effective_scenario does not match explicit scenario
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify(
          makeBattlePackFixture({
            session_id: SID_A,
            requested_scenario: 'ecommerce_counterfeit',
            effective_scenario: 'rental_deposit',
            redacted: true,
          })
        ),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    await assert.rejects(
      () =>
        battlePackApi.fetchCaseBattlePack(SID_A, {
          scenario: 'ecommerce_counterfeit',
          redact: true,
        }),
      (err) => err.code === 'invalid_response' && err.userMessage.includes('场景与当前选择不一致')
    );

    // Also reject mismatched redacted state in HTTP 200 payload
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify(
          makeBattlePackFixture({
            session_id: SID_A,
            requested_scenario: 'ecommerce_counterfeit',
            effective_scenario: 'ecommerce_counterfeit',
            redacted: false,
          })
        ),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    await assert.rejects(
      () =>
        battlePackApi.fetchCaseBattlePack(SID_A, {
          scenario: 'ecommerce_counterfeit',
          redact: true,
        }),
      (err) => err.code === 'invalid_response' && err.userMessage.includes('脱敏状态与当前设置不一致')
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  // 2. Composable rejects stale rental_deposit snapshot when switching to ecommerce_counterfeit
  const session = makeSessionState(SID_A, 'account', 'user-1');
  const downloads = [];
  const ctrl = battlePackComposable.createCaseBattlePack(session, {
    fetchBattlePack: async (sid, opts) => {
      if (opts.scenario === 'ecommerce_counterfeit') {
        // Simulate server erroneously returning old rental_deposit snapshot with HTTP 200
        return makeBattlePackFixture({
          session_id: sid,
          requested_scenario: 'rental_deposit',
          effective_scenario: 'rental_deposit',
          redacted: opts.redact,
        });
      }
      return makeBattlePackFixture({
        session_id: sid,
        requested_scenario: opts.scenario,
        effective_scenario: 'rental_deposit',
        redacted: opts.redact,
      });
    },
    downloadAdapter: (blob, filename) => downloads.push({ blob, filename }),
  });

  await ctrl.loadBattlePack({ scenario: 'rental_deposit', redact: true });
  assert.equal(ctrl.pack.value?.effective_scenario, 'rental_deposit');

  const switched = await ctrl.setScenario('ecommerce_counterfeit');
  assert.equal(switched, null);
  assert.equal(ctrl.pack.value, null, 'Stale rental_deposit snapshot must not be rendered after switch');
  assert.equal(ctrl.activeChecklist.value, null);
  assert.match(ctrl.error.value, /场景与当前选择不一致/);
  assert.equal(ctrl.exportDocx(), null);
  assert.equal(downloads.length, 0);
  ctrl.dispose();
});
