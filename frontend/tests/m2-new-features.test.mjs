import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const FRONTEND_SRC = resolve(__dirname, '../src');

let server;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
});

after(async () => {
  await server?.close();
});

function extractStoredZipEntries(zipBytes) {
  const view = new DataView(zipBytes.buffer, zipBytes.byteOffset, zipBytes.byteLength);
  const decoder = new TextDecoder('utf-8');
  const entries = new Map();
  let offset = 0;
  while (offset + 30 <= zipBytes.length && view.getUint32(offset, true) === 0x04034b50) {
    const compSize = view.getUint32(offset + 18, true);
    const nameLen = view.getUint16(offset + 26, true);
    const extraLen = view.getUint16(offset + 28, true);
    const name = decoder.decode(zipBytes.subarray(offset + 30, offset + 30 + nameLen));
    const dataStart = offset + 30 + nameLen + extraLen;
    const data = decoder.decode(zipBytes.subarray(dataStart, dataStart + compSize));
    entries.set(name, data);
    offset = dataStart + compSize;
  }
  return entries;
}

// =========================================================================
// 1. OOXML Table (<w:tbl>) DOCX Builders & Redaction Safety
// =========================================================================

test('documentDocx: builds valid OOXML <w:tbl> pleading DOCX with escaping and illegal char stripping', async () => {
  const {
    createStructuredTableDocx,
    buildStructuredTableDocxBlob,
    buildPleadingDocxSpec,
  } = await server.ssrLoadModule('/src/utils/documentDocx.ts');

  const spec = buildPleadingDocxSpec({
    title: '要素式民事起诉状（房屋租赁纠纷）',
    subtitle: '最高人民法院要素式示范文本',
    sections: [
      {
        heading: '一、当事人信息',
        rows: [
          { label: '原告姓名', value: '张三 <测试&"原告">\u0007\u0000' },
          { label: '被告名称', value: '', hint: '填写营业执照全称' },
        ],
      },
      {
        heading: '二、诉讼请求与事实理由',
        rows: [
          { label: '退还押金金额', value: '3000.00 元' },
        ],
      },
    ],
  });

  const bytes = createStructuredTableDocx(spec);
  assert.ok(bytes instanceof Uint8Array && bytes.length > 500);
  const blob = buildStructuredTableDocxBlob(spec);
  assert.equal(blob.type, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document');

  const entries = extractStoredZipEntries(bytes);
  assert.ok(entries.has('[Content_Types].xml'));
  assert.ok(entries.has('word/document.xml'));
  assert.ok(entries.has('word/styles.xml'));

  const docXml = entries.get('word/document.xml');
  assert.match(docXml, /<w:tbl>/);
  assert.match(docXml, /<w:tblBorders>/);
  assert.match(docXml, /<w:shd w:val="clear" w:color="auto" w:fill="EEF2F7"\/>/);
  assert.match(docXml, /张三 &lt;测试&amp;&quot;原告&quot;&gt;/);
  assert.doesNotMatch(docXml, /\u0000|\u0007/);
  assert.match(docXml, /【待填写：填写营业执照全称】/);
  assert.match(docXml, /3000\.00 元/);
});

test('documentDocx: workbench handoff DOCX builds all 4 tables and redacts sensitive PII when enabled', async () => {
  const {
    createStructuredTableDocx,
    buildWorkbenchHandoffDocxSpec,
    redactSensitiveText,
  } = await server.ssrLoadModule('/src/utils/documentDocx.ts');

  assert.equal(redactSensitiveText('手机 13812345678 邮箱 alice@example.com 身份证 11010119900101123X'), '手机 138****5678 邮箱 a***@example.com 身份证 1101**********123X');

  const spec = buildWorkbenchHandoffDocxSpec({
    caseTitle: '押金纠纷 13812345678',
    redacted: true,
    summary: '联系房东 alice@example.com 退还押金。',
    facts: [{ label: '身份证号', value: '110101199001011234' }],
    evidence: [{ name: '微信转账截图', status: 'collected', purpose: '证明付款3000元', notes: '联系人13900001111' }],
    timeline: [{ happened_on: '2026-05-01', title: '退房交接', confirmed: true, notes: '拍照留存' }],
    claims: [{ title: '退还全部押金', linksSummary: '[支持] 微信转账截图', gaps: '补齐退房确认单' }],
    reminders: [{ date: '2026-12-01', title: '催告截止 13812345678', done: false }],
  });

  const docXml = extractStoredZipEntries(createStructuredTableDocx(spec)).get('word/document.xml');
  assert.doesNotMatch(docXml, /13812345678|13900001111|110101199001011234|alice@example\.com/);
  assert.match(docXml, /138\*\*\*\*5678/);
  assert.match(docXml, /139\*\*\*\*1111/);
  assert.match(docXml, /1101\*\*\*\*\*\*\*\*\*\*1234/);
  assert.match(docXml, /微信转账截图/);
  assert.match(docXml, /主张与证据对照矩阵/);
  assert.match(docXml, /办理节点与期限提醒/);
});

// =========================================================================
// 2. Calculator API Validators & Text Formatter
// =========================================================================

test('calculators.ts: validates jurisdictions & calculator responses and formats readable handoff text', async () => {
  const {
    validateJurisdictionsResponse,
    validateCalculatorResponse,
    formatCalculatorResultAsText,
    formatYuan,
  } = await server.ssrLoadModule('/src/api/calculators.ts');

  assert.equal(formatYuan(12345.5), '12,345.50 元');
  assert.equal(formatYuan(null), '—');

  const jur = validateJurisdictionsResponse({
    version: '2026-11',
    default_code: 'CN',
    count: 1,
    items: [
      {
        code: 'CN-BJ',
        province_code: '11',
        name: '北京市',
        aliases: ['北京'],
        as_of: '2025',
        average_annual_wage_yuan: 140000,
        average_monthly_wage_yuan: 11666.67,
        small_claim_threshold_yuan: 70000,
        agreed_small_claim_max_yuan: 280000,
        source_note: '参考统计',
      },
    ],
    notice: '31省市参考标准',
  });
  assert.equal(jur.items.length, 1);
  assert.equal(jur.items[0].code, 'CN-BJ');

  const calcRes = validateCalculatorResponse({
    calculator: 'labor',
    title: '劳动赔偿与工资报酬试算',
    summary: { total_yuan: 48000 },
    items: [
      {
        key: 'severance_n',
        label: '经济补偿金（N）',
        amount_yuan: 48000,
        formula: '计发月工资基数 × N',
        steps: ['经济补偿金 N = 12,000.00 × 4 = 48,000.00 元'],
        legal_refs: ['劳动合同法.第四十七条'],
        note: '法定经济补偿情形',
      },
    ],
    total_yuan: 48000,
    legal_basis: [
      {
        ref: '劳动合同法.第四十七条',
        law_name: '中华人民共和国劳动合同法',
        article_no: '第四十七条',
        summary: '每满一年支付一个月工资。',
      },
    ],
    notes: ['请核对近12个月应发工资流水'],
    disclaimer: '仅供参考试算。',
  });

  const text = formatCalculatorResultAsText(calcRes);
  assert.match(text, /劳动赔偿与工资报酬试算/);
  assert.match(text, /48,000\.00 元/);
  assert.match(text, /《中华人民共和国劳动合同法》第四十七条/);
  assert.match(text, /免责声明：仅供参考试算/);
});

// =========================================================================
// 3. Channels & Objections API Validators & Helpers
// =========================================================================

test('channels.ts: validates channel routing & objection responses and formats 12315 platform fields', async () => {
  const {
    DISPUTE_TYPE_OPTIONS,
    validateChannelRouteResponse,
    validateObjectionsResponse,
    formatPlatformFieldsAsText,
  } = await server.ssrLoadModule('/src/api/channels.ts');

  assert.equal(DISPUTE_TYPE_OPTIONS.length, 14);

  const routed = validateChannelRouteResponse({
    dispute_type: 'prepaid_card',
    dispute_label: '预付卡退费纠纷',
    jurisdiction_label: '上海市',
    small_claim_threshold_yuan: 75000,
    escalation_ladder: [
      {
        step: 1,
        name: '12315 市场监管投诉',
        channel: '全国12315平台',
        hotline_or_portal: '12315 / 微信小程序',
        when_to_use: '商家拒不退还余额时',
        materials_needed: ['充值凭证', '消费记录'],
        time_limit_hint: '7个工作日内告知受理情况',
      },
    ],
    entity_lookup_guide: ['通过国家企业信用信息公示系统查询营业执照全称'],
    complaint_form_fields: [
      {
        platform: '全国12315平台',
        fields: [{ label: '投诉对象', value: '某某健身有限公司', hint: '填写营业执照全称' }],
      },
    ],
    pleading_template: {
      doc_type: 'civil_elements_complaint',
      title: '要素式民事起诉状（预付消费纠纷）',
      subtitle: '参考最高法要素式示范文本',
      sections: [{ heading: '当事人信息', rows: [{ label: '原告', value: '李四' }] }],
      disclaimer: '仅供参考',
    },
    citations: [{ ref: '预付式消费司法解释.第十八条', summary: '非因消费者原因按折后价核减。' }],
  });

  assert.equal(routed.small_claim_threshold_yuan, 75000);
  const formatted = formatPlatformFieldsAsText(routed.complaint_form_fields[0]);
  assert.match(formatted, /全国12315平台/);
  assert.match(formatted, /投诉对象：某某健身有限公司/);

  const obj = validateObjectionsResponse({
    categories: [
      { id: 'all', label: '全部场景' },
      { id: 'prepaid', label: '预付卡' },
    ],
    items: [
      {
        id: 'prepaid-no-refund',
        category: 'prepaid',
        category_label: '预付卡',
        objection_quote: '办卡时写明了概不退款',
        legal_flaw: '格式条款不合理排除消费者主要权利无效。',
        trap_warning: '切勿签署放弃追索协议。',
        scripts: {
          mild: '温和版回复',
          firm: '法条施压版回复',
          ultimatum: '最后通牒版回复',
        },
        citations: ['民法典.第四百九十七条'],
      },
    ],
  });
  assert.equal(obj.items.length, 1);
  assert.equal(obj.items[0].scripts.firm, '法条施压版回复');
});

// =========================================================================
// 4. Consultation -> Workbench One-Click Sync Deduplication
// =========================================================================

test('workbenchSync.ts: merges evidence_now and time_limit with deduplication and preserves existing data', async () => {
  const { mergePlanIntoWorkbench } = await server.ssrLoadModule('/src/utils/workbenchSync.ts');

  const existingWb = {
    session_id: '11111111-1111-4111-8111-111111111111',
    latest_turn_id: '22222222-2222-4222-8222-222222222222',
    revision: 3,
    evidence: [
      {
        id: '33333333-3333-4333-8333-333333333333',
        name: '租赁合同原件',
        purpose: '证明租期',
        status: 'collected',
        attachment_id: null,
        notes: '',
      },
    ],
    reminders: [],
    versions: [],
    timeline: [
      {
        id: '44444444-4444-4444-8444-444444444444',
        title: '签合同',
        happened_on: '2025-05-01',
        notes: '',
        evidence_ids: ['33333333-3333-4333-8333-333333333333'],
        confirmed: true,
      },
    ],
    claims: [],
    updated_at: null,
  };

  let seq = 1;
  const fakeUuid = () => `aaaaaaaa-aaaa-4aaa-8aaa-00000000000${seq++}`;

  const first = mergePlanIntoWorkbench({
    workbench: existingWb,
    evidenceNow: ['  租赁合同原件 ', '押金转账凭证', '退房现场照片', '催告聊天记录'],
    timeLimit: {
      label: '普通民事诉讼时效',
      status: 'active',
      start_date: '2026-01-01',
      deadline: '2029-01-01',
      remaining_days: 900,
      legal_ref: '民法典.第一百八十八条',
      reminder: '三年时效',
    },
    uuidGenerator: fakeUuid,
  });

  assert.equal(first.addedEvidenceCount, 3);
  assert.equal(first.skippedEvidenceCount, 1);
  assert.equal(first.addedReminderCount, 1);
  assert.equal(first.hasChanges, true);
  assert.equal(first.summaryMessage, '已同步 3 项证据与 1 项期限提醒至工作台');
  assert.equal(first.payload.evidence.length, 4);
  assert.equal(first.payload.reminders.length, 1);
  assert.equal(first.payload.reminders[0].date, '2029-01-01');
  assert.equal(first.payload.timeline.length, 1);

  // Re-running with already-merged workbench must deduplicate completely
  const second = mergePlanIntoWorkbench({
    workbench: {
      ...existingWb,
      revision: 4,
      evidence: first.payload.evidence,
      reminders: first.payload.reminders,
    },
    evidenceNow: ['租赁合同原件', '押金转账凭证', '退房现场照片', '催告聊天记录'],
    timeLimit: {
      label: '普通民事诉讼时效',
      status: 'active',
      start_date: '2026-01-01',
      deadline: '2029-01-01',
      remaining_days: 900,
      legal_ref: '民法典.第一百八十八条',
      reminder: '三年时效',
    },
    uuidGenerator: fakeUuid,
  });

  assert.equal(second.hasChanges, false);
  assert.equal(second.addedEvidenceCount, 0);
  assert.equal(second.addedReminderCount, 0);
  assert.match(second.summaryMessage, /无需重复同步/);
});

// =========================================================================
// 5. Contract Check 2.0 Validation, Formatting & Backwards Compatibility
// =========================================================================

test('workbench.ts: validates Contract Check 2.0 missing_clauses & suggested_replacement while keeping legacy responses valid', async () => {
  const { validateContractReviewResponse, formatContractReviewAsText } = await server.ssrLoadModule('/src/api/workbench.ts');

  // Legacy response still valid
  const legacy = validateContractReviewResponse({
    notice: '本地规则审查清单',
    sources: [
      {
        source_id: 'pasted-text',
        name: '粘贴的材料',
        findings: [
          {
            paragraph: 1,
            quote: '概不退款',
            issue: '退款条件过于绝对',
            question: '是否区分违约情形？',
            suggestion: '明确退款情形。',
          },
        ],
      },
    ],
  });
  assert.equal(legacy.missing_clauses, undefined);

  // Contract Check 2.0 response
  const v2 = validateContractReviewResponse({
    notice: '租房合同专项规则审查清单',
    contract_type: 'rental',
    contract_type_label: '租房合同',
    missing_clauses: [
      {
        id: 'rental-deposit-return',
        title: '押金退还明确期限条款',
        importance: '高风险缺失',
        reason: '未约定退租后几日内退还押金容易引发拖延。',
        suggested_clause: '退租验收结清费用后3个工作日内，出租人应无息全额退还押金。',
        citation: '民法典.第七百零三条',
      },
    ],
    sources: [
      {
        source_id: 'pasted-text',
        name: '租房合同',
        findings: [
          {
            paragraph: 2,
            quote: '提前退租押金概不退还',
            issue: '单方没收全部押金风险',
            question: '是否区分出租方违约导致解约？',
            suggestion: '区分违约责任。',
            suggested_replacement: '非因承租人违约解除合同的，出租人应在3日内全额退还押金及剩余租金。',
            citation: '民法典.第五百八十五条',
          },
        ],
      },
    ],
  });

  assert.equal(v2.contract_type, 'rental');
  assert.equal(v2.missing_clauses.length, 1);
  assert.equal(v2.sources[0].findings[0].suggested_replacement.includes('3日内全额退还'), true);

  const exported = formatContractReviewAsText(v2);
  assert.match(exported, /合同类型：租房合同/);
  assert.match(exported, /建议替换条款/);
  assert.match(exported, /疑似缺失的关键保护条款/);
});

// =========================================================================
// 6. URL State, Workspace Groups & SSR Mounting
// =========================================================================

test('urlState, workspace-groups & SSR components: calculators and channels wire cleanly without breaking existing tabs', async () => {
  const { parseUrlState, isValidToolType } = await server.ssrLoadModule('/src/live/urlState.ts');
  const { getToolGroup, isLawsGroup } = await server.ssrLoadModule('/src/utils/workspace-groups.ts');
  const ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  const CalculatorTool = (await server.ssrLoadModule('/src/components/tools/CalculatorTool.vue')).default;
  const ChannelGuideTool = (await server.ssrLoadModule('/src/components/tools/ChannelGuideTool.vue')).default;
  const ResponseDocument = (await server.ssrLoadModule('/src/live/ResponseDocument.vue')).default;

  assert.equal(isValidToolType('calculators'), true);
  assert.equal(isValidToolType('channels'), true);
  assert.equal(parseUrlState('?view=tools&tool=calculators').tool, 'calculators');
  assert.equal(parseUrlState('?view=tools&tool=channels').tool, 'channels');
  assert.equal(getToolGroup('calculators'), 'laws');
  assert.equal(getToolGroup('channels'), 'laws');
  assert.equal(isLawsGroup('calculators'), true);
  assert.equal(isLawsGroup('channels'), true);

  // ToolsWorkspace laws group renders all 3 sub-tabs without save banner
  const wsHtml = await renderToString(createSSRApp(ToolsWorkspace, {
    activeTool: 'laws',
    generation: 1,
    identity: 'account',
  }));
  assert.match(wsHtml, /法规查询/);
  assert.match(wsHtml, /赔偿计算器/);
  assert.match(wsHtml, /渠道与反制话术/);
  assert.doesNotMatch(wsHtml, /tools-save-banner/);

  // CalculatorTool renders 4 tabs & zero-AI badge
  const calcHtml = await renderToString(createSSRApp(CalculatorTool, {
    generation: 1,
    identity: 'account',
  }));
  assert.match(calcHtml, /劳动赔偿/);
  assert.match(calcHtml, /消费食安预付/);
  assert.match(calcHtml, /诉讼费与小额门槛/);
  assert.match(calcHtml, /逾期利息与时效倒计时/);

  // ChannelGuideTool renders channel mode & objection mode tabs
  const chHtml = await renderToString(createSSRApp(ChannelGuideTool, {
    generation: 1,
    identity: 'account',
  }));
  assert.match(chHtml, /官方渠道 · 12315填报 · 要素式起诉状/);
  assert.match(chHtml, /对方推诿话术反制卡/);

  // ResponseDocument renders sync-to-workbench button on formal consultation plans
  const respHtml = await renderToString(createSSRApp(ResponseDocument, {
    response: {
      session_id: '11111111-1111-4111-8111-111111111111',
      turn_id: '22222222-2222-4222-8222-222222222222',
      audit_id: 'a-1',
      followup_round: 0,
      can_ask_more: true,
      status: 'ready',
      turn_kind: 'initial_plan',
      coverage: null,
      guidance: null,
      verdict: { code: 'ok', label: '建议书面催告', status: 'ready', rule_ids: [], key_point: '押金应退' },
      plan: {
        summary: '建议书面催告退还押金。',
        evidence_now: ['租赁合同', '转账凭证'],
        actions: ['发送催告函'],
        communication_text: '',
        communication_guide: null,
        limitations: [],
        time_limit: null,
        jurisdiction: { code: 'CN', name: '全国', status: 'supported', small_claim_threshold_yuan: null, notices: [] },
        rendered_text: null,
        evidence_request_text: null,
      },
      reply: null,
      questions: [],
      limitations: [],
      citations: [],
      attachments: [],
      degraded: false,
      usage: { provider: 'fake', model: 'fake', request_id: null, input_tokens: 0, output_tokens: 0, total_tokens: 0, estimated_cost_usd: null },
      quota: null,
    },
    canSyncWorkbench: true,
  }));
  assert.match(respHtml, /同步至办理工作台/);
});

// =========================================================================
// 7. Strict CSP, Dark Mode Tokens & Security Policy Invariants
// =========================================================================

async function walkFiles(dir) {
  const entries = await readdir(dir, { withFileTypes: true });
  const results = [];
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...(await walkFiles(full)));
    } else {
      results.push(full);
    }
  }
  return results;
}

