<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import type { ConsultationState } from '@/composables/useConsultation';
import { createCaseBattlePack } from '@/composables/useCaseBattlePack';
import {
  formatBattlePackCitationMetadata,
  formatFenToYuan,
  type BattlePackScenarioInput,
  type EvidenceMatchStatus,
  type PlatformId,
} from '@/api/battle-pack';
import CasePassPurchaseModal from './CasePassPurchaseModal.vue';
import {
  ShieldCheck,
  Download,
  RotateCcw,
  Copy,
  Check,
  AlertCircle,
  CheckCircle2,
  Info,
  FileText,
  Clock,
  FileCheck,
  MessageSquare,
  Scale,
  Loader2,
  AlertTriangle,
  BookOpen,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    session: ConsultationState;
    generation?: number;
    workbenchRevision?: number | null;
  }>(),
  {
    generation: 0,
    workbenchRevision: null,
  }
);

const emit = defineEmits<{
  'switch-tab': [tab: 'evidence' | 'timeline' | 'claims' | 'reminders' | 'versions' | 'handoff'];
}>();

const battlePack = createCaseBattlePack(props.session, {
  generation: () => props.generation,
});
const {
  pack,
  loading,
  error,
  entitlement,
  packRequiresPass,
  loadEntitlement,
  selectedScenario,
  redact,
  activePlatformId,
  activeChecklist,
  copiedKey,
  copyError,
  exportNotice,
  exportError,
  loadBattlePack,
  setScenario,
  setRedact,
  selectPlatform,
  copyItem,
  exportDocx,
  dispose,
} = battlePack;

const isAuthedAndReady = computed(() => {
  const authed =
    props.session.identity.value === 'account' || props.session.identity.value === 'local';
  return authed && Boolean(props.session.sessionId.value);
});

const needsProPass = computed(() =>
  packRequiresPass.value || (entitlement.value?.enforcement_enabled && !entitlement.value.has_pro_pass)
);
const passOffer = computed(() => {
  const current = entitlement.value;
  return current && 'price_fen' in current ? current : null;
});
const purchaseModal = ref<InstanceType<typeof CasePassPurchaseModal> | null>(null);
const entitlementStatus = ref<HTMLElement | null>(null);
const paymentConfirmed = ref(false);

function openPurchase(event: Event) {
  (event.currentTarget as HTMLButtonElement).focus();
  if (!passOffer.value) void loadEntitlement();
  purchaseModal.value?.open();
}

async function handleUnlocked() {
  paymentConfirmed.value = true;
  handleRefresh();
  await nextTick();
  if (document.activeElement === document.body) entitlementStatus.value?.focus();
}

const scenarioChoices = computed<Array<{ id: BattlePackScenarioInput; label: string }>>(() => {
  const backendOptions = pack.value?.available_scenarios ?? [
    { id: 'rental_deposit', label: '租房押金 / 扣押金退租', short_label: '租房押金', description: '' },
    { id: 'ecommerce_counterfeit', label: '网购假货 / 退一赔三 / 售后拒退', short_label: '网购假货', description: '' },
    { id: 'labor_wage_dismissal', label: '劳动欠薪 / 违法辞退 / 加班费', short_label: '劳动欠薪/辞退', description: '' },
    { id: 'general', label: '通用维权场景', short_label: '通用维权', description: '' },
  ];
  return [
    { id: 'auto', label: '自动识别' },
    ...backendOptions.map((opt) => ({
      id: opt.id as BattlePackScenarioInput,
      label: opt.short_label,
    })),
  ];
});

const redactionSummaryText = computed(() => {
  const current = pack.value;
  if (!current) return '默认自动隐匿手机号、身份证号、邮箱与银行卡号';
  const s = current.redaction_summary;
  const parts: string[] = [];
  if (s.phone_matches > 0) parts.push(`手机号 ${s.phone_matches} 处`);
  if (s.national_id_matches > 0) parts.push(`身份证 ${s.national_id_matches} 处`);
  if (s.email_matches > 0) parts.push(`邮箱 ${s.email_matches} 处`);
  if (s.bank_card_matches > 0) parts.push(`银行卡 ${s.bank_card_matches} 处`);

  if (!current.redacted) {
    return parts.length > 0
      ? `脱敏已关闭（原文含 ${parts.join(' · ')}，复制或导出前请自行核对）`
      : '脱敏已关闭（未检出常见个人敏感号码）';
  }
  return parts.length > 0
    ? `本次已脱敏：${parts.join(' · ')}`
    : '已开启脱敏（本次未检出手机号/身份证/邮箱/银行卡）';
});

const smallClaimThresholdText = computed(() => {
  const val = pack.value?.small_claim_threshold_yuan;
  if (typeof val !== 'number' || !Number.isFinite(val)) return '';
  return `小额诉讼参考门槛约 ${val.toLocaleString('zh-CN')} 元`;
});

const formattedGeneratedAt = computed(() => {
  const raw = pack.value?.generated_at;
  if (!raw) return '';
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return raw;
  return dt.toLocaleString('zh-CN');
});

function matchStatusLabel(status: EvidenceMatchStatus): string {
  if (status === 'present') return '已备';
  if (status === 'partial') return '待完善';
  return '缺失';
}

function shortPlatformTabLabel(platformId: PlatformId, fallbackName: string): string {
  if (platformId === 'platform_12315') return '全国 12315';
  if (platformId === 'court_online') return '人民法院在线服务';
  if (platformId === 'labor_inspection') return '劳动监察与仲裁';
  if (platformId === 'platform_12345') return '12345 政务热线';
  return fallbackName;
}

function handleRedactChange(event: Event) {
  const checked = (event.target as HTMLInputElement | null)?.checked ?? true;
  void setRedact(checked);
}

function handleRefresh() {
  void loadEntitlement();
  void loadBattlePack();
}

watch(
  [
    () => props.session.sessionId.value,
    () => props.session.identity.value,
    () => props.session.account.value?.user?.id,
    () => props.generation,
  ],
  () => {
    paymentConfirmed.value = false;
    void loadEntitlement();
  },
  { immediate: true },
);

