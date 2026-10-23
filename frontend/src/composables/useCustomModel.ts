import { computed, ref } from 'vue';
import { getCustomProviderConfig, testCustomProvider } from '@/api/client';
import type {
  CustomProviderConfigPreset,
  CustomProviderConfigResponse,
  CustomProviderRequest,
  CustomProviderTestResponse,
} from '@/api/types';
import { safeMessage } from '@/live/presentation';

export type ProviderType = 'platform' | 'custom';

export const DEFAULT_OPENROUTER_PRESET: CustomProviderConfigPreset = {
  id: 'openrouter',
  display_name: 'OpenRouter (星辰4.0 免费)',
  base_url: 'https://openrouter.ai/api/v1',
  model: 'xingchen-agi/xing4.0-29b-a4b:free',
  reasoning_enabled: true,
};

export const PRESET_OPENROUTER_FLINT: CustomProviderConfigPreset = {
  id: 'openrouter-flint',
  display_name: 'OpenRouter (Flint 免费)',
  base_url: 'https://openrouter.ai/api/v1',
  model: 'recursive/flint-v1.0:free',
  reasoning_enabled: true,
};

export const PRESET_OPENROUTER_NEMOTRON: CustomProviderConfigPreset = {
  id: 'openrouter-nemotron',
  display_name: 'OpenRouter (Nemotron 免费)',
  base_url: 'https://openrouter.ai/api/v1',
  model: 'nvidia/nemotron-3.5-super-vl:free',
  reasoning_enabled: true,
};

export const DEFAULT_DEEPSEEK_PRESET: CustomProviderConfigPreset = {
  id: 'deepseek',
  display_name: 'DeepSeek 官方 API',
  base_url: 'https://api.deepseek.com',
  model: 'deepseek-flash',
  reasoning_enabled: false,
};

export const DEFAULT_OPENAI_PRESET: CustomProviderConfigPreset = {
  id: 'openai',
  display_name: 'OpenAI 兼容 API',
  base_url: 'https://api.openai.com/v1',
  model: 'gpt-6.1-sol',
  reasoning_enabled: false,
};

export function getShortModelLabel(model: string): string {
  const m = (model || '').trim();
  if (!m) return '未指定';
  if (m === 'xingchen-agi/xing4.0-29b-a4b:free') return '星辰4.0/免费';
  if (m === 'recursive/flint-v1.0:free') return 'Flint/免费';
  if (m === 'nvidia/nemotron-3.5-super-vl:free') return 'Nemotron/免费';
  if (m === 'deepseek-chat') return 'DeepSeek-V3';
  if (m === 'deepseek-reasoner') return 'DeepSeek-R1';
  if (m === 'deepseek-flash') return 'DeepSeek (自有)';
  if (m === 'gpt-6.1-sol') return 'GPT-6.1 / 自有';
  if (m.includes('/')) return m.split('/').pop() || m;
  return m;
}

export function formatModelShortLabel(type: ProviderType, profile: CustomProviderRequest | null): string {
  if (type === 'platform' || !profile) {
    return '平台默认 (DeepSeek)';
  }
  return getShortModelLabel(profile.model);
}

export function formatModelCompactLabel(type: ProviderType, profile: CustomProviderRequest | null): string {
  if (type === 'platform' || !profile) {
    return 'DeepSeek';
  }
  const model = profile.model.trim();
  if (model === 'xingchen-agi/xing4.0-29b-a4b:free') {
    return '星辰4.0';
  }
  if (model === 'recursive/flint-v1.0:free') {
    return 'Flint';
  }
  if (model === 'nvidia/nemotron-3.5-super-vl:free') {
    return 'Nemotron';
  }
  if (model === 'deepseek-flash') {
    return 'DeepSeek';
  }
  if (model === 'gpt-6.1-sol') {
    return 'GPT-6.1';
  }
  return '自有API';
}

export function formatModelTooltip(type: ProviderType, profile: CustomProviderRequest | null): string {
  if (type === 'platform' || !profile) {
    return '咨询引擎: 平台内置 DeepSeek\n使用平台默认法务模型，受每日/每月咨询额度限制';
  }
  return [
    '咨询引擎: 自有API',
    `完整模型: ${profile.model}`,
    `服务地址: ${profile.base_url}`,
    profile.reasoning_enabled ? '深度推理: 已开启' : '深度推理: 未开启',
    '计费模式: 自有凭据，不消耗平台咨询额度',
    '数据保护: 零本地持久化，仅在当前标签页内存中保留',
  ].join('\n');
}

