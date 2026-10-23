<script setup lang="ts">
interface Props {
  limitations: string[];
}

withDefaults(defineProps<Props>(), {
  limitations: () => [],
});
</script>

<template>
  <div v-if="limitations.length > 0" class="limitations-box">
    <div class="limitations-header">
      <span class="limitations-title">需要留意</span>
    </div>

    <ul class="limitations-list">
      <li v-for="(item, idx) in limitations" :key="idx" class="limitation-item">
        {{ item }}
      </li>
    </ul>
  </div>
</template>

<style scoped>
.limitations-box {
  width: 100%;
}

.limitations-header {
  margin-bottom: var(--space-2);
}

.limitations-title {
  font-size: var(--text-sm);
  font-weight: var(--weight-bold);
  color: var(--ink-700);
}

.limitations-list {
  padding-left: var(--space-4);
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  list-style: disc;
}

.limitation-item {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}
</style>