onMounted(() => {
  if (isAuthedAndReady.value) {
    void loadBattlePack();
  }
});

watch(
  () => props.session.sessionId.value,
  (newSid, oldSid) => {
    if (newSid && newSid !== oldSid && isAuthedAndReady.value) {
      void loadBattlePack();
    }
  }
);

watch(
  () => props.workbenchRevision,
  (nextRev, prevRev) => {
    if (
      nextRev !== null &&
      prevRev !== null &&
      nextRev !== prevRev &&
      isAuthedAndReady.value
    ) {
      void loadBattlePack();
    }
  }
);

onBeforeUnmount(() => {
  dispose();
});
</script>

<template>
  <section class="bp-pane" role="tabpanel" aria-label="维权作战包">
    <!-- Top Control Bar -->
    <div class="bp-control-card">
      <div class="bp-control-top">
        <div class="bp-title-block">
          <div class="bp-heading-row">
            <ShieldCheck :size="16" class="bp-heading-icon" aria-hidden="true" />
            <h3 class="bp-main-title">一键本案维权作战包</h3>
            <span v-if="pack" class="bp-scenario-pill">
              {{ pack.effective_scenario_label }}
            </span>
            <span v-if="pack && pack.requested_scenario === 'auto'" class="bp-auto-tag">
              自动识别
            </span>
            <span v-else-if="pack" class="bp-manual-tag">
              已手动切换（原识别：{{ pack.detected_scenario_label }}）
            </span>
          </div>
          <div
            v-if="needsProPass || entitlement?.has_pro_pass || paymentConfirmed"
            ref="entitlementStatus"
            class="bp-entitlement"
            tabindex="-1"
          >
            <span v-if="entitlement?.has_pro_pass" class="bp-auto-tag" role="status">本案专业通行证已生效</span>
            <span v-if="paymentConfirmed" role="status">
              {{ pack ? '维权作战包已解锁。' : loading ? '正在刷新维权作战包…' : '请点击刷新体检重新加载作战包。' }}
            </span>
            <span v-else-if="needsProPass && !entitlement?.has_pro_pass" role="status">
              请先开通本案单案专业通行证，再使用作战包和本案 AI 工具。
            </span>
            <button
              v-if="needsProPass && !entitlement?.has_pro_pass && !(paymentConfirmed && loading)"
              type="button"
              class="live-button live-primary cp-open-purchase"
              @click="openPurchase"
            >开通单案专业通行证{{ passOffer ? `（¥${formatFenToYuan(passOffer.price_fen)}）` : '' }}</button>
          </div>
          <p v-if="pack" class="bp-meta-subline">
            <span>属地：{{ pack.jurisdiction_label || '全国通用参考' }}</span>
            <span v-if="smallClaimThresholdText" class="bp-meta-dot" aria-hidden="true">·</span>
            <span v-if="smallClaimThresholdText">{{ smallClaimThresholdText }}</span>
            <span class="bp-meta-dot" aria-hidden="true">·</span>
            <span>仅基于本案已确认事实与证据台账确定性汇编，零大模型额度消耗</span>
          </p>
        </div>

        <div class="bp-primary-actions">
          <button
            type="button"
            class="live-button bp-action-btn"
            :disabled="loading"
            @click="handleRefresh"
          >
            <Loader2 v-if="loading" :size="14" class="bp-spin" aria-hidden="true" />
            <RotateCcw v-else :size="14" aria-hidden="true" />
            <span>刷新体检</span>
          </button>
          <button
            type="button"
            class="live-button live-primary bp-action-btn bp-export-docx-btn"
            :disabled="loading || !pack"
            @click="exportDocx"
          >
            <Download :size="14" aria-hidden="true" />
            <span>导出作战包 Word (.docx)</span>
          </button>
        </div>
      </div>

      <!-- Scenario Switcher & Redaction Toggle -->
      <div class="bp-control-bottom">
        <div class="bp-scenario-group" role="group" aria-label="切换维权场景">
          <span class="bp-control-label">适用场景</span>
          <div class="bp-scenario-pills">
            <button
              v-for="choice in scenarioChoices"
              :key="choice.id"
              type="button"
              class="bp-scenario-btn"
              :class="{ 'is-active': selectedScenario === choice.id }"
              :aria-pressed="selectedScenario === choice.id"
              :disabled="loading"
              @click="setScenario(choice.id)"
            >
              {{ choice.label }}
            </button>
          </div>
        </div>

        <div class="bp-redact-box">
          <label class="bp-redact-label">
            <input
              type="checkbox"
              class="bp-redact-checkbox"
              :checked="redact"
              :disabled="loading"
              @change="handleRedactChange"
            />
            <span>敏感信息自动脱敏</span>
          </label>
          <span class="bp-redact-summary">{{ redactionSummaryText }}</span>
        </div>
      </div>
    </div>

    <!-- AI Content Compliance Notice (S0-3) -->
    <div
      v-if="pack && pack.has_ai_content && pack.ai_disclosure"
      class="bp-banner bp-banner-info"
      role="note"
    >
      <Info :size="14" aria-hidden="true" />
      <span>{{ pack.ai_disclosure }} 导出完整作战包 Word 或复制 AI 起草文书快照时将自动附带合规内容标识。</span>
    </div>

    <!-- Status / Error Feedback Banners -->
    <div v-if="error" class="bp-banner bp-banner-error" role="alert">
      <AlertCircle :size="14" aria-hidden="true" />
      <span>{{ error }}</span>
      <button type="button" class="live-button live-button-xs bp-banner-retry" @click="handleRefresh">
        重试
      </button>
    </div>

    <div v-if="exportError" class="bp-banner bp-banner-error" role="alert">
      <AlertCircle :size="14" aria-hidden="true" />
      <span>{{ exportError }}</span>
    </div>
    <div v-else-if="exportNotice" class="bp-banner bp-banner-success" role="status">
      <CheckCircle2 :size="14" aria-hidden="true" />
      <span>{{ exportNotice }}</span>
    </div>

    <div v-if="copyError" class="bp-banner bp-banner-error" role="alert">
      <AlertCircle :size="14" aria-hidden="true" />
      <span>{{ copyError }}</span>
    </div>

    <!-- Initial Loading State -->
    <div v-if="loading && !pack" class="bp-loading-box" role="status">
      <Loader2 :size="24" class="bp-spin" aria-hidden="true" />
      <p class="bp-loading-text">正在汇总本案已确认事实、证据完整度体检与官方平台逐栏填报清单…</p>
    </div>

    <!-- Main 5-Section Content -->
    <div v-else-if="pack" class="bp-sections-stack">
      <!-- Section 1: Evidence Completeness Audit Card -->
      <article class="bp-card bp-audit-card" aria-label="证据链完整度体检">
        <header class="bp-card-header">
          <div class="bp-card-title-row">
            <FileCheck :size="15" aria-hidden="true" />
            <h4 class="bp-card-title">1. 证据链完整度体检</h4>
          </div>
          <div class="bp-audit-badges">
            <span class="bp-grade-badge" :class="`is-${pack.evidence_audit.grade}`">
              {{ pack.evidence_audit.grade_label }}
            </span>
            <span class="bp-required-pill">
              必备要件 {{ pack.evidence_audit.required_present }}/{{ pack.evidence_audit.required_total }}
            </span>
          </div>
        </header>

        <div class="bp-score-block">
          <div class="bp-score-headline">
            <div class="bp-score-value-wrap">
              <strong class="bp-score-number">{{ pack.evidence_audit.score }}</strong>
              <span class="bp-score-unit">/ 100 分</span>
            </div>
            <button
              type="button"
              class="live-button live-button-xs bp-goto-evidence-btn"
              @click="emit('switch-tab', 'evidence')"
            >
              去证据台账补录
            </button>
          </div>
          <progress
            class="bp-audit-progress"
            :class="`is-${pack.evidence_audit.grade}`"
            :value="pack.evidence_audit.score"
            max="100"
            :aria-label="`证据链完整度参考评分 ${pack.evidence_audit.score} 分`"
          >
            {{ pack.evidence_audit.score }}%
          </progress>
          <p class="bp-audit-summary">{{ pack.evidence_audit.summary }}</p>
        </div>

        <!-- Top Priority Gaps -->
        <div v-if="pack.evidence_audit.top_gaps.length > 0" class="bp-gaps-box">
          <div class="bp-gaps-title">
            <AlertTriangle :size="14" aria-hidden="true" />
            <span>优先补证缺口</span>
          </div>
          <ul class="bp-gaps-list">
            <li v-for="(gap, idx) in pack.evidence_audit.top_gaps" :key="idx">
              {{ gap }}
            </li>
          </ul>
        </div>

        <!-- Full Requirements Audit Table/Cards -->
        <div class="bp-audit-items">
          <div
            v-for="item in pack.evidence_audit.items"
            :key="item.id"
            class="bp-audit-item"
          >
            <div class="bp-audit-item-head">
              <div class="bp-audit-item-title-wrap">
                <span class="bp-importance-tag" :class="item.importance === 'required' ? 'is-required' : 'is-recommended'">
                  {{ item.importance === 'required' ? '必备' : '建议' }}
                </span>
                <strong class="bp-audit-item-title">{{ item.title }}</strong>
                <span class="bp-weight-text">权重 {{ item.weight }}%</span>
              </div>
              <span class="bp-status-badge" :class="`is-${item.status}`">
                {{ matchStatusLabel(item.status) }}
              </span>
            </div>
            <p class="bp-audit-purpose">证明目的：{{ item.proof_purpose }}</p>
            <div v-if="item.matched_evidence.length > 0" class="bp-matched-row">
              <span class="bp-matched-label">已命中本案材料：</span>
              <span
                v-for="hit in item.matched_evidence"
                :key="hit"
                class="bp-chip"
              >
                {{ hit }}
              </span>
            </div>
            <p class="bp-audit-advice">补证建议：{{ item.gap_advice }}</p>
          </div>
        </div>
      </article>

      <!-- Section 2: Official Platform Field-by-Field One-Click Copy Filing Checklist -->
      <article class="bp-card bp-filing-card" aria-label="官方平台逐栏一键复制填报清单">
        <header class="bp-card-header">
          <div class="bp-card-title-row">
            <Scale :size="15" aria-hidden="true" />
            <h4 class="bp-card-title">2. 官方平台逐栏一键复制填报清单</h4>
          </div>
          <span class="bp-card-hint">对照官方表单栏位逐项复制粘贴，避免漏填与超字数退回</span>
        </header>

        <!-- Platform Switcher Tabs -->
        <div class="bp-platform-tabs" role="tablist" aria-label="官方填报平台">
          <button
            v-for="platform in pack.filing_checklists"
            :key="platform.platform_id"
            type="button"
            role="tab"
            class="bp-platform-tab"
            :class="{
              'is-active': activeChecklist?.platform_id === platform.platform_id,
              'is-recommended': platform.recommended,
            }"
            :aria-selected="activeChecklist?.platform_id === platform.platform_id"
            @click="selectPlatform(platform.platform_id)"
          >
            <span>{{ shortPlatformTabLabel(platform.platform_id, platform.platform_name) }}</span>
            <span v-if="platform.recommended" class="bp-rec-badge">主推渠道</span>
          </button>
        </div>

        <!-- Active Platform Details & Fields -->
        <div
          v-if="activeChecklist"
          class="bp-platform-panel"
          role="tabpanel"
          :aria-label="activeChecklist.platform_name"
        >
          <div class="bp-platform-overview">
            <div class="bp-platform-name-row">
              <strong class="bp-platform-fullname">{{ activeChecklist.platform_name }}</strong>
              <span v-if="activeChecklist.recommended" class="bp-rec-badge">主推渠道</span>
            </div>
            <p class="bp-platform-entry">
              <strong>官方入口：</strong>{{ activeChecklist.official_entry }}
            </p>
            <p class="bp-platform-note">{{ activeChecklist.applicable_note }}</p>

            <div v-if="activeChecklist.pre_submit_checks.length > 0" class="bp-checks-block">
              <div class="bp-sub-heading">提交前核对要点</div>
              <ul class="bp-checks-list">
                <li v-for="(check, idx) in activeChecklist.pre_submit_checks" :key="idx">
                  {{ check }}
                </li>
              </ul>
            </div>

            <div v-if="activeChecklist.citations.length > 0" class="bp-citations-block">
              <div class="bp-sub-heading">
                <BookOpen :size="13" aria-hidden="true" />
                <span>参考法条</span>
              </div>
              <ul class="bp-citations-list">
                <li v-for="cit in activeChecklist.citations" :key="cit.ref">
                  <strong>{{ cit.ref }}</strong>：{{ cit.summary }}
                  <span class="bp-citation-metadata">
                    {{ formatBattlePackCitationMetadata(pack.citation_metadata?.[cit.ref]) }}
                  </span>
                </li>
              </ul>
            </div>
          </div>

          <!-- Field-by-field Copy Cards -->
          <div class="bp-fields-list">
            <div
              v-for="field in activeChecklist.fields"
              :key="`${activeChecklist.platform_id}-${field.field_id}`"
              class="bp-field-card"
              :class="{ 'is-over-limit': field.over_limit }"
            >
              <div class="bp-field-head">
                <div class="bp-field-meta">
                  <strong class="bp-field-label">{{ field.label }}</strong>
                  <span class="bp-req-badge" :class="field.required ? 'is-required' : 'is-optional'">
                    {{ field.required ? '必填' : '选填' }}
                  </span>
                  <span
                    class="bp-char-badge"
                    :class="{ 'is-over-limit': field.over_limit }"
                  >
                    {{ field.char_count }} / {{ field.char_limit }} 字
                  </span>
                  <span v-if="field.over_limit" class="bp-over-limit-warn">
                    超出官方字数上限，复制后请精简
                  </span>
                </div>

                <button
                  type="button"
                  class="live-button bp-copy-btn"
                  :class="{ 'is-copied': copiedKey === `field:${activeChecklist.platform_id}:${field.field_id}` }"
                  :aria-label="`复制本栏：${field.label}`"
                  @click="
                    copyItem(
                      `field:${activeChecklist.platform_id}:${field.field_id}`,
                      'filing_field',
                      field.value,
                      { fieldId: field.field_id }
                    )
                  "
                >
                  <Check
                    v-if="copiedKey === `field:${activeChecklist.platform_id}:${field.field_id}`"
                    :size="14"
                    aria-hidden="true"
                  />
                  <Copy v-else :size="14" aria-hidden="true" />
                  <span>
                    {{
                      copiedKey === `field:${activeChecklist.platform_id}:${field.field_id}`
                        ? '已复制'
                        : '复制本栏'
                    }}
                  </span>
                </button>
              </div>

              <pre class="bp-field-value">{{ field.value }}</pre>

              <p v-if="field.fill_tip" class="bp-fill-tip">
                <Info :size="13" class="bp-tip-icon" aria-hidden="true" />
                <span>防踩坑提示：{{ field.fill_tip }}</span>
              </p>
            </div>
          </div>
        </div>
      </article>

      <!-- Section 3: Chronology Timeline & Numbered Evidence Catalog -->
      <article class="bp-card bp-chronology-card" aria-label="时间线与编号证据目录">
        <header class="bp-card-header">
          <div class="bp-card-title-row">
            <Clock :size="15" aria-hidden="true" />
            <h4 class="bp-card-title">3. 事件时间线与编号证据目录</h4>
          </div>
          <span class="bp-card-hint">
            时间线 {{ pack.chronology_index.timeline.length }} 条 · 编号证据 {{ pack.chronology_index.evidence_catalog.length }} 项
          </span>
        </header>

        <div class="bp-chronology-grid">
          <!-- Timeline Sub-column -->
          <div class="bp-sub-column">
            <div class="bp-sub-col-head">
              <h5 class="bp-sub-title">事件时间线（按日期排序）</h5>
              <button
                type="button"
                class="live-button live-button-xs"
                @click="emit('switch-tab', 'timeline')"
              >
                去编辑
              </button>
            </div>
            <p v-if="pack.chronology_index.timeline.length === 0" class="bp-empty-note">
              暂未登记时间线事件。可在「事件时间线」补充关键签约、付款、催告与违约日期。
            </p>
            <ol v-else class="bp-timeline-list">
              <li
                v-for="ev in pack.chronology_index.timeline"
                :key="ev.id"
                class="bp-timeline-item"
              >
                <div class="bp-timeline-top">
                  <span class="bp-date-badge">{{ ev.date_label }}</span>
                  <strong class="bp-timeline-title">{{ ev.title }}</strong>
                  <span class="bp-confirm-tag" :class="{ 'is-confirmed': ev.confirmed }">
                    {{ ev.confirmed ? '本人已核对' : '待核对' }}
                  </span>
                </div>
                <p v-if="ev.notes" class="bp-item-desc">{{ ev.notes }}</p>
                <div v-if="ev.linked_evidence_labels.length > 0" class="bp-chip-row">
                  <span
                    v-for="lbl in ev.linked_evidence_labels"
                    :key="lbl"
                    class="bp-chip"
                  >
                    {{ lbl }}
                  </span>
                </div>
              </li>
            </ol>
          </div>

          <!-- Numbered Evidence Catalog Sub-column -->
          <div class="bp-sub-column">
            <div class="bp-sub-col-head">
              <h5 class="bp-sub-title">编号证据目录</h5>
              <button
                type="button"
                class="live-button live-button-xs"
                @click="emit('switch-tab', 'evidence')"
              >
                去编辑
              </button>
            </div>
            <p v-if="pack.chronology_index.evidence_catalog.length === 0" class="bp-empty-note">
              暂无编号证据。可在「证据台账」登记证据项或上传绑定本案原始材料。
            </p>
            <ol v-else class="bp-catalog-list">
              <li
                v-for="ev in pack.chronology_index.evidence_catalog"
                :key="`${ev.source}-${ev.item_id}`"
                class="bp-catalog-item"
              >
                <div class="bp-catalog-top">
                  <span class="bp-index-pill">{{ ev.index_label }}</span>
                  <strong class="bp-catalog-name">{{ ev.name }}</strong>
                  <span
                    class="bp-status-badge"
                    :class="ev.status === 'collected' || ev.status === 'ready' || ev.status === 'submitted' ? 'is-present' : 'is-missing'"
                  >
                    {{ ev.status_label }}
                  </span>
                </div>
                <p v-if="ev.purpose" class="bp-item-desc">证明目的：{{ ev.purpose }}</p>
                <div v-if="ev.linked_claims.length > 0" class="bp-chip-row">
                  <span
                    v-for="cl in ev.linked_claims"
                    :key="`${cl.claim_id}-${cl.relation}-${cl.locator}`"
                    class="bp-chip"
                  >
                    [{{ cl.relation_label }}] {{ cl.claim_title }}{{ cl.locator ? `（${cl.locator}）` : '' }}
                  </span>
                </div>
                <p v-if="ev.notes" class="bp-item-muted">备注：{{ ev.notes }}</p>
              </li>
            </ol>
          </div>
        </div>
      </article>

      <!-- Section 4: Supporting Documents & 3-Tier Rebuttal Pack -->
      <article class="bp-card bp-docs-card" aria-label="配套文书与三阶推诿话术反制包">
        <header class="bp-card-header">
          <div class="bp-card-title-row">
            <MessageSquare :size="15" aria-hidden="true" />
            <h4 class="bp-card-title">4. 配套文书快照与三阶推诿话术反制包</h4>
          </div>
        </header>

        <!-- Latest Saved Document Snapshot -->
        <div class="bp-sub-section">
          <div class="bp-sub-col-head">
            <h5 class="bp-sub-title">
              <FileText :size="14" aria-hidden="true" />
              <span>最新已保存文书快照</span>
            </h5>
            <button
              v-if="pack.documents_and_rebuttals.latest_version"
              type="button"
              class="live-button bp-copy-btn"
              :class="{ 'is-copied': copiedKey === 'doc:latest' }"
              @click="
                copyItem(
                  'doc:latest',
                  'saved_document',
                  pack.documents_and_rebuttals.latest_version.body,
                  { isAiDraft: pack.documents_and_rebuttals.latest_version.is_ai_draft }
                )
              "
            >
              <Check v-if="copiedKey === 'doc:latest'" :size="14" aria-hidden="true" />
              <Copy v-else :size="14" aria-hidden="true" />
              <span>{{ copiedKey === 'doc:latest' ? '已复制' : '复制文书快照' }}</span>
            </button>
          </div>

          <div v-if="pack.documents_and_rebuttals.latest_version" class="bp-doc-snapshot">
            <div class="bp-doc-meta">
              <strong>{{ pack.documents_and_rebuttals.latest_version.title }}</strong>
              <span v-if="pack.documents_and_rebuttals.latest_version.is_ai_draft" class="bp-ai-badge">
                AI 辅助起草
              </span>
              <span class="bp-item-muted">
                保存时间：{{ pack.documents_and_rebuttals.latest_version.created_at }}
              </span>
            </div>
            <div
              v-if="pack.documents_and_rebuttals.latest_version.missing_fields.length > 0"
              class="bp-missing-fields-bar"
            >
              <span>待补核对项：{{ pack.documents_and_rebuttals.latest_version.missing_fields.join('；') }}</span>
            </div>
            <pre class="bp-field-value">{{ pack.documents_and_rebuttals.latest_version.body }}</pre>
          </div>
          <p v-else class="bp-empty-note">
            当前案件尚未保存文书快照。可在「文书起草」保存版本后自动汇入本作战包。
          </p>
        </div>

        <!-- Communication Summary -->
        <div class="bp-sub-section">
          <div class="bp-sub-col-head">
            <h5 class="bp-sub-title">{{ pack.documents_and_rebuttals.communication_summary.title }}</h5>
            <button
              type="button"
              class="live-button bp-copy-btn"
              :class="{ 'is-copied': copiedKey === 'comm:draft' }"
              @click="
                copyItem(
                  'comm:draft',
                  'communication_draft',
                  pack.documents_and_rebuttals.communication_summary.draft_snippet
                )
              "
            >
              <Check v-if="copiedKey === 'comm:draft'" :size="14" aria-hidden="true" />
              <Copy v-else :size="14" aria-hidden="true" />
              <span>{{ copiedKey === 'comm:draft' ? '已复制' : '复制书面催告话术' }}</span>
            </button>
          </div>

          <ul class="bp-checks-list">
            <li
              v-for="(pt, idx) in pack.documents_and_rebuttals.communication_summary.key_points"
              :key="idx"
            >
              {{ pt }}
            </li>
          </ul>
          <pre class="bp-field-value">{{ pack.documents_and_rebuttals.communication_summary.draft_snippet }}</pre>
        </div>

        <!-- Three-Tier Rebuttal Cards -->
        <div class="bp-sub-section">
          <div class="bp-sub-col-head">
            <h5 class="bp-sub-title">常见推诿话术三阶反制卡（点击对应档位一键复制）</h5>
          </div>
          <div class="bp-rebuttals-list">
            <div
              v-for="card in pack.documents_and_rebuttals.rebuttals"
              :key="card.id"
              class="bp-rebuttal-card"
            >
              <div class="bp-rebuttal-head">
                <span class="bp-chip">{{ card.category_label }}</span>
                <strong class="bp-rebuttal-quote">对方常见推诿：「{{ card.objection_quote }}」</strong>
              </div>
              <p class="bp-item-desc"><strong>法律漏洞：</strong>{{ card.legal_flaw }}</p>
              <p class="bp-trap-warning"><strong>避坑警示：</strong>{{ card.trap_warning }}</p>
              <ul v-if="card.citations.length > 0" class="bp-citations-list">
                <li v-for="cit in card.citations" :key="cit">
                  <strong>{{ cit }}</strong>
                  <span class="bp-citation-metadata">
                    {{ formatBattlePackCitationMetadata(pack.citation_metadata?.[cit]) }}
                  </span>
                </li>
              </ul>

              <div class="bp-tiers-grid">
                <div class="bp-tier-box">
                  <div class="bp-tier-head">
                    <span class="bp-tier-label">一阶 · 温和提醒</span>
                    <button
                      type="button"
                      class="live-button live-button-xs bp-tier-copy-btn"
                      :class="{ 'is-copied': copiedKey === `rebuttal:${card.id}:mild` }"
                      :aria-label="`复制温和提醒话术：${card.objection_quote}`"
                      @click="copyItem(`rebuttal:${card.id}:mild`, 'rebuttal', card.scripts.mild)"
                    >
                      <Check v-if="copiedKey === `rebuttal:${card.id}:mild`" :size="12" aria-hidden="true" />
                      <Copy v-else :size="12" aria-hidden="true" />
                      <span>{{ copiedKey === `rebuttal:${card.id}:mild` ? '已复制' : '复制' }}</span>
                    </button>
                  </div>
                  <p class="bp-tier-text">{{ card.scripts.mild }}</p>
                </div>

                <div class="bp-tier-box">
                  <div class="bp-tier-head">
                    <span class="bp-tier-label">二阶 · 依法施压</span>
                    <button
                      type="button"
                      class="live-button live-button-xs bp-tier-copy-btn"
                      :class="{ 'is-copied': copiedKey === `rebuttal:${card.id}:firm` }"
                      :aria-label="`复制依法施压话术：${card.objection_quote}`"
                      @click="copyItem(`rebuttal:${card.id}:firm`, 'rebuttal', card.scripts.firm)"
                    >
                      <Check v-if="copiedKey === `rebuttal:${card.id}:firm`" :size="12" aria-hidden="true" />
                      <Copy v-else :size="12" aria-hidden="true" />
                      <span>{{ copiedKey === `rebuttal:${card.id}:firm` ? '已复制' : '复制' }}</span>
                    </button>
                  </div>
                  <p class="bp-tier-text">{{ card.scripts.firm }}</p>
                </div>

                <div class="bp-tier-box">
                  <div class="bp-tier-head">
                    <span class="bp-tier-label">三阶 · 升级告知</span>
                    <button
                      type="button"
                      class="live-button live-button-xs bp-tier-copy-btn"
                      :class="{ 'is-copied': copiedKey === `rebuttal:${card.id}:ultimatum` }"
                      :aria-label="`复制升级告知话术：${card.objection_quote}`"
                      @click="copyItem(`rebuttal:${card.id}:ultimatum`, 'rebuttal', card.scripts.ultimatum)"
                    >
                      <Check v-if="copiedKey === `rebuttal:${card.id}:ultimatum`" :size="12" aria-hidden="true" />
                      <Copy v-else :size="12" aria-hidden="true" />
                      <span>{{ copiedKey === `rebuttal:${card.id}:ultimatum` ? '已复制' : '复制' }}</span>
                    </button>
                  </div>
                  <p class="bp-tier-text">{{ card.scripts.ultimatum }}</p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </article>

      <!-- Section 5: Compliance Disclaimer & Snapshot Fingerprint Bar -->
      <footer class="bp-footer-card" aria-label="合规免责与快照指纹">
        <p class="bp-disclaimer-text">{{ pack.disclaimer }}</p>
        <div class="bp-fingerprint-row">
          <span>快照指纹：<code class="bp-code-inline">{{ pack.snapshot_fingerprint }}</code></span>
          <span>工作台版本：r{{ pack.workbench_revision }}</span>
          <span>生成时间：{{ formattedGeneratedAt }}</span>
        </div>
      </footer>
    </div>
    <CasePassPurchaseModal
      ref="purchaseModal"
      :session="props.session"
      :generation="props.generation"
      :offer="passOffer"
      :fingerprint="pack?.snapshot_fingerprint"
      @unlocked="handleUnlocked"
    />
  </section>
