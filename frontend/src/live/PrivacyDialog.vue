<script setup lang="ts">
import { ref, watch } from 'vue';
import type { PrivacyPolicy } from '@/api/account-types';
import Modal from './Modal.vue';
import CaptchaField from './CaptchaField.vue';
import { safeMessage } from './presentation';
const props = withDefaults(defineProps<{ policy: PrivacyPolicy | null; mode?: 'read' | 'trial' | 'accept'; busy?: boolean; error?: string }>(), { mode: 'read', busy: false, error: '' });
const emit = defineEmits<{ close: []; accept: [captchaToken: string | null] }>();
const accepted = ref(false); const captcha = ref<InstanceType<typeof CaptchaField>>(); const localError = ref('');
watch(() => props.policy?.version, () => { accepted.value = false; });
function submit(mode: string) {
  if (!accepted.value) return;
  try { const token = mode === 'trial' ? captcha.value?.consume() : null; if (mode === 'trial' && token === undefined) return; localError.value = ''; emit('accept', token ?? null); }
  catch (cause) { localError.value = safeMessage(cause); }
}
</script>
<template>
  <Modal title="隐私政策" :busy="busy" @close="emit('close')">
    <p v-if="policy" class="live-policy-meta">版本 {{ policy.version }}</p>
    <div class="live-policy-text" tabindex="0" aria-label="完整隐私政策">{{ policy?.text || '政策尚未加载，请关闭后重试。' }}</div>
    <form v-if="mode !== 'read'" class="live-policy-form" @submit.prevent="submit(mode)">
      <fieldset :disabled="busy || !policy">
        <label class="live-check live-policy-check"><input v-model="accepted" type="checkbox" /><span>我已阅读并同意以上隐私政策（{{ policy?.version }}）</span></label>
        <CaptchaField v-if="mode === 'trial'" ref="captcha" />
        <p v-if="error || localError" class="live-error" role="alert">{{ error || localError }}</p>
        <div class="live-dialog-actions">
          <button type="button" class="live-button" :disabled="busy" @click="emit('close')">取消</button>
          <button type="submit" class="live-button live-primary" :disabled="!accepted || (mode === 'trial' && !captcha?.canSubmit)">{{ busy ? '正在提交…' : mode === 'trial' ? '同意并开始试用' : '同意并继续' }}</button>
        </div>
      </fieldset>
    </form>
    <div v-else class="live-dialog-actions">
      <button type="button" class="live-button" @click="emit('close')">关闭政策</button>
    </div>
  </Modal>
</template>

