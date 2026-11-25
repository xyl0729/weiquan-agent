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
      <rect width="36" height="36" rx="9" class="brand-bg" />

      <!-- Minimal geometric balance scale -->
      <path d="M18 8.5V26.5" class="brand-stroke" stroke-width="2" stroke-linecap="round" />
      <path d="M12.5 26.5H23.5" class="brand-stroke" stroke-width="2" stroke-linecap="round" />
      <path d="M9.5 12.5H26.5" class="brand-stroke" stroke-width="1.9" stroke-linecap="round" />
      <path
        d="M9.5 12.5L7.2 18.2C7.8 20.1 11.2 20.1 11.8 18.2L9.5 12.5Z"
        class="brand-stroke"
        stroke-width="1.6"
        stroke-linejoin="round"
      />
      <path
        d="M26.5 12.5L24.2 18.2C24.8 20.1 28.2 20.1 28.8 18.2L26.5 12.5Z"
        class="brand-stroke"
        stroke-width="1.6"
        stroke-linejoin="round"
      />
      <circle cx="18" cy="12.5" r="1.75" class="brand-fill" />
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
  fill: var(--color-primary);
}

.brand-stroke {
  stroke: var(--color-primary-text);
}

.brand-fill {
  fill: var(--color-primary-text);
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
