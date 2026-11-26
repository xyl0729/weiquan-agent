<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import {
  getCalculatorJurisdictions,
  calculateLabor,
  calculateConsumer,
  calculateLitigationFee,
  calculateInterestDeadline,
  formatCalculatorResultAsText,
  formatYuan,
  type AnyCalculatorResponse,
  type CalculatorJurisdictionItem,
  type ConsumerCalculatorMode,
  type LaborTerminationType,
  type LitigationCaseType,
  type LitigationProcedure,
  type PrepaidFaultParty,
  type StatutoryDeadlineType,
} from '@/api/calculators';
import { copyTextToClipboard } from '@/api/tools';
import {
  Calculator,
  Scale,
  ShoppingBag,
  Clock,
  Briefcase,
  Copy,
  Check,
  FileEdit,
  AlertCircle,
  Loader2,
  BookOpen,
  RotateCcw,
} from 'lucide-vue-next';

export interface CalculatorDraftHandoff {
  facts: string;
  amount: string;
  subject: string;
}

const props = withDefaults(
  defineProps<{
    generation: number;
    identity: string;
    userId?: string | null;
    sessionId?: string | null;
  }>(),
  {
    userId: null,
    sessionId: null,
  }
);

const emit = defineEmits<{
  'login-request': [];
  'handoff-to-draft': [payload: CalculatorDraftHandoff];
}>();

type CalcTab = 'labor' | 'consumer' | 'litigation_fee' | 'interest_deadline';

const activeTab = ref<CalcTab>('labor');
const jurisdictions = ref<CalculatorJurisdictionItem[]>([]);
const jurisdictionsLoading = ref(false);
const jurisdictionsNotice = ref('');

const busy = ref(false);
const error = ref('');
const result = ref<AnyCalculatorResponse | null>(null);
const copySuccess = ref(false);
let copyTimer: ReturnType<typeof setTimeout> | null = null;
let activeController: AbortController | null = null;
let requestEpoch = 0;

// 1. Labor form
const laborForm = reactive({
  monthly_wage: '12000',
  work_years: '3.5',
  work_months: '',
  termination_type: 'n' as LaborTerminationType,
  notice_month_wage: '',
  jurisdiction: '',
  local_avg_monthly_wage: '',
  apply_three_times_cap: true,
  unwritten_contract_months: '0',
  overtime_base_wage: '',
  weekday_overtime_hours: '0',
  weekend_overtime_hours: '0',
  holiday_overtime_hours: '0',
  unused_annual_leave_days: '0',
});

// 2. Consumer / Food Safety / Prepaid form
const consumerForm = reactive({
  mode: 'consumer_fraud' as ConsumerCalculatorMode,
  purchase_amount: '1000',
  actual_loss: '0',
  include_refund: true,
  paid_amount: '5000',
  gift_amount: '1000',
  total_sessions: '20',
  used_sessions: '5',
  original_unit_price: '350',
  used_original_value: '',
  used_discounted_value: '',
  fault_party: 'both' as PrepaidFaultParty,
});

// 3. Litigation fee & small claim form
const litigationForm = reactive({
  case_type: 'property' as LitigationCaseType,
  claim_amount: '30000',
  procedure: 'small_claim' as LitigationProcedure,
  jurisdiction: 'CN-BJ',
});

// 4. Interest / Penalty & Statutory deadline form
const interestForm = reactive({
  principal_yuan: '50000',
  annual_rate_pct: '3.0',
  start_date: '',
  end_date: '',
  overdue_days: '90',
  agreed_penalty_yuan: '',
  actual_loss_yuan: '',
  deadline_type: 'civil_general_3y' as StatutoryDeadlineType,
  event_date: new Date().toISOString().slice(0, 10),
});

const selectedJurisdictionMeta = computed(() => {
  const code =
    activeTab.value === 'labor'
      ? laborForm.jurisdiction
      : activeTab.value === 'litigation_fee'
        ? litigationForm.jurisdiction
        : '';
  if (!code) return null;
  return jurisdictions.value.find((j) => j.code === code) || null;
});

function parseOptionalPositive(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  return Number.isFinite(num) && num > 0 ? num : null;
}

function parseOptionalNonNegative(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  return Number.isFinite(num) && num >= 0 ? num : null;
}

function parseNonNegativeOrZero(raw: string): number {
  const n = parseOptionalNonNegative(raw);
  return n ?? 0;
}

function clearCopyFeedback() {
  copySuccess.value = false;
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
}

function switchTab(tab: CalcTab) {
  if (activeTab.value === tab) return;
  activeTab.value = tab;
  error.value = '';
  result.value = null;
  clearCopyFeedback();
}

