<script setup lang="ts">
import { computed } from "vue";
import {
  CircleHelp,
  CircleCheck,
  TriangleAlert,
  Info,
  Tag,
} from "lucide-vue-next";

export type BadgeVariant = "need_more_facts" | "ready" | "escalate" | "info" | "neutral";

interface Props {
  variant?: BadgeVariant;
  size?: "sm" | "md";
  showIcon?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  variant: "neutral",
  size: "sm",
  showIcon: true,
});

const defaultIcon = computed(() => {
  switch (props.variant) {
    case "need_more_facts":
      return CircleHelp;
    case "ready":
      return CircleCheck;
    case "escalate":
      return TriangleAlert;
    case "info":
      return Info;
    default:
      return Tag;
  }
});
</script>

<template>
  <span
    class="base-badge"
    :class="[`variant-${variant}`, `size-${size}`]"
  >
    <span v-if="showIcon" class="badge-icon" aria-hidden="true">
      <slot name="icon">
        <component :is="defaultIcon" :size="size === 'sm' ? 12 : 14" aria-hidden="true" />
      </slot>
    </span>
    <span class="badge-label">
      <slot />
    </span>
  </span>
</template>

<style scoped>
.base-badge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-family: var(--font-sans);
  font-weight: var(--weight-medium);
  border-radius: var(--radius-full);
  line-height: 1;
  white-space: nowrap;
  vertical-align: middle;
  border: 1px solid transparent;
}

.badge-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

/* Sizes */
.size-sm {
  padding: 3px var(--space-2);
  font-size: var(--text-xs);
}

.size-md {
  padding: 4px var(--space-3);
  font-size: var(--text-sm);
}

/* Variants */
.variant-need_more_facts {
  background-color: var(--color-status-need-soft);
  color: var(--color-status-need);
  border-color: var(--color-status-need-border);
}

.variant-ready {
  background-color: var(--color-status-ready-soft);
  color: var(--color-status-ready);
  border-color: var(--color-status-ready-border);
}

.variant-escalate {
  background-color: var(--color-status-escalate-soft);
  color: var(--color-status-escalate);
  border-color: var(--color-status-escalate-border);
}

.variant-info {
  background-color: var(--color-info-soft);
  color: var(--color-info);
  border-color: var(--color-info-border);
}

.variant-neutral {
  background-color: var(--gray-100);
  color: var(--gray-700);
  border-color: var(--color-border);
}
</style>