</template>

<style scoped>
.bp-pane {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.bp-control-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.bp-control-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.bp-title-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  flex: 1;
  min-width: 220px;
}

.bp-heading-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.bp-heading-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.bp-main-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.bp-scenario-pill {
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background-color: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  color: var(--color-text);
}

.bp-auto-tag {
  font-size: var(--text-xs);
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
}

.bp-manual-tag {
  font-size: var(--text-xs);
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}

.bp-entitlement {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.bp-meta-subline {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.bp-meta-dot {
  color: var(--color-text-tertiary);
}

.bp-primary-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.bp-action-btn {
  min-height: 40px;
  padding: 0 var(--space-3);
  font-size: var(--text-xs);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.bp-control-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding-top: var(--space-2);
  border-top: 1px solid var(--color-divider);
}

.bp-scenario-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.bp-control-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
}

.bp-scenario-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.bp-scenario-btn {
  min-height: 40px;
  padding: 0 12px;
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard),
    color var(--duration-fast) var(--ease-standard);
}

.bp-scenario-btn:hover:not(:disabled):not(.is-active) {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.bp-scenario-btn.is-active {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: var(--weight-semibold);
}

.bp-scenario-btn:focus-visible,
.bp-platform-tab:focus-visible,
.bp-copy-btn:focus-visible,
.bp-tier-copy-btn:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.bp-redact-box {
  display: flex;
  flex-direction: column;
  gap: 2px;
  align-items: flex-start;
}

.bp-redact-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text);
  cursor: pointer;
  min-height: 32px;
}