async function loadJurisdictions() {
  jurisdictionsLoading.value = true;
  try {
    const res = await getCalculatorJurisdictions();
    jurisdictions.value = res.items;
    jurisdictionsNotice.value = res.notice;
  } catch {
    jurisdictions.value = [];
  } finally {
    jurisdictionsLoading.value = false;
  }
}

async function runCalculation() {
  error.value = '';
  clearCopyFeedback();

  if (activeController) {
    activeController.abort();
    activeController = null;
  }
  const controller = new AbortController();
  activeController = controller;
  const epoch = ++requestEpoch;

  busy.value = true;
  try {
    let res: AnyCalculatorResponse;
    if (activeTab.value === 'labor') {
      const monthlyWage = parseOptionalPositive(laborForm.monthly_wage);
      if (!monthlyWage) {
        error.value = '请填写大于 0 的税前月平均工资。';
        return;
      }
      const workMonths = parseOptionalNonNegative(laborForm.work_months);
      res = await calculateLabor(
        {
          monthly_wage: monthlyWage,
          work_years: workMonths === null ? parseNonNegativeOrZero(laborForm.work_years) : 0,
          work_months: workMonths,
          termination_type: laborForm.termination_type,
          notice_month_wage: parseOptionalPositive(laborForm.notice_month_wage),
          jurisdiction: laborForm.jurisdiction || null,
          local_avg_monthly_wage: parseOptionalPositive(laborForm.local_avg_monthly_wage),
          apply_three_times_cap: laborForm.apply_three_times_cap,
          unwritten_contract_months: Math.min(11, parseNonNegativeOrZero(laborForm.unwritten_contract_months)),
          overtime_base_wage: parseOptionalPositive(laborForm.overtime_base_wage),
          weekday_overtime_hours: parseNonNegativeOrZero(laborForm.weekday_overtime_hours),
          weekend_overtime_hours: parseNonNegativeOrZero(laborForm.weekend_overtime_hours),
          holiday_overtime_hours: parseNonNegativeOrZero(laborForm.holiday_overtime_hours),
          unused_annual_leave_days: parseNonNegativeOrZero(laborForm.unused_annual_leave_days),
        },
        controller.signal
      );
    } else if (activeTab.value === 'consumer') {
      if (consumerForm.mode === 'consumer_fraud' || consumerForm.mode === 'food_safety') {
        const purchaseAmount = parseOptionalPositive(consumerForm.purchase_amount);
        if (!purchaseAmount) {
          error.value = '请填写大于 0 的商品/服务购买价款。';
          return;
        }
        res = await calculateConsumer(
          {
            mode: consumerForm.mode,
            purchase_amount: purchaseAmount,
            actual_loss: parseNonNegativeOrZero(consumerForm.actual_loss),
            include_refund: consumerForm.include_refund,
          },
          controller.signal
        );
      } else {
        const paidAmount = parseOptionalPositive(consumerForm.paid_amount);
        if (!paidAmount) {
          error.value = '请填写大于 0 的预付卡实付金额。';
          return;
        }
        const totalSessions = parseOptionalPositive(consumerForm.total_sessions);
        const usedSessions = parseOptionalNonNegative(consumerForm.used_sessions);
        const usedOriginal = parseOptionalNonNegative(consumerForm.used_original_value);
        const usedDiscounted = parseOptionalNonNegative(consumerForm.used_discounted_value);
        if (
          (totalSessions === null || usedSessions === null) &&
          usedOriginal === null &&
          usedDiscounted === null
        ) {
          error.value = '请填写“总次数与已消费次数”，或填写已消费原价/折后金额。';
          return;
        }
        res = await calculateConsumer(
          {
            mode: 'prepaid_refund',
            paid_amount: paidAmount,
            gift_amount: parseNonNegativeOrZero(consumerForm.gift_amount),
            total_sessions: totalSessions,
            used_sessions: usedSessions,
            original_unit_price: parseOptionalPositive(consumerForm.original_unit_price),
            used_original_value: usedOriginal,
            used_discounted_value: usedDiscounted,
            fault_party: consumerForm.fault_party,
          },
          controller.signal
        );
      }
    } else if (activeTab.value === 'litigation_fee') {
      const claimAmount = parseOptionalNonNegative(litigationForm.claim_amount);
      if (claimAmount === null) {
        error.value = '请填写有效的诉讼标的金额（非负数）。';
        return;
      }
      res = await calculateLitigationFee(
        {
          case_type: litigationForm.case_type,
          claim_amount: claimAmount,
          procedure: litigationForm.procedure,
          jurisdiction: litigationForm.jurisdiction || null,
        },
        controller.signal
      );
    } else {
      const principal = parseOptionalPositive(interestForm.principal_yuan);
      const agreedPenalty = parseOptionalNonNegative(interestForm.agreed_penalty_yuan);
      const hasDeadline = interestForm.deadline_type !== 'none';
      if (!principal && agreedPenalty === null && !hasDeadline) {
        error.value = '请至少填写逾期本金、约定违约金或法定时效倒计时中的一项。';
        return;
      }
      const overdueDaysRaw = parseOptionalNonNegative(interestForm.overdue_days);
      const overdueDays = overdueDaysRaw !== null ? Math.round(overdueDaysRaw) : null;
      if (principal && overdueDays === null && !interestForm.start_date.trim()) {
        error.value = '计算逾期利息时，请填写逾期天数或逾期起算日期。';
        return;
      }
      if (hasDeadline && !interestForm.event_date.trim()) {
        error.value = '计算法定时效倒计时，请填写起算日期。';
        return;
      }
      res = await calculateInterestDeadline(
        {
          principal_yuan: principal,
          annual_rate_pct: parseNonNegativeOrZero(interestForm.annual_rate_pct),
          start_date: interestForm.start_date.trim() || null,
          end_date: interestForm.end_date.trim() || null,
          overdue_days: overdueDays,
          agreed_penalty_yuan: agreedPenalty,
          actual_loss_yuan: parseOptionalNonNegative(interestForm.actual_loss_yuan),
          deadline_type: interestForm.deadline_type,
          event_date: hasDeadline ? interestForm.event_date.trim() : null,
        },
        controller.signal
      );
    }

    if (epoch === requestEpoch && !controller.signal.aborted) {
      result.value = res;
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) return;
    if (epoch === requestEpoch) {
      if (err?.status === 401) {
        emit('login-request');
      }
      error.value = err?.userMessage || err?.message || '试算请求失败，请检查输入数值后重试。';
    }
  } finally {
    if (epoch === requestEpoch) {
      busy.value = false;
      activeController = null;
    }
  }
}

