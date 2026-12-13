<script setup lang="ts">
import { computed } from 'vue';
import { shortDate } from '@/live/presentation';

interface Props {
  message: string;
  createdAt?: string;
}

const props = defineProps<Props>();

const formattedTime = computed(() => {
  const raw = props.createdAt?.trim();
  if (!raw) return '';
  const date = new Date(raw);
  if (!Number.isNaN(date.getTime()) && raw.includes('T')) {
    const now = new Date();
    const hh = String(date.getHours()).padStart(2, '0');
    const mm = String(date.getMinutes()).padStart(2, '0');
    const sameDay =
      date.getFullYear() === now.getFullYear() &&
      date.getMonth() === now.getMonth() &&
      date.getDate() === now.getDate();
    if (sameDay) {
      return `${hh}:${mm}`;
    }
    return `${shortDate(raw)} ${hh}:${mm}`;
  }
  return shortDate(raw) || raw;
});
</script>

<template>
  <div class="user-message-row">
    <div class="message user-message">
      <div class="message-bubble">
        <p class="message-text">{{ message }}</p>
      </div>
      <div v-if="formattedTime" class="message-time">{{ formattedTime }}</div>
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
  background-color: var(--brand-50);
  border: 1px solid var(--brand-border);
  color: var(--color-text);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md) var(--radius-xs) var(--radius-md) var(--radius-md);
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
  font-variant-numeric: tabular-nums;
}

@media (max-width: 768px) {
  .user-message {
    max-width: 90%;
  }
}
</style>
