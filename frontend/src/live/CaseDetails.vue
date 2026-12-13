<script setup lang="ts">
import { computed, useId } from 'vue';
import type { ConsultResponse } from '@/api/types';
import { Plus, FileText, ListTodo, Download, CheckSquare, Briefcase, ShieldCheck } from 'lucide-vue-next';
import { resolveSemanticContext, type SemanticContext } from './semanticContext';
import { resolveVerdictLabel, formatFactValue } from '@/utils/labels';

interface FactItem {
  label: string;
  value: string;
}

const props = withDefaults(
  defineProps<{
    currentContext?: SemanticContext | null;
    latestResponse?: ConsultResponse | null;
    latestPlan?: ConsultResponse | null;
    pendingCount?: number;
    keyFacts?: FactItem[];
    hideTitle?: boolean;
    uploadDisabled?: boolean;
    uploadHint?: string;
    canReviewFacts?: boolean;
    reviewDisabled?: boolean;
    canUseActions?: boolean;
    actionsDisabled?: boolean;
    canUseLetter?: boolean;
    letterDisabled?: boolean;
    canUseWorkbench?: boolean;
    workbenchDisabled?: boolean;
  }>(),
  {
    currentContext: null,
    latestResponse: null,
    latestPlan: null,
    pendingCount: 0,
    keyFacts: undefined,
    hideTitle: false,
    uploadDisabled: false,
    uploadHint: undefined,
    canReviewFacts: false,
    reviewDisabled: false,
    canUseActions: false,
    actionsDisabled: false,
    canUseLetter: false,
    letterDisabled: false,
    canUseWorkbench: false,
    workbenchDisabled: false,
  }
);

const emit = defineEmits<{
  jump: [turnId: string];
  'upload-material': [];
  'review-facts': [];
  'open-actions': [];
  'open-export': [];
  'open-letter': [];
  'open-workbench': [];
  'open-battle-pack': [];
  collapse: [];
}>();

// Resolve active semantic context (emergency / unverified / fact collection vs formal plan)
const effectiveContext = computed<SemanticContext>(() => {
  if (props.currentContext) {
    return props.currentContext;
  }
  const fallbackTurns: ConsultResponse[] = [];
  if (props.latestPlan) fallbackTurns.push(props.latestPlan);
  if (props.latestResponse && props.latestResponse !== props.latestPlan) fallbackTurns.push(props.latestResponse);
  return resolveSemanticContext(
    fallbackTurns,
    props.latestResponse
  );
});

// Check if current response or semantic context supersedes earlier plans
const isGuidanceOrCollection = computed(() => {
  return effectiveContext.value.isSuperseded;
});

// Jump button label: explicitly indicate historical plan if superseded or turn_id differs
const isHistoricalPlan = computed(() => {
  if (!props.latestPlan) return false;
  if (!props.latestResponse) return false;
  return props.latestPlan.turn_id !== props.latestResponse.turn_id || effectiveContext.value.isSuperseded;
});

// Active formal plan for formal context
const activeFormalPlan = computed<ConsultResponse | null>(() => {
  if (effectiveContext.value.isSuperseded) {
    return null;
  }
  if (effectiveContext.value.activePlan) {
    return effectiveContext.value.activePlan;
  }
  if (props.latestResponse?.turn_kind === 'followup_answer' || !props.latestResponse) {
    return props.latestPlan;
  }
  return null;
});

// Topic label: latestResponse is authoritative; if superseded, never backfill historical plan topic
const topicText = computed(() => {
  if (effectiveContext.value.activeTopicLabel) {
    return effectiveContext.value.activeTopicLabel;
  }
  const raw = props.latestResponse?.coverage?.topic_label
    || (!effectiveContext.value.isSuperseded
        ? (activeFormalPlan.value?.coverage?.topic_label ?? props.latestPlan?.coverage?.topic_label)
        : null);
  if (!raw || raw.startsWith('你描述的这件') || raw === '未分类') {
    return '未分类';
  }
  return raw;
});

