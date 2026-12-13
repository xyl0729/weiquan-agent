<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue';
import { Check, ChevronDown, Settings } from 'lucide-vue-next';
import type { PlatformModelsManager } from '@/composables/usePlatformModels';
import { getProviderDescription } from '@/composables/usePlatformModels';
import type { ProviderItem } from '@/api/types';

const props = withDefaults(
  defineProps<{
    platformManager: PlatformModelsManager;
    customActive?: boolean;
    customLabel?: string;
    customTitle?: string;
    disabled?: boolean;
    placement?: 'top' | 'bottom' | 'auto';
    fullWidth?: boolean;
    compact?: boolean;
  }>(),
  {
    customActive: false,
    customLabel: '',
    customTitle: '',
    disabled: false,
    placement: 'auto',
    fullWidth: false,
    compact: false,
  }
);

const emit = defineEmits<{
  'select-platform': [id: string];
  'open-settings': [];
}>();

const isOpen = ref(false);
const containerRef = ref<HTMLElement | null>(null);
const triggerRef = ref<HTMLButtonElement | null>(null);
const menuRef = ref<HTMLElement | null>(null);
const focusedIndex = ref(-1);
const dropdownId = `model-picker-dropdown-${Math.random().toString(36).slice(2, 8)}`;

const effectivePlacement = ref<'top' | 'bottom'>('bottom');
const alignRight = ref(false);

const displayLabel = computed(() => {
  if (props.customActive) {
    return props.customLabel || '自有API';
  }
  return props.platformManager.shortLabel.value || '平台默认';
});

const displayTitle = computed(() => {
  if (props.customActive) {
    return props.customTitle || '当前已启用自有API模式';
  }
  const active = props.platformManager.activeProvider.value;
  if (active) {
    return `咨询模型: ${active.display_name} (${active.model})\n${getProviderDescription(active)}`;
  }
  return '平台内置模型 · 消耗平台咨询额度';
});

const availableProviders = computed(() => props.platformManager.providers.value || []);

const activeOptionId = computed(() => {
  if (focusedIndex.value < 0 || focusedIndex.value >= availableProviders.value.length) {
    return undefined;
  }
  const item = availableProviders.value[focusedIndex.value];
  return item ? `${dropdownId}-opt-${item.id}` : undefined;
});

function isCurrentSelected(provider: ProviderItem): boolean {
  if (props.customActive) return false;
  return props.platformManager.activeProviderId.value === provider.id;
}

function updateFocusedIndex() {
  const providers = availableProviders.value;
  if (!providers.length) {
    focusedIndex.value = -1;
    return;
  }
  const currentIdx = providers.findIndex(p => isCurrentSelected(p) && p.available);
  if (currentIdx >= 0) {
    focusedIndex.value = currentIdx;
    return;
  }
  const firstAvailable = providers.findIndex(p => p.available);
  focusedIndex.value = firstAvailable >= 0 ? firstAvailable : -1;
}

function updatePosition() {
  if (!triggerRef.value) return;
  const rect = triggerRef.value.getBoundingClientRect();
  if (props.placement === 'top') {
    effectivePlacement.value = 'top';
  } else if (props.placement === 'bottom') {
    effectivePlacement.value = 'bottom';
  } else {
    const spaceBelow = window.innerHeight - rect.bottom;
    effectivePlacement.value = spaceBelow < 280 && rect.top > spaceBelow ? 'top' : 'bottom';
  }
  alignRight.value = rect.left + 290 > window.innerWidth;
}

function openPopover() {
  if (props.disabled) return;
  updatePosition();
  isOpen.value = true;
  updateFocusedIndex();
  document.addEventListener('pointerdown', onDocPointerDown, true);
  void nextTick(() => {
    menuRef.value?.focus();
  });

  if (props.platformManager.loading.value || !props.platformManager.loaded.value) {
    void props.platformManager.loadProviders().then(() => {
      if (isOpen.value) {
        updateFocusedIndex();
      }
    });
  }
}

function closePopover() {
  if (!isOpen.value) return;
  isOpen.value = false;
  focusedIndex.value = -1;
  document.removeEventListener('pointerdown', onDocPointerDown, true);
}

function toggleOpen() {
  if (isOpen.value) {
    closePopover();
  } else {
    openPopover();
  }
}

function onDocPointerDown(e: PointerEvent) {
  if (!containerRef.value) return;
  if (!containerRef.value.contains(e.target as Node)) {
    closePopover();
  }
}

function onSelectProvider(id: string) {
  const target = availableProviders.value.find(p => p.id === id);
  if (!target || !target.available) return;
  emit('select-platform', id);
  closePopover();
  triggerRef.value?.focus();
}

function onGearClick() {
  closePopover();
  emit('open-settings');
}

