import type { ToolType } from '@/utils/workspace-groups';

export type RouteView = 'consultation' | 'tools';

export interface UrlAppState {
  view: RouteView;
  tool: ToolType | null;
  caseId: string | null;
}

const VALID_TOOLS: ReadonlySet<ToolType> = new Set<ToolType>([
  'laws',
  'calculators',
  'channels',
  'materials',
  'documents',
  'skills',
  'crosscheck',
  'comparison',
  'timeline',
  'issues',
  'evidence-gaps',
  'reply-analysis',
  'negotiation',
]);

const CASE_ID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function isValidToolType(value: string | null | undefined): value is ToolType {
  return typeof value === 'string' && VALID_TOOLS.has(value as ToolType);
}

export function isValidCaseId(value: string | null | undefined): value is string {
  return typeof value === 'string' && CASE_ID_PATTERN.test(value.trim());
}

/**
 * Parse URL query parameters into normalized application state.
 * Clean `/` yields `{ view: 'consultation', tool: null, caseId: null }`.
 */
export function parseUrlState(search: string): UrlAppState {
  const params = new URLSearchParams(search.startsWith('?') ? search : `?${search}`);
  const rawView = params.get('view');
  const rawTool = params.get('tool');
  const rawCase = params.get('case');

  const validTool = isValidToolType(rawTool) ? rawTool : null;
  const validCaseId = isValidCaseId(rawCase) ? rawCase.trim() : null;

  if (rawView === 'tools' || (rawView !== 'consultation' && rawView !== 'home' && validTool !== null)) {
    return {
      view: 'tools',
      tool: validTool ?? 'laws',
      caseId: validCaseId,
    };
  }

  return {
    view: 'consultation',
    tool: null,
    caseId: validCaseId,
  };
}

/**
 * Build a relative URL (`pathname + search + hash`) representing the given state.
 * Preserves unrelated query params (e.g. dev flags) and strips default consultation/home params
 * so Home stays at clean `/`.
 */
export function buildUrlForState(state: UrlAppState, currentHref = 'http://localhost/'): string {
  const url = new URL(currentHref, 'http://localhost');

  if (state.view === 'tools') {
    url.searchParams.set('view', 'tools');
    url.searchParams.set('tool', isValidToolType(state.tool) ? state.tool : 'laws');
  } else {
    url.searchParams.delete('view');
    url.searchParams.delete('tool');
  }

  if (isValidCaseId(state.caseId)) {
    url.searchParams.set('case', state.caseId.trim());
  } else {
    url.searchParams.delete('case');
  }

  const searchStr = url.searchParams.toString();
  return `${url.pathname}${searchStr ? `?${searchStr}` : ''}${url.hash}`;
}

export interface UrlStateSyncOptions {
  win?: Pick<Window, 'location' | 'history' | 'addEventListener' | 'removeEventListener'>;
}

export function createUrlStateSync(options: UrlStateSyncOptions = {}) {
  const getWin = () => options.win ?? (typeof window !== 'undefined' ? window : undefined);
  let listener: ((event: PopStateEvent) => void) | null = null;

  function readCurrent(): UrlAppState {
    const win = getWin();
    if (!win) return { view: 'consultation', tool: null, caseId: null };
    return parseUrlState(win.location.search);
  }

  function sync(state: UrlAppState, mode: 'push' | 'replace' = 'push'): boolean {
    const win = getWin();
    if (!win || !win.history) return false;
    const current = `${win.location.pathname}${win.location.search}${win.location.hash}`;
    const next = buildUrlForState(state, win.location.href);
    if (current === next) return false;
    if (mode === 'replace') {
      win.history.replaceState({ ...state }, '', next);
    } else {
      win.history.pushState({ ...state }, '', next);
    }
    return true;
  }

  function start(onPopState: (target: UrlAppState) => void): () => void {
    stop();
    const win = getWin();
    if (!win) return () => {};
    listener = () => {
      onPopState(readCurrent());
    };
    win.addEventListener('popstate', listener);
    return stop;
  }

  function stop(): void {
    const win = getWin();
    if (win && listener) {
      win.removeEventListener('popstate', listener);
    }
    listener = null;
  }

  return {
    readCurrent,
    sync,
    start,
    stop,
  };
}
