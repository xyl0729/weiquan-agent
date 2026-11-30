<script setup lang="ts">
import { useToast } from "@/composables/useToast";
import {
  Info,
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  X,
} from "lucide-vue-next";

const { toasts, dismissToast } = useToast();

const getIcon = (type?: string) => {
  switch (type) {
    case "success":
      return CheckCircle2;
    case "warning":
      return AlertTriangle;
    case "error":
      return AlertCircle;
    default:
      return Info;
  }
};
</script>

<template>
  <div id="toast-region" class="toast-region" aria-live="polite" aria-atomic="true">
    <TransitionGroup name="toast-anim">
      <div
        v-for="toast in toasts"
        :key="toast.id"
        class="toast-item"
        :class="[`type-${toast.type || 'info'}`]"
        role="alert"
      >
        <span class="toast-icon" aria-hidden="true">
          <component :is="getIcon(toast.type)" :size="16" aria-hidden="true" />
        </span>
        <span class="toast-message">{{ toast.message }}</span>
        <button
          type="button"
          class="toast-close"
          aria-label="关闭提示"
          @click="dismissToast(toast.id)"
        >
          <X :size="14" aria-hidden="true" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.toast-region {
  position: fixed;
  top: var(--space-4);
  right: var(--space-4);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  max-width: 380px;
  pointer-events: none;
}

.toast-item {
  pointer-events: auto;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  box-shadow: var(--shadow-2);
  color: var(--color-text);
  font-size: var(--text-sm);
  line-height: var(--leading-tight);
}

.toast-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.type-info .toast-icon {
  color: var(--color-info);
}

.type-success .toast-icon {
  color: var(--color-status-ready);
}

.type-warning .toast-icon {
  color: var(--color-status-need);
}

.type-error .toast-icon {
  color: var(--color-status-escalate);
}

.toast-message {
  flex: 1;
}

.toast-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: none;
  padding: 0;
  color: var(--color-text-tertiary);
  border-radius: var(--radius-sm);
  transition: color var(--duration-fast) var(--ease-standard);
}

.toast-close:hover {
  color: var(--color-text);
}

/* Animations */
.toast-anim-enter-active,
.toast-anim-leave-active {
  transition: all var(--duration-normal) var(--ease-standard);
}

.toast-anim-enter-from {
  opacity: 0;
  transform: translateY(-8px);
}

.toast-anim-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
</style>
