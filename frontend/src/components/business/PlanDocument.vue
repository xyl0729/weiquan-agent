<script setup lang="ts">
import { computed } from "vue";
import type { Verdict, TimeLimit, CommunicationGuide, Citation } from "@/api/types";
import EvidenceChecklist from "@/components/business/EvidenceChecklist.vue";
import ActionSteps from "@/components/business/ActionSteps.vue";
import LetterCard from "@/components/business/LetterCard.vue";
import CitationList from "@/components/business/CitationList.vue";
import LimitationsNote from "@/components/business/LimitationsNote.vue";
import TimeLimitCard from "@/components/business/TimeLimitCard.vue";
import { deduplicatePlanSummary } from "@/utils/format";
import { resolveVerdictLabel } from "@/utils/labels";
import { splitTextByCodePoints } from "@/composables/useProgressiveReveal";

interface Props {
  turnId: string;
  turnKind?: string;
  isUpdate?: boolean;
  verdict?: Verdict | null;
  summary?: string;
  summaryRevealChars?: number | null;
  timeLimit?: TimeLimit | null;
  evidence?: string[];
  actions?: string[];
  communicationGuide?: CommunicationGuide | null;
  sourceFacts?: string;
  aiGenerated?: boolean;
  citations?: Citation[];
  limitations?: string[];
}

const props = withDefaults(defineProps<Props>(), {
  turnKind: "initial_plan",
  isUpdate: false,
  verdict: null,
  summary: "",
  summaryRevealChars: null,
  timeLimit: undefined,
  evidence: () => [],
  actions: () => [],
  communicationGuide: null,
  sourceFacts: "",
  citations: () => [],
  limitations: () => [],
});

const displayVerdictLabel = computed(() => resolveVerdictLabel(props.verdict));

const cleanSummary = computed(() => {
  return deduplicatePlanSummary(props.summary, props.verdict);
});

const summaryRevealSplit = computed(() =>
  splitTextByCodePoints(cleanSummary.value, props.summaryRevealChars)
);

const dossierStatus = computed(() => {
  const s = props.verdict?.status;
  if (s === "escalate") return "escalate";
  if (s === "need_more_facts") return "need";
  if (s === "ready") return "ready";
  return "default";
});

const chineseNumerals = ["一", "二", "三", "四", "五"];

// Calculate section numbers dynamically so empty sections don't take a number
const sectionNumbers = computed(() => {
  const map: Record<string, string> = {
    evidence: "一",
    steps: "二",
    letter: "三",
    citations: "四",
  };
  let count = 0;

  if (props.evidence && props.evidence.length > 0) {
    map.evidence = chineseNumerals[count++] || "一";
  }
  if (props.actions && props.actions.length > 0) {
    map.steps = chineseNumerals[count++] || "二";
  }
  if (props.communicationGuide) {
    map.letter = chineseNumerals[count++] || "三";
  }
  if (props.citations && props.citations.length > 0) {
    map.citations = chineseNumerals[count++] || "四";
  }

  return map;
});

// Jump table of contents
interface TocItem {
  id: string;
  label: string;
}

const tocItems = computed<TocItem[]>(() => {
  const items: TocItem[] = [];

  if (props.evidence && props.evidence.length > 0) {
    items.push({
      id: `plan-${props.turnId}-evidence`,
      label: `证据 ${props.evidence.length} 项`,
    });
  }
  if (props.actions && props.actions.length > 0) {
    items.push({
      id: `plan-${props.turnId}-steps`,
      label: `处理步骤 ${props.actions.length} 步`,
    });
  }
  if (props.communicationGuide) {
    items.push({
      id: `plan-${props.turnId}-letter`,
      label: "核对后发送的文字",
    });
  }
  if (props.citations && props.citations.length > 0) {
    items.push({
      id: `plan-${props.turnId}-citations`,
      label: `法律依据 ${props.citations.length} 条`,
    });
  }

  return items;
});

const scrollToSection = (id: string) => {
  const target = document.getElementById(id);
  if (target) {
    target.scrollIntoView({ behavior: "smooth" });
  }
};

