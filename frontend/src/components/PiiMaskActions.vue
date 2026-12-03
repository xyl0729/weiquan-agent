<script setup lang="ts">
import { RotateCcw, ShieldCheck } from 'lucide-vue-next';
import { usePiiMasking } from '@/composables/usePiiMasking';

const model = defineModel<string>({ required: true });
const props = defineProps<{ scope: readonly unknown[]; disabled?: boolean }>();
const { notice, canUndo, mask, undo } = usePiiMasking(model, () => JSON.stringify(props.scope));
</script>

<template>
  <div class="pii-mask-actions">
    <button type="button" class="live-button pii-mask-button" :disabled="disabled || !model.trim()" @click="mask">
      <ShieldCheck :size="15" aria-hidden="true" /> 一键脱敏
    </button>
    <button v-if="canUndo" type="button" class="live-button pii-mask-button" :disabled="disabled" @click="undo">
      <RotateCcw :size="15" aria-hidden="true" /> 撤销打码
    </button>
    <span class="pii-mask-notice" role="status">{{ notice }}</span>
  </div>
</template>

<style scoped>
.pii-mask-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  margin-block: var(--space-1);
}

.pii-mask-button,
.pii-mask-notice {
  font-size: var(--text-sm);
}

.pii-mask-notice {
  color: var(--color-text-secondary);
  overflow-wrap: anywhere;
}

@media (pointer: coarse), (max-width: 640px), (orientation: landscape) and (max-height: 600px) {
  .pii-mask-button {
    min-inline-size: 40px;
    min-block-size: 40px;
  }
}
</style>
