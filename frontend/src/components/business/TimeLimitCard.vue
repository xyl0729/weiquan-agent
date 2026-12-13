<script setup lang="ts">
import { computed } from "vue";
import type { TimeLimit } from "@/api/types";
import { formatLegalRef } from "@/utils/format";
import { resolveDeadlineVerb } from "@/utils/timeLimit";
import { CalendarClock } from "lucide-vue-next";

interface Props {
  timeLimit: TimeLimit | null;
}

const props = defineProps<Props>();

const emit = defineEmits<{
  (e: "select-ref", ref: string): void;
}>();

// Helper to format ISO date "2027-03-15" to Chinese "2027 年 3 月 15 日"
const formatChineseDate = (isoStr?: string | null) => {
  if (!isoStr) return "";
  const parts = isoStr.split("-");
  if (parts.length === 3 && parts[0] && parts[1] && parts[2]) {
    const year = parts[0];
    const month = parseInt(parts[1], 10);
    const day = parseInt(parts[2], 10);
    return `${year} 年 ${month} 月 ${day} 日`;
  }
  return isoStr;
};

const deadlineVerb = computed(() => resolveDeadlineVerb(props.timeLimit?.label));

const totalDays = computed(() => {
  const startStr = props.timeLimit?.start_date;
  const endStr = props.timeLimit?.deadline;
  if (!startStr || !endStr) return 365;
  const start = new Date(startStr).getTime();
  const end = new Date(endStr).getTime();
  const diffDays = Math.round((end - start) / (1000 * 60 * 60 * 24));
  return diffDays > 0 ? diffDays : 365;
});

const elapsedDays = computed(() => {
  if (!props.timeLimit || props.timeLimit.remaining_days == null) return 0;
  return Math.max(0, totalDays.value - props.timeLimit.remaining_days);
});

const elapsedSegments = computed(() => {
  if (!props.timeLimit || props.timeLimit.remaining_days == null) return 0;
  const ratio = Math.min(1, Math.max(0, elapsedDays.value / totalDays.value));
  return Math.round(ratio * 20);
});

const isWarning = computed(() => {
  if (!props.timeLimit) return false;
  return (
    props.timeLimit.status === "due_today" ||
    (props.timeLimit.remaining_days !== null && props.timeLimit.remaining_days <= 30)
  );
});

const isExpired = computed(() => {
  return props.timeLimit?.status === "expired";
});
</script>

<template>
  <div class="timelimit-wrap">
    <!-- Null state: clean 1 line -->
    <div v-if="!timeLimit" class="timelimit-null-row">
      <CalendarClock :size="14" class="null-clock-icon" aria-hidden="true" />
      <span class="null-clock-text">期限：暂无自动计算的法定期限</span>
    </div>

    <!-- Active / specified state -->
    <div
      v-else
      class="timelimit-active-block"
      :class="{
        'is-warning': isWarning && !isExpired,
        'is-expired': isExpired,
      }"
    >
      <!-- Label row -->
      <div class="limit-type-label">
        <CalendarClock :size="14" class="limit-label-icon" aria-hidden="true" />
        <span>{{ timeLimit.label || "法定期限与时效" }}</span>
      </div>

      <!-- Main Headline Row -->
      <div class="limit-main-row">
        <div v-if="isExpired" class="limit-expired-headline">
          已超过法定期限，请尽快咨询专业人士
        </div>
        <div v-else class="limit-headline">
          {{ formatChineseDate(timeLimit.deadline) }}前{{ deadlineVerb }}
        </div>

        <div v-if="timeLimit.remaining_days !== null && !isExpired" class="limit-counter">
          <span class="counter-prefix">还剩</span>
          <span class="counter-number">{{ timeLimit.remaining_days }}</span>
          <span class="counter-unit">天</span>
        </div>
      </div>

      <!-- 20 Discrete scale segments (no inline style) -->
      <div class="discrete-scale-track" aria-label="期限流逝进度">
        <span
          v-for="idx in 20"
          :key="idx"
          class="scale-segment"
          :class="{
            'is-elapsed': idx <= elapsedSegments,
            'is-warning': isWarning && !isExpired && idx <= elapsedSegments,
            'is-expired': isExpired && idx <= elapsedSegments,
          }"
        ></span>
      </div>

      <!-- Date details row -->
      <div class="limit-dates-row">
        <span v-if="timeLimit.start_date" class="date-meta">
          {{ timeLimit.start_date }} 起算 · 已过 {{ elapsedDays }} 天
        </span>
        <span v-if="timeLimit.deadline" class="date-meta">
          截止 {{ timeLimit.deadline }}
        </span>
      </div>

      <!-- Basis & reminder row -->
      <div v-if="timeLimit.legal_ref || timeLimit.reminder" class="limit-footnote-row">
        <span v-if="timeLimit.legal_ref" class="footnote-item">
          依据
          <button
            type="button"
            class="ref-link-btn"
            @click="emit('select-ref', timeLimit.legal_ref)"
          >
            {{ formatLegalRef(timeLimit.legal_ref) }}
          </button>
        </span>
        <span v-if="timeLimit.legal_ref && timeLimit.reminder" class="meta-dot">·</span>
        <span v-if="timeLimit.reminder" class="footnote-item">
          {{ timeLimit.reminder }}
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.timelimit-wrap {
  width: 100%;
}

