<script setup lang="ts">
import { labelAiText } from '@/utils/aiLabeling';
import { ref, watch, onBeforeUnmount } from 'vue';
import {
  formatSkillAsText,
  PRACTICAL_SKILL_NAMES,
  type PracticalSkillId,
  type PracticalSkillResponse,
  type TimelineItem,
  type IssueItem,
  type EvidenceGapItem,
  type ReplyAnalysisItem,
  type NegotiationItem,
} from '@/api/practical-skills';
import {
  generateSafeDownloadFilename,
  downloadTextFile,
  copyTextToClipboard,
} from '@/api/tools';
import NegotiationItemCard from './NegotiationItemCard.vue';
import { DOCUMENT_EXPORT_REVIEW_NOTICE } from '@/composables/useDocumentExportReview';
import {
  FileText,
  Download,
  Copy,
  RotateCcw,
  Check,
  CheckCircle2,
  Calendar,
  AlertCircle,
  HelpCircle,
  FileQuestion,
  MessageSquare,
  ShieldCheck,
  Info,
  ArrowLeft,
  BookmarkPlus,
  Loader2,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    skillId: PracticalSkillId;
    result: PracticalSkillResponse;
    saving?: boolean;
    isSaved?: boolean;
  }>(),
  {
    saving: false,
    isSaved: false,
  }
);

const emit = defineEmits<{
  'request-reset': [];
  'back-to-edit': [];
  'save-to-case': [];
  'draft-change': [drafts: Record<number, string>];
}>();

const copySuccessNotice = ref(false);
const copyErrorNotice = ref('');
const copiedItemKey = ref<string | null>(null);
const itemCopyErrorKey = ref<string | null>(null);

const editedDrafts = ref<Record<number, string>>({});

let copyTimer: ReturnType<typeof setTimeout> | null = null;
let itemCopyTimer: ReturnType<typeof setTimeout> | null = null;
let copySeq = 0;
let isUnmounted = false;

function clearTimers() {
  copySeq++;
  if (copyTimer) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
  if (itemCopyTimer) {
    clearTimeout(itemCopyTimer);
    itemCopyTimer = null;
  }
  copySuccessNotice.value = false;
  copyErrorNotice.value = '';
  copiedItemKey.value = null;
  itemCopyErrorKey.value = null;
}

watch(
  [() => props.result, () => props.skillId],
  () => {
    clearTimers();
    editedDrafts.value = {};
  },
  { flush: 'sync' }
);

onBeforeUnmount(() => {
  isUnmounted = true;
  clearTimers();
  editedDrafts.value = {};
});

function onUpdateDraft(idx: number, text: string) {
  clearTimers();
  editedDrafts.value = {
    ...editedDrafts.value,
    [idx]: text,
  };
  emit('draft-change', editedDrafts.value);
}

function onDownloadReport() {
  const filename = generateSafeDownloadFilename(`skill-${props.skillId}`);
  const content = formatSkillAsText(props.result, editedDrafts.value);
  downloadTextFile(filename, labelAiText(content));
}

async function onCopyReport() {
  clearTimers();
  const currentSeq = copySeq;
  const initialResult = props.result;
  const content = formatSkillAsText(props.result, editedDrafts.value);

  let ok = false;
  try {
    ok = await copyTextToClipboard(labelAiText(`${content}\n\n${DOCUMENT_EXPORT_REVIEW_NOTICE}`, content));
  } catch {
    ok = false;
  }

  if (isUnmounted || currentSeq !== copySeq || props.result !== initialResult) {
    return;
  }

  if (ok) {
    copySuccessNotice.value = true;
    copyErrorNotice.value = '';
    copyTimer = setTimeout(() => {
      if (isUnmounted || currentSeq !== copySeq) return;
      copySuccessNotice.value = false;
      copyTimer = null;
    }, 2000);
  } else {
    copySuccessNotice.value = false;
    copyErrorNotice.value = '复制报告失败，请手动选中文本进行复制。';
  }
}

