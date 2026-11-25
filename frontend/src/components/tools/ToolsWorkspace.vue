<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue';
import DocumentDraftTool from './DocumentDraftTool.vue';
import type { SkillAction } from '@/api/skills';
import type { PracticalSkillId } from '@/api/practical-skills';
import type { CustomProviderRequest, ProviderItem, Quota } from '@/api/types';
import {
  isMaterialsGroup,
  isCommunicationGroup,
  isDocumentsGroup,
  getToolGroup,
  type WorkspaceGroup,
  type ToolType,
} from '@/utils/workspace-groups';
import type { SharedMaterialSource } from '@/utils/shared-material';
import {
  BookOpen,
  FileCheck,
  FileEdit,
  ArrowLeft,
  Wrench,
  LayoutGrid,
  FileStack,
  CalendarClock,
  Target,
  FileQuestion,
  MessageSquareReply,
  GitCompare,
  Handshake,
} from 'lucide-vue-next';

export type { ToolType } from '@/utils/workspace-groups';

const LawSearchTool = defineAsyncComponent(() => import('./LawSearchTool.vue'));
const MaterialReviewTool = defineAsyncComponent(() => import('./MaterialReviewTool.vue'));
const SkillsCenter = defineAsyncComponent(() => import('./SkillsCenter.vue'));
const MaterialCrosscheckTool = defineAsyncComponent(() => import('./MaterialCrosscheckTool.vue'));
const PracticalSkillTool = defineAsyncComponent(() => import('./PracticalSkillTool.vue'));
const DocumentComparisonTool = defineAsyncComponent(() => import('./DocumentComparisonTool.vue'));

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
    currentSessionTitle?: string;
  }>(),
  {
    activeTool: 'skills',
    userId: null,
    currentSessionId: null,
    currentSessionTitle: '',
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
  'quota-refresh': [];
  'open-workbench': [];
}>();

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const isSavableTool = computed(() => {
  return (
    props.activeTool === 'materials' ||
    props.activeTool === 'crosscheck' ||
    props.activeTool === 'documents' ||
    props.activeTool === 'timeline' ||
    props.activeTool === 'issues' ||
    props.activeTool === 'evidence-gaps' ||
    props.activeTool === 'reply-analysis' ||
    props.activeTool === 'negotiation'
  );
});

const isSupportedIdentity = computed(() => {
  return props.identity === 'account' || props.identity === 'local';
});

const displaySessionTitle = computed(() => {
  const raw = props.currentSessionTitle?.trim();
  if (!raw || UUID_PATTERN.test(raw)) {
    return '当前咨询';
  }
  return raw;
});

const materialToolRef = ref<InstanceType<typeof MaterialReviewTool> | null>(null);
const documentToolRef = ref<InstanceType<typeof DocumentDraftTool> | null>(null);
const crosscheckToolRef = ref<InstanceType<typeof MaterialCrosscheckTool> | null>(null);
const practicalSkillToolRef = ref<InstanceType<typeof PracticalSkillTool> | null>(null);
const comparisonToolRef = ref<InstanceType<typeof DocumentComparisonTool> | null>(null);

function isPracticalSkill(tool?: string): tool is PracticalSkillId {
  return (
    tool === 'timeline' ||
    tool === 'issues' ||
    tool === 'evidence-gaps' ||
    tool === 'reply-analysis' ||
    tool === 'negotiation'
  );
}

function getPracticalSkillTabLabel(tool: PracticalSkillId): string {
  switch (tool) {
    case 'timeline':
      return '时间线';
    case 'issues':
      return '争议焦点';
    case 'evidence-gaps':
      return '证据缺口';
    case 'reply-analysis':
      return '答复分析';
    case 'negotiation':
      return '协商准备';
  }
}

function getPracticalSkillTabIcon(tool: PracticalSkillId) {
  switch (tool) {
    case 'timeline':
      return CalendarClock;
    case 'issues':
      return Target;
    case 'evidence-gaps':
      return FileQuestion;
    case 'reply-analysis':
      return MessageSquareReply;
    case 'negotiation':
      return Handshake;
  }
}