/* Null state: 1 clean line */
.timelimit-null-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.null-clock-icon {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
}

.null-clock-text {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

/* Active State: Soft status-tinted container card */
.timelimit-active-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 14px 16px;
  border-radius: var(--radius-md);
  background-color: var(--brand-50);
  border: 1px solid var(--brand-border);
}

.timelimit-active-block.is-warning {
  background-color: var(--color-warning-soft);
  border-color: var(--color-warning-border);
}

.timelimit-active-block.is-expired {
  background-color: var(--color-danger-soft);
  border-color: var(--color-danger-border);
}

.limit-type-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
  color: var(--color-primary);
}

.timelimit-active-block.is-warning .limit-type-label {
  color: var(--color-warning-text);
}

.timelimit-active-block.is-expired .limit-type-label {
  color: var(--color-danger-text);
}

.limit-label-icon {
  flex-shrink: 0;
}

.limit-main-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
}

.limit-headline {
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--color-text-strong);
  line-height: var(--leading-tight);
}

.limit-expired-headline {
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--color-status-escalate);
  line-height: var(--leading-tight);
}

.limit-counter {
  display: inline-flex;
  align-items: baseline;
  gap: 2px;
  white-space: nowrap;
}

.counter-prefix {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.counter-number {
  font-size: 26px;
  font-weight: var(--weight-bold);
  color: var(--color-primary);
  line-height: 1;
  font-variant-numeric: tabular-nums;
}

.is-warning .counter-number {
  color: var(--color-status-need);
}

.is-expired .counter-number {
  color: var(--color-status-escalate);
}

.counter-unit {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

/* 20 Discrete scale segments */
.discrete-scale-track {
  display: grid;
  grid-template-columns: repeat(20, 1fr);
  gap: 3px;
  height: 7px;
  margin: var(--space-1) 0;
}

.scale-segment {
  border-radius: 2px;
  background-color: color-mix(in srgb, var(--color-border-strong) 55%, transparent);
}

.scale-segment.is-elapsed {
  background-color: var(--color-primary);
}

.scale-segment.is-warning {
  background-color: var(--color-status-need);
}

.scale-segment.is-expired {
  background-color: var(--color-status-escalate);
}

/* Dates meta row */
.limit-dates-row {
  display: flex;
  justify-content: space-between;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.date-meta {
  font-variant-numeric: tabular-nums;
}

/* Footnote row */
.limit-footnote-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
  margin-top: var(--space-1);
}

.ref-link-btn {
  background: none;
  border: none;
  padding: 0;
  color: var(--color-link);
  text-decoration: underline;
  cursor: pointer;
  font-size: inherit;
  font-weight: var(--weight-medium);
}

.meta-dot {
  user-select: none;
}

@media (max-width: 600px) {
  .limit-main-row {
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
  }

  .limit-dates-row {
    flex-direction: column;
    gap: 2px;
  }
}
</style>