async function onCopyItemText(text: string, key: string) {
  clearTimers();
  const currentSeq = copySeq;
  const initialResult = props.result;

  let ok = false;
  try {
    ok = await copyTextToClipboard(labelAiText(text));
  } catch {
    ok = false;
  }

  if (isUnmounted || currentSeq !== copySeq || props.result !== initialResult) {
    return;
  }

  if (ok) {
    copiedItemKey.value = key;
    itemCopyErrorKey.value = null;
    copyErrorNotice.value = '';
    itemCopyTimer = setTimeout(() => {
      if (isUnmounted || currentSeq !== copySeq) return;
      if (copiedItemKey.value === key) {
        copiedItemKey.value = null;
      }
      itemCopyTimer = null;
    }, 2000);
  } else {
    copiedItemKey.value = null;
    itemCopyErrorKey.value = key;
    copyErrorNotice.value = '复制条目内容失败，请手动选中文本进行复制。';
  }
}

function onCopyNegotiationItem(item: NegotiationItem, idx: number) {
  const draft =
    editedDrafts.value[idx] !== undefined
      ? editedDrafts.value[idx]
      : item.message_draft;
  const isEdited =
    editedDrafts.value[idx] !== undefined &&
    editedDrafts.value[idx] !== item.message_draft;
  const content = [
    `沟通议题: ${item.topic}`,
    `材料记载: ${item.recorded_facts}`,
    `待确认问题: ${item.to_confirm.join('；')}`,
    `可编辑沟通消息草稿${isEdited ? '（已人工修改，未由AI重新核验）' : ''}: ${draft}`,
    `后续动作: ${item.next_step}`,
  ].join('\n');
  onCopyItemText(content, `neg-${idx}`);
}

function getCertaintyClass(certainty: string): string {
  switch (certainty) {
    case '材料记载':
      return 'badge-recorded';
    case '单方陈述':
      return 'badge-statement';
    case '待核对':
      return 'badge-verify';
    default:
      return 'badge-default';
  }
}

function getFormattedReportText(): string {
  return formatSkillAsText(props.result, editedDrafts.value);
}

defineExpose({
  getFormattedReportText,
  clearTimers,
  onCopyReport,
  onCopyItemText,
  copySuccessNotice,
  copyErrorNotice,
  copiedItemKey,
  itemCopyErrorKey,
  editedDrafts,
  onUpdateDraft,
});
</script>

