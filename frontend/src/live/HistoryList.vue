<script setup lang="ts">
import { nextTick, onUnmounted, ref, watch } from 'vue';
import type { SessionSummary } from '@/api/types';
import { shortDate } from './presentation';
import {
  RotateCw,
  Trash2,
  Clock,
  Pin,
  PinOff,
  Archive,
  ArchiveRestore,
  Edit2,
  Search,
  X,
  MoreHorizontal,
  CalendarCheck2,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    sessions: SessionSummary[];
    selected: string | null;
    busy: boolean;
    enabled: boolean;
    failed: boolean;
    showExpiry?: boolean;
    searchQuery?: string;
    archivedFilter?: 'active' | 'archived' | 'all';
  }>(),
  {
    searchQuery: '',
    archivedFilter: 'active',
  }
);

const emit = defineEmits<{
  open: [id: string];
  remove: [session: SessionSummary];
  refresh: [];
  login: [];
  search: [query: string];
  'filter-change': [filter: 'active' | 'archived' | 'all'];
  rename: [session: SessionSummary, newTitle: string | null];
  'toggle-pin': [session: SessionSummary];
  'toggle-archive': [session: SessionSummary];
  'open-overview': [];
}>();

const localSearchQuery = ref(props.searchQuery);
const currentFilter = ref<'active' | 'archived' | 'all'>(props.archivedFilter);

watch(
  () => props.searchQuery,
  (val) => {
    localSearchQuery.value = val;
  }
);

watch(
  () => props.archivedFilter,
  (val) => {
    currentFilter.value = val;
  }
);

let searchTimeout: ReturnType<typeof setTimeout> | null = null;

onUnmounted(() => {
  if (searchTimeout) {
    clearTimeout(searchTimeout);
    searchTimeout = null;
  }
});

function onSearchInput() {
  if (searchTimeout) clearTimeout(searchTimeout);
  searchTimeout = setTimeout(() => {
    emit('search', localSearchQuery.value);
  }, 200);
}

function onSearchSubmit() {
  if (searchTimeout) {
    clearTimeout(searchTimeout);
    searchTimeout = null;
  }
  emit('search', localSearchQuery.value);
}

function onClearSearch() {
  localSearchQuery.value = '';
  if (searchTimeout) {
    clearTimeout(searchTimeout);
    searchTimeout = null;
  }
  emit('search', '');
}

function onFilterChange(filter: 'active' | 'archived' | 'all') {
  currentFilter.value = filter;
  emit('filter-change', filter);
}

function onOpenOverview() {
  if (!props.enabled) {
    emit('login');
    return;
  }
  emit('open-overview');
}

// Inline action row toggle state
const expandedSessionId = ref<string | null>(null);

function toggleActions(sessionId: string) {
  expandedSessionId.value = expandedSessionId.value === sessionId ? null : sessionId;
}

// Inline Rename state with array-compatible template ref handling
const editingSessionId = ref<string | null>(null);
const editTitle = ref('');
const renameInputEl = ref<HTMLInputElement | null>(null);

function setRenameInput(el: any) {
  if (el) {
    renameInputEl.value = Array.isArray(el) ? el[0] : (el as HTMLInputElement);
  }
}

function startRename(item: SessionSummary) {
  expandedSessionId.value = null;
  editingSessionId.value = item.session_id;
  editTitle.value = item.title;
  void nextTick(() => {
    renameInputEl.value?.focus();
    renameInputEl.value?.select();
  });
}

function cancelRename() {
  editingSessionId.value = null;
  editTitle.value = '';
}

function saveRename(item: SessionSummary) {
  const trimmed = editTitle.value.trim();
  const newTitle = trimmed.length > 0 ? trimmed : null;
  editingSessionId.value = null;
  emit('rename', item, newTitle);
}

function restoreAutoTitle(item: SessionSummary) {
  editingSessionId.value = null;
  emit('rename', item, null);
}

function statusLabel(status?: string): string {
  if (status === 'ready') return '方案已生成';
  if (status === 'need_more_facts') return '需补充事实';
  if (status === 'escalate') return '建议找专业人士';
  return '';
}
</script>

