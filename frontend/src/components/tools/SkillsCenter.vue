<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import {
  getSkills,
  filterSkills,
  DEFAULT_SKILLS,
  type SkillItem,
  type SkillAction,
} from '@/api/skills';
import {
  LayoutGrid,
  FileStack,
  Search,
  FileCheck,
  FileSearch,
  FileEdit,
  BookOpen,
  ArrowRight,
  CalendarClock,
  Target,
  FileQuestion,
  MessageSquareReply,
  GitCompare,
  Handshake,
} from 'lucide-vue-next';

const emit = defineEmits<{
  'select-skill': [action: SkillAction];
}>();

interface QuickActionItem {
  action: SkillAction;
  name: string;
  desc: string;
  icon: typeof FileCheck;
}

const quickActions: QuickActionItem[] = [
  {
    action: 'materials',
    name: '看懂手里的材料',
    desc: '粘贴文字或上传PDF/图片，梳理线索和待核对事项',
    icon: FileCheck,
  },
  {
    action: 'negotiation',
    name: '准备联系对方',
    desc: '写事情经过和诉求，准备可编辑的沟通消息',
    icon: Handshake,
  },
  {
    action: 'documents',
    name: '写一份文书',
    desc: '写给谁、什么事、希望怎样处理，按用途起草',
    icon: FileEdit,
  },
];

function selectSkill(action: SkillAction) {
  emit('select-skill', action);
}

const skills = ref<SkillItem[]>([...DEFAULT_SKILLS]);
const loading = ref(false);
const searchQuery = ref('');
const selectedCategory = ref('全部');

const categories = computed(() => {
  const set = new Set<string>();
  skills.value.forEach((s) => {
    if (s.category) set.add(s.category);
  });
  return ['全部', ...Array.from(set)];
});

const filteredSkills = computed(() => {
  return filterSkills(skills.value, searchQuery.value, selectedCategory.value);
});

function getActionIcon(action: SkillAction) {
  switch (action) {
    case 'crosscheck':
      return FileStack;
    case 'materials':
      return FileCheck;
    case 'contracts':
      return FileSearch;
    case 'documents':
      return FileEdit;
    case 'laws':
      return BookOpen;
    case 'timeline':
      return CalendarClock;
    case 'issues':
      return Target;
    case 'evidence-gaps':
      return FileQuestion;
    case 'reply-analysis':
      return MessageSquareReply;
    case 'comparison':
      return GitCompare;
    case 'negotiation':
      return Handshake;
    default:
      return LayoutGrid;
  }
}

function getAiRequirementLabel(skill: SkillItem): string {
  if (skill.requires_ai) {
    return '需 AI 支持';
  }
  if (skill.action === 'comparison') {
    return '本地比对 / 免AI';
  }
  if (skill.action === 'laws') {
    return '法条检索 / 免AI';
  }
  if (skill.action === 'documents') {
    return '模板起草 / 可选AI';
  }
  return '支持规则 / 可选AI';
}

let activeController: AbortController | null = null;
let requestVersion = 0;
let isUnmounted = false;

function isAbortError(err: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  return Boolean(
    err &&
      typeof err === 'object' &&
      'name' in err &&
      (err as { name?: unknown }).name === 'AbortError'
  );
}

async function loadSkills() {
  if (isUnmounted) return;
  if (activeController) {
    activeController.abort();
    activeController = null;
  }
  const controller = new AbortController();
  activeController = controller;
  const version = ++requestVersion;
  loading.value = true;
  try {
    const res = await getSkills(controller.signal);
    if (isUnmounted || version !== requestVersion || controller.signal.aborted) {
      return;
    }
    skills.value = res.skills;
  } catch (err) {
    if (isUnmounted || version !== requestVersion || isAbortError(err, controller.signal)) {
      return;
    }
    skills.value = [...DEFAULT_SKILLS];
  } finally {
    if (activeController === controller) {
      activeController = null;
    }
    if (!isUnmounted && version === requestVersion) {
      loading.value = false;
    }
  }
}

