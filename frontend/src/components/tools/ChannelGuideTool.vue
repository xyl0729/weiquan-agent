<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import {
  DISPUTE_TYPE_OPTIONS,
  routeOfficialChannels,
  fetchObjections,
  formatPlatformFieldsAsText,
  type ChannelRouteResponse,
  type DisputeType,
  type ObjectionCategory,
  type ObjectionItem,
  type ObjectionTier,
} from '@/api/channels';
import {
  getCalculatorJurisdictions,
  type CalculatorJurisdictionItem,
} from '@/api/calculators';
import { copyTextToClipboard } from '@/api/tools';
import {
  buildPleadingDocxSpec,
  buildStructuredTableDocxBlob,
  generateSafeDocxFilename,
} from '@/utils/documentDocx';
import { downloadBlob } from '@/utils/download';
import {
  Compass,
  ShieldAlert,
  Search,
  Copy,
  Check,
  Download,
  AlertCircle,
  Loader2,
  Building2,
  FileText,
  Scale,
  BookOpen,
  AlertTriangle,
} from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    generation: number;
    identity: string;
    userId?: string | null;
  }>(),
  {
    userId: null,
  }
);

const emit = defineEmits<{
  'login-request': [];
}>();

type GuideMode = 'channels' | 'objections';
const activeMode = ref<GuideMode>('channels');

// --- Jurisdictions for channel routing ---
const jurisdictions = ref<CalculatorJurisdictionItem[]>([]);
const jurisdictionsLoading = ref(false);

// --- Part 1: Official Channels, 12315 Form & Elements Pleading ---
const routeForm = reactive({
  dispute_type: 'deposit_deduction' as DisputeType,
  amount_yuan: '',
  jurisdiction: '',
  claimant_name: '',
  respondent_name: '',
  facts_summary: '',
  claims_summary: '',
});

const routeBusy = ref(false);
const routeError = ref('');
const routeResult = ref<ChannelRouteResponse | null>(null);
const docxStatus = ref('');

// --- Part 2: Opponent Objection Rebuttal Matrix ---
const objectionCategory = ref('all');
const objectionQuery = ref('');
const objectionCategories = ref<ObjectionCategory[]>([{ id: 'all', label: '全部场景' }]);
const objectionItems = ref<ObjectionItem[]>([]);
const objectionsBusy = ref(false);
const objectionsError = ref('');
const selectedTiers = reactive<Record<string, ObjectionTier>>({});

// --- Clipboard feedback ---
const copiedKey = ref<string | null>(null);
let copyTimer: ReturnType<typeof setTimeout> | null = null;
let activeRouteController: AbortController | null = null;
let activeObjController: AbortController | null = null;

const TIER_OPTIONS: ReadonlyArray<{ id: ObjectionTier; label: string }> = [
  { id: 'mild', label: '温和留痕版' },
  { id: 'firm', label: '法条施压版' },
  { id: 'ultimatum', label: '最后通牒版' },
];

const pleadingButtonLabel = computed(() => {
  const docType = routeResult.value?.pleading_template?.doc_type;
  if (docType === 'labor_arbitration') {
    return '下载要素式劳动仲裁申请书 (.docx)';
  }
  return '下载要素式民事起诉状 (.docx)';
});

function getTier(id: string): ObjectionTier {
  return selectedTiers[id] || 'firm';
}

function setTier(id: string, tier: ObjectionTier) {
  selectedTiers[id] = tier;
}

async function copyField(text: string, key: string) {
  if (!text) return;
  const ok = await copyTextToClipboard(text);
  if (ok) {
    copiedKey.value = key;
    if (copyTimer !== null) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = null;
      copyTimer = null;
    }, 2000);
  }
}

async function loadJurisdictions() {
  jurisdictionsLoading.value = true;
  try {
    const res = await getCalculatorJurisdictions();
    jurisdictions.value = res.items;
  } catch {
    jurisdictions.value = [];
  } finally {
    jurisdictionsLoading.value = false;
  }
}

