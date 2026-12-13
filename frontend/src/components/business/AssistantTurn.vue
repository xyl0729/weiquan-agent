<script setup lang="ts">
import { isAiConsultation } from '@/utils/aiLabeling';
import { computed, useId } from "vue";
import type { ConsultResponse } from "@/api/types";
import BrandMark from "@/components/common/BrandMark.vue";
import QuestionPrompt from "@/components/business/QuestionPrompt.vue";
import DegradedBanner from "@/components/business/DegradedBanner.vue";
import ProgressSteps from "@/components/business/ProgressSteps.vue";
import PlanDocument from "@/components/business/PlanDocument.vue";
import EvidenceChecklist from "@/components/business/EvidenceChecklist.vue";
import LetterCard from "@/components/business/LetterCard.vue";
import LimitationsNote from "@/components/business/LimitationsNote.vue";
import SafeMarkdownText from "@/components/common/SafeMarkdownText.vue";
import { formatLegalRef } from "@/utils/format";
import { Phone, Info } from "lucide-vue-next";

interface Props {
  response: ConsultResponse;
  variant?: string;
  isAnswered?: boolean;
  hideLogo?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  variant: "",
  isAnswered: false,
  hideLogo: false,
});

const fallbackTurnId = useId();
const turnId = computed(() => {
  return props.response.turn_id || fallbackTurnId;
});

const turnKindLabel = computed(() => {
  switch (props.response.turn_kind) {
    case "initial_plan":
      return "初步方案";
    case "plan_update":
      return "更新方案";
    case "fact_collection":
      return "追问事实";
    case "followup_answer":
      return "追问答复";
    case "unverified_guidance":
      return "一般建议";
    case "emergency_guidance":
      return "紧急避险";
    default:
      return "答复";
  }
});

// Emergency hazard configuration
const emergencyConfig = computed(() => {
  const flags = props.response.coverage?.risk_flags || [];

  if (flags.includes("urgent_medical")) {
    return {
      title: "先就医",
      phone: "120",
      buttonText: "拨打 120",
      description: "人身安全与健康第一。请先前往医院就医并保留诊断证明、病历和医药费发票。",
    };
  }

  if (flags.includes("fraud_loss")) {
    return {
      title: "先止损",
      phone: "110",
      buttonText: "拨打 110",
      description: "请立即拨打 110 报警，同时联系银行或支付平台冻结账户、申请紧急止付。",
    };
  }

  if (flags.includes("evidence_loss")) {
    return {
      title: "先保住证据",
      phone: null,
      buttonText: null,
      description: "请尽快截屏、录音、备份电子合同与聊天记录，防止对方撤回或销毁凭证。",
    };
  }

  // immediate_danger / suspected_crime / minor_harm / default
  return {
    title: "先确保人身安全",
    phone: "110",
    buttonText: "拨打 110",
    description: "如果对方还在附近，或你感到危险，请立即报警。不要开门，不要单独对峙。",
  };
});

const handleScrollToCitation = (ref: string) => {
  const el = document.querySelector(`details[data-cite-ref="${ref}"]`);
  if (el) {
    (el as HTMLDetailsElement).open = true;
    el.scrollIntoView({ behavior: "smooth" });
  }
};
</script>