const handleSelectCitationRef = (ref: string) => {
  const root = document.getElementById(`plan-doc-${props.turnId}`) ?? document;
  const escaped = typeof CSS !== "undefined" && typeof CSS.escape === "function" ? CSS.escape(ref) : ref.replace(/"/g, '\\"');
  const el = root.querySelector(`details[data-cite-ref="${escaped}"]`) ?? document.querySelector(`details[data-cite-ref="${escaped}"]`);
  if (el) {
    (el as HTMLDetailsElement).open = true;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.remove("is-highlighted");
    void (el as HTMLElement).offsetWidth;
    el.classList.add("is-highlighted");
    setTimeout(() => el.classList.remove("is-highlighted"), 1600);
  }
};
</script>

<template>
  <article
    :id="`plan-doc-${turnId}`"
    class="plan-document-box"
    :data-verdict-status="dossierStatus"
    role="article"
    aria-label="维权方案书"
  >
    <!-- Escalate Warning Banner (only if status === 'escalate') -->
    <div
      v-if="verdict && verdict.status === 'escalate'"
      class="escalate-alert-banner"
      role="alert"
    >
      <p class="escalate-alert-text">
        这件事建议尽快交给专业人士处理。可以拨打
        <a href="tel:12348" class="escalate-hotline-link">12348</a>
        公共法律服务热线，或到当地法律援助中心咨询。
      </p>
    </div>

    <!-- 1. Verdict & Conclusion Header (only when verdict exists) -->
    <header v-if="verdict && displayVerdictLabel" class="plan-verdict-header">
      <div class="verdict-stage-row">
        <span class="verdict-stage-pill" :data-status="dossierStatus">
          {{ isUpdate ? "更新后的判断" : "初步判断" }}
        </span>
      </div>

      <h3 class="verdict-title">{{ displayVerdictLabel }}</h3>

      <p v-if="verdict.key_point && !cleanSummary.includes(verdict.key_point)" class="verdict-key-point">
        {{ verdict.key_point }}
      </p>

      <!-- Prominent Immediate First Step upfront -->
      <div v-if="actions && actions.length > 0" class="plan-first-step-bar">
        <span class="first-step-badge">建议第一步</span>
        <span class="first-step-text">{{ actions[0] }}</span>
      </div>

      <p v-if="cleanSummary" class="verdict-summary-text">
        <template v-if="summaryRevealSplit">
          <span class="reveal-visible">{{ summaryRevealSplit.visible }}</span><span v-if="summaryRevealSplit.pending" class="reveal-pending" aria-hidden="true">{{ summaryRevealSplit.pending }}</span>
        </template>
        <template v-else>{{ cleanSummary }}</template>
      </p>

      <!-- Interactive Anchor-Pill TOC -->
      <nav v-if="tocItems.length > 0" class="plan-toc-bar" aria-label="方案目录">
        <a
          v-for="item in tocItems"
          :key="item.id"
          :href="`#${item.id}`"
          class="toc-nav-link"
          @click.prevent="scrollToSection(item.id)"
        >
          {{ item.label }}
        </a>
      </nav>
    </header>

    <!-- Divider after verdict -->
    <div v-if="verdict && displayVerdictLabel" class="plan-divider" aria-hidden="true"></div>

    <!-- Time Limit Section -->
    <section
      v-if="timeLimit !== undefined"
      :id="`plan-${turnId}-timelimit`"
      class="plan-section-block"
    >
      <TimeLimitCard
        :time-limit="timeLimit"
        @select-ref="handleSelectCitationRef"
      />
    </section>

    <div
      v-if="timeLimit !== undefined && (evidence.length > 0 || actions.length > 0 || communicationGuide || citations.length > 0)"
      class="plan-divider"
      aria-hidden="true"
    ></div>

    <!-- Section: Evidence Checklist -->
    <section
      v-if="evidence && evidence.length > 0"
      :id="`plan-${turnId}-evidence`"
      class="plan-section-block"
    >
      <EvidenceChecklist
        :evidence-list="evidence"
        :section-number="sectionNumbers.evidence"
      />
    </section>

    <div
      v-if="evidence.length > 0 && (actions.length > 0 || communicationGuide || citations.length > 0)"
      class="plan-divider"
      aria-hidden="true"
    ></div>

    <!-- Section: Action Steps -->
    <section
      v-if="actions && actions.length > 0"
      :id="`plan-${turnId}-steps`"
      class="plan-section-block"
    >
      <ActionSteps
        :actions="actions"
        :section-number="sectionNumbers.steps"
      />
    </section>

    <div
      v-if="actions.length > 0 && (communicationGuide || citations.length > 0)"
      class="plan-divider"
      aria-hidden="true"
    ></div>

    <!-- Section: Letter Card -->
    <section
      v-if="communicationGuide"
      :id="`plan-${turnId}-letter`"
      class="plan-section-block"
    >
      <LetterCard
        :guide="communicationGuide"
        :source-text="sourceFacts"
        :ai-generated="aiGenerated"
        :section-number="sectionNumbers.letter"
      />
    </section>

    <div
      v-if="communicationGuide && citations.length > 0"
      class="plan-divider"
      aria-hidden="true"
    ></div>

    <!-- Section: Citation List -->
    <section
      v-if="citations && citations.length > 0"
      :id="`plan-${turnId}-citations`"
      class="plan-section-block"
    >
      <CitationList
        :citations="citations"
        :section-number="sectionNumbers.citations"
      />
    </section>

    <!-- Limitations Footnote Section -->
    <footer
      v-if="limitations && limitations.length > 0"
      class="plan-limitations-footer"
    >
      <LimitationsNote :limitations="limitations" />
    </footer>
  </article>
</template>

<style scoped>
.plan-document-box {
  position: relative;
  overflow: hidden;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 12px;
  padding: 22px 24px;
  box-shadow: var(--shadow-1);
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  width: 100%;
}

.plan-document-box::before {
  content: "";
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 3px;
  background-color: var(--color-primary);
}

.plan-document-box[data-verdict-status="ready"]::before {
  background-color: var(--color-status-ready);
}

.plan-document-box[data-verdict-status="need"]::before {
  background-color: var(--color-status-need);
}

.plan-document-box[data-verdict-status="escalate"]::before {
  background-color: var(--color-status-escalate);
}

.plan-section-block {
  scroll-margin-top: 72px;
}

.plan-divider {
  height: 1px;
  background-color: var(--color-divider);
  margin: 18px 0;
}

/* Escalate alert banner */
.escalate-alert-banner {
  background-color: var(--color-status-escalate-soft);
  border: 1px solid var(--color-status-escalate-border);
  border-radius: var(--radius-sm);
  padding: var(--space-3) var(--space-4);
  margin-bottom: var(--space-4);
}

.escalate-alert-text {
  margin: 0;
  font-size: var(--text-base);
  color: var(--color-status-escalate);
  line-height: var(--leading-normal);
}

.escalate-hotline-link {
  color: var(--color-status-escalate);
  font-weight: var(--weight-bold);
  text-decoration: underline;
}

/* Verdict header */
.plan-verdict-header {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  scroll-margin-top: 72px;
}

.verdict-stage-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.verdict-stage-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: 11px;
  font-weight: var(--weight-semibold);
  color: var(--color-primary);
  background-color: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  letter-spacing: 0.02em;
}