.bp-redact-checkbox {
  width: 15px;
  height: 15px;
  accent-color: var(--color-primary);
}

.bp-redact-summary {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

/* Banners */
.bp-banner {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.bp-banner-info {
  background-color: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  color: var(--color-info-text);
}

.bp-banner-error {
  background-color: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  color: var(--color-danger-text);
}

.bp-banner-success {
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
}

.bp-banner-retry {
  margin-left: auto;
}

.bp-loading-box {
  padding: var(--space-8) var(--space-4);
  text-align: center;
  background-color: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-md);
  color: var(--color-text-secondary);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
}

.bp-loading-text {
  margin: 0;
  font-size: var(--text-xs);
}

.bp-spin {
  animation: bp-rotate 1s linear infinite;
}

@keyframes bp-rotate {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

/* Main sections */
.bp-sections-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: 540px;
  overflow-y: auto;
  padding-right: 2px;
}

.bp-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-4);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.bp-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--color-divider);
}

.bp-card-title-row {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--color-text);
}

.bp-card-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.bp-card-hint {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

/* Section 1: Evidence Audit */
.bp-audit-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.bp-grade-badge {
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  padding: 2px 10px;
  border-radius: var(--radius-full);
  border: 1px solid var(--color-border);
}

.bp-grade-badge.is-ready {
  background-color: var(--color-status-ready-soft);
  border-color: var(--color-status-ready-border);
  color: var(--color-status-ready);
}

.bp-grade-badge.is-needs_gap_fill {
  background-color: var(--color-status-need-soft);
  border-color: var(--color-status-need-border);
  color: var(--color-status-need);
}

.bp-grade-badge.is-insufficient {
  background-color: var(--color-status-escalate-soft);
  border-color: var(--color-status-escalate-border);
  color: var(--color-status-escalate);
}

.bp-required-pill {
  font-size: var(--text-xs);
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}

.bp-score-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-score-headline {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
}

.bp-score-value-wrap {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
}

.bp-score-number {
  font-size: var(--text-2xl);
  font-weight: var(--weight-bold);
  color: var(--color-text-strong);
  line-height: 1;
}

.bp-score-unit {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.bp-audit-progress {
  width: 100%;
  height: 10px;
  appearance: none;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  overflow: hidden;
  background-color: var(--color-surface-sunken);
}

.bp-audit-progress::-webkit-progress-bar {
  background-color: var(--color-surface-sunken);
  border-radius: var(--radius-full);
}

.bp-audit-progress.is-ready {
  accent-color: var(--color-status-ready);
}

.bp-audit-progress.is-ready::-webkit-progress-value {
  background-color: var(--color-status-ready);
}

.bp-audit-progress.is-ready::-moz-progress-bar {
  background-color: var(--color-status-ready);
}

.bp-audit-progress.is-needs_gap_fill {
  accent-color: var(--color-status-need);
}

.bp-audit-progress.is-needs_gap_fill::-webkit-progress-value {
  background-color: var(--color-status-need);
}

.bp-audit-progress.is-needs_gap_fill::-moz-progress-bar {
  background-color: var(--color-status-need);
}

.bp-audit-progress.is-insufficient {
  accent-color: var(--color-status-escalate);
}

.bp-audit-progress.is-insufficient::-webkit-progress-value {
  background-color: var(--color-status-escalate);
}

.bp-audit-progress.is-insufficient::-moz-progress-bar {
  background-color: var(--color-status-escalate);
}

.bp-audit-summary {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-regular);
  line-height: var(--leading-normal);
}

.bp-gaps-box {
  padding: var(--space-3);
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.bp-gaps-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-warning-text);
}

