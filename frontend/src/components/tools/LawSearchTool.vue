<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  searchLaws,
  formatLawItemAsText,
  copyTextToClipboard,
  type LawItem,
  type LawCorpusLaw,
  type LawSearchResponse,
} from '@/api/tools';
import { createCompositionTracker } from '@/live/composerKeyboard';
import { splitHighlightSegments } from '@/utils/highlight';
import {
  Search,
  RotateCcw,
  ExternalLink,
  BookOpen,
  AlertCircle,
  Loader2,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Copy,
  Check,
} from 'lucide-vue-next';

const props = defineProps<{
  generation: number;
}>();

// Draft form state (unsubmitted user input)
const queryInput = ref('');
const selectedLawDraft = ref('');
const limitSelect = ref(10);
const jumpInput = ref('');

// Committed applied state (drives results, pagination, and paging requests)
const appliedQuery = ref('');
const appliedLaw = ref('');
const committedOffset = ref(0);
const committedLimit = ref(10);
const responseData = ref<LawSearchResponse | null>(null);

const loading = ref(false);
const error = ref('');
const copiedRef = ref('');

const resultsContainerRef = ref<HTMLElement | null>(null);

const items = computed<LawItem[]>(() => responseData.value?.items ?? []);
const total = computed(() => responseData.value?.total ?? 0);
const lawsList = computed<LawCorpusLaw[]>(() => responseData.value?.laws ?? []);
const quickLawPills = computed<LawCorpusLaw[]>(() => lawsList.value.slice(0, 6));
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / committedLimit.value)));
const currentPage = computed(() => Math.floor(committedOffset.value / committedLimit.value) + 1);

const visiblePageNumbers = computed<Array<number | string>>(() => {
  const pages: Array<number | string> = [];
  const maxPages = totalPages.value;
  const current = currentPage.value;

  if (maxPages <= 7) {
    for (let i = 1; i <= maxPages; i++) {
      pages.push(i);
    }
  } else {
    pages.push(1);
    if (current > 3) {
      pages.push('...');
    }
    const start = Math.max(2, current - 1);
    const end = Math.min(maxPages - 1, current + 1);
    for (let i = start; i <= end; i++) {
      pages.push(i);
    }
    if (current < maxPages - 2) {
      pages.push('...');
    }
    pages.push(maxPages);
  }
  return pages;
});

const formattedIngestedDate = computed(() => {
  if (!responseData.value?.ingested_at) return '';
  return responseData.value.ingested_at.slice(0, 10);
});

const isDemoWarning = computed(() => {
  const w = responseData.value?.warning;
  return Boolean(w && w.includes('演示'));
});

const routineWarning = computed(() => {
  const w = responseData.value?.warning;
  if (w && !w.includes('演示')) {
    return w;
  }
  return '';
});

let activeAbortController: AbortController | null = null;
let searchGen = 0;
let copyTimer: ReturnType<typeof setTimeout> | null = null;
const jumpTracker = createCompositionTracker();

async function executeSearch(options: {
  q?: string;
  law?: string | null;
  offset: number;
  limit: number;
  mode: 'commit_search' | 'commit_category' | 'commit_limit' | 'paging' | 'initial';
  targetElement?: HTMLSelectElement | null;
}) {
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }

  const thisSearchGen = ++searchGen;
  const currentComponentGen = props.generation;
  const controller = new AbortController();
  activeAbortController = controller;

  loading.value = true;
  error.value = '';

  try {
    const res = await searchLaws(
      {
        q: options.q,
        law: options.law,
        offset: options.offset,
        limit: options.limit,
      },
      controller.signal
    );

    if (thisSearchGen === searchGen && currentComponentGen === props.generation) {
      responseData.value = res;
      appliedQuery.value = res.query ?? '';
      appliedLaw.value = res.selected_law ?? '';
      committedOffset.value = res.offset;
      committedLimit.value = res.limit;
      limitSelect.value = res.limit;
      selectedLawDraft.value = res.selected_law ?? '';

      if (options.mode === 'paging' && resultsContainerRef.value) {
        resultsContainerRef.value.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) {
      return;
    }
    if (thisSearchGen === searchGen && currentComponentGen === props.generation) {
      error.value = err?.userMessage || err?.message || '法规查询失败，请稍后重试。';
      // Failure recovery: keep committed result and restore inputs
      if (options.mode === 'commit_limit') {
        limitSelect.value = committedLimit.value;
        if (options.targetElement) {
          options.targetElement.value = String(committedLimit.value);
        }
      } else if (options.mode === 'commit_category') {
        selectedLawDraft.value = appliedLaw.value;
        if (options.targetElement) {
          options.targetElement.value = appliedLaw.value;
        }
      }
    }
  } finally {
    if (thisSearchGen === searchGen) {
      loading.value = false;
      activeAbortController = null;
    }
  }
}