.verdict-stage-pill[data-status="ready"] {
  color: var(--color-status-ready);
  background-color: var(--color-status-ready-soft);
  border-color: var(--color-status-ready-border);
}

.verdict-stage-pill[data-status="need"] {
  color: var(--color-status-need);
  background-color: var(--color-status-need-soft);
  border-color: var(--color-status-need-border);
}

.verdict-stage-pill[data-status="escalate"] {
  color: var(--color-status-escalate);
  background-color: var(--color-status-escalate-soft);
  border-color: var(--color-status-escalate-border);
}

.verdict-title {
  margin: 0;
  font-size: 20px;
  font-weight: var(--weight-bold);
  color: var(--color-text-strong);
  letter-spacing: -0.01em;
  line-height: var(--leading-tight);
}

.verdict-key-point {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--color-text-regular);
  line-height: var(--leading-normal);
}

/* Prominent immediate first step callout */
.plan-first-step-bar {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 4px 0 4px;
  padding: 9px 13px;
  background-color: var(--brand-50);
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-sm);
}

.first-step-badge {
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
  color: var(--color-primary);
  white-space: nowrap;
}

.first-step-text {
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: var(--leading-normal);
}

.verdict-summary-text {
  margin: var(--space-1) 0 0 0;
  font-size: var(--text-body);
  color: var(--color-text);
  line-height: var(--leading-body);
  white-space: pre-line;
}

.reveal-pending {
  opacity: 0;
  pointer-events: none;
  user-select: none;
}

/* Interactive Anchor-Pill TOC */
.plan-toc-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px dashed var(--color-divider);
}

.toc-nav-link {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: var(--radius-full);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  text-decoration: none;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.toc-nav-link:hover {
  background-color: var(--color-primary-soft);
  border-color: var(--color-primary-border);
  color: var(--color-primary);
  text-decoration: none;
}

/* Limitations Footer */
.plan-limitations-footer {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
}

@media (max-width: 768px) {
  .plan-document-box {
    padding: 16px 16px;
    border-radius: var(--radius-lg);
  }

  .verdict-title {
    font-size: var(--text-lg);
  }
}
</style>
