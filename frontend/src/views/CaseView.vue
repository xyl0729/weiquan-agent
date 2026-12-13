<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from "vue";
import AppHeader from "@/components/business/AppHeader.vue";
import HistoryDrawer from "@/components/business/HistoryDrawer.vue";
import CaseSummaryPanel from "@/components/business/CaseSummaryPanel.vue";
import UserMessage from "@/components/business/UserMessage.vue";
import AssistantTurn from "@/components/business/AssistantTurn.vue";
import Composer from "@/components/business/Composer.vue";
import BaseBadge from "@/components/common/BaseBadge.vue";
import BaseButton from "@/components/common/BaseButton.vue";
import BaseSheet from "@/components/common/BaseSheet.vue";
import { fixtures, depositThread } from "@/preview/fixtures";
import type { ConsultResponse } from "@/api/types";
import { useToast } from "@/composables/useToast";
import { FileText, ArrowLeft } from "lucide-vue-next";

interface Props {
  variant?: string;
}

const props = withDefaults(defineProps<Props>(), {
  variant: "",
});

const { showToast } = useToast();

const historyOpen = ref(true);
const isMobile = ref(false);
const isTabletOrMobile = ref(false);
const summarySheetOpen = ref(false);
const replyInput = ref("");

const checkViewport = () => {
  if (typeof window !== "undefined") {
    const width = window.innerWidth;
    isMobile.value = width <= 768;
    isTabletOrMobile.value = width < 1200;
    if (isMobile.value) {
      historyOpen.value = false;
    } else {
      historyOpen.value = true;
    }
  }
};

onMounted(() => {
  checkViewport();
  window.addEventListener("resize", checkViewport);
});

onUnmounted(() => {
  window.removeEventListener("resize", checkViewport);
});

// Determine active turns based on variant
interface TurnItem {
  id: string;
  userMessage?: string;
  response: ConsultResponse;
  isProgress?: boolean;
}

const threadTurns = computed<TurnItem[]>(() => {
  switch (props.variant) {
    case "degraded":
      return [
        {
          id: "turn-degraded",
          userMessage: fixtures.degradedPlan.user_message,
          response: fixtures.degradedPlan.response,
        },
      ];
    case "overtime":
      return [
        {
          id: "turn-overtime",
          userMessage: fixtures.overtimePlan.user_message,
          response: fixtures.overtimePlan.response,
        },
      ];
    case "guidance":
      return [
        {
          id: "turn-guidance",
          userMessage: fixtures.unverifiedGuidance.user_message,
          response: fixtures.unverifiedGuidance.response,
        },
      ];
    case "emergency":
      return [
        {
          id: "turn-emergency",
          userMessage: fixtures.emergencyGuidance.user_message,
          response: fixtures.emergencyGuidance.response,
        },
      ];
    case "progress":
      return [
        {
          id: "turn-progress-user",
          userMessage: "房东扣押金2000元，没有正当理由，合同没写可以扣。",
          response: fixtures.initialPlan.response,
          isProgress: true,
        },
      ];
    default:
      // Multi-turn thread (deposit dispute full lifecycle)
      return depositThread.map((turn, idx) => ({
        id: `deposit-turn-${idx}`,
        userMessage: turn.user_message,
        response: turn.response,
      }));
  }
});

// Primary (latest turn) response
const primaryResponse = computed<ConsultResponse>(() => {
  const turns = threadTurns.value;
  const lastTurn = turns[turns.length - 1];
  return lastTurn ? lastTurn.response : fixtures.initialPlan.response;
});

// Latest plan response (finds the first response backwards with non-null verdict or plan)
const latestPlanResponse = computed<ConsultResponse | null>(() => {
  const turns = threadTurns.value;
  for (let i = turns.length - 1; i >= 0; i--) {
    const item = turns[i];
    if (item && item.response && (item.response.verdict || item.response.plan)) {
      return item.response;
    }
  }
  return null;
});

// Case Title
const caseTitle = computed(() => {
  switch (props.variant) {
    case "overtime":
      return "公司拖欠加班费";
    case "guidance":
      return "楼上漏水损坏天花板赔偿纠纷";
    case "emergency":
      return "房东带人上门持刀威胁紧急处置";
    default:
      return "房东扣押金不退";
  }
});

