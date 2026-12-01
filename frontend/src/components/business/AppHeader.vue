<script setup lang="ts">
import BrandMark from "@/components/common/BrandMark.vue";
import BaseButton from "@/components/common/BaseButton.vue";
import { History } from "lucide-vue-next";

interface Props {
  quotaText?: string;
  serviceState?: string;
}

withDefaults(defineProps<Props>(), {
  quotaText: "试用剩余 3 次",
  serviceState: "服务正常",
});

const emit = defineEmits<{
  (e: "toggle-history"): void;
  (e: "account-click"): void;
}>();
</script>

<template>
  <header class="app-header">
    <div class="header-left">
      <BaseButton
        id="history-toggle"
        variant="ghost"
        size="sm"
        :icon-only="true"
        aria-label="历史记录"
        @click="emit('toggle-history')"
      >
        <template #icon>
          <History :size="18" />
        </template>
      </BaseButton>

      <a href="/static/?screen=home" class="brand-link" aria-label="维权咨询助手 首页">
        <BrandMark size="md" />
        <span class="brand-title desktop-only">维权咨询助手</span>
        <span class="brand-title mobile-only">维权助手</span>
      </a>
    </div>

    <div class="header-right">
      <div id="quota-summary" class="quota-text desktop-only" title="可用咨询额度">
        <span>{{ quotaText }}</span>
      </div>

      <span class="header-separator desktop-only" aria-hidden="true">·</span>

      <div id="service-state" class="service-state desktop-only">
        <span class="state-dot" aria-hidden="true"></span>
        <span class="state-text">{{ serviceState }}</span>
      </div>

      <BaseButton
        id="account-button"
        variant="secondary"
        size="sm"
        @click="emit('account-click')"
      >
        <span class="desktop-only">登录 / 注册</span>
        <span class="mobile-only">登录</span>
      </BaseButton>
    </div>
  </header>
</template>

<style scoped>
.app-header {
  height: var(--header-height);
  background-color: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--space-4);
  padding-left: max(var(--space-4), env(safe-area-inset-left));
  padding-right: max(var(--space-4), env(safe-area-inset-right));
  position: sticky;
  top: 0;
  z-index: var(--z-header);
}

.header-left {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}

.brand-link {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  text-decoration: none;
  color: var(--color-text);
  white-space: nowrap;
}

.brand-title {
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
  letter-spacing: -0.01em;
  white-space: nowrap;
}

.header-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  white-space: nowrap;
}

.quota-text {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  white-space: nowrap;
}

.header-separator {
  color: var(--color-text-tertiary);
  font-size: var(--text-sm);
  user-select: none;
}

.service-state {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  white-space: nowrap;
}

.state-dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background-color: var(--color-status-ready);
}

.mobile-only {
  display: none;
}

.desktop-only {
  display: inline-flex;
}

@media (max-width: 768px) {
  .app-header {
    padding: 0 var(--space-3);
    padding-left: max(var(--space-3), env(safe-area-inset-left));
    padding-right: max(var(--space-3), env(safe-area-inset-right));
  }

  .desktop-only {
    display: none !important;
  }

  .mobile-only {
    display: inline !important;
  }

  .brand-title {
    font-size: var(--text-base);
  }
}
</style>
