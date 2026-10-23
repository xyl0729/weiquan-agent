<script setup lang="ts">
import BaseButton from "@/components/common/BaseButton.vue";
import { useToast } from "@/composables/useToast";
import { FileClock, RefreshCw } from "lucide-vue-next";

const { showToast } = useToast();

const handleRetry = () => {
  showToast("设计稿预览：重新生成功能在正式版接入", "info", 2000);
};
</script>

<template>
  <div class="degraded-banner" role="alert">
    <div class="banner-body">
      <FileClock :size="16" class="banner-icon" />
      <span class="degraded-text">
        自动生成暂未完成，先展示规则整理的方案。
      </span>
    </div>

    <div class="banner-action">
      <BaseButton
        variant="secondary"
        size="sm"
        @click="handleRetry"
      >
        <template #icon>
          <RefreshCw :size="13" />
        </template>
        重新生成
      </BaseButton>
    </div>
  </div>
</template>

<style scoped>
.degraded-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-left: 3px solid var(--ink-500);
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-4);
}

.banner-body {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.banner-icon {
  color: var(--ink-600);
  flex-shrink: 0;
}

.degraded-text {
  font-size: var(--text-base);
  color: var(--color-text);
  line-height: var(--leading-normal);
}

.banner-action {
  flex-shrink: 0;
}

@media (max-width: 600px) {
  .degraded-banner {
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-2);
  }

  .banner-action {
    align-self: flex-end;
  }
}
</style>
