<script setup lang="ts">
import type { Component } from "vue";

interface Props {
  title: string;
  icon?: Component;
  tag?: "h2" | "h3" | "h4";
  subtitle?: string;
}

withDefaults(defineProps<Props>(), {
  tag: "h3",
});
</script>

<template>
  <div class="section-header">
    <div class="section-title-wrap">
      <span v-if="icon || $slots.icon" class="section-icon">
        <slot name="icon">
          <component :is="icon" :size="18" />
        </slot>
      </span>
      <component :is="tag" class="section-title">
        {{ title }}
      </component>
    </div>
    <div v-if="$slots.action" class="section-action">
      <slot name="action" />
    </div>
  </div>
  <p v-if="subtitle" class="section-subtitle">{{ subtitle }}</p>
</template>

<style scoped>
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.section-title-wrap {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.section-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--color-primary);
  flex-shrink: 0;
}

.section-title {
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
  line-height: var(--leading-tight);
}

.section-subtitle {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-top: calc(var(--space-1) * -1);
  margin-bottom: var(--space-3);
}

.section-action {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
</style>
