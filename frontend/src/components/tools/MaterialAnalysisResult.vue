<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue';
import type {
  MaterialAnalysisResponse,
  ContractAnalysisResponse,
  MaterialAnalysisFinding,
  ContractAnalysisFinding,
  Statute,
  MaterialAnalysisKind,
} from '@/api/material-analysis';
import { copyTextToClipboard } from '@/api/tools';
import {
  FileSearch,
  Download,
  FolderPlus,
  Check,
  ChevronDown,
  ChevronUp,
  AlertCircle,
  Copy,
  ExternalLink,
  ShieldAlert,
  ListOrdered,
  FileText,
  Cpu,
} from 'lucide-vue-next';

const props = defineProps<{
  type: 'material' | 'contract';
  materialResult?: MaterialAnalysisResponse | null;
  contractResult?: ContractAnalysisResponse | null;
  hasActiveCase?: boolean;
  isImported?: boolean;
  isImportBusy?: boolean;
  saveBusy?: boolean;
  isSaved?: boolean;
}>();

const emit = defineEmits<{
  'open-import': [];
  'download-txt': [];
  'copy-suggestion': [suggestion: string, key: string];
  'save-to-case': [];
}>();

const showParagraphs = ref<Record<string, boolean>>({});
const copiedKey = ref<string | null>(null);
const copyFailedKey = ref<string | null>(null);

let feedbackTimer: ReturnType<typeof setTimeout> | null = null;
let copySeq = 0;
let isUnmounted = false;

function toggleParagraphs(sourceId: string) {
  showParagraphs.value[sourceId] = !showParagraphs.value[sourceId];
}

const kindLabels: Record<MaterialAnalysisKind, { text: string; className: string }> = {
  fact: { text: '材料记载', className: 'kind-fact' },
  dispute: { text: '争议焦点', className: 'kind-dispute' },
  missing: { text: '待补材料', className: 'kind-missing' },
  clause: { text: '关键约定', className: 'kind-clause' },
};

function isSafeHttps(url?: string | null): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

function clearFeedback() {
  copiedKey.value = null;
  copyFailedKey.value = null;
}

function clearFeedbackTimer() {
  if (feedbackTimer !== null) {
    clearTimeout(feedbackTimer);
    feedbackTimer = null;
  }
}

function resetCopyState() {
  copySeq++;
  clearFeedbackTimer();
  clearFeedback();
}

function handleUnmount() {
  isUnmounted = true;
  resetCopyState();
}

const unmount = handleUnmount;

const activeResult = computed(() => {
  return props.type === 'material' ? props.materialResult : props.contractResult;
});

async function handleCopy(text: string, key: string) {
  clearFeedbackTimer();
  clearFeedback();
  const currentSeq = ++copySeq;
  const initialResult = activeResult.value;
  const initialType = props.type;

  let ok = false;
  try {
    ok = await copyTextToClipboard(text);
  } catch {
    ok = false;
  }

  if (
    isUnmounted ||
    currentSeq !== copySeq ||
    activeResult.value !== initialResult ||
    props.type !== initialType
  ) {
    return;
  }

  if (ok) {
    copiedKey.value = key;
    copyFailedKey.value = null;
  } else {
    copiedKey.value = null;
    copyFailedKey.value = key;
  }

  feedbackTimer = setTimeout(() => {
    if (isUnmounted || currentSeq !== copySeq) {
      return;
    }
    clearFeedback();
    feedbackTimer = null;
  }, 2000);
}

watch(
  () => [props.type, props.materialResult, props.contractResult],
  () => {
    resetCopyState();
  },
  { flush: 'sync' }
);

onBeforeUnmount(() => {
  handleUnmount();
});

defineExpose({
  copiedKey,
  copyFailedKey,
  handleCopy,
  resetCopyState,
  unmount: handleUnmount,
});

const totalContractFindings = computed(() => {
  if (!props.contractResult) return 0;
  return props.contractResult.sources.reduce((acc, s) => acc + (s.findings?.length || 0), 0);
});
</script>

