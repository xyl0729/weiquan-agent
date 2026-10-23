<script setup lang="ts">
import { ref, onMounted, onUnmounted, useTemplateRef } from "vue";
import AppHeader from "@/components/business/AppHeader.vue";
import HistoryDrawer from "@/components/business/HistoryDrawer.vue";
import Composer from "@/components/business/Composer.vue";
import ScenarioGrid, { type ScenarioItem } from "@/components/business/ScenarioGrid.vue";
import TrustStrip from "@/components/business/TrustStrip.vue";
import BaseDrawer from "@/components/common/BaseDrawer.vue";
import { useToast } from "@/composables/useToast";
import { Lock } from "lucide-vue-next";

const { showToast } = useToast();

const promptText = ref("");
const historyOpen = ref(true);
const isMobile = ref(false);
const privacyOpen = ref(false);
const composerRef = useTemplateRef<InstanceType<typeof Composer>>("composerRef");

const checkMobile = () => {
  if (typeof window !== "undefined") {
    isMobile.value = window.innerWidth <= 768;
    if (isMobile.value) {
      historyOpen.value = false;
    } else {
      historyOpen.value = true;
    }
  }
};

onMounted(() => {
  checkMobile();
  window.addEventListener("resize", checkMobile);
});

onUnmounted(() => {
  window.removeEventListener("resize", checkMobile);
});

const handleToggleHistory = () => {
  historyOpen.value = !historyOpen.value;
};

const handleSelectScenario = (scenario: ScenarioItem) => {
  promptText.value = scenario.example;
  composerRef.value?.focus();
};

const handleSend = (_text: string) => {
  showToast("正在建立案件…", "info", 1500);
  setTimeout(() => {
    const url = new URL(window.location.href);
    url.searchParams.set("screen", "case");
    url.searchParams.delete("variant");
    window.location.href = url.toString();
  }, 600);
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
  promptText.value = "";
  showToast("已重置输入，可开始新的咨询", "info", 2000);
};

const handleAttach = () => {
  showToast("设计稿预览：上传功能在正式版接入", "info", 2000);
};

const handleAccountClick = () => {
  showToast("设计稿预览：登录功能在正式版接入", "info", 2000);
};
</script>

<template>
  <div class="home-layout">
    <AppHeader
      @toggle-history="handleToggleHistory"
      @account-click="handleAccountClick"
    />

    <div class="home-body">
      <!-- Left History Panel -->
      <HistoryDrawer
        v-model="historyOpen"
        :is-mobile="isMobile"
        active-id=""
        @select-session="handleSelectHistorySession"
        @new-session="handleNewSession"
      />

      <!-- Main Home Workspace (Desktop fits on 1440x900 without scrolling) -->
      <main class="home-main" role="main">
        <div class="home-hero-wrap">
          <div class="hero-header">
            <h1 class="hero-title">先把事情说清楚</h1>
            <p class="hero-subtitle">
              说说发生了什么。我会先问清几个关键事实，再给你处理步骤、证据清单和可以直接发给对方的文字。
            </p>
          </div>

          <!-- Main Home Composer -->
          <div class="composer-section">
            <Composer
              ref="composerRef"
              variant="home"
              v-model="promptText"
              @send="handleSend"
              @attach="handleAttach"
            />

            <!-- Unified privacy, retention & quota bar beneath composer -->
            <div class="composer-info-bar">
              <div class="info-left">
                <Lock :size="13" class="lock-icon" />
                <span class="info-text">请不要填写身份证号、银行卡号。记录保留 30 天。</span>
                <button
                  type="button"
                  id="privacy-policy-open"
                  class="privacy-policy-link"
                  @click="privacyOpen = true"
                >
                  隐私政策
                </button>
              </div>

              <div class="info-right">
                <span class="quota-note">试用剩余 3 次 · 登录后每天 10 次</span>
                <button
                  type="button"
                  class="login-text-link"
                  @click="handleAccountClick"
                >
                  登录
                </button>
              </div>
            </div>
          </div>

          <!-- 3-Column Topic Starters Matrix -->
          <ScenarioGrid @select="handleSelectScenario" />

          <!-- Minimal 1-Line Footer -->
          <TrustStrip />
        </div>
      </main>
    </div>

    <!-- Privacy Policy Modal Drawer -->
    <BaseDrawer
      v-model="privacyOpen"
      title="隐私保护与数据存储说明"
      width="default"
    >
      <div class="privacy-modal-body">
        <section class="privacy-section">
          <h4>1. 本地规则核验与数据流</h4>
          <p>
            你的案件陈述仅用于事实要素提取、本地已核验规则匹配与沟通函件草拟。系统不将你的真实姓名、身份证号等敏感信息向未经授权的第三方提供。
          </p>
        </section>

        <section class="privacy-section">
          <h4>2. 在线记录保留期限</h4>
          <p>
            未登录状态下的咨询记录保存在当前设备会话中；登录用户的在线咨询记录最长保留 30 天，可随时手动删除或归档。
          </p>
        </section>

        <section class="privacy-section">
          <h4>3. 免责说明</h4>
          <p>
            本系统提供维权思路整理、证据核对与文书模板参考，不构成律师事务所执业律师对特定个案的正式法律代理或裁判保证。
          </p>
        </section>
      </div>
    </BaseDrawer>
  </div>
