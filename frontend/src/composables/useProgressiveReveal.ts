import { computed, getCurrentInstance, onBeforeUnmount, ref, watch } from 'vue';

export interface MediaQueryLike {
  matches: boolean;
  addEventListener?: (type: 'change', listener: (event: { matches: boolean }) => void) => void;
  removeEventListener?: (type: 'change', listener: (event: { matches: boolean }) => void) => void;
}

export interface ProgressiveRevealOptions {
  /** Stable identity for the message/turn being revealed (prevents accidental replay). */
  key: () => string;
  /** Whether smooth progressive reveal is allowed for this message (live finalized turns only). */
  enabled: () => boolean;
  /** Total Unicode code-point count of the narrative text to reveal. */
  totalChars: () => number;
  /** Invoked once when reveal finishes naturally or via skip(). */
  onComplete?: () => void;
  /** Injectable runtime primitives for deterministic tests. */
  requestFrame?: (cb: (timestamp: number) => void) => number;
  cancelFrame?: (handle: number) => void;
  now?: () => number;
  matchMedia?: (query: string) => MediaQueryLike | null;
}

export const MIN_REVEAL_CHARS = 12;
export const INITIAL_VISIBLE_CHARS = 6;
const CHARS_PER_SECOND = 160;
const MIN_DURATION_MS = 550;
const MAX_DURATION_MS = 2200;

export function countCodePoints(text: string | null | undefined): number {
  if (!text) return 0;
  return Array.from(text).length;
}

export function splitTextByCodePoints(
  text: string | null | undefined,
  visibleChars: number | null | undefined,
): { visible: string; pending: string } | null {
  if (!text || visibleChars === null || visibleChars === undefined) return null;
  const chars = Array.from(text);
  if (visibleChars >= chars.length) return null;
  const clamped = Math.max(0, Math.floor(visibleChars));
  return {
    visible: chars.slice(0, clamped).join(''),
    pending: chars.slice(clamped).join(''),
  };
}

function defaultMatchMedia(query: string): MediaQueryLike | null {
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia(query);
  }
  return null;
}

function defaultRequestFrame(cb: (timestamp: number) => void): number {
  if (typeof globalThis.requestAnimationFrame === 'function') {
    return globalThis.requestAnimationFrame(cb);
  }
  return Number(setTimeout(() => cb(Date.now()), 16));
}

function defaultCancelFrame(handle: number): void {
  if (typeof globalThis.cancelAnimationFrame === 'function') {
    globalThis.cancelAnimationFrame(handle);
    return;
  }
  clearTimeout(handle);
}

function defaultNow(): number {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
    return performance.now();
  }
  return Date.now();
}

/**
 * Smooth, skippable progressive character reveal for freshly received finalized turns.
 * - Never runs on historical turns or page reload (controlled by `enabled()`).
 * - Immediately displays full text when `prefers-reduced-motion: reduce` is active.
 * - Cleans up `requestAnimationFrame` and media listeners on skip, disable, key change, or unmount.
 */
