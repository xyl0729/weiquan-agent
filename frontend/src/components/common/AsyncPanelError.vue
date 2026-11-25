<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    title?: string;
    message?: string;
    onRetry?: () => void;
  }>(),
  {
    title: '模块加载失败',
    message: '网络连接异常或页面版本已更新，请重试加载或刷新页面。',
    onRetry: undefined,
  }
);

const emit = defineEmits<{
  retry: [];
}>();

function handleRetry() {
  emit('retry');
  if (typeof props.onRetry === 'function') {
    props.onRetry();
    return;
  }
  if (typeof window !== 'undefined' && typeof window.location?.reload === 'function') {
    window.location.reload();
  }
}
</script>

<template>
  <div class="async-panel-error" role="alert">
    <h3 class="async-panel-error-title">{{ title }}</h3>
    <p class="async-panel-error-desc">{{ message }}</p>
    <div class="async-panel-error-actions">
      <button
        type="button"
        class="async-panel-retry-btn"
        @click="handleRetry"
      >
        重新加载
      </button>
    </div>
  </div>
</template>

<style scoped>
.async-panel-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: var(--space-3);
  min-height: 200px;
  padding: var(--space-8) var(--space-6);
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: var(--radius-md);
  color: var(--color-danger-text);
}

.async-panel-error-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  color: var(--color-danger-text);
}

.async-panel-error-desc {
  margin: 0;
  max-width: 420px;
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  color: var(--color-text-secondary);
}

.async-panel-error-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-1);
}

.async-panel-retry-btn {
  padding: 6px 16px;
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  color: var(--color-primary-text);
  background: var(--color-primary);
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard);
}

.async-panel-retry-btn:hover {
  background: var(--color-primary-hover);
}
</style>
