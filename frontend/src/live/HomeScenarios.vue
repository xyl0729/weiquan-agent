<script setup lang="ts">
import { ref } from 'vue';
defineProps<{ busy: boolean }>();
const emit = defineEmits<{ choose: [draft: string] }>(); const expanded = ref(false);
const groups = [
  { label: '租房与装修', items: [{ title: '押金被扣不退', popular: true }, { title: '装修延期、停工', popular: false }] },
  { label: '网购与消费', items: [{ title: '退货被拒', popular: true }, { title: '买到假货', popular: true }, { title: '预付卡商家关闭', popular: false }, { title: '自动续费扣款', popular: false }, { title: '培训退费难', popular: false }] },
  { label: '劳动与诉讼', items: [{ title: '公司拖欠加班费', popular: true }, { title: '小额诉讼怎么起诉', popular: false }] },
];
</script>
<template>
  <section class="live-scenarios" aria-label="选择咨询事项" :class="{ expanded }"><p class="live-muted">也可以先选一件事，再补充真实经过</p><div v-for="group in groups" :key="group.label" class="live-scenario-row"><h3>{{ group.label }}</h3><div><button v-for="item in group.items" :key="item.title" type="button" class="live-scenario" :class="{ 'live-secondary-scenario': !item.popular }" :disabled="busy" @click="emit('choose', `我想咨询${item.title}。\n事情经过：\n希望解决：`)">{{ item.title }}</button></div></div><button type="button" class="live-text-button live-more-scenarios" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起其他事项' : '展开其他事项' }}</button></section>
</template>
