<script setup lang="ts">
withDefaults(
  defineProps<{
    label?: string;
  }>(),
  {
    label: '正在加载模块…',
  }
);
</script>

<template>
  <div class="async-panel-loading" role="status" aria-live="polite">
    <div class="async-panel-status-row">
      <span class="async-panel-spinner" aria-hidden="true" />
      <span class="async-panel-loading-text">{{ label }}</span>
    </div>
    <div class="async-panel-skeletons" aria-hidden="true">
      <span class="skeleton-shimmer skeleton-line-lg" />
      <span class="skeleton-shimmer skeleton-line" />
      <span class="skeleton-shimmer skeleton-line-md" />
      <span class="skeleton-shimmer skeleton-line-sm" />
    </div>
  </div>
</template>

<style scoped>
.async-panel-loading {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  justify-content: center;
  gap: var(--space-4);
  min-height: 200px;
  padding: var(--space-6) var(--space-5);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  background: var(--color-surface);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
}

.async-panel-status-row {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}

.async-panel-spinner {
  width: 18px;
  height: 18px;
  border-radius: var(--radius-full);
  border: 2px solid var(--color-border);
  border-top-color: var(--color-primary);
  animation: async-panel-spin 0.8s linear infinite;
  flex-shrink: 0;
}

.async-panel-loading-text {
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.async-panel-skeletons {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 100%;
  max-width: 560px;
}

@keyframes async-panel-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .async-panel-spinner {
    animation: none;
  }
}
</style>