function isDirty(): boolean {
  if (props.activeTool === 'materials') {
    return materialToolRef.value?.isDirty ?? false;
  }
  if (props.activeTool === 'documents') {
    return documentToolRef.value?.isDirty ?? false;
  }
  if (props.activeTool === 'crosscheck') {
    return crosscheckToolRef.value?.isDirty() ?? false;
  }
  if (props.activeTool === 'comparison') {
    return comparisonToolRef.value?.isDirty() ?? false;
  }
  if (isPracticalSkill(props.activeTool)) {
    return practicalSkillToolRef.value?.isDirty() ?? false;
  }
  return false;
}

function resetActiveTool(): void {
  if (props.activeTool === 'materials') {
    materialToolRef.value?.reset();
  } else if (props.activeTool === 'documents') {
    documentToolRef.value?.reset();
  } else if (props.activeTool === 'crosscheck') {
    crosscheckToolRef.value?.reset();
  } else if (props.activeTool === 'comparison') {
    comparisonToolRef.value?.reset();
  } else if (isPracticalSkill(props.activeTool)) {
    practicalSkillToolRef.value?.reset();
  }
}

function resetAllTools(): void {
  materialToolRef.value?.reset();
  documentToolRef.value?.reset();
  crosscheckToolRef.value?.reset();
  comparisonToolRef.value?.reset();
  practicalSkillToolRef.value?.reset();
}

function recoverDocumentVersion(version: { title: string; body: string; kind?: string }): void {
  documentToolRef.value?.recoverVersion(version);
}

function onSelectSkill(action: SkillAction): void {
  switch (action) {
    case 'crosscheck':
      emit('select-tool', 'crosscheck');
      break;
    case 'comparison':
      emit('select-tool', 'comparison');
      break;
    case 'materials':
    case 'contracts':
      emit('select-tool', 'materials');
      break;
    case 'documents':
      emit('select-tool', 'documents');
      break;
    case 'laws':
      emit('select-tool', 'laws');
      break;
    case 'timeline':
      emit('select-tool', 'timeline');
      break;
    case 'issues':
      emit('select-tool', 'issues');
      break;
    case 'evidence-gaps':
      emit('select-tool', 'evidence-gaps');
      break;
    case 'reply-analysis':
      emit('select-tool', 'reply-analysis');
      break;
    case 'negotiation':
      emit('select-tool', 'negotiation');
      break;
    default:
      emit('select-tool', 'skills');
      break;
  }
}

const currentGroup = computed<WorkspaceGroup>(() => getToolGroup(props.activeTool));

const groupTitle = computed(() => {
  switch (currentGroup.value) {
    case 'materials':
      return '材料分析';
    case 'negotiation':
      return '沟通助手';
    case 'documents':
      return '文书起草';
    case 'laws':
      return '法规查询';
    case 'skills':
      return '技能中心';
  }
});

const groupIcon = computed(() => {
  switch (currentGroup.value) {
    case 'materials':
      return FileCheck;
    case 'negotiation':
      return Handshake;
    case 'documents':
      return FileEdit;
    case 'laws':
      return BookOpen;
    case 'skills':
      return LayoutGrid;
  }
});

const hasDesktopSubtabs = computed(() => {
  return (
    isMaterialsGroup(props.activeTool) ||
    isCommunicationGroup(props.activeTool) ||
    isDocumentsGroup(props.activeTool)
  );
});

function getActiveToolRawSources(): SharedMaterialSource[] {
  if (props.activeTool === 'materials') {
    return materialToolRef.value?.getRawSources?.() ?? [];
  }
  if (props.activeTool === 'documents') {
    return documentToolRef.value?.getRawSources?.() ?? [];
  }
  if (props.activeTool === 'crosscheck') {
    return crosscheckToolRef.value?.getRawSources?.() ?? [];
  }
  if (props.activeTool === 'comparison') {
    return comparisonToolRef.value?.getRawSources?.() ?? [];
  }
  if (isPracticalSkill(props.activeTool)) {
    return practicalSkillToolRef.value?.getRawSources?.() ?? [];
  }
  return [];
}