async function submitChannelRoute() {
  routeError.value = '';
  docxStatus.value = '';
  if (activeRouteController) {
    activeRouteController.abort();
    activeRouteController = null;
  }
  const controller = new AbortController();
  activeRouteController = controller;
  routeBusy.value = true;

  try {
    const rawAmount = routeForm.amount_yuan.trim();
    const parsedAmount = rawAmount ? Number(rawAmount) : null;
    if (rawAmount && (!Number.isFinite(parsedAmount) || (parsedAmount as number) < 0)) {
      routeError.value = '争议金额须为非负数字。';
      return;
    }

    const res = await routeOfficialChannels(
      {
        dispute_type: routeForm.dispute_type,
        amount_yuan: parsedAmount,
        jurisdiction: routeForm.jurisdiction || null,
        claimant_name: routeForm.claimant_name,
        respondent_name: routeForm.respondent_name,
        facts_summary: routeForm.facts_summary,
        claims_summary: routeForm.claims_summary,
      },
      controller.signal
    );
    if (!controller.signal.aborted) {
      routeResult.value = res;
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) return;
    if (err?.status === 401) {
      emit('login-request');
    }
    routeError.value = err?.userMessage || err?.message || '获取官方维权渠道失败，请稍后重试。';
  } finally {
    if (activeRouteController === controller) {
      routeBusy.value = false;
      activeRouteController = null;
    }
  }
}

function downloadPleadingDocx() {
  if (!routeResult.value?.pleading_template) return;
  routeError.value = '';
  docxStatus.value = '';
  try {
    const tpl = routeResult.value.pleading_template;
    const spec = buildPleadingDocxSpec({
      title: tpl.title,
      subtitle: tpl.subtitle,
      sections: tpl.sections.map((s) => ({
        heading: s.heading || s.title || '',
        rows: s.rows.map((r) => ({
          label: r.label,
          value: r.value,
          hint: r.hint,
        })),
      })),
      disclaimer: tpl.disclaimer,
    });
    const blob = buildStructuredTableDocxBlob(spec);
    const prefix = tpl.doc_type === 'labor_arbitration' ? 'labor-arbitration-elements' : 'civil-complaint-elements';
    const filename = generateSafeDocxFilename(prefix);
    downloadBlob(blob, filename);
    docxStatus.value = `已生成要素式 Word 文档（${filename}），请核对带【待填写】栏目后签名提交。`;
  } catch (err: any) {
    routeError.value = err?.message || '生成要素式 Word 文档失败，请稍后重试。';
  }
}

async function loadObjections() {
  objectionsError.value = '';
  if (activeObjController) {
    activeObjController.abort();
    activeObjController = null;
  }
  const controller = new AbortController();
  activeObjController = controller;
  objectionsBusy.value = true;

  try {
    const res = await fetchObjections(
      {
        category: objectionCategory.value,
        q: objectionQuery.value,
      },
      controller.signal
    );
    if (!controller.signal.aborted) {
      if (res.categories.length > 0) {
        objectionCategories.value = res.categories;
      }
      objectionItems.value = res.items;
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || controller.signal.aborted) return;
    objectionsError.value = err?.userMessage || err?.message || '加载推诿话术反制库失败，请稍后重试。';
  } finally {
    if (activeObjController === controller) {
      objectionsBusy.value = false;
      activeObjController = null;
    }
  }
}

function selectObjectionCategory(catId: string) {
  objectionCategory.value = catId;
  void loadObjections();
}

function switchMode(mode: GuideMode) {
  activeMode.value = mode;
  if (mode === 'objections' && objectionItems.value.length === 0 && !objectionsBusy.value) {
    void loadObjections();
  }
}

function reset() {
  routeResult.value = null;
  routeError.value = '';
  docxStatus.value = '';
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
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
  activeRouteController?.abort();
  activeObjController?.abort();
});

