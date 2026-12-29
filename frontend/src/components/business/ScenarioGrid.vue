<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronDown, ChevronUp } from "lucide-vue-next";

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

const expanded = ref(false);

const emit = defineEmits<{
  (e: "select", item: ScenarioItem): void;
}>();
</script>

<template>
  <section class="scenario-grid-wrap" aria-label="常见咨询场景">
    <div class="scenario-shortcuts">
      <button v-for="item in popularCards" :key="item.id" type="button" class="starter item-popular"
        :data-starter="item.starterKey" @click="emit('select', item)">
        {{ item.title }}
      </button>
      <button type="button" class="scenario-toggle-btn" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? "收起" : "更多" }}
        <component :is="expanded ? ChevronUp : ChevronDown" :size="14" aria-hidden="true" />
      </button>
    </div>
    <div v-show="expanded" class="scenario-more">
      <div v-for="group in secondaryGroups" :key="group.category" class="scenario-category-row">
        <span>{{ group.category }}</span>
        <div>
          <button v-for="item in group.items" :key="item.id" type="button" class="starter item-secondary"
            :data-starter="item.starterKey" @click="emit('select', item)">{{ item.title }}</button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.scenario-grid-wrap { margin: 20px auto 0; width: 100%; }
.scenario-shortcuts, .scenario-category-row > div {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: center;
}
button {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 8px 13px;
  border-radius: 24px;
  background: transparent;
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
  cursor: pointer;
  font: 13px/1.4 var(--font-sans);
}
button:hover, button[aria-expanded=true] { background: var(--color-surface-hover); color: var(--color-text); }
.scenario-more { max-width: 520px; margin: 12px auto; }
.scenario-category-row { display: flex; align-items: baseline; font-size: 13px; }
.scenario-category-row span { flex: 0 0 6em; color: var(--color-text-tertiary); }
.scenario-category-row > div { justify-content: start; gap: 0; }
.item-secondary { border: none; padding-inline: 10px; }
@media (max-width: 640px) {
  button { padding: 8px 10px; min-height: 40px; }
}
</style>