defineExpose({
  isDirty,
  resetActiveTool,
  resetAllTools,
  recoverDocumentVersion,
  getActiveToolRawSources,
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
          <component :is="groupIcon" :size="14" class="tools-tag-icon" aria-hidden="true" />
          <span>{{ groupTitle }}</span>
        </div>
      </div>

      <!-- Segmented Tool Switcher Tabs -->
      <nav class="tools-tabs-nav" :class="{ 'has-no-desktop-tabs': !hasDesktopSubtabs }" role="tablist" aria-label="工具选择">
        <!-- Small screen group switchers (live-mobile-only) -->
        <button
          type="button"
          role="tab"
          class="tool-tab-btn live-mobile-only"
          :class="{ 'is-active': isMaterialsGroup(activeTool) }"
          :aria-selected="isMaterialsGroup(activeTool)"
          aria-label="切换到材料分析"
          @click="emit('select-tool', 'materials')"
        >
          <span>材料分析</span>
        </button>
        <button
          type="button"
          role="tab"
          class="tool-tab-btn live-mobile-only"
          :class="{ 'is-active': isCommunicationGroup(activeTool) }"
          :aria-selected="isCommunicationGroup(activeTool)"
          aria-label="切换到沟通助手"
          @click="emit('select-tool', 'negotiation')"
        >
          <span>沟通助手</span>
        </button>
        <button
          type="button"
          role="tab"
          class="tool-tab-btn live-mobile-only"
          :class="{ 'is-active': isDocumentsGroup(activeTool) }"
          :aria-selected="isDocumentsGroup(activeTool)"
          aria-label="切换到文书起草"
          @click="emit('select-tool', 'documents')"
        >
          <span>文书起草</span>
        </button>
        <button
          type="button"
          role="tab"
          class="tool-tab-btn live-mobile-only"
          :class="{ 'is-active': activeTool === 'laws' }"
          :aria-selected="activeTool === 'laws'"
          aria-label="切换到法规查询"
          @click="emit('select-tool', 'laws')"
        >
          <span>法规查询</span>
        </button>
        <button
          type="button"
          role="tab"
          class="tool-tab-btn live-mobile-only"
          :class="{ 'is-active': activeTool === 'skills' }"
          :aria-selected="activeTool === 'skills'"
          aria-label="切换到技能中心"
          @click="emit('select-tool', 'skills')"
        >
          <span>技能中心</span>
        </button>

        <!-- Sub-tabs for Materials Group -->
        <template v-if="isMaterialsGroup(activeTool)">
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'materials' }"
            :aria-selected="activeTool === 'materials'"
            aria-label="材料审阅"
            @click="emit('select-tool', 'materials')"
          >
            <FileCheck :size="15" aria-hidden="true" />
            <span>材料审阅</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'crosscheck' }"
            :aria-selected="activeTool === 'crosscheck'"
            aria-label="多材料交叉核对"
            @click="emit('select-tool', 'crosscheck')"
          >
            <FileStack :size="15" aria-hidden="true" />
            <span>交叉核对</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'timeline' }"
            :aria-selected="activeTool === 'timeline'"
            aria-label="事件时间线"
            @click="emit('select-tool', 'timeline')"
          >
            <CalendarClock :size="15" aria-hidden="true" />
            <span>时间线</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'issues' }"
            :aria-selected="activeTool === 'issues'"
            aria-label="争议焦点提炼"
            @click="emit('select-tool', 'issues')"
          >
            <Target :size="15" aria-hidden="true" />
            <span>争议焦点</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'evidence-gaps' }"
            :aria-selected="activeTool === 'evidence-gaps'"
            aria-label="证据缺口检查"
            @click="emit('select-tool', 'evidence-gaps')"
          >
            <FileQuestion :size="15" aria-hidden="true" />
            <span>证据缺口</span>
          </button>
        </template>

        <!-- Sub-tabs for Communication Group -->
        <template v-else-if="isCommunicationGroup(activeTool)">
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'negotiation' }"
            :aria-selected="activeTool === 'negotiation'"
            aria-label="协商沟通准备"
            @click="emit('select-tool', 'negotiation')"
          >
            <Handshake :size="15" aria-hidden="true" />
            <span>协商准备</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'reply-analysis' }"
            :aria-selected="activeTool === 'reply-analysis'"
            aria-label="对方答复分析"
            @click="emit('select-tool', 'reply-analysis')"
          >
            <MessageSquareReply :size="15" aria-hidden="true" />
            <span>答复分析</span>
          </button>
        </template>

        <!-- Sub-tabs for Documents Group -->
        <template v-else-if="isDocumentsGroup(activeTool)">
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'documents' }"
            :aria-selected="activeTool === 'documents'"
            aria-label="文书起草"
            @click="emit('select-tool', 'documents')"
          >
            <FileEdit :size="15" aria-hidden="true" />
            <span>文书起草</span>
          </button>
          <button
            type="button"
            role="tab"
            class="tool-tab-btn"
            :class="{ 'is-active': activeTool === 'comparison' }"
            :aria-selected="activeTool === 'comparison'"
            aria-label="文书版本对比"
            @click="emit('select-tool', 'comparison')"
          >
            <GitCompare :size="15" aria-hidden="true" />
            <span>版本对比</span>
          </button>
        </template>
      </nav>
    </header>

    <!-- Center Independent Workspace Area -->
    <div class="tools-content-area" tabindex="-1">
      <div
        class="tools-content-inner"
        :class="{ 'is-comparison': activeTool === 'comparison' }"
      >
        <!-- Compact Save Context Explanation for Savable Tools -->
        <div
          v-if="isSavableTool"
          class="tools-save-banner"
          role="status"
          aria-label="保存说明"
        >
          <div class="save-banner-content">
            <template v-if="!currentSessionId">
              <span class="save-banner-text">当前未关联咨询。可以先生成并复制或下载；如需保存到咨询，请先复制或下载未保存的内容，再返回咨询，发送消息建立咨询或选择历史记录后打开工具。</span>
            </template>
            <template v-else-if="isSupportedIdentity">
              <span class="save-banner-text">保存位置：本咨询「<span class="save-banner-title">{{ displaySessionTitle }}</span>」</span>
              <button
                type="button"
                class="save-banner-action-btn"
                @click="emit('open-workbench')"
              >
                查看已保存文书与分析
              </button>
            </template>
            <template v-else>
              <span class="save-banner-text">当前身份不支持保存到咨询。请先登录账号后保存，或直接复制/下载当前结果。</span>
            </template>
          </div>
        </div>

        <!-- Tool 0: Skills Center -->
        <SkillsCenter
          v-if="activeTool === 'skills'"
          @select-skill="onSelectSkill"
        />

        <!-- Tool 0.5: Crosscheck -->
        <MaterialCrosscheckTool
          v-else-if="activeTool === 'crosscheck'"
          ref="crosscheckToolRef"
          :generation="generation"
          :identity="identity"
          :user-id="userId"
          :session-id="currentSessionId"
          :active-model-label="activeModelLabel"
          :is-custom-model="isCustomModel"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="selectedProviderId"
          :active-provider="activeProvider"
          @back-to-skills="emit('select-tool', 'skills')"
          @login-request="emit('login-request')"
          @quota-update="emit('quota-update', $event)"
          @quota-refresh="emit('quota-refresh')"
        />

        <!-- Tool 0.6: Practical Skills -->
        <PracticalSkillTool
          v-else-if="isPracticalSkill(activeTool)"
          ref="practicalSkillToolRef"
          :skill-id="activeTool"
          :generation="generation"
          :identity="identity"
          :user-id="userId"
          :session-id="currentSessionId"
          :active-model-label="activeModelLabel"
          :is-custom-model="isCustomModel"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="selectedProviderId"
          :active-provider="activeProvider"
          @back-to-skills="emit('select-tool', 'skills')"
          @login-request="emit('login-request')"
          @quota-update="emit('quota-update', $event)"
          @quota-refresh="emit('quota-refresh')"
        />

        <!-- Tool 0.7: Document Comparison -->
        <DocumentComparisonTool
          v-else-if="activeTool === 'comparison'"
          ref="comparisonToolRef"
          :generation="generation"
          :identity="identity"
          :user-id="userId"
          :session-id="currentSessionId"
          :active-model-label="activeModelLabel"
          :is-custom-model="isCustomModel"
          :custom-model-snapshot="customModelSnapshot"
          :selected-provider-id="selectedProviderId"
          :active-provider="activeProvider"
          @back-to-skills="emit('select-tool', 'skills')"
          @login-request="emit('login-request')"
        />

        <!-- Tool 1: Law Search -->
        <LawSearchTool
          v-else-if="activeTool === 'laws'"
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
          @quota-refresh="emit('quota-refresh')"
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
          @quota-refresh="emit('quota-refresh')"
        />
      </div>
    </div>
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
  background-color: var(--color-canvas);
  overflow: hidden;
}