async function copyExplanation() {
  if (!result.value) return;
  const text = formatCalculatorResultAsText(result.value);
  const ok = await copyTextToClipboard(text);
  if (ok) {
    copySuccess.value = true;
    if (copyTimer !== null) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      copySuccess.value = false;
      copyTimer = null;
    }, 2200);
  } else {
    error.value = '复制到剪贴板失败，请手动选中下方试算说明。';
  }
}

function handoffToDraft() {
  if (!result.value) return;
  const fullText = formatCalculatorResultAsText(result.value);
  const facts = fullText.length > 3800 ? fullText.slice(0, 3800) : fullText;
  const amount =
    typeof result.value.total_yuan === 'number'
      ? `${result.value.total_yuan.toFixed(2)}元`
      : '';
  emit('handoff-to-draft', {
    facts,
    amount,
    subject: `关于${result.value.title}相关款项主张`,
  });
}

function resetCurrentResult() {
  if (activeController) {
    activeController.abort();
    activeController = null;
  }
  result.value = null;
  error.value = '';
  clearCopyFeedback();
}

function reset() {
  resetCurrentResult();
}

function isDirty(): boolean {
  return false;
}

watch(
  [() => props.generation, () => props.identity, () => props.userId],
  () => {
    reset();
  }
);

onMounted(() => {
  void loadJurisdictions();
});

onBeforeUnmount(() => {
  clearCopyFeedback();
  if (activeController) {
    activeController.abort();
    activeController = null;
  }
});

defineExpose({
  isDirty,
  reset,
  activeTab,
  result,
  runCalculation,
});
</script>

