<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import type { Citation } from "@/api/types";
import { copyTextToClipboard } from "@/api/tools";
import { formatLegalRef } from "@/utils/format";
import { legalSource } from "@/live/presentation";
import { Check, ChevronRight, Copy, ExternalLink } from "lucide-vue-next";

interface Props {
  citations: Citation[];
  sectionNumber?: string;
}

const props = withDefaults(defineProps<Props>(), {
  citations: () => [],
  sectionNumber: "四",
});

// Split citations into case-specific and general basis scope
const caseCitations = computed(() =>
  props.citations.filter((c) => c.basis_scope !== "general")
);

const generalCitations = computed(() =>
  props.citations.filter((c) => c.basis_scope === "general")
);

const copiedRef = ref("");
let copyTimer: ReturnType<typeof setTimeout> | null = null;

async function handleCopyCitation(citation: Citation) {
  const title = formatLegalRef(citation.ref);
  const parts = [title, citation.content];
  if (citation.effective_date) {
    parts.push(`（${citation.effective_date} 生效）`);
  }
  const ok = await copyTextToClipboard(parts.join("\n"));
  if (ok) {
    copiedRef.value = citation.ref;
    if (copyTimer) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      if (copiedRef.value === citation.ref) {
        copiedRef.value = "";
      }
      copyTimer = null;
    }, 2000);
  }
}

onBeforeUnmount(() => {
  if (copyTimer) {
    clearTimeout(copyTimer);
    copyTimer = null;
  }
});
</script>

<template>
  <div class="citations-wrap">
    <div class="citations-header-row">
      <h4 class="citations-title">{{ sectionNumber }}、法律依据</h4>
      <span class="citations-count-meta">{{ citations.length }} 条</span>
    </div>

    <div v-if="citations.length === 0" class="no-citations">
      暂无法律法规条文引用
    </div>

    <div v-else class="citations-sections">
      <!-- Case specific citations -->
      <div v-if="caseCitations.length > 0" class="citations-group">
        <details
          v-for="(citation, idx) in caseCitations"
          :key="citation.ref"
          class="citation-details"
          :data-cite-ref="citation.ref"
          :open="idx === 0"
        >
          <summary class="citation-summary">
            <ChevronRight :size="15" class="citation-chevron" aria-hidden="true" />
            <span class="citation-ref-title">{{ formatLegalRef(citation.ref) }}</span>
            <span v-if="citation.effective_date" class="citation-date">
              {{ citation.effective_date }} 生效
            </span>
          </summary>

          <div class="citation-body">
            <p v-if="citation.applicability_notice" class="general-notice-text">
              适用条件：{{ citation.applicability_notice }}
            </p>
            <blockquote class="citation-serif-content">
              {{ citation.content }}
            </blockquote>

            <div class="citation-source-row">
              <button
                type="button"
                class="citation-copy-btn"
                :class="{ 'is-copied': copiedRef === citation.ref }"
                :aria-label="copiedRef === citation.ref ? '已复制法条' : '复制法条'"
                @click="handleCopyCitation(citation)"
              >
                <Check v-if="copiedRef === citation.ref" :size="12" aria-hidden="true" />
                <Copy v-else :size="12" aria-hidden="true" />
                <span>{{ copiedRef === citation.ref ? "已复制" : "复制条文" }}</span>
              </button>
              <a
                v-if="legalSource(citation.source_url)"
                :href="legalSource(citation.source_url)"
                target="_blank"
                rel="noopener noreferrer"
                class="citation-link"
              >
                <span>查看来源</span>
                <ExternalLink :size="12" aria-hidden="true" />
              </a>
            </div>
          </div>
        </details>
      </div>

      <!-- General scope citations -->
      <div v-if="generalCitations.length > 0" class="citations-group general-group">
        <h5 class="general-group-title">该类纠纷的一般依据</h5>

        <details
          v-for="(citation, idx) in generalCitations"
          :key="citation.ref"
          class="citation-details"
          :data-cite-ref="citation.ref"
          :open="caseCitations.length === 0 && idx === 0"
        >
          <summary class="citation-summary">
            <ChevronRight :size="15" class="citation-chevron" aria-hidden="true" />
            <span class="citation-ref-title">{{ formatLegalRef(citation.ref) }}</span>
            <span v-if="citation.effective_date" class="citation-date">
              {{ citation.effective_date }} 生效
            </span>
          </summary>

          <div class="citation-body">
            <p v-if="citation.applicability_notice" class="general-notice-text">
              适用条件：{{ citation.applicability_notice }}
            </p>
            <blockquote class="citation-serif-content">
              {{ citation.content }}
            </blockquote>

            <div class="citation-source-row">
              <button
                type="button"
                class="citation-copy-btn"
                :class="{ 'is-copied': copiedRef === citation.ref }"
                :aria-label="copiedRef === citation.ref ? '已复制法条' : '复制法条'"
                @click="handleCopyCitation(citation)"
              >
                <Check v-if="copiedRef === citation.ref" :size="12" aria-hidden="true" />
                <Copy v-else :size="12" aria-hidden="true" />
                <span>{{ copiedRef === citation.ref ? "已复制" : "复制条文" }}</span>
              </button>
              <a
                v-if="legalSource(citation.source_url)"
                :href="legalSource(citation.source_url)"
                target="_blank"
                rel="noopener noreferrer"
                class="citation-link"
              >
                <span>查看来源</span>
                <ExternalLink :size="12" aria-hidden="true" />
              </a>
            </div>
          </div>
        </details>
      </div>
    </div>
  </div>
