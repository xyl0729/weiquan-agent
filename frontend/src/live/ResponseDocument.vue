<script setup lang="ts">
import { isAiConsultation, labelAiText } from '@/utils/aiLabeling';
import { computed, ref } from 'vue';
import type { ConsultResponse } from '@/api/types';
import { deduplicatePlanSummary, parseSafeMarkdown } from '@/utils/format';
import { resolveVerdictLabel } from '@/utils/labels';
import { countCodePoints, splitTextByCodePoints, useProgressiveReveal } from '@/composables/useProgressiveReveal';
import AttachmentReview from './AttachmentReview.vue';
import GenerationDisclosure from './GenerationDisclosure.vue';
import PlanDocument from '@/components/business/PlanDocument.vue';
import EvidenceChecklist from '@/components/business/EvidenceChecklist.vue';
import ActionSteps from '@/components/business/ActionSteps.vue';
import CitationList from '@/components/business/CitationList.vue';
import TimeLimitCard from '@/components/business/TimeLimitCard.vue';
import DocumentExportReview from '@/components/common/DocumentExportReview.vue';
import { useDocumentExportReview } from '@/composables/useDocumentExportReview';
import { copyTextToClipboard } from '@/api/tools';
import BrandMark from '@/components/common/BrandMark.vue';
import SafeMarkdownText from '@/components/common/SafeMarkdownText.vue';
import { RefreshCw, FileClock, Phone, Briefcase, CheckCircle2, Loader2, AlertCircle, SkipForward } from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    response: ConsultResponse;
    sourceText?: string;
    answered?: boolean;
    canRegenerate?: boolean;
    busy?: boolean;
    questionsInDock?: boolean;
    canSyncWorkbench?: boolean;
    syncingWorkbench?: boolean;
    syncStatusMessage?: string;
    syncErrorMessage?: string;
    animateReveal?: boolean;
  }>(),
  {
    answered: false,
    canRegenerate: false,
    busy: false,
    questionsInDock: false,
    canSyncWorkbench: false,
    syncingWorkbench: false,
    syncStatusMessage: '',
    syncErrorMessage: '',
    animateReveal: false,
  }
);

const emit = defineEmits<{
  regenerate: [];
  newCase: [];
  jumpLatest: [];
  syncWorkbench: [];
  revealComplete: [];
}>();

const plan = computed(() => props.response.plan);
const guidance = computed(() => props.response.guidance);
const summary = computed(() => deduplicatePlanSummary(plan.value?.summary ?? '', props.response.verdict));
const evidence = computed(() => plan.value?.evidence_now ?? guidance.value?.evidence_now ?? []);
const actions = computed(() => plan.value?.actions ?? guidance.value?.actions ?? props.response.reply?.suggested_actions ?? []);
const guide = computed(() => plan.value?.communication_guide ?? guidance.value?.communication_guide);
const letter = computed(() => guide.value?.message ?? plan.value?.communication_text ?? '');
const sourceFacts = computed(() => {
  const parts: string[] = [];
  if (props.sourceText?.trim()) {
    parts.push(props.sourceText.trim());
  }
  const facts = (props.response.case_facts ?? [])
    .filter(fact => fact.label?.trim() && fact.value?.trim())
    .map(fact => `${fact.label}：${fact.value}`)
    .join('\n');
  if (facts) {
    parts.push(`咨询中整理的事实要点（并非原始证据，仍须核实）：\n${facts}`);
  }
  return parts.join('\n\n');
});
const exportReview = useDocumentExportReview(() => [props.response.turn_id, letter.value, sourceFacts.value, guide.value?.required_before_send], () => ({
  title: '沟通文字', body: letter.value, requiredBeforeSend: guide.value?.required_before_send,
}), 'communication');
const questions = computed(() => [...new Set([...(props.response.questions ?? []), ...(guidance.value?.next_question ? [guidance.value.next_question] : [])])]);
const limitations = computed(() => [...new Set([...(props.response.limitations ?? []), ...(plan.value?.limitations ?? []), ...(guidance.value?.limitations ?? [])])]);

const displayVerdictLabel = computed(() => resolveVerdictLabel(props.response.verdict));

const isEmergency = computed(() => props.response.turn_kind === 'emergency_guidance');

