<script setup lang="ts">
interface Props {
  actions: string[];
  sectionNumber?: string;
  hideHeader?: boolean;
}

withDefaults(defineProps<Props>(), {
  actions: () => [],
  sectionNumber: "二",
  hideHeader: false,
});
</script>

<template>
  <div class="action-steps-wrap">
    <div v-if="!hideHeader" class="steps-header-row">
      <h4 class="steps-title">{{ sectionNumber }}、建议按这个顺序处理</h4>
    </div>

    <ol class="steps-list" role="list">
      <li
        v-for="(action, index) in actions"
        :key="index"
        class="step-item"
        :class="{ 'is-first-step': index === 0 }"
      >
        <div class="step-indicator-col">
          <div class="step-badge" aria-hidden="true">{{ index + 1 }}</div>
          <div v-if="index < actions.length - 1" class="step-line" aria-hidden="true"></div>
        </div>

        <div class="step-content">
          <p class="step-text">{{ action }}</p>
        </div>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.action-steps-wrap {
  width: 100%;
}

.steps-header-row {
  margin-bottom: var(--space-3);
}

.steps-title {
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
  margin: 0;
  letter-spacing: -0.01em;
}

.steps-list {
  display: flex;
  flex-direction: column;
}

.step-item {
  display: flex;
  align-items: stretch;
  gap: var(--space-3);
  position: relative;
}

.step-indicator-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 24px;
  flex-shrink: 0;
}

.step-badge {
  width: 24px;
  height: 24px;
  border-radius: var(--radius-full);
  background-color: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  border: 1px solid var(--color-border-strong);
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  z-index: 1;
}

.step-item.is-first-step .step-badge {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--color-primary) 14%, transparent);
}

.step-item.is-first-step .step-text {
  font-weight: var(--weight-medium);
  color: var(--color-text-strong);
}

.step-line {
  flex: 1;
  width: 2px;
  background-color: var(--gray-200);
  margin: var(--space-1) 0;
}

.step-content {
  flex: 1;
  padding-bottom: var(--space-4);
}

.step-item:last-child .step-content {
  padding-bottom: 0;
}

.step-text {
  font-size: var(--text-body);
  color: var(--color-text);
  line-height: var(--leading-body);
  margin: 0;
}
</style>