<template>
  <div v-if="activeResult" class="material-analysis-result" role="region" :aria-label="type === 'material' ? 'AI材料审阅分析报告' : 'AI合同风险审查结果'">
    <!-- Header Actions Bar -->
    <div class="result-header-bar">
      <div class="result-title-group">
        <div class="ai-badge">
          <FileSearch :size="13" class="ai-badge-icon" aria-hidden="true" />
          <span>AI 深度审阅结果</span>
        </div>
        <h3 class="result-main-title">
          <template v-if="type === 'material' && materialResult">
            材料证据提炼报告（分析 {{ materialResult.source_count }} 份材料）
          </template>
          <template v-else-if="type === 'contract' && contractResult">
            合同风险审查报告（共 {{ totalContractFindings }} 处关注项）
          </template>
        </h3>
      </div>

      <div class="result-actions-group">
        <!-- Import button for materials -->
        <template v-if="type === 'material'">
          <span v-if="!hasActiveCase" class="no-case-guide-tip">
            暂无当前案件，请先发起咨询
          </span>
          <button
            type="button"
            class="live-button live-button-sm import-to-case-btn"
            :class="{ 'is-imported': isImported }"
            :disabled="!hasActiveCase || isImported || isImportBusy"
            :title="!hasActiveCase ? '请先进入或发起智能咨询案件后再导入' : ''"
            @click="emit('open-import')"
          >
            <FolderPlus v-if="!isImported" :size="13" aria-hidden="true" />
            <Check v-else :size="13" aria-hidden="true" />
            <span>{{ isImported ? '已导入当前案件' : '加入当前案件' }}</span>
          </button>
        </template>

        <!-- Save to case button -->
        <button
          type="button"
          class="live-button live-button-sm save-to-case-btn"
          :disabled="saveBusy || isSaved"
          @click="emit('save-to-case')"
        >
          <Check v-if="isSaved" :size="13" aria-hidden="true" />
          <FolderPlus v-else :size="13" aria-hidden="true" />
          <span>{{ saveBusy ? '保存中…' : (isSaved ? '已保存到本咨询' : '保存到本咨询') }}</span>
        </button>

        <!-- Download TXT button -->
        <button
          type="button"
          class="live-button live-button-sm download-report-btn"
          @click="emit('download-txt')"
        >
          <Download :size="13" aria-hidden="true" />
          <span>{{ type === 'material' ? '下载审阅报告 (TXT)' : '下载审查意见 (TXT)' }}</span>
        </button>
      </div>
    </div>

    <div v-if="activeResult.notice" class="law-notice-banner" role="note">
      <AlertCircle :size="15" class="notice-icon" aria-hidden="true" />
      <div class="notice-body">
        <strong>审阅范围与提示：</strong>
        <span>{{ activeResult.notice }}</span>
      </div>
    </div>

    <!-- Model & Token Usage Metadata Bar -->
    <div class="ai-meta-bar" role="note" aria-label="模型与消耗信息">
      <div class="meta-item">
        <Cpu :size="14" class="meta-icon" aria-hidden="true" />
        <span class="meta-label">审阅模型：</span>
        <strong class="meta-val">{{ activeResult.model }}</strong>
        <span class="meta-sub">({{ activeResult.provider_id }})</span>
      </div>
      <div class="meta-item">
        <span class="meta-label">Token 消耗：</span>
        <span class="meta-val">
          输入 {{ activeResult.usage.input_tokens }} / 输出 {{ activeResult.usage.output_tokens }} / 总计 {{ activeResult.usage.total_tokens }}
        </span>
      </div>
      <div v-if="activeResult.quota" class="meta-item meta-quota">
        <span class="meta-label">额度余量：</span>
        <span v-if="'remaining_total' in activeResult.quota" class="meta-val">
          剩余 {{ activeResult.quota.remaining_total }} 次
        </span>
        <span v-else class="meta-val">
          今日剩余 {{ activeResult.quota.remaining_tokens }} / {{ activeResult.quota.daily_token_limit }} token；已用 {{ activeResult.quota.used_tokens }}；预留/待结算 {{ activeResult.quota.reserved_tokens }}；北京时间零点重置
        </span>
      </div>
    </div>

    <!-- AI Substantial Summary Box -->
    <div class="summary-card" role="region" aria-label="综合摘要">
      <div class="summary-header">
        <FileText :size="16" class="summary-icon" aria-hidden="true" />
        <h4 class="summary-title">{{ type === 'material' ? '材料综合提炼摘要' : '合同条款综合摘要' }}</h4>
      </div>
      <p class="summary-text">{{ activeResult.summary }}</p>
    </div>

    <!-- MATERIAL VIEW: Evidence Outline Table -->
    <section v-if="type === 'material' && materialResult" class="evidence-outline-card" aria-label="拟定证据目录">
      <div class="section-title-row">
        <ListOrdered :size="16" class="section-icon" aria-hidden="true" />
        <h4 class="section-title">拟定证据目录（AI提炼证明目的）</h4>
      </div>
      <div class="outline-table-wrap">
        <table class="outline-table">
          <thead>
            <tr>
              <th scope="col" class="col-num-head">序号</th>
              <th scope="col" class="col-name-head">证据名称</th>
              <th scope="col">拟证明事项（AI提炼目的与核心线索）</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in materialResult.evidence_outline" :key="item.number">
              <td class="col-num">{{ item.number }}</td>
              <td class="col-name">{{ item.name }}</td>
              <td class="col-desc">{{ item.description }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- MATERIAL VIEW: AI Findings & Evidence Clues -->
    <section v-if="type === 'material' && materialResult && materialResult.findings.length > 0" class="findings-section" aria-label="审查发现与重点线索">
      <h4 class="section-title">审查重点与事实线索</h4>
      <div class="findings-cards-list">
        <div
          v-for="(f, idx) in materialResult.findings"
          :key="`${f.source_id}-${f.paragraph}-${idx}`"
          class="finding-item-card"
        >
          <div class="finding-header">
            <span class="finding-tag-pill" :class="kindLabels[f.kind]?.className || 'kind-fact'">
              {{ kindLabels[f.kind]?.text || f.kind }}
            </span>
            <span class="finding-title-text">{{ f.title }}</span>
            <span class="finding-loc">第 {{ f.paragraph }} 段</span>
          </div>

          <!-- Quote -->
          <div v-if="f.quote" class="finding-box quote-box">
            <span class="box-label">原文引述：</span>
            <blockquote class="quote-text">“{{ f.quote }}”</blockquote>
          </div>

          <!-- Detailed Explanation -->
          <div v-if="f.explanation" class="finding-box explanation-box">
            <span class="box-label">详细解析：</span>
            <p class="box-text">{{ f.explanation }}</p>
          </div>

          <!-- Question to verify -->
          <div v-if="f.question" class="finding-box question-box">
            <span class="box-label">待核查事实：</span>
            <p class="box-text">{{ f.question }}</p>
          </div>

          <!-- Suggestion -->
          <div v-if="f.suggestion" class="finding-box suggestion-box">
            <div class="suggestion-header">
              <span class="box-label">取证与应对建议：</span>
              <button
                type="button"
                class="live-button live-button-xs copy-btn"
                :class="{
                  'is-copied': copiedKey === `mat-sug-${idx}`,
                  'is-copy-failed': copyFailedKey === `mat-sug-${idx}`,
                }"
                :aria-label="copiedKey === `mat-sug-${idx}` ? '已复制建议到剪贴板' : (copyFailedKey === `mat-sug-${idx}` ? '复制失败，请重试' : '复制建议')"
                @click="handleCopy(f.suggestion, `mat-sug-${idx}`)"
              >
                <component
                  :is="copiedKey === `mat-sug-${idx}` ? Check : (copyFailedKey === `mat-sug-${idx}` ? AlertCircle : Copy)"
                  :size="12"
                  aria-hidden="true"
                />
                <span aria-live="polite">{{ copiedKey === `mat-sug-${idx}` ? '已复制' : (copyFailedKey === `mat-sug-${idx}` ? '复制失败' : '复制建议') }}</span>
              </button>
            </div>
            <p class="box-text">{{ f.suggestion }}</p>
          </div>

          <!-- Statutes -->
          <div v-if="f.statutes && f.statutes.length > 0" class="statutes-box">
            <span class="statutes-label">参考法律法规：</span>
            <ul class="statutes-list">
              <li v-for="st in f.statutes" :key="st.ref" class="statute-item">
                <div class="statute-name-row">
                  <strong class="statute-name">《{{ st.law_name }}》{{ st.article_no }}</strong>
                  <a
                    v-if="isSafeHttps(st.source_url)"
                    :href="st.source_url"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="statute-link"
                  >
                    <span>官方来源</span>
                    <ExternalLink :size="11" aria-hidden="true" />
                  </a>
                </div>
                <p class="statute-content">{{ st.content }}</p>
              </li>
            </ul>
          </div>
        </div>
      </div>
    </section>

    <!-- CONTRACT VIEW: Findings per Source -->
    <section v-if="type === 'contract' && contractResult" class="contract-section" aria-label="合同风险审查明细">
      <div v-for="src in contractResult.sources" :key="src.source_id" class="contract-source-card">
        <div class="source-card-header">
          <div class="source-title-row">
            <span class="source-origin-badge">审查对象</span>
            <h4 class="source-name">{{ src.name }}</h4>
            <span class="findings-count-pill">{{ src.findings.length }} 处关注项</span>
          </div>
        </div>

        <!-- 0 Findings Hint -->
        <div v-if="!src.findings || src.findings.length === 0" class="no-findings-hint" role="note">
          <ShieldAlert :size="15" class="hint-icon" aria-hidden="true" />
          <span>未形成可定位的合同条款问题与风险；此结果不代表合同无争议或无风险，请结合具体履行情况核实。</span>
        </div>

        <!-- Findings List -->
        <div v-else class="findings-cards-list">
          <div
            v-for="(f, fIdx) in src.findings"
            :key="`${src.source_id}-${fIdx}`"
            class="finding-item-card"
          >
            <div class="finding-header">
              <span class="finding-tag-pill" :class="kindLabels[f.kind]?.className || 'kind-clause'">
                {{ kindLabels[f.kind]?.text || f.kind }}
              </span>
              <span class="finding-title-text">{{ f.issue }}</span>
              <span v-if="f.paragraph" class="finding-loc">第 {{ f.paragraph }} 段</span>
            </div>

            <!-- Quote -->
            <div v-if="f.quote" class="finding-box quote-box">
              <span class="box-label">原文条款引述：</span>
              <blockquote class="quote-text">“{{ f.quote }}”</blockquote>
            </div>

            <!-- Explanation -->
            <div v-if="f.explanation" class="finding-box explanation-box">
              <span class="box-label">风险分析与解释：</span>
              <p class="box-text">{{ f.explanation }}</p>
            </div>

            <!-- Question -->
            <div v-if="f.question" class="finding-box question-box">
              <span class="box-label">待核实疑问：</span>
              <p class="box-text">{{ f.question }}</p>
            </div>

            <!-- Suggestion -->
            <div v-if="f.suggestion" class="finding-box suggestion-box">
              <div class="suggestion-header">
                <span class="box-label">修改与应对建议：</span>
                <button
                  type="button"
                  class="live-button live-button-xs copy-btn"
                  :class="{
                    'is-copied': copiedKey === `con-sug-${src.source_id}-${fIdx}`,
                    'is-copy-failed': copyFailedKey === `con-sug-${src.source_id}-${fIdx}`,
                  }"
                  :aria-label="copiedKey === `con-sug-${src.source_id}-${fIdx}` ? '已复制建议到剪贴板' : (copyFailedKey === `con-sug-${src.source_id}-${fIdx}` ? '复制失败，请重试' : '复制建议')"
                  @click="handleCopy(f.suggestion, `con-sug-${src.source_id}-${fIdx}`)"
                >
                  <component
                    :is="copiedKey === `con-sug-${src.source_id}-${fIdx}` ? Check : (copyFailedKey === `con-sug-${src.source_id}-${fIdx}` ? AlertCircle : Copy)"
                    :size="12"
                    aria-hidden="true"
                  />
                  <span aria-live="polite">{{ copiedKey === `con-sug-${src.source_id}-${fIdx}` ? '已复制' : (copyFailedKey === `con-sug-${src.source_id}-${fIdx}` ? '复制失败' : '复制建议') }}</span>
                </button>
              </div>
              <p class="box-text">{{ f.suggestion }}</p>
            </div>

            <!-- Statutes -->
            <div v-if="f.statutes && f.statutes.length > 0" class="statutes-box">
              <span class="statutes-label">参考法律法规：</span>
              <ul class="statutes-list">
                <li v-for="st in f.statutes" :key="st.ref" class="statute-item">
                  <div class="statute-name-row">
                    <strong class="statute-name">《{{ st.law_name }}》{{ st.article_no }}</strong>
                    <a
                      v-if="isSafeHttps(st.source_url)"
                      :href="st.source_url"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="statute-link"
                    >
                      <span>官方来源</span>
                      <ExternalLink :size="11" aria-hidden="true" />
                    </a>
                  </div>
                  <p class="statute-content">{{ st.content }}</p>
                </li>
              </ul>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Next Steps Section -->
    <div v-if="activeResult.next_steps && activeResult.next_steps.length > 0" class="next-steps-card" aria-label="下一步建议">
      <h4 class="next-steps-title">维权与应对下一步建议</h4>
      <ol class="next-steps-list">
        <li v-for="(step, sIdx) in activeResult.next_steps" :key="sIdx" class="next-step-item">
          {{ step }}
        </li>
      </ol>
    </div>

    <!-- Original Paragraphs Drawer for Material View -->
    <div v-if="type === 'material' && materialResult" class="sources-paragraphs-list">
      <div
        v-for="src in materialResult.sources"
        :key="src.source_id"
        class="source-detail-card"
      >
        <div class="source-card-header">
          <div class="source-title-row">
            <span class="source-origin-badge">
              {{ src.origin === 'pasted_text' ? '粘贴文本' : '已确认附件' }}
            </span>
            <h4 class="source-name">{{ src.name }}</h4>
          </div>

          <button
            type="button"
            class="live-text-button toggle-paragraphs-btn"
            @click="toggleParagraphs(src.source_id)"
          >
            <span>{{ showParagraphs[src.source_id] ? '隐藏原文段落' : '查看原文段落' }}</span>
            <ChevronUp v-if="showParagraphs[src.source_id]" :size="13" aria-hidden="true" />
            <ChevronDown v-else :size="13" aria-hidden="true" />
          </button>
        </div>

        <div
          v-if="showParagraphs[src.source_id]"
          class="paragraphs-drawer"
          role="region"
          aria-label="原文段落"
        >
          <div
            v-for="p in src.paragraphs"
            :key="p.index"
            class="paragraph-row"
          >
            <span class="p-index">第{{ p.index }}段</span>
            <p class="p-text">{{ p.text }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- Legal & Law Notice Banner -->
    <div class="law-notice-banner" role="note">
      <AlertCircle :size="15" class="notice-icon" aria-hidden="true" />
      <div class="notice-body">
        <strong>法律提示与声明：</strong>
        <span>{{ activeResult.law_notice }} 本审阅分析由AI辅助工具生成，仅供参考，不构成法定裁判或执业律师意见书。</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.material-analysis-result {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
  overflow-wrap: break-word;
  word-break: break-word;
}

.result-header-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--color-border);
}