defineExpose({
  isDirty,
  reset,
  activeMode,
  routeResult,
  objectionItems,
  submitChannelRoute,
  loadObjections,
});
</script>

<template>
  <div class="channel-guide-tool" role="region" aria-label="维权渠道与反制话术工作区">
    <header class="tool-intro-header">
      <div class="tool-title-row">
        <Compass :size="20" class="tool-title-icon" aria-hidden="true" />
        <h2 class="tool-main-title">官方维权渠道、要素式起诉状与推诿反制</h2>
        <span class="guide-zero-ai-badge">确定性规则 · 零 AI 额度消耗</span>
      </div>
      <p class="tool-main-desc">
        按纠纷类型匹配官方升级阶梯（12315 / 12345 / 劳动监察 / 仲裁 / 小额诉讼）、逐项复制举报填报字段、一键导出最高法要素式 Word 起诉状/仲裁申请书，并可检索对方常见推诿话术的三档反制回复。
      </p>
    </header>

    <!-- Mode Switcher -->
    <nav class="guide-mode-tabs" role="tablist" aria-label="维权工具模式">
      <button
        type="button"
        role="tab"
        class="guide-mode-btn"
        :class="{ 'is-active': activeMode === 'channels' }"
        :aria-selected="activeMode === 'channels'"
        @click="switchMode('channels')"
      >
        <Compass :size="14" aria-hidden="true" />
        <span>官方渠道 · 12315填报 · 要素式起诉状</span>
      </button>
      <button
        type="button"
        role="tab"
        class="guide-mode-btn"
        :class="{ 'is-active': activeMode === 'objections' }"
        :aria-selected="activeMode === 'objections'"
        @click="switchMode('objections')"
      >
        <ShieldAlert :size="14" aria-hidden="true" />
        <span>对方推诿话术反制卡</span>
      </button>
    </nav>

    <!-- Panel 1: Official Channels + 12315 Form + Elements Pleading -->
    <section v-if="activeMode === 'channels'" class="guide-panel" aria-label="官方维权渠道路由与填报">
      <form class="guide-form-card" @submit.prevent="submitChannelRoute">
        <div class="guide-grid-3">
          <div class="guide-field">
            <label for="ch-dispute-type" class="guide-label required">纠纷类型</label>
            <select id="ch-dispute-type" v-model="routeForm.dispute_type" class="guide-select">
              <option v-for="opt in DISPUTE_TYPE_OPTIONS" :key="opt.value" :value="opt.value">
                [{{ opt.group }}] {{ opt.label }}
              </option>
            </select>
          </div>
          <div class="guide-field">
            <label for="ch-jurisdiction" class="guide-label">所在省市（自动核对小额门槛）</label>
            <select
              id="ch-jurisdiction"
              v-model="routeForm.jurisdiction"
              class="guide-select"
              :disabled="jurisdictionsLoading"
            >
              <option value="">全国通用标准</option>
              <option v-for="j in jurisdictions" :key="j.code" :value="j.code">
                {{ j.name }}
              </option>
            </select>
          </div>
          <div class="guide-field">
            <label for="ch-amount" class="guide-label">争议金额（元，可选）</label>
            <input
              id="ch-amount"
              v-model="routeForm.amount_yuan"
              type="number"
              min="0"
              step="0.01"
              class="guide-input"
              placeholder="如：5000"
            />
          </div>
        </div>

        <div class="guide-grid-2">
          <div class="guide-field">
            <label for="ch-claimant" class="guide-label">您的姓名 / 维权人（可选，自动填入表单与起诉状）</label>
            <input
              id="ch-claimant"
              v-model="routeForm.claimant_name"
              type="text"
              maxlength="80"
              class="guide-input"
              placeholder="如：张三"
            />
          </div>
          <div class="guide-field">
            <label for="ch-respondent" class="guide-label">被投诉 / 被告企业或个人名称（可选）</label>
            <input
              id="ch-respondent"
              v-model="routeForm.respondent_name"
              type="text"
              maxlength="120"
              class="guide-input"
              placeholder="建议填写营业执照全称，如：某某科技有限公司"
            />
          </div>
        </div>

        <div class="guide-grid-2">
          <div class="guide-field">
            <label for="ch-facts" class="guide-label">简要事实经过（可选）</label>
            <textarea
              id="ch-facts"
              v-model="routeForm.facts_summary"
              rows="2"
              maxlength="1500"
              class="guide-textarea"
              placeholder="时间、地点、付款/履约经过与对方拒绝处理的事实…"
            ></textarea>
          </div>
          <div class="guide-field">
            <label for="ch-claims" class="guide-label">核心维权诉求（可选）</label>
            <textarea
              id="ch-claims"
              v-model="routeForm.claims_summary"
              rows="2"
              maxlength="800"
              class="guide-textarea"
              placeholder="如：退还押金3000元并支付逾期利息…"
            ></textarea>
          </div>
        </div>

        <div class="guide-form-actions">
          <button type="submit" class="live-button live-primary" :disabled="routeBusy">
            <Loader2 v-if="routeBusy" :size="14" class="btn-spinner" aria-hidden="true" />
            <Compass v-else :size="14" aria-hidden="true" />
            <span>{{ routeBusy ? '正在生成维权路线…' : '生成维权渠道、填报清单与起诉状' }}</span>
          </button>
        </div>
      </form>

      <div v-if="routeError" class="guide-error-banner" role="alert">
        <AlertCircle :size="15" aria-hidden="true" />
        <span>{{ routeError }}</span>
      </div>

      <div v-if="docxStatus" class="guide-success-banner" role="status">
        <Check :size="15" aria-hidden="true" />
        <span>{{ docxStatus }}</span>
      </div>

      <div v-if="routeResult" class="guide-results-stack">
        <!-- Result Overview + One-Click Pleading DOCX Download -->
        <section class="guide-result-hero">
          <div class="hero-left">
            <h3 class="hero-title">{{ routeResult.dispute_label }}</h3>
            <p class="hero-meta">
              <span>适用地区：{{ routeResult.jurisdiction_label || '全国通用' }}</span>
              <span v-if="typeof routeResult.small_claim_threshold_yuan === 'number'">
                · 当地小额诉讼 50% 参考门槛：约 {{ Math.round(routeResult.small_claim_threshold_yuan).toLocaleString('zh-CN') }} 元
              </span>
            </p>
          </div>
          <button
            type="button"
            class="live-button live-primary download-pleading-docx-btn"
            @click="downloadPleadingDocx"
          >
            <Download :size="14" aria-hidden="true" />
            <span>{{ pleadingButtonLabel }}</span>
          </button>
        </section>

        <!-- 1. Ranked Escalation Ladder -->
        <section class="guide-card" aria-label="官方维权升级阶梯">
          <div class="guide-card-head">
            <Scale :size="16" aria-hidden="true" />
            <h4>官方维权升级阶梯（按推荐先后顺序）</h4>
          </div>
          <ol class="ladder-list">
            <li v-for="step in routeResult.escalation_ladder" :key="step.step" class="ladder-item">
              <div class="ladder-step-head">
                <span class="ladder-step-badge">第 {{ step.step }} 步</span>
                <strong class="ladder-step-name">{{ step.name }}</strong>
                <span class="ladder-channel-pill">{{ step.channel }}</span>
              </div>
              <p v-if="step.hotline_or_portal" class="ladder-portal">
                <strong>入口 / 热线：</strong>{{ step.hotline_or_portal }}
              </p>
              <p v-if="step.when_to_use" class="ladder-desc">{{ step.when_to_use }}</p>
              <div v-if="step.materials_needed.length > 0" class="ladder-materials">
                <span class="ladder-sub-label">所需材料：</span>
                <span v-for="(mat, mIdx) in step.materials_needed" :key="mIdx" class="material-chip">{{ mat }}</span>
              </div>
              <p v-if="step.time_limit_hint" class="ladder-time-hint">
                时限参考：{{ step.time_limit_hint }}
              </p>
            </li>
          </ol>
        </section>

        <!-- 2. Entity Lookup Guide -->
        <section v-if="routeResult.entity_lookup_guide.length > 0" class="guide-card" aria-label="对方主体信息核查指引">
          <div class="guide-card-head">
            <Building2 :size="16" aria-hidden="true" />
            <h4>被投诉 / 被告主体信息查证指引</h4>
          </div>
          <ol class="lookup-guide-list">
            <li v-for="(tip, idx) in routeResult.entity_lookup_guide" :key="idx">{{ tip }}</li>
          </ol>
        </section>

        <!-- 3. Copyable Complaint Form Fields (12315 / 12345 / 劳动监察) -->
        <section
          v-for="(platform, pIdx) in routeResult.complaint_form_fields"
          :key="pIdx"
          class="guide-card"
          :aria-label="`${platform.platform} 逐项填报表单`"
        >
          <div class="guide-card-head guide-card-head-between">
            <div class="guide-card-head-left">
              <FileText :size="16" aria-hidden="true" />
              <h4>{{ platform.platform }} — 逐项填报参考</h4>
            </div>
            <button
              type="button"
              class="live-button live-button-xs"
              @click="copyField(formatPlatformFieldsAsText(platform), `plat-${pIdx}`)"
            >
              <Check v-if="copiedKey === `plat-${pIdx}`" :size="12" aria-hidden="true" />
              <Copy v-else :size="12" aria-hidden="true" />
              <span>{{ copiedKey === `plat-${pIdx}` ? '已复制整表' : '复制整表' }}</span>
            </button>
          </div>

          <div class="form-fields-list">
            <div v-for="(field, fIdx) in platform.fields" :key="fIdx" class="form-field-row">
              <div class="form-field-main">
                <div class="form-field-top">
                  <strong class="form-field-label">{{ field.label }}</strong>
                  <button
                    type="button"
                    class="live-button live-button-xs"
                    :disabled="!field.value"
                    @click="copyField(field.value, `fld-${pIdx}-${fIdx}`)"
                  >
                    <Check v-if="copiedKey === `fld-${pIdx}-${fIdx}`" :size="12" aria-hidden="true" />
                    <Copy v-else :size="12" aria-hidden="true" />
                    <span>{{ copiedKey === `fld-${pIdx}-${fIdx}` ? '已复制' : '复制' }}</span>
                  </button>
                </div>
                <p class="form-field-value">{{ field.value || '【待结合您的凭证补充填写】' }}</p>
                <p v-if="field.hint" class="form-field-hint">{{ field.hint }}</p>
              </div>
            </div>
          </div>
        </section>

        <!-- 4. Elements-style Pleading Preview Summary -->
        <section class="guide-card" aria-label="要素式起诉状或仲裁申请书预览">
          <div class="guide-card-head guide-card-head-between">
            <div class="guide-card-head-left">
              <Scale :size="16" aria-hidden="true" />
              <h4>{{ routeResult.pleading_template.title }}（表格结构预览）</h4>
            </div>
            <button
              type="button"
              class="live-button live-button-sm live-primary"
              @click="downloadPleadingDocx"
            >
              <Download :size="13" aria-hidden="true" />
              <span>导出 Word (.docx)</span>
            </button>
          </div>
          <p v-if="routeResult.pleading_template.subtitle" class="pleading-subtitle">
            {{ routeResult.pleading_template.subtitle }}
          </p>
          <div class="pleading-sections-preview">
            <div
              v-for="(sec, sIdx) in routeResult.pleading_template.sections"
              :key="sIdx"
              class="pleading-sec-block"
            >
              <h5 class="pleading-sec-heading">{{ sec.heading || sec.title }}</h5>
              <table class="pleading-table">
                <tbody>
                  <tr v-for="(row, rIdx) in sec.rows" :key="rIdx">
                    <th scope="row" class="pleading-key-cell">{{ row.label }}</th>
                    <td class="pleading-val-cell">{{ row.value || '【待填写】' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <!-- 5. Verified Citations -->
        <section v-if="routeResult.citations.length > 0" class="guide-laws-box">
          <div class="guide-laws-heading">
            <BookOpen :size="14" aria-hidden="true" />
            <span>对应法律依据</span>
          </div>
          <ul class="guide-laws-list">
            <li v-for="(c, idx) in routeResult.citations" :key="idx">
              <strong>{{ c.ref }}</strong>
              <span>{{ c.summary }}</span>
            </li>
          </ul>
        </section>
      </div>
    </section>

    <!-- Panel 2: Opponent Objection Rebuttal Matrix -->
    <section v-else class="guide-panel" aria-label="对方常见推诿话术反制卡">
      <div class="objections-toolbar">
        <div class="objections-search-wrap">
          <Search :size="14" class="search-icon" aria-hidden="true" />
          <input
            v-model="objectionQuery"
            type="search"
            class="objections-search-input"
            placeholder="搜索对方原话或关键词（如：概不退款、自愿离职、过保、口头承诺）…"
            aria-label="搜索推诿话术"
            @keyup.enter="loadObjections"
          />
          <button type="button" class="live-button live-button-xs" :disabled="objectionsBusy" @click="loadObjections">
            检索
          </button>
        </div>

        <nav class="objections-cat-pills" aria-label="话术场景分类">
          <button
            v-for="cat in objectionCategories"
            :key="cat.id"
            type="button"
            class="cat-pill-btn"
            :class="{ 'is-active': objectionCategory === cat.id }"
            @click="selectObjectionCategory(cat.id)"
          >
            {{ cat.label }}
          </button>
        </nav>
      </div>

      <div v-if="objectionsError" class="guide-error-banner" role="alert">
        <AlertCircle :size="15" aria-hidden="true" />
        <span>{{ objectionsError }}</span>
      </div>

      <div v-if="objectionsBusy" class="guide-loading-box" role="status">
        <Loader2 :size="20" class="btn-spinner" aria-hidden="true" />
        <span>正在加载对方推诿话术反制卡…</span>
      </div>

      <div v-else-if="objectionItems.length === 0" class="guide-empty-box" role="status">
        <p>未找到匹配的推诿话术，请更换关键词或切换“全部场景”。</p>
      </div>

      <div v-else class="objections-cards-list">
        <article v-for="item in objectionItems" :key="item.id" class="objection-card">
          <header class="objection-card-head">
            <span class="objection-cat-badge">{{ item.category_label || item.category }}</span>
            <h3 class="objection-quote">对方常见说法：“{{ item.objection_quote }}”</h3>
          </header>

          <div class="objection-analysis-grid">
            <div class="objection-flaw-box">
              <strong class="analysis-label">法律漏洞拆解</strong>
              <p class="analysis-text">{{ item.legal_flaw }}</p>
            </div>
            <div class="objection-trap-box">
              <strong class="analysis-label trap-label">
                <AlertTriangle :size="13" aria-hidden="true" />
                <span>避坑警示</span>
              </strong>
              <p class="analysis-text">{{ item.trap_warning }}</p>
            </div>
          </div>

          <!-- 3-Tier Script Switcher -->
          <div class="objection-script-box">
            <div class="script-toolbar">
              <div class="tier-pills" role="tablist" :aria-label="`${item.id} 话术档位`">
                <button
                  v-for="tier in TIER_OPTIONS"
                  :key="tier.id"
                  type="button"
                  role="tab"
                  class="tier-pill-btn"
                  :class="{ 'is-active': getTier(item.id) === tier.id }"
                  :aria-selected="getTier(item.id) === tier.id"
                  @click="setTier(item.id, tier.id)"
                >
                  {{ tier.label }}
                </button>
              </div>
              <button
                type="button"
                class="live-button live-button-xs"
                @click="copyField(item.scripts[getTier(item.id)], `obj-${item.id}-${getTier(item.id)}`)"
              >
                <Check v-if="copiedKey === `obj-${item.id}-${getTier(item.id)}`" :size="12" aria-hidden="true" />
                <Copy v-else :size="12" aria-hidden="true" />
                <span>{{ copiedKey === `obj-${item.id}-${getTier(item.id)}` ? '已复制话术' : '复制本档话术' }}</span>
              </button>
            </div>

            <p class="script-body-text">{{ item.scripts[getTier(item.id)] }}</p>

            <div v-if="item.citations.length > 0" class="objection-citations-row">
              <BookOpen :size="12" aria-hidden="true" />
              <span v-for="(refText, cIdx) in item.citations" :key="cIdx" class="citation-pill">{{ refText }}</span>
            </div>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.channel-guide-tool {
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

.guide-zero-ai-badge {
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

.guide-mode-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 4px;
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.guide-mode-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border: 1px solid transparent;
  background: transparent;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
}

.guide-mode-btn:hover {
  color: var(--color-text);
  background: var(--color-surface-hover);
}

.guide-mode-btn.is-active {
  background: var(--color-surface);
  color: var(--color-primary);
  border-color: var(--color-primary-border);
  font-weight: var(--weight-semibold);
  box-shadow: var(--shadow-1);
}

.guide-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.guide-form-card,
.guide-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 18px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.guide-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.guide-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.guide-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.guide-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  color: var(--color-text-secondary);
}

.guide-label.required::after {
  content: ' *';
  color: var(--color-danger);
}

.guide-input,
.guide-select,
.guide-textarea {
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

.guide-input:focus,
.guide-select:focus,
.guide-textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.guide-form-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.guide-error-banner {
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

.guide-success-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  background: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
  font-size: var(--text-sm);
}

.guide-results-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.guide-result-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 14px 18px;
  background: var(--color-primary-soft);
  border: 1px solid var(--color-primary-border);
  border-radius: var(--radius-md);
}

.hero-left {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.hero-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
}

.hero-meta {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.guide-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--color-primary);
}

.guide-card-head h4 {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
}

.guide-card-head-between {
  justify-content: space-between;
  flex-wrap: wrap;
}

.guide-card-head-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ladder-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ladder-item {
  padding: 12px 14px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-left: 3px solid var(--color-primary);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ladder-step-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.ladder-step-badge {
  display: inline-flex;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--color-primary);
  color: var(--color-primary-text);
  font-size: 11px;
  font-weight: var(--weight-semibold);
}

.ladder-step-name {
  font-size: var(--text-base);
  color: var(--color-text-strong);
}

.ladder-channel-pill {
  padding: 2px 8px;
  border-radius: var(--radius-xs);
  background: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  font-size: 11px;
  color: var(--color-text-secondary);
}

.ladder-portal,
.ladder-desc,
.ladder-time-hint {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: 1.55;
}

.ladder-time-hint {
  font-size: var(--text-xs);
  color: var(--color-warning-text);
}

.ladder-materials {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
}

.ladder-sub-label {
  color: var(--color-text-secondary);
  font-weight: var(--weight-medium);
}

.material-chip {
  padding: 2px 8px;
  border-radius: var(--radius-xs);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text);
}

