<script setup lang="ts">
import { onMounted, onUnmounted, watch } from "vue";
import { X } from "lucide-vue-next";
import BaseButton from "./BaseButton.vue";

interface Props {
  modelValue: boolean;
  title?: string;
  width?: "default" | "wide";
  ariaLabel?: string;
}

const props = withDefaults(defineProps<Props>(), {
  width: "default",
  ariaLabel: "抽屉导航",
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
      document.body.classList.add("drawer-open");
    } else {
      document.body.classList.remove("drawer-open");
    }
  }
);

onMounted(() => {
  window.addEventListener("keydown", handleKeydown);
});

onUnmounted(() => {
  window.removeEventListener("keydown", handleKeydown);
  document.body.classList.remove("drawer-open");
});
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer-fade">
      <div
        v-if="modelValue"
        class="drawer-backdrop"
        @click="close"
        aria-hidden="true"
      />
    </Transition>

    <Transition name="drawer-slide">
      <aside
        v-if="modelValue"
        class="drawer-panel"
        :class="[`width-${width}`]"
        role="dialog"
        aria-modal="true"
        :aria-label="title || ariaLabel"
      >
        <div class="drawer-header">
          <h2 v-if="title" class="drawer-title">{{ title }}</h2>
          <div v-else class="drawer-header-spacer"></div>
          <BaseButton
            variant="ghost"
            size="sm"
            :icon-only="true"
            aria-label="关闭抽屉"
            @click="close"
          >
            <template #icon>
              <X :size="18" />
            </template>
          </BaseButton>
        </div>
        <div class="drawer-content">
          <slot />
        </div>
      </aside>
    </Transition>
  </Teleport>
</template>

<style scoped>
.drawer-backdrop {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background-color: var(--color-overlay);
  z-index: var(--z-drawer);
}

.drawer-panel {
  position: fixed;
  top: 0;
  left: 0;
  bottom: 0;
  width: var(--history-width);
  background-color: var(--color-surface);
  border-right: 1px solid var(--color-border);
  box-shadow: var(--shadow-3);
  z-index: calc(var(--z-drawer) + 1);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.drawer-panel.width-wide {
  width: 320px;
}

.drawer-header {
  height: var(--header-height);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--space-4);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.drawer-title {
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.drawer-header-spacer {
  flex: 1;
}

.drawer-content {
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
}

/* Transitions */
.drawer-fade-enter-active,
.drawer-fade-leave-active {
  transition: opacity var(--duration-normal) var(--ease-standard);
}

.drawer-fade-enter-from,
.drawer-fade-leave-to {
  opacity: 0;
}

.drawer-slide-enter-active,
.drawer-slide-leave-active {
  transition: transform var(--duration-normal) var(--ease-standard);
}

.drawer-slide-enter-from,
.drawer-slide-leave-to {
  transform: translateX(-100%);
}
</style>
