<script setup lang="ts">
import type { Verdict } from "@/api/types";
import BaseCard from "@/components/common/BaseCard.vue";
import BaseBadge from "@/components/common/BaseBadge.vue";
import { Scale } from "lucide-vue-next";

interface Props {
  verdict: Verdict;
  summary: string;
}

defineProps<Props>();

const getStatusText = (status: Verdict["status"]) => {
  switch (status) {
    case "ready":
      return "方案已就绪";
    case "need_more_facts":
      return "需补充事实";
    case "escalate":
      return "建议找专业人士";
    default:
      return "分析完毕";
  }
};
</script>

<template>
  <BaseCard padding="lg" :status-border="verdict.status" class="verdict-card">
    <div class="verdict-header">
      <div class="header-badge-row">
        <BaseBadge :variant="verdict.status" size="sm">
          {{ getStatusText(verdict.status) }}
        </BaseBadge>
      </div>

      <h3 class="verdict-title">
        {{ verdict.label }}
      </h3>
    </div>

    <div v-if="verdict.key_point" class="verdict-keypoint-box">
      <div class="keypoint-icon-box">
        <Scale :size="16" />
      </div>
      <p class="keypoint-text">{{ verdict.key_point }}</p>
    </div>

    <div class="verdict-summary">
      <p class="summary-text">{{ summary }}</p>
    </div>
  </BaseCard>
</template>

<style scoped>
.verdict-card {
  margin-bottom: var(--space-4);
}

.verdict-header {
  margin-bottom: var(--space-3);
}

.header-badge-row {
  margin-bottom: var(--space-2);
}

.verdict-title {
  font-size: var(--text-xl);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
  line-height: var(--leading-tight);
  letter-spacing: -0.01em;
}

.verdict-keypoint-box {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-3);
}

.keypoint-icon-box {
  color: var(--color-primary);
  margin-top: 2px;
  flex-shrink: 0;
}

.keypoint-text {
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--ink-800);
  line-height: var(--leading-normal);
}

.verdict-summary {
  color: var(--color-text);
}

.summary-text {
  font-size: var(--text-base);
  line-height: var(--leading-relaxed);
  white-space: pre-line;
}
</style>