</template>

<style scoped>
.home-layout {
  height: 100vh;
  height: 100dvh;
  display: flex;
  flex-direction: column;
  background-color: var(--color-canvas);
  overflow: hidden;
}

.home-body {
  display: flex;
  flex: 1;
  position: relative;
  overflow: hidden;
}

.home-main {
  flex: 1;
  display: flex;
  justify-content: center;
  padding: var(--space-4) var(--space-4) var(--space-2) var(--space-4);
  overflow-y: auto;
  background-color: var(--color-canvas);
}

.home-hero-wrap {
  width: 100%;
  max-width: 760px;
  display: flex;
  flex-direction: column;
  min-height: 100%;
}

.hero-header {
  text-align: center;
  margin-bottom: var(--space-4);
}

.hero-title {
  font-size: 30px;
  font-weight: var(--weight-bold);
  color: var(--ink-900);
  letter-spacing: -0.02em;
  margin: 0 0 var(--space-2) 0;
}

.hero-subtitle {
  font-size: var(--text-body);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
  max-width: 560px;
  margin: 0 auto;
}

.composer-section {
  width: 100%;
}

.composer-info-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-top: var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  padding: 0 var(--space-1);
}

.info-left {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-width: 0;
}

.lock-icon {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
}

.privacy-policy-link {
  background: none;
  border: none;
  padding: 0;
  color: var(--color-link);
  text-decoration: underline;
  cursor: pointer;
  font-size: inherit;
  white-space: nowrap;
}

.info-right {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  white-space: nowrap;
  flex-shrink: 0;
}

.login-text-link {
  background: none;
  border: none;
  padding: 0;
  color: var(--color-link);
  text-decoration: underline;
  cursor: pointer;
  font-size: inherit;
  font-weight: var(--weight-medium);
}

.privacy-modal-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: var(--leading-relaxed);
}

.privacy-section h4 {
  margin: 0 0 var(--space-1) 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--ink-800);
}

.privacy-section p {
  margin: 0;
  color: var(--color-text-secondary);
}

@media (max-width: 768px) {
  .home-layout {
    height: auto;
    min-height: 100vh;
    min-height: 100dvh;
    overflow: visible;
  }

  .home-body {
    overflow: visible;
  }

  .home-main {
    padding: var(--space-4) var(--space-3) var(--space-8) var(--space-3);
    overflow-y: visible;
  }

  .hero-title {
    font-size: var(--text-2xl);
  }

  .hero-subtitle {
    font-size: var(--text-sm);
  }

  .composer-info-bar {
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
  }
}
</style>