.result-title-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ai-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  align-self: flex-start;
  padding: 2px 7px;
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-xs);
}

.ai-badge-icon {
  color: var(--ink-700);
}

.result-main-title {
  margin: 0;
  font-size: var(--text-base, 15px);
  font-weight: 600;
  color: var(--color-text);
}

.result-actions-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.no-case-guide-tip {
  font-size: var(--text-xs, 12px);
  color: var(--color-text-secondary);
}

.ai-meta-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
  padding: 8px 12px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
  font-size: 12px;
  color: var(--color-text-secondary);
}

.meta-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.meta-icon {
  color: var(--color-text-tertiary);
}

.meta-label {
  color: var(--color-text-tertiary);
}

.meta-val {
  color: var(--color-text);
}

.meta-sub {
  color: var(--color-text-tertiary);
  font-size: 11px;
}

.summary-card {
  padding: 14px 16px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border-strong);
  border-left: 4px solid var(--color-primary);
  border-radius: var(--radius-md, 8px);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}

.summary-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.summary-icon {
  color: var(--color-primary);
}

.summary-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}

.summary-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-text-secondary);
}

.section-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.section-icon {
  color: var(--color-primary);
}

.section-title {
  margin: 0 0 10px 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}

.evidence-outline-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  padding: 14px;
}

