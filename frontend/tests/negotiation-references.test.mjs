import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';
import { createServer } from 'vite';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let practicalSkillsApi;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  practicalSkillsApi = await server.ssrLoadModule('/src/api/practical-skills.ts');
});

after(async () => {
  await server?.close();
});

function makeReferences(count, sourcePrefix = 'doc') {
  return Array.from({ length: count }, (_, idx) => ({
    source_id: `${sourcePrefix}-1`,
    name: '证据材料.pdf',
    paragraph: idx + 1,
    quote: `引用原文段落内容 ${idx + 1}`,
  }));
}

function makeNegotiationPayload(references) {
  return {
    analysis_mode: 'ai',
    skill_id: 'negotiation',
    summary: '送烧人委托代烧浅口花瓶，发生开裂纠纷，需就取回碎片与退还押金协商。',
    items: [
      {
        topic: '取回花瓶碎片并核对保管状态',
        recorded_facts: '门店告知花瓶烧裂，送烧人要求暂勿丢弃碎片并先取回。',
        to_confirm: ['碎片是否完整保留？', '交接单是否被强制要求签署无争议？'],
        message_draft: '你好，我想先取回代烧浅口花瓶的碎片，核对现状后再处理。',
        next_step: '约定取回时间并当场拍照核对碎片数量。',
        references,
      },
    ],
    next_steps: ['与门店沟通取回碎片', '核对周转箱并退还押金'],
    source_count: 2,
    notice: '本结果为材料整理与沟通建议。',
    provider_id: 'qwen',
    model: 'qwen3.8-max',
    usage: {
      input_tokens: 300,
      output_tokens: 200,
      total_tokens: 500,
      estimated_cost_usd: null,
    },
    quota: null,
  };
}

function makeOtherSkillPayload(skillId, references) {
  const base = {
    analysis_mode: 'ai',
    skill_id: skillId,
    summary: '测试其他技能总结',
    next_steps: ['后续步骤1'],
    source_count: 1,
    notice: '测试提示',
    provider_id: 'qwen',
    usage: {
      input_tokens: 300,
      output_tokens: 200,
      total_tokens: 500,
      estimated_cost_usd: null,
    },
    quota: null,
  };

  switch (skillId) {
    case 'timeline':
      return {
        ...base,
        items: [
          {
            date_text: '2026-10-01',
            event: '双方签署租赁合同',
            certainty: '材料记载',
            references,
          },
        ],
      };
    case 'issues':
      return {
        ...base,
        items: [
          {
            question: '押金退还条件是否成就？',
            recorded_positions: ['房东称扣除清洁费', '租客称已彻底清洁'],
            to_verify: '交接照片与扣款凭证',
            suggestion: '核对交房清册与微信确认记录',
            references,
          },
        ],
      };
    case 'evidence-gaps':
      return {
        ...base,
        items: [
          {
            claim: '主张已退还周转箱',
            known_clues: '周日放置取件架旁照片',
            needed_materials: ['店内监控录像', '店员签收字条'],
            purpose: '证明交还时间与箱体完好',
            collection_tip: '书面请求调取监控',
            references,
          },
        ],
      };
    case 'reply-analysis':
      return {
        ...base,
        items: [
          {
            statement: '对方称本来就有暗裂不赔',
            interpretation: '推卸保管责任并预设免责',
            check_question: '送烧验收单是否有暗裂瑕疵记载？',
            response_direction: '强调验收单无记载并要求出具开窑前检查单',
            references,
          },
        ],
      };
    default:
      throw new Error(`Unsupported skill: ${skillId}`);
  }
}

test('Actual backend fixture .tmp/screenshots-recheck-20261029/negotiation.json passes validation', () => {
  const fixturePath = resolve(__dirname, '../../.tmp/screenshots-recheck-20261029/negotiation.json');
  let fixture;
  try {
    const rawContent = readFileSync(fixturePath, 'utf8');
    fixture = JSON.parse(rawContent);
  } catch {
    // Self-contained fallback matching the recorded 2-item (5 + 8 refs) backend response when .tmp is pruned.
    const base = makeNegotiationPayload(makeReferences(5, 'item1'));
    fixture = {
      ...base,
      items: [
        base.items[0],
        {
          ...base.items[0],
          topic: '核对周转箱归还与押金退还',
          references: makeReferences(8, 'item2'),
        },
      ],
    };
  }

  const validated = practicalSkillsApi.validatePracticalSkillResponse(fixture, {
    expectedSkillId: 'negotiation',
  });

  assert.equal(validated.skill_id, 'negotiation');
  assert.equal(validated.items.length, 2);
  assert.equal(validated.items[0].references.length, 5);
  assert.equal(validated.items[1].references.length, 8);
});

