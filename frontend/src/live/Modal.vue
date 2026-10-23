<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref, useId } from 'vue';
import { modalStack } from './modalStack';
withDefaults(defineProps<{ title: string; busy?: boolean; drawer?: boolean }>(), { busy: false, drawer: false });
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
onMounted(async () => {
  previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  mounted.value = true; await nextTick();
  if (!active || !panel.value?.parentElement) return;
  release = modalStack.add(panel.value.parentElement);
  (panel.value?.querySelector<HTMLElement>('[data-initial-focus]') ?? panel.value)?.focus();
});
onBeforeUnmount(() => {
  active = false; release?.();
  if (previous?.isConnected && !previous.closest('[inert]')) previous.focus();
});
</script>
<template>
  <Teleport to="body" :disabled="!mounted">
    <div class="live-modal-layer" data-live-modal @click.self="!busy && emit('close')">
      <section ref="panel" class="live-modal" :class="{ 'live-drawer': drawer }" role="dialog" aria-modal="true" :aria-labelledby="titleId" tabindex="-1" @keydown="trap" @keydown.esc.stop.prevent="!busy && emit('close')">
        <header class="live-modal-header"><h2 :id="titleId">{{ title }}</h2><button type="button" class="live-icon-button" :disabled="busy" aria-label="关闭对话框" @click="emit('close')">关闭</button></header>
        <slot />
      </section>
    </div>
  </Teleport>
</template>