// Topic label (hide fallback "你描述的这件事")
const displayTopicLabel = computed(() => {
  const label = primaryResponse.value.coverage?.topic_label;
  if (!label || label === "你描述的这件事") {
    return "";
  }
  return label;
});

const caseStageVariant = computed(() =>
  props.variant === "progress" ? "info" : primaryResponse.value.status,
);

const caseStageText = computed(() => {
  if (props.variant === "progress") return "生成中";
  switch (primaryResponse.value.status) {
    case "ready":
      return "方案已就绪";
    case "need_more_facts":
      return "需补充事实";
    case "escalate":
      return "建议找专业人士";
    default:
      return "分析中";
  }
});

// Context-aware Composer placeholder
const dynamicComposerPlaceholder = computed(() => {
  const lastResp = primaryResponse.value;
  if (lastResp?.questions && lastResp.questions.length > 0 && lastResp.questions[0]) {
    return `回答：${lastResp.questions[0]}`;
  }
  return "继续补充事实，或输入你想了解的法律问题…";
});

// Custom key facts based on variant
const caseKeyFacts = computed(() => {
  switch (props.variant) {
    case "overtime":
      return [
        { label: "主张金额", value: "8,600 元" },
        { label: "考勤与条据", value: "已具备" },
        { label: "在职状态", value: "已离职" },
        { label: "劳动仲裁", value: "适用起算" },
      ];
    case "guidance":
      return [
        { label: "受损部位", value: "天花板漏水" },
        { label: "责任主体", value: "楼上住户/物业待查" },
        { label: "现场影像", value: "已拍照留存" },
        { label: "所属阶段", value: "书面核实与协商" },
      ];
    case "emergency":
      return [
        { label: "紧急程度", value: "极高（人身危险）" },
        { label: "处置原则", value: "人身避险第一" },
        { label: "求助渠道", value: "110 / 物业安保" },
        { label: "法务方案", value: "脱离危险后展开" },
      ];
    default:
      return [
        { label: "押金总额", value: "2,000 元" },
        { label: "拟扣金额", value: "2,000 元" },
        { label: "约定可扣", value: "否" },
        { label: "适用规则", value: "全国通用" },
      ];
  }
});

const handleToggleHistory = () => {
  historyOpen.value = !historyOpen.value;
};

const handleSelectHistorySession = (id: string) => {
  const url = new URL(window.location.href);
  url.searchParams.set("screen", "case");
  if (id === "overtime") {
    url.searchParams.set("variant", "overtime");
  } else if (id === "fee") {
    url.searchParams.set("variant", "guidance");
  } else {
    url.searchParams.delete("variant");
  }
  window.location.href = url.toString();
};

const handleNewSession = () => {
  const url = new URL(window.location.href);
  url.searchParams.set("screen", "home");
  url.searchParams.delete("variant");
  window.location.href = url.toString();
};

const handleSendReply = (_text: string) => {
  showToast("已收到回复，正在分析…", "info", 2000);
  replyInput.value = "";
};

const handleAttach = () => {
  showToast("设计稿预览：上传功能在正式版接入", "info", 2000);
};

const handleAccountClick = () => {
  showToast("设计稿预览：登录功能在正式版接入", "info", 2500);
};
</script>