test('Frontend Invariants: 0 inline style=, 0 hex colors outside tokens.css, 0 v-html/innerHTML across frontend/src/', async () => {
  const files = await walkFiles(FRONTEND_SRC);
  const inlineStyleViolations = [];
  const hexColorViolations = [];
  const htmlInjectionViolations = [];

  for (const file of files) {
    const rel = file.slice(FRONTEND_SRC.length + 1).replace(/\\/g, '/');
    const content = await readFile(file, 'utf8');

    // 1. No inline style="..." attributes in templates/html
    if (rel.endsWith('.vue') || rel.endsWith('.html')) {
      const templateMatch = content.match(/<template[\s\S]*?<\/template>/);
      const target = templateMatch ? templateMatch[0] : content;
      if (/\s:?style\s*=\s*["']/i.test(target)) {
        inlineStyleViolations.push(rel);
      }
    }

    // 2. No hardcoded hex colors in .css or .vue <style> blocks outside styles/tokens.css
    if (rel !== 'styles/tokens.css') {
      if (rel.endsWith('.css')) {
        if (/#[0-9a-fA-F]{3,8}\b/.test(content)) {
          hexColorViolations.push(rel);
        }
      } else if (rel.endsWith('.vue')) {
        const styleBlocks = content.match(/<style[\s\S]*?<\/style>/g) || [];
        for (const block of styleBlocks) {
          if (/#[0-9a-fA-F]{3,8}\b/.test(block)) {
            hexColorViolations.push(rel);
            break;
          }
        }
      }
    }

    // 3. No v-html or .innerHTML assignments (strip comments to avoid matching doc notes)
    const stripped = content
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/(^|\s)\/\/.*$/gm, '');
    if (/\bv-html\b/.test(stripped) || /\.innerHTML\s*=/.test(stripped)) {
      htmlInjectionViolations.push(rel);
    }
  }

  assert.deepEqual(inlineStyleViolations, [], `Inline style violations: ${inlineStyleViolations.join(', ')}`);
  assert.deepEqual(hexColorViolations, [], `Hardcoded hex violations: ${hexColorViolations.join(', ')}`);
  assert.deepEqual(htmlInjectionViolations, [], `v-html/innerHTML violations: ${htmlInjectionViolations.join(', ')}`);
});
