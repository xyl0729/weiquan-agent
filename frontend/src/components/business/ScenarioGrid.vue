<script setup lang="ts">
import { computed, ref } from "vue";
import { ArrowUpRight, ChevronDown, ChevronUp } from "lucide-vue-next";

export interface ScenarioItem {
  id: string;
  starterKey: string;
  title: string;
  example: string;
  preview?: string;
  isPopular?: boolean;
}

interface ScenarioGroup {
  category: string;
  items: ScenarioItem[];
}

interface PopularScenarioCard extends ScenarioItem {
  category: string;
}

const scenarioGroups: ScenarioGroup[] = [
  {
    category: "租房与装修",
    items: [
      {
        id: "deposit",
        starterKey: "deposit",
        title: "押金被扣不退",
        preview: "退租后无正当理由扣留押金，梳理合同依据与催告步骤",
        example: "房东扣押金2000元不退，没说正当理由，合同没写可以扣。",
        isPopular: true,
      },
      {
        id: "renovation",
        starterKey: "renovation",
        title: "装修延期、停工",
        example: "装修公司延期两个月未完工，现场停工且拒绝按合同支付违约金。",
      },
    ],
  },
  {
    category: "网购与消费",
    items: [
      {
        id: "return",
        starterKey: "return",
        title: "退货被拒",
        preview: "质量问题商品被以特价为由拒退，核对三包与退货权",
        example: "商品有质量问题商家拒绝退货，说是特价商品不退不换。",
        isPopular: true,
      },
      {
        id: "counterfeit",
        starterKey: "counterfeit",
        title: "买到假货",
        preview: "网购疑似假冒商品遭拒赔，评估退一赔三适用条件",
        example: "网购名牌运动鞋经鉴定为假货，要求商家退一赔三但被拒绝。",
        isPopular: true,
      },
      {
        id: "prepaid",
        starterKey: "prepaid",
        title: "预付卡商家关闭",
        example: "健身房突然关门停业，卡里还有3000元未消费，负责人失联。",
      },
      {
        id: "autorenew",
        starterKey: "autorenew",
        title: "自动续费扣款",
        example: "App免费试用后未通知直接扣除一年会员年费298元，联系客服不给退。",
      },
      {
        id: "training",
        starterKey: "training",
        title: "培训退费难",
        example: "报名职业培训后授课质量严重不符，申请退费被扣70%违约金。",
      },
    ],
  },
  {
    category: "劳动与诉讼",
    items: [
      {
        id: "overtime",
        starterKey: "overtime",
        title: "公司拖欠加班费",
        preview: "拒绝结算加班报酬，梳理考勤工资证据与仲裁时效",
        example: "公司明确拒绝支付加班费8600元，有考勤记录和工资条，怎么维权？",
        isPopular: true,
      },
      {
        id: "smallclaim",
        starterKey: "smallclaim",
        title: "小额诉讼怎么起诉",
        example: "对方欠我 8000 元货款一直不还，想走小额诉讼，需要准备什么？",
      },
    ],
  },
];

const popularCards = computed<PopularScenarioCard[]>(() =>
  scenarioGroups.flatMap((group) =>
    group.items
      .filter((item) => item.isPopular)
      .map((item) => ({ ...item, category: group.category }))
  )
);

const secondaryGroups = computed<ScenarioGroup[]>(() =>
  scenarioGroups
    .map((group) => ({
      category: group.category,
      items: group.items.filter((item) => !item.isPopular),
    }))
    .filter((group) => group.items.length > 0)
);

const mobileExpanded = ref(false);

const emit = defineEmits<{
  (e: "select", item: ScenarioItem): void;
}>();
</script>