<template>
  <article
    class="assistant-turn message assistant-message"
    :data-status="response.status"
    :data-turn-kind="response.turn_kind || undefined"
    role="region"
    aria-label="维权助手回复"
  >
    <!-- Turn Header (Plain text, no badges, BrandMark xs on first turn) -->
    <header class="turn-header-line">
      <div class="turn-title-wrap">
        <BrandMark v-if="!hideLogo" size="xs" />
        <span class="assistant-name">维权助手</span>
        <span class="turn-kind-suffix">· {{ turnKindLabel }}</span>
      </div>
    </header>

    <div class="turn-body-content">
      <!-- 1. Progress Generation Simulation Variant -->
      <ProgressSteps v-if="variant === 'progress'" />

      <!-- 2. Emergency Guidance Turn -->
      <div
        v-else-if="response.turn_kind === 'emergency_guidance'"
        class="turn-emergency-layout"
      >
        <!-- Top Prominent Red Alert Card -->
        <div class="emergency-red-card" role="alert">
          <h3 class="emergency-headline">{{ emergencyConfig.title }}</h3>
          <p class="emergency-desc-text">{{ emergencyConfig.description }}</p>

          <a
            v-if="emergencyConfig.phone"
            :href="`tel:${emergencyConfig.phone}`"
            class="emergency-call-btn"
          >
            <Phone :size="16" />
            <span>{{ emergencyConfig.buttonText }}</span>
          </a>

          <!-- Emergency Action Items -->
          <ol
            v-if="response.guidance?.actions && response.guidance.actions.length > 0"
            class="emergency-action-list"
          >
            <li
              v-for="(act, idx) in response.guidance.actions"
              :key="idx"
              class="emergency-action-item"
            >
              {{ act }}
            </li>
          </ol>
        </div>

        <!-- Collapsible Details: Evidence and Communication after safety secured -->
        <details
          v-if="response.guidance?.evidence_now?.length || response.guidance?.communication_guide"
          class="emergency-followup-details"
        >
          <summary class="emergency-summary-btn">
            安全之后再处理：证据和沟通
          </summary>

          <div class="emergency-details-body">
            <EvidenceChecklist
              v-if="response.guidance?.evidence_now && response.guidance.evidence_now.length > 0"
              :evidence-list="response.guidance.evidence_now"
              section-number="一"
            />

            <div
              v-if="response.guidance?.communication_guide"
              class="emergency-divider"
            ></div>

            <LetterCard
              v-if="response.guidance?.communication_guide"
              :guide="response.guidance.communication_guide"
              :ai-generated="isAiConsultation(response)"
              section-number="二"
            />

            <LimitationsNote
              v-if="response.guidance?.limitations && response.guidance.limitations.length > 0"
              :limitations="response.guidance.limitations"
              class="emergency-limitations"
            />
          </div>
        </details>
      </div>

      <!-- 3. Fact Collection Turn -->
      <div
        v-else-if="response.turn_kind === 'fact_collection'"
        class="turn-plain-layout"
      >
        <!-- Unboxed plain text -->
        <SafeMarkdownText
          v-if="response.reply?.text"
          class="assistant-unboxed-text"
          :content="response.reply.text"
        />

        <!-- QuestionPrompt with isAnswered wiring -->
        <QuestionPrompt
          v-if="response.questions && response.questions.length > 0 && response.questions[0]"
          :question="response.questions[0]"
          :is-answered="isAnswered"
        />

        <!-- Suggested Actions List (ordinary bullet list) -->
        <div
          v-if="response.reply?.suggested_actions && response.reply.suggested_actions.length > 0"
          class="fact-suggested-wrap"
        >
          <p class="suggested-caption">你也可以先准备：</p>
          <ul class="suggested-bullet-list">
            <li
              v-for="(act, idx) in response.reply.suggested_actions"
              :key="idx"
            >
              {{ act }}
            </li>
          </ul>
        </div>

        <!-- Limitations footnote -->
        <LimitationsNote
          v-if="response.limitations && response.limitations.length > 0"
          :limitations="response.limitations"
          class="standalone-limitations"
        />
      </div>

      <!-- 4. Followup Answer Turn -->
      <div
        v-else-if="response.turn_kind === 'followup_answer'"
        class="turn-plain-layout"
      >
        <!-- Unboxed plain text -->
        <SafeMarkdownText
          v-if="response.reply?.text"
          class="assistant-unboxed-text"
          :content="response.reply.text"
        />

        <!-- Clickable Citation Chips (scrolls to existing citation on page) -->
        <div
          v-if="response.reply?.citation_refs && response.reply.citation_refs.length > 0"
          class="citation-chips-row"
        >
          <span class="chips-label">依据</span>
          <div class="chips-list">
            <button
              v-for="cRef in response.reply.citation_refs"
              :key="cRef"
              type="button"
              class="legal-ref-chip"
              @click="handleScrollToCitation(cRef)"
            >
              {{ formatLegalRef(cRef) }}
            </button>
          </div>
        </div>

        <!-- Suggested actions: max 3 bullet items -->
        <div
          v-if="response.reply?.suggested_actions && response.reply.suggested_actions.length > 0"
          class="followup-suggested-wrap"
        >
          <ul class="suggested-bullet-list">
            <li
              v-for="(act, idx) in response.reply.suggested_actions.slice(0, 3)"
              :key="idx"
            >
              {{ act }}
            </li>
          </ul>
        </div>

        <!-- Limitations footnote -->
        <LimitationsNote
          v-if="response.limitations && response.limitations.length > 0"
          :limitations="response.limitations"
          class="standalone-limitations"
        />
      </div>

      <!-- 5. Unverified Guidance Turn -->
      <div
        v-else-if="response.turn_kind === 'unverified_guidance'"
        class="turn-guidance-layout"
      >
        <!-- 1-line Info intro text (no box) -->
        <div class="guidance-intro-line">
          <Info :size="14" class="info-icon" />
          <span>这类纠纷还没有经过核验的专门方案，以下是一般处理思路，不对你的具体情况下结论。</span>
        </div>

        <!-- Direct answer plain text (unboxed) -->
        <SafeMarkdownText
          v-if="response.guidance?.direct_answer"
          class="assistant-unboxed-text"
          :content="response.guidance.direct_answer"
        />

        <!-- Question prompt for next_question with isAnswered wiring -->
        <QuestionPrompt
          v-if="response.guidance?.next_question"
          :question="response.guidance.next_question"
          :is-answered="isAnswered"
        />

        <!-- Guidance PlanDocument (no verdict header) -->
        <PlanDocument
          :turn-id="turnId"
          turn-kind="unverified_guidance"
          :evidence="response.guidance?.evidence_now"
          :actions="response.guidance?.actions"
          :communication-guide="response.guidance?.communication_guide"
          :ai-generated="isAiConsultation(response)"
          :citations="response.citations"
          :limitations="response.guidance?.limitations || response.limitations"
        />
      </div>

      <!-- 6. Initial Plan & Plan Update (Standard Plan Document) -->
      <div v-else class="turn-plan-layout">
        <!-- Degraded notice banner (placed ABOVE PlanDocument container) -->
        <DegradedBanner v-if="response.degraded" />

        <!-- Complete Dossier Plan Document -->
        <PlanDocument
          :turn-id="turnId"
          :turn-kind="response.turn_kind || undefined"
          :is-update="response.turn_kind === 'plan_update'"
          :verdict="response.verdict"
          :summary="response.plan?.summary"
          :time-limit="response.plan?.time_limit"
          :evidence="response.plan?.evidence_now"
          :actions="response.plan?.actions"
          :communication-guide="response.plan?.communication_guide"
          :ai-generated="isAiConsultation(response)"
          :citations="response.citations"
          :limitations="response.plan?.limitations || response.limitations"
        />
      </div>
    </div>
  </article>
