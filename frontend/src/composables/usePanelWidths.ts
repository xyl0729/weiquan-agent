import { ref, computed, watch } from 'vue';

export const DEFAULT_LEFT_WIDTH = 264;
export const DEFAULT_RIGHT_WIDTH = 340;
export const MIN_LEFT_WIDTH = 220;
export const MAX_LEFT_WIDTH = 420;
export const MIN_RIGHT_WIDTH = 260;
export const MAX_RIGHT_WIDTH = 520;
export const MIN_MAIN_WIDTH = 480;
export const ICON_RAIL_WIDTH = 52;

export const STORAGE_KEY_LEFT = 'weiquan_history_width';
export const STORAGE_KEY_RIGHT = 'weiquan_summary_width';
export const STORAGE_KEY_COMBINED = 'weiquan_panel_widths';

export function clamp(val: number, min: number, max: number): number {
  if (min > max) return min;
  return Math.min(Math.max(val, min), max);
}

export function loadSavedWidths(): { left: number; right: number } {
  let left = DEFAULT_LEFT_WIDTH;
  let right = DEFAULT_RIGHT_WIDTH;

  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      const savedLeftStr = window.localStorage.getItem(STORAGE_KEY_LEFT);
      if (savedLeftStr !== null) {
        const parsed = Number(savedLeftStr);
        if (Number.isFinite(parsed) && parsed >= MIN_LEFT_WIDTH && parsed <= MAX_LEFT_WIDTH) {
          left = parsed;
        }
      }

      const savedRightStr = window.localStorage.getItem(STORAGE_KEY_RIGHT);
      if (savedRightStr !== null) {
        const parsed = Number(savedRightStr);
        if (Number.isFinite(parsed) && parsed >= MIN_RIGHT_WIDTH && parsed <= MAX_RIGHT_WIDTH) {
          right = parsed;
        }
      }

      if (savedLeftStr === null || savedRightStr === null) {
        const combinedStr = window.localStorage.getItem(STORAGE_KEY_COMBINED);
        if (combinedStr) {
          const parsed = JSON.parse(combinedStr);
          if (parsed && typeof parsed === 'object') {
            if (
              savedLeftStr === null &&
              Number.isFinite(parsed.left) &&
              parsed.left >= MIN_LEFT_WIDTH &&
              parsed.left <= MAX_LEFT_WIDTH
            ) {
              left = parsed.left;
            }
            if (
              savedRightStr === null &&
              Number.isFinite(parsed.right) &&
              parsed.right >= MIN_RIGHT_WIDTH &&
              parsed.right <= MAX_RIGHT_WIDTH
            ) {
              right = parsed.right;
            }
          }
        }
      }
    }
  } catch {
    // Graceful fallback if storage disabled or unavailable
  }

  return { left, right };
}

export function saveWidthsToStorage(left: number, right: number): void {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      const roundedLeft = Math.round(left);
      const roundedRight = Math.round(right);
      window.localStorage.setItem(STORAGE_KEY_LEFT, String(roundedLeft));
      window.localStorage.setItem(STORAGE_KEY_RIGHT, String(roundedRight));
      window.localStorage.setItem(
        STORAGE_KEY_COMBINED,
        JSON.stringify({ left: roundedLeft, right: roundedRight })
      );
    }
  } catch {
    // Ignore storage quota or security errors
  }
}

export interface UsePanelWidthsOptions {
  hasConversation?: () => boolean;
}