function disposeSkillsRequest() {
  isUnmounted = true;
  requestVersion++;
  if (activeController) {
    activeController.abort();
    activeController = null;
  }
}

onMounted(() => {
  void loadSkills();
});

onBeforeUnmount(() => {
  disposeSkillsRequest();
});
</script>

<template>
  <div class="skills-center" role="region" aria-label="技能中心">
    <!-- Header -->
    <header class="skills-header">
      <h2 class="skills-main-title">技能中心</h2>
      <p class="skills-subtitle">
        选择你想做的事情，直接进入对应工具整理内容。打开工具不会自动发起分析或消耗额度，确认后再由你决定。
      </p>
    </header>

    <!-- Quick Actions / 先选你要做的事 -->
    <section class="quick-actions-section" aria-label="先选你要做的事">
      <div class="quick-actions-header">
        <h3 class="quick-actions-title">先选你要做的事</h3>
      </div>
      <div class="quick-actions-grid" role="group" aria-label="常用快捷入口">
        <button
          v-for="item in quickActions"
          :key="item.action"
          type="button"
          class="quick-action-card"
          :data-action="item.action"
          @click="selectSkill(item.action)"
        >
          <span class="quick-action-icon-box">
            <component :is="item.icon" :size="16" aria-hidden="true" />
          </span>
          <span class="quick-action-body">
            <span class="quick-action-name">{{ item.name }}</span>
            <span class="quick-action-desc">{{ item.desc }}</span>
          </span>
        </button>
      </div>
    </section>

    <!-- Catalog Heading & Inline Search/Filter -->
    <section class="catalog-section" aria-label="实务技能目录">
      <div class="catalog-header">
        <h3 class="catalog-title">实务技能目录</h3>
        <div class="search-input-wrapper">
          <Search :size="14" class="search-icon" aria-hidden="true" />
          <input
            v-model="searchQuery"
            type="search"
            class="skills-search-input"
            placeholder="搜索技能名称或场景…"
            aria-label="搜索技能"
          />
        </div>
      </div>

      <nav class="category-tabs" aria-label="技能分类筛选">
        <button
          v-for="cat in categories"
          :key="cat"
          type="button"
          class="category-pill-btn"
          :class="{ 'is-active': selectedCategory === cat }"
          @click="selectedCategory = cat"
        >
          {{ cat }}
        </button>
      </nav>

      <!-- Skills List Grid -->
      <div v-if="filteredSkills.length > 0" class="skills-grid">
        <article
          v-for="skill in filteredSkills"
          :key="skill.id"
          class="skill-card"
          :class="`skill-${skill.action}`"
          tabindex="0"
          @click="emit('select-skill', skill.action)"
          @keydown.enter="emit('select-skill', skill.action)"
        >
          <div class="skill-card-head">
            <div class="skill-head-left">
              <component :is="getActionIcon(skill.action)" :size="16" class="skill-main-icon" aria-hidden="true" />
              <h3 class="skill-title">{{ skill.title }}</h3>
            </div>
            <ArrowRight :size="14" class="action-arrow" aria-hidden="true" />
          </div>

          <p class="skill-desc">{{ skill.description }}</p>

          <div class="skill-meta-row">
            <span class="skill-category-tag">{{ skill.category }}</span>
            <span class="skill-meta-sep" aria-hidden="true">·</span>
            <span v-if="skill.requires_ai" class="skill-ai-tag">需 AI 支持</span>
            <span v-else class="skill-rule-tag">{{ getAiRequirementLabel(skill) }}</span>
          </div>
        </article>
      </div>

      <!-- Empty State -->
      <div v-else class="skills-empty-state" role="status">
        <p class="empty-title">未找到匹配的技能</p>
        <p class="empty-hint">请尝试调整搜索关键词或切换全部分类。</p>
        <button
          type="button"
          class="live-button live-button-sm reset-filter-btn"
          @click="searchQuery = ''; selectedCategory = '全部'"
        >
          重置筛选条件
        </button>
      </div>
    </section>

    <!-- Footnote / Boundary Reminder -->
    <footer class="skills-footer-note" role="note">
      <span>按技能展示引用或比对结果，请核对原件和适用范围。</span>
    </footer>
  </div>