.lookup-guide-list {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: 1.55;
}

.form-fields-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.form-field-row {
  padding: 10px 12px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
}

.form-field-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.form-field-label {
  font-size: var(--text-xs);
  color: var(--color-primary);
}

.form-field-value {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text);
  white-space: pre-wrap;
  line-height: 1.55;
}

.form-field-hint {
  margin: 4px 0 0;
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
}

.pleading-subtitle {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
}

.pleading-sections-preview {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.pleading-sec-heading {
  margin: 0 0 6px;
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
  color: var(--color-primary);
}

.pleading-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-xs);
}

.pleading-key-cell,
.pleading-val-cell {
  border: 1px solid var(--color-border);
  padding: 7px 10px;
  text-align: left;
  vertical-align: top;
  line-height: 1.5;
}

.pleading-key-cell {
  width: 28%;
  background: var(--color-surface-sunken);
  color: var(--color-text-strong);
  font-weight: var(--weight-medium);
}

.pleading-val-cell {
  color: var(--color-text);
  white-space: pre-wrap;
}

.guide-laws-box {
  padding: 12px 14px;
  background: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.guide-laws-heading {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-info-text);
}

.guide-laws-list {
  margin: 0;
  padding-left: 16px;
  font-size: var(--text-xs);
  color: var(--color-text);
  line-height: 1.55;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.guide-laws-list strong {
  margin-right: 6px;
  font-family: var(--font-serif);
  color: var(--color-text-strong);
}

/* Objections Panel */
.objections-toolbar {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.objections-search-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  transition: border-color var(--duration-fast) var(--ease-standard),
              box-shadow var(--duration-fast) var(--ease-standard);
}

.objections-search-wrap:focus-within {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.objections-search-wrap:has(.objections-search-input:focus-visible) {
  box-shadow: var(--focus-ring);
}

.search-icon {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
}

.objections-search-input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  outline: none;
  font-size: var(--text-sm);
  color: var(--color-text);
}

.objections-search-input:focus-visible {
  outline: none;
  box-shadow: none;
}

.objections-cat-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cat-pill-btn {
  padding: 4px 11px;
  border-radius: var(--radius-full);
  border: 1px solid var(--color-border);
  background: transparent;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  cursor: pointer;
}

.cat-pill-btn:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.cat-pill-btn.is-active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
  font-weight: var(--weight-medium);
}