<template>
  <div class="case-layout">
    <AppHeader
      @toggle-history="handleToggleHistory"
      @account-click="handleAccountClick"
    />

    <div class="case-body">
      <!-- Column 1: History Sidebar -->
      <HistoryDrawer
        v-model="historyOpen"
        :is-mobile="isMobile"
        :active-id="variant === 'overtime' ? 'overtime' : 'deposit'
        "
        @select-session="handleSelectHistorySession"
        @new-session="handleNewSession"
      />

      <!-- Column 2: Dialogue Thread & Composer -->
      <main class="case-main" role="main">
        <!-- Sticky Case Header Bar -->
        <div class="case-header-bar">
          <!-- Desktop Case Header Layout -->
          <div class="desktop-header-row desktop-only">
            <div class="case-header-left">
              <a href="/static/?screen=home" class="back-home-link" aria-label="返回主页">
                <ArrowLeft :size="16" />
              </a>

              <div class="case-title-wrap">
                <span v-if="displayTopicLabel" class="case-topic-tag">{{ displayTopicLabel }}</span>
                <h2 id="case-title" class="case-title">{{ caseTitle }}</h2>
              </div>
            </div>

            <div class="case-header-right">
              <BaseBadge
                id="case-stage"
                :variant="caseStageVariant"
                size="md"
              >
                {{ caseStageText }}
              </BaseBadge>

              <!-- Tablet Drawer Trigger for Summary -->
              <BaseButton
                v-if="isTabletOrMobile"
                variant="secondary"
                size="sm"
                aria-label="查看案件资料"
                @click="summarySheetOpen = true"
              >
                <template #icon>
                  <FileText :size="14" />
                </template>
                案件资料
              </BaseButton>
            </div>
          </div>

          <!-- Mobile 2-Line Header Layout (prevents wrapping and truncation) -->
          <div class="mobile-header-stack mobile-only">
            <!-- Line 1: Back + Topic + Status Dot -->
            <div class="mobile-line-1">
              <a href="/static/?screen=home" class="back-home-link" aria-label="返回主页">
                <ArrowLeft :size="15" />
              </a>
              <span v-if="displayTopicLabel" class="mobile-topic-text">{{ displayTopicLabel }}</span>
              <span class="mobile-dot-meta" :class="[`status-${caseStageVariant}`]">
                <span class="status-dot" aria-hidden="true"></span>
                <span>{{ caseStageText }}</span>
              </span>
            </div>

            <!-- Line 2: Case Title + Material icon trigger -->
            <div class="mobile-line-2">
              <h2 id="case-title-mobile" class="case-title mobile-title">{{ caseTitle }}</h2>
              <button
                type="button"
                class="mobile-summary-btn"
                aria-label="查看案件资料"
                @click="summarySheetOpen = true"
              >
                <FileText :size="16" />
                <span class="btn-text">资料</span>
              </button>
            </div>
          </div>
        </div>

        <!-- Thread Messages List -->
        <div id="thread" class="case-thread">
          <div class="thread-inner">
            <div
              v-for="(turn, idx) in threadTurns"
              :key="turn.id"
              class="turn-group"
            >
              <UserMessage
                v-if="turn.userMessage"
                :message="turn.userMessage"
              />

              <AssistantTurn
                :response="turn.response"
                :variant="turn.isProgress ? 'progress' : ''"
                :is-answered="idx < threadTurns.length - 1"
                :hide-logo="idx > 0"
              />
            </div>
          </div>
        </div>

        <!-- Bottom Sticky Composer -->
        <div class="case-composer-dock">
          <div class="composer-dock-inner">
            <Composer
              variant="case"
              v-model="replyInput"
              :placeholder="dynamicComposerPlaceholder"
              @send="handleSendReply"
              @attach="handleAttach"
            />
          </div>
        </div>
      </main>

      <!-- Column 3: Case Summary Panel (Desktop >= 1200px) -->
      <CaseSummaryPanel
        v-if="!isTabletOrMobile"
        :consult-response="primaryResponse"
        :latest-plan-response="latestPlanResponse"
        :key-facts="caseKeyFacts"
        @upload-material="handleAttach"
      />
    </div>

    <!-- Mobile & Tablet Summary Sheet (< 1200px) -->
    <BaseSheet
      v-if="isTabletOrMobile"
      v-model="summarySheetOpen"
      title="案件资料与关键事实"
    >
      <CaseSummaryPanel
        :consult-response="primaryResponse"
        :latest-plan-response="latestPlanResponse"
        :key-facts="caseKeyFacts"
        @upload-material="handleAttach"
      />
    </BaseSheet>
  </div>
</template>

<style scoped>
.case-layout {
  height: 100vh;
  height: 100dvh;
  display: flex;
  flex-direction: column;
  background-color: var(--color-canvas);
  overflow: hidden;
}

.case-body {
  display: flex;
  flex: 1;
  overflow: hidden;
  position: relative;
}