<template>
  <div class="scenario-grid-wrap">
    <div class="scenario-grid-caption">
      <span>常见咨询场景</span>
      <span class="scenario-grid-hint">点选后可修改，确认后再发送；也可以直接问其他事情。</span>
    </div>

    <!-- Popular Scenarios: Compact 2x2 Prompt Cards -->
    <div class="scenario-prompt-grid">
      <button
        v-for="item in popularCards"
        :key="item.id"
        type="button"
        class="starter prompt-card item-popular"
        :data-starter="item.starterKey"
        :aria-label="item.title"
        @click="emit('select', item)"
      >
        <div class="prompt-card-top" aria-hidden="true">
          <span class="prompt-card-category">{{ item.category }}</span>
          <ArrowUpRight :size="14" class="prompt-card-arrow" aria-hidden="true" />
        </div>
        <span class="prompt-card-title">{{ item.title }}</span>
        <span class="prompt-card-preview" aria-hidden="true">{{ item.preview || item.example }}</span>
      </button>
    </div>

    <!-- Secondary Scenarios: Compact Category Chips -->
    <div class="scenario-rows-container" :class="{ 'is-expanded': mobileExpanded }">
      <div
        v-for="group in secondaryGroups"
        :key="group.category"
        class="scenario-category-row"
      >
        <div class="category-name">{{ group.category }}</div>
        <div class="category-pills">
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            class="starter item-secondary"
            :data-starter="item.starterKey"
            @click="emit('select', item)"
          >
            {{ item.title }}
          </button>
        </div>
      </div>
    </div>

    <!-- Mobile expand / collapse toggle -->
    <div class="scenario-toggle-wrap mobile-only">
      <button
        type="button"
        class="scenario-toggle-btn"
        :aria-expanded="mobileExpanded"
        @click="mobileExpanded = !mobileExpanded"
      >
        <span>{{ mobileExpanded ? "收起更多情形" : "查看全部 9 项情形" }}</span>
        <ChevronUp v-if="mobileExpanded" :size="14" aria-hidden="true" />
        <ChevronDown v-else :size="14" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.scenario-grid-wrap {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px solid var(--color-divider);
  width: 100%;
}

.scenario-grid-caption {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.02em;
  margin-bottom: 12px;
  text-align: left;
}

.scenario-grid-hint {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-weight: var(--weight-regular);
}

/* 2x2 Prompt Cards for Popular Scenarios */
.scenario-prompt-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}

.prompt-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  height: auto;
  padding: 12px 14px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  color: var(--color-text);
  text-align: left;
  cursor: pointer;
  white-space: normal;
  transition: transform var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard),
              background-color var(--duration-fast) var(--ease-standard),
              box-shadow var(--duration-fast) var(--ease-standard);
}

.prompt-card:hover {
  transform: translateY(-1px);
  border-color: var(--color-primary-border);
  background-color: var(--color-primary-soft);
  box-shadow: var(--shadow-1);
}

.prompt-card:active {
  transform: translateY(0);
}

.prompt-card-top {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.prompt-card-category {
  font-size: 11px;
  font-weight: var(--weight-medium);
  color: var(--color-primary);
}

.prompt-card-arrow {
  color: var(--color-text-disabled);
  flex-shrink: 0;
  transition: color var(--duration-fast) var(--ease-standard),
              transform var(--duration-fast) var(--ease-standard);
}

.prompt-card:hover .prompt-card-arrow {
  color: var(--color-primary);
  transform: translate(1px, -1px);
}

.prompt-card-title {
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  color: var(--color-text-strong);
  line-height: var(--leading-tight);
}

.prompt-card-preview {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
  width: 100%;
}

/* Secondary Scenario Chips */
.scenario-rows-container {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.scenario-category-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
}

.category-name {
  width: 68px;
  flex-shrink: 0;
  font-size: var(--text-xs);
  font-weight: var(--weight-regular);
  color: var(--color-text-tertiary);
  white-space: nowrap;
  text-align: left;
}

.category-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  flex: 1;
}

.starter.item-secondary {
  display: inline-flex;
  align-items: center;
  height: 30px;
  padding: 0 11px;
  background-color: var(--color-surface-sunken);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  color: var(--color-text-regular);
  font-size: var(--text-sm);
  font-weight: var(--weight-regular);
  text-align: left;
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard),
              border-color var(--duration-fast) var(--ease-standard);
  user-select: none;
  white-space: nowrap;
}

.starter.item-secondary:hover {
  background-color: var(--color-primary-soft);
  border-color: var(--color-primary-border);
  color: var(--color-primary);
}

.starter.item-secondary:active {
  background-color: var(--color-primary-light);
}

.scenario-toggle-wrap {
  display: none;
  margin-top: var(--space-3);
  justify-content: center;
}

.scenario-toggle-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 32px;
  padding: 0 var(--space-3);
  background: transparent;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.scenario-toggle-btn:hover {
  background-color: var(--color-surface-hover);
  color: var(--color-text);
}

.mobile-only {
  display: none;
}

@media (max-width: 768px) {
  .mobile-only {
    display: flex;
  }

  .scenario-prompt-grid {
    grid-template-columns: 1fr;
    gap: 8px;
  }

  .scenario-category-row {
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
  }

  .category-name {
    width: auto;
    font-size: var(--text-xs);
  }

  /* When collapsed on mobile, hide secondary chip rows */
  .scenario-rows-container:not(.is-expanded) {
    display: none;
  }
}

@media (max-width: 768px), (hover: none) and (pointer: coarse) {
  .starter.item-secondary {
    min-height: 40px;
    height: auto;
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
  }

  .scenario-toggle-btn {
    min-height: 40px;
  }
}
</style>
