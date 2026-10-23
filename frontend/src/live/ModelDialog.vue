<script setup lang="ts">
import { ref } from 'vue';
import Modal from './Modal.vue';
import type { ProviderType } from '@/composables/useCustomModel';
import type { CustomProviderConfigResponse } from '@/api/types';

const props = defineProps<{
  identity: string;
  busy: boolean;
  providerType: ProviderType;
  formProviderType: ProviderType;
  formPresetId: string;
  formBaseUrl: string;
  formModel: string;
  formApiKey: string;
  formReasoningEnabled: boolean;
  formDataProcessingAccepted: boolean;
  availablePresets: Array<{ id: string; display_name: string; base_url: string; model: string; reasoning_enabled?: boolean }>;
  serverConfig?: CustomProviderConfigResponse | null;
  testing: boolean;
  testError: string;
  testSuccess: string;
}>();

const emit = defineEmits<{
  close: [];
  save: [];
  test: [];
  'clear-secrets': [];
  'open-auth': [];
  'apply-preset': [presetId: string];
  'update:formProviderType': [val: ProviderType];
  'update:formBaseUrl': [val: string];
  'update:formModel': [val: string];
  'update:formApiKey': [val: string];
  'update:formReasoningEnabled': [val: boolean];
  'update:formDataProcessingAccepted': [val: boolean];
}>();

const showPassword = ref(false);

function selectProviderType(type: ProviderType) {
  emit('update:formProviderType', type);
}

function selectPreset(presetId: string) {
  emit('apply-preset', presetId);
  emit('update:formDataProcessingAccepted', false);
}

function onBaseUrlInput(val: string) {
  emit('update:formBaseUrl', val);
  emit('update:formDataProcessingAccepted', false);
}

function onModelInput(val: string) {
  emit('update:formModel', val);
  emit('update:formDataProcessingAccepted', false);
}

function clearKeyInput() {
  emit('update:formApiKey', '');
}
</script>

