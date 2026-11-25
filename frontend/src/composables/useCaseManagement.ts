import { computed, getCurrentScope, onScopeDispose, ref, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import * as network from '@/api/client';
import type {
  ListSessionsOptions,
  SessionFactsResponse,
  SessionSummary,
  UpdateFactsRequest,
  UpdateSessionMetadataRequest,
} from '@/api/types';

export interface CaseManagementClient {
  listSessions(options?: ListSessionsOptions): Promise<{ sessions: SessionSummary[] }>;
  updateSessionMetadata(sessionId: string, updates: UpdateSessionMetadataRequest): Promise<SessionSummary>;
  deleteSession(sessionId: string): Promise<void>;
  getSessionFacts(sessionId: string): Promise<SessionFactsResponse>;
  updateSessionFacts(sessionId: string, payload: UpdateFactsRequest): Promise<{ session: SessionSummary; turns: any[] }>;
}

export function createCaseManager(
  session: ConsultationState,
  client: CaseManagementClient = network as any
) {
  const searchQuery = ref('');
  const archivedFilter = ref<'active' | 'archived' | 'all'>('active');
  const isSearching = ref(false);
  const searchError = ref('');
  const metadataBusy = ref(false);
  const historyRequestVersion = session.historyRequestVersion ?? ref(0);

  // Facts state
  const facts = ref<SessionFactsResponse | null>(null);
  const factsLoading = ref(false);
  const factsError = ref('');
  const factsSessionId = ref<string | null>(null);

  // Request isolations with identity, user, session, and sequence context
  let currentSearchId = 0;
  let currentFactsLoadId = 0;
  let currentFactsSaveId = 0;
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let lastSearchedQuery = '';

  // Local mirror or synced sessions
  const sessions = computed(() => session.sessions.value);

  // Register history options provider so consultation actions preserve q/archived filters
  if (typeof (session as any).setHistoryOptionsProvider === 'function') {
    (session as any).setHistoryOptionsProvider(() => ({
      q: searchQuery.value.trim() || undefined,
      archived: archivedFilter.value,
    }));
  }

  function isSearchContextValid(ctx: { identity: string; userId: string | null; id: number }) {
    return (
      ctx.id === currentSearchId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      (session.identity.value === 'account' || session.identity.value === 'local')
    );
  }

  function isFactsLoadContextValid(ctx: { identity: string; userId: string | null; sessionId: string; id: number }) {
    return (
      ctx.id === currentFactsLoadId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId
    );
  }

  function isSaveContextValid(ctx: { identity: string; userId: string | null; sessionId: string; id: number }) {
    return (
      ctx.id === currentFactsSaveId &&
      session.identity.value === ctx.identity &&
      (session.account.value?.user?.id ?? null) === ctx.userId &&
      session.sessionId.value === ctx.sessionId
    );
  }

  async function search(query?: string) {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    const q = query !== undefined ? query : searchQuery.value;
    lastSearchedQuery = q;
    const ctx = {
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      id: ++currentSearchId,
    };

    if (ctx.identity !== 'account' && ctx.identity !== 'local') {
      isSearching.value = false;
      searchError.value = '';
      return;
    }

    isSearching.value = true;
    searchError.value = '';
    const historyVersion = ++historyRequestVersion.value;

    try {
      const res = await client.listSessions({
        q: q.trim() || undefined,
        archived: archivedFilter.value,
      });
      if (isSearchContextValid(ctx) && historyVersion === historyRequestVersion.value) {
        session.sessions.value = res.sessions;
      }
    } catch (err: any) {
      if (isSearchContextValid(ctx) && historyVersion === historyRequestVersion.value) {
        searchError.value = err?.userMessage || err?.message || '搜索会话失败，请重试。';
      }
    } finally {
      if (isSearchContextValid(ctx)) {
        isSearching.value = false;
      }
    }
  }

  function searchNow() {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    return search();
  }

  function setArchivedFilter(filter: 'active' | 'archived' | 'all') {
    archivedFilter.value = filter;
    return searchNow();
  }

  // Trigger search with debounce on searchQuery change (if not already searched)
  watch(searchQuery, (newVal) => {
    if (newVal === lastSearchedQuery) return;
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      void search(newVal);
    }, 300);
  });

  async function renameSession(id: string, newTitle: string | null) {
    const target = session.sessions.value.find((s) => s.session_id === id);
    if (!target) throw new Error('未找到对应会话');
    metadataBusy.value = true;
    try {
      const updated = await client.updateSessionMetadata(id, {
        expected_revision: target.metadata_revision,
        title: newTitle,
      });
      session.sessions.value = session.sessions.value.map((s) =>
        s.session_id === id ? { ...s, ...updated } : s
      );
      return updated;
    } finally {
      metadataBusy.value = false;
    }
  }

  async function togglePinSession(id: string) {
    const target = session.sessions.value.find((s) => s.session_id === id);
    if (!target) throw new Error('未找到对应会话');
    metadataBusy.value = true;
    try {
      const updated = await client.updateSessionMetadata(id, {
        expected_revision: target.metadata_revision,
        pinned: !target.pinned,
      });
      // Re-sort or update in list
      const updatedList = session.sessions.value.map((s) =>
        s.session_id === id ? { ...s, ...updated } : s
      );
      // Pinned items first, then descending by updated_at
      session.sessions.value = updatedList.sort((a, b) => {
        if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
        return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
      });
      return updated;
    } finally {
      metadataBusy.value = false;
    }
  }

  async function toggleArchiveSession(id: string) {
    const target = session.sessions.value.find((s) => s.session_id === id);
    if (!target) throw new Error('未找到对应会话');
    metadataBusy.value = true;
    try {
      const updated = await client.updateSessionMetadata(id, {
        expected_revision: target.metadata_revision,
        archived: !target.archived,
      });
      // If active filter is active/archived, filter accordingly
      if (archivedFilter.value === 'active' && updated.archived) {
        session.sessions.value = session.sessions.value.filter((s) => s.session_id !== id);
      } else if (archivedFilter.value === 'archived' && !updated.archived) {
        session.sessions.value = session.sessions.value.filter((s) => s.session_id !== id);
      } else {
        session.sessions.value = session.sessions.value.map((s) =>
          s.session_id === id ? { ...s, ...updated } : s
        );
      }
      return updated;
    } finally {
      metadataBusy.value = false;
    }
  }

  async function loadFacts(sessionId: string) {
    const ctx = {
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId,
      id: ++currentFactsLoadId,
    };
    factsSessionId.value = sessionId;
    factsLoading.value = true;
    factsError.value = '';

    try {
      const res = await client.getSessionFacts(sessionId);
      if (isFactsLoadContextValid(ctx)) {
        facts.value = res;
      }
      return res;
    } catch (err: any) {
      if (isFactsLoadContextValid(ctx)) {
        factsError.value = err?.userMessage || err?.message || '加载案件事实失败。';
      }
      throw err;
    } finally {
      if (isFactsLoadContextValid(ctx)) {
        factsLoading.value = false;
      }
    }
  }

  async function saveFactUpdates(updates: Record<string, string | number | boolean | null>) {
    const sid = session.sessionId.value || factsSessionId.value;
    if (!sid) throw new Error('当前无可用会话');
    if (!facts.value) throw new Error('案件事实尚未加载，请稍后重试');
    if (!updates || Object.keys(updates).length === 0) {
      throw new Error('未作任何改动，无需提交。');
    }

    const ctx = {
      identity: session.identity.value,
      userId: session.account.value?.user?.id ?? null,
      sessionId: sid,
      id: ++currentFactsSaveId,
    };

    factsLoading.value = true;
    factsError.value = '';

    // Fundamentally do NOT touch draft or attachments during save:
    // preserves user continued typing and avoids restoring stale drafts across cases.

    try {
      const result = await client.updateSessionFacts(sid, {
        expected_latest_turn_id: facts.value.latest_turn_id,
        expected_scenario_id: facts.value.scenario_id,
        updates,
      });

      if (!isSaveContextValid(ctx)) {
        return result;
      }

      // Update current session turns with the returned fact_collection turn
      session.turns.value = result.turns;
      if (result.session) {
        session.sessions.value = session.sessions.value.map((s) =>
          s.session_id === sid ? { ...s, ...result.session } : s
        );
      }

      // Re-fetch facts to display confirmed states without failing the save if GET facts fails
      try {
        await loadFacts(sid);
      } catch {
        if (isSaveContextValid(ctx)) {
          factsError.value = '事实已成功保存，但刷新事实列表失败，可点击重试。';
        }
      }

      return result;
    } catch (err: any) {
      if (isSaveContextValid(ctx)) {
        const errMsg = err?.userMessage || err?.message || '保存事实核对失败，案情可能已有更新，请核对后重试。';
        factsError.value = errMsg;
      }
      throw err;
    } finally {
      if (isSaveContextValid(ctx)) {
        factsLoading.value = false;
      }
    }
  }

  function resetFacts() {
    facts.value = null;
    factsLoading.value = false;
    factsError.value = '';
    factsSessionId.value = null;
  }

  // Watch for session switches to discard temporary fact editing and isolate asynchronous requests.
  // Facts are loaded lazily when the user opens FactsReviewModal to avoid redundant GET /facts on every session switch.
  watch(
    () => session.sessionId.value,
    (newId, oldId) => {
      if (newId !== oldId) {
        currentFactsSaveId++;
        currentFactsLoadId++;
        resetFacts();
      }
    },
    { flush: 'sync' }
  );

  // Watch for identity/account changes to invalidate in-flight requests and clear search state
  watch(
    [() => session.identity.value, () => session.account.value?.user?.id],
    ([newIdentity, newUserId], [oldIdentity, oldUserId]) => {
      if (newIdentity !== oldIdentity || newUserId !== oldUserId) {
        currentSearchId++;
        currentFactsSaveId++;
        currentFactsLoadId++;
        if (debounceTimer) {
          clearTimeout(debounceTimer);
          debounceTimer = null;
        }
        isSearching.value = false;
        searchError.value = '';
        searchQuery.value = '';
        lastSearchedQuery = '';
        archivedFilter.value = 'active';
        resetFacts();
      }
    },
    { flush: 'sync' }
  );

  function dispose() {
    currentSearchId++;
    currentFactsSaveId++;
    currentFactsLoadId++;
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
  }

  if (getCurrentScope()) {
    onScopeDispose(dispose);
  }

  return {
    searchQuery,
    archivedFilter,
    isSearching,
    searchError,
    metadataBusy,
    sessions,
    facts,
    factsLoading,
    factsError,
    factsSessionId,
    search,
    searchNow,
    setArchivedFilter,
    renameSession,
    togglePinSession,
    toggleArchiveSession,
    loadFacts,
    saveFactUpdates,
    resetFacts,
    dispose,
  };
}

export type CaseManager = ReturnType<typeof createCaseManager>;
