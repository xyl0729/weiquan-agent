<script setup lang="ts">
interface Props {
  padding?: "none" | "sm" | "md" | "lg";
  statusBorder?: "ready" | "need_more_facts" | "escalate" | "info" | "primary" | "none";
  hoverable?: boolean;
  sunken?: boolean;
}

withDefaults(defineProps<Props>(), {
  padding: "md",
  statusBorder: "none",
  hoverable: false,
  sunken: false,
});
</script>

<template>
  <div
    class="base-card"
    :class="[
      `pad-${padding}`,
      `border-status-${statusBorder}`,
      {
        'is-hoverable': hoverable,
        'is-sunken': sunken,
      },
    ]"
  >
    <div v-if="$slots.header" class="card-header">
      <slot name="header" />
    </div>
    <div class="card-body">
      <slot />
    </div>
    <div v-if="$slots.footer" class="card-footer">
      <slot name="footer" />
    </div>
  </div>
</template>

<style scoped>
.base-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  position: relative;
  overflow: hidden;
  transition: border-color var(--duration-fast) var(--ease-standard);
}

.base-card.is-sunken {
  background-color: var(--color-surface-sunken);
}

.base-card.is-hoverable {
  cursor: pointer;
}

.base-card.is-hoverable:hover {
  border-color: var(--color-border-strong);
}

/* Status Left Bar */
.border-status-ready {
  border-left: 3px solid var(--color-status-ready);
}

.border-status-need_more_facts {
  border-left: 3px solid var(--color-status-need);
}

.border-status-escalate {
  border-left: 3px solid var(--color-status-escalate);
}

.border-status-info {
  border-left: 3px solid var(--color-info);
}

.border-status-primary {
  border-left: 3px solid var(--color-primary);
}

/* Padding variants */
.pad-none .card-body,
.pad-none .card-header,
.pad-none .card-footer {
  padding: 0;
}

.pad-sm .card-body {
  padding: var(--space-3);
}
.pad-sm .card-header {
  padding: var(--space-3) var(--space-3) 0 var(--space-3);
}
.pad-sm .card-footer {
  padding: 0 var(--space-3) var(--space-3) var(--space-3);
}

.pad-md .card-body {
  padding: var(--space-4);
}
.pad-md .card-header {
  padding: var(--space-4) var(--space-4) 0 var(--space-4);
}
.pad-md .card-footer {
  padding: 0 var(--space-4) var(--space-4) var(--space-4);
}

.pad-lg .card-body {
  padding: var(--space-5);
}
.pad-lg .card-header {
  padding: var(--space-5) var(--space-5) 0 var(--space-5);
}
.pad-lg .card-footer {
  padding: 0 var(--space-5) var(--space-5) var(--space-5);
}
</style>
