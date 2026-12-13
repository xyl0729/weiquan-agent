<script setup lang="ts">
import { computed } from "vue";
import { resolveVerdictLabel } from "@/utils/labels";
import type { ConsultResponse } from "@/api/types";
import BaseButton from "@/components/common/BaseButton.vue";
import { Plus } from "lucide-vue-next";

interface Props {
  consultResponse: ConsultResponse;
  latestPlanResponse?: ConsultResponse | null;
  keyFacts?: Array<{ label: string; value: string }>;
}

const props = withDefaults(defineProps<Props>(), {
  latestPlanResponse: null,
  keyFacts: () => [
    { label: "押金总额", value: "2,000 元" },
    { label: "拟扣金额", value: "2,000 元" },
    { label: "约定可扣", value: "否" },
    { label: "适用规则", value: "全国通用" },
  ],
});

const emit = defineEmits<{
  (e: "upload-material"): void;
}>();

// Topic label: if "你描述的这件事", show "未分类"
const topicText = computed(() => {
  const rawTopic = props.consultResponse.coverage?.topic_label;
  if (!rawTopic || rawTopic === "你描述的这件事") {
    return "未分类";
  }
  return rawTopic;
});

// Conclusion text: reads from latestPlanResponse or fallback
const conclusionText = computed(() => {
  const planResp = props.latestPlanResponse || props.consultResponse;
  if (planResp.verdict) {
    const vLabel = resolveVerdictLabel(planResp.verdict);
    if (vLabel) return vLabel;
  }
  if (props.consultResponse.turn_kind === "emergency_guidance") {
    return "紧急避险优先";
  }
  if (props.consultResponse.turn_kind === "unverified_guidance") {
    return "一般处理思路";
  }
  if (props.consultResponse.turn_kind === "fact_collection") {
    return "待补充关键事实";
  }
  return "—";
});

// Time limit: reads from latestPlanResponse or fallback
const activeTimeLimit = computed(() => {
  return props.latestPlanResponse?.plan?.time_limit ?? props.consultResponse.plan?.time_limit;
});
</script>

<template>
  <aside id="case-summary" class="case-summary-panel">
    <div id="summary-content" class="summary-content">
      <!-- Panel Header: clean text, no icon, no badge -->
      <div class="summary-header">
        <h3 class="panel-title">案件资料</h3>
      </div>

      <!-- Section 1: Overview DL -->
      <div class="summary-section">
        <dl class="summary-dl">
          <div class="dl-row">
            <dt class="dl-dt">纠纷领域</dt>
            <dd class="dl-dd">{{ topicText }}</dd>
          </div>
          <div class="dl-row">
            <dt class="dl-dt">当前判断</dt>
            <dd class="dl-dd highlight">{{ conclusionText }}</dd>
          </div>
        </dl>
      </div>

      <div class="panel-divider" aria-hidden="true"></div>

      <!-- Section 2: Confirmed Facts -->
      <div class="summary-section">
        <h4 class="section-title">已确认事实</h4>
        <dl class="summary-dl">
          <div
            v-for="(fact, idx) in keyFacts"
            :key="idx"
            class="dl-row"
          >
            <dt class="dl-dt">{{ fact.label }}</dt>
            <dd class="dl-dd">{{ fact.value }}</dd>
          </div>
        </dl>
      </div>

      <div class="panel-divider" aria-hidden="true"></div>

      <!-- Section 3: Time Limit Status -->
      <div class="summary-section">
        <h4 class="section-title">法定期限</h4>
        <div v-if="activeTimeLimit" class="timelimit-desc">
          <span v-if="activeTimeLimit.deadline">{{ activeTimeLimit.deadline }} 截止</span>
          <span v-if="activeTimeLimit.deadline && activeTimeLimit.remaining_days !== null"> · </span>
          <span v-if="activeTimeLimit.remaining_days !== null">还剩 {{ activeTimeLimit.remaining_days }} 天</span>
        </div>
        <div v-else class="timelimit-empty-text">
          暂无自动计算的法定期限
        </div>
      </div>

      <div class="panel-divider" aria-hidden="true"></div>

      <!-- Section 4: Materials Upload -->
      <div class="summary-section materials-section">
        <div class="materials-header">
          <h4 class="section-title">证明材料</h4>
          <span class="material-count">0 份</span>
        </div>

        <p class="materials-desc">
          还没有上传材料。合同、聊天截图、转账记录都可以上传。
        </p>

        <div class="materials-btn-wrap">
          <BaseButton
            variant="secondary"
            size="sm"
            @click="emit('upload-material')"
          >
            <template #icon>
              <Plus :size="14" />
            </template>
            上传材料
          </BaseButton>
        </div>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.case-summary-panel {
  width: var(--summary-width);
  background-color: var(--color-surface);
  border-left: 1px solid var(--color-border);
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  box-sizing: border-box;
}

.summary-content {
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
}

.summary-header {
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--color-divider);
  margin-bottom: var(--space-3);
}

.panel-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
}

.panel-divider {
  height: 1px;
  background-color: var(--color-divider);
  margin: var(--space-3) 0;
}

.summary-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.section-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
}

.summary-dl {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
}

.dl-row {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  font-size: var(--text-sm);
}

.dl-dt {
  min-width: 68px;
  max-width: 88px;
  flex-shrink: 0;
  color: var(--gray-600);
  font-size: var(--text-sm);
  white-space: nowrap;
}

.dl-dd {
  margin: 0;
  color: var(--color-text);
  font-size: var(--text-base);
  text-align: left;
  line-height: var(--leading-normal);
  word-break: break-word;
}

.dl-dd.highlight {
  color: var(--ink-900);
  font-weight: var(--weight-medium);
}

.timelimit-desc {
  font-size: var(--text-base);
  color: var(--color-text);
  line-height: var(--leading-normal);
}

.timelimit-empty-text {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.materials-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.material-count {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-variant-numeric: tabular-nums;
}

.materials-desc {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.materials-btn-wrap {
  margin-top: var(--space-2);
}
</style>