.guide-loading-box,
.guide-empty-box {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 32px 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.objections-cards-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.objection-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 18px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.objection-card-head {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.objection-cat-badge {
  align-self: flex-start;
  padding: 2px 8px;
  border-radius: var(--radius-xs);
  background: var(--color-primary-soft);
  color: var(--color-primary);
  border: 1px solid var(--color-primary-border);
  font-size: 11px;
  font-weight: var(--weight-semibold);
}

.objection-quote {
  margin: 0;
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
  line-height: 1.45;
}

.objection-analysis-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.objection-flaw-box,
.objection-trap-box {
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.objection-flaw-box {
  background: var(--color-info-soft);
  border: 1px solid var(--color-info-border);
}

.objection-trap-box {
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
}

.analysis-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-info-text);
}

.trap-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-warning-text);
}

.analysis-text {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text);
  line-height: 1.55;
}

.objection-script-box {
  padding: 12px 14px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.script-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.tier-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.tier-pill-btn {
  padding: 4px 10px;
  border-radius: var(--radius-full);
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  cursor: pointer;
}

.tier-pill-btn.is-active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
}

.script-body-text {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text);
  line-height: 1.65;
  white-space: pre-wrap;
}

.objection-citations-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--color-text-tertiary);
  font-size: 11px;
}

.citation-pill {
  padding: 2px 7px;
  border-radius: var(--radius-xs);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
  font-family: var(--font-serif);
}

.btn-spinner {
  animation: guide-spin 0.9s linear infinite;
}

@keyframes guide-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 720px) {
  .guide-grid-2,
  .guide-grid-3,
  .objection-analysis-grid {
    grid-template-columns: 1fr;
  }

  .guide-form-card,
  .guide-card,
  .objection-card {
    padding: 14px;
  }
}
</style>
