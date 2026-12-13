export const MAX_TIMEOUT_DELAY_MS = 2_147_483_000; // Strictly < 2_147_483_647 (32-bit signed int max)
export const DEFAULT_QUOTA_RESET_BACKOFF_MS = [5_000, 15_000, 60_000, 180_000] as const;
export const DEFAULT_VISIBILITY_COOLDOWN_MS = 30_000;

export interface QuotaResetSchedulerOptions {
  refresh: () => Promise<unknown>;
  getDayResetsAt: () => string | null;
  isAccountActive: () => boolean;
  now?: () => number;
  setTimer?: (fn: () => void, ms: number) => ReturnType<typeof setTimeout>;
  clearTimer?: (id: ReturnType<typeof setTimeout>) => void;
  backoffMs?: readonly number[];
  initialOverdueDelayMs?: number;
  visibilityCooldownMs?: number;
}

export function clampTimeoutDelay(ms: number): number {
  if (!Number.isFinite(ms) || ms <= 1_000) return 1_000;
  return Math.min(Math.floor(ms), MAX_TIMEOUT_DELAY_MS);
}

/**
 * Schedules account midnight quota refreshes with:
 * - 32-bit setTimeout overflow clamping (< 2_147_483_647 ms)
 * - Exponential backoff and bounded max retries when `day_resets_at` stays unchanged (clock skew)
 * - Automatic stop once exhausted for a given `day_resets_at` or when identity leaves `'account'`
 */
export function createQuotaResetScheduler(options: QuotaResetSchedulerOptions) {
  const now = options.now ?? (() => Date.now());
  const setTimer = options.setTimer ?? ((fn, ms) => globalThis.setTimeout(fn, ms));
  const clearTimer = options.clearTimer ?? ((id) => globalThis.clearTimeout(id));
  const backoffMs = options.backoffMs ?? DEFAULT_QUOTA_RESET_BACKOFF_MS;
  const initialOverdueDelayMs = options.initialOverdueDelayMs ?? 1_000;
  const visibilityCooldownMs = options.visibilityCooldownMs ?? DEFAULT_VISIBILITY_COOLDOWN_MS;

  let timer: ReturnType<typeof setTimeout> | null = null;
  let trackedResetAt: string | null = null;
  let exhaustedResetAt: string | null = null;
  let unchangedRetries = 0;
  let inFlight = false;
  let disposed = false;
  let lastRefreshAttemptAt = 0;

  function cancelTimer() {
    if (timer !== null) {
      clearTimer(timer);
      timer = null;
    }
  }

  function scheduleForCurrent() {
    cancelTimer();
    if (disposed || !options.isAccountActive() || !trackedResetAt) return;
    if (exhaustedResetAt === trackedResetAt) return;

    const targetResetAt = trackedResetAt;
    const resetsAt = Date.parse(targetResetAt);
    if (!Number.isFinite(resetsAt)) return;

    const remaining = resetsAt - now();
    if (remaining > MAX_TIMEOUT_DELAY_MS) {
      timer = setTimer(() => {
        timer = null;
        if (!disposed && options.isAccountActive() && trackedResetAt === targetResetAt) {
          scheduleForCurrent();
        }
      }, MAX_TIMEOUT_DELAY_MS);
      return;
    }

    let delayMs: number;
    if (remaining > 0) {
      delayMs = clampTimeoutDelay(remaining + 10);
    } else if (unchangedRetries === 0) {
      delayMs = clampTimeoutDelay(initialOverdueDelayMs);
    } else if (unchangedRetries <= backoffMs.length) {
      delayMs = clampTimeoutDelay(backoffMs[unchangedRetries - 1] ?? 60_000);
    } else {
      exhaustedResetAt = targetResetAt;
      return;
    }

    timer = setTimer(() => {
      timer = null;
      void runRefresh(targetResetAt);
    }, delayMs);
  }

  async function runRefresh(targetResetAt: string) {
    if (disposed || inFlight || !options.isAccountActive() || trackedResetAt !== targetResetAt) {
      return;
    }
    inFlight = true;
    lastRefreshAttemptAt = now();
    try {
      await options.refresh();
    } finally {
      inFlight = false;
    }

    if (disposed || !options.isAccountActive() || trackedResetAt !== targetResetAt) {
      return;
    }

    const latestResetAt = options.getDayResetsAt();
    if (latestResetAt && latestResetAt !== targetResetAt) {
      trackedResetAt = latestResetAt;
      unchangedRetries = 0;
      exhaustedResetAt = null;
      scheduleForCurrent();
      return;
    }

    unchangedRetries += 1;
    if (unchangedRetries > backoffMs.length) {
      exhaustedResetAt = targetResetAt;
      cancelTimer();
      return;
    }
    scheduleForCurrent();
  }

  function sync(dayResetsAt: string | null) {
    if (disposed) return;
    if (!options.isAccountActive() || !dayResetsAt) {
      cancelTimer();
      trackedResetAt = null;
      unchangedRetries = 0;
      if (!options.isAccountActive()) {
        exhaustedResetAt = null;
      }
      return;
    }

    const resetsAt = Date.parse(dayResetsAt);
    if (!Number.isFinite(resetsAt)) {
      cancelTimer();
      trackedResetAt = null;
      return;
    }

    if (dayResetsAt !== trackedResetAt) {
      trackedResetAt = dayResetsAt;
      if (dayResetsAt !== exhaustedResetAt) {
        unchangedRetries = 0;
        exhaustedResetAt = null;
      }
    }

    if (exhaustedResetAt === dayResetsAt) {
      cancelTimer();
      return;
    }

    if (!inFlight) {
      scheduleForCurrent();
    }
  }

  function onVisibilityVisible() {
    if (disposed || inFlight || !options.isAccountActive()) return;
    const currentResetAt = options.getDayResetsAt();
    const isOverdue = !currentResetAt || (Number.isFinite(Date.parse(currentResetAt)) && Date.parse(currentResetAt) <= now());
    if (!isOverdue) return;
    if (lastRefreshAttemptAt > 0 && now() - lastRefreshAttemptAt < visibilityCooldownMs) return;
    lastRefreshAttemptAt = now();
    void options.refresh();
  }

  function stop() {
    disposed = true;
    cancelTimer();
  }

  return {
    sync,
    onVisibilityVisible,
    stop,
    getState: () => ({
      trackedResetAt,
      exhaustedResetAt,
      unchangedRetries,
      hasPendingTimer: timer !== null,
    }),
  };
}