function onSearchSubmit() {
  void executeSearch({
    q: queryInput.value.trim(),
    law: selectedLawDraft.value || null,
    offset: 0,
    limit: committedLimit.value,
    mode: 'commit_search',
  });
}

function onCategoryChange(event: Event) {
  const target = event.target as HTMLSelectElement | null;
  const newLaw = target?.value ?? selectedLawDraft.value;
  selectedLawDraft.value = newLaw;
  void executeSearch({
    q: queryInput.value.trim(),
    law: newLaw || null,
    offset: 0,
    limit: committedLimit.value,
    mode: 'commit_category',
    targetElement: target,
  });
}

function selectLawPill(lawName: string) {
  if (loading.value) return;
  const nextLaw = selectedLawDraft.value === lawName ? '' : lawName;
  selectedLawDraft.value = nextLaw;
  void executeSearch({
    q: queryInput.value.trim(),
    law: nextLaw || null,
    offset: 0,
    limit: committedLimit.value,
    mode: 'commit_category',
  });
}

function onLimitChange(event: Event) {
  const target = event.target as HTMLSelectElement | null;
  const newLimit = target ? Number(target.value) : limitSelect.value;
  void executeSearch({
    q: appliedQuery.value,
    law: appliedLaw.value || null,
    offset: 0,
    limit: newLimit,
    mode: 'commit_limit',
    targetElement: target,
  });
}

function onReset() {
  queryInput.value = '';
  selectedLawDraft.value = '';
  void executeSearch({
    q: '',
    law: null,
    offset: 0,
    limit: committedLimit.value,
    mode: 'commit_search',
  });
}

function goToPage(page: number) {
  if (loading.value || total.value === 0) return;
  const safePage = Math.max(1, Math.min(totalPages.value, page));
  if (safePage === currentPage.value) return;
  const targetOffset = (safePage - 1) * committedLimit.value;
  void executeSearch({
    q: appliedQuery.value,
    law: appliedLaw.value || null,
    offset: targetOffset,
    limit: committedLimit.value,
    mode: 'paging',
  });
}

function firstPage() {
  if (currentPage.value > 1) {
    goToPage(1);
  }
}

function prevPage() {
  if (currentPage.value > 1) {
    goToPage(currentPage.value - 1);
  }
}

function nextPage() {
  if (currentPage.value < totalPages.value) {
    goToPage(currentPage.value + 1);
  }
}

function lastPage() {
  if (currentPage.value < totalPages.value) {
    goToPage(totalPages.value);
  }
}

function handleJumpEnter(event: KeyboardEvent) {
  if (
    event.isComposing ||
    event.keyCode === 229 ||
    event.which === 229 ||
    jumpTracker.isComposing ||
    jumpTracker.isRecentlyEnded()
  ) {
    return;
  }
  handleJump();
}

function handleJump() {
  if (loading.value || total.value === 0) return;
  const raw = jumpInput.value.trim();
  jumpInput.value = '';
  if (!/^\d+$/.test(raw)) return;
  const parsed = Number(raw);
  if (!Number.isSafeInteger(parsed) || parsed < 1) return;
  goToPage(parsed);
}

async function copyLaw(item: LawItem) {
  const text = formatLawItemAsText(item);
  const ok = await copyTextToClipboard(text);
  if (ok) {
    error.value = '';
    copiedRef.value = item.ref;
    if (copyTimer) {
      clearTimeout(copyTimer);
    }
    copyTimer = setTimeout(() => {
      if (copiedRef.value === item.ref) {
        copiedRef.value = '';
      }
    }, 2000);
  } else {
    error.value = '复制法条失败，请手动选中文本复制。';
  }
}

