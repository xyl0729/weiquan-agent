<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import type {
  CaseOverviewSession,
  CaseOverviewClient,
  CaseOverviewOptions,
} from '@/composables/useCaseOverview';
import { createCaseOverview } from '@/composables/useCaseOverview';
import type {
  CaseOverviewFilter,
  CaseOverviewScope,
} from '@/api/case-overview';
import Modal from './Modal.vue';
import {
  RotateCw,
  Search,
  X,
  Clock,
  AlertCircle,
  Info,
  Paperclip,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    session: CaseOverviewSession;
    canUse: boolean;
    busy?: boolean;
    customClient?: CaseOverviewClient;
    options?: CaseOverviewOptions;
  }>(),
  {
    busy: false,
  }
);

const emit = defineEmits<{
  close: [];
  'login-request': [];
  'open-session': [sessionId: string];
}>();

const overview = createCaseOverview(props.session, props.customClient, props.options);

const jumpPageInput = ref<number | string>('');

onMounted(() => {
  if (props.canUse) {
    void overview.load();
  }
});

onBeforeUnmount(() => {
  overview.resetAll();
});

function handleOpenSession(sessionId: string) {
  emit('close');
  emit('open-session', sessionId);
}

function handleScopeChange(s: CaseOverviewScope) {
  overview.setScope(s);
}

function handleFilterChange(f: CaseOverviewFilter) {
  overview.setFilter(f);
}

function handleSearchSubmit() {
  overview.submitSearch();
}

function onSearchKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) {
    return;
  }
  if (event.key === 'Enter') {
    event.preventDefault();
    handleSearchSubmit();
  }
}

function handleClearSearch() {
  overview.clearSearch();
}

function handleJumpPage() {
  const p = Number(jumpPageInput.value);
  if (!Number.isInteger(p) || p < 1) return;
  overview.goToPage(p);
  jumpPageInput.value = '';
}

function formatUpdateTime(val: string | null): string {
  if (!val) return '';
  const date = new Date(val);
  if (Number.isNaN(date.getTime())) return '';
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  const h = String(date.getHours()).padStart(2, '0');
  const min = String(date.getMinutes()).padStart(2, '0');
  return `${m}-${d} ${h}:${min}`;
}

function reminderStatus(dateStr: string): 'overdue' | 'today' | 'upcoming' {
  const todayStr = overview.today.value;
  if (dateStr < todayStr) return 'overdue';
  if (dateStr === todayStr) return 'today';
  return 'upcoming';
}
</script>

