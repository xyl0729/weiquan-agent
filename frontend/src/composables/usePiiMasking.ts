import { computed, onScopeDispose, ref, watch, type Ref } from 'vue';
import { formatPiiMaskSummary, maskPii } from '@/utils/piiMasker';

export function usePiiMasking(text: Ref<string>, scope: () => string) {
  const notice = ref('');
  const snapshot = ref<{ original: string; masked: string } | null>(null);
  const canUndo = computed(() => snapshot.value !== null && text.value === snapshot.value.masked);

  function clear() {
    snapshot.value = null;
    notice.value = '';
  }

  watch(text, value => {
    if (value !== snapshot.value?.masked) clear();
  }, { flush: 'sync' });
  watch(scope, clear, { flush: 'sync' });
  onScopeDispose(clear);

  function mask() {
    if (!text.value.trim() || canUndo.value) return;
    const result = maskPii(text.value);
    notice.value = formatPiiMaskSummary(result.counts);
    if (result.changed) {
      snapshot.value = { original: text.value, masked: result.maskedText };
      text.value = result.maskedText;
    }
  }

  function undo() {
    const original = canUndo.value ? snapshot.value?.original : undefined;
    clear();
    if (original !== undefined) text.value = original;
  }

  return { notice, canUndo, mask, undo };
}