<template>
  <Modal
    title="模型与咨询引擎设置"
    :busy="busy || testing"
    @close="emit('close')"
  >
    <!-- Guest or Trial Identity Notice -->
    <div v-if="identity === 'guest' || identity === 'trial'" class="live-model-guest-notice">
      <div class="live-notice-box">
        <h3>自有API仅对登录用户开放</h3>
        <p>
          当前正在使用<strong>平台默认服务（DeepSeek）</strong>。
          使用你自有的 API Key、第三方端点或 OpenRouter 免费模型等功能，仅面向已登录账号及本地测试模式开放。
        </p>
      </div>
      <div class="live-dialog-actions">
        <button
          type="button"
          class="live-button"
          @click="emit('close')"
        >
          关闭
        </button>
        <button
          type="button"
          class="live-button live-primary"
          @click="emit('open-auth'); emit('close')"
        >
          登录 / 注册以启用自有API
        </button>
      </div>
    </div>

    <!-- Account / Local Full Customization Form -->
    <div v-else class="live-model-form">
      <!-- Top Engine Type Selector Tabs -->
      <div class="live-model-type-tabs" role="tablist" aria-label="模型引擎选择">
        <button
          type="button"
          role="tab"
          class="live-model-tab-btn"
          :class="{ 'is-active': formProviderType === 'platform' }"
          :aria-selected="formProviderType === 'platform'"
          @click="selectProviderType('platform')"
        >
          <span class="tab-title">平台默认 (DeepSeek)</span>
          <span class="tab-desc">本地规则核验 · 消耗平台额度</span>
        </button>
        <button
          type="button"
          role="tab"
          class="live-model-tab-btn"
          :class="{ 'is-active': formProviderType === 'custom' }"
          :aria-selected="formProviderType === 'custom'"
          @click="selectProviderType('custom')"
        >
          <span class="tab-title">自有API (BYOK)</span>
          <span class="tab-desc">兼容 OpenAI 协议 · 不消耗平台额度</span>
        </button>
      </div>

      <!-- Platform Default Description Panel -->
      <div v-if="formProviderType === 'platform'" class="live-model-panel platform-panel">
        <div class="model-info-card">
          <h4>平台默认服务 (DeepSeek)</h4>
          <p>
            系统默认由 DeepSeek 模型辅助进行描述理解与文字成文；案件事实核对、适用法条检索与结论判断由本地规则引擎核验。
          </p>
          <ul class="model-feature-list">
            <li>支持劳动纠纷、租房维权等已登记维权场景</li>
            <li>成文依据仅限已核验法律法规库与案件事实，未经核实不作法律定性</li>
            <li>受账户每日及每月咨询额度限制，无需自行配置模型密钥</li>
          </ul>
        </div>
      </div>

      <!-- Custom Provider (BYOK) Form -->
      <div v-else class="live-model-panel custom-panel">
        <div v-if="serverConfig === null" class="live-warning server-status-warning" role="alert">
          未获取到运营配置或加载失败，暂无法启用自有API。
        </div>
        <div v-else-if="serverConfig && !serverConfig.enabled" class="live-warning server-status-warning" role="alert">
          运营者当前已禁用自有API接入功能。
        </div>

        <!-- If previously enabled custom profile, offer clear/deactivate -->
        <div v-if="providerType === 'custom'" class="form-group current-active-box">
          <p class="form-hint active-box-hint">当前已启用自有API模式（凭据仅在当前标签页内存中保留）。</p>
          <button
            type="button"
            class="live-button live-button-sm"
            :disabled="busy || testing"
            @click="emit('clear-secrets')"
          >
            停用自有模式并清空密钥
          </button>
        </div>

        <!-- Preset Quick Selector -->
        <div class="form-group">
          <label class="form-label">选择预设配置</label>
          <div class="preset-buttons-grid">
            <button
              v-for="preset in availablePresets"
              :key="preset.id"
              type="button"
              class="preset-btn"
              :class="{ 'is-active': formPresetId === preset.id }"
              @click="selectPreset(preset.id)"
            >
              <span class="preset-name">{{ preset.display_name }}</span>
              <span class="preset-tag" v-if="preset.id === 'openrouter' || preset.id === 'openrouter-flint' || preset.id === 'openrouter-nemotron'">公测</span>
            </button>
            <button
              type="button"
              class="preset-btn"
              :class="{ 'is-active': formPresetId === 'custom' }"
              @click="selectPreset('custom')"
            >
              <span class="preset-name">自定义端点</span>
            </button>
          </div>
        </div>

        <!-- Base URL Field -->
        <div class="form-group">
          <label for="custom-base-url" class="form-label">
            服务地址 (Base URL) <span class="required-star">*</span>
          </label>
          <input
            id="custom-base-url"
            :value="formBaseUrl"
            type="url"
            class="live-input"
            placeholder="https://openrouter.ai/api/v1"
            autocomplete="off"
            @input="onBaseUrlInput(($event.target as HTMLInputElement).value)"
          />
          <p class="form-hint">
            支持 HTTPS 根地址、/v1 或 /api/v1。<template v-if="serverConfig?.allowed_hosts?.length">运营者许可域名：{{ serverConfig.allowed_hosts.join('、') }}。</template><template v-else-if="serverConfig && !serverConfig.allowed_hosts?.length">运营者未配置许可域名。</template><template v-else>未获取到运营许可域名。</template>
          </p>
        </div>

        <!-- Model ID Field -->
        <div class="form-group">
          <label for="custom-model" class="form-label">
            模型标识 (Model) <span class="required-star">*</span>
          </label>
          <input
            id="custom-model"
            :value="formModel"
            type="text"
            class="live-input"
            placeholder="xingchen-agi/xing4.0-29b-a4b:free"
            autocomplete="off"
            @input="onModelInput(($event.target as HTMLInputElement).value)"
          />
          <p class="form-hint">
            填写所选服务端支持的完整模型 ID。
          </p>
        </div>

        <!-- API Key Field -->
        <div class="form-group">
          <label for="custom-api-key" class="form-label">
            API 密钥 (API Key) <span class="required-star">*</span>
          </label>
          <div class="api-key-input-row">
            <input
              id="custom-api-key"
              :value="formApiKey"
              :type="showPassword ? 'text' : 'password'"
              class="live-input key-input"
              placeholder="sk-..."
              autocomplete="off"
              spellcheck="false"
              @input="emit('update:formApiKey', ($event.target as HTMLInputElement).value)"
            />
            <button
              type="button"
              class="live-button live-button-sm toggle-key-btn"
              :disabled="!formApiKey"
              @click="showPassword = !showPassword"
            >
              {{ showPassword ? '隐藏' : '显示' }}
            </button>
            <button
              type="button"
              class="live-button live-button-sm clear-key-btn"
              :disabled="!formApiKey"
              @click="clearKeyInput"
            >
              清空输入
            </button>
          </div>
          <p class="form-security-note">
            配置密钥仅保存在当前标签页运行内存中，不写入本地磁盘持久存储或操作日志，账户退出、换号或关闭页面时清除。
          </p>
        </div>

        <!-- Reasoning Switch -->
        <div class="form-group checkbox-group">
          <label class="live-check">
            <input
              type="checkbox"
              :checked="formReasoningEnabled"
              @change="emit('update:formReasoningEnabled', ($event.target as HTMLInputElement).checked)"
            />
            <span>启用推理模式（仅适配 OpenRouter 兼容端点，其他端点可能忽略或不支持此参数）</span>
          </label>
        </div>

        <!-- Explicit Data Processing Consent Checkbox -->
        <div class="form-group checkbox-group consent-group">
          <label class="live-check">
            <input
              id="custom-data-consent"
              type="checkbox"
              :checked="formDataProcessingAccepted"
              required
              @change="emit('update:formDataProcessingAccepted', ($event.target as HTMLInputElement).checked)"
            />
            <span>
              <strong>显式同意：</strong>我明确同意将咨询提问与核对材料发送至所填写的第三方模型服务（{{ formBaseUrl || '指定服务地址' }}）。修改服务目的地后需重新确认。
            </span>
          </label>
        </div>

        <!-- Test Results Feedback -->
        <div v-if="testSuccess" class="live-notice test-feedback" role="status">
          ✓ {{ testSuccess }}
        </div>
        <div v-if="testError" class="live-error-block test-feedback" role="alert">
          {{ testError }}
        </div>
      </div>

      <!-- Action Buttons Footer -->
      <div class="live-dialog-actions model-dialog-actions">
        <button
          v-if="formProviderType === 'custom'"
          type="button"
          class="live-button test-conn-btn"
          :disabled="testing || !formDataProcessingAccepted || !formBaseUrl.trim() || !formModel.trim() || !formApiKey.trim()"
          @click="emit('test')"
        >
          {{ testing ? '正在测试连接…' : '测试连接' }}
        </button>

        <button
          type="button"
          class="live-button"
          :disabled="testing"
          @click="emit('close')"
        >
          取消
        </button>

        <button
          type="button"
          class="live-button live-primary save-btn"
          :disabled="testing"
          @click="emit('save')"
        >
          保存设置
        </button>
      </div>
    </div>
  </Modal>
