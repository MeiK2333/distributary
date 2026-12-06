<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import 'katex/dist/katex.min.css'
import renderMathInElement from 'katex/contrib/auto-render'
import type { DisplayFormat } from '@/api/problems'
import { authorizeAttachmentHtml } from '@/api/attachments'
import { renderStatement } from '@/utils/statement'

const props = defineProps<{
  content: string
  format: DisplayFormat
}>()

const host = ref<HTMLElement | null>(null)

// 插入 DOM 前就在 src 里写好 token，避免 img 首次请求 401
const html = computed(() => authorizeAttachmentHtml(renderStatement(props.content, props.format)))

// plain 格式无需数学渲染
function renderMath(): void {
  if (!host.value || props.format === 'plain') return
  renderMathInElement(host.value, {
    delimiters: [
      { left: '$$', right: '$$', display: true },
      { left: '\\[', right: '\\]', display: true },
      { left: '\\(', right: '\\)', display: false },
      { left: '$', right: '$', display: false },
    ],
    ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'],
    throwOnError: false,
  })
}

watch([html, () => props.format], async () => {
  await nextTick()
  renderMath()
})

onMounted(renderMath)
</script>

<template>
  <!-- eslint-disable-next-line vue/no-v-html -- 内容已按格式消毒 / 转义 -->
  <div ref="host" class="statement-content" v-html="html" />
</template>

<style scoped>
.statement-content {
  line-height: 1.7;
}

.statement-content :deep(p) {
  margin: 0 0 8px;
  white-space: normal;
}

.statement-content :deep(img) {
  max-width: 100%;
}

.statement-content :deep(pre) {
  overflow-x: auto;
}

.statement-content :deep(table) {
  border-collapse: collapse;
}

.statement-content :deep(th),
.statement-content :deep(td) {
  border: 1px solid var(--border);
  padding: 4px 10px;
}

.statement-content :deep(.katex-display) {
  overflow-x: auto;
  overflow-y: hidden;
  padding: 4px 0;
}
</style>