<template>
  <div class="skill-results-container" role="region" :aria-label="`${PRACTICAL_SKILL_NAMES[skillId]}分析结果`">
    <!-- Header with Summary & Actions -->
    <header class="results-header">
      <div class="results-header-left">
        <div class="results-badge">
          <FileText :size="14" class="badge-icon" aria-hidden="true" />
          <span>{{ PRACTICAL_SKILL_NAMES[skillId] }}报告</span>
        </div>
        <h3 class="results-title">{{ PRACTICAL_SKILL_NAMES[skillId] }}结果</h3>
        <div class="results-model-info">
          <span>分析模型：{{ result.model }} ({{ result.provider_id }})</span>
          <span class="dot-separator">•</span>
          <span>材料：{{ result.source_count }} 份</span>
          <span class="dot-separator">•</span>
          <span>总计 {{ result.usage.total_tokens }} tokens</span>
        </div>
      </div>

      <div class="results-actions">
        <button
          type="button"
          class="live-button live-button-sm back-edit-btn"
          aria-label="返回修改材料"
          @click="emit('back-to-edit')"
        >
          <ArrowLeft :size="14" aria-hidden="true" />
          <span>返回修改材料</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm save-version-btn"
          :disabled="saving || isSaved"
          title="将当前实务分析报告存入本咨询已保存文书与分析（上限20条）"
          @click="emit('save-to-case')"
        >
          <Loader2 v-if="saving" :size="13" class="btn-spinner" aria-hidden="true" />
          <Check v-else-if="isSaved" :size="13" aria-hidden="true" />
          <BookmarkPlus v-else :size="13" aria-hidden="true" />
          <span>{{ saving ? '正在保存…' : (isSaved ? '已保存到本咨询' : '保存到本咨询') }}</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm copy-btn"
          :class="{ 'is-copied': copySuccessNotice }"
          aria-label="复制分析报告"
          @click="onCopyReport"
        >
          <Check v-if="copySuccessNotice" :size="14" aria-hidden="true" />
          <Copy v-else :size="14" aria-hidden="true" />
          <span>{{ copySuccessNotice ? '已复制报告' : '复制报告' }}</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm download-btn"
          aria-label="下载TXT报告"
          @click="onDownloadReport"
        >
          <Download :size="14" aria-hidden="true" />
          <span>下载TXT</span>
        </button>

        <button
          type="button"
          class="live-button live-button-sm reset-btn"
          aria-label="清空并重新开始"
          @click="emit('request-reset')"
        >
          <RotateCcw :size="14" aria-hidden="true" />
          <span>重新整理</span>
        </button>
      </div>
    </header>

    <!-- Copy Error Notice -->
    <div
      v-if="copyErrorNotice"
      class="copy-error-alert"
      role="alert"
      aria-live="assertive"
    >
      <AlertCircle :size="15" class="copy-alert-icon" aria-hidden="true" />
      <span>{{ copyErrorNotice }}</span>
    </div>

    <!-- Summary Box -->
    <section class="summary-card" aria-label="综合概述">
      <div class="summary-card-title">
        <Info :size="15" class="summary-icon" aria-hidden="true" />
        <h4>综合概述</h4>
      </div>
      <p class="summary-text">{{ result.summary }}</p>
    </section>

    <!-- Items Section -->
    <section class="items-section" aria-label="详细条目">
      <div class="items-section-header">
        <h4 class="items-section-title">
          <span>详细条目</span>
          <span class="items-count-badge">{{ result.items.length }} 项</span>
        </h4>
      </div>

      <!-- Empty items state -->
      <div v-if="result.items.length === 0" class="items-empty-box" role="status">
        <HelpCircle :size="24" class="empty-icon" aria-hidden="true" />
        <p class="empty-text">根据当前材料，未提炼出明确的条目。建议参考综合概述与后续建议。</p>
      </div>

      <!-- Timeline Items -->
      <div v-else-if="skillId === 'timeline'" class="timeline-list">
        <article
          v-for="(item, idx) in (result.items as TimelineItem[])"
          :key="`timeline-${idx}`"
          class="item-card timeline-card"
        >
          <div class="item-card-header">
            <div class="timeline-date-wrap">
              <Calendar :size="15" class="item-icon" aria-hidden="true" />
              <span class="timeline-date">{{ item.date_text }}</span>
              <span class="certainty-badge" :class="getCertaintyClass(item.certainty)">
                {{ item.certainty }}
              </span>
            </div>
            <button
              type="button"
              class="item-copy-btn"
              :class="{
                'is-copied': copiedItemKey === `t-${idx}`,
                'is-failed': itemCopyErrorKey === `t-${idx}`
              }"
              :aria-label="
                copiedItemKey === `t-${idx}`
                  ? '已复制该事件'
                  : itemCopyErrorKey === `t-${idx}`
                  ? '复制该事件失败'
                  : '复制该事件'
              "
              :title="
                copiedItemKey === `t-${idx}`
                  ? '已复制'
                  : itemCopyErrorKey === `t-${idx}`
                  ? '复制失败'
                  : '复制该事件'
              "
              @click="onCopyItemText(`${item.date_text} [${item.certainty}]: ${item.event}`, `t-${idx}`)"
            >
              <Check v-if="copiedItemKey === `t-${idx}`" :size="13" aria-hidden="true" />
              <AlertCircle v-else-if="itemCopyErrorKey === `t-${idx}`" :size="13" aria-hidden="true" />
              <Copy v-else :size="13" aria-hidden="true" />
            </button>
          </div>

          <div class="item-body">
            <p class="item-main-text">{{ item.event }}</p>
          </div>

          <!-- References Quote Box -->
          <div v-if="item.references && item.references.length > 0" class="item-references-box">
            <div class="references-title">原文依据：</div>
            <ul class="references-list">
              <li v-for="(refItem, rIdx) in item.references" :key="`t-ref-${rIdx}`" class="ref-item">
                <span class="ref-source-tag">[{{ refItem.name }}] 第{{ refItem.paragraph }}段</span>
                <span class="ref-quote">“{{ refItem.quote }}”</span>
              </li>
            </ul>
          </div>
        </article>
      </div>

      <!-- Issues Items -->
      <div v-else-if="skillId === 'issues'" class="issues-list">
        <article
          v-for="(item, idx) in (result.items as IssueItem[])"
          :key="`issue-${idx}`"
          class="item-card issue-card"
        >
          <div class="item-card-header">
            <div class="issue-title-wrap">
              <span class="item-index-badge">焦点 {{ idx + 1 }}</span>
              <h5 class="issue-question">{{ item.question }}</h5>
            </div>
            <button
              type="button"
              class="item-copy-btn"
              :class="{
                'is-copied': copiedItemKey === `iss-${idx}`,
                'is-failed': itemCopyErrorKey === `iss-${idx}`
              }"
              :aria-label="
                copiedItemKey === `iss-${idx}`
                  ? '已复制该焦点'
                  : itemCopyErrorKey === `iss-${idx}`
                  ? '复制该焦点失败'
                  : '复制该焦点'
              "
              :title="
                copiedItemKey === `iss-${idx}`
                  ? '已复制'
                  : itemCopyErrorKey === `iss-${idx}`
                  ? '复制失败'
                  : '复制该焦点'
              "
              @click="onCopyItemText(`焦点: ${item.question}\n待核实: ${item.to_verify}\n建议: ${item.suggestion}`, `iss-${idx}`)"
            >
              <Check v-if="copiedItemKey === `iss-${idx}`" :size="13" aria-hidden="true" />
              <AlertCircle v-else-if="itemCopyErrorKey === `iss-${idx}`" :size="13" aria-hidden="true" />
              <Copy v-else :size="13" aria-hidden="true" />
            </button>
          </div>

          <div class="item-body">
            <div class="item-field">
              <span class="field-label">材料记载各方立场：</span>
              <ul class="positions-pill-list">
                <li v-for="(pos, pIdx) in item.recorded_positions" :key="`pos-${pIdx}`" class="position-item">
                  {{ pos }}
                </li>
              </ul>
            </div>

            <div class="item-field">
              <span class="field-label">待核实事实：</span>
              <p class="field-value highlight-verify">{{ item.to_verify }}</p>
            </div>

            <div class="item-field">
              <span class="field-label">核对与处理建议：</span>
              <p class="field-value">{{ item.suggestion }}</p>
            </div>
          </div>

          <!-- References Quote Box -->
          <div v-if="item.references && item.references.length > 0" class="item-references-box">
            <div class="references-title">原文依据：</div>
            <ul class="references-list">
              <li v-for="(refItem, rIdx) in item.references" :key="`iss-ref-${rIdx}`" class="ref-item">
                <span class="ref-source-tag">[{{ refItem.name }}] 第{{ refItem.paragraph }}段</span>
                <span class="ref-quote">“{{ refItem.quote }}”</span>
              </li>
            </ul>
          </div>
        </article>
      </div>

      <!-- Evidence Gaps Items -->
      <div v-else-if="skillId === 'evidence-gaps'" class="gaps-list">
        <article
          v-for="(item, idx) in (result.items as EvidenceGapItem[])"
          :key="`gap-${idx}`"
          class="item-card gap-card"
        >
          <div class="item-card-header">
            <div class="gap-title-wrap">
              <span class="item-index-badge">诉求 {{ idx + 1 }}</span>
              <h5 class="gap-claim">{{ item.claim }}</h5>
            </div>
            <button
              type="button"
              class="item-copy-btn"
              :class="{
                'is-copied': copiedItemKey === `gap-${idx}`,
                'is-failed': itemCopyErrorKey === `gap-${idx}`
              }"
              :aria-label="
                copiedItemKey === `gap-${idx}`
                  ? '已复制该缺口'
                  : itemCopyErrorKey === `gap-${idx}`
                  ? '复制该缺口失败'
                  : '复制该缺口'
              "
              :title="
                copiedItemKey === `gap-${idx}`
                  ? '已复制'
                  : itemCopyErrorKey === `gap-${idx}`
                  ? '复制失败'
                  : '复制该缺口'
              "
              @click="onCopyItemText(`诉求: ${item.claim}\n缺少材料: ${item.needed_materials.join('、')}\n证明目的: ${item.purpose}`, `gap-${idx}`)"
            >
              <Check v-if="copiedItemKey === `gap-${idx}`" :size="13" aria-hidden="true" />
              <AlertCircle v-else-if="itemCopyErrorKey === `gap-${idx}`" :size="13" aria-hidden="true" />
              <Copy v-else :size="13" aria-hidden="true" />
            </button>
          </div>

          <div class="item-body">
            <div class="item-field">
              <span class="field-label">已有线索：</span>
              <p class="field-value">{{ item.known_clues }}</p>
            </div>

            <div class="item-field">
              <span class="field-label">缺少的关键材料：</span>
              <ul class="needed-materials-list">
                <li v-for="(mat, mIdx) in item.needed_materials" :key="`mat-${mIdx}`" class="needed-mat-item">
                  <FileQuestion :size="13" class="mat-icon" aria-hidden="true" />
                  <span>{{ mat }}</span>
                </li>
              </ul>
            </div>

            <div class="item-field">
              <span class="field-label">拟证明目的：</span>
              <p class="field-value">{{ item.purpose }}</p>
            </div>

            <div class="item-field">
              <span class="field-label">取证与获取建议：</span>
              <p class="field-value highlight-tip">{{ item.collection_tip }}</p>
            </div>
          </div>

          <!-- References Quote Box -->
          <div v-if="item.references && item.references.length > 0" class="item-references-box">
            <div class="references-title">原文依据：</div>
            <ul class="references-list">
              <li v-for="(refItem, rIdx) in item.references" :key="`gap-ref-${rIdx}`" class="ref-item">
                <span class="ref-source-tag">[{{ refItem.name }}] 第{{ refItem.paragraph }}段</span>
                <span class="ref-quote">“{{ refItem.quote }}”</span>
              </li>
            </ul>
          </div>
        </article>
      </div>

      <!-- Reply Analysis Items -->
      <div v-else-if="skillId === 'reply-analysis'" class="replies-list">
        <article
          v-for="(item, idx) in (result.items as ReplyAnalysisItem[])"
          :key="`reply-${idx}`"
          class="item-card reply-card"
        >
          <div class="item-card-header">
            <div class="reply-title-wrap">
              <span class="item-index-badge reply-badge">答复点 {{ idx + 1 }}</span>
              <h5 class="reply-statement">“{{ item.statement }}”</h5>
            </div>
            <button
              type="button"
              class="item-copy-btn"
              :class="{
                'is-copied': copiedItemKey === `rep-${idx}`,
                'is-failed': itemCopyErrorKey === `rep-${idx}`
              }"
              :aria-label="
                copiedItemKey === `rep-${idx}`
                  ? '已复制该答复分析'
                  : itemCopyErrorKey === `rep-${idx}`
                  ? '复制该答复分析失败'
                  : '复制该答复分析'
              "
              :title="
                copiedItemKey === `rep-${idx}`
                  ? '已复制'
                  : itemCopyErrorKey === `rep-${idx}`
                  ? '复制失败'
                  : '复制该答复分析'
              "
              @click="onCopyItemText(`对方陈述: ${item.statement}\n解读: ${item.interpretation}\n回应方向: ${item.response_direction}`, `rep-${idx}`)"
            >
              <Check v-if="copiedItemKey === `rep-${idx}`" :size="13" aria-hidden="true" />
              <AlertCircle v-else-if="itemCopyErrorKey === `rep-${idx}`" :size="13" aria-hidden="true" />
              <Copy v-else :size="13" aria-hidden="true" />
            </button>
          </div>

          <div class="item-body">
            <div class="item-field">
              <span class="field-label">主张倾向解读（单方陈述）：</span>
              <p class="field-value interpretation-box">{{ item.interpretation }}</p>
            </div>

            <div class="item-field">
              <span class="field-label">待核对疑点 / 破绽：</span>
              <p class="field-value highlight-verify">{{ item.check_question }}</p>
            </div>

            <div class="item-field">
              <span class="field-label">我方回应方向与待补证据：</span>
              <p class="field-value">{{ item.response_direction }}</p>
            </div>
          </div>

          <!-- References Quote Box -->
          <div v-if="item.references && item.references.length > 0" class="item-references-box">
            <div class="references-title">原文依据：</div>
            <ul class="references-list">
              <li v-for="(refItem, rIdx) in item.references" :key="`rep-ref-${rIdx}`" class="ref-item">
                <span class="ref-source-tag">[{{ refItem.name }}] 第{{ refItem.paragraph }}段</span>
                <span class="ref-quote">“{{ refItem.quote }}”</span>
              </li>
            </ul>
          </div>
        </article>
      </div>

      <!-- Negotiation Items -->
      <div v-else-if="skillId === 'negotiation'" class="negotiation-list">
        <NegotiationItemCard
          v-for="(item, idx) in (result.items as NegotiationItem[])"
          :key="`neg-${idx}`"
          :item="item"
          :index="idx"
          :draft="editedDrafts[idx] !== undefined ? editedDrafts[idx] : item.message_draft"
          :copied-key="copiedItemKey"
          :failed-key="itemCopyErrorKey"
          @update:draft="onUpdateDraft(idx, $event)"
          @copy-draft="onCopyItemText($event, `draft-${idx}`)"
          @copy-item="onCopyNegotiationItem(item, idx)"
        />
      </div>
    </section>

    <!-- Next Steps Section -->
    <section v-if="result.next_steps && result.next_steps.length > 0" class="next-steps-card" aria-label="后续建议步骤">
      <h4 class="next-steps-title">
        <CheckCircle2 :size="16" class="steps-icon" aria-hidden="true" />
        <span>后续建议步骤</span>
      </h4>
      <ol class="next-steps-list">
        <li v-for="(step, sIdx) in result.next_steps" :key="`step-${sIdx}`" class="next-step-item">
          {{ step }}
        </li>
      </ol>
    </section>

    <!-- Boundary Disclaimer -->
    <footer class="results-disclaimer" role="note">
      <ShieldCheck :size="15" class="disclaimer-icon" aria-hidden="true" />
      <span>{{ result.notice || '本结果是材料整理与待核对建议，不认定证据真伪、胜负或应赔数额；段号不是PDF页码，不会自动修改案件记录。' }}</span>
    </footer>
  </div>