</template>

<style scoped>
.skills-center {
  display: flex;
  flex-direction: column;
  gap: 24px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.skills-header {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.skills-main-title {
  margin: 0;
  font-family: var(--font-sans);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink-950);
  letter-spacing: -0.01em;
}

.skills-subtitle {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.quick-actions-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.quick-actions-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.quick-actions-title,
.catalog-title {
  margin: 0;
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--color-text-tertiary);
  letter-spacing: 0.04em;
}

.quick-actions-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.quick-action-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: 13px 14px;
  text-align: left;
  cursor: pointer;
  color: inherit;
  font: inherit;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard);
}

.quick-action-card:hover {
  background: var(--color-surface-sunken);
  border-color: var(--color-border-strong);
}

.quick-action-card:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.quick-action-icon-box {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  background: var(--color-surface-sunken);
  color: var(--ink-800);
  flex-shrink: 0;
  margin-top: 1px;
}

.quick-action-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.quick-action-name {
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--ink-950);
  line-height: 1.35;
}

.quick-action-desc {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.45;
}

@media (max-width: 768px) {
  .quick-actions-grid {
    grid-template-columns: 1fr;
  }
}

.catalog-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 16px;
  border-top: 1px solid var(--color-divider);
}

.catalog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.search-input-wrapper {
  display: flex;
  align-items: center;
  gap: 7px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 5px 10px;
  width: 240px;
  max-width: 100%;
  transition: border-color var(--duration-fast) var(--ease-standard);
}

.search-input-wrapper:focus-within {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
  outline: 2px solid transparent;
  outline-offset: 2px;
}

.search-input-wrapper:has(.skills-search-input:focus-visible) {
  outline: 2px solid transparent;
  outline-offset: 2px;
  box-shadow: var(--focus-ring);
}

@media (forced-colors: active) {
  .search-input-wrapper:focus-within,
  .search-input-wrapper:has(.skills-search-input:focus-visible) {
    outline: 2px solid Highlight;
    outline-offset: 2px;
  }
}

.search-icon {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
}

.skills-search-input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  outline: none;
  font-size: var(--text-xs);
  color: var(--color-text);
}

.skills-search-input:focus-visible {
  outline: none;
  box-shadow: none;
}

.category-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.category-pill-btn {
  padding: 4px 10px;
  border: 1px solid transparent;
  background: transparent;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.category-pill-btn:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.category-pill-btn.is-active {
  background: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: 500;
}

.skills-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(248px, 1fr));
  gap: 12px;
}

.skill-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: 14px 16px;
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              box-shadow var(--duration-fast) var(--ease-standard);
}

.skill-card:hover {
  border-color: var(--color-primary-border);
  background: var(--color-surface-subtle);
  box-shadow: var(--shadow-1);
}

.skill-card:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.skill-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.skill-head-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.skill-main-icon {
  color: var(--ink-700);
  flex-shrink: 0;
}

.skill-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--ink-950);
  line-height: 1.35;
}

.action-arrow {
  color: var(--color-text-disabled);
  flex-shrink: 0;
  transition: color var(--duration-fast) var(--ease-standard),
              transform var(--duration-fast) var(--ease-standard);
}

.skill-card:hover .action-arrow {
  color: var(--color-primary);
  transform: translateX(2px);
}

.skill-desc {
  margin: 0;
  flex: 1;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.55;
}

.skill-meta-row {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: var(--color-text-tertiary);
  padding-top: 4px;
}

.skill-meta-sep {
  color: var(--gray-300);
}

.skill-category-tag,
.skill-rule-tag {
  color: var(--color-text-tertiary);
}

.skill-ai-tag {
  color: var(--color-text-secondary);
  font-weight: 500;
}

.skills-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 36px 20px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  text-align: center;
}

.empty-title {
  margin: 0 0 4px 0;
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--color-text);
}

.empty-hint {
  margin: 0 0 14px 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.skills-footer-note {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: 1.5;
  padding-top: 8px;
  border-top: 1px solid var(--color-divider);
}
</style>