</template>

<style scoped>
.assistant-turn {
  margin-bottom: var(--space-6);
  width: 100%;
}

.turn-header-line {
  display: flex;
  align-items: center;
  margin-bottom: var(--space-3);
  padding: 0 var(--space-1);
}

.turn-title-wrap {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}

.assistant-name {
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--ink-900);
}

.turn-kind-suffix {
  font-size: var(--text-base);
  color: var(--gray-600);
}

.turn-body-content {
  display: flex;
  flex-direction: column;
}

/* Unboxed plain text */
.assistant-unboxed-text {
  font-size: var(--text-body);
  color: var(--color-text);
  line-height: var(--leading-body);
  margin: 0 0 var(--space-3) 0;
}

/* Standalone Limitations footnote */
.standalone-limitations {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
}

/* Fact collection suggested actions */
.fact-suggested-wrap,
.followup-suggested-wrap {
  margin-top: var(--space-3);
}

.suggested-caption {
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  color: var(--gray-800);
  margin-bottom: var(--space-1);
}

.suggested-bullet-list {
  margin: 0;
  padding-left: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  list-style: disc;
}

.suggested-bullet-list li {
  font-size: var(--text-base);
  color: var(--color-text);
  line-height: var(--leading-normal);
}

/* Citation chips in followup turn */
.citation-chips-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
  flex-wrap: wrap;
}

.chips-label {
  font-size: var(--text-xs);
  color: var(--gray-700);
  font-weight: var(--weight-medium);
}

.chips-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.legal-ref-chip {
  background-color: var(--ink-50);
  border: 1px solid var(--ink-200);
  border-radius: var(--radius-sm);
  color: var(--ink-800);
  font-size: var(--text-xs);
  padding: 3px var(--space-2);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
  line-height: 1.2;
}

.legal-ref-chip:hover {
  background-color: var(--ink-100);
  border-color: var(--ink-500);
}

/* Unverified guidance layout */
.guidance-intro-line {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  color: var(--gray-700);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  margin-bottom: var(--space-3);
}

.info-icon {
  flex-shrink: 0;
  color: var(--color-info);
  transform: translateY(2px);
}

/* Emergency layout */
.emergency-red-card {
  background-color: var(--color-status-escalate-soft);
  border: 1px solid var(--color-status-escalate-border);
  border-radius: var(--radius-md);
  padding: var(--space-5);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.emergency-headline {
  margin: 0;
  font-size: 22px;
  font-weight: var(--weight-bold);
  color: var(--color-status-escalate);
  letter-spacing: -0.01em;
}

.emergency-desc-text {
  margin: 0;
  font-size: var(--text-body);
  color: var(--ink-950);
  line-height: var(--leading-normal);
}

.emergency-call-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  height: 44px;
  background-color: var(--color-status-escalate);
  color: var(--color-on-danger);
  border-radius: var(--radius-sm);
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
  text-decoration: none;
  width: 100%;
  max-width: 280px;
  transition: opacity var(--duration-fast) var(--ease-standard);
}

.emergency-call-btn:hover {
  opacity: 0.9;
}

.emergency-action-list {
  margin: 0;
  padding-left: var(--space-5);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.emergency-action-item {
  font-size: var(--text-base);
  color: var(--ink-950);
  line-height: var(--leading-normal);
}

.emergency-followup-details {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-4);
}

.emergency-summary-btn {
  font-size: var(--text-base);
  font-weight: var(--weight-bold);
  color: var(--ink-700);
  cursor: pointer;
  user-select: none;
}

.emergency-details-body {
  padding-top: var(--space-4);
  margin-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.emergency-divider {
  height: 1px;
  background-color: var(--color-divider);
}

.emergency-limitations {
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
}
</style>