function onOpenCustomFromFooter() {
  closePopover();
  emit('open-settings');
}

function onRetry() {
  void props.platformManager.loadProviders().then(async () => {
    if (isOpen.value) {
      updateFocusedIndex();
      await nextTick();
      menuRef.value?.focus();
    }
  });
}

function onTriggerKeydown(e: KeyboardEvent) {
  if (props.disabled) return;
  if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    if (!isOpen.value) {
      openPopover();
    }
  } else if (e.key === 'Escape' && isOpen.value) {
    e.preventDefault();
    closePopover();
  }
}

function onMenuKeydown(e: KeyboardEvent) {
  // If focus is on an interactive child (such as retry button or footer button),
  // do not intercept Enter, Space, or other keys meant for that child!
  if (e.target !== menuRef.value) {
    if (e.key === 'Escape') {
      e.preventDefault();
      closePopover();
      triggerRef.value?.focus();
    }
    return;
  }

  if (e.key === 'Escape') {
    e.preventDefault();
    closePopover();
    triggerRef.value?.focus();
    return;
  }

  const providers = availableProviders.value;

  if (e.key === 'ArrowDown') {
    if (!providers.length) return;
    e.preventDefault();
    let next = focusedIndex.value + 1;
    while (next < providers.length && !providers[next]?.available) {
      next++;
    }
    if (next < providers.length) {
      focusedIndex.value = next;
    } else {
      const first = providers.findIndex(p => p.available);
      if (first >= 0) focusedIndex.value = first;
    }
  } else if (e.key === 'ArrowUp') {
    if (!providers.length) return;
    e.preventDefault();
    let prev = focusedIndex.value - 1;
    while (prev >= 0 && !providers[prev]?.available) {
      prev--;
    }
    if (prev >= 0) {
      focusedIndex.value = prev;
    } else {
      let last = providers.length - 1;
      while (last >= 0 && !providers[last]?.available) {
        last--;
      }
      if (last >= 0) focusedIndex.value = last;
    }
  } else if (e.key === 'Home') {
    if (!providers.length) return;
    e.preventDefault();
    const first = providers.findIndex(p => p.available);
    if (first >= 0) focusedIndex.value = first;
  } else if (e.key === 'End') {
    if (!providers.length) return;
    e.preventDefault();
    let last = providers.length - 1;
    while (last >= 0 && !providers[last]?.available) {
      last--;
    }
    if (last >= 0) focusedIndex.value = last;
  } else if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    if (focusedIndex.value >= 0 && focusedIndex.value < providers.length) {
      const item = providers[focusedIndex.value];
      if (item && item.available) {
        onSelectProvider(item.id);
      }
    }
  } else if (e.key === 'Tab') {
    if (e.shiftKey) {
      e.preventDefault();
      closePopover();
      triggerRef.value?.focus();
    }
    // When Tab without Shift is pressed on menu container,
    // let natural browser tab advance focus into the popover's interactive elements
    // (retry button if visible, or footer button).
  }
}

function onRetryKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.preventDefault();
    closePopover();
    triggerRef.value?.focus();
  }
}

function onFooterKeydown(e: KeyboardEvent) {
  if (e.key === 'Tab' && !e.shiftKey) {
    // Tabbing past the footer button exits the popover
    closePopover();
  } else if (e.key === 'Escape') {
    e.preventDefault();
    closePopover();
    triggerRef.value?.focus();
  }
}

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocPointerDown, true);
});
</script>

