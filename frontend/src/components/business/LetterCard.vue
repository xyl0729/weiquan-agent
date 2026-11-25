<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import type { CommunicationGuide } from "@/api/types";
import { copyTextToClipboard } from "@/api/tools";
import BaseButton from "@/components/common/BaseButton.vue";
import DocumentExportReview from "@/components/common/DocumentExportReview.vue";
import { useDocumentExportReview } from "@/composables/useDocumentExportReview";
import { Copy, Check } from "lucide-vue-next";

interface Props {
  guide: CommunicationGuide;
  sectionNumber?: string;
  sourceText?: string;
}

const props = withDefaults(defineProps<Props>(), {
  sectionNumber: "三",
  sourceText: "",
});

const copied = ref(false);
const copyError = ref("");
let copyTimer: ReturnType<typeof setTimeout> | null = null;
const exportReview = useDocumentExportReview(() => [props.guide, props.sourceText], () => ({
  title: '沟通文字', body: props.guide.message, requiredBeforeSend: props.guide.required_before_send,
}), 'communication');

watch(() => props.guide.message, () => {
  copied.value = false;
  copyError.value = "";
});

onBeforeUnmount(() => {
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
});

const handleCopy = async () => {
  if (!exportReview.requireConfirmation()) return;
  copyError.value = "";
  const ok = await copyTextToClipboard(props.guide.message);
  if (ok) {
    copied.value = true;
    if (copyTimer !== null) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      copied.value = false;
      copyTimer = null;
    }, 2000);
  } else {
    copied.value = false;
    copyError.value = "复制失败，请手动选择下方文字进行复制。";
  }
};
</script>

<template>
  <div class="letter-card-wrap">
    <!-- Header with Copy button on right -->
    <div class="letter-header-row">
      <h4 class="letter-title">{{ sectionNumber }}、核对后发送的文字</h4>
      <BaseButton
        variant="primary"
        size="sm"
        :aria-label="copied ? '已复制' : '复制正文'"
        @click="handleCopy"
      >
        <template #icon>
          <Check v-if="copied" :size="14" class="copied-check" />
          <Copy v-else :size="14" />
        </template>
        {{ copied ? "已复制" : "复制正文" }}
      </BaseButton>
    </div>
    <p v-if="copyError" class="letter-copy-error" role="alert">{{ copyError }}</p>

    <!-- 2-Column Meta Definition List (no background) -->
    <dl class="letter-meta-dl">
      <div class="meta-row">
        <dt class="meta-label">发给</dt>
        <dd class="meta-val">{{ guide.recipient }}</dd>
      </div>
      <div class="meta-row">
        <dt class="meta-label">渠道</dt>
        <dd class="meta-val">{{ guide.channels.join("、") }}</dd>
      </div>
      <div class="meta-row">
        <dt class="meta-label">时机</dt>
        <dd class="meta-val">{{ guide.when_to_send }}</dd>
      </div>
      <div class="meta-row">
        <dt class="meta-label">目的</dt>
        <dd class="meta-val">{{ guide.objective }}</dd>
      </div>
    </dl>

    <!-- Sunken pre-line message box -->
    <div class="message-box">
      <pre class="message-text">{{ guide.message }}</pre>
    </div>
    <DocumentExportReview
      mode="communication"
      title="沟通文字"
      :body="guide.message"
      :source-text="sourceText"
      :required-before-send="guide.required_before_send"
      :checks="exportReview.checks"
      :requested="exportReview.requested.value"
      :message="exportReview.message.value"
      @change="exportReview.setCheck"
    />

    <!-- Side-by-side lists: After Sending & Escalation -->
    <div
      v-if="(guide.after_sending && guide.after_sending.length > 0) || (guide.escalation && guide.escalation.length > 0)"
      class="letter-sublists"
    >
      <div v-if="guide.after_sending && guide.after_sending.length > 0" class="sublist-col">
        <h5 class="sublist-title">发出后要保存</h5>
        <ul class="sublist-items">
          <li v-for="(item, idx) in guide.after_sending" :key="idx">
            {{ item }}
          </li>
        </ul>
      </div>

      <div v-if="guide.escalation && guide.escalation.length > 0" class="sublist-col">
        <h5 class="sublist-title">对方不理怎么办</h5>
        <ul class="sublist-items">
          <li v-for="(item, idx) in guide.escalation" :key="idx">
            {{ item }}
          </li>
        </ul>
      </div>
    </div>
  </div>
</template>

<style scoped>
.letter-card-wrap {
  width: 100%;
}

.letter-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.letter-title {
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--ink-900);
  margin: 0;
  letter-spacing: -0.01em;
}

.letter-copy-error {
  margin: 0 0 var(--space-3) 0;
  font-size: var(--text-xs);
  color: var(--color-danger, #c83232);
  line-height: var(--leading-normal);
}

.letter-meta-dl {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-2) var(--space-4);
  margin: 0 0 var(--space-3) 0;
  padding: 0;
}

.meta-row {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
}

.meta-label {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  width: 48px;
  flex-shrink: 0;
}

.meta-val {
  margin: 0;
  font-size: var(--text-base);
  color: var(--color-text);
  line-height: var(--leading-normal);
}

.message-box {
  background-color: var(--color-surface-sunken);
  border-radius: var(--radius-md);
  padding: var(--space-4) var(--space-5);
  margin-bottom: var(--space-3);
}

.message-text {
  margin: 0;
  font-family: var(--font-sans);
  font-size: var(--text-body);
  line-height: 1.9;
  color: var(--color-text);
  white-space: pre-line;
  word-break: break-word;
}

.letter-sublists {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-4);
  margin-top: var(--space-3);
}

.sublist-col {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.sublist-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--weight-bold);
  color: var(--gray-700);
}

.sublist-items {
  margin: 0;
  padding-left: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  list-style: disc;
}

.sublist-items li {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

@media (max-width: 768px) {
  .letter-meta-dl {
    grid-template-columns: 1fr;
    gap: var(--space-1);
  }

  .letter-sublists {
    grid-template-columns: 1fr;
    gap: var(--space-3);
  }

  .message-box {
    padding: var(--space-3) var(--space-4);
  }
}
</style>