export function useProgressiveReveal(options: ProgressiveRevealOptions) {
  const reqFrame = options.requestFrame ?? defaultRequestFrame;
  const cancelFrame = options.cancelFrame ?? defaultCancelFrame;
  const getNow = options.now ?? defaultNow;
  const queryMedia = options.matchMedia ?? defaultMatchMedia;

  const isRevealing = ref(false);
  /** `null` means show complete text without splitting. */
  const revealedChars = ref<number | null>(null);

  let rafId: number | null = null;
  let activeMedia: MediaQueryLike | null = null;
  let mediaListener: ((event: { matches: boolean }) => void) | null = null;
  const completedKeys = new Set<string>();
  let disposed = false;

  function stopFrame() {
    if (rafId !== null) {
      cancelFrame(rafId);
      rafId = null;
    }
  }

  function detachMedia() {
    if (activeMedia && mediaListener && typeof activeMedia.removeEventListener === 'function') {
      activeMedia.removeEventListener('change', mediaListener);
    }
    activeMedia = null;
    mediaListener = null;
  }

  function finish(notify: boolean) {
    stopFrame();
    detachMedia();
    const key = options.key();
    if (key) completedKeys.add(key);
    const wasRevealing = isRevealing.value;
    isRevealing.value = false;
    revealedChars.value = null;
    if (notify && wasRevealing) {
      options.onComplete?.();
    }
  }

  function skip() {
    finish(true);
  }

  function dispose() {
    disposed = true;
    stopFrame();
    detachMedia();
    isRevealing.value = false;
    revealedChars.value = null;
  }

  function startIfEligible() {
    stopFrame();
    detachMedia();
    if (disposed) return;

    const key = options.key();
    const enabled = options.enabled();
    const total = Math.max(0, Math.floor(options.totalChars()));

    if (!enabled || !key || completedKeys.has(key) || total <= MIN_REVEAL_CHARS) {
      isRevealing.value = false;
      revealedChars.value = null;
      return;
    }

    const media = queryMedia('(prefers-reduced-motion: reduce)');
    if (media?.matches) {
      completedKeys.add(key);
      isRevealing.value = false;
      revealedChars.value = null;
      options.onComplete?.();
      return;
    }

    // In SSR (no window and no injected requestFrame), always render complete text immediately.
    if (typeof window === 'undefined' && !options.requestFrame) {
      isRevealing.value = false;
      revealedChars.value = null;
      return;
    }

    const initial = Math.min(total, INITIAL_VISIBLE_CHARS);
    const remaining = total - initial;
    const durationMs = Math.min(
      MAX_DURATION_MS,
      Math.max(MIN_DURATION_MS, Math.round((remaining / CHARS_PER_SECOND) * 1000)),
    );
    const startTime = getNow();

    isRevealing.value = true;
    revealedChars.value = initial;

    if (media && typeof media.addEventListener === 'function') {
      activeMedia = media;
      mediaListener = (event: { matches: boolean }) => {
        if (event.matches) {
          finish(true);
        }
      };
      media.addEventListener('change', mediaListener);
    }

    const step = (timestamp: number) => {
      rafId = null;
      if (disposed || !isRevealing.value) return;
      const current = Number.isFinite(timestamp) && timestamp >= startTime ? timestamp : getNow();
      const elapsed = Math.max(0, current - startTime);
      const progress = Math.min(1, elapsed / durationMs);
      const nextCount = Math.min(total, initial + Math.floor(progress * remaining));
      if (progress >= 1 || nextCount >= total) {
        finish(true);
        return;
      }
      if (revealedChars.value === null || nextCount > revealedChars.value) {
        revealedChars.value = nextCount;
      }
      rafId = reqFrame(step);
    };

    rafId = reqFrame(step);
  }

  const stopWatch = watch(
    [() => options.key(), () => options.enabled(), () => options.totalChars()],
    ([nextKey, nextEnabled], [prevKey, prevEnabled]) => {
      if (!nextEnabled) {
        if (prevEnabled && isRevealing.value) {
          finish(false);
        } else {
          stopFrame();
          detachMedia();
          isRevealing.value = false;
          revealedChars.value = null;
        }
        return;
      }
      if (nextKey !== prevKey || !isRevealing.value) {
        startIfEligible();
      }
    },
    { immediate: true },
  );

  function destroy() {
    stopWatch();
    dispose();
  }

  if (getCurrentInstance()) {
    onBeforeUnmount(destroy);
  }

  const state = computed<'revealing' | 'complete'>(() =>
    isRevealing.value ? 'revealing' : 'complete',
  );

  return {
    isRevealing,
    revealedChars,
    state,
    skip,
    dispose: destroy,
  };
}

/**
 * Synchronously clears live-turn reveal state whenever the user leaves the
 * consultation view (via tab switch, tool handoff, or browser `popstate`), so
 * returning to the same case never replays an interrupted reveal.
 */
export function useConsultationViewRevealGuard(
  currentView: () => string,
  onLeaveConsultation: () => void,
) {
  const stopWatch = watch(
    currentView,
    (nextView, prevView) => {
      if (prevView === 'consultation' && nextView !== 'consultation') {
        onLeaveConsultation();
      }
    },
    { flush: 'sync' },
  );

  if (getCurrentInstance()) {
    onBeforeUnmount(stopWatch);
  }

  return stopWatch;
}