.tools-navbar {
  height: 48px;
  min-height: 48px;
  background-color: var(--color-canvas);
  border-bottom: 1px solid var(--color-divider);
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
  gap: 12px;
  flex-shrink: 0;
}

.back-consult-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border-color: transparent;
  background: transparent;
  color: var(--color-text-secondary);
  padding: 3px 8px;
}
.back-consult-btn:hover:not(:disabled) {
  background: var(--color-surface-hover);
  border-color: transparent;
  color: var(--color-text);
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
  color: var(--color-text-secondary);
}

.tools-tabs-nav {
  display: flex;
  background: transparent;
  padding: 0;
  border-radius: 0;
  border: none;
  gap: 2px;
}

@media (min-width: 901px) {
  .tools-tabs-nav.has-no-desktop-tabs {
    display: none;
  }
}

.tool-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border: none;
  background: transparent;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-text-tertiary);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.tool-tab-btn:hover {
  color: var(--color-text);
  background: var(--color-surface-hover);
}

.tool-tab-btn.is-active {
  background: var(--color-surface-sunken);
  color: var(--ink-950);
  font-weight: 600;
  box-shadow: none;
}

.tools-content-area {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
  padding: 24px 28px 40px 28px;
  box-sizing: border-box;
}

.tools-content-inner {
  max-width: 820px;
  margin: 0 auto;
}

