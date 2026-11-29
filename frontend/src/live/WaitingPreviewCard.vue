<script setup lang="ts">
import { computed } from 'vue';
import type { ConsultPreviewEvent } from '@/api/types';
import { BookOpen, ClipboardCheck, Scale } from 'lucide-vue-next';

const props = defineProps<{
  preview: ConsultPreviewEvent;
}>();

const topicLabel = computed(() => props.preview.topic_label?.trim() || '');
</script>

<template>
  <section
    class="waiting-preview-card"
    data-testid="waiting-preview-card"
    role="region"
    aria-label="已核法条与证据准备预览"
  >
    <header class="waiting-preview-header">
      <div class="waiting-preview-title-group">
        <Scale :size="15" class="waiting-preview-icon" aria-hidden="true" />
        <h3 class="waiting-preview-title">已核法条与证据准备预览</h3>
        <span v-if="topicLabel" class="waiting-preview-topic">
          {{ topicLabel }}
        </span>
      </div>
      <span class="waiting-preview-status">核对生成中</span>
    </header>

    <div v-if="preview.statutes.length" class="waiting-preview-section">
      <h4 class="waiting-preview-section-title">
        <BookOpen :size="13" aria-hidden="true" />
        <span>已核法条（{{ preview.statutes.length }} 条）</span>
      </h4>
      <ul class="waiting-preview-statute-list">
        <li
          v-for="statute in preview.statutes"
          :key="statute.ref"
          class="waiting-preview-statute-item"
        >
          <div class="waiting-preview-statute-head">
            <span class="waiting-preview-statute-name">
              《{{ statute.law_name }}》{{ statute.article_no }}
            </span>
            <span class="waiting-preview-scope-pill">
              {{ statute.basis_scope === 'case_specific' ? '本案依据' : '一般参考' }}
            </span>
          </div>
          <p class="waiting-preview-statute-summary">{{ statute.summary }}</p>
        </li>
      </ul>
    </div>

    <div v-if="preview.evidence_directions.length" class="waiting-preview-section">
      <h4 class="waiting-preview-section-title">
        <ClipboardCheck :size="13" aria-hidden="true" />
        <span>证据准备方向</span>
      </h4>
      <ul class="waiting-preview-evidence-list">
        <li
          v-for="(item, index) in preview.evidence_directions"
          :key="index"
          class="waiting-preview-evidence-item"
        >
          {{ item }}
        </li>
      </ul>
    </div>

    <p class="waiting-preview-notice">{{ preview.notice }}</p>
  </section>
</template>
