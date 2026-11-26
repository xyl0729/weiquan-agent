<script setup lang="ts">
import { CircleHelp, CheckCircle2 } from "lucide-vue-next";

interface Props {
  question: string;
  isAnswered?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  isAnswered: false,
});

const scrollToLatest = () => {
  if (typeof document !== "undefined") {
    const thread = document.getElementById("thread");
    if (thread) {
      thread.scrollTo({ top: thread.scrollHeight, behavior: "smooth" });
      return;
    }
    const latest = document.querySelector(".case-thread .turn-group:last-child");
    if (latest) {
      latest.scrollIntoView({ behavior: "smooth" });
    }
  }
};
</script>

<template>
  <div
    class="question-prompt-block"
    :class="{ 'is-answered': isAnswered }"
    :data-answered="isAnswered ? 'true' : 'false'"
    role="region"
    :aria-label="isAnswered ? '历史追问（已回答）' : '还需确认的事实'"
  >
    <div class="prompt-header-row">
      <CheckCircle2 v-if="isAnswered" :size="14" class="prompt-icon-answered" />
      <CircleHelp v-else :size="14" class="prompt-help-icon" />
      <span class="prompt-tag">{{ isAnswered ? "历史追问 · 已答复" : "还需确认" }}</span>
    </div>

    <h4 class="prompt-question-title">{{ question }}</h4>

    <div v-if="isAnswered" class="answered-actions">
      <button
        type="button"
        class="jump-to-latest jump-to-latest-btn"
        aria-label="跳至最新答复"
        @click="scrollToLatest"
      >
        跳至最新答复 ↓
      </button>
    </div>
    <p v-else class="prompt-hint-text">
      直接在下面的输入框回答就行，不确定可以写“不清楚”。
    </p>
  </div>
</template>

<style scoped>
.question-prompt-block {
  margin: var(--space-4) 0;
  padding: var(--space-3) var(--space-4);
  background-color: var(--color-surface);
  border: 1px solid var(--color-status-need-border);
  border-left: 3px solid var(--color-status-need);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  transition: all var(--duration-fast) var(--ease-standard);
}

.prompt-header-row {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}

.prompt-help-icon {
  color: var(--color-status-need);
  flex-shrink: 0;
}

.prompt-tag {
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
  color: var(--color-status-need);
}

.prompt-question-title {
  margin: 0;
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
  line-height: var(--leading-tight);
}

.prompt-hint-text {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

/* Answered neutral & compact styling */
.question-prompt-block.is-answered {
  margin: var(--space-2) 0 var(--space-3) 0;
  padding: var(--space-2) var(--space-3);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-left: 3px solid var(--gray-400);
  gap: var(--space-1);
}

.is-answered .prompt-icon-answered {
  color: var(--color-text-secondary);
  flex-shrink: 0;
}

.is-answered .prompt-tag {
  color: var(--color-text-secondary);
  font-weight: var(--weight-medium);
}

.is-answered .prompt-question-title {
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--ink-800);
}

.answered-actions {
  display: flex;
  align-items: center;
  margin-top: 2px;
}

.jump-to-latest-btn {
  background: none;
  border: none;
  padding: 0;
  font-size: var(--text-xs);
  color: var(--color-link);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  text-decoration: underline;
  transition: color var(--duration-fast) var(--ease-standard);
}

.jump-to-latest-btn:hover {
  color: var(--ink-900);
}
</style>