// Conclusion text: reads from current response as authority, respecting semantic context
const conclusionText = computed(() => {
  // 1. Explicit verdict on current response always takes precedence
  if (props.latestResponse?.verdict) {
    const verdictLabel = resolveVerdictLabel(props.latestResponse.verdict);
    if (verdictLabel) return verdictLabel;
  }

  // 2. Explicit or inherited guidance / collection context
  const kind = effectiveContext.value.kind;
  if (props.latestResponse?.turn_kind === 'emergency_guidance' || kind === 'emergency') {
    return '紧急避险优先';
  }
  if (props.latestResponse?.turn_kind === 'unverified_guidance' || kind === 'unverified') {
    return '一般处理思路';
  }
  if (
    props.latestResponse?.turn_kind === 'fact_collection' ||
    props.latestResponse?.turn_kind === 'new_case' ||
    kind === 'fact_collection'
  ) {
    return '待补充关键事实';
  }

  // 3. In formal context, can backfill from active plan or historical plan
  if (!effectiveContext.value.isSuperseded) {
    if (activeFormalPlan.value?.verdict) {
      const label = resolveVerdictLabel(activeFormalPlan.value.verdict);
      if (label) return label;
    }
    if (props.latestPlan?.verdict) {
      const label = resolveVerdictLabel(props.latestPlan.verdict);
      if (label) return label;
    }
  }

  if (props.latestResponse?.status === 'need_more_facts') {
    return '待补充关键事实';
  }
  return '待分析';
});

// Dynamic verified facts: strictly derived from backend, never hardcoding mock amounts
const dynamicFacts = computed<FactItem[]>(() => {
  if (props.keyFacts && props.keyFacts.length > 0) {
    return props.keyFacts
      .map(fact => ({ label: fact.label, value: formatFactValue(fact.value) }))
      .filter(fact => fact.value !== '');
  }

  // An explicit empty array on latestResponse represents currently cleared facts and must not backfill old facts!
  const hasCurrentFacts = props.latestResponse && Array.isArray(props.latestResponse.case_facts);
  const baseFacts: FactItem[] = hasCurrentFacts
    ? [...(props.latestResponse!.case_facts ?? [])]
    : (!effectiveContext.value.isSuperseded
        ? [...((activeFormalPlan.value ?? props.latestPlan)?.case_facts ?? [])]
        : []);

  const facts: FactItem[] = [...baseFacts];

  // Active plan for jurisdiction and time limit: only allowed if formal context
  const targetPlan = props.latestResponse?.plan
    || (!effectiveContext.value.isSuperseded ? activeFormalPlan.value?.plan : null);

  if (targetPlan?.jurisdiction?.name) {
    facts.push({ label: '适用地区', value: targetPlan.jurisdiction.name });
  }

  if (targetPlan?.time_limit?.label) {
    facts.push({ label: '保护类型', value: targetPlan.time_limit.label });
  }

  // Attachments must reflect this round (latestResponse), never backfilling old plan attachments
  const currentAttachments = props.latestResponse
    ? (props.latestResponse.attachments || [])
    : (props.latestPlan?.attachments || []);

  if (currentAttachments.length > 0) {
    facts.push({ label: '用户确认材料', value: `本轮使用 ${currentAttachments.length} 份材料` });
  }

  return facts
    .map(fact => ({ label: fact.label, value: formatFactValue(fact.value) }))
    .filter(fact => fact.value !== '');
});

// Statutory time limit: current response is authoritative; do not leak historical plan time limit into guidance/collection
const activeTimeLimit = computed(() => {
  if (props.latestResponse?.plan) {
    return props.latestResponse.plan.time_limit ?? null;
  }
  if (effectiveContext.value.isSuperseded) {
    return null;
  }
  return activeFormalPlan.value?.plan?.time_limit ?? null;
});

// Attachment count: must reflect this round
const materialCount = computed(() => {
  const boundCount = props.latestResponse
    ? (props.latestResponse.attachments?.length || 0)
    : (props.latestPlan?.attachments?.length || 0);
  return boundCount + (props.pendingCount || 0);
});
const detailsId = useId();
</script>