.outline-table-wrap {
  width: 100%;
  overflow-x: auto;
}

.outline-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  text-align: left;
}

.outline-table th,
.outline-table td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--color-border);
}

.outline-table th {
  background-color: var(--color-surface-muted);
  font-weight: 600;
  color: var(--color-text-secondary);
}

.col-num-head {
  width: 50px;
}

.col-name-head {
  width: 160px;
}

.col-num {
  text-align: center;
  color: var(--color-text-tertiary);
  font-weight: 500;
}

.col-name {
  font-weight: 600;
  color: var(--color-text);
}

.col-desc {
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.findings-cards-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.finding-item-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
}

.finding-header {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.finding-tag-pill {
  padding: 2px 7px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
}

.kind-fact {
  background-color: var(--color-info-soft);
  color: var(--color-info-text);
}

.kind-dispute {
  background-color: var(--color-warning-soft);
  color: var(--color-warning-text);
}

.kind-missing {
  background-color: var(--color-warning-soft);
  color: var(--color-warning-text);
}

.kind-clause {
  background-color: var(--color-surface-sunken);
  color: var(--color-text-secondary);
}

.finding-title-text {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
  flex: 1;
}

.finding-loc {
  font-size: 11px;
  color: var(--color-text-tertiary);
  background-color: var(--color-surface-sunken);
  padding: 2px 6px;
  border-radius: 4px;
}

.finding-box {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}

.box-label {
  font-weight: 600;
  font-size: 12px;
  color: var(--color-text-secondary);
}

.box-text {
  margin: 0;
  line-height: 1.5;
  color: var(--color-text-secondary);
}

.quote-box {
  background-color: var(--color-surface-muted);
  border-left: 3px solid var(--color-border-strong);
  padding: 8px 10px;
  border-radius: 0 var(--radius-sm, 4px) var(--radius-sm, 4px) 0;
}

.quote-text {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-secondary);
  font-style: italic;
  line-height: 1.5;
}