<template>
  <Modal
    title="案件待办总览"
    :busy="busy"
    @close="emit('close')"
  >
    <div class="overview-modal-wrap">
      <!-- Unauthenticated / Gating Warning -->
      <div v-if="!canUse" class="overview-unauth-box">
        <p class="overview-unauth-text">查看待办总览需要登录账户以同步您的咨询记录与台账。</p>
        <button
          type="button"
          class="live-button live-primary live-button-sm"
          @click="emit('login-request')"
        >
          立即登录
        </button>
      </div>

      <template v-else>
        <!-- Notice box from server (display exact server wording) -->
        <div v-if="overview.notice.value" class="overview-server-notice" role="status">
          <Info :size="14" class="overview-notice-icon" aria-hidden="true" />
          <span class="overview-notice-text">{{ overview.notice.value }}</span>
        </div>

        <!-- Search & Scope Controls -->
        <div class="overview-controls-bar">
          <!-- Scope selector -->
          <div class="overview-scope-tabs" role="tablist" aria-label="归档状态范围">
            <button
              type="button"
              role="tab"
              class="overview-tab-btn"
              :class="{ active: overview.scope.value === 'active' }"
              :aria-selected="overview.scope.value === 'active'"
              :disabled="overview.loading.value"
              @click="handleScopeChange('active')"
            >
              未归档
            </button>
            <button
              type="button"
              role="tab"
              class="overview-tab-btn"
              :class="{ active: overview.scope.value === 'archived' }"
              :aria-selected="overview.scope.value === 'archived'"
              :disabled="overview.loading.value"
              @click="handleScopeChange('archived')"
            >
              已归档
            </button>
            <button
              type="button"
              role="tab"
              class="overview-tab-btn"
              :class="{ active: overview.scope.value === 'all' }"
              :aria-selected="overview.scope.value === 'all'"
              :disabled="overview.loading.value"
              @click="handleScopeChange('all')"
            >
              全部案件
            </button>
          </div>

          <!-- Title Search (Submitted on Enter / click) -->
          <div class="overview-search-form">
            <div class="overview-search-input-wrap">
              <Search :size="13" class="overview-search-icon" aria-hidden="true" />
              <input
                v-model="overview.searchKeyword.value"
                type="search"
                class="overview-search-input"
                placeholder="搜索标题 (按回车查询)..."
                maxlength="100"
                :disabled="overview.loading.value"
                aria-label="搜索案件标题"
                @keydown="onSearchKeydown"
              />
              <button
                v-if="overview.searchKeyword.value"
                type="button"
                class="overview-clear-btn"
                aria-label="清除搜索"
                :disabled="overview.loading.value"
                @click="handleClearSearch"
              >
                <X :size="12" aria-hidden="true" />
              </button>
            </div>
            <button
              type="button"
              class="overview-search-btn"
              :disabled="overview.loading.value"
              @click="handleSearchSubmit"
            >
              搜索
            </button>
            <button
              type="button"
              class="overview-refresh-btn"
              :disabled="overview.loading.value"
              aria-label="刷新待办"
              @click="overview.refresh()"
            >
              <RotateCw :size="13" :class="{ 'overview-spinning': overview.loading.value }" aria-hidden="true" />
              <span>刷新</span>
            </button>
          </div>
        </div>

        <!-- Unified Clickable KPI Filter Cards (merges summary counts + matter filter tabs) -->
        <div class="overview-kpi-grid" role="tablist" aria-label="事项筛选">
          <button
            type="button"
            role="tab"
            class="overview-kpi-card"
            :class="{ active: overview.filter.value === 'all' }"
            :aria-selected="overview.filter.value === 'all'"
            :disabled="overview.loading.value"
            @click="handleFilterChange('all')"
          >
            <span class="kpi-value">{{ overview.summary.value?.cases ?? 0 }}</span>
            <span class="kpi-label">全部待办</span>
          </button>
          <button
            type="button"
            role="tab"
            class="overview-kpi-card kpi-overdue"
            :class="{
              active: overview.filter.value === 'overdue',
              'has-alert': (overview.summary.value?.overdue ?? 0) > 0,
            }"
            :aria-selected="overview.filter.value === 'overdue'"
            :disabled="overview.loading.value"
            @click="handleFilterChange('overdue')"
          >
            <span class="kpi-value">{{ overview.summary.value?.overdue ?? 0 }}</span>
            <span class="kpi-label">已逾期</span>
          </button>
          <button
            type="button"
            role="tab"
            class="overview-kpi-card kpi-today"
            :class="{
              active: overview.filter.value === 'today',
              'has-alert': (overview.summary.value?.today ?? 0) > 0,
            }"
            :aria-selected="overview.filter.value === 'today'"
            :disabled="overview.loading.value"
            @click="handleFilterChange('today')"
          >
            <span class="kpi-value">{{ overview.summary.value?.today ?? 0 }}</span>
            <span class="kpi-label">今日到期</span>
          </button>
          <button
            type="button"
            role="tab"
            class="overview-kpi-card"
            :class="{ active: overview.filter.value === 'upcoming' }"
            :aria-selected="overview.filter.value === 'upcoming'"
            :disabled="overview.loading.value"
            @click="handleFilterChange('upcoming')"
          >
            <span class="kpi-value">{{ overview.summary.value?.upcoming ?? 0 }}</span>
            <span class="kpi-label">未来提醒</span>
          </button>
          <button
            type="button"
            role="tab"
            class="overview-kpi-card"
            :class="{ active: overview.filter.value === 'missing_evidence' }"
            :aria-selected="overview.filter.value === 'missing_evidence'"
            :disabled="overview.loading.value"
            @click="handleFilterChange('missing_evidence')"
          >
            <span class="kpi-value">{{ overview.summary.value?.missing_evidence ?? 0 }}</span>
            <span class="kpi-label">待补证据</span>
          </button>
        </div>

        <!-- Content Area: Loading / Error / Empty / Items -->
        <div class="overview-content-area">
          <div v-if="overview.loading.value && !overview.items.value.length" class="overview-skeleton-list" role="status" aria-label="正在加载待办事项">
            <div v-for="n in 3" :key="n" class="skeleton-card" aria-hidden="true">
              <span class="skeleton-shimmer skeleton-line-lg" />
              <span class="skeleton-shimmer skeleton-line" />
              <span class="skeleton-shimmer skeleton-line-md" />
            </div>
            <span class="visually-hidden">正在加载待办事项…</span>
          </div>

          <div v-else-if="overview.error.value" class="overview-state-box overview-error-box" role="alert">
            <AlertCircle :size="18" class="overview-error-icon" aria-hidden="true" />
            <span class="overview-error-text">{{ overview.error.value }}</span>
            <button
              type="button"
              class="live-button live-button-sm"
              @click="overview.refresh()"
            >
              重试
            </button>
          </div>

          <div v-else-if="!overview.items.value.length" class="overview-state-box overview-empty-box">
            <p class="overview-empty-text">
              {{ overview.searchQuery.value ? '未找到符合搜索条件的待办案件。' : '当前范围内暂无待办事项。' }}
            </p>
            <p class="overview-empty-hint">
              在案件办理工作台保存提醒或待补证据后，将显示在这里。
            </p>
            <button
              v-if="overview.filter.value !== 'all'"
              type="button"
              class="overview-reset-filter-btn"
              @click="handleFilterChange('all')"
            >
              查看全部事项
            </button>
          </div>

          <div v-else class="overview-case-list">
            <article
              v-for="item in overview.items.value"
              :key="item.session_id"
              class="overview-case-card"
            >
              <header class="overview-case-header">
                <div class="overview-title-group">
                  <button
                    type="button"
                    class="overview-case-title-btn"
                    :title="`打开案件：${item.title}`"
                    @click="handleOpenSession(item.session_id)"
                  >
                    {{ item.title || '无标题案件' }}
                  </button>
                  <span v-if="item.archived" class="overview-badge-archived">已归档</span>
                </div>
                <div class="overview-case-meta">
                  <span v-if="item.updated_at" class="overview-update-time">
                    更新于 {{ formatUpdateTime(item.updated_at) }}
                  </span>
                </div>
              </header>

              <!-- Reminders Section (capped to 50 max) -->
              <div v-if="item.reminders && item.reminders.length > 0" class="overview-case-section">
                <div class="overview-section-label">
                  <Clock :size="12" aria-hidden="true" />
                  <span>未完成提醒（{{ item.reminders.length }}）</span>
                </div>
                <ul class="overview-reminders-list">
                  <li
                    v-for="r in item.reminders"
                    :key="r.id"
                    class="overview-reminder-row"
                  >
                    <span
                      class="reminder-status-badge"
                      :class="`status-${reminderStatus(r.date)}`"
                    >
                      {{ reminderStatus(r.date) === 'overdue' ? '逾期' : reminderStatus(r.date) === 'today' ? '今日' : '待办' }}
                      {{ r.date }}
                    </span>
                    <span class="reminder-text">{{ r.title }}</span>
                  </li>
                </ul>
              </div>

              <!-- Missing Evidence Section (capped to 50 max) -->
              <div v-if="item.missing_evidence && item.missing_evidence.length > 0" class="overview-case-section">
                <div class="overview-section-label">
                  <Paperclip :size="12" aria-hidden="true" />
                  <span>待补证据（{{ item.missing_evidence.length }}）</span>
                </div>
                <div class="overview-evidence-tags">
                  <span
                    v-for="e in item.missing_evidence"
                    :key="e.id"
                    class="evidence-tag"
                  >
                    {{ e.name }}
                  </span>
                </div>
              </div>
            </article>
          </div>
        </div>

        <!-- Pagination Controls -->
        <footer v-if="overview.totalPages.value > 1 || overview.total.value > 0" class="overview-pagination">
          <div class="pagination-info">
            共 {{ overview.total.value }} 个案件 · 第 {{ overview.currentPage.value }} / {{ overview.totalPages.value }} 页
          </div>
          <div class="pagination-actions">
            <button
              type="button"
              class="pagination-btn"
              :disabled="overview.currentPage.value <= 1 || overview.loading.value"
              aria-label="首页"
              @click="overview.firstPage()"
            >
              <ChevronsLeft :size="14" aria-hidden="true" />
              <span>首页</span>
            </button>
            <button
              type="button"
              class="pagination-btn"
              :disabled="overview.currentPage.value <= 1 || overview.loading.value"
              aria-label="上一页"
              @click="overview.prevPage()"
            >
              <ChevronLeft :size="14" aria-hidden="true" />
              <span>上一页</span>
            </button>
            <button
              type="button"
              class="pagination-btn"
              :disabled="overview.currentPage.value >= overview.totalPages.value || overview.loading.value"
              aria-label="下一页"
              @click="overview.nextPage()"
            >
              <span>下一页</span>
              <ChevronRight :size="14" aria-hidden="true" />
            </button>
            <button
              type="button"
              class="pagination-btn"
              :disabled="overview.currentPage.value >= overview.totalPages.value || overview.loading.value"
              aria-label="末页"
              @click="overview.lastPage()"
            >
              <span>末页</span>
              <ChevronsRight :size="14" aria-hidden="true" />
            </button>

            <!-- Jump to page -->
            <div class="pagination-jump">
              <input
                v-model="jumpPageInput"
                type="number"
                min="1"
                :max="overview.totalPages.value"
                class="pagination-jump-input"
                placeholder="页码"
                aria-label="跳转页码"
                :disabled="overview.loading.value"
                @keydown.enter.prevent="handleJumpPage"
              />
              <button
                type="button"
                class="pagination-jump-btn"
                :disabled="overview.loading.value || !jumpPageInput"
                @click="handleJumpPage"
              >
                跳转
              </button>
            </div>
          </div>
        </footer>
      </template>
    </div>
  </Modal>
