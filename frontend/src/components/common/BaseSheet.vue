<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { X } from "lucide-vue-next";
import BaseButton from "./BaseButton.vue";
import { overlayStack } from "./overlayStack";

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

const FOCUSABLE_SELECTOR =
  'button:not(:disabled), a[href], input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, [tabindex]:not([tabindex="-1"])';

const overlayId = Symbol("BaseSheet");
const panelRef = ref<HTMLElement | null>(null);
let previousFocus: HTMLElement | null = null;
let releaseOverlay: (() => void) | null = null;
let unmounted = false;

function isImeComposing(e: KeyboardEvent): boolean {
  return Boolean(e.isComposing || e.keyCode === 229 || e.which === 229);
}

function getFocusableElements(): HTMLElement[] {
  const panel = panelRef.value;
  if (!panel || typeof panel.querySelectorAll !== "function") return [];
  return [...panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)].filter((el) => {
    if (el.hidden || el.closest?.("[inert]")) return false;
    if (typeof el.getClientRects === "function" && el.getClientRects().length === 0) return false;
    return true;
  });
}

function restorePreviousFocus() {
  const target = previousFocus;
  previousFocus = null;
  if (
    target &&
    target.isConnected &&
    !target.closest?.("[inert]") &&
    typeof target.focus === "function"
  ) {
    target.focus();
  }
}

const close = () => {
  emit("update:modelValue", false);
  emit("close");
};

const handleKeydown = (e: KeyboardEvent) => {
  if (!props.modelValue || !overlayStack.isTop(overlayId)) return;
  if (e.key === "Escape") {
    if (isImeComposing(e)) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation?.();
    close();
    return;
  }
  if (e.key === "Tab") {
    const panel = panelRef.value;
    if (!panel) return;
    const focusables = getFocusableElements();
    if (focusables.length === 0) {
      e.preventDefault();
      panel.focus?.();
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = typeof document !== "undefined" ? document.activeElement : null;
    const insidePanel = Boolean(active && (active === panel || panel.contains?.(active)));
    if (e.shiftKey) {
      if (!insidePanel || active === first || active === panel) {
        e.preventDefault();
        last?.focus();
      }
    } else {
      if (!insidePanel || active === last || active === panel) {
        e.preventDefault();
        first?.focus();
      }
    }
  }
};

async function activateOpenState() {
  if (releaseOverlay) return;
  if (typeof document !== "undefined") {
    const active = document.activeElement;
    previousFocus = active instanceof HTMLElement ? active : null;
  }
  releaseOverlay = overlayStack.push({
    id: overlayId,
    lockClass: "sheet-open",
    onKeydown: handleKeydown,
  });
  await nextTick();
  if (unmounted || !props.modelValue || !overlayStack.isTop(overlayId) || !panelRef.value) return;
  const initialFocus = panelRef.value.querySelector?.<HTMLElement>("[data-initial-focus]");
  const firstFocusable = getFocusableElements()[0];
  (initialFocus ?? firstFocusable ?? panelRef.value).focus?.();
}

function deactivateOpenState() {
  if (!releaseOverlay) {
    previousFocus = null;
    return;
  }
  const wasTop = overlayStack.isTop(overlayId);
  const release = releaseOverlay;
  releaseOverlay = null;
  release();
  if (wasTop) {
    restorePreviousFocus();
  } else {
    previousFocus = null;
  }
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      void activateOpenState();
    } else {
      deactivateOpenState();
    }
  }
);

onMounted(() => {
  if (props.modelValue) {
    void activateOpenState();
  }
});

onUnmounted(() => {
  unmounted = true;
  deactivateOpenState();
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
        ref="panelRef"
        class="sheet-panel"
        role="dialog"
        aria-modal="true"
        :aria-label="title || ariaLabel"
        tabindex="-1"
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
              <X :size="18" aria-hidden="true" />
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
  padding-left: env(safe-area-inset-left, 0px);
  padding-right: env(safe-area-inset-right, 0px);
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

@media (max-width: 640px), (hover: none) and (pointer: coarse) {
  .sheet-header :deep(button) {
    min-width: 40px;
    min-height: 40px;
  }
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