<template>
  <section class="live-history" aria-label="咨询记录">
    <div class="live-section-heading">
      <h2 class="live-sidebar-title">咨询记录</h2>
      <div class="live-history-heading-actions">
        <button
          type="button"
          class="live-overview-entry-btn"
          :disabled="busy"
          aria-label="查看案件待办总览"
          title="查看案件待办总览"
          @click="onOpenOverview"
        >
          <CalendarCheck2 :size="13" class="overview-entry-icon" aria-hidden="true" />
          <span>待办总览</span>
        </button>
        <button
          v-if="enabled"
          type="button"
          class="live-refresh-btn"
          :disabled="busy"
          aria-label="刷新历史记录"
          @click="emit('refresh')"
        >
          <RotateCw :size="13" class="refresh-icon" aria-hidden="true" />
          <span>刷新</span>
        </button>
      </div>
    </div>

    <!-- Search & Filter Controls -->
    <div v-if="enabled" class="history-controls">
      <div class="history-search-wrap">
        <Search :size="12" class="history-search-icon" aria-hidden="true" />
        <input
          v-model="localSearchQuery"
          type="search"
          class="history-search-input"
          placeholder="搜索标题或案情…"
          :disabled="busy"
          aria-label="搜索咨询记录"
          @input="onSearchInput"
          @keydown.enter.prevent="onSearchSubmit"
        />
        <button
          v-if="localSearchQuery"
          type="button"
          class="history-search-clear"
          aria-label="清除搜索"
          :disabled="busy"
          @click="onClearSearch"
        >
          <X :size="12" aria-hidden="true" />
        </button>
      </div>

      <div class="history-filter-tabs" role="tablist" aria-label="咨询记录状态筛选">
        <button
          type="button"
          role="tab"
          class="history-tab-btn"
          :class="{ active: currentFilter === 'active' }"
          :aria-selected="currentFilter === 'active'"
          :disabled="busy"
          @click="onFilterChange('active')"
        >
          未归档
        </button>
        <button
          type="button"
          role="tab"
          class="history-tab-btn"
          :class="{ active: currentFilter === 'archived' }"
          :aria-selected="currentFilter === 'archived'"
          :disabled="busy"
          @click="onFilterChange('archived')"
        >
          已归档
        </button>
        <button
          type="button"
          role="tab"
          class="history-tab-btn"
          :class="{ active: currentFilter === 'all' }"
          :aria-selected="currentFilter === 'all'"
          :disabled="busy"
          @click="onFilterChange('all')"
        >
          全部
        </button>
      </div>
    </div>

    <template v-if="!enabled">
      <div class="live-history-login-prompt">
        <p class="live-muted">登录后，可保存与查看历史咨询。试用记录仅在当前页面展示。</p>
        <button type="button" class="live-button live-button-sm live-login-btn" :disabled="busy" @click="emit('login')">
          登录账户
        </button>
      </div>
    </template>

    <template v-else>
      <p v-if="failed" class="live-error" role="alert">记录暂未加载，请点击刷新。已有正文会保留。</p>
      <div v-else-if="!sessions.length" class="live-history-empty">
        <p class="live-muted">
          {{ localSearchQuery ? '未找到匹配的咨询记录。' : (currentFilter === 'archived' ? '暂无归档记录。' : '还没有咨询记录。可以从一件具体的事开始。') }}
        </p>
      </div>
      <ul v-else class="live-history-list" role="list">
        <li
          v-for="item in sessions"
          :key="item.session_id"
          class="live-history-item"
          :class="[
            { selected: selected === item.session_id },
            { 'is-pinned': item.pinned },
            { 'is-archived': item.archived },
            item.status ? `status-${item.status}` : ''
          ]"
        >
          <!-- Editing Mode (Rename) -->
          <div v-if="editingSessionId === item.session_id" class="history-rename-box">
            <input
              :ref="setRenameInput"
              v-model="editTitle"
              type="text"
              maxlength="80"
              class="history-rename-input"
              placeholder="输入新标题，留空恢复自动标题"
              aria-label="修改咨询标题"
              :disabled="busy"
              @keydown.enter.prevent="saveRename(item)"
              @keydown.escape.prevent="cancelRename"
            />
            <div class="history-rename-actions">
              <button
                type="button"
                class="live-button live-button-xs live-primary"
                :disabled="busy"
                @click="saveRename(item)"
              >
                保存
              </button>
              <button
                type="button"
                class="live-button live-button-xs"
                :disabled="busy"
                @click="cancelRename"
              >
                取消
              </button>
              <button
                type="button"
                class="live-text-button live-button-xs auto-btn"
                :disabled="busy"
                title="清空并恢复系统自动标题"
                @click="restoreAutoTitle(item)"
              >
                恢复自动
              </button>
            </div>
          </div>

          <!-- Normal Display Mode -->
          <template v-else>
            <div class="history-item-main-row">
              <button
                type="button"
                class="live-history-open"
                :disabled="busy"
                :aria-current="selected === item.session_id ? 'page' : undefined"
                @click="emit('open', item.session_id)"
              >
                <div class="history-title-row">
                  <Pin v-if="item.pinned" :size="11" class="pinned-indicator-icon" aria-hidden="true" />
                  <span class="history-item-title" :title="item.title">{{ item.title }}</span>
                  <span v-if="item.archived" class="history-archived-tag">已归档</span>
                </div>
                <div class="history-item-meta">
                  <span v-if="statusLabel(item.status)" class="history-status-indicator" :class="`status-${item.status}`">
                    <span class="status-dot" aria-hidden="true" />
                    <span class="status-name">{{ statusLabel(item.status) }}</span>
                    <span class="meta-separator">·</span>
                  </span>
                  <Clock :size="11" class="history-clock-icon" aria-hidden="true" />
                  <small class="history-time">{{ shortDate(item.updated_at) }}</small>
                </div>
                <div v-if="showExpiry && item.expires_at" class="history-item-expiry" :title="`保留至 ${shortDate(item.expires_at)}`">
                  <small class="history-time">到期 {{ shortDate(item.expires_at) }}</small>
                </div>
              </button>

              <button
                type="button"
                class="history-action-btn history-more-btn"
                :class="{ active: expandedSessionId === item.session_id }"
                :disabled="busy"
                aria-label="更多操作"
                title="更多操作"
                :aria-expanded="expandedSessionId === item.session_id"
                @click.stop="toggleActions(item.session_id)"
              >
                <MoreHorizontal :size="14" aria-hidden="true" />
              </button>
            </div>

            <!-- Inline Second Row Actions Toolbar (Expanded) -->
            <div
              v-if="expandedSessionId === item.session_id"
              class="history-row-actions"
              role="toolbar"
              :aria-label="`咨询操作：${item.title}`"
            >
              <button
                type="button"
                class="history-action-btn pin-action-btn"
                :class="{ active: item.pinned }"
                :disabled="busy"
                :aria-label="item.pinned ? '取消置顶' : '置顶咨询'"
                :title="item.pinned ? '取消置顶' : '置顶咨询'"
                @click.stop="emit('toggle-pin', item)"
              >
                <PinOff v-if="item.pinned" :size="12" aria-hidden="true" />
                <Pin v-else :size="12" aria-hidden="true" />
                <span class="history-action-text">{{ item.pinned ? '取消置顶' : '置顶' }}</span>
              </button>
              <button
                type="button"
                class="history-action-btn rename-action-btn"
                :disabled="busy"
                aria-label="修改咨询标题"
                title="修改咨询标题"
                @click.stop="startRename(item)"
              >
                <Edit2 :size="12" aria-hidden="true" />
                <span class="history-action-text">改名</span>
              </button>
              <button
                type="button"
                class="history-action-btn archive-action-btn"
                :class="{ active: item.archived }"
                :disabled="busy"
                :aria-label="item.archived ? '恢复咨询' : '归档咨询'"
                :title="item.archived ? '恢复咨询' : '归档咨询'"
                @click.stop="emit('toggle-archive', item)"
              >
                <ArchiveRestore v-if="item.archived" :size="12" aria-hidden="true" />
                <Archive v-else :size="12" aria-hidden="true" />
                <span class="history-action-text">{{ item.archived ? '恢复' : '归档' }}</span>
              </button>
              <button
                type="button"
                class="live-history-delete"
                :disabled="busy"
                :aria-label="`删除咨询：${item.title}`"
                title="删除咨询"
                @click.stop="emit('remove', item)"
              >
                <Trash2 :size="12" class="delete-icon" aria-hidden="true" />
                <span class="delete-text">删除</span>
              </button>
            </div>
          </template>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.live-history-heading-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.live-overview-entry-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  padding: 2px 5px;
  border-radius: var(--radius-xs);
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
  white-space: nowrap;
}

