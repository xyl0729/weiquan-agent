<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import type { PrivacyPolicy } from '@/api/account-types';
import type { ConsultationState } from '@/composables/useConsultation';
import { createAuthFlow, type AuthMode } from './auth';
import { safeMessage } from './presentation';
import Modal from './Modal.vue';
import PrivacyDialog from './PrivacyDialog.vue';
import CaptchaField from './CaptchaField.vue';
const props = withDefaults(defineProps<{ session: ConsultationState; policy: PrivacyPolicy | null; resetSecret?: string; initialMode?: AuthMode }>(), { resetSecret: '', initialMode: 'login' });
const emit = defineEmits<{ close: []; authenticated: []; busy: [value: boolean] }>();
const flow = createAuthFlow(props.session);
const { mode, email, password, code, pending, error, notice, authenticated, resendAt } = flow;
flow.setMode(props.initialMode); if (props.resetSecret) flow.setResetSecret(props.resetSecret);
const accepted = ref(false); const policyOpen = ref(false); const captcha = ref<InstanceType<typeof CaptchaField>>();
const now = ref(Date.now()); let clock: ReturnType<typeof setInterval> | undefined; const fieldId = useId();
const titles: Record<AuthMode, string> = { login: '登录账户', register: '创建账户', verify: '验证邮箱', forgot: '找回密码', reset: '设置新密码' };
const buttonText: Record<AuthMode, string> = { login: '登录', register: '注册并发送验证邮件', verify: '验证邮箱', forgot: '发送重置邮件', reset: '保存新密码' };
const remaining = computed(() => Math.max(0, Math.ceil((resendAt.value - now.value) / 1000)));
watch(pending, value => emit('busy', value), { flush: 'sync' });
watch(authenticated, value => { if (value) emit('authenticated'); });
watch(() => props.policy?.version, () => { accepted.value = false; });
watch(mode, () => { accepted.value = false; });
onMounted(() => { clock = setInterval(() => { now.value = Date.now(); }, 1000); });
onBeforeUnmount(() => { if (clock) clearInterval(clock); flow.dispose(); emit('busy', false); });
async function submit() {
  if (mode.value === 'register' && (!accepted.value || !props.policy)) { error.value = '请阅读并同意隐私政策。'; return; }
  try {
    const token = mode.value === 'register' ? captcha.value?.consume() : null;
    if (mode.value === 'register' && token === undefined) { error.value = '请先完成人机验证。'; return; }
    await flow.submit({ policy: props.policy, accepted: accepted.value, captchaToken: token });
  } catch (cause) { error.value = safeMessage(cause); }
}
</script>
<template>
  <Modal :title="titles[mode]" :busy="pending" @close="emit('close')">
    <p class="live-muted">使用邮箱管理咨询记录与材料。请勿提交他人无关的敏感信息。</p>
    <nav v-if="mode === 'login' || mode === 'register'" class="live-auth-tabs" aria-label="账户操作">
      <button type="button" :aria-pressed="mode === 'login'" :disabled="pending" @click="flow.setMode('login')">登录</button>
      <button type="button" :aria-pressed="mode === 'register'" :disabled="pending" @click="flow.setMode('register')">注册</button>
    </nav>
    <form @submit.prevent="submit">
      <fieldset :disabled="pending">
        <template v-if="mode !== 'reset'">
          <label :for="`${fieldId}-email`">邮箱</label><input :id="`${fieldId}-email`" v-model="email" type="email" autocomplete="email" inputmode="email" maxlength="320" required data-initial-focus />
        </template>
        <template v-if="['login', 'register', 'reset'].includes(mode)">
          <label :for="`${fieldId}-password`">{{ mode === 'reset' ? '新密码' : '密码' }}</label>
          <input :id="`${fieldId}-password`" v-model="password" type="password" :autocomplete="mode === 'login' ? 'current-password' : 'new-password'" :minlength="mode === 'login' ? 1 : 8" maxlength="128" required :aria-describedby="`${fieldId}-hint`" />
          <p :id="`${fieldId}-hint`" class="live-muted">{{ mode === 'login' ? '请输入账户密码。' : '8–128 位，不要重复使用其他网站的密码。' }}</p>
        </template>
        <template v-if="mode === 'verify'">
          <label :for="`${fieldId}-code`">邮件验证码</label><input :id="`${fieldId}-code`" v-model="code" type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" minlength="6" maxlength="6" required />
          <button type="button" class="live-text-button" :disabled="remaining > 0" @click="flow.resend">{{ remaining ? `${remaining} 秒后可重发` : '重新发送验证邮件' }}</button>
        </template>
        <template v-if="mode === 'register'">
          <label class="live-check"><input v-model="accepted" type="checkbox" /><span>我已阅读并同意隐私政策（{{ policy?.version || '加载中' }}）</span></label>
          <button type="button" class="live-text-button" :disabled="!policy" @click="policyOpen = true">阅读完整隐私政策</button>
          <CaptchaField ref="captcha" />
        </template>
        <p v-if="error" class="live-error" role="alert">{{ error }}</p><p v-if="notice" class="live-notice" role="status">{{ notice }}</p>
        <button class="live-button live-primary live-wide" type="submit" :disabled="mode === 'register' && (!accepted || !policy || !captcha?.canSubmit)">{{ pending ? '正在处理…' : buttonText[mode] }}</button>
      </fieldset>
    </form>
    <nav class="live-auth-links" aria-label="其他账户操作">
      <template v-if="mode === 'login'"><button type="button" class="live-text-button" :disabled="pending" @click="flow.setMode('forgot')">忘记密码</button><button type="button" class="live-text-button" :disabled="pending" @click="flow.setMode('verify')">已有验证码，验证邮箱</button></template>
      <button v-else type="button" class="live-text-button" :disabled="pending" @click="flow.setMode('login')">返回登录</button>
    </nav>
  </Modal>
  <PrivacyDialog v-if="policyOpen" :policy="policy" @close="policyOpen = false" />
</template>

