export interface ComposerKeyboardEventLike {
  key?: string;
  shiftKey?: boolean;
  ctrlKey?: boolean;
  metaKey?: boolean;
  altKey?: boolean;
  repeat?: boolean;
  isComposing?: boolean;
  keyCode?: number;
  which?: number;
}

export const DEFAULT_COMPOSITION_LOCKOUT_MS = 200;

export interface CompositionTracker {
  readonly isComposing: boolean;
  readonly lastEndedAt: number;
  onCompositionStart: () => void;
  onCompositionEnd: () => void;
  reset: () => void;
  destroy: () => void;
  isRecentlyEnded: (windowMs?: number, now?: number) => boolean;
}

export function createCompositionTracker(
  lockoutMs: number = DEFAULT_COMPOSITION_LOCKOUT_MS
): CompositionTracker {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let composing = false;
  let lastEnded = 0;

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const reset = () => {
    clearTimer();
    composing = false;
    lastEnded = 0;
  };

  const onCompositionStart = () => {
    clearTimer();
    composing = true;
    lastEnded = 0;
  };

  const onCompositionEnd = () => {
    clearTimer();
    composing = false;
    lastEnded = Date.now();
    timer = setTimeout(() => {
      lastEnded = 0;
      timer = null;
    }, lockoutMs);
  };

  const isRecentlyEnded = (
    windowMs: number = lockoutMs,
    now: number = Date.now()
  ): boolean => {
    if (lastEnded <= 0) return false;
    const elapsed = now - lastEnded;
    return elapsed >= 0 && elapsed < windowMs;
  };

  return {
    get isComposing() {
      return composing;
    },
    get lastEndedAt() {
      return lastEnded;
    },
    onCompositionStart,
    onCompositionEnd,
    reset,
    destroy: reset,
    isRecentlyEnded,
  };
}

export type CompositionStateParam =
  | boolean
  | {
      isComposing?: boolean;
      lastEndedAt?: number;
      isRecentlyEnded?: (windowMs?: number, now?: number) => boolean;
    }
  | null
  | undefined;

export function shouldSubmitComposer(
  event?: ComposerKeyboardEventLike | null,
  isComposingState: CompositionStateParam = false,
  lastEndedAt = 0,
  lockoutMs: number = DEFAULT_COMPOSITION_LOCKOUT_MS,
  now: number = Date.now()
): boolean {
  if (!event || event.repeat) return false;
  if (event.isComposing || event.keyCode === 229 || event.which === 229) return false;

  let activeComposing = false;
  let endedAt = lastEndedAt;

  if (typeof isComposingState === 'boolean') {
    activeComposing = isComposingState;
  } else if (isComposingState && typeof isComposingState === 'object') {
    activeComposing = Boolean(isComposingState.isComposing);
    if (typeof isComposingState.isRecentlyEnded === 'function') {
      if (isComposingState.isRecentlyEnded(lockoutMs, now)) return false;
    }
    if (typeof isComposingState.lastEndedAt === 'number') {
      endedAt = isComposingState.lastEndedAt;
    }
  }

  if (activeComposing) return false;
  if (endedAt > 0) {
    const elapsed = now - endedAt;
    if (elapsed >= 0 && elapsed < lockoutMs) return false;
  }

  if (event.key !== 'Enter') return false;
  if (event.shiftKey || event.altKey) return false;
  return true;
}
