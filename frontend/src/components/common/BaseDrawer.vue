<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { X } from "lucide-vue-next";
import BaseButton from "./BaseButton.vue";
import { overlayStack } from "./overlayStack";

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

const FOCUSABLE_SELECTOR =
  'button:not(:disabled), a[href], input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, [tabindex]:not([tabindex="-1"])';

const overlayId = Symbol("BaseDrawer");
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
    lockClass: "drawer-open",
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
        ref="panelRef"
        class="drawer-panel"
        :class="[`width-${width}`]"
        role="dialog"
        aria-modal="true"
        :aria-label="title || ariaLabel"
        tabindex="-1"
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
              <X :size="18" aria-hidden="true" />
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
  padding-bottom: env(safe-area-inset-bottom, 0px);
  padding-left: env(safe-area-inset-left, 0px);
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

@media (max-width: 640px), (hover: none) and (pointer: coarse) {
  .drawer-header :deep(button) {
    min-width: 40px;
    min-height: 40px;
  }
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
