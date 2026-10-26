<script setup lang="ts">
import { computed, ref } from 'vue';
import LawSearchTool from './LawSearchTool.vue';
import MaterialReviewTool from './MaterialReviewTool.vue';
import DocumentDraftTool from './DocumentDraftTool.vue';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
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
    currentSessionId?: string | null;
  }>(),
  {
    activeTool: 'laws',
    userId: null,
    currentSessionId: null,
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
  'quota-update': [quota: Quota];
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

function recoverDocumentVersion(version: { title: string; body: string; kind?: string }): void {
  documentToolRef.value?.recoverVersion(version);
}

defineExpose({
  isDirty,
  resetActiveTool,
  resetAllTools,
  recoverDocumentVersion,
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
          :session-id="currentSessionId"
          :active-model-label="activeModelLabel"
          :is-custom-model="isCustomModel"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="selectedProviderId"
          :active-provider="activeProvider"
          @login-request="emit('login-request')"
          @quota-update="emit('quota-update', $event)"
        />

        <!-- Tool 3: Document Drafting -->
        <DocumentDraftTool
          v-else-if="activeTool === 'documents'"
          ref="documentToolRef"
          :generation="generation"
          :identity="identity"
          :user-id="userId"
          :session-id="currentSessionId"
          :active-model-label="activeModelLabel"
          :is-custom-model="isCustomModel"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="selectedProviderId"
          :active-provider="activeProvider"
          @login-request="emit('login-request')"
          @quota-update="emit('quota-update', $event)"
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

.tools-navbar-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.back-consult-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.tools-brand-tag {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
}

.tools-tag-icon {
  color: var(--color-primary);
}

.tools-tabs-nav {
  display: flex;
  background: var(--color-surface-sunken, #f8fafc);
  padding: 3px;
  border-radius: 8px;
  border: 1px solid var(--color-border, #e2e6ed);
  gap: 2px;
}

.tool-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border: none;
  background: transparent;
  border-radius: 6px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast, 150ms) ease;
}

.tool-tab-btn:hover {
  color: var(--color-text);
  background: rgba(0, 0, 0, 0.03);
}

.tool-tab-btn.is-active {
  background: var(--color-surface, #ffffff);
  color: var(--color-primary);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.tools-content-area {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
  padding: 24px 20px 32px 20px;
  box-sizing: border-box;
}

.tools-content-inner {
  max-width: 860px;
  margin: 0 auto;
}

@media (max-width: 640px) {
  .tools-navbar {
    padding: 0 12px;
    height: auto;
    min-height: 48px;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 8px;
    padding-bottom: 8px;
  }

  .tools-tabs-nav {
    width: 100%;
    justify-content: space-around;
  }

  .tool-tab-btn {
    flex: 1;
    justify-content: center;
    padding: 6px 8px;
  }

  .tools-content-area {
    padding: 16px 12px 24px 12px;
  }
}
</style>
