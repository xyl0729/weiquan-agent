import { computed, ref, type ComputedRef, type Ref } from 'vue';
import { getBrowserThemeStorage, type ThemeStorageLike } from '@/utils/themeStorage';

export type ThemeMode = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'weiquan.theme.v1';

interface MediaQueryListLike {
  matches: boolean;
  addEventListener?: (type: string, listener: (e: { matches: boolean }) => void) => void;
  removeEventListener?: (type: string, listener: (e: { matches: boolean }) => void) => void;
  addListener?: (listener: (e: { matches: boolean }) => void) => void;
  removeListener?: (listener: (e: { matches: boolean }) => void) => void;
}

interface MetaElementLike {
  setAttribute(name: string, value: string): void;
  getAttribute?(name: string): string | null;
}

interface ComputedStyleLike {
  getPropertyValue(property: string): string;
}

interface DocumentLike {
  documentElement: {
    setAttribute(name: string, value: string): void;
    getAttribute(name: string): string | null;
  };
  querySelector?: (selector: string) => MetaElementLike | null;
  defaultView?: {
    getComputedStyle?(el: Element): ComputedStyleLike;
  } | null;
}

export interface ThemeControllerOptions {
  storage?: ThemeStorageLike | null;
  matchMedia?: ((query: string) => MediaQueryListLike) | null;
  doc?: DocumentLike | null;
}

export interface ThemeController {
  mode: Ref<ThemeMode>;
  resolved: ComputedRef<ResolvedTheme>;
  setMode: (next: ThemeMode) => void;
  dispose: () => void;
}

export function parseThemeMode(raw: unknown): ThemeMode {
  if (raw === 'light' || raw === 'dark' || raw === 'system') {
    return raw;
  }
  return 'light';
}

export function resolveTheme(mode: ThemeMode, prefersDark: boolean): ResolvedTheme {
  if (mode === 'dark') return 'dark';
  if (mode === 'light') return 'light';
  return prefersDark ? 'dark' : 'light';
}

function resolveThemeColor(doc: DocumentLike): string | null {
  try {
    if (typeof doc.defaultView?.getComputedStyle === 'function') {
      const computedBg = doc.defaultView
        .getComputedStyle(doc.documentElement as unknown as Element)
        .getPropertyValue('--color-bg')
        .trim();
      if (computedBg) return computedBg;
    } else if (
      typeof window !== 'undefined' &&
      typeof window.getComputedStyle === 'function' &&
      typeof Element !== 'undefined' &&
      doc.documentElement instanceof Element
    ) {
      const computedBg = window
        .getComputedStyle(doc.documentElement)
        .getPropertyValue('--color-bg')
        .trim();
      if (computedBg) return computedBg;
    }
  } catch {
    // Gracefully skip updating meta theme-color when computed CSS tokens are unavailable
  }
  return null;
}

export function applyThemeToDocument(resolved: ResolvedTheme, doc?: DocumentLike | null): void {
  const target = doc ?? (typeof document !== 'undefined' ? document : null);
  if (!target?.documentElement) return;
  target.documentElement.setAttribute('data-theme', resolved);
  if (typeof target.querySelector === 'function') {
    const meta = target.querySelector('meta[name="theme-color"]');
    if (meta && typeof meta.setAttribute === 'function') {
      const tokenColor = resolveThemeColor(target);
      if (tokenColor) {
        meta.setAttribute('content', tokenColor);
      }
    }
  }
}

function safeGetStorage(explicit?: ThemeStorageLike | null): ThemeStorageLike | null {
  if (explicit !== undefined) return explicit;
  return getBrowserThemeStorage();
}

function safeGetMatchMedia(
  explicit?: ((query: string) => MediaQueryListLike) | null
): ((query: string) => MediaQueryListLike) | null {
  if (explicit !== undefined) return explicit;
  try {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return (q: string) => window.matchMedia(q);
    }
  } catch {
    // Ignore
  }
  return null;
}

export function readStoredThemeMode(storage?: ThemeStorageLike | null): ThemeMode {
  const store = safeGetStorage(storage);
  if (!store) return 'light';
  try {
    return parseThemeMode(store.getItem(THEME_STORAGE_KEY));
  } catch {
    return 'light';
  }
}

export function initThemeEarly(options?: ThemeControllerOptions): ResolvedTheme {
  const mode = readStoredThemeMode(options?.storage);
  const mm = safeGetMatchMedia(options?.matchMedia);
  const prefersDark = Boolean(mm?.('(prefers-color-scheme: dark)')?.matches);
  const resolved = resolveTheme(mode, prefersDark);
  applyThemeToDocument(resolved, options?.doc);
  return resolved;
}

export function createThemeController(options: ThemeControllerOptions = {}): ThemeController {
  const store = safeGetStorage(options.storage);
  const mm = safeGetMatchMedia(options.matchMedia);
  const doc = options.doc ?? (typeof document !== 'undefined' ? document : null);

  const mql = mm ? mm('(prefers-color-scheme: dark)') : null;
  const systemDark = ref<boolean>(Boolean(mql?.matches));
  const mode = ref<ThemeMode>(readStoredThemeMode(store));
  const resolved = computed<ResolvedTheme>(() => resolveTheme(mode.value, systemDark.value));

  function syncDom() {
    applyThemeToDocument(resolved.value, doc);
  }

  function setMode(next: ThemeMode) {
    const valid = parseThemeMode(next);
    mode.value = valid;
    if (store) {
      try {
        store.setItem(THEME_STORAGE_KEY, valid);
      } catch {
        // Ignore storage quota or security errors
      }
    }
    syncDom();
  }

  const onMediaChange = (event: { matches: boolean }) => {
    systemDark.value = Boolean(event.matches);
    syncDom();
  };

  if (mql) {
    if (typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', onMediaChange);
    } else if (typeof mql.addListener === 'function') {
      mql.addListener(onMediaChange);
    }
  }

  syncDom();

  let disposed = false;
  function dispose() {
    if (disposed) return;
    disposed = true;
    if (mql) {
      if (typeof mql.removeEventListener === 'function') {
        mql.removeEventListener('change', onMediaChange);
      } else if (typeof mql.removeListener === 'function') {
        mql.removeListener(onMediaChange);
      }
    }
  }

  return {
    mode,
    resolved,
    setMode,
    dispose,
  };
}
