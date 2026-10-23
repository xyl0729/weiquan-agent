<script setup lang="ts">
import { computed } from "vue";
import type { Citation } from "@/api/types";
import { formatLegalRef } from "@/utils/format";
import { ExternalLink } from "lucide-vue-next";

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

// General applicability notice from the first general citation
const generalNotice = computed(() => {
  const firstWithNotice = generalCitations.value.find(
    (c) => !!c.applicability_notice
  );
  return firstWithNotice?.applicability_notice || "";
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
            <span class="citation-ref-title">{{ formatLegalRef(citation.ref) }}</span>
            <span v-if="citation.effective_date" class="citation-date">
              {{ citation.effective_date }} 生效
            </span>
          </summary>

          <div class="citation-body">
            <blockquote class="citation-serif-content">
              {{ citation.content }}
            </blockquote>

            <div v-if="citation.source_url" class="citation-source-row">
              <a
                :href="citation.source_url"
                target="_blank"
                rel="noopener noreferrer"
                class="citation-link"
              >
                <span>查看来源</span>
                <ExternalLink :size="12" />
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
            <span class="citation-ref-title">{{ formatLegalRef(citation.ref) }}</span>
            <span v-if="citation.effective_date" class="citation-date">
              {{ citation.effective_date }} 生效
            </span>
          </summary>

          <div class="citation-body">
            <blockquote class="citation-serif-content">
              {{ citation.content }}
            </blockquote>

            <div v-if="citation.source_url" class="citation-source-row">
              <a
                :href="citation.source_url"
                target="_blank"
                rel="noopener noreferrer"
                class="citation-link"
              >
                <span>查看来源</span>
                <ExternalLink :size="12" />
              </a>
            </div>
          </div>
        </details>

        <p v-if="generalNotice" class="general-notice-text">
          {{ generalNotice }}
        </p>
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
  color: var(--ink-900);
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
  color: var(--gray-700);
}

.citation-details {
  border-bottom: 1px solid var(--color-divider);
}

.citation-details:last-child {
  border-bottom: none;
}

.citation-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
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

.citation-summary::before {
  content: "›";
  display: inline-block;
  font-size: 16px;
  line-height: 1;
  color: var(--color-text-tertiary);
  margin-right: var(--space-2);
  transition: transform var(--duration-fast) var(--ease-standard);
}

.citation-details[open] > .citation-summary::before {
  transform: rotate(90deg);
}

.citation-ref-title {
  font-weight: var(--weight-medium);
  color: var(--color-text);
  flex: 1;
}

.citation-summary:hover .citation-ref-title {
  color: var(--ink-700);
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
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-3);
}

.citation-serif-content {
  margin: 0 0 var(--space-3) 0;
  font-family: var(--font-serif);
  font-size: var(--text-body);
  line-height: 1.9;
  color: var(--ink-950);
  white-space: pre-line;
}

.citation-source-row {
  display: flex;
  justify-content: flex-end;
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
  margin-top: var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-tertiary);
  line-height: var(--leading-normal);
}
</style>