</template>

<style scoped>
.overview-modal-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
  max-width: 820px;
  min-width: 0;
  box-sizing: border-box;
  overflow-x: hidden;
}

/* Unauth box */
.overview-unauth-box {
  padding: 32px 16px;
  text-align: center;
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.overview-unauth-text {
  margin: 0;
  font-size: 14px;
  color: var(--color-text-secondary);
}

/* Notice box */
.overview-server-notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 12px;
  background: var(--ink-50);
  border: 1px solid var(--ink-200);
  border-radius: var(--radius-sm);
  color: var(--ink-800);
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.overview-notice-icon {
  flex-shrink: 0;
  color: var(--color-primary);
  margin-top: 2px;
}

/* Controls Bar */
.overview-controls-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
}

.overview-scope-tabs {
  display: inline-flex;
  align-items: center;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 2px;
  gap: 2px;
}
.overview-tab-btn {
  border: 0;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: 12px;
  padding: 4px 10px;
  border-radius: var(--radius-xs, 2px);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
  white-space: nowrap;
}
.overview-tab-btn.active {
  background: var(--color-surface);
  color: var(--color-primary);
  font-weight: 600;
  box-shadow: var(--shadow-1);
}

.overview-search-form {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.overview-search-input-wrap {
  display: inline-flex;
  align-items: center;
  position: relative;
  min-width: 160px;
  max-width: 260px;
}
.overview-search-icon {
  position: absolute;
  left: 8px;
  color: var(--color-text-tertiary);
  pointer-events: none;
}
.overview-search-input {
  width: 100%;
  height: 30px !important;
  padding: 4px 24px 4px 26px !important;
  font-size: 12px !important;
  border: 1px solid var(--color-border) !important;
  border-radius: var(--radius-sm) !important;
  background: var(--color-surface) !important;
}
.overview-search-input:focus {
  border-color: var(--color-primary) !important;
  outline: none;
  box-shadow: var(--focus-halo);
}
.overview-search-input:focus-visible {
  outline: 2px solid transparent;
  border-color: var(--color-primary) !important;
  box-shadow: var(--focus-ring);
}
.overview-clear-btn {
  position: absolute;
  right: 6px;
  border: 0;
  background: transparent;
  color: var(--color-text-tertiary);
  cursor: pointer;
  padding: 2px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.overview-search-btn {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--color-primary-border);
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-size: 12px;
  font-weight: 500;
  border-radius: var(--radius-sm);
  cursor: pointer;
  white-space: nowrap;
}
.overview-search-btn:hover:not(:disabled) {
  background: var(--color-primary);
  color: var(--color-primary-text);
}
.overview-refresh-btn {
  height: 30px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0 8px;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: 12px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  white-space: nowrap;
}
.overview-refresh-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

/* Unified KPI Filter Cards */
.overview-kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}

