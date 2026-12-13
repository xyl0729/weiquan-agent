import { ref } from 'vue';
import * as client from '@/api/client';
import type { PrivacyPolicy } from '@/api/account-types';
import type { ConsultationState } from '@/composables/useConsultation';
import { safeMessage, UiError } from './presentation';
export type AuthMode = 'login' | 'register' | 'verify' | 'forgot' | 'reset';
type AuthApi = Pick<typeof client, 'registerAccount' | 'verifyEmail' | 'resendVerification' | 'requestPasswordReset' | 'resetPassword'>;
export function consumeResetFragment(location: Pick<Location, 'hash' | 'pathname' | 'search'>, history: Pick<History, 'replaceState'>): string {
  if (!location.hash) return '';
  const params = new URLSearchParams(location.hash.slice(1));
  if (!params.has('action') && !params.has('token')) return '';
  history.replaceState(null, '', `${location.pathname}${location.search}`);
  const token = params.get('token') ?? '';
  return params.get('action') === 'reset-password' && token.length >= 16 && token.length <= 4096 ? token : '';
}
export function createAuthFlow(session: Pick<ConsultationState, 'login' | 'initialize'> & Partial<Pick<ConsultationState, 'newCase' | 'sessions'>>, api: AuthApi = client) {
  const mode = ref<AuthMode>('login'); const email = ref(''); const password = ref(''); const code = ref('');
  const pending = ref(false); const error = ref(''); const notice = ref(''); const authenticated = ref(false);
  const resendAt = ref(0); let resetSecret = '';
  function setMode(next: AuthMode) { if (pending.value) return; mode.value = next; error.value = ''; notice.value = ''; password.value = ''; code.value = ''; }
  function setResetSecret(value: string) { resetSecret = value; if (value) setMode('reset'); }
  async function submit(input: { policy?: PrivacyPolicy | null; accepted?: boolean; captchaToken?: string | null } = {}) {
    if (pending.value) return;
    pending.value = true; error.value = ''; notice.value = '';
    try {
      const address = email.value.trim();
      if (mode.value !== 'reset' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(address)) throw new UiError('请填写有效邮箱。');
      if (mode.value === 'login') {
        if (password.value.length < 1) throw new UiError('请输入密码。');
        if (password.value.length > 128) throw new UiError('密码长度不能超过 128 位。');
      } else if (['register', 'reset'].includes(mode.value) && (password.value.length < 8 || password.value.length > 128)) {
        throw new UiError('密码需为 8–128 位。');
      }
      if (mode.value === 'login') { await session.login(address, password.value); authenticated.value = true; password.value = ''; }
      else if (mode.value === 'register') {
        if (!input.accepted || !input.policy) throw new UiError('请阅读并同意隐私政策。');
        await api.registerAccount({ email: address, password: password.value, privacyVersion: input.policy.version, privacyAccepted: true, captchaToken: input.captchaToken });
        password.value = ''; mode.value = 'verify'; resendAt.value = Date.now() + 60_000;
        notice.value = '申请已受理。如符合注册条件，请查看邮箱中的 6 位验证码。';
      } else if (mode.value === 'verify') {
        if (!/^\d{6}$/.test(code.value)) throw new UiError('请输入邮件中的 6 位验证码。');
        await api.verifyEmail({ email: address, code: code.value });
        code.value = '';
        password.value = '';
        mode.value = 'login';
        authenticated.value = false;
        notice.value = '邮箱验证成功，请使用密码登录。';
        try { session.newCase?.(); } catch {}
        try { if (session.sessions) session.sessions.value = []; } catch {}
        try {
          await session.initialize?.();
        } catch {
          notice.value = '邮箱验证成功，请使用密码登录。账户状态暂未刷新，请稍后登录重试。';
        }
      } else if (mode.value === 'forgot') {
        await api.requestPasswordReset(address); notice.value = '请求已受理。如果邮箱对应已验证账户，你会收到密码重置邮件。';
      } else {
        if (!resetSecret) throw new UiError('重置链接已失效，请重新申请。');
        await api.resetPassword({ token: resetSecret, newPassword: password.value }); resetSecret = ''; password.value = '';
        mode.value = 'login'; notice.value = '密码已更新，请使用新密码登录。';
      }
    } catch (cause) { error.value = safeMessage(cause); }
    finally { pending.value = false; }
  }
  async function resend() {
    if (pending.value || Date.now() < resendAt.value) return;
    pending.value = true; error.value = ''; notice.value = '';
    try {
      await api.resendVerification(email.value.trim()); resendAt.value = Date.now() + 60_000;
      notice.value = '请求已受理。如账户待验证，请查收邮件。';
    } catch (cause) { error.value = safeMessage(cause); } finally { pending.value = false; }
  }
  function dispose() { password.value = ''; code.value = ''; resetSecret = ''; }
  return { mode, email, password, code, pending, error, notice, authenticated, resendAt, setMode, setResetSecret, submit, resend, dispose };
}
