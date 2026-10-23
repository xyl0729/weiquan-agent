<script setup lang="ts">
interface Props {
  message: string;
  createdAt?: string;
}

defineProps<Props>();
</script>

<template>
  <div class="user-message-row">
    <div class="message user-message">
      <div class="message-bubble">
        <p class="message-text">{{ message }}</p>
      </div>
      <div v-if="createdAt" class="message-time">{{ createdAt }}</div>
    </div>
  </div>
</template>

<style scoped>
.user-message-row {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--space-4);
}

.user-message {
  max-width: 80%;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.message-bubble {
  background-color: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  color: var(--ink-950);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md) var(--radius-sm) var(--radius-md) var(--radius-md);
}

.message-text {
  font-size: var(--text-body);
  line-height: var(--leading-body);
  white-space: pre-line;
  word-break: break-word;
}

.message-time {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  margin-top: var(--space-1);
}

@media (max-width: 768px) {
  .user-message {
    max-width: 90%;
  }
}
</style>