</template>

<style scoped>
.live-model-guest-notice {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}
.live-notice-box {
  background: var(--bg-surface-elevated, #f8fafc);
  border: 1px solid var(--border-subtle, #e2e8f0);
  border-radius: var(--radius-md, 8px);
  padding: 1rem 1.25rem;
}
.live-notice-box h3 {
  margin: 0 0 0.5rem 0;
  font-size: 1rem;
  font-weight: 600;
  color: var(--text-primary, #0f172a);
}
.live-notice-box p {
  margin: 0;
  font-size: 0.875rem;
  line-height: 1.5;
  color: var(--text-secondary, #475569);
}

.live-model-type-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.75rem;
  margin-bottom: 1.25rem;
}
.live-model-tab-btn {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  padding: 0.75rem 1rem;
  background: var(--bg-surface, #ffffff);
  border: 1px solid var(--border-subtle, #e2e8f0);
  border-radius: var(--radius-md, 8px);
  cursor: pointer;
  text-align: left;
  transition: all 0.15s ease;
}
.live-model-tab-btn:hover {
  border-color: var(--border-brand, #93c5fd);
  background: var(--bg-surface-elevated, #f8fafc);
}
.live-model-tab-btn.is-active {
  border-color: var(--brand-blue, #1d4ed8);
  background: #eff6ff;
  box-shadow: 0 0 0 1px var(--brand-blue, #1d4ed8);
}
.tab-title {
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--text-primary, #0f172a);
}
.tab-desc {
  font-size: 0.75rem;
  color: var(--text-tertiary, #64748b);
  margin-top: 0.25rem;
}

.model-info-card {
  background: var(--bg-surface-elevated, #f8fafc);
  border: 1px solid var(--border-subtle, #e2e8f0);
  border-radius: var(--radius-md, 8px);
  padding: 1rem 1.25rem;
}
.model-info-card h4 {
  margin: 0 0 0.5rem 0;
  font-size: 0.9375rem;
  font-weight: 600;
  color: var(--text-primary, #0f172a);
}
.model-info-card p {
  margin: 0 0 0.75rem 0;
  font-size: 0.875rem;
  line-height: 1.5;
  color: var(--text-secondary, #475569);
}
.model-feature-list {
  margin: 0;
  padding-left: 1.25rem;
  font-size: 0.8125rem;
  line-height: 1.6;
  color: var(--text-secondary, #475569);
}

.server-status-warning {
  margin-bottom: 0.75rem;
}
.current-active-box {
  margin-bottom: 0.75rem;
}
.active-box-hint {
  margin-bottom: 0.375rem;
}

.form-group {
  margin-bottom: 1rem;
}
.form-label {
  display: block;
  font-size: 0.8125rem;
  font-weight: 600;
  color: var(--text-primary, #0f172a);
  margin-bottom: 0.375rem;
}
.required-star {
  color: #dc2626;
}
.form-hint {
  font-size: 0.75rem;
  color: var(--text-tertiary, #64748b);
  margin: 0.25rem 0 0 0;
  line-height: 1.4;
}
.form-security-note {
  font-size: 0.75rem;
  color: var(--brand-navy, #1e3a8a);
  background: #f1f5f9;
  border-left: 3px solid var(--brand-blue, #1d4ed8);
  padding: 0.375rem 0.625rem;
  border-radius: 0 4px 4px 0;
  margin: 0.375rem 0 0 0;
  line-height: 1.4;
}

.preset-buttons-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.preset-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0.375rem 0.75rem;
  font-size: 0.8125rem;
  background: var(--bg-surface, #ffffff);
  border: 1px solid var(--border-subtle, #e2e8f0);
  border-radius: var(--radius-sm, 6px);
  cursor: pointer;
  transition: all 0.15s ease;
  color: var(--text-primary, #0f172a);
}
.preset-btn:hover {
  border-color: var(--border-brand, #93c5fd);
  background: var(--bg-surface-elevated, #f8fafc);
}
.preset-btn.is-active {
  background: #eff6ff;
  border-color: var(--brand-blue, #1d4ed8);
  color: var(--brand-blue, #1d4ed8);
  font-weight: 600;
}
.preset-tag {
  font-size: 0.6875rem;
  background: #22c55e;
  color: #ffffff;
  padding: 0.0625rem 0.3125rem;
  border-radius: 4px;
  font-weight: normal;
}

.api-key-input-row {
  display: flex;
  gap: 0.5rem;
}
.key-input {
  flex: 1;
}

.checkbox-group {
  margin-top: 0.75rem;
  margin-bottom: 0.75rem;
}
.consent-group {
  background: #fefce8;
  border: 1px solid #fef08a;
  padding: 0.625rem 0.75rem;
  border-radius: var(--radius-sm, 6px);
}
.consent-group span {
  font-size: 0.8125rem;
  color: #854d0e;
  line-height: 1.4;
}

.test-feedback {
  margin-top: 0.75rem;
  font-size: 0.8125rem;
  padding: 0.5rem 0.75rem;
  border-radius: var(--radius-sm, 6px);
}
.live-notice.test-feedback {
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #166534;
}
.live-error-block.test-feedback {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
}

.model-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.75rem;
  margin-top: 1.25rem;
  padding-top: 1rem;
  border-top: 1px solid var(--border-subtle, #e2e8f0);
}
.test-conn-btn {
  margin-right: auto;
}
</style>
