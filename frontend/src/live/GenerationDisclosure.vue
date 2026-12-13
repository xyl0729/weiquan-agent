<script setup lang="ts">
import { computed } from 'vue';
import type { ConsultResponse } from '@/api/types';
import { generationDisclosure } from './generationDisclosure';

const props = defineProps<{
  response: ConsultResponse;
  coverageNotice?: string | null;
}>();

const disclosure = computed(() => generationDisclosure(props.response));
</script>

<template>
  <details class="generation-disclosure">
    <summary>
      <span>{{ disclosure.label }}</span>
      <span class="generation-disclosure-hint">生成说明</span>
    </summary>
    <p>
      {{ disclosure.detail }}
      <template v-if="coverageNotice">（当前流程：{{ coverageNotice }}）</template>
    </p>
  </details>
</template>

<style scoped>
.generation-disclosure {
  margin: 0 0 var(--space-3);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}
.generation-disclosure summary {
  cursor: pointer;
  line-height: 1.7;
  user-select: none;
}
.generation-disclosure summary:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 3px;
}
.generation-disclosure-hint {
  margin-left: var(--space-2);
  text-decoration: underline;
  text-underline-offset: 3px;
  color: var(--color-link);
}
.generation-disclosure p {
  margin: var(--space-2) 0 0;
  padding: var(--space-2) var(--space-3);
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  line-height: 1.8;
  color: var(--color-text-secondary);
}
</style>
