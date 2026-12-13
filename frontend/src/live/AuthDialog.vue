<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import { Eye, EyeOff } from 'lucide-vue-next';
import type { PrivacyPolicy } from '@/api/account-types';
import type { ConsultationState } from '@/composables/useConsultation';
import { createAuthFlow, type AuthMode } from './auth';
import { safeMessage } from './presentation';
import Modal from './Modal.vue';
import PrivacyDialog from './PrivacyDialog.vue';
import CaptchaField from './CaptchaField.vue';

const props = withDefaults(
  defineProps<{
    session: ConsultationState;
    policy: PrivacyPolicy | null;
    resetSecret?: string;
    initialMode?: AuthMode;
  }>(),
  { resetSecret: '', initialMode: 'login' }
);

const emit = defineEmits<{ close: []; authenticated: []; busy: [value: boolean] }>();
const flow = createAuthFlow(props.session);
const { mode, email, password, code, pending, error, notice, authenticated, resendAt } = flow;
flow.setMode(props.initialMode);
if (props.resetSecret) flow.setResetSecret(props.resetSecret);

const accepted = ref(false);
const policyOpen = ref(false);
const captcha = ref<InstanceType<typeof CaptchaField>>();
const showPassword = ref(false);
const capsLockOn = ref(false);

const now = ref(Date.now());
let clock: ReturnType<typeof setInterval> | undefined;
const fieldId = useId();

const titles: Record<AuthMode, string> = {
  login: '登录账户',
  register: '创建账户',
  verify: '验证邮箱',
  forgot: '找回密码',
  reset: '设置新密码',
};

const buttonText: Record<AuthMode, string> = {
  login: '登录',
  register: '注册并发送验证邮件',
  verify: '验证邮箱',
  forgot: '发送重置邮件',
  reset: '保存新密码',
};

const remaining = computed(() => Math.max(0, Math.ceil((resendAt.value - now.value) / 1000)));

function stopClock() {
  if (clock !== undefined) {
    clearInterval(clock);
    clock = undefined;
  }
}

function syncClock() {
  now.value = Date.now();
  if (resendAt.value > now.value) {
    if (clock === undefined) {
      clock = setInterval(() => {
        now.value = Date.now();
        if (resendAt.value <= now.value) {
          stopClock();
        }
      }, 1000);
    }
  } else {
    stopClock();
  }
}

function updateCapsLock(event: KeyboardEvent) {
  if (typeof event.getModifierState === 'function') {
    capsLockOn.value = event.getModifierState('CapsLock');
  }
}

function handlePasswordBlur() {
  capsLockOn.value = false;
}

watch(
  pending,
  value => {
    if (value) showPassword.value = false;
    emit('busy', value);
  },
  { flush: 'sync' }
);

watch(authenticated, value => {
  if (value) emit('authenticated');
});

watch(
  () => props.policy?.version,
  () => {
    accepted.value = false;
  }
);

watch(mode, () => {
  showPassword.value = false;
  capsLockOn.value = false;
  accepted.value = false;
});

watch(resendAt, () => {
  syncClock();
});

onMounted(() => {
  syncClock();
});

onBeforeUnmount(() => {
  stopClock();
  showPassword.value = false;
  capsLockOn.value = false;
  flow.dispose();
  emit('busy', false);
});

async function submit() {
  if (mode.value === 'register' && (!accepted.value || !props.policy)) {
    error.value = '请阅读并同意隐私政策。';
    return;
  }
  showPassword.value = false;
  try {
    const token = mode.value === 'register' ? captcha.value?.consume() : null;
    if (mode.value === 'register' && token === undefined) {
      error.value = '请先完成人机验证。';
      return;
    }
    await flow.submit({ policy: props.policy, accepted: accepted.value, captchaToken: token });
  } catch (cause) {
    error.value = safeMessage(cause);
  }
}
</script>