function isSafeHttps(url: string): boolean {
  if (!url || typeof url !== 'string') return false;
  return url.toLowerCase().startsWith('https://');
}

watch(
  () => props.generation,
  () => {
    queryInput.value = '';
    selectedLawDraft.value = '';
    appliedQuery.value = '';
    appliedLaw.value = '';
    committedOffset.value = 0;
    committedLimit.value = 10;
    limitSelect.value = 10;
    void executeSearch({
      offset: 0,
      limit: 10,
      mode: 'initial',
    });
  }
);

onMounted(() => {
  void executeSearch({
    offset: 0,
    limit: committedLimit.value,
    mode: 'initial',
  });
});

onBeforeUnmount(() => {
  if (activeAbortController) {
    activeAbortController.abort();
    activeAbortController = null;
  }
  if (copyTimer) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
  jumpTracker.destroy();
});
</script>

<template>
  <div class="law-search-tool" role="region" aria-label="法规查询工作区">
    <header class="tool-intro-header">
      <div class="tool-title-row">
        <BookOpen :size="20" class="tool-title-icon" aria-hidden="true" />
        <h2 class="tool-main-title">法规查询</h2>
      </div>
      <p class="tool-main-desc">
        查询已收录的民商事与劳动维权常用法律法规条文。支持条号、关键词和常见口语查询，可按法规名称筛选。
      </p>
    </header>

    <!-- Quiet Coverage Notice Banner (Short quiet coverage line) -->
    <div class="law-quiet-banner" role="note">
      <div class="quiet-banner-main">
        <span class="quiet-banner-text">
          本语料库收录常用民商事与劳动维权法律法规，并非全国完整或实时法规库。
        </span>
        <details class="corpus-details">
          <summary class="corpus-details-summary">语料说明</summary>
          <div class="corpus-details-body">
            <p v-if="responseData?.corpus_notice" class="corpus-notice-full">{{ responseData.corpus_notice }}</p>
            <p v-if="routineWarning" class="corpus-warning-routine">{{ routineWarning }}</p>
            <p v-if="formattedIngestedDate" class="corpus-ingested-date">法库快照 {{ formattedIngestedDate }}</p>
          </div>
        </details>
      </div>
    </div>

    <!-- Prominent Demo Corpus Warning Banner (Cannot be hidden) -->
    <div v-if="isDemoWarning" class="law-warning-banner" role="alert">
      <AlertCircle :size="14" aria-hidden="true" />
      <span>{{ responseData?.warning }}</span>
    </div>

    <!-- Quick Law Category Filter Pills -->
    <div v-if="quickLawPills.length > 0" class="law-quick-pills" role="group" aria-label="快捷法规筛选">
      <button
        type="button"
        class="law-quick-pill"
        :class="{ 'is-active': !selectedLawDraft }"
        :aria-pressed="!selectedLawDraft"
        :disabled="loading"
        @click="selectLawPill('')"
      >
        全部法规
      </button>
      <button
        v-for="law in quickLawPills"
        :key="law.law_name"
        type="button"
        class="law-quick-pill"
        :class="{ 'is-active': selectedLawDraft === law.law_name }"
        :aria-pressed="selectedLawDraft === law.law_name"
        :disabled="loading"
        @click="selectLawPill(law.law_name)"
      >
        <span>{{ law.law_name }}</span>
        <span class="pill-count">{{ law.count }}</span>
      </button>
    </div>

    <!-- Search Form -->
    <form class="law-search-form" @submit.prevent="onSearchSubmit">
      <div class="law-inputs-grid">
        <div class="form-field query-field">
          <label for="law-search-input" class="field-label">条文关键词</label>
          <div class="input-with-icon">
            <Search :size="16" class="field-icon" aria-hidden="true" />
            <input
              id="law-search-input"
              v-model="queryInput"
              type="text"
              maxlength="120"
              class="base-input query-input"
              placeholder="输入关键词（如：押金、违约金、退款、试用期）"
              :disabled="loading"
            />
          </div>
        </div>

        <div class="form-field select-field">
          <label for="law-category-select" class="field-label">法规分类</label>
          <select
            id="law-category-select"
            :value="selectedLawDraft"
            class="base-select category-select"
            :disabled="loading"
            @change="onCategoryChange"
          >
            <option value="">全部已收录法规</option>
            <option
              v-for="law in lawsList"
              :key="law.law_name"
              :value="law.law_name"
            >
              {{ law.law_name }} ({{ law.count }})
            </option>
          </select>
        </div>
      </div>

      <div class="search-actions-row">
        <button
          type="submit"
          class="live-button live-primary search-submit-btn"
          :disabled="loading"
        >
          <Loader2 v-if="loading" :size="14" class="btn-spinner" aria-hidden="true" />
          <span>{{ loading ? '查询中…' : '查询法规' }}</span>
        </button>
        <button
          v-if="queryInput.trim() || selectedLawDraft"
          type="button"
          class="live-button reset-btn"
          :disabled="loading"
          @click="onReset"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>重置</span>
        </button>
      </div>
    </form>

    <!-- Error Alert -->
    <div v-if="error" class="law-error-banner" role="alert">
      <AlertCircle :size="16" aria-hidden="true" />
      <span>{{ error }}</span>
    </div>

    <!-- Results Overview & Top Pagination Toolbar -->
    <div ref="resultsContainerRef" class="results-stats-bar">
      <div class="stats-left">
        <span class="stats-total">
          共找到 <strong>{{ total }}</strong> 条相关法条
        </span>
        <span v-if="formattedIngestedDate" class="stats-date">
          （语料收录：{{ formattedIngestedDate }}）
        </span>
      </div>

      <!-- Top Compact Paging & Limit Controls -->
      <div class="stats-controls">
        <div class="limit-selector-wrap">
          <label for="top-limit-select" class="sr-only">每页条数</label>
          <select
            id="top-limit-select"
            :value="limitSelect"
            class="base-select limit-select"
            :disabled="loading"
            @change="onLimitChange"
          >
            <option :value="10">10条/页</option>
            <option :value="20">20条/页</option>
            <option :value="50">50条/页</option>
          </select>
        </div>

        <div v-if="totalPages > 1" class="top-pager-buttons" role="navigation" aria-label="顶部紧凑分页">
          <button
            type="button"
            class="live-button live-button-xs pager-nav-btn"
            :disabled="currentPage === 1 || loading"
            title="上一页"
            aria-label="上一页"
            @click="prevPage"
          >
            <ChevronLeft :size="13" aria-hidden="true" />
          </button>
          <span class="top-page-text">{{ currentPage }} / {{ totalPages }}</span>
          <button
            type="button"
            class="live-button live-button-xs pager-nav-btn"
            :disabled="currentPage === totalPages || loading"
            title="下一页"
            aria-label="下一页"
            @click="nextPage"
          >
            <ChevronRight :size="13" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>

    <!-- Loading Skeleton Cards -->
    <div v-if="loading" class="law-skeleton-list" role="status" aria-label="正在加载法条">
      <div v-for="n in 3" :key="n" class="skeleton-card law-skeleton-card" aria-hidden="true">
        <div class="law-skeleton-head">
          <span class="skeleton-shimmer skeleton-line-lg" />
          <span class="skeleton-shimmer skeleton-line-sm" />
        </div>
        <span class="skeleton-shimmer skeleton-line" />
        <span class="skeleton-shimmer skeleton-line-md" />
      </div>
    </div>

    <!-- Results List -->
    <div v-else-if="items.length > 0" class="law-results-list" role="feed" aria-label="法规条文列表">
      <article
        v-for="item in items"
        :key="item.ref"
        class="law-item-card"
        :aria-labelledby="`law-ref-${item.ref}`"
      >
        <header class="law-item-header">
          <div class="law-badges-wrap">
            <h3 :id="`law-ref-${item.ref}`" class="law-title-text">
              {{ item.law_name }} {{ item.article_no }}
            </h3>
            <span v-if="item.chapter" class="law-chapter-badge">
              {{ item.chapter }}
            </span>
          </div>

          <div class="law-meta-wrap">
            <span class="effective-date-text">生效：{{ item.effective_date }}</span>
            <a
              v-if="isSafeHttps(item.source_url)"
              :href="item.source_url"
              target="_blank"
              rel="noopener noreferrer"
              class="law-source-link"
              title="查看权威法律数据库出处"
            >
              <span>权威出处</span>
              <ExternalLink :size="12" aria-hidden="true" />
            </a>
            <span v-else class="law-source-plain">
              出处：{{ item.source_url }}
            </span>

            <!-- Single Law Copy Action Button -->
            <button
              type="button"
              class="law-copy-btn"
              :class="{ 'is-copied': copiedRef === item.ref }"
              :title="copiedRef === item.ref ? '已复制到剪贴板' : '复制法条及出处'"
              :aria-label="copiedRef === item.ref ? '已复制' : '复制法条'"
              @click="copyLaw(item)"
            >
              <Check v-if="copiedRef === item.ref" :size="12" class="copy-icon-success" aria-hidden="true" />
              <Copy v-else :size="12" aria-hidden="true" />
              <span>{{ copiedRef === item.ref ? '已复制' : '复制' }}</span>
            </button>
          </div>
        </header>

        <div class="law-item-body">
          <p class="law-content-text">
            <template
              v-for="(seg, segIdx) in splitHighlightSegments(item.content, appliedQuery)"
              :key="segIdx"
            >
              <mark v-if="seg.match" class="law-highlight-mark">{{ seg.text }}</mark>
              <template v-else>{{ seg.text }}</template>
            </template>
          </p>
        </div>
      </article>
    </div>

    <!-- Empty State -->
    <div v-else-if="!loading && !error" class="law-empty-state">
      <BookOpen :size="32" class="empty-icon" aria-hidden="true" />
      <p class="empty-title">未找到相关条文</p>
      <p class="empty-desc">
        请尝试简化或替换关键词，或切换法规分类后重试。
      </p>
    </div>

    <!-- Comprehensive Bottom Pagination Navigation -->
    <footer class="law-pagination-bar" aria-label="法规分页导航">
      <div class="pagination-main-group">
        <!-- First Page -->
        <button
          type="button"
          class="live-button live-button-sm pager-btn"
          :disabled="currentPage === 1 || loading"
          title="跳转到第一页"
          aria-label="跳转到第一页"
          @click="firstPage"
        >
          <ChevronsLeft :size="14" aria-hidden="true" />
          <span class="btn-text-desktop">首页</span>
        </button>

        <!-- Previous Page -->
        <button
          type="button"
          class="live-button live-button-sm pager-btn"
          :disabled="currentPage === 1 || loading"
          title="上一页"
          aria-label="上一页"
          @click="prevPage"
        >
          <ChevronLeft :size="14" aria-hidden="true" />
          <span>上一页</span>
        </button>

        <!-- Compact Page Numbers Pill Group -->
        <div class="page-numbers-group" role="group" aria-label="页码列表">
          <template v-for="(p, idx) in visiblePageNumbers" :key="idx">
            <span v-if="p === '...'" class="page-ellipsis">…</span>
            <button
              v-else
              type="button"
              class="page-number-btn"
              :class="{ 'is-active': p === currentPage }"
              :disabled="loading || p === currentPage"
              :aria-current="p === currentPage ? 'page' : undefined"
              @click="goToPage(p as number)"
            >
              {{ p }}
            </button>
          </template>
        </div>

        <!-- Next Page -->
        <button
          type="button"
          class="live-button live-button-sm pager-btn"
          :disabled="currentPage === totalPages || loading"
          title="下一页"
          aria-label="下一页"
          @click="nextPage"
        >
          <span>下一页</span>
          <ChevronRight :size="14" aria-hidden="true" />
        </button>

        <!-- Last Page -->
        <button
          type="button"
          class="live-button live-button-sm pager-btn"
          :disabled="currentPage === totalPages || loading"
          title="跳转到末页"
          aria-label="跳转到末页"
          @click="lastPage"
        >
          <span class="btn-text-desktop">末页</span>
          <ChevronsRight :size="14" aria-hidden="true" />
        </button>
      </div>

      <!-- Jump Input & Page Size Controls -->
      <div class="pagination-extra-group">
        <span class="pagination-info">
          第 {{ currentPage }} / {{ totalPages }} 页（共 {{ total }} 条）
        </span>

        <div class="jump-control-wrap">
          <label for="bottom-jump-input" class="jump-label">跳至</label>
          <input
            id="bottom-jump-input"
            v-model="jumpInput"
            type="text"
            inputmode="numeric"
            pattern="[0-9]*"
            class="base-input jump-input"
            placeholder="页码"
            :disabled="loading"
            @compositionstart="jumpTracker.onCompositionStart"
            @compositionend="jumpTracker.onCompositionEnd"
            @keydown.enter="handleJumpEnter"
          />
          <span class="jump-label">页</span>
          <button
            type="button"
            class="live-button live-button-sm jump-confirm-btn"
            :disabled="loading || !jumpInput.trim()"
            @click="handleJump"
          >
            跳转
          </button>
        </div>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.law-search-tool {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.tool-intro-header {
  margin-bottom: 4px;
}

.tool-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.tool-title-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.tool-main-title {
  margin: 0;
  font-size: var(--text-lg, 18px);
  font-weight: 600;
  color: var(--color-text);
  line-height: var(--leading-tight, 1.35);
}

.tool-main-desc {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal, 1.6);
}