.overview-kpi-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 10px 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  color: var(--color-text-secondary);
  cursor: pointer;
  text-align: left;
  transition: border-color var(--duration-fast) var(--ease-standard),
              background-color var(--duration-fast) var(--ease-standard),
              box-shadow var(--duration-fast) var(--ease-standard);
}

.overview-kpi-card:hover:not(:disabled) {
  border-color: var(--color-primary-border);
  background: var(--color-surface-subtle);
}

.kpi-value {
  font-size: 20px;
  font-weight: var(--weight-bold);
  line-height: 1.2;
  color: var(--color-text-strong);
  font-variant-numeric: tabular-nums;
}

.kpi-label {
  font-size: 11px;
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  white-space: nowrap;
}

.overview-kpi-card.kpi-overdue.has-alert {
  background: var(--color-danger-soft);
  border-color: var(--color-danger-border);
}

.overview-kpi-card.kpi-overdue.has-alert .kpi-value,
.overview-kpi-card.kpi-overdue.has-alert .kpi-label {
  color: var(--color-danger-text);
}

.overview-kpi-card.kpi-today.has-alert {
  background: var(--color-warning-soft);
  border-color: var(--color-warning-border);
}

.overview-kpi-card.kpi-today.has-alert .kpi-value,
.overview-kpi-card.kpi-today.has-alert .kpi-label {
  color: var(--color-warning-text);
}

