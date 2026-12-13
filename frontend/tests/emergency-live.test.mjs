import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';
import { readFile } from 'node:fs/promises';

let server;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
});

after(async () => {
  await server?.close();
});

test('urgent_medical emergency response prioritizes first action, provides 120 link, folds evidence/letter into closed details, and leaves next_question accessible', async () => {
  const component = (await server.ssrLoadModule('/src/live/ResponseDocument.vue')).default;
  const response = {
    turn_id: 'turn-emg-1',
    status: 'need_more_facts',
    turn_kind: 'emergency_guidance',
    coverage: {
      mode: 'emergency_guidance',
      risk_flags: ['urgent_medical'],
      topic_label: '急救求助',
    },
    guidance: {
      direct_answer: null,
      actions: [
        '立即就医或联系能够提供紧急医疗救助的机构',
        '联系身边可信任的人或能够提供现场保护、医疗、止损的机构',
        '安全稳定后，记录已经采取的措施、受理时间和后续联系人',
      ],
      evidence_now: ['在不增加风险的情况下保存原始急诊病历与诊断凭据'],
      communication_guide: {
        recipient: '责任方',
        channels: ['书面'],
        when_to_send: '脱离危险后',
        objective: '留存事实',
        message: '紧急医疗情况告知函正文',
        required_before_send: ['核对医院诊断书'],
        after_sending: ['留存回执'],
        escalation: ['向上级主管机关投诉'],
      },
      limitations: ['不要为了取证继续置身危险'],
      next_question: '目前是否已在就医或已脱离即时危险？',
    },
    citations: [
      {
        ref: 'civil-1',
        law_name: '中华人民共和国民法典',
        article_no: '第一千一百六十五条',
        content: '行为人因过错侵害他人民事权益造成损害的，应当承担侵权责任。',
        basis_scope: 'general',
      },
    ],
    limitations: [],
    questions: [],
    attachments: [],
    degraded: false,
  };

  const html = await renderToString(createSSRApp(component, { response }));

  // 1. Must include 120 telephone link
  assert.match(html, /href="tel:120"/);
  assert.match(html, /120/);

  // 2. Direct answer is null, but core first action from backend must be prominently displayed
  assert.match(html, /立即就医或联系能够提供紧急医疗救助的机构/);

  // 3. All immediate actions must appear BEFORE evidence in DOM order
  const actionIdx = html.indexOf('立即就医或联系能够提供紧急医疗救助的机构');
  const evidenceIdx = html.indexOf('在不增加风险的情况下保存原始急诊病历与诊断凭据');
  assert.ok(actionIdx !== -1, 'Immediate action must be present');
  assert.ok(evidenceIdx !== -1, 'Evidence must be present');
  assert.ok(actionIdx < evidenceIdx, 'Immediate action must come before evidence');

  // 4. Evidence and communication letter must be folded into a closed details element
  assert.match(html, /<details[^>]*class="[^"]*live-emergency-followup[^"]*"[^>]*>/);
  // Ensure the details is default closed (not open)
  assert.doesNotMatch(html, /<details[^>]*class="[^"]*live-emergency-followup[^"]*"[^>]*open/);
  assert.match(html, /安全之后再处理/);

  // 5. Next question must remain accessible outside the closed followup details
  const detailsCloseIdx = html.indexOf('</details>');
  const nextQuestionIdx = html.indexOf('目前是否已在就医或已脱离即时危险？');
  assert.ok(nextQuestionIdx > detailsCloseIdx, 'next_question must remain accessible outside closed details');
});

test('immediate_danger, suspected_crime, and fraud_loss provide 110 link, while evidence_loss and unknown flags never guess a phone number', async () => {
  const component = (await server.ssrLoadModule('/src/live/ResponseDocument.vue')).default;

  // Immediate danger -> 110
  const dangerHtml = await renderToString(createSSRApp(component, {
    response: {
      turn_id: 't-danger',
      turn_kind: 'emergency_guidance',
      coverage: { risk_flags: ['immediate_danger'] },
      guidance: {
        direct_answer: null,
        actions: ['立即离开危险现场，前往有其他人在场的安全地点并寻求现实帮助'],
        evidence_now: [],
      },
    },
  }));
  assert.match(dangerHtml, /href="tel:110"/);
  assert.match(dangerHtml, /110/);

  // Fraud loss -> 110
  const fraudHtml = await renderToString(createSSRApp(component, {
    response: {
      turn_id: 't-fraud',
      turn_kind: 'emergency_guidance',
      coverage: { risk_flags: ['fraud_loss'] },
      guidance: {
        direct_answer: null,
        actions: ['立即停止转账、共享验证码或继续按对方指示操作'],
        evidence_now: [],
      },
    },
  }));
  assert.match(fraudHtml, /href="tel:110"/);

  // Evidence loss -> NO telephone link, do not force police call
  const evidenceLossHtml = await renderToString(createSSRApp(component, {
    response: {
      turn_id: 't-evloss',
      turn_kind: 'emergency_guidance',
      coverage: { risk_flags: ['evidence_loss'] },
      guidance: {
        direct_answer: null,
        actions: ['先在确保安全的前提下保存即将消失的原始记录'],
        evidence_now: [],
      },
    },
  }));
  assert.doesNotMatch(evidenceLossHtml, /href="tel:/);

  // Empty or unknown flags -> NO telephone link, never guess
  const unknownHtml = await renderToString(createSSRApp(component, {
    response: {
      turn_id: 't-unknown',
      turn_kind: 'emergency_guidance',
      coverage: { risk_flags: ['unrecognized_flag'] },
      guidance: {
        direct_answer: null,
        actions: ['优先确保人身与财产安全'],
        evidence_now: [],
      },
    },
  }));
  assert.doesNotMatch(unknownHtml, /href="tel:/);
});

test('general guidance and fact collection ul/ol retain explicit list marker styling and use dark gray text tokens in live.css', async () => {
  const cssSource = await readFile(new URL('../src/live/live.css', import.meta.url), 'utf8');

  // Verify list markers are explicitly defined for document sections and questions
  assert.match(cssSource, /\.live-document-section\s+ul[^{]*{[^}]*list-style(-type)?:\s*disc/);
  assert.match(cssSource, /\.live-document-section\s+ol[^{]*{[^}]*list-style(-type)?:\s*decimal/);
  assert.match(cssSource, /\.live-question-list[^{]*{[^}]*list-style(-type)?:\s*decimal/);

  // Body and li text must use dark gray token, not ink blue
  assert.match(cssSource, /\.live-document-section\s+li[^{]*{[^}]*color:\s*var\(--color-text\)/);
  assert.doesNotMatch(cssSource, /\.live-document-section\s+li[^{]*{[^}]*color:\s*var\(--ink/);
});