.law-quiet-banner {
  display: flex;
  flex-direction: column;
  padding: 7px 12px;
  background-color: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.quiet-banner-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 12px;
}

.quiet-banner-text {
  flex: 1;
  min-width: 200px;
}

.corpus-details {
  font-size: 11px;
}

.corpus-details-summary {
  cursor: pointer;
  color: var(--color-primary);
  font-weight: 500;
}

.corpus-details-summary:hover {
  text-decoration: underline;
}

.corpus-details-body {
  margin-top: 6px;
  padding: 6px 8px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.corpus-details-body p {
  margin: 0;
}

.law-warning-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-xs, 4px);
  font-size: var(--text-xs, 12px);
  color: var(--color-warning-text);
}

.law-error-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  background-color: var(--color-status-escalate-soft);
  border: 1px solid var(--color-status-escalate-border);
  border-radius: 6px;
  color: var(--color-status-escalate);
  font-size: var(--text-sm, 13px);
}

.law-quick-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.law-quick-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.law-quick-pill:hover:not(:disabled) {
  border-color: var(--color-primary-border);
  background: var(--color-primary-soft);
  color: var(--color-primary);
}

.law-quick-pill.is-active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: 500;
}

.law-quick-pill .pill-count {
  font-size: 11px;
  opacity: 0.78;
  font-variant-numeric: tabular-nums;
}

