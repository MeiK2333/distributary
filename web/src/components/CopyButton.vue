<script setup lang="ts">
import { h, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, useMessage } from 'naive-ui'

defineProps<{ text: string }>()

const { t } = useI18n()
const message = useMessage()
const copied = ref(false)

/** navigator.clipboard 仅 secure context 可用；HTTP 部署降级 execCommand。 */
async function writeClipboard(text: string): Promise<void> {
  if (navigator.clipboard) {
    await navigator.clipboard.writeText(text)
    return
  }
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  try {
    if (!document.execCommand('copy')) throw new Error('execCommand failed')
  } finally {
    textarea.remove()
  }
}

async function copy(text: string) {
  try {
    await writeClipboard(text)
    copied.value = true
    message.success(t('tests.copied'))
    window.setTimeout(() => {
      copied.value = false
    }, 1500)
  } catch {
    message.error(t('common.copyFailed'))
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

const checkIcon = () =>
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
    innerHTML: '<path d="M5 13l4 4L19 7" />',
  })
</script>

<template>
  <n-button
    size="tiny"
    quaternary
    circle
    type="primary"
    :aria-label="t('common.copy')"
    @click="copy(text)"
  >
    <template #icon>
      <component :is="copied ? checkIcon : copyIcon" />
    </template>
  </n-button>
</template>
