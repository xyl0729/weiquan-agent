<script setup lang="ts">
import { computed } from 'vue';
import type { ConsultResponse } from '@/api/types';
import { generationDisclosure } from './generationDisclosure';
const props = defineProps<{ response: ConsultResponse }>();
const disclosure = computed(() => generationDisclosure(props.response));
</script>
<template>
  <details class="generation-disclosure">
    <summary><span>{{ disclosure.label }}</span><span class="generation-disclosure-hint">生成说明</span></summary>
    <p>{{ disclosure.detail }}</p>
  </details>
</template>
<style scoped>
.generation-disclosure { margin: 0 0 var(--space-3); color: var(--color-text-secondary); font-size: var(--text-xs); }
.generation-disclosure summary { cursor: pointer; line-height: 1.7; }
.generation-disclosure summary:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 3px; }
.generation-disclosure-hint { margin-left: var(--space-2); text-decoration: underline; text-underline-offset: 3px; }
.generation-disclosure p { padding: var(--space-2) var(--space-3); background: var(--color-surface-sunken); border-radius: var(--radius-sm); line-height: 1.8; }
</style>