.law-skeleton-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.law-skeleton-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.law-search-form {
  display: flex;
  flex-direction: row;
  align-items: flex-end;
  gap: 10px;
  padding: 12px 14px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.law-inputs-grid {
  flex: 1;
  min-width: 0;
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 10px;
}

@media (max-width: 720px) {
  .law-search-form {
    flex-direction: column;
    align-items: stretch;
  }
  .law-inputs-grid {
    grid-template-columns: 1fr;
  }
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.field-label {
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
}

.input-with-icon {
  position: relative;
  display: flex;
  align-items: center;
}

.field-icon {
  position: absolute;
  left: 10px;
  color: var(--color-text-tertiary);
  pointer-events: none;
}

.base-input {
  width: 100%;
  height: 36px;
  padding: 6px 12px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm, 13px);
  box-sizing: border-box;
}

.base-input:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: var(--focus-halo);
}

.query-input {
  padding-left: 32px;
}

.base-select {
  width: 100%;
  height: 36px;
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm, 13px);
  box-sizing: border-box;
}

.base-select:focus {
  border-color: var(--color-primary);
  outline: none;
  box-shadow: var(--focus-halo);
}

.search-actions-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.search-submit-btn {
  min-width: 92px;
  height: 36px;
}

.btn-spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.results-stats-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-tertiary);
  padding: 4px 6px;
  flex-wrap: wrap;
  gap: 8px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  scroll-margin-top: 16px;
}

