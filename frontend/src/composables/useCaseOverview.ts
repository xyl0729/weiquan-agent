import { computed, getCurrentScope, onScopeDispose, ref, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import {
  getCaseOverview,
  getLocalTodayDate,
  type CaseOverviewFilter,
  type CaseOverviewQuery,
  type CaseOverviewResponse,
  type CaseOverviewScope,
  type CaseOverviewSummary,
  type CaseOverviewItem,
} from '@/api/case-overview';

export interface CaseOverviewClient {
  getCaseOverview(query: CaseOverviewQuery, signal?: AbortSignal): Promise<CaseOverviewResponse>;
}

export interface CaseOverviewOptions {
  todayGenerator?: () => string;
  generation?: any;
}

export type CaseOverviewSession = Pick<ConsultationState, 'identity' | 'account'> | {
  identity: { value: string };
  account: { value: { user?: { id?: string } | null } | null };
};

const defaultClient: CaseOverviewClient = {
  getCaseOverview,
};

export function createCaseOverview(
  session: CaseOverviewSession,
  client: CaseOverviewClient = defaultClient,
  options?: CaseOverviewOptions
) {
  const loading = ref(false);
  const error = ref('');
  const data = ref<CaseOverviewResponse | null>(null);

  const scope = ref<CaseOverviewScope>('active');
  const filter = ref<CaseOverviewFilter>('all');
  const searchQuery = ref('');
  const searchKeyword = ref('');
  const offset = ref(0);
  const limit = ref(20);

  let currentLoadId = 0;
  let activeController: AbortController | null = null;

  function getGeneration(): any {
    if (!options?.generation) return 0;
    return typeof options.generation === 'function' ? options.generation() : options.generation.value;
  }

  const items = computed<CaseOverviewItem[]>(() => data.value?.items ?? []);
  const summary = computed<CaseOverviewSummary | null>(() => data.value?.summary ?? null);
  const notice = computed<string>(() => data.value?.notice ?? '');
  const total = computed<number>(() => data.value?.total ?? 0);
  const today = computed<string>(() => {
    if (data.value?.today) return data.value.today;
    return options?.todayGenerator ? options.todayGenerator() : getLocalTodayDate();
  });
  const totalPages = computed<number>(() => Math.max(1, Math.ceil(total.value / limit.value)));
  const currentPage = computed<number>(() => Math.floor(offset.value / limit.value) + 1);

  function resetAll(): void {
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
    currentLoadId++;
    loading.value = false;
    error.value = '';
    data.value = null;
    scope.value = 'active';
    filter.value = 'all';
    searchQuery.value = '';
    searchKeyword.value = '';
    offset.value = 0;
  }

  async function load(): Promise<CaseOverviewResponse | null> {
    if (activeController) {
      activeController.abort();
      activeController = null;
    }

    const thisLoadId = ++currentLoadId;
    const originalIdentity = session.identity.value;
    const originalUserId = session.account.value?.user?.id;
    const originalGeneration = getGeneration();

    const controller = new AbortController();
    activeController = controller;

    loading.value = true;
    error.value = '';

    const queryToday = options?.todayGenerator ? options.todayGenerator() : getLocalTodayDate();

    try {
      const res = await client.getCaseOverview(
        {
          today: queryToday,
          scope: scope.value,
          filter: filter.value,
          q: searchQuery.value,
          offset: offset.value,
          limit: limit.value,
        },
        controller.signal
      );

      if (
        thisLoadId !== currentLoadId ||
        controller.signal.aborted ||
        session.identity.value !== originalIdentity ||
        session.account.value?.user?.id !== originalUserId ||
        getGeneration() !== originalGeneration
      ) {
        return null;
      }

      // If page was removed by shrinking data on server, clamp offset and refetch
      if (offset.value > 0 && (res.total === 0 || offset.value >= res.total)) {
        const maxOffset = res.total > 0 ? Math.max(0, Math.floor((res.total - 1) / limit.value) * limit.value) : 0;
        if (offset.value !== maxOffset) {
          offset.value = maxOffset;
          return await load();
        }
      }

      data.value = res;
      return res;
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return null;
      }
      if (
        thisLoadId === currentLoadId &&
        session.identity.value === originalIdentity &&
        session.account.value?.user?.id === originalUserId &&
        getGeneration() === originalGeneration
      ) {
        error.value = err?.userMessage || err?.message || '获取案件待办总览失败，请稍后重试。';
        data.value = null;
      }
      return null;
    } finally {
      if (thisLoadId === currentLoadId) {
        loading.value = false;
        activeController = null;
      }
    }
  }

  function setScope(newScope: CaseOverviewScope): void {
    if (scope.value === newScope) return;
    scope.value = newScope;
    offset.value = 0;
    void load();
  }

  function setFilter(newFilter: CaseOverviewFilter): void {
    if (filter.value === newFilter) return;
    filter.value = newFilter;
    offset.value = 0;
    void load();
  }

  function submitSearch(keyword?: string): void {
    const kw = (keyword !== undefined ? keyword : searchKeyword.value).trim().slice(0, 100);
    searchQuery.value = kw;
    searchKeyword.value = kw;
    offset.value = 0;
    void load();
  }

  function clearSearch(): void {
    searchKeyword.value = '';
    searchQuery.value = '';
    offset.value = 0;
    void load();
  }

  function goToPage(page: number): void {
    const maxP = totalPages.value;
    const targetPage = Math.max(1, Math.min(maxP, Math.floor(page)));
    const newOffset = (targetPage - 1) * limit.value;
    if (offset.value === newOffset) return;
    offset.value = newOffset;
    void load();
  }

  function firstPage(): void {
    goToPage(1);
  }

  function prevPage(): void {
    goToPage(currentPage.value - 1);
  }

  function nextPage(): void {
    goToPage(currentPage.value + 1);
  }

  function lastPage(): void {
    goToPage(totalPages.value);
  }

  function refresh(): void {
    void load();
  }

  // Account / Identity isolation with sync flush
  watch(
    [() => session.identity.value, () => session.account.value?.user?.id],
    () => {
      resetAll();
    },
    { flush: 'sync' }
  );

  if (options?.generation) {
    watch(
      () => getGeneration(),
      () => {
        resetAll();
      },
      { flush: 'sync' }
    );
  }

  if (getCurrentScope()) {
    onScopeDispose(() => {
      resetAll();
    });
  }

  return {
    loading,
    error,
    data,
    items,
    summary,
    notice,
    total,
    today,
    scope,
    filter,
    searchQuery,
    searchKeyword,
    offset,
    limit,
    totalPages,
    currentPage,
    load,
    setScope,
    setFilter,
    submitSearch,
    clearSearch,
    goToPage,
    firstPage,
    prevPage,
    nextPage,
    lastPage,
    refresh,
    resetAll,
  };
}
