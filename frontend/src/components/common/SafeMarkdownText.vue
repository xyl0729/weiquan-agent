<script setup lang="ts">
import { computed } from 'vue';
import { parseSafeMarkdown, type SafeBlock, type SafeInlineToken } from '@/utils/format';

interface Props {
  content?: string | null;
  revealChars?: number | null;
}

const props = withDefaults(defineProps<Props>(), {
  content: '',
  revealChars: null,
});

interface RevealInlineToken extends SafeInlineToken {
  pending?: boolean;
}

type RevealBlock =
  | {
      type: 'paragraph';
      isHeading?: boolean;
      inlines: RevealInlineToken[];
    }
  | {
      type: 'ordered-list';
      items: {
        number: string;
        inlines: RevealInlineToken[];
      }[];
    }
  | {
      type: 'unordered-list';
      items: {
        inlines: RevealInlineToken[];
      }[];
    };

function applyRevealToInlines(
  inlines: SafeInlineToken[],
  budget: number,
  cursor: { offset: number },
): RevealInlineToken[] {
  const result: RevealInlineToken[] = [];
  for (const token of inlines) {
    if (token.type === 'br' || !token.text) {
      result.push(token);
      continue;
    }
    const chars = Array.from(token.text);
    const start = cursor.offset;
    const end = start + chars.length;
    cursor.offset = end;
    if (end <= budget) {
      result.push({ type: token.type, text: token.text, pending: false });
    } else if (start >= budget) {
      result.push({ type: token.type, text: token.text, pending: true });
    } else {
      const cut = budget - start;
      result.push({ type: token.type, text: chars.slice(0, cut).join(''), pending: false });
      result.push({ type: token.type, text: chars.slice(cut).join(''), pending: true });
    }
  }
  return result;
}

const blocks = computed<RevealBlock[]>(() => {
  const parsed: SafeBlock[] = parseSafeMarkdown(props.content);
  if (props.revealChars === null || props.revealChars === undefined) {
    return parsed;
  }
  const budget = Math.max(0, Math.floor(props.revealChars));
  const cursor = { offset: 0 };
  return parsed.map((block): RevealBlock => {
    if (block.type === 'paragraph') {
      return {
        type: 'paragraph',
        isHeading: block.isHeading,
        inlines: applyRevealToInlines(block.inlines, budget, cursor),
      };
    }
    if (block.type === 'ordered-list') {
      return {
        type: 'ordered-list',
        items: block.items.map(item => ({
          number: item.number,
          inlines: applyRevealToInlines(item.inlines, budget, cursor),
        })),
      };
    }
    return {
      type: 'unordered-list',
      items: block.items.map(item => ({
        inlines: applyRevealToInlines(item.inlines, budget, cursor),
      })),
    };
  });
});
</script>

<template>
  <div v-if="blocks.length" class="safe-markdown-body" role="region" aria-label="答复正文">
    <template v-for="(block, bIdx) in blocks" :key="bIdx">
      <!-- Paragraph or Heading -->
      <p
        v-if="block.type === 'paragraph'"
        class="safe-md-p"
        :class="{ 'safe-md-heading': block.isHeading }"
      >
        <template v-for="(token, tIdx) in block.inlines" :key="tIdx">
          <strong v-if="token.type === 'bold'" :class="{ 'reveal-pending': token.pending }" :aria-hidden="token.pending ? 'true' : undefined">{{ token.text }}</strong>
          <br v-else-if="token.type === 'br'" />
          <span v-else-if="token.pending" class="reveal-pending" aria-hidden="true">{{ token.text }}</span>
          <template v-else>{{ token.text }}</template>
        </template>
      </p>

      <!-- Ordered List -->
      <ol v-else-if="block.type === 'ordered-list'" class="safe-md-ol">
        <li v-for="(item, iIdx) in block.items" :key="iIdx" :value="item.number" class="safe-md-li">
          <template v-for="(token, tIdx) in item.inlines" :key="tIdx">
            <strong v-if="token.type === 'bold'" :class="{ 'reveal-pending': token.pending }" :aria-hidden="token.pending ? 'true' : undefined">{{ token.text }}</strong>
            <br v-else-if="token.type === 'br'" />
            <span v-else-if="token.pending" class="reveal-pending" aria-hidden="true">{{ token.text }}</span>
            <template v-else>{{ token.text }}</template>
          </template>
        </li>
      </ol>

      <!-- Unordered List -->
      <ul v-else-if="block.type === 'unordered-list'" class="safe-md-ul">
        <li v-for="(item, iIdx) in block.items" :key="iIdx" class="safe-md-li">
          <template v-for="(token, tIdx) in item.inlines" :key="tIdx">
            <strong v-if="token.type === 'bold'" :class="{ 'reveal-pending': token.pending }" :aria-hidden="token.pending ? 'true' : undefined">{{ token.text }}</strong>
            <br v-else-if="token.type === 'br'" />
            <span v-else-if="token.pending" class="reveal-pending" aria-hidden="true">{{ token.text }}</span>
            <template v-else>{{ token.text }}</template>
          </template>
        </li>
      </ul>
    </template>
  </div>
</template>

<style scoped>
.safe-markdown-body {
  font-size: 15px;
  color: var(--color-text);
  line-height: 1.75;
  word-break: break-word;
}

.safe-md-p {
  margin: 8px 0;
  line-height: 1.75;
}

.safe-md-p:first-child {
  margin-top: 0;
}

.safe-md-p:last-child {
  margin-bottom: 0;
}

.safe-md-heading {
  font-weight: 600;
  font-size: 16px;
  color: var(--color-text);
  margin: 12px 0 6px;
}

.safe-md-heading:first-child {
  margin-top: 0;
}

.safe-md-ol,
.safe-md-ul {
  margin: 8px 0;
  padding-left: 22px;
}

.safe-md-ol:last-child,
.safe-md-ul:last-child {
  margin-bottom: 0;
}

.safe-md-li {
  margin: 4px 0;
  line-height: 1.75;
}

strong {
  font-weight: 600;
  color: var(--color-text);
}

.reveal-pending {
  opacity: 0;
  pointer-events: none;
  user-select: none;
}
</style>