<template>
  <div class="calculator-tool" role="region" aria-label="维权赔偿与诉讼费计算器工作区">
    <header class="tool-intro-header">
      <div class="tool-title-row">
        <Calculator :size="20" class="tool-title-icon" aria-hidden="true" />
        <h2 class="tool-main-title">法定赔偿与诉讼费计算器</h2>
        <span class="calc-zero-ai-badge">纯确定性公式 · 零 AI 额度消耗</span>
      </div>
      <p class="tool-main-desc">
        内置 31 省市参考标准，支持劳动赔偿（N / N+1 / 2N / 双倍工资 / 加班费 / 年假）、消费退一赔三与食安退一赔十、预付卡双口径退费、诉讼费与小额门槛及逾期利息时效试算。
      </p>
    </header>

    <!-- 4-Tab Switcher -->
    <nav class="calc-tabs-bar" role="tablist" aria-label="计算器模块选择">
      <button
        type="button"
        role="tab"
        class="calc-tab-btn"
        :class="{ 'is-active': activeTab === 'labor' }"
        :aria-selected="activeTab === 'labor'"
        @click="switchTab('labor')"
      >
        <Briefcase :size="14" aria-hidden="true" />
        <span>劳动赔偿</span>
      </button>
      <button
        type="button"
        role="tab"
        class="calc-tab-btn"
        :class="{ 'is-active': activeTab === 'consumer' }"
        :aria-selected="activeTab === 'consumer'"
        @click="switchTab('consumer')"
      >
        <ShoppingBag :size="14" aria-hidden="true" />
        <span>消费食安预付</span>
      </button>
      <button
        type="button"
        role="tab"
        class="calc-tab-btn"
        :class="{ 'is-active': activeTab === 'litigation_fee' }"
        :aria-selected="activeTab === 'litigation_fee'"
        @click="switchTab('litigation_fee')"
      >
        <Scale :size="14" aria-hidden="true" />
        <span>诉讼费与小额门槛</span>
      </button>
      <button
        type="button"
        role="tab"
        class="calc-tab-btn"
        :class="{ 'is-active': activeTab === 'interest_deadline' }"
        :aria-selected="activeTab === 'interest_deadline'"
        @click="switchTab('interest_deadline')"
      >
        <Clock :size="14" aria-hidden="true" />
        <span>逾期利息与时效倒计时</span>
      </button>
    </nav>

    <!-- Form Panel -->
    <form class="calc-form-card" @submit.prevent="runCalculation">
      <!-- Tab 1: Labor -->
      <template v-if="activeTab === 'labor'">
        <div class="calc-grid-2">
          <div class="calc-field">
            <label for="calc-labor-wage" class="calc-label required">离职前12个月税前月均工资（元）</label>
            <input
              id="calc-labor-wage"
              v-model="laborForm.monthly_wage"
              type="number"
              min="1"
              step="0.01"
              class="calc-input"
              required
            />
          </div>
          <div class="calc-field">
            <label for="calc-labor-term" class="calc-label">解除 / 终止情形</label>
            <select id="calc-labor-term" v-model="laborForm.termination_type" class="calc-select">
              <option value="n">经济补偿金（N）</option>
              <option value="n_plus_1">经济补偿 + 代通知金（N+1）</option>
              <option value="2n">违法解除赔偿金（2N）</option>
              <option value="none">仅算加班/年假/未签合同</option>
            </select>
          </div>
          <div class="calc-field">
            <label for="calc-labor-years" class="calc-label">工作年限（年，支持小数如 2.5）</label>
            <input
              id="calc-labor-years"
              v-model="laborForm.work_years"
              type="number"
              min="0"
              max="60"
              step="0.1"
              class="calc-input"
            />
          </div>
          <div class="calc-field">
            <label for="calc-labor-months" class="calc-label">或精确工作月数（优先使用）</label>
            <input
              id="calc-labor-months"
              v-model="laborForm.work_months"
              type="number"
              min="0"
              max="720"
              step="1"
              class="calc-input"
              placeholder="留空则按左侧年限折算"
            />
          </div>
          <div class="calc-field">
            <label for="calc-labor-jurisdiction" class="calc-label">所在省市（用于3倍社平封顶）</label>
            <select
              id="calc-labor-jurisdiction"
              v-model="laborForm.jurisdiction"
              class="calc-select"
              :disabled="jurisdictionsLoading"
            >
              <option value="">不选地区 / 手动填写社平</option>
              <option v-for="j in jurisdictions" :key="j.code" :value="j.code">
                {{ j.name }}{{ j.average_monthly_wage_yuan ? `（参考社平约 ${Math.round(j.average_monthly_wage_yuan)} 元/月）` : '' }}
              </option>
            </select>
          </div>
          <div class="calc-field">
            <label for="calc-labor-avg" class="calc-label">手动覆盖当地社平月工资（可选）</label>
            <input
              id="calc-labor-avg"
              v-model="laborForm.local_avg_monthly_wage"
              type="number"
              min="1"
              step="0.01"
              class="calc-input"
              placeholder="留空则按所选省市参考值"
            />
          </div>
        </div>

        <label class="calc-checkbox-row">
          <input v-model="laborForm.apply_three_times_cap" type="checkbox" />
          <span>高薪超过当地社平工资 3 倍时，依法套用 3 倍封顶与 12 年上限（《劳动合同法》第47条）</span>
        </label>

        <details class="calc-advanced-details">
          <summary>选填：未签劳动合同双倍工资、加班费、未休年假与代通知金基数</summary>
          <div class="calc-grid-3 calc-advanced-grid">
            <div class="calc-field">
              <label for="calc-labor-unwritten" class="calc-label">未签书面合同月数（0-11）</label>
              <input id="calc-labor-unwritten" v-model="laborForm.unwritten_contract_months" type="number" min="0" max="11" step="0.5" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-labor-leave" class="calc-label">未休年休假天数</label>
              <input id="calc-labor-leave" v-model="laborForm.unused_annual_leave_days" type="number" min="0" max="365" step="0.5" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-labor-notice" class="calc-label">上月实发工资（+1代通知金）</label>
              <input id="calc-labor-notice" v-model="laborForm.notice_month_wage" type="number" min="0" step="0.01" class="calc-input" placeholder="留空同月均工资" />
            </div>
            <div class="calc-field">
              <label for="calc-labor-ot-wd" class="calc-label">工作日加班小时（150%）</label>
              <input id="calc-labor-ot-wd" v-model="laborForm.weekday_overtime_hours" type="number" min="0" step="0.5" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-labor-ot-we" class="calc-label">休息日未补休小时（200%）</label>
              <input id="calc-labor-ot-we" v-model="laborForm.weekend_overtime_hours" type="number" min="0" step="0.5" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-labor-ot-hd" class="calc-label">法定节假日小时（300%）</label>
              <input id="calc-labor-ot-hd" v-model="laborForm.holiday_overtime_hours" type="number" min="0" step="0.5" class="calc-input" />
            </div>
          </div>
        </details>
      </template>

      <!-- Tab 2: Consumer / Food Safety / Prepaid -->
      <template v-else-if="activeTab === 'consumer'">
        <div class="calc-submode-row" role="radiogroup" aria-label="消费赔偿模式">
          <button
            type="button"
            role="radio"
            class="calc-pill-btn"
            :class="{ 'is-active': consumerForm.mode === 'consumer_fraud' }"
            :aria-checked="consumerForm.mode === 'consumer_fraud'"
            @click="consumerForm.mode = 'consumer_fraud'"
          >
            消费欺诈退一赔三（保底500）
          </button>
          <button
            type="button"
            role="radio"
            class="calc-pill-btn"
            :class="{ 'is-active': consumerForm.mode === 'food_safety' }"
            :aria-checked="consumerForm.mode === 'food_safety'"
            @click="consumerForm.mode = 'food_safety'"
          >
            食品安全退一赔十（保底1000）
          </button>
          <button
            type="button"
            role="radio"
            class="calc-pill-btn"
            :class="{ 'is-active': consumerForm.mode === 'prepaid_refund' }"
            :aria-checked="consumerForm.mode === 'prepaid_refund'"
            @click="consumerForm.mode = 'prepaid_refund'"
          >
            预付卡双口径退费（2025新规）
          </button>
        </div>

        <template v-if="consumerForm.mode !== 'prepaid_refund'">
          <div class="calc-grid-2">
            <div class="calc-field">
              <label for="calc-cons-price" class="calc-label required">商品或服务购买价款（元）</label>
              <input id="calc-cons-price" v-model="consumerForm.purchase_amount" type="number" min="0.01" step="0.01" class="calc-input" required />
            </div>
            <div v-if="consumerForm.mode === 'food_safety'" class="calc-field">
              <label for="calc-cons-loss" class="calc-label">实际损失金额（医疗费等，可选）</label>
              <input id="calc-cons-loss" v-model="consumerForm.actual_loss" type="number" min="0" step="0.01" class="calc-input" />
            </div>
          </div>
          <label class="calc-checkbox-row">
            <input v-model="consumerForm.include_refund" type="checkbox" />
            <span>同时主张退还商品价款 / 服务费本金（退一）</span>
          </label>
        </template>

        <template v-else>
          <div class="calc-grid-3">
            <div class="calc-field">
              <label for="calc-prepaid-paid" class="calc-label required">实付充值金额（元）</label>
              <input id="calc-prepaid-paid" v-model="consumerForm.paid_amount" type="number" min="0.01" step="0.01" class="calc-input" required />
            </div>
            <div class="calc-field">
              <label for="calc-prepaid-gift" class="calc-label">赠送金额（元）</label>
              <input id="calc-prepaid-gift" v-model="consumerForm.gift_amount" type="number" min="0" step="0.01" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-prepaid-fault" class="calc-label">主展示口径</label>
              <select id="calc-prepaid-fault" v-model="consumerForm.fault_party" class="calc-select">
                <option value="both">双口径对照（默认展示商家原因）</option>
                <option value="merchant">非消费者原因（商家跑路/违约）</option>
                <option value="consumer">消费者自身原因退卡</option>
              </select>
            </div>
            <div class="calc-field">
              <label for="calc-prepaid-total-s" class="calc-label">总次数 / 总课时</label>
              <input id="calc-prepaid-total-s" v-model="consumerForm.total_sessions" type="number" min="0" step="1" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-prepaid-used-s" class="calc-label">已消费次数</label>
              <input id="calc-prepaid-used-s" v-model="consumerForm.used_sessions" type="number" min="0" step="1" class="calc-input" />
            </div>
            <div class="calc-field">
              <label for="calc-prepaid-orig-unit" class="calc-label">单次原价（元，可选）</label>
              <input id="calc-prepaid-orig-unit" v-model="consumerForm.original_unit_price" type="number" min="0" step="0.01" class="calc-input" />
            </div>
          </div>
        </template>
      </template>

      <!-- Tab 3: Litigation Fee & Small Claim -->
      <template v-else-if="activeTab === 'litigation_fee'">
        <div class="calc-grid-2">
          <div class="calc-field">
            <label for="calc-lit-type" class="calc-label">案件类型</label>
            <select id="calc-lit-type" v-model="litigationForm.case_type" class="calc-select">
              <option value="property">财产案件（合同/借贷/消费/押金）</option>
              <option value="labor">劳动争议案件（每件10元）</option>
              <option value="divorce">离婚案件</option>
              <option value="personality_rights">侵害人格权案件</option>
              <option value="other_non_property">其他非财产案件</option>
            </select>
          </div>
          <div class="calc-field">
            <label for="calc-lit-amount" class="calc-label required">诉讼请求标的额（元）</label>
            <input id="calc-lit-amount" v-model="litigationForm.claim_amount" type="number" min="0" step="0.01" class="calc-input" required />
          </div>
          <div class="calc-field">
            <label for="calc-lit-proc" class="calc-label">适用审理程序</label>
            <select id="calc-lit-proc" v-model="litigationForm.procedure" class="calc-select">
              <option value="small_claim">小额诉讼程序（减半交纳 · 一审终审）</option>
              <option value="summary">简易程序（减半交纳）</option>
              <option value="ordinary">普通程序（全额交纳）</option>
              <option value="mediation_or_withdrawal">调解结案 / 撤诉（减半交纳）</option>
            </select>
          </div>
          <div class="calc-field">
            <label for="calc-lit-jurisdiction" class="calc-label">受理法院所在省市（31省市小额门槛）</label>
            <select
              id="calc-lit-jurisdiction"
              v-model="litigationForm.jurisdiction"
              class="calc-select"
              :disabled="jurisdictionsLoading"
            >
              <option value="">不限地区（仅算受理费）</option>
              <option v-for="j in jurisdictions" :key="j.code" :value="j.code">
                {{ j.name }}{{ j.small_claim_threshold_yuan ? `（法定小额 ≤ ${Math.round(j.small_claim_threshold_yuan).toLocaleString('zh-CN')} 元）` : '' }}
              </option>
            </select>
          </div>
        </div>
        <p v-if="selectedJurisdictionMeta && selectedJurisdictionMeta.small_claim_threshold_yuan" class="calc-meta-hint">
          {{ selectedJurisdictionMeta.name }}（{{ selectedJurisdictionMeta.as_of || '参考标准' }}）：小额诉讼 50% 法定上限约 {{ Math.round(selectedJurisdictionMeta.small_claim_threshold_yuan).toLocaleString('zh-CN') }} 元，200% 约定上限约 {{ Math.round(selectedJurisdictionMeta.agreed_small_claim_max_yuan || selectedJurisdictionMeta.small_claim_threshold_yuan * 4).toLocaleString('zh-CN') }} 元。
        </p>
      </template>

      <!-- Tab 4: Interest / Penalty & Deadline -->
      <template v-else>
        <div class="calc-grid-3">
          <div class="calc-field">
            <label for="calc-int-principal" class="calc-label">逾期本金（元，可选）</label>
            <input id="calc-int-principal" v-model="interestForm.principal_yuan" type="number" min="0" step="0.01" class="calc-input" />
          </div>
          <div class="calc-field">
            <label for="calc-int-rate" class="calc-label">年利率（%，默认1年期LPR 3.0%）</label>
            <input id="calc-int-rate" v-model="interestForm.annual_rate_pct" type="number" min="0" max="100" step="0.05" class="calc-input" />
          </div>
          <div class="calc-field">
            <label for="calc-int-days" class="calc-label">逾期天数（优先使用）</label>
            <input id="calc-int-days" v-model="interestForm.overdue_days" type="number" min="0" max="36500" step="1" class="calc-input" placeholder="或填写下方起止日期" />
          </div>
          <div class="calc-field">
            <label for="calc-int-start" class="calc-label">逾期起算日（未填天数时用）</label>
            <input id="calc-int-start" v-model="interestForm.start_date" type="date" class="calc-input" />
          </div>
          <div class="calc-field">
            <label for="calc-int-end" class="calc-label">计算截止日（默认今日）</label>
            <input id="calc-int-end" v-model="interestForm.end_date" type="date" class="calc-input" />
          </div>
          <div class="calc-field">
            <label for="calc-int-penalty" class="calc-label">合同约定违约金（核对30%红线）</label>
            <input id="calc-int-penalty" v-model="interestForm.agreed_penalty_yuan" type="number" min="0" step="0.01" class="calc-input" placeholder="选填" />
          </div>
        </div>
        <div class="calc-grid-3 calc-sub-grid">
          <div class="calc-field">
            <label for="calc-int-loss" class="calc-label">实际损失基准（元，选填）</label>
            <input id="calc-int-loss" v-model="interestForm.actual_loss_yuan" type="number" min="0" step="0.01" class="calc-input" placeholder="留空按逾期利息对照" />
          </div>
          <div class="calc-field">
            <label for="calc-int-deadline-type" class="calc-label">法定时效 / 期间倒计时</label>
            <select id="calc-int-deadline-type" v-model="interestForm.deadline_type" class="calc-select">
              <option value="none">不计算时效</option>
              <option value="civil_general_3y">普通民事诉讼时效（3年）</option>
              <option value="labor_arbitration_1y">劳动争议仲裁时效（1年）</option>
              <option value="online_return_7d">网购七日无理由退货期（7天）</option>
              <option value="durable_goods_defect_6m">耐用商品/装修瑕疵举证倒置（6个月）</option>
              <option value="small_claim_trial_2m">小额诉讼审理期限（2个月）</option>
            </select>
          </div>
          <div class="calc-field">
            <label for="calc-int-event-date" class="calc-label">时效起算日期</label>
            <input
              id="calc-int-event-date"
              v-model="interestForm.event_date"
              type="date"
              class="calc-input"
              :disabled="interestForm.deadline_type === 'none'"
            />
          </div>
        </div>
      </template>

      <div class="calc-actions-row">
        <button type="submit" class="live-button live-primary calc-submit-btn" :disabled="busy">
          <Loader2 v-if="busy" :size="14" class="btn-spinner" aria-hidden="true" />
          <Calculator v-else :size="14" aria-hidden="true" />
          <span>{{ busy ? '正在试算…' : '立即精确试算' }}</span>
        </button>
        <button
          v-if="result"
          type="button"
          class="live-button live-button-sm"
          :disabled="busy"
          @click="resetCurrentResult"
        >
          <RotateCcw :size="13" aria-hidden="true" />
          <span>清空结果</span>
        </button>
      </div>
    </form>

    <!-- Error Banner -->
    <div v-if="error" class="calc-error-banner" role="alert">
      <AlertCircle :size="15" aria-hidden="true" />
      <span>{{ error }}</span>
    </div>

    <!-- Result Card -->
    <section v-if="result" class="calc-result-section" role="region" aria-label="试算明细与法律依据">
      <div class="calc-result-header">
        <div class="calc-result-title-wrap">
          <h3 class="calc-result-title">{{ result.title }}</h3>
          <div v-if="typeof result.total_yuan === 'number'" class="calc-total-callout">
            <span class="calc-total-label">参考总额</span>
            <strong class="calc-total-amount">{{ formatYuan(result.total_yuan) }}</strong>
          </div>
        </div>
        <div class="calc-result-actions">
          <button
            type="button"
            class="live-button live-button-sm"
            @click="copyExplanation"
          >
            <Check v-if="copySuccess" :size="13" aria-hidden="true" />
            <Copy v-else :size="13" aria-hidden="true" />
            <span>{{ copySuccess ? '已复制说明' : '复制试算说明' }}</span>
          </button>
          <button
            type="button"
            class="live-button live-button-sm live-primary"
            @click="handoffToDraft"
          >
            <FileEdit :size="13" aria-hidden="true" />
            <span>带入文书起草</span>
          </button>
        </div>
      </div>

      <!-- Line Items with Transparent Formula Breakdown -->
      <div class="calc-items-list">
        <article v-for="item in result.items" :key="item.key" class="calc-item-card">
          <div class="calc-item-head">
            <h4 class="calc-item-label">{{ item.label }}</h4>
            <strong v-if="typeof item.amount_yuan === 'number'" class="calc-item-amount">
              <template v-if="typeof item.amount_max_yuan === 'number' && item.amount_max_yuan !== item.amount_yuan">
                {{ formatYuan(item.amount_yuan) }} ～ {{ formatYuan(item.amount_max_yuan) }}
              </template>
              <template v-else>
                {{ formatYuan(item.amount_yuan) }}
              </template>
            </strong>
          </div>
          <p v-if="item.formula" class="calc-item-formula">公式：{{ item.formula }}</p>
          <ol class="calc-steps-list">
            <li v-for="(step, idx) in item.steps" :key="idx">{{ step }}</li>
          </ol>
          <p v-if="item.note" class="calc-item-note">{{ item.note }}</p>
        </article>
      </div>

      <!-- Verified Statute Basis -->
      <div v-if="result.legal_basis.length > 0" class="calc-laws-box">
        <div class="calc-laws-heading">
          <BookOpen :size="14" aria-hidden="true" />
          <span>对应法定依据</span>
        </div>
        <ul class="calc-laws-list">
          <li v-for="law in result.legal_basis" :key="law.ref" class="calc-law-item">
            <strong>《{{ law.law_name }}》{{ law.article_no }}</strong>
            <span>{{ law.summary }}</span>
          </li>
        </ul>
      </div>

      <!-- Additional Notes -->
      <ul v-if="result.notes.length > 0" class="calc-notes-list">
        <li v-for="(n, idx) in result.notes" :key="idx">{{ n }}</li>
      </ul>

      <!-- Legal Disclaimer -->
      <footer class="calc-disclaimer" role="note">
        {{ result.disclaimer }}
      </footer>
    </section>

    <p v-else-if="jurisdictionsNotice" class="calc-footnote" role="note">
      {{ jurisdictionsNotice }}
    </p>
  </div>
