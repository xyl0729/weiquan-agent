import assert from 'node:assert/strict';
import { test } from 'node:test';
import { deduplicatePlanSummary } from '../src/utils/format.ts';

test('shared label prefix must not erase a qualification', () => {
  const text = '可以要求返还但须先核对是否存在合法扣减事由。';
  assert.equal(deduplicatePlanSummary(text, { label: '可以要求返还', key_point: '' }), text);
});
test('an unfamiliar rule result is retained when there is no title to replace it', () => {
  const text = '依据当前已确认事实，规则结果为“先核实损失”。还需核对。';
  assert.equal(deduplicatePlanSummary(text, { key_point: '还需核对。' }), text);
});
test('a partial key point does not swallow a longer substantive sentence', () => {
  const text = '合同无约定不等于无需承担合理损失，请核对证据。';
  assert.equal(deduplicatePlanSummary(text, { label: '核对合同', key_point: '合同无约定' }), text);
});