<template>
  <div
    ref="containerRef"
    class="model-picker-container"
    :class="{ 'is-full-width': fullWidth }"
  >
    <!-- Trigger Group: Model Capsule Pill + Separate Gear Button (Never nested!) -->
    <div class="model-picker-trigger-group" :class="{ 'is-full-width': fullWidth }">
      <button
        ref="triggerRef"
        type="button"
        class="live-model-pill model-picker-pill"
        :class="{ 'is-compact': compact, 'is-full-width': fullWidth }"
        :disabled="disabled"
        :title="displayTitle"
        aria-haspopup="listbox"
        :aria-expanded="isOpen"
        :aria-controls="dropdownId"
        aria-label="选择咨询模型"
        @click="toggleOpen"
        @keydown="onTriggerKeydown"
      >
        <span class="live-model-pill-dot" :class="{ 'is-custom': customActive }"></span>
        <span class="live-model-pill-text">{{ displayLabel }}</span>
        <ChevronDown :size="12" class="model-picker-caret" aria-hidden="true" />
      </button>

      <button
        type="button"
        class="model-picker-gear-btn"
        :disabled="disabled"
        aria-label="模型设置"
        title="模型设置与自有API"
        @click="onGearClick"
      >
        <Settings :size="14" aria-hidden="true" />
      </button>
    </div>

    <!-- Popover Dropdown Menu (Codex-style compact list) -->
    <transition name="model-popover-fade">
      <div
        v-if="isOpen"
        :id="dropdownId"
        ref="menuRef"
        class="model-picker-popover"
        :class="[
          `placement-${effectivePlacement}`,
          { 'align-right': alignRight }
        ]"
        role="listbox"
        aria-label="咨询模型列表"
        tabindex="-1"
        :aria-activedescendant="activeOptionId"
        @keydown="onMenuKeydown"
      >
        <div class="model-picker-header">
          <span class="model-picker-title">咨询模型</span>
          <span v-if="customActive" class="model-picker-byok-badge">已开启自有API</span>
        </div>

        <!-- Load Error & Retry Alert -->
        <div v-if="platformManager.loadError.value" class="model-picker-alert" role="status">
          <span class="model-picker-alert-msg">{{ platformManager.loadError.value }}</span>
          <button
            type="button"
            class="model-picker-retry-btn"
            @click.stop="onRetry"
            @keydown="onRetryKeydown"
          >
            重试
          </button>
        </div>

        <!-- Loading indicator if initial loading -->
        <div
          v-if="platformManager.loading.value && !availableProviders.length"
          class="model-picker-loading"
        >
          <span>正在获取可用模型列表…</span>
        </div>

        <!-- Provider Options List (Single Focus: options tabindex="-1", tracked by aria-activedescendant) -->
        <div class="model-picker-list">
          <div
            v-for="(provider, idx) in availableProviders"
            :id="`${dropdownId}-opt-${provider.id}`"
            :key="provider.id"
            role="option"
            class="model-picker-item"
            :class="{
              'is-selected': isCurrentSelected(provider),
              'is-disabled': !provider.available,
              'is-focused': focusedIndex === idx
            }"
            :aria-selected="isCurrentSelected(provider)"
            :aria-disabled="!provider.available"
            tabindex="-1"
            @click="provider.available && onSelectProvider(provider.id)"
            @pointermove="provider.available ? (focusedIndex = idx) : null"
          >
            <div class="model-picker-item-main">
              <div class="model-picker-item-headline">
                <span class="model-picker-item-name">{{ provider.display_name || provider.id }}</span>
                <span v-if="provider.is_default" class="model-picker-default-tag">默认</span>
              </div>
              <p class="model-picker-item-desc">
                {{ getProviderDescription(provider) }}
              </p>
            </div>
            <div class="model-picker-item-check" aria-hidden="true">
              <Check v-if="isCurrentSelected(provider)" :size="14" aria-hidden="true" />
            </div>
          </div>
        </div>

        <div class="model-picker-divider" role="separator"></div>

        <!-- Footer Action: Custom API Settings -->
        <div class="model-picker-footer">
          <button
            type="button"
            class="model-picker-footer-btn"
            @click="onOpenCustomFromFooter"
            @keydown="onFooterKeydown"
          >
            <span class="model-picker-footer-left">
              <Settings :size="13" class="model-picker-footer-icon" aria-hidden="true" />
              <span>自有 API 设置 (BYOK)</span>
            </span>
            <span class="model-picker-footer-hint">不耗平台额度</span>
          </button>
        </div>
      </div>
    </transition>
  </div>
</template>

<style scoped>
.model-picker-container {
  position: relative;
  display: inline-block;
  vertical-align: middle;
}

.model-picker-container.is-full-width {
  display: block;
  width: 100%;
}

.model-picker-trigger-group {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.model-picker-trigger-group.is-full-width {
  display: flex;
  width: 100%;
}

.model-picker-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  user-select: none;
}

.model-picker-pill.is-full-width {
  flex: 1;
  width: 100%;
  justify-content: flex-start;
}

.model-picker-caret {
  font-size: 10px;
  opacity: 0.65;
  margin-left: 2px;
  flex-shrink: 0;
  transition: transform 0.15s ease;
}

.model-picker-gear-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--color-text-tertiary);
  font-size: 13px;
  cursor: pointer;
  padding: 0;
  flex-shrink: 0;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.model-picker-gear-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.model-picker-gear-btn:active:not(:disabled) {
  background: var(--color-surface-sunken);
  color: var(--color-text-strong);
}

.model-picker-gear-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.model-picker-gear-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 1px;
}

/* Popover dropdown */
.model-picker-popover {
  position: absolute;
  z-index: 1000;
  width: 284px;
  max-width: calc(100vw - 20px);
  max-height: 420px;
  overflow-y: auto;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-2);
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  box-sizing: border-box;
}

.model-picker-popover:focus {
  outline: none;
}

.model-picker-popover:focus-visible {
  outline: 2px solid transparent;
  box-shadow: var(--focus-ring), var(--shadow-2);
}

.model-picker-popover.placement-bottom {
  top: calc(100% + 5px);
  left: 0;
}