const emergencyConfig = computed(() => {
  const flags = props.response.coverage?.risk_flags || [];

  if (flags.includes('urgent_medical')) {
    return {
      title: '先就医 · 优先确保人身安全',
      phone: '120',
      buttonText: '拨打 120',
      fallbackAction: '立即就医或联系能够提供紧急医疗救助的机构',
    };
  }

  if (flags.includes('fraud_loss')) {
    return {
      title: '先止损 · 确保财产安全',
      phone: '110',
      buttonText: '拨打 110',
      fallbackAction: '立即停止转账、共享验证码或继续按对方指示操作',
    };
  }

  if (flags.includes('immediate_danger') || flags.includes('suspected_crime')) {
    return {
      title: '先确保人身安全',
      phone: '110',
      buttonText: '拨打 110',
      fallbackAction: '立即离开危险现场，前往有其他人在场的安全地点并寻求现实帮助',
    };
  }

  if (flags.includes('evidence_loss')) {
    return {
      title: '先保住证据 · 确保材料安全',
      phone: null,
      buttonText: null,
      fallbackAction: '先在确保安全的前提下保存即将消失的原始记录',
    };
  }

  return {
    title: '优先确保人身与财产安全',
    phone: null,
    buttonText: null,
    fallbackAction: '优先确保人身与财产安全，停止可能导致进一步危险或损失的操作',
  };
});

const emergencyLead = computed(() => {
  return guidance.value?.direct_answer || actions.value[0] || emergencyConfig.value.fallbackAction;
});

const hasEmergencyFollowup = computed(() => {
  return Boolean(
    evidence.value.length ||
    letter.value ||
    props.response.citations?.length ||
    limitations.value.length
  );
});

const label = computed(() => {
  const kind = props.response.turn_kind ?? 'reply';
  const map: Record<string, string> = {
    reply: '答复',
    initial_plan: '初步方案',
    plan_update: '更新方案',
    followup_answer: '追问答复',
    fact_collection: '需要补充事实',
    unverified_guidance: '一般处理思路',
    emergency_guidance: '优先确保安全',
    new_case: '新的咨询事项',
  };
  return map[kind] ?? '答复';
});

const actualModelBadge = computed(() => {
  const usage = props.response.usage;
  if (!usage) return '';
  if (
    usage.provider === 'custom' &&
    Number.isFinite(usage.total_tokens) &&
    (usage.total_tokens ?? 0) > 0
  ) {
    const model = (usage.model || '').trim();
    if (model === 'xingchen-agi/xing4.0-29b-a4b:free') return '星辰4.0/免费';
    if (model === 'recursive/flint-v1.0:free') return 'Flint/免费';
    if (model === 'nvidia/nemotron-3.5-super-vl:free') return 'Nemotron/免费';
    if (model === 'deepseek-flash') return 'DeepSeek (自有)';
    if (model === 'qwen3.8-max') return 'Qwen3.8-Max (自有)';
    if (model === 'qwen3.8-27b') return 'Qwen3.8-27B (自有)';
    if (model === 'gpt-6.1-sol') return 'GPT-6.1 / 自有';
    return model ? `自有: ${model.length > 12 ? model.slice(0, 10) + '…' : model}` : '自有API';
  }
  if (
    (usage.provider === 'qwen' ||
      usage.provider === 'zhipu' ||
      usage.provider === 'qwen_flash' ||
      usage.provider === 'qwen_glm' ||
      usage.provider === 'qwen_kimi') &&
    Number.isFinite(usage.total_tokens) &&
    (usage.total_tokens ?? 0) > 0
  ) {
    const rawModel = (usage.model || '').trim();
    const lowerModel = rawModel.toLowerCase();
    if (lowerModel === 'qwen3.8-max') {
      return 'Qwen3.8-Max';
    }
    if (lowerModel === 'qwen3.8-27b') {
      return 'Qwen3.8-27B';
    }
    if (rawModel) {
      return rawModel;
    }
    return '';
  }
  return '';
});

