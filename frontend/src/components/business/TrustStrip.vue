<script setup lang="ts">
// Minimal 1-line footer trust strip
</script>

<template>
  <footer class="trust-strip-footer" aria-label="服务说明">
    <div class="trust-line">
      <span>条文可点开核对原文和出处</span>
      <span class="trust-dot desktop-only" aria-hidden="true">·</span>
      <span>判断由固定规则得出，AI 只负责把话说清楚</span>
      <span class="trust-dot desktop-only" aria-hidden="true">·</span>
      <span>记录保留 30 天，可随时删除</span>
    </div>
  </footer>
</template>

<style scoped>
.trust-strip-footer {
  margin-top: auto;
  padding-top: var(--space-6);
  padding-bottom: var(--space-4);
  text-align: center;
}

.trust-line {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: var(--leading-normal);
}

.trust-dot {
  user-select: none;
}

.desktop-only {
  display: inline;
}

@media (max-width: 768px) {
  .trust-line {
    flex-direction: column;
    gap: var(--space-1);
  }

  .desktop-only {
    display: none;
  }
}
</style>
