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
    <span class="async-panel-spinner" aria-hidden="true" />
    <span class="async-panel-loading-text">{{ label }}</span>
  </div>
</template>

<style scoped>
.async-panel-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  min-height: 200px;
  padding: var(--space-8) var(--space-4);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  background: var(--color-surface);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
}

.async-panel-spinner {
  width: 22px;
  height: 22px;
  border-radius: var(--radius-full);
  border: 2px solid var(--color-border);
  border-top-color: var(--color-primary);
  animation: async-panel-spin 0.8s linear infinite;
}

.async-panel-loading-text {
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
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