.suggestion-box {
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  border-radius: var(--radius-sm, 6px);
  padding: 10px 12px;
}

.suggestion-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.copy-btn {
  gap: 3px;
}

.copy-btn.is-copy-failed {
  color: var(--color-danger-text);
  border-color: var(--color-danger-border);
  background-color: var(--color-danger-soft);
}

.statutes-box {
  margin-top: 4px;
  padding-top: 8px;
  border-top: 1px dashed var(--color-border);
}

.statutes-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text-secondary);
  margin-bottom: 6px;
  display: block;
}

.statutes-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.statute-item {
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
  padding: 8px 10px;
}

.statute-name-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.statute-name {
  font-size: 12px;
  color: var(--color-primary);
}

.statute-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  color: var(--color-info-text);
  text-decoration: underline;
}

.statute-link:hover {
  color: var(--color-info-text);
}

.statute-content {
  margin: 0;
  font-size: 12px;
  color: var(--color-text-secondary);
  line-height: 1.45;
}

.contract-source-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.source-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.source-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.source-origin-badge {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-secondary);
  background-color: var(--color-surface-hover);
  padding: 2px 6px;
  border-radius: 4px;
}

.source-name {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}

.findings-count-pill {
  font-size: 11px;
  color: var(--color-text-tertiary);
  background-color: var(--color-surface-sunken);
  padding: 2px 6px;
  border-radius: 9999px;
}

