<script setup lang="ts">
import { AlertCircle, AlertTriangle, Info, X } from 'lucide-vue-next';

withDefaults(
  defineProps<{
    error?: string;
    notice?: string;
    pollingNotice?: string;
  }>(),
  {
    error: '',
    notice: '',
    pollingNotice: '',
  }
);

const emit = defineEmits<{
  (e: 'clear-error'): void;
  (e: 'clear-notice'): void;
  (e: 'clear-polling-notice'): void;
}>();
</script>

<template>
  <TransitionGroup
    name="live-toast"
    tag="div"
    class="live-feedback-region"
    aria-live="polite"
  >
    <div
      v-if="error"
      key="error"
      class="live-feedback-item live-feedback-error"
      role="alert"
    >
      <span class="live-feedback-icon" aria-hidden="true">
        <AlertCircle :size="16" aria-hidden="true" />
      </span>
      <span class="live-feedback-message">{{ error }}</span>
      <button
        type="button"
        class="live-feedback-close"
        aria-label="关闭错误提示"
        @click="emit('clear-error')"
      >
        <X :size="14" aria-hidden="true" />
      </button>
    </div>

    <div
      v-if="notice"
      key="notice"
      class="live-feedback-item live-feedback-notice"
      role="status"
    >
      <span class="live-feedback-icon" aria-hidden="true">
        <Info :size="16" aria-hidden="true" />
      </span>
      <span class="live-feedback-message">{{ notice }}</span>
      <button
        type="button"
        class="live-feedback-close"
        aria-label="关闭提示"
        @click="emit('clear-notice')"
      >
        <X :size="14" aria-hidden="true" />
      </button>
    </div>

    <div
      v-if="pollingNotice && pollingNotice !== notice"
      key="polling"
      class="live-feedback-item live-feedback-warning"
      role="status"
    >
      <span class="live-feedback-icon" aria-hidden="true">
        <AlertTriangle :size="16" aria-hidden="true" />
      </span>
      <span class="live-feedback-message">{{ pollingNotice }}</span>
      <button
        type="button"
        class="live-feedback-close"
        aria-label="关闭材料处理提示"
        @click="emit('clear-polling-notice')"
      >
        <X :size="14" aria-hidden="true" />
      </button>
    </div>
  </TransitionGroup>
</template>

<style scoped>
.live-feedback-region {
  position: fixed;
  top: calc(var(--header-height, 52px) + var(--space-2));
  right: max(var(--space-4), env(safe-area-inset-right));
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  width: min(420px, calc(100vw - var(--space-8)));
  pointer-events: none;
}

.live-feedback-item {
  pointer-events: auto;
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-2);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.live-toast-enter-active,
.live-toast-leave-active {
  transition: opacity 160ms var(--ease-standard), transform 160ms var(--ease-standard);
}

.live-toast-enter-from,
.live-toast-leave-to {
  opacity: 0;
  transform: translateY(-6px) scale(0.98);
}

.live-toast-move {
  transition: transform 160ms var(--ease-standard);
}

.live-feedback-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: var(--space-1);
}

.live-feedback-message {
  flex: 1;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.live-feedback-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: transparent;
  border: none;
  padding: var(--space-1);
  margin: 0;
  cursor: pointer;
  color: inherit;
  opacity: 0.75;
  border-radius: var(--radius-sm);
  line-height: 1;
}

.live-feedback-close:hover,
.live-feedback-close:focus-visible {
  opacity: 1;
}

.live-feedback-error {
  background: var(--color-status-escalate-soft);
  border: 1px solid var(--color-status-escalate-border);
  color: var(--color-status-escalate);
}

.live-feedback-notice {
  background: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  color: var(--color-info);
}

.live-feedback-warning {
  background: var(--color-status-need-soft);
  border: 1px solid var(--color-status-need-border);
  color: var(--color-status-need);
}

@media (prefers-reduced-motion: reduce) {
  .live-toast-enter-active,
  .live-toast-leave-active,
  .live-toast-move {
    transition: none;
  }
}

@media (max-width: 640px), (hover: none) and (pointer: coarse) {
  .live-feedback-close {
    min-width: 40px;
    min-height: 40px;
  }
}

@media (max-width: 640px) {
  .live-feedback-region {
    position: static;
    flex: none;
    width: auto;
    max-block-size: 30vh;
    margin-inline: max(var(--space-3), env(safe-area-inset-left)) max(var(--space-3), env(safe-area-inset-right));
    overflow-y: auto;
    pointer-events: auto;
  }

  .live-feedback-region:not(:empty) {
    margin-block-start: var(--space-3);
  }
}

@media (max-width: 480px) {
  .live-feedback-item {
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-xs);
  }
}
</style>
