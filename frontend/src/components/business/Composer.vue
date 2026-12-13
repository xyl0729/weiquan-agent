<script setup lang="ts">
import { ref, computed } from "vue";
import BaseButton from "@/components/common/BaseButton.vue";
import { Paperclip, ArrowUp } from "lucide-vue-next";

interface Props {
  variant?: "home" | "case";
  modelValue?: string;
  placeholder?: string;
  disabled?: boolean;
  loading?: boolean;
  maxLength?: number;
}

const props = withDefaults(defineProps<Props>(), {
  variant: "home",
  modelValue: "",
  placeholder: "简要描述你遇到的纠纷（例如：房东扣押金不退、买到假货、拖欠加班费…）",
  disabled: false,
  loading: false,
  maxLength: 1000,
});

const emit = defineEmits<{
  (e: "update:modelValue", value: string): void;
  (e: "send", text: string): void;
  (e: "attach"): void;
}>();

const textareaRef = ref<HTMLTextAreaElement | null>(null);

const charCount = computed(() => props.modelValue.length);
const canSend = computed(
  () => props.modelValue.trim().length > 0 && !props.disabled && !props.loading,
);

const handleInput = (event: Event) => {
  const target = event.target as HTMLTextAreaElement;
  emit("update:modelValue", target.value);
};

const handleKeyDown = (event: KeyboardEvent) => {
  // Enter without shift sends
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (canSend.value) {
      handleSend();
    }
  }
};

const handleSend = () => {
  if (!canSend.value) return;
  emit("send", props.modelValue);
};

defineExpose({
  focus: () => textareaRef.value?.focus(),
});
</script>

<template>
  <div class="composer-container" :class="[`variant-${variant}`]">
    <!-- Home Variant -->
    <div v-if="variant === 'home'" class="composer-card">
      <div class="textarea-wrapper">
        <textarea
          ref="textareaRef"
          id="new-message"
          class="composer-textarea"
          :value="modelValue"
          :placeholder="placeholder"
          :maxlength="maxLength"
          :disabled="disabled"
          rows="3"
          @input="handleInput"
          @keydown="handleKeyDown"
          aria-label="维权咨询描述输入框"
        ></textarea>
      </div>

      <div class="composer-toolbar">
        <div class="toolbar-left">
          <BaseButton
            id="new-attachment-trigger"
            variant="ghost"
            size="sm"
            aria-label="上传材料"
            :disabled="disabled"
            @click="emit('attach')"
          >
            <template #icon>
              <Paperclip :size="15" />
            </template>
            上传材料
          </BaseButton>
          <span id="new-character-count" class="char-count">
            {{ charCount }} / {{ maxLength }}
          </span>
        </div>

        <div class="toolbar-right">
          <BaseButton
            id="new-send"
            variant="primary"
            size="md"
            :disabled="!canSend"
            :loading="loading"
            aria-label="发送咨询"
            @click="handleSend"
          >
            <template #icon>
              <ArrowUp :size="16" />
            </template>
            发送
          </BaseButton>
        </div>
      </div>
    </div>

    <!-- Case Variant (2-line input + separate toolbar line) -->
    <div v-else class="composer-card-case">
      <div class="case-textarea-wrap">
        <textarea
          ref="textareaRef"
          id="case-message"
          class="composer-textarea-case"
          :value="modelValue"
          :placeholder="placeholder"
          :maxlength="maxLength"
          :disabled="disabled"
          rows="2"
          @input="handleInput"
          @keydown="handleKeyDown"
          aria-label="案件回复或追问输入框"
        ></textarea>
      </div>

      <div class="case-toolbar-row">
        <div class="case-toolbar-left">
          <BaseButton
            variant="ghost"
            size="sm"
            class="case-action-btn case-attach-btn"
            aria-label="上传材料"
            :disabled="disabled"
            @click="emit('attach')"
          >
            <template #icon>
              <Paperclip :size="15" />
            </template>
            <span class="desktop-attach-label">上传材料</span>
          </BaseButton>
        </div>

        <div class="case-toolbar-right">
          <span id="case-character-count" class="char-count-case">
            {{ charCount }}/{{ maxLength }}
          </span>

          <BaseButton
            id="case-send"
            variant="primary"
            size="sm"
            class="case-action-btn case-send-btn"
            :disabled="!canSend"
            :loading="loading"
            aria-label="发送消息"
            @click="handleSend"
          >
            <template #icon>
              <ArrowUp :size="15" />
            </template>
            <span>发送</span>
          </BaseButton>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.composer-container {
  width: 100%;
}

/* Home Card */
.composer-card {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  transition: border-color var(--duration-fast) var(--ease-standard);
}

.composer-card:focus-within {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.composer-card:has(.composer-textarea:focus-visible) {
  box-shadow: var(--focus-ring);
}

.textarea-wrapper {
  margin-bottom: var(--space-2);
}

.composer-textarea {
  width: 100%;
  border: none;
  resize: none;
  min-height: 96px;
  background: transparent;
  color: var(--color-text);
  font-family: var(--font-sans);
  font-size: var(--text-body);
  line-height: var(--leading-normal);
  padding: 0;
  box-sizing: border-box;
}

.composer-textarea:focus {
  outline: none;
}

.composer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: var(--space-2);
  border-top: 1px solid var(--color-divider);
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.char-count {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-variant-numeric: tabular-nums;
}

/* Case Variant (2-line input + separate toolbar row) */
.composer-card-case {
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-2) var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  transition: border-color var(--duration-fast) var(--ease-standard);
}

.composer-card-case:focus-within {
  border-color: var(--color-primary);
  box-shadow: var(--focus-halo);
}

.composer-card-case:has(.composer-textarea-case:focus-visible) {
  box-shadow: var(--focus-ring);
}

.case-textarea-wrap {
  width: 100%;
}

.composer-textarea-case {
  width: 100%;
  border: none;
  background: transparent;
  color: var(--color-text);
  font-family: var(--font-sans);
  font-size: var(--text-base);
  line-height: var(--leading-normal);
  padding: var(--space-1) 0;
  resize: none;
  min-height: 48px;
  max-height: 140px;
  box-sizing: border-box;
}

.composer-textarea-case:focus {
  outline: none;
}

.case-toolbar-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: var(--space-1);
  border-top: 1px solid var(--color-divider);
}

.case-toolbar-left {
  display: flex;
  align-items: center;
}

.case-toolbar-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.char-count-case {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

@media (max-width: 768px) {
  .composer-card-case {
    padding: var(--space-2) var(--space-3);
  }

  .composer-textarea-case {
    font-size: var(--text-body);
    min-height: 48px;
  }

  .case-action-btn {
    min-height: 44px;
    min-width: 44px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }

  .desktop-attach-label {
    display: none;
  }
}
</style>