<template>
  <div :id="`${detailsId}-panel`" class="live-case-details case-summary-panel" role="region" aria-label="案件资料面板">
    <div :id="`${detailsId}-content`" class="summary-content">
      <!-- Panel Header -->
      <div v-if="!hideTitle" class="summary-header">
        <h3 class="panel-title">案件资料</h3>
      </div>

      <!-- Quick Tools: Centralized & Discoverable -->
      <div v-if="canUseLetter || canUseActions || canUseWorkbench" class="summary-section tools-section">
        <h4 class="section-title">维权工具</h4>
        <div class="case-tools-stack case-actions-bar">
          <button
            v-if="canUseWorkbench"
            type="button"
            class="live-button live-button-sm live-primary case-tool-btn case-action-link case-battle-pack-btn"
            :disabled="workbenchDisabled"
            title="一键打开本案维权作战包（证据体检、官方平台逐栏复制清单、Word 导出）"
            @click="emit('open-battle-pack')"
          >
            <ShieldCheck :size="15" class="battle-pack-feature-icon" aria-hidden="true" />
            <span class="workbench-feature-copy">
              <strong class="battle-pack-feature-title">一键维权作战包</strong>
              <small class="battle-pack-feature-sub">证据体检 · 官方逐栏填报 · Word 导出</small>
            </span>
          </button>
          <button
            v-if="canUseWorkbench"
            type="button"
            class="live-button live-button-sm case-tool-btn case-action-link case-workbench-btn"
            :disabled="workbenchDisabled"
            title="打开当前案件的办理工作台（证据台账、办理提醒、文书版本、交接材料包）"
            @click="emit('open-workbench')"
          >
            <Briefcase :size="15" class="workbench-feature-icon" aria-hidden="true" />
            <span class="workbench-feature-copy">
              <strong class="workbench-feature-title">办理工作台</strong>
              <small class="workbench-feature-sub">证据台账 · 提醒 · 版本 · 材料包</small>
            </span>
          </button>
          <div v-if="canUseLetter || canUseActions" class="case-tools-secondary-grid">
            <button
              v-if="canUseLetter"
              type="button"
              class="live-button live-button-sm case-tool-btn case-action-link letter-draft-btn"
              :disabled="letterDisabled"
              @click="emit('open-letter')"
            >
              <FileText :size="13" aria-hidden="true" />
              <span>协商文书</span>
            </button>
            <button
              v-if="canUseActions"
              type="button"
              class="live-button live-button-sm case-tool-btn case-action-link action-record-btn"
              :disabled="actionsDisabled"
              @click="emit('open-actions')"
            >
              <ListTodo :size="13" aria-hidden="true" />
              <span>行动记录</span>
            </button>
            <button
              v-if="canUseActions"
              type="button"
              class="live-button live-button-sm case-tool-btn case-action-link export-summary-btn"
              :disabled="actionsDisabled"
              @click="emit('open-export')"
            >
              <Download :size="13" aria-hidden="true" />
              <span>导出摘要</span>
            </button>
          </div>
        </div>
      </div>

      <div v-if="canUseLetter || canUseActions || canUseWorkbench" class="panel-divider" aria-hidden="true" />

      <!-- Section 1: Overview -->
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
        <div class="case-links-wrap">
          <button
            v-if="latestPlan?.turn_id"
            type="button"
            class="live-text-button jump-plan-btn"
            @click="emit('jump', latestPlan.turn_id)"
          >
            {{ isHistoricalPlan ? '查看历史方案' : '查看最新方案' }}
          </button>
        </div>
      </div>

      <div class="panel-divider" aria-hidden="true" />

      <!-- Section 2: Confirmed Facts -->
      <div class="summary-section">
        <div class="facts-section-header">
          <h4 class="section-title">已整理事实</h4>
          <button
            v-if="canReviewFacts"
            type="button"
            class="live-button live-button-xs review-facts-btn"
            :disabled="reviewDisabled"
            aria-label="核对案件事实"
            @click="emit('review-facts')"
          >
            <CheckSquare :size="12" aria-hidden="true" />
            <span>核对事实</span>
          </button>
        </div>
        <p class="timelimit-empty-text">根据你的陈述整理；如有不准确，请在对话中更正。</p>
        <dl v-if="dynamicFacts.length > 0" class="summary-dl">
          <div
            v-for="(fact, idx) in dynamicFacts"
            :key="idx"
            class="dl-row"
          >
            <dt class="dl-dt">{{ fact.label }}</dt>
            <dd class="dl-dd">{{ fact.value }}</dd>
          </div>
        </dl>
        <p v-else class="timelimit-empty-text">
          暂未整理出可展示的关键事实，请继续补充具体经过。
        </p>
      </div>

      <div class="panel-divider" aria-hidden="true" />

      <!-- Section 3: Time Limit -->
      <div class="summary-section">
        <h4 class="section-title">法定保护期限</h4>
        <div
          v-if="activeTimeLimit"
          class="timelimit-desc timelimit-status-card"
          :class="{
            'is-expired': activeTimeLimit.status === 'expired',
            'is-warning': activeTimeLimit.status === 'due_today' || (activeTimeLimit.remaining_days !== null && activeTimeLimit.remaining_days <= 30 && activeTimeLimit.status !== 'expired'),
          }"
        >
          <div class="timelimit-card-head">
            <span v-if="activeTimeLimit.deadline">{{ activeTimeLimit.deadline }} 截止</span>
            <span v-if="activeTimeLimit.deadline && activeTimeLimit.remaining_days !== null"> · </span>
            <span v-if="activeTimeLimit.remaining_days !== null" class="timelimit-days">还剩 {{ activeTimeLimit.remaining_days }} 天</span>
          </div>
          <p v-if="activeTimeLimit.reminder" class="timelimit-reminder">{{ activeTimeLimit.reminder }}</p>
        </div>
        <div v-else class="timelimit-empty-text">
          暂无自动计算的法定保护期限
        </div>
      </div>

      <div class="panel-divider" aria-hidden="true" />

      <!-- Section 4: Materials Upload -->
      <div class="summary-section materials-section">
        <div class="materials-header">
          <h4 class="section-title">证明材料</h4>
          <span class="material-count">{{ materialCount }} 份</span>
        </div>

        <p class="materials-desc">
          <template v-if="materialCount === 0">
            还没有上传材料。合同、聊天截图、转账记录都可以上传。
          </template>
          <template v-else>
            已上传/绑定 {{ materialCount }} 份材料，可继续补充。
          </template>
        </p>

        <div class="materials-btn-wrap">
          <button
            type="button"
            class="live-button live-button-sm upload-material-btn"
            :disabled="uploadDisabled"
            @click="!uploadDisabled && emit('upload-material')"
          >
            <Plus :size="14" class="btn-icon" aria-hidden="true" />
            <span>上传材料</span>
          </button>
        </div>

        <p v-if="uploadHint" class="upload-hint-text">
          {{ uploadHint }}
        </p>

        <p v-if="pendingCount" class="live-muted pending-hint">
          另有 {{ pendingCount }} 份待确认材料将随下一条消息发送。
        </p>
      </div>

      <div class="panel-divider" aria-hidden="true" />

      <!-- Disclaimer Footer -->
      <footer class="summary-footer">
        <p class="footer-notice">答复用于提供法律信息，不替代律师对完整材料的专业判断。</p>
        <a href="tel:12348" class="hotline-link">公共法律服务热线 12348</a>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.case-summary-panel {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  background-color: var(--color-bg);
  overflow-y: auto;
  min-width: 0;
}