export function createCustomModelManager(options?: {
  getConfig?: () => Promise<CustomProviderConfigResponse>;
  testProvider?: (req: CustomProviderRequest) => Promise<CustomProviderTestResponse>;
}) {
  // Active settings in memory (only!)
  const providerType = ref<ProviderType>('platform');
  const activeCustomProfile = ref<CustomProviderRequest | null>(null);

  // Server config cache (in memory)
  const serverConfig = ref<CustomProviderConfigResponse | null>(null);
  const loadingConfig = ref(false);

  // Form state for editing inside modal
  const formProviderType = ref<ProviderType>('platform');
  const formPresetId = ref<string>('openrouter');
  const formBaseUrl = ref<string>(DEFAULT_OPENROUTER_PRESET.base_url);
  const formModel = ref<string>(DEFAULT_OPENROUTER_PRESET.model);
  const formApiKey = ref<string>('');
  const formReasoningEnabled = ref<boolean>(DEFAULT_OPENROUTER_PRESET.reasoning_enabled);
  const formDataProcessingAccepted = ref<boolean>(false);

  const testing = ref(false);
  const testError = ref('');
  const testSuccess = ref('');

  const isCustomActive = computed(() => providerType.value === 'custom' && Boolean(activeCustomProfile.value));
  const shortLabel = computed(() => formatModelShortLabel(providerType.value, activeCustomProfile.value));
  const compactLabel = computed(() => formatModelCompactLabel(providerType.value, activeCustomProfile.value));
  const fullTitle = computed(() => formatModelTooltip(providerType.value, activeCustomProfile.value));
  const hasCustomApiKey = computed(() => Boolean(activeCustomProfile.value?.api_key || formApiKey.value.trim()));

  const availablePresets = computed<CustomProviderConfigPreset[]>(() => {
    if (serverConfig.value?.presets && serverConfig.value.presets.length > 0) {
      return serverConfig.value.presets;
    }
    return [
      DEFAULT_OPENROUTER_PRESET,
      PRESET_OPENROUTER_FLINT,
      PRESET_OPENROUTER_NEMOTRON,
      DEFAULT_DEEPSEEK_PRESET,
      DEFAULT_OPENAI_PRESET,
    ];
  });

  async function loadConfig(): Promise<void> {
    if (serverConfig.value || loadingConfig.value) return;
    loadingConfig.value = true;
    try {
      serverConfig.value = options?.getConfig ? await options.getConfig() : await getCustomProviderConfig();
    } catch {
      serverConfig.value = null;
    } finally {
      loadingConfig.value = false;
    }
  }

  function applyPreset(presetId: string): void {
    formPresetId.value = presetId;
    formDataProcessingAccepted.value = false;
    if (presetId === 'custom') return;
    const found = availablePresets.value.find(p => p.id === presetId);
    if (found) {
      formBaseUrl.value = found.base_url;
      formModel.value = found.model;
      formReasoningEnabled.value = Boolean(found.reasoning_enabled);
    }
  }

  function initForm(): void {
    testError.value = '';
    testSuccess.value = '';
    if (activeCustomProfile.value) {
      formProviderType.value = 'custom';
      formBaseUrl.value = activeCustomProfile.value.base_url;
      formModel.value = activeCustomProfile.value.model;
      formApiKey.value = activeCustomProfile.value.api_key;
      formReasoningEnabled.value = Boolean(activeCustomProfile.value.reasoning_enabled);
      formDataProcessingAccepted.value = true;
      const matched = availablePresets.value.find(
        p => p.base_url === activeCustomProfile.value?.base_url && p.model === activeCustomProfile.value?.model
      );
      formPresetId.value = matched?.id || 'custom';
    } else {
      formProviderType.value = 'platform';
      applyPreset('openrouter');
      formApiKey.value = '';
      formDataProcessingAccepted.value = false;
    }
  }

  async function testConnection(
    customTester?: (req: CustomProviderRequest) => Promise<{ connected: boolean; provider: string; model?: string }>
  ): Promise<boolean> {
    testError.value = '';
    testSuccess.value = '';
    if (!formDataProcessingAccepted.value) {
      testError.value = '请先勾选同意数据处理条款，方可测试第三方模型连接。';
      return false;
    }
    if (serverConfig.value && !serverConfig.value.enabled) {
      testError.value = '运营者当前已禁用自有API接入功能。';
      return false;
    }
    if (!serverConfig.value) {
      testError.value = loadingConfig.value
        ? '正在获取运营配置，请稍候测试。'
        : '未获取到运营配置或加载失败，暂无法测试连接。';
      return false;
    }
    const baseUrl = formBaseUrl.value.trim();
    const model = formModel.value.trim();
    const apiKey = formApiKey.value.trim();
    if (!baseUrl || !model || !apiKey) {
      testError.value = '请填写完整的 Base URL、模型 ID 以及 API Key。';
      return false;
    }
    testing.value = true;
    try {
      const payload: CustomProviderRequest = {
        base_url: baseUrl,
        model,
        api_key: apiKey,
        data_processing_accepted: true,
        reasoning_enabled: formReasoningEnabled.value,
      };
      const result = customTester
        ? await customTester(payload)
        : options?.testProvider
          ? await options.testProvider(payload)
          : await testCustomProvider(payload);
      if (result.connected) {
        testSuccess.value = `连接成功！模型：${result.model || model}`;
        return true;
      }
      testError.value = '连接未完成，服务端返回异常。';
      return false;
    } catch (err: unknown) {
      const msg = safeMessage(err, '连接失败：上游认证拒绝、限流或服务不可用，请检查 Base URL、模型 ID 及 API Key。');
      testError.value = msg.includes('Base URL')
        ? msg
        : `连接失败：${msg}（请检查 Base URL、模型 ID 及 API Key，确认端点处于白名单且密钥有效）`;
      return false;
    } finally {
      testing.value = false;
    }
  }

  function saveSettings(): { success: boolean; error?: string } {
    testError.value = '';
    testSuccess.value = '';
    if (formProviderType.value === 'platform') {
      providerType.value = 'platform';
      activeCustomProfile.value = null;
      return { success: true };
    }
    if (serverConfig.value && !serverConfig.value.enabled) {
      const err = '运营者当前已禁用自有API接入功能。';
      testError.value = err;
      return { success: false, error: err };
    }
    if (!serverConfig.value) {
      const err = loadingConfig.value
        ? '正在获取运营配置，请稍候保存。'
        : '未获取到运营配置或加载失败，暂无法启用自有API。';
      testError.value = err;
      return { success: false, error: err };
    }
    if (!formDataProcessingAccepted.value) {
      return { success: false, error: '请先勾选同意数据处理条款。' };
    }
    const baseUrl = formBaseUrl.value.trim();
    const model = formModel.value.trim();
    const apiKey = formApiKey.value.trim();
    if (!baseUrl || !model || !apiKey) {
      return { success: false, error: '请填写完整的 Base URL、模型 ID 以及 API Key。' };
    }
    activeCustomProfile.value = {
      base_url: baseUrl,
      model,
      api_key: apiKey,
      data_processing_accepted: true,
      reasoning_enabled: formReasoningEnabled.value,
    };
    providerType.value = 'custom';
    return { success: true };
  }

  function clearSecrets(): void {
    formApiKey.value = '';
    if (activeCustomProfile.value) {
      activeCustomProfile.value.api_key = '';
    }
    activeCustomProfile.value = null;
    providerType.value = 'platform';
    formDataProcessingAccepted.value = false;
    testError.value = '';
    testSuccess.value = '';
  }

  function getSnapshot(): CustomProviderRequest | null {
    if (providerType.value !== 'custom' || !activeCustomProfile.value) {
      return null;
    }
    return { ...activeCustomProfile.value };
  }

  return {
    providerType,
    activeCustomProfile,
    isCustomActive,
    shortLabel,
    compactLabel,
    fullTitle,
    hasCustomApiKey,
    serverConfig,
    availablePresets,
    loadingConfig,
    formProviderType,
    formPresetId,
    formBaseUrl,
    formModel,
    formApiKey,
    formReasoningEnabled,
    formDataProcessingAccepted,
    testing,
    testError,
    testSuccess,
    loadConfig,
    applyPreset,
    initForm,
    testConnection,
    saveSettings,
    clearSecrets,
    getSnapshot,
  };
}
