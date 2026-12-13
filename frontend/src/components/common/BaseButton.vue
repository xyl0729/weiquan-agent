<script setup lang="ts">
import { computed } from "vue";
import { Loader2 } from "lucide-vue-next";

interface Props {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
  disabled?: boolean;
  iconOnly?: boolean;
  type?: "button" | "submit" | "reset";
  ariaLabel?: string;
}

const props = withDefaults(defineProps<Props>(), {
  variant: "secondary",
  size: "md",
  loading: false,
  disabled: false,
  iconOnly: false,
  type: "button",
});

const isDisabled = computed(() => props.disabled || props.loading);
</script>

<template>
  <button
    :type="type"
    class="base-button"
    :class="[
      `variant-${variant}`,
      `size-${size}`,
      {
        'is-loading': loading,
        'is-disabled': isDisabled,
        'is-icon-only': iconOnly,
      },
    ]"
    :disabled="isDisabled"
    :aria-disabled="isDisabled ? 'true' : undefined"
    :aria-label="ariaLabel"
  >
    <Loader2 v-if="loading" class="button-spinner" :size="size === 'sm' ? 14 : 16" aria-hidden="true" />
    <span v-if="$slots.icon && !loading" class="button-icon">
      <slot name="icon" />
    </span>
    <span v-if="$slots.default" class="button-content">
      <slot />
    </span>
    <span v-if="$slots.iconRight && !loading" class="button-icon-right">
      <slot name="iconRight" />
    </span>
  </button>
</template>

<style scoped>
.base-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  font-family: var(--font-sans);
  font-weight: var(--weight-medium);
  text-decoration: none;
  line-height: 1;
  white-space: nowrap;
  user-select: none;
  transition: background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard),
    color var(--duration-fast) var(--ease-standard);
}

/* Sizes */
.size-sm {
  height: 32px;
  padding: 0 var(--space-3);
  font-size: var(--text-sm);
}

.size-sm.is-icon-only {
  width: 32px;
  padding: 0;
}

.size-md {
  height: 40px;
  padding: 0 var(--space-4);
  font-size: var(--text-base);
}

.size-md.is-icon-only {
  width: 40px;
  padding: 0;
}

/* Variants */
.variant-primary {
  background-color: var(--color-primary);
  color: var(--color-primary-text);
  border-color: var(--color-primary);
}

.variant-primary:hover:not(:disabled) {
  background-color: var(--color-primary-hover);
  border-color: var(--color-primary-hover);
}

.variant-primary:active:not(:disabled) {
  background-color: var(--color-primary-active);
  border-color: var(--color-primary-active);
}

.variant-secondary {
  background-color: var(--color-surface);
  color: var(--color-text);
  border-color: var(--color-border);
}

.variant-secondary:hover:not(:disabled) {
  background-color: var(--color-surface-hover);
  border-color: var(--color-border-strong);
}

.variant-secondary:active:not(:disabled) {
  background-color: var(--color-surface-sunken);
}

.variant-ghost {
  background-color: transparent;
  color: var(--color-text-secondary);
  border-color: transparent;
}

.variant-ghost:hover:not(:disabled) {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.variant-ghost:active:not(:disabled) {
  background-color: var(--color-surface-sunken);
}

.variant-danger {
  background-color: var(--color-status-escalate-soft);
  color: var(--color-status-escalate);
  border-color: var(--color-status-escalate-border);
}

.variant-danger:hover:not(:disabled) {
  background-color: var(--color-status-escalate);
  color: var(--color-on-danger);
  border-color: var(--color-status-escalate);
}

.variant-danger:active:not(:disabled) {
  background-color: var(--color-danger-strong);
  color: var(--color-on-danger);
  border-color: var(--color-danger-strong);
}

/* States */
.is-disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.button-spinner {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.button-icon,
.button-icon-right {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
</style>

<style>
:root[data-theme="dark"] .base-button.variant-danger:active:not(:disabled) {
  background-color: var(--color-danger-border);
  color: var(--color-on-danger);
  border-color: var(--color-danger);
}
</style>