</template>

<style scoped>
.skill-results-container {
  display: flex;
  flex-direction: column;
  gap: 20px;
  width: 100%;
  box-sizing: border-box;
}

.results-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--color-border);
}

.results-header-left {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.results-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  background: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-xs);
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-secondary);
  width: fit-content;
}

.badge-icon {
  color: var(--ink-700);
}

.results-title {
  margin: 4px 0 0 0;
  font-size: var(--text-lg, 18px);
  font-weight: 600;
  color: var(--color-text);
}

.results-model-info {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
  flex-wrap: wrap;
}

.dot-separator {
  color: var(--color-text-tertiary);
}

.results-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.back-edit-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.copy-error-alert {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: 6px;
  color: var(--color-danger-text);
  font-size: var(--text-xs, 12px);
  line-height: 1.4;
}

.copy-alert-icon {
  color: var(--color-danger);
  flex-shrink: 0;
}

.summary-card {
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-md, 8px);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.summary-card-title {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--color-primary);
}

.summary-card-title h4 {
  margin: 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
}

.summary-text {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text);
  line-height: 1.6;
}

.items-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.items-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.items-section-title {
  margin: 0;
  font-size: var(--text-md, 15px);
  font-weight: 600;
  color: var(--color-text);
  display: flex;
  align-items: center;
  gap: 8px;
}

