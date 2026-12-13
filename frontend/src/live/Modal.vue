<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref, useId } from 'vue';
import { X } from 'lucide-vue-next';
import { modalStack } from './modalStack';
const props = withDefaults(defineProps<{ title: string; busy?: boolean; drawer?: boolean; compact?: boolean }>(), { busy: false, drawer: false, compact: false });
const emit = defineEmits<{ close: [] }>();
const titleId = useId(); const panel = ref<HTMLElement>(); const mounted = ref(false);
let previous: HTMLElement | null = null; let release: (() => void) | undefined; let active = true;
function trap(event: KeyboardEvent) {
  if (event.key !== 'Tab') return;
  const elements = [...(panel.value?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, [tabindex="0"]') ?? [])].filter(el => el.getClientRects().length && !el.closest('[inert]'));
  const first = elements[0]; const last = elements.at(-1);
  if (!first) { event.preventDefault(); panel.value?.focus(); return; }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === panel.value)) { event.preventDefault(); last?.focus(); }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === panel.value)) { event.preventDefault(); first.focus(); }
}
function isTopInteractiveModal(): boolean {
  if (!active || !panel.value) return false;
  if (panel.value.closest('[inert]') || (panel.value.parentElement as HTMLElement | null)?.inert) return false;
  const layers = document.querySelectorAll<HTMLElement>('.live-modal-layer');
  if (layers.length > 0) {
    const activeLayers = Array.from(layers).filter(l => !(l as any).inert && !l.closest('[inert]'));
    if (activeLayers.length > 0 && activeLayers[activeLayers.length - 1] !== panel.value.parentElement) {
      return false;
    }
  }
  return true;
}
function isImeComposing(event: KeyboardEvent): boolean {
  return Boolean(event.isComposing || event.keyCode === 229 || event.which === 229);
}
function onGlobalKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !isImeComposing(event) && !props.busy && isTopInteractiveModal()) {
    event.stopImmediatePropagation();
    event.preventDefault();
    emit('close');
  }
}
function onPanelKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (isImeComposing(event)) return;
    event.stopPropagation();
    event.preventDefault();
    if (!props.busy) emit('close');
    return;
  }
  trap(event);
}
onMounted(async () => {
  window.addEventListener('keydown', onGlobalKeydown);
  previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  mounted.value = true; await nextTick();
  if (!active || !panel.value?.parentElement) return;
  release = modalStack.add(panel.value.parentElement);
  (panel.value?.querySelector<HTMLElement>('[data-initial-focus]') ?? panel.value)?.focus();
});
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown);
  active = false; release?.();
  if (previous?.isConnected && !previous.closest('[inert]')) previous.focus();
});
</script>
<template>
  <Teleport to="body" :disabled="!mounted">
    <Transition :name="drawer ? 'live-drawer-transition' : 'live-modal-transition'" appear>
      <div class="live-modal-layer" data-live-modal @click.self="!busy && emit('close')">
        <section ref="panel" class="live-modal" :class="{ 'live-drawer': drawer, 'live-modal-compact': compact }" role="dialog" aria-modal="true" :aria-labelledby="titleId" tabindex="-1" @keydown="onPanelKeydown">
          <header class="live-modal-header"><h2 :id="titleId">{{ title }}</h2><button type="button" class="live-icon-button live-modal-close" :disabled="busy" aria-label="关闭对话框" @click="emit('close')"><X :size="17" aria-hidden="true" /></button></header>
          <slot />
        </section>
      </div>
    </Transition>
  </Teleport>
</template>