.stats-left {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.stats-total strong {
  color: var(--color-text);
}

.stats-controls {
  display: flex;
  align-items: center;
  gap: 10px;
}

.limit-selector-wrap .limit-select {
  height: 28px;
  padding: 2px 6px;
  font-size: 12px;
  border-radius: 4px;
}

.top-pager-buttons {
  display: flex;
  align-items: center;
  gap: 4px;
}

.top-page-text {
  font-size: 11px;
  color: var(--color-text-secondary);
  font-weight: 500;
  padding: 0 4px;
}

.pager-nav-btn {
  padding: 2px 6px;
  height: 26px;
  min-width: 26px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.law-results-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.law-item-card {
  padding: 14px 16px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  transition: border-color var(--duration-fast, 150ms) ease;
}

.law-item-card:hover {
  border-color: var(--ink-300);
}

.law-item-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.law-badges-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.law-title-text {
  margin: 0;
  font-size: var(--text-base, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.law-chapter-badge {
  font-size: 11px;
  color: var(--color-primary);
  background-color: var(--color-primary-soft);
  padding: 1px 6px;
  border-radius: 4px;
  border: 1px solid var(--color-border);
}

.law-meta-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-tertiary);
  flex-shrink: 0;
}

.law-source-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--color-link);
  text-decoration: none;
  font-weight: 500;
}