const actualModelTitle = computed(() => {
  const usage = props.response.usage;
  if (
    usage?.provider === 'custom' &&
    Number.isFinite(usage.total_tokens) &&
    (usage.total_tokens ?? 0) > 0
  ) {
    return `实际调用自有模型: ${usage.model || '自定义模型'}`;
  }
  if (
    (usage?.provider === 'qwen' ||
      usage?.provider === 'zhipu' ||
      usage?.provider === 'qwen_flash' ||
      usage?.provider === 'qwen_glm' ||
      usage?.provider === 'qwen_kimi') &&
    Number.isFinite(usage.total_tokens) &&
    (usage.total_tokens ?? 0) > 0
  ) {
    const rawModel = (usage.model || '').trim();
    return rawModel ? `实际调用平台模型: ${rawModel}` : '实际调用平台模型';
  }
  return '';
});

const KNOWN_PROVIDER_ERROR_CODES = new Set([
  'provider_rate_limited',
  'provider_rejected',
  'provider_timeout',
  'provider_unavailable',
  'provider_busy',
  'provider_invalid_output',
  'provider_configuration',
  'provider_network',
]);

const PROVIDER_ERROR_REASONS: Record<string, string> = {
  provider_rate_limited: '模型服务触发请求限流',
  provider_rejected: '模型服务认证或访问被拒绝',
  provider_timeout: '模型服务请求超时',
  provider_unavailable: '模型服务暂时不可用',
  provider_busy: '模型服务当前繁忙',
  provider_invalid_output: '模型服务返回内容未通过校验',
  provider_configuration: '模型服务配置或端点不正确',
  provider_network: '模型服务网络连接异常',
};

const PROVIDER_HUMAN_MESSAGES: Record<string, string> = {
  provider_invalid_output: 'AI返回内容未通过检查，本轮暂展示本地整理的参考内容。',
  provider_timeout: '模型服务请求超时，请稍后手动重试。',
  provider_busy: '模型服务当前繁忙，请稍后手动重试。',
  provider_rate_limited: '模型服务触发请求限流，请稍后手动重试。',
  provider_unavailable: '模型服务暂时不可用，请稍后手动重试。',
  provider_network: '模型服务网络连接异常，请稍后手动重试。',
  provider_rejected: '模型服务认证或访问被拒绝，请前往模型设置核对权限、额度或配置。',
  provider_configuration: '模型服务配置或端点不正确，请前往模型设置核对配置、权限或额度。',
};

const safeErrorCode = computed(() => {
  const code = props.response.provider_error_code;
  return code && KNOWN_PROVIDER_ERROR_CODES.has(code) ? code : null;
});

const degradedNotice = computed(() => {
  if (safeErrorCode.value) {
    return PROVIDER_HUMAN_MESSAGES[safeErrorCode.value] ?? 'AI本轮未生成成功，本轮暂展示本地整理的参考内容。';
  }
  return 'AI本轮未生成成功，本轮暂展示本地整理的参考内容。';
});

const degradedDetail = computed(() => {
  if (safeErrorCode.value) {
    const reason = PROVIDER_ERROR_REASONS[safeErrorCode.value] || '服务异常';
    return `${reason} · ${safeErrorCode.value}`;
  }
  return '服务返回未归类异常';
});

const showRetryButton = computed(() => {
  return Boolean(props.canRegenerate && props.response.regeneration_available !== false);
});

function countMarkdownRenderedChars(content: string | null | undefined): number {
  if (!content) return 0;
  let total = 0;
  for (const block of parseSafeMarkdown(content)) {
    if (block.type === 'paragraph') {
      for (const token of block.inlines) {
        if (token.text) total += countCodePoints(token.text);
      }
    } else {
      for (const item of block.items) {
        for (const token of item.inlines) {
          if (token.text) total += countCodePoints(token.text);
        }
      }
    }
  }
  return total;
}

const directAnswerChars = computed(() => countMarkdownRenderedChars(guidance.value?.direct_answer));
const activeReplyText = computed(() => {
  if (plan.value && props.response.verdict) {
    return props.response.turn_kind === 'plan_update' ? (props.response.reply?.text ?? '') : '';
  }
  return props.response.reply?.text ?? '';
});
const replyTextChars = computed(() => countMarkdownRenderedChars(activeReplyText.value));
const summaryChars = computed(() => countCodePoints(summary.value));
const totalNarrativeChars = computed(() =>
  directAnswerChars.value + replyTextChars.value + summaryChars.value
);

