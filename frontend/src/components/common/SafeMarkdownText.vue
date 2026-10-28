<script setup lang="ts">
import { computed } from 'vue';
import { parseSafeMarkdown } from '@/utils/format';

interface Props {
  content?: string | null;
}

const props = withDefaults(defineProps<Props>(), {
  content: '',
});

const blocks = computed(() => parseSafeMarkdown(props.content));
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
          <strong v-if="token.type === 'bold'">{{ token.text }}</strong>
          <br v-else-if="token.type === 'br'" />
          <template v-else>{{ token.text }}</template>
        </template>
      </p>

      <!-- Ordered List -->
      <ol v-else-if="block.type === 'ordered-list'" class="safe-md-ol">
        <li v-for="(item, iIdx) in block.items" :key="iIdx" :value="item.number" class="safe-md-li">
          <template v-for="(token, tIdx) in item.inlines" :key="tIdx">
            <strong v-if="token.type === 'bold'">{{ token.text }}</strong>
            <br v-else-if="token.type === 'br'" />
            <template v-else>{{ token.text }}</template>
          </template>
        </li>
      </ol>

      <!-- Unordered List -->
      <ul v-else-if="block.type === 'unordered-list'" class="safe-md-ul">
        <li v-for="(item, iIdx) in block.items" :key="iIdx" class="safe-md-li">
          <template v-for="(token, tIdx) in item.inlines" :key="tIdx">
            <strong v-if="token.type === 'bold'">{{ token.text }}</strong>
            <br v-else-if="token.type === 'br'" />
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
  color: var(--color-text, #1f2937);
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
  color: var(--color-text, #111827);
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
  color: var(--color-text, #111827);
}
</style>
