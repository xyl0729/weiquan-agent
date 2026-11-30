<script setup lang="ts">
import { ref, computed } from "vue";
import { Check } from "lucide-vue-next";

interface Props {
  evidenceList: string[];
  sectionNumber?: string;
}

const props = withDefaults(defineProps<Props>(), {
  evidenceList: () => [],
  sectionNumber: "一",
});

// Default all unchecked per rework specification
const checkedIndices = ref<Set<number>>(new Set());

const totalCount = computed(() => props.evidenceList.length);
const checkedCount = computed(() => {
  let count = 0;
  for (const idx of checkedIndices.value) {
    if (idx < totalCount.value) count++;
  }
  return count;
});

const toggleItem = (index: number) => {
  const next = new Set(checkedIndices.value);
  if (next.has(index)) {
    next.delete(index);
  } else {
    next.add(index);
  }
  checkedIndices.value = next;
};
</script>

<template>
  <div class="evidence-checklist-wrap">
    <div class="evidence-header-row">
      <h4 class="evidence-title">{{ sectionNumber }}、现在先保全这些证据</h4>
      <span class="evidence-count-meta" :class="{ 'is-complete': totalCount > 0 && checkedCount === totalCount }">
        已准备 {{ checkedCount }}/{{ totalCount }}
      </span>
    </div>

    <progress
      v-if="totalCount > 0"
      class="evidence-progress"
      :class="{ 'is-complete': checkedCount === totalCount }"
      :value="checkedCount"
      :max="totalCount"
      :aria-label="`已准备 ${checkedCount} / ${totalCount} 项证据`"
    />

    <ul class="evidence-list" role="list">
      <li
        v-for="(item, index) in evidenceList"
        :key="index"
        class="evidence-row"
        :class="{ 'is-checked': checkedIndices.has(index) }"
        role="checkbox"
        :aria-checked="checkedIndices.has(index)"
        tabindex="0"
        @click="toggleItem(index)"
        @keydown.space.prevent="toggleItem(index)"
        @keydown.enter.prevent="toggleItem(index)"
      >
        <div class="checkbox-indicator" aria-hidden="true">
          <Check v-if="checkedIndices.has(index)" :size="13" class="check-icon" aria-hidden="true" />
        </div>
        <span class="evidence-text">{{ item }}</span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.evidence-checklist-wrap {
  width: 100%;
}

.evidence-header-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}

.evidence-title {
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--color-text-strong);
  margin: 0;
  letter-spacing: -0.01em;
}

.evidence-count-meta {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  transition: color var(--duration-fast) var(--ease-standard);
}

.evidence-count-meta.is-complete {
  color: var(--color-status-ready);
  font-weight: var(--weight-semibold);
}

.evidence-progress {
  appearance: none;
  -webkit-appearance: none;
  width: 100%;
  height: 5px;
  border: none;
  border-radius: var(--radius-full);
  background-color: var(--color-surface-sunken);
  overflow: hidden;
  display: block;
  margin-bottom: var(--space-2);
}

.evidence-progress::-webkit-progress-bar {
  background-color: var(--color-surface-sunken);
  border-radius: var(--radius-full);
}

.evidence-progress::-webkit-progress-value {
  background-color: var(--color-primary);
  border-radius: var(--radius-full);
  transition: width 220ms var(--ease-standard), background-color var(--duration-fast) var(--ease-standard);
}

.evidence-progress.is-complete::-webkit-progress-value {
  background-color: var(--color-status-ready);
}

.evidence-progress::-moz-progress-bar {
  background-color: var(--color-primary);
  border-radius: var(--radius-full);
  transition: width 220ms var(--ease-standard), background-color var(--duration-fast) var(--ease-standard);
}

.evidence-progress.is-complete::-moz-progress-bar {
  background-color: var(--color-status-ready);
}

.evidence-list {
  display: flex;
  flex-direction: column;
}

.evidence-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-height: 44px;
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--color-divider);
  cursor: pointer;
  user-select: none;
  transition: color var(--duration-fast) var(--ease-standard);
}

.evidence-row:last-child {
  border-bottom: none;
}

.checkbox-indicator {
  width: 18px;
  height: 18px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border-strong);
  background-color: var(--color-surface);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: all var(--duration-fast) var(--ease-standard);
}

.evidence-row:hover .checkbox-indicator {
  border-color: var(--color-primary);
}

.evidence-row.is-checked .checkbox-indicator {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
}

.check-icon {
  stroke-width: 3;
}

.evidence-text {
  font-size: var(--text-body);
  color: var(--color-text);
  line-height: var(--leading-body);
  flex: 1;
  transition: color var(--duration-fast) var(--ease-standard);
}

.evidence-row.is-checked .evidence-text {
  color: var(--color-text-tertiary);
  text-decoration: line-through;
  text-decoration-color: var(--color-border-strong);
}
</style>
