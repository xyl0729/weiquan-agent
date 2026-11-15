<script setup lang="ts">
import { computed } from "vue";
import type { Verdict } from "@/api/types";
import BaseCard from "@/components/common/BaseCard.vue";
import BaseBadge from "@/components/common/BaseBadge.vue";
import { Scale } from "lucide-vue-next";
import { resolveVerdictLabel } from "@/utils/labels";

interface Props {
  verdict: Verdict;
  summary: string;
}

const props = defineProps<Props>();

const displayVerdictLabel = computed(() => resolveVerdictLabel(props.verdict));

const getStatusText = (status: Verdict["status"]) => {
  switch (status) {
    case "ready":
      return "方案已生成";
    case "need_more_facts":
      return "需补充事实";
    case "escalate":
      return "建议找专业人士";
    default:
      return "";
  }
};
</script>

<template>
  <BaseCard padding="lg" :status-border="verdict.status" class="verdict-card">
    <div class="verdict-header">
      <div v-if="getStatusText(verdict.status)" class="header-badge-row">
        <BaseBadge :variant="verdict.status" size="sm">
          {{ getStatusText(verdict.status) }}
        </BaseBadge>
      </div>

      <h3 v-if="displayVerdictLabel" class="verdict-title">
        {{ displayVerdictLabel }}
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
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.header-badge-row {
  display: flex;
  align-items: center;
}

.verdict-title {
  font-size: var(--text-xl);
  font-weight: var(--weight-bold);
  color: var(--color-text);
  margin: 0;
  line-height: var(--leading-tight);
}

.verdict-keypoint-box {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3);
  background-color: var(--color-surface-sunken);
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-3);
}

.keypoint-icon-box {
  color: var(--ink-600);
  margin-top: 2px;
  flex-shrink: 0;
}

.keypoint-text {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.verdict-summary {
  margin-top: var(--space-2);
}

.summary-text {
  margin: 0;
  font-size: var(--text-base);
  color: var(--color-text);
  line-height: var(--leading-relaxed);
}
</style>