.overview-kpi-card.active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  box-shadow: var(--shadow-1);
}

.overview-kpi-card.active .kpi-value,
.overview-kpi-card.active .kpi-label {
  color: var(--color-primary-text);
}

.overview-skeleton-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

@media (max-width: 640px) {
  .overview-kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

/* Content Area */
.overview-content-area {
  min-height: 200px;
  max-height: min(58vh, 520px);
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.overview-state-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px 16px;
  gap: 12px;
  color: var(--color-text-secondary);
  font-size: 13px;
  text-align: center;
}
.overview-error-box {
  color: var(--cinnabar-700);
  background: var(--cinnabar-50);
  border: 1px solid var(--color-danger-border);
  border-radius: var(--radius-sm);
  padding: 20px 16px;
}
.overview-empty-box {
  background: var(--color-surface-sunken);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-sm);
}
.overview-empty-text {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-secondary);
}
.overview-empty-hint {
  margin: 0;
  font-size: 12px;
  color: var(--color-text-tertiary);
}
.overview-reset-filter-btn {
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-primary);
  font-size: 12px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  cursor: pointer;
}

/* Case Card */
.overview-case-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.overview-case-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  box-sizing: border-box;
  transition: border-color var(--duration-fast) var(--ease-standard);
}
.overview-case-card:hover {
  border-color: var(--color-primary-border);
}