.law-source-link:hover {
  text-decoration: underline;
}

.law-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  font-size: 11px;
  color: var(--color-text-secondary);
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.law-copy-btn:hover {
  background: var(--color-surface);
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.law-copy-btn.is-copied {
  background: var(--color-success-soft);
  border-color: var(--color-success-border);
  color: var(--color-success-text);
}

.copy-icon-success {
  color: var(--color-success);
}

.law-item-body {
  margin-top: 4px;
}

.law-content-text {
  margin: 0;
  font-family: var(--font-serif);
  font-size: var(--text-base, 14px);
  color: var(--color-text);
  line-height: 1.85;
  white-space: pre-wrap;
  word-break: break-word;
}

.law-highlight-mark {
  background-color: var(--color-mark-bg);
  color: var(--color-mark-text);
  padding: 0 2px;
  border-radius: 2px;
  font-weight: 500;
}

.law-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 48px 16px;
  text-align: center;
  background-color: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: 8px;
}

.empty-icon {
  color: var(--color-text-tertiary);
  margin-bottom: 12px;
}

.empty-title {
  margin: 0 0 6px 0;
  font-size: var(--text-base, 14px);
  font-weight: 600;
  color: var(--color-text);
}

.empty-desc {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

/* Bottom Pagination Navigation Bar */
.law-pagination-bar {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 16px 0 24px;
  border-top: 1px solid var(--color-border);
  margin-top: 8px;
}

.pagination-main-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: center;
}

.pager-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  font-size: 12px;
  height: 32px;
}

.page-numbers-group {
  display: flex;
  align-items: center;
  gap: 4px;
}

.page-number-btn {
  min-width: 30px;
  height: 30px;
  padding: 0 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 500;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.page-number-btn:hover:not(:disabled) {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.page-number-btn.is-active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  cursor: default;
}

.page-ellipsis {
  padding: 0 4px;
  font-size: 12px;
  color: var(--color-text-tertiary);
}

.pagination-extra-group {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  justify-content: center;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.jump-control-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}

.jump-label {
  font-size: 12px;
  color: var(--color-text-secondary);
}

.jump-input {
  width: 50px;
  height: 28px;
  padding: 2px 6px;
  text-align: center;
  font-size: 12px;
}

.jump-confirm-btn {
  height: 28px;
  padding: 0 8px;
  font-size: 12px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border-width: 0;
}

@media (max-width: 640px), (hover: none) and (pointer: coarse) {
  .pager-nav-btn {
    min-width: 40px;
    min-height: 40px;
    height: 40px;
    padding: 0 8px;
    flex-shrink: 0;
  }
  .top-page-text {
    white-space: nowrap;
  }
}

@media (max-width: 480px), (hover: none) and (pointer: coarse) {
  .pager-btn {
    min-width: 40px;
    min-height: 40px;
    height: 40px;
    padding: 4px 10px;
  }
  .page-number-btn {
    min-width: 40px;
    min-height: 40px;
    height: 40px;
    padding: 0 6px;
    font-size: 12px;
  }
}

/* Mobile responsive compact styling (324px / 390px) */
@media (max-width: 480px) {
  .btn-text-desktop {
    display: none;
  }
  .page-numbers-group {
    flex-wrap: wrap;
    justify-content: center;
  }
  .results-stats-bar {
    flex-direction: column;
    align-items: flex-start;
  }
  .stats-controls {
    width: 100%;
    justify-content: space-between;
  }
  .pagination-extra-group {
    flex-direction: column;
    gap: 8px;
  }
}
</style>