const reveal = useProgressiveReveal({
  key: () => props.response.turn_id,
  enabled: () => Boolean(props.animateReveal && !isEmergency.value),
  totalChars: () => totalNarrativeChars.value,
  onComplete: () => emit('revealComplete'),
});

const directAnswerRevealChars = computed(() => reveal.revealedChars.value);
const replyTextRevealChars = computed(() => {
  const budget = reveal.revealedChars.value;
  if (budget === null) return null;
  return Math.max(0, budget - directAnswerChars.value);
});
const summaryRevealChars = computed(() => {
  const budget = reveal.revealedChars.value;
  if (budget === null) return null;
  return Math.max(0, budget - directAnswerChars.value - replyTextChars.value);
});
const summaryRevealSplit = computed(() =>
  splitTextByCodePoints(summary.value, summaryRevealChars.value)
);

const copyStatus = ref('');
async function copyLetter() {
  if (!exportReview.requireConfirmation()) return;
  const ok = await copyTextToClipboard(isAiConsultation(props.response) ? labelAiText(letter.value) : letter.value);
  copyStatus.value = ok ? '已复制正文。发送前请再次核对。' : '无法复制，请手动选择下方文字。';
}
</script>

<template>
  <article
    class="live-response message assistant-message"
    :class="{ 'live-emergency': isEmergency }"
    :data-turn-kind="response.turn_kind"
    :data-status="response.status"
    :data-reveal-state="reveal.state.value"
    aria-label="维权助手答复"
  >
    <!-- Header line with BrandMark & turn label -->
    <header class="live-response-header">
      <BrandMark size="xs" />
      <span class="live-assistant-name">维权助手</span>
      <span class="live-kind-badge">{{ label }}</span>
      <span v-if="actualModelBadge" class="live-kind-badge live-model-badge" :title="actualModelTitle">{{ actualModelBadge }}</span>
      <button
        v-if="reveal.isRevealing.value"
        type="button"
        class="live-reveal-skip-btn"
        aria-label="跳过逐字显现，直接显示全文"
        @click="reveal.skip()"
      >
        <SkipForward :size="13" aria-hidden="true" />
        <span>直接显示全文</span>
      </button>
    </header>

    <!-- Consolidated Generation Disclosure (Preserving accurate disclosure while merging workflow hint) -->
    <GenerationDisclosure :response="response" :coverage-notice="response.coverage?.notice" />

    <!-- Degraded notice banner (clean card with icon, details & retry button) -->
    <div
      v-if="response.degraded"
      class="live-degraded"
      role="status"
      :data-provider-error-code="safeErrorCode || undefined"
    >
      <div class="live-degraded-main">
        <div class="live-degraded-body">
          <FileClock :size="16" class="live-degraded-icon" aria-hidden="true" />
          <p class="live-degraded-text">{{ degradedNotice }}</p>
        </div>
        <details class="live-degraded-details">
          <summary class="live-degraded-summary">查看错误详情</summary>
          <div class="live-degraded-detail-content">
            <p class="live-degraded-detail-text">{{ degradedDetail }}</p>
          </div>
        </details>
      </div>
      <button
        v-if="showRetryButton"
        type="button"
        class="live-button live-button-sm live-degraded-btn"
        :disabled="busy"
        @click="emit('regenerate')"
      >
        <RefreshCw :size="13" class="live-btn-icon" aria-hidden="true" />
        重新生成本轮回复
      </button>
      <p v-else class="live-muted live-degraded-hint">可以在下方补充问题继续咨询；当前内容仅供整理参考。</p>
    </div>

    <!-- Case 1: Plan with verdict (Initial Plan or Plan Update) -->
    <template v-if="plan && response.verdict">
      <SafeMarkdownText v-if="guidance?.direct_answer" :content="guidance.direct_answer" :reveal-chars="directAnswerRevealChars" class="live-direct-text" />
      <SafeMarkdownText v-if="response.reply?.text && response.turn_kind === 'plan_update'" :content="response.reply.text" :reveal-chars="replyTextRevealChars" class="live-direct-text" />

      <PlanDocument
        :turn-id="response.turn_id"
        :turn-kind="response.turn_kind || undefined"
        :is-update="response.turn_kind === 'plan_update'"
        :verdict="response.verdict"
        :summary="plan.summary"
        :summary-reveal-chars="summaryRevealChars"
        :time-limit="plan.time_limit"
        :evidence="evidence"
        :actions="actions"
        :communication-guide="guide"
        :source-facts="sourceFacts"
        :citations="response.citations"
        :limitations="limitations"
      />

      <div
        v-if="canSyncWorkbench && (evidence.length > 0 || Boolean(plan?.time_limit?.deadline))"
        class="live-sync-workbench-bar"
      >
        <button
          type="button"
          class="live-button live-button-sm sync-workbench-btn"
          :disabled="busy || syncingWorkbench"
          @click="emit('syncWorkbench')"
        >
          <Loader2 v-if="syncingWorkbench" :size="13" class="sync-btn-spinner" aria-hidden="true" />
          <Briefcase v-else :size="13" aria-hidden="true" />
          <span>{{ syncingWorkbench ? '正在同步…' : '同步至办理工作台' }}</span>
        </button>
        <span v-if="syncStatusMessage" class="sync-status-ok" role="status">
          <CheckCircle2 :size="13" aria-hidden="true" />
          <span>{{ syncStatusMessage }}</span>
        </span>
        <span v-else-if="syncErrorMessage" class="sync-status-err" role="alert">
          <AlertCircle :size="13" aria-hidden="true" />
          <span>{{ syncErrorMessage }}</span>
        </span>
        <span v-else class="sync-status-hint">
          一键将方案中的证据清单与法定期限同步到案件工作台（自动去重）
        </span>
      </div>

      <section v-if="letter && !guide" class="live-document-section live-letter">
        <header class="live-section-heading">
          <h3>核对后发送的文字</h3>
          <button type="button" class="live-text-button" @click="copyLetter">复制正文</button>
        </header>
        <p class="live-plain live-letter-text">{{ letter }}</p>
        <DocumentExportReview mode="communication" title="沟通文字" :body="letter" :source-text="sourceFacts" :checks="exportReview.checks" :requested="exportReview.requested.value" :message="exportReview.message.value" @change="exportReview.setCheck" />
        <p v-if="copyStatus" role="status" class="live-copy-status">{{ copyStatus }}</p>
      </section>
    </template>

    <!-- Case 2: Emergency Guidance Turn -->
    <template v-else-if="isEmergency">
      <!-- Verdict header if present -->
      <header v-if="response.verdict && displayVerdictLabel" class="live-verdict">
        <h2>{{ displayVerdictLabel }}</h2>
        <p v-if="response.verdict?.key_point && response.verdict.key_point !== displayVerdictLabel" class="live-plain">{{ response.verdict.key_point }}</p>
      </header>

      <p v-if="summary" class="live-plain live-summary">{{ summary }}</p>

      <!-- Prominent Emergency Alert Card: First Action & Immediate Steps Prioritized -->
      <div class="live-emergency-alert" role="alert">
        <div class="emergency-alert-header">
          <strong class="emergency-headline">{{ emergencyConfig.title }}</strong>
        </div>

        <p class="live-plain emergency-core-action">{{ emergencyLead }}</p>

        <div v-if="emergencyConfig.phone" class="emergency-call-wrap">
          <a :href="`tel:${emergencyConfig.phone}`" class="emergency-call-btn">
            <Phone :size="16" aria-hidden="true" />
            <span>{{ emergencyConfig.buttonText }}</span>
          </a>
        </div>

        <div v-if="actions.length" class="emergency-actions-box">
          <ol class="emergency-action-list">
            <li v-for="(act, idx) in actions" :key="idx" class="emergency-action-item">
              {{ act }}
            </li>
          </ol>
        </div>
      </div>

      <SafeMarkdownText v-if="response.reply?.text" :content="response.reply.text" class="live-direct-text" />

      <!-- Subsequent materials folded into a clearly named details element (default closed) -->
      <details v-if="hasEmergencyFollowup" class="live-emergency-followup">
        <summary class="emergency-summary-btn">安全之后再处理：证据、沟通函与法律说明</summary>
        <div class="emergency-details-body">
          <section v-if="evidence.length" class="live-document-section">
            <EvidenceChecklist :evidence-list="evidence" section-number="一" />
          </section>

          <section v-if="letter" class="live-document-section live-letter">
            <header class="live-section-heading">
              <h3>核对后发送的文字</h3>
              <button type="button" class="live-text-button" @click="copyLetter">复制正文</button>
            </header>
            <p class="live-plain live-letter-text">{{ letter }}</p>
            <DocumentExportReview mode="communication" title="沟通文字" :body="letter" :source-text="sourceFacts" :required-before-send="guide?.required_before_send" :checks="exportReview.checks" :requested="exportReview.requested.value" :message="exportReview.message.value" @change="exportReview.setCheck" />
            <p v-if="copyStatus" role="status" class="live-copy-status">{{ copyStatus }}</p>
            <details v-if="guide" class="live-letter-guide">
              <summary>发送说明</summary>
              <dl class="live-facts">
                <dt>发给</dt><dd>{{ guide.recipient }}</dd>
                <dt>渠道</dt><dd>{{ guide.channels.join('、') }}</dd>
                <dt>时机</dt><dd>{{ guide.when_to_send }}</dd>
                <dt>目的</dt><dd>{{ guide.objective }}</dd>
              </dl>
            </details>
            <details v-if="guide">
              <summary>发送后与下一步</summary>
              <ul>
                <li v-for="(item, index) in guide.after_sending" :key="`after-${index}`">{{ item }}</li>
                <li v-for="(item, index) in guide.escalation" :key="`next-${index}`">{{ item }}</li>
              </ul>
            </details>
          </section>

          <section v-if="response.citations?.length" class="live-document-section">
            <CitationList
              :citations="response.citations"
              :section-number="evidence.length && letter ? '三' : (evidence.length || letter ? '二' : '一')"
            />
          </section>

          <section v-if="limitations.length" class="live-limitations">
            <h3>使用前请留意</h3>
            <ul><li v-for="(item, index) in limitations" :key="index">{{ item }}</li></ul>
          </section>
        </div>
      </details>
    </template>

    <!-- Case 3: Other Guidance / Fallback turns (unverified_guidance, fact_collection, etc.) -->
    <template v-else>
      <!-- Verdict header if present without full plan -->
      <header v-if="response.verdict && displayVerdictLabel" class="live-verdict">
        <h2>{{ displayVerdictLabel }}</h2>
        <p v-if="response.verdict?.key_point && response.verdict.key_point !== displayVerdictLabel" class="live-plain">{{ response.verdict.key_point }}</p>
      </header>

      <p v-if="summary" class="live-plain live-summary">
        <template v-if="summaryRevealSplit">
          <span class="reveal-visible">{{ summaryRevealSplit.visible }}</span><span v-if="summaryRevealSplit.pending" class="reveal-pending" aria-hidden="true">{{ summaryRevealSplit.pending }}</span>
        </template>
        <template v-else>{{ summary }}</template>
      </p>

      <SafeMarkdownText v-if="guidance?.direct_answer" :content="guidance.direct_answer" :reveal-chars="directAnswerRevealChars" class="live-direct-text" />
      <SafeMarkdownText v-if="response.reply?.text" :content="response.reply.text" :reveal-chars="replyTextRevealChars" class="live-direct-text" />

      <section v-if="plan?.time_limit" class="live-document-section">
        <TimeLimitCard :time-limit="plan.time_limit" />
      </section>

      <section v-if="evidence.length" class="live-document-section">
        <EvidenceChecklist :evidence-list="evidence" section-number="一" />
      </section>

      <section v-if="actions.length" class="live-document-section">
        <ActionSteps :actions="actions" :section-number="evidence.length ? '二' : '一'" />
      </section>

      <section v-if="letter" class="live-document-section live-letter">
        <header class="live-section-heading">
          <h3>核对后发送的文字</h3>
          <button type="button" class="live-text-button" @click="copyLetter">复制正文</button>
        </header>
        <p class="live-plain live-letter-text">{{ letter }}</p>
        <DocumentExportReview mode="communication" title="沟通文字" :body="letter" :source-text="sourceFacts" :required-before-send="guide?.required_before_send" :checks="exportReview.checks" :requested="exportReview.requested.value" :message="exportReview.message.value" @change="exportReview.setCheck" />
        <p v-if="copyStatus" role="status" class="live-copy-status">{{ copyStatus }}</p>
        <details v-if="guide" class="live-letter-guide">
          <summary>发送说明</summary>
          <dl class="live-facts">
            <dt>发给</dt><dd>{{ guide.recipient }}</dd>
            <dt>渠道</dt><dd>{{ guide.channels.join('、') }}</dd>
            <dt>时机</dt><dd>{{ guide.when_to_send }}</dd>
            <dt>目的</dt><dd>{{ guide.objective }}</dd>
          </dl>
        </details>
        <details v-if="guide">
          <summary>发送后与下一步</summary>
          <ul>
            <li v-for="(item, index) in guide.after_sending" :key="`after-${index}`">{{ item }}</li>
            <li v-for="(item, index) in guide.escalation" :key="`next-${index}`">{{ item }}</li>
          </ul>
        </details>
      </section>

      <section v-if="response.citations?.length" class="live-document-section">
        <CitationList
          :citations="response.citations"
          :section-number="[evidence.length > 0, actions.length > 0, Boolean(letter)].filter(Boolean).length === 3 ? '四' : [evidence.length > 0, actions.length > 0, Boolean(letter)].filter(Boolean).length === 2 ? '三' : [evidence.length > 0, actions.length > 0, Boolean(letter)].filter(Boolean).length === 1 ? '二' : '一'"
        />
      </section>
    </template>

    <!-- Questions Block (for fact_collection, followup, or emergency next_question) -->
    <!-- 待答问题已在输入框上方完整列出，这里只留一句指引，避免同屏重复 -->
    <p v-if="questions.length && questionsInDock && !answered" class="live-plain live-questions-pointer">
      还需确认 {{ questions.length }} 项事实，已列在输入框上方，可以直接点选或输入回答。
    </p>
    <section v-else-if="questions.length" class="live-questions" :class="{ 'is-answered': answered }">
      <div class="live-question-header">
        <span class="live-question-tag">{{ answered ? '此前追问 · 已补充回复' : '还需确认的事实' }}</span>
      </div>
      <ol class="live-question-list">
        <li v-for="(question, index) in questions" :key="index">{{ question }}</li>
      </ol>
      <div v-if="answered" class="live-answered-actions">
        <button
          type="button"
          class="live-jump-latest-btn"
          aria-label="跳至最新答复"
          @click="emit('jumpLatest')"
        >
          跳至最新答复 ↓
        </button>
      </div>
      <p v-else class="live-question-hint">可以直接在下方的输入框回答，不确定可以写“不清楚”。</p>
    </section>

    <!-- New Case suggestion button -->
    <button v-if="response.reply?.new_case" type="button" class="live-button live-new-case-btn" :disabled="busy" @click="emit('newCase')">
      {{ response.reply.new_case.label ? `另开咨询：${response.reply.new_case.label}` : '另开一条新咨询' }}
    </button>

    <!-- Limitations note (only shown outside for non-emergency non-plan turns) -->
    <section v-if="limitations.length && !(plan && response.verdict) && !isEmergency" class="live-limitations">
      <h3>使用前请留意</h3>
      <ul><li v-for="(item, index) in limitations" :key="index">{{ item }}</li></ul>
    </section>

    <details v-if="plan?.evidence_request_text" class="live-collapsible-detail">
      <summary>需要补充材料时可参考的文字</summary>
      <p class="live-plain">{{ plan.evidence_request_text }}</p>
    </details>

    <details v-if="plan?.jurisdiction?.notices?.length" class="live-collapsible-detail">
      <summary>地区适用提示</summary>
      <p v-for="(notice, index) in plan.jurisdiction.notices" :key="index">{{ notice }}</p>
    </details>

    <details v-if="response.attachments?.length" class="live-bound-materials">
      <summary>本轮使用的材料 · {{ response.attachments.length }} 份</summary>
      <AttachmentReview v-for="attachment in response.attachments" :key="attachment.id" :attachment="attachment" />
    </details>
  </article>
</template>
