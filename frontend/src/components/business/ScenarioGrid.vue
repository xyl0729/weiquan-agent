<script setup lang="ts">
import { ref } from "vue";
import { ChevronDown, ChevronUp } from "lucide-vue-next";

export interface ScenarioItem {
  id: string;
  starterKey: string;
  title: string;
  example: string;
  isPopular?: boolean;
}

interface ScenarioGroup {
  category: string;
  items: ScenarioItem[];
}

const scenarioGroups: ScenarioGroup[] = [
  {
    category: "租房与装修",
    items: [
      {
        id: "deposit",
        starterKey: "deposit",
        title: "押金被扣不退",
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
        example: "商品有质量问题商家拒绝退货，说是特价商品不退不换。",
        isPopular: true,
      },
      {
        id: "counterfeit",
        starterKey: "counterfeit",
        title: "买到假货",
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

    <!-- Row-by-category semantic layout -->
    <div class="scenario-rows-container" :class="{ 'is-expanded': mobileExpanded }">
      <div
        v-for="group in scenarioGroups"
        :key="group.category"
        class="scenario-category-row"
      >
        <div class="category-name">{{ group.category }}</div>
        <div class="category-pills">
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            class="starter"
            :class="{ 'item-popular': item.isPopular, 'item-secondary': !item.isPopular }"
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
        <span>{{ mobileExpanded ? "收起部分情形" : "查看全部 9 项情形" }}</span>
        <ChevronUp v-if="mobileExpanded" :size="14" />
        <ChevronDown v-else :size="14" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.scenario-grid-wrap {
  margin-top: 28px;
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
  font-weight: var(--weight-medium);
  letter-spacing: 0.02em;
  margin-bottom: 14px;
  text-align: left;
}

.scenario-grid-hint {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-weight: var(--weight-regular);
}

.scenario-rows-container {
  display: flex;
  flex-direction: column;
  gap: 10px;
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

.starter {
  display: inline-flex;
  align-items: center;
  height: 30px;
  padding: 0 11px;
  background-color: var(--color-surface-sunken);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  color: var(--gray-700);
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

.starter:hover {
  background-color: var(--color-surface-hover);
  border-color: var(--color-border);
  color: var(--ink-950);
}

.starter:active {
  background-color: var(--ink-100);
}

.scenario-toggle-wrap {
  display: none;
  margin-top: var(--space-2);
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
  background-color: var(--ink-50);
  color: var(--ink-900);
}

.mobile-only {
  display: none;
}

@media (max-width: 768px) {
  .mobile-only {
    display: flex;
  }

  .category-name {
    text-align: left;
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

  .starter {
    height: 36px;
    padding: 0 var(--space-3);
    font-size: var(--text-sm);
  }

  /* When collapsed on mobile, show only popular items */
  .scenario-rows-container:not(.is-expanded) .item-secondary {
    display: none !important;
  }

  /* Hide category label if all items inside are secondary and collapsed */
  .scenario-rows-container:not(.is-expanded) .scenario-category-row:has(.category-pills:not(:has(.item-popular))) {
    display: none;
  }
}
</style>
