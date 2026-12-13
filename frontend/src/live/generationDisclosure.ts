import type { ConsultResponse } from '@/api/types';

type DisclosureInput = { usage?: Partial<ConsultResponse['usage']> | null; degraded?: boolean };

export function generationDisclosure(response: DisclosureInput) {
  const usage = response.usage;
  if (usage?.provider === 'fake') {
    return {
      kind: 'simulation',
      label: '本地演示 · 未调用真实大模型',
      detail: '这条答复来自模拟服务，用于演示页面与流程，不代表真实大模型的回答效果。',
    };
  }
  if (usage?.provider === 'local') {
    if (usage?.model === 'case-review-v1') {
      return {
        kind: 'local-review',
        label: '案情确认 · 未调用大模型',
        detail: '本次为案情事实核对与确认，由系统本地规则处理，未调用大模型，未消耗模型额度。',
      };
    }
    if (usage?.model === 'case-clarification-v1') {
      return {
        kind: 'local-clarification',
        label: '本地澄清 · 未调用大模型',
        detail: '本次为案情事实补充澄清，由系统本地规则处理，未调用大模型，未消耗模型额度。',
      };
    }
    return {
      kind: 'local-rule',
      label: '本地规则 · 未调用大模型',
      detail: '本轮答复由系统本地规则生成，未调用大模型，未消耗模型额度。',
    };
  }
  // Positive usage from deepseek, qwen or custom provider counts as model participation.
  // Zero usage, missing usage, or unverified configurations cannot establish whether a model was executed.
  const isRealProvider =
    usage?.provider === 'deepseek' ||
    usage?.provider === 'qwen' ||
    usage?.provider === 'zhipu' ||
    usage?.provider === 'custom' ||
    usage?.provider === 'openrouter_free' ||
    usage?.provider === 'siliconflow_free' ||
    usage?.provider === 'kado_free' ||
    usage?.provider === 'qwen_flash' ||
    usage?.provider === 'qwen_glm' ||
    usage?.provider === 'qwen_kimi';
  const recorded = isRealProvider && Number.isFinite(usage.total_tokens) && (usage.total_tokens ?? 0) > 0;
  if (response.degraded) {
    return recorded
      ? {
          kind: 'degraded-participated',
          label: '本轮有大模型参与 · 当前采用规则整理',
          detail: '服务端记录了本轮模型调用用量，但模型处理未完整完成，当前展示规则整理内容。用量是本轮合计，不能据此判断模型参与了哪个步骤，也不代表全文由模型生成。',
        }
      : {
          kind: 'degraded-unknown',
          label: '当前采用规则整理 · 调用情况未确认',
          detail: '服务端标记本轮为降级答复，但没有足够的成功调用用量记录。可能在发起调用前受到限制，也可能调用失败；不能据此认定大模型没有被调用。',
        };
  }
  if (recorded) {
    return {
      kind: 'participated',
      label: '本轮有大模型参与',
      detail: '服务端记录了本轮大模型调用用量。模型可能参与事实理解或文字整理；当前记录不能区分具体步骤，不代表整份答复由模型生成，也不代表法律结论已经过律师审核。法条与适用条件仍需核对。',
    };
  }
  return {
    kind: 'unknown',
    label: '暂无法确认模型调用情况',
    detail: '当前答复缺少足够的调用用量记录。配置了模型、出现生成进度或没有用量，都不能单独证明是否实际调用了大模型。',
  };
}
