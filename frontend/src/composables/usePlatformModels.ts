import { computed, ref } from 'vue';
import { listProviders } from '@/api/client';
import type { ProviderItem, ProviderListResponse } from '@/api/types';

export function getProviderShortLabel(provider: ProviderItem | null): string {
  if (!provider) return '平台默认';
  if (provider.id === 'deepseek') return provider.display_name || 'DeepSeek';
  if (provider.id === 'fake' || provider.offline) return provider.display_name || '离线演示';

  const rawModel = (provider.model || '').trim();
  const lowerModel = rawModel.toLowerCase();

  if (lowerModel === 'qwen3.8-max') {
    return 'Qwen3.8-Max';
  }
  if (lowerModel === 'qwen3.8-27b') {
    return 'Qwen3.8-27B';
  }
  if (rawModel) {
    return rawModel;
  }
  // 缺型号不得伪造27B或Max
  if (provider.display_name && !/(?:27b|max)/i.test(provider.display_name)) {
    return provider.display_name;
  }
  return provider.id === 'qwen' ? '通义千问' : (provider.display_name || provider.id);
}

export function getProviderDescription(provider: ProviderItem): string {
  if (!provider.available) {
    return provider.unavailable_reason || '服务未配置，暂不可用';
  }
  if (provider.id === 'fake' || provider.offline) {
    return '本地离线模拟 · 演示体验';
  }
  if (provider.id === 'deepseek') {
    return '平台默认法务模型 · 消耗平台咨询额度';
  }
  if (
    provider.id === 'qwen' ||
    provider.id === 'qwen_flash' ||
    provider.id === 'qwen_glm' ||
    provider.id === 'qwen_kimi'
  ) {
    return `千问平台接入 · 实际模型：${getProviderShortLabel(provider)} · 消耗平台咨询额度`;
  }
  return `${provider.model} · 消耗平台咨询额度`;
}

export function createPlatformModelsManager(options?: {
  getProviders?: () => Promise<ProviderListResponse>;
}) {
  const providers = ref<ProviderItem[]>([]);
  const selectedProviderId = ref<string | null>(null);
  const loading = ref(false);
  const loadError = ref<string | null>(null);
  const loaded = ref(false);
  let inFlightLoad: Promise<void> | null = null;

  const defaultProvider = computed<ProviderItem | null>(() => {
    return providers.value.find(p => p.is_default) || providers.value[0] || null;
  });

  const activeProvider = computed<ProviderItem | null>(() => {
    if (selectedProviderId.value) {
      const matched = providers.value.find(p => p.id === selectedProviderId.value);
      if (matched) return matched;
    }
    return defaultProvider.value;
  });

  const activeProviderId = computed<string>(() => {
    return activeProvider.value?.id || 'deepseek';
  });

  const shortLabel = computed<string>(() => {
    return getProviderShortLabel(activeProvider.value);
  });

  async function loadProviders(): Promise<void> {
    if (inFlightLoad) return inFlightLoad;
    loading.value = true;
    loadError.value = null;
    inFlightLoad = (async () => {
      try {
        const response = options?.getProviders
          ? await options.getProviders()
          : await listProviders();
        providers.value = response.providers || [];
        loaded.value = true;
        loadError.value = null;

        // If nothing selected yet, initialize to server default if available
        if (!selectedProviderId.value) {
          if (defaultProvider.value?.available) {
            selectedProviderId.value = defaultProvider.value.id;
          }
        } else {
          // If current selection is unavailable or absent, fall back to default
          const current = providers.value.find(p => p.id === selectedProviderId.value);
          if (!current || !current.available) {
            if (defaultProvider.value?.available) {
              selectedProviderId.value = defaultProvider.value.id;
            } else {
              selectedProviderId.value = null;
            }
          }
        }
      } catch {
        loaded.value = false;
        loadError.value = '加载平台模型目录失败，点击重试';
        // Server config error: do NOT pretend Qwen or other items are available!
        // Keep selectedProviderId as null or previous state without fabricating items.
      } finally {
        loading.value = false;
        inFlightLoad = null;
      }
    })();
    return inFlightLoad;
  }

  function selectProvider(id: string): boolean {
    const target = providers.value.find(p => p.id === id);
    if (!target) return false;
    if (!target.available) return false;
    selectedProviderId.value = id;
    return true;
  }

  function resetToDefault(): void {
    selectedProviderId.value = defaultProvider.value?.id || null;
  }

  return {
    providers,
    selectedProviderId,
    loading,
    loadError,
    loaded,
    defaultProvider,
    activeProvider,
    activeProviderId,
    shortLabel,
    loadProviders,
    selectProvider,
    resetToDefault,
  };
}

export type PlatformModelsManager = ReturnType<typeof createPlatformModelsManager>;