.items-count-badge {
  font-size: 11px;
  font-weight: 500;
  padding: 1px 7px;
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  border-radius: 9999px;
  border: 1px solid var(--color-border);
}

.items-empty-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px 16px;
  background: var(--color-surface-sunken);
  border: 1px dashed var(--color-border);
  border-radius: 8px;
  color: var(--color-text-secondary);
  gap: 8px;
  text-align: center;
}

.empty-icon {
  color: var(--color-text-tertiary);
}

.empty-text {
  margin: 0;
  font-size: var(--text-xs, 12px);
}

.timeline-list,
.issues-list,
.gaps-list,
.replies-list,
.negotiation-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.item-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.item-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.timeline-date-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.item-icon {
  color: var(--color-primary);
}

.timeline-date {
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
}

.certainty-badge {
  font-size: 11px;
  font-weight: 500;
  padding: 1px 6px;
  border-radius: 4px;
}

.badge-recorded {
  background: var(--color-success-soft);
  color: var(--color-success-text);
  border: 1px solid var(--color-success-border);
}

.badge-statement {
  background: var(--color-warning-soft);
  color: var(--color-warning-text);
  border: 1px solid var(--color-warning-border);
}

.badge-verify {
  background: var(--color-danger-soft);
  color: var(--color-danger-text);
  border: 1px solid var(--color-danger-border);
}

