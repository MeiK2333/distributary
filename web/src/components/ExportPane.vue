<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, NTabs, NTab, useMessage } from 'naive-ui'
import { downloadProblemPackage } from '@/api/export'
import { ApiError } from '@/api/request'
import { exportTrees } from './exportTrees'

const props = defineProps<{ displayId: string }>()

const { t } = useI18n()
const message = useMessage()
const downloading = ref<string | null>(null)
const activeFormat = ref<string>('generic')

/** 与后端 export.py 的 FORMATS key 保持一致；tab 顺序即展示顺序。 */
const formats = [
  'generic',
  'codeforces',
  'sdutoj',
  'icpc',
  'qduoj',
  'hydro',
  'dmoj',
  'uoj',
  'loj',
  'hustoj',
  'vijos',
  'cms',
] as const

// 平台图标：官方 favicon / logo（assets/platforms/<key>.{svg,png,ico}）。
// query: '?url' + eager 让 Vite 构建期把全部图标解析成 URL 表，key 是文件名去扩展名。
const icons = import.meta.glob<string>('@/assets/platforms/*.{svg,png,ico}', {
  eager: true,
  query: '?url',
  import: 'default',
}) as Record<string, string>

const iconUrls = Object.fromEntries(
  Object.entries(icons).map(([path, url]) => [
    path
      .split('/')
      .pop()!
      .replace(/\.(svg|png|ico)$/, ''),
    url,
  ]),
)

const activeTree = computed(() => (exportTrees[activeFormat.value] ?? []).join('\n'))

async function download() {
  if (downloading.value) return
  const format = activeFormat.value
  downloading.value = format
  try {
    await downloadProblemPackage(props.displayId, format)
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    downloading.value = null
  }
}
</script>

<template>
  <div class="export-pane">
    <n-tabs v-model:value="activeFormat" type="line">
      <n-tab v-for="format in formats" :key="format" :name="format">
        <span class="tab-label">
          <img v-if="iconUrls[format]" :src="iconUrls[format]" alt="" class="tab-icon" />
          {{ t(`export.cards.${format}.title`) }}
        </span>
      </n-tab>
    </n-tabs>

    <div class="pane">
      <n-button
        type="primary"
        size="small"
        :loading="downloading === activeFormat"
        :disabled="downloading !== null && downloading !== activeFormat"
        @click="download"
      >
        {{ downloading === activeFormat ? t('export.downloading') : t('export.download') }}
      </n-button>
      <pre class="tree">{{ activeTree }}</pre>
    </div>
  </div>
</template>

<style scoped>
.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.tab-icon {
  width: 16px;
  height: 16px;
  border-radius: 3px;
  object-fit: contain;
}

.pane {
  padding-top: 4px;
}

.pane .n-button {
  margin-bottom: 12px;
}

.tree {
  margin: 0;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: color-mix(in srgb, var(--border) 25%, transparent);
  font-size: 12px;
  line-height: 1.55;
  overflow-x: auto;
}
</style>
