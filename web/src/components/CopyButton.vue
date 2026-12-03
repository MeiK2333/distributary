<script setup lang="ts">
import { h } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, useMessage } from 'naive-ui'

defineProps<{ text: string }>()

const { t } = useI18n()
const message = useMessage()

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    message.success(t('tests.copied'))
  } catch {
    message.error(t('problems.errFallback'))
  }
}

const copyIcon = () =>
  h('svg', {
    viewBox: '0 0 24 24',
    width: 14,
    height: 14,
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': 1.8,
    'stroke-linecap': 'round' as const,
    'stroke-linejoin': 'round' as const,
    'aria-hidden': 'true',
    innerHTML:
      '<rect x="9" y="9" width="12" height="12" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />',
  })
</script>

<template>
  <n-button size="tiny" quaternary circle :aria-label="t('tests.copied')" @click="copy(text)">
    <template #icon>
      <component :is="copyIcon" />
    </template>
  </n-button>
</template>