.case-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-width: 0;
  position: relative;
}

/* Header Bar */
.case-header-bar {
  background-color: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
  padding: 0 var(--space-4);
  padding-left: max(var(--space-4), env(safe-area-inset-left));
  padding-right: max(var(--space-4), env(safe-area-inset-right));
  flex-shrink: 0;
  z-index: var(--z-sticky);
}

.desktop-header-row {
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}

.case-header-left {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}

.back-home-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  text-decoration: none;
  transition: background-color var(--duration-fast) var(--ease-standard);
  flex-shrink: 0;
}

.back-home-link:hover {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.case-title-wrap {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  min-width: 0;
}

.case-topic-tag {
  font-size: var(--text-xs);
  color: var(--color-primary);
  font-weight: var(--weight-medium);
  white-space: nowrap;
}

.case-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.case-header-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-shrink: 0;
}

/* Thread Area */
.case-thread {
  flex: 1;
  overflow-y: auto;
  scroll-behavior: smooth;
  padding: var(--space-6) var(--space-4);
  padding-left: max(var(--space-4), env(safe-area-inset-left));
  padding-right: max(var(--space-4), env(safe-area-inset-right));
  display: flex;
  justify-content: center;
  background-color: var(--color-canvas);
}

.thread-inner {
  width: 100%;
  max-width: 760px;
}

.turn-group {
  margin-bottom: var(--space-6);
}

/* Composer Bottom Dock */
.case-composer-dock {
  background-color: var(--color-surface);
  border-top: 1px solid var(--color-border);
  padding: var(--space-3) var(--space-4);
  padding-bottom: max(var(--space-3), env(safe-area-inset-bottom));
  padding-left: max(var(--space-4), env(safe-area-inset-left));
  padding-right: max(var(--space-4), env(safe-area-inset-right));
  display: flex;
  justify-content: center;
  flex-shrink: 0;
}

.composer-dock-inner {
  width: 100%;
  max-width: 760px;
}

/* Mobile 2-line layout */
.mobile-header-stack {
  display: flex;
  flex-direction: column;
  padding: var(--space-2) 0;
  gap: 2px;
}

.mobile-line-1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  white-space: nowrap;
}

.mobile-topic-text {
  font-size: var(--text-xs);
  color: var(--ink-700);
  font-weight: var(--weight-medium);
}

.mobile-dot-meta {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.mobile-dot-meta .status-dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background-color: var(--gray-400);
}

.mobile-dot-meta.status-ready .status-dot {
  background-color: var(--color-status-ready);
}

.mobile-dot-meta.status-need_more_facts .status-dot {
  background-color: var(--color-status-need);
}

.mobile-dot-meta.status-escalate .status-dot {
  background-color: var(--color-status-escalate);
}

.mobile-line-2 {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.mobile-title {
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
  flex: 1;
}

.mobile-summary-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
  height: 36px;
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--ink-700);
  cursor: pointer;
  flex-shrink: 0;
  font-size: var(--text-xs);
}

.mobile-summary-btn:hover {
  background-color: var(--ink-50);
}

.desktop-only {
  display: flex;
}

.mobile-only {
  display: none;
}

@media (max-width: 768px) {
  .case-header-bar {
    padding: 0 var(--space-3);
    padding-left: max(var(--space-3), env(safe-area-inset-left));
    padding-right: max(var(--space-3), env(safe-area-inset-right));
  }

  .mobile-summary-btn {
    min-width: 40px;
    min-height: 40px;
  }

  .desktop-only {
    display: none !important;
  }

  .mobile-only {
    display: flex !important;
  }

  .case-thread {
    padding: var(--space-4) var(--space-3) var(--space-8) var(--space-3);
    padding-left: max(var(--space-3), env(safe-area-inset-left));
    padding-right: max(var(--space-3), env(safe-area-inset-right));
  }

  .case-composer-dock {
    padding: var(--space-2) var(--space-3);
    padding-bottom: max(var(--space-2), env(safe-area-inset-bottom));
    padding-left: max(var(--space-3), env(safe-area-inset-left));
    padding-right: max(var(--space-3), env(safe-area-inset-right));
  }
}
</style>