</template>

<style scoped>
.calculator-tool {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  box-sizing: border-box;
}

.tool-intro-header {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.tool-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.tool-title-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.tool-main-title {
  margin: 0;
  font-size: var(--text-xl);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
}

.calc-zero-ai-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: 11px;
  font-weight: var(--weight-medium);
  background: var(--color-success-soft);
  color: var(--color-success-text);
  border: 1px solid var(--color-success-border);
}

.tool-main-desc {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

.calc-tabs-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 4px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.calc-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 12px;
  border: 1px solid transparent;
  background: transparent;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard);
}

.calc-tab-btn:hover {
  color: var(--color-text);
  background: var(--color-surface-hover);
}

.calc-tab-btn.is-active {
  background: var(--color-surface);
  color: var(--color-primary);
  border-color: var(--color-primary-border);
  font-weight: var(--weight-semibold);
  box-shadow: var(--shadow-1);
}

.calc-form-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.calc-submode-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.calc-pill-btn {
  padding: 6px 12px;
  border-radius: var(--radius-full);
  border: 1px solid var(--color-border);
  background: var(--color-surface-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
}

.calc-pill-btn:hover {
  border-color: var(--color-border-strong);
  color: var(--color-text);
}

.calc-pill-btn.is-active {
  background: var(--color-primary-soft);
  border-color: var(--color-primary-border);
  color: var(--color-primary);
  font-weight: var(--weight-semibold);
}

.calc-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.calc-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.calc-sub-grid {
  padding-top: 8px;
  border-top: 1px dashed var(--color-divider);
}

.calc-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.calc-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
}

