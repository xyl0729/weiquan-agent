<script setup lang="ts">
import { ref, onMounted, onUnmounted } from "vue";
import { PROGRESS_STEPS } from "@/api/types";
import { CheckCircle2, Loader2, Circle } from "lucide-vue-next";

interface Props {
  simulate?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  simulate: true,
});

// Currently active step index (0 to 4)
const activeStepIndex = ref(2);
let intervalId: any = null;

onMounted(() => {
  if (props.simulate) {
    intervalId = setInterval(() => {
      activeStepIndex.value = (activeStepIndex.value + 1) % PROGRESS_STEPS.length;
    }, 1200);
  }
});

onUnmounted(() => {
  if (intervalId) {
    clearInterval(intervalId);
  }
});
</script>

<template>
  <div class="progress-document-container" role="status" aria-live="polite">
    <div class="progress-vertical-list" role="list">
      <div
        v-for="(step, idx) in PROGRESS_STEPS"
        :key="step.id"
        class="progress-step-row"
        :class="{
          'is-completed': idx < activeStepIndex,
          'is-active': idx === activeStepIndex,
          'is-pending': idx > activeStepIndex,
        }"
        role="listitem"
      >
        <div class="step-icon-wrap" aria-hidden="true">
          <CheckCircle2
            v-if="idx < activeStepIndex"
            :size="16"
            class="icon-completed"
          />
          <Loader2
            v-else-if="idx === activeStepIndex"
            :size="16"
            class="icon-active spinner"
          />
          <Circle
            v-else
            :size="16"
            class="icon-pending"
          />
        </div>

        <span class="step-label">
          {{ step.label }}{{ idx === activeStepIndex ? "…" : "" }}
        </span>
      </div>
    </div>

    <div class="progress-footer-row">
      <span>通常需要 10–40 秒。可以先离开，结果会保存在历史记录里。</span>
    </div>
  </div>
</template>

<style scoped>
.progress-document-container {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-5);
  margin-bottom: var(--space-4);
  width: 100%;
}

.progress-vertical-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.progress-step-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  font-size: var(--text-body);
  line-height: var(--leading-normal);
}

.step-icon-wrap {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex-shrink: 0;
}

.icon-completed {
  color: var(--color-status-ready);
}

.icon-active {
  color: var(--color-primary);
}

.icon-pending {
  color: var(--gray-400);
}

.step-label {
  font-size: var(--text-body);
  color: var(--gray-500);
  transition: color var(--duration-fast) var(--ease-standard);
}

.is-active .step-label {
  color: var(--ink-900);
  font-weight: var(--weight-medium);
}

.is-completed .step-label {
  color: var(--color-text-secondary);
}

.is-pending .step-label {
  color: var(--gray-400);
}

.progress-footer-row {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: var(--leading-normal);
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.spinner {
  animation: spin 1s linear infinite;
}

@media (max-width: 768px) {
  .progress-document-container {
    padding: var(--space-4);
  }
}
</style>