<template>
  <Modal :title="titles[mode]" :busy="pending" compact @close="emit('close')">
    <nav v-if="mode === 'login' || mode === 'register'" class="live-auth-tabs" aria-label="账户操作">
      <button
        type="button"
        :aria-pressed="mode === 'login'"
        :disabled="pending"
        @click="flow.setMode('login')"
      >
        登录
      </button>
      <button
        type="button"
        :aria-pressed="mode === 'register'"
        :disabled="pending"
        @click="flow.setMode('register')"
      >
        注册
      </button>
    </nav>
    <p v-if="mode === 'forgot'" class="live-auth-desc">输入注册邮箱，我们将发送密码重置链接。</p>
    <p v-else-if="mode === 'verify'" class="live-auth-desc">请输入邮箱中收到的 6 位验证码完成验证。</p>
    <form class="live-auth-form" @submit.prevent="submit">
      <fieldset :disabled="pending">
        <div v-if="mode !== 'reset'" class="live-auth-field">
          <label :for="`${fieldId}-email`" class="live-auth-label">邮箱</label>
          <input
            :id="`${fieldId}-email`"
            v-model="email"
            type="email"
            autocomplete="email"
            inputmode="email"
            maxlength="320"
            placeholder="name@example.com"
            required
            data-initial-focus
            class="live-auth-input"
          />
        </div>

        <div v-if="['login', 'register', 'reset'].includes(mode)" class="live-auth-field">
          <label :for="`${fieldId}-password`" class="live-auth-label">{{
            mode === 'reset' ? '新密码' : '密码'
          }}</label>
          <div class="live-password-wrapper">
            <input
              :id="`${fieldId}-password`"
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
              :minlength="mode === 'login' ? 1 : 8"
              maxlength="128"
              :placeholder="mode === 'login' ? '请输入密码' : '请设置至少 8 位密码'"
              required
              :aria-describedby="mode !== 'login' ? `${fieldId}-hint` : undefined"
              :data-initial-focus="mode === 'reset' ? true : undefined"
              class="live-auth-input live-password-input"
              @keydown="updateCapsLock"
              @keyup="updateCapsLock"
              @blur="handlePasswordBlur"
            />
            <button
              type="button"
              class="live-password-toggle"
              :aria-label="showPassword ? '隐藏密码' : '显示密码'"
              :aria-pressed="showPassword ? 'true' : 'false'"
              :aria-controls="`${fieldId}-password`"
              :disabled="pending"
              tabindex="0"
              @click="showPassword = !showPassword"
            >
              <EyeOff v-if="showPassword" class="live-eye-icon" aria-hidden="true" />
              <Eye v-else class="live-eye-icon" aria-hidden="true" />
            </button>
          </div>
          <p v-if="capsLockOn" class="live-caps-lock-hint" role="status">大写锁定已开启</p>
          <p v-if="mode !== 'login'" :id="`${fieldId}-hint`" class="live-muted live-auth-hint">
            8–128 位，不要重复使用其他网站的密码。
          </p>
        </div>

        <div v-if="mode === 'verify'" class="live-auth-field">
          <div class="live-auth-label-row">
            <label :for="`${fieldId}-code`" class="live-auth-label">邮件验证码</label>
            <button
              type="button"
              class="live-inline-action-link live-resend-button"
              :disabled="remaining > 0 || pending"
              @click="flow.resend"
            >
              {{ remaining ? `${remaining} 秒后可重发` : '重新发送验证邮件' }}
            </button>
          </div>
          <input
            :id="`${fieldId}-code`"
            v-model="code"
            type="text"
            inputmode="numeric"
            autocomplete="one-time-code"
            pattern="[0-9]{6}"
            minlength="6"
            maxlength="6"
            placeholder="请输入 6 位数字验证码"
            required
            class="live-auth-input live-auth-code-input"
            data-initial-focus
          />
        </div>

        <div v-if="mode === 'register'" class="live-auth-register-extra">
          <div class="live-auth-consent">
            <label class="live-check live-auth-check">
              <input v-model="accepted" type="checkbox" />
              <span>我已阅读并同意隐私政策（{{ policy?.version || '加载中' }}）</span>
            </label>
            <button
              type="button"
              class="live-inline-action-link live-auth-policy-link"
              :disabled="!policy"
              @click="policyOpen = true"
            >
              阅读完整隐私政策
            </button>
          </div>
          <CaptchaField ref="captcha" />
        </div>

        <p v-if="error" class="live-error" role="alert">{{ error }}</p>
        <p v-if="notice" class="live-notice" role="status">{{ notice }}</p>
        <button
          class="live-button live-primary live-wide live-auth-submit"
          type="submit"
          :disabled="mode === 'register' && (!accepted || !policy || !captcha?.canSubmit)"
        >
          {{ pending ? '正在处理…' : buttonText[mode] }}
        </button>
      </fieldset>
    </form>
    <nav v-if="mode !== 'register'" class="live-auth-links" aria-label="其他账户操作">
      <template v-if="mode === 'login'">
        <button type="button" class="live-text-button" :disabled="pending" @click="flow.setMode('forgot')">
          忘记密码
        </button>
        <button type="button" class="live-text-button" :disabled="pending" @click="flow.setMode('verify')">
          已有验证码，验证邮箱
        </button>
      </template>
      <button
        v-else
        type="button"
        class="live-text-button"
        :disabled="pending"
        @click="flow.setMode('login')"
      >
        返回登录
      </button>
    </nav>
  </Modal>
  <PrivacyDialog v-if="policyOpen" :policy="policy" @close="policyOpen = false" />
</template>
