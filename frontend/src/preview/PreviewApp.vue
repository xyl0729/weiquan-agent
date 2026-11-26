<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from "vue";
import HomeView from "@/views/HomeView.vue";
import CaseView from "@/views/CaseView.vue";
import ToastRegion from "@/components/common/ToastRegion.vue";
import { Compass, ChevronUp, ChevronDown } from "lucide-vue-next";

type ScreenType = "home" | "case";

interface PreviewOption {
  key: string;
  screen: ScreenType;
  variant: string;
  label: string;
}

const previewOptions: PreviewOption[] = [
  { key: "home", screen: "home", variant: "", label: "主页" },
  { key: "case-default", screen: "case", variant: "", label: "方案（多轮）" },
  { key: "case-degraded", screen: "case", variant: "degraded", label: "降级规则" },
  { key: "case-overtime", screen: "case", variant: "overtime", label: "时效（加班）" },
  { key: "case-guidance", screen: "case", variant: "guidance", label: "一般指引" },
  { key: "case-emergency", screen: "case", variant: "emergency", label: "紧急避险" },
  { key: "case-progress", screen: "case", variant: "progress", label: "生成中动画" },
];

const currentScreen = ref<ScreenType>("home");
const currentVariant = ref<string>("");
const toolbarCollapsed = ref(false);

const readUrlParams = () => {
  if (typeof window !== "undefined") {
    const params = new URLSearchParams(window.location.search);
    const screenParam = params.get("screen");
    const variantParam = params.get("variant");

    if (screenParam === "case") {
      currentScreen.value = "case";
    } else {
      currentScreen.value = "home";
    }

    currentVariant.value = variantParam || "";
  }
};

onMounted(() => {
  readUrlParams();
  window.addEventListener("popstate", readUrlParams);
});

onBeforeUnmount(() => {
  window.removeEventListener("popstate", readUrlParams);
});

const activeOptionKey = computed(() => {
  if (currentScreen.value === "home") return "home";
  if (!currentVariant.value) return "case-default";
  return `case-${currentVariant.value}`;
});

const selectOption = (opt: PreviewOption) => {
  currentScreen.value = opt.screen;
  currentVariant.value = opt.variant;

  if (typeof window !== "undefined") {
    const url = new URL(window.location.href);
    url.searchParams.set("screen", opt.screen);
    if (opt.variant) {
      url.searchParams.set("variant", opt.variant);
    } else {
      url.searchParams.delete("variant");
    }
    window.history.pushState({}, "", url.toString());
  }
};
</script>

<template>
  <div class="preview-app-root">
    <!-- View Switcher -->
    <HomeView v-if="currentScreen === 'home'" />
    <CaseView v-else :variant="currentVariant" />

    <!-- Global Toast Region -->
    <ToastRegion />

    <!-- Floating Preview Switcher Toolbar -->
    <aside class="floating-preview-toolbar" :class="{ 'is-collapsed': toolbarCollapsed }" aria-label="设计稿预览切换器">
      <div class="toolbar-header">
        <div class="toolbar-title-box">
          <Compass :size="14" class="toolbar-icon" />
          <span class="toolbar-title">设计稿状态切换</span>
        </div>
        <button
          type="button"
          class="collapse-toggle-btn"
          :aria-label="toolbarCollapsed ? '展开切换器' : '收起切换器'"
          @click="toolbarCollapsed = !toolbarCollapsed"
        >
          <component :is="toolbarCollapsed ? ChevronUp : ChevronDown" :size="14" />
        </button>
      </div>

      <div v-show="!toolbarCollapsed" class="toolbar-options">
        <button
          v-for="opt in previewOptions"
          :key="opt.key"
          type="button"
          class="preview-chip"
          :class="{ 'is-active': opt.key === activeOptionKey }"
          @click="selectOption(opt)"
        >
          {{ opt.label }}
        </button>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.preview-app-root {
  min-height: 100vh;
  min-height: 100dvh;
  position: relative;
  background-color: var(--color-bg);
}

.floating-preview-toolbar {
  position: fixed;
  bottom: var(--space-4);
  right: var(--space-4);
  z-index: var(--z-modal);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-3);
  padding: var(--space-2) var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  max-width: calc(100vw - var(--space-8));
}

.floating-preview-toolbar.is-collapsed {
  padding: var(--space-1) var(--space-2);
}

.toolbar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.toolbar-title-box {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}

.toolbar-icon {
  color: var(--color-primary);
}

.toolbar-title {
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-text-secondary);
}

.collapse-toggle-btn {
  background: none;
  border: none;
  padding: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--color-text-tertiary);
  cursor: pointer;
  border-radius: var(--radius-sm);
}

.collapse-toggle-btn:hover {
  color: var(--color-text);
}

.toolbar-options {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.preview-chip {
  padding: 3px var(--space-2);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  font-size: var(--text-xs);
  color: var(--color-text);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
  white-space: nowrap;
}

.preview-chip:hover {
  background-color: var(--color-surface-hover);
  border-color: var(--color-border-strong);
}

.preview-chip.is-active {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: var(--weight-medium);
}

@media (max-width: 600px) {
  .floating-preview-toolbar {
    bottom: var(--space-2);
    right: var(--space-2);
    left: var(--space-2);
    max-width: none;
  }
}
</style>
