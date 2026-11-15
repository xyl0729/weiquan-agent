<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import {
  getSkills,
  filterSkills,
  DEFAULT_SKILLS,
  type SkillItem,
  type SkillAction,
} from '@/api/skills';
import {
  Sparkles,
  Search,
  FileCheck,
  FileSearch,
  FileEdit,
  BookOpen,
  ArrowRight,
  ShieldCheck,
  Zap,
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
      return Sparkles;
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
      return Sparkles;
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

onMounted(async () => {
  loading.value = true;
  try {
    const res = await getSkills();
    skills.value = res.skills;
  } catch {
    skills.value = [...DEFAULT_SKILLS];
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="skills-center" role="region" aria-label="技能中心">
    <!-- Header -->
    <header class="skills-header">
      <div class="skills-title-row">
        <div class="skills-badge">
          <Sparkles :size="16" class="skills-badge-icon" aria-hidden="true" />
          <span>实务技能目录</span>
        </div>
        <h2 class="skills-main-title">技能中心</h2>
      </div>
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
            <component :is="item.icon" :size="18" aria-hidden="true" />
          </span>
          <span class="quick-action-body">
            <span class="quick-action-name">{{ item.name }}</span>
            <span class="quick-action-desc">{{ item.desc }}</span>
          </span>
        </button>
      </div>
    </section>

    <!-- Search & Filter Controls -->
    <div class="skills-filter-bar">
      <div class="search-input-wrapper">
        <Search :size="15" class="search-icon" aria-hidden="true" />
        <input
          v-model="searchQuery"
          type="search"
          class="skills-search-input"
          placeholder="搜索技能名称、实务场景或关键词…"
          aria-label="搜索技能"
        />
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
    </div>

    <!-- Skills Cards Grid -->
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
        <div class="skill-card-top">
          <div class="skill-icon-box">
            <component :is="getActionIcon(skill.action)" :size="20" class="skill-main-icon" aria-hidden="true" />
          </div>

          <div class="skill-meta-tags">
            <span class="skill-category-tag">{{ skill.category }}</span>
            <span v-if="skill.requires_ai" class="skill-ai-tag">
              <Zap :size="11" aria-hidden="true" />
              <span>需 AI 支持</span>
            </span>
            <span v-else class="skill-rule-tag">
              <ShieldCheck :size="11" aria-hidden="true" />
              <span>{{ getAiRequirementLabel(skill) }}</span>
            </span>
          </div>
        </div>

        <div class="skill-card-content">
          <h3 class="skill-title">{{ skill.title }}</h3>
          <p class="skill-desc">{{ skill.description }}</p>
        </div>

        <div class="skill-card-bottom">
          <span class="action-text">立即使用</span>
          <ArrowRight :size="14" class="action-arrow" aria-hidden="true" />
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

    <!-- Footnote / Boundary Reminder -->
    <footer class="skills-footer-note" role="note">
      <ShieldCheck :size="14" class="note-icon" aria-hidden="true" />
      <span>
        按技能展示引用或比对结果，请核对原件和适用范围。
      </span>
    </footer>
  </div>
</template>

<style scoped>
.skills-center {
  display: flex;
  flex-direction: column;
  gap: 20px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.skills-header {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.skills-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.skills-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  background: var(--color-surface-sunken, #f1f5f9);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: 9999px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary, #64748b);
  font-weight: 500;
}

.skills-badge-icon {
  color: var(--color-primary, #2563eb);
}

.skills-main-title {
  margin: 0;
  font-size: var(--text-xl, 20px);
  font-weight: 600;
  color: var(--color-text, #0f172a);
}

.skills-subtitle {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text-secondary, #64748b);
  line-height: var(--leading-normal, 1.5);
}

.quick-actions-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.quick-actions-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.quick-actions-title {
  margin: 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text, #0f172a);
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
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: 8px;
  padding: 12px;
  text-align: left;
  cursor: pointer;
  color: inherit;
  font: inherit;
  transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease;
}

.quick-action-card:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.05);
  transform: translateY(-1px);
}

.quick-action-card:focus-visible {
  outline: 2px solid var(--color-primary, #2563eb);
  outline-offset: 2px;
}

.quick-action-icon-box {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 6px;
  background: #eff6ff;
  color: var(--color-primary, #2563eb);
  flex-shrink: 0;
}

.quick-action-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.quick-action-name {
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text, #0f172a);
  line-height: 1.3;
}

.quick-action-desc {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary, #64748b);
  line-height: 1.4;
}

@media (max-width: 768px) {
  .quick-actions-grid {
    grid-template-columns: 1fr;
  }
}

.skills-filter-bar {
  display: flex;
  flex-direction: column;
  gap: 12px;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: 8px;
  padding: 12px 16px;
}

.search-input-wrapper {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--color-surface-sunken, #f8fafc);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: 6px;
  padding: 6px 10px;
}

.search-icon {
  color: var(--color-text-secondary, #94a3b8);
  flex-shrink: 0;
}

.skills-search-input {
  flex: 1;
  border: none;
  background: transparent;
  outline: none;
  font-size: var(--text-sm, 13px);
  color: var(--color-text, #0f172a);
}

.category-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.category-pill-btn {
  padding: 4px 10px;
  border: 1px solid transparent;
  background: var(--color-surface-sunken, #f1f5f9);
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary, #64748b);
  cursor: pointer;
  transition: all 0.15s ease;
}

.category-pill-btn:hover {
  background: #e2e8f0;
  color: var(--color-text, #0f172a);
}

.category-pill-btn.is-active {
  background: var(--color-primary, #2563eb);
  color: #ffffff;
  font-weight: 500;
}

.skills-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 16px;
}

.skill-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e8f0);
  border-radius: 8px;
  padding: 16px;
  cursor: pointer;
  transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease;
}

.skill-card:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.05);
  transform: translateY(-1px);
}

.skill-card:focus-visible {
  outline: 2px solid var(--color-primary, #2563eb);
  outline-offset: 2px;
}

.skill-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 12px;
  gap: 8px;
}

.skill-icon-box {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: #eff6ff;
  color: var(--color-primary, #2563eb);
  flex-shrink: 0;
}

.skill-meta-tags {
  display: flex;
  align-items: center;
  gap: 6px;
}

.skill-category-tag {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #475569;
}

.skill-ai-tag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
  background: #fef3c7;
  color: #b45309;
  font-weight: 500;
}

.skill-rule-tag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #334155;
  font-weight: 500;
}

.skill-card-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 16px;
}

.skill-title {
  margin: 0;
  font-size: var(--text-md, 15px);
  font-weight: 600;
  color: var(--color-text, #0f172a);
}

.skill-desc {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary, #64748b);
  line-height: 1.5;
}

.skill-card-bottom {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-primary, #2563eb);
  padding-top: 10px;
  border-top: 1px solid #f1f5f9;
}

.action-arrow {
  transition: transform 0.15s ease;
}

.skill-card:hover .action-arrow {
  transform: translateX(3px);
}

.skills-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px 20px;
  background: var(--color-surface, #ffffff);
  border: 1px dashed var(--color-border, #cbd5e1);
  border-radius: 8px;
  text-align: center;
}

.empty-title {
  margin: 0 0 4px 0;
  font-size: var(--text-md, 15px);
  font-weight: 600;
  color: var(--color-text, #0f172a);
}

.empty-hint {
  margin: 0 0 16px 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary, #64748b);
}

.skills-footer-note {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary, #64748b);
  line-height: 1.5;
  padding: 8px 12px;
  background: var(--color-surface-sunken, #f8fafc);
  border-radius: 6px;
  border: 1px solid var(--color-border, #e2e8f0);
}

.note-icon {
  color: var(--color-primary, #2563eb);
  flex-shrink: 0;
}
</style>