.no-findings-hint {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm, 6px);
  font-size: 13px;
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.hint-icon {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
}

.next-steps-card {
  padding: 14px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
}

.next-steps-title {
  margin: 0 0 8px 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}

.next-steps-list {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.source-detail-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 8px);
  padding: 12px 14px;
}

.paragraphs-drawer {
  margin-top: 10px;
  padding: 10px;
  background-color: var(--color-surface-muted);
  border-radius: var(--radius-sm, 6px);
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 360px;
  overflow-y: auto;
}

.paragraph-row {
  display: flex;
  gap: 8px;
  font-size: 12px;
}

.p-index {
  color: var(--color-text-tertiary);
  font-weight: 600;
  flex-shrink: 0;
}

.p-text {
  margin: 0;
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.law-notice-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm, 6px);
  font-size: 12px;
  color: var(--color-warning-strong);
  line-height: 1.5;
}

.notice-icon {
  color: var(--color-warning);
  flex-shrink: 0;
  margin-top: 1px;
}

.notice-body {
  flex: 1;
}

@media (max-width: 480px) {
  .result-header-bar {
    flex-direction: column;
    align-items: flex-start;
  }
  .result-actions-group {
    width: 100%;
  }
  .import-to-case-btn,
  .download-report-btn {
    flex: 1;
    justify-content: center;
  }
  .ai-meta-bar {
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
  }
}
</style>