</template>

<style scoped>
.citations-wrap {
  width: 100%;
}

.citations-header-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.citations-title {
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
  color: var(--color-text-strong);
  margin: 0;
  letter-spacing: -0.01em;
}

.citations-count-meta {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.no-citations {
  font-size: var(--text-sm);
  color: var(--color-text-tertiary);
  padding: var(--space-3) 0;
}

.citations-sections {
  display: flex;
  flex-direction: column;
}

.citations-group {
  display: flex;
  flex-direction: column;
}

.general-group {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-divider);
}

.general-group-title {
  margin: 0 0 var(--space-2) 0;
  font-size: var(--text-base);
  font-weight: var(--weight-bold);
  color: var(--color-text-regular);
}

.citation-details {
  border-bottom: 1px solid var(--color-divider);
  border-radius: var(--radius-sm);
  transition: background-color 280ms var(--ease-standard);
}

.citation-details:last-child {
  border-bottom: none;
}

.citation-details.is-highlighted {
  animation: citation-pulse 1.5s var(--ease-standard);
}

@keyframes citation-pulse {
  0% {
    background-color: var(--brand-100);
  }
  100% {
    background-color: transparent;
  }
}

.citation-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  min-height: 44px;
  padding: var(--space-2) 0;
  cursor: pointer;
  user-select: none;
  font-size: var(--text-base);
  color: var(--color-text);
  list-style: none;
}

.citation-summary::-webkit-details-marker {
  display: none;
}

.citation-chevron {
  color: var(--color-text-tertiary);
  flex-shrink: 0;
  transition: transform var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard);
}

.citation-details[open] > .citation-summary .citation-chevron {
  transform: rotate(90deg);
  color: var(--color-primary);
}

.citation-ref-title {
  font-weight: var(--weight-medium);
  color: var(--color-text);
  flex: 1;
}

.citation-summary:hover .citation-ref-title {
  color: var(--color-primary);
}

.citation-date {
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  font-variant-numeric: tabular-nums;
  margin-left: var(--space-2);
  white-space: nowrap;
}

.citation-body {
  padding: var(--space-4);
  background-color: var(--color-surface-sunken);
  border-left: 2px solid var(--color-primary-border);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  margin-bottom: var(--space-3);
}

.citation-serif-content {
  margin: 0 0 var(--space-3) 0;
  font-family: var(--font-serif);
  font-size: var(--text-body);
  line-height: 1.9;
  color: var(--color-text-strong);
  white-space: pre-line;
}

.citation-source-row {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-3);
}

.citation-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xs);
  cursor: pointer;
  transition: border-color var(--duration-fast) var(--ease-standard),
              color var(--duration-fast) var(--ease-standard),
              background-color var(--duration-fast) var(--ease-standard);
}

.citation-copy-btn:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.citation-copy-btn.is-copied {
  background: var(--color-success-soft);
  border-color: var(--color-success-border);
  color: var(--color-success-text);
}

.citation-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: var(--text-xs);
  color: var(--color-link);
  text-decoration: none;
  font-weight: var(--weight-medium);
}

.citation-link:hover {
  text-decoration: underline;
}

.general-notice-text {
  margin: 0 0 var(--space-2) 0;
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: var(--leading-normal);
}

@media (prefers-reduced-motion: reduce) {
  .citation-details.is-highlighted {
    animation: none;
  }
}
</style>
