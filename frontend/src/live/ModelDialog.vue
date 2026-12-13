<script setup lang="ts">
import { ref } from 'vue';
import { Check } from 'lucide-vue-next';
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
          当前正在使用<strong>平台服务</strong>（具体当前模型见咨询模型菜单，千问平台可用性由服务端配置）。
          使用自有 API Key 或第三方自定义端点（BYOK）仅面向已登录账号及本地测试模式开放，访客与试用模式暂不开放自有 API。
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
          <span class="tab-title">平台服务</span>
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
          <h4>平台服务</h4>
          <p>
            由平台托管模型辅助进行描述理解与文字成文（具体当前模型见咨询模型菜单，千问平台可用性由服务端配置）；案件事实核对、适用法条检索与结论判断由本地规则引擎核验。
          </p>
          <ul class="model-feature-list">
            <li>支持劳动纠纷、租房维权等已登记维权场景</li>
            <li>成文依据仅限已核验法律法规库与案件事实，未经核实不作法律定性</li>
            <li>受账户每日 token 额度限制，无需自行配置模型密钥</li>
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
            placeholder="https://maas.qianwenaiapi.com/compatible-mode/v1"
            autocomplete="off"
            @input="onBaseUrlInput(($event.target as HTMLInputElement).value)"
          />
          <p class="form-hint">
            支持许可域名的 HTTPS 根地址、/v1、/api/v1；千问使用 /compatible-mode/v1。<template v-if="serverConfig?.allowed_hosts?.length">运营者许可域名：{{ serverConfig.allowed_hosts.join('、') }}。</template><template v-else-if="serverConfig && !serverConfig.allowed_hosts?.length">运营者未配置许可域名。</template><template v-else>未获取到运营许可域名。</template>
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
            placeholder="qwen3.8-27b"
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
            <span>启用可选推理（适配千问 Qwen；强制推理模型仍按供应商规则运行）</span>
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
          <Check :size="14" class="test-feedback-icon" aria-hidden="true" />
          <span>{{ testSuccess }}</span>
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
  background: var(--color-surface-muted);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md, 8px);
  padding: 1rem 1.25rem;
}
.live-notice-box h3 {
  margin: 0 0 0.5rem 0;
  font-size: 1rem;
  font-weight: 600;
  color: var(--color-text);
}
.live-notice-box p {
  margin: 0;
  font-size: 0.875rem;
  line-height: 1.5;
  color: var(--color-text-secondary);
}

.live-model-type-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 16px;
}
.live-model-tab-btn {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  padding: 12px 14px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  cursor: pointer;
  text-align: left;
  transition: border-color var(--duration-fast), background-color var(--duration-fast);
}
.live-model-tab-btn:hover {
  border-color: var(--color-border-strong);
  background: var(--color-surface-subtle);
}
.live-model-tab-btn.is-active {
  border-color: var(--color-primary);
  background: var(--color-surface-sunken);
  box-shadow: none;
}
.live-model-tab-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  box-shadow: none;
}
.tab-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.tab-desc {
  font-size: 12px;
  color: var(--color-text-tertiary);
  margin-top: 3px;
}

.model-info-card {
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: 14px 16px;
}
.model-info-card h4 {
  margin: 0 0 6px 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.model-info-card p {
  margin: 0 0 10px 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-text-secondary);
}
.model-feature-list {
  margin: 0;
  padding-left: 18px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--color-text-secondary);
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
  color: var(--color-text);
  margin-bottom: 0.375rem;
}
.required-star {
  color: var(--color-danger);
}
.form-hint {
  font-size: 0.75rem;
  color: var(--color-text-tertiary);
  margin: 0.25rem 0 0 0;
  line-height: 1.4;
}
.form-security-note {
  font-size: 12px;
  color: var(--color-text-secondary);
  background: var(--color-surface-sunken);
  border-left: 2px solid var(--ink-600);
  padding: 6px 10px;
  border-radius: 0 4px 4px 0;
  margin: 6px 0 0 0;
  line-height: 1.5;
}

.preset-buttons-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.preset-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  font-size: 13px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: border-color var(--duration-fast), background-color var(--duration-fast);
  color: var(--color-text);
}
.preset-btn:hover {
  border-color: var(--color-border-strong);
  background: var(--color-surface-subtle);
}
.preset-btn.is-active {
  background: var(--color-surface-sunken);
  border-color: var(--color-primary);
  color: var(--color-primary);
  font-weight: 600;
}
.preset-tag {
  font-size: 11px;
  background: var(--color-status-ready-soft);
  color: var(--color-status-ready);
  padding: 1px 5px;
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
  background: var(--color-warning-soft);
  border: 1px solid var(--color-warning-border);
  padding: 0.625rem 0.75rem;
  border-radius: var(--radius-sm, 6px);
}
.consent-group span {
  font-size: 0.8125rem;
  color: var(--color-warning-text);
  line-height: 1.4;
}

.test-feedback {
  margin-top: 0.75rem;
  font-size: 0.8125rem;
  padding: 0.5rem 0.75rem;
  border-radius: var(--radius-sm, 6px);
}
.live-notice.test-feedback {
  display: flex;
  align-items: center;
  gap: 6px;
  background: var(--color-success-soft);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-text);
}
.test-feedback-icon {
  flex-shrink: 0;
}
.live-error-block.test-feedback {
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  color: var(--color-danger-text);
}

.model-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.75rem;
  margin-top: 1.25rem;
  padding-top: 1rem;
  border-top: 1px solid var(--color-border-subtle);
}
.test-conn-btn {
  margin-right: auto;
}
</style>
