<script setup lang="ts">
import type { SessionSummary } from '@/api/types';
import { shortDate } from './presentation';
import { RotateCw, Trash2, Clock } from 'lucide-vue-next';

defineProps<{
  sessions: SessionSummary[];
  selected: string | null;
  busy: boolean;
  enabled: boolean;
  failed: boolean;
}>();

const emit = defineEmits<{
  open: [id: string];
  remove: [session: SessionSummary];
  refresh: [];
  login: [];
}>();

function statusLabel(status?: string): string {
  if (status === 'ready') return '方案已就绪';
  if (status === 'need_more_facts') return '需补充事实';
  if (status === 'escalate') return '建议找专业人士';
  return '';
}
</script>

<template>
  <section class="live-history" aria-label="咨询记录">
    <div class="live-section-heading">
      <h2 class="live-sidebar-title">咨询记录</h2>
      <button
        v-if="enabled"
        type="button"
        class="live-refresh-btn"
        :disabled="busy"
        aria-label="刷新历史记录"
        @click="emit('refresh')"
      >
        <RotateCw :size="13" class="refresh-icon" aria-hidden="true" />
        <span>刷新</span>
      </button>
    </div>

    <template v-if="!enabled">
      <div class="live-history-login-prompt">
        <p class="live-muted">登录后，可保存与查看历史咨询。试用记录仅在当前页面展示。</p>
        <button type="button" class="live-button live-button-sm live-login-btn" :disabled="busy" @click="emit('login')">
          登录账户
        </button>
      </div>
    </template>

    <template v-else>
      <p v-if="failed" class="live-error" role="alert">记录暂未加载，请点击刷新。已有正文会保留。</p>
      <div v-else-if="!sessions.length" class="live-history-empty">
        <p class="live-muted">还没有咨询记录。可以从一件具体的事开始。</p>
      </div>
      <ul v-else class="live-history-list" role="list">
        <li
          v-for="item in sessions"
          :key="item.session_id"
          class="live-history-item"
          :class="[
            { selected: selected === item.session_id },
            item.status ? `status-${item.status}` : ''
          ]"
        >
          <button
            type="button"
            class="live-history-open"
            :disabled="busy"
            :aria-current="selected === item.session_id ? 'page' : undefined"
            @click="emit('open', item.session_id)"
          >
            <span class="history-item-title">{{ item.title }}</span>
            <div class="history-item-meta">
              <span v-if="statusLabel(item.status)" class="history-status-indicator" :class="`status-${item.status}`">
                <span class="status-dot" aria-hidden="true" />
                <span class="status-name">{{ statusLabel(item.status) }}</span>
                <span class="meta-separator">·</span>
              </span>
              <Clock :size="11" class="history-clock-icon" aria-hidden="true" />
              <small>{{ shortDate(item.updated_at) }}</small>
            </div>
          </button>
          <button
            type="button"
            class="live-history-delete"
            :disabled="busy"
            :aria-label="`删除咨询：${item.title}`"
            title="删除咨询"
            @click.stop="emit('remove', item)"
          >
            <Trash2 :size="13" class="delete-icon" aria-hidden="true" />
            <span class="delete-text">删除</span>
          </button>
        </li>
      </ul>
    </template>
  </section>
</template>