.overview-case-header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.overview-title-group {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex-wrap: wrap;
}
.overview-case-title-btn {
  border: 0;
  background: transparent;
  color: var(--color-primary);
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  padding: 0;
  text-align: left;
  line-height: 1.4;
  word-break: break-word;
  overflow-wrap: anywhere;
  text-decoration: none;
}
.overview-case-title-btn:hover {
  text-decoration: underline;
  color: var(--color-primary-hover);
}
.overview-badge-archived {
  font-size: 11px;
  color: var(--color-text-tertiary);
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  padding: 1px 5px;
  border-radius: var(--radius-xs, 2px);
  white-space: nowrap;
}
.overview-case-meta {
  font-size: 11px;
  color: var(--color-text-tertiary);
  white-space: nowrap;
}

.overview-case-section {
  display: flex;
  flex-direction: column;
  gap: 4px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-divider);
  border-radius: var(--radius-xs, 2px);
  padding: 8px 10px;
  min-width: 0;
  box-sizing: border-box;
}
.overview-section-label {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.overview-reminders-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.overview-reminder-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 12px;
  line-height: 1.4;
  min-width: 0;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.reminder-status-badge {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 600;
  padding: 1px 5px;
  border-radius: var(--radius-xs, 2px);
  white-space: nowrap;
}
.reminder-status-badge.status-overdue {
  background: var(--cinnabar-50);
  border: 1px solid var(--color-danger-border);
  color: var(--cinnabar-700);
}
.reminder-status-badge.status-today {
  background: var(--color-status-need-soft);
  border: 1px solid var(--color-status-need-border);
  color: var(--color-status-need);
}
.reminder-status-badge.status-upcoming {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}
.reminder-text {
  color: var(--color-text);
  min-width: 0;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.overview-evidence-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
}
.evidence-tag {
  font-size: 11px;
  color: var(--ink-800);
  background: var(--ink-50);
  border: 1px solid var(--ink-200);
  padding: 1px 6px;
  border-radius: var(--radius-xs, 2px);
  word-break: break-word;
  overflow-wrap: anywhere;
  max-width: 100%;
}

/* Pagination */
.overview-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--color-border);
  font-size: 12px;
}
.pagination-info {
  color: var(--color-text-secondary);
  font-size: 12px;
  white-space: nowrap;
}
.pagination-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.pagination-btn {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  height: 28px;
  padding: 0 6px;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: 11px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  white-space: nowrap;
}
.pagination-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  color: var(--color-text);
}
.pagination-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.pagination-jump {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: 4px;
}
.pagination-jump-input {
  width: 48px !important;
  height: 28px !important;
  padding: 2px 4px !important;
  text-align: center;
  font-size: 11px !important;
  border: 1px solid var(--color-border) !important;
  border-radius: var(--radius-sm) !important;
  background: var(--color-surface) !important;
}
.pagination-jump-btn {
  height: 28px;
  padding: 0 6px;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: 11px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  white-space: nowrap;
}
.pagination-jump-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.overview-spinning {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

/* 324px Mobile Screen Constraints */
@media (max-width: 480px) {
  .overview-modal-wrap {
    gap: 8px;
  }
  .overview-search-input-wrap {
    min-width: 120px;
    max-width: 100%;
    flex: 1;
  }
  .overview-search-form {
    width: 100%;
  }
  .overview-case-header {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
  }
}

@media (max-width: 324px) {
  .overview-modal-wrap {
    padding: 0;
    gap: 6px;
  }
  .overview-case-card {
    padding: 8px;
  }
  .overview-tab-btn,
  .overview-filter-btn {
    padding: 3px 6px;
    font-size: 11px;
  }
  .pagination-actions {
    width: 100%;
    justify-content: flex-start;
  }
}
</style>
