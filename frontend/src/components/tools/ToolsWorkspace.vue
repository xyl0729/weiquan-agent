<script setup lang="ts">
import { computed, ref } from 'vue';
import LawSearchTool from './LawSearchTool.vue';
import MaterialReviewTool from './MaterialReviewTool.vue';
import DocumentDraftTool from './DocumentDraftTool.vue';
import type { CustomProviderRequest, ProviderItem } from '@/api/types';
import { BookOpen, FileCheck, FileEdit, ArrowLeft, Wrench } from 'lucide-vue-next';

export type ToolType = 'laws' | 'materials' | 'documents';

const props = withDefaults(
  defineProps<{
    activeTool?: ToolType;
    generation: number;
    identity: string;
    userId?: string | null;
    activeModelLabel?: string;
    isCustomModel?: boolean;
    customModelSnapshot?: CustomProviderRequest | null;
    selectedProviderId?: string | null;
    activeProvider?: ProviderItem | null;
  }>(),
  {
    activeTool: 'laws',
    userId: null,
    activeModelLabel: '平台默认 (DeepSeek)',
    isCustomModel: false,
    customModelSnapshot: null,
    selectedProviderId: null,
    activeProvider: null,
  }
);

const emit = defineEmits<{
  'select-tool': [tool: ToolType];
  'back-to-consultation': [];
  'login-request': [];
}>();

const materialToolRef = ref<InstanceType<typeof MaterialReviewTool> | null>(null);
const documentToolRef = ref<InstanceType<typeof DocumentDraftTool> | null>(null);

function isDirty(): boolean {
  if (props.activeTool === 'materials') {
    return materialToolRef.value?.isDirty ?? false;
  }
  if (props.activeTool === 'documents') {
    return documentToolRef.value?.isDirty ?? false;
  }
  return false;
}

function resetActiveTool(): void {
  if (props.activeTool === 'materials') {
    materialToolRef.value?.reset();
  } else if (props.activeTool === 'documents') {
    documentToolRef.value?.reset();
  }
}

function resetAllTools(): void {
  materialToolRef.value?.reset();
  documentToolRef.value?.reset();
}

defineExpose({
  isDirty,
  resetActiveTool,
  resetAllTools,
});
</script>

<template>
  <div class="tools-workspace" role="region" aria-label="独立法律工具工作区">
    <!-- Top Navigation Bar for Tools -->
    <header class="tools-navbar">
      <div class="tools-navbar-left">
        <button
          type="button"
          class="live-button live-button-sm back-consult-btn"
          aria-label="返回智能咨询"
          @click="emit('back-to-consultation')"
        >
          <ArrowLeft :size="15" aria-hidden="true" />
          <span>返回咨询</span>
        </button>

        <div class="tools-brand-tag">
          <Wrench :size="14" class="tools-tag-icon" aria-hidden="true" />
          <span>独立法律工具</span>
        </div>
      </div>

      <!-- Segmented Tool Switcher Tabs -->
      <nav class="tools-tabs-nav" role="tablist" aria-label="工具选择">
        <button
          type="button"
          role="tab"
          class="tool-tab-btn"
          :class="{ 'is-active': activeTool === 'laws' }"
          :aria-selected="activeTool === 'laws'"
          aria-label="切换到法规查询"
          @click="emit('select-tool', 'laws')"
        >
          <BookOpen :size="15" aria-hidden="true" />
          <span>法规查询</span>
        </button>

        <button
          type="button"
          role="tab"
          class="tool-tab-btn"
          :class="{ 'is-active': activeTool === 'materials' }"
          :aria-selected="activeTool === 'materials'"
          aria-label="切换到材料审阅"
          @click="emit('select-tool', 'materials')"
        >
          <FileCheck :size="15" aria-hidden="true" />
          <span>材料审阅</span>
        </button>

        <button
          type="button"
          role="tab"
          class="tool-tab-btn"
          :class="{ 'is-active': activeTool === 'documents' }"
          :aria-selected="activeTool === 'documents'"
          aria-label="切换到文书起草"
          @click="emit('select-tool', 'documents')"
        >
          <FileEdit :size="15" aria-hidden="true" />
          <span>文书起草</span>
        </button>
      </nav>
    </header>

    <!-- Center Independent Workspace Area -->
    <main class="tools-content-area" tabindex="-1">
      <div class="tools-content-inner">
        <!-- Tool 1: Law Search -->
        <LawSearchTool
          v-if="activeTool === 'laws'"
          :generation="generation"
        />

        <!-- Tool 2: Material Review -->
        <MaterialReviewTool
          v-else-if="activeTool === 'materials'"
          ref="materialToolRef"
          :generation="generation"
          :identity="identity"
          :user-id="userId"
          @login-request="emit('login-request')"
        />

        <!-- Tool 3: Document Drafting -->
        <DocumentDraftTool
          v-else-if="activeTool === 'documents'"
          ref="documentToolRef"
          :generation="generation"
          :identity="identity"
          :user-id="userId"
          :active-model-label="activeModelLabel"
          :is-custom-model="isCustomModel"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="selectedProviderId"
          :active-provider="activeProvider"
          @login-request="emit('login-request')"
        />
      </div>
    </main>
  </div>
</template>

<style scoped>
.tools-workspace {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 0;
  box-sizing: border-box;
  background-color: var(--color-bg, #f8fafc);
  overflow: hidden;
}

.tools-navbar {
  height: 52px;
  min-height: 52px;
  background-color: var(--color-surface, #ffffff);
  border-bottom: 1px solid var(--color-border, #e2e6ed);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  gap: 16px;
  flex-shrink: 0;
  box-sizing: border-box;
}

@media (max-width: 640px) {
  .tools-navbar {
    padding: 0 10px;
    height: auto;
    min-height: 48px;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 6px;
    padding-bottom: 6px;
  }
}

.tools-navbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.back-consult-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background-color: var(--color-surface, #ffffff);
  border: 1px solid var(--color-border, #e2e6ed);
  color: var(--color-text);
  font-weight: 500;
  padding: 5px 12px;
  border-radius: 6px;
  cursor: pointer;
}

.back-consult-btn:hover {
  background-color: var(--color-surface-hover, #f1f4f9);
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.tools-brand-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  background-color: var(--ink-50, #f2f6fa);
  border: 1px solid var(--ink-200, #c5d5e6);
  border-radius: 12px;
  font-size: var(--text-xs, 12px);
  font-weight: 600;
  color: var(--ink-700, #1e3a5f);
}

.tools-tag-icon {
  color: var(--color-primary);
}

.tools-tabs-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  background: var(--color-surface-sunken, #f8fafc);
  padding: 3px;
  border: 1px solid var(--color-border, #e2e6ed);
  border-radius: 8px;
}

.tool-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  font-size: var(--text-sm, 13px);
  font-weight: 500;
  color: var(--color-text-secondary);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.tool-tab-btn:hover {
  color: var(--color-text);
  background: rgba(255, 255, 255, 0.6);
}

.tool-tab-btn.is-active {
  background: var(--color-surface, #ffffff);
  color: var(--color-primary);
  font-weight: 600;
  border-color: var(--color-border, #e2e6ed);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}

.tools-content-area {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
  padding: 20px;
  box-sizing: border-box;
}

.tools-content-inner {
  max-width: 900px;
  margin: 0 auto;
  width: 100%;
}

@media (max-width: 640px) {
  .tools-content-area {
    padding: 12px 10px;
  }
}
</style>