.summary-content {
  padding: 16px 20px 24px;
  display: flex;
  flex-direction: column;
  min-height: 100%;
  box-sizing: border-box;
  min-width: 0;
}

.summary-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--color-divider);
}

.panel-title {
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--ink-900);
  margin: 0;
}

.close-details-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  background: transparent;
  border: 1px solid transparent;
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
}

.close-details-btn:hover {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.summary-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.tools-section {
  padding-top: var(--space-2);
}

.case-tools-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 4px;
}

.case-tools-secondary-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.case-tool-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 30px;
  padding: 0 8px;
  font-size: 12px;
  white-space: nowrap;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-regular);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.case-tool-btn:hover:not(:disabled) {
  background-color: var(--color-surface-hover);
  border-color: var(--color-border-strong);
  color: var(--color-text-strong);
}

.case-battle-pack-btn {
  width: 100%;
  height: auto;
  min-height: 46px;
  padding: 8px 12px;
  justify-content: flex-start;
  gap: 10px;
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  text-align: left;
  white-space: normal;
}

.case-battle-pack-btn:hover:not(:disabled) {
  background-color: var(--color-primary-hover);
  border-color: var(--color-primary-hover);
  color: var(--color-primary-text);
}

.battle-pack-feature-icon {
  flex-shrink: 0;
  color: var(--color-primary-text);
}

.battle-pack-feature-title {
  font-size: 13px;
  font-weight: var(--weight-semibold);
  color: var(--color-primary-text);
  line-height: 1.3;
}

.battle-pack-feature-sub {
  font-size: 11px;
  color: var(--color-primary-text);
  opacity: 0.86;
  line-height: 1.3;
}