.live-overview-entry-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.live-overview-entry-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.overview-entry-icon {
  flex-shrink: 0;
}

.history-controls {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 8px;
}

.history-search-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.history-search-icon {
  position: absolute;
  left: 8px;
  color: var(--gray-400);
  pointer-events: none;
}

.history-search-input {
  width: 100%;
  box-sizing: border-box;
  padding: 5px 24px 5px 26px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface);
  font-size: 12px;
  color: var(--color-text);
  transition: border-color var(--duration-fast), background-color var(--duration-fast);
}

.history-search-input:focus {
  outline: none;
  background-color: var(--color-surface);
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.history-search-input:focus-visible {
  outline: 2px solid transparent;
  background-color: var(--color-surface);
  border-color: var(--color-primary);
  box-shadow: var(--focus-ring);
}

.history-search-clear {
  position: absolute;
  right: 6px;
  background: transparent;
  border: none;
  color: var(--gray-400);
  cursor: pointer;
  padding: 2px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.history-search-clear:hover {
  color: var(--gray-700);
}

.history-filter-tabs {
  display: flex;
  background-color: var(--color-surface-sunken);
  border-radius: var(--radius-sm);
  padding: 2px;
  gap: 2px;
}

.history-tab-btn {
  flex: 1;
  padding: 3px 0;
  border: none;
  background: transparent;
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-tertiary);
  border-radius: var(--radius-xs);
  cursor: pointer;
  text-align: center;
  transition: background-color var(--duration-fast), color var(--duration-fast);
}

.history-tab-btn.active {
  background-color: var(--color-surface);
  color: var(--ink-950);
  font-weight: 600;
  box-shadow: none;
}

.history-item-main-row {
  display: flex;
  align-items: flex-start;
  width: 100%;
  position: relative;
}

.history-title-row {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  padding-right: 26px;
  min-width: 0;
}

.history-item-title {
  flex: 1;
  min-width: 0;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.pinned-indicator-icon {
  color: var(--ink-700);
  flex-shrink: 0;
  margin-top: 3px;
}

.history-archived-tag {
  font-size: 10px;
  background-color: var(--gray-200);
  color: var(--gray-700);
  padding: 1px 4px;
  border-radius: var(--radius-xs);
  flex-shrink: 0;
  align-self: flex-start;
  margin-top: 2px;
}

.history-more-btn {
  position: absolute;
  top: 5px;
  right: 5px;
  margin: 0;
  flex: none;
  padding: 3px;
  width: 24px;
  height: 24px;
  min-height: 24px;
  border-radius: var(--radius-xs);
  color: var(--gray-400);
  background: transparent;
  border: 1px solid transparent;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  opacity: 0;
  transition: opacity var(--duration-fast), color var(--duration-fast), background-color var(--duration-fast);
}

@media (pointer: coarse) {
  .history-more-btn {
    opacity: 0.85;
  }
}

@media (max-width: 640px), (hover: none) and (pointer: coarse) {
  .history-tab-btn {
    min-height: 40px;
  }

  .history-title-row {
    padding-right: 42px;
  }

  .history-more-btn {
    top: 2px;
    right: 2px;
    width: 40px;
    height: 40px;
    min-width: 40px;
    min-height: 40px;
    opacity: 0.85;
  }
}

.live-history-item:hover .history-more-btn,
.live-history-item:focus-within .history-more-btn,
.history-more-btn.active {
  opacity: 1;
}

.history-more-btn:hover:not(:disabled),
.history-more-btn:focus-visible {
  color: var(--ink-900);
  background-color: var(--color-surface-hover);
  border-color: var(--color-border);
}

.history-more-btn.active {
  color: var(--color-primary);
  background-color: var(--color-primary-soft);
  border-color: var(--color-primary-border);
}

.history-row-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 4px 8px 8px 10px;
  width: 100%;
  box-sizing: border-box;
  border-top: 1px dashed var(--color-divider);
}

.history-action-btn {
  background: transparent;
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
  cursor: pointer;
  padding: 3px 4px;
  border-radius: var(--radius-xs);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
  min-height: 26px;
  transition: background-color var(--duration-fast), color var(--duration-fast), border-color var(--duration-fast);
}

.history-action-btn:hover:not(:disabled) {
  color: var(--ink-900);
  background-color: var(--color-surface-hover);
  border-color: var(--color-primary-soft);
}

.history-action-btn.active {
  color: var(--color-primary);
  border-color: var(--color-primary);
  background-color: var(--color-primary-soft);
}

.history-action-text {
  font-size: 11px;
  white-space: nowrap;
}
.history-rename-box {
  padding: 8px;
  width: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.history-rename-input {
  width: 100%;
  box-sizing: border-box;
  padding: 4px 8px;
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-xs);
  background: var(--color-surface);
  font-size: 12px;
  color: var(--color-text);
}

.history-rename-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.live-button-xs {
  min-height: 22px;
  padding: 2px 8px;
  font-size: 11px;
}

.auto-btn {
  font-size: 11px;
  color: var(--color-link);
}

.live-history-login-prompt {
  margin-top: 6px;
  padding: 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.live-history-login-prompt p {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--color-text-secondary);
}

.live-history-login-prompt .live-login-btn {
  width: 100%;
  justify-content: center;
}
</style>
