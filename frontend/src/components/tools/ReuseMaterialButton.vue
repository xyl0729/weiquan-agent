<script setup lang="ts">
import { computed, ref } from 'vue';
import { Copy } from 'lucide-vue-next';
import Modal from '@/live/Modal.vue';
import { sharedMaterialStore, type SharedMaterialSnapshot } from '@/utils/shared-material';

const props = withDefaults(
  defineProps<{
    identity: string;
    userId?: string | null;
    sessionId?: string | null;
    generation: number;
    hasExistingContent: boolean;
    busy?: boolean;
  }>(),
  {
    userId: null,
    sessionId: null,
    busy: false,
  }
);

const emit = defineEmits<{
  reuse: [snapshot: SharedMaterialSnapshot];
}>();

const confirmModalOpen = ref(false);

const currentSnapshot = computed(() => {
  sharedMaterialStore.getRevision();
  return sharedMaterialStore.get(props.identity, props.userId, props.sessionId, props.generation);
});

const canReuse = computed(() => {
  if (props.busy) return false;
  sharedMaterialStore.getRevision();
  return sharedMaterialStore.hasValidSnapshot(props.identity, props.userId, props.sessionId, props.generation);
});

function handleButtonClick() {
  if (props.busy) return;
  const snap = sharedMaterialStore.get(props.identity, props.userId, props.sessionId, props.generation);
  if (!snap) return;
  if (props.hasExistingContent) {
    confirmModalOpen.value = true;
  } else {
    emit('reuse', snap);
  }
}

function confirmApply() {
  confirmModalOpen.value = false;
  if (props.busy) return;
  // Freshness check: if identity/case/user changed or clear occurred while dialog was open, drop
  const freshSnapshot = sharedMaterialStore.get(
    props.identity,
    props.userId,
    props.sessionId,
    props.generation
  );
  if (freshSnapshot) {
    emit('reuse', freshSnapshot);
  }
}
</script>

<template>
  <div v-if="canReuse" class="reuse-material-wrap">
    <button
      type="button"
      class="live-button live-button-sm reuse-material-btn"
      :disabled="busy"
      aria-label="沿用上次材料"
      title="沿用上次输入的原始材料"
      @click="handleButtonClick"
    >
      <Copy :size="13" aria-hidden="true" />
      <span>沿用上次材料</span>
    </button>

    <Modal
      v-if="confirmModalOpen"
      title="确认覆盖已有内容？"
      @close="confirmModalOpen = false"
    >
      <p class="reuse-confirm-text">
        当前已有正在编辑的内容，沿用上次材料将替换现有内容。是否继续？
      </p>
      <div class="live-dialog-actions">
        <button
          type="button"
          class="live-button"
          @click="confirmModalOpen = false"
        >
          取消
        </button>
        <button
          type="button"
          class="live-button live-primary"
          @click="confirmApply"
        >
          确认替换
        </button>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.reuse-material-wrap {
  display: inline-flex;
  align-items: center;
}
.reuse-material-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background-color: var(--color-surface, #ffffff);
  border-color: var(--color-border, #d1d5db);
  color: var(--color-text, #1f2937);
  font-weight: 500;
  transition: all 150ms ease;
}
.reuse-material-btn:hover {
  background-color: var(--ink-50, #f8fafc);
  border-color: var(--ink-300, #94a3b8);
  color: var(--ink-700, #0f172a);
}
.reuse-material-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.reuse-confirm-text {
  margin: 0 0 16px;
  font-size: 13px;
  color: var(--color-text-secondary, #4a5568);
  line-height: 1.5;
}
</style>