export function usePanelWidths(options?: UsePanelWidthsOptions) {
  const saved = loadSavedWidths();
  const preferredLeftWidth = ref<number>(saved.left);
  const preferredRightWidth = ref<number>(saved.right);

  const windowWidth = ref<number>(
    typeof window !== 'undefined' ? window.innerWidth : 1440
  );

  const isDragging = ref<'left' | 'right' | null>(null);

  function updateWindowWidth() {
    if (typeof window !== 'undefined') {
      windowWidth.value = window.innerWidth;
    }
  }

  const hasRightPanel = computed(() => {
    let hasConv = true;
    if (options && typeof options.hasConversation === 'function') {
      try {
        hasConv = Boolean(options.hasConversation());
      } catch {
        hasConv = false;
      }
    }
    return windowWidth.value >= 1200 && hasConv;
  });

  const hasLeftPanel = computed(() => {
    return windowWidth.value > 900;
  });

  const railWidth = computed(() => {
    return windowWidth.value > 900 ? ICON_RAIL_WIDTH : 0;
  });

  const maxLeftWidth = computed(() => {
    const w = windowWidth.value;
    const reserved = railWidth.value + MIN_MAIN_WIDTH;
    if (!hasRightPanel.value) {
      return clamp(w - reserved, MIN_LEFT_WIDTH, MAX_LEFT_WIDTH);
    }
    const currentRight = clamp(preferredRightWidth.value, MIN_RIGHT_WIDTH, MAX_RIGHT_WIDTH);
    return clamp(w - reserved - currentRight, MIN_LEFT_WIDTH, MAX_LEFT_WIDTH);
  });

  const maxRightWidth = computed(() => {
    const w = windowWidth.value;
    const reserved = railWidth.value + MIN_MAIN_WIDTH;
    const currentLeft = clamp(preferredLeftWidth.value, MIN_LEFT_WIDTH, MAX_LEFT_WIDTH);
    return clamp(w - reserved - currentLeft, MIN_RIGHT_WIDTH, MAX_RIGHT_WIDTH);
  });

  const effectiveLeftWidth = computed(() => {
    return clamp(preferredLeftWidth.value, MIN_LEFT_WIDTH, maxLeftWidth.value);
  });

  const effectiveRightWidth = computed(() => {
    return clamp(preferredRightWidth.value, MIN_RIGHT_WIDTH, maxRightWidth.value);
  });

  function updateCssVariables() {
    if (typeof document !== 'undefined') {
      if (typeof document.querySelector === 'function') {
        try {
          const layout = document.querySelector('.live-layout') as HTMLElement | null;
          if (layout && layout.style && typeof layout.style.setProperty === 'function') {
            layout.style.setProperty('--history-width', `${effectiveLeftWidth.value}px`);
            layout.style.setProperty('--summary-width', `${effectiveRightWidth.value}px`);
          }
        } catch {
          // ignore selector errors
        }
      }
      if (
        document.documentElement &&
        document.documentElement.style &&
        typeof document.documentElement.style.setProperty === 'function'
      ) {
        try {
          document.documentElement.style.setProperty('--history-width', `${effectiveLeftWidth.value}px`);
          document.documentElement.style.setProperty('--summary-width', `${effectiveRightWidth.value}px`);
        } catch {
          // ignore style errors
        }
      }
    }
  }

  watch([effectiveLeftWidth, effectiveRightWidth], updateCssVariables, { immediate: true });

  let activePointerId: number | null = null;
  let activeTarget: HTMLElement | null = null;
  let startPointerX = 0;
  let startWidth = 0;
  let prevCursor = '';
  let prevUserSelect = '';

  function onPointerDown(side: 'left' | 'right', e: any) {
    if (e.button !== undefined && e.button !== 0 && e.pointerType === 'mouse') return;

    activePointerId = e.pointerId ?? null;
    activeTarget = (e.currentTarget as HTMLElement) || null;

    const pid = activePointerId;
    if (
      activeTarget &&
      pid !== null &&
      typeof activeTarget.setPointerCapture === 'function'
    ) {
      try {
        activeTarget.setPointerCapture(pid);
      } catch {
        // ignore capture errors
      }
    }

    isDragging.value = side;
    startPointerX = e.clientX ?? 0;
    startWidth = side === 'left' ? effectiveLeftWidth.value : effectiveRightWidth.value;

    if (typeof document !== 'undefined' && document.body && document.body.style) {
      prevCursor = document.body.style.cursor || '';
      prevUserSelect = document.body.style.userSelect || '';
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
    }

    if (typeof window !== 'undefined') {
      window.addEventListener('pointermove', onPointerMove);
      window.addEventListener('pointerup', onPointerUp);
      window.addEventListener('pointercancel', onPointerCancel);
    }
  }

  function onPointerMove(e: any) {
    if (!isDragging.value) return;
    if (e && e.pointerId !== undefined && activePointerId !== null && e.pointerId !== activePointerId) {
      return;
    }

    if (isDragging.value === 'left') {
      const delta = (e.clientX ?? 0) - startPointerX;
      const target = startWidth + delta;
      preferredLeftWidth.value = clamp(target, MIN_LEFT_WIDTH, maxLeftWidth.value);
    } else if (isDragging.value === 'right') {
      // Right splitter: dragging to the left increases width!
      const delta = startPointerX - (e.clientX ?? 0);
      const target = startWidth + delta;
      preferredRightWidth.value = clamp(target, MIN_RIGHT_WIDTH, maxRightWidth.value);
    }
  }

  function stopDragging(e?: any) {
    if (e && e.pointerId !== undefined && activePointerId !== null && e.pointerId !== activePointerId) {
      return;
    }
    if (!isDragging.value) return;
    isDragging.value = null;

    if (typeof window !== 'undefined') {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerCancel);
    }

    if (typeof document !== 'undefined' && document.body && document.body.style) {
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevUserSelect;
    }

    const pid = activePointerId;
    if (activeTarget && pid !== null && typeof activeTarget.releasePointerCapture === 'function') {
      try {
        if (typeof activeTarget.hasPointerCapture === 'function') {
          if (activeTarget.hasPointerCapture(pid)) {
            activeTarget.releasePointerCapture(pid);
          }
        } else {
          activeTarget.releasePointerCapture(pid);
        }
      } catch {
        // ignore
      }
    }
    activeTarget = null;
    activePointerId = null;

    saveWidthsToStorage(preferredLeftWidth.value, preferredRightWidth.value);
  }

  function onPointerUp(e: any) {
    stopDragging(e);
  }

  function onPointerCancel(e: any) {
    stopDragging(e);
  }

  function onLostPointerCapture(e: any) {
    stopDragging(e);
  }

  function onKeyDown(side: 'left' | 'right', e: KeyboardEvent) {
    if (side === 'left') {
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        stepWidth('left', -10);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        stepWidth('left', 10);
      } else if (e.key === 'Home') {
        e.preventDefault();
        setWidth('left', MIN_LEFT_WIDTH);
      } else if (e.key === 'End') {
        e.preventDefault();
        setWidth('left', maxLeftWidth.value);
      }
    } else {
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        stepWidth('right', 10);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        stepWidth('right', -10);
      } else if (e.key === 'Home') {
        e.preventDefault();
        setWidth('right', MIN_RIGHT_WIDTH);
      } else if (e.key === 'End') {
        e.preventDefault();
        setWidth('right', maxRightWidth.value);
      }
    }
  }

  function stepWidth(side: 'left' | 'right', step: number) {
    if (side === 'left') {
      const next = clamp(effectiveLeftWidth.value + step, MIN_LEFT_WIDTH, maxLeftWidth.value);
      preferredLeftWidth.value = next;
    } else {
      const next = clamp(effectiveRightWidth.value + step, MIN_RIGHT_WIDTH, maxRightWidth.value);
      preferredRightWidth.value = next;
    }
    saveWidthsToStorage(preferredLeftWidth.value, preferredRightWidth.value);
  }

  function setWidth(side: 'left' | 'right', val: number) {
    if (side === 'left') {
      preferredLeftWidth.value = clamp(val, MIN_LEFT_WIDTH, maxLeftWidth.value);
    } else {
      preferredRightWidth.value = clamp(val, MIN_RIGHT_WIDTH, maxRightWidth.value);
    }
    saveWidthsToStorage(preferredLeftWidth.value, preferredRightWidth.value);
  }

  function resetDefault(side: 'left' | 'right') {
    if (side === 'left') {
      preferredLeftWidth.value = DEFAULT_LEFT_WIDTH;
    } else {
      preferredRightWidth.value = DEFAULT_RIGHT_WIDTH;
    }
    saveWidthsToStorage(preferredLeftWidth.value, preferredRightWidth.value);
  }

  if (typeof window !== 'undefined') {
    window.addEventListener('resize', updateWindowWidth);
  }

  function destroy() {
    stopDragging();
    if (typeof window !== 'undefined') {
      window.removeEventListener('resize', updateWindowWidth);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerCancel);
    }
    if (typeof document !== 'undefined' && document.body && document.body.style) {
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevUserSelect;
    }
    if (
      typeof document !== 'undefined' &&
      document.documentElement &&
      document.documentElement.style &&
      typeof document.documentElement.style.removeProperty === 'function'
    ) {
      document.documentElement.style.removeProperty('--history-width');
      document.documentElement.style.removeProperty('--summary-width');
    }
  }

  return {
    DEFAULT_LEFT_WIDTH,
    DEFAULT_RIGHT_WIDTH,
    MIN_LEFT_WIDTH,
    MAX_LEFT_WIDTH,
    MIN_RIGHT_WIDTH,
    MAX_RIGHT_WIDTH,
    MIN_MAIN_WIDTH,
    preferredLeftWidth,
    preferredRightWidth,
    effectiveLeftWidth,
    effectiveRightWidth,
    maxLeftWidth,
    maxRightWidth,
    isDragging,
    hasLeftPanel,
    hasRightPanel,
    windowWidth,
    updateWindowWidth,
    onPointerDown,
    onPointerMove,
    onPointerUp,
    onPointerCancel,
    onLostPointerCapture,
    onKeyDown,
    stepWidth,
    setWidth,
    resetDefault,
    destroy,
  };
}