.badge-default {
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
}

.item-copy-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 4px;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all 0.15s ease;
  flex-shrink: 0;
}

.item-copy-btn:hover {
  background: var(--color-surface-sunken);
  color: var(--color-text);
}

.item-copy-btn.is-failed {
  color: var(--color-danger);
  background: var(--color-danger-soft);
}

.item-main-text {
  margin: 0;
  font-size: var(--text-sm, 13px);
  color: var(--color-text);
  line-height: 1.6;
}

.issue-title-wrap,
.gap-title-wrap,
.reply-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.item-index-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  background: var(--color-surface-sunken);
  color: var(--color-primary);
  border-radius: 4px;
  flex-shrink: 0;
}

.reply-badge {
  background: var(--color-warning-soft);
  color: var(--color-warning-text);
}

.issue-question,
.gap-claim {
  margin: 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
}

.reply-statement {
  margin: 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-warning-text);
}

.item-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.item-field {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.field-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.field-value {
  margin: 0;
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
  line-height: 1.5;
}

.highlight-verify {
  color: var(--color-danger-text);
  background: var(--color-danger-soft);
  padding: 4px 8px;
  border-radius: 4px;
  border-left: 2px solid var(--color-danger);
}

.highlight-tip {
  color: var(--color-success-text);
  background: var(--color-success-soft);
  padding: 4px 8px;
  border-radius: 4px;
  border-left: 2px solid var(--color-success);
}

.interpretation-box {
  background: var(--color-surface-muted);
  padding: 6px 10px;
  border-radius: 4px;
  border: 1px solid var(--color-border);
}

.positions-pill-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.position-item {
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
  background: var(--color-surface-sunken);
  padding: 3px 8px;
  border-radius: 4px;
  border: 1px solid var(--color-border);
}

.needed-materials-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.needed-mat-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs, 12px);
  color: var(--color-warning-text);
  background: var(--color-warning-soft);
  padding: 4px 8px;
  border-radius: 4px;
  border: 1px solid var(--color-warning-border);
}

.mat-icon {
  color: var(--color-warning);
  flex-shrink: 0;
}

.item-references-box {
  margin-top: 4px;
  padding-top: 8px;
  border-top: 1px dashed var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.references-title {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.references-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ref-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  background: var(--color-surface-sunken);
  padding: 6px 8px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xs, 4px);
}

.ref-source-tag {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.ref-quote {
  font-size: 11px;
  color: var(--color-text-secondary);
  font-style: italic;
  line-height: 1.4;
}

.next-steps-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.next-steps-title {
  margin: 0;
  font-size: var(--text-sm, 13px);
  font-weight: 600;
  color: var(--color-text);
  display: flex;
  align-items: center;
  gap: 6px;
}

.steps-icon {
  color: var(--color-success);
}

.next-steps-list {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.next-step-item {
  font-size: var(--text-xs, 12px);
  color: var(--color-text);
  line-height: 1.5;
}

.results-disclaimer {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: var(--color-text-secondary);
  line-height: 1.5;
  padding: 8px 12px;
  background: var(--color-surface-sunken);
  border-radius: 6px;
  border: 1px solid var(--color-border);
}

.disclaimer-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}
</style>