.tools-content-inner.is-comparison {
  max-width: 1100px;
}

.tools-save-banner {
  margin-bottom: 18px;
  padding: 7px 12px;
  background-color: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  line-height: 1.5;
  box-sizing: border-box;
  width: 100%;
}

.save-banner-content {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.save-banner-text {
  flex: 1 1 auto;
  min-width: 0;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.save-banner-title {
  color: var(--color-text);
  font-weight: 500;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.save-banner-action-btn {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  font-size: var(--text-xs, 12px);
  font-weight: 500;
  color: var(--color-link);
  background: transparent;
  border: none;
  border-radius: var(--radius-xs);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.save-banner-action-btn:hover {
  background-color: var(--color-surface-hover);
  color: var(--ink-950);
  text-decoration: underline;
}

@media (max-width: 900px) {
  .tools-navbar {
    padding: 8px 16px;
    height: auto;
    min-height: 48px;
    flex-wrap: wrap;
    gap: 8px;
  }

  .tools-tabs-nav {
    width: 100%;
    min-width: 0;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    justify-content: flex-start;
    flex-wrap: nowrap;
  }

  .tools-tabs-nav::-webkit-scrollbar {
    display: none;
  }

  .tool-tab-btn {
    flex: 0 0 auto;
    white-space: nowrap;
    justify-content: center;
  }
}

@media (max-width: 640px) {
  .tools-navbar {
    padding: 6px 12px;
    min-height: 44px;
    gap: 6px;
  }

  .tool-tab-btn {
    padding: 5px 10px;
    font-size: 11px;
    gap: 4px;
  }

  .tools-content-area {
    padding: 16px 12px 24px 12px;
  }
}
</style>