.model-picker-popover.placement-top {
  bottom: calc(100% + 5px);
  left: 0;
}

.model-picker-popover.align-right {
  left: auto;
  right: 0;
}

.model-picker-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 8px 6px;
  border-bottom: 1px solid var(--color-divider);
  margin-bottom: 4px;
}

.model-picker-title {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-tertiary);
  letter-spacing: 0.04em;
}

.model-picker-byok-badge {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: var(--radius-xs);
  background: var(--color-status-ready-soft);
  color: var(--color-status-ready);
  border: 1px solid var(--color-status-ready-border);
}

.model-picker-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  background: var(--color-status-need-soft);
  border: 1px solid var(--color-status-need-border);
  border-radius: var(--radius-sm);
  padding: 6px 8px;
  margin-bottom: 4px;
  font-size: 11px;
  color: var(--color-status-need);
}

.model-picker-alert-msg {
  flex: 1;
  line-height: 1.3;
}

.model-picker-retry-btn {
  background: var(--color-primary);
  color: var(--color-primary-text);
  border: none;
  border-radius: var(--radius-xs);
  padding: 2px 6px;
  font-size: 11px;
  cursor: pointer;
  flex-shrink: 0;
}

.model-picker-retry-btn:hover {
  background: var(--color-primary-hover);
}

.model-picker-retry-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 1px;
}

.model-picker-loading {
  padding: 12px 8px;
  text-align: center;
  font-size: 12px;
  color: var(--color-text-secondary);
}

.model-picker-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.model-picker-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 8px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  user-select: none;
  background: transparent;
  color: var(--color-text);
  transition: background-color 0.12s ease;
  outline: none;
}

.model-picker-item:hover:not(.is-disabled),
.model-picker-item.is-focused:not(.is-disabled) {
  background-color: var(--color-surface-hover);
}

.model-picker-item:focus-visible {
  outline: 2px solid transparent;
  box-shadow: var(--focus-ring);
}

.model-picker-item.is-selected {
  background-color: var(--color-surface-sunken);
}

.model-picker-item.is-disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.model-picker-item-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.model-picker-item-headline {
  display: flex;
  align-items: center;
  gap: 6px;
}

.model-picker-item-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink-900);
}

.model-picker-default-tag {
  font-size: 10px;
  padding: 1px 4px;
  border-radius: 3px;
  background: var(--ink-100);
  color: var(--ink-700);
  font-weight: normal;
}

.model-picker-item-desc {
  font-size: 11px;
  color: var(--color-text-secondary);
  line-height: 1.3;
  margin: 0;
  white-space: normal;
}

.model-picker-item.is-disabled .model-picker-item-desc {
  color: var(--gray-500);
}

.model-picker-item-check {
  width: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  color: var(--ink-700);
  flex-shrink: 0;
}

.model-picker-divider {
  border: none;
  height: 1px;
  background-color: var(--color-divider);
  margin: 4px 0;
}

.model-picker-footer {
  padding-top: 2px;
}

.model-picker-footer-btn {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 8px;
  border: none;
  background: transparent;
  border-radius: 6px;
  font-size: 12px;
  color: var(--ink-700);
  cursor: pointer;
  text-align: left;
  transition: background-color 0.12s ease;
}

.model-picker-footer-btn:hover {
  background-color: var(--color-surface-hover);
}

.model-picker-footer-btn:active {
  background-color: var(--color-surface-sunken);
}

.model-picker-footer-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 1px;
}

.model-picker-footer-left {
  display: flex;
  align-items: center;
  gap: 5px;
  font-weight: 500;
}

.model-picker-footer-icon {
  font-size: 12px;
  opacity: 0.8;
}

.model-picker-footer-hint {
  font-size: 10px;
  color: var(--color-text-tertiary);
}

/* Transitions */
.model-popover-fade-enter-active,
.model-popover-fade-leave-active {
  transition: opacity 0.15s ease, transform 0.15s ease;
}

.model-popover-fade-enter-from,
.model-popover-fade-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@media (max-width: 640px), (hover: none) and (pointer: coarse) {
  .model-picker-pill {
    min-width: 40px;
    min-height: 40px;
  }
  .model-picker-gear-btn {
    width: 40px;
    height: 40px;
    min-width: 40px;
    min-height: 40px;
  }
}

@media (max-width: 640px) {
  .model-picker-trigger-group {
    gap: 2px;
  }
  .model-picker-popover {
    width: 270px;
  }
}

@media (max-width: 360px) {
  .model-picker-popover {
    width: 250px;
    padding: 5px;
  }
  .model-picker-item {
    padding: 6px;
  }
  .model-picker-item-name {
    font-size: 12px;
  }
  .model-picker-item-desc {
    font-size: 10px;
  }
}
</style>