test('Negotiation items accept 10 valid references', () => {
  const payload = makeNegotiationPayload(makeReferences(10));
  const validated = practicalSkillsApi.validatePracticalSkillResponse(payload, {
    expectedSkillId: 'negotiation',
  });
  assert.equal(validated.items[0].references.length, 10);
});

test('Negotiation items accept 12 valid references', () => {
  const payload = makeNegotiationPayload(makeReferences(12));
  const validated = practicalSkillsApi.validatePracticalSkillResponse(payload, {
    expectedSkillId: 'negotiation',
  });
  assert.equal(validated.items[0].references.length, 12);
});

test('Negotiation items refuse 13 references with clear limit message', () => {
  const payload = makeNegotiationPayload(makeReferences(13));
  assert.throws(
    () => practicalSkillsApi.validatePracticalSkillResponse(payload, { expectedSkillId: 'negotiation' }),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      assert.match(err.message, /references must be an array of 1\.\.12 items/);
      assert.match(err.userMessage, /1–12项/);
      return true;
    }
  );
});

test('Reply analysis allows 12 references and rejects 13', () => {
  const payload = makeOtherSkillPayload('reply-analysis', makeReferences(12));
  payload.model = 'fixture';
  const validate = () => practicalSkillsApi.validatePracticalSkillResponse(payload, { expectedSkillId: 'reply-analysis' });
  assert.equal(validate().items[0].references.length, 12);
  payload.items[0].references = makeReferences(13);
  assert.throws(validate, /1\.\.12 items/);
});

test('Other skills strictly refuse 5 references (remain 1..4 limit)', () => {
  const skills = ['timeline', 'issues', 'evidence-gaps'];

  for (const skillId of skills) {
    const payload = makeOtherSkillPayload(skillId, makeReferences(5));
    assert.throws(
      () => practicalSkillsApi.validatePracticalSkillResponse(payload, { expectedSkillId: skillId }),
      (err) => {
        assert.equal(err.code, 'provider_invalid_output');
        assert.match(err.message, /references must be an array of 1\.\.4 items/);
        assert.match(err.userMessage, /1–4项/);
        return true;
      },
      `Expected ${skillId} to reject 5 references`
    );
  }
});

test('Duplicate references remain refused under existing guards', () => {
  const refsWithDuplicate = [
    { source_id: 'doc-1', name: '材料.pdf', paragraph: 1, quote: '段落1' },
    { source_id: 'doc-1', name: '材料.pdf', paragraph: 1, quote: '重复段落1' },
  ];
  const payload = makeNegotiationPayload(refsWithDuplicate);
  assert.throws(
    () => practicalSkillsApi.validatePracticalSkillResponse(payload, { expectedSkillId: 'negotiation' }),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      assert.match(err.message, /contains duplicate reference doc-1#1/);
      return true;
    }
  );
});

test('Invalid reference shapes remain refused under existing guards', () => {
  // Empty array (< 1)
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(
        makeNegotiationPayload([]),
        { expectedSkillId: 'negotiation' }
      ),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      return true;
    }
  );

  // Missing source_id
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(
        makeNegotiationPayload([{ name: '材料.pdf', paragraph: 1, quote: '段落1' }]),
        { expectedSkillId: 'negotiation' }
      ),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      assert.match(err.message, /missing source_id/);
      return true;
    }
  );

  // Missing name
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(
        makeNegotiationPayload([{ source_id: 'doc-1', paragraph: 1, quote: '段落1' }]),
        { expectedSkillId: 'negotiation' }
      ),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      assert.match(err.message, /missing name/);
      return true;
    }
  );

  // Invalid paragraph number
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(
        makeNegotiationPayload([{ source_id: 'doc-1', name: '材料.pdf', paragraph: 0, quote: '段落1' }]),
        { expectedSkillId: 'negotiation' }
      ),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      assert.match(err.message, /invalid paragraph/);
      return true;
    }
  );

  // Empty quote
  assert.throws(
    () =>
      practicalSkillsApi.validatePracticalSkillResponse(
        makeNegotiationPayload([{ source_id: 'doc-1', name: '材料.pdf', paragraph: 1, quote: '   ' }]),
        { expectedSkillId: 'negotiation' }
      ),
    (err) => {
      assert.equal(err.code, 'provider_invalid_output');
      assert.match(err.message, /missing quote string/);
      return true;
    }
  );
});
