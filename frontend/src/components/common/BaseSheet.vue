<script setup lang="ts">
import { onMounted, onUnmounted, watch } from "vue";
import { X } from "lucide-vue-next";
import BaseButton from "./BaseButton.vue";

interface Props {
  modelValue: boolean;
  title?: string;
  ariaLabel?: string;
}

const props = withDefaults(defineProps<Props>(), {
  ariaLabel: "底部浮层",
});

const emit = defineEmits<{
  (e: "update:modelValue", val: boolean): void;
  (e: "close"): void;
}>();

const close = () => {
  emit("update:modelValue", false);
  emit("close");
};

const handleKeydown = (e: KeyboardEvent) => {
  if (e.key === "Escape" && props.modelValue) {
    close();
  }
};

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      document.body.classList.add("sheet-open");
    } else {
      document.body.classList.remove("sheet-open");
    }
  }
);

onMounted(() => {
  window.addEventListener("keydown", handleKeydown);
});

onUnmounted(() => {
  window.removeEventListener("keydown", handleKeydown);
  document.body.classList.remove("sheet-open");
});
</script>

<template>
  <Teleport to="body">
    <Transition name="sheet-fade">
      <div
        v-if="modelValue"
        class="sheet-backdrop"
        @click="close"
        aria-hidden="true"
      />
    </Transition>

    <Transition name="sheet-slide">
      <div
        v-if="modelValue"
        class="sheet-panel"
        role="dialog"
        aria-modal="true"
        :aria-label="title || ariaLabel"
      >
        <div class="sheet-handle-bar">
          <div class="sheet-handle"></div>
        </div>

        <div class="sheet-header">
          <h2 v-if="title" class="sheet-title">{{ title }}</h2>
          <div v-else class="sheet-header-spacer"></div>
          <BaseButton
            variant="ghost"
            size="sm"
            :icon-only="true"
            aria-label="关闭浮层"
            @click="close"
          >
            <template #icon>
              <X :size="18" />
            </template>
          </BaseButton>
        </div>

        <div class="sheet-body">
          <slot />
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.sheet-backdrop {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background-color: var(--color-overlay);
  z-index: var(--z-dialog);
}

.sheet-panel {
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  max-height: 85vh;
  max-height: 85dvh;
  background-color: var(--color-surface);
  border-top-left-radius: var(--radius-lg);
  border-top-right-radius: var(--radius-lg);
  border-top: 1px solid var(--color-border);
  box-shadow: var(--shadow-3);
  z-index: calc(var(--z-dialog) + 1);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding-bottom: env(safe-area-inset-bottom, 0px);
}

.sheet-handle-bar {
  display: flex;
  justify-content: center;
  padding: var(--space-2) 0 var(--space-1) 0;
}

.sheet-handle {
  width: 36px;
  height: 4px;
  background-color: var(--gray-300);
  border-radius: var(--radius-full);
}

.sheet-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--space-4) var(--space-2) var(--space-4);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.sheet-title {
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.sheet-header-spacer {
  flex: 1;
}

.sheet-body {
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
  padding: var(--space-4);
}

/* Transitions */
.sheet-fade-enter-active,
.sheet-fade-leave-active {
  transition: opacity var(--duration-normal) var(--ease-standard);
}

.sheet-fade-enter-from,
.sheet-fade-leave-to {
  opacity: 0;
}

.sheet-slide-enter-active,
.sheet-slide-leave-active {
  transition: transform var(--duration-normal) var(--ease-standard);
}

.sheet-slide-enter-from,
.sheet-slide-leave-to {
  transform: translateY(100%);
}
</style>
