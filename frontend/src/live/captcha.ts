import { computed, ref } from 'vue';
import type { CaptchaConfig } from '@/api/account-types';
import { UiError } from './presentation';
const SCRIPT_URL = 'https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js';
interface CaptchaInstance { reset?: () => void; destroy?: () => void }
interface SdkOptions {
  SceneId: string; prefix: string; mode: 'popup'; element: string; button: string;
  success: (value: unknown) => void; fail: () => void; getInstance: (value: CaptchaInstance) => void;
}
type Initializer = (options: SdkOptions) => void;
declare global { interface Window { initAliyunCaptcha?: Initializer; AliyunCaptchaConfig?: { region: 'cn'; prefix: string } } }
let scriptPromise: Promise<Initializer> | null = null;
export function loadApprovedCaptcha(): Promise<Initializer> {
  if (window.initAliyunCaptcha) return Promise.resolve(window.initAliyunCaptcha);
  if (scriptPromise) return scriptPromise;
  scriptPromise = new Promise<Initializer>((resolve, reject) => {
    const script = document.createElement('script'); script.src = SCRIPT_URL; script.async = true;
    const timeout = setTimeout(() => finish(false), 12_000);
    function finish(ok: boolean) {
      clearTimeout(timeout); script.onload = null; script.onerror = null;
      if (ok && window.initAliyunCaptcha) resolve(window.initAliyunCaptcha);
      else { script.remove(); reject(new UiError('人机验证暂时无法加载，请稍后重试。')); }
    }
    script.onload = () => finish(true); script.onerror = () => finish(false); document.head.append(script);
  }).catch(error => { scriptPromise = null; throw error; });
  return scriptPromise;
}
export function createCaptchaGate(loader: () => Promise<Initializer> = loadApprovedCaptcha, readinessTimeoutMs = 12_000) {
  const status = ref<'loading' | 'disabled' | 'ready' | 'verified' | 'error'>('loading');
  const enabled = ref(false); const message = ref('正在确认人机验证配置');
  const canSubmit = computed(() => status.value === 'disabled' || status.value === 'verified');
  let readinessTimer: ReturnType<typeof setTimeout> | undefined;
  let config: CaptchaConfig | null = null; let secret = ''; let instance: CaptchaInstance | null = null; let generation = 0;
  async function configure(next: CaptchaConfig, slot: string, button: string) {
    const version = ++generation; if (readinessTimer) clearTimeout(readinessTimer); instance?.destroy?.(); instance = null; secret = ''; config = next; enabled.value = next.enabled;
    if (!next.enabled) { status.value = 'disabled'; message.value = ''; return; }
    status.value = 'loading'; message.value = '正在加载人机验证';
    try {
      if (!next.scene_id || !next.prefix || next.region !== 'cn') throw new Error('Invalid configuration');
      if (typeof window !== 'undefined') window.AliyunCaptchaConfig = { region: 'cn', prefix: next.prefix };
      const initialize = await loader(); if (version !== generation) return;
      readinessTimer = setTimeout(() => {
        if (version !== generation || status.value !== 'loading') return;
        generation++; secret = ''; status.value = 'error'; message.value = '人机验证暂不可用，无法注册或领取试用。请重试或登录已有账户。';
      }, readinessTimeoutMs);
      initialize({ SceneId: next.scene_id, prefix: next.prefix, mode: 'popup', element: `#${slot}`, button: `#${button}`,
        success(value) { if (version !== generation) return; if (readinessTimer) clearTimeout(readinessTimer); secret = typeof value === 'string' ? value : ''; status.value = secret ? 'verified' : 'ready'; message.value = secret ? '人机验证已通过' : '请重新完成人机验证'; },
        fail() { if (version !== generation) return; secret = ''; status.value = 'ready'; message.value = '验证未通过，请重试'; },
        getInstance(value) { if (version !== generation) { value.destroy?.(); return; } if (readinessTimer) clearTimeout(readinessTimer); instance = value; status.value = 'ready'; message.value = '请完成人机验证'; },
      });
    } catch { if (version === generation) { if (readinessTimer) clearTimeout(readinessTimer); status.value = 'error'; message.value = '人机验证暂不可用，无法注册或领取试用。请重试或登录已有账户。'; } }
  }
  function consume(): string | null {
    if (!config) throw new UiError('人机验证仍在初始化。');
    if (!config.enabled) return null;
    if (!secret || status.value !== 'verified') throw new UiError('请先完成人机验证。');
    const result = secret; secret = ''; status.value = 'ready'; message.value = '请重新完成人机验证'; instance?.reset?.(); return result;
  }
  function dispose() { generation++; if (readinessTimer) clearTimeout(readinessTimer); secret = ''; config = null; instance?.destroy?.(); instance = null; status.value = 'loading'; }
  return { status, enabled, message, canSubmit, configure, consume, dispose };
}


