<script setup lang="ts">
import BaseButton from "@/components/common/BaseButton.vue";
import BaseDrawer from "@/components/common/BaseDrawer.vue";
import type { ConsultStatus } from "@/api/types";
import { SquarePen } from "lucide-vue-next";

export interface HistoryEntry {
  id: string;
  title: string;
  status: ConsultStatus;
  statusText: string;
  updatedAt: string;
}

interface Props {
  modelValue?: boolean;
  isMobile?: boolean;
  activeId?: string;
  items?: HistoryEntry[];
  quotaText?: string;
  serviceState?: string;
}

const props = withDefaults(defineProps<Props>(), {
  modelValue: true,
  isMobile: false,
  activeId: "deposit",
  quotaText: "试用剩余 3 次",
  serviceState: "服务正常",
  items: () => [
    {
      id: "deposit",
      title: "房东扣押金不退",
      status: "ready",
      statusText: "方案已就绪",
      updatedAt: "10 分钟前",
    },
    {
      id: "return",
      title: "网购退货被拒",
      status: "ready",
      statusText: "方案已就绪",
      updatedAt: "昨天",
    },
    {
      id: "overtime",
      title: "公司拖欠加班费",
      status: "need_more_facts",
      statusText: "需补充事实",
      updatedAt: "3 天前",
    },
    {
      id: "fee",
      title: "租房中介乱收费",
      status: "escalate",
      statusText: "建议找专业人士",
      updatedAt: "5 天前",
    },
  ],
});

const emit = defineEmits<{
  (e: "update:modelValue", val: boolean): void;
  (e: "select-session", id: string): void;
  (e: "new-session"): void;
}>();

const handleSelect = (id: string) => {
  emit("select-session", id);
  if (props.isMobile) {
    emit("update:modelValue", false);
  }
};

const handleNew = () => {
  emit("new-session");
  if (props.isMobile) {
    emit("update:modelValue", false);
  }
};
</script>

<template>
  <!-- Mobile Drawer implementation -->
  <BaseDrawer
    v-if="isMobile"
    :model-value="modelValue"
    title="历史咨询"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div id="history-panel" class="history-container">
      <div class="history-action-wrap">
        <BaseButton
          id="new-session"
          variant="secondary"
          size="sm"
          class="new-session-btn"
          @click="handleNew"
        >
          <template #icon>
            <SquarePen :size="15" />
          </template>
          新建咨询
        </BaseButton>
      </div>

      <ul id="history-list" class="history-list" role="list">
        <li
          v-for="item in items"
          :key="item.id"
          class="history-item"
          :class="[
            `status-${item.status}`,
            { 'is-active': item.id === activeId }
          ]"
          @click="handleSelect(item.id)"
          tabindex="0"
          role="button"
          :aria-current="item.id === activeId ? 'true' : undefined"
          @keydown.enter="handleSelect(item.id)"
        >
          <div class="item-title">{{ item.title }}</div>
          <div class="item-meta-line">
            <span class="status-dot" aria-hidden="true"></span>
            <span class="status-name">{{ item.statusText }}</span>
            <span class="meta-separator">·</span>
            <span class="item-time">{{ item.updatedAt }}</span>
          </div>
        </li>
      </ul>

      <div class="history-footer">
        <div class="mobile-quota-info">
          <span>{{ quotaText }}</span>
          <span class="meta-separator">·</span>
          <span class="service-dot" aria-hidden="true"></span>
          <span>{{ serviceState }}</span>
        </div>
        <p class="history-retention-note">记录保留 30 天，可随时删除</p>
      </div>
    </div>
  </BaseDrawer>

  <!-- Desktop Permanent Sidebar -->
  <aside
    v-else
    id="history-panel"
    class="history-panel-desktop"
    :class="{ 'is-collapsed': !modelValue }"
    aria-label="历史咨询记录"
  >
    <div class="history-container">
      <div class="history-action-wrap">
        <BaseButton
          id="new-session"
          variant="secondary"
          size="sm"
          class="new-session-btn"
          @click="handleNew"
        >
          <template #icon>
            <SquarePen :size="15" />
          </template>
          新建咨询
        </BaseButton>
      </div>

      <ul id="history-list" class="history-list" role="list">
        <li
          v-for="item in items"
          :key="item.id"
          class="history-item"
          :class="[
            `status-${item.status}`,
            { 'is-active': item.id === activeId }
          ]"
          @click="handleSelect(item.id)"
          tabindex="0"
          role="button"
          :aria-current="item.id === activeId ? 'true' : undefined"
          @keydown.enter="handleSelect(item.id)"
        >
          <div class="item-title">{{ item.title }}</div>
          <div class="item-meta-line">
            <span class="status-dot" aria-hidden="true"></span>
            <span class="status-name">{{ item.statusText }}</span>
            <span class="meta-separator">·</span>
            <span class="item-time">{{ item.updatedAt }}</span>
          </div>
        </li>
      </ul>

      <div class="history-footer">
        <p class="history-retention-note">记录保留 30 天，可随时删除</p>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.history-panel-desktop {
  width: var(--history-width);
  height: calc(100vh - var(--header-height));
  height: calc(100dvh - var(--header-height));
  position: sticky;
  top: var(--header-height);
  background-color: var(--color-sidebar);
  border-right: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  transition: width var(--duration-normal) var(--ease-standard),
    transform var(--duration-normal) var(--ease-standard);
  overflow: hidden;
}

.history-panel-desktop.is-collapsed {
  width: 0;
  border-right: none;
  visibility: hidden;
}

.history-container {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: var(--space-3);
  box-sizing: border-box;
  background-color: var(--color-sidebar);
}

.history-action-wrap {
  margin-bottom: var(--space-3);
}

.new-session-btn {
  width: 100%;
  height: 36px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--ink-700);
  font-weight: var(--weight-medium);
}

.new-session-btn:hover {
  background-color: var(--ink-50);
  border-color: var(--color-border-strong);
}

.history-list {
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.history-item {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background-color: transparent;
  border: 1px solid transparent;
  border-left: 2px solid transparent;
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard);
  user-select: none;
}

.history-item:hover {
  background-color: var(--color-surface-hover);
}

.history-item.is-active {
  background-color: var(--ink-50);
  border-left: 2px solid var(--ink-700);
}

.item-title {
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--color-text);
  margin-bottom: 2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.item-meta-line {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  white-space: nowrap;
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background-color: var(--gray-400);
  flex-shrink: 0;
}

.status-ready .status-dot {
  background-color: var(--color-status-ready);
}

.status-need_more_facts .status-dot {
  background-color: var(--color-status-need);
}

.status-escalate .status-dot {
  background-color: var(--color-status-escalate);
}

.meta-separator {
  user-select: none;
}

.history-footer {
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border);
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mobile-quota-info {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.service-dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background-color: var(--color-status-ready);
}

.history-retention-note {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  text-align: center;
  margin: 0;
}
</style>