.calc-label.required::after {
  content: ' *';
  color: var(--color-danger);
}

.calc-input,
.calc-select {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm);
  font-family: inherit;
}

.calc-input:focus,
.calc-select:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.calc-checkbox-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  cursor: pointer;
  line-height: 1.5;
}

.calc-advanced-details {
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  background: var(--color-surface-subtle);
}

.calc-advanced-details > summary {
  cursor: pointer;
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-primary);
}

.calc-advanced-grid {
  margin-top: 12px;
}

.calc-meta-hint {
  margin: 0;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  color: var(--color-info-text);
  font-size: var(--text-xs);
  line-height: 1.5;
}

.calc-actions-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 4px;
}

.calc-error-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  color: var(--color-danger-text);
  font-size: var(--text-sm);
}

.calc-result-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  background: var(--color-surface);
  border: 1px solid var(--color-primary-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-1);
}

.calc-result-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--color-divider);
}

.calc-result-title-wrap {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.calc-result-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
}

.calc-total-callout {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.calc-total-label {
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.calc-total-amount {
  font-size: var(--text-2xl);
  font-weight: var(--weight-bold);
  color: var(--color-primary);
  font-variant-numeric: tabular-nums;
}

.calc-result-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.calc-items-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.calc-item-card {
  padding: 12px 14px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.calc-item-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.calc-item-label {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
}

.calc-item-amount {
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
  color: var(--color-primary);
  font-variant-numeric: tabular-nums;
}

.calc-item-formula {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-family: var(--font-mono);
}

.calc-steps-list {
  margin: 2px 0;
  padding-left: 18px;
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: 1.6;
}

.calc-item-note {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.5;
}

.calc-laws-box {
  padding: 12px 14px;
  background: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.calc-laws-heading {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-info-text);
}

.calc-laws-list {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--color-text);
  line-height: 1.55;
}

.calc-law-item strong {
  margin-right: 6px;
  color: var(--color-text-strong);
  font-family: var(--font-serif);
}

.calc-notes-list {
  margin: 0;
  padding: 10px 14px 10px 28px;
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  color: var(--color-warning-text);
  line-height: 1.55;
}

.calc-disclaimer,
.calc-footnote {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: 1.55;
  padding-top: 8px;
  border-top: 1px solid var(--color-divider);
}

.btn-spinner {
  animation: calc-spin 0.9s linear infinite;
}

@keyframes calc-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 720px) {
  .calc-grid-2,
  .calc-grid-3 {
    grid-template-columns: 1fr;
  }

  .calc-form-card,
  .calc-result-section {
    padding: 14px;
  }
}
</style>
