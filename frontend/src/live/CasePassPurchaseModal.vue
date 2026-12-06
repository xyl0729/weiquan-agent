<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { formatFenToYuan, type CasePassOffer, type PaymentChannel } from '@/api/battle-pack';
import { copyTextToClipboard } from '@/api/tools';
import type { ConsultationState } from '@/composables/useConsultation';
import { useCasePassPurchase } from '@/composables/useCasePassPurchase';
import Modal from './Modal.vue';

const props = defineProps<{
  session: ConsultationState;
  generation: number;
  offer: CasePassOffer | null;
  fingerprint?: string;
}>();
const emit = defineEmits<{ unlocked: [] }>();

const labels: Record<PaymentChannel, string> = { wechat: '微信支付', alipay: '支付宝' };
const {
  opened, channel, channels, order, qr, submitting, checking, restoreFailed, canSubmit, canRegenerate, notice,
  open, close, chooseChannel, submit, refresh,
} = useCasePassPurchase({
  session: props.session,
  generation: () => props.generation,
  offer: () => props.offer,
  fingerprint: () => props.fingerprint,
  onUnlocked: () => emit('unlocked'),
});
defineExpose({ open });

const copyFeedback = ref('');
watch(qr, () => { copyFeedback.value = ''; }, { flush: 'sync' });
const validity = computed(() => {
  const seconds = order.value && 'expires_in_seconds' in order.value ? order.value.expires_in_seconds : 0;
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return `${minutes ? `${minutes} 分钟` : ''}${remainder ? ` ${remainder} 秒` : ''}`.trim();
});

async function copyLink() {
  const currentQr = qr.value;
  const currentOrder = order.value;
  if (!currentOrder || !currentQr || !('code_url' in currentOrder)) return;
  const copied = await copyTextToClipboard(currentOrder.code_url);
  if (qr.value === currentQr) copyFeedback.value = copied ? '已复制支付链接。' : '复制失败，请使用扫码支付。';
}
</script>

<template>
  <Modal v-if="opened" title="单案专业通行证" @close="close">
    <div class="cp-purchase">
      <div class="cp-offer">
        <p>仅限当前案件使用 · 一次性购买，无自动续费</p>
        <strong v-if="offer">¥{{ formatFenToYuan(offer.price_fen) }}</strong>
      </div>
      <div v-if="channels.length" class="cp-channels" role="group" aria-label="支付渠道">
        <button
          v-for="option in channels"
          :key="option"
          type="button"
          class="live-button"
          :aria-pressed="channel === option"
          :disabled="submitting"
          @click="chooseChannel(option)"
        >{{ labels[option] }}</button>
      </div>
      <p v-else-if="offer">当前暂未启用在线支付渠道，请稍后重试或联系管理员。</p>
      <p v-else>暂时无法获取通行证价格，请稍后刷新案件状态。</p>

      <div v-if="order && qr && order.channel" class="cp-payment-code">
        <svg
          :viewBox="qr.viewBox"
          class="cp-qr"
          role="img"
          :aria-label="`${labels[order.channel]}二维码`"
          shape-rendering="crispEdges"
        ><path :d="qr.path" class="cp-qr-modules" /></svg>
        <div class="cp-payment-details">
          <strong>订单金额 ¥{{ formatFenToYuan(order.amount_fen) }}</strong>
          <p>请使用{{ labels[order.channel] }}扫码。</p>
          <p>支付码有效期 {{ validity }}，请尽快支付。</p>
          <button type="button" class="live-button" @click="copyLink">复制支付链接</button>
          <p v-if="copyFeedback" role="status">{{ copyFeedback }}</p>
        </div>
      </div>
      <p v-if="notice" role="status">{{ notice }}</p>
      <div class="cp-actions">
        <button
          v-if="!order || canRegenerate"
          type="button"
          class="live-button live-primary"
          :disabled="!canSubmit"
          @click="submit"
        >{{ submitting ? '正在获取支付码…' : canRegenerate ? '重新生成支付码' : '生成支付码' }}</button>
        <button
          v-if="order || restoreFailed"
          type="button"
          class="live-button"
          :disabled="checking || submitting"
          @click="refresh"
        >{{ checking ? '正在查询支付状态…' : '我已完成支付，立即刷新' }}</button>
      </div>
    </div>
  </Modal>
</template>
