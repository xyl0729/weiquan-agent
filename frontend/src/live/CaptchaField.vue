<script setup lang="ts">
import { onMounted, onBeforeUnmount, useId } from 'vue';
import { getCaptchaConfig } from '@/api/client';
import { createCaptchaGate } from './captcha';
const gate = createCaptchaGate(); const { enabled, status, message, canSubmit } = gate;
const id = useId().replace(/[^a-zA-Z0-9_-]/g, ''); const slotId = `live-captcha-slot-${id}`; const buttonId = `live-captcha-button-${id}`;
let active = true;
async function configure() {
  status.value = 'loading'; message.value = '正在确认人机验证配置';
  try { const config = await getCaptchaConfig(); if (active) await gate.configure(config, slotId, buttonId); }
  catch { if (active) { status.value = 'error'; message.value = '人机验证暂不可用，无法注册或领取试用。请重试或登录已有账户。'; } }
}
onMounted(configure); onBeforeUnmount(() => { active = false; gate.dispose(); });
defineExpose({ consume: gate.consume, canSubmit });
</script>
<template>
  <div class="live-captcha" :data-status="status">
    <div :id="slotId" :hidden="!enabled"><button :id="buttonId" type="button" class="live-button" :disabled="status === 'loading' || status === 'error'">完成人机验证</button></div>
    <p v-if="message" role="status" class="live-muted">{{ message }}</p>
    <button v-if="status === 'error'" type="button" class="live-text-button" @click="configure">重新加载验证</button>
  </div>
</template>