.bp-gaps-list {
  margin: 0;
  padding-left: 18px;
  font-size: var(--text-xs);
  color: var(--color-warning-text);
  line-height: var(--leading-normal);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.bp-audit-items {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-audit-item {
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.bp-audit-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.bp-audit-item-title-wrap {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.bp-importance-tag {
  font-size: 11px;
  font-weight: var(--weight-semibold);
  padding: 1px 6px;
  border-radius: var(--radius-xs);
}

.bp-importance-tag.is-required {
  background-color: var(--color-primary);
  color: var(--color-primary-text);
}

.bp-importance-tag.is-recommended {
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}

.bp-audit-item-title {
  font-size: var(--text-sm);
  color: var(--color-text);
}

.bp-weight-text {
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.bp-status-badge {
  font-size: 11px;
  font-weight: var(--weight-semibold);
  padding: 2px 8px;
  border-radius: var(--radius-full);
  border: 1px solid var(--color-border);
}

.bp-status-badge.is-present {
  background-color: var(--color-status-ready-soft);
  border-color: var(--color-status-ready-border);
  color: var(--color-status-ready);
}

.bp-status-badge.is-partial {
  background-color: var(--color-status-need-soft);
  border-color: var(--color-status-need-border);
  color: var(--color-status-need);
}

.bp-status-badge.is-missing {
  background-color: var(--color-status-escalate-soft);
  border-color: var(--color-status-escalate-border);
  color: var(--color-status-escalate);
}

.bp-audit-purpose,
.bp-audit-advice,
.bp-item-desc,
.bp-item-muted {
  margin: 0;
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.bp-audit-purpose,
.bp-item-desc {
  color: var(--color-text-regular);
}

.bp-audit-advice,
.bp-item-muted {
  color: var(--color-text-secondary);
}

.bp-matched-row,
.bp-chip-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.bp-matched-label {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.bp-chip {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: var(--radius-xs);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}

/* Section 2: Official Platform Filing Checklist */
.bp-platform-tabs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.bp-platform-tab {
  min-height: 40px;
  padding: 0 14px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard),
    color var(--duration-fast) var(--ease-standard);
}

.bp-platform-tab:hover:not(.is-active) {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.bp-platform-tab.is-active {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: var(--weight-semibold);
}

.bp-rec-badge {
  font-size: 11px;
  font-weight: var(--weight-semibold);
  padding: 1px 6px;
  border-radius: var(--radius-full);
  background-color: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
}

.bp-platform-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.bp-platform-overview {
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-platform-name-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.bp-platform-fullname {
  font-size: var(--text-sm);
  color: var(--color-text);
}

.bp-platform-entry,
.bp-platform-note {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-regular);
  line-height: var(--leading-normal);
}

.bp-checks-block,
.bp-citations-block {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: var(--space-2);
  border-top: 1px solid var(--color-divider);
}

.bp-sub-heading {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.bp-checks-list,
.bp-citations-list {
  margin: 0;
  padding-left: 18px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.bp-citation-metadata {
  display: block;
  overflow-wrap: anywhere;
}

.bp-fields-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.bp-field-card {
  padding: var(--space-3);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-field-card.is-over-limit {
  border-color: var(--color-danger-border);
}

.bp-field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.bp-field-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.bp-field-label {
  font-size: var(--text-sm);
  color: var(--color-text);
}

.bp-req-badge {
  font-size: 11px;
  font-weight: var(--weight-medium);
  padding: 1px 6px;
  border-radius: var(--radius-xs);
}

.bp-req-badge.is-required {
  background-color: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  color: var(--color-text);
}

.bp-req-badge.is-optional {
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}

.bp-char-badge {
  font-size: 11px;
  font-family: var(--font-mono);
  padding: 1px 6px;
  border-radius: var(--radius-xs);
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}

.bp-char-badge.is-over-limit {
  background-color: var(--color-danger-soft);
  border-color: var(--color-danger-border);
  color: var(--color-danger-text);
  font-weight: var(--weight-semibold);
}

.bp-over-limit-warn {
  font-size: 11px;
  font-weight: var(--weight-semibold);
  color: var(--color-danger-text);
}

.bp-copy-btn {
  min-height: 40px;
  padding: 0 var(--space-3);
  font-size: var(--text-xs);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.bp-copy-btn.is-copied,
.bp-tier-copy-btn.is-copied {
  background-color: var(--color-success-soft);
  border-color: var(--color-success-border);
  color: var(--color-success-text);
}

.bp-field-value {
  margin: 0;
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-xs);
  font-family: var(--font-sans);
  font-size: var(--text-xs);
  color: var(--color-text);
  line-height: var(--leading-normal);
  white-space: pre-wrap;
  word-break: break-word;
  overflow-x: auto;
}

.bp-fill-tip {
  margin: 0;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.bp-tip-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--color-text-tertiary);
}

/* Section 3: Chronology & Evidence Catalog */
.bp-chronology-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

.bp-sub-column {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
}

.bp-sub-col-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.bp-sub-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.bp-empty-note {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.bp-timeline-list,
.bp-catalog-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-timeline-item,
.bp-catalog-item {
  padding: var(--space-2) var(--space-3);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xs);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.bp-timeline-top,
.bp-catalog-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.bp-date-badge,
.bp-index-pill {
  font-size: 11px;
  font-family: var(--font-mono);
  font-weight: var(--weight-semibold);
  padding: 1px 6px;
  border-radius: var(--radius-xs);
  background-color: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  color: var(--color-text);
}

.bp-timeline-title,
.bp-catalog-name {
  font-size: var(--text-xs);
  color: var(--color-text);
}

.bp-confirm-tag {
  margin-left: auto;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: var(--radius-full);
  background-color: var(--color-surface-sunken);
  color: var(--color-text-secondary);
}

.bp-confirm-tag.is-confirmed {
  background-color: var(--color-success-soft);
  color: var(--color-success-text);
}

/* Section 4: Docs & Rebuttals */
.bp-sub-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--color-divider);
}

.bp-sub-section:first-of-type {
  padding-top: 0;
  border-top: none;
}

.bp-doc-snapshot {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-doc-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--text-xs);
}

.bp-ai-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: var(--radius-xs);
  background-color: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  color: var(--color-info-text);
}

.bp-missing-fields-bar {
  padding: 6px 10px;
  font-size: var(--text-xs);
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-xs);
  color: var(--color-warning-text);
}

.bp-rebuttals-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.bp-rebuttal-card {
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.bp-rebuttal-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.bp-rebuttal-quote {
  font-size: var(--text-sm);
  color: var(--color-text);
}

.bp-trap-warning {
  margin: 0;
  padding: 6px 10px;
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
  background-color: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-xs);
  color: var(--color-warning-text);
}

.bp-tiers-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--space-2);
}

.bp-tier-box {
  padding: var(--space-2);
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xs);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.bp-tier-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.bp-tier-label {
  font-size: 11px;
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.bp-tier-copy-btn {
  min-height: 32px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.bp-tier-text {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-regular);
  line-height: var(--leading-normal);
  white-space: pre-wrap;
}

/* Section 5: Footer */
.bp-footer-card {
  padding: var(--space-3);
  background-color: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.bp-disclaimer-text {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.bp-fingerprint-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: 11px;
  color: var(--color-text-tertiary);
}

.bp-code-inline {
  font-family: var(--font-mono);
  padding: 1px 5px;
  border-radius: var(--radius-xs);
  background-color: var(--color-code-bg);
  color: var(--color-code-text);
}

@media (max-width: 720px) {
  .bp-chronology-grid,
  .bp-tiers-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .bp-card {
    padding: var(--space-3);
  }
  .bp-sections-stack {
    max-height: none;
  }
  .bp-primary-actions {
    width: 100%;
  }
  .bp-action-btn {
    flex: 1;
    justify-content: center;
  }
}

@media (max-width: 640px),
  (pointer: coarse),
  (hover: none) and (pointer: coarse),
  (max-width: 900px) and (orientation: landscape),
  (max-height: 500px) and (orientation: landscape) {
  .bp-tier-copy-btn,
  .bp-goto-evidence-btn,
  .bp-banner-retry,
  .bp-sub-col-head .live-button-xs,
  .bp-redact-label {
    min-height: 40px;
  }
}
</style>