.case-workbench-btn {
  width: 100%;
  height: auto;
  min-height: 46px;
  padding: 8px 12px;
  justify-content: flex-start;
  gap: 10px;
  background-color: var(--brand-50);
  border-color: var(--brand-border);
  color: var(--color-primary);
  text-align: left;
  white-space: normal;
}

.case-workbench-btn:hover:not(:disabled) {
  background-color: var(--brand-100);
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.workbench-feature-icon {
  flex-shrink: 0;
  color: var(--color-primary);
}

.workbench-feature-copy {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.workbench-feature-title {
  font-size: 13px;
  font-weight: var(--weight-semibold);
  color: var(--color-primary);
  line-height: 1.3;
}

.workbench-feature-sub {
  font-size: 11px;
  color: var(--color-text-secondary);
  line-height: 1.3;
}

.section-title {
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
  color: var(--color-text-secondary);
  letter-spacing: 0.02em;
  margin: 0;
}

.facts-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.review-facts-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  font-size: 11px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  color: var(--color-text-regular);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
}

.review-facts-btn:hover:not(:disabled) {
  background: var(--ink-50);
  border-color: var(--ink-200);
}

.summary-dl {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin: 0;
  min-width: 0;
}

.dl-row {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  font-size: var(--text-sm);
  min-width: 0;
}

.dl-dt {
  min-width: 68px;
  max-width: 88px;
  flex-shrink: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  white-space: nowrap;
}

.dl-dd {
  margin: 0;
  color: var(--color-text);
  font-size: var(--text-base);
  font-weight: var(--weight-regular);
  text-align: left;
  line-height: var(--leading-normal);
  word-break: break-word;
  overflow-wrap: break-word;
  min-width: 0;
  flex: 1;
}

.dl-dd.highlight {
  font-weight: var(--weight-semibold);
  color: var(--ink-900);
}

.case-links-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-1);
}

.jump-plan-btn {
  align-self: flex-start;
  font-size: var(--text-xs);
  color: var(--color-link);
  padding: 0;
  cursor: pointer;
}

.jump-plan-btn:hover {
  text-decoration: underline;
}

.timelimit-desc {
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: var(--leading-normal);
}

.timelimit-status-card {
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  background: var(--brand-50);
  border: 1px solid var(--brand-border);
}

.timelimit-status-card.is-warning {
  background: var(--color-warning-soft);
  border-color: var(--color-warning-border);
}

.timelimit-status-card.is-expired {
  background: var(--color-danger-soft);
  border-color: var(--color-danger-border);
}

.timelimit-card-head {
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
}

.timelimit-days {
  color: var(--color-primary);
}

.timelimit-status-card.is-warning .timelimit-days {
  color: var(--color-warning-text);
}

.timelimit-status-card.is-expired .timelimit-days {
  color: var(--color-danger-text);
}

.timelimit-reminder {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  margin: var(--space-1) 0 0 0;
}

.timelimit-empty-text {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  margin: 0;
  line-height: var(--leading-normal);
}

.materials-section {
  gap: var(--space-2);
}

.materials-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.material-count {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  font-weight: var(--weight-medium);
}

.materials-desc {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  margin: 0;
  line-height: var(--leading-normal);
}

.materials-btn-wrap {
  margin-top: var(--space-1);
}

.upload-material-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  width: 100%;
  justify-content: center;
  height: 32px;
  font-size: 12px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border-strong);
  color: var(--ink-800);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.upload-material-btn:hover:not(:disabled) {
  background-color: var(--color-surface-hover);
  border-color: var(--ink-600);
  color: var(--ink-950);
}

.upload-hint-text {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  margin: 0;
}

.pending-hint {
  font-size: var(--text-xs);
  margin: 0;
}

.panel-divider {
  height: 1px;
  background-color: var(--color-divider);
  margin: var(--space-3) 0;
  border: none;
  border-top: 1px solid var(--color-divider);
}

.summary-footer {
  margin-top: auto;
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-divider);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.footer-notice {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  margin: 0;
  line-height: var(--leading-normal);
}

.hotline-link {
  font-size: var(--text-xs);
  color: var(--color-link);
  text-decoration: none;
}

.hotline-link:hover {
  text-decoration: underline;
}

.desktop-only {
  display: flex;
}

@media (max-width: 1023px) {
  .desktop-only {
    display: none;
  }
}
</style>
