<script setup lang="ts">
interface Props {
  size?: "xs" | "sm" | "md" | "lg";
}

withDefaults(defineProps<Props>(), {
  size: "md",
});
</script>

<template>
  <span class="brand-mark" :class="[`size-${size}`]" aria-hidden="true">
    <svg viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg" class="brand-svg">
      <!-- Background squircle -->
      <rect width="36" height="36" rx="8" class="brand-bg" />

      <!-- Simplified balance scale geometry (uniform 2px strokes) -->
      <!-- Center pillar and base -->
      <path d="M18 8V27" stroke="var(--white)" stroke-width="2" stroke-linecap="round" />
      <path d="M11 27H25" stroke="var(--white)" stroke-width="2" stroke-linecap="round" />

      <!-- Crossbeam -->
      <path d="M8 12H28" stroke="var(--white)" stroke-width="2" stroke-linecap="round" />

      <!-- Left and right scale plates -->
      <path d="M8 12V18M5 18H11" stroke="var(--white)" stroke-width="2" stroke-linecap="round" />
      <path d="M28 12V18M25 18H31" stroke="var(--white)" stroke-width="2" stroke-linecap="round" />

      <!-- Cinnabar traditional solid seal accent at bottom right (no +) -->
      <rect x="23" y="23" width="8" height="8" rx="1.5" class="brand-seal-bg" />
    </svg>
  </span>
</template>

<style scoped>
.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  vertical-align: middle;
}

.brand-svg {
  display: block;
}

.brand-bg {
  fill: var(--ink-700);
}

.brand-seal-bg {
  fill: var(--color-accent);
}

.size-xs .brand-svg {
  width: 20px;
  height: 20px;
}

.size-sm .brand-svg {
  width: 24px;
  height: 24px;
}

.size-md .brand-svg {
  width: 32px;
  height: 32px;
}

.size-lg .brand-svg {
  width: 40px;
  height: 40px;
}
</style>
