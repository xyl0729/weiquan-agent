<script setup lang="ts">
import type { ConsultPreviewEvent, StageEvent } from '@/api/types';
import { PROGRESS_STEPS } from '@/api/types';
import WaitingPreviewCard from './WaitingPreviewCard.vue';

withDefaults(
  defineProps<{
    stage: StageEvent | null;
    preview?: ConsultPreviewEvent | null;
    canCancel?: boolean;
  }>(),
  {
    preview: null,
    canCancel: false,
  }
);
const emit = defineEmits<{ cancel: [] }>();
</script>

<template>
  <section class="live-progress" aria-label="咨询处理进度">
    <div class="live-progress-header">
      <span class="live-progress-spinner" aria-hidden="true" />
      <p class="live-progress-status" role="status" aria-live="polite">
        {{ stage?.label || '正在等待服务响应' }}…
      </p>
      <button
        v-if="canCancel"
        type="button"
        class="live-text-button live-progress-cancel-btn"
        @click="emit('cancel')"
      >
        停止等待
      </button>
    </div>

    <ol class="live-progress-steps">
      <li
        v-for="(step, index) in PROGRESS_STEPS"
        :key="step.id"
        :class="{
          reached: stage && index <= stage.index,
          completed: stage && index < stage.index,
          current: stage?.step === step.id
        }"
        :aria-current="stage?.step === step.id ? 'step' : undefined"
      >
        <div class="step-track-row" aria-hidden="true">
          <span class="step-indicator" />
          <span v-if="index < PROGRESS_STEPS.length - 1" class="step-connector" />
        </div>
        <span class="step-label">{{ step.label }}</span>
      </li>
    </ol>

    <WaitingPreviewCard v-if="preview" :preview="preview" />

    <div v-else class="live-progress-skeleton" aria-hidden="true">
      <span class="skeleton-shimmer skeleton-line-lg" />
      <span class="skeleton-shimmer skeleton-line" />
      <span class="skeleton-shimmer skeleton-line-md" />
    </div>

    <p class="live-progress-hint">处理中请勿重复发送。处理完成后可以继续补充。</p>
  </section>
</template>
